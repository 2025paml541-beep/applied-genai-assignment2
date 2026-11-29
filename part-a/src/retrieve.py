"""M2 (Task A2): vector store + hybrid, metadata-filtered, multimodal retrieval.

    from retrieve import get_retriever
    r = get_retriever()
    hits = r.search("What is the Azure equivalent of AWS Marketplace?", k=5)            # hybrid + routing
    hits = r.search("...", k=5, mode="dense", filters={"cloud_provider": "gcp", "modality": ["table", "figure"]})

Design (see docs/hld_lld.md):

* Vector store: the L2-normalised bge-small matrix from M1 (index/structured__bge-small/) held in memory as a
  NumPy array. 16.7k x 384 float32 = 25 MB, so an exact dot-product scan takes ~1 ms; a separate vector DB (Chroma,
  FAISS, Qdrant) would add a service and approximate search without any speed benefit at this size. Metadata lives in
  parallel NumPy columns so filters are boolean masks applied *before* ranking (pre-filtering, so filtered queries
  never lose recall to post-filtering).
* One index for all modalities: tables are Markdown and diagrams are label text (M1), so text, table and figure
  chunks share one embedding space and are ranked against each other directly.
* Hybrid search: dense cosine + BM25 (lexical: exact service names, table cells, diagram labels) fused with
  Reciprocal Rank Fusion, RRF(d) = sum_r 1 / (60 + rank_r(d)). RRF needs no score calibration between retrievers.
* Ontology-aware routing (`analyze_query`): a single cloud provider named in a non-comparison question -> hard
  provider filter (routing="auto"; "boost" makes it a soft preference instead); words such as "table" or "diagram"
  -> modality boost; "equivalent / comparable" -> keep all providers and boost comparison and decision guides.
* Optional cross-encoder re-ranker (fastembed TextCrossEncoder, ms-marco-MiniLM-L-6-v2) over the top candidates.
* At most `max_per_page` chunks from one page, so the context covers more distinct evidence.
"""
from __future__ import annotations

import json
import math
import os
import pathlib
import re
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

DEFAULT_INDEX = ROOT / "index" / "structured__bge-small"
DEFAULT_CHUNKS = ROOT / "data" / "chunks_structured.jsonl"
FILTER_FIELDS = ("cloud_provider", "modality", "doc_type", "service_category", "framework_pillar", "doc_id",
                 "sensitivity")
RERANKER_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"

STOP = set("""a an the and or of to in on for with by from at as is are was were be been being it its this that these
those which what when where who whom whose why how does do did can could should would will shall may might must
there their they them than then into about over under between within without per via not no yes if so such
your you we our us i me my according""".split())
TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9\-\.]*[a-z0-9]|[a-z0-9]")


def tokenize(text: str) -> list[str]:
    toks = TOKEN_RE.findall(text.lower())
    out = []
    for t in toks:
        if t in STOP:
            continue
        out.append(t)
        if "-" in t or "." in t:                 # "zone-redundant" also matches "zone" and "redundant"
            out.extend(p for p in re.split(r"[\-\.]", t) if p and p not in STOP)
    return out


# ------------------------------------------------------------------------------------------------ query analysis
PROVIDER_PATTERNS = {
    "aws": re.compile(r"\b(aws|amazon)\b", re.I),
    "azure": re.compile(r"\b(azure|microsoft)\b", re.I),
    "gcp": re.compile(r"\b(gcp|google cloud|google)\b", re.I),
}
MODALITY_PATTERNS = {
    "table": re.compile(r"\b(table|tables|listed|matrix|comparison table|best practices? (?:marked|labell?ed)|"
                        r"\bBP ?\d+|published|last updated|revision|address range|subnet)\b", re.I),
    "figure": re.compile(r"\b(diagram|architecture diagram|figure|icon|icons|deck|slide|depicted|shown|"
                         r"in the [\w\-\s]{0,60} architecture)\b", re.I),
}
COMPARISON_RE = re.compile(r"\b(equivalent|comparable|counterpart|compare|comparison|mapping|maps? to|versus|vs\.?)\b",
                           re.I)


