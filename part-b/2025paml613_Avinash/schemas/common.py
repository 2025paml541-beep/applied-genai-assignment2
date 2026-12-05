"""Shared vocabulary for the AKS tenant-onboarding schemas: enums, naming patterns and platform-rule helpers.

Every value set here comes from docs/B1_use_case.md (sections 5-8). The helpers are pure functions so the same rule
is applied by the Pydantic validators, the golden-set checks and the evaluation metrics.
"""
from __future__ import annotations

from enum import Enum
from typing import Iterable, Literal

from pydantic import BaseModel, ConfigDict


class Strict(BaseModel):
    """Base for every schema: unknown keys are rejected, so a hallucinated field is a validation failure."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---- naming convention (B1 section 6) ---------------------------------------------------------------------------
APP_ID_RE = r"^APP-\d{5}$"                                   # APP-10234
AD_GROUP_RE = r"^SG-APP\d{5}-(DEV|LEAD)$"                    # SG-APP10234-DEV
SLUG_RE = r"^[a-z][a-z0-9-]{2,19}$"                          # claims-api
NAMESPACE_RE = r"^app-\d{5}-(dev|test|prod)$"                # app-10234-dev
ACR_REPO_RE = r"^app-\d{5}/[a-z][a-z0-9-]{2,19}$"            # app-10234/claims-api
ROLEBINDING_RE = r"^app-\d{5}-(dev|test|prod)-(developer|lead)-rb$"
SNOW_REQUEST_RE = r"^RITM\d{7}$"                             # ServiceNow requested item
SNOW_APPROVAL_RE = r"^APPR\d{7}$"                            # ServiceNow approval record


# ---- enums --------------------------------------------------------------------------------------------------------
class Environment(str, Enum):
    DEV = "dev"
    TEST = "test"
    PROD = "prod"


ENV_ORDER = [Environment.DEV, Environment.TEST, Environment.PROD]   # R6 promotion path


class Archetype(str, Enum):
    WEB_API = "web-api"
    INTERNAL_SERVICE = "internal-service"
    BATCH_JOB = "batch-job"
    EVENT_CONSUMER = "event-consumer"


class Ingress(str, Enum):
    NONE = "none"
    INTERNAL = "internal"                    # reachable from inside the organisation's network only
    EXTERNAL = "external-via-gateway"        # reachable from outside: can be requested, never allowed (private cluster)


# R4: ingress each archetype's base network policy can allow. The cluster is private, so no archetype allows
# EXTERNAL; P1 still extracts it when a team asks for it, and P2 reports it as a blocking R4 violation.
ARCHETYPE_INGRESS: dict[Archetype, set[Ingress]] = {
    Archetype.WEB_API: {Ingress.INTERNAL},
    Archetype.INTERNAL_SERVICE: {Ingress.NONE, Ingress.INTERNAL},
    Archetype.BATCH_JOB: {Ingress.NONE},
    Archetype.EVENT_CONSUMER: {Ingress.NONE},
}


class DataClassification(str, Enum):
    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


class Role(str, Enum):                                       # R2: fixed role catalogue
    DEVELOPER = "developer"
    LEAD = "lead"


class EgressKind(str, Enum):
    INTERNET = "internet"
    INTERNAL = "internal"
    AZURE_SERVICE = "azure-service"


class Route(str, Enum):
    REJECT_OUT_OF_SCOPE = "reject_out_of_scope"
    RETURN_TO_REQUESTER = "return_to_requester"
    PLATFORMOPS_REVIEW = "platformops_review"
    PLATFORM_REVIEW = "platform_review"
    READY_TO_PROVISION = "ready_to_provision"


ROUTE_PRECEDENCE = list(Route)                               # most restrictive first (B1 section 8)

RuleId = Literal["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R10", "R11", "R12", "R13"]

# ---- thresholds and keyword lists (B1 section 7) ------------------------------------------------------------------
QUOTA_CPU_VCPU = 8.0                                         # R10: above this per environment -> platform review
QUOTA_MEMORY_GIB = 32.0
PROD_MIN_REPLICAS = 2                                        # R9
ELEVATED_ACCESS_TERMS = ("user access administrator", "uaa", "owner", "contributor", "cluster-admin", "admin")
WILDCARD_TERMS = ("*",)

# Rule under which a missing or conflicting request field is reported by the policy validator (P2)
FIELD_RULE: dict[str, str] = {"app_id": "R5", "app_name": "R5", "team_name": "R5", "ad_groups": "R2",
                              "environments": "R6", "archetype": "R4", "ingress": "R4", "resources": "R9",
                              "egress": "R11", "data_classification": "R11", "manager_approval_ref": "R7"}


# ---- pure rule helpers --------------------------------------------------------------------------------------------
def env_rank(env: Environment) -> int:
    return ENV_ORDER.index(env)


def sort_envs(envs: Iterable[Environment]) -> list[Environment]:
    return sorted(set(envs), key=env_rank)


def promotion_gaps(requested: Iterable[Environment], onboarded: Iterable[Environment] = ()) -> dict[Environment, list[Environment]]:
    """R6: for each requested environment, the lower environments that are neither requested nor already onboarded."""
    have = set(requested) | set(onboarded)
    gaps = {}
    for env in sort_envs(requested):
        missing = [lower for lower in ENV_ORDER[:env_rank(env)] if lower not in have]
        if missing:
            gaps[env] = missing
    return gaps


def is_elevated(access: str) -> bool:
    """R7: extra access that needs PlatformOps approval (UAA, owner, admin-type roles)."""
    a = access.lower()
    return any(t in a for t in ELEVATED_ACCESS_TERMS)


def is_wildcard(access: str) -> bool:
    """R3: wildcard roles or permissions."""
    return any(t in access for t in WILDCARD_TERMS)


def namespace_name(app_id: str, env: Environment | str) -> str:
    return f"{app_id.lower()}-{Environment(env).value}"


def rolebinding_name(app_id: str, env: Environment | str, role: Role | str) -> str:
    return f"{namespace_name(app_id, env)}-{Role(role).value}-rb"


def ad_group_name(app_id: str, role: Role | str) -> str:
    return f"SG-{app_id.replace('-', '')}-{'DEV' if Role(role) is Role.DEVELOPER else 'LEAD'}"


def most_restrictive(routes: Iterable[Route]) -> Route:
    routes = set(routes)
    return next((r for r in ROUTE_PRECEDENCE if r in routes), Route.READY_TO_PROVISION)
