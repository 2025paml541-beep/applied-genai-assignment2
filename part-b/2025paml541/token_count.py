"""Count prompt tokens with the tokenizer of a target model and check the Part B size rules.

    python token_count.py                     # Qwen2.5 tokenizer (default)
    python token_count.py --tokenizer openai/gpt-oss-20b

Counts the static text of every prompt version: system and user template, `vars` (business rules,
policies, routing tables) and few-shot examples. Rules (constraint 4): at least 4,000 tokens across the
registry (latest version of each prompt) and no prompt under 500 tokens. Writes eval/results/token_counts.csv.
"""
import argparse, csv, os, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
from registry.registry import Registry  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tokenizer", default="Qwen/Qwen2.5-7B-Instruct")
    a = ap.parse_args()
    from tokenizers import Tokenizer
    tok = Tokenizer.from_pretrained(a.tokenizer)
    reg = Registry()
    rows, ok = [], True
    for pid, v in reg.list():
        n = len(tok.encode(reg.get(pid, v).static_text(), add_special_tokens=False).ids)
        latest = v == reg.versions(pid)[-1]
        rows.append(dict(prompt=pid, version=v, latest=latest, tokens=n, tokenizer=a.tokenizer))
    total = sum(r["tokens"] for r in rows if r["latest"])
    print(f"{'prompt':<28}{'version':<10}{'tokens':>8}")
    for r in rows:
        flag = "" if r["tokens"] >= 500 else "   < 500 (too small)"
        ok &= r["tokens"] >= 500
        print(f"{r['prompt']:<28}{r['version']:<10}{r['tokens']:>8}{'' if r['latest'] else '  (older version)'}{flag}")
    print(f"{'TOTAL (latest versions)':<38}{total:>8}   {'OK' if total >= 4000 else 'below 4,000'}")
    ok &= total >= 4000 and len({r['prompt'] for r in rows}) >= 4
    out = ROOT / "eval" / "results" / "token_counts.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["prompt"])
        w.writeheader(); w.writerows(rows)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
