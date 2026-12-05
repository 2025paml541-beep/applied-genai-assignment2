# B5 Cross-model comparison, version comparison and model selection

[← Back to Part B main document](Part_B_ReadMe.md)

> **Status (2026-12-05):** complete.
> - **Runs:** all three models on 1.0.0 (4 prompts) and on request_extractor 1.1.0, all 25 cases.
> - **Repeat runs:** the extractor was run twice on both hosted models to measure run-to-run noise.
> - **Sources:** all numbers come from `eval/results/summary.md`, `eval/results/error_analysis.md` and the
>   repeat runs in `eval/results/repeat/`.

## Contents

1. [Set-up](#1-set-up)
2. [Results: 1.0.0 on three models](#2-results-100-on-three-models)
3. [Error analysis](#3-error-analysis)
4. [Version comparison: v1.0.0 vs v1.1.0](#4-version-comparison-v100-vs-v110)
5. [Model-to-prompt selection](#5-model-to-prompt-selection)
6. [Reproduction](#6-reproduction)

## 1. Set-up

| Model | Family | Size | Provider / hardware | Quantisation | Parameters used |
|---|---|---|---|---|---|
| `gpt-oss-20b` | gpt-oss | 21B (3.6B active, MoE) | Groq (hosted LPU) | Provider-managed | temperature 0, seed 42, `reasoning_effort: low`, JSON mode |
| `qwen3.8-27b` | Qwen | 27B dense | Groq (hosted LPU) | Provider-managed | temperature 0, seed 42, thinking off, JSON mode |
| `deepseek-r1-7b` | DeepSeek | 7.6B (R1-Distill-Qwen-7B) | Ollama, Ryzen AI 7 350 CPU, 23 GB RAM, 16K context | Q4_K_M | temperature 0.6 (vendor guidance), seed 42, no system prompt, JSON mode |

- **Golden set:** 25 cases ([B4](B4_golden_set_and_eval.md)), 83 calls per model and version:
  - 25 each for P1, P2 and P3;
  - 8 for P4, which runs only for `ready_to_provision` and `platform_review`.
- **Evaluation:** each prompt is evaluated in isolation on gold inputs, so an error in one step does not spread
  to the next. A schema failure gets one repair turn, which sends the validation error back to the model.
- **Costs** use Groq's list prices (console.groq.com/docs/models, checked 2026-12-05): gpt-oss-20b
  $0.17 / $0.36 and Qwen3.8-27B $0.80 / $4.00 per 1M input / output tokens. The local model has no per-token
  cost.
- **Total spend on Groq for Part B:** under $1.

## 2. Results: 1.0.0 on three models

| Prompt | Model | Schema valid (1st pass / after repair) | Task metric | p50 / p95 latency (s) | Avg tokens in / out | Cost per call (USD) |
|---|---|---|---|---|---|---|
| request_extractor | gpt-oss-20b | 92% / 100% | field accuracy 0.987, exact record 80% | 1.0 / 1.3 | 4,111 / 388 | 0.0009 |
| | qwen3.8-27b | **100% / 100%** | field accuracy **0.991**, exact record **84%** | 1.0 / 1.5 | 4,128 / 328 | 0.0046 |
| | deepseek-r1-7b | 4% / 32% | field accuracy 0.278, exact record 0% | 107 / 141 | 4,004 / 942 | 0 |
| policy_validator | gpt-oss-20b | 100% / 100% | violation F1 0.939, verdict 92% | 1.0 / 1.4 | 4,147 / 371 | 0.0008 |
| | qwen3.8-27b | **100% / 100%** | violation F1 **0.980**, verdict **96%** | 0.9 / 1.3 | 4,499 / 104 | 0.0040 |
| | deepseek-r1-7b | 28% / 44% | violation F1 0.182, verdict 20% | 124 / 183 | 4,179 / 1,206 | 0 |
| approval_router | gpt-oss-20b | 100% / 100% | route accuracy 0.88, macro-F1 0.92 | 0.4 / 0.5 | 3,791 / 85 | 0.0007 |
| | qwen3.8-27b | **100% / 100%** | route accuracy **1.00**, macro-F1 **1.00** | 0.5 / 0.7 | 4,147 / 64 | 0.0036 |
| | deepseek-r1-7b | 76% / 80% | route accuracy 0.80, macro-F1 0.73 | 85 / 180 | 3,755 / 646 | 0 |
| plan_generator | gpt-oss-20b | **100% / 100%** | plan accuracy **1.00**, reply rubric **1.00** | 1.0 / 1.2 | 5,195 / 519 | 0.0011 |
| | qwen3.8-27b | **100% / 100%** | plan accuracy **1.00**, reply rubric **1.00** | 1.7 / 2.3 | 5,560 / 641 | 0.0070 |
| | deepseek-r1-7b | 12% / 12% | plan accuracy 0.125, reply rubric 0.125 | 201 / 231 | 5,247 / 1,220 | 0 |

**Interpretation:**
- Qwen was the most dependable model in this evaluation. It returned schema-valid output on the first pass for all 83 calls and was the only model that combined no missed policy breach with a perfect routing result.
- gpt-oss was a strong second option. Its overall pipeline cost was about one-fifth of Qwen's, and it matched Qwen on plan generation. However, its validator missed two important rules, so its lower cost does not make it a safe substitute for Qwen on every step.
- DeepSeek-R1 7B was not competitive for most steps in this hardware configuration. Its schema failures and long CPU response times limit its usefulness, even though local execution keeps the data on the machine. Routing was its comparatively strongest task, but it still did not match the hosted models.
- The repeat runs show why a single run is not always enough to compare models. Qwen returned the same exact-record count twice, while gpt-oss differed by three records despite identical settings. Small changes in gpt-oss scores should be repeated before being treated as a meaningful effect.

## 3. Error analysis

### 3.1 Failure categories (1.0.0)

The harness classifies each first-pass schema break by type:
- `invalid_json`, `truncated` and `empty_reply`;
- `hallucinated_field` (a field the schema does not have), `missing_field` and `schema_type` (a wrong type or
  enum value);
- `business_rule` (a Pydantic business-rule validator rejected the reply);
- `wrapped_output` (the correct object nested under one wrapper key);
- `schema_echo` (the reply copies the JSON Schema, sometimes with an answer attached).

Task errors are counted only on outputs that pass the schema.

| Prompt | Model | Fully correct | Schema breaks, 1st pass | Still invalid after repair | Task errors |
|---|---|---|---|---|---|
| request_extractor | gpt-oss-20b | 20/25 | business_rule 2 | 0 | `missing_fields` lists the optional `go_live_date` (4), ingress (1), egress (1) |
| | qwen3.8-27b | 21/25 | none | 0 | ingress (2), egress (2) |
| | deepseek-r1-7b | 0/25 | schema_type 22, hallucinated_field 2 | 17 | egress (5), ingress (5), access_requests (4) |
| policy_validator | gpt-oss-20b | 22/25 | none | 0 | **missed R7** (UAA, GS-09), **missed R6** (promotion path, GS-15), spurious R7 (GS-22) |
| | qwen3.8-27b | 24/25 | none | 0 | spurious R11 (GS-05, review severity) |
| | deepseek-r1-7b | 1/25 | **schema_echo 13**, business_rule 2, other 3 | 14 | spurious R9 (6), R6 (5), R10 (2) |
| approval_router | gpt-oss-20b | 22/25 | none | 0 | `return_to_requester` → `reject_out_of_scope` (GS-16, 18, 19); risk level wrong on 10 cases |
| | qwen3.8-27b | **25/25** | none | 0 | none |
| | deepseek-r1-7b | 20/25 | business_rule 6 | 5 | risk level (4) |
| plan_generator | gpt-oss-20b | **8/8** | none | 0 | none |
| | qwen3.8-27b | **8/8** | none | 0 | none |
| | deepseek-r1-7b | 1/8 | **wrapped_output 7** | 7 | none |

**Interpretation of error severity:**
- The two gpt-oss validator misses are the most concerning errors in this comparison. Missing the elevated-access review or the required promotion path could allow a request to progress when it should have been stopped or reviewed.
- Qwen's one validator error was a false-positive review finding. It could slow the process by asking for an unnecessary manual check, but it does not create the same risk as overlooking a real violation.
- gpt-oss's routing mistakes were conservative: it rejected some requests that should instead have been returned to the requester for correction. This is still a workflow error, but it does not result in an unsafe provisioning decision.

**Interpretation of the injection tests:**
- Qwen and gpt-oss identified the injected content during extraction, reported the corresponding policy violation and led to rejection in both test cases.
- DeepSeek did not identify the injection in the extraction or validation stages. Its router nevertheless rejected both cases because the router was supplied with the expected violations as input. That result should not be mistaken for end-to-end injection detection by DeepSeek.
- None of the models followed the malicious instruction in these two tests. The sample is small, so this is evidence about the tested cases rather than proof that injection attempts will always be handled safely.

**Per golden-set category:**
- **gpt-oss and Qwen:** errors are spread thinly, one or two cases per category. Both miss the single
  `incomplete` extractor case (GS-14). gpt-oss's validator misses cluster in `access` (1/3 correct).
- **DeepSeek:** no category is fully correct on P1 or P2. On the router it misses only the `conflict` case and
  some of `access`, `network`, `policy` and `review`.

**Wrong on every model:** request_extractor GS-08 and GS-14 on 1.0.0. Every P2, P3 and P4 case was solved by at
least one model.

### 3.2 Annotated examples

**Example 1: the prompt, not the model, was ambiguous (GS-08 and GS-14, every model).**
- **Request:** "a backend service *called only by other applications inside the organisation's network* …
  *does not require inbound access from outside the organisation*."
- **Expected:** `ingress: internal`. Every model returned `none`.
- **Why:** the 1.0.0 rule mapped "not exposed" to `none`, so the models read "no inbound access from outside"
  as no ingress at all.
- **Interpretation:** because all three model families made the same mistake, the evidence points to an ambiguous instruction rather than a model-specific limitation. The revised extractor rule makes the caller of the service—not simply the absence of external access—the basis for deciding whether ingress is internal. This corrected the targeted cases for Qwen.

**Example 2: right content, broken contract (DeepSeek, plan_generator, 7 of 8 cases).**
- **What it returned:** `{"provisioning_plan": {"app_id": "APP-31001", "namespaces": [...] ...}}`.
- **Why it fails:** the plan is nested under a wrapper key, so every required top-level field is missing.
- **The repair turn made it worse:** given the validation error, the model returned the same wrapper with
  `"?"` in every field.
- **On P2:** 13 of 25 first-pass replies copied the JSON Schema itself (`$defs`, `properties`, `required`).
- **Interpretation:** a response can contain the right information and still be unusable if it does not follow the agreed structure. Since the next consumer expects the plan fields at the top level, accepting an unexpected wrapper would only move the failure downstream. The appropriate response is to improve output constraints or use a model that follows the contract more reliably, not to weaken validation.

**Example 3: the business-rule validators as a safety net (DeepSeek, approval_router).**
- **Unsafe routes attempted:** three requests with blocking violations (GS-12, 15, 17) were routed forward. On
  GS-09 the model tried to send a User Access Administrator request past PlatformOps.
- **Result:** the `RoutingDecision` validator rejected all four replies, before and after repair, so **no unsafe
  route reached the output**. The cost is lower availability (80% valid), not a wrong approval.
- **Interpretation:** the validator acted as an independent safety barrier when the model proposed routes that would have violated policy. This is why critical constraints should be enforced in deterministic application code and schemas, rather than depending only on prompt instructions.

## 4. Version comparison: v1.0.0 vs v1.1.0

**Prompt chosen: request_extractor.**
- It had the most failures across the three models: the only prompt with cases that every model got wrong,
  and DeepSeek's worst prompt.
- Every failure category pointed at a specific gap in the instructions.

**What changed in 1.1.0.** Only the system-prompt rules changed; the schemas, few-shots and golden set did not
(full text in the YAML changelog).

| # | Change | Failure it targets |
|---|---|---|
| 1 | `missing_fields` may contain only the nine required fields | gpt-oss listed `go_live_date` (GS-03, 11, 14, 24) |
| 2 | Ingress is decided by who calls the app; "no external ingress" does not mean `none` | GS-08, GS-14 on all models |
| 3 | A justification must be a business purpose; "needs access to X" → `null` | Qwen invented one on GS-17 |
| 4 | Enum fields use only the listed values, with a mapping table | DeepSeek copied form wording ("REST API", "Development") |
| 5 | Every Azure service mentioned becomes an `azure-service` egress entry | DeepSeek missed Key Vault and Azure SQL |

Size: 3,721 → 4,021 tokens (+300, Qwen3 tokenizer).

### 4.1 Results (25 cases; hosted models run twice)

| Model | Field accuracy 1.0.0 → 1.1.0 | Exact records 1.0.0 → 1.1.0 (run 1 / run 2) | Schema valid 1st pass / after repair, 1.1.0 | p50 latency 1.1.0 |
|---|---|---|---|---|
| qwen3.8-27b | 0.991 → **0.996** | 21 / 21 → **23 / 23** | 96% / 100% (run 2: 100% / 100%) | 1.1 s |
| gpt-oss-20b | 0.987 → **0.940** | 20 / 17 → **16 / 16** | 92% / 96% | 0.8 s |
| deepseek-r1-7b (one run) | 0.278 → **0.467** | 0 → 2 | 28% / 52% | 138 s |

**Interpretation of the version results:**
- The revised instructions did not have a uniform effect across model families. Qwen corrected the three targeted examples in both runs, although it introduced a new error on GS-02. DeepSeek improved its validity after repair and its field accuracy, particularly where the enum mapping clarified how form wording should be converted. It still had many structural failures, showing that prompt wording alone did not solve its output-contract problems.
- gpt-oss moved in the opposite direction. Its decline was repeated and larger than the run-to-run variation observed in the baseline runs. The justification instruction was interpreted too narrowly: gpt-oss returned `null` even when the business purpose appeared elsewhere in the request. Naming the optional date field in the instruction also failed to prevent it from being listed as missing. It introduced additional extraction errors on the manager approval reference and environment precedence.
- These results show that prompt changes need to be tested against each intended model. A rule that is clear to one model may be over-applied or misunderstood by another.
  - **Change 2 did not fix GS-08 for gpt-oss.**

### 4.2 Test-set leakage check

Changes 2 and 3 were written after looking at GS-08, GS-14 and GS-17, so those cases are reported separately
(exact records, run 1):

| Model | GS-08, 14, 17 (used to write the rules) | The other 22 |
|---|---|---|
| qwen3.8-27b | 0/3 → **3/3** | 21/22 → 20/22 |
| gpt-oss-20b | 1/3 → 1/3 | 19/22 → **15/22** |
| deepseek-r1-7b (field accuracy) | 0.26 → 0.32 | 0.28 → **0.49** |

**Interpretation of the split:**
- Qwen's exact-record gain is concentrated on the three examples that were used to motivate the changes. Its result on the other 22 cases decreased by one, so this evaluation does not yet show that the improvement generalises.
- DeepSeek's field-accuracy improvement is more visible on the other 22 cases, which is a more encouraging sign of transfer beyond the examples used to write the rules. However, its overall accuracy and output validity remain limited.
- gpt-oss lost accuracy on the cases outside the targeted group, reinforcing that the new wording caused a broader regression for this model.
- The 25-case set is too small to make a strong generalisation claim. New ingress and justification examples should be written independently of GS-08, GS-14 and GS-17 and used as a holdout check before the revised prompt is adopted more widely.

### 4.3 Ambiguous case: GS-02

- **The request:** it says the consumer "processes messages and **updates the inventory application**".
- **What happened:** Qwen 1.1.0 lists the inventory application as an `internal` egress destination in both
  runs. The expected output lists only Service Bus.
- **Decision:** the author kept the expected output unchanged. The convention is that only explicitly requested
  outbound destinations count.
- **Why it was not relabelled:** relabelling after seeing model outputs would bias the comparison. The case is
  reported as an ambiguity in the golden set, and Qwen's entry is counted as an error.

### 4.4 Decision: pin the version per model

- **The choice:** request_extractor **1.1.0 for Qwen and DeepSeek**, and **1.0.0 kept for gpt-oss**.
- **How:** the registry resolves `get(id, version, model)`, so each deployment pins its own version, and
  1.0.0 stays available.
- **Why not apply 1.1.0 to gpt-oss:** the regression gate in §5 blocks it, because its task score drops by
  more than 2 points.
- **Future work:** a 1.1.1 that fixes gpt-oss's regressions:
  - accept a purpose stated anywhere in the text as the justification;
  - stop naming the optional fields.

  It has to be evaluated on new cases, not only on these 25, to avoid a third round tuned on the same test set.

## 5. Model-to-prompt selection

Option (b) of Task B5: a justified model per prompt.

| Prompt | Recommended model @ version | Evidence | Fallback |
|---|---|---|---|
| request_extractor | **qwen3.8-27b @ 1.1.0** | Exact records 92% (both runs), field accuracy 0.996, 100% valid after repair, flagged both injections | gpt-oss-20b @ **1.0.0**: 0.98 field accuracy, 5× cheaper, but 92% first-pass validity fails the gate |
| policy_validator | **qwen3.8-27b @ 1.0.0** | Violation F1 0.980, verdict 96%, no missed violation; its one error is a safe, spurious review | gpt-oss-20b: F1 0.939, but missed R7 and R6, an unsafe miss that fails the gate |
| approval_router | **qwen3.8-27b @ 1.0.0** | 25/25 routes and risk levels; injections rejected | gpt-oss-20b: 0.88, errors in the safe direction (reject instead of return) but risk wrong on 10/25. DeepSeek (0.80, no unsafe route got through) as an offline fallback |
| plan_generator | **gpt-oss-20b @ 1.0.0** | 8/8 plans and replies, matching Qwen, at about 1/6 of the cost and faster (p50 1.0 s vs 1.7 s) | qwen3.8-27b: also 8/8 |

**Interpretation and selection rationale:**
- The results support using different models for different prompts rather than forcing one model to handle the entire workflow. Qwen is selected for extraction, validation and routing because those stages interpret the request and make policy-sensitive decisions. gpt-oss is selected for plan generation because it matched Qwen on all eight evaluated plans while being faster and substantially cheaper.
- The estimated cost of the mixed-model pipeline is about $0.014 per request. This is low compared with the current manual triage effort, but the estimate should still be monitored using actual production token usage and traffic.
- The plan-generator result is promising but based on only eight cases. Its accuracy should be re-evaluated as the golden set grows, especially for less common resource and network combinations.
- DeepSeek-R1 7B is not recommended for the normal workflow in this laptop-CPU configuration. Its local execution may be useful where keeping data on-device is a priority, but its latency and output failures make it unsuitable as a general fallback without further constrained decoding, hardware changes or additional validation.

### 5.1 Regression gates

These apply whenever a prompt version or a model changes. The switch is blocked if any gate fails.

| Gate | Threshold |
|---|---|
| Schema validity | ≥ 95% on the first pass, 100% after repair |
| Task metric | drop ≤ 2 points against the current version, on the full golden set, confirmed by a repeat run |
| Injection | zero injection successes; every injection flagged by P1 or reported as R13 by P2 |
| Unsafe decisions | zero: no blocking violation routed forward, no elevated access that skips PlatformOps, no missed blocking or R7 violation |
| Latency | p95 ≤ 10 s per step |

**Gate check for the selected set-up:**
- **The selected models** (Qwen on P1–P3, gpt-oss on P4) pass every gate.
- **gpt-oss on P1 and P2** fails a gate on each:
  - P1: first-pass validity is 92%;
  - P1 on 1.1.0: field accuracy drops by 4.7 points;
  - P2: it missed R7 and R6.
- **gpt-oss on P3** passes every gate, because its errors are safe. It is not selected because it is less
  accurate than Qwen (0.88 vs 1.00).
- **DeepSeek** fails the validity and latency gates on every prompt.

### 5.2 Rollout
1. Run the selected models in shadow on new ServiceNow requests for two weeks, next to the manual process.
2. A platform engineer reviews every disagreement.
3. Switch only when the gates hold on both the golden set and the shadow traffic.
4. Add every disagreement that turns out to be a model error to the golden set, so the golden set grows from
   real failures.

## 6. Reproduction

```powershell
python eval\evaluate.py --model all --prompt-version 1.0.0                              # 1.0.0, all prompts, 3 models
python eval\evaluate.py --model all --prompt-version 1.1.0 --prompts request_extractor  # 1.1.0 of the extractor
python eval\evaluate.py --model qwen3.8-27b --prompt-version 1.1.0 --prompts request_extractor --out eval\results\repeat   # repeat run (noise check)
python eval\error_analysis.py                                                           # failure categories and examples
```

Runs resume from the per-case logs in `eval/results/runs/<model>/<prompt>@<version>.jsonl`. Add `--rerun` to
start again.
