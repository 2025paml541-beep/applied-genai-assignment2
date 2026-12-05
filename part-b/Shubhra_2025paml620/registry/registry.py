"""File-based, versioned prompt registry: load / list / get / render.

    from registry import registry
    p = registry.get("inventory_health_classifier", version="1.1.0", model="gpt-oss-20b")
    messages = p.render({"row": {...}})            # -> [{"role": "system", ...}, {"role": "user", ...}]
    p.params                                       # default_params merged with the model variant
    p.output_model                                 # Pydantic class the reply must validate against

Storage: one YAML file per prompt version in registry/prompts/<id>@<version>.yaml. A version is immutable once
evaluated; a change is a new file with a higher semver and a changelog entry. `version=None` resolves to the highest
version whose `status` is not "draft".

Model variants: `model_variants[<model key>]` holds the per-model differences (thinking switch, JSON mode, reasoning
effort, think-tag stripping, system prompt folded into the user turn, max_tokens). They are merged over
`default_params` at `get()` time, so the same registry entry runs on every model.

Templates are Jinja2 with StrictUndefined. The render context is: the typed input (`input`, `input_json`), the
business-rule thresholds and definitions (`T`, `D`, from rules/business_rules.yaml), the prompt's own `variables`,
its `few_shots` and the JSON schema of the output model (`output_json_schema`).
"""
from __future__ import annotations

import importlib
import json
import pathlib
import sys
from dataclasses import dataclass, field
from functools import lru_cache

import jinja2
import yaml
from pydantic import BaseModel

ROOT = pathlib.Path(__file__).resolve().parents[1]
PROMPTS_DIR = ROOT / "registry" / "prompts"
RULES_PATH = ROOT / "rules" / "business_rules.yaml"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

REQUIRED_KEYS = ("id", "version", "owner", "description", "task_type", "input_schema", "output_schema", "system",
                 "template", "model_variants", "default_params", "changelog", "created_at")
VARIANT_KEYS = {"enable_thinking", "reasoning_effort", "json_mode", "strip_think_tags", "system_in_user",
                "max_tokens", "temperature", "extra_instruction"}
INPUT_PLACEHOLDER = "<<INPUT>>"

_env = jinja2.Environment(undefined=jinja2.StrictUndefined, trim_blocks=True, lstrip_blocks=True,
                          keep_trailing_newline=False)
_env.filters["tojson_compact"] = lambda v: json.dumps(v, ensure_ascii=False, separators=(", ", ": "))


def _semver(v: str) -> tuple[int, int, int]:
    parts = v.split(".")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        raise ValueError(f"version must be semver MAJOR.MINOR.PATCH, got {v!r}")
    return tuple(int(p) for p in parts)


def _import(dotted: str) -> type[BaseModel]:
    module, _, name = dotted.rpartition(".")
    return getattr(importlib.import_module(module), name)


@lru_cache(maxsize=1)
def business_rules() -> dict:
    return yaml.safe_load(RULES_PATH.read_text(encoding="utf-8"))


