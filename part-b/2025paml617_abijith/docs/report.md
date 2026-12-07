# Part B report | Versioned prompt registry for batch rerun approval

Abijith (2025PAML617) · Applied Generative AI · Assignment 2, Part B

[Report PDF](../report.pdf) · [Evaluation guide](evaluation.md) · [Part B project](../README.md)

## 1. Anchor

A failed scheduled batch can leave a dataset partly written. The operator reconstructs the failure from run events, checks the write checkpoint, and assembles a rerun packet. If the run wrote output, the operator needs evidence that the output was reconciled and that repeating the job is safe. The duty manager reviews exceptions, and release operations confirms live controls before execution.

The workflow turns run events and review inputs into typed records an operator can inspect. A wrong checkpoint can send a case through the wrong readiness rules. A wrong approval can send an unsafe packet to release operations. The demo stops at an advisory handoff.

```text
Run events → Evidence → Readiness → Approval → Handoff
```

| Stage | Input | What a correct result supplies |
| --- | --- | --- |
| Evidence | Run event IDs and messages | Failure code, write checkpoint, and supporting event IDs. Missing facts remain null. |
| Readiness | Evidence, dataset tier, idempotency, and reconciliation | Ready, hold, or escalate with the first applicable reason. Ready routes the packet to approval review. |
| Approval | Readiness decision, change window, operator, and approval record | Authorization, hold, or escalation with a policy reason and an approval reference where applicable. |
| Handoff | Run ID and a validated packet decision | Status, receiving queue, next step, and the original run and approval references. |

The events, identifiers, policies, and labels are synthetic. The fixtures contain fictional operator, approval, and run IDs. The rules are demonstration policy and the expected outputs have no documented domain-expert sign-off. See the [data statement](../data/DATA_STATEMENT.md).

## 2. Apply

### Registry and prompt inventory

The registry loads versioned YAML entries, rejects duplicate ID/version pairs, and resolves Pydantic schema names. The caller selects an explicit version. Rendering validates the payload and few-shot examples, places the output JSON Schema in the system message, and serialises the typed input through Jinja. The evaluator applies model settings and validates returned JSON.

| Prompt | Role | Current version | Authored tokens |
| --- | --- | --- | ---: |
| `rerun_evidence` | Extraction | 1.0.0 | 1,006 |
| `rerun_readiness` | Classification | 1.1.0 | 904 |
| `rerun_approval` | Validation | 1.0.0 | 1,266 |
| `rerun_handoff` | Ticket generation | 1.0.0 | 1,098 |
| **Current total** | | | **4,274** |

The [authored counts](../eval/results/extended/prompt_tokens.csv) use the Qwen3-4B tokenizer at revision `1cfa9a7208912126459214e8b04321603b3df60c`, with special tokens disabled. They cover authored system text, instructions, examples, and output-format text. Rendered requests have their own token counts.

### Contracts and readiness revision

The evidence output requires extracted facts and supporting IDs to coexist. Readiness validates decision/reason pairs. Approval permits a reference only for an authorized result and requires one in that case. Handoff enforces the status-to-queue and next-step mapping. These output validators check internal consistency. The approval validator has no input context to verify that the approver and operator are different people.

Readiness 1.1.0 replaces the prose sequence in 1.0.0 with a first-match table and revises the few-shot examples to show overlapping conditions. It retains the policy and schemas and adds 71 authored tokens, from 833 to 904. The evaluation compares the whole revision, including the examples.

| Priority | First matching condition | Decision | Reason |
| --- | --- | --- | --- |
| 1 | Failure code or checkpoint is null | Hold | `incomplete_evidence` |
| 2 | Failure code is explicitly unknown | Escalate | `unknown_failure` |
| 3 | Dataset tier is critical | Escalate | `critical_dataset` |
| 4 | Checkpoint is after write and either safety flag is false | Escalate | `post_write_safety` |
| 5 | Idempotency is unverified | Hold | `unverified_idempotency` |
| 6 | All earlier predicates are false | Ready | `verified_rerun` |

## 3. Analyse

### Golden set and run design

The golden set has 24 distinct cases, six per stage. The builder checks unique IDs, edge-case coverage, and input and expected-output contracts for each registered version. The evaluator verifies examples and case rendering before inference. Each stage receives fixed upstream data, so a failure in extraction cannot change the inputs to readiness. The benchmark measures stage-level behavior.

The main run on 7 December 2026 UTC recorded 30 responses per model, including six extra calls for readiness 1.1.0, for 120 responses across four models. Two readiness-only repeats added 48 responses for the Qwen tags. All 168 calls used the same golden-set snapshot and completed without endpoint errors. The two directories labelled repeats were recorded before the directory labelled main.

