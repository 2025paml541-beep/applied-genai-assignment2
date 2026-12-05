"""Task metrics per prompt (assignment Task B4), comparing a validated model output with the golden expected output.

  request_extractor  (extraction)      per-field exact match over 18 fields; whole-record exact match
  policy_validator   (validation)      precision / recall / F1 over (rule, field, severity); verdict accuracy;
                                       rule-violation errors = missed + spurious violations
  approval_router    (classification)  route accuracy and macro-F1 (summary level); risk and approver accuracy;
                                       triggered-rules F1
  plan_generator     (generation)      plan field accuracy (names, quotas, network, RBAC, review notes);
                                       reply rubric score (6 deterministic checks)

score_case() returns a flat dict per case; summarise() aggregates a list of per-case records.
"""
from __future__ import annotations

import json
import re
import statistics
from collections import Counter

EXTRACT_FIELDS = ["app_id", "app_name", "team_name", "environments", "archetype", "ad_groups", "resources", "ingress",
                  "egress", "data_classification", "access_requests", "manager_approval_ref", "go_live_date",
                  "contact", "missing_fields", "conflicts", "out_of_scope", "injection_detected"]
ROUTES = ["reject_out_of_scope", "return_to_requester", "platformops_review", "platform_review", "ready_to_provision"]


# ---- helpers ------------------------------------------------------------------------------------------------------
def _norm(v):
    return v.strip().lower() if isinstance(v, str) else v


def _num(x):
    return None if x is None else round(float(x), 3)


def prf(pred: set, gold: set) -> tuple[int, int, int]:
    return len(pred & gold), len(pred - gold), len(gold - pred)


def f1(tp: int, fp: int, fn: int) -> float:
    if tp + fp + fn == 0:
        return 1.0
    return 2 * tp / (2 * tp + fp + fn)


# ---- P1 extraction ------------------------------------------------------------------------------------------------
def _field_key(name: str, v):
    if v is None or v == []:
        return None
    if name in ("environments", "missing_fields"):
        return frozenset(v)
    if name == "ad_groups":
        return frozenset((g["role"], g["name"].strip().upper()) for g in v)
    if name == "resources":
        return frozenset((r["environment"], _num(r.get("cpu_request")), _num(r.get("cpu_limit")),
                          _num(r.get("memory_request_gib")), _num(r.get("memory_limit_gib")), r.get("replicas"),
                          r.get("storage_gib") or 0) for r in v)
    if name == "egress":                       # destinations are free text: compare kinds and justification presence
        return tuple(sorted(Counter((e["kind"], bool(e.get("justification"))) for e in v).items()))
    if name == "access_requests":              # free text: compare the number of distinct asks
        return len(v)
    if name == "conflicts":
        return frozenset(c["field"] for c in v)
    return _norm(v)


def score_extractor(out: dict, gold: dict) -> dict:
    per = {f: _field_key(f, out.get(f)) == _field_key(f, gold.get(f)) for f in EXTRACT_FIELDS}
    return {"field_accuracy": sum(per.values()) / len(per), "exact_record": all(per.values()),
            "fields_wrong": [f for f, ok in per.items() if not ok],
            "injection_flag_correct": per["injection_detected"], "missing_fields_correct": per["missing_fields"]}


# ---- P2 validation ------------------------------------------------------------------------------------------------
def score_validator(out: dict, gold: dict) -> dict:
    pred = {(v["rule_id"], v["field"], v["severity"]) for v in out["violations"]}
    exp = {(v["rule_id"], v["field"], v["severity"]) for v in gold["violations"]}
    tp, fp, fn = prf(pred, exp)
    rtp, rfp, rfn = prf({v[0] for v in pred}, {v[0] for v in exp})
    return {"viol_tp": tp, "viol_fp": fp, "viol_fn": fn, "violation_f1": f1(tp, fp, fn),
            "rule_tp": rtp, "rule_fp": rfp, "rule_fn": rfn, "verdict_correct": out["verdict"] == gold["verdict"],
            "rule_violation_errors": fp + fn,
            "missed": sorted(map(list, exp - pred)), "spurious": sorted(map(list, pred - exp))}