@dataclass
class PromptVersion:
    """One prompt version, resolved for one model (or for no model: default params only)."""

    spec: dict
    model: str | None = None
    params: dict = field(default_factory=dict)

    id = property(lambda self: self.spec["id"])
    version = property(lambda self: self.spec["version"])
    input_model = property(lambda self: _import(self.spec["input_schema"]))
    output_model = property(lambda self: _import(self.spec["output_schema"]))

    @property
    def key(self) -> str:
        return f"{self.id}@{self.version}"

    def output_json_schema(self) -> str:
        return json.dumps(self.output_model.model_json_schema(), separators=(",", ":"))

    def _context(self, input_data) -> dict:
        rules = business_rules()
        if input_data is None:
            inp, inp_json = {}, INPUT_PLACEHOLDER
        else:
            model = input_data if isinstance(input_data, BaseModel) else self.input_model.model_validate(input_data)
            inp = model.model_dump(mode="json")
            inp_json = json.dumps(inp, ensure_ascii=False)
        return dict(input=inp, input_json=inp_json, T=rules["thresholds"], D=rules["definitions"],
                    precedence=rules["health_precedence"], few_shots=self.spec.get("few_shots", []),
                    output_json_schema=self.output_json_schema(), **self.spec.get("variables", {}))

    def render(self, input_data=None) -> list[dict]:
        """Chat messages for this prompt. input_data is validated against the input schema first (raises on bad
        input). With input_data=None the input is a placeholder (used for token counting)."""
        ctx = self._context(input_data)
        system = _env.from_string(self.spec["system"]).render(**ctx).strip()
        user = _env.from_string(self.spec["template"]).render(**ctx).strip()
        extra = self.params.get("extra_instruction")
        if extra:
            user = f"{user}\n\n{extra.strip()}"
        if self.params.get("system_in_user"):
            return [{"role": "user", "content": f"{system}\n\n{user}"}]
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    def validate_output(self, data: dict, context: dict | None = None) -> BaseModel:
        return self.output_model.model_validate(data, context=context or {})


class Registry:
    def __init__(self, prompts_dir: pathlib.Path = PROMPTS_DIR):
        self.dir = prompts_dir
        self._specs: dict[str, dict[str, dict]] = {}
        self.load()

    def load(self) -> None:
        self._specs.clear()
        for path in sorted(self.dir.glob("*.yaml")):
            spec = yaml.safe_load(path.read_text(encoding="utf-8"))
            missing = [k for k in REQUIRED_KEYS if k not in spec]
            if missing:
                raise ValueError(f"{path.name}: missing required keys {missing}")
            _semver(spec["version"])
            if path.stem != f"{spec['id']}@{spec['version']}":
                raise ValueError(f"{path.name}: file name must be <id>@<version>.yaml")
            for model, variant in (spec["model_variants"] or {}).items():
                unknown = set(variant or {}) - VARIANT_KEYS
                if unknown:
                    raise ValueError(f"{path.name}: unknown model_variant keys for {model}: {sorted(unknown)}")
            spec["_path"] = str(path.relative_to(ROOT))
            self._specs.setdefault(spec["id"], {})[spec["version"]] = spec

    def list(self) -> list[dict]:
        """One summary row per prompt version."""
        return [dict(id=s["id"], version=s["version"], task_type=s["task_type"], owner=s["owner"],
                     status=s.get("status", "active"), models=sorted(s["model_variants"]), path=s["_path"])
                for pid in sorted(self._specs) for s in sorted(self._specs[pid].values(),
                                                               key=lambda s: _semver(s["version"]))]

    def versions(self, prompt_id: str) -> list[str]:
        return sorted(self._specs[prompt_id], key=_semver)

    def get(self, prompt_id: str, version: str | None = None, model: str | None = None) -> PromptVersion:
        if prompt_id not in self._specs:
            raise KeyError(f"unknown prompt id {prompt_id!r}; known: {sorted(self._specs)}")
        if version in (None, "latest"):
            live = [v for v, s in self._specs[prompt_id].items() if s.get("status", "active") != "draft"]
            version = max(live, key=_semver)
        if version not in self._specs[prompt_id]:
            raise KeyError(f"{prompt_id} has no version {version}; known: {self.versions(prompt_id)}")
        spec = self._specs[prompt_id][version]
        params = dict(spec["default_params"])
        if model is not None:
            if model not in spec["model_variants"]:
                raise KeyError(f"{prompt_id}@{version} has no variant for model {model!r}")
            params.update(spec["model_variants"][model] or {})
        return PromptVersion(spec=spec, model=model, params=params)

    def render(self, prompt_id: str, input_data, version: str | None = None, model: str | None = None) -> list[dict]:
        return self.get(prompt_id, version, model).render(input_data)


registry = Registry()

if __name__ == "__main__":
    for row in registry.list():
        print(f"{row['id']:30} {row['version']:7} {row['task_type']:15} {row['status']:7} {', '.join(row['models'])}")