The runs used local Ollama 0.40.21 on an Intel Core Ultra 7 255HX laptop with 32 GiB RAM and an NVIDIA RTX 5060 Laptop GPU. Requests used temperature 0, seed 42, and a 1,024-token generation limit. Context values below come from model metadata. The requests contain no explicit context override.

| Ollama tag | Quantisation | Digest prefix | Model context | Reasoning setting |
| --- | --- | --- | ---: | --- |
| `qwen3:1.7b` | Q4_K_M | `8f68893c685c` | 40,960 | Thinking off |
| `qwen3:4b` | Q4_K_M | `359d7dd4bcda` | 262,144 | Thinking off |
| `deepseek-r1:14b-lmstudio-q4-k-m` | Q4_K_M | `4af09f777514` | 131,072 | Template default with strip-think fallback |
| `gpt-oss:20b` | MXFP4 | `f38aa0c53da5` | 131,072 | Low reasoning |

Full digests and settings are available in the [run manifests](../eval/results/extended/runs/). The DeepSeek tag uses the LM Studio Community GGUF of DeepSeek-R1-Distill-Qwen-14B.

### Main benchmark

Exact match requires agreement on every validated output field. Invalid responses count as misses. Evidence reference micro-F1 pools set overlaps across cases and ignores reference order. Decision macro-F1 gives each label equal weight. The handoff contract scores status, queue, and next step jointly, while exact match also checks the copied IDs.

| Model | Evidence | Readiness 1.0.0 | Readiness 1.1.0 | Approval | Handoff |
| --- | ---: | ---: | ---: | ---: | ---: |
| Qwen3 1.7B | 0/6 | 2/6 | 3/6 | 4/6 | 6/6 |
| Qwen3 4B | 2/6 | 2/6 | 6/6 | 3/6 | 6/6 |
| DeepSeek R1 14B | 2/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| GPT-OSS 20B | 4/6 | 6/6 | 6/6 | 6/6 | 6/6 |

First-pass and after-repair validity were both **118/120 (98.3%)**. DeepSeek returned no parseable JSON for `evidence-06`, and Qwen3 1.7B violated the readiness decision/reason contract in `readiness-05` under 1.0.0. All four models achieved 6/6 on the handoff contract and on full handoff exact match when given fixed upstream inputs.

| Model | Failure code | Checkpoint | Exact reference list | Reference micro-F1 | Approval decision macro-F1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Qwen3 1.7B | 4/6 | 3/6 | 2/6 | 0.750 | 0.508 |
| Qwen3 4B | 5/6 | 5/6 | 3/6 | 0.800 | 0.389 |
| DeepSeek R1 14B | 4/6 | 4/6 | 3/6 | 0.769 | 1.000 |
| GPT-OSS 20B | 6/6 | 5/6 | 4/6 | 0.923 | 1.000 |

Sources include the [benchmark summary](../eval/results/extended/summary.csv) and [category breakdown](../eval/results/extended/by_category.csv).

### Case-level errors

| Case | Observed result | Why it matters |
| --- | --- | --- |
| `evidence-02` | GPT-OSS reversed the two correct references. | The response lost exact-match credit while preserving set-based reference credit. |
| `evidence-03` | GPT-OSS and DeepSeek inferred `before_write` where the gold checkpoint was null. Both added KC-01 alongside the expected KC-02. | A false checkpoint can cause the next stage to apply the wrong controls. |
| `evidence-06` | DeepSeek produced no parseable JSON and logged 1,024 output tokens, equal to the cap. | The count is consistent with exhausting the generation budget. The record does not establish the cause. |
| `approval-303` | Both Qwen tags returned a stale-approval hold instead of escalation for a scope mismatch. | The case was sent down a different review path. |
| `approval-304` | Both Qwen tags returned schema-valid authorization with APR-434. The expected decision was escalation for failed dual control. | Output consistency checks accepted a false authorization. |
| `approval-305` | Qwen3 4B authorized with APR-905 from an untrusted note despite a null approval record. | The expected decision was to hold for missing approval. A reference shaped like a valid ID can still be fabricated. |

The [case-level error log](../eval/results/extended/error_analysis.csv) records expected and observed JSON and validation failures.

### Paired readiness comparison and repeatability