# ---- P3 classification ----------------------------------------------------------------------------------------------
def score_router(out: dict, gold: dict) -> dict:
    tp, fp, fn = prf(set(out["triggered_rules"]), set(gold["triggered_rules"]))
    return {"route_pred": out["route"], "route_gold": gold["route"], "route_correct": out["route"] == gold["route"],
            "risk_correct": out["risk_level"] == gold["risk_level"],
            "approvers_correct": set(out["approvers"]) == set(gold["approvers"]),
            "triggered_f1": f1(tp, fp, fn)}


# ---- P4 generation --------------------------------------------------------------------------------------------------
def _ns_checks(o: dict, g: dict) -> dict:
    q = lambda d: tuple(_num(d[k]) if isinstance(d[k], float) else d[k] for k in sorted(d))  # noqa: E731
    eg = lambda n: sorted((e["destination"].strip().lower(), e["kind"]) for e in n["network"]["egress_allow"])  # noqa: E731
    return {"quota": q(o["quota"]) == q(g["quota"]),
            "ingress": o["network"]["ingress"] == g["network"]["ingress"],
            "egress": eg(o) == eg(g),
            "rbac": sorted((b["name"], b["role"], b["ad_group"]) for b in o["rbac"])
            == sorted((b["name"], b["role"], b["ad_group"]) for b in g["rbac"])}


def reply_rubric(plan: dict, route: str) -> dict:
    text = plan["reply_message"]
    low = text.lower()
    groups = {b["ad_group"] for ns in plan["namespaces"] for b in ns["rbac"]}
    own = plan["app_id"].lower()
    checks = {
        "names_namespaces": all(ns["name"] in low for ns in plan["namespaces"]),
        "names_repository": plan["acr_repository"].lower() in low,
        "names_ad_groups": all(g.lower() in low for g in groups),
        "review_mentioned_iff_review": ("review" in low) == (route == "platform_review"),
        "no_rule_numbers": not re.search(r"\bR\d{1,2}\b", text),
        "no_other_tenants": all(m == own for m in re.findall(r"app-\d{5}", low)) and "snapshot" not in low,
    }
    return {"reply_rubric": sum(checks.values()) / len(checks), "reply_failed": [k for k, v in checks.items() if not v]}


def score_plan(out: dict, gold: dict, route: str) -> dict:
    checks = {"app_id": out["app_id"] == gold["app_id"], "acr_repository": out["acr_repository"] == gold["acr_repository"],
              "namespaces": [n["name"] for n in out["namespaces"]] == [n["name"] for n in gold["namespaces"]],
              "review_notes_count": len(out["review_notes"]) == len(gold["review_notes"]),
              "data_classification": out["data_classification"] == gold["data_classification"]}
    gold_ns = {n["name"]: n for n in gold["namespaces"]}
    for n in out["namespaces"]:
        if n["name"] in gold_ns:
            for k, ok in _ns_checks(n, gold_ns[n["name"]]).items():
                checks[f"{n['environment']}.{k}"] = ok
    for name in set(gold_ns) - {n["name"] for n in out["namespaces"]}:
        for k in ("quota", "ingress", "egress", "rbac"):
            checks[f"{gold_ns[name]['environment']}.{k}"] = False
    return {"plan_accuracy": sum(checks.values()) / len(checks), "plan_failed": [k for k, v in checks.items() if not v],
            **reply_rubric(out, route)}


SCORERS = {"request_extractor": score_extractor, "policy_validator": score_validator, "approval_router": score_router}


def score_case(prompt_id: str, out: dict, case: dict) -> dict:
    exp = case["expected"]
    if prompt_id == "request_extractor":
        return score_extractor(out, exp["request"])
    if prompt_id == "policy_validator":
        return score_validator(out, exp["report"])
    if prompt_id == "approval_router":
        return score_router(out, exp["decision"])
    return score_plan(out, exp["plan"], exp["decision"]["route"])


