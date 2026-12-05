"""Prompt 2: inventory_data_validator. One report row -> data-quality issues and a row status."""
from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .common import InventoryRow


class DataRule(str, Enum):
    MISSING_FIELD = "MISSING_FIELD"
    NEGATIVE_STOCK = "NEGATIVE_STOCK"
    INVALID_PRICE = "INVALID_PRICE"
    INVALID_LEAD_TIME = "INVALID_LEAD_TIME"
    USAGE_MISMATCH = "USAGE_MISMATCH"
    FMR_MISMATCH = "FMR_MISMATCH"
    ABC_MISMATCH = "ABC_MISMATCH"
    PROVISION_ON_MOVING = "PROVISION_ON_MOVING"
    PROVISION_MISSING = "PROVISION_MISSING"


ERROR_RULES = {DataRule.MISSING_FIELD, DataRule.NEGATIVE_STOCK, DataRule.INVALID_PRICE, DataRule.INVALID_LEAD_TIME}


class ValidatorInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    row: InventoryRow


class DataIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: DataRule
    field: str = Field(min_length=2, max_length=40)
    severity: Literal["ERROR", "WARNING"]
    message: str = Field(min_length=10, max_length=300)


class ValidationReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    row_status: Literal["VALID", "WARNING", "INVALID"]
    issues: list[DataIssue] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _status_matches_issues(self):
        """Business rules: blocking rules are always ERROR; the row status follows from the worst issue."""
        for i in self.issues:
            want = "ERROR" if i.rule_id in ERROR_RULES else "WARNING"
            if i.severity != want:
                raise ValueError(f"{i.rule_id.value} must have severity {want}")
        keys = [(i.rule_id, i.field) for i in self.issues]
        if len(keys) != len(set(keys)):
            raise ValueError("each (rule_id, field) pair may be reported only once")
        worst = ("INVALID" if any(i.severity == "ERROR" for i in self.issues)
                 else "WARNING" if self.issues else "VALID")
        if self.row_status != worst:
            raise ValueError(f"row_status must be {worst} for these issues, got {self.row_status}")
        return self
