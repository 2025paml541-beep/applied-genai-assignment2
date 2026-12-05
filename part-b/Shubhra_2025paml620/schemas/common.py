"""Shared types: one row of the material-management report (SAP tables joined per system / plant / material).

The report is the input that every prompt in the registry works on. Keys are masked: material numbers, plants and
systems follow the real SAP formats but are synthetic (see data/DATA_STATEMENT.md). Money is in masked units (MU).

The input row is deliberately tolerant (optional fields, negative numbers allowed): finding bad data is the job of
the `inventory_data_validator` prompt, so the input schema must let bad rows through. Output schemas are strict.
"""
from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SYSTEM_RE = r"^[A-Z][A-Z0-9]{2}$"          # SAP system id (SID), e.g. S4P, ECP
PLANT_RE = r"^[A-Z0-9]{4}$"                # SAP plant (WERKS), 4 characters
MATERIAL_RE = r"^MAT-\d{6}$"               # masked material number (MATNR)


class ABC(str, Enum):
    A = "A"
    B = "B"
    C = "C"


class FMR(str, Enum):
    F = "F"   # fast moving
    M = "M"   # medium moving
    R = "R"   # rarely moving


class HealthStatus(str, Enum):
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    DEAD_STOCK = "DEAD_STOCK"
    STOCKOUT_RISK = "STOCKOUT_RISK"
    BELOW_SAFETY = "BELOW_SAFETY"
    EXCESS = "EXCESS"
    HEALTHY = "HEALTHY"
    NO_ACTIVITY = "NO_ACTIVITY"


class DemandTrend(str, Enum):
    RISING = "RISING"
    STABLE = "STABLE"
    FALLING = "FALLING"
    NEW_DEMAND = "NEW_DEMAND"
    NO_DEMAND = "NO_DEMAND"


UoM = Literal["EA", "PC", "KG", "L", "M", "BOX"]


class InventoryRow(BaseModel):
    """One report row: inventory, supply/demand and master data for a material in a plant of one SAP system."""

    model_config = ConfigDict(extra="forbid")

    system: str = Field(pattern=SYSTEM_RE, description="SAP system id (masked)")
    plant: str = Field(pattern=PLANT_RE, description="Plant code (masked)")
    material: str = Field(pattern=MATERIAL_RE, description="Material number (masked)")
    material_desc: str = Field(default="", max_length=200, description="Material description (free text, untrusted)")
    base_uom: UoM = "EA"
    unrestricted_stock: float | None = Field(description="Unrestricted-use stock in base UoM (MARD-LABST summed)")
    safety_stock: float | None = Field(default=0, description="Safety stock (MARC-EISBE)")
    lead_time_days: int | None = Field(description="Replenishment lead time in calendar days (planned delivery time)")
    open_orders: float = Field(default=0, ge=0, description="Open incoming supply: open PO / production order quantity")
    open_requirements: float = Field(default=0, ge=0, description="Open demand: sales orders, deliveries, reservations")
    provision_pct: float = Field(default=0, ge=0, le=100, description="Inventory provision booked, % of stock value")
    adu: float | None = Field(description="Average daily usage, last 90 days")
    amu: float | None = Field(description="Average monthly usage, last 3 months")
    amu12m: float | None = Field(description="Average monthly usage, last 12 months")
    months_with_issue_12m: int | None = Field(default=None, ge=0, le=12,
                                              description="Months in the last 12 with at least one goods issue")
    unit_price: float | None = Field(description="Moving average / standard price per base UoM, masked units (MU)")
    fmr: FMR | None = Field(description="FMR class in the master data")
    abc: ABC | None = Field(description="ABC class in the master data")


class AlternativePlant(BaseModel):
    """Stock of the same material in another plant of the same system (used for stock-transfer proposals)."""

    model_config = ConfigDict(extra="forbid")

    plant: str = Field(pattern=PLANT_RE)
    free_qty: float = Field(ge=0, description="Quantity that plant can give away without going below its own cover")
