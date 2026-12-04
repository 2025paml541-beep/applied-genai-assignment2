"""Task metrics per prompt type, plus validity, latency, token and cost aggregates.

Per case (score_case):
    extraction      field accuracy per filter (lists compared as sets), exact match of all filters, item-level
                    TP/FP/FN over list filters (micro F1), refusal correctness
    validation      row_status correct, (rule_id, field) TP/FP/FN (micro precision/recall/F1), exact issue set
    classification  health_status correct; net_available, stock_cover_days within tolerance; demand_trend correct
    generation      action, priority, quantity (+-1 unit), source_plant, provision target correct; planner-note
                    rubric (names the plant, states the quantity, names the action, figures quoted)
A case whose output is invalid after repair scores 0 on every task field (the planner gets nothing usable).

Aggregate (aggregate): schema validity first pass / after repair, error categories, business-rule violations,
the task metrics above (accuracy and macro-F1 of the main label), latency p50/p95, mean tokens, cost estimate.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from statistics import mean, median

LIST_FIELDS = ("systems", "plants", "materials", "abc_classes", "fmr_classes", "health_statuses", "columns")
SCALAR_FIELDS = ("in_scope", "refusal_reason", "sort_by", "sort_desc", "limit", "needs_clarification")
MAIN_LABEL = {"extraction": "category", "validation": "row_status", "classification": "health_status",
              "generation": "action"}


def _close(a, b, abs_tol, rel_tol=0.01):
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) <= max(abs_tol, rel_tol * abs(float(b)))


def _extract_category(o):
    if o is None:
        return "INVALID"
    return "refused" if not o["in_scope"] else ("clarify" if o["needs_clarification"] else "filter")


def score_case(task_type: str, expected: dict, pred: dict | None, case: dict) -> dict:
    s: dict = {}
    if task_type == "extraction":
        tp = fp = fn = 0
        for f in LIST_FIELDS:
            e, p = set(expected[f]), set(pred[f]) if pred else set()
            s[f"f_{f}"] = e == p if pred else False
            tp, fp, fn = tp + len(e & p), fp + len(p - e), fn + len(e - p)
        for f in SCALAR_FIELDS:
            s[f"f_{f}"] = bool(pred) and pred[f] == expected[f]
        s.update(tp=tp, fp=fp, fn=fn, exact=all(v for k, v in s.items() if k.startswith("f_")),
                 label=_extract_category(expected), pred_label=_extract_category(pred))
    elif task_type == "validation":
        e = {(i["rule_id"], i["field"]) for i in expected["issues"]}
        p = {(i["rule_id"], i["field"]) for i in pred["issues"]} if pred else set()
        s.update(tp=len(e & p), fp=len(p - e), fn=len(e - p), exact=bool(pred) and e == p,
                 label=expected["row_status"], pred_label=pred["row_status"] if pred else "INVALID")
        s["status_ok"] = s["label"] == s["pred_label"]
    elif task_type == "classification":
        s.update(label=expected["health_status"], pred_label=pred["health_status"] if pred else "INVALID")
        s["status_ok"] = s["label"] == s["pred_label"]
        s["net_ok"] = bool(pred) and _close(pred["net_available"], expected["net_available"], 0.5)
        s["cover_ok"] = bool(pred) and _close(pred["stock_cover_days"], expected["stock_cover_days"], 0.15)
        s["trend_ok"] = bool(pred) and pred["demand_trend"] == expected["demand_trend"]
        s["exact"] = s["status_ok"] and s["net_ok"] and s["cover_ok"] and s["trend_ok"]
    elif task_type == "generation":
        s.update(label=expected["action"], pred_label=pred["action"] if pred else "INVALID")
        s["action_ok"] = s["label"] == s["pred_label"]
        s["priority_ok"] = bool(pred) and pred["priority"] == expected["priority"]
        s["quantity_ok"] = bool(pred) and _close(pred["quantity"], expected["quantity"], 1.0, 0.0)
        s["source_ok"] = bool(pred) and pred["source_plant"] == expected["source_plant"]
        s["provision_ok"] = bool(pred) and pred["provision_target_pct"] == expected["provision_target_pct"]
        s["exact"] = all(s[k] for k in ("action_ok", "priority_ok", "quantity_ok", "source_ok", "provision_ok"))
        s["note_rubric"] = note_rubric(pred, case) if pred else 0.0
    return s


def note_rubric(pred: dict, case: dict) -> float:
    """Four checks on the planner note (the material number is already enforced by the schema validator)."""
    note, row = pred["planner_note"], case["input"]["row"]
    words = pred["action"].lower().split("_")
    checks = [
        row["plant"] in note,
        pred["quantity"] is None or bool(re.search(rf"\b{int(round(pred['quantity']))}\b", note)),
        any(w in note.lower() for w in words if len(w) > 2) or pred["action"] in note,
        bool(re.search(r"\d", note.replace(row["material"], "").replace(row["plant"], ""))),
    ]
    return sum(checks) / len(checks)


def macro_f1(labels: list[str], preds: list[str]) -> float:
    classes = sorted(set(labels))
    f1s = []
    for c in classes:
        tp = sum(l == c and p == c for l, p in zip(labels, preds))
        fp = sum(l != c and p == c for l, p in zip(labels, preds))
        fn = sum(l == c and p != c for l, p in zip(labels, preds))
        f1s.append(0.0 if tp == 0 else 2 * tp / (2 * tp + fp + fn))
    return sum(f1s) / len(f1s) if f1s else 0.0


def p95(xs):
    xs = sorted(xs)
    if not xs:
        return None
    k = 0.95 * (len(xs) - 1)
    lo, hi = math.floor(k), math.ceil(k)
    return xs[lo] + (k - lo) * (xs[hi] - xs[lo])


def _prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else (1.0 if fn == 0 else 0.0)
    r = tp / (tp + fn) if tp + fn else 1.0
    return p, r, (2 * p * r / (p + r) if p + r else 0.0)


def aggregate(records: list[dict], task_type: str, price: dict) -> dict:
    n = len(records)
    sc = [r["scores"] for r in records]
    lat = [r["latency_s"] for r in records if r["error_type"] != "llm_error"]
    tin = [r["input_tokens"] for r in records]
    tout = [r["output_tokens"] for r in records]
    first = Counter(r["first_error_type"] for r in records if not r["first_pass_valid"])
    out = dict(n=n,
               valid_first_pass=round(sum(r["first_pass_valid"] for r in records) / n, 3),
               valid_after_repair=round(sum(r["valid"] for r in records) / n, 3),
               repaired=sum(r["valid"] and not r["first_pass_valid"] for r in records),
               err_no_json=first.get("no_json", 0), err_invalid_json=first.get("invalid_json", 0),
               err_schema=first.get("schema", 0), err_business_rule=first.get("business_rule", 0),
               err_llm=first.get("llm_error", 0),
               extra_text=sum(r["extra_text"] for r in records),
               accuracy=round(sum(s["label"] == s["pred_label"] for s in sc) / n, 3),
               macro_f1=round(macro_f1([s["label"] for s in sc], [s["pred_label"] for s in sc]), 3),
               exact_match=round(sum(s["exact"] for s in sc) / n, 3))
    if task_type in ("extraction", "validation"):
        p, rcl, f1 = _prf(sum(s["tp"] for s in sc), sum(s["fp"] for s in sc), sum(s["fn"] for s in sc))
        out.update(item_precision=round(p, 3), item_recall=round(rcl, 3), item_f1=round(f1, 3))
    if task_type == "extraction":
        out["field_accuracy"] = round(mean(mean(v for k, v in s.items() if k.startswith("f_")) for s in sc), 3)
    if task_type == "classification":
        for k in ("net_ok", "cover_ok", "trend_ok"):
            out[k.replace("_ok", "_acc")] = round(sum(s[k] for s in sc) / n, 3)
    if task_type == "generation":
        for k in ("priority_ok", "quantity_ok", "source_ok"):
            out[k.replace("_ok", "_acc")] = round(sum(s[k] for s in sc) / n, 3)
        out["note_rubric"] = round(mean(s["note_rubric"] for s in sc), 3)
    out.update(latency_p50_s=round(median(lat), 2) if lat else None,
               latency_p95_s=round(p95(lat), 2) if lat else None,
               tokens_in_mean=round(mean(tin)), tokens_out_mean=round(mean(tout)),
               cost_usd_per_1k_cases=round(1000 * (mean(tin) * price["input"] + mean(tout) * price["output"]) / 1e6,
                                           3))
    return out


def by_category(records: list[dict]) -> dict:
    """Error analysis: accuracy of the main label and validity per golden-set category."""
    groups = defaultdict(list)
    for r in records:
        groups[r["category"]].append(r)
    return {c: dict(n=len(rs), accuracy=round(sum(r["scores"]["label"] == r["scores"]["pred_label"] for r in rs)
                                             / len(rs), 3),
                    valid=round(sum(r["valid"] for r in rs) / len(rs), 3)) for c, rs in sorted(groups.items())}
