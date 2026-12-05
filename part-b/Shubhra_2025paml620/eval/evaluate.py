"""Golden-set evaluation of the prompt registry on one or more models (one command, reproducible).

    python eval/evaluate.py --model gpt-oss-20b --prompt-version latest
    python eval/evaluate.py --model all --prompt-version all          # every model x every prompt version
    python eval/evaluate.py --model qwen3-1.7b --prompt inventory_health_classifier --prompt-version 1.0.0
    python eval/evaluate.py --model deepseek-r1-7b --limit 3          # smoke test: 3 cases per prompt

Fixed settings: temperature 0, seed 42, at most 1 repair re-prompt (--repairs). Responses are cached in
eval/results/cache, so a rerun reproduces the reported numbers exactly; --no-cache forces fresh model calls.

Writes
    eval/results/<model>/<prompt>@<version>.jsonl    one record per case (input id, raw reply, parsed output,
                                                     validity first pass / after repair, error type, scores,
                                                     latency, tokens)
    eval/results/summary_<model>.csv                 one row per prompt version for that model
    eval/results/summary.csv                         all models (rebuilt from the per-case logs on disk)
    eval/results/by_category.csv                     accuracy and validity per golden-set category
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

from eval.metrics import aggregate, by_category, score_case  # noqa: E402
from llm.client import CONFIG  # noqa: E402
from llm.structured import run_structured  # noqa: E402
from registry.registry import registry  # noqa: E402

RESULTS = ROOT / "eval" / "results"
GOLDEN = ROOT / "data" / "golden_set.jsonl"
DEFAULT_MODELS = ["gpt-oss-20b", "qwen3-1.7b", "deepseek-r1-7b"]


def load_cases():
    return [json.loads(line) for line in open(GOLDEN, encoding="utf-8") if line.strip()]


def targets(prompt_arg: str, version_arg: str):
    ids = sorted({r["id"] for r in registry.list()}) if prompt_arg == "all" else prompt_arg.split(",")
    for pid in ids:
        versions = registry.versions(pid)
        if version_arg == "all":
            chosen = versions
        elif version_arg == "latest":
            chosen = [registry.get(pid).version]
        else:
            chosen = [v for v in version_arg.split(",") if v in versions]
        for v in chosen:
            yield pid, v


def evaluate(model: str, pid: str, version: str, cases: list[dict], repairs: int, use_cache: bool) -> list[dict]:
    prompt = registry.get(pid, version, model)
    task = prompt.spec["task_type"]
    out_path = RESULTS / model / f"{pid}@{version}.jsonl"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    records = []
    t0 = time.time()
    with open(out_path, "w", encoding="utf-8") as f:
        for i, case in enumerate(cases, 1):
            r = run_structured(prompt, case["input"], model, case.get("context"), max_repairs=repairs,
                               use_cache=use_cache)
            r.update(case_id=case["id"], prompt_id=pid, version=version, model=model, category=case["category"],
                     difficulty=case["difficulty"], tags=case["tags"], expected=case["expected"])
            r["scores"] = score_case(task, case["expected"], r["output"], case)
            records.append(r)
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()
            mark = "ok " if r["scores"]["label"] == r["scores"]["pred_label"] else "MISS"
            print(f"  [{i:2}/{len(cases)}] {case['id']:9} {mark} valid1={int(r['first_pass_valid'])} "
                  f"valid={int(r['valid'])} {r['latency_s']:6.1f}s {r['error_type'] or ''}", flush=True)
    print(f"  {pid}@{version} on {model}: {len(cases)} cases in {time.time() - t0:.0f} s")
    return records


def summarise_all():
    """Rebuild summary.csv / summary_<model>.csv / by_category.csv from every per-case log on disk."""
    rows, cats = [], []
    for log in sorted(RESULTS.glob("*/*@*.jsonl")):
        model = log.parent.name
        if model not in CONFIG["models"]:
            continue
        recs = [json.loads(l) for l in open(log, encoding="utf-8") if l.strip()]
        if not recs:
            continue
        pid, version = log.stem.split("@")
        spec = registry.get(pid, version)
        cfg = CONFIG["models"][model]
        agg = aggregate(recs, spec.spec["task_type"], cfg["price_per_mtok"])
        rows.append(dict(prompt=pid, version=version, model=model, family=cfg["family"],
                         task_type=spec.spec["task_type"], **agg))
        for c, v in by_category(recs).items():
            cats.append(dict(prompt=pid, version=version, model=model, category=c, **v))
    if not rows:
        return []
    fields = list(dict.fromkeys(k for r in rows for k in r))
    _write(RESULTS / "summary.csv", rows, fields)
    for model in sorted({r["model"] for r in rows}):
        _write(RESULTS / f"summary_{model}.csv", [r for r in rows if r["model"] == model], fields)
    _write(RESULTS / "by_category.csv", cats, list(cats[0]))
    return rows


def _write(path, rows, fields):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="all", help=f"model key from models/config.yaml, comma list, or 'all' "
                                                     f"({', '.join(DEFAULT_MODELS)})")
    ap.add_argument("--prompt", default="all", help="prompt id, comma list, or 'all'")
    ap.add_argument("--prompt-version", default="all", help="'latest', 'all' or a semver (comma list allowed)")
    ap.add_argument("--repairs", type=int, default=1, help="max repair re-prompts per case (0 = first pass only)")
    ap.add_argument("--limit", type=int, help="only the first N cases per prompt (smoke test)")
    ap.add_argument("--no-cache", action="store_true", help="call the models again instead of reusing responses")
    a = ap.parse_args()

    models = DEFAULT_MODELS if a.model == "all" else a.model.split(",")
    cases = load_cases()
    for model in models:
        print(f"\n=== {model} ({CONFIG['models'][model]['provider']}: {CONFIG['models'][model]['api_model']})")
        for pid, version in targets(a.prompt, a.prompt_version):
            todo = [c for c in cases if c["prompt_id"] == pid][: a.limit]
            print(f"- {pid}@{version}: {len(todo)} cases")
            evaluate(model, pid, version, todo, a.repairs, not a.no_cache)
    rows = summarise_all()
    print(f"\nsummary: {RESULTS.relative_to(ROOT) / 'summary.csv'}")
    show = ("prompt", "version", "model", "n", "valid_first_pass", "valid_after_repair", "accuracy", "macro_f1",
            "exact_match", "latency_p50_s", "latency_p95_s", "tokens_in_mean", "tokens_out_mean")
    print(" | ".join(show))
    for r in rows:
        print(" | ".join(str(r.get(k, "")) for k in show))


if __name__ == "__main__":
    main()
