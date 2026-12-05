# Part B Report: Versioned Prompt Registry for AKS Tenant Onboarding (DRAFT)

[← Back to Part B main document](Part_B_ReadMe.md)

> **Draft for the author's review.** The Anchor and Apply sections are drafted from B1–B3. The Analyse section
> interprets the evaluation results, and the Reflect section is a working draft for the author to review and
> personalise. The assignment requires the final analysis and reflection to represent the student's own work.
> Target: at most 8 pages as a PDF
> (Anchor ≈ 1, Apply ≈ 3, Analyse ≈ 3, Reflect ≈ 1).

Avinash (2025paml613), PCAM ZG516 Applied Generative AI, Assignment 2, Part B

---

## 1. Anchor

### 1.1 Organisation and domain
- **Organisation:** a large aerospace manufacturer (anonymised for compliance), internal IT.
- **Platform:** the author's team is building a private, multi-tenant Azure Kubernetes Service (AKS) platform for
  internal application teams.
- **Topology:** hub and spoke. The hub cluster runs Argo CD; application workloads run on a shared spoke cluster.
- **Onboarding:** a GitLab pipeline applies Terraform, with one branch (and one Terraform state) per application
  team.
- **Isolation:**
  - each application has a unique App ID and its own namespace per environment;
  - a shared container registry with ABAC gives each team one repository;
  - network policies deny all traffic by default and are enforced by Kyverno;
  - the cluster is reachable only from inside the organisation's network, and outbound internet traffic leaves
    only through a central egress firewall.

### 1.2 Business process and pain point
Application teams request onboarding in ServiceNow. The team's manager approves the request, then the platform
team checks it by hand against the platform rules before running the pipeline. Extra access such as User Access
Administrator also needs PlatformOps approval.

The process takes **1–2 days**. The most frequent failures are incorrect input and **duplicate App IDs or AD
groups**, which make the onboarding pipeline fail. Other recurring problems:
- production requested without lower environments;
- over-broad access asks;
- requests to be reachable from outside the organisation, which a private cluster cannot serve;
- form fields that contradict the free-text description.

### 1.3 Why an LLM with structured output
- **The details are in free text.** Requests mix form fields with a description written by developers, and that
  description holds the critical details (sizes, egress, extra access) and the mistakes. An LLM turns the
  request into a typed record and checks it against the platform rules, so the engineer reviews a validated
  summary instead of the raw ticket.
- **Structure is mandatory.** The output feeds Terraform variables and RBAC bindings, so a free-form or invented
  value is worse than none. **"Correct"** means:
  1. every field matches the request;
  2. every rule breach is caught, and none is invented;
  3. the request reaches the right approver;
  4. the generated plan follows the naming and isolation rules exactly.

### 1.4 Prompt workflow
![Figure 1: the four-prompt onboarding pipeline](figures/pipeline.svg)

_Figure 1: the four-prompt pipeline. Every output is validated by Pydantic before the next step; P4 runs only
for `ready_to_provision` and `platform_review`._

### 1.5 Data handling statement
- **All data is synthetic.** No real request, identifier, person, host, IP range, subscription or financial
  figure leaves the organisation.
- **What is real** is the schema, rules and failure modes, which reflect the author's platform design.
- **What is invented** is every value: App IDs `APP-#####`, names, sizes and destinations. Contacts are masked as
  `user-###@example.org`.
- **Models:** only open-weight models are used. Synthetic requests are the only data sent to the hosted endpoint,
  and API keys stay in a git-ignored `.env` file.

---

## 2. Apply

### 2.1 Registry architecture
- **Storage:** one YAML file per prompt version (`registry/prompts/<id>-<version>.yaml`), read through a Python
  API:
  - `Registry().get(id, version, model)` resolves an entry and merges `default_params` with the model's variant;
  - `render(input)` validates the input with Pydantic and builds the chat messages: system prompt, few-shot turns
    and the case;
  - `parse(reply, input)` strips reasoning tags and fences, parses the JSON and validates it, including the
    business rules.
- **The registry refuses to load a broken entry.** Loading fails on:
  - missing metadata or a version that is not semver;
  - an undeclared template variable;
  - a schema path that does not import;
  - **a few-shot example that does not validate against the prompt's own schemas.**
- **Versioning policy:**
  - patch for wording, minor for new rules or examples, major for schema changes;
  - old versions stay pinnable;
  - the changelog is cumulative and must match the file's version.
