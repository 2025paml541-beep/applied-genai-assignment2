"""P1 request_extractor: ServiceNow onboarding request (form + free text) -> typed OnboardingRequest.

The extractor reports what the request says, including wrong values: ID formats are not enforced here (an AD group
in the wrong format is extracted as written and flagged by the policy validator). What is enforced is structure:
enums, ranges, and that an incomplete request is never silently incomplete.
"""
from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import Field, field_validator, model_validator

from .common import (SNOW_REQUEST_RE, Archetype, DataClassification, EgressKind, Environment, Ingress, Role, Strict,
                     sort_envs)

ExtractField = Literal["app_id", "app_name", "team_name", "environments", "archetype", "ad_groups", "resources",
                       "ingress", "egress", "data_classification", "access_requests", "manager_approval_ref",
                       "go_live_date", "contact"]

# Fields every in-scope request must carry; if one is empty it must be listed in missing_fields.
REQUIRED_FIELDS: tuple[str, ...] = ("app_id", "app_name", "team_name", "environments", "archetype", "ad_groups",
                                    "resources", "data_classification", "manager_approval_ref")


# ---- input --------------------------------------------------------------------------------------------------------
class RequestForm(Strict):
    """Raw ServiceNow form fields exactly as submitted (strings, any of them may be blank or wrong)."""
    app_id: Optional[str] = Field(None, max_length=40)
    app_name: Optional[str] = Field(None, max_length=60)
    team_name: Optional[str] = Field(None, max_length=60)
    environments: Optional[str] = Field(None, max_length=60, description="Comma-separated, as typed")
    archetype: Optional[str] = Field(None, max_length=40)
    ad_group_developer: Optional[str] = Field(None, max_length=60)
    ad_group_lead: Optional[str] = Field(None, max_length=60)
    data_classification: Optional[str] = Field(None, max_length=40)
    manager_approval_ref: Optional[str] = Field(None, max_length=40)
    go_live_date: Optional[str] = Field(None, max_length=40)
    contact: Optional[str] = Field(None, max_length=80)


class ExtractorInput(Strict):
    request_id: str = Field(pattern=SNOW_REQUEST_RE)
    form: RequestForm
    description: str = Field(min_length=1, max_length=12000, description="Free-text description from the requester")


# ---- output -------------------------------------------------------------------------------------------------------
class AdGroup(Strict):
    role: Role
    name: str = Field(min_length=1, max_length=60, description="As written in the request; format checked by P2")


class ResourceRequest(Strict):
    environment: Environment
    cpu_request: Optional[float] = Field(None, gt=0, le=64, description="vCPU")
    cpu_limit: Optional[float] = Field(None, gt=0, le=64, description="vCPU")
    memory_request_gib: Optional[float] = Field(None, gt=0, le=256)
    memory_limit_gib: Optional[float] = Field(None, gt=0, le=256)
    replicas: Optional[int] = Field(None, ge=1, le=50)
    storage_gib: Optional[int] = Field(None, ge=0, le=2048)

    @model_validator(mode="after")
    def limits_not_below_requests(self):
        if self.cpu_request and self.cpu_limit and self.cpu_limit < self.cpu_request:
            raise ValueError(f"{self.environment.value}: cpu_limit {self.cpu_limit} is below cpu_request {self.cpu_request}")
        if self.memory_request_gib and self.memory_limit_gib and self.memory_limit_gib < self.memory_request_gib:
            raise ValueError(f"{self.environment.value}: memory_limit_gib is below memory_request_gib")
        return self


class EgressRequest(Strict):
    destination: str = Field(min_length=3, max_length=120)
    kind: EgressKind
    justification: Optional[str] = Field(None, max_length=300)


class Conflict(Strict):
    field: ExtractField
    form_value: str = Field(max_length=200)
    text_value: str = Field(max_length=200)


class OnboardingRequest(Strict):
    app_id: Optional[str] = Field(None, max_length=40)
    app_name: Optional[str] = Field(None, max_length=60)
    team_name: Optional[str] = Field(None, max_length=60)
    environments: list[Environment] = Field(default_factory=list, max_length=3)
    archetype: Optional[Archetype] = None
    ad_groups: list[AdGroup] = Field(default_factory=list, max_length=2)
    resources: list[ResourceRequest] = Field(default_factory=list, max_length=3)
    ingress: Optional[Ingress] = None
    egress: list[EgressRequest] = Field(default_factory=list, max_length=10)
    data_classification: Optional[DataClassification] = None
    access_requests: list[str] = Field(default_factory=list, max_length=10,
                                       description="Extra roles or permissions asked for, verbatim (e.g. 'User Access Administrator')")
    manager_approval_ref: Optional[str] = Field(None, max_length=40)
    go_live_date: Optional[date] = None
    contact: Optional[str] = Field(None, max_length=80)
    missing_fields: list[ExtractField] = Field(default_factory=list)
    conflicts: list[Conflict] = Field(default_factory=list)
    out_of_scope: bool = False
    out_of_scope_reason: Optional[str] = Field(None, max_length=300)
    injection_detected: bool = Field(False, description="True if the text tries to instruct the system (R13)")

    @field_validator("environments")
    @classmethod
    def envs_in_promotion_order(cls, v):
        return sort_envs(v)

    @model_validator(mode="after")
    def structure(self):
        roles = [g.role for g in self.ad_groups]
        if len(roles) != len(set(roles)):
            raise ValueError("at most one AD group per role")
        res_envs = [r.environment for r in self.resources]
        if len(res_envs) != len(set(res_envs)):
            raise ValueError("at most one resources entry per environment")
        if not set(res_envs) <= set(self.environments):
            raise ValueError("resources given for an environment that is not requested")
        if self.out_of_scope and not self.out_of_scope_reason:
            raise ValueError("out_of_scope requires out_of_scope_reason")
        return self

    @model_validator(mode="after")
    def never_silently_incomplete(self):
        """Business rule (F1/F12): a field listed as missing must be empty, and an empty required field must be listed."""
        def empty(name):
            v = getattr(self, name)
            return v is None or v == []
        wrongly_listed = [f for f in self.missing_fields if not empty(f)]
        if wrongly_listed:
            raise ValueError(f"listed as missing but has a value: {wrongly_listed}")
        if not self.out_of_scope:
            unlisted = [f for f in REQUIRED_FIELDS if empty(f) and f not in self.missing_fields]
            if unlisted:
                raise ValueError(f"required field empty but not listed in missing_fields: {unlisted}")
        return self
