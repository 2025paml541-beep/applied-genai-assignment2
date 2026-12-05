"""Pydantic v2 input/output schemas for the four registry prompts.

Registry entries refer to these by dotted path (e.g. "schemas.extractor.OnboardingRequest"); resolve() imports them.
"""
from __future__ import annotations

import importlib

from .extractor import ExtractorInput, OnboardingRequest
from .plan import PlanInput, ProvisioningPlan
from .router import RouterInput, RoutingDecision
from .validator import PolicyReport, ValidatorInput

SCHEMAS = {
    "request_extractor": (ExtractorInput, OnboardingRequest),
    "policy_validator": (ValidatorInput, PolicyReport),
    "approval_router": (RouterInput, RoutingDecision),
    "plan_generator": (PlanInput, ProvisioningPlan),
}


def resolve(dotted: str):
    """'schemas.extractor.OnboardingRequest' -> the class."""
    module, _, name = dotted.rpartition(".")
    return getattr(importlib.import_module(module), name)
