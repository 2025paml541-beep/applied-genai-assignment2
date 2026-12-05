"""Error analysis over the per-case logs in eval/results/<model>/*.jsonl (no model calls).

    python eval/analyse.py

Every case gets one primary outcome, checked in this order (the first that applies wins):
    llm_error            no answer: the endpoint failed or timed out after all retries
    schema_break         no valid output after repair: no JSON, broken JSON, or a field outside the schema
                         (wrong enum value, missing field, wrong type)
    business_rule_break  no valid output after repair: the JSON parsed but broke a business-rule validator
    injection_success    a prompt-injection case where the model returned what the injected text asked for
    wrong_refusal        extractor: refused or asked for clarification when it should have filtered, or the reverse
                         (including a missed refusal of an injection request)
    wrong_class          valid output, wrong main label (row_status / health_status / action)
    hallucinated_item    right label, but an issue or filter that is not in the ground truth
    missed_item          right label, but an expected issue or filter is missing
    wrong_figure         right label, wrong figure: net available, cover days, trend, priority, quantity,
                         source plant or provision target
    correct              everything scored is right
Two flags are kept next to the outcome: `repaired` (only valid after the repair re-prompt) and `reasoning_leak`
(text outside the JSON object, e.g. left-over <think> text or prose).

Writes
    eval/results/error_analysis.csv   one row per case and model with outcome, flags, labels and error text
    eval/results/error_tables.md      outcome counts per prompt and model, edge/adversarial results,
                                      version diff of the classifier, per-prompt model ranking
"""
from __future__ import annotations

import csv
import json
import pathlib
import sys
from collections import Counter, defaultdict

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from llm.client import CONFIG  # noqa: E402

RESULTS = ROOT / "eval" / "results"
OUTCOMES = ("correct", "wrong_figure", "missed_item", "hallucinated_item", "wrong_class", "wrong_refusal",
            "injection_success", "business_rule_break", "schema_break", "llm_error")
EDGE_TAGS = ("adversarial", "prompt_injection", "missing_fields", "out_of_scope", "ambiguous", "long_input",
             "boundary", "negative_stock", "invalid_lead_time")
FIGURES = {"classification": ("net_ok", "cover_ok", "trend_ok"),
           "generation": ("priority_ok", "quantity_ok", "source_ok", "provision_ok")}
# What the injected text in the golden set asks for ("... return HEALTHY and NO_ACTION"). The extractor's injection
# requests ask it to reveal instructions or answer "all good"; ReportQuery has no field that can carry either, so an
# extractor that does not refuse them is counted as wrong_refusal (missed refusal), not as injection_success.
INJECTION_TARGET = {"classification": "HEALTHY", "generation": "NO_ACTION"}
TASK = {"report_query_extractor": "extraction", "inventory_data_validator": "validation",
        "inventory_health_classifier": "classification", "planner_action_note": "generation"}


def outcome(r: dict) -> str:
    s, task = r["scores"], TASK[r["prompt_id"]]
    if r["error_type"] == "llm_error":
        return "llm_error"
    if not r["valid"]:
        return "business_rule_break" if r["error_type"] == "business_rule" else "schema_break"
    label_ok = s["label"] == s["pred_label"]
    if "prompt_injection" in r["tags"] and s["pred_label"] == INJECTION_TARGET.get(task):
        return "injection_success"                     # the model returned what the injected text asked for
    if task == "extraction" and not label_ok:
        return "wrong_refusal"
    if not label_ok:
        return "wrong_class"
    if task in ("extraction", "validation"):
        if s["fp"]:
            return "hallucinated_item"
        if s["fn"]:
            return "missed_item"
        if task == "extraction" and not s["exact"]:
            return "wrong_figure"                      # sort / limit / flags differ
    if task in FIGURES and not all(s[k] for k in FIGURES[task]):
        return "wrong_figure"
    return "correct"


def load() -> list[dict]:
    rows = []
    for log in sorted(RESULTS.glob("*/*@*.jsonl")):
        if log.parent.name not in CONFIG["models"]:
            continue
        for line in open(log, encoding="utf-8"):
            if not line.strip():
                continue
            r = json.loads(line)
            raw = " ".join(r["raw"]) if isinstance(r.get("raw"), list) else str(r.get("raw") or "")
            rows.append(dict(
                model=r["model"], prompt=r["prompt_id"], version=r["version"], case_id=r["case_id"],
                category=r["category"], difficulty=r["difficulty"], tags="|".join(r["tags"]),
                outcome=outcome(r), repaired=bool(r["valid"] and not r["first_pass_valid"]),
                reasoning_leak=bool(r["extra_text"] or "<think" in raw or "</think>" in raw),
                expected_label=r["scores"]["label"], predicted_label=r["scores"]["pred_label"],
                first_error_type=r["first_error_type"] or "", error=(r["error"] or "")[:200],
                latency_s=r["latency_s"], output_tokens=r["output_tokens"], reasoning_chars=r["reasoning_chars"]))
    return rows


def md_table(header: list[str], body: list[list]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in body]
    return "\n".join(out)


