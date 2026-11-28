"""M1 embeddings + experiment E2 (compare chunking x embedding configurations).

  python src/embed_eval.py embed  --config structured --model bge-small
  python src/embed_eval.py eval                       # all built indexes vs data/dev_queries.jsonl

Indexes are written to index/<config>__<model>/ as embeddings.npy (float32, L2-normalised)
plus chunk_ids.json, so M2 can load them into any vector store (Chroma, FAISS, Qdrant).

Retrieval for E2 is plain cosine similarity (dense only) so that the comparison isolates the
chunking and embedding choice. A hit = a retrieved chunk whose doc_id matches and whose pages
include the gold page.
"""
from __future__ import annotations

import argparse
import os
import json
import pathlib
import time

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
MODELS = {
    # BAAI/bge-small-en-v1.5, full-precision ONNX export (fastembed's default int8 build gives the same
    # vectors but ran ~6x slower on our CPU). 384-d, 33M params, retrieval-tuned, max 512 tokens.
    "bge-small": "Xenova/bge-small-en-v1.5",
    "minilm": "sentence-transformers/all-MiniLM-L6-v2",          # 384-d, 22M params, general purpose, max 256 tokens
}
QUERY_PREFIX = {"bge-small": "Represent this sentence for searching relevant passages: ", "minilm": ""}


def load_chunks(config):
    return [json.loads(l) for l in open(ROOT / "data" / f"chunks_{config}.jsonl", encoding="utf-8")]


def get_model(key, threads=None):
    from fastembed import TextEmbedding
    if key == "bge-small":
        from fastembed.common.model_description import ModelSource, PoolingType
        try:
            TextEmbedding.add_custom_model(model=MODELS[key], pooling=PoolingType.CLS, normalization=True,
                                           sources=ModelSource(hf=MODELS[key]), dim=384, model_file="onnx/model.onnx")
        except ValueError:
            pass                                    # already registered
    return TextEmbedding(MODELS[key], threads=threads)


def embed_queries(model_key, model, questions):
    return np.array(list(model.embed([QUERY_PREFIX[model_key] + q for q in questions])), dtype=np.float32)


def embed(config, model_key, batch=32):
    chunks = load_chunks(config)
    model = get_model(model_key, threads=os.cpu_count())
    t = time.time()
    texts = [c["text"] for c in chunks]
    order = sorted(range(len(texts)), key=lambda i: len(texts[i]))      # similar lengths per batch = less padding
    vecs_sorted = np.array(list(model.embed([texts[i] for i in order], batch_size=batch)), dtype=np.float32)
    vecs = np.empty_like(vecs_sorted)
    vecs[order] = vecs_sorted
    vecs /= np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-12
    out = ROOT / "index" / f"{config}__{model_key}"
    out.mkdir(parents=True, exist_ok=True)
    np.save(out / "embeddings.npy", vecs)
    json.dump([c["chunk_id"] for c in chunks], open(out / "chunk_ids.json", "w", encoding="utf-8"))
    meta = dict(config=config, model=MODELS[model_key], n=len(chunks), dim=int(vecs.shape[1]),
                seconds=round(time.time() - t, 1))
    json.dump(meta, open(out / "meta.json", "w", encoding="utf-8"), indent=1)
    print(meta)


def search(vecs, qv, k):
    scores = vecs @ qv
    idx = np.argpartition(-scores, k)[:k]
    return idx[np.argsort(-scores[idx])]


def evaluate(k_max=10):
    queries = [json.loads(l) for l in open(ROOT / "data" / "dev_queries.jsonl", encoding="utf-8")]
    rows = []
    for d in sorted((ROOT / "index").iterdir()):
        if not (d / "embeddings.npy").exists():
            continue
        config, model_key = d.name.split("__")
        vecs = np.load(d / "embeddings.npy")
        by_id = {c["chunk_id"]: c for c in load_chunks(config)}
        ids = json.load(open(d / "chunk_ids.json", encoding="utf-8"))
        model = get_model(model_key)
        qvecs = embed_queries(model_key, model, [q["question"] for q in queries])
        qvecs /= np.linalg.norm(qvecs, axis=1, keepdims=True)
        per = []
        t = time.time()
        for q, qv in zip(queries, qvecs):
            top = [by_id[ids[i]] for i in search(vecs, qv, k_max)]
            gold = {(g["doc_id"], g["page"]) for g in q["gold"]}
            hit_rank = next((r for r, c in enumerate(top, 1)
                             if any((c["doc_id"], p) in gold for p in c["pages"])), None)
            per.append(dict(qid=q["qid"], modality=q["modality"], rank=hit_rank,
                            ctx_tokens_top5=sum(c["n_tokens"] for c in top[:5])))
        ms = (time.time() - t) / len(queries) * 1000

        def agg(sub, label):
            n = len(sub)
            return dict(config=config, model=model_key, subset=label, n=n,
                        recall_at_1=round(sum(1 for p in sub if p["rank"] and p["rank"] <= 1) / n, 3),
                        recall_at_5=round(sum(1 for p in sub if p["rank"] and p["rank"] <= 5) / n, 3),
                        recall_at_10=round(sum(1 for p in sub if p["rank"]) / n, 3),
                        mrr_at_10=round(sum(1 / p["rank"] for p in sub if p["rank"]) / n, 3),
                        avg_ctx_tokens_top5=round(sum(p["ctx_tokens_top5"] for p in sub) / n),
                        search_ms=round(ms, 2), chunks=len(ids))
        rows.append(agg(per, "all"))
        for mod in ("text", "table", "figure"):
            sub = [p for p in per if p["modality"] == mod]
            if sub:
                rows.append(agg(sub, mod))
        json.dump(per, open(d / "dev_results.json", "w", encoding="utf-8"), indent=1)
    out = ROOT / "results" / "e2_retrieval_comparison.csv"
    out.parent.mkdir(exist_ok=True)
    cols = list(rows[0].keys())
    with open(out, "w", encoding="utf-8") as f:
        f.write(",".join(cols) + "\n")
        for r in rows:
            f.write(",".join(str(r[c]) for c in cols) + "\n")
    for r in rows:
        print(r)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["embed", "eval"])
    ap.add_argument("--config", default="structured")
    ap.add_argument("--model", default="bge-small", choices=list(MODELS))
    a = ap.parse_args()
    embed(a.config, a.model) if a.cmd == "embed" else evaluate()
