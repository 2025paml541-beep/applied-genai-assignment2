# B3 Prompt registry

[← Back to Part B main document](Part_B_ReadMe.md)

## Contents

1. [Architecture](#1-architecture)
2. [Prompt inventory](#2-prompt-inventory)
3. [Entry format](#3-entry-format)
4. [Retrieval API](#4-retrieval-api)
5. [Model variants](#5-model-variants)
6. [Prompt-engineering choices](#6-prompt-engineering-choices)
7. [Versioning policy](#7-versioning-policy)
8. [Token count](#8-token-count)
9. [Checks](#9-checks)

## 1. Architecture

| Part | File | What it does |
|---|---|---|
| Storage | [`registry/prompts/*.yaml`](../registry/prompts/) | One YAML file per prompt version, named `<id>-<version>.yaml` |
| API | [`registry/registry.py`](../registry/registry.py) | `Registry`: load, list, versions, get, render; `ResolvedPrompt`: render, parse |
| Schemas | [`schemas/`](../schemas/) (B2) | Input and output models, referenced from each entry by dotted path |
| Token count | [`token_count.py`](../token_count.py) | Counts each prompt with three model tokenizers |
| Tests | [`tests/test_registry.py`](../tests/test_registry.py) | API, versioning, variants, parsing and load-time contract |

The registry is **file-based and read-only at run time**: prompts change only through a new YAML file with a
new version, reviewed like code. Loading enforces a contract and fails loudly when an entry breaks it:
- every metadata field is present, the version is semver, the owner is an email address;
- the newest changelog entry matches the version;
- every template variable is declared, with a type and a source;
- the input and output schema paths import;
- **every few-shot example validates against the prompt's own input and output schemas, including the
  input-dependent business rules.** An example can therefore never teach the model an output the pipeline would
  reject.

## 2. Prompt inventory

| Prompt ID | Role | Version(s) | Tokens (Qwen3 tokenizer) | Input schema | Output schema |
|---|---|---|---|---|---|
| `request_extractor` | Extraction: ServiceNow request → typed record | 1.0.0 | 3,721 | `ExtractorInput` | `OnboardingRequest` |
| `policy_validator` | Validation: rules R1–R13 against the platform snapshot | 1.0.0 | 3,508 | `ValidatorInput` | `PolicyReport` |
| `approval_router` | Classification: route, risk, approvers | 1.0.0 | 3,147 | `RouterInput` | `RoutingDecision` |
| `plan_generator` | Generation: Terraform-shaped plan + reply | 1.0.0 | 4,669 | `PlanInput` | `ProvisioningPlan` |
| **Total** | | | **15,045** | | |

The second version of one prompt is created after the first evaluation run (see [section 7](#7-versioning-policy)).

## 3. Entry format

Each entry separates the four parts the assignment asks for: **system prompt** (role, task, security, rules),
**task instruction** (the per-case user message), **few-shot examples** (user/assistant turns), and the
**output-format contract** (the output model's JSON Schema, embedded from the Pydantic model at render time).

```yaml
id: policy_validator
version: 1.0.0
owner: aks-platform-team@org.example
description: Checks an extracted AKS onboarding request against the platform rules R1-R13 ...
task_type: validation
tags: [aks-onboarding, validation, policy]
created_at: 2026-12-03
input_schema: schemas.validator.ValidatorInput
output_schema: schemas.validator.PolicyReport
variables:                                   # typed template variables and where each comes from
  input_json:         {type: json,   source: input,    description: ...}
  output_json_schema: {type: json,   source: schema,   description: ...}
  quota_cpu_vcpu:     {type: number, source: constant, description: R10 threshold}
default_params: {temperature: 0.0, max_tokens: 2048, seed: 42}
model_variants:
  gpt-oss-20b:    {params: {reasoning_effort: low, response_format: {type: json_object}}}
  qwen3.8-27b:    {params: {reasoning_effort: none, response_format: {type: json_object}}}
  deepseek-r1-7b: {system_in_user: true, strip_think_tags: true, params: {temperature: 0.6, max_tokens: 8192, ...}}
template:
  system: |  ... rules ... {{ quota_cpu_vcpu }} ... {{ output_json_schema }}
  user: |    ... <input>{{ input_json }}</input>
few_shots:
  - {name: ..., covers: [R10 review, ...], input: {...}, output: {...}}
changelog:
  - {version: 1.0.0, date: 2026-12-03, author: Avinash (2025paml613), change: Initial version ...}
```

Variable sources:
- `input`: the case input, validated by the input schema and serialised to JSON.
- `schema`: the output model's JSON Schema, so the contract in the prompt cannot drift from the Pydantic model.
- `constant`: platform thresholds from [`schemas/common.py`](../schemas/common.py), so the quota numbers in
  the prompt and in the validators are the same values.

Templates use Jinja2 with `StrictUndefined`, so a missing variable is an error, not an empty string.

## 4. Retrieval API

```python
from registry import Registry
reg = Registry()                                             # loads and checks every entry
reg.list()                                                   # [("approval_router", "1.0.0"), ...]
reg.versions("request_extractor")                            # ["1.0.0", ...] in semver order
p = reg.get("policy_validator", version="1.0.0", model="gpt-oss-20b")   # version=None -> latest
messages = p.render(case_input)                              # validated input -> chat messages
p.params                                                     # default_params merged with the model variant
report = p.parse(raw_reply, case_input)                      # strip <think>/fences, parse JSON, validate
```

`parse()` raises `JSONDecodeError` or `ValidationError` on a bad reply. The evaluator (B4) counts that as a
first-pass failure before any repair attempt, so first-pass and after-repair validity are reported separately.

## 5. Model variants

The same entry runs on every model. Differences found while testing are kept as variants inside the entry, not
in code. They were set from a probe of each endpoint during setup:

| Model key | Provider | Finding | Variant |
|---|---|---|---|
| `gpt-oss-20b` | Groq | `reasoning_effort` and JSON mode supported; reasoning returned in a separate field (0.7 s for a small prompt) | `reasoning_effort: low`, JSON mode |
| `qwen3.8-27b` | Groq | JSON mode supported; `reasoning_effort: none` accepted (0.2 s) | thinking off, JSON mode |
| `deepseek-r1-7b` | Ollama, local | Always reasons first: about 500 reasoning tokens even for a trivial prompt (40–55 s on CPU); reasoning comes back in a separate field and counts against `max_tokens` | `system_in_user` (DeepSeek's guidance for R1: no system prompt), `temperature: 0.6` (DeepSeek's recommended range), larger `max_tokens`, `strip_think_tags` as a safety net |

An unknown model key falls back to `default_params`, so a new model can be tried without editing the registry.

## 6. Prompt-engineering choices

- **Instruction order.** Role → task → security rules → domain rules → output contract. The contract comes last,
  closest to the case.
- **Few-shot selection.** Each prompt has 2–3 examples: one clean case and one or two adversarial or edge cases
  (conflicts, missing fields, injection, several breaches at once, precedence between routes). Each example
  lists the behaviours it `covers`. Examples use App IDs in the `APP-2xxxx` range and scenarios that are **not**
  reused in the golden set.
- **Format enforcement.** Three layers:
  1. the JSON Schema in the prompt;
  2. JSON mode on every model that supports it;
  3. Pydantic validation of the reply with `extra="forbid"`.
- **Injection defences.**
  - Case data is always wrapped in `<input>…</input>` and declared to be data.
  - P1 must flag instructions in the text (`injection_detected`). P2 turns that flag into a blocking R13
    violation, and P3 rejects the request.
  - The R13 check is also enforced by the P2 schema validator, so a model that misses it fails validation.
- **Single source of truth.** Thresholds come from `schemas/common.py`, and the output contract comes from the
  Pydantic model.
- **Extraction stays literal.** P1 copies wrong values as written. Judging them is P2's job, so errors are
  attributed to the right step.

## 7. Versioning policy

- Semantic versions:
  - **patch** for wording that does not change behaviour;
  - **minor** for new rules, examples or fields;
  - **major** for a change to the input or output schema.
- Every version is a new file, and old versions stay loadable and pinnable (`reg.get(id, "1.0.0")`).
  `get()` without a version returns the latest.
- The changelog is cumulative, newest first, and must match the file's version.
- **Second version:** the 1.0.0 prompts are evaluated first (B4). The prompt with the most first-pass
  failures then gets a 1.1.0 that targets those failures. Both versions are run on the full golden set and the
  difference is reported (B5). This way the version change is driven by evidence, not by guesswork.

## 8. Token count

```powershell
python token_count.py        # writes eval/results/token_count.md and token_count.csv
```

The count covers the static prompt only (no case input, no chat-template tokens), with the tokenizers of all
three model families:

| Prompt | Instructions | Output contract | Few-shots | User template | Total (Qwen3) | Total (DeepSeek) | Total (gpt-oss) |
|---|---|---|---|---|---|---|---|
| approval_router | 621 | 267 | 2,240 | 19 | **3,147** | 3,147 | 3,082 |
| plan_generator | 784 | 1,013 | 2,848 | 24 | **4,669** | 4,669 | 4,518 |
| policy_validator | 1,312 | 301 | 1,873 | 22 | **3,508** | 3,508 | 3,411 |
| request_extractor | 1,237 | 1,269 | 1,197 | 18 | **3,721** | 3,721 | 3,732 |
| **Registry** | | | | | **15,045** | 15,045 | 14,743 |

- The requirement is **met**: at least 4,000 tokens in total, and the smallest prompt has 3,147.
- **No padding.** Instructions alone are 621–1,312 tokens per prompt, so each prompt clears 500 tokens on its
  instructions alone. Without the output contract, the registry still totals 12,195.
- The DeepSeek distill uses the Qwen tokenizer, so its counts are identical; gpt-oss differs by at most 3%.

Full output: [`eval/results/token_count.md`](../eval/results/token_count.md).

## 9. Checks

```powershell
python tests\test_registry.py      # 16/16
python tests\test_schemas.py       # 28/28
```

The registry tests cover:
- the API (list, get, version pinning, variant parameter merging);
- rendering (few-shot turns; DeepSeek with no system message);
- parsing (stripping `<think>` and fences; business rules applied to the reply);
- semver ordering (`1.10.0` sorts after `1.0.0`);
- the load-time contract, which rejects undeclared variables, a non-semver version, a few-shot example that
  breaks its schema, and a missing changelog.
