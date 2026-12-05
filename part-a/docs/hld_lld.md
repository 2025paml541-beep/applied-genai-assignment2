# Part A: High-level and low-level design (Task A3)

Owner: M2 (retrieval and integration). Code: `src/retrieve.py`, `src/memory.py`, `src/llm_client.py`,
`src/answer.py`; ingestion (M1): `src/ingest.py`, `src/chunking.py`, `src/embed_eval.py`. Diagrams are Mermaid
(rendered by GitHub and VS Code; paste into <https://mermaid.live> to export PNG for the report).

## 1. High-level design

```mermaid
flowchart LR
  subgraph ING["Ingestion path (offline, M1)"]
    direction TB
    SRC["121 official PDFs / PPTX<br/>AWS, Azure, Google Cloud<br/>manifest.jsonl"] --> PARSE["Parse per document<br/>PyMuPDF / python-pptx"]
    PARSE --> TXT["Text blocks<br/>headings, sections"]
    PARSE --> TAB["Tables<br/>find_tables -> Markdown"]
    PARSE --> FIG["Figures<br/>raster: RapidOCR labels<br/>vector: drawing-path clusters"]
    TXT & TAB & FIG --> CHK["Structure-aware chunking<br/>+ ontology metadata"]
    CHK --> EMB["bge-small-en-v1.5<br/>384-d, L2-normalised"]
    EMB --> IDX[("Index<br/>embeddings.npy + chunk_ids.json<br/>chunks_structured.jsonl")]
  end
  subgraph QRY["Query path (online, M2 + M4 hooks)"]
    direction TB
    U["User question<br/>+ session memory"] --> GIN["DoS limit + input guardrail (M4)"]
    GIN --> RW["Follow-up rewrite<br/>rule / few-shot LLM"]
    RW --> CACHE{"Answer cache<br/>(long-term memory)"}
    CACHE -- hit --> OUT
    CACHE -- miss --> QA["Query analysis<br/>provider, modality, comparison"]
    QA --> RET["Hybrid retrieval<br/>dense + BM25, RRF<br/>metadata pre-filter + boosts"]
    RET --> GATE{"Evidence gate<br/>top cosine >= 0.65"}
    GATE -- no --> REF["Refusal<br/>(0 LLM tokens)"] --> OUT
    GATE -- yes --> CTX["Context assembly<br/>top-5 chunks, 1,200-token budget"]
    CTX --> PR["Prompt builder<br/>(M4 variants + ontology)"]
    PR --> LLM["LLM client<br/>Qwen3 via Ollama / Groq<br/>temp 0, seed 42, retries"]
    LLM --> CIT["Citation resolver<br/>[S2] -> [doc p.N]"]
    CIT --> GOUT["Output guardrail (M4)<br/>grounded + cited"]
    GOUT --> OUT["Answer + citations<br/>+ tokens + latency"]
    OUT --> LOG[("results/logs/queries.csv<br/>-> M3 benchmarks")]
    OUT --> MEM[("Conversation memory")]
  end
  IDX --> RET
  MEM -.-> RW
```

| Component | Technology | Why |
|---|---|---|
| Parsing (M1) | PyMuPDF, python-pptx, RapidOCR | CPU-only; exact table and image regions from the PDF itself, so YOLO was not needed |
| Embeddings (M1) | bge-small-en-v1.5 (fastembed, ONNX) | Best Recall@5 in E2 (0.886) at 384-d; runs on CPU |
| Vector store | In-memory NumPy matrix (exact cosine) + NumPy metadata columns | 16,706 x 384 float32 = 25 MB, ~1-3 ms exact scan; a vector DB adds a service and approximate search with no gain at this size; pre-filtering by boolean mask is exact |
| Lexical index | Okapi BM25, own inverted index | Exact service names, table cells and diagram labels ("AppServiceSubnet", "REL 11") that dense embeddings blur |
| Fusion | Reciprocal Rank Fusion (k = 60) | Needs no score calibration between cosine and BM25 |
| Re-ranker (optional) | ms-marco-MiniLM-L-6-v2 cross-encoder | +0.012 MRR but ~2-3 s per query on CPU (E3), so off by default |
| LLM | Qwen3-1.7B (Ollama, Q4_K_M, CPU) by default; any OpenAI-compatible endpoint (e.g. Groq `qwen/qwen3-32b`) by env var | Open-weight; 10-26 s per answer on an 18-core CPU; Qwen3-4B (thinking build) leaked reasoning and ran at 8 tok/s |
| Memory | Sliding window (3 turns) + persistent answer cache | See section 3.4 and E4 |

## 2. Data flow

**Ingestion (offline, once per corpus change):** manifest -> download -> one parser process per document ->
78,497 elements (text, table, figure) -> 16,706 structured chunks with the ontology metadata -> bge-small vectors ->
`index/structured__bge-small/`. Re-ingesting a changed document only re-embeds its chunks.

**Query (online):** question -> guardrail -> standalone question -> (cache) -> query plan -> filtered hybrid search
-> evidence gate -> numbered sources -> prompt -> LLM -> citations -> output guardrail -> answer + log row + memory.

## 3. Low-level design

### 3.1 Modules and interfaces

```mermaid
classDiagram
  class Retriever {
    +vecs: ndarray N x 384
    +chunks: list~dict~
    +cols: dict field to ndarray
    +bm25: BM25
    +search(query, k, mode, filters, routing, rerank, candidates, max_per_page) list~Hit~
    +mask(filters) ndarray
    +embed_query(q) ndarray
    +page_text(doc_id, page) str
  }
  class BM25 {
    +post: dict term to postings
    +idf: dict
    +scores(query) ndarray
  }
  class Hit {
    +chunk: dict
    +score: float
    +dense: float
    +bm25: float
    +rerank: float
    +rank_dense: int
    +rank_bm25: int
    +cite() str
    +to_dict() dict
  }
  class QueryPlan {
    +providers: list
    +modality_hints: list
    +comparison: bool
  }
  class ConversationMemory {
    +turns: deque of Turn
    +add(q, standalone, answer, citations)
    +to_messages() list
    +last_citations() list
  }
  class AnswerCache {
    +key(standalone, settings) str
    +get(key) dict
    +put(key, value)
  }
  class LLMClient {
    +provider: str
    +model: str
    +base_url: str
    +chat(messages, max_tokens, json_mode, use_cache) LLMResult
    +health() bool
  }
  class LLMResult {
    +text: str
    +input_tokens: int
    +output_tokens: int
    +latency_s: float
    +cached: bool
    +attempts: int
  }
  class answer_py {
    +answer(question, history, **opts) dict
    +set_guards(guard_in, guard_out)
    +build_sources(hits, retriever, context_mode, token_budget) list
    +resolve_citations(text, sources) tuple
    +default_prompt(question, sources, history, plan) messages
  }
  Retriever --> BM25
  Retriever ..> Hit
  Retriever ..> QueryPlan : analyze_query()
  answer_py --> Retriever
  answer_py --> ConversationMemory
  answer_py --> AnswerCache
  answer_py --> LLMClient
  LLMClient ..> LLMResult
```

| Function | Signature | Used by |
|---|---|---|
| `answer.answer` | `answer(question, history=None, *, qid, variant, run_id, prompt_builder, k=5, mode="hybrid", routing="auto", rerank=False, filters=None, context_mode="chunks", token_budget=1200, use_cache=False, guard_in, guard_out, min_dense=0.65, max_tokens=300, history_in_prompt=False, log=True) -> dict` | M3 (evaluation, NFR runs), M4 (ablation, optimisation loop), notebook |
| `answer.set_guards` | `set_guards(guard_in, guard_out)`; `guard_in(q) -> {"allowed", "reason", "message"}`; `guard_out(result, sources) -> result` | M4 guardrails |
| prompt builder | `builder(question, sources, history_msgs, plan) -> list[{"role","content"}]`; `sources[i] = {id, doc_id, page, modality, title, section, text}`; `plan = QueryPlan` | M4 prompt variants (zero-shot, f-string, 3-shot, Jinja2, CREATE) |
| `llm_client.chat` | `chat(messages, max_tokens, temperature, seed, json_mode, use_cache, tag) -> LLMResult` | everyone (judge, rewriter, optimiser) |
| `retrieve.get_retriever().search` | see class diagram | M3 retrieval metrics, M4 ontology routing |
| `retrieve.is_hit` | `is_hit(chunk, gold) -> bool` (same doc and gold page in `chunk.pages`) | E2, E3, M3 |

### 3.2 Schemas

**Chunk record** (M1 -> M2, `data/chunks_structured.jsonl`; metadata = M4 ontology):

| Field | Type | Example |
|---|---|---|
| chunk_id | str | `aws_124#S0001` |
| doc_id, page, pages | str, int, list[int] | `aws_124`, 1, [1] |
| modality | text / table / figure | figure |
| text | str (Markdown for tables, labels for figures) | `Labels: Transit Gateway / NAT gateway / ...` |
| section, title | str | `1`, `Architecture for Centralized Internet Egress ...` |
| cloud_provider | aws / azure / gcp | aws |
| doc_type | whitepaper / reference_architecture / technical_guide / decision_guide / guide / slide_deck | reference_architecture |
| service_category | 13 values | networking |
| framework_pillar | one of six pillars or null | null |
| publication_date, sensitivity, source_url, image_path, n_tokens | str, str, str, str, int | 2021-10-20, public, ... |

**Answer object** (`answer()` return value, agreed interface first, extras after):

`answer, citations[{doc_id, page, title, modality, source_url, chunk_ids}], chunk_ids, input_tokens, output_tokens,
latency_s` + `qid, variant, question, standalone_question, rewrite (none|rule|llm|heuristic|memory), refused,
grounded, sources, context_tokens, guard_in_s, rewrite_s, retrieval_s, llm_s, guard_out_s, cached, model, provider,
k, mode, routing, rerank, context_mode, top_dense, error`.

**Query log row** (`results/logs/queries.csv`, one per `answer()` call, the agreed team log): `ts, run_id, qid,
variant, question, standalone_question, rewrite, answer, refused, grounded, citations, chunk_ids, input_tokens,
output_tokens, context_tokens, latency_s, guard_in_s, rewrite_s, retrieval_s, llm_s, guard_out_s, cached, model,
provider, k, mode, routing, rerank, context_mode, top_dense, error`. Every LLM call is also logged to
`results/logs/llm_calls.jsonl` (tag, tokens, latency, attempts, cache hit).

**Golden-set record** (M3): `id, question, answer, doc_id, page, modality, split` (dev_queries.jsonl uses `qid` and a
`gold` list; `e3_retrieval.load_queries` reads both).

### 3.3 Retrieval algorithm

1. `analyze_query(q)`: regexes for providers (AWS/Amazon, Azure/Microsoft, Google Cloud/GCP), modality cues
   (table, listed, BP n, published, diagram, architecture, deck) and comparison cues (equivalent, comparable, vs).
2. Filters: explicit `filters` plus, with `routing="auto"`, `cloud_provider = p` when exactly one provider is named
   and the question is not a comparison. Filters are a boolean mask applied before ranking (pre-filtering).
3. Dense: `vecs @ q` (exact cosine, query prefix of bge). BM25: k1 = 1.2, b = 0.75 over title + section + text;
   hyphenated and dotted terms are also split (`zone-redundant` -> `zone`, `redundant`).
4. Top 50 of each list, fused with RRF: `score(d) = sum 1 / (60 + rank_r(d))`.
5. Boosts (x1.3 each): chunk modality matches a modality cue; decision guides for comparison questions; the named
   provider (only when `routing="boost"`).
6. Optional cross-encoder re-rank of the top 30.
7. Diversity: at most 2 chunks per (doc, page); return top k (5 for answering, 10 for E3).

**How text, tables and images are combined.** All three modalities live in one embedding space and one BM25 index
because M1 turns tables into Markdown and diagrams into their labels plus section heading. A single ranked list
therefore mixes modalities on merit; RRF lets lexical matches lift table cells and diagram labels that dense search
ranks low, and the modality boost lifts the modality the question asks about. Each source sent to the LLM is labelled
with its modality, document and page. E3 measures the effect: Recall@5 on table questions rises from 0.273
(text-only) to 1.0.

### 3.4 Memory design

| Layer | Implementation | Scope | Token cost |
|---|---|---|---|
| Short-term | `ConversationMemory`: last 3 turns (question, standalone, answer, citations) | one session | ~200 tokens for a rewrite, only when the question needs one |
| Follow-up rewrite | regex trigger -> deterministic provider swap, else few-shot LLM rewrite validated against the follow-up's providers, else rule fallback | per turn | 0 (rule) or ~200-330 in / ~20 out (LLM) |
| Source questions | "which document / page?" answered from stored citations | per turn | 0, no retrieval |
| Answering prompt | no chat history by default; the standalone question carries the context | per turn | saves 60-160 input tokens per follow-up in E4 |
| Long-term | `AnswerCache` (JSON on disk) keyed by normalised standalone question + model + variant + retrieval settings; `LLM_CACHE=1` adds a request-level cache | across sessions | 0 on a hit |
| Embedding cache | `lru_cache` on query embeddings (2,048 entries) | process | saves ~20 ms per repeat |

### 3.5 Sequence diagram: one follow-up query

```mermaid
sequenceDiagram
  autonumber
  actor U as Architect
  participant A as answer()
  participant G as Guardrails (M4)
  participant M as ConversationMemory
  participant L as LLMClient
  participant R as Retriever
  participant C as AnswerCache
  participant F as queries.csv
  U->>A: "And what about Google Cloud?" + memory
  A->>G: guard_in(question)
  G-->>A: allowed
  A->>M: needs_rewrite? previous standalone
  M-->>A: provider swap rule -> "What is the Google Cloud equivalent of AWS Marketplace?"
  A->>C: get(key(standalone, settings))
  C-->>A: miss
  A->>R: search(standalone, k=5, mode=hybrid, routing=auto)
  R->>R: analyze_query: providers=[gcp, aws], comparison=True -> no provider filter
  R->>R: dense + BM25 -> RRF -> boosts -> max 2 per page
  R-->>A: 5 hits (gcp_006 p.9 table, azure_007 p.1 table, ...) in 66 ms, top cosine 0.815
  A->>A: evidence gate passed, build [S1..S5] within 1,200 tokens
  A->>L: chat(system + sources + question, temp 0, seed 42)
  L-->>A: "... is Google Cloud Marketplace [S2]" (1,214 in / 15 out)
  A->>A: resolve [S2] -> [azure_007 p.1]
  A->>G: guard_out(result, sources)
  G-->>A: grounded, cited
  A->>C: put(key, answer)
  A->>M: add(turn)
  A->>F: append log row
  A-->>U: answer + citations + tokens + latency
```

### 3.6 Error handling

| Failure | Where | Handling |
|---|---|---|
| LLM timeout, HTTP 408/409/425/429/5xx, connection error | `LLMClient.chat` | Up to 4 retries, exponential backoff (1, 2, 4, 8 s + jitter, max 30 s); 429 honours `Retry-After`; then `LLMError` |
| HTTP 4xx (bad model name, bad key) | `LLMClient.chat` | Not retried; `LLMError` with the server message |
| `LLMError` during answering | `answer()` | Returns "The answering model is unavailable right now; please retry.", `refused=True`, `error="llm:..."`, still logged |
| Thinking text from Qwen3 | `LLMClient` | `think: false`, `<think>` blocks stripped; thinking-only builds (qwen3:4b) rejected as default after testing |
| Unknown filter field / empty filter result | `Retriever.mask` / `answer()` | `ValueError` caught -> refusal with `error="retrieval:..."` (fail closed) |
| No relevant evidence | evidence gate | Refusal without an LLM call when the best cosine < 0.65 (calibrated in `results/e3_evidence_gate.md`) |
| Model ignores citation format | `resolve_citations` | `grounded=False` recorded; M4's output guardrail can block or rewrite |
| Rewriter echoes / drops the provider | `valid_rewrite` | Falls back to the deterministic provider swap or the rule-based context join |
| Blocked input (injection, PII, out-of-scope) | `guard_in` hook | Short refusal, no retrieval or LLM call, `error="blocked:<reason>"` |
| Corrupt cache line | `LLMClient._cache_get` | Skipped (half-written last line tolerated) |
| Offline tokenizer download | `count_tokens` | Falls back to characters / 4 and still runs |

## 4. Constraint-to-design mapping

| ID | Requirement | Design decision | Evidence |
|---|---|---|---|
| FR1 | Ingest >= 100 PDFs/PPTs | M1 pipeline, one process per document, 121 docs (120 PDF + 1 PPTX), 6,379 pages | `results/e1_corpus_inventory.md` |
| FR2 | Text, tables and images searchable | Tables -> Markdown, figures -> OCR/vector labels, one index for all modalities; modality metadata and boosts | E3: table R@5 0.273 -> 1.0, figure 0.818 -> 1.0; worked examples in `results/e3_retrieval_design.md` and the notebook |
| FR3 | P95 latency < 90 s | Exact in-memory search (~3 ms), no re-ranker by default, 1,200-token context budget, 1.7B model, evidence gate skips the LLM | E4 runs: 10-26 s per answered query on CPU; P50/P95 over the golden set by M3 (E6) |
| FR4 | DoS + guardrails < 6 s | Guard hooks run before retrieval and are timed separately (`guard_in_s`, `guard_out_s`); blocked queries skip retrieval and the LLM | Timing columns in `queries.csv`; with/without comparison by M3/M4 |
| FR5 | Self-improving prompts | `prompt_builder` hook and `variant` id let M4's optimisation loop swap prompts without code changes | M4's E8 log |
| NFR1 | Same query -> same result (5 runs) | Exact (non-approximate) search and deterministic ranking; temperature 0, seed 42, top_k 1; no chat history in the answering prompt; answer cache and LLM cache (switchable) | M3's consistency table (with and without cache) |
| NFR2 | Token-optimised | Chunks instead of pages (966 vs 2,768 input tokens for the same question), chunk title header removed, 1,200-token budget, refusal without an LLM call, memory answers source questions with 0 tokens, rule-based rewrites with 0 tokens, no history in the answering prompt, answer cache | `context_mode="pages"` baseline for M3's token table |
