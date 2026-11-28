# Assignment 2 Part A: Multimodal retrieval over cloud architecture documents

PCAM ZG516 Applied Generative AI, Group Major Project Part A.
This repository holds the **M1 ingestion** work: corpus, parsing of text/tables/figures,
chunking and embeddings. M2 (retrieval), M3 (evaluation) and M4 (prompting) build on the files in `data/` and `index/`.

[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/2025paml541-beep/applied-genai-assignment2/blob/2025paml541-karthik/notebooks/m1_ingestion.ipynb)

Open the notebook in Colab: https://colab.research.google.com/github/2025paml541-beep/applied-genai-assignment2/blob/2025paml541-karthik/notebooks/m1_ingestion.ipynb
(set `MODE` in the **Settings** cell: `search`, `sample` or `full`).

## Corpus

121 official documents from AWS, Microsoft Azure and Google Cloud (see `data/manifest.jsonl` for the
source URL, publication date and type of every file):

| Provider | Documents | Types |
|---|---|---|
| AWS | 95 | whitepapers and Well-Architected lenses, reference-architecture diagrams, technical guides, 1 PowerPoint deck |
| Azure | 15 | Architecture Center reference architectures, Well-Architected service guides, decision guides |
| Google Cloud | 11 | Well-Architected Framework pillars, landing zone and hybrid patterns, AWS/Azure service comparison |

Azure and Google publish these documents as web pages, so they were rendered to PDF from the
official URLs. The PDFs are **not** committed (about 160 MB); rebuild them exactly as listed in the manifest
(same document ids) with:

```bash
python src/fetch_corpus.py                 # all 121; add --docs aws_100 azure_000 for a few
playwright install chromium                # needed once, for the 26 Azure/GCP pages
```

AWS files download byte-for-byte; Azure/GCP pages are re-rendered from the live site, so their page breaks can
differ slightly from the version used for the reported results. (`src/download.py` and `src/render_pages.py`
were used once to build the manifest; don't re-run them, they would add new entries.)

## Setup

Use **Python 3.10–3.13**. `onnxruntime` (used by fastembed and RapidOCR) has no build for newer versions yet.

```bash
python3.12 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
```

## Pipeline

```bash
bash src/run_ingest.sh 4                             # PDF/PPTX -> data/elements.jsonl (+ corpus/figures/*.png), one process per document
python src/chunking.py all                           # -> data/chunks_fixed.jsonl, data/chunks_structured.jsonl
python src/embed_eval.py embed --config structured --model bge-small   # -> index/structured__bge-small/
python src/embed_eval.py eval                        # E2 table -> results/e2_retrieval_comparison.csv
python src/stats.py                                  # E1 inventory -> results/e1_corpus_inventory.md
```

Optional: `python src/ingest.py --captioner ollama` adds a short description of every figure from a local
vision model served by Ollama (`OLLAMA_VLM=qwen2.5vl:7b`).

## Outputs for the rest of the team

| File | Owner who uses it | Contents |
|---|---|---|
| `data/chunks_structured.jsonl` | M2 | Recommended chunks: one record per chunk in the agreed format (below) |
| `index/structured__bge-small/` | M2 | `embeddings.npy` (L2-normalised float32), `chunk_ids.json`, `meta.json` |
| `data/manifest.jsonl` | M3, M4 | Document list with source URL and date (citations, metadata filters) |
| `data/dev_queries.jsonl` | M3 | 35 hand-checked questions (13 text, 11 table, 11 figure) with gold document and page (seed for the golden set) |
| `corpus/figures/` | M2, demo | PNG of every detected figure (rebuilt by `ingest.py`) |

Chunk record:

```
chunk_id, doc_id, page, pages, modality (text|table|figure), text, section, title,
cloud_provider, service_category, doc_type, framework_pillar, publication_date,
sensitivity, source_url, image_path, n_tokens
```

Load the index and search in a few lines (queries must use the same model and query prefix as the index,
so use the helper):

```python
import json, sys, numpy as np
sys.path.insert(0, "src")
from embed_eval import get_model, embed_queries

vecs = np.load("index/structured__bge-small/embeddings.npy")
ids = json.load(open("index/structured__bge-small/chunk_ids.json"))
chunks = {c["chunk_id"]: c for c in map(json.loads, open("data/chunks_structured.jsonl"))}
model = get_model("bge-small")
qv = embed_queries("bge-small", model, ["Which service builds iOS apps in the CI/CD pipeline?"])[0]
top = [chunks[ids[i]] for i in np.argsort(-(vecs @ qv))[:5]]
```

## Documentation

* `docs/preprocessing_record.md`: how each modality is parsed, decisions, known limitations.
* `results/`: E1 corpus inventory and E2 chunking/embedding comparison.
