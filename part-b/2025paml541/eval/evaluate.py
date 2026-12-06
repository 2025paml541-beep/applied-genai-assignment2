"""Evaluate prompts from the registry on the golden set, for one or more models. ONE command:

    python eval/evaluate.py --model qwen3-32b --prompt-version latest
    python eval/evaluate.py --model all --prompt all --prompt-version all      # everything
    python eval/evaluate.py --model mock                                       # offline dry run, no API calls

For every golden case (data/golden_set.jsonl) of the selected prompts:
  1. validate the input against the prompt's Pydantic input schema;
  2. render the template and call the model (temperature/seed fixed by the registry and config);
  3. strip reasoning tags, extract JSON and validate it against the output schema  -> FIRST-PASS validity;
  4. if invalid, ask once for a corrected JSON with the validation errors            -> AFTER-REPAIR validity;
  5. score the final output against the expected output with the prompt's task metrics.

Writes eval/results/<model>/<prompt>@<version>.jsonl (one line per case) and appends one row per
(model, prompt, version) to eval/results/summary.csv. Repair success is always reported separately
from first-pass success.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pydantic import ValidationError  # noqa: E402

from eval.metrics import aggregate, percentile, score_case  # noqa: E402
from models.client import CONFIG, ModelClient, extract_json  # noqa: E402
from registry.registry import Registry  # noqa: E402

GOLDEN = ROOT / "data" / "golden_set.jsonl"
RESULTS = ROOT / "eval" / "results"
REPAIR_MSG = ("Your previous answer did not pass validation.\nErrors:\n{errors}\n\n"
              "Return ONLY the corrected JSON object that satisfies the required schema.")


def load_golden(path=GOLDEN):
    return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]


def validate_output(model_cls, text):
    """Returns (obj, error_text). obj is None when parsing or validation failed."""
    try:
        data = extract_json(text)
    except Exception as e:
        return None, f"JSON parse error: {e}"
    try:
        return model_cls.model_validate(data), None
    except ValidationError as e:
        return None, "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())


def run_case(prompt, client, case, repair=True, max_tokens=None):
    rec = dict(case_id=case["id"], category=case.get("category"), difficulty=case.get("difficulty"),
               input_valid=True, first_pass_valid=False, after_repair_valid=False, repaired=False,
               errors=[], input_tokens=0, output_tokens=0, latency_s=0.0, cost_usd=0.0, think_leak=False)
    try:
        inp = prompt.input_model.model_validate(case["input"])
    except ValidationError as e:
        rec["input_valid"] = False
        rec["errors"].append("input: " + str(e).splitlines()[0])
        rec["expected_input_invalid"] = bool(case.get("expect_input_invalid"))
        return rec, None
    messages = prompt.render(inp)
    params = prompt.params
    sw = prompt.switches
    call = dict(temperature=params.get("temperature", 0.0), max_tokens=params.get("max_tokens", 1024),
                json_mode=bool(sw.get("json_mode")), strip_think=sw.get("strip_think_tags", True))
    if max_tokens:                          # --max-tokens: overrides the registry budget, recorded in summary.csv
        call["max_tokens"] = max_tokens
    if "reasoning_effort" in params:
        call["reasoning_effort"] = params["reasoning_effort"]

    def ask(msgs):
        r = client.chat(msgs, mock_output=case.get("expected"), **call)
        if r.finish_reason == "length":
            rec["truncated_calls"] = rec.get("truncated_calls", 0) + 1
        rec["input_tokens"] += r.input_tokens
        rec["output_tokens"] += r.output_tokens
        rec["latency_s"] += r.latency_s
        rec["cost_usd"] += r.cost_usd
        rec["think_leak"] |= r.had_think and not call["strip_think"]
        return r

    r = ask(messages)
    obj, err = validate_output(prompt.output_model, r.text)
    rec["first_pass_valid"] = obj is not None
    if obj is None:
        if r.finish_reason == "length":
            err = f"truncated: max_tokens={call['max_tokens']} used up before the answer was complete ({err})"
        rec["errors"].append("first pass: " + err)
        if repair:
            rec["repaired"] = True
            r2 = ask(messages + [{"role": "assistant", "content": r.text},
                                 {"role": "user", "content": REPAIR_MSG.format(errors=err)}])
            obj, err = validate_output(prompt.output_model, r2.text)
            if obj is None and r2.finish_reason == "length":
                err = f"truncated: max_tokens={call['max_tokens']} used up before the answer was complete ({err})"
            if obj is None:
                rec["errors"].append("after repair: " + err)
            r = r2
    rec["after_repair_valid"] = obj is not None
    rec["rule_violations"] = []
    hook = getattr(prompt.output_model, "business_rule_violations", None)
    if obj is not None and hook is not None:
        # Rules that need both input and output (e.g. "P1 severity -> hold or block"); counted, not hidden.
        rec["rule_violations"] = list(hook(obj, inp) or [])
    rec["raw_reply"] = r.raw_text[:4000]
    out = obj.model_dump(mode="json") if obj is not None else None
    rec["output"] = out
    return rec, out


def evaluate(model_name, prompt_id, version, cases, repair=True, max_tokens=None):
    reg = Registry()
    prompt = reg.get(prompt_id, version, model=model_name)
    client = ModelClient(model_name)
    spec_eval = prompt.spec.get("eval") or {}
    recs, scores = [], []
    for case in cases:
        rec, out = run_case(prompt, client, case, repair, max_tokens)
        if rec["input_valid"]:
            sc = score_case(spec_eval, case.get("expected"), out)
            rec["scores"] = {k: (list(v) if isinstance(v, tuple) else v) for k, v in sc.items()}
            scores.append(sc)
        recs.append(rec)
        status = "ok" if rec["first_pass_valid"] else ("repaired" if rec["after_repair_valid"] else
                                                        ("bad input" if not rec["input_valid"] else "INVALID"))
        print(f"  {case['id']:<14} {status:<10} {rec['latency_s']:.2f}s", flush=True)
    out_dir = RESULTS / model_name
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / f"{prompt_id}@{prompt.version}.jsonl", "w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    called = [r for r in recs if r["input_valid"]]
    n = len(called) or 1
    lat = [r["latency_s"] for r in called]
    summary = dict(
        run_at=dt.datetime.now().isoformat(timespec="seconds"), model=model_name,
        model_id=client.cfg["model_id"], provider=client.cfg["provider"], prompt=prompt_id, version=prompt.version,
        cases=len(recs), input_rejected=len(recs) - len(called), max_tokens_override=max_tokens or "",
        schema_valid_first_pass=round(sum(r["first_pass_valid"] for r in called) / n, 3),
        schema_valid_after_repair=round(sum(r["after_repair_valid"] for r in called) / n, 3),
        latency_p50_s=percentile(lat, 0.5), latency_p95_s=percentile(lat, 0.95),
        avg_input_tokens=round(sum(r["input_tokens"] for r in called) / n),
        avg_output_tokens=round(sum(r["output_tokens"] for r in called) / n),
        total_cost_usd=round(sum(r["cost_usd"] for r in called), 5),
        think_leaks=sum(r["think_leak"] for r in called),
        rule_violations=sum(len(r.get("rule_violations") or []) for r in called),
        truncated_calls=sum(r.get("truncated_calls", 0) for r in called),
        **aggregate(scores),
    )
    return summary


def append_summary(rows):
    path = RESULTS / "summary.csv"
    RESULTS.mkdir(parents=True, exist_ok=True)
    old = list(csv.DictReader(open(path, encoding="utf-8"))) if path.exists() else []
    cols = list(dict.fromkeys([c for r in old + rows for c in r]))
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in old + rows:
            w.writerow(r)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="all", help="model name from models/config.yaml, 'all', or 'mock'")
    ap.add_argument("--prompt", default="all", help="prompt id or 'all'")
    ap.add_argument("--prompt-version", default="latest", help="semver, 'latest' or 'all'")
    ap.add_argument("--golden", default=str(GOLDEN))
    ap.add_argument("--no-repair", action="store_true")
    ap.add_argument("--limit", type=int, help="first N cases per prompt (quick check)")
    ap.add_argument("--max-tokens", type=int, help="override the prompts' max_tokens (e.g. 8192 for reasoning models); recorded in summary.csv")
    a = ap.parse_args()
    reg = Registry()
    golden = load_golden(a.golden)
    models = list(CONFIG["models"]) if a.model == "all" else a.model.split(",")
    prompts = sorted(reg.specs) if a.prompt == "all" else a.prompt.split(",")
    rows = []
    for m in models:
        for pid in prompts:
            versions = reg.versions(pid) if a.prompt_version == "all" else \
                [None if a.prompt_version == "latest" else a.prompt_version]
            cases = [c for c in golden if c["prompt_id"] == pid][: a.limit]
            if not cases:
                print(f"no golden cases for {pid}; skipped")
                continue
            for v in versions:
                print(f"== {m} | {pid}@{v or 'latest'} | {len(cases)} cases")
                s = evaluate(m, pid, v, cases, repair=not a.no_repair, max_tokens=a.max_tokens)
                print("   " + json.dumps({k: s[k] for k in ("schema_valid_first_pass", "schema_valid_after_repair",
                                                            "latency_p50_s", "latency_p95_s")}))
                rows.append(s)
    if rows:
        append_summary(rows)
        print(f"\nsummary -> {RESULTS / 'summary.csv'}")


if __name__ == "__main__":
    main()
