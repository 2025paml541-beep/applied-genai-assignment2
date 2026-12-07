"""M2: the ONE shared LLM call function for Part A (answering, query rewriting, prompt variants, judge).

Every member calls the model through `chat()` (or an `LLMClient` instance) so that tokens, latency, retries and
caching are measured the same way in every experiment.

    from llm_client import chat
    r = chat([{"role": "system", "content": "..."}, {"role": "user", "content": "..."}])
    r.text, r.input_tokens, r.output_tokens, r.latency_s

Configuration (environment variables, or constructor arguments):

    LLM_PROVIDER   ollama (default) | openai     "openai" = any OpenAI-compatible endpoint (Groq, Together, vLLM ...)
    LLM_MODEL      default qwen3:1.7b (Ollama).    Groq example: qwen/qwen3-32b
    LLM_BASE_URL   default http://localhost:11434 (Ollama) | https://api.groq.com/openai/v1
    LLM_API_KEY    only for hosted endpoints (never commit it; put it in part-a/.env, which is git-ignored)
    LLM_CACHE      1 = reuse cached responses for identical requests (default 0)
    LLM_TIMEOUT    seconds per HTTP request (default 180)

Determinism: temperature 0 and a fixed seed by default; Qwen3 "thinking" is switched off and any <think> block is
stripped, so the answer text is comparable across runs and models.

Token accounting: `input_tokens`/`output_tokens` are counted locally with the Qwen2.5 tokenizer (the same one M1 used
for chunk sizes), so numbers are comparable across providers and unaffected by server-side prompt caching. The
provider's own counts are kept in `input_tokens_provider`/`output_tokens_provider`.
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import random
import re
import threading
import time
from dataclasses import asdict, dataclass, field

import requests

ROOT = pathlib.Path(__file__).resolve().parents[1]
CACHE_PATH = ROOT / "results" / "cache" / "llm_cache.jsonl"
CALL_LOG = ROOT / "results" / "logs" / "llm_calls.jsonl"
THINK_RE = re.compile(r"<think>.*?</think>\s*", re.S)


def _load_dotenv():
    """Read part-a/.env (KEY=VALUE lines) without overriding variables already set."""
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()

# ---------------------------------------------------------------- token counting (same tokenizer as M1)
_TOK = None


def count_tokens(text: str) -> int:
    """Tokens as the Qwen2.5/Qwen3 tokenizer sees them (falls back to chars/4 when offline)."""
    global _TOK
    if _TOK is None:
        try:
            os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
            from tokenizers import Tokenizer
            _TOK = Tokenizer.from_pretrained("Qwen/Qwen2.5-7B-Instruct")
        except Exception:  # offline or tokenizers missing
            _TOK = False
    if _TOK:
        return len(_TOK.encode(text or "", add_special_tokens=False).ids)
    return max(1, len(text or "") // 4)


def count_message_tokens(messages: list[dict]) -> int:
    """Prompt tokens including the ChatML wrapper Qwen uses (<|im_start|>role\\n ... <|im_end|>\\n = 5 tokens/msg)."""
    return sum(count_tokens(m["content"]) + 5 for m in messages) + 3      # +3: assistant turn header


# ---------------------------------------------------------------- result type
@dataclass
class LLMResult:
    text: str
    input_tokens: int                 # local Qwen tokenizer count of the full prompt
    output_tokens: int                # local count of the returned text (after <think> stripping)
    latency_s: float                  # wall-clock time of the successful request (0 for a cache hit)
    model: str
    provider: str
    cached: bool = False
    attempts: int = 1
    input_tokens_provider: int | None = None
    output_tokens_provider: int | None = None
    finish_reason: str | None = None
    extra: dict = field(default_factory=dict)

    def to_dict(self):
        return asdict(self)


class LLMError(RuntimeError):
    pass


# ---------------------------------------------------------------- client
class LLMClient:
    RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}

    def __init__(self, provider=None, model=None, base_url=None, api_key=None, *, temperature=0.0, seed=42,
                 max_tokens=512, num_ctx=8192, timeout=None, retries=4, cache=None, log_calls=True):
        self.provider = (provider or os.getenv("LLM_PROVIDER", "ollama")).lower()
        default_url = "http://localhost:11434" if self.provider == "ollama" else "https://api.groq.com/openai/v1"
        self.model = model or os.getenv("LLM_MODEL", "qwen3:1.7b")
        self.base_url = (base_url or os.getenv("LLM_BASE_URL", default_url)).rstrip("/")
        self.api_key = api_key or os.getenv("LLM_API_KEY") or os.getenv("GROQ_API_KEY")
        self.defaults = dict(temperature=temperature, seed=seed, max_tokens=max_tokens, num_ctx=num_ctx)
        self.timeout = float(timeout or os.getenv("LLM_TIMEOUT", 180))
        self.retries = retries
        self.cache_enabled = (os.getenv("LLM_CACHE", "0") == "1") if cache is None else cache
        self.log_calls = log_calls
        self._cache: dict | None = None
        self._lock = threading.Lock()
        self.session = requests.Session()

    # ---------------- cache
    def _key(self, messages, params):
        blob = json.dumps(dict(p=self.provider, m=self.model, msgs=messages, params=params), sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()

    def _cache_get(self, key):
        if self._cache is None:
            self._cache = {}
            if CACHE_PATH.exists():
                for line in CACHE_PATH.open(encoding="utf-8"):
                    try:
                        d = json.loads(line)
                        self._cache[d["key"]] = d["result"]
                    except (json.JSONDecodeError, KeyError):
                        continue                         # tolerate a half-written last line
        return self._cache.get(key)

    def _cache_put(self, key, result: LLMResult):
        self._cache_get(key)
        self._cache[key] = result.to_dict()
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, CACHE_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(dict(key=key, result=result.to_dict())) + "\n")

    # ---------------- provider requests
    def _request_ollama(self, messages, p):
        body = dict(model=self.model, messages=messages, stream=False, think=p.get("think", False),
                    options=dict(temperature=p["temperature"], seed=p["seed"], num_predict=p["max_tokens"],
                                 num_ctx=p["num_ctx"], top_k=1 if p["temperature"] == 0 else 40))
        if p.get("json"):
            body["format"] = "json"
        r = self.session.post(f"{self.base_url}/api/chat", json=body, timeout=self.timeout)
        if r.status_code == 400 and "think" in r.text:         # older Ollama or a model without thinking support
            body.pop("think")
            r = self.session.post(f"{self.base_url}/api/chat", json=body, timeout=self.timeout)
        return r, lambda d: (d["message"]["content"], d.get("prompt_eval_count"), d.get("eval_count"),
                             d.get("done_reason"))

    def _request_openai(self, messages, p):
        body = dict(model=self.model, messages=messages, temperature=p["temperature"], seed=p["seed"],
                    max_tokens=p["max_tokens"])
        if p.get("json"):
            body["response_format"] = {"type": "json_object"}
        if "qwen3" in self.model.lower() and "groq" in self.base_url:
            body["reasoning_effort"] = "none"                   # Groq: disable Qwen3 thinking
        body.update(json.loads(os.getenv("LLM_EXTRA_JSON", "{}")))
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        r = self.session.post(f"{self.base_url}/chat/completions", json=body, headers=headers, timeout=self.timeout)

        def parse(d):
            u = d.get("usage") or {}
            ch = d["choices"][0]
            return ch["message"].get("content") or "", u.get("prompt_tokens"), u.get("completion_tokens"), \
                ch.get("finish_reason")
        return r, parse

    # ---------------- public API
    def chat(self, messages: list[dict], *, use_cache: bool | None = None, json_mode=False, tag: str = "",
             **overrides) -> LLMResult:
        """Send a chat request. Overrides may set temperature, seed, max_tokens, num_ctx and Ollama's think setting."""
        params = {**self.defaults, **overrides, "json": json_mode}
        use_cache = self.cache_enabled if use_cache is None else use_cache
        key = self._key(messages, params)
        if use_cache:
            hit = self._cache_get(key)
            if hit:
                res = LLMResult(**{**hit, "cached": True, "latency_s": 0.0, "attempts": 0})
                self._log(res, tag)
                return res

        send = self._request_ollama if self.provider == "ollama" else self._request_openai
        last_err = None
        for attempt in range(1, self.retries + 2):
            t0 = time.perf_counter()
            try:
                resp, parse = send(messages, params)
                if resp.status_code in self.RETRY_STATUS:
                    raise LLMError(f"HTTP {resp.status_code}: {resp.text[:200]}")
                if resp.status_code >= 400:          # 4xx other than the retryable ones: do not retry
                    raise LLMError(f"HTTP {resp.status_code} (not retried): {resp.text[:300]}")
                text, pin, pout, finish = parse(resp.json())
                latency = time.perf_counter() - t0
                text = THINK_RE.sub("", text or "").strip()
                res = LLMResult(text=text, input_tokens=count_message_tokens(messages),
                                output_tokens=count_tokens(text), latency_s=round(latency, 3), model=self.model,
                                provider=self.provider, attempts=attempt, input_tokens_provider=pin,
                                output_tokens_provider=pout, finish_reason=finish)
                if use_cache:
                    self._cache_put(key, res)
                self._log(res, tag)
                return res
            except (requests.RequestException, LLMError, ValueError, KeyError) as e:
                last_err = e
                if isinstance(e, LLMError) and "not retried" in str(e):
                    break
                if attempt <= self.retries:
                    retry_after = None
                    if isinstance(e, LLMError) and "HTTP 429" in str(e):
                        retry_after = float(resp.headers.get("retry-after", 0) or 0) or None
                    time.sleep(retry_after or min(30.0, 2 ** (attempt - 1) + random.random()))
        raise LLMError(f"{self.provider}:{self.model} failed after {self.retries + 1} attempts: {last_err}")

    def _log(self, res: LLMResult, tag: str):
        if not self.log_calls:
            return
        CALL_LOG.parent.mkdir(parents=True, exist_ok=True)
        row = dict(ts=time.strftime("%Y-%m-%dT%H:%M:%S"), tag=tag, model=res.model, provider=res.provider,
                   input_tokens=res.input_tokens, output_tokens=res.output_tokens, latency_s=res.latency_s,
                   cached=res.cached, attempts=res.attempts, input_tokens_provider=res.input_tokens_provider,
                   output_tokens_provider=res.output_tokens_provider)
        with self._lock, CALL_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")

    def health(self) -> bool:
        try:
            if self.provider == "ollama":
                tags = self.session.get(f"{self.base_url}/api/tags", timeout=5).json()
                return any(m["name"] == self.model or m["model"] == self.model for m in tags.get("models", []))
            return bool(self.chat([{"role": "user", "content": "ping"}], max_tokens=1, use_cache=False))
        except Exception:
            return False


_DEFAULT: LLMClient | None = None


def get_client() -> LLMClient:
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = LLMClient()
    return _DEFAULT


def chat(messages: list[dict], **kw) -> LLMResult:
    """Module-level shortcut used by every member: chat(messages, max_tokens=..., use_cache=..., json_mode=...)."""
    return get_client().chat(messages, **kw)


if __name__ == "__main__":
    import sys
    c = get_client()
    print(f"provider={c.provider} model={c.model} url={c.base_url} healthy={c.health()}")
    q = " ".join(sys.argv[1:]) or "In one sentence, what is a VPC?"
    r = c.chat([{"role": "user", "content": q}], use_cache=False)
    print(json.dumps(r.to_dict(), indent=1))
