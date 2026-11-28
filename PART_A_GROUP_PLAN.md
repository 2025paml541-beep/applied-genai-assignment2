# Assignment 2 Part A Plan

Nov 24, 2026 (updated Nov 28, 2026) · Karthikeyan Bose

> Copy of the team's shared planning doc, kept in the repo so every member has it. The schedule below is the
> original plan from 24 Nov; see the "Repository and branches" section and PR status for the current state.

Four members split Part A by pipeline stage, integrate on 27 Nov, freeze results on 28 Nov and submit by Nov 30, 2026.

## Anchor: domain and corpus

The corpus is cloud architecture documentation: an AWS core of about 80 documents plus about 25 Azure and GCP documents. This keeps sourcing easy while giving cross-cloud questions for metadata filtering, the ontology and failure analysis.

**Target user:** a cloud solution architect at an AWS-first IT services firm who sometimes needs Azure or GCP equivalents for client proposals.

**Scenario:** answers are spread across hundreds of long whitepapers and decks. Retrieval with page-level citations suits this because answers must be traceable to an official source, and the documents change too often to fine-tune on.

| Slice | Format | Documents | Purpose |
| --- | --- | --- | --- |
| AWS whitepapers, Well-Architected pillars, reference architectures | PDF | \~70 | Depth; most golden questions |
| AWS re:Invent session slides | PDF/PPTX | \~10 | Slide format, diagram-heavy |
| Azure Well-Architected / Cloud Adoption Framework, GCP Architecture Framework and solution guides, Ignite/Next slides | PDF/PPTX | \~25 | Provider filter, cross-cloud questions |
| **Total** |  | **\~105** | Above the 100 minimum, no duplicates |

Download from official vendor sites only, and record source URL and publication date for each file.

**Golden set mix (40+ questions):** about 80% AWS and 20% cross-cloud, spread across text, table and image questions. Examples:

- Text: "What are the six pillars of the AWS Well-Architected Framework?"
- Table: "What is the maximum execution timeout for an AWS Lambda function?"
- Image: "In the serverless web app reference architecture, which service handles user authentication?"
- Cross-cloud: "Which Azure service is the equivalent of AWS Step Functions?"

**Ontology fields:** `cloud_provider, service_category (compute/storage/network/security/data/AI), doc_type (whitepaper/reference architecture/deck/guide), framework_pillar, publication_date, modality, page`, plus a synonym map of equivalent services across the three providers.

**Domain-specific handling:** architecture diagrams have little text, so caption them with a vision model at ingestion and store the caption as text. Prices and limits change between versions, so date-sensitive questions are good failure-analysis cases. E3 compares retrieval with and without the provider filter on the cross-cloud questions.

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

## Schedule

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

- [ ] Instructor approval of corpus and scenario (M1)
- [ ] Corpus inventory: docs, pages/slides, tables, images (M1)
- [ ] Preprocessing record and chunking/embedding comparison table (M1)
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
| Corpus approval is slow | Start building on the proposed corpus anyway; swap documents later if asked |
| Table/image extraction is poor on some files | Use OCR on rendered pages as a fallback; record these as failure cases |
| Integration on 27 Nov slips | M2 keeps a minimal end-to-end path working from 25 Nov; modules plug into it |
| API rate limits or free-tier outages | Keep a second open-weight endpoint configured; cache embeddings to disk |
| Too little time for DSPy | Use a simple critique-and-rewrite loop; 3 logged iterations is the requirement |

Open decisions for the first call:

- [ ] Send the AWS + Azure/GCP corpus and scenario to the instructor for approval
- [ ] Vector store (e.g. Chroma, FAISS, Qdrant) and embedding model
- [ ] LLM and provider for Part A
- [ ] Whether "CREATE" in Task A5 needs clarifying with the instructor, or use ReAct
- [ ] Names for M1–M4
