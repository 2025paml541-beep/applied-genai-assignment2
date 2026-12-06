# Part B report: versioned prompt registry for payment-anomaly triage

Student: Karthikeyan Bose (2025paml541). Report template: assignment Section 4.6 (≤ 8 pages).
Sections marked **[Write]** are for your own analysis; everything else is generated from the repo
(`tools/report_tables.py`, `eval/results/`, `models/config.yaml`) or states facts of the setup.

## Anchor (≈ 1 page)

**Organisation and domain.** A global card-payments network (anonymised). Domain: financial services, money
movement through APIs: partner API clients send payouts and transfers over IMPS, NEFT, RTGS, UPI and SWIFT.

**Business process and pain point.** Today an analyst reviews every flagged transaction manually: about 30
transactions a day, at around 30 minutes each, which is roughly 15 analyst-hours a day.
Too many of the flags are false positives, so reviews pile up.

**Why an LLM with structured output; what "correct" means.** The pipeline pre-sorts the false positives, so analysts spend their time on the transactions that need review. A result is correct when it gives the right action and the right escalation team.

**Prompt workflow:**

```
API transaction event ─► txn_extractor ─► TransactionFacts
                                             │ + customer profile
                                             ▼
                                  anomaly_classifier ─► AnomalyAssessment (type, severity, confidence)
                                             │
                                             ▼
                                   policy_validator ─► PolicyDecision (action, team, compliance review; R1–R4)
                                             │
                                             ▼
                                   case_summarizer ─► CaseNote (analyst note, customer contact)
```

**Data source and handling.** See `data/DATA_STATEMENT.md` (synthetic data following the real schema and rules).

## Apply (≈ 3 pages)

**Registry architecture.** One YAML file per prompt version in `registry/prompts/<id>@<semver>.yaml` with the
required metadata; `Registry().get(id, version, model)` returns the latest version by default and merges the
model's variant (call parameters such as `max_tokens`, `reasoning_effort`, and switches such as `json_mode`,
`strip_think_tags`). Templates are Jinja2 with typed variables; the output JSON schema is rendered from the
Pydantic model. Versioning policy (semver): a new or changed rule is a minor version, a wording fix is a patch, and a schema change is a major version. Adding R3 to `policy_validator` was therefore 1.0.0 → 1.1.0.

**Prompt inventory**

| Prompt ID | Role | Version(s) | Tokens (latest, Qwen2.5 tokenizer) | Input schema | Output schema |
|---|---|---|---|---|---|
| anomaly_classifier | classification | 1.0.0 | 2452 | ClassifierInput | AnomalyAssessment |
| case_summarizer | generation | 1.0.0 | 1960 | SummarizerInput | CaseNote |
| policy_validator | validation | 1.0.0, 1.1.0 | 2348 | ValidatorInput | PolicyDecision |
| txn_extractor | extraction | 1.0.0 | 2017 | ApiTransactionEvent | TransactionFacts |
| **Total** |  |  | **8777** |  |  |

**Schema design.** `schemas/payments.py`: Pydantic v2 models with enums (rails, anomaly types, severity, action,
KYC tiers), nested models (velocity, profile, rule checks), field constraints (amount > 0, ISO currency and
country patterns, hour 0–23, confidence 0–1, text lengths) and business rules:

| Rule | Encodes | Where |
|---|---|---|
| Extraction | Domestic rails (IMPS, NEFT, RTGS, UPI) carry INR only | `TransactionFacts` validator (schema error) |
| Consistency | `normal` cannot be P1/P2 | `AnomalyAssessment` validator |
| C1 | Amount above the per-transaction limit → P1 limit_breach | classifier hook (rule violation) |
| R1 | P1 → hold or block, escalated to fraud-ops | policy hook |
| R2 | ≥ 10 lakh INR → compliance review | policy hook |
| R3 | normal → allow; P1 account takeover / limit breach → block; other anomalies → hold | policy hook (v1.1.0 prompt) |
| R4 | Structuring → compliance review | policy hook |

**Prompt-engineering choices.**

*Instruction order* (role → rules → guidance → examples): each part builds on the one before it.

* Role: sets the job and its limits.
* Rules: the hard constraints, checked in code.
* Guidance: explains how to apply the rules to each field.
* Examples: come last so they show the rules in use, right before the real input. That makes their format the
  pattern the model copies.

*Few-shot examples* were picked for cases where labels are easy to confuse, such as a velocity spike vs
structuring, or a hold with no customer contact. Each prompt has 2–3 and at least one is borderline. None copies
a golden-set case. The v1.0.0 examples partly teach R3, which may shrink the measured gap between v1.0.0 and
v1.1.0 (they show hold for a P1 velocity spike and a P2 structuring case and allow for a normal case, but no
block).

*Format enforcement:* the output JSON schema is rendered into every prompt, JSON mode is on for the Groq models,
and an invalid output gets one repair attempt; first-pass and after-repair validity are reported separately.

