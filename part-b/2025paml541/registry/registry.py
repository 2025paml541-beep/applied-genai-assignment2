"""Versioned prompt registry: prompts are YAML files, never hard-coded strings.

Each file in registry/prompts/ holds ONE version of ONE prompt:

    registry/prompts/<prompt_id>@<version>.yaml      e.g. triage@1.2.0.yaml

Required fields (assignment Part B, constraint 5):
    id, version (semver), owner, description, task_type, input_schema, output_schema,
    template, model_variants, default_params, changelog, created_at

API:
    reg = Registry()
    reg.list()                                   -> [("triage", "1.2.0"), ...]
    reg.versions("triage")                       -> ["1.0.0", "1.2.0"]
    p = reg.get("triage", version="1.2.0", model="qwen3-32b")   # version=None -> latest
    messages = p.render(input_obj)               # validated input -> chat messages
    p.input_model, p.output_model                # Pydantic classes
    p.params                                     # default_params merged with the model variant
"""
from __future__ import annotations

import datetime as _dt
import importlib
import json
import os
import pathlib
import re
from dataclasses import dataclass, field
from typing import Any

import yaml
from jinja2 import Environment, StrictUndefined

ROOT = pathlib.Path(__file__).resolve().parents[1]
PROMPT_DIR = pathlib.Path(os.environ.get("REGISTRY_PROMPT_DIR", ROOT / "registry" / "prompts"))
REQUIRED = ["id", "version", "owner", "description", "task_type", "input_schema", "output_schema",
            "template", "model_variants", "default_params", "changelog", "created_at"]
SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
# keys of a model variant that are LLM call parameters; everything else is a behaviour switch
CALL_PARAMS = {"temperature", "max_tokens", "top_p", "seed", "reasoning_effort", "response_format"}


def semver_key(v: str) -> tuple[int, int, int]:
    m = SEMVER.match(v)
    if not m:
        raise ValueError(f"version {v!r} is not semver (MAJOR.MINOR.PATCH)")
    return tuple(int(x) for x in m.groups())


def import_object(path: str):
    """'schemas.triage.TriageOutput' -> the class."""
    module, _, name = path.rpartition(".")
    return getattr(importlib.import_module(module), name)


_env = Environment(undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True)
_env.filters["tojson"] = lambda v, indent=None: json.dumps(v, indent=indent, ensure_ascii=False)


@dataclass
class Prompt:
    spec: dict
    model: str | None = None
    variant: dict = field(default_factory=dict)

    id = property(lambda s: s.spec["id"])
    version = property(lambda s: s.spec["version"])
    task_type = property(lambda s: s.spec["task_type"])

    @property
    def input_model(self):
        return import_object(self.spec["input_schema"])

    @property
    def output_model(self):
        return import_object(self.spec["output_schema"])

    @property
    def params(self) -> dict:
        """LLM call parameters: default_params overridden by the model variant."""
        p = dict(self.spec.get("default_params") or {})
        p.update({k: v for k, v in self.variant.items() if k in CALL_PARAMS})
        return p

    @property
    def switches(self) -> dict:
        """Model-specific behaviour (e.g. strip_think_tags, json_mode, system_suffix)."""
        return {k: v for k, v in self.variant.items() if k not in CALL_PARAMS}

    def context(self, input_obj) -> dict:
        """Variables available to the template: the prompt's own `vars`, the input fields
        (as `input` and flattened), and the output JSON schema."""
        data = input_obj.model_dump(mode="json") if hasattr(input_obj, "model_dump") else dict(input_obj)
        ctx = dict(self.spec.get("vars") or {})
        ctx.update(data)
        ctx["input"] = data
        ctx["output_json_schema"] = json.dumps(self.output_model.model_json_schema(), indent=1)
        ctx["few_shots"] = self.spec.get("few_shots") or []
        return ctx

    def render(self, input_obj) -> list[dict]:
        """Render to chat messages. The template may contain a `system` and a `user` part;
        a plain string template becomes a single user message."""
        t = self.spec["template"]
        ctx = self.context(input_obj)
        if isinstance(t, dict):
            msgs = []
            if t.get("system"):
                sys_txt = _env.from_string(t["system"]).render(**ctx)
                if self.switches.get("system_suffix"):
                    sys_txt += "\n" + self.switches["system_suffix"]
                msgs.append({"role": "system", "content": sys_txt})
            msgs.append({"role": "user", "content": _env.from_string(t["user"]).render(**ctx)})
            return msgs
        return [{"role": "user", "content": _env.from_string(t).render(**ctx)}]

    def static_text(self) -> str:
        """Everything in the prompt that is not per-request input: system + user template,
        variables (business rules, policies) and few-shot examples. Used by token_count.py."""
        t = self.spec["template"]
        parts = [t.get("system", ""), t.get("user", "")] if isinstance(t, dict) else [t]
        parts += [yaml.safe_dump(self.spec.get("vars") or {}, allow_unicode=True, sort_keys=False)]
        parts += [json.dumps(fs, ensure_ascii=False) for fs in (self.spec.get("few_shots") or [])]
        return "\n".join(p for p in parts if p)


class Registry:
    def __init__(self, prompt_dir: pathlib.Path = PROMPT_DIR):
        self.specs: dict[str, dict[str, dict]] = {}
        for f in sorted(pathlib.Path(prompt_dir).glob("*.yaml")):
            spec = yaml.safe_load(f.read_text(encoding="utf-8"))
            if not spec or spec.get("template_example"):      # skip the documented example file
                continue
            missing = [k for k in REQUIRED if k not in spec]
            if missing:
                raise ValueError(f"{f.name}: missing fields {missing}")
            semver_key(str(spec["version"]))
            spec["version"] = str(spec["version"])
            if isinstance(spec["created_at"], (_dt.date, _dt.datetime)):
                spec["created_at"] = spec["created_at"].isoformat()
            self.specs.setdefault(spec["id"], {})
            if spec["version"] in self.specs[spec["id"]]:
                raise ValueError(f"duplicate {spec['id']}@{spec['version']}")
            self.specs[spec["id"]][spec["version"]] = spec

    def list(self) -> list[tuple[str, str]]:
        return [(pid, v) for pid in sorted(self.specs) for v in self.versions(pid)]

    def versions(self, prompt_id: str) -> list[str]:
        return sorted(self.specs[prompt_id], key=semver_key)

    def get(self, prompt_id: str, version: str | None = None, model: str | None = None) -> Prompt:
        if prompt_id not in self.specs:
            raise KeyError(f"unknown prompt {prompt_id!r}; known: {sorted(self.specs)}")
        version = version or self.versions(prompt_id)[-1]
        if version not in self.specs[prompt_id]:
            raise KeyError(f"{prompt_id} has no version {version}; known: {self.versions(prompt_id)}")
        spec = self.specs[prompt_id][version]
        variant = (spec.get("model_variants") or {}).get(model, {}) if model else {}
        return Prompt(spec=spec, model=model, variant=variant or {})


if __name__ == "__main__":
    reg = Registry()
    for pid, v in reg.list():
        s = reg.specs[pid][v]
        print(f"{pid}@{v:<8} {s['task_type']:<16} owner={s['owner']}  models={list((s['model_variants'] or {}).keys())}")
