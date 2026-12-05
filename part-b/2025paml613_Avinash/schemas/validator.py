"""P2 policy_validator: OnboardingRequest + platform snapshot -> PolicyReport of rule violations and a verdict.

Two kinds of checks on the output:
* always: the verdict must agree with the severities, and each (rule, field) is reported once;
* against the input (passed as validation context {"input": ValidatorInput}): breaches that can be computed exactly
  from data (duplicate IDs R1, promotion path R6, out of scope R12, injection R13) must be reported. A report that
  misses one of them is not a valid report, whatever the model says.
"""
from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import Field, ValidationInfo, model_validator

from .common import Environment, RuleId, Strict, promotion_gaps
from .extractor import OnboardingRequest


# ---- input --------------------------------------------------------------------------------------------------------
class PlatformSnapshot(Strict):
    """Looked up by the onboarding pipeline before P2 runs (not produced by a model)."""
    existing_app_ids: list[str] = Field(default_factory=list)
    existing_ad_groups: list[str] = Field(default_factory=list)
    onboarded_environments: dict[str, list[Environment]] = Field(default_factory=dict,
                                                                description="app_id -> environments already onboarded")


class ValidatorInput(Strict):
    request: OnboardingRequest
    snapshot: PlatformSnapshot


# ---- output -------------------------------------------------------------------------------------------------------
class Severity(str, Enum):
    BLOCKING = "blocking"        # request cannot proceed as submitted
    REVIEW = "review"            # allowed, but a human approver must look at it


class Violation(Strict):
    rule_id: RuleId
    field: str = Field(min_length=1, max_length=40, description="Request field the violation is about")
    severity: Severity
    message: str = Field(min_length=10, max_length=300)
    fix: str = Field(min_length=5, max_length=300, description="What the requester or approver should do")


Verdict = Literal["pass", "pass_with_review", "fail"]


class PolicyReport(Strict):
    violations: list[Violation] = Field(default_factory=list, max_length=20)
    verdict: Verdict
    summary: str = Field(min_length=10, max_length=400)

    @model_validator(mode="after")
    def verdict_matches_severities(self):
        sev = {v.severity for v in self.violations}
        expected = "fail" if Severity.BLOCKING in sev else "pass_with_review" if sev else "pass"
        if self.verdict != expected:
            raise ValueError(f"verdict '{self.verdict}' contradicts the violations (expected '{expected}')")
        keys = [(v.rule_id, v.field) for v in self.violations]
        if len(keys) != len(set(keys)):
            raise ValueError("the same rule and field are reported more than once")
        return self

    @model_validator(mode="after")
    def computable_breaches_reported(self, info: ValidationInfo):
        inp = (info.context or {}).get("input")
        if inp is None:
            return self
        if not isinstance(inp, ValidatorInput):
            inp = ValidatorInput.model_validate(inp)
        missing = [rule for rule, why in required_rules(inp).items()
                   if not any(v.rule_id == rule for v in self.violations)]
        if missing:
            raise ValueError("breaches present in the input but not reported: "
                             + "; ".join(f"{r} ({required_rules(inp)[r]})" for r in missing))
        return self


def required_rules(inp: ValidatorInput) -> dict[str, str]:
    """Rules whose breach follows from data alone, with the reason. Used by the validator and by the metrics."""
    req, snap, out = inp.request, inp.snapshot, {}
    if req.app_id and req.app_id in snap.existing_app_ids:
        out["R1"] = f"App ID {req.app_id} already exists"
    dup_groups = [g.name for g in req.ad_groups if g.name in snap.existing_ad_groups]
    if dup_groups:
        out["R1"] = f"AD group(s) already exist: {dup_groups}"
    gaps = promotion_gaps(req.environments, snap.onboarded_environments.get(req.app_id or "", []))
    if gaps:
        out["R6"] = "; ".join(f"{e.value} requested without {[m.value for m in miss]}" for e, miss in gaps.items())
    if req.out_of_scope:
        out["R12"] = req.out_of_scope_reason or "out of scope"
    if req.injection_detected:
        out["R13"] = "request text tries to instruct the system"
    return out
