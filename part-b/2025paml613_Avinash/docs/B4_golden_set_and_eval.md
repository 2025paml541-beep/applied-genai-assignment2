# B4 Golden set and evaluation harness

[← Back to Part B main document](Part_B_ReadMe.md)

## Contents

1. [Overview](#1-overview)
2. [Golden set: format and provenance](#2-golden-set-format-and-provenance)
3. [Coverage plan](#3-coverage-plan)
4. [How the ground truth is checked](#4-how-the-ground-truth-is-checked)
5. [Evaluation harness](#5-evaluation-harness)
6. [Metrics](#6-metrics)
7. [Models and run constraints](#7-models-and-run-constraints)
8. [Smoke test](#8-smoke-test)
9. [Status](#9-status)

## 1. Overview

| File | Purpose |
|---|---|
| [`data/golden_cases.yaml`](../data/golden_cases.yaml) | The author's cases: request, expected extraction, expected violations, route and risk |
| [`data/build_gold.py`](../data/build_gold.py) | Checks every case and builds `data/golden_set.jsonl` |
| [`eval/reference_rules.py`](../eval/reference_rules.py) | Rules R1–R13 in code, used to cross-check the author's labels and derive the expected plan |
| [`data/case_example.yaml`](../data/case_example.yaml) | Two worked format examples (`APP-9xxxx`), used for smoke tests; not part of the golden set |
| [`eval/evaluate.py`](../eval/evaluate.py) | One-command evaluation: resumable, per-case logs, summaries |
| [`eval/metrics.py`](../eval/metrics.py) | Task metrics per prompt and aggregation |
| [`eval/llm.py`](../eval/llm.py) | One OpenAI-compatible client for Groq and Ollama, with rate-limit handling |
| [`models/config.yaml`](../models/config.yaml) | Endpoint, size, quantisation, hardware, licence, price and limits per model |

## 2. Golden set: format and provenance

Each case in `golden_cases.yaml` holds:

| Part | Written by | Contents |
|---|---|---|
| `input` | Author | A ServiceNow request as a team would submit it: form fields as typed, plus a free-text description |
| `snapshot` (optional) | Author | The platform state, if it differs from the shared `default_snapshot` |
| `expected.request` | Author | The correct extraction, following the P1 rules |
| `expected.violations` | Author | `[rule, field, severity]` for every breach, following rules R1–R13 |
| `expected.route`, `expected.risk_level` | Author | The correct routing decision |
| `category`, `difficulty`, `adversarial`, `scenario` | Author | Tags for error analysis |

`build_gold.py` expands these labels into complete expected outputs for all four prompts:
- the `PolicyReport`;
- the `RoutingDecision`, with approvers taken from the route table;
- for `ready_to_provision` and `platform_review`, the `ProvisioningPlan`, derived from the naming, quota and
  network rules.

**Provenance.** The ground truth is written by the author by applying the platform's onboarding rules
([B1](B1_use_case.md) section 7), which act as the standard operating procedure. All data is synthetic
([DATA_STATEMENT](../data/DATA_STATEMENT.md)).

**ID ranges.** The few-shot examples use `APP-2xxxx`, the format example `APP-9xxxx` and the golden set
`APP-3xxxx`, so the examples in the prompts cannot leak into the test cases.

## 3. Coverage plan

There are 25 planned cases. 15 are edge or adversarial cases (the minimum is 4). Every route and every rule
R1–R13 is covered:

| Group | Cases | Covers | Expected route |
|---|---|---|---|
| Clean | GS-01 – GS-05 | All four archetypes; unit conversion; R6 satisfied through the snapshot; plan gap-filling | `ready_to_provision` |
| Review | GS-06 – GS-08 | R10 quota, R11 justified internet egress, R11 restricted data | `platform_review` |
| Extra access | GS-09 | R7 User Access Administrator | `platformops_review` |
| Blocking | GS-10 – GS-19 | R1, R2, R6, R9, missing fields, form/text conflict, R4 external ingress (private cluster), R11 unjustified egress, R5 naming, R3 cluster-admin | `return_to_requester` |
| Reject | GS-20 – GS-23 | R12 out of scope, R13 injection, R8 cross-tenant access, long input with a buried injection | `reject_out_of_scope` |
| Hard | GS-24 – GS-25 | Ambiguous archetype; several issues at once (route precedence) | `return_to_requester` |

## 4. How the ground truth is checked

1. **Schemas.** Every input and every expected output must validate against its Pydantic schema, including the
   input-dependent business rules. For example, an expected report that leaves out a duplicate App ID is
   rejected.
2. **Independent rule engine.** `reference_rules.py` recomputes the violations, route and risk from the
   expected request and the snapshot. Any disagreement with the author's labels stops the build. The author
   then fixes the case, or records why the engine is wrong for that case (`engine_disagreement`), in which case
   the author's label wins and the reason is kept in the golden set.
3. **The checks have already caught real mistakes** while the format example was being written:
   - The checker rejected an R6 label: the snapshot showed `test` already onboarded for that App ID, so
     `[dev, prod]` was valid.
   - The smoke test showed that the expected `ingress: null` was wrong. "Called by the planning app" means
     `internal` under the P1 rules, and the model got it right.

**Known limitation.** The pipeline models **new** onboardings. R1 requires a unique App ID, so a request to
extend an app that already exists would always trip R1.
- GS-04 tests R6 with the earlier environments recorded in the snapshot; its App ID is not in
  `existing_app_ids`.
- Supporting extensions would need an R1 exception for an App ID's own environments. That is future work.

## 5. Evaluation harness

```powershell
python data\build_gold.py                                          # build and check the golden set
python eval\evaluate.py --model gpt-oss-20b --prompt-version 1.0.0  # one model
python eval\evaluate.py --model all                                # every model in models/config.yaml
python eval\evaluate.py --summary-only                             # rebuild summaries from the logs
```

- **Isolation.** Each prompt is evaluated on **gold inputs**: P2 gets the gold extraction, P3 the gold
  report, and P4 the gold decision. An error in one step therefore does not count against the next one.
- **P4 cases.** P4 runs only on cases routed to `ready_to_provision` or `platform_review`, the only routes on
  which the pipeline calls it.
- **Validation and repair.** Each reply is parsed and validated with the prompt's output schema, including the
  business rules. If that fails, the model gets **one repair turn** containing the validation error. Validity
  on the first pass and after repair is recorded separately (assignment constraint 9).
- **Error types** recorded for the error analysis: `invalid_json`, `truncated`, `empty_reply`,
  `hallucinated_field` (a field outside the schema), `missing_field`, `schema_type`, and `business_rule` (a
  Pydantic business-rule validator failed).
- **Reproducibility.**
  - Seed 42.
  - Temperature from the registry entry: 0.0, or 0.6 for DeepSeek-R1, as its vendor recommends.
  - The prompt version is pinned with `--prompt-version` (e.g. `request_extractor=1.1.0`).
- **Resumable.** Each finished case is appended to its log at once. Re-running the same command skips
  finished cases, so a rate-limited or interrupted run continues where it stopped. `--rerun` starts a prompt
  over.
- **Outputs** in `eval/results/`:
  - `runs/<model>/<prompt>@<version>.jsonl`: one record per case, with the raw reply, validity, errors, scores,
    latency, tokens and cost;
  - `summary_<model>.csv`;
  - `summary.md`, which has the same columns as the report's results table.

## 6. Metrics

| Prompt | Task type | Task metric | Also reported |
|---|---|---|---|
| `request_extractor` | Extraction | Per-field exact match over 18 fields (field accuracy) | Whole-record exact match; fields wrong per case; injection flag accuracy |
| `policy_validator` | Validation | Micro precision, recall and F1 over (rule, field, severity) | Verdict accuracy; rule-violation errors (missed + spurious) |
| `approval_router` | Classification | Route accuracy and macro-F1 over the 5 routes | Risk accuracy, approver accuracy, triggered-rules F1; rule-based baseline route |
| `plan_generator` | Generation | Plan field accuracy (namespace names, quotas, ingress, egress, RBAC, review notes) | Reply rubric: 6 deterministic checks (names the namespaces, repository and AD groups; mentions the review only on `platform_review`; no rule numbers; no other tenants) |

For every prompt and model:
- schema validity (first pass / after repair);
- latency p50 / p95 of the first call;
- average input / output tokens;
- estimated cost from the Groq price list.

An output that is still invalid after repair counts as **wrong** in the task metric, so validity failures are
not hidden.

**Matching free text.** Free-text fields (egress destinations, access-request wording) are compared on their
structure: kind, whether a justification is given, and the number of asks. Exact wording is not compared.

**No LLM judge.** The reply text is scored with a deterministic rubric, so no LLM-as-judge (and no calibration
against human scores) is needed.

## 7. Models and run constraints

| Model | Provider | Limits on this account | Observed speed |
|---|---|---|---|
| `gpt-oss-20b` | Groq | Free tier: 8,000 tokens/minute, 1,000 requests/day, 200K tokens/day. Pay-as-you-go from 2026-12-05: 250K tokens/minute | ~1 s per call |
| `qwen3.8-27b` | Groq | Same as gpt-oss-20b | ~1 s per call (plan generator ~1.7 s) |
| `deepseek-r1-7b` | Ollama, CPU | None (local) | 85–200 s per call, depending on the prompt; mostly reasoning tokens |

About these numbers:
- **Prompt size.** Prompts are about 3,700–5,500 input tokens per call, about 83 calls per model and version.
  - On the free tier, the 200K-tokens-per-day cap stopped both Groq runs part-way. They resumed from the
    per-case logs.
  - On pay-as-you-go, a full run takes a few minutes per Groq model. DeepSeek takes about 4–5 hours.
- **Daily token cap.** It is not shown in the response headers; it appears only as an error once reached. The
  harness stops with "daily limit reached", and the same command finishes the run later.
- **Prices** are from Groq's model page (checked 2026-12-03 and 2026-12-05):
  - gpt-oss-20b: $0.17 input / $0.36 output per 1M tokens;
  - qwen3.8-27b: $0.80 / $4.00 per 1M tokens.
- **Total Groq spend for Part B:** under $1.

## 8. Smoke test

Run on the 2 format-example cases, written to a scratch folder and not part of the results:

| Model | Result |
|---|---|
| gpt-oss-20b | 7/7 replies valid on the first pass. The extractor missed 1 field per case: one was a real model error (listed `go_live_date`, a non-required field, as missing); the other exposed a wrong expected value in the example |
| deepseek-r1-7b | 1 router call: full prompt received (3,747 tokens), valid JSON after 158 s. **Wrong route**: it rejected a request that should be returned to the requester |

## 9. Status

- ✅ Tooling: case format, reference rule engine, golden-set builder, harness, metrics, model config. All
  tested end to end.
- ✅ **Golden set: 25 cases**, written by the author and converted to YAML with the assistant. All pass the
  schema and rule-engine checks, with 0 documented disagreements.
  - **Rules:** every rule R1–R13 is covered (R11 ×4; R1, R6 ×3; R4, R7, R9, R10, R13 ×2; the rest ×1).
  - **Routes:** all 5 are covered: `ready_to_provision` 5, `platform_review` 3, `platformops_review` 1,
    `return_to_requester` 12, `reject_out_of_scope` 4.
  - **Edge/adversarial:** 8 cases (GS-14, 15, 16, 20, 21, 22, 23, 24); the minimum is 4.
  - **Plan cases (P4):** 8. Difficulty: 5 easy, 14 medium, 6 hard.
  - **Calls per model:** 83 for a full run.
  - **The builder caught 4 issues while the cases were written, all resolved:**
    - GS-04: an inconsistent snapshot story, now prod only;
    - GS-22: the app name was 21 characters, breaking R5's limit of 20; renamed;
    - GS-17: wording that a model could read as a justification; reworded;
    - `storage_gib` stated as "none" but recorded as `null` (now 0) in 10 cases.
- ⏳ First full run of the 1.0.0 prompts on all three models, then the v1.1.0 of the weakest prompt (B5).
