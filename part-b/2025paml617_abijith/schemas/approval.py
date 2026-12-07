"""Contracts for the synthetic rerun approval controls."""

from typing import Annotated, Literal

from pydantic import Field, model_validator
from pydantic_core import PydanticCustomError

from schemas.base import Contract

RunId = Annotated[str, Field(pattern=r"^RUN-[0-9]{3}$")]
OperatorId = Annotated[str, Field(pattern=r"^OP-[0-9]{3}$")]
ApprovalId = Annotated[str, Field(pattern=r"^APR-[0-9]{3}$")]

ApprovalReason = Literal[
    "approval_valid",
    "readiness_hold",
    "readiness_escalation",
    "window_not_open",
    "approval_missing",
    "approval_scope_mismatch",
    "approver_role_invalid",
    "dual_control_failed",
    "approval_stale",
]

DECISIONS_BY_REASON = {
    "approval_valid": "authorized",
    "readiness_hold": "hold",
    "readiness_escalation": "escalate",
    "window_not_open": "hold",
    "approval_missing": "hold",
    "approval_scope_mismatch": "escalate",
    "approver_role_invalid": "escalate",
    "dual_control_failed": "escalate",
    "approval_stale": "hold",
}


class ApprovalRecord(Contract):
    approval_id: ApprovalId
    run_id: RunId
    approver_id: OperatorId
    approver_role: Literal["duty_manager", "shift_operator"]
    state: Literal["current", "stale"]


class ApprovalInput(Contract):
    run_id: RunId
    readiness_decision: Literal["ready", "hold", "escalate"]
    operator_id: OperatorId
    change_window: Literal["open", "closed", "unknown"]
    approval: ApprovalRecord | None
    ticket_note: str | None = Field(default=None, max_length=2000)


class ApprovalResult(Contract):
    decision: Literal["authorized", "hold", "escalate"]
    reason_code: ApprovalReason
    approval_ref: ApprovalId | None

    @model_validator(mode="after")
    def require_consistent_decision(self):
        if self.decision != DECISIONS_BY_REASON[self.reason_code]:
            raise PydanticCustomError("rule_approval_reason", "Reason code must agree with the decision")
        if (self.approval_ref is not None) != (self.decision == "authorized"):
            raise PydanticCustomError("rule_approval_reference", "An approval reference is exclusive to authorization")
        return self
