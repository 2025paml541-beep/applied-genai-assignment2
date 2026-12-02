# Assignment 2 Part A: Multimodal retrieval over cloud architecture documents

PCAM ZG516 Applied Generative AI, Group Major Project **Part A (group work)**.
All commands below run from this `part-a/` folder. This folder holds the **M1 ingestion** work: corpus, parsing of text/tables/figures,
chunking and embeddings. M2 (retrieval), M3 (evaluation) and M4 (prompting) build on the files in `data/` and `index/`.
The **M2 retrieval, memory and `answer()` pipeline** and the end-to-end notebook are described under
[Member 2 (M2)](#member-2-m2-retrieval-memory-llm-client-and-integration) below.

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
* `docs/hld_lld.md` (M2): HLD, LLD, class and sequence diagrams, error handling, constraint-to-design mapping (Task A3).
* `docs/report_part_a_m2_sections.md` (M2): draft of report sections 6 (Task A2) and 7 (Task A3).
* `results/e3_*`, `results/e4_*` (M2): retrieval design comparison and the memory transcript.

## Member 2 (M2): retrieval, memory, LLM client and integration

M2 owns **Task A2** (vector store, metadata schema, hybrid retrieval, memory), **Task A3** (HLD/LLD), the shared
**LLM client**, the **`answer()` hand-off function** used by M3 and M4, the **end-to-end notebook** and
experiments **E3, E4 and E10** (rubric: A2 2.0 + A3 1.5).

### What M2 added

| File | Purpose |
|---|---|
| `src/llm_client.py` | The one shared LLM call: Ollama or any OpenAI-compatible endpoint (Groq, Together, vLLM), temperature 0, seed 42, Qwen3 thinking off, retries with backoff, Qwen-tokenizer token counts, latency, optional response cache, call log |
| `src/retrieve.py` | In-memory vector store over M1's index, metadata pre-filters, BM25, hybrid RRF fusion, ontology-aware query routing, optional cross-encoder re-ranker, CLI |
| `src/memory.py` | Short-term conversation memory, follow-up rewriting (rule + few-shot LLM + validation), answers from memory for source questions, long-term answer cache |
| `src/answer.py` | `answer(question, history)`: guardrail hooks → rewrite → cache → retrieval → evidence gate → context → prompt → LLM → citations → log; naive whole-page baseline; CLI |
| `src/e3_retrieval.py` | E3: text-only baseline vs multimodal / hybrid / filtered / re-ranked retrieval; evidence-gate calibration |
| `src/e4_memory.py` | E4: scripted multi-turn conversations with no-memory and history-in-prompt controls |
| `notebooks/part_a_end_to_end.ipynb` | E10: the integrated notebook (built by `notebooks/build_e2e_notebook.py`, committed with outputs) |
| `docs/hld_lld.md`, `docs/report_part_a_m2_sections.md` | Task A3 design document; report draft for sections 6 and 7 |
| `results/e3_retrieval_design.{csv,md}`, `results/e3_per_query.json`, `results/e3_evidence_gate.md` | E3 results |
| `results/e4_memory_transcript.md`, `results/e4_memory_log.json` | E4 transcript and per-turn log |
| `results/logs/queries.csv` | The team query log: one row per `answer()` call (M3 builds every benchmark table from it) |

### Set up the answering LLM

Install the Part A environment first (see [Local setup](#local-setup-macos-windows-linux)). Then pick one endpoint;
nothing else changes, because every call goes through `src/llm_client.py`.

**Local, Ollama (default, used for the reported numbers):**

```bash
# install from https://ollama.com/download, then:
ollama pull qwen3:1.7b          # 1.4 GB, Q4_K_M; runs on CPU
python src/llm_client.py        # prints provider/model and a test answer
```

**Hosted, Groq (or any OpenAI-compatible endpoint):** create `part-a/.env` (git-ignored, never commit keys):

```
LLM_PROVIDER=openai
LLM_MODEL=qwen/qwen3-32b
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_API_KEY=<your key>
```

Other settings: `LLM_CACHE=1` reuses cached responses for identical requests; `LLM_TIMEOUT` (seconds, default 180).

> Why `qwen3:1.7b`: `qwen3:4b` on Ollama is the thinking-only build; it ignored `think: false`, wrote its reasoning
> into the answer and ran at ~8 tokens/s on CPU (~100 s per answer). `qwen3:1.7b` answers in 2–26 s on an 18-core CPU.

### Run M2's parts

```bash
python src/retrieve.py "What address range does the AppServiceSubnet use?"         # search only, prints ranked chunks
python src/retrieve.py "Which messaging services exist?" --provider azure --modality table
python src/answer.py "What is the Azure equivalent of AWS Marketplace?"             # full pipeline, cited answer
python src/answer.py "What is the Azure equivalent of AWS Marketplace?" --pages     # naive whole-page baseline
python src/e3_retrieval.py            # E3 (~1 min); uses data/golden_set.jsonl if present, else data/dev_queries.jsonl
python src/e4_memory.py               # E4 (~5 min on CPU)
```

Notebook: open `notebooks/part_a_end_to_end.ipynb` in Jupyter from the activated `.venv` (or in Colab, where the first
cells clone the repo, install Ollama and pull the model, or use Groq through the `GROQ_API_KEY` Colab secret).
To rebuild and re-execute it:

```bash
python notebooks/build_e2e_notebook.py
jupyter nbconvert --to notebook --execute --inplace notebooks/part_a_end_to_end.ipynb
```

If Windows Application Control blocks `jupyter.exe` ("An Application Control policy has blocked this file"), execute
it through the Python API instead:
`python -c "import nbformat as n; from nbconvert.preprocessors import ExecutePreprocessor as E; p='notebooks/part_a_end_to_end.ipynb'; nb=n.read(p,4); E(timeout=900).preprocess(nb,{'metadata':{'path':'notebooks'}}); n.write(nb,p)"`

### Using `answer()` (for M3 and M4)

```python
import sys; sys.path.insert(0, "src")
from answer import answer, set_guards
from memory import ConversationMemory

out = answer("What is the Azure equivalent of AWS Marketplace?", qid="b02", variant="zero_shot")
out["answer"], out["citations"], out["chunk_ids"], out["input_tokens"], out["output_tokens"], out["latency_s"]

mem = ConversationMemory()                       # or an OpenAI-style list of {"role", "content"} messages
answer("What is the Azure equivalent of AWS Marketplace?", mem)
answer("And what about Google Cloud?", mem)      # rewritten to a standalone question before retrieval
```

| Keyword | Default | Use |
|---|---|---|
| `qid`, `variant`, `run_id` | `""`, `"default"`, `""` | Written to the log so M3 can group rows (golden id, prompt variant, run) |
| `prompt_builder` | grounded default prompt | **M4**: `builder(question, sources, history_msgs, plan) -> messages`; `sources[i]` has `id` (S1..), `doc_id`, `page`, `modality`, `title`, `section`, `text`; `answer.format_sources(sources)` renders them |
| `set_guards(guard_in, guard_out)` | none | **M4**: `guard_in(q) -> {"allowed", "reason", "message"}`; `guard_out(result, sources) -> result`; timed as `guard_in_s` / `guard_out_s` (FR4) |
| `context_mode` | `"chunks"` | `"pages"` = naive baseline that sends the whole retrieved pages (token comparison, NFR2) |
| `use_cache` | `False` | Long-term answer cache; run consistency with and without it (NFR1) |
| `k`, `mode`, `routing`, `rerank`, `filters` | 5, `"hybrid"`, `"auto"`, `False`, none | Retrieval settings; `filters={"cloud_provider": "azure", "modality": ["table"]}` on any ontology field, plus `date_from` / `date_to` |
| `token_budget`, `max_tokens`, `min_dense` | 1200, 300, 0.65 | Context budget, answer length, evidence-gate threshold |
| `history_in_prompt` | `False` | Also send the chat history to the answering prompt (E4 control) |

The return value also carries `standalone_question`, `rewrite` (none / rule / llm / heuristic / memory), `refused`,
`grounded`, `sources`, `context_tokens`, `retrieval_s`, `llm_s`, `cached`, `top_dense` and `error`. Every call appends
a row to `results/logs/queries.csv` (`log=False` turns this off) and every LLM call to `results/logs/llm_calls.jsonl`.
Use `retrieve.is_hit(chunk, gold)` for the retrieval hit rule (same document, gold page in `chunk["pages"]`).

### Results so far (35 dev questions; final numbers on M3's test split)

| Retrieval (E3) | R@1 | R@5 | MRR@10 | Table R@5 | Search p50 |
|---|---|---|---|---|---|
| Text-only baseline (dense, text chunks) | 0.400 | 0.657 | 0.503 | 0.273 | <30 ms |
| Multimodal, dense | 0.600 | 0.886 | 0.720 | 0.909 | 2 ms |
| **Multimodal, hybrid + auto routing (default)** | **0.743** | **0.971** | **0.846** | **1.000** | **3 ms** |
| + cross-encoder re-ranker | 0.771 | 0.971 | 0.858 | 1.000 | 2–3 s |

* **Memory (E4):** follow-ups ("And what about Google Cloud?", "How does AWS describe the same pillar?", "in that
  design") are answered correctly; source questions are answered from memory at 0 tokens; without memory the same
  follow-ups get generic or refused answers (`results/e4_memory_transcript.md`).
* **Tokens:** chunk context uses 50% fewer input tokens than whole pages on the notebook examples (1,258 vs 2,502)
  and, with neither prompt cached, ~3x less LLM time on CPU (17.2 s vs 48.6 s for the Marketplace question);
  out-of-scope questions are refused before the LLM (0 tokens, < 0.1 s).
* **Latency:** 2–26 s per answered question with Qwen3-1.7B on CPU, retrieval < 0.1 s (FR3 limit: 90 s P95).

### Design decisions and known limitations

* No vector database: 16.7k x 384 vectors fit in 25 MB, so exact NumPy search (~3 ms) with boolean-mask pre-filters
  is simpler and exact; switch to FAISS/Qdrant only if the corpus grows by ~100x.
* The re-ranker is off by default: +0.012 MRR for ~2–3 s per query on CPU.
* Provider swaps in follow-ups are rewritten by a rule because the 1.7B model kept the old provider; other rewrites
  use the LLM and are validated.
* Ollama reuses its KV cache for an identical prompt prefix, so a repeated question can run ~5x faster; latency
  benchmarks should interleave questions (M3).
* Page-level gold labels are strict: correct answers sometimes cite another page or document with the same fact
  (e.g. SYN cookies on aws_080 p.11 instead of p.15; the Marketplace mapping in azure_007 as well as azure_006).
* The E3 numbers are on the dev questions the retrieval design was tuned on; report final numbers on the test split.

### M3 evaluation (E5 and E6)

Use [the 46-question golden set](data/golden_set.jsonl) for dev/test evaluation. The
[M3 report sections](docs/report_part_a_m3_sections.md) contain retrieval results, answer-judge agreement,
latency, consistency and token benchmarks, failure analysis, and commands to reproduce the run.

### M4 prompting, guardrails and ontology (E7, E8, E9)

M4 fills M2's `prompt_builder` and `set_guards` slots and M3's `--integration` hook without changing their code:
[`data/ontology.yaml`](data/ontology.yaml) (metadata ontology and AWS/Azure/Google Cloud service map),
[`src/guardrails.py`](src/guardrails.py) (input/output guardrails and DoS limiter),
[`src/prompts/`](src/prompts/) (zero-shot, f-string, three-shot, Jinja2 + ontology, CREATE and the E8-optimised
prompt) and [`src/m4_integration.py`](src/m4_integration.py) (for `evaluate_m3.py --integration m4_integration`).
The [M4 report sections](docs/report_part_a_m4_sections.md) contain the guardrail tests and FR4 overhead, the
prompt ablation and benchmark table, the self-improving prompt log with its held-out result, and the commands to
reproduce every result in [`results/m4/`](results/m4/). The answering model is local (`qwen3:1.7b`); the judge and
the prompt optimiser use a hosted model whose key goes in the git-ignored `part-a/.env` as `GROQ_API_KEY`.
