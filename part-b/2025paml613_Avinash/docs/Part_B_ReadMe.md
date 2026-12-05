# Part B: Versioned Prompt Registry with Schema-Validated Evaluation and Model Migration

Avinash (2025paml613). PCAM ZG516 Applied Generative AI, Assignment 2, Part B (individual, 8 marks).

This is the main document for Part B. Each step has its own detailed file, linked below.

## Contents

1. [Problem statement](#1-problem-statement)
2. [Organisation and domain](#2-organisation-and-domain)
3. [Steps and documents](#3-steps-and-documents)
4. [Environment setup](#4-environment-setup)
5. [LLMs used](#5-llms-used)
6. [Repository layout](#6-repository-layout)
7. [Declaration of AI-assistant use](#7-declaration-of-ai-assistant-use)

## 1. Problem statement

Enterprises run many prompts that change over time, are owned by different teams, feed systems that expect a
fixed structure, and must keep working when the underlying model changes. Part B asks for a small but
production-shaped **prompt registry** for a real use case from the student's own organisation.

| Requirement | Minimum |
|---|---|
| Prompts | At least 4, each with a different role in the workflow |
| Size | At least 4,000 tokens in total (counted with a target model's tokenizer); none under 500; no filler |
| Metadata per prompt | id, semver version, owner, description, task_type, input/output schema, template, model_variants, default_params, changelog, created_at |
| Versioning | At least one prompt with 2 or more versions, and the difference evaluated |
| Schemas | Pydantic v2 input and output for every prompt: Enum/Literal, nested models, Field constraints, at least one business-rule validator. First-pass validity and validity after repair reported separately |
| Golden set | At least 20 checked cases, at least 4 of them edge or adversarial; provenance explained |
| Evaluation | Automated and reproducible with one command; per-case logs |
| Models | At least 3 open-weight models, one each from Qwen, DeepSeek and gpt-oss-20b; no closed models |
| Outcome | A migration plan (model X → Y) or a justified choice of model per prompt |
| Report | At most 8 pages: Anchor, Apply, Analyse, Reflect |

**Rubric (8 marks):**

| Criterion | Marks |
|---|---|
| Anchor | 1.0 |
| Registry | 1.5 |
| Schemas | 1.5 |
| Golden set and harness | 1.5 |
| Cross-model comparison | 1.5 |
| Reflection | 1.0 |

**Deductions:**
- −2 for a closed model.
- −1 if the evaluation cannot be reproduced from the README.
- −1 for unmasked PII.
- A copied golden set scores zero.

## 2. Organisation and domain

- **Organisation:** a large aerospace manufacturer, internal IT. It is not named, for compliance reasons.
- **Domain:** platform engineering, specifically a multi-tenant **Azure Kubernetes Service (AKS)** platform for
  internal application teams with containerised workloads.
- **Platform design:**
  - Hub-and-spoke clusters, with Argo CD on the hub.
  - GitLab pipelines running Terraform.
  - One namespace per App ID.
  - A shared ACR with one repository per team.
  - Default-deny network policies enforced by Kyverno.
- **Use case: AKS tenant onboarding request triage.** Application teams request onboarding through ServiceNow.
  After the manager approves, the platform team checks each request by hand against the platform rules before
  running the pipeline. This takes 1–2 days, and the most common failures are wrong or incomplete input and
  duplicate App IDs or AD groups.
- **The LLM pipeline:** four prompts turn the request into a typed record, check it against the platform rules,
  route it to the right approver, and generate a Terraform-shaped provisioning plan. Each output is validated by
  Pydantic before the next step.

```
ServiceNow request ─► P1 request_extractor ─► P2 policy_validator ─► P3 approval_router ─► P4 plan_generator
                      (extraction)            (validation)           (classification)      (generation)
```

**Data:** fully synthetic, with the real schema and rules. See [`DATA_STATEMENT.md`](../data/DATA_STATEMENT.md).

Details: [B1 Use case](B1_use_case.md).

## 3. Steps and documents

| Step | Document | Contents | Status |
|---|---|---|---|
| B0 | [B0 Setup](B0_setup.md) | Branch, folder layout, venv, API keys, Ollama model, hardware | ✅ Done |
| B1 | [B1 Use case](B1_use_case.md) | Organisation, baseline process, failures, prompt flow, fields, naming, rules R1–R13, routing | ✅ Done |
| B2 | [B2 Schemas](B2_schemas.md) | Pydantic I/O models, business-rule validators, 28/28 checks | ✅ Done |
| B3 | [B3 Registry](B3_registry.md) | 4 prompts, 5 versioned YAML files (15,535 tokens, latest versions), model variants, registry API, token count, 16/16 checks | ✅ Done (request_extractor 1.1.0 added after the first evaluation) |
| B4 | [B4 Golden set and evaluation](B4_golden_set_and_eval.md) | Case format, reference rule engine, golden-set builder, harness, metrics, model config | ✅ Done |
| B5 | [B5 Cross-model comparison](B5_cross_model.md) | 3 models, v1 vs v2, error analysis ([`eval/error_analysis.py`](../eval/error_analysis.py)), model selection | ✅ Done: 3 models × 4 prompts, extractor 1.0.0 vs 1.1.0 with repeat runs, model per prompt |
| B6 | [B6 Report draft](B6_report_draft.md) | Report of at most 8 pages and reflection | ✅ Done: reviewed by the author; exported to `report.pdf` (7 pages) |

## 4. Environment setup

From `part-b/2025paml613_Avinash/`, in PowerShell (Python 3.12):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
# if Activate.ps1 fails ("running scripts is disabled"), run this first, then activate again:
#   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env          # add GROQ_API_KEY
ollama pull deepseek-r1:7b           # local DeepSeek model (outside the venv)
ollama create deepseek-r1-7b-16k -f models\Modelfile.deepseek-r1-7b-16k   # 16K context, required
python tests\test_schemas.py         # sanity check: 28/28
```

Full details, including hardware and the reachability check: [B0 Setup](B0_setup.md).

## 5. LLMs used

Open-weight models only, one or more from each required family:

| Family | Model | Provider | Quantisation | Hardware | Role in evaluation |
|---|---|---|---|---|---|
| gpt-oss | `openai/gpt-oss-20b` | Groq (hosted) | Provider-managed | Groq LPU | Evaluated on all 4 prompts |
| Qwen | `qwen/qwen3.8-27b` | Groq (hosted) | Provider-managed | Groq LPU | Evaluated on all 4 prompts |
| DeepSeek | `deepseek-r1:7b` (DeepSeek-R1-Distill-Qwen-7B), run as `deepseek-r1-7b-16k` with a 16K context | Ollama (local) | Q4_K_M | Ryzen AI 7 350 CPU, 23 GB RAM | Evaluated on all 4 prompts |

Notes:
- **Determinism:** temperature 0 and a fixed seed wherever the provider supports it. Parameters are recorded in
  `models/config.yaml` (B4).
- **Model-specific differences** are captured as `model_variants` in each registry entry (B3): for example, gpt-oss
  `reasoning_effort` and JSON mode, Qwen thinking off, and DeepSeek `<think>` tag stripping with a larger
  `max_tokens`.
- **No LLM-as-judge:** the P4 reply text is scored with a deterministic rubric (B4), so no judge model or
  calibration is needed.
- **Results and model choice:** [B5](B5_cross_model.md). Qwen3.8-27B is used for P1–P3 and gpt-oss-20b for P4.

## 6. Repository layout

```
part-b/2025paml613_Avinash/
├── README.md              # setup + one command to reproduce evaluation
├── requirements.txt
├── .env.example
├── registry/
│   ├── prompts/*.yaml     # 4 prompts, 5 versions (B3)
│   └── registry.py        # registry API (B3)
├── schemas/               # Pydantic I/O models and business rules (B2)
├── data/
│   ├── golden_cases.yaml  # 25 author-written cases (B4)
│   ├── build_gold.py      # validates the cases and builds golden_set.jsonl
│   ├── golden_set.jsonl   # generated golden set
│   └── DATA_STATEMENT.md  # data handling (B1)
├── eval/                  # harness, metrics, error analysis, per-case logs (B4, B5)
├── models/                # config.yaml, DeepSeek 16K Modelfile
├── tests/                 # schema and registry checks
├── docs/                  # this documentation; figures/ holds the pipeline diagram
├── token_count.py         # token counter (B3)
└── report.pdf             # final report (B6)
```

## 7. Declaration of AI-assistant use

An AI coding assistant (Claude Code) was used for boilerplate and engineering code: the folder setup, the Pydantic
schema code, the registry loader, the evaluation harness, the metrics and the token counter. It also suggested
some failure modes and rules, which are marked as accepted suggestions in [B1](B1_use_case.md).

The organisation, business process, platform rules R1–R7, the decision to accept the other rules, the prompts'
content, the golden set and the analysis are the author's own work.

For the prompts:
- The 1.0.0 wording was drafted by the assistant from the author's platform rules (B1).
- Before the first evaluation, the descriptions and few-shot texts were reviewed and reworded with AI assistance,
  and checked by the author.
- Changes in 1.1.0 are driven by the error analysis and decided by the author.

For the golden set:
- The author wrote the 25 scenarios, request texts and expected outcomes.
- The assistant converted them into the YAML case format.
- The assistant pointed out inconsistencies found by the schema and rule-engine checks; the author decided
  each fix.