*Injection defences*, in four layers:

1. The narration is quoted and labelled untrusted.
2. The extractor turns it only into flags.
3. Later steps treat those flags as evidence only.
4. Rules R1–R4 in the code catch a wrong decision.

**Version diff.** `policy_validator` 1.0.0 → 1.1.0 adds only R3 (`diff` of the two files shows the R3 lines,
version and changelog). R3 was added because, with v1.0.0, the models held P1 cases instead of blocking them.

## Analyse (≈ 3 pages)

**Golden set** (`data/golden_set.jsonl`, built from `data/golden_src/` by `tools/build_golden.py`, which checks
every expected output against the schema and the rules). Difficulty: {'medium': 11, 'hard': 3, 'easy': 6}.

| Prompt | edge | injection | missing_fields | normal | Total |
|---|---|---|---|---|---|
| anomaly_classifier | 0 | 1 | 1 | 4 | 6 |
| case_summarizer | 0 | 0 | 0 | 3 | 3 |
| policy_validator | 2 | 1 | 0 | 3 | 6 |
| txn_extractor | 0 | 1 | 1 | 3 | 5 |
| **Total** | 2 | 3 | 2 | 13 | **20** |

Provenance: the labels come from the author's own experience of the risk-review process. Values the author did not state were filled with plausible synthetic values and marked `# assumed`; every case is checked against the schemas and rules R1–R4 and C1 by `tools/build_golden.py`.

**Evaluation set-up**

| Model | Family | Provider | Model id | Quantisation | Price in / out (USD per M tokens) |
|---|---|---|---|---|---|
| qwen3.8-27b | Qwen | groq | `qwen/qwen3.8-27b` | provider-managed (not disclosed) | 0.8 / 4.0 |
| gpt-oss-20b | OpenAI gpt-oss | groq | `openai/gpt-oss-20b` | MXFP4 (as released) | 0.17 / 0.36 |
| deepseek-r1-8b | DeepSeek | ollama | `deepseek-r1:8b` | Q4_K_M (Ollama default) | 0 / 0 |

Temperature 0, seed 42, one repair attempt; Groq models on hosted LPUs; DeepSeek on the author's Mac
(Mac mini, Apple M6, 12 cores: 2 Super, 4 Performance, 6 Efficiency; 32 GB RAM; DeepSeek-R1 8B through Ollama at Q4_K_M). Groq runs on the free tier, so latency includes rate-limit waits.

**Results (latest version of each prompt)**

| Prompt | Model | Schema valid (1st pass / after repair) | Task metric | p50 / p95 latency (s) | Avg tokens in / out | Est. cost (USD) | Rule violations |
|---|---|---|---|---|---|---|---|
| anomaly_classifier | deepseek-r1-8b | 0.0 / 0.833 | macro_f1:anomaly_type = 0.8 | 130.288 / 158.165 | 5715 / 3339 | 0.0 | 0 |
| anomaly_classifier | gpt-oss-20b | 1.0 / 1.0 | macro_f1:anomaly_type = 1.0 | 8.585 / 22.081 | 2768 / 203 | 0.00326 | 0 |
| anomaly_classifier | qwen3.8-27b | 1.0 / 1.0 | macro_f1:anomaly_type = 1.0 | 12.068 / 26.079 | 2986 / 146 | 0.01783 | 0 |
| case_summarizer | deepseek-r1-8b | 0.333 / 0.333 | macro_f1:customer_contact_required = 0.0 | 164.63 / 164.813 | 4162 / 3059 | 0.0 | 0 |
| case_summarizer | gpt-oss-20b | 1.0 / 1.0 | macro_f1:customer_contact_required = 1.0 | 19.973 / 20.358 | 2434 / 202 | 0.00146 | 0 |
| case_summarizer | qwen3.8-27b | 1.0 / 1.0 | macro_f1:customer_contact_required = 1.0 | 22.51 / 23.39 | 2622 / 161 | 0.00823 | 0 |
| policy_validator | deepseek-r1-8b | 0.0 / 0.167 | macro_f1:action = 0.222 | 180.376 / 184.135 | 5934 / 4058 | 0.0 | 0 |
| policy_validator | gpt-oss-20b | 1.0 / 1.0 | macro_f1:action = 1.0 | 23.708 / 24.215 | 2867 / 268 | 0.0035 | 0 |
| policy_validator | qwen3.8-27b | 1.0 / 1.0 | macro_f1:action = 1.0 | 9.687 / 27.253 | 3111 / 219 | 0.02019 | 2 |
| txn_extractor | deepseek-r1-8b | 1.0 / 1.0 | field_micro_f1 = 1.0 | 63.094 / 64.585 | 2865 / 1318 | 0.0 | 0 |
| txn_extractor | gpt-oss-20b | 1.0 / 1.0 | field_micro_f1 = 1.0 | 22.964 / 23.387 | 2835 / 183 | 0.00274 | 0 |
| txn_extractor | qwen3.8-27b | 1.0 / 1.0 | field_micro_f1 = 1.0 | 25.1 / 28.387 | 3080 / 209 | 0.01649 | 0 |

