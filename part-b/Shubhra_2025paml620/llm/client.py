"""One chat() call for every model in models/config.yaml: Ollama (local) or any OpenAI-compatible endpoint (Groq).

Model-variant keys from the registry are applied here:
    enable_thinking   Ollama `think` switch / Groq `reasoning_effort: none` for Qwen3 (False = no reasoning tokens)
    reasoning_effort  gpt-oss reasoning budget (low / medium / high)
    json_mode         Ollama `format: json` / OpenAI `response_format: json_object`
    strip_think_tags  remove <think>...</think> from the reply (DeepSeek-R1 distils)
    max_tokens, temperature, seed
Retries with exponential backoff on 429 / 5xx / timeouts (Retry-After honoured). Every reply records input and output
tokens as reported by the server, latency, and any reasoning text separately from the answer.
Responses are cached on disk by a hash of (model, messages, params), so a rerun reproduces the same outputs without
calling the model again; pass use_cache=False to force fresh calls.
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re
import time
from dataclasses import asdict, dataclass

import requests
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
CACHE_DIR = ROOT / "eval" / "results" / "cache"
THINK_RE = re.compile(r"<think>.*?</think>", re.S)
ENV_RE = re.compile(r"\$\{(\w+)(?::-([^}]*))?\}")


def _load_dotenv():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _load_config() -> dict:
    """models/config.yaml with ${VAR} / ${VAR:-default} replaced from the environment (.env included)."""
    raw = (ROOT / "models" / "config.yaml").read_text(encoding="utf-8")
    return yaml.safe_load(ENV_RE.sub(lambda m: os.getenv(m.group(1), m.group(2) or ""), raw))


_load_dotenv()
CONFIG = _load_config()


class LLMError(RuntimeError):
    pass


@dataclass
class ChatResult:
    text: str                      # the answer, reasoning removed
    reasoning: str                 # reasoning text if the model produced any (kept for error analysis)
    input_tokens: int
    output_tokens: int             # includes reasoning tokens (they are billed and they cost time)
    latency_s: float
    model: str
    attempts: int = 1
    cached: bool = False
    finish_reason: str | None = None


def model_config(model_key: str) -> dict:
    if model_key not in CONFIG["models"]:
        raise KeyError(f"unknown model {model_key!r}; configured: {sorted(CONFIG['models'])}")
    return CONFIG["models"][model_key]


def _cache_path(model_key, messages, params) -> pathlib.Path:
    h = hashlib.sha256(json.dumps([model_key, messages, params], sort_keys=True).encode()).hexdigest()[:24]
    return CACHE_DIR / model_key / f"{h}.json"


def _ollama(cfg, messages, p, timeout):
    body = {"model": cfg["api_model"], "messages": messages, "stream": False,
            "options": {"temperature": p.get("temperature", 0.0), "seed": p.get("seed", 42),
                        "num_predict": p.get("max_tokens", 512), "num_ctx": CONFIG["defaults"]["num_ctx"]}}
    if p.get("json_mode"):
        body["format"] = "json"
    if "enable_thinking" in p:
        body["think"] = bool(p["enable_thinking"])
    r = requests.post(f"{cfg['base_url']}/api/chat", json=body, timeout=timeout)
    if r.status_code != 200:
        raise _http_error(r)
    d = r.json()
    m = d.get("message", {})
    return dict(text=m.get("content", ""), reasoning=m.get("thinking", "") or "",
                input_tokens=d.get("prompt_eval_count", 0), output_tokens=d.get("eval_count", 0),
                finish_reason=d.get("done_reason"))


def _openai(cfg, messages, p, timeout):
    key = os.getenv(cfg.get("api_key_env", ""), "")
    if not cfg.get("base_url") or not cfg.get("api_model"):
        raise LLMError("base_url / api_model are not set for this model (see models/config.yaml and .env)")
    if not key:
        raise LLMError(f"set {cfg.get('api_key_env')} (environment or part-b/<id>/.env) to use {cfg['api_model']}")
    body = {"model": cfg["api_model"], "messages": messages, "temperature": p.get("temperature", 0.0),
            "seed": p.get("seed", 42), "max_tokens": p.get("max_tokens", 512)}
    if p.get("json_mode"):
        body["response_format"] = {"type": "json_object"}
    if p.get("reasoning_effort"):
        body["reasoning_effort"] = p["reasoning_effort"]
    elif p.get("enable_thinking") is False:
        body["reasoning_effort"] = "none"
    r = requests.post(f"{cfg['base_url']}/chat/completions", json=body, timeout=timeout,
                      headers={"Authorization": f"Bearer {key}"})
    if r.status_code == 400 and "reasoning" in r.text and "reasoning_effort" in body:
        body.pop("reasoning_effort")                  # model does not accept the switch: run without it
        r = requests.post(f"{cfg['base_url']}/chat/completions", json=body, timeout=timeout,
                          headers={"Authorization": f"Bearer {key}"})
    if r.status_code != 200:
        raise _http_error(r)
    d = r.json()
    choice = d["choices"][0]
    msg = choice["message"]
    usage = d.get("usage", {})
    return dict(text=msg.get("content") or "", reasoning=msg.get("reasoning") or "",
                input_tokens=usage.get("prompt_tokens", 0), output_tokens=usage.get("completion_tokens", 0),
                finish_reason=choice.get("finish_reason"))


class _Retryable(LLMError):
    def __init__(self, msg, wait=None):
        super().__init__(msg)
        self.wait = wait


def _http_error(r):
    if r.status_code == 429 or r.status_code >= 500:
        wait = r.headers.get("retry-after")
        return _Retryable(f"HTTP {r.status_code}: {r.text[:200]}", float(wait) if wait else None)
    return LLMError(f"HTTP {r.status_code}: {r.text[:300]}")


def chat(model_key: str, messages: list[dict], params: dict, use_cache: bool = True) -> ChatResult:
    cfg = model_config(model_key)
    path = _cache_path(model_key, messages, params)
    if use_cache and path.exists():
        return ChatResult(**{**json.loads(path.read_text(encoding="utf-8")), "cached": True})

    call = _ollama if cfg["provider"] == "ollama" else _openai
    timeout = CONFIG["defaults"]["timeout_s"]
    retries = CONFIG["defaults"]["retries"]
    for attempt in range(1, retries + 2):
        t0 = time.perf_counter()
        try:
            out = call(cfg, messages, params, timeout)
            break
        except (_Retryable, requests.Timeout, requests.ConnectionError) as e:
            if attempt > retries:
                raise LLMError(f"{model_key}: gave up after {attempt} attempts: {e}") from e
            time.sleep(getattr(e, "wait", None) or min(60, 2 ** attempt * 2))
    latency = time.perf_counter() - t0

    text, reasoning = out["text"], out["reasoning"]
    if params.get("strip_think_tags"):
        reasoning += "".join(m.group(0) for m in THINK_RE.finditer(text))
        text = THINK_RE.sub("", text)
        if "</think>" in text:                         # opening tag consumed by the template, closing tag left
            head, text = text.split("</think>", 1)
            reasoning += head
    result = ChatResult(text=text.strip(), reasoning=reasoning.strip(), input_tokens=out["input_tokens"],
                        output_tokens=out["output_tokens"], latency_s=round(latency, 3), model=cfg["api_model"],
                        attempts=attempt, finish_reason=out["finish_reason"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(result), ensure_ascii=False), encoding="utf-8")
    return result
