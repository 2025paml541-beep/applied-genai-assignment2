"""File-based prompt registry: versioned YAML entries, typed Jinja2 templates and model-specific variants.

    from registry import Registry
    reg = Registry()                                          # loads registry/prompts/*.yaml and checks every entry
    reg.list()                                                # [("approval_router", "1.0.0"), ...]
    p = reg.get("policy_validator", version="1.0.0", model="gpt-oss-20b")   # version=None -> latest
    messages = p.render(input_data)                           # validated input -> chat messages
    p.params                                                  # default_params merged with the model's variant
    report = p.parse(raw_text, input_data)                    # strip/parse/validate the model's reply

Loading fails loudly if an entry breaks the contract: missing metadata, a bad semver, an undeclared template variable,
a schema path that does not import, or a few-shot example that does not validate against the prompt's own schemas.
"""
from __future__ import annotations

import json
import pathlib
import re
import sys
from datetime import date
from typing import Any, Literal, Optional

import yaml
from jinja2 import Environment as JinjaEnv
from jinja2 import StrictUndefined, meta
from pydantic import BaseModel, ConfigDict, Field, model_validator

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from schemas import common as C  # noqa: E402
from schemas import resolve  # noqa: E402

PROMPTS_DIR = ROOT / "registry" / "prompts"
SEMVER_RE = r"^\d+\.\d+\.\d+$"
THINK_RE = re.compile(r"<think>.*?</think>", re.S)
FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.S)

# Values a template may read from the platform constants instead of hard-coding them (single source of truth).
CONSTANTS = {"quota_cpu_vcpu": C.QUOTA_CPU_VCPU, "quota_memory_gib": C.QUOTA_MEMORY_GIB,
             "prod_min_replicas": C.PROD_MIN_REPLICAS}


def semver_key(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split("."))


# ---- registry entry contract ---------------------------------------------------------------------------------------
class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ModelVariant(_Strict):
    params: dict[str, Any] = Field(default_factory=dict, description="Overrides/additions to default_params")
    system_in_user: bool = Field(False, description="Merge the system prompt into the first user turn")
    strip_think_tags: bool = Field(False, description="Remove <think>...</think> before parsing")
    notes: Optional[str] = None


class ChangeEntry(_Strict):
    version: str = Field(pattern=SEMVER_RE)
    date: date
    author: str
    change: str = Field(min_length=10)


class VariableSpec(_Strict):
    type: Literal["json", "str", "number"]
    source: Literal["input", "schema", "constant"]
    description: str


class Template(_Strict):
    system: str = Field(min_length=50)
    user: str = Field(min_length=10)


class FewShot(_Strict):
    name: str
    covers: list[str] = Field(default_factory=list, description="Rules or behaviours the example demonstrates")
    input: dict[str, Any]
    output: dict[str, Any]


class PromptEntry(_Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]+$")
    version: str = Field(pattern=SEMVER_RE)
    owner: str = Field(pattern=r"^[^@\s]+@[^@\s]+$")
    description: str = Field(min_length=20)
    task_type: Literal["extraction", "validation", "classification", "generation"]
    tags: list[str] = Field(default_factory=list)
    created_at: date
    input_schema: str
    output_schema: str
    variables: dict[str, VariableSpec]
    template: Template
    few_shots: list[FewShot] = Field(default_factory=list)
    default_params: dict[str, Any]
    model_variants: dict[str, ModelVariant]
    changelog: list[ChangeEntry] = Field(min_length=1)

    @model_validator(mode="after")
    def contract(self):
        if self.changelog[0].version != self.version:
            raise ValueError(f"{self.id}: newest changelog entry is {self.changelog[0].version}, not {self.version}")
        for k in ("temperature", "max_tokens"):
            if k not in self.default_params:
                raise ValueError(f"{self.id}: default_params must set {k}")
        for name, spec in self.variables.items():
            if spec.source == "constant" and name not in CONSTANTS:
                raise ValueError(f"{self.id}: unknown constant variable {name}")
        return self


# ---- resolved prompt (entry + model) -------------------------------------------------------------------------------
_JINJA = JinjaEnv(undefined=StrictUndefined, keep_trailing_newline=False, autoescape=False)


