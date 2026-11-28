# Assignment 2 Part A: Multimodal retrieval over cloud architecture documents

PCAM ZG516 Applied Generative AI, Group Major Project **Part A (group work)**.
All commands below run from this `part-a/` folder. This folder holds the **M1 ingestion** work: corpus, parsing of text/tables/figures,
chunking and embeddings. M2 (retrieval), M3 (evaluation) and M4 (prompting) build on the files in `data/` and `index/`.

[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/2025paml541-beep/applied-genai-assignment2/blob/2025paml541-karthik/part-a/notebooks/m1_ingestion.ipynb)

## Quick start in Google Colab (no installation)

Nothing to install, and no GPU, Ollama or API key is needed: the embedding model (bge-small, ~130 MB) and the
Qwen tokenizer download automatically from Hugging Face.

1. Open the notebook:
   <https://colab.research.google.com/github/2025paml541-beep/applied-genai-assignment2/blob/2025paml541-karthik/part-a/notebooks/m1_ingestion.ipynb>
   (or click the badge above). It opens the latest version from the `2025paml541-karthik` branch.
2. Sign in to Google if asked. Colab shows "Warning: This notebook was not authored by Google". Click **Run anyway**.
3. In the **Settings** cell, pick `MODE` from the dropdown:

   | `MODE` | What it does | Time on free Colab |
   |---|---|---|
   | `search` (default) | Uses the chunks and index in the repo; searches all 121 documents and shows a retrieved diagram | ~3 min |
   | `sample` | Rebuilds the whole pipeline (download, parse, chunk, embed) on 15 documents | ~10 min |
   | `full` | Rebuilds everything on all 121 documents and re-runs experiments E1 and E2 | ~2 h |

4. Choose **Runtime → Run all**. The first cell clones the repo and installs `requirements.txt`
   (about a minute).
5. The last cells run searches; edit the questions in `search("...")` to try your own, and use
   `modality="table"` or `modality="figure"` to search one modality.

Tips:
* If Colab shows an older copy, close the tab and open the link again (Colab caches notebooks).
* `full` mode needs the session to stay open for ~2 hours; Colab disconnects idle sessions, so keep the tab active.
* To save your own edits, use **File → Save a copy in Drive** (the GitHub copy is not changed).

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
differ slightly from the version used for the reported results.

## Local setup (macOS, Windows, Linux)

**Python 3.10–3.13** is required. `onnxruntime` (used by fastembed and the OCR engine) has no build for
Python 3.14+ yet, so a newer default Python will fail with a dependency conflict. Python 3.12 is recommended.

### macOS

```bash
brew install python@3.12        # or the 3.12 installer from python.org
git clone -b 2025paml541-karthik https://github.com/2025paml541-beep/applied-genai-assignment2.git
cd applied-genai-assignment2/part-a
python3.12 -m venv .venv
source .venv/bin/activate        # prompt now starts with (.venv); "pip" and "python" now work
pip install -r requirements.txt
```

### Windows (PowerShell)

Install Python 3.12 from <https://www.python.org/downloads/windows/> (tick **Add python.exe to PATH**) and
Git from <https://git-scm.com/download/win>. Then:

```powershell
git clone -b 2025paml541-karthik https://github.com/2025paml541-beep/applied-genai-assignment2.git
cd applied-genai-assignment2/part-a
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1      # Command Prompt: .venv\Scripts\activate.bat
pip install -r requirements.txt
```

If PowerShell refuses to run `Activate.ps1` ("running scripts is disabled"), run once:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then activate again.

### Linux

```bash
git clone -b 2025paml541-karthik https://github.com/2025paml541-beep/applied-genai-assignment2.git
cd applied-genai-assignment2/part-a
python3.12 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
```

### Run the notebook locally (any OS)

With the virtual environment active:

```bash
pip install jupyter pandas
jupyter notebook notebooks/m1_ingestion.ipynb
```

The notebook detects that the repo is already cloned and works from `part-a/`. Set `MODE` and run all cells, as in Colab.

### Try a search without the notebook

```bash
python
```

then paste the snippet under "Load the index and search" below. Activate the environment again
(`source .venv/bin/activate` on macOS/Linux, `.venv\Scripts\Activate.ps1` on Windows) in every new terminal.

### Optional: Ollama (not needed for this part)

Only for the optional diagram captions (`--captioner ollama`) and, later, the answering LLM (M2/M4).
Install from <https://ollama.com/download> (macOS/Windows/Linux), then `ollama pull qwen2.5vl:7b` for
captions or `ollama pull qwen2.5:7b` for answering (`qwen2.5:3b` on laptops with 8 GB RAM).

## Rebuilding the pipeline from the command line

Download the corpus first (once), then run the steps in order. With the environment active:

**macOS / Linux**

```bash
playwright install chromium                          # once: browser that re-renders the 26 Azure/GCP pages
python src/fetch_corpus.py                           # 121 documents -> corpus/raw/
bash src/run_ingest.sh 4                             # -> data/elements.jsonl + corpus/figures/*.png (one process per document)
python src/chunking.py all                           # -> data/chunks_fixed.jsonl, data/chunks_structured.jsonl
python src/embed_eval.py embed --config structured --model bge-small   # -> index/structured__bge-small/
python src/embed_eval.py eval                        # E2 table -> results/e2_retrieval_comparison.csv
python src/stats.py                                  # E1 inventory -> results/e1_corpus_inventory.md
```

**Windows (PowerShell)**: same steps; ingestion runs through Python instead of the bash script:

```powershell
playwright install chromium
python src/fetch_corpus.py
$env:OMP_NUM_THREADS = "1"; python src/ingest.py --workers 4
python src/chunking.py all
python src/embed_eval.py embed --config structured --model bge-small
python src/embed_eval.py eval
python src/stats.py
```

E2 compares four indexes; build the other three first with `--config fixed|structured --model bge-small|minilm`.
Times on a 4-core CPU: parsing ~40 min, one bge-small index ~15 min, MiniLM ~5 min.
For a quick test, add `--docs aws_100 aws_124 azure_000 gcp_006` to `fetch_corpus.py` and `ingest.py`.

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

## Troubleshooting

| Problem | Fix |
|---|---|
| `zsh: command not found: pip` (macOS) | Use a virtual environment (above); inside it `pip` works. Without one, use `python3 -m pip` |
| `Cannot install fastembed ... onnxruntime` / `ResolutionImpossible` | Your Python is 3.14 or newer. Recreate `.venv` with Python 3.12 |
| `ModuleNotFoundError: fastembed` in Colab | An install step failed earlier; re-run the first cell and read its last lines |
| PowerShell: "running scripts is disabled on this system" | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| `UnicodeDecodeError` on Windows | Pull the latest branch (all files are read as UTF-8), or set `$env:PYTHONUTF8 = "1"` |
| `bash: command not found` on Windows | Use the PowerShell commands above (`python src/ingest.py --workers 4`) |
| Colab shows an old notebook | Close the tab and reopen the link |
| A diagram does not display in `search` mode | The cell downloads that document on demand; check the cell output for a failed download |

## Documentation

* `docs/preprocessing_record.md`: how each modality is parsed, decisions, known limitations.
* `docs/report_part_a_m1_sections.md`: compact draft of report sections 3 (Anchor) and 4 (Corpus and preprocessing, Task A1).
* `results/`: E1 corpus inventory and E2 chunking/embedding comparison.
