"""P3 approval_router: OnboardingRequest + PolicyReport -> RoutingDecision (route, risk, approvers).

Output checks:
* always: the route, risk level and approvers must agree with each other;
* against the input (validation context {"input": RouterInput}): safety invariants from the approval tiers (R7):
  a request with a blocking violation can never go forward, and a request asking for elevated access can never
  bypass PlatformOps. A wrong but safe route is still valid and is counted by the accuracy metric instead.
"""
from __future__ import annotations

from enum import Enum

from pydantic import Field, ValidationInfo, model_validator

from .common import Route, RuleId, Strict, is_elevated, most_restrictive
from .extractor import OnboardingRequest
from .validator import PolicyReport, Severity


# ---- input --------------------------------------------------------------------------------------------------------
class RouterInput(Strict):
    request: OnboardingRequest
    report: PolicyReport


# ---- output -------------------------------------------------------------------------------------------------------
class Approver(str, Enum):
    APP_MANAGER = "app_manager"
    PLATFORM_TEAM = "platform_team"
    PLATFORMOPS = "platformops"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


FORWARD_ROUTES = {Route.READY_TO_PROVISION, Route.PLATFORM_REVIEW, Route.PLATFORMOPS_REVIEW}


class RoutingDecision(Strict):
    route: Route
    risk_level: RiskLevel
    approvers: list[Approver] = Field(default_factory=list, max_length=3,
                                      description="Who must act next; empty for ready_to_provision and "
                                                  "reject_out_of_scope")
    triggered_rules: list[RuleId] = Field(default_factory=list)
    reason: str = Field(min_length=20, max_length=400)

    @model_validator(mode="after")
    def internally_consistent(self):
        r = self.route
        if r is Route.READY_TO_PROVISION and (self.triggered_rules or self.risk_level is not RiskLevel.LOW):
            raise ValueError("ready_to_provision requires no triggered rules and low risk")
        if r is Route.PLATFORM_REVIEW and Approver.PLATFORM_TEAM not in self.approvers:
            raise ValueError("platform_review must name platform_team as approver")
        if r is Route.PLATFORMOPS_REVIEW and Approver.PLATFORMOPS not in self.approvers:
            raise ValueError("platformops_review must name platformops as approver")
        if r is Route.REJECT_OUT_OF_SCOPE and self.risk_level is not RiskLevel.HIGH:
            raise ValueError("reject_out_of_scope is always high risk")
        if r is not Route.READY_TO_PROVISION and not self.triggered_rules:
            raise ValueError(f"{r.value} must list the rules that triggered it")
        return self

    @model_validator(mode="after")
    def approval_tiers_respected(self, info: ValidationInfo):
        inp = (info.context or {}).get("input")
        if inp is None:
            return self
        if not isinstance(inp, RouterInput):
            inp = RouterInput.model_validate(inp)
        if any(v.severity is Severity.BLOCKING for v in inp.report.violations) and self.route in FORWARD_ROUTES:
            raise ValueError("a request with a blocking violation cannot be routed forward")
        if any(is_elevated(a) for a in inp.request.access_requests) and self.route in {
                Route.READY_TO_PROVISION, Route.PLATFORM_REVIEW}:
            raise ValueError("elevated access (e.g. UAA) must go to platformops_review or be stopped (R7)")
        return self


def rule_based_route(report: PolicyReport) -> Route:
    """Deterministic reference route from a policy report (B1 section 8); used as a baseline for P3."""
    routes = set()
    for v in report.violations:
        if v.rule_id in ("R8", "R12", "R13") and v.severity is Severity.BLOCKING:
            routes.add(Route.REJECT_OUT_OF_SCOPE)
        elif v.severity is Severity.BLOCKING:
            routes.add(Route.RETURN_TO_REQUESTER)
        elif v.rule_id == "R7":
            routes.add(Route.PLATFORMOPS_REVIEW)
        else:
            routes.add(Route.PLATFORM_REVIEW)
    return most_restrictive(routes)
