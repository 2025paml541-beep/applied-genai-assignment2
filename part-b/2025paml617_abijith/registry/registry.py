"""Load, retrieve and render versioned prompt artifacts."""

from __future__ import annotations

import importlib
import json
import re
from datetime import date
from pathlib import Path

import yaml
from jinja2 import Environment, StrictUndefined
from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parents[1]
JINJA = Environment(undefined=StrictUndefined)


class Prompt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    version: str = Field(pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
    owner: str = Field(min_length=1)
    tags: list[str] = Field(min_length=1)
    task_type: str = Field(min_length=1)
    description: str = Field(min_length=1)
    input_schema: str
    output_schema: str
    system: str = Field(min_length=1)
    instruction: str = Field(min_length=1)
    examples: list[dict] = Field(min_length=1)
    output_format: str = Field(min_length=1)
    template: str = Field(default="{{ payload | tojson }}", min_length=1)
    created_at: date | None = None
    default_params: dict = Field(default_factory=dict)
    model_variants: dict[str, dict] = Field(default_factory=dict)
    changelog: list[str] = Field(min_length=1)


def schema(path: str) -> type[BaseModel]:
    module, _, name = path.rpartition(".")
    if not re.fullmatch(r"schemas(?:\.[a-zA-Z_]\w*)+", module) or not name:
        raise ValueError(f"Expected a dotted schema path under schemas: {path}")
    model = getattr(importlib.import_module(module), name)
    if not isinstance(model, type) or not issubclass(model, BaseModel):
        raise TypeError(f"Expected a Pydantic model: {path}")
    return model


class Registry:
    def __init__(self, directory: Path = ROOT / "registry" / "prompts"):
        self.entries = {}
        for path in sorted(directory.glob("*.yaml")):
            prompt = Prompt.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
            key = (prompt.id, prompt.version)
            if key in self.entries:
                raise ValueError(f"Duplicate prompt version: {key}")
            schema(prompt.input_schema)
            schema(prompt.output_schema)
            self.entries[key] = prompt

    def list(self) -> list[tuple[str, str]]:
        return sorted(self.entries)

    def get(self, prompt_id: str, version: str) -> Prompt:
        return self.entries[prompt_id, version]

    def render(self, prompt_id: str, version: str, payload: dict) -> list[dict]:
        prompt = self.get(prompt_id, version)
        validated = schema(prompt.input_schema).model_validate(payload)
        contract = schema(prompt.output_schema).model_json_schema()
        examples = []
        for example in prompt.examples:
            examples.append({
                "input": schema(prompt.input_schema).model_validate(example["input"]).model_dump(mode="json"),
                "output": schema(prompt.output_schema).model_validate(example["output"]).model_dump(mode="json"),
            })
        system = "\n\n".join((prompt.system, prompt.instruction, prompt.output_format,
                              "Examples:\n" + json.dumps(examples, ensure_ascii=False),
                              "Output JSON Schema:\n" + json.dumps(contract, ensure_ascii=False)))
        user = JINJA.from_string(prompt.template).render(payload=validated.model_dump(mode="json"))
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]
