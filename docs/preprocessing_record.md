# Preprocessing record (Task A1, M1)

This record describes how the corpus was collected and how every modality is turned into
searchable chunks, with the reason for each choice and the limitations we found.
Numbers come from `results/e1_corpus_inventory.md` and `results/e2_retrieval_comparison.csv`.

## 1. Corpus collection

| Step | What was done | Why |
|---|---|---|
| Source list | AWS whitepaper directory API (`aws.amazon.com/api/dirs/items/search?item.directoryId=whitepapers`), 574 entries | Official, dated, machine-readable list with PDF links and categories |
| AWS selection | Whitepapers and Well-Architected lenses, reference-architecture diagrams (randomly sampled, seed 7), technical guides, decision guides | Mix of long text, dense tables and diagram-only documents |
| Azure and Google Cloud | 26 Architecture Center / Well-Architected pages rendered to A4 PDF with headless Chromium (`src/render_pages.py`) | Both vendors publish these documents only as web pages. For Google pages the site navigation is removed before printing |
| PowerPoint | AWS Architecture Icons deck (156 slides) from the official PowerPoint toolkit | A real .pptx with example architecture diagrams built from shapes and icons |
| Exclusions | Broken links (404) and non-PDF responses skipped; the 1,135-page AWS Well-Architected Framework removed because it repeats the six pillar whitepapers already included (`data/excluded.md`); one Google URL that redirected to a marketing page removed | No duplicated content, so each fact has one source page |
| Provenance | `data/manifest.jsonl`: doc_id, provider, type, title, source URL, publication date, file size; rendered pages also carry `rendered_on` | Citations and date-sensitive questions |

## 2. Parsing by modality (`src/ingest.py`)

### Text
* PyMuPDF text blocks in reading order, with font size and weight per span.
* **Headings:** a single-line block shorter than 120 characters whose font is at least 1.15× the document's
  median body size (or bold at body size) becomes the current section. Every later element carries that section.
* **Headers and footers:** short blocks in the top or bottom 7% of the page whose text (digits masked) repeats on
  at least 30% of pages are dropped (e.g. "Security Pillar AWS Well-Architected Framework" and page numbers).
* Text inside a detected table is not repeated as prose. Short labels inside a diagram are kept only in the figure
  element.
* Unicode NFKC normalisation fixes ligatures (ﬁ → fi), and private-use icon-font glyphs are removed.

### Tables
* PyMuPDF `find_tables()` per page, converted to Markdown. A table needs at least 2 rows and 2 columns.
* Repair step (`chunking.normalize_table`): rows produced by wrapped cells (empty first cell, or fewer than half
  the cells filled) are merged into the row above; placeholder columns (`Col2`, `Col4`) that are empty everywhere
  are dropped; a wrapped header row is merged into the header.
* Large tables are split by rows into chunks of at most 400 tokens, and **the header row is repeated in every part**,
  so each chunk can be read on its own.

### Figures (images and diagrams)
Figures are found in three ways, because cloud documents draw diagrams in three different ways:

| Kind | Detection | Text used for search |
|---|---|---|
| Raster image | Embedded images at least 150×100 pt (smaller ones are icons and logos); the same image repeated on several pages is kept once | **RapidOCR** (ONNX, CPU) labels in reading order |
| Vector diagram | Light-weight layout detection: drawing paths are filtered (bullets, rules, full-width backgrounds removed) and clustered with `page.cluster_drawings()`; a cluster with at least 25 paths and at least 150×100 pt is a diagram | Text lines that lie wholly inside the diagram and are at most 45 characters long (labels). A cluster whose text is mostly prose is rejected |
| Icon diagram | Five or more small service icons on one page; region = icons' bounding box plus margin | Same as vector |
| PPTX slide | Slides with eight or more small text shapes (icon labels); pictures wider than 2 inches | Shape labels; RapidOCR for pictures; speaker notes as text |

Each figure region is rendered to PNG at 150 dpi (`corpus/figures/`) so it can be shown in the demo and, if needed,
sent to a vision model. The nearest "Figure N" caption within 80 pt is attached when present.

