# Part A report: Vector store, memory and retrieval; HLD and LLD (M2)

Report sections 6 (Task A2) and 7 (Task A3), plus the M2 parts of section 10 and the demo.
Numbers come from `part-a/results/` (E3, E4) and the executed notebook `notebooks/part_a_end_to_end.ipynb` (E10);
full design detail is in `part-a/docs/hld_lld.md`. All numbers are on the 35 dev questions until M3's golden set
lands; re-run `python src/e3_retrieval.py` to refresh them.

## 6. Vector store, memory and retrieval (Task A2)

**Vector store.** The 16,706 bge-small vectors (384-d, L2-normalised, 25 MB) are held in memory as one NumPy
matrix; search is an exact dot product (~1–3 ms per query). Metadata (the ontology fields `cloud_provider`,
`doc_type`, `service_category`, `framework_pillar`, `modality`, `doc_id`, `sensitivity`, `publication_date`) sits
in parallel NumPy columns, and filters are boolean masks applied **before** ranking, so a filtered search never
loses recall the way post-filtering an approximate index can. At this size a vector database (Chroma, FAISS,
Qdrant) would add a service and approximate search without a speed benefit; the index loads in 2–3 s.

**Retrieval strategy.** Hybrid search: dense cosine plus Okapi BM25 (own inverted index; hyphenated terms also
split) fused with Reciprocal Rank Fusion (k = 60), which needs no calibration between the two score scales. A
query analyser reads the question against the ontology: a single named provider in a non-comparison question
becomes a hard `cloud_provider` filter; cues such as *table*, *listed*, *diagram*, *architecture* boost the
matching modality (×1.3); equivalence questions (*equivalent*, *comparable*) keep all providers and boost
decision guides. At most two chunks per page are kept so the five sources cover more evidence. A cross-encoder
re-ranker is available but off by default.

**Multimodal fusion.** Tables (Markdown) and diagrams (labels + section heading) share the text embedding space
and the BM25 index, so one ranked list mixes modalities on merit. BM25 matters most for them: table cells and
diagram labels are exact names ("AppServiceSubnet", "REL 11", "NAT gateway") that dense vectors blur. Each source
reaches the LLM labelled with document, page and modality, and citations are resolved back to document and page.

**E3: text-only baseline vs multimodal and metadata-aware retrieval** (35 dev questions, k = 10):

| Config | R@1 | R@5 | R@10 | MRR@10 | Table R@5 | Figure R@5 | Search p50 |
|---|---|---|---|---|---|---|---|
| A Text-only chunks, dense (baseline) | 0.400 | 0.657 | 0.686 | 0.503 | 0.273 | 0.818 | <30 ms |
| B Text-only, hybrid | 0.486 | 0.686 | 0.714 | 0.568 | 0.273 | 0.818 | 4 ms |
| C Multimodal, dense | 0.600 | 0.886 | 0.943 | 0.720 | 0.909 | 0.909 | 2 ms |
| D Multimodal, BM25 | 0.771 | 0.943 | 1.000 | 0.848 | 1.000 | 1.000 | 1 ms |
| E Multimodal, hybrid RRF | 0.743 | 0.971 | 1.000 | 0.837 | 1.000 | 1.000 | 4 ms |
| G E + hard provider filter | 0.743 | 0.971 | 1.000 | 0.839 | 1.000 | 1.000 | 2 ms |
| **I E + auto routing (chosen)** | **0.743** | **0.971** | **1.000** | **0.846** | **1.000** | **1.000** | **3 ms** |
| H E + soft routing + re-ranker | 0.771 | 0.971 | 0.971 | 0.858 | 1.000 | 1.000 | 2.1–3.0 s |

Indexing tables and figures is the largest gain (R@5 0.657 → 0.886; tables 0.273 → 0.909); hybrid search adds
lexical precision (→ 0.971). Eleven of the 35 questions are found only once tables and figures are indexed (e.g.
*"What address range does the AppServiceSubnet use?"* — text-only miss, rank 1 as a table chunk). The provider
filter does not change recall on this set, because every cross-cloud question already names the right providers;
we keep it because without it a follow-up about AWS was answered from a Google Cloud page (E4). The re-ranker adds
+0.012 MRR for ~2–3 s per query on CPU, so it stays optional. Results are on the dev split that the design was
tuned on; the final numbers are reported on M3's held-out test split.

**Evidence gate.** The best cosine of in-scope questions is ≥ 0.796; for ten out-of-scope questions it is ≤ 0.578.
Below 0.65 the system refuses without calling the LLM (0 tokens, < 0.1 s).

**Memory design (E4).**

| Layer | Design | Cost |
|---|---|---|
| Short-term | Last 3 turns: question, standalone rewrite, answer, citations | — |
| Follow-up rewrite | Regex trigger; provider swaps ("What about Google Cloud?") rewritten by rule; other follow-ups by a 5-shot LLM rewrite, validated (must keep the named provider, must not echo) with a rule fallback | 0 tokens (rule) or ~300 in / ~20 out |
| Source questions | "Which document and page?" answered from stored citations | 0 tokens, no retrieval |
| Answering prompt | No chat history: the standalone question carries the context | saves 60–160 input tokens per follow-up in E4 |
| Long-term | Persistent answer cache keyed by normalised standalone question + model + prompt variant + retrieval settings; request-level LLM cache | 0 tokens on a hit, identical answer |

