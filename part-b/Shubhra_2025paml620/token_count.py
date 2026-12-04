"""Proves the registry size requirement: >= 4,000 tokens in total and no prompt below 500 tokens.

    python token_count.py              # table per prompt version + totals, writes eval/results/token_counts.csv

Counted with the Qwen tokenizer (Qwen2.5 / Qwen3 share the same 151k-token vocabulary), on the fully rendered
prompt (system message + instructions + business rules + few-shot examples + output JSON schema) with the case
input replaced by a placeholder, so only the prompt itself is counted, not the data it is applied to.
Model variant: none (default params); a variant adds at most one short extra instruction.
"""
from __future__ import annotations

import csv
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from registry.registry import registry  # noqa: E402

TOKENIZER_REPO = "Qwen/Qwen2.5-7B-Instruct"


def load_tokenizer():
    from tokenizers import Tokenizer
    cache = pathlib.Path.home() / ".cache" / "huggingface" / "hub" / f"models--{TOKENIZER_REPO.replace('/', '--')}"
    local = sorted(cache.glob("snapshots/*/tokenizer.json"))
    if local:
        return Tokenizer.from_file(str(local[-1]))
    return Tokenizer.from_pretrained(TOKENIZER_REPO)          # downloads ~7 MB once


def count_all():
    tok = load_tokenizer()
    rows = []
    for entry in registry.list():
        p = registry.get(entry["id"], entry["version"])
        messages = p.render(None)
        parts = {"system": messages[0]["content"], "user": messages[-1]["content"]}
        schema = p.output_json_schema()
        rows.append(dict(id=p.id, version=p.version, task_type=entry["task_type"],
                         system_tokens=len(tok.encode(parts["system"]).ids),
                         user_tokens=len(tok.encode(parts["user"]).ids),
                         schema_tokens=len(tok.encode(schema).ids),
                         few_shots=len(p.spec.get("few_shots", [])),
                         total_tokens=sum(len(tok.encode(m["content"]).ids) for m in messages)))
    return rows


def main():
    rows = count_all()
    latest = {r["id"]: r for r in rows}                       # list() is sorted by version, so the last one wins
    out = ROOT / "eval" / "results"
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "token_counts.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    print(f"Tokenizer: {TOKENIZER_REPO} (Qwen vocabulary)\n")
    print(f"{'prompt':32} {'version':8} {'type':15} {'system':>7} {'user':>7} {'schema':>7} {'shots':>5} {'TOTAL':>7}")
    for r in rows:
        print(f"{r['id']:32} {r['version']:8} {r['task_type']:15} {r['system_tokens']:7} {r['user_tokens']:7} "
              f"{r['schema_tokens']:7} {r['few_shots']:5} {r['total_tokens']:7}")
    total_latest = sum(r["total_tokens"] for r in latest.values())
    total_all = sum(r["total_tokens"] for r in rows)
    smallest = min(rows, key=lambda r: r["total_tokens"])
    print(f"\nLatest version of each of the {len(latest)} prompts: {total_latest:,} tokens "
          f"(all {len(rows)} versions: {total_all:,})")
    print(f"Smallest prompt: {smallest['id']}@{smallest['version']} = {smallest['total_tokens']} tokens")
    ok = total_latest >= 4000 and smallest["total_tokens"] >= 500 and len(latest) >= 4
    print("PASS: >= 4 prompts, >= 4,000 tokens, none below 500" if ok else "FAIL: size requirement not met")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
