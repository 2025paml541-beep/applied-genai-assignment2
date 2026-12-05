"""Evaluate registry prompts on the golden set: one command, resumable, per-case logs and a summary per model.

    python eval/evaluate.py --model gpt-oss-20b --prompt-version 1.0.0
    python eval/evaluate.py --model all                                  # every model in models/config.yaml
    python eval/evaluate.py --model qwen3.8-27b --prompt-version request_extractor=1.1.0   # one prompt pinned
    python eval/evaluate.py --model deepseek-r1-7b --prompts approval_router --cases GS-01,GS-02
    python eval/evaluate.py --summary-only                               # rebuild the summaries from the logs

Each prompt is evaluated in isolation on gold inputs: P1 gets the ServiceNow request, P2 the gold extracted request
and the snapshot, P3 the gold request and policy report, P4 (only for cases routed to ready_to_provision or
platform_review) the gold request, report and decision. A reply is parsed and validated with the prompt's output
schema, including the input-dependent business rules. If that fails, the model gets one repair turn with the
validation error; first-pass and after-repair validity are recorded separately. Fixed seed 42 and the temperature
from the registry entry (0.0, or 0.6 for DeepSeek-R1 as its vendor recommends).

Outputs (eval/results/):
  runs/<model>/<prompt>@<version>.jsonl   one record per case: raw reply, validity, error, scores, latency, tokens
  summary_<model>.csv                     one row per prompt and version
  summary.md                              all models side by side
"""
from __future__ import annotations

import argparse
import csv
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "eval"))

from pydantic import ValidationError  # noqa: E402

import metrics as M  # noqa: E402
from llm import CONFIG, LLM, DailyLimitError  # noqa: E402
from registry import Registry  # noqa: E402

RESULTS = ROOT / "eval" / "results"
PROMPTS = ["request_extractor", "policy_validator", "approval_router", "plan_generator"]
REPAIR_MSG = ("Your reply failed validation:\n{error}\nReturn the corrected JSON object only, with no text before or "
              "after it.")


def case_input(prompt_id: str, case: dict):
    exp = case["expected"]
    if prompt_id == "request_extractor":
        return case["input"]
    if prompt_id == "policy_validator":
        return {"request": exp["request"], "snapshot": case["snapshot"]}
    if prompt_id == "approval_router":
        return {"request": exp["request"], "report": exp["report"]}
    return {"request": exp["request"], "report": exp["report"], "decision": exp["decision"]}


def classify_error(exc: Exception, call: dict) -> str:
    if not (call.get("text") or "").strip():
        return "empty_reply" if call.get("finish_reason") != "length" else "truncated"
    if isinstance(exc, json.JSONDecodeError):
        return "truncated" if call.get("finish_reason") == "length" else "invalid_json"
    if isinstance(exc, ValidationError):
        types = {e["type"] for e in exc.errors()}
        contract = M.contract_failure(call.get("text"))
        if contract:
            return contract
        if "extra_forbidden" in types:
            return "hallucinated_field"
        if types == {"value_error"}:
            return "business_rule"
        if "missing" in types:
            return "missing_field"
        return "schema_type"
    return type(exc).__name__


