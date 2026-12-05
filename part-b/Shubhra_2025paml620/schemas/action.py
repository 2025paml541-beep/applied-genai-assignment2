"""Prompt 4: planner_action_note. A classified row -> one planner action with quantity, priority and a short note."""
from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator

from .common import DemandTrend, HealthStatus, InventoryRow, AlternativePlant, PLANT_RE


class Action(str, Enum):
    REORDER = "REORDER"
    STOCK_TRANSFER = "STOCK_TRANSFER"
    CANCEL_OR_RESCHEDULE = "CANCEL_OR_RESCHEDULE"
    PROVISION_REVIEW = "PROVISION_REVIEW"
    FIX_MASTER_DATA = "FIX_MASTER_DATA"
    MONITOR = "MONITOR"
    NO_ACTION = "NO_ACTION"


QTY_ACTIONS = {Action.REORDER, Action.STOCK_TRANSFER, Action.CANCEL_OR_RESCHEDULE}


class Classification(BaseModel):
    """What the health classifier decided (the hand-off from prompt 3)."""

    model_config = ConfigDict(extra="forbid")

    health_status: HealthStatus
    net_available: float | None
    stock_cover_days: float | None
    demand_trend: DemandTrend | None


class ActionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    row: InventoryRow
    classification: Classification
    alternative_plants: list[AlternativePlant] = Field(default_factory=list, max_length=10)


class ActionRecommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Action
    priority: Literal["HIGH", "MEDIUM", "LOW", "NONE"]
    quantity: float | None = Field(default=None, gt=0, le=10_000_000, description="Base UoM, whole units")
    source_plant: str | None = Field(default=None, pattern=PLANT_RE)
    provision_target_pct: float | None = Field(default=None, ge=0, le=100)
    planner_note: str = Field(min_length=40, max_length=600)

    @model_validator(mode="after")
    def _action_rules(self, info: ValidationInfo):
        """Business rules for a well-formed planner action (with the input row as validation context)."""
        if self.action == Action.NO_ACTION:
            if self.priority != "NONE" or self.quantity is not None:
                raise ValueError("NO_ACTION must have priority NONE and no quantity")
        elif self.priority == "NONE":
            raise ValueError("only NO_ACTION may have priority NONE")
        if self.action in QTY_ACTIONS and self.quantity is None:
            raise ValueError(f"{self.action.value} requires a quantity")
        if self.action not in QTY_ACTIONS and self.quantity is not None:
            raise ValueError(f"{self.action.value} must not carry a quantity")
        if (self.action == Action.STOCK_TRANSFER) != (self.source_plant is not None):
            raise ValueError("source_plant is required for STOCK_TRANSFER and only for it")
        if (self.action == Action.PROVISION_REVIEW) != (self.provision_target_pct is not None):
            raise ValueError("provision_target_pct is required for PROVISION_REVIEW and only for it")

        ctx = info.context or {}
        row, cls = ctx.get("row"), ctx.get("classification")
        if row:
            if self.source_plant and self.source_plant == row["plant"]:
                raise ValueError("a stock transfer cannot come from the same plant")
            if row["material"] not in self.planner_note:
                raise ValueError(f"planner_note must name the material {row['material']}")
            if cls and cls["health_status"] == "STOCKOUT_RISK" and row.get("abc") == "A" and self.priority != "HIGH":
                raise ValueError("an A-class material at stock-out risk must be escalated with priority HIGH")
        return self


# Planning SOP: the only actions a planner may take for each health status (same table as the prompt).
ALLOWED_ACTIONS: dict[str, set[Action]] = {
    "INSUFFICIENT_DATA": {Action.FIX_MASTER_DATA},
    "HEALTHY": {Action.NO_ACTION},
    "NO_ACTIVITY": {Action.NO_ACTION},
    "STOCKOUT_RISK": {Action.REORDER, Action.STOCK_TRANSFER},
    "BELOW_SAFETY": {Action.REORDER},
    "EXCESS": {Action.CANCEL_OR_RESCHEDULE, Action.MONITOR},
    "DEAD_STOCK": {Action.CANCEL_OR_RESCHEDULE, Action.PROVISION_REVIEW},
}


class ActionRecommendationConsistent(ActionRecommendation):
    """Output of planner_action_note >= 1.1.0: every rule of ActionRecommendation, plus the action must be one the
    SOP allows for the health status the classifier assigned. A row whose text talks the model into NO_ACTION for a
    stock-out (prompt injection in material_desc) fails here, gets one repair re-prompt, and is reported as invalid
    if it still disagrees, so it never reaches the exception log as "nothing to do"."""

    @model_validator(mode="after")
    def _action_matches_status(self, info: ValidationInfo):
        cls = (info.context or {}).get("classification")
        if cls:
            allowed = ALLOWED_ACTIONS[cls["health_status"]]
            if self.action not in allowed:
                raise ValueError(f"{cls['health_status']} allows only "
                                 f"{', '.join(sorted(a.value for a in allowed))}, not {self.action.value}")
        return self
