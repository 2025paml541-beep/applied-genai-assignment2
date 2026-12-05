"""One OpenAI-compatible client for every model in models/config.yaml (Groq and local Ollama).

    from llm import LLM
    llm = LLM("gpt-oss-20b")
    out = llm.chat(messages, params)     # {"text", "reasoning", "input_tokens", "output_tokens", "latency_s", ...}

Rate limits: a 429 is retried after the server's retry-after delay (or a backoff), so long runs survive the free-tier
tokens-per-minute limit. Each call's latency excludes the time spent waiting for a retry.
"""
from __future__ import annotations

import os
import pathlib
import re
import time

import openai
import yaml
from dotenv import load_dotenv

ROOT = pathlib.Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
CONFIG = yaml.safe_load((ROOT / "models" / "config.yaml").read_text(encoding="utf-8"))["models"]
MAX_RETRIES = 8


class DailyLimitError(RuntimeError):
    """The provider's daily quota is used up; the run stops and can be resumed later."""


class LLM:
    def __init__(self, key: str):
        if key not in CONFIG:
            raise KeyError(f"unknown model {key!r}; known: {sorted(CONFIG)}")
        self.key, self.cfg = key, CONFIG[key]
        base = os.environ.get(self.cfg.get("base_url_env") or "", "") or self.cfg["base_url"]
        api_key = os.environ.get(self.cfg["api_key_env"]) if self.cfg.get("api_key_env") else "ollama"
        if not api_key:
            raise RuntimeError(f"{self.cfg['api_key_env']} is not set (see .env.example)")
        self.client = openai.OpenAI(base_url=base, api_key=api_key, timeout=self.cfg.get("timeout_s", 120),
                                    max_retries=0)

    def _kwargs(self, params: dict) -> dict:
        kw = {"model": self.cfg["model"]}
        extra = {}
        for k, v in params.items():
            if k in ("temperature", "max_tokens", "seed", "response_format", "top_p"):
                kw[k] = v
            elif k == "reasoning_effort":
                kw[k] = v
            else:
                extra[k] = v
        if self.cfg["provider"] == "ollama" and self.cfg.get("num_ctx"):
            extra.setdefault("options", {})["num_ctx"] = self.cfg["num_ctx"]
        if extra:
            kw["extra_body"] = extra
        return kw

    def chat(self, messages: list[dict], params: dict) -> dict:
        kw = self._kwargs(params)
        for attempt in range(MAX_RETRIES):
            t0 = time.perf_counter()
            try:
                r = self.client.chat.completions.create(messages=messages, **kw)
            except openai.RateLimitError as e:
                msg = str(e)
                if re.search(r"per day|TPD|RPD", msg):
                    raise DailyLimitError(msg[:300]) from e
                wait = _retry_after(e) or min(60, 5 * 2 ** attempt)
                print(f"    rate limited ({self.key}); waiting {wait:.0f}s", flush=True)
                time.sleep(wait)
                continue
            except (openai.APIConnectionError, openai.APITimeoutError, openai.InternalServerError) as e:
                if attempt == MAX_RETRIES - 1:
                    raise
                print(f"    {type(e).__name__} ({self.key}); retrying", flush=True)
                time.sleep(min(60, 5 * 2 ** attempt))
                continue
            latency = time.perf_counter() - t0
            msg = r.choices[0].message
            extra = getattr(msg, "model_extra", None) or {}
            usage = r.usage
            details = getattr(usage, "completion_tokens_details", None)
            return {"text": msg.content or "", "reasoning": extra.get("reasoning") or "",
                    "finish_reason": r.choices[0].finish_reason, "latency_s": round(latency, 3),
                    "input_tokens": usage.prompt_tokens if usage else None,
                    "output_tokens": usage.completion_tokens if usage else None,
                    "reasoning_tokens": getattr(details, "reasoning_tokens", None) if details else None}
        raise RuntimeError(f"{self.key}: gave up after {MAX_RETRIES} attempts")

    def cost(self, input_tokens: int | None, output_tokens: int | None) -> float:
        p = self.cfg.get("price_per_1m") or {}
        return ((input_tokens or 0) * p.get("input", 0) + (output_tokens or 0) * p.get("output", 0)) / 1e6


def _retry_after(e: openai.RateLimitError) -> float | None:
    try:
        h = e.response.headers
        if h.get("retry-after"):
            return float(h["retry-after"]) + 1
    except Exception:  # noqa: BLE001
        pass
    m = re.search(r"try again in (?:(\d+)m)?([\d.]+)s", str(e))
    return (int(m.group(1) or 0) * 60 + float(m.group(2)) + 1) if m else None
