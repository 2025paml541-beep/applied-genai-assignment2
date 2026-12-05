# Part B: Versioned Prompt Registry with Schema-Validated Evaluation

Avinash (2025paml613). Individual submission for PCAM ZG516 Applied Generative AI, Assignment 2, Part B.

- **Report:** [`report.pdf`](report.pdf), at most 8 pages: Anchor, Apply, Analyse, Reflect.
- **Detailed documentation:** [`docs/Part_B_ReadMe.md`](docs/Part_B_ReadMe.md), which links to one document per
  step (B0–B6).

## Use case

**AKS tenant onboarding request triage** for a private, multi-tenant Azure Kubernetes Service platform at a large
aerospace manufacturer (anonymised).

**Today:**
- Application teams request onboarding in ServiceNow, and platform engineers check each request by hand
  against the platform rules.
- This takes 1–2 days, and wrong input and duplicate App IDs or AD groups often make the pipeline fail.

**The pipeline:** four versioned prompts, each with Pydantic-validated input and output.

| Step | Prompt | Role | Output |
|---|---|---|---|
| P1 | `request_extractor` | extraction | `OnboardingRequest` |
| P2 | `policy_validator` | validation against rules R1–R13 | `PolicyReport` |
| P3 | `approval_router` | classification | `RoutingDecision` |
| P4 | `plan_generator` | generation | `ProvisioningPlan` + reply |

All data is synthetic; see [`data/DATA_STATEMENT.md`](data/DATA_STATEMENT.md).

## Layout

```
2025paml613_Avinash/
├── README.md                  # this file: setup and one command to reproduce the evaluation
├── report.pdf                 # final report (<= 8 pages)
├── requirements.txt
├── .env.example               # copy to .env (git-ignored) and add GROQ_API_KEY
├── registry/
│   ├── prompts/*.yaml         # 4 prompts, 5 versions (request_extractor 1.0.0 and 1.1.0)
│   └── registry.py            # list / get / render / parse API with load-time contract checks
├── schemas/*.py               # Pydantic v2 input/output models and business-rule validators
├── data/
│   ├── golden_cases.yaml      # 25 author-written cases
│   ├── build_gold.py          # checks every case against the schemas and a reference rule engine
│   ├── golden_set.jsonl       # generated golden set
│   └── DATA_STATEMENT.md
├── eval/
│   ├── evaluate.py            # parse -> validate -> one repair -> metrics; resumable per-case logs
│   ├── metrics.py, reference_rules.py, llm.py, error_analysis.py
│   └── results/               # runs/<model>/<prompt>@<version>.jsonl, summary.md, error_analysis.md
├── models/
│   ├── config.yaml            # endpoints, quantisation, hardware, prices per model
│   └── Modelfile.deepseek-r1-7b-16k
├── tests/                     # schema and registry checks
├── token_count.py             # token count per prompt (>= 4,000 in total)
└── docs/                      # step documents B0–B6 and figures
```

## Setup

From this folder, in PowerShell (Python 3.12):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
# if Activate.ps1 fails ("running scripts is disabled"), run this first, then activate again:
#   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
pip install -r requirements.txt
Copy-Item .env.example .env     # then add GROQ_API_KEY

# Local DeepSeek model (Ollama, installed outside the venv). The 16K-context tag is required: Ollama's
# OpenAI-compatible endpoint otherwise runs with a 4K context, which is smaller than the prompts.
ollama pull deepseek-r1:7b
ollama create deepseek-r1-7b-16k -f models\Modelfile.deepseek-r1-7b-16k

python tests\test_schemas.py    # 28/28
python tests\test_registry.py   # 16/16
python token_count.py           # 15,535 tokens for the latest versions
```

## Reproduce the evaluation

```powershell
python data\build_gold.py                                                              # build and check the golden set
python eval\evaluate.py --model all --prompt-version 1.0.0                             # all 4 prompts, 3 models
python eval\evaluate.py --model all --prompt-version 1.1.0 --prompts request_extractor # version comparison
python eval\error_analysis.py                                                          # failure categories and examples
```

**Notes:**
- **Models:** they are listed in `models/config.yaml`.
  - gpt-oss-20b and Qwen3.8-27B run on Groq and need `GROQ_API_KEY`.
  - DeepSeek-R1 7B runs locally through Ollama.
  - Use `--model <key>` to run one model, and `--prompts` and `--cases` for a subset.
- **Resuming:** runs resume, so re-running a command skips the cases already logged. Add `--rerun` to start
  again, or `--out <folder>` to write a separate set of results (used for the repeat runs in
  `eval/results/repeat/`).
- **Time and cost:**
  - Groq: a few minutes per model on pay-as-you-go, under $1 in total for everything in this project. The free
    tier's 200K-tokens-per-day cap stops a run part-way; re-run the same command the next day.
  - DeepSeek: about 4–5 hours on a laptop CPU.
- **Outputs:**
  - per-case logs in `eval/results/runs/`;
  - `summary_<model>.csv` and `summary.md`, rebuilt with `python eval\evaluate.py --summary-only`;
  - `error_analysis.md`.

## Results in brief

Full results are in [`docs/B5_cross_model.md`](docs/B5_cross_model.md).

| Prompt | Selected model @ version | Main metric | Fallback |
|---|---|---|---|
| request_extractor | Qwen3.8-27B @ 1.1.0 | field accuracy 0.996 | gpt-oss-20b @ 1.0.0 |
| policy_validator | Qwen3.8-27B @ 1.0.0 | violation F1 0.980 | gpt-oss-20b |
| approval_router | Qwen3.8-27B @ 1.0.0 | route accuracy 1.00 | gpt-oss-20b |
| plan_generator | gpt-oss-20b @ 1.0.0 | plan accuracy 1.00 | Qwen3.8-27B |

DeepSeek-R1 7B on a laptop CPU failed the output contract on most cases and is not selected.

## Declaration of AI-assistant use

An AI coding assistant (Claude Code) was used for:
- **Engineering code:** the folder setup, Pydantic schema code, registry loader, evaluation harness, metrics,
  error analysis and token counter.
- **Prompt wording:** it drafted the 1.0.0 prompt wording from the author's platform rules. The descriptions and
  few-shot texts were reviewed and reworded with AI assistance and checked by the author. The changes in 1.1.0
  were decided by the author from the error analysis; the wording was drafted with AI assistance.
- **Golden set:** it converted the author's 25 cases into YAML and flagged the inconsistencies found by the
  checks. The author decided each fix.
- **Rules:** it suggested some failure modes and rules, which are marked as accepted suggestions in B1.
- **Report:** it drafted the report's descriptive sections.

The organisation, business process, platform rules R1–R7, the golden-set scenarios and expected outcomes, and
the decisions in the analysis are the author's own work. See [`docs/Part_B_ReadMe.md`](docs/Part_B_ReadMe.md) §7
for details.