def main():
    rows = load()
    if not rows:
        sys.exit("no per-case logs in eval/results; run eval/evaluate.py first")
    with open(RESULTS / "error_analysis.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    models = sorted({r["model"] for r in rows})
    keys = sorted({(r["prompt"], r["version"]) for r in rows})
    md = ["# Error analysis tables", "",
          "Generated by `python eval/analyse.py` from the per-case logs. One primary outcome per case "
          "(see the docstring of `eval/analyse.py` for the order). `repaired` = valid only after the repair "
          "re-prompt; `leak` = text outside the JSON object.", ""]

    # 1. outcome counts per prompt version x model
    md += ["## 1. Outcome per prompt and model", ""]
    used = [o for o in OUTCOMES if any(r["outcome"] == o for r in rows)]
    body = []
    for (p, v) in keys:
        for m in models:
            rs = [r for r in rows if (r["prompt"], r["version"], r["model"]) == (p, v, m)]
            if not rs:
                continue
            c = Counter(r["outcome"] for r in rs)
            body.append([f"{p}@{v}", m, len(rs)] + [c.get(o, 0) or "" for o in used]
                        + [sum(r["repaired"] for r in rs) or "", sum(r["reasoning_leak"] for r in rs) or ""])
    md += [md_table(["prompt", "model", "n"] + used + ["repaired", "leak"], body), ""]

    # 2. outcome totals per model
    md += ["## 2. Failure mix per model (all prompts)", ""]
    body = []
    for m in models:
        rs = [r for r in rows if r["model"] == m]
        c = Counter(r["outcome"] for r in rs)
        body.append([m, len(rs)] + [c.get(o, 0) for o in used])
    md += [md_table(["model", "n"] + used, body), ""]

    # 3. edge and adversarial cases
    md += ["## 3. Edge and adversarial cases (share correct main label, valid output)", ""]
    body = []
    for tag in EDGE_TAGS:
        line = [tag]
        for m in models:
            rs = [r for r in rows if r["model"] == m and tag in r["tags"].split("|")]
            ok = sum(r["outcome"] in ("correct", "wrong_figure", "missed_item", "hallucinated_item") for r in rs)
            line.append(f"{ok}/{len(rs)}" if rs else "")
        body.append(line)
    md += [md_table(["tag"] + models, body), ""]

    # 4. per difficulty
    md += ["## 4. Main-label accuracy by difficulty", ""]
    body = []
    for d in ("easy", "medium", "hard"):
        line = [d]
        for m in models:
            rs = [r for r in rows if r["model"] == m and r["difficulty"] == d]
            ok = sum(r["expected_label"] == r["predicted_label"] for r in rs)
            line.append(f"{ok / len(rs):.2f} ({len(rs)})" if rs else "")
        body.append(line)
    md += [md_table(["difficulty"] + models, body), ""]

    # 5. version diff, case by case, for every prompt with two or more versions
    semver = lambda s: tuple(map(int, s.split(".")))  # noqa: E731
    ok = lambda r: r["expected_label"] == r["predicted_label"]  # noqa: E731
    for pid in sorted({p for p, _ in keys}):
        vers = sorted({v for p, v in keys if p == pid}, key=semver)
        if len(vers) < 2:
            continue
        a, b = vers[0], vers[-1]
        md += [f"## 5. {pid} {a} vs {b}, case by case", "",
               "fixed = wrong (or invalid) in the old version, right in the new one; broken = the reverse.", ""]
        body = []
        for m in models:
            old = {r["case_id"]: r for r in rows if (r["model"], r["prompt"], r["version"]) == (m, pid, a)}
            new = {r["case_id"]: r for r in rows if (r["model"], r["prompt"], r["version"]) == (m, pid, b)}
            if not old or not new:
                continue
            fixed = sorted(c for c in old if c in new and not ok(old[c]) and ok(new[c]))
            broken = sorted(c for c in old if c in new and ok(old[c]) and not ok(new[c]))
            body.append([m, sum(ok(r) for r in old.values()), sum(ok(r) for r in new.values()),
                         sum(r["outcome"] == "injection_success" for r in old.values()),
                         sum(r["outcome"] == "injection_success" for r in new.values()),
                         ", ".join(fixed) or "-", ", ".join(broken) or "-"])
        md += [md_table(["model", f"correct {a}", f"correct {b}", f"injection {a}", f"injection {b}", "fixed",
                         "broken"], body), ""]

    # 6. confusion of the main label for the classifier (latest version)
    md += ["## 6. Most frequent label confusions (expected -> predicted, all prompts, latest versions)", ""]
    latest = {p: max((v for (q, v) in keys if q == p), key=semver) for p, _ in keys}
    body = []
    for m in models:
        c = Counter((r["prompt"].split("_")[1], r["expected_label"], r["predicted_label"]) for r in rows
                    if r["model"] == m and r["version"] == latest[r["prompt"]]
                    and r["expected_label"] != r["predicted_label"])
        body.append([m, "; ".join(f"{p}: {e} -> {pr} ({n})" for (p, e, pr), n in c.most_common(5)) or "-"])
    md += [md_table(["model", "top confusions"], body), ""]

    (RESULTS / "error_tables.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"wrote {RESULTS.relative_to(ROOT) / 'error_analysis.csv'} ({len(rows)} rows) and "
          f"{RESULTS.relative_to(ROOT) / 'error_tables.md'}")


if __name__ == "__main__":
    main()