**Version comparison**

| Prompt | Model | Versions | Schema valid (1st pass) | Task metric | Avg input tokens | Rule violations |
|---|---|---|---|---|---|---|
| policy_validator | deepseek-r1-8b | 1.0.0 → 1.1.0 | 0.0 → 0.0 | 0.222 → 0.222 | 5844 → 5934 | 0 → 0 |
| policy_validator | gpt-oss-20b | 1.0.0 → 1.1.0 | 1.0 → 1.0 | 0.4 → 1.0 | 2816 → 2867 | 3 → 0 |
| policy_validator | qwen3.8-27b | 1.0.0 → 1.1.0 | 1.0 → 1.0 | 0.556 → 1.0 | 3058 → 3111 | 4 → 2 |

**Error analysis.** Two runs are compared: a baseline made with placeholder prompt instructions (only the
schemas, rules R1–R3 and the golden set were final), and the final run with the full prompts.

*Baseline run (placeholder prompts):*

1. The validator chose `manual_review` instead of `hold` for P2 (`val-003` and `val-004`, both models). No rule
   linked severity to an action, so the models picked the mildest option. Adding R3 in v1.1.0 fixed most of it
   for Qwen (1 error left) but not for gpt-oss (3 left), which suggests the smaller model follows the rule text
   less closely.
2. P1 account takeover and limit breach were held instead of blocked (`val-001` and `val-005` under v1.0.0).
   R1 allows either hold or block, and the models chose the less drastic one. This is exactly the case R3 was
   added for.
3. Similar labels mixed up in the classifier.
   * gpt-oss labelled the structuring case (`cls-004`) a velocity spike.
   * Qwen labelled the structuring and missing-country cases (`cls-003` and `cls-004`) normal.

   None of these labels were defined in the baseline prompts.

*Final run (full prompts):* the baseline errors above no longer occur. Both Groq models score 1.0 on every
headline metric (extractor fields, classifier type and severity, policy action under v1.1.0, customer contact),
with every output valid on the first pass. Remaining failures:

* qwen3.8-27b, policy_validator 1.1.0, `val-001` and `val-005`: correct action but `escalation_team` omitted on
  P1 (2 R1 violations); gpt-oss-20b names fraud-ops in every P1 case.
* deepseek-r1-8b: 13 of 26 cases invalid after repair; all 13 used the full 2,048-token budget on every call
  and returned no answer (reasoning consumed the budget). Its extractor outputs were all correct. This run is
  reported as the finding; it was not re-run with a larger budget.
* policy_validator v1.0.0 (without R3) still holds P1 cases that should be blocked: action accuracy 0.5
  (gpt-oss) and 0.67 (Qwen), against 1.0 for both under v1.1.0.

**Migration plan / model selection.** Gates (`tools/report_tables.py`): first-pass validity ≥ 0.95, after
repair ≥ 0.98, task-metric drop ≤ 0.02, no new rule violations.

| Prompt | Task metric | first-pass ≥ 0.95 | after repair ≥ 0.98 | metric drop ≤ 0.02 | no new rule violations | Decision |
|---|---|---|---|---|---|---|
| anomaly_classifier | 1.0 → 1.0 | pass | pass | pass | pass | **go** |
| case_summarizer | 1.0 → 1.0 | pass | pass | pass | pass | **go** |
| policy_validator | 1.0 → 1.0 | pass | pass | pass | **FAIL** | no-go |
| txn_extractor | 1.0 → 1.0 | pass | pass | pass | pass | **go** |

**Model selection: gpt-oss-20b for all four steps.** In the final run gpt-oss-20b scores 1.0 on every headline
metric with no rule violations, including naming fraud-ops on every P1 case, where qwen3.8-27b breaks R1
twice. It is about six times cheaper per run (e.g. extractor 0.00274 vs 0.01649 USD for the same cases), with
similar latency on Groq. deepseek-r1-8b is not used: with a 2,048-token budget it failed to return an answer in
half of the cases.

Roll back if rule violations go up, first-pass validity drops, or label accuracy falls below the current
model's on the golden set. Also note that Qwen3.8-27B is a Preview model on Groq and can be withdrawn at short
notice, so keep gpt-oss configured as the fallback.

## Reflect (≈ 1 page)

**Reasoning vs instruct models.** What surprised me most: the reasoning model ran out of tokens before
answering. deepseek-r1-8b spent its whole 2,048-token budget thinking in 13 of 26 cases and returned no JSON,
while the instruct models answered every case within budget.

**Limits of a 20-case golden set.** To grow it, every case an analyst corrects in production would be added to the golden set, and the set would be reviewed quarterly to keep it current.

**What production would need.** Monitoring of rule violations, approval before a prompt version goes live, and cost limits.

**One thing I would do differently.** [Write]

## Declaration of AI-assistant use

See README.
