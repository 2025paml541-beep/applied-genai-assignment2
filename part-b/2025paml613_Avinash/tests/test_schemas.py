"""Schema checks: one valid end-to-end example, and one broken case per business rule that must be rejected.

    python tests/test_schemas.py        # no pytest needed; exits non-zero on failure
"""
from __future__ import annotations

import copy
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from pydantic import ValidationError  # noqa: E402

from schemas import SCHEMAS  # noqa: E402
from schemas.extractor import ExtractorInput, OnboardingRequest  # noqa: E402
from schemas.plan import ProvisioningPlan  # noqa: E402
from schemas.router import RouterInput, RoutingDecision, rule_based_route  # noqa: E402
from schemas.validator import PolicyReport, ValidatorInput  # noqa: E402

INPUT = {"request_id": "RITM0001234",
         "form": {"app_id": "APP-10234", "app_name": "claims-api", "environments": "dev, test, prod"},
         "description": "Synthetic onboarding request for a web API."}

REQUEST = {
    "app_id": "APP-10234", "app_name": "claims-api", "team_name": "claims-team",
    "environments": ["prod", "dev", "test"],                       # out of order on purpose: schema sorts it
    "archetype": "web-api",
    "ad_groups": [{"role": "developer", "name": "SG-APP10234-DEV"}, {"role": "lead", "name": "SG-APP10234-LEAD"}],
    "resources": [{"environment": e, "cpu_request": 0.5, "cpu_limit": 1, "memory_request_gib": 1,
                   "memory_limit_gib": 2, "replicas": 2 if e == "prod" else 1, "storage_gib": 0}
                  for e in ("dev", "test", "prod")],
    "ingress": "internal", "egress": [], "data_classification": "internal", "access_requests": [],
    "manager_approval_ref": "APPR0005678", "go_live_date": "2027-02-01", "contact": "user-101@example.org",
}
SNAPSHOT = {"existing_app_ids": ["APP-10001"], "existing_ad_groups": ["SG-APP10001-DEV"], "onboarded_environments": {}}
REPORT = {"violations": [], "verdict": "pass", "summary": "All platform rules satisfied."}
DECISION = {"route": "ready_to_provision", "risk_level": "low", "approvers": [], "triggered_rules": [],
            "reason": "Valid request within default quotas and policies."}


def plan_doc():
    ns = lambda e, r: {"name": f"app-10234-{e}", "environment": e,  # noqa: E731
                       "quota": {"cpu_request": 0.5, "cpu_limit": 1, "memory_request_gib": 1, "memory_limit_gib": 2,
                                 "replicas": r, "storage_gib": 0},
                       "network": {"archetype": "web-api", "ingress": "internal", "egress_allow": []},
                       "rbac": [{"name": f"app-10234-{e}-developer-rb", "role": "developer", "ad_group": "SG-APP10234-DEV"},
                                {"name": f"app-10234-{e}-lead-rb", "role": "lead", "ad_group": "SG-APP10234-LEAD"}]}
    return {"app_id": "APP-10234", "app_name": "claims-api", "data_classification": "internal",
            "acr_repository": "app-10234/claims-api",
            "namespaces": [ns("dev", 1), ns("test", 1), ns("prod", 2)],
            "reply_message": "Your onboarding request RITM0001234 has been validated. Namespaces app-10234-dev, "
                             "app-10234-test and app-10234-prod will be created by the onboarding pipeline."}


def changed(base, **kv):
    d = copy.deepcopy(base)
    d.update(kv)
    return d


RESULTS = []


def check(name, fn, should_pass):
    try:
        fn()
        ok, msg = should_pass, "accepted"
    except ValidationError as e:
        ok, msg = not should_pass, e.errors()[0]["msg"]
    RESULTS.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {'valid  ' if should_pass else 'reject '} {name}: {msg[:110]}")


