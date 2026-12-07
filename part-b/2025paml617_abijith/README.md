# Part B · Abijith (2025PAML617)

## Batch rerun approval packet

This demo simulates the review a data operations team performs after a scheduled batch job fails. The operator has to read run events, check whether a retry could repeat writes, gather approval, and send the case to the right queue. The workflow produces structured records for that review.

| Prompt | Role | Output passed to the next stage |
| --- | --- | --- |
| `rerun_evidence` | Extract a failure code, write checkpoint, and supporting event IDs from synthetic logs | Evidence record |
| `rerun_readiness` | Evaluate evidence, dataset tier, idempotency, and reconciliation | Ready, hold, or escalate with a reason code |
| `rerun_approval` | Check the change window, approval scope, and separation of duties | Packet decision and approval reference |
| `rerun_handoff` | Convert the validated packet decision into an operator ticket | Queue and next step for human review |

The evaluator supplies each prompt with fixed inputs, including upstream records where applicable. This isolates errors by stage and lets both readiness versions use the same cases. The demo models review decisions and issues no job commands.

## Folder layout

```text
2025paml617_abijith/
├── data/                   # editable JSON cases, golden JSONL, data statement
├── docs/                   # evaluation guide and individual report outline
├── eval/
│   ├── analyse.py          # benchmark, category, error, and stability tables
│   ├── evaluate.py         # common evaluator for the configured Ollama models
│   ├── metrics.py          # metrics used in model summaries
│   └── results/            # per-case logs and summary tables
├── models/                 # model tags, endpoints, and inference settings
├── registry/               # prompt registry and versioned YAML artifacts
├── schemas/                # Pydantic v2 contracts and business-rule checks
├── tests/                  # offline evaluator checks
├── tools/                  # golden-set builder and token counter
└── requirements.txt
```

## Setup and run

From this folder, install dependencies with `python -m pip install -r requirements.txt`. Start Ollama and install the tags you want to test from `models/config.yaml`.

Rebuild the golden set and run the main benchmark on the four default model configurations:

```text
python -m tools.build_golden_set --evaluate --out eval/results/extended/runs/main
```

Pass `--model` to select a subset of installed tags. Use `python -m tools.build_golden_set` to rebuild the JSONL offline, then `python -m eval.evaluate --check` to check schemas, examples, and case rendering without Ollama. Both entry points support an endpoint override for inference. The direct evaluator also filters on prompt ID and version. Run `python -m unittest discover -s tests` for offline evaluator tests.

Per-case JSONL logs record raw and validated model responses, any repair, schema and business-rule failures, latency, and inference token counts. The per-model JSON and CSV summaries include exact match and per-field accuracy. They also report decision accuracy and macro-F1, evidence-reference micro-F1, and exact agreement on the handoff status, queue, and next step where applicable. Invalid responses count as misses in exact match, decision accuracy, and field accuracy.

The extended benchmark contains 120 main responses across four model configurations and 48 additional Qwen readiness responses. The two repeats give each Qwen tag three independent calls per readiness case and version, counting the main run. All runs completed without endpoint failures. [Model and prompt summary](eval/results/extended/summary.csv), [category results](eval/results/extended/by_category.csv), [case-level errors](eval/results/extended/error_analysis.csv), [readiness stability](eval/results/extended/stability.csv), [evaluation protocol](docs/evaluation.md)

## Demo data and submission

The individual JSON fixtures in `data/cases/` are the editable sources of `data/golden_set.jsonl`. See [the data statement](data/DATA_STATEMENT.md) for their provenance. The cases and their expected outputs exercise the evaluator and have no connection to an employer's run history.

AI assistance produced code and synthetic demo fixtures for this workflow. For the assessed submission, replace the demo prompts, policy, and labels with work you author and verify against your own professional context. Follow the [report outline](docs/report.md) to turn the resulting evidence into the individual PDF. To verify prompt length, run `python -m tools.token_count path/to/tokenizer.json` with a recorded target-model tokenizer revision.
