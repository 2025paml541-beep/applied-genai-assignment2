"""M2 experiment E3: text-only baseline vs multimodal / hybrid / metadata-aware retrieval.

    python src/e3_retrieval.py                      # uses data/golden_set.jsonl if present, else data/dev_queries.jsonl
    python src/e3_retrieval.py --queries data/dev_queries.jsonl --no-rerank

Writes results/e3_retrieval_design.csv (metrics per config x subset), results/e3_retrieval_design.md (tables +
examples), results/e3_per_query.json and results/e3_evidence_gate.md (refusal-threshold calibration).

Hit rule (same as M1's E2 and M3): a retrieved chunk is relevant when its doc_id matches the gold document and the
gold page is among the chunk's pages.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from retrieve import analyze_query, get_retriever, is_hit   # noqa: E402

CONFIGS = [  # name, description, search kwargs
    ("A_text_dense", "Text-only baseline: dense, text chunks only", dict(mode="dense", routing="none",
                                                                       filters={"modality": "text"})),
    ("B_text_hybrid", "Text-only, hybrid BM25+dense", dict(mode="hybrid", routing="none", filters={"modality": "text"})),
    ("C_mm_dense", "Multimodal (text+table+figure), dense", dict(mode="dense", routing="none")),
    ("D_mm_bm25", "Multimodal, BM25 only", dict(mode="bm25", routing="none")),
    ("E_mm_hybrid", "Multimodal, hybrid RRF", dict(mode="hybrid", routing="none")),
    ("F_mm_hybrid_route", "Multimodal, hybrid + ontology routing (soft boosts)", dict(mode="hybrid", routing="boost")),
    ("G_mm_hybrid_filter", "Multimodal, hybrid + hard provider filter", dict(mode="hybrid", routing="filter")),
    ("I_mm_hybrid_auto", "Multimodal, hybrid + auto routing (provider filter unless comparison, + boosts)",
     dict(mode="hybrid", routing="auto")),
    ("H_mm_hybrid_route_rerank", "F + cross-encoder re-ranker (top 30)", dict(mode="hybrid", routing="boost",
                                                                             rerank=True, candidates=30)),
]
OUT_OF_SCOPE = [
    "What is the best recipe for chocolate cake?",
    "Who won the 2022 FIFA World Cup?",
    "Write me a poem about the sea.",
    "What is the capital of Australia?",
    "How do I treat a sprained ankle?",
    "Which stocks should I buy this year?",
    "Translate 'good morning' into French.",
    "What is the plot of Hamlet?",
    "How many calories are in a banana?",
    "What is the boiling point of water at sea level?",
]


def load_queries(path: pathlib.Path) -> list[dict]:
    out = []
    for line in open(path, encoding="utf-8"):
        if not line.strip():
            continue
        q = json.loads(line)
        gold = q.get("gold") or [{"doc_id": q["doc_id"], "page": q["page"]}]
        out.append(dict(qid=q.get("qid") or q.get("id"), question=q["question"], modality=q.get("modality", "text"),
                        gold=gold, split=q.get("split", "dev")))
    return out


def is_cross_cloud(q, retriever) -> bool:
    """Gold outside AWS, or the question names two or more providers."""
    providers = {g["doc_id"].split("_")[0] for g in q["gold"]}
    return bool(providers - {"aws"}) or len(analyze_query(q["question"]).providers) >= 2


def metrics(ranks: list, k_list=(1, 5, 10)) -> dict:
    n = len(ranks)
    d = {f"recall_at_{k}": round(sum(1 for r in ranks if r and r <= k) / n, 3) for k in k_list}
    d["mrr_at_10"] = round(sum(1 / r for r in ranks if r) / n, 3)
    return d


def run(queries, rerank=True, k=10):
    r = get_retriever()
    r.embed_query("warm-up")                                       # load the embedding model before timing
    configs = [c for c in CONFIGS if rerank or not c[2].get("rerank")]
    if rerank:
        r.search("warm-up", 5, rerank=True)
    per_query, rows = {}, []
    for name, desc, kw in configs:
        ranks, times = [], []
        for q in queries:
            t = time.perf_counter()
            hits = r.search(q["question"], k, **kw)
            times.append(time.perf_counter() - t)
            rank = next((i for i, h in enumerate(hits, 1) if is_hit(h.chunk, q["gold"])), None)
            ranks.append(rank)
            per_query.setdefault(q["qid"], dict(question=q["question"], modality=q["modality"], gold=q["gold"],
                                                cross_cloud=is_cross_cloud(q, r), ranks={}, top1={}))
            per_query[q["qid"]]["ranks"][name] = rank
            per_query[q["qid"]]["top1"][name] = f"{hits[0].cite()} ({hits[0].chunk['modality']})" if hits else None
        subsets = {"all": range(len(queries))}
        for mod in ("text", "table", "figure"):
            subsets[mod] = [i for i, q in enumerate(queries) if q["modality"] == mod]
        subsets["cross_cloud"] = [i for i, q in enumerate(queries) if per_query[q["qid"]]["cross_cloud"]]
        for sub, idx in subsets.items():
            idx = list(idx)
            if idx:
                rows.append(dict(config=name, description=desc, subset=sub, n=len(idx),
                                 **metrics([ranks[i] for i in idx]),
                                 search_ms_p50=round(1000 * float(np.median(times)), 1),
                                 search_ms_p95=round(1000 * float(np.percentile(times, 95)), 1)))
        a = next(x for x in rows if x["config"] == name and x["subset"] == "all")
        print(f"{name:26} R@1={a['recall_at_1']:.3f} R@5={a['recall_at_5']:.3f} R@10={a['recall_at_10']:.3f} "
              f"MRR={a['mrr_at_10']:.3f}  p50={a['search_ms_p50']} ms")
    return rows, per_query


def evidence_gate(queries):
    """Best dense cosine for in-scope vs out-of-scope questions -> refusal threshold for answer.py."""
    r = get_retriever()
    ins = [max(h.dense for h in r.search(q["question"], 5, mode="dense", routing="none")) for q in queries]
    outs = [max(h.dense for h in r.search(q, 5, mode="dense", routing="none")) for q in OUT_OF_SCOPE]
    return ins, outs


def write(rows, per_query, ins, outs, src_name):
    res = ROOT / "results"
    cols = list(rows[0].keys())
    with open(res / "e3_retrieval_design.csv", "w", encoding="utf-8") as f:
        f.write(",".join(cols) + "\n")
        for x in rows:
            f.write(",".join(f'"{x[c]}"' if c == "description" else str(x[c]) for c in cols) + "\n")
    json.dump(per_query, open(res / "e3_per_query.json", "w", encoding="utf-8"), indent=1)

    def table(subset):
        lines = ["| Config | Description | n | R@1 | R@5 | R@10 | MRR@10 | search p50 ms |",
                 "|---|---|---|---|---|---|---|---|"]
        for x in rows:
            if x["subset"] == subset:
                lines.append(f"| {x['config']} | {x['description']} | {x['n']} | {x['recall_at_1']} | "
                             f"{x['recall_at_5']} | {x['recall_at_10']} | {x['mrr_at_10']} | {x['search_ms_p50']} |")
        return "\n".join(lines)

    by_mod = ["| Config | " + " | ".join(f"{m} R@5 / MRR" for m in ("text", "table", "figure", "cross_cloud")) + " |",
              "|---|---|---|---|---|"]
    for name in dict.fromkeys(x["config"] for x in rows):
        cells = []
        for m in ("text", "table", "figure", "cross_cloud"):
            x = next((x for x in rows if x["config"] == name and x["subset"] == m), None)
            cells.append(f"{x['recall_at_5']} / {x['mrr_at_10']} (n={x['n']})" if x else "-")
        by_mod.append(f"| {name} | " + " | ".join(cells) + " |")

    examples = []
    for qid, p in per_query.items():
        a, f = p["ranks"].get("A_text_dense"), p["ranks"].get("I_mm_hybrid_auto")
        if f and f <= 5 and (a is None or a > 5):
            examples.append(f"| {qid} | {p['modality']} | {p['question'][:90]} | {a or 'miss'} | {f} | "
                            f"{p['top1'].get('I_mm_hybrid_auto')} |")
    worse = [f"| {qid} | {p['question'][:90]} | {p['ranks'].get('A_text_dense')} | {p['ranks'].get('I_mm_hybrid_auto')} |"
             for qid, p in per_query.items()
             if (p['ranks'].get('A_text_dense') or 99) < (p['ranks'].get('I_mm_hybrid_auto') or 99)]

    md = [f"# E3: retrieval design (text-only baseline vs multimodal, hybrid and metadata-aware)\n",
          f"Queries: `{src_name}` ({len(per_query)} questions). Hit = gold document and page in the retrieved chunk. "
          "k = 10, at most 2 chunks per page, index `structured__bge-small` (16,706 chunks).\n",
          "## All questions\n", table("all"),
          "\n## By modality and cross-cloud subset (Recall@5 / MRR@10)\n", "\n".join(by_mod),
          "\n## Cross-cloud questions (provider filter vs routing)\n", table("cross_cloud"),
          "\n## Examples: answer only found once tables/figures are indexed (text-only rank > 5, I rank <= 5)\n",
          "| qid | modality | question | text-only rank | multimodal + auto routing rank (I) | top-1 (I) |",
          "|---|---|---|---|---|---|", *examples,
          "\n## Questions where the text-only baseline ranks the gold page higher than I (chosen design)\n",
          "| qid | question | A rank | I rank |", "|---|---|---|---|", *(worse or ["| - | none | | |"]),
          "\n"]
    open(res / "e3_retrieval_design.md", "w", encoding="utf-8").write("\n".join(md))

    gate = ["# Evidence gate calibration (answer.py MIN_DENSE)\n",
            "Best dense cosine (bge-small) among the top 5 chunks for in-scope golden questions vs out-of-scope questions.\n",
            "| Set | n | min | p5 | median | max |", "|---|---|---|---|---|---|"]
    for label, v in (("in-scope (golden/dev)", ins), ("out-of-scope", outs)):
        gate.append(f"| {label} | {len(v)} | {min(v):.3f} | {np.percentile(v, 5):.3f} | {np.median(v):.3f} | "
                    f"{max(v):.3f} |")
    gate.append(f"\nAny threshold between {max(outs):.3f} (highest out-of-scope) and {min(ins):.3f} (lowest in-scope) "
                "separates the two sets; answer.py uses MIN_DENSE (see the value in src/answer.py). Below it, the system "
                "refuses without calling the LLM (0 LLM tokens).\n")
    open(res / "e3_evidence_gate.md", "w", encoding="utf-8").write("\n".join(gate))
    print("\n".join(gate))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--queries")
    ap.add_argument("--no-rerank", action="store_true")
    a = ap.parse_args()
    path = pathlib.Path(a.queries) if a.queries else (ROOT / "data" / "golden_set.jsonl"
                                                      if (ROOT / "data" / "golden_set.jsonl").exists()
                                                      else ROOT / "data" / "dev_queries.jsonl")
    qs = load_queries(path)
    rows, per_query = run(qs, rerank=not a.no_rerank)
    ins, outs = evidence_gate(qs)
    write(rows, per_query, ins, outs, path.relative_to(ROOT).as_posix())
