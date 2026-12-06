"""DEMO schema used only by tests/test_harness.py to exercise the harness. Not part of the submission.
It shows the Pydantic v2 features the assignment asks for: Enum/Literal, nested models, Field constraints
and a custom business-rule validator."""
from enum import Enum
from typing import Literal
from pydantic import BaseModel, Field, model_validator


class Level(str, Enum):
    LOW = "low"; MEDIUM = "medium"; HIGH = "high"


class DemoInput(BaseModel):
    city: str = Field(min_length=2, max_length=60)
    forecast_text: str = Field(min_length=10, max_length=2000)


class Window(BaseModel):
    start_hour: int = Field(ge=0, le=23)
    end_hour: int = Field(ge=0, le=23)


class DemoOutput(BaseModel):
    hazard: Literal["rain", "heat", "wind", "none"]
    level: Level
    window: Window | None = None
    advice: str = Field(min_length=5, max_length=300)

    @model_validator(mode="after")
    def high_needs_window(self):
        if self.level == Level.HIGH and self.window is None:
            raise ValueError("high level alerts must give a time window")
        return self