class ResolvedPrompt:
    def __init__(self, entry: PromptEntry, model: Optional[str]):
        self.entry, self.model = entry, model
        self.variant = entry.model_variants.get(model, ModelVariant()) if model else ModelVariant()
        self.params = {**entry.default_params, **self.variant.params}
        self.input_model = resolve(entry.input_schema)
        self.output_model = resolve(entry.output_schema)

    @property
    def key(self) -> str:
        return f"{self.entry.id}@{self.entry.version}" + (f"[{self.model}]" if self.model else "")

    # -- variables --------------------------------------------------------------------------------------------------
    def _variables(self, input_json: str) -> dict[str, Any]:
        out = {}
        for name, spec in self.entry.variables.items():
            if spec.source == "input":
                out[name] = input_json
            elif spec.source == "schema":
                out[name] = json.dumps(self.output_model.model_json_schema(), separators=(",", ":"))
            else:
                out[name] = CONSTANTS[name]
        return out

    def _input_json(self, data) -> str:
        obj = data if isinstance(data, self.input_model) else self.input_model.model_validate(data)
        return json.dumps(obj.model_dump(mode="json"), indent=1, ensure_ascii=False)

    # -- rendering --------------------------------------------------------------------------------------------------
    def render(self, data, *, with_input: bool = True) -> list[dict[str, str]]:
        """Chat messages: system, few-shot user/assistant pairs, then the case. with_input=False renders the static
        prompt with an empty input slot (used by token_count.py)."""
        system = _JINJA.from_string(self.entry.template.system).render(**self._variables(""))
        msgs = [{"role": "system", "content": system}]
        for shot in self.entry.few_shots:
            msgs.append({"role": "user", "content": self._user(self._input_json(shot.input))})
            msgs.append({"role": "assistant", "content": json.dumps(shot.output, ensure_ascii=False)})
        msgs.append({"role": "user", "content": self._user(self._input_json(data) if with_input else "")})
        if self.variant.system_in_user:
            first_user = msgs[1]
            msgs = [{"role": "user", "content": system + "\n\n" + first_user["content"]}] + msgs[2:]
        return msgs

    def _user(self, input_json: str) -> str:
        return _JINJA.from_string(self.entry.template.user).render(**self._variables(input_json))

    # -- parsing ----------------------------------------------------------------------------------------------------
    def clean(self, raw: str) -> str:
        text = raw or ""
        if self.variant.strip_think_tags or "<think>" in text:
            text = THINK_RE.sub("", text)
        return FENCE_RE.sub("", text.strip()).strip()

    def parse(self, raw: str, data=None):
        """Model reply -> validated output object; input-dependent business rules run when data is given.
        Raises json.JSONDecodeError or pydantic.ValidationError (the evaluator counts these as first-pass failures)."""
        obj = json.loads(self.clean(raw))
        ctx = {"input": self.input_model.model_validate(data)} if data is not None else None
        return self.output_model.model_validate(obj, context=ctx)


# ---- registry ------------------------------------------------------------------------------------------------------
class Registry:
    def __init__(self, path: pathlib.Path | str = PROMPTS_DIR):
        self.path = pathlib.Path(path)
        self._entries: dict[tuple[str, str], PromptEntry] = {}
        for f in sorted(self.path.glob("*.yaml")):
            entry = PromptEntry.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")))
            key = (entry.id, entry.version)
            if key in self._entries:
                raise ValueError(f"duplicate registry entry {key} in {f.name}")
            if f.stem != f"{entry.id}-{entry.version}":
                raise ValueError(f"{f.name}: file name must be {entry.id}-{entry.version}.yaml")
            self._check(entry)
            self._entries[key] = entry

    def _check(self, e: PromptEntry):
        for part in ("system", "user"):
            used = meta.find_undeclared_variables(_JINJA.parse(getattr(e.template, part)))
            undeclared = used - set(e.variables)
            if undeclared:
                raise ValueError(f"{e.id}@{e.version}: template.{part} uses undeclared variables {sorted(undeclared)}")
        p = ResolvedPrompt(e, None)
        for shot in e.few_shots:                                   # examples must obey the prompt's own contract
            inp = p.input_model.model_validate(shot.input)
            p.output_model.model_validate(shot.output, context={"input": inp})

    # -- API --------------------------------------------------------------------------------------------------------
    def list(self, prompt_id: Optional[str] = None) -> list[tuple[str, str]]:
        return sorted((k for k in self._entries if prompt_id in (None, k[0])), key=lambda k: (k[0], semver_key(k[1])))

    def ids(self) -> list[str]:
        return sorted({k[0] for k in self._entries})

    def versions(self, prompt_id: str) -> list[str]:
        return [v for _, v in self.list(prompt_id)]

    def entry(self, prompt_id: str, version: Optional[str] = None) -> PromptEntry:
        versions = self.versions(prompt_id)
        if not versions:
            raise KeyError(f"unknown prompt id {prompt_id!r}; known: {self.ids()}")
        version = version or versions[-1]
        if (prompt_id, version) not in self._entries:
            raise KeyError(f"{prompt_id} has no version {version}; known: {versions}")
        return self._entries[(prompt_id, version)]

    def get(self, prompt_id: str, version: Optional[str] = None, model: Optional[str] = None) -> ResolvedPrompt:
        return ResolvedPrompt(self.entry(prompt_id, version), model)

    def render(self, prompt_id: str, data, version: Optional[str] = None, model: Optional[str] = None):
        return self.get(prompt_id, version, model).render(data)