E4 (three conversations, eight turns, `results/e4_memory_transcript.md`) shows each decision with a control.
Without memory, *"And what about Google Cloud?"* gets a generic overview and *"Which document says that?"* is
refused. With the 1.7B model, LLM rewriting failed on provider swaps (it kept the old provider), so swaps became
a deterministic rule. Sending the chat history made the model copy its previous answer (Google's reliability
principles given as AWS's); removing the history and filtering to the named provider fixed it, and the final
answer cites the AWS Reliability Pillar, p. 12.

## 7. High-level and low-level design (Task A3)

*Insert the HLD flowchart, class diagram and sequence diagram from `docs/hld_lld.md` (export PNGs from
mermaid.live).*

**Components.** Ingestion (M1: PyMuPDF/python-pptx/RapidOCR → structure-aware chunks → bge-small) feeds the
in-memory index. The query path is one function, `answer(question, history)`: input guardrail (M4) → follow-up
rewrite → answer cache → query analysis → filtered hybrid retrieval → evidence gate → context assembly (top 5
chunks, 1,200-token budget, duplicated title lines removed) → prompt builder (M4 variants) → LLM client → citation
resolver → output guardrail (M4) → answer, memory update and one log row.

**Interfaces.** `answer()` returns `{answer, citations, chunk_ids, input_tokens, output_tokens, latency_s}` plus the
standalone question, refusal and grounding flags and a latency split (guard, rewrite, retrieval, LLM). M4 plugs in
through `set_guards(guard_in, guard_out)` and `prompt_builder(question, sources, history, plan)`; M3 reads
`results/logs/queries.csv`. All model calls go through one client (`llm_client.chat`): Ollama or any
OpenAI-compatible endpoint, temperature 0, seed 42, Qwen3 thinking off, tokens counted with the Qwen tokenizer,
retries with exponential backoff on 429/5xx, and an optional response cache.

**Error handling.** Retries then a clear "model unavailable" refusal; non-retryable 4xx surface the server message;
unknown filter fields fail closed; empty or irrelevant retrieval is refused before the LLM; a rewrite that fails
validation falls back to a rule; every outcome, including errors, is logged.

**Constraint-to-design mapping.**

| ID | Design decision | Evidence |
|---|---|---|
| FR1 | M1 ingestion of 121 documents | E1 inventory |
| FR2 | One index for text, tables (Markdown) and figures (labels); modality metadata and boosts | E3 per-modality table; notebook §2 worked examples (text: SYN cookies, aws_080; table: Marketplace mapping, azure_007/azure_006; figure: Transit Gateway, aws_124 p.1) |
| FR3 | ~3 ms exact search, no re-ranker, 1,200-token context, Qwen3-1.7B, refusal without LLM | 2–26 s per answered query on an 18-core CPU (E4, notebook); P95 over the golden set by M3 |
| FR4 | Guardrails as timed hooks before retrieval; blocked queries skip retrieval and the LLM | `guard_in_s`/`guard_out_s` columns; M3/M4 with/without table |
| FR5 | `prompt_builder` + `variant` hooks for M4's optimisation loop | M4 E8 |
| NFR1 | Exact search, deterministic ranking, temperature 0 + seed + top_k 1, no history in the answering prompt, switchable caches | M3 consistency table |
| NFR2 | Chunks instead of pages (−50% input tokens on the notebook examples: 2,502 → 1,258), refusal and memory answers at 0 tokens, rule rewrites at 0 tokens | notebook §6; M3 token table |

## 10. Non-functional results (M2 inputs for M3)

* Answered-query latency on CPU (Qwen3-1.7B, Ollama, Q4_K_M, 18 cores): 2–26 s with chunk context; the naive
  whole-page baseline took 40–53 s for the same questions (part of the gap in the notebook is Ollama's prompt cache;
  with neither prompt cached, LLM time was 17.2 s for chunks vs 48.6 s for pages). Retrieval P95 < 0.1 s.
* Ollama reuses the KV cache for an identical prompt prefix, so a repeated question can drop from ~18 s to ~2–3 s;
  latency runs should interleave questions or report this effect.
* Qwen3-4B (the thinking build on Ollama) ignored `think: false`, wrote its reasoning into the answer and ran at
  8 tokens/s; it was rejected as the answering model.

## Demo segment (M2, ~2 minutes)

1. `python src/retrieve.py "What address range does the AppServiceSubnet use?"`: a table chunk at rank 1, scores.
2. Notebook §2: one text, one table and one figure question with document and page.
3. Notebook §5: "What is the Azure equivalent of AWS Marketplace?" → "And what about Google Cloud?" → "Which
   document says that?" (rule rewrite, answer from memory at 0 tokens).
4. Notebook §6: tokens and latency, chunks vs whole pages; the chocolate-cake question refused in < 0.1 s.

## A6 M2 contribution and lesson

**Contribution.** Shubhra (2025PAML620), M2 vector store, memory and retrieval: the in-memory vector store with
metadata filters, hybrid search (dense + BM25 fused with RRF) with ontology-based query routing, the evidence gate,
conversation memory with follow-up rewriting and the answer cache, the shared LLM client, the `answer()` pipeline
with the guardrail and prompt hooks used by M4, experiments E3, E4 and E10, the HLD/LLD document, the end-to-end
notebook, and report sections 6, 7 and the M2 parts of section 10.

**Individual lesson.** The biggest gains came from the simplest parts. Indexing tables and diagrams as text and
adding BM25 keyword search raised Recall@5 from 0.66 to 0.97 (tables from 0.27 to 1.0). The neural re-ranker added
only +0.012 MRR for 2–3 seconds per question, so I left it off. What surprised me was how easily the small 1.7B
model went wrong in the conversation. When asked "And what about Google Cloud?" it kept the old provider. When I
sent it the chat history, it copied its previous answer. Making the provider swap a fixed rule and removing the
history from the prompt fixed both, and I found each problem only by running a scripted conversation against a
no-memory control. Next time I would measure on a held-out question set from the start, because I tuned the
retrieval design on the same dev questions I reported on.
