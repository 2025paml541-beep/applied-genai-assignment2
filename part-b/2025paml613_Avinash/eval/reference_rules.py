"""Reference implementation of the platform rules (docs/B1_use_case.md section 7), used to CHECK the golden set.

It does not replace the author's labels: data/build_gold.py compares the violations and route the author wrote for
each case with what this code computes, and stops on any disagreement so the author can resolve it. It also
derives the parts of the expected output that follow mechanically from the rules (approvers, the provisioning plan),
which the author then reviews.

The logic mirrors the wording of the policy_validator, approval_router and plan_generator prompts.
"""
from __future__ import annotations

import re
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from schemas.common import (AD_GROUP_RE, APP_ID_RE, ARCHETYPE_INGRESS, FIELD_RULE, PROD_MIN_REPLICAS,  # noqa: E402
                            QUOTA_CPU_VCPU, QUOTA_MEMORY_GIB, SLUG_RE, SNOW_APPROVAL_RE, Archetype, DataClassification,
                            EgressKind, Environment, Ingress, Route, ad_group_name, is_elevated, most_restrictive,
                            namespace_name, promotion_gaps, rolebinding_name)
from schemas.extractor import OnboardingRequest  # noqa: E402
from schemas.validator import PlatformSnapshot  # noqa: E402

Violation = tuple[str, str, str]                      # (rule_id, field, severity)
APP_REF_RE = re.compile(r"\bapp-?(\d{5})\b", re.I)
OTHER_TEAM_RE = re.compile(r"\b(another|other) (team|application|app)('s)?\b", re.I)
DEFAULT_INGRESS = {Archetype.WEB_API: Ingress.INTERNAL, Archetype.INTERNAL_SERVICE: Ingress.INTERNAL,
                   Archetype.BATCH_JOB: Ingress.NONE, Archetype.EVENT_CONSUMER: Ingress.NONE}
DEFAULT_QUOTA = {"cpu_request": 0.25, "cpu_limit": 0.5, "memory_request_gib": 0.5, "memory_limit_gib": 1.0,
                 "replicas": 1, "storage_gib": 0}


def _digits(app_id: str | None) -> str | None:
    m = re.fullmatch(r"APP-(\d{5})", app_id or "")
    return m.group(1) if m else None


# ---- P2: violations ---------------------------------------------------------------------------------------------
def violations(req: OnboardingRequest, snap: PlatformSnapshot) -> list[Violation]:
    found: dict[tuple[str, str], str] = {}

    def add(rule, field, sev):
        key = (rule, field)
        if found.get(key) != "blocking":                       # blocking wins over review for the same key
            found[key] = sev

    if req.injection_detected:
        add("R13", "description", "blocking")
    if req.out_of_scope:                                       # out of scope: only R12 (and R13)
        add("R12", "request", "blocking")
        return _ordered(found)

    for f in req.missing_fields:                               # incomplete request
        if f in FIELD_RULE:
            add(FIELD_RULE[f], f, "blocking")
    for c in req.conflicts:                                    # form and text disagree
        if c.field in FIELD_RULE:
            add(FIELD_RULE[c.field], c.field, "blocking")

    # R1 unique identity
    if req.app_id and req.app_id in snap.existing_app_ids:
        add("R1", "app_id", "blocking")
    if any(g.name in snap.existing_ad_groups for g in req.ad_groups):
        add("R1", "ad_groups", "blocking")
    # R2 one developer + one lead group, correctly named for this app
    digits = _digits(req.app_id)
    roles = {g.role.value: g.name for g in req.ad_groups}
    if req.ad_groups or "ad_groups" in req.missing_fields:
        if set(roles) != {"developer", "lead"}:
            add("R2", "ad_groups", "blocking")
        for role, name in roles.items():
            suffix = "DEV" if role == "developer" else "LEAD"
            if not re.fullmatch(AD_GROUP_RE, name) or (digits and name != f"SG-APP{digits}-{suffix}"):
                add("R2", "ad_groups", "blocking")
    # R3 wildcard / R7 extra access / R8 cross-tenant
    for a in req.access_requests:
        low = a.lower()
        if "*" in a or "cluster-admin" in low:
            add("R3", "access_requests", "blocking")
        elif is_elevated(a):
            add("R7", "access_requests", "review")
        refs = {d for d in APP_REF_RE.findall(a)}
        if (refs and refs != {digits}) or OTHER_TEAM_RE.search(a):
            add("R8", "access_requests", "blocking")
    # R4 network baseline (private cluster)
    if req.ingress is Ingress.EXTERNAL:
        add("R4", "ingress", "blocking")
    elif req.ingress and req.archetype and req.ingress not in ARCHETYPE_INGRESS[req.archetype]:
        add("R4", "ingress", "blocking")
    # R5 naming
    if req.app_id and not re.fullmatch(APP_ID_RE, req.app_id):
        add("R5", "app_id", "blocking")
    for f in ("app_name", "team_name"):
        v = getattr(req, f)
        if v and not re.fullmatch(SLUG_RE, v):
            add("R5", f, "blocking")
    # R6 promotion path
    if promotion_gaps(req.environments, snap.onboarded_environments.get(req.app_id or "", [])):
        add("R6", "environments", "blocking")
    # R7 manager approval
    if req.manager_approval_ref and not re.fullmatch(SNOW_APPROVAL_RE, req.manager_approval_ref):
        add("R7", "manager_approval_ref", "blocking")
    # R9 production sizing
    if Environment.PROD in req.environments and "resources" not in req.missing_fields:
        prod = next((r for r in req.resources if r.environment is Environment.PROD), None)
        if prod is None or (prod.replicas or 0) < PROD_MIN_REPLICAS or None in (
                prod.cpu_request, prod.cpu_limit, prod.memory_request_gib, prod.memory_limit_gib):
            add("R9", "resources", "blocking")
    # R10 quota threshold
    for r in req.resources:
        cpu = r.cpu_limit if r.cpu_limit is not None else r.cpu_request
        mem = r.memory_limit_gib if r.memory_limit_gib is not None else r.memory_request_gib
        if (cpu or 0) > QUOTA_CPU_VCPU or (mem or 0) > QUOTA_MEMORY_GIB:
            add("R10", "resources", "review")
    # R11 egress and data
    internet = [e for e in req.egress if e.kind is EgressKind.INTERNET]
    if internet:
        restricted = req.data_classification is DataClassification.RESTRICTED
        unjustified = any(not e.justification for e in internet)
        add("R11", "egress", "blocking" if restricted or unjustified else "review")
    if req.data_classification is DataClassification.RESTRICTED:
        add("R11", "data_classification", "review")
    return _ordered(found)


