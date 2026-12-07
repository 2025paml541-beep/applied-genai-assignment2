# Part B: Versioned prompt registry for material-management exception planning

Individual submission, PCAM ZG516 Assignment 2 Part B (Shubhra, 2025PAML620).

**Use case.** Planners in a sales and distribution organisation work from a daily material-management report:
SAP tables joined per **system, plant and material**, showing stock, open orders, open requirements, provision,
ADU, AMU, AMU12M, unit price, FMR and ABC class. Today they filter the report by hand, check the master data by eye,
work out which materials are about to run out or are overstocked, and decide what to do for each one. This repository
turns that work into four managed, versioned prompts with validated structured outputs, evaluated on a golden set
across three open-weight model families.

## Prompt workflow

```mermaid
flowchart LR
    Q["Planner request<br/>(free text)"] --> P1["1. report_query_extractor<br/>extraction"]
    P1 -->|ReportQuery: filters| F["Filter the SAP report<br/>(system, plant, material rows)"]
    F -->|InventoryRow| P2["2. inventory_data_validator<br/>validation"]
    P2 -->|ValidationReport| P3["3. inventory_health_classifier<br/>classification"]
    P3 -->|HealthAssessment| P4["4. planner_action_note<br/>generation"]
    P4 -->|ActionRecommendation| L["Exception log<br/>for the planner"]
    P1 -. "out of scope / injection" .-> R["Refusal"]
```

| # | Prompt | Role | Input schema | Output schema |
|---|---|---|---|---|
| 1 | `report_query_extractor` | Turns a planner's request into report filters; refuses out-of-scope and injection requests; asks when a material is named but not coded | `ExtractorInput` | `ReportQuery` |
| 2 | `inventory_data_validator` | Lists data-quality and master-data violations of one row (missing values, negative stock, AMU vs ADU, FMR and ABC class, provision) | `ValidatorInput` | `ValidationReport` |
| 3 | `inventory_health_classifier` (v1.0.0, v1.1.0) | Stock-out risk, below safety, excess, dead stock, healthy, no activity or insufficient data, with net available, cover days and demand trend | `ClassifierInput` | `HealthAssessment` |
| 4 | `planner_action_note` (v1.0.0, v1.1.0) | Reorder, stock transfer, cancel or reschedule, provision review, fix master data, monitor or no action, with quantity, priority and a note | `ActionInput` | `ActionRecommendation` (v1.1.0: `ActionRecommendationConsistent`, action must fit the health status) |

## Layout

```
README.md                  this file
requirements.txt
registry/
  prompts/<id>@<version>.yaml   6 prompt versions (4 prompts; classifier and action note have 2 versions)
  registry.py                    load / list / get / render API
rules/
  business_rules.yaml            every threshold, rendered into the prompts and used for ground truth
  reference.py                   deterministic SOP used to compute expected outputs
schemas/*.py               Pydantic v2 input/output models and business-rule validators
llm/
  client.py                      one chat() for Ollama and OpenAI-compatible endpoints (Groq), model variants
  structured.py                  render -> chat -> parse -> validate -> repair (first pass kept separately)
data/
  golden_set.jsonl               95 cases (25 validator, 25 classifier, 25 action, 20 extractor)
  build_golden_set.py            builds and schema-checks the golden set
  DATA_STATEMENT.md              data handling statement
  RULES_REVIEW.md                author review checklist for every rule and label
eval/
  evaluate.py                    one-command evaluation
  metrics.py                     task metrics, validity, latency, tokens, cost
  analyse.py                     error analysis: one failure category per case, edge cases, version diff
  ANALYSIS.md                    results, error analysis, version comparison, model selection (Task B5)
  results/                       per-case logs per model, summary CSVs, response cache
docs/
  report.md                      the Part B report in Markdown (Anchor, Apply, Analyse, Reflect)
report/
  Part_B_Report_Shubhra_2025PAML620.pdf   the Part B report (6 pages)
  build_report.py                rebuilds the PDF from the result CSVs (pip install reportlab)
models/config.yaml         endpoints, quantisation, hardware, prices per model
token_count.py             proves >= 4,000 tokens, none below 500
pipeline.py                runs the 4-prompt workflow end to end on one request
app.py                     Streamlit UI over the registry, workflow and results
```

## Setup

Python 3.10 to 3.13.

```bash
cd part-b/Shubhra_2025paml620
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Models (see `models/config.yaml`):

* **Local, Ollama** (<https://ollama.com/download>): `ollama pull qwen3:1.7b`. Optional: `ollama pull deepseek-r1:7b`
  (`--model deepseek-r1-7b`; 2 to 6 minutes per case on a laptop CPU, about 8 hours for the full golden set).
* **Hosted**: copy `.env.example` to `.env` (git-ignored) and fill in `GROQ_API_KEY` (gpt-oss-20b on Groq).
  Optional: the `DEEPSEEK_*` values to run `--model deepseek-hosted` on an OpenAI-compatible endpoint; the
  reported DeepSeek results are from the local `deepseek-r1-7b`.

## Reproduce the evaluation (one command)

```bash
python eval/evaluate.py --model all --prompt-version all
```

Runs every golden case of every prompt version on gpt-oss-20b, qwen3-1.7b and deepseek-r1-7b at temperature 0 and
seed 42, with at most one repair re-prompt, then writes per-case logs to `eval/results/<model>/` and the comparison
table to `eval/results/summary.csv`. Model responses are cached in `eval/results/cache/`, so on a fresh clone the
command reproduces the reported numbers exactly without calling any model; add `--no-cache` to call the models again.

Other commands:

```bash
python eval/analyse.py                                  # error analysis tables from the per-case logs
python token_count.py                                   # registry size per prompt (Qwen tokenizer)
python registry/registry.py                             # list prompts and versions
python data/build_golden_set.py                         # rebuild and schema-check the golden set
python eval/evaluate.py --model qwen3-1.7b --prompt inventory_health_classifier --prompt-version 1.0.0,1.1.0
python pipeline.py "A-class stock-outs in PL20 with daily usage" --model qwen3-1.7b
```

## Web UI (Streamlit)

```bash
python -m streamlit run app.py                          # opens http://localhost:8501
```

Pages: overview, run the 4-prompt workflow on a planner request, try one prompt version on any golden case
(rendered prompt, output vs expected), results charts, error analysis with every case's raw reply, the registry
(YAML, changelog, variants) and the report rows and rules. With "Use saved responses" on, the golden-set requests
and cases are answered from `eval/results/cache` without calling a model.

## Registry API

```python
from registry.registry import registry

registry.list()                                                    # every prompt version with its metadata
p = registry.get("inventory_health_classifier", version="1.1.0", model="deepseek-r1-7b")
p.params            # default_params merged with the model variant (thinking, JSON mode, max_tokens, ...)
p.render({"row": {...}})                                           # validated input -> chat messages
p.validate_output(reply_dict, context={"row": {...}})              # Pydantic output model + business rules
```

Every prompt file carries `id, version (semver), owner, description, task_type, input_schema, output_schema,
template, model_variants, default_params, changelog, created_at` (plus `status`, `tags`, `few_shots`). A version is
never edited after it is evaluated: a change is a new file with a higher version and a changelog entry.

## Declaration of AI-assistant use

An AI coding assistant (Claude Code) was used to write the boilerplate code (registry loader, LLM client, evaluation
harness, metrics, token counter) and to draft the first version of the business rules, prompts and golden-set cases
from typical SAP material-management practice. The rules, prompts, golden set and analysis were reviewed and
corrected by the author against the organisation's planning process; the review is recorded in
`data/RULES_REVIEW.md`.
