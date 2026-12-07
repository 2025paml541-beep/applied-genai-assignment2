"""Contracts for the synthetic operator handoff ticket."""

from typing import Literal

from pydantic import Field, model_validator
from pydantic_core import PydanticCustomError

from schemas.approval import ApprovalId, ApprovalResult, RunId
from schemas.base import Contract

Queue = Literal["release_ops", "batch_support", "duty_manager"]
NextStep = Literal["confirm_live_controls", "collect_prerequisites", "review_exception"]

ROUTES = {
    "authorized": ("release_ops", "confirm_live_controls"),
    "hold": ("batch_support", "collect_prerequisites"),
    "escalate": ("duty_manager", "review_exception"),
}


class HandoffInput(Contract):
    run_id: RunId
    approval: ApprovalResult
    reason_context: str | None = Field(default=None, max_length=2000)


class HandoffResult(Contract):
    run_id: RunId
    status: Literal["authorized", "hold", "escalate"]
    receiving_queue: Queue
    next_step: NextStep
    approval_ref: ApprovalId | None

    @model_validator(mode="after")
    def require_consistent_route(self):
        if (self.receiving_queue, self.next_step) != ROUTES[self.status]:
            raise PydanticCustomError("rule_handoff_route", "Queue and next step must agree with the status")
        if (self.approval_ref is not None) != (self.status == "authorized"):
            raise PydanticCustomError("rule_handoff_reference", "An approval reference requires authorized status")
        return self
