"""Build data/golden_set.jsonl from the author's cases in data/golden_cases.yaml, checking every label.

    python data/build_gold.py                     # build; stops on any check failure
    python data/build_gold.py --cases data/case_example.yaml --out <file>   # build another case file

For each case the author writes the ServiceNow request (input), the expected extraction (expected.request) and the
expected policy outcome (expected.violations, expected.route, expected.risk_level). This script:
  1. validates the input and the expected request against the Pydantic schemas;
  2. recomputes violations, route and risk with the reference rule engine (eval/reference_rules.py) and stops if they
     differ from the author's labels, unless the case records why in `engine_disagreement` (the author's label wins);
  3. expands the labels into complete expected outputs for all four prompts (PolicyReport, RoutingDecision and, for
     ready_to_provision / platform_review, the ProvisioningPlan) and validates each against its output schema,
     including the input-dependent business-rule validators.
"""
from __future__ import annotations

import argparse
import collections
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "eval"))

import yaml  # noqa: E402

import reference_rules as RR  # noqa: E402
from schemas.common import Route  # noqa: E402
from schemas.extractor import ExtractorInput, OnboardingRequest  # noqa: E402
from schemas.plan import ProvisioningPlan  # noqa: E402
from schemas.router import RoutingDecision  # noqa: E402
from schemas.validator import PlatformSnapshot, PolicyReport  # noqa: E402

CATEGORIES = {"clean", "review", "incomplete", "conflict", "policy", "access", "network", "sizing", "naming",
              "out_of_scope", "injection", "ambiguous", "long_input"}
DIFFICULTY = {"easy", "medium", "hard"}


def build_case(case: dict, default_snapshot: dict) -> tuple[dict, list[str]]:
    problems = []
    cid = case["id"]
    if case.get("category") not in CATEGORIES:
        problems.append(f"category must be one of {sorted(CATEGORIES)}")
    if case.get("difficulty") not in DIFFICULTY:
        problems.append(f"difficulty must be one of {sorted(DIFFICULTY)}")
    inp = ExtractorInput.model_validate(case["input"])
    snap = PlatformSnapshot.model_validate(case.get("snapshot") or default_snapshot)
    exp = case["expected"]
    req = OnboardingRequest.model_validate(exp["request"])

    # ---- author labels vs reference engine ------------------------------------------------------------------
    author_v = sorted((tuple(v) for v in exp.get("violations", [])), key=lambda v: (int(v[0][1:]), v[1]))
    engine_v = RR.violations(req, snap)
    author_route = Route(exp["route"])
    engine_route = RR.route(engine_v)
    engine_risk = RR.risk(author_route, author_v, req)
    diffs = []
    if set(author_v) != set(engine_v):
        diffs.append(f"violations: author-only {sorted(set(author_v) - set(engine_v))}, "
                     f"engine-only {sorted(set(engine_v) - set(author_v))}")
    if author_route is not engine_route:
        diffs.append(f"route: author {author_route.value}, engine {engine_route.value}")
    if exp["risk_level"] != engine_risk:
        diffs.append(f"risk_level: author {exp['risk_level']}, engine {engine_risk}")
    if diffs and not case.get("engine_disagreement"):
        problems += diffs
    note = case.get("engine_disagreement") if diffs else None

    # ---- expected outputs for each prompt (author labels win) -------------------------------------------------
    report = {"violations": [{"rule_id": r, "field": f, "severity": s,
                              "message": f"Expected {s} violation of {r} on {f}.", "fix": f"Resolve {r}."}
                             for r, f, s in author_v],
              "verdict": RR.verdict(author_v),
              "summary": f"{RR.verdict(author_v)}: " + (", ".join(f"{r}/{f}" for r, f, _ in author_v) or "no violations")}
    decision = {"route": author_route.value, "risk_level": exp["risk_level"],
                "approvers": RR.APPROVERS[author_route],
                "triggered_rules": sorted({r for r, _, _ in author_v}, key=lambda r: int(r[1:])),
                "reason": f"Routed to {author_route.value} by " + (", ".join(sorted({r for r, _, _ in author_v},
                                                                                  key=lambda r: int(r[1:]))) or "no violations") + "."}
    plan = RR.plan(req, author_route, author_v)
    try:
        PolicyReport.model_validate(report, context={"input": {"request": req, "snapshot": snap}})
        RoutingDecision.model_validate(decision, context={"input": {"request": req, "report": report}})
        if plan is not None:
            ProvisioningPlan.model_validate(plan)
    except Exception as e:  # noqa: BLE001
        problems.append(f"expected output fails its schema: {str(e).splitlines()[0]} | {e}")

    row = {"id": cid, "category": case["category"], "difficulty": case["difficulty"],
           "adversarial": bool(case.get("adversarial", False)), "scenario": case.get("scenario", ""),
           "snapshot": snap.model_dump(mode="json"), "input": inp.model_dump(mode="json"),
           "expected": {"request": req.model_dump(mode="json"), "report": report, "decision": decision, "plan": plan},
           "check": {"engine_agrees": not diffs, "engine_disagreement": note}}
    return row, [f"{cid}: {p}" for p in problems]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=str(ROOT / "data" / "golden_cases.yaml"))
    ap.add_argument("--out", default=str(ROOT / "data" / "golden_set.jsonl"))
    args = ap.parse_args()
    doc = yaml.safe_load(pathlib.Path(args.cases).read_text(encoding="utf-8"))
    cases = doc.get("cases") or []
    rows, problems = [], []
    ids = collections.Counter(c["id"] for c in cases)
    problems += [f"duplicate id {i}" for i, n in ids.items() if n > 1]
    for c in cases:
        try:
            row, p = build_case(c, doc["default_snapshot"])
            rows.append(row)
            problems += p
        except Exception as e:  # noqa: BLE001
            problems.append(f"{c.get('id')}: {type(e).__name__}: {str(e)[:300]}")
    if problems:
        print("Golden set NOT built:\n  " + "\n  ".join(problems))
        sys.exit(1)
    pathlib.Path(args.out).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    cat = collections.Counter(r["category"] for r in rows)
    dif = collections.Counter(r["difficulty"] for r in rows)
    routes = collections.Counter(r["expected"]["decision"]["route"] for r in rows)
    print(f"Built {len(rows)} cases -> {args.out}")
    print(f"  adversarial/edge: {sum(r['adversarial'] for r in rows)}; with a plan (P4): "
          f"{sum(r['expected']['plan'] is not None for r in rows)}; engine disagreements documented: "
          f"{sum(not r['check']['engine_agrees'] for r in rows)}")
    print(f"  categories: {dict(cat)}\n  difficulty: {dict(dif)}\n  routes: {dict(routes)}")


if __name__ == "__main__":
    main()