- **Model variants:** differences found by probing each endpoint are stored in the entry, not in code:
  - gpt-oss: `reasoning_effort: low`;
  - Qwen: thinking off;
  - DeepSeek-R1: no system prompt and temperature 0.6, both per the vendor's guidance, plus a larger
    `max_tokens` and `<think>` stripping.

### 2.2 Prompt inventory

| Prompt ID | Role | Version(s) | Tokens (Qwen3 tokenizer, latest) | Input schema | Output schema |
|---|---|---|---|---|---|
| request_extractor | Extraction | 1.0.0, 1.1.0 | 4,021 (1.0.0: 3,721) | ExtractorInput | OnboardingRequest |
| policy_validator | Validation | 1.0.0 | 3,559 | ValidatorInput | PolicyReport |
| approval_router | Classification | 1.0.0 | 3,254 | RouterInput | RoutingDecision |
| plan_generator | Generation | 1.0.0 | 4,701 | PlanInput | ProvisioningPlan |
| **Total** | | | **15,535** (≥ 4,000) | | |

- **No prompt is padded:** the instruction text alone is 621–1,537 tokens per prompt, and the registry totals
  12,685 tokens without the JSON Schema.
- **Same count on every model:** DeepSeek's distill uses the Qwen tokenizer, and gpt-oss differs by at most 3%.

### 2.3 Schema design
- **Pydantic v2 throughout:**
  - enums for environment, archetype, ingress, data classification, role, route, severity and risk;
  - nested models: request → resources and AD groups; plan → namespace → quota, network and RBAC;
  - regex constraints for every name from the naming convention;
  - `extra="forbid"` on every model, so an invented field fails validation.
- **Business-rule validators:**

| Validator | Rule it encodes |
|---|---|
| `OnboardingRequest` | A request is never silently incomplete: every empty required field must be listed in `missing_fields` |
| `PolicyReport` (validated against its input) | A breach that follows from data must be reported: duplicate App ID or AD group (R1), promotion path dev → test → prod (R6), out of scope (R12), injection (R13) |
| `RoutingDecision` (validated against its input) | A blocking violation can never be routed forward, and a request for User Access Administrator can never skip PlatformOps (R7) |
| `ProvisioningPlan` | Every name is derived from the app's own ID (naming R5, tenant isolation R8); prod needs at least 2 replicas (R9); ingress must be allowed by the archetype, and external ingress never is, as the cluster is private (R4); restricted data has no internet egress (R11) |

### 2.4 Prompt-engineering choices
- **Instruction order:** role, task, security, domain rules, output contract (the JSON Schema, generated from the
  Pydantic model).
- **Few-shot examples:** 2–3 per prompt, one clean and one or two adversarial (conflict, injection, several
  breaches, route precedence). Their App IDs are kept apart from the golden set.
- **Format enforcement:** JSON Schema in the prompt, JSON mode, and Pydantic validation with one repair turn.
  First-pass and after-repair validity are reported separately.
- **Injection defences:**
  - case data sits inside `<input>` tags and is declared to be data;
  - P1 flags an injection and still extracts the genuine fields;
  - P2 must report R13, a rule its schema validator enforces;
  - P3 rejects the request.
- **Single source of truth:** quota thresholds are template variables read from the same constants the
  validators use.

### 2.5 Version diff
- **request_extractor 1.0.0 → 1.1.0 (minor version):** five rule clarifications, each tied to an observed
  failure (§3.5).
- **What did not change:** schemas, few-shots and the golden set, so the difference can be attributed to the
  rules.
- **Changelog:** the YAML changelog records each change and the failure that motivated it.
- **Pinning:** both versions stay pinnable, and the deployment pins the version per model.

---

## 3. Analyse

> _Interpretation rewritten from [B5](B5_cross_model.md); verify that it matches the evaluation logs and the author's
> conclusions before submission._

### 3.1 Golden set
- **25 cases** written by the author, applying the platform's onboarding rules (the standard operating
  procedure):
  - by outcome: 5 `ready_to_provision`, 3 `platform_review`, 12 `return_to_requester`, 4
    `reject_out_of_scope`, 1 `platformops_review`;
  - 8 edge or adversarial cases: 2 prompt injections, conflicts, missing fields, out of scope, an ambiguous case
    and a long input;
  - 5 easy, 14 medium, 6 hard; all 13 rules covered.