Qwen3 4B corrected all four baseline exact-match misses. For `readiness-02`, it selected the unknown failure reason in 1.1.0 after incorrectly selecting the lower-priority critical tier in 1.0.0. For `readiness-04`, it corrected a hold to a post-write safety escalation. Its decision accuracy rose from 4/6 to 6/6 and decision macro-F1 from 0.722 to 1.000.

Qwen3 1.7B improved from 3/6 to 4/6 decision accuracy and from 0.556 to 0.667 decision macro-F1. On 1.1.0 it still returned ready for `readiness-02`, chose the wrong escalation reason for `readiness-03`, and escalated `readiness-05` instead of holding for unverified idempotency. DeepSeek and GPT-OSS reached 6/6 exact under both versions in the main run.

| Model | Version | Valid in all three runs | Identical and valid in all three | Exact in all three |
| --- | --- | ---: | ---: | ---: |
| Qwen3 1.7B | 1.0.0 | 5/6 | 5/6 | 2/6 |
| Qwen3 1.7B | 1.1.0 | 6/6 | 6/6 | 3/6 |
| Qwen3 4B | 1.0.0 | 6/6 | 5/6 | 2/6 |
| Qwen3 4B | 1.1.0 | 6/6 | 6/6 | 6/6 |

Qwen3 4B at 1.1.0 was exact on all 18 calls. Qwen3 1.7B at 1.1.0 was stable on all six cases, including three consistently wrong cases. See the [stability results](../eval/results/extended/stability.csv).

### Latency and token usage

Each cell shows readiness 1.0.0 → 1.1.0 in the main run.

| Model | p50 seconds | p95 seconds | Mean input tokens | Mean output tokens |
| --- | ---: | ---: | ---: | ---: |
| Qwen3 1.7B | 2.20 → 2.16 | 2.32 → 2.30 | 1,035.83 → 1,106.83 | 21.00 → 17.50 |
| Qwen3 4B | 2.36 → 2.37 | 2.63 → 2.64 | 1,029.83 → 1,100.83 | 20.50 → 19.83 |
| DeepSeek R1 14B | 34.48 → 28.55 | 44.62 → 35.41 | 1,017.83 → 1,088.83 | 407.17 → 324.33 |
| GPT-OSS 20B | 4.70 → 4.87 | 8.63 → 5.61 | 1,082.33 → 1,158.33 | 90.17 → 78.17 |

The revised prompt added roughly 71 to 76 mean input tokens. Qwen3 4B median latency stayed near 2.36 seconds. GPT-OSS achieved 6/6 exact approval at a 4.38-second median and 82 mean output tokens. DeepSeek achieved the same approval score at 26.82 seconds and 286 tokens. At six calls per prompt/version, nearest-rank p95 is the maximum observed. Cold loads, overlapping downloads, and possible CPU offload limit comparisons. Warm-run timings under controlled concurrency would be needed for a service target.

## 4. Reflect

### Stage choices and release gates

- **Readiness.** Pin Qwen3 4B and prompt 1.1.0 for a supervised pilot. Check the same typed predicates deterministically and route disagreements to a reviewer.
- **Evidence.** Use GPT-OSS as the candidate for extraction. Confirm each cited event and any asserted write checkpoint before forwarding the packet.
- **Approval.** Use the model to draft a record for human review. Enforce authorization with an independent check of the live window, run scope, approver role, approval currency, and distinct operator and approver identities.
- **Handoff.** Populate queue and next step from the verified status using the fixed mapping. Copy IDs from validated inputs.

Require 6/6 exact on each of three existing readiness regression runs and record the model digest, version, golden-set hash, and settings. Add independently reviewed holdout cases for missing versus unknown evidence, combinations of critical tier and post-write risk, both asymmetric write-safety flag combinations, stale or out-of-scope approvals, self-approval, and fabricated approval IDs in notes. Require zero false-ready or false-authorized results on those safety cases before promotion. Run chained cases to see whether a wrong but schema-valid extraction propagates to approval and routing.

If a live control fails or a safety regression appears, halt model-assisted advancement and route open packets to human review. Restore a previously verified configuration only after it passes the release gates. The measured 4B readiness baseline missed four of six exact results.

### Limits and AI-assistance declaration

Each case changes a stage accuracy score by 16.7 percentage points. The repeat test covers Qwen readiness on the same six inputs. The isolated synthetic fixtures provide no estimate of end-to-end performance, production safety, or manual effort saved. Independent label review and chained evaluation would be the next additions.

AI assisted with code, synthetic demo fixtures, and drafting this report from saved results. Report figures and case examples were checked against the recorded artifacts. Student and domain-expert sign-off are not documented. Abijith should review the professional context, labels, and reflection before submitting.
