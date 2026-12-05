# B0 Setup

[← Back to Part B main document](Part_B_ReadMe.md)

## Contents

1. [Branch and folder](#1-branch-and-folder)
2. [Folder layout](#2-folder-layout)
3. [Python environment](#3-python-environment)
4. [API keys](#4-api-keys)
5. [Local model (Ollama)](#5-local-model-ollama)
6. [Hardware](#6-hardware)
7. [Check that the models are reachable](#7-check-that-the-models-are-reachable)

## 1. Branch and folder

Part B is individual work. It lives on its own branch, created from the latest `main`, in its own folder:

```powershell
git checkout main
git pull origin main
git checkout -b 2025paml613_Avinash_Part_b
```

Folder: `part-b/2025paml613_Avinash/`. It is named by BITS ID plus name, close to the convention in
[`part-b/README.md`](../../README.md). The folder is self-contained, so it can be zipped and submitted on its own.

## 2. Folder layout

The layout follows the assignment's section 4.7 deliverables checklist:

| Path | Purpose | Status |
|---|---|---|
| [`README.md`](../README.md) | Setup and the one command that reproduces the evaluation | Skeleton |
| [`requirements.txt`](../requirements.txt) | Python dependencies | Done |
| [`.env.example`](../.env.example) | Template for API keys (real `.env` is git-ignored) | Done |
| `registry/prompts/*.yaml`, `registry/registry.py` | Versioned prompts and the load / get / list / render API | B3 |
| [`schemas/`](../schemas/) | Pydantic v2 input/output models | Done (B2) |
| `data/golden_set.jsonl`, [`data/DATA_STATEMENT.md`](../data/DATA_STATEMENT.md) | Golden set and data handling statement | Statement done (B1) |
| `eval/evaluate.py`, `eval/metrics.py`, `eval/results/` | Evaluation harness, metrics, per-case logs | B4 |
| `models/config.yaml` | Endpoints, quantisation and parameters per model | B4 |
| `token_count.py` | Proves the registry holds at least 4,000 tokens | B3 |
| [`tests/`](../tests/) | Schema and registry checks | Started (B2) |
| [`docs/`](.) | This documentation | Ongoing |
| `report.pdf` | Final report, at most 8 pages | B6 |

## 3. Python environment

Part B has its own virtual environment, separate from Part A's. From `part-b/2025paml613_Avinash/`, in
PowerShell (Python 3.12):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

If `Activate.ps1` fails with *"running scripts is disabled on this system"*, allow scripts for the current
PowerShell session only, then activate again:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

`-Scope Process` changes the policy only for this terminal window; it resets when the window closes.

Check the install:

```powershell
python -c "import pydantic, yaml, jinja2, openai, dotenv, tokenizers; print('pydantic', pydantic.VERSION)"
```

| Package | Why |
|---|---|
| `pydantic` v2 | Input/output schemas and business-rule validators |
| `pyyaml` | Registry storage (`registry/prompts/*.yaml`, `models/config.yaml`) |
| `jinja2` | Prompt templates with typed variables |
| `openai` | One OpenAI-compatible client for both Groq and the local Ollama server |
| `python-dotenv` | Loads API keys from the git-ignored `.env` |
| `tokenizers`, `huggingface_hub` | Model tokenizers for `token_count.py` |

The `.venv` folder is git-ignored.

## 4. API keys

```powershell
Copy-Item .env.example .env     # then set GROQ_API_KEY in .env
```

- The Groq key is the author's personal key, also used in Part A.
- Groq serves only open-weight models here (`gpt-oss-20b`, Qwen).
- `.env` is git-ignored (root `.gitignore`: `.env`, `*.env`); only `.env.example` is committed.

## 5. Local model (Ollama)

Ollama is a separate application, not a Python package, so models are pulled outside the virtual environment.
They are stored in `%USERPROFILE%\.ollama\models`.

```powershell
ollama pull deepseek-r1:7b      # DeepSeek-R1-Distill-Qwen-7B, Q4_K_M, 4.7 GB
ollama list
ollama run deepseek-r1:7b "Reply with the word OK only."    # quick test; /bye to exit
```

The `deepseek-r1:7b` tag is DeepSeek-R1-Distill-Qwen-7B: Qwen2 architecture, 7.6B parameters, Q4_K_M
quantisation, 131k context (confirmed with `ollama show deepseek-r1:7b`). The `:8b` tag is a different,
Qwen3-based distill.

If a download is interrupted, re-running `ollama pull` resumes from the partial file.

**16K-context tag (required for the evaluation).**
- **The problem:** Ollama's OpenAI-compatible endpoint ignores a per-request `num_ctx` and runs with a 4,096-token
  context. That is smaller than the registry prompts (about 3.2–5.5K tokens) plus R1's reasoning.
- **The fix:** build a tag with a 16K context once, from the Modelfile in `models/`.
  `models/config.yaml` points at this tag.

```powershell
ollama create deepseek-r1-7b-16k -f models\Modelfile.deepseek-r1-7b-16k
ollama ps        # while a request runs, CONTEXT shows 16384
```

## 6. Hardware

| Component | Value |
|---|---|
| CPU | AMD Ryzen AI 7 350, 8 cores / 16 threads |
| RAM | 23.3 GB |
| GPU | AMD Radeon 860M (integrated); Ollama runs on the CPU |
| OS | Windows 11 |

Notes:
- The 7B Q4 model needs about 6 GB of free RAM, so close other heavy apps before a local run.
- Expect about 8–12 tokens/s. R1 writes `<think>` reasoning before answering, so a call takes about 1–3
  minutes.
- Local evaluation runs are therefore resumable and run in the background.

## 7. Check that the models are reachable

```powershell
python -c "import os,dotenv,openai; dotenv.load_dotenv(); g=openai.OpenAI(base_url='https://api.groq.com/openai/v1',api_key=os.environ['GROQ_API_KEY']); print(sorted(m.id for m in g.models.list().data if any(s in m.id for s in ('qwen','gpt-oss','deepseek'))))"
ollama list
```

Result at setup time:
- **Groq:** `openai/gpt-oss-20b`, `openai/gpt-oss-120b`, `openai/gpt-oss-safeguard-20b`, `qwen/qwen3.8-27b`. Groq
  no longer hosts a DeepSeek model, which is why DeepSeek runs locally.
- **Ollama:** `deepseek-r1:7b`, `qwen3:1.7b`.