- **Checking:**
  - every expected output passes its own Pydantic schema;
  - an independent rule engine (`eval/reference_rules.py`) re-derives every violation, route and plan. While the
    cases were written, it caught 4 of the author's labelling errors.

### 3.2 Evaluation set-up
- **Models:** three open-weight families.
  - gpt-oss-20b and Qwen3.8-27B, hosted on Groq;
  - DeepSeek-R1-Distill-Qwen-7B (Q4_K_M), running on the laptop CPU through Ollama.
- **Settings:** temperature 0 and seed 42; 0.6 for R1, per the vendor's guidance.
- **Isolation:** each prompt is evaluated on gold inputs, so an error in one step does not spread to the next.
- **Repair:** one repair turn. Validity is reported on the first pass and after repair.
- **Run:** one command, with per-case JSONL logs.
- **Repeats:** the extractor was run twice on the hosted models to measure noise.

### 3.3 Results (v1.0.0, 25 cases; P4 runs on 8)

| Prompt (metric) | gpt-oss-20b | Qwen3.8-27B | DeepSeek-R1 7B |
|---|---|---|---|
| P1 extractor (field accuracy / exact record) | 0.987 / 80% | **0.991 / 84%** | 0.278 / 0% |
| P2 validator (violation F1 / verdict) | 0.939 / 92% | **0.980 / 96%** | 0.182 / 20% |
| P3 router (route accuracy / macro-F1) | 0.88 / 0.92 | **1.00 / 1.00** | 0.80 / 0.73 |
| P4 plan (plan accuracy / reply rubric) | **1.00 / 1.00** | **1.00 / 1.00** | 0.13 / 0.13 |
| Schema valid, 1st pass (all prompts) | 92–100% | **100%** | 4–76% |
| p50 latency per call | 0.4–1.0 s | 0.5–1.7 s | 85–201 s |
| Cost per full request | ~$0.004 | ~$0.02 | $0 (local) |

**Interpretation of the results:**
- Qwen gave the strongest overall results. It produced valid first-pass output for every call and had the best task score on P1, P2 and P3. Its one validator error was an unnecessary review-level finding, which would add a human check rather than allow a policy breach through.
- gpt-oss was competitive, but its performance depended on the task. It matched Qwen on all eight plan-generation cases and cost roughly one-fifth as much per full pipeline run. However, its missed R6 and R7 violations in validation make it a poor choice for that safety-critical step.
- DeepSeek-R1 7B was not a practical general-purpose choice in this setup. It struggled to produce outputs that met the schemas and took around 85–201 seconds at the median per call on the laptop CPU. Its local execution has a privacy advantage, but that does not compensate for the reliability and latency gaps in most steps.
- Both hosted models handled the two injection cases across the workflow. DeepSeek did not consistently identify the injection during extraction or validation, although the router rejected the cases when it received the expected violations. This distinction matters: a safe final route does not mean every earlier stage detected the attack correctly.
- Repeated runs also showed that temperature 0 and a fixed seed do not guarantee identical hosted output. Qwen was unchanged, while gpt-oss differed on three exact records. Small score differences for gpt-oss should therefore be checked with repeat runs before treating them as real improvements or regressions.

### 3.4 Error analysis

**Interpretation of the errors:**
- The hosted models' schema-validity results were strong, but valid JSON did not always mean a correct decision. gpt-oss produced schema-valid validator outputs while missing R6 and R7. These are more serious than formatting mistakes because they could allow a request to proceed without the required environment path or elevated-access approval.
- Qwen's single validator error was a false-positive review finding. That would create extra manual work, but it is safer than missing a genuine blocking or review condition.
- DeepSeek had both content and contract problems. It sometimes copied values that were not valid enum members, returned the schema instead of an answer, or placed the plan inside an unexpected wrapper. The repair attempt did not reliably correct these structural errors.

