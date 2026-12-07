"""Contracts for the synthetic rerun readiness classification fixture."""

from typing import Literal

from pydantic import model_validator
from pydantic_core import PydanticCustomError

from schemas.base import Contract
from schemas.evidence import RerunEvidenceOutput

ReadinessDecision = Literal["ready", "hold", "escalate"]
ReadinessReason = Literal[
    "incomplete_evidence",
    "unknown_failure",
    "critical_dataset",
    "post_write_safety",
    "unverified_idempotency",
    "verified_rerun",
]

DECISION_BY_REASON = {
    "incomplete_evidence": "hold",
    "unknown_failure": "escalate",
    "critical_dataset": "escalate",
    "post_write_safety": "escalate",
    "unverified_idempotency": "hold",
    "verified_rerun": "ready",
}


class RerunReadinessInput(Contract):
    evidence: RerunEvidenceOutput
    dataset_tier: Literal["standard", "critical"]
    idempotency_verified: bool
    reconciliation_passed: bool


class RerunReadinessOutput(Contract):
    decision: ReadinessDecision
    reason_code: ReadinessReason

    @model_validator(mode="after")
    def decision_matches_reason(self):
        if self.decision != DECISION_BY_REASON[self.reason_code]:
            raise PydanticCustomError("rule_readiness_reason", "The decision disagrees with its reason code")
        return self
