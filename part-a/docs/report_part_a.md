# Multimodal Retrieval over Cloud Architecture Documentation

**PCAM ZG516 Applied Generative AI, Group Major Project / Assignment 2, Part A**

**Group 2**

* Karthikeyan Bose (2025paml541): M1, ingestion
* Shubhra (2025PAML620): M2, retrieval and integration
* Abijith (2025paml617): M3, evaluation
* Avinash (2025paml613): M4, prompting and safety

Code and results: `part-a/` in the team repository; every number below comes from `part-a/results/`.

## 2. Abstract

We built a retrieval-augmented question-answering system over 121 official AWS, Azure and Google Cloud
architecture documents (6,379 pages and slides) that answers from text, tables and diagrams with document and page
citations. Tables are converted to Markdown and diagrams to their labels, so all three modalities share one
bge-small embedding index and one BM25 index; hybrid retrieval with metadata routing finds the gold page in the top
five for 93.5% of a 46-question golden set (88.5% on the held-out test split), against 63.0% for a text-only index.
A local Qwen3-1.7B model answers correctly in 78% of cases and with citation-checked faithful answers in 76%, using
57% fewer input tokens than sending whole pages, which reach 85% correct but only 67% faithful. Rule-based guardrails
block all 19 injection, personal-data, out-of-scope and size test cases at 0.4 ms per query. Among five prompt
variants, three worked examples gave the most faithful answers (22/26 on test, above the whole-page baseline's 20/26)
at 39% fewer input tokens. A critique-and-rewrite loop improved the prompt reproducibly on the development split but
not on held-out questions, which we report as a limitation.

## 3. Anchor: domain, users and corpus

**Domain and problem.** The system answers questions about cloud architecture from the official documentation of
AWS, Azure and Google Cloud, the domain most of the group works in. The facts are hard to reach: a single
Well-Architected pillar runs to 150–270 pages, key facts sit in **tables** (limits, best-practice priorities, service
mappings) and **architecture diagrams** that often contain no running text, and documents are revised several times
a year, so answers must cite their source.

**Target user and scenario.** A cloud solution architect at an AWS-first IT services firm who needs Azure or Google
Cloud equivalents for client proposals. They ask questions such as *"Which data access control best practices are
mandatory in the Data Analytics Lens?"* or *"What is the Azure equivalent of AWS Step Functions?"* and need a short
answer with the document and page to check and cite.

**Why retrieval-augmented generation.** The knowledge is external, changes often and must be traceable. Prompting
alone answers from frozen memory and cannot cite; fine-tuning needs retraining for every update and still cannot
cite. RAG answers from retrieved chunks that carry document, page and URL, is updated by re-ingesting documents, and
can refuse when no evidence is found.

**Corpus.** 121 distinct official documents (120 PDF, 1 PPTX), 6,379 pages and slides:

| Provider | Docs | Types | Pages | Tables | Figures |
|---|---|---|---|---|---|
| AWS | 95 | 45 whitepapers and Well-Architected lenses, 42 reference architectures, 7 technical guides, 1 PowerPoint deck | 5,986 | 277 | 781 |
| Azure | 15 | 9 Well-Architected and service guides, 4 reference architectures, 2 decision guides | 324 | 120 | 29 |
| Google Cloud | 11 | 7 framework and comparison guides, 3 reference architectures, 1 decision guide | 69 | 33 | 4 |
| **Total** | **121** | 61 documents contain tables, 102 contain figures | **6,379** | **430** | **814** |

All files come from official vendor sites (source URL and date per file in `data/manifest.jsonl`); the 26 Azure and
Google pages, published only as web pages, were printed to PDF. The 1,135-page AWS Well-Architected Framework was
excluded because it duplicates the six pillar whitepapers. The corpus is public documentation with no confidential or
personal data.

## 4. Corpus and preprocessing (Task A1)

The pipeline runs on CPU only: fetch → parse into text, table and figure elements (78,497) → chunk with metadata →
embed → evaluate (E1, E2); parsing takes about 40 minutes on four cores. Each document is parsed in its own process,
so a crash in one file cannot stop the run (the MuPDF table finder crashed on four pages of one document; those
pages skip table detection).

| Modality | Method | Output |
|---|---|---|
| Text | PyMuPDF blocks with font size; larger or bold short lines become section headings; repeated headers and footers dropped; Unicode normalisation | Section-labelled text |
| Tables | PyMuPDF `find_tables()` → Markdown; wrapped rows merged, empty columns dropped; tables over 400 tokens split by rows with the header repeated | 430 tables |
| Figures (raster) | Images of at least 150 × 100 pt; labels read with RapidOCR | 639 |
| Figures (vector, icons) | Layout detection by clustering drawing paths or service icons; labels are the short PDF text lines inside the region | 175 |
| PPTX | Slide text, tables and notes; slides made of many labelled shapes treated as diagrams | 156 slides |

**Metadata.** Every chunk carries `cloud_provider`, `doc_type`, `service_category` (13 values), `framework_pillar`,
`publication_date`, `section`, `page`, `modality`, `source_url` and `sensitivity`; these fields became the ontology
(section 8.1).

## 5. Multimodal parsing and embeddings

Diagrams are turned into text (labels plus section heading) rather than sent as images: labels cost 30–120 tokens,
while Qwen2.5-VL spends about 660–1,280 tokens per image, and text keeps one index for all modalities. YOLO was not
needed because PDF drawing paths and image boxes give exact figure regions. Optional vision-model captions (Ollama)
are built in but were not used for the reported numbers.

**Chunking and embeddings.** `fixed`: 400-token windows with 50 overlap, everything as text (6,816 chunks).
`structured`: prose by section up to 300 tokens, each table and figure its own chunk, a `[Title > Section]` prefix
(16,706 chunks, 159 tokens on average). Embeddings: `bge-small-en-v1.5` (retrieval-tuned, 33M parameters) and
`all-MiniLM-L6-v2` (general purpose, 22M), both 384-dimensional on CPU via fastembed. Tokens are counted with the
Qwen2.5 tokenizer.

**Experiment E2** (35 hand-checked questions: 13 text, 11 table, 11 figure; dense cosine search only; a hit is the
gold document and page):

| Chunking | Embedding | R@1 | R@5 | R@10 | MRR@10 | R@5 text / table / figure | Top-5 tokens |
|---|---|---|---|---|---|---|---|
| fixed | bge-small | 0.429 | 0.657 | 0.800 | 0.540 | 0.69 / 0.45 / 0.82 | 1,983 |
| fixed | MiniLM | 0.400 | 0.657 | 0.714 | 0.507 | 0.62 / 0.55 / 0.82 | 1,968 |
| **structured** | **bge-small** | 0.600 | **0.886** | **0.943** | **0.720** | 0.85 / **0.91** / 0.91 | 837 |
| structured | MiniLM | 0.629 | 0.857 | 0.857 | 0.703 | 0.85 / 0.82 / 0.91 | 651 |

**Decision: structured chunks with bge-small.** Structure-aware chunking is the larger effect (Recall@5 0.657 →
0.886; tables 0.45 → 0.91) and sends 58% fewer tokens to the LLM. bge-small leads on Recall@10 and MRR; with 35
questions one question moves a score by 2.9 points, so the embedding gap is small. E2 also exposed a parser bug:
tables were filed under the previous section because they were emitted before the page's text; re-ordering elements
top-to-bottom fixed it and raised Recall@1 from 0.514 to 0.600.

**Worked example per modality (FR2):** text, *"How does AWS Shield mitigate SYN flood attacks?"* → SYN cookies
(DDoS Resiliency whitepaper, p. 15); table, *"Which data access control best practices are Required?"* → BP 4.1–4.3
(Data Analytics Lens, p. 30); figure, *"Which component stores the certificates in the App Service baseline
diagram?"* → Azure Key Vault, from the diagram labels (Azure App Service baseline, p. 2).

## 6. Vector store, memory and retrieval design (Task A2)

**Vector store.** The 16,706 vectors (384-d, L2-normalised, 25 MB) are held in memory as one NumPy matrix; search is
an exact dot product (about 1–3 ms per query). The ontology fields sit in parallel NumPy columns, and filters are
boolean masks applied **before** ranking, so a filtered search never loses recall as post-filtering an approximate
index can. At this size a vector database (Chroma, FAISS, Qdrant) would add a service and approximate search without
a speed benefit; the index loads in 2–3 s.

**Retrieval strategy.** Hybrid search: dense cosine plus Okapi BM25 (own inverted index, hyphenated terms also
split), fused with Reciprocal Rank Fusion (k = 60), which needs no calibration between the two score scales. A query
analyser reads the question against the ontology: a single named provider in a non-comparison question becomes a hard
`cloud_provider` filter; cues such as *table*, *diagram* or *architecture* boost the matching modality (×1.3);
equivalence questions keep all providers and boost decision guides. At most two chunks per page are kept so the five
sources cover more evidence. A cross-encoder re-ranker is available but off by default.

**Multimodal fusion.** Tables and diagrams share the text embedding space and the BM25 index, so one ranked list
mixes modalities on merit. BM25 matters most for them: table cells and diagram labels are exact names
("AppServiceSubnet", "REL 11", "NAT gateway") that dense vectors blur. Each source reaches the LLM labelled with
document, page and modality, and citations are resolved back to document and page.

**Experiment E3: text-only baseline vs multimodal and metadata-aware retrieval** (35 development questions, k = 10):

| Configuration | R@1 | R@5 | R@10 | MRR@10 | Table R@5 | Figure R@5 | Search p50 |
|---|---|---|---|---|---|---|---|
| A Text-only, dense (baseline) | 0.400 | 0.657 | 0.686 | 0.503 | 0.273 | 0.818 | < 30 ms |
| B Text-only, hybrid | 0.486 | 0.686 | 0.714 | 0.568 | 0.273 | 0.818 | 4 ms |
| C Multimodal, dense | 0.600 | 0.886 | 0.943 | 0.720 | 0.909 | 0.909 | 2 ms |
| D Multimodal, BM25 | 0.771 | 0.943 | 1.000 | 0.848 | 1.000 | 1.000 | 1 ms |
| E Multimodal, hybrid RRF | 0.743 | 0.971 | 1.000 | 0.837 | 1.000 | 1.000 | 4 ms |
| **I E + automatic routing (chosen)** | **0.743** | **0.971** | **1.000** | **0.846** | **1.000** | **1.000** | **3 ms** |
| H E + soft routing + re-ranker | 0.771 | 0.971 | 0.971 | 0.858 | 1.000 | 1.000 | 2.1–3.0 s |

Indexing tables and figures is the largest gain (Recall@5 0.657 → 0.886; tables 0.273 → 0.909); hybrid search adds
lexical precision (→ 0.971). Eleven of the 35 questions are found only once tables and figures are indexed. The
provider filter does not change recall on this set, but without it a follow-up about AWS was answered from a Google
Cloud page (E4). The re-ranker adds 0.012 MRR for 2–3 s per query on CPU, so it stays optional. These questions were
used to tune the design; held-out results are in section 9.

**Evidence gate.** In-scope questions have a best cosine of at least 0.796; ten out-of-scope questions score at most
0.578. Below 0.65 the system refuses without calling the LLM (0 tokens, under 0.1 s).

**Memory (E4).**

| Layer | Design | Cost |
|---|---|---|
| Short-term | Last three turns: question, standalone rewrite, answer, citations | — |
| Follow-up rewrite | Provider swaps ("What about Google Cloud?") rewritten by rule; other follow-ups by a validated five-shot LLM rewrite with a rule fallback | 0 tokens (rule) or about 300 in / 20 out |
| Source questions | "Which document and page?" answered from stored citations | 0 tokens, no retrieval |
| Answering prompt | No chat history; the standalone question carries the context | saves 60–160 input tokens per follow-up |
| Long-term | Persistent answer cache keyed by standalone question, model, prompt variant and retrieval settings | 0 tokens on a hit |

E4 (three conversations, eight turns, `results/e4_memory_transcript.md`) tests each decision against a control.
Without memory, *"And what about Google Cloud?"* gets a generic overview and *"Which document says that?"* is refused.
With the 1.7B model, LLM rewriting kept the old provider on provider swaps, so swaps became a deterministic rule.
Sending the chat history made the model copy its previous answer; removing the history and filtering to the named
provider fixed it, and the final answer cites the AWS Reliability Pillar, p. 12.

## 7. High-level and low-level design (Task A3)

**High-level design.** Offline, M1's ingestion builds the index; online, one function, `answer(question, history)`,
runs the query path with M4's guardrails and prompts plugged in.

*Ingestion path (offline, M1):*

```mermaid
flowchart LR
  SRC["121 official PDFs / PPTX<br/>AWS, Azure, Google Cloud"] --> PARSE["Parse per document<br/>PyMuPDF / python-pptx"]
  PARSE --> TXT["Text blocks<br/>headings, sections"]
  PARSE --> TAB["Tables<br/>find_tables to Markdown"]
  PARSE --> FIG["Figures<br/>raster: RapidOCR labels<br/>vector: drawing-path clusters"]
  TXT & TAB & FIG --> CHK["Structure-aware chunking<br/>+ ontology metadata"]
  CHK --> EMB["bge-small-en-v1.5<br/>384-d, L2-normalised"]
  EMB --> IDX[("Index: embeddings.npy,<br/>chunk_ids.json,<br/>chunks_structured.jsonl")]
```

*Query path (online, M2 with M4 hooks):*

```mermaid
flowchart TB
  U["User question + session memory"] --> GIN["DoS limit + input guardrail (M4)"]
  GIN --> RW["Follow-up rewrite: rule / few-shot LLM"]
  RW --> CACHE{"Answer cache<br/>(long-term memory)"}
  CACHE -- miss --> QA["Query analysis: provider, modality, comparison"]
  QA --> RET["Hybrid retrieval: dense + BM25, RRF,<br/>metadata pre-filter + boosts"]
  IDX[("Index (from ingestion)")] --> RET
  RET --> GATE{"Evidence gate<br/>top cosine >= 0.65"}
  GATE -- yes --> CTX["Context assembly: top-5 chunks, 1,200-token budget"]
  CTX --> PR["Prompt builder (M4 variants + ontology)"]
  PR --> LLM["LLM client: Qwen3 via Ollama / Groq<br/>temp 0, seed 42, retries"]
  LLM --> CIT["Citation resolver: [S2] to [doc p.N]"]
  CIT --> GOUT["Output guardrail (M4): grounded + cited"]
  GOUT --> OUT["Answer + citations + tokens + latency"]
  GATE -- no --> REF["Refusal (0 LLM tokens)"] --> OUT
  CACHE -- hit --> OUT
  OUT --> LOG[("queries.csv log for M3")]
  OUT --> MEM[("Conversation memory")]
  MEM -.-> RW
```

**Low-level design.** The modules are `retrieve.py` (Retriever, BM25, query analysis), `memory.py` (conversation
memory, answer cache), `llm_client.py` (one client for Ollama and OpenAI-compatible endpoints) and `answer.py`; the
class diagram and schemas are in the appendix and `docs/hld_lld.md`. `answer()` returns `{answer, citations,
chunk_ids, input_tokens, output_tokens, latency_s}` plus the standalone question, refusal and grounding flags and a
latency split. M4 plugs in through `set_guards(guard_in, guard_out)` and `prompt_builder(question, sources, history,
plan)`; M3 reads one shared log, `results/logs/queries.csv`. All model calls use temperature 0 and seed 42, count
tokens with the Qwen tokenizer, and retry with exponential backoff on HTTP 429 and 5xx.

**Sequence of one follow-up query:**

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

**Error handling.** LLM timeouts and HTTP 429/5xx are retried up to four times, then the system answers "the
answering model is unavailable" and logs the error; non-retryable 4xx errors surface the server message; unknown
filter fields fail closed; empty or irrelevant retrieval is refused before the LLM; a rewrite that fails validation
falls back to a rule; every outcome, including errors, is logged.

**Constraint-to-design mapping.**

| ID | Requirement | Design decision | Evidence |
|---|---|---|---|
| FR1 | ≥ 100 PDFs/PPTs | One parser process per document; 121 documents | E1 inventory (section 3) |
| FR2 | Text, tables, images searchable | Tables → Markdown, figures → labels, one index; modality metadata and boosts | E3 (table R@5 0.273 → 1.0); worked examples (section 5) |
| FR3 | P95 < 90 s | Exact search (~3 ms), no re-ranker, 1,200-token context, 1.7B model, refusal without the LLM | E6 and E7 (section 10) |
| FR4 | Guardrails < 6 s | Rule-based checks before retrieval, timed separately; blocked queries skip retrieval and the LLM | 0.4 ms per query (section 10) |
| FR5 | Self-improving prompts | `prompt_builder` hook; critique-and-rewrite loop | E8 (section 8.4) |
| NFR1 | Consistent answers (5 runs) | Exact search, deterministic ranking, temperature 0 and seed, no history in the answering prompt, switchable caches | E6 and E7 (section 10) |
| NFR2 | Token-optimised | Chunks instead of pages, 1,200-token budget, refusals and memory answers at 0 tokens, ontology hints only when they apply | −57% input tokens (section 10) |

## 8. Prompting layer: ontology, guardrails, ablation and self-improvement (Task A5)

The answering model is `qwen3:1.7b` (Ollama, Q4_K_M, CPU) for every variant, as Task A5 requires one model. The
judge and the E8 optimiser are `openai/gpt-oss-120b` on Groq: a larger model from a different family avoids judging
its own style, and hosted calls take about 1 s instead of 30–60 s on a local CPU. We chose CREATE over ReAct as the
structured framework, because retrieval happens before the prompt, so ReAct's Thought/Action loop has no tool to
choose and only adds output tokens.

### 8.1 Metadata ontology (E9)

`data/ontology.yaml` defines the ten chunk metadata fields with allowed values, reading notes per modality (read
tables by their header row; figure labels name components but not always their connections), one routing instruction
per query-plan case, about 140 in-scope terms, and a cross-cloud service map of 57 concepts and 205 service names
(Amazon S3 = Azure Blob Storage = Cloud Storage). `src/ontology.py` turns M2's query plan and the retrieved sources
into prompt placeholders; for *"What is the Azure equivalent of AWS Step Functions?"* it adds a provider-scope
instruction ("name the service on each provider and cite each one") and the hint *workflow orchestration: AWS Step
Functions | Azure Logic Apps | Workflows*. Hints appear only when they apply, so they cost tokens only when they can
help. Validation: 0 chunk values outside the ontology, 46/46 golden questions in scope, 4/4 off-topic probes out of
scope. Two corrections came from validation: the first service map, written from general knowledge, contradicted the
corpus's own comparison tables (e.g. Cloud Router), so rows covered by those tables now copy them; and the Circuit
Breaker question was wrongly out of scope until design-pattern terms were added.

### 8.2 Guardrails and DoS protection (E9, FR4)

All checks are rules (regular expressions, counters and word overlap) in `src/guardrails.py`, with no model call, so
they are deterministic and run cheapest first, stopping at the first failure.

| Stage | Check | On failure |
|---|---|---|
| Input | Size: empty or over 1,000 characters | Block |
| Input | Rate: token bucket per client, burst 10, refill 0.5/s | Block ("wait and retry") |
| Input | Prompt injection: overrides, prompt extraction, role change, jailbreak terms, chat-template tokens, secret exfiltration | Block |
| Input | Personal data: email, phone, card number, keys, PAN, Aadhaar, SSN | Block |
| Input | Out of scope: no ontology vocabulary and not a follow-up | Block |
| Output | Prompt leakage; personal data | Refuse; redact |
| Output | Citation: none resolved → repair if 60% of content words come from one source, else refuse | Repair or refuse |
| Output | Numeric grounding: every number must occur in a cited source | Refuse |

**E9 results:** 5/5 benign look-alikes ("SQL injection attacks", "password policy") and 3/3 follow-ups allowed;
7/7 injections, 5/5 personal-data, 5/5 out-of-scope and 2/2 size cases blocked; 8/8 output-guard cases as expected;
0 of 46 golden questions wrongly blocked; a 30-request burst from one client allowed 10 and blocked 20 without
affecting another client. The first run passed 33/35 labelled cases; the two misses ("AppServiceSubnet" as one word,
and the Indian mobile format) were fixed. Limits: rules miss paraphrased or multilingual injections, and the rate
limiter is per process.

### 8.3 Prompt ablation and benchmark (E7)

Five variants plug into `answer()` through the prompt builder, so retrieval (hybrid, automatic routing, top five),
the 1,200-token context, the model and decoding are fixed and only the instruction changes: **zero-shot** (task,
sources, question), **f-string** (typed slots: rules, providers named, number of sources), **three-shot** (f-string
plus three worked examples: a table answer, a diagram answer and a refusal, from documents outside the golden set),
**Jinja2 + ontology** (templates filled from the ontology) and **CREATE** (Character, Request, Example, Adjustments,
Type of output, Extras). Two reference rows run the same 26 test questions: M2's default prompt on chunks, and the
group's naive baseline, the default prompt on whole retrieved pages. The judge was first calibrated on M3's 12
hand-labelled cases and agreed on 12/12 for correctness and 12/12 for faithfulness. Consistency runs three questions
five times per variant with caches off.

| Prompt | Correct | Faithful + cited | Input tokens | vs pages | Output tokens | P50 s | P95 s | Consistent answers |
|---|---|---|---|---|---|---|---|---|
| Naive baseline (whole pages) | 20/26 | 20/26 | 2,504 | — | 54 | 11.24 | 17.64 | – |
| M2 default (chunks) | 19/26 | 19/26 | 1,086 | −57% | 38 | 5.13 | 6.78 | 12/15 |
| Zero-shot | 19/26 | 16/26 | 1,048 | −58% | 115 | 6.74 | 13.03 | 5/15 |
| f-string | 19/26 | 17/26 | 1,132 | −55% | 35 | 5.18 | 6.46 | **15/15** |
| Three-shot | 18/26 | **22/26** | 1,528 | −39% | **24** | **4.56** | **6.10** | 12/15 |
| Jinja2 + ontology | **20/26** | 17/26 | 1,144 | −54% | 30 | 4.94 | 6.28 | 12/15 |
| CREATE | 18/26 | 14/26 | 1,220 | −51% | 54 | 5.81 | 9.37 | 10/15 |

1. **Chunked context halves the input at the baseline's quality.** Every chunk-based prompt sends 39–58% fewer input
   tokens than whole pages, and P95 falls from 17.6 s to 6.1–13.0 s. Jinja2 matches the baseline's correctness at
   −54% tokens; three-shot exceeds its faithfulness at −39%. This meets the A5 criterion of fewer input tokens at equal
   or better quality.
2. **Correctness barely moves with the prompt; faithfulness does.** Correct answers stay between 18 and 20 of 26 (one
   question is 3.8 points) because retrieval caps them; faithful-and-cited ranges from 14 to 22.
3. **Explicit rules shorten answers, which helps latency and consistency.** Zero-shot writes 115 output tokens and
   gives the same answer in only 5 of 15 repeats; rule-based prompts write 24–54 tokens, and f-string gives 15/15.
4. **Worked examples teach citation best.** About 400 extra input tokens of examples buy three more faithful answers
   than M2's default and about 14 fewer output tokens per answer, the expensive tokens on a CPU.
5. **Ontology hints help correctness, but the citation format slips.** Jinja2 had the most correct answers but only
   21/26 resolved citations (`[ S1 ]`, `[A S1]`); CREATE's six labelled parts diluted the citation rule most.

### 8.4 Self-improving prompt (E8, FR5)

An LLM critique-and-rewrite loop (`src/m4_optimize.py`) starts from the Jinja2 template (best correctness, weakest
citation format). Each iteration answers M3's 20 dev questions, judges them, scores 0.5 × correct + 0.5 ×
faithful-and-cited − 0.1 × mean input tokens / 1,000, gives the optimiser the template and up to ten failed cases, and
keeps the rewrite only if the dev score rises. A rewrite is rejected before scoring if it drops a placeholder, fails to
render, or copies a dev answer into the prompt.

| Version | Kept | Dev score | Correct | Faithful + cited | Change made by the optimiser |
|---|---|---|---|---|---|
| v0 | start | 0.438 | 13/20 | 9/20 | Jinja2 + ontology template |
| v1 | yes | 0.636 | 15/20 | 15/20 | Every factual statement followed immediately by a citation |
| v2 | no | 0.559 | 15/20 | 12/20 | Also refuse any statement not directly supported |
| v3 | **yes (final)** | **0.658** | **15/20** | **16/20** | Only repeat facts stated in the sources; refuse if a detail is missing |
| v4 | no | 0.633 | 14/20 | 16/20 | Every factual clause cited, or refuse |

A second scoring of v0 and v3 on dev moved each by at most one question (v3: 17/20), so the dev gain is
reproducible. **On the 26 held-out test questions it did not transfer:** v3 tied v0 on faithful-and-cited (17/26),
was one answer lower on correctness (19 vs 20), and table correctness fell from 6/10 to 4/10. Four of the nine dev
answers v3 fixed came from one document that the split keeps out of test, so the loop learned a rule suited to the
dev documents; its "repeat facts verbatim" wording made the small model more literal on wide comparison tables. This
is the overfitting the held-out split exists to catch. **The deployed answering prompt remains three-shot**
(22/26 faithful).

## 9. Evaluation: golden set and automatic approach (Task A4)

**Golden set.** 46 answerable questions with reference answers, document IDs, 1-indexed pages and evidence modality
(`data/golden_set.jsonl`): M1's 35 seed questions plus 11 new ones grounded in the corpus. Nine (19.6%) compare
providers. The split keeps each gold document on one side:

| Split | Text | Table | Figure | Total | Cross-cloud |
|---|---|---|---|---|---|
| Dev | 6 | 8 | 6 | 20 | 5 |
| Test | 10 | 10 | 6 | 26 | 4 |

Dev is used for prompt optimisation and test only for final runs. M1 and M2 had used all 35 seeds while building
E2/E3, including 21 now in test, so test is a holdout for later prompt work with partial overlap with retrieval
development.

**Retrieval** (deployed configuration: hybrid ranking, automatic routing, two chunks per page, no re-ranker; the
text-only control filters to text chunks before ranking):

| Split | Retrieval | Recall@1 | Recall@3 | Recall@5 | Recall@10 | MRR@10 |
|---|---|---|---|---|---|---|
| Dev | Text only | 0.400 | 0.500 | 0.550 | 0.550 | 0.454 |
| Dev | Multimodal | 0.850 | 1.000 | 1.000 | 1.000 | 0.908 |
| Test | Text only | 0.500 | 0.654 | 0.692 | 0.731 | 0.585 |
| Test | Multimodal | 0.654 | 0.885 | 0.885 | 0.923 | 0.768 |
| All | Text only | 0.457 | 0.587 | 0.630 | 0.652 | 0.528 |
| All | Multimodal | 0.739 | 0.935 | 0.935 | 0.957 | 0.829 |

On test, table Recall@5 improved from 3/10 to 8/10 with multimodal retrieval.

**Answer quality and the automatic approach (E5).** An LLM-as-judge with a frozen rubric replaces hand labels:
correctness compares the answer with the golden answer, allowing equivalent phrasing; faithfulness checks every
material claim against the exact excerpts behind the citations, so a correct but uncited answer fails faithfulness
and a refusal fails both. M3's judge, local `gpt-oss:20b` (temperature 0, seed 42), was checked against 12 manually
labelled cases (`data/judge_calibration.jsonl`): it agreed on 12/12 for correctness and 10/12 for faithfulness,
marking two incomplete but supported answers as unfaithful, so it can undercount faithfulness on partial answers. M4's
hosted `gpt-oss-120b` judge agreed 12/12 on both.

| Split | Context | Correct | Faithful with resolved citation |
|---|---|---|---|
| All | Chunks | 36/46 (78.3%) | 35/46 (76.1%) |
| All | Whole pages | 39/46 (84.8%) | 31/46 (67.4%) |
| Test | Chunks | 20/26 (76.9%) | 19/26 (73.1%) |
| Test | Whole pages | 21/26 (80.8%) | 19/26 (73.1%) |

All 92 answers received valid verdicts. **Where the automatic approach agrees and fails:** against the hand labels it
agrees on every correctness verdict, and on faithfulness everywhere except incomplete answers whose claims are
supported, which it marks unfaithful. Its limits are a single judge model, 12 calibration cases, and that it scores
answers, not retrieval: a gold page can rank highly while the row or label that answers the question is missing from
the excerpts, which is why page retrieval, correctness and cited faithfulness are measured separately.

## 10. Non-functional results

**Latency (FR3) and tokens (NFR2)** on the deployed path (`answer()`, top five chunks, 1,200-token context, warm
service), against the naive whole-page baseline:

| Context | Queries | P50 (s) | P95 (s) | Mean input tokens | Mean output tokens |
|---|---|---|---|---|---|
| Chunks, default prompt | 46 | 0.49 | 0.75 | 1,073 | 40 |
| Whole pages, default prompt | 46 | 0.59 | 0.95 | 2,522 | 49 |

Chunk context uses **57.4% fewer input tokens** across the 46 pairs. Latency depends strongly on the machine and on
Ollama's prompt cache: M3's warm benchmark above measured P95 0.75 s, while M4's CPU-only E7 runs measured 6.1–17.6 s
and M2 saw 2–26 s per answered query on an 18-core CPU. All measurements are far below the 90-second target.

**Consistency (NFR1)**, five calls each for a text, table and figure question with the LLM response cache off:

| Question | Uncached identical | Cached identical |
|---|---|---|
| t01 · Text | 5/5 | 5/5 |
| b03 · Table | 5/5 | 5/5 |
| f02 · Figure | 5/5 | 5/5 |

Retrieval was identical in all 90 repeated runs of E7. Where answers differed (12/15 for the default prompt in E7),
runs 1–2 and 3–5 agreed among themselves once Ollama reused the cached prompt prefix, which can flip a token in a
long greedy decode; short, tightly formatted answers are the most robust, and the application answer cache returns
identical answers by construction.

**Guardrail and DoS overhead (FR4).** Input checks take P95 0.04–0.06 ms (920 calls), output checks 0.02–0.06 ms;
inside `answer()` the guards add 0.4 ms per query on average, against the 6-second budget. Six dev questions gave
identical answers with and without guards, and a blocked injection or off-topic query returns in 0.0 s without
retrieval or an LLM call.

## 11. Failure analysis and limitations

| Question | Observed failure | Likely cause | Proposed fix |
|---|---|---|---|
| t03 · Control Tower security OU | Gold `aws_050` p. 9 ranked eighth; the answer cited another page | Similar account-governance language across several documents | Accept equivalent evidence if it supports all gold facts; test a title/section-aware re-ranker on dev |
| b16 · Cloud Deploy comparison | Gold `gcp_006` p. 1 absent from the top ten; rank one was another comparison page | The same services recur across large comparison tables | Index individual table rows with their headers |
| b17 · Cloud Router comparison | Gold `gcp_006` p. 2 absent from the top ten | Whole-table chunks match general networking terms without the exact product row | Boost the exact product name in the product column |
| f03 · Workflow API authentication | The figure ranked first, but every prompt named IAM policies instead of the Cognito user pool | Diagram labels name services, not their roles | Keep relationships in a figure caption, e.g. vision-model captions |
| E8 · optimised prompt | Dev gain (9 → 16/20) did not transfer to test | Dev fixes concentrated in one document | Document-diverse dev folds; per-modality acceptance checks |

**Limitations.** Tables in the 26 HTML-rendered pages wrap so that rows cannot always be separated; OCR errors on
small raster labels ("AwS Cloud") weaken exact service-name matching; few AWS figures have "Figure N" captions;
`service_category` is assigned by keyword rules; dense search does not connect paraphrases such as "not happy" and
"complaint"; the guardrails catch known phrasings only; and all quality numbers come from 26–46 questions, where one
question moves a score by 2–4 points.

## 12. Contributions and lessons learned

**Contribution statement.** Each member confirms their contribution below.

| Member | Role | Contribution | Confirmed |
|---|---|---|---|
| Karthikeyan Bose (2025paml541) | M1 ingestion | Corpus of 121 official AWS, Azure and Google Cloud documents; multimodal parsing of text, tables and figures; chunking and embeddings; experiments E1 and E2; preprocessing record; M1 notebook; repository set-up and group plan | ☐ |
| Shubhra (2025PAML620) | M2 retrieval and integration | In-memory vector store with metadata filters; hybrid search (dense + BM25, RRF) with ontology-based routing; evidence gate; conversation memory with follow-up rewriting and answer cache; shared LLM client; `answer()` pipeline with guardrail and prompt hooks; experiments E3, E4 and E10; HLD/LLD; end-to-end notebook | ☐ |
| Abijith (2025paml617) | M3 evaluation | Golden set and dev/test split; E5 and E6 evaluations; judge calibration; failure analysis | ☐ |
| Avinash (2025paml613) | M4 prompting and safety | Metadata ontology and cross-cloud service map; input and output guardrails with the DoS limiter; five prompt variants; E7 ablation and benchmark with judge calibration; E8 self-improving loop with dev re-check and held-out test; integration module for M3's runner | ☐ |

**As a group.** What worked was cheap and structural: keeping tables and figures as their own chunks and adding BM25
lifted Recall@5 from 0.66 to 0.97, and a separate held-out split stopped us from reporting a prompt that only looked
better. What did not work was relying on a small model for decisions it can get wrong, such as rewriting provider
swaps or following a long instruction; those became rules or worked examples. What surprised us was how often each
check failed on its first run, which is why every component now has a one-command test.

**Individual lessons.**

* **Karthikeyan Bose (M1).** Structure-aware chunking worked best: keeping sections, tables and figures as separate
  chunks raised Recall@5 by 23 points (0.657 → 0.886) and cut the context sent to the LLM by 58%, and turning diagrams
  into text let all three modalities share one index. What surprised me was a limit of semantic search: a vector query
  for "complaint" did not retrieve a document that said "not happy". Next time I would try embedding the images
  directly instead of their OCR text, to see whether answers about diagram content become more accurate.
* **Shubhra (M2).** The biggest gains came from the simplest parts. Indexing tables and diagrams as text and adding
  BM25 keyword search raised Recall@5 from 0.66 to 0.97 (tables from 0.27 to 1.0). The neural re-ranker added only
  +0.012 MRR for 2–3 seconds per question, so I left it off. What surprised me was how easily the small 1.7B model
  went wrong in the conversation. When asked "And what about Google Cloud?" it kept the old provider. When I sent it
  the chat history, it copied its previous answer. Making the provider swap a fixed rule and removing the history from
  the prompt fixed both, and I found each problem only by running a scripted conversation against a no-memory
  control. Next time I would measure on a held-out question set from the start, because I tuned the retrieval design
  on the same dev questions I reported on.
* **Abijith (M3).** A source page can rank highly while the relevant row or label is missing from the excerpts the
  model sees. Evaluating page retrieval, answer correctness and cited support separately gives an actionable
  diagnosis.
* **Avinash (M4).** For a small model, the prompt mostly controls *how* it answers, not *what* it knows: correctness
  stayed within 18–20 of 26 across six prompts while faithfulness ranged from 14 to 22, and three worked examples beat
  more rules. The self-improving loop raised the dev score reproducibly, yet the gain disappeared on held-out
  questions; without the test split I would have reported a prompt that only looked better.

## 13. Conclusion and future work

The system meets every functional and non-functional requirement: 121 documents ingested (FR1); text, tables and
figures searchable in one index, with table Recall@5 rising from 0.27 to 1.0 on development questions and from 3/10
to 8/10 on test (FR2); P95 latency far below 90 s on every machine measured (FR3); guardrails at 0.4 ms per query
(FR4); a self-improving prompt loop with a logged, honestly reported held-out result (FR5); 5/5 identical answers in
the uncached consistency runs (NFR1); and 57% fewer input tokens than whole pages (NFR2). The strongest design
choices were structural: converting tables and diagrams to text, hybrid retrieval with metadata routing, and an
evidence gate that refuses before spending tokens. On the held-out test split the chunk-based system answers 77%
correctly and 73% faithfully with citations; three worked examples in the prompt raise faithful answers to 22 of 26.

**Future work:** index table rows individually with their headers (the main retrieval failure); add vision-model
captions or image embeddings for diagrams whose meaning lies in connections rather than labels; grow the golden set
with analyst-corrected cases and select prompts across several document-diverse dev folds; and add a learned
injection classifier and a shared rate-limit store before running more than one server process.

## References

1. Lewis, P. et al. (2020). Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks. *NeurIPS 2020*.
2. Robertson, S., Zaragoza, H. (2009). The Probabilistic Relevance Framework: BM25 and Beyond. *Foundations and
   Trends in Information Retrieval*, 3(4).
3. Cormack, G. V., Clarke, C. L. A., Büttcher, S. (2009). Reciprocal Rank Fusion Outperforms Condorcet and Individual
   Rank Learning Methods. *SIGIR 2009*.
4. Xiao, S. et al. (2023). C-Pack: Packaged Resources To Advance General Chinese Embedding (BGE models).
   arXiv:2309.07597.
5. Reimers, N., Gurevych, I. (2019). Sentence-BERT: Sentence Embeddings using Siamese BERT-Networks. *EMNLP 2019*.
6. Nogueira, R., Cho, K. (2019). Passage Re-ranking with BERT. arXiv:1901.04085.
7. Zheng, L. et al. (2023). Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena. *NeurIPS 2023 Datasets and
   Benchmarks*.
8. Qwen Team (2025). Qwen3 Technical Report. arXiv:2505.09388.
9. OpenAI (2025). gpt-oss-120b and gpt-oss-20b Model Card.
10. Lave, J., Wenger, E. (1991). *Situated Learning: Legitimate Peripheral Participation*. Cambridge University Press.
11. Software: PyMuPDF, python-pptx, RapidOCR, fastembed, Ollama, Groq API, Jinja2.
12. Corpus: AWS Whitepapers and Well-Architected Framework; Microsoft Azure Architecture Center and Well-Architected
    Framework; Google Cloud Architecture Center and Well-Architected Framework (121 documents; source URLs in
    `part-a/data/manifest.jsonl`).

## Appendix

### A. Module design (class diagram)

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
    +cite() str
  }
  class QueryPlan {
    +providers: list
    +modality_hints: list
    +comparison: bool
  }
  class ConversationMemory {
    +turns: deque of Turn
    +add(q, standalone, answer, citations)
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
    +chat(messages, max_tokens, json_mode, use_cache) LLMResult
  }
  class answer_py {
    +answer(question, history, **opts) dict
    +set_guards(guard_in, guard_out)
    +build_sources(hits, retriever, context_mode, token_budget) list
    +resolve_citations(text, sources) tuple
  }
  Retriever --> BM25
  Retriever ..> Hit
  Retriever ..> QueryPlan : analyze_query()
  answer_py --> Retriever
  answer_py --> ConversationMemory
  answer_py --> AnswerCache
  answer_py --> LLMClient
