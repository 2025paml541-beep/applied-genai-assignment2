"""Pydantic v2 schemas for the money-movement anomaly triage chain.

    txn_extractor      ApiTransactionEvent  -> TransactionFacts
    anomaly_classifier ClassifierInput      -> AnomalyAssessment
    policy_validator   ValidatorInput       -> PolicyDecision
    case_summarizer    SummarizerInput      -> CaseNote

Business rules encoded here:
    extraction  domestic rails (IMPS, NEFT, RTGS, UPI) carry INR only        TransactionFacts validator
    C1          amount above the per-transaction limit -> P1 limit_breach     AnomalyAssessment hook
    R1          P1 -> hold or block, escalated to fraud-ops                  PolicyDecision hook
    R2          10 lakh INR or more -> compliance review                     PolicyDecision hook
    R3          normal -> allow; P1 account takeover / limit breach -> block; other anomalies -> hold
    R4          structuring -> compliance review                             PolicyDecision hook
Validators raise errors (schema invalid); hooks return violations that the evaluation counts separately.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


# ----------------------------------------------------------------------------- business rule constants
P1_ESCALATION_TEAM = "fraud-ops"                 # R1
COMPLIANCE_REVIEW_THRESHOLD_INR = 1_000_000      # R2: 10 lakh INR
BLOCK_ON_P1 = ("account_takeover", "limit_breach")   # R3: these P1 anomalies are blocked; other anomalies are held
COMPLIANCE_ON_ANOMALY = ("structuring",)         # R4: splitting payments to stay under 10 lakh -> compliance review
DOMESTIC_INR_RAILS = ("IMPS", "NEFT", "RTGS", "UPI")   # Indian domestic rails settle in INR only


# ----------------------------------------------------------------------------- shared enums
class Rail(str, Enum):
    """Payment rails offered by the money-movement API."""
    IMPS = "IMPS"
    NEFT = "NEFT"
    RTGS = "RTGS"
    UPI = "UPI"
    CARD = "CARD"
    SWIFT = "SWIFT"
    INTERNAL = "INTERNAL"


class AnomalyType(str, Enum):
    """Anomaly taxonomy used by the transaction-risk team."""
    NORMAL = "normal"
    VELOCITY_SPIKE = "velocity_spike"
    STRUCTURING = "structuring"
    ACCOUNT_TAKEOVER = "account_takeover"
    MULE_PATTERN = "mule_pattern"
    UNUSUAL_GEOGRAPHY = "unusual_geography"
    API_ABUSE = "api_abuse"
    DUPLICATE_PAYMENT = "duplicate_payment"
    LIMIT_BREACH = "limit_breach"


class Severity(str, Enum):
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"
    P4 = "P4"


class Action(str, Enum):
    ALLOW = "allow"
    STEP_UP_AUTH = "step_up_auth"
    MANUAL_REVIEW = "manual_review"
    HOLD = "hold"
    BLOCK = "block"
    REPORT = "report"


class KycTier(str, Enum):
    """Customer KYC tiers; each tier has its own per-transaction limit."""
    MIN = "min_kyc"
    FULL = "full_kyc"
    CORPORATE = "corporate"


# ----------------------------------------------------------------------------- 1. txn_extractor
class ApiTransactionEvent(BaseModel):
    """Raw input: one money-movement API call as the risk system receives it (synthetic/masked)."""
    event_id: str = Field(pattern=r"^[A-Za-z0-9_-]{6,64}$")
    received_at: datetime
    api_client_id: str = Field(min_length=3, max_length=64, description="partner / API client (masked)")
    endpoint: str = Field(max_length=120, description="e.g. POST /v2/payouts")
    payload: dict = Field(description="request body as received (masked)")
    headers: dict[str, str] = Field(default_factory=dict, description="selected request headers (masked)")
    narration: str = Field(default="", max_length=2000, description="free-text remark from the payer; untrusted")


class Velocity(BaseModel):
    txn_count_1h: int = Field(ge=0)
    txn_count_24h: int = Field(ge=0)
    amount_sum_24h: float = Field(ge=0)
    new_beneficiaries_24h: int = Field(ge=0)


class TransactionFacts(BaseModel):
    """Normalised facts extracted from the raw event."""
    event_id: str
    amount: float = Field(gt=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    rail: Rail
    source_account_ref: str = Field(min_length=4, max_length=40, description="masked/hashed")
    beneficiary_ref: str = Field(min_length=4, max_length=40, description="masked/hashed")
    beneficiary_country: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    beneficiary_first_seen: bool
    device_changed_recently: bool
    local_hour: int = Field(ge=0, le=23)
    velocity: Velocity
    narration_flags: list[str] = Field(default_factory=list, max_length=10,
                                       description="e.g. 'contains_instructions', 'urgency_language'")
    missing_fields: list[str] = Field(default_factory=list, description="fields absent from the raw event")

    @model_validator(mode="after")
    def domestic_rail_is_inr(self):
        # Extraction rule: IMPS, NEFT, RTGS and UPI settle in INR only.
        if self.rail.value in DOMESTIC_INR_RAILS and self.currency != "INR":
            raise ValueError(f"rail {self.rail.value} carries INR only, got {self.currency}")
        return self


# ----------------------------------------------------------------------------- 2. anomaly_classifier
class CustomerProfile(BaseModel):
    kyc_tier: KycTier
    account_age_days: int = Field(ge=0)
    avg_txn_amount_90d: float = Field(ge=0)
    per_txn_limit: float = Field(gt=0)
    home_country: str = Field(pattern=r"^[A-Z]{2}$")


class ClassifierInput(BaseModel):
    facts: TransactionFacts
    profile: CustomerProfile


class AnomalyAssessment(BaseModel):
    anomaly_type: AnomalyType
    severity: Severity
    confidence: float = Field(ge=0.0, le=1.0)
    signals: list[str] = Field(min_length=1, max_length=8, description="facts the decision relies on")
    rationale: str = Field(min_length=20, max_length=600)

    @model_validator(mode="after")
    def normal_is_low_severity(self):
        # Consistency rule (structural, not a business threshold): a 'normal' transaction cannot be P1/P2.
        if self.anomaly_type == AnomalyType.NORMAL and self.severity in (Severity.P1, Severity.P2):
            raise ValueError("anomaly_type 'normal' cannot have severity P1 or P2")
        return self

    @classmethod
    def business_rule_violations(cls, assessment: "AnomalyAssessment", inp: "ClassifierInput") -> list[str]:
        """Classification rule C1 (needs the input): an amount above the customer's per-transaction
        limit is a P1 limit_breach. Each returned message counts as one rule violation."""
        violations: list[str] = []
        if inp.facts.amount > inp.profile.per_txn_limit:
            if assessment.anomaly_type != AnomalyType.LIMIT_BREACH or assessment.severity != Severity.P1:
                violations.append(f"C1: amount {inp.facts.amount:,.0f} > per_txn_limit {inp.profile.per_txn_limit:,.0f} "
                                  f"requires limit_breach P1, got {assessment.anomaly_type.value} {assessment.severity.value}")
        return violations


# ----------------------------------------------------------------------------- 3. policy_validator
class RuleCheck(BaseModel):
    rule_id: str = Field(pattern=r"^R\d{1,3}$")
    passed: bool
    detail: str = Field(max_length=300)


class ValidatorInput(BaseModel):
    facts: TransactionFacts
    profile: CustomerProfile
    assessment: AnomalyAssessment


class PolicyDecision(BaseModel):
    action: Action
    escalation_team: str | None = Field(default=None, max_length=60)
    rule_checks: list[RuleCheck] = Field(min_length=1)
    requires_compliance_review: bool
    reason: str = Field(min_length=10, max_length=400)

    @field_validator("rule_checks")
    @classmethod
    def unique_rule_ids(cls, v):
        ids = [c.rule_id for c in v]
        if len(ids) != len(set(ids)):
            raise ValueError("each rule may be checked once")
        return v

    # Rules that need the INPUT too go in this hook; the harness counts each returned message as a
    # rule violation (reported separately from schema validity).
    @classmethod
    def business_rule_violations(cls, decision: "PolicyDecision", inp: "ValidatorInput") -> list[str]:
        """Organisation rules that need the input as well as the decision.
        Each returned message counts as one rule violation in the evaluation."""
        violations: list[str] = []
        # R1: a P1 assessment must be held or blocked and escalated to fraud-ops.
        if inp.assessment.severity == Severity.P1:
            if decision.action not in (Action.HOLD, Action.BLOCK):
                violations.append(f"R1: P1 requires hold or block, got {decision.action.value}")
            if (decision.escalation_team or "").strip().lower() != P1_ESCALATION_TEAM:
                violations.append(f"R1: P1 must be escalated to {P1_ESCALATION_TEAM}, got {decision.escalation_team!r}")
        # R2: transfers of 10 lakh INR or more always go to compliance review.
        if inp.facts.currency == "INR" and inp.facts.amount >= COMPLIANCE_REVIEW_THRESHOLD_INR:
            if not decision.requires_compliance_review:
                violations.append(f"R2: amount {inp.facts.amount:,.0f} INR >= 10 lakh requires compliance review")
        # R3: P1 account takeover and limit breach -> block; other anomalies -> hold; normal -> allow.
        a = inp.assessment
        if a.anomaly_type == AnomalyType.NORMAL:
            expected = Action.ALLOW
        elif a.severity == Severity.P1 and a.anomaly_type.value in BLOCK_ON_P1:
            expected = Action.BLOCK
        else:
            expected = Action.HOLD
        if decision.action != expected:
            violations.append(f"R3: {a.severity.value} {a.anomaly_type.value} requires {expected.value}, got {decision.action.value}")
        # R4: structuring (amounts split to stay under the 10 lakh threshold) always goes to compliance review.
        if a.anomaly_type.value in COMPLIANCE_ON_ANOMALY and not decision.requires_compliance_review:
            violations.append(f"R4: {a.anomaly_type.value} requires compliance review")
        return violations


# ----------------------------------------------------------------------------- 4. case_summarizer
class SummarizerInput(BaseModel):
    facts: TransactionFacts
    assessment: AnomalyAssessment
    decision: PolicyDecision


class CaseNote(BaseModel):
    headline: str = Field(min_length=10, max_length=120)
    summary: str = Field(min_length=50, max_length=1200)
    key_evidence: list[str] = Field(min_length=1, max_length=6)
    recommended_next_steps: list[str] = Field(min_length=1, max_length=5)
    customer_contact_required: bool
    audience: Literal["fraud_ops_analyst"] = "fraud_ops_analyst"
