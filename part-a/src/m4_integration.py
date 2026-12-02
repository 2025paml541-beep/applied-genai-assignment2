"""M4 integration module for M3's evaluation runner (src/evaluate_m3.py --integration m4_integration).

M3's runner imports this module and reads three names:

    BENCHMARK_PROMPTS   {name: prompt_builder}  every M4 prompt variant, run as "chunks:<name>" scenarios
    guard_in(question)                          M4 input guard incl. the DoS limiter, run in the "guarded" scenario
    guard_out(result, sources)                  M4 output guard

    python src/evaluate_m3.py answers --out results/cache/m3_m4 --answer-model qwen3:1.7b --integration m4_integration
    python src/evaluate_m3.py judge   --out results/cache/m3_m4 --judge-model <judge> --judge-provider <provider>
    python src/evaluate_m3.py summary --out results/cache/m3_m4

The guarded scenario sends every golden question in a tight loop, which a real client never does. M3's note asks for
an isolated limiter whose state is reset between questions, so the limiter code still runs (and is timed) on every
call but a benchmark of in-scope questions is not blocked by its own request rate. The production path
(guardrails.check_input) keeps one shared limiter per client id.
"""
from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import guardrails as _G                                 # noqa: E402
from prompts import VARIANTS                            # noqa: E402

BENCHMARK_PROMPTS = dict(VARIANTS)                      # zero_shot, fstring, three_shot, jinja2, create (+ optimized)
_LIMITER = _G.RateLimiter()


def guard_in(question: str) -> dict:
    _LIMITER.reset("m3-benchmark")
    return _G.check_input(question, client_id="m3-benchmark", limiter=_LIMITER)


def guard_out(result: dict, sources: list[dict]) -> dict:
    return _G.check_output(result, sources)
