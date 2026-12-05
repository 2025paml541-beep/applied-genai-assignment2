"""Checks that business rules R1-R4 in schemas/payments.py behave as intended.

    python tests/test_rules.py
"""
import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from schemas.payments import (AnomalyAssessment, CustomerProfile, PolicyDecision, RuleCheck, TransactionFacts,
                              ValidatorInput, Velocity)


def make_input(amount=49_900, severity="P3", currency="INR", anomaly=None):
    facts = TransactionFacts(event_id="evt_test01", amount=amount, currency=currency, rail="IMPS" if currency == "INR" else "SWIFT",
                             source_account_ref="acct_1", beneficiary_ref="ben_1", beneficiary_country="IN",
                             beneficiary_first_seen=False, device_changed_recently=False, local_hour=11,
                             velocity=Velocity(txn_count_1h=1, txn_count_24h=2, amount_sum_24h=amount,
                                               new_beneficiaries_24h=0))
    profile = CustomerProfile(kyc_tier="full_kyc", account_age_days=400, avg_txn_amount_90d=20_000,
                              per_txn_limit=2_000_000, home_country="IN")
    anomaly = anomaly or ("velocity_spike" if severity != "P4" else "normal")
    assessment = AnomalyAssessment(anomaly_type=anomaly, severity=severity,
                                   confidence=0.8, signals=["test"], rationale="test rationale for the rule checks")
    return ValidatorInput(facts=facts, profile=profile, assessment=assessment)


def decision(action="allow", team=None, compliance=False):
    return PolicyDecision(action=action, escalation_team=team, requires_compliance_review=compliance,
                          rule_checks=[RuleCheck(rule_id="R1", passed=True, detail="-")], reason="test decision")


V = PolicyDecision.business_rule_violations
cases = [
    # R1 (+R3: velocity_spike P1 -> hold)
    ("P1 velocity held, fraud-ops", V(decision("hold", "fraud-ops"), make_input(severity="P1")), 0),
    ("P1 velocity blocked (R3 wants hold)", V(decision("block", "fraud-ops"), make_input(severity="P1")), 1),
    ("P1 velocity held, Fraud-Ops (case-insensitive)", V(decision("hold", "Fraud-Ops"), make_input(severity="P1")), 0),
    ("P1 velocity allowed (R1 + R3)", V(decision("allow", "fraud-ops"), make_input(severity="P1")), 2),
    ("P1 velocity held, wrong team", V(decision("hold", "payments-ops"), make_input(severity="P1")), 1),
    # R2 (P3 velocity_spike -> hold under R3)
    ("exactly 10 lakh, review set", V(decision("hold", compliance=True), make_input(amount=1_000_000)), 0),
    ("exactly 10 lakh, no review", V(decision("hold"), make_input(amount=1_000_000)), 1),
    ("9,99,999 no review", V(decision("hold"), make_input(amount=999_999)), 0),
    ("10 lakh USD (R2 is INR-only)", V(decision("hold"), make_input(amount=1_000_000, currency="USD")), 0),
    # R3
    ("P1 account takeover blocked", V(decision("block", "fraud-ops"), make_input(severity="P1", anomaly="account_takeover")), 0),
    ("P1 account takeover held", V(decision("hold", "fraud-ops"), make_input(severity="P1", anomaly="account_takeover")), 1),
    ("P1 limit breach 25 lakh blocked + review", V(decision("block", "fraud-ops", True), make_input(2_500_000, "P1", anomaly="limit_breach")), 0),
    ("P1 limit breach 15 lakh blocked, no review (R2)", V(decision("block", "fraud-ops"), make_input(1_500_000, "P1", anomaly="limit_breach")), 1),
    ("P2 structuring held + review", V(decision("hold", compliance=True), make_input(severity="P2", anomaly="structuring")), 0),
    ("P2 structuring manual review + review", V(decision("manual_review", compliance=True), make_input(severity="P2", anomaly="structuring")), 1),
    # R4
    ("P2 structuring 9,90,000 held, no review", V(decision("hold"), make_input(990_000, "P2", anomaly="structuring")), 1),
    ("P2 velocity 9,90,000 held, no review (R4 is structuring only)", V(decision("hold"), make_input(990_000, "P2")), 0),
    ("normal P4 allowed", V(decision("allow"), make_input(severity="P4")), 0),
    ("normal P4 held", V(decision("hold"), make_input(severity="P4")), 1),
]
bad = 0
for name, got, want in cases:
    ok = len(got) == want
    bad += not ok
    print(("ok   " if ok else "FAIL ") + f"{name}: {len(got)} violation(s) {got if got else ''}")
sys.exit(1 if bad else 0)
