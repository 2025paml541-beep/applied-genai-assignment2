# Part B: Versioned Prompt Registry with Schema-Validated Evaluation

Student: 2025paml541 (individual work). Layout follows Section 4.7 of the assignment.

| Path | Contents |
|---|---|
| `registry/prompts/*.yaml` | Versioned prompts (one file per version) |
| `registry/registry.py` | Load / get / list / render API: `Registry().get("<id>", version="1.2.0", model="qwen3-32b")` |
| `schemas/*.py` | Pydantic v2 input/output models with business-rule validators |
| `data/golden_set.jsonl` | Golden set (20+ cases, 4+ edge/adversarial) |
| `data/DATA_STATEMENT.md` | Data handling statement |
| `models/config.yaml`, `models/client.py` | Endpoints, quantisation, parameters per model; one client for all |
| `eval/evaluate.py`, `eval/metrics.py` | One-command evaluation and task metrics |
| `eval/results/` | Per-case logs (`<model>/<prompt>@<version>.jsonl`) and `summary.csv` |
| `token_count.py` | Token count per prompt (proves 4,000+ total, 500+ each) |
| `tests/test_harness.py` | Offline self-test of the harness with a mock model |
| `tools/build_golden.py` | Compiles hand-written cases in `data/golden_src/*.yaml` into `data/golden_set.jsonl` and checks them (20+, 4+ edge, schema-valid, no rule breaks) |
| `tools/run_chain.py` | Runs the 4-step chain end to end on one transaction |
| `tools/report_tables.py` | Generates the report tables (inventory, results, v1 vs v2, migration gates) into `docs/report_tables.md` |

## Setup

```bash
cd part-b/2025paml541
python3.12 -m venv .venv && source .venv/bin/activate        # Windows: py -3.12 -m venv .venv; .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env                                          # then put your Groq API key in .env
python models/client.py --check                               # confirms the configured model ids exist
```

## Reproduce the evaluation (one command)

```bash
python eval/evaluate.py --model all --prompt all --prompt-version all
```

Options: `--model qwen3-32b`, `--prompt <id>`, `--prompt-version 1.2.0|latest|all`, `--no-repair`, `--limit 3`.
Temperature is 0 and the seed is fixed (`models/config.yaml`). Schema validity is reported first-pass and
after one repair attempt, separately.

Use case: anomaly triage for money-movement API transactions, as a 4-step chain:
`txn_extractor` (extraction) → `anomaly_classifier` (classification) → `policy_validator` (validation) →
`case_summarizer` (generation). Schemas are in `schemas/payments.py`.

Other checks:

```bash
python token_count.py            # token count per prompt with the Qwen2.5 tokenizer
python tests/test_harness.py     # offline harness test (mock model, no API key)
python tools/build_golden.py     # compile and check the golden set
python tools/report_tables.py --baseline gpt-oss-20b --candidate qwen3.8-27b
```

## Models

Open-weight only, one per family (`models/config.yaml`):

| Name | Family | Where | Model |
|---|---|---|---|
| `qwen3.8-27b` | Qwen | Groq | `qwen/qwen3.8-27b` |
| `gpt-oss-20b` | OpenAI gpt-oss | Groq | `openai/gpt-oss-20b` |
| `deepseek-r1-8b` | DeepSeek | Ollama, local | `deepseek-r1:8b` (Groq no longer hosts DeepSeek models) |

For the DeepSeek runs, install Ollama (<https://ollama.com/download>), then:

```bash
ollama pull deepseek-r1:8b
python eval/evaluate.py --model deepseek-r1-8b --prompt all --prompt-version all
```

Record the machine (CPU/GPU, RAM) in the report: local latency is not comparable with Groq's hosted latency. Local Ollama equivalents are listed (commented) in
`models/config.yaml`.

## Declaration of AI-assistant use

An AI coding assistant (Claude) was used in this part, as follows:

* **Code:** the prompt registry, model client, evaluation harness, metrics, token counter, golden-set
  builder, chain runner, report-table generator and test scaffolding; the Pydantic schema structure; and the
  code that implements my business rules R1–R4 and C1, written from rules I specified.
* **Formatting:** turning my rough labelled examples and analyst notes into golden-set YAML files. Values
  I did not state were filled with plausible synthetic values and marked `# assumed` in `data/golden_src/`.
* **Running:** executing the evaluation on the Groq-hosted models and generating the result tables.
* **Report:** assembling `docs/report.md` and `report.pdf`: generated tables and setup facts, and turning my
  answers to the report questions into prose, with factual figures from the evaluation logs added.

The use case, business rules and their thresholds, the labels and analyst notes in the golden set, the
prompt instructions and few-shot examples, and the analysis and conclusions in the report are my own work.

