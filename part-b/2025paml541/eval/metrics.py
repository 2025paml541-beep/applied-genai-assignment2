"""Task metrics for the Part B evaluation.

Which fields are scored, and how, is declared per prompt in its YAML `eval` block, so each prompt gets a
metric that fits its task (assignment Part B, Task B4):

    eval:
      exact_fields: [account_id, amount]          # extraction: exact match per field -> field accuracy, micro F1
      label_fields: [category, severity]          # classification: accuracy and macro-F1 per field
      text_fields:  [summary]                     # generation: token-overlap F1 (ROUGE-1 style) vs reference

Field paths may be nested with dots ("customer.region"). Lists are compared as sets.
"""
from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict


def get_path(obj, path):
    for part in path.split("."):
        if obj is None:
            return None
        obj = obj.get(part) if isinstance(obj, dict) else getattr(obj, part, None)
    return obj


def norm(v):
    if isinstance(v, str):
        return re.sub(r"\s+", " ", v.strip().lower())
    if isinstance(v, list):
        return frozenset(norm(x) for x in v)
    if isinstance(v, float):
        return round(v, 4)
    return v


def tokens(s):
    return re.findall(r"[a-z0-9]+", (s or "").lower())


def token_f1(pred: str, ref: str) -> float:
    p, r = Counter(tokens(pred)), Counter(tokens(ref))
    if not p and not r:
        return 1.0
    overlap = sum((p & r).values())
    if not overlap:
        return 0.0
    prec, rec = overlap / sum(p.values()), overlap / sum(r.values())
    return 2 * prec * rec / (prec + rec)


def macro_f1(pairs):
    """pairs: list of (gold, pred). Macro-F1 over the gold label set."""
    labels = {g for g, _ in pairs}
    f1s = []
    for lab in labels:
        tp = sum(1 for g, p in pairs if g == lab and p == lab)
        fp = sum(1 for g, p in pairs if g != lab and p == lab)
        fn = sum(1 for g, p in pairs if g == lab and p != lab)
        f1s.append(0.0 if tp == 0 else 2 * tp / (2 * tp + fp + fn))
    return sum(f1s) / len(f1s) if f1s else None


def score_case(spec_eval: dict, expected: dict | None, output: dict | None) -> dict:
    """Per-case scores. output=None means no valid output (counts as wrong)."""
    out = {}
    if not expected:
        return out
    for f in spec_eval.get("exact_fields", []):
        out[f"exact:{f}"] = int(output is not None and norm(get_path(output, f)) == norm(get_path(expected, f)))
    for f in spec_eval.get("label_fields", []):
        out[f"label:{f}"] = (norm(get_path(expected, f)), norm(get_path(output, f)) if output else None)
    for f in spec_eval.get("text_fields", []):
        out[f"text:{f}"] = token_f1(str(get_path(output, f) or "") if output else "", str(get_path(expected, f) or ""))
    return out


def aggregate(case_scores: list[dict]) -> dict:
    """Combine per-case scores into the summary metrics."""
    res, exact, labels, texts = {}, defaultdict(list), defaultdict(list), defaultdict(list)
    for s in case_scores:
        for k, v in s.items():
            kind, f = k.split(":", 1)
            {"exact": exact, "label": labels, "text": texts}[kind][f].append(v)
    for f, vals in exact.items():
        res[f"field_acc:{f}"] = round(sum(vals) / len(vals), 3)
    if exact:
        allv = [v for vals in exact.values() for v in vals]
        res["field_micro_f1"] = round(sum(allv) / len(allv), 3)     # = micro accuracy when every field is present
    for f, pairs in labels.items():
        res[f"accuracy:{f}"] = round(sum(1 for g, p in pairs if g == p) / len(pairs), 3)
        res[f"macro_f1:{f}"] = round(macro_f1(pairs), 3)
    for f, vals in texts.items():
        res[f"token_f1:{f}"] = round(statistics.mean(vals), 3)
    return res


def percentile(values, q):
    if not values:
        return None
    v = sorted(values)
    k = (len(v) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return round(v[lo] + (v[hi] - v[lo]) * (k - lo), 3)