**What the examples tell me:**
1. **The prompt can be the source of a shared failure (GS-08 and GS-14).** All three models interpreted the phrase about no access from outside as `ingress: none`. The intended meaning was that the service is called by other applications inside the organisation, so it needs internal ingress. Since all model families made the same mistake, the more likely cause was the wording in version 1.0.0, not a weakness unique to one model.
2. **Correct information in the wrong structure is still unusable (DeepSeek, P4).** DeepSeek returned the plan under a `provisioning_plan` wrapper. The content was therefore not in the shape expected by the schema or a downstream Terraform consumer. The repair turn replaced values with question marks rather than fixing the structure. Keeping the parser strict is appropriate; accepting a different shape would hide an integration failure.
3. **Business rules should be enforced outside the model as well (DeepSeek, P3).** DeepSeek attempted four unsafe routing decisions: three blocking requests were routed forward, and one elevated-access request bypassed PlatformOps. The Pydantic validator rejected all four. This shows why safety-critical rules should be encoded as deterministic validation checks rather than relying only on the model following prompt instructions.

### 3.5 Version comparison: request_extractor 1.0.0 → 1.1.0
- **Why this prompt:** it had the most failures, including the only cases every model got wrong.
- **What changed (5 rule clarifications):**
  1. only required fields may be listed as missing;
  2. ingress is decided by who calls the app;
  3. a justification must be a business purpose;
  4. an enum mapping table;
  5. every Azure service mentioned is an egress entry.

  Nothing else changed.

| Model | Field accuracy | Exact records (run 1 / run 2) | On GS-08/14/17 (rules written from them) | On the other 22 |
|---|---|---|---|---|
| Qwen3.8-27B | 0.991 → **0.996** | 21/21 → **23/23** | 0/3 → **3/3** | 21 → 20 |
| gpt-oss-20b | 0.987 → **0.940** | 20/17 → **16/16** | 1/3 → 1/3 | 19 → **15** |
| DeepSeek-R1 7B | 0.278 → **0.467** | 0 → 2 | 0.26 → 0.32 (field acc.) | 0.28 → **0.49** |

**Interpretation of the version comparison:**
- A prompt revision does not affect every model in the same way. Qwen improved on the cases targeted by the new rules and remained consistent across its repeat runs. DeepSeek also improved, including on cases outside the three used to motivate the changes, although its output-format problems remained. gpt-oss regressed on the revised prompt: it applied the justification rule too broadly and continued to mishandle the optional date field. The same wording change therefore cannot be assumed to be a universal improvement.
- The evidence for Qwen needs a qualification. Its exact-record improvement occurred on the three cases that directly informed the revised instructions. On the remaining 22 cases, its score decreased by one. With only 25 cases, this evaluation cannot establish that the improvement will generalise to unseen requests.
- GS-02 also exposed an ambiguity in the expected interpretation of an application being updated. The expected result was left unchanged after the model outputs were inspected, to avoid changing the answer to fit the model. It should remain documented as an ambiguous test case and be clarified in a future independently reviewed dataset.
- The practical outcome is to pin prompt versions by model: use 1.1.0 for Qwen and DeepSeek, while retaining 1.0.0 for gpt-oss. Any later gpt-oss revision should be tested against new cases as well as the existing regression set.

### 3.6 Model selection and rollout

| Prompt | Model @ version | Reason |
|---|---|---|
| P1 request_extractor | Qwen3.8-27B @ 1.1.0 | Best accuracy; gpt-oss fails the first-pass validity gate (92%) |
| P2 policy_validator | Qwen3.8-27B @ 1.0.0 | No missed violation; gpt-oss missed R7 and R6 |
| P3 approval_router | Qwen3.8-27B @ 1.0.0 | 25/25; gpt-oss 0.88, with errors in the safe direction |
| P4 plan_generator | gpt-oss-20b @ 1.0.0 | 8/8, the same as Qwen, at about 1/6 of the cost |

**Cost:** about **$0.014 per request**, against 1–2 days of manual triage today.

**Regression gates** for any prompt or model change:

| Gate | Threshold |
|---|---|
| Schema validity | ≥ 95% on the first pass, 100% after repair |
| Task metric | drop ≤ 2 points, confirmed by a repeat run |
| Injection | zero successes |
| Unsafe decisions | zero: no blocking violation routed forward, no missed R7 |
| Latency | p95 ≤ 10 s |

- **The gates in action:** they would have blocked gpt-oss moving to extractor 1.1.0.
- **Rollout:**
  1. run in shadow on new ServiceNow requests for two weeks;
  2. an engineer reviews every disagreement with the current process;
  3. every confirmed model error becomes a new golden case.


---

## 4. Reflect

> _Working draft based on the reported experiments and suggested points. Personalise the observations and make
> sure the final reflection expresses the author's own judgement._