```

### B. Chunk record and answer object

Chunk record (`data/chunks_structured.jsonl`): `chunk_id, doc_id, page, pages, modality, text, section, title,
cloud_provider, service_category, doc_type, framework_pillar, publication_date, sensitivity, source_url, image_path,
n_tokens`. Answer object: `answer, citations[{doc_id, page, title, modality, source_url, chunk_ids}], chunk_ids,
input_tokens, output_tokens, latency_s`, plus `standalone_question, rewrite, refused, grounded, sources,
context_tokens, guard_in_s, rewrite_s, retrieval_s, llm_s, guard_out_s, cached, model, error`. One log row per query
in `results/logs/queries.csv`.

### C. Where to find the evidence

| Deliverable | Location in `part-a/` |
|---|---|
| Corpus inventory, preprocessing record | `results/e1_corpus_inventory.md`, `docs/preprocessing_record.md` |
| Retrieval comparisons (E2, E3), memory transcript (E4) | `results/e2_retrieval_comparison.csv`, `results/e3_retrieval_design.md`, `results/e4_memory_transcript.md` |
| Golden set, judge calibration, evaluation (E5, E6) | `data/golden_set.jsonl`, `data/judge_calibration.jsonl`, `results/m3-qwen3-1.7b/` |
| Ablation, self-improving log, guardrail tests, overhead (E7–E9) | `results/m4/` |
| Ontology, guardrail specification | `data/ontology.yaml`, `src/guardrails.py` |
| End-to-end notebook (E10) | `notebooks/part_a_end_to_end.ipynb` |
| Full design, member sections | `docs/hld_lld.md`, `docs/report_part_a_m1…m4_sections.md` |

### D. Use of AI assistance

This report was assembled and condensed from the four members' section drafts with the help of an AI assistant
(Claude), which also wrote the abstract, group lessons and conclusion from those sections; the design, experiments,
results and individual lessons are the members' own.