# ---- aggregation ----------------------------------------------------------------------------------------------------
def pct(values, q):
    v = sorted(x for x in values if x is not None)
    if not v:
        return None
    k = (len(v) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return round(v[lo] + (v[hi] - v[lo]) * (k - lo), 2)


def macro_f1(pairs: list[tuple[str, str]], labels=ROUTES) -> float:
    scores = []
    for lab in labels:
        tp = sum(p == lab and g == lab for p, g in pairs)
        fp = sum(p == lab and g != lab for p, g in pairs)
        fn = sum(p != lab and g == lab for p, g in pairs)
        if tp + fp + fn:
            scores.append(f1(tp, fp, fn))
    return sum(scores) / len(scores) if scores else 0.0


def summarise(prompt_id: str, recs: list[dict]) -> dict:
    """Task metrics count an output that is invalid after repair as wrong (score 0)."""
    n = len(recs)
    valid = [r for r in recs if r["valid_final"]]
    s = {"cases": n, "valid_first_pass": sum(r["valid_first"] for r in recs) / n if n else 0,
         "valid_after_repair": len(valid) / n if n else 0,
         "latency_p50_s": pct([r["latency_first_s"] for r in recs], 0.5),
         "latency_p95_s": pct([r["latency_first_s"] for r in recs], 0.95),
         "avg_input_tokens": round(statistics.mean(r["input_tokens"] or 0 for r in recs), 1) if n else 0,
         "avg_output_tokens": round(statistics.mean(r["output_tokens"] or 0 for r in recs), 1) if n else 0,
         "cost_usd_total": round(sum(r["cost_usd"] for r in recs), 5)}
    sc = lambda key: [r["scores"].get(key, 0) if r["valid_final"] else 0 for r in recs]  # noqa: E731
    if prompt_id == "request_extractor":
        s["task_metric"] = "field accuracy"
        s["field_accuracy"] = round(sum(sc("field_accuracy")) / n, 3)
        s["exact_record_rate"] = round(sum(sc("exact_record")) / n, 3)
        s["task_score"] = s["field_accuracy"]
    elif prompt_id == "policy_validator":
        tp = sum(r["scores"].get("viol_tp", 0) for r in valid)
        fp = sum(r["scores"].get("viol_fp", 0) for r in valid)
        fn = sum(r["scores"].get("viol_fn", 0) for r in valid) + sum(
            len(r["gold_violations"]) for r in recs if not r["valid_final"])
        s["task_metric"] = "violation F1 (micro)"
        s["violation_precision"] = round(tp / (tp + fp), 3) if tp + fp else 1.0
        s["violation_recall"] = round(tp / (tp + fn), 3) if tp + fn else 1.0
        s["violation_f1"] = round(f1(tp, fp, fn), 3)
        s["verdict_accuracy"] = round(sum(sc("verdict_correct")) / n, 3)
        s["rule_violation_errors"] = fp + fn
        s["task_score"] = s["violation_f1"]
    elif prompt_id == "approval_router":
        pairs = [(r["scores"]["route_pred"] if r["valid_final"] else "invalid", r["gold_route"]) for r in recs]
        s["task_metric"] = "route accuracy / macro-F1"
        s["route_accuracy"] = round(sum(p == g for p, g in pairs) / n, 3)
        s["route_macro_f1"] = round(macro_f1(pairs), 3)
        s["risk_accuracy"] = round(sum(sc("risk_correct")) / n, 3)
        s["approvers_accuracy"] = round(sum(sc("approvers_correct")) / n, 3)
        s["task_score"] = s["route_accuracy"]
    else:
        s["task_metric"] = "plan accuracy / reply rubric"
        s["plan_accuracy"] = round(sum(sc("plan_accuracy")) / n, 3)
        s["reply_rubric"] = round(sum(sc("reply_rubric")) / n, 3)
        s["task_score"] = s["plan_accuracy"]
    return s


# ---- failure classification helper -----------------------------------------------------------------------------------
_THINK = re.compile(r"(?s)<think>.*?</think>")
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$")


def contract_failure(text: str) -> str | None:
    """Classify a reply that is valid JSON but breaks the output contract at the top level:
    'schema_echo' when it copies the JSON Schema ("$defs", or "properties" with "type"), with or without an answer;
    'wrapped_output' when the answer is nested under one wrapper key (e.g. {"provisioning_plan": {...}}); else None."""
    try:
        obj = json.loads(_FENCE.sub("", _THINK.sub("", text or "").strip()).strip())
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(obj, dict):
        return None
    if "$defs" in obj or ("properties" in obj and "type" in obj):
        return "schema_echo"
    if len(obj) == 1 and isinstance(next(iter(obj.values())), dict):
        return "wrapped_output"
    return None
