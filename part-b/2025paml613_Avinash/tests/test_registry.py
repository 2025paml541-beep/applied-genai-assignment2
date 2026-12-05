"""Registry checks: load/list/get/render API, versioning, model variants, parsing, and the load-time contract.

    python tests/test_registry.py        # no pytest needed; exits non-zero on failure
"""
from __future__ import annotations

import json
import pathlib
import shutil
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import yaml  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from registry import Registry  # noqa: E402
from registry.registry import PROMPTS_DIR  # noqa: E402

RESULTS = []


def check(name, fn):
    try:
        detail = fn()
        ok = True
    except AssertionError as e:
        ok, detail = False, f"assertion failed {e}"
    except Exception as e:  # noqa: BLE001
        ok, detail = False, f"{type(e).__name__}: {str(e)[:120]}"
    RESULTS.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f": {detail}" if detail else ""))


def expect_error(fn, *errors):
    try:
        fn()
    except errors as e:
        return f"rejected ({type(e).__name__}: {str(e).splitlines()[0][:90]})"
    raise AssertionError("expected an error, got none")


def temp_registry(mutate=None, extra_versions=()):
    """Copy the prompts to a temp dir, optionally edit one entry or add new versions of request_extractor."""
    d = pathlib.Path(tempfile.mkdtemp())
    for f in PROMPTS_DIR.glob("*.yaml"):
        shutil.copy(f, d / f.name)
    src = d / "request_extractor-1.0.0.yaml"
    doc = yaml.safe_load(src.read_text(encoding="utf-8"))
    if mutate:
        mutate(doc)
        src.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    for v in extra_versions:
        new = {**doc, "version": v, "changelog": [{"version": v, "date": "2026-12-04", "author": "test",
                                                    "change": "Test-only copy to check version resolution."}]}
        (d / f"request_extractor-{v}.yaml").write_text(yaml.safe_dump(new, sort_keys=False), encoding="utf-8")
    return d


def main():
    reg = Registry()
    shot = reg.entry("request_extractor").few_shots[0]

    # ---- API ------------------------------------------------------------------------------------------------------
    check("load: 4 prompts with distinct roles", lambda: (
        assert_(reg.ids() == ["approval_router", "plan_generator", "policy_validator", "request_extractor"]),
        f"{reg.list()}")[1])
    check("every entry carries the required metadata", lambda: [
        assert_(all(getattr(reg.entry(i), f) for f in ("id", "version", "owner", "description", "task_type",
                                                        "input_schema", "output_schema", "template", "model_variants",
                                                        "default_params", "changelog", "created_at")))
        for i in reg.ids()] and None)
    check("get(id, version, model) merges default_params with the variant", lambda: (
        assert_(reg.get("policy_validator", "1.0.0", "gpt-oss-20b").params ==
                {"temperature": 0.0, "max_tokens": 2048, "seed": 42, "reasoning_effort": "low",
                 "response_format": {"type": "json_object"}}), None)[1])
    check("unknown model falls back to default_params", lambda: assert_(
        reg.get("policy_validator", model="some-new-model").params == reg.entry("policy_validator").default_params))

    def render_default():
        msgs = reg.render("request_extractor", shot.input)
        assert [m["role"] for m in msgs] == ["system", "user", "assistant", "user", "assistant", "user"]
        assert "RITM0020001" in msgs[-1]["content"] and '"$defs"' in msgs[0]["content"]
        return f"{len(msgs)} messages, system prompt carries the JSON Schema contract"
    check("render: system + few-shot turns + case", render_default)

    def render_deepseek():
        msgs = reg.render("request_extractor", shot.input, model="deepseek-r1-7b")
        assert msgs[0]["role"] == "user" and "intake extractor" in msgs[0]["content"]
        return "system prompt merged into the first user turn"
    check("render: DeepSeek variant has no system message", render_deepseek)
    check("render: invalid input rejected by the input schema", lambda: expect_error(
        lambda: reg.render("request_extractor", {"request_id": "INC123", "form": {}, "description": "x"}),
        ValidationError))

    # ---- parsing ----------------------------------------------------------------------------------------------------
    p = reg.get("request_extractor", model="deepseek-r1-7b")
    good = json.dumps(shot.output)
    check("parse: strips <think> and ``` fences", lambda: (
        assert_(p.parse(f"<think>reasoning...</think>\n```json\n{good}\n```", shot.input).app_id == "APP-20117"), None)[1])
    check("parse: invalid JSON raises", lambda: expect_error(lambda: p.parse("{not json", shot.input), json.JSONDecodeError))
    check("parse: business rule applied to the reply", lambda: expect_error(
        lambda: p.parse(json.dumps({**shot.output, "manager_approval_ref": None}), shot.input), ValidationError))

    # ---- versioning ---------------------------------------------------------------------------------------------------
    def versions():
        real = Registry().versions("request_extractor")
        r = Registry(temp_registry(extra_versions=("1.10.0", "1.9.0")))
        vs = r.versions("request_extractor")
        assert vs == real + ["1.9.0", "1.10.0"], vs                             # semver order, not string order
        assert r.get("request_extractor").entry.version == "1.10.0"             # default = latest
        assert r.get("request_extractor", "1.0.0").entry.version == "1.0.0"
        return "latest = 1.10.0; pinned 1.0.0 still resolvable"
    check("versions: semver ordering, latest by default, pinning", versions)
    check("versions: unknown version raises", lambda: expect_error(lambda: reg.get("request_extractor", "9.9.9"), KeyError))

    # ---- load-time contract ---------------------------------------------------------------------------------------
    def undeclared(doc):
        doc["template"]["user"] += "\n{{ routing_table }}"
    check("contract: undeclared template variable", lambda: expect_error(
        lambda: Registry(temp_registry(undeclared)), ValueError))

    def bad_semver(doc):
        doc["version"] = "v1"
    check("contract: non-semver version", lambda: expect_error(lambda: Registry(temp_registry(bad_semver)), ValidationError))

    def bad_shot(doc):
        doc["few_shots"][0]["output"]["archetype"] = "virtual-machine"
    check("contract: few-shot output that breaks the output schema", lambda: expect_error(
        lambda: Registry(temp_registry(bad_shot)), ValidationError))

    def no_changelog(doc):
        doc["changelog"] = []
    check("contract: missing changelog", lambda: expect_error(lambda: Registry(temp_registry(no_changelog)), ValidationError))

    print(f"\n{sum(RESULTS)}/{len(RESULTS)} checks passed")
    sys.exit(0 if all(RESULTS) else 1)


def assert_(cond):
    assert cond
    return True


if __name__ == "__main__":
    main()
