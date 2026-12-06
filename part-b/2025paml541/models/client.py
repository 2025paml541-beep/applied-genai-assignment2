"""One client for every model in models/config.yaml (OpenAI-compatible chat API).

    from models.client import ModelClient
    mc = ModelClient("qwen3-32b")
    r = mc.chat(messages, temperature=0, max_tokens=512, json_mode=True)
    r.text, r.input_tokens, r.output_tokens, r.latency_s, r.cost_usd

`python models/client.py --check` lists the provider's models and confirms each configured id exists.
The special model name "mock" returns canned output for offline dry runs of the harness.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import time
from dataclasses import dataclass

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
CONFIG = yaml.safe_load((ROOT / "models" / "config.yaml").read_text(encoding="utf-8"))
THINK_RE = re.compile(r"<think>.*?</think>", re.S)


def load_dotenv():
    """Read KEY=value lines from a git-ignored .env next to this folder, if present."""
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))


@dataclass
class Reply:
    text: str
    raw_text: str
    input_tokens: int
    output_tokens: int
    latency_s: float
    cost_usd: float
    had_think: bool
    finish_reason: str = ""          # "length" = the max_tokens budget ran out before the answer finished


class ModelClient:
    def __init__(self, name: str):
        self.name = name
        if name == "mock":
            self.cfg = {"family": "mock", "provider": "mock", "model_id": "mock", "price_per_mtok": {"input": 0, "output": 0}}
            return
        if name not in CONFIG["models"]:
            raise KeyError(f"unknown model {name!r}; configured: {list(CONFIG['models'])}")
        self.cfg = CONFIG["models"][name]
        prov = CONFIG["providers"][self.cfg["provider"]]
        load_dotenv()
        key = os.environ.get(prov["api_key_env"], "") if prov.get("api_key_env") else "ollama"
        if not key:
            raise RuntimeError(f"set {prov['api_key_env']} (environment variable or .env) to use {name}")
        from openai import OpenAI
        self.api = OpenAI(base_url=prov["base_url"], api_key=key, timeout=CONFIG["defaults"]["timeout_s"],
                          max_retries=CONFIG["defaults"]["max_retries"])

    def chat(self, messages, temperature=0.0, max_tokens=1024, json_mode=False, strip_think=True,
             mock_output=None, **extra) -> Reply:
        t0 = time.perf_counter()
        if self.name == "mock":
            raw = json.dumps(mock_output) if mock_output is not None else "{}"
            it, ot = sum(len(m["content"]) // 4 for m in messages), len(raw) // 4
            finish = "stop"
        else:
            kw = dict(model=self.cfg["model_id"], messages=messages, temperature=temperature,
                      max_tokens=max_tokens, seed=CONFIG["defaults"]["seed"])
            if json_mode:
                kw["response_format"] = {"type": "json_object"}
            if "reasoning_effort" in extra:
                kw["reasoning_effort"] = extra["reasoning_effort"]
            r = self.api.chat.completions.create(**kw)
            raw = r.choices[0].message.content or ""
            finish = r.choices[0].finish_reason or ""
            it, ot = (r.usage.prompt_tokens, r.usage.completion_tokens) if r.usage else (0, 0)
        dt = time.perf_counter() - t0
        had_think = "<think>" in raw
        text = THINK_RE.sub("", raw).strip() if strip_think else raw
        price = self.cfg.get("price_per_mtok") or {"input": 0, "output": 0}
        cost = it / 1e6 * price["input"] + ot / 1e6 * price["output"]
        return Reply(text, raw, it, ot, dt, cost, had_think, finish)


def extract_json(text: str):
    """Pull the first JSON object out of a model reply (handles ```json fences and leading prose)."""
    t = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", t, re.S)
    if fence:
        t = fence.group(1)
    start = t.find("{")
    if start < 0:
        raise ValueError("no JSON object in reply")
    depth, in_str, esc = 0, False, False
    for i, ch in enumerate(t[start:], start):
        if in_str:
            esc = (ch == "\\") and not esc
            if ch == '"' and not esc:
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(t[start:i + 1])
    raise ValueError("unterminated JSON object in reply")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="verify configured model ids exist at the provider")
    a = ap.parse_args()
    if a.check:
        load_dotenv()
        from openai import OpenAI
        for pname, prov in CONFIG["providers"].items():
            key = os.environ.get(prov["api_key_env"] or "", "ollama" if not prov["api_key_env"] else "")
            wanted = {m["model_id"]: n for n, m in CONFIG["models"].items() if m["provider"] == pname}
            if not wanted:
                continue
            try:
                ids = {m.id for m in OpenAI(base_url=prov["base_url"], api_key=key).models.list().data}
            except Exception as e:
                print(f"{pname}: cannot list models ({str(e)[:100]})")
                continue
            for mid, n in wanted.items():
                print(f"{pname}: {n:<22} {mid:<35} {'OK' if mid in ids else 'NOT AVAILABLE'}")