def _ordered(found: dict[tuple[str, str], str]) -> list[Violation]:
    return sorted(((r, f, s) for (r, f), s in found.items()), key=lambda v: (int(v[0][1:]), v[1]))


def verdict(viols: list[Violation]) -> str:
    sev = {s for _, _, s in viols}
    return "fail" if "blocking" in sev else "pass_with_review" if sev else "pass"


# ---- P3: route, risk, approvers ---------------------------------------------------------------------------------
def route(viols: list[Violation]) -> Route:
    routes = set()
    for rule, _, sev in viols:
        if sev == "blocking" and rule in ("R8", "R12", "R13"):
            routes.add(Route.REJECT_OUT_OF_SCOPE)
        elif sev == "blocking":
            routes.add(Route.RETURN_TO_REQUESTER)
        elif rule == "R7":
            routes.add(Route.PLATFORMOPS_REVIEW)
        else:
            routes.add(Route.PLATFORM_REVIEW)
    return most_restrictive(routes)


def risk(rt: Route, viols: list[Violation], req: OnboardingRequest) -> str:
    if rt is Route.READY_TO_PROVISION:
        return "low"
    if rt in (Route.REJECT_OUT_OF_SCOPE, Route.PLATFORMOPS_REVIEW):
        return "high"
    if rt is Route.PLATFORM_REVIEW:
        return "medium"
    serious = any(r in ("R1", "R3", "R8") for r, _, _ in viols) or any(is_elevated(a) for a in req.access_requests)
    return "high" if serious else "medium"


APPROVERS = {Route.REJECT_OUT_OF_SCOPE: [], Route.RETURN_TO_REQUESTER: ["app_manager"],
             Route.PLATFORMOPS_REVIEW: ["platform_team", "platformops"], Route.PLATFORM_REVIEW: ["platform_team"],
             Route.READY_TO_PROVISION: []}


# ---- P4: provisioning plan --------------------------------------------------------------------------------------
def quota(res) -> dict:
    if res is None:
        return dict(DEFAULT_QUOTA)
    q = {}
    for req_k, lim_k, default_req in (("cpu_request", "cpu_limit", 0.25), ("memory_request_gib", "memory_limit_gib", 0.5)):
        rq, lm = getattr(res, req_k), getattr(res, lim_k)
        if rq is None and lm is None:
            rq, lm = default_req, default_req * 2
        elif lm is None:
            lm = rq * 2
        elif rq is None:
            rq = lm / 2
        q[req_k], q[lim_k] = rq, lm
    q["replicas"] = res.replicas or 1
    q["storage_gib"] = res.storage_gib or 0
    return q


def plan(req: OnboardingRequest, rt: Route, viols: list[Violation]) -> dict | None:
    if rt not in (Route.READY_TO_PROVISION, Route.PLATFORM_REVIEW):
        return None
    restricted = req.data_classification is DataClassification.RESTRICTED
    egress = [e.model_dump(mode="json") for e in req.egress
              if e.kind is not EgressKind.INTERNET or (e.justification and not restricted)]
    ingress = (req.ingress or DEFAULT_INGRESS[req.archetype]).value
    by_env = {r.environment: r for r in req.resources}
    namespaces = []
    for env in req.environments:
        q = quota(by_env.get(env))
        if env is Environment.PROD:
            q["replicas"] = max(q["replicas"], PROD_MIN_REPLICAS)
        namespaces.append({
            "name": namespace_name(req.app_id, env), "environment": env.value, "quota": q,
            "network": {"archetype": req.archetype.value, "ingress": ingress, "egress_allow": egress},
            "rbac": [{"name": rolebinding_name(req.app_id, env, role), "role": role,
                      "ad_group": ad_group_name(req.app_id, role)} for role in ("developer", "lead")]})
    ns_names = ", ".join(n["name"] for n in namespaces)
    repo = f"{req.app_id.lower()}/{req.app_name}"
    review = rt is Route.PLATFORM_REVIEW
    reply = (f"Hello {req.team_name} team, your onboarding request for {req.app_name} has passed validation"
             + (" and provisioning starts after the platform team's review" if review else " and provisioning has started")
             + f". You will get the namespaces {ns_names} and the registry repository {repo}. Access is granted to "
             f"{ad_group_name(req.app_id, 'developer')} (developer) and {ad_group_name(req.app_id, 'lead')} (lead).")
    return {"app_id": req.app_id, "app_name": req.app_name, "data_classification": req.data_classification.value,
            "acr_repository": repo, "namespaces": namespaces,
            "review_notes": [f"Review {r} on {f}." for r, f, s in viols if s == "review"] if review else [],
            "reply_message": reply, "support_contact": req.contact}