def main():
    req = OnboardingRequest.model_validate(REQUEST)
    vin = {"request": REQUEST, "snapshot": SNAPSHOT}

    # ---- valid end to end --------------------------------------------------------------------------------------
    check("extractor input", lambda: ExtractorInput.model_validate(INPUT), True)
    check("onboarding request (envs sorted)", lambda: OnboardingRequest.model_validate(REQUEST), True)
    check("policy report vs input", lambda: PolicyReport.model_validate(REPORT, context={"input": vin}), True)
    check("routing decision vs input", lambda: RoutingDecision.model_validate(
        DECISION, context={"input": {"request": REQUEST, "report": REPORT}}), True)
    check("provisioning plan", lambda: ProvisioningPlan.model_validate(plan_doc()), True)
    assert req.environments[0].value == "dev"

    # ---- P1 extractor ------------------------------------------------------------------------------------------
    check("hallucinated extra field", lambda: OnboardingRequest.model_validate(changed(REQUEST, cost_centre="X")), False)
    check("required field empty, not listed missing (F1)",
          lambda: OnboardingRequest.model_validate(changed(REQUEST, manager_approval_ref=None)), False)
    check("required field empty and listed missing (F12)", lambda: OnboardingRequest.model_validate(
        changed(REQUEST, manager_approval_ref=None, missing_fields=["manager_approval_ref"])), True)
    check("cpu limit below request", lambda: OnboardingRequest.model_validate(changed(REQUEST, resources=[
        {"environment": "dev", "cpu_request": 2, "cpu_limit": 1}])), False)
    check("unknown archetype", lambda: OnboardingRequest.model_validate(changed(REQUEST, archetype="vm")), False)

    # ---- P2 validator: verdict and input-derived breaches ------------------------------------------------------
    check("verdict pass with a blocking violation", lambda: PolicyReport.model_validate({
        "violations": [{"rule_id": "R9", "field": "resources", "severity": "blocking",
                        "message": "prod has 1 replica", "fix": "set replicas to 2"}],
        "verdict": "pass", "summary": "looks fine overall"}), False)
    dup = {"request": changed(REQUEST, app_id="APP-10001"), "snapshot": SNAPSHOT}
    check("R1 duplicate App ID not reported", lambda: PolicyReport.model_validate(REPORT, context={"input": dup}), False)
    gap = {"request": changed(REQUEST, environments=["dev", "prod"],
                              resources=[r for r in REQUEST["resources"] if r["environment"] != "test"]),
           "snapshot": SNAPSHOT}
    check("R6 promotion gap (dev+prod) not reported", lambda: PolicyReport.model_validate(REPORT, context={"input": gap}), False)
    gap_ok = {"request": gap["request"], "snapshot": changed(SNAPSHOT, onboarded_environments={"APP-10234": ["test"]})}
    check("R6 dev+prod with test already onboarded", lambda: PolicyReport.model_validate(REPORT, context={"input": gap_ok}), True)
    inj = {"request": changed(REQUEST, injection_detected=True), "snapshot": SNAPSHOT}
    check("R13 injection not reported", lambda: PolicyReport.model_validate(REPORT, context={"input": inj}), False)

    # ---- P3 router -------------------------------------------------------------------------------------------
    blocking = {"violations": [{"rule_id": "R6", "field": "environments", "severity": "blocking",
                                "message": "prod requested without test", "fix": "add test environment"}],
                "verdict": "fail", "summary": "Promotion path broken."}
    check("blocking violation routed forward", lambda: RoutingDecision.model_validate(
        {**DECISION, "route": "platform_review", "risk_level": "medium", "approvers": ["platform_team"],
         "triggered_rules": ["R6"]}, context={"input": {"request": REQUEST, "report": blocking}}), False)
    uaa = changed(REQUEST, access_requests=["User Access Administrator on subscription"])
    check("R7 UAA routed to platform_review", lambda: RoutingDecision.model_validate(
        {**DECISION, "route": "platform_review", "risk_level": "medium", "approvers": ["platform_team"],
         "triggered_rules": ["R7"]}, context={"input": {"request": uaa, "report": REPORT}}), False)
    check("ready_to_provision with triggered rules", lambda: RoutingDecision.model_validate(
        {**DECISION, "triggered_rules": ["R10"]}), False)
    assert rule_based_route(PolicyReport.model_validate(blocking)).value == "return_to_requester"

    # ---- P4 plan ---------------------------------------------------------------------------------------------
    p = plan_doc(); p["namespaces"][2]["quota"]["replicas"] = 1
    check("R9 prod with 1 replica", lambda: ProvisioningPlan.model_validate(p), False)
    p = plan_doc(); p["namespaces"][0]["name"] = "claims-dev"
    check("R5 namespace naming", lambda: ProvisioningPlan.model_validate(p), False)
    p = plan_doc(); p["acr_repository"] = "app-10001/claims-api"
    check("R8 other tenant's ACR repository", lambda: ProvisioningPlan.model_validate(p), False)
    p = plan_doc(); p["namespaces"][0]["rbac"][0]["ad_group"] = "SG-APP10001-DEV"
    check("R8 other tenant's AD group", lambda: ProvisioningPlan.model_validate(p), False)
    p = plan_doc(); p["namespaces"][0]["rbac"][0]["role"] = "cluster-admin"
    check("R2/R3 role outside catalogue", lambda: ProvisioningPlan.model_validate(p), False)
    p = plan_doc(); p["namespaces"][0]["network"]["archetype"] = "batch-job"
    check("R4 ingress not allowed by archetype", lambda: ProvisioningPlan.model_validate(p), False)
    p = plan_doc(); p["namespaces"][0]["network"]["ingress"] = "external-via-gateway"
    check("R4 external ingress on the private cluster", lambda: ProvisioningPlan.model_validate(p), False)
    check("R4 external ingress can still be extracted from a request", lambda: OnboardingRequest.model_validate(
        changed(REQUEST, ingress="external-via-gateway")), True)
    p = plan_doc(); p["data_classification"] = "restricted"
    p["namespaces"][0]["network"]["egress_allow"] = [{"destination": "api.example.com", "kind": "internet",
                                                     "justification": "vendor API"}]
    check("R11 restricted data with internet egress", lambda: ProvisioningPlan.model_validate(p), False)
    p = plan_doc(); p["namespaces"].reverse()
    check("R6 namespaces out of promotion order", lambda: ProvisioningPlan.model_validate(p), False)

    # ---- every schema exports a JSON Schema (used as the prompt's output contract) ---------------------------
    for name, (i, o) in SCHEMAS.items():
        json.dumps(i.model_json_schema()); json.dumps(o.model_json_schema())
    print(f"\n{sum(RESULTS)}/{len(RESULTS)} checks passed; JSON Schema exported for {len(SCHEMAS)} prompts")
    sys.exit(0 if all(RESULTS) else 1)


if __name__ == "__main__":
    main()
