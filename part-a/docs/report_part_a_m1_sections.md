# Part A report draft: Anchor and Corpus & Preprocessing (M1)

Compact draft of report sections 3 and 4 (Task A1). Numbers come from `part-a/results/`; full detail is in
`part-a/docs/preprocessing_record.md`.

## 3. Anchor: domain, users and corpus

**Domain and problem.** The system answers questions about cloud architecture from the official documentation of
AWS, Azure and Google Cloud, the domain most of the group works in. The facts are hard to reach: a single
Well-Architected pillar runs to 150–270 pages, key facts sit in **tables** (limits, best-practice priorities,
service mappings) and **architecture diagrams** that often contain no running text, and documents are revised
several times a year, so answers must cite their source.

**Target user and scenario.** A cloud solution architect at an AWS-first IT services firm who needs Azure or GCP
equivalents for client proposals. They ask questions such as *"Which data access control best practices are
mandatory in the Data Analytics Lens?"* or *"What is the Azure equivalent of AWS Step Functions?"* and need a short
answer with document and page to check and cite.

**Why RAG.** The knowledge is external, changes often and must be traceable. Prompting alone answers from frozen
memory and cannot cite; fine-tuning needs retraining for every update and still cannot cite. Retrieval-augmented
generation answers from retrieved chunks that carry document, page and URL, is updated by re-ingesting documents,
and can refuse when no evidence is found.

**Corpus.** 121 distinct official documents (120 PDF, 1 PPTX), 6,379 pages and slides:

| Provider | Docs | Types | Pages | Tables | Figures |
|---|---|---|---|---|---|
| AWS | 95 | 45 whitepapers/Well-Architected lenses, 42 reference architectures, 7 technical guides, 1 PowerPoint deck | 5,986 | 277 | 781 |
| Azure | 15 | 9 Well-Architected/service guides, 4 reference architectures, 2 decision guides | 324 | 120 | 29 |
| Google Cloud | 11 | 7 framework/comparison guides, 3 reference architectures, 1 decision guide | 69 | 33 | 4 |
| **Total** | **121** | 61 docs contain tables, 102 contain figures | **6,379** | **430** | **814** |

All files are from official vendor sites (URL and date per file in `data/manifest.jsonl`); the 26 Azure/GCP
web pages were printed to PDF. The 1,135-page AWS Well-Architected Framework was excluded because it duplicates
the six pillar whitepapers. The corpus is public documentation with no confidential or personal data.

## 4. Corpus, preprocessing and embeddings (Task A1)

**Pipeline** (CPU only; ~40 min parsing on 4 cores): fetch → parse into text/table/figure elements (78,497) →
chunk with metadata → embed → evaluate (E1, E2). Each document is parsed in its own process so one crash cannot
stop the run.

**Parsing by modality.**

| Modality | Method | Output |
|---|---|---|
| Text | PyMuPDF blocks with font size; larger/bold short lines become section headings; repeated headers/footers dropped; NFKC normalisation | Section-labelled text |
| Tables | PyMuPDF `find_tables()` → Markdown; wrapped rows merged, empty columns dropped; tables >400 tokens split by rows with the header repeated | 430 tables |
| Figures (raster) | Images ≥150×100 pt; labels read with RapidOCR | 639 |
| Figures (vector, icons) | Layout detection by clustering drawing paths or service icons; labels = short PDF text lines inside the region | 175 |
| PPTX | Slide text, tables, notes; slides of many labelled shapes treated as diagrams | 156 slides |

Diagrams are turned into text (labels + section heading) rather than sent as images: labels cost 30–120 tokens,
while Qwen2.5-VL spends ~660–1,280 tokens per image, and text keeps one index for all modalities. YOLO was not
needed because PDF drawing paths and image boxes give exact regions. Optional VLM captions (Ollama) are built in
but unused for the reported numbers.

**Metadata.** Every chunk has `cloud_provider`, `doc_type`, `service_category` (13 values), `framework_pillar`,
`publication_date`, `section`, `page`, `modality`, `source_url` and `sensitivity`.

