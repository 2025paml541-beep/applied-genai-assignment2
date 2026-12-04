"""Prompt 3: inventory_health_classifier. One report row -> health status with the figures behind it."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator

from .common import DemandTrend, HealthStatus, InventoryRow


class ClassifierInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    row: InventoryRow


class HealthAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    health_status: HealthStatus
    net_available: float | None = Field(description="unrestricted_stock + open_orders - open_requirements")
    stock_cover_days: float | None = Field(ge=-100000, le=100000, description="net_available / adu; null if adu = 0")
    demand_trend: DemandTrend | None
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str = Field(min_length=20, max_length=500)

    @model_validator(mode="after")
    def _figures_support_status(self, info: ValidationInfo):
        """Business rules: the status must be consistent with the figures the model itself reported."""
        s = self.health_status
        if s == HealthStatus.INSUFFICIENT_DATA:
            if self.net_available is not None or self.stock_cover_days is not None:
                raise ValueError("INSUFFICIENT_DATA rows must not report net_available or stock_cover_days")
            return self
        if self.net_available is None or self.demand_trend is None:
            raise ValueError("net_available and demand_trend are required unless the data is insufficient")
        if s == HealthStatus.DEAD_STOCK and self.demand_trend != DemandTrend.NO_DEMAND:
            raise ValueError("DEAD_STOCK requires demand_trend NO_DEMAND")
        if s == HealthStatus.STOCKOUT_RISK and self.net_available >= 0 and self.stock_cover_days is None:
            raise ValueError("STOCKOUT_RISK needs negative net_available or a stock_cover_days figure")
        row = (info.context or {}).get("row")
        if row and row.get("lead_time_days") and self.stock_cover_days is not None and self.net_available >= 0:
            lt = row["lead_time_days"]
            if s == HealthStatus.STOCKOUT_RISK and self.stock_cover_days >= lt:
                raise ValueError(f"STOCKOUT_RISK requires stock_cover_days below the lead time ({lt} days)")
            if s == HealthStatus.HEALTHY and self.stock_cover_days < lt:
                raise ValueError(f"cover below the lead time ({lt} days) cannot be HEALTHY")
        return self
