"""M4: render and smoke-test the prompt variants.

    python src/m4_prompt_smoke.py --show jinja2           # print one variant's messages for a dev question (no LLM)
    python src/m4_prompt_smoke.py --render                # instruction-token count per variant (no LLM)
    python src/m4_prompt_smoke.py --run                   # 3 dev questions x every variant through answer() (local LLM)

Only dev-split questions are used here; the test split is kept for the reported ablation (E7).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from answer import answer, build_sources                  # noqa: E402
from llm_client import count_message_tokens, count_tokens  # noqa: E402
from prompts import VARIANTS                               # noqa: E402
from retrieve import analyze_query, get_retriever          # noqa: E402

SMOKE_IDS = ["b02", "t05", "f01"]                          # dev: table (cross-cloud), text, figure


def dev_questions(ids=SMOKE_IDS):
    gold = {g["id"]: g for g in map(json.loads, (ROOT / "data" / "golden_set.jsonl").open(encoding="utf-8"))}
    picked = [gold[i] for i in ids if i in gold and gold[i]["split"] == "dev"]
    if len(picked) < len(ids):                             # fall back to the first dev question of each modality
        seen = {g["modality"] for g in picked}
        picked += [g for g in gold.values() if g["split"] == "dev" and g["modality"] not in seen
                   and not seen.add(g["modality"])]
    return picked


def render(q):
    r = get_retriever()
    hits = r.search(q, k=5, mode="hybrid", routing="auto")
    sources = build_sources(hits, r)
    ctx = sum(count_tokens(s["text"]) for s in sources)
    return sources, analyze_query(q), ctx


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", choices=list(VARIANTS))
    ap.add_argument("--render", action="store_true")
    ap.add_argument("--run", action="store_true")
    a = ap.parse_args()
    qs = dev_questions()
    if a.show:
        sources, plan, _ = render(qs[0]["question"])
        for m in VARIANTS[a.show](qs[0]["question"], sources, [], plan):
            print(f"----- {m['role']} -----\n{m['content']}\n")
    if a.render or not (a.show or a.run):
        print("Input tokens per variant (whole prompt incl. sources; instruction overhead = total - source text)")
        print(f"{'qid':5} {'context':>7} " + " ".join(f"{v:>11}" for v in VARIANTS))
        for g in qs:
            sources, plan, ctx = render(g["question"])
            tot = [count_message_tokens(b(g["question"], sources, [], plan)) for b in VARIANTS.values()]
            print(f"{g['id']:5} {ctx:7d} " + " ".join(f"{t:5d} (+{t - ctx:3d})" for t in tot))
    if a.run:
        print(f"\n{'qid':5} {'variant':11} {'in':>5} {'out':>4} {'llm_s':>6}  cited  answer")
        for g in qs:
            for name, b in VARIANTS.items():
                r = answer(g["question"], qid=g["id"], variant=f"smoke_{name}", run_id="m4_smoke", prompt_builder=b,
                           log=False)
                print(f"{g['id']:5} {name:11} {r['input_tokens']:5d} {r['output_tokens']:4d} {r['llm_s']:6.2f}  "
                      f"{'yes' if r['citations'] else 'NO ':5}  {r['answer'][:150]!r}", flush=True)
            print(f"{'':5} {'GOLD':11} {'':5} {'':4} {'':6}  {'':5}  {g['answer'][:150]!r}\n")


if __name__ == "__main__":
    main()