**Why OCR and labels instead of sending images to the LLM:** a diagram's labels are typically 30–120 tokens,
while sending the image itself to a vision-language model costs several hundred to over a thousand input tokens per image
(Qwen2.5-VL uses one token per 28×28-pixel patch: about 660 tokens for a 960×540-pixel slide and up to its
default cap of 1,280 at higher resolution). Labels also make diagrams searchable by service name with the same
text embedding model as everything else.

**Optional captions:** `--captioner ollama` adds a 1–3 sentence description from a local vision model
(e.g. `qwen2.5vl:7b`) for teams with a GPU. It was not used for the reported numbers (CPU-only build machine).

## 3. Metadata (ontology fields)

Every chunk carries: `cloud_provider`, `doc_type`, `service_category` (rule-based from title and category:
ai_ml, analytics, database, security, networking, containers, serverless, storage, compute, devops, migration,
iot, general), `framework_pillar` (operational_excellence, security, reliability, performance_efficiency,
cost_optimization, sustainability, when named in the title or section), `publication_date`, `section`, `page`,
`modality`, `source_url` and `sensitivity` (all `public`). These are the fields M4's ontology and M2's metadata
filters use.

## 4. Chunking

| Config | Rule | Purpose |
|---|---|---|
| `fixed` (baseline) | Whole document flattened to text, 400-token windows, 50-token overlap; tables and figure labels become plain text | The naive approach most tutorials use |
| `structured` | Prose grouped by section up to 300 tokens; every table and every figure is its own chunk; each chunk starts with `[Document title > Section]` | Keeps tables and diagrams intact and labelled with their modality, so retrieval can filter or boost by modality |

Tokens are counted with the Qwen2.5 tokenizer (`Qwen/Qwen2.5-7B-Instruct`), the model family the team runs in Ollama,
so token budgets match what the answering model sees.

## 5. Embeddings

| Model | Size | Why tried |
|---|---|---|
| `BAAI/bge-small-en-v1.5` | 33M parameters, 384-d | Retrieval-tuned, uses a query instruction, strong on MTEB retrieval for its size |
| `sentence-transformers/all-MiniLM-L6-v2` | 22M parameters, 384-d | Common general-purpose baseline |

Both run on CPU through `fastembed` (ONNX), so every team member and Colab can rebuild the index without a GPU.
Vectors are L2-normalised; cosine similarity is a dot product.

## 6. Results

RESULTS_PLACEHOLDER

## 7. Known limitations

| Issue | Example | Effect | Fix or mitigation |
|---|---|---|---|
| Wrapped table cells in HTML-rendered pages | Azure "Recommendation / Benefit" tables, where both columns wrap on every line | One logical row becomes several rows; merge rule cannot tell them apart because every cell is filled | Parse Azure/GCP tables from the HTML DOM instead of the printed PDF (future work); the text is still searchable |
| Words split by narrow PDF columns | "OpenSearc h", "intellige nce" in AWS tables | Slightly worse keyword matching inside tables | Dense embeddings are robust to it; a hybrid BM25 retriever (M2) would need de-hyphenation |
| OCR errors on small raster labels | "AwS Cloud", "AmazonS3" (spaces lost) | Exact service-name matching weaker for raster diagrams | Higher render DPI, or a vision-model caption (`--captioner ollama`) |
| Captions rarely present | AWS whitepapers mostly have no "Figure N" line under diagrams | Figure chunks rely on labels plus the section heading | The section heading and document title are prefixed to every figure chunk |
| MuPDF table finder crashes (segfault) on 4 pages of aws_001 | SD-WAN reference architecture slides | Whole worker process died | Pages listed in `data/table_skip.json`; one process per document (`src/run_ingest.sh`) so a crash cannot stop the run |
| Section of tables/figures lagged one heading (found by E2 failure analysis) | aws_083 document-history table labelled "Contributors" | Wrong section prefix, lower retrieval score | Fixed: elements are re-ordered top-to-bottom per page and sections reassigned before chunking |
| Service category is rule-based | "general" for documents whose title names no service | Metadata filters miss some documents | M4's ontology can refine the rules; the field is informational, not a hard filter |
| all-MiniLM-L6-v2 reads at most 256 tokens | Fixed 400-token chunks are truncated for this model | Its fixed-chunk scores are a lower bound | Use structured chunks (median 144 tokens) |

