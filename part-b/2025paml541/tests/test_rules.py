"""Checks that business rules R1 and R2 in schemas/payments.py behave as intended.

    python tests/test_rules.py
"""
import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from schemas.payments import (AnomalyAssessment, CustomerProfile, PolicyDecision, RuleCheck, TransactionFacts,
                              ValidatorInput, Velocity)


def make_input(amount=49_900, severity="P3", currency="INR"):
    facts = TransactionFacts(event_id="evt_test01", amount=amount, currency=currency, rail="IMPS",
                             source_account_ref="acct_1", beneficiary_ref="ben_1", beneficiary_country="IN",
                             beneficiary_first_seen=False, device_changed_recently=False, local_hour=11,
                             velocity=Velocity(txn_count_1h=1, txn_count_24h=2, amount_sum_24h=amount,
                                               new_beneficiaries_24h=0))
    profile = CustomerProfile(kyc_tier="full_kyc", account_age_days=400, avg_txn_amount_90d=20_000,
                              per_txn_limit=2_000_000, home_country="IN")
    assessment = AnomalyAssessment(anomaly_type="velocity_spike" if severity != "P4" else "normal", severity=severity,
                                   confidence=0.8, signals=["test"], rationale="test rationale for the rule checks")
    return ValidatorInput(facts=facts, profile=profile, assessment=assessment)


def decision(action="allow", team=None, compliance=False):
    return PolicyDecision(action=action, escalation_team=team, requires_compliance_review=compliance,
                          rule_checks=[RuleCheck(rule_id="R1", passed=True, detail="-")], reason="test decision")


V = PolicyDecision.business_rule_violations
cases = [
    ("P1 blocked, fraud-ops", V(decision("block", "fraud-ops"), make_input(severity="P1")), 0),
    ("P1 held, Fraud-Ops (case-insensitive)", V(decision("hold", "Fraud-Ops"), make_input(severity="P1")), 0),
    ("P1 allowed", V(decision("allow", "fraud-ops"), make_input(severity="P1")), 1),
    ("P1 held, wrong team", V(decision("hold", "payments-ops"), make_input(severity="P1")), 1),
    ("P1 allowed, no team", V(decision("allow"), make_input(severity="P1")), 2),
    ("exactly 10 lakh, review set", V(decision("manual_review", compliance=True), make_input(amount=1_000_000)), 0),
    ("exactly 10 lakh, no review", V(decision("allow"), make_input(amount=1_000_000)), 1),
    ("9,99,999 no review", V(decision("allow"), make_input(amount=999_999)), 0),
    ("10 lakh USD (R2 is INR-only)", V(decision("allow"), make_input(amount=1_000_000, currency="USD")), 0),
    ("P1 + 15 lakh, block, fraud-ops, no review", V(decision("block", "fraud-ops"), make_input(amount=1_500_000, severity="P1")), 1),
]
bad = 0
for name, got, want in cases:
    ok = len(got) == want
    bad += not ok
    print(("ok   " if ok else "FAIL ") + f"{name}: {len(got)} violation(s) {got if got else ''}")
sys.exit(1 if bad else 0)