**Chunking and embeddings.** `fixed`: 400-token windows, 50 overlap, everything as text (6,816 chunks).
`structured`: prose by section up to 300 tokens, each table and figure its own chunk, `[Title > Section]` prefix
(16,706 chunks, avg 159 tokens). Embeddings: `bge-small-en-v1.5` (retrieval-tuned, 33M) and `all-MiniLM-L6-v2`
(general, 22M), both 384-d on CPU via fastembed. Tokens are counted with the Qwen2.5 tokenizer.

**Experiment E2** (35 hand-checked questions: 13 text, 11 table, 11 figure; dense cosine search only; hit = gold
document and page):

| Chunking | Embedding | R@1 | R@5 | R@10 | MRR@10 | R@5 text / table / figure | Top-5 tokens |
|---|---|---|---|---|---|---|---|
| fixed | bge-small | 0.429 | 0.657 | 0.800 | 0.540 | 0.69 / 0.45 / 0.82 | 1,983 |
| fixed | MiniLM | 0.400 | 0.657 | 0.714 | 0.507 | 0.62 / 0.55 / 0.82 | 1,968 |
| **structured** | **bge-small** | 0.600 | **0.886** | **0.943** | **0.720** | 0.85 / **0.91** / 0.91 | 837 |
| structured | MiniLM | 0.629 | 0.857 | 0.857 | 0.703 | 0.85 / 0.82 / 0.91 | 651 |

**Decision: structured + bge-small.** Structure-aware chunking is the larger effect (R@5 0.657 → 0.886; tables
0.45 → 0.91) and sends 58% fewer tokens to the LLM. bge-small leads on R@10 and MRR; with 35 questions
(2.9 points per question) the embedding gap is small, so the larger golden set confirms it.

**Worked example per modality (FR2)**, from the final index:

| Modality | Question | Retrieved (rank) | Source |
|---|---|---|---|
| Text | How does AWS Shield mitigate SYN flood attacks? | "…verifies incoming connections using SYN cookies…" (2) | DDoS Resiliency, p15 |
| Table | Which data access control best practices are Required? | Table: BP 4.1–4.3 Required, 4.4–4.5 Recommended (2) | Data Analytics Lens, p30 |
| Figure | Which component stores the certificates in the App Service baseline diagram? | Diagram labels "…Azure Key Vault \| Certificates…" (1) | Azure App Service baseline, p2 |

**Failure cases and limitations.**

* *Security OU contents* missed (gold chunk just outside top 10): the exact phrase loses to many Control Tower
  passages → hybrid BM25 + dense or a re-ranker.
* *Cost optimization practice areas* found in the right document but on neighbouring pages → `framework_pillar`
  filter; document-level metric.
* *Document-history table* filed under the previous section because tables were emitted before the page's text →
  **fixed** by re-ordering elements top-to-bottom (R@1 0.514 → 0.600).
* Limitations: wrapped cells in HTML-rendered Azure/GCP tables; OCR errors on small raster labels ("AwS");
  few "Figure N" captions; a MuPDF segfault on 4 pages (skipped, per-document processes); rule-based
  `service_category`.

## A6 M1 contribution and lesson

**Contribution.** Karthikeyan Bose (2025paml541), M1 ingestion: corpus of 121 official AWS, Azure and Google Cloud
documents, multimodal parsing of text, tables and figures, chunking and embeddings, experiments E1 and E2, the
preprocessing record, the M1 notebook, the repository set-up and the group plan.

**Individual lesson.** Structure-aware chunking worked best: keeping sections, tables and figures as separate
chunks raised Recall@5 by 23 points (0.657 → 0.886) and cut the context sent to the LLM by 58%, and turning
diagrams into text let all three modalities share one index. What surprised me was a limit of semantic search: a
vector query for "complaint" did not retrieve a document that said "not happy", although I had assumed the
embedding would treat them as related. Next time I would try embedding the images directly instead of their OCR
text, to see whether answers about diagram content become more accurate.
