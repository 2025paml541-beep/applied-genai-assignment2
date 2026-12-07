"""Contracts for the synthetic batch-run evidence extraction fixture."""

from typing import Annotated, Literal

from pydantic import Field, model_validator
from pydantic_core import PydanticCustomError

from schemas.base import Contract

EventId = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9-]{1,23}$")]
FailureCode = Literal["timeout", "upstream_missing", "write_conflict", "unknown"]
Checkpoint = Literal["before_write", "after_write"]


class RunEvent(Contract):
    event_id: EventId
    message: str = Field(min_length=1, max_length=1600)


class RerunEvidenceInput(Contract):
    scope: Literal["batch_rerun", "other"]
    events: list[RunEvent] = Field(max_length=30)

    @model_validator(mode="after")
    def unique_events(self):
        event_ids = {event.event_id for event in self.events}
        if len(event_ids) != len(self.events):
            raise PydanticCustomError("rule_duplicate_event_id", "Event IDs must be unique per run")
        return self


class RerunEvidenceOutput(Contract):
    failure_code: FailureCode | None
    checkpoint: Checkpoint | None
    source_refs: list[EventId] = Field(max_length=30)

    @model_validator(mode="after")
    def grounded_evidence(self):
        has_evidence = self.failure_code is not None or self.checkpoint is not None
        if has_evidence != bool(self.source_refs):
            raise PydanticCustomError("rule_evidence_refs", "Extracted facts and supporting event IDs must coexist")
        if len(self.source_refs) != len(set(self.source_refs)):
            raise PydanticCustomError("rule_duplicate_source_ref", "Supporting event IDs must be unique")
        return self
