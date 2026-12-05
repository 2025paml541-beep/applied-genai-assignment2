"""P4 plan_generator: request + report + routing decision -> ProvisioningPlan (Terraform-variable shaped) + reply.

The plan feeds the onboarding pipeline directly, so this is the strictest schema: every name must follow the naming
convention (R5) and belong to the requesting application (R8), and the isolation and sizing rules (R4, R9, R11) must
hold. A plan that breaks one is rejected before it can reach Terraform.
"""
from __future__ import annotations

from typing import Optional

from pydantic import Field, model_validator

from .common import (ACR_REPO_RE, AD_GROUP_RE, APP_ID_RE, ARCHETYPE_INGRESS, NAMESPACE_RE, PROD_MIN_REPLICAS,
                     ROLEBINDING_RE, SLUG_RE, Archetype, DataClassification, EgressKind, Environment, Ingress, Role,
                     Strict, ad_group_name, env_rank, namespace_name, rolebinding_name)
from .extractor import EgressRequest, OnboardingRequest
from .router import RoutingDecision
from .validator import PolicyReport


# ---- input --------------------------------------------------------------------------------------------------------
class PlanInput(Strict):
    request: OnboardingRequest
    report: PolicyReport
    decision: RoutingDecision


# ---- output -------------------------------------------------------------------------------------------------------
class Quota(Strict):
    cpu_request: float = Field(gt=0, le=64)
    cpu_limit: float = Field(gt=0, le=64)
    memory_request_gib: float = Field(gt=0, le=256)
    memory_limit_gib: float = Field(gt=0, le=256)
    replicas: int = Field(ge=1, le=50)
    storage_gib: int = Field(0, ge=0, le=2048)

    @model_validator(mode="after")
    def limits_not_below_requests(self):
        if self.cpu_limit < self.cpu_request or self.memory_limit_gib < self.memory_request_gib:
            raise ValueError("limits must not be below requests")
        return self


class RoleBinding(Strict):
    name: str = Field(pattern=ROLEBINDING_RE)
    role: Role
    ad_group: str = Field(pattern=AD_GROUP_RE)


class NetworkPlan(Strict):
    archetype: Archetype
    ingress: Ingress
    egress_allow: list[EgressRequest] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def archetype_allows_ingress(self):                     # R4
        if self.ingress not in ARCHETYPE_INGRESS[self.archetype]:
            raise ValueError(f"R4: archetype {self.archetype.value} does not allow ingress {self.ingress.value}")
        for e in self.egress_allow:                          # R11 (justification part)
            if e.kind is EgressKind.INTERNET and not e.justification:
                raise ValueError(f"R11: internet egress to {e.destination} has no justification")
        return self


class NamespacePlan(Strict):
    name: str = Field(pattern=NAMESPACE_RE)
    environment: Environment
    quota: Quota
    network: NetworkPlan
    rbac: list[RoleBinding] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def namespace_rules(self):
        if not self.name.endswith(f"-{self.environment.value}"):
            raise ValueError(f"R5: namespace {self.name} does not match environment {self.environment.value}")
        if self.environment is Environment.PROD and self.quota.replicas < PROD_MIN_REPLICAS:
            raise ValueError(f"R9: prod needs at least {PROD_MIN_REPLICAS} replicas")
        for rb in self.rbac:
            if not rb.name.startswith(self.name + "-"):
                raise ValueError(f"R5: RoleBinding {rb.name} is not named after namespace {self.name}")
        return self


class ProvisioningPlan(Strict):
    app_id: str = Field(pattern=APP_ID_RE)
    app_name: str = Field(pattern=SLUG_RE)
    data_classification: DataClassification
    acr_repository: str = Field(pattern=ACR_REPO_RE)
    namespaces: list[NamespacePlan] = Field(min_length=1, max_length=3)
    review_notes: list[str] = Field(default_factory=list, max_length=5,
                                    description="Items the approver must check (platform_review only)")
    reply_message: str = Field(min_length=80, max_length=1500, description="Message back to the application team")
    support_contact: Optional[str] = Field(None, max_length=80)

    @model_validator(mode="after")
    def belongs_to_this_app(self):
        """R5 + R8: every generated name is derived from this app's ID, so no plan can touch another tenant."""
        app = self.app_id
        if self.acr_repository != f"{app.lower()}/{self.app_name}":
            raise ValueError(f"R8: ACR repository must be {app.lower()}/{self.app_name}")
        envs = [ns.environment for ns in self.namespaces]
        if len(envs) != len(set(envs)):
            raise ValueError("one namespace per environment")
        if envs != sorted(envs, key=env_rank):
            raise ValueError("R6: namespaces must be listed in promotion order dev -> test -> prod")
        for ns in self.namespaces:
            if ns.name != namespace_name(app, ns.environment):
                raise ValueError(f"R5: namespace must be {namespace_name(app, ns.environment)}, got {ns.name}")
            for rb in ns.rbac:
                if rb.name != rolebinding_name(app, ns.environment, rb.role):
                    raise ValueError(f"R5: RoleBinding must be {rolebinding_name(app, ns.environment, rb.role)}")
                if rb.ad_group != ad_group_name(app, rb.role):
                    raise ValueError(f"R8: {rb.ad_group} is not this app's {rb.role.value} group")
            if self.data_classification is DataClassification.RESTRICTED and any(
                    e.kind is EgressKind.INTERNET for e in ns.network.egress_allow):
                raise ValueError("R11: restricted data cannot have internet egress")
        return self