@dataclass
class QueryPlan:
    providers: list[str]                       # providers named in the question
    modality_hints: list[str]                  # modalities the wording points to
    comparison: bool                           # cross-cloud equivalence question
    filters: dict = field(default_factory=dict)
    boosts: dict = field(default_factory=dict)


def analyze_query(q: str) -> QueryPlan:
    providers = [p for p, rx in PROVIDER_PATTERNS.items() if rx.search(q)]
    hints = [m for m, rx in MODALITY_PATTERNS.items() if rx.search(q)]
    comparison = bool(COMPARISON_RE.search(q)) or len(providers) >= 2
    return QueryPlan(providers=providers, modality_hints=hints, comparison=comparison)


# ------------------------------------------------------------------------------------------------ BM25
class BM25:
    """Okapi BM25 over the chunk texts with an inverted index of NumPy arrays (fast enough for ~17k chunks)."""

    def __init__(self, docs: list[str], k1=1.2, b=0.75):
        self.k1, self.b, self.n = k1, b, len(docs)
        tfs = [Counter(tokenize(d)) for d in docs]
        self.dl = np.array([sum(c.values()) for c in tfs], dtype=np.float32)
        self.avgdl = float(self.dl.mean())
        post = defaultdict(lambda: ([], []))
        for i, c in enumerate(tfs):
            for t, f in c.items():
                post[t][0].append(i)
                post[t][1].append(f)
        self.post = {t: (np.array(ix, dtype=np.int32), np.array(fs, dtype=np.float32)) for t, (ix, fs) in post.items()}
        self.idf = {t: math.log(1 + (self.n - len(ix) + 0.5) / (len(ix) + 0.5)) for t, (ix, _) in self.post.items()}
        self.norm = self.k1 * (1 - self.b + self.b * self.dl / self.avgdl)

    def scores(self, query: str) -> np.ndarray:
        s = np.zeros(self.n, dtype=np.float32)
        for t in set(tokenize(query)):
            if t in self.post:
                ix, f = self.post[t]
                s[ix] += self.idf[t] * f * (self.k1 + 1) / (f + self.norm[ix])
        return s


# ------------------------------------------------------------------------------------------------ results
@dataclass
class Hit:
    chunk: dict
    score: float                    # final fused / re-ranked score (higher is better)
    dense: float                    # cosine similarity with the query
    bm25: float
    rank_dense: int | None = None
    rank_bm25: int | None = None
    rerank: float | None = None

    @property
    def chunk_id(self):
        return self.chunk["chunk_id"]

    def cite(self) -> str:
        c = self.chunk
        return f"{c['doc_id']} p.{c['page']}"

    def to_dict(self, with_text=False):
        c = self.chunk
        d = dict(chunk_id=c["chunk_id"], doc_id=c["doc_id"], page=c["page"], pages=c.get("pages", [c["page"]]),
                 modality=c["modality"], title=c["title"], section=c.get("section", ""),
                 cloud_provider=c["cloud_provider"], source_url=c.get("source_url"), n_tokens=c.get("n_tokens"),
                 score=round(self.score, 4), dense=round(self.dense, 4), bm25=round(self.bm25, 3),
                 rerank=None if self.rerank is None else round(self.rerank, 3))
        if with_text:
            d["text"] = c["text"]
        return d


