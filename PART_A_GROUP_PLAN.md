# Assignment 2 Part A Plan

Nov 24, 2026 (updated Nov 28, 2026) · Karthikeyan Bose

> Copy of the team's shared planning doc, kept in the repo so every member has it. The schedule below is the
> original plan from 24 Nov; see the "Repository and branches" section and PR status for the current state.

Four members split Part A by pipeline stage, build in parallel on 28 Nov, run experiments and write on 29 Nov, and submit by Nov 30, 2026.

## Anchor: domain and corpus

The corpus is built: **121 official cloud architecture documents** (6,379 pages and slides) with an AWS core of 95 documents plus 15 Azure and 11 Google Cloud documents. The Azure/GCP slice gives cross-cloud questions for metadata filtering, the ontology and failure analysis. Built and parsed by M1 ([PR #1](https://github.com/2025paml541-beep/applied-genai-assignment2/pull/1)).

**Target user:** a cloud solution architect at an AWS-first IT services firm who sometimes needs Azure or GCP equivalents for client proposals.

**Scenario:** answers are spread across hundreds of long whitepapers and decks. Retrieval with page-level citations suits this because answers must be traceable to an official source, and the documents change too often to fine-tune on.

| Provider | Documents | Types | Pages / slides | Tables | Figures |
| --- | --- | --- | --- | --- | --- |
| AWS | 95 | 45 whitepapers and Well-Architected lenses/pillars, 42 reference-architecture diagrams, 7 technical guides, 1 PowerPoint deck (Architecture Icons, 156 slides) | 5,986 | 277 | 781 |
| Azure | 15 | 9 Well-Architected and service guides, 4 reference architectures, 2 decision guides | 324 | 120 | 29 |
| Google Cloud | 11 | 7 Well-Architected Framework and service-comparison guides, 3 reference architectures, 1 decision guide | 69 | 33 | 4 |
| **Total** | **121** | 120 PDFs + 1 PPTX; 61 documents contain tables, 102 contain figures | **6,379** | **430** | **814** |

All files come from official vendor sites; the source URL and publication date of each are in `part-a/data/manifest.jsonl`. Azure and Google publish these documents only as web pages, so the 26 pages were printed to PDF. Excluded: the 1,135-page AWS Well-Architected Framework, which repeats the six pillar whitepapers already included, plus broken links. No conference slide decks were available as files, so the PPTX modality is covered by the AWS Architecture Icons deck.

**Golden set mix (40+ questions, M3):** about 80% AWS and 20% cross-cloud, spread across text, table and figure questions. A seed of 35 hand-checked dev questions (13 text, 11 table, 11 figure, each with gold document and page) is in `part-a/data/dev_queries.jsonl`. Examples from it:

- Text: "How does AWS Shield mitigate SYN flood attacks before traffic reaches the application?" (aws_080, p15)
- Table: "What is the Azure equivalent of AWS Marketplace?" (azure_006, p2)
- Figure: "In the centralized internet egress architecture, which service connects the workload VPCs to the egress VPC with the NAT gateway?" (aws_124, p1)
- Cross-cloud: "Which AWS and Azure offerings are comparable to Google Cloud Build?" (gcp_006, p1)

**Ontology fields (on every chunk):** `cloud_provider` (aws, azure, gcp), `doc_type` (whitepaper, reference_architecture, technical_guide, decision_guide, guide, slide_deck), `service_category` (13 values, e.g. ai_ml, networking, security, containers), `framework_pillar` (the six Well-Architected pillars), `publication_date`, `section`, `page`, `modality` (text, table, figure), `sensitivity`. Still to do (M4): a synonym map of equivalent services across the three providers.

**Domain-specific handling:** architecture diagrams are turned into text (labels from the PDF, or RapidOCR for raster images, plus the section heading) instead of being sent as images, which keeps one index for all modalities and saves LLM tokens. Optional vision-model captions via Ollama are built in but were not used for the reported numbers. Prices and limits change between versions, so date-sensitive questions are good failure-analysis cases. E3 compares retrieval with and without the provider filter on the cross-cloud questions.

## Roles

Each member owns about 3 marks of the 12 in Part A. The split follows the pipeline, so each person hands a working piece to the next. Replace M1–M4 with names.

| Member | Role | Owns (tasks, experiments) | Rubric marks owned |
| --- | --- | --- | --- |
| M1 | Ingestion lead | Corpus and anchor, A1 parsing (text, tables, OCR/YOLO), chunking, embeddings; E1, E2 | Anchor 1.0 + A1 2.0 = 3.0 |
| M2 | Retrieval and integration lead | A2 vector store, hybrid retrieval, re-ranking, memory; A3 HLD/LLD; LLM client (endpoint, one shared call function, retries, token and latency logging; basic version by 25 Nov); end-to-end notebook; E3, E4, E10 | A2 2.0 + A3 1.5 = 3.5 |
| M3 | Evaluation lead | A4 golden set (40+ questions), Recall@k/MRR, LLM-as-judge (separate, larger model, checked against the golden set), failure analysis; NFR benchmarks (latency, consistency, tokens); E5, E6 | A4 2.0 + NFR 1.5 = 3.5 |
| M4 | Prompting and safety lead | A5 prompt ablation, DSPy self-improving loop, guardrails, DoS limiter, metadata ontology; E7, E8, E9 | A5 1.5 |
| All | Shared | A6 lessons learned, report sections for own area, demo, contribution statement | A6 0.5 |

M4 has fewer rubric marks but the most experiments, and also edits the final report. M2 owns the single notebook everyone merges into, and the LLM call inside it; M4 owns the prompts sent through that call.

## Parallel plan (28–30 Nov)

M1 is done, so M2, M3 and M4 work in parallel from 28 Nov: build on the 28th, run experiments and write on the 29th, submit on the 30th. The only hand-off is M2's `answer()` function; M3 and M4 use a stand-in until it lands.

**Agree on the 28th (15-minute call):**

1. **One answering LLM** for everyone: Qwen2.5-7B through Ollama, or `qwen/qwen3-32b` on Groq.
2. **The interface** M2 ships within a few hours: `answer(question, history) → {answer, citations, chunk_ids, input_tokens, output_tokens, latency_s}`. A rough first version is fine; M2 improves retrieval behind it without changing the signature.
3. **One log format:** one CSV row per query with question id, prompt variant, tokens, latency, retrieved chunk ids and answer. M3 builds every benchmark table from it.
4. **Merge PR #1 (M1)** so everyone starts from the same chunks and index.

| Member | Start now (no dependency) | Needs M2's `answer()` | Needs M3's dev/test split |
| --- | --- | --- | --- |
| M2 Retrieval | `retrieve.py`: metadata filters, hybrid BM25 + dense, optional re-ranker; `answer()` with citations and logging; E3 text-only vs multimodal on the dev questions; E4 memory and follow-up rewriting; HLD/LLD | — (builds it) | Final E3 numbers on the full golden set |
| M3 Evaluation | Golden set 40+ (extend `dev_queries.jsonl`, about 20% cross-cloud) and dev/test split; retrieval metrics (`embed_eval.py`); LLM-as-judge prompt; NFR harness code; failure table seeded from the E2 misses | Answer correctness/faithfulness, E6 latency P50/P95, 5-run consistency, tokens vs naive baseline, guardrail overhead | — (builds it) |
| M4 Prompting | Five prompt templates (zero-shot, f-string, three-shot, Jinja2, ReAct); `ontology.yaml` with the AWS ↔ Azure ↔ GCP synonym map (seed from `azure_006` and `gcp_006`); guardrail rules and tests; rate limiter; report skeleton | E7 prompt ablation | E8 self-improving loop (3+ iterations on dev, report on test) |

**Until `answer()` exists**, M3 and M4 use a stand-in that returns the top chunks from the committed index plus a canned reply, so their scripts are ready to switch over. M3 publishes the dev/test split first, even with only the 35 seed questions.

**No merge conflicts:** separate files per person (M2 `src/retrieve.py`, `src/answer.py` and the notebook; M3 `src/evaluate_*.py`, `data/golden_set.jsonl`; M4 `src/prompts/`, `data/ontology.yaml`), separate `<bits-id>-<name>` branches, one PR each into `main`.

| When | M2 | M3 | M4 |
| --- | --- | --- | --- |
| 28 Nov, morning | Rough `answer()` + logging pushed | Golden set v1 + dev/test split pushed | Prompt templates + ontology drafted |
| 28 Nov, afternoon | Hybrid search, filters, E3, memory | Judge + NFR harness against `answer()` | Guardrails + rate limiter; first ablation run |
| 29 Nov | HLD/LLD, notebook integration, E4 transcript | Full runs E5, E6; failure table | E7 ablation, E8 loop, benchmark table |
| 30 Nov | Clean notebook run | Final numbers into the report | Assemble and edit the report; submit |

## Original schedule (24–27 Nov, superseded by the parallel plan)

The critical path is ingestion (24–25 Nov) → retrieval (26 Nov) → integration (27 Nov) → frozen results (28 Nov). M3 and M4 start on parallel work so nobody waits. Hold a 15-minute group call every evening.

| Day | M1 Ingestion | M2 Retrieval | M3 Evaluation | M4 Prompting |
| --- | --- | --- | --- | --- |
| Tue 24 Nov | Get corpus approved; collect 100+ PDFs/PPTs; start parsers | Set up shared repo and Colab; pick vector store and LLM endpoint; draft HLD | Draft 40+ golden questions (text, table, image mix) from the corpus | Draft ontology (provider, service category, doc type, pillar, date, modality, page) and cross-cloud synonym map; write guardrail checklist |
| Wed 25 Nov | Hand 10-document sample chunks to M2 by midday; text, table and image/OCR extraction; chunking; inventory stats (E1) | Minimal end-to-end run on M1's 10-document sample; metadata schema; dense retrieval | Finish golden set with answers, doc and page; split dev/test; write metrics code | Write the 5 prompt variants (zero-shot, f-string, three-shot, Jinja2, ReAct); input/output guardrails |
| Thu 26 Nov | Two chunking/embedding configs compared (E2); full corpus ingested | Hybrid search + re-ranker; text-only vs multimodal (E3); conversation memory (E4) | LLM-as-judge or synthetic-question evaluator; latency/consistency harness | DSPy or critique-and-rewrite loop on dev split; DoS rate limiter; injection/PII tests (E9) |
| Fri 27 Nov | Fix parsing failures found by M3; token-saving tricks (OCR text vs images, cropping) | Integration day: merge all modules into one notebook (E10); LLD + sequence diagram | Run golden set on integrated system; first failure list | Run ablation (E7) and 3+ optimisation iterations (E8) on integrated system |
| Sat 28 Nov | Write report: corpus, preprocessing | Write report: retrieval, memory, HLD/LLD | Final runs: P50/P95 latency, 5-run consistency, token vs naive baseline, guard overhead (E6); freeze numbers | Write report: prompting layer; benchmark table; ontology and guardrail files |
| Sun 29 Nov | Demo segment: ingestion | Demo run-through; clean notebook | Write report: evaluation, failure analysis (3+ cases) | Merge and edit full report; abstract, conclusion |
| Mon 30 Nov | Contribution statement; individual lesson | Final notebook check from a clean runtime | Individual lesson | Submit report, notebook, files |

Results freeze at the end of 28 Nov. After that, only report and demo work.

## Dependencies

About three-quarters of the work runs in parallel. 24–26 Nov is almost fully parallel; integration on 27 Nov and the final benchmark runs on 28 Nov are the only points where members must wait for each other.

| Member | Can start immediately | Waits for | How to avoid waiting |
| --- | --- | --- | --- |
| M1 Ingestion | Corpus, parsers, chunking | Nothing | Hand over chunks from 10 sample documents early on 25 Nov |
| M2 Retrieval | Repo, LLM connection, vector store setup, HLD | M1's chunks | Build on the 10-document sample; switch to the full corpus on 26 Nov |
| M3 Evaluation | Golden questions, metrics code | Downloaded corpus (for questions); working system (for runs) | Write questions as soon as documents are downloaded; test metrics on made-up outputs |
| M4 Prompting | Ontology, guardrails, prompt drafts | M2's LLM connection; M3's dev questions; retrieved chunks | Test prompts on a few hand-picked chunks until retrieval works |

**Critical path:** corpus downloaded → M1 chunks → M2 index and retrieval → integration (27 Nov) → final benchmark runs (28 Nov). M3's golden set and M4's prompts feed into integration. E3, E6, E7 and E8 give meaningful numbers only on the integrated system.

**What makes parallel work possible:**

1. Agree the chunk record, golden-set fields and log columns (Shared conventions) on 24 Nov.
2. Get a minimal end-to-end run (parse → retrieve → cited answer) working on 10 documents by the end of 25 Nov.
3. Use stand-ins until the real piece arrives: hand-picked chunks for prompt tests, fake answers for metrics code, the sample chunks for retrieval.

## Shared conventions

Agree these on day one so the pieces fit together on 27 Nov.

- **One repo, one notebook.** Each member works in their own module under `part-a/src/` in the shared repo (see Repository and branches below); M2 imports them into the final Colab notebook.
- **One LLM and one embedding model** for all experiments, so ablation and token numbers are comparable. An open-weight model via a hosted endpoint (e.g. Qwen through Groq or Together) is a safe choice. Every member calls the model through M2's shared call function, so all benchmark numbers are logged the same way.
- **Chunk record format** (M1 → M2): `chunk_id, doc_id, page, modality (text/table/image), text, section, cloud_provider, service_category, doc_type, framework_pillar, publication_date, sensitivity`. The metadata fields match M4's ontology.
- **Golden set format** (M3 → everyone): one JSONL line per question with `id, question, answer, doc_id, page, modality, split (dev/test)`. Nobody tunes prompts on the test split.
- **Fixed settings:** temperature 0, fixed seed, cache switchable on/off (consistency is reported both ways). The LLM-as-judge is a different, larger model than the answering model (e.g. Qwen 7B answers, Qwen 32B or gpt-oss-20b judges), at temperature 0 with one frozen judge prompt.
- **Logging:** every query logs input tokens, output tokens, latency and retrieved chunk ids to CSV. M3 builds all benchmark tables from these logs.
- **Naive baseline** for token comparison: send whole retrieved pages to the model. Build it on 25 Nov so every later change is measured against it.

## Repository and branches

All work lives in one repo, [applied-genai-assignment2](https://github.com/2025paml541-beep/applied-genai-assignment2), with Part A (group) and Part B (individual) in separate top-level folders. `main` holds only an empty starting commit; work arrives through pull requests.

```
applied-genai-assignment2/
├── README.md          # overview of both parts and team conventions
├── PART_A_GROUP_PLAN.md   # copy of this plan
├── part-a/            # group work (12 marks)
│   ├── README.md  requirements.txt
│   ├── src/           # one module per member
│   ├── data/  index/  results/  docs/  notebooks/
└── part-b/            # individual work (8 marks)
    ├── README.md      # rules and required layout
    └── <bits-id>/     # one folder per student, Section 4.7 layout
```

| Member | Part A code | Part B folder | Branch |
| --- | --- | --- | --- |
| M1 Ingestion | `part-a/src/` fetch_corpus, ingest, chunking, embed_eval, stats (done; [PR #1](https://github.com/2025paml541-beep/applied-genai-assignment2/pull/1) open) | `part-b/2025paml541/` | `2025paml541-karthik` |
| M2 Retrieval | `part-a/src/` retrieval, memory, LLM client; final notebook | `part-b/<bits-id>/` | `<bits-id>-<name>` |
| M3 Evaluation | `part-a/src/` golden set, metrics, judge, benchmarks | `part-b/<bits-id>/` | `<bits-id>-<name>` |
| M4 Prompting | `part-a/src/` prompt variants, optimisation loop, guardrails, ontology | `part-b/<bits-id>/` | `<bits-id>-<name>` |

**Rules:**

- Never commit to `main`; work on your own `<bits-id>-<name>` branch and open a pull request into `main`.
- Part A changes stay inside `part-a/`; Part B changes stay inside your own `part-b/<bits-id>/`. Never edit or copy another student's Part B folder.
- Large or rebuildable files (PDFs, figure images, extra indexes, `.venv`) and secrets (`.env`) are git-ignored. Never commit API keys.
- After PR #1 merges, run `git merge main` on your branch to get the M1 outputs (`part-a/data/chunks_structured.jsonl`, `part-a/index/structured__bge-small/`).

**Getting started:** clone, `cd part-a`, set up Python 3.10–3.13 as in `part-a/README.md` (Colab, macOS, Windows, Linux), or open the [M1 notebook in Colab](https://colab.research.google.com/github/2025paml541-beep/applied-genai-assignment2/blob/2025paml541-karthik/part-a/notebooks/m1_ingestion.ipynb).

## Deliverables checklist (Part A)

Tick each item when it is in the shared folder.

- [x] Corpus inventory: docs, pages/slides, tables, images (M1)
- [x] Preprocessing record and chunking/embedding comparison table (M1)
- [ ] Text-only vs multimodal Recall@k/MRR table (M2)
- [ ] Multi-turn memory transcript and design note (M2)
- [ ] HLD diagram, LLD, query sequence diagram, constraint-to-design mapping (M2)
- [ ] Golden-set file (40+ questions, dev/test split) and metric results (M3)
- [ ] Automatic evaluation and its agreement with the golden set (M3)
- [ ] Failure table with 3+ cases, causes and fixes (M3)
- [ ] Benchmark table: quality, tokens, P50/P95 latency, consistency per prompt variant (M3, M4)
- [ ] Guardrail/DoS overhead timing, with and without checks (M3, M4)
- [ ] Prompt ablation table, 5 variants (M4)
- [ ] Self-improving prompt log, 3+ iterations, final prompt (M4)
- [ ] Ontology file, guardrail spec and test results (M4)
- [ ] Working Colab notebook, end to end (M2)
- [ ] Technical report, 10–15 pages (M4 edits, all write)
- [ ] 8–10 minute demo, every member can explain the full workflow (all)
- [ ] Signed contribution statement with each member's lesson (all)

## Risks and open decisions

| Risk | Fallback |
| --- | --- |
| Table/image extraction is poor on some files | Use OCR on rendered pages as a fallback; record these as failure cases |
| Integration on 27 Nov slips | M2 keeps a minimal end-to-end path working from 25 Nov; modules plug into it |
| API rate limits or free-tier outages | Keep a second open-weight endpoint configured; cache embeddings to disk |
| Too little time for DSPy | Use a simple critique-and-rewrite loop; 3 logged iterations is the requirement |

Open decisions for the first call:

- [ ] Vector store (e.g. Chroma, FAISS, Qdrant) and embedding model
- [ ] LLM and provider for Part A
- [ ] Whether "CREATE" in Task A5 needs clarifying with the instructor, or use ReAct
- [ ] Names for M1–M4