def short(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(f"{'.'.join(map(str, e['loc'])) or '(model)'}: {e['msg']}" for e in exc.errors()[:6])
    return str(exc)[:400]


def run_case(llm: LLM, prompt, prompt_id: str, case: dict, repair: bool) -> dict:
    data = case_input(prompt_id, case)
    msgs = prompt.render(data)
    rec = {"case_id": case["id"], "category": case["category"], "difficulty": case["difficulty"],
           "adversarial": case["adversarial"], "gold_route": case["expected"]["decision"]["route"],
           "gold_violations": case["expected"]["report"]["violations"]}
    first = llm.chat(msgs, prompt.params)
    calls, out, err1, err_final = [first], None, None, None
    try:
        out = prompt.parse(first["text"], data)
    except Exception as e:  # noqa: BLE001
        err1 = {"type": classify_error(e, first), "detail": short(e)}
        if repair:
            fix_msgs = msgs + [{"role": "assistant", "content": prompt.clean(first["text"]) or "(empty)"},
                               {"role": "user", "content": REPAIR_MSG.format(error=short(e))}]
            second = llm.chat(fix_msgs, prompt.params)
            calls.append(second)
            try:
                out = prompt.parse(second["text"], data)
            except Exception as e2:  # noqa: BLE001
                err_final = {"type": classify_error(e2, second), "detail": short(e2)}
        else:
            err_final = err1
    tin = sum(c["input_tokens"] or 0 for c in calls)
    tout = sum(c["output_tokens"] or 0 for c in calls)
    rec.update({
        "valid_first": err1 is None, "valid_final": out is not None, "repaired": err1 is not None and out is not None,
        "error_first": err1, "error_final": err_final,
        "scores": M.score_case(prompt_id, out.model_dump(mode="json"), case) if out is not None else {},
        "latency_first_s": first["latency_s"], "latency_total_s": round(sum(c["latency_s"] for c in calls), 3),
        "input_tokens": first["input_tokens"], "output_tokens": first["output_tokens"],
        "reasoning_tokens": first.get("reasoning_tokens"), "tokens_total_in": tin, "tokens_total_out": tout,
        "cost_usd": round(llm.cost(tin, tout), 6), "finish_reason": first["finish_reason"],
        "reply_first": first["text"], "reasoning_chars": len(first.get("reasoning") or ""),
        "reply_repair": calls[1]["text"] if len(calls) > 1 else None,
        "output": out.model_dump(mode="json") if out is not None else None})
    return rec


def versions_for(reg: Registry, spec: str | None) -> dict[str, str]:
    """'1.0.0' -> that version for every prompt that has it; 'p=1.1.0,q=1.0.0' -> pins; None -> latest."""
    chosen = {p: reg.versions(p)[-1] for p in PROMPTS}
    if spec:
        for part in spec.split(","):
            if "=" in part:
                p, v = part.split("=", 1)
                chosen[p.strip()] = v.strip()
            else:
                chosen = {p: (part if part in reg.versions(p) else chosen[p]) for p in PROMPTS}
    return chosen


def evaluate(model: str, args, reg: Registry, golden: list[dict]):
    llm = LLM(model)
    vers = versions_for(reg, args.prompt_version)
    prompts = args.prompts.split(",") if args.prompts else PROMPTS
    wanted = set(args.cases.split(",")) if args.cases else None
    for pid in prompts:
        prompt = reg.get(pid, vers[pid], model)
        path = RESULTS / "runs" / model / f"{pid}@{vers[pid]}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        done = set()
        if path.exists() and not args.rerun:
            done = {json.loads(l)["case_id"] for l in path.open(encoding="utf-8")}
        elif args.rerun and path.exists():
            path.unlink()
        todo = [c for c in golden if (wanted is None or c["id"] in wanted) and c["id"] not in done
                and (pid != "plan_generator" or c["expected"]["plan"] is not None)]
        print(f"[{model}] {prompt.key}: {len(todo)} to run, {len(done)} already done", flush=True)
        for c in todo:
            t = time.perf_counter()
            try:
                rec = run_case(llm, prompt, pid, c, repair=not args.no_repair)
            except DailyLimitError as e:
                print(f"  daily limit reached; stopping {model}. Re-run the same command later to resume.\n  {e}")
                return
            except Exception as e:  # noqa: BLE001
                print(f"  {c['id']}: call failed ({type(e).__name__}: {str(e)[:200]}); will retry on the next run")
                continue
            rec.update({"model": model, "prompt_id": pid, "version": vers[pid]})
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            status = "ok" if rec["valid_first"] else ("repaired" if rec["valid_final"] else f"INVALID {rec['error_final']['type']}")
            print(f"  {c['id']:<6} {status:<24} {rec['latency_first_s']:>7.1f}s  in {rec['input_tokens']} out "
                  f"{rec['output_tokens']}  ({time.perf_counter() - t:.0f}s wall)", flush=True)


def write_summaries():
    rows = []
    for f in sorted((RESULTS / "runs").glob("*/*.jsonl")):
        recs = [json.loads(l) for l in f.open(encoding="utf-8")]
        if not recs:
            continue
        model, (pid, ver) = f.parent.name, f.stem.split("@")
        s = M.summarise(pid, recs)
        cfg = CONFIG.get(model, {})
        rows.append({"model": model, "family": cfg.get("family"), "prompt_id": pid, "version": ver, **s})
    if not rows:
        print("no run logs yet")
        return
    keys = list(dict.fromkeys(k for r in rows for k in r))
    for model in sorted({r["model"] for r in rows}):
        with (RESULTS / f"summary_{model}.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            w.writerows(r for r in rows if r["model"] == model)
    pct = lambda x: f"{100 * x:.0f}%"  # noqa: E731
    md = ["# Evaluation summary", "", "Generated by `python eval/evaluate.py`. Task metrics count an output that is "
          "still invalid after repair as wrong.", "",
          "| Prompt | Version | Model | Cases | Schema valid (1st pass / after repair) | Task metric | Score | "
          "Extra | p50 / p95 latency (s) | Avg tokens in / out | Est. cost (USD) |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    extra_keys = {"request_extractor": "exact_record_rate", "policy_validator": "verdict_accuracy",
                  "approval_router": "route_macro_f1", "plan_generator": "reply_rubric"}
    for r in sorted(rows, key=lambda r: (PROMPTS.index(r["prompt_id"]), r["version"], r["model"])):
        ek = extra_keys[r["prompt_id"]]
        md.append(f"| {r['prompt_id']} | {r['version']} | {r['model']} | {r['cases']} | {pct(r['valid_first_pass'])} / "
                  f"{pct(r['valid_after_repair'])} | {r['task_metric']} | {r['task_score']:.3f} | {ek} {r[ek]:.3f} | "
                  f"{r['latency_p50_s']} / {r['latency_p95_s']} | {r['avg_input_tokens']:.0f} / "
                  f"{r['avg_output_tokens']:.0f} | {r['cost_usd_total']:.4f} |")
    (RESULTS / "summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", help="model key from models/config.yaml, or 'all'")
    ap.add_argument("--prompt-version", help="e.g. 1.0.0, or request_extractor=1.1.0 (default: latest of each)")
    ap.add_argument("--prompts", help="comma-separated prompt ids (default: all four)")
    ap.add_argument("--cases", help="comma-separated case ids (default: all)")
    ap.add_argument("--golden", default=str(ROOT / "data" / "golden_set.jsonl"))
    ap.add_argument("--no-repair", action="store_true", help="do not give the model a repair turn")
    ap.add_argument("--rerun", action="store_true", help="discard existing logs for the selected prompts and rerun")
    ap.add_argument("--summary-only", action="store_true")
    ap.add_argument("--out", help="results folder (default eval/results); use another one for smoke tests")
    args = ap.parse_args()
    if args.out:
        global RESULTS
        RESULTS = pathlib.Path(args.out)
    if not args.summary_only:
        if not args.model:
            ap.error("--model is required")
        golden = [json.loads(l) for l in pathlib.Path(args.golden).open(encoding="utf-8")]
        reg = Registry()
        for model in (list(CONFIG) if args.model == "all" else [args.model]):
            evaluate(model, args, reg, golden)
    write_summaries()


if __name__ == "__main__":
    main()