# ------------------------------------------------------------------------------------------------ retriever
class Retriever:
    def __init__(self, index_dir=DEFAULT_INDEX, chunks_path=DEFAULT_CHUNKS, model_key="bge-small"):
        t0 = time.time()
        index_dir = pathlib.Path(index_dir)
        self.model_key = model_key
        self.vecs = np.load(index_dir / "embeddings.npy")
        ids = json.load(open(index_dir / "chunk_ids.json", encoding="utf-8"))
        by_id = {c["chunk_id"]: c for c in map(json.loads, open(chunks_path, encoding="utf-8"))}
        self.chunks = [by_id[i] for i in ids]                   # row i of vecs <-> chunks[i]
        self.row = {c["chunk_id"]: i for i, c in enumerate(self.chunks)}
        self.cols = {f: np.array([str(c.get(f)) for c in self.chunks]) for f in FILTER_FIELDS}
        self.dates = np.array([c.get("publication_date") or "" for c in self.chunks])
        self.pages = defaultdict(list)                          # (doc_id, page) -> rows, for the page baseline
        for i, c in enumerate(self.chunks):
            self.pages[(c["doc_id"], c["page"])].append(i)
        self.bm25 = BM25([f"{c['title']} {c.get('section', '')} {c['text']}" for c in self.chunks])
        self._embedder = None
        self._reranker = None
        self.load_s = round(time.time() - t0, 2)

    # ---------------- models (lazy)
    @property
    def embedder(self):
        if self._embedder is None:
            from embed_eval import get_model
            self._embedder = get_model(self.model_key)
        return self._embedder

    @property
    def reranker(self):
        if self._reranker is None:
            from fastembed.rerank.cross_encoder import TextCrossEncoder
            self._reranker = TextCrossEncoder(RERANKER_MODEL)
        return self._reranker

    @lru_cache(maxsize=2048)
    def embed_query(self, q: str) -> np.ndarray:
        from embed_eval import embed_queries
        v = embed_queries(self.model_key, self.embedder, [q])[0]
        return v / (np.linalg.norm(v) + 1e-12)

    # ---------------- filters
    def mask(self, filters: dict | None) -> np.ndarray:
        m = np.ones(len(self.chunks), dtype=bool)
        for f, v in (filters or {}).items():
            if v is None:
                continue
            if f == "date_from":
                m &= self.dates >= str(v)
            elif f == "date_to":
                m &= self.dates <= str(v)
            elif f in self.cols:
                vals = [str(x) for x in (v if isinstance(v, (list, tuple, set)) else [v])]
                m &= np.isin(self.cols[f], vals)
            else:
                raise ValueError(f"unknown filter field {f!r}; allowed: {FILTER_FIELDS + ('date_from', 'date_to')}")
        return m

    # ---------------- main entry point
    def search(self, query: str, k: int = 5, *, mode: str = "hybrid", filters: dict | None = None,
               routing: str = "boost", rerank: bool = False, candidates: int = 50, max_per_page: int = 2,
               rrf_k: int = 60, boost: float = 1.3) -> list[Hit]:
        """mode: dense | bm25 | hybrid.  routing: none | boost (soft provider/modality preference) | filter (hard
        provider filter when exactly one provider is named) | auto (default in answer.py: hard provider filter when
        exactly one provider is named and the question is not a cross-cloud comparison, plus the soft modality and
        decision-guide boosts).  Explicit `filters` are always hard filters."""
        plan = analyze_query(query)
        filters = dict(filters or {})
        single = len(plan.providers) == 1 and "cloud_provider" not in filters
        if single and (routing == "filter" or (routing == "auto" and not plan.comparison)):
            filters["cloud_provider"] = plan.providers[0]
        m = self.mask(filters)
        if not m.any():
            return []
        dense = self.vecs @ self.embed_query(query) if mode in ("dense", "hybrid") else np.zeros(len(m), np.float32)
        lex = self.bm25.scores(query) if mode in ("bm25", "hybrid") else np.zeros(len(m), np.float32)

        def ranked(s, n, positive_only=False):
            s = np.where(m, s, -np.inf)
            n = min(n, int(m.sum()))
            idx = np.argpartition(-s, n - 1)[:n]
            idx = idx[np.argsort(-s[idx])]
            return [int(i) for i in idx if np.isfinite(s[i]) and (not positive_only or s[i] > 0)]

        pool = max(candidates, k * 4)
        rd = ranked(dense, pool) if mode != "bm25" else []
        rb = ranked(lex, pool, positive_only=True) if mode != "dense" else []   # BM25 0 = no term overlap
        rank_d = {i: r for r, i in enumerate(rd, 1)}
        rank_b = {i: r for r, i in enumerate(rb, 1)}
        if mode == "dense":
            fused = {i: float(dense[i]) for i in rd}
        elif mode == "bm25":
            fused = {i: float(lex[i]) for i in rb}
        else:
            fused = {i: sum(1.0 / (rrf_k + r[i]) for r in (rank_d, rank_b) if i in r) for i in set(rd) | set(rb)}

        if routing in ("boost", "auto"):                     # soft, ontology-driven preferences
            for i in fused:
                c = self.chunks[i]
                f = 1.0
                if len(plan.providers) == 1 and c["cloud_provider"] == plan.providers[0]:
                    f *= boost
                if c["modality"] in plan.modality_hints:
                    f *= boost
                if plan.comparison and c["doc_type"] == "decision_guide":
                    f *= boost
                fused[i] *= f if fused[i] > 0 else 1 / f

        order = sorted(fused, key=lambda i: -fused[i])[:candidates]
        hits = [Hit(self.chunks[i], fused[i], float(dense[i]), float(lex[i]), rank_d.get(i), rank_b.get(i))
                for i in order]
        if rerank and hits:
            scores = list(self.reranker.rerank(query, [h.chunk["text"] for h in hits]))
            for h, s in zip(hits, scores):
                h.rerank = float(s)
                h.score = float(s)
            hits.sort(key=lambda h: -h.score)

        out, per_page = [], Counter()
        for h in hits:
            key = (h.chunk["doc_id"], h.chunk["page"])
            if per_page[key] >= max_per_page:
                continue
            per_page[key] += 1
            out.append(h)
            if len(out) == k:
                break
        return out

    # ---------------- helpers used by answer.py
    def page_text(self, doc_id: str, page: int) -> str:
        """All chunks of one page in reading order: the naive 'send the whole page' baseline."""
        rows = sorted(self.pages.get((doc_id, page), []), key=lambda i: self.chunks[i]["chunk_id"])
        return "\n".join(self.chunks[i]["text"] for i in rows)

    def chunk(self, chunk_id: str) -> dict:
        return self.chunks[self.row[chunk_id]]


