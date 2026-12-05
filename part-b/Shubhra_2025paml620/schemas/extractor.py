"""Prompt 1: report_query_extractor. A planner's free-text request -> structured filters on the inventory report."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .common import ABC, FMR, MATERIAL_RE, PLANT_RE, SYSTEM_RE, HealthStatus

ReportColumn = Literal[
    "unrestricted_stock", "safety_stock", "lead_time_days", "open_orders", "open_requirements", "provision_pct",
    "adu", "amu", "amu12m", "unit_price", "fmr", "abc", "net_available", "stock_cover_days", "health_status",
]


class ExtractorInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request: str = Field(min_length=3, max_length=4000, description="Planner's request, free text (untrusted)")
    default_system: str | None = Field(default=None, pattern=SYSTEM_RE,
                                       description="System to assume when the request names none")


class ReportQuery(BaseModel):
    """Filters and layout for the inventory report. Empty list = no filter on that field."""

    model_config = ConfigDict(extra="forbid")

    in_scope: bool = Field(description="False when the request is not about material/inventory reporting")
    refusal_reason: Literal["OUT_OF_SCOPE", "PROMPT_INJECTION"] | None = None
    systems: list[str] = Field(default_factory=list, max_length=10)
    plants: list[str] = Field(default_factory=list, max_length=50)
    materials: list[str] = Field(default_factory=list, max_length=200)
    abc_classes: list[ABC] = Field(default_factory=list, max_length=3)
    fmr_classes: list[FMR] = Field(default_factory=list, max_length=3)
    health_statuses: list[HealthStatus] = Field(default_factory=list, max_length=7)
    columns: list[ReportColumn] = Field(default_factory=list, description="Extra columns the planner asked to see")
    sort_by: ReportColumn | None = None
    sort_desc: bool = False
    limit: int | None = Field(default=None, ge=1, le=1000)
    needs_clarification: bool = False
    clarification_question: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def _keys_are_valid(self):
        import re
        for name, regex in (("systems", SYSTEM_RE), ("plants", PLANT_RE), ("materials", MATERIAL_RE)):
            bad = [v for v in getattr(self, name) if not re.match(regex, v)]
            if bad:
                raise ValueError(f"{name} contains values in the wrong format: {bad}")
        return self

    @model_validator(mode="after")
    def _refusal_consistency(self):
        """Business rule: a refused request carries a reason and no filters; an answered one carries no reason."""
        filters = (self.systems, self.plants, self.materials, self.abc_classes, self.fmr_classes,
                   self.health_statuses, self.columns)
        if not self.in_scope:
            if self.refusal_reason is None:
                raise ValueError("an out-of-scope request must give refusal_reason")
            if any(filters) or self.sort_by or self.limit:
                raise ValueError("a refused request must not carry any filters")
        elif self.refusal_reason is not None:
            raise ValueError("refusal_reason must be null when in_scope is true")
        if self.needs_clarification and not (self.clarification_question and len(self.clarification_question) >= 10):
            raise ValueError("needs_clarification=true requires a clarification_question")
        return self