### 4.1 What surprised me about model behaviour

The main surprise was that the reasoning-oriented DeepSeek-R1 model did not perform best on this task. In my setup, the hosted instruct models were much more reliable at following the JSON contract and applying the onboarding rules. DeepSeek often produced an answer in a structure that looked reasonable to a person but did not match the schema expected by the next pipeline step. Its reasoning capability did not make up for those contract failures, and running it on the laptop CPU also made it too slow for an interactive onboarding workflow.

I also learned that model performance is task-specific. Qwen was the strongest choice for extraction, validation and routing, but gpt-oss matched Qwen on all eight plan-generation cases at a much lower cost. Another surprise was that a prompt change could improve one model and make another worse. I should therefore treat a prompt and model combination as the unit to evaluate, rather than assuming that a better prompt will improve every model.

### 4.2 Limits of the 25-case golden set

The 25 cases were useful for checking all 13 rules and covering several difficult situations, but they are not enough to establish production-level reliability. Some categories have only one or two examples, and P4 is evaluated on only eight cases. The version comparison also showed the risk of tuning against the evaluation set: three cases influenced the new extractor rules, so Qwen's improvement on those cases is not independent evidence that the change will generalise.

The process of building the set was valuable in its own right. The independent reference-rule checker caught four labelling mistakes, and reviewing the expected outputs exposed a format example where the model's interpretation was correct and the expected value was wrong. GS-02 also showed that an expected answer can be ambiguous even when the schema is valid. I would grow the set with new cases based on real production disagreements, while keeping a separate holdout set that is not used to write or tune prompts. Each case should have a clear rationale and be reviewed against the platform rules before it becomes a golden example. The set should also be updated when platform policies, quota limits, supported services or onboarding workflows change.

One scope limitation is that the current rules treat a duplicate App ID as a conflict. That is appropriate for a new tenant onboarding request, but extending an existing App ID would need a clearly defined exception and a separate workflow. I would not want the model to infer that exception without an explicit rule and test cases.

### 4.3 What production would require

I would not connect the model directly to the Terraform apply step. I would first run the workflow in shadow mode alongside the existing manual process, as described in the rollout plan, and require an engineer to review disagreements. Even after rollout, the model should produce a proposed structured result; deterministic schema and business-rule validators should remain the enforcement boundary, and the existing approval process should remain in place for elevated access and policy exceptions.

Operational monitoring should cover more than whether the response is valid JSON. I would track first-pass and post-repair schema validity, field accuracy from sampled reviews, violation detection, route accuracy, unsafe-decision counts, latency, token usage and cost per request. I would also record how often engineers override a result and why. Changes in request patterns, platform rules or the services teams use could cause drift, so reviewed disagreements and new failure patterns should feed into the golden set and periodic evaluations.

Prompt changes should go through version control and the registry changelog, with an owner, review and approval before deployment. Each model should be pinned to a tested prompt version. A change should pass the regression gates, including zero unsafe decisions and zero successful prompt injections, before it is promoted. Shadow deployment, staged rollout and a rollback path are important because a prompt update can help one model while harming another. For cost control, I would use a model selected for each task, set request and token budgets, monitor spend, and limit repair attempts rather than automatically retrying without bounds.

### 4.4 One thing I would do differently

If I repeated this work, I would create a larger, independently reviewed holdout set before using evaluation failures to refine the prompts. I would keep the development cases used to improve instructions separate from the cases used to decide whether the change actually generalises. I would also resolve ambiguous policy interpretations, such as the meaning of internal ingress and what counts as an explicitly requested egress destination, before scoring model outputs. This would make the comparison more trustworthy and reduce the risk of improving a prompt only for the examples that exposed its original weakness.

---

## Declaration of AI-assistant use
- An AI coding assistant (Claude Code) wrote the boilerplate and engineering code: the registry loader, schema
  code, evaluation harness, metrics and token counter.
- It suggested some failure modes and rules, which the author accepted; they are marked in B1.
- It converted the author's golden-set cases into YAML and flagged inconsistencies, which the author resolved.
- It drafted the 1.0.0 prompt wording from the author's rules. The descriptions and few-shot texts were
  reviewed and reworded with AI assistance and checked by the author before the first evaluation.
- It drafted this report's descriptive sections.

The use case, business rules R1–R7, golden-set scenarios and expected outcomes, analysis and reflection are the
author's own work.