_RETRIEVER: Retriever | None = None


def get_retriever() -> Retriever:
    """Process-wide singleton: loading chunks, index and BM25 takes ~5-10 s, so do it once."""
    global _RETRIEVER
    if _RETRIEVER is None:
        _RETRIEVER = Retriever()
    return _RETRIEVER


def is_hit(chunk: dict, gold: list[dict]) -> bool:
    """Golden-set match rule shared with M1's E2 and M3: same doc and the gold page among the chunk's pages."""
    pages = chunk.get("pages") or [chunk["page"]]
    return any(chunk["doc_id"] == g["doc_id"] and g["page"] in pages for g in gold)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Search the Part A index from the command line")
    ap.add_argument("query")
    ap.add_argument("-k", type=int, default=5)
    ap.add_argument("--mode", default="hybrid", choices=["dense", "bm25", "hybrid"])
    ap.add_argument("--routing", default="auto", choices=["none", "boost", "filter", "auto"])
    ap.add_argument("--rerank", action="store_true")
    ap.add_argument("--provider")
    ap.add_argument("--modality")
    a = ap.parse_args()
    r = get_retriever()
    flt = {k: v for k, v in dict(cloud_provider=a.provider, modality=a.modality).items() if v}
    t = time.time()
    hits = r.search(a.query, a.k, mode=a.mode, routing=a.routing, rerank=a.rerank, filters=flt)
    print(f"loaded in {r.load_s}s; search {1000 * (time.time() - t):.0f} ms; plan={analyze_query(a.query)}")
    for n, h in enumerate(hits, 1):
        print(f"{n}. [{h.chunk['modality']:6}] {h.cite():14} score={h.score:.4f} dense={h.dense:.3f} "
              f"bm25={h.bm25:.1f}  {h.chunk['title'][:60]}")
        print("     ", h.chunk["text"][:160].replace("\n", " "))
