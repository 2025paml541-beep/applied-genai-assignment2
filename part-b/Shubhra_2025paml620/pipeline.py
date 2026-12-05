"""The 4-prompt workflow end to end, on the synthetic report (the 25 golden-set rows).

    python pipeline.py "A-class stock-outs in PL20 with daily usage" --model qwen3-1.7b
    python pipeline.py "Dead stock in PL10" --model gpt-oss-20b --max-rows 5

1. report_query_extractor turns the request into filters (or refuses it).
2. The report is filtered on system, plant, material, ABC and FMR.
3. For each row: inventory_data_validator -> inventory_health_classifier -> planner_action_note
   (the classifier's validated output is the action prompt's input). Health-status filters apply after step 3.
Each step's output is validated against its Pydantic schema before it is passed on; an invalid output stops that row.
"""
from __future__ import annotations

import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from data.build_golden_set import ROWS  # noqa: E402
from llm.structured import run_structured  # noqa: E402
from registry.registry import registry  # noqa: E402


def step(prompt_id, data, model, context=None):
    p = registry.get(prompt_id, model=model)
    r = run_structured(p, data, model, context)
    status = "ok" if r["first_pass_valid"] else ("repaired" if r["valid"] else f"FAILED ({r['error_type']})")
    print(f"    {p.key:36} {status:10} {r['latency_s']:6.1f}s  in {r['input_tokens']} / out {r['output_tokens']} tok")
    return r["output"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("request")
    ap.add_argument("--model", default="qwen3-1.7b")
    ap.add_argument("--system", default="S4P", help="default system when the request names none")
    ap.add_argument("--max-rows", type=int, default=3)
    a = ap.parse_args()

    print(f"Request: {a.request}\n1. Extract filters")
    q = step("report_query_extractor", {"request": a.request, "default_system": a.system}, a.model)
    if q is None:
        return print("Could not parse the request.")
    if not q["in_scope"]:
        return print(f"Refused: {q['refusal_reason']}")
    if q["needs_clarification"]:
        print(f"Question for the planner: {q['clarification_question']}")
    print("   filters:", {k: v for k, v in q.items() if v and k not in ("in_scope",)})

    rows = [(r, alts) for _, r, alts, _, _ in ROWS
            if (not q["systems"] or r["system"] in q["systems"]) and (not q["plants"] or r["plant"] in q["plants"])
            and (not q["materials"] or r["material"] in q["materials"])
            and (not q["abc_classes"] or r["abc"] in q["abc_classes"])
            and (not q["fmr_classes"] or r["fmr"] in q["fmr_classes"])]
    print(f"2. Report rows matching: {len(rows)} (processing up to {a.max_rows})")

    log = []
    for row, alts in rows[: a.max_rows]:
        print(f"3. {row['material']} / {row['plant']}")
        v = step("inventory_data_validator", {"row": row}, a.model, {"row": row})
        c = step("inventory_health_classifier", {"row": row}, a.model, {"row": row})
        if c is None:
            continue
        if q["health_statuses"] and c["health_status"] not in q["health_statuses"]:
            print(f"    skipped: {c['health_status']} is not in the requested statuses")
            continue
        handoff = {k: c[k] for k in ("health_status", "net_available", "stock_cover_days", "demand_trend")}
        act = step("planner_action_note", {"row": row, "classification": handoff, "alternative_plants": alts},
                   a.model, {"row": row, "classification": handoff})
        log.append((row, v, c, act))

    print("\nException log")
    for row, v, c, act in log:
        issues = ", ".join(i["rule_id"] for i in v["issues"]) if v else "?"
        print(f"- {row['material']} {row['plant']}: {c['health_status']}; data: {v['row_status'] if v else '?'} "
              f"{('(' + issues + ')') if issues else ''}")
        if act:
            print(f"  {act['priority']:6} {act['action']}: {act['planner_note']}")


if __name__ == "__main__":
    main()
