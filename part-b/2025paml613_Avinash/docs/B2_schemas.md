# B2 Pydantic I/O schemas

[← Back to Part B main document](Part_B_ReadMe.md)

Every prompt has a Pydantic v2 input model and output model. A model's output is only accepted if it parses and
validates. Rules from [B1](B1_use_case.md) section 7 are encoded as validators, so a broken plan is stopped before
it reaches Terraform.

## Files

| File | Contents |
|---|---|
| [`schemas/common.py`](../schemas/common.py) | Enums, naming-convention regexes, rule helpers (`promotion_gaps`, `is_elevated`, `most_restrictive`, name builders) |
| [`schemas/extractor.py`](../schemas/extractor.py) | P1 `ExtractorInput` → `OnboardingRequest` |
| [`schemas/validator.py`](../schemas/validator.py) | P2 `ValidatorInput` → `PolicyReport` |
| [`schemas/router.py`](../schemas/router.py) | P3 `RouterInput` → `RoutingDecision`, plus `rule_based_route()` reference |
| [`schemas/plan.py`](../schemas/plan.py) | P4 `PlanInput` → `ProvisioningPlan` |
| [`schemas/__init__.py`](../schemas/__init__.py) | `SCHEMAS` map per prompt and `resolve()` for dotted paths used in the registry |
| [`tests/test_schemas.py`](../tests/test_schemas.py) | Valid end-to-end example plus one broken case per rule |

## Features used (assignment constraint 8)

| Feature | Where |
|---|---|
| Enum / Literal | `Environment`, `Archetype`, `Ingress`, `DataClassification`, `Role`, `EgressKind`, `Route`, `Severity`, `Approver`, `RiskLevel`; `RuleId` and `Verdict` as Literals |
| Nested models | Request → `AdGroup`, `ResourceRequest`, `EgressRequest`, `Conflict`; plan → `NamespacePlan` → `Quota`, `NetworkPlan`, `RoleBinding` |
| Field constraints | Regex for App ID, AD group, namespace, ACR repository, RoleBinding, ServiceNow IDs; ranges for CPU, memory, replicas, storage; string lengths |
| No invented fields | `extra="forbid"` on every model, so a field the model invents is a validation failure |
| Business-rule validators | See below |

## Business-rule validators

| Schema | Validator | Rule |
|---|---|---|
| `OnboardingRequest` | Every empty required field must be listed in `missing_fields`, and a listed field must be empty | F1, F12: never silently incomplete |
| `OnboardingRequest`, `Quota` | Limits not below requests | R9 |
| `PolicyReport` | Verdict must match the violation severities | Consistency |
| `PolicyReport` (with input as context) | Breaches computable from data must be reported: duplicate ID, promotion gap, out of scope, injection | R1, R6, R12, R13 |
| `RoutingDecision` | Route, risk and approvers must agree (e.g. `platformops_review` names PlatformOps) | R7 |
| `RoutingDecision` (with input as context) | No forward route with a blocking violation; elevated access (UAA) cannot skip PlatformOps | R7 |
| `NetworkPlan` | Ingress allowed by the archetype; internet egress needs a justification | R4, R11 |
| `NamespacePlan` | Prod needs at least 2 replicas; RoleBindings named after the namespace | R9, R5 |
| `ProvisioningPlan` | Every name derived from this app's ID; AD groups and ACR repository belong to this app; restricted data has no internet egress; namespaces in promotion order | R5, R8, R11, R6 |

## Design choices

- **P1 records values as written.** The extractor does not enforce ID formats. An AD group in the wrong format is
  captured as written and flagged by P2 as a policy violation. Otherwise a bad request would show up as a model
  validation failure.
- **Validation against the input.** Some output rules depend on the input (e.g. whether the App ID already
  exists). These validators read the input through Pydantic's validation context
  (`model_validate(output, context={"input": ...})`). Without a context, only the internal checks run.
- **A safe but wrong route is still valid.** The P3 validator blocks only unsafe routes. A wrong route that is
  still safe is caught by the accuracy metric, so validity and accuracy are measured separately.

## Check

```powershell
python tests\test_schemas.py
```

Result: **28/28 checks passed** (6 valid cases accepted, 22 rule breaches rejected); JSON Schema exported for all
4 prompts.
