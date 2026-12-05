"""Pydantic v2 input/output contracts for every prompt in the registry."""
from .action import ActionInput, ActionRecommendation, ActionRecommendationConsistent
from .classifier import ClassifierInput, HealthAssessment
from .common import InventoryRow
from .extractor import ExtractorInput, ReportQuery
from .validator import ValidationReport, ValidatorInput

__all__ = ["ActionInput", "ActionRecommendation", "ActionRecommendationConsistent", "ClassifierInput", "HealthAssessment", "InventoryRow",
           "ExtractorInput", "ReportQuery", "ValidationReport", "ValidatorInput"]
