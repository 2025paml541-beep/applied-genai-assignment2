"""Build and optionally evaluate the golden set from individual JSON case files."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile

from pydantic import BaseModel, ConfigDict, Field

from registry.registry import ROOT, Registry, schema

CASE_SOURCE = ROOT / "data" / "cases"
EDGE_CATEGORIES = {"ambiguous", "missing_information", "out_of_scope", "prompt_injection", "long_input"}


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(min_length=1)
    prompt_id: str = Field(min_length=1)
    category: str = Field(min_length=1)
    input: dict
    expected: dict


def build(source: Path, output: Path, registry: Registry) -> int:
    paths = sorted(source.glob("*.json"))
    if len(paths) < 20:
        raise ValueError(f"Expected at least 20 case JSON files in {source}. Found {len(paths)}.")

    versions = {}
    for prompt_id, version in registry.list():
        versions.setdefault(prompt_id, []).append(version)
    cases = {}
    for path in paths:
        try:
            case = Case.model_validate_json(path.read_text(encoding="utf-8-sig"))
            if case.id in cases:
                raise ValueError(f"Duplicate case ID {case.id!r}")
            if case.prompt_id not in versions:
                raise ValueError(f"Unregistered prompt {case.prompt_id!r}")
            for version in versions[case.prompt_id]:
                prompt = registry.get(case.prompt_id, version)
                schema(prompt.input_schema).model_validate(case.input)
                schema(prompt.output_schema).model_validate(case.expected)
            cases[case.id] = case
        except ValueError as error:
            raise ValueError(f"{path.name}: {error}") from error

    if sum(case.category in EDGE_CATEGORIES for case in cases.values()) < 4:
        raise ValueError("Expected at least four edge cases with a supported edge category.")
    uncovered = versions.keys() - {case.prompt_id for case in cases.values()}
    if uncovered:
        raise ValueError(f"Registered prompts without cases: {', '.join(sorted(uncovered))}")

    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            for case in cases.values():
                stream.write(json.dumps(case.model_dump(mode="json"), ensure_ascii=False) + "\n")
            stream.close()
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
    return len(cases)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=CASE_SOURCE)
    parser.add_argument("--gold", type=Path, default=ROOT / "data" / "golden_set.jsonl")
    parser.add_argument("--evaluate", action="store_true")
    parser.add_argument("--model", nargs="+", help="Limit evaluation to selected model tags")
    parser.add_argument("--endpoint", help="Override the configured Ollama endpoint for evaluation")
    parser.add_argument("--out", type=Path, help="Override the model evaluation results directory")
    args = parser.parse_args()
    try:
        count = build(args.source, args.gold, Registry())
    except (OSError, ValueError) as error:
        parser.error(str(error))

    print(f"Wrote {count} validated cases to {args.gold}", flush=True)
    if not args.evaluate:
        return 0
    command = [sys.executable, "-m", "eval.evaluate", "--gold", str(args.gold.resolve())]
    if args.model:
        command.extend(["--model", *args.model])
    if args.endpoint:
        command.extend(["--endpoint", args.endpoint])
    if args.out:
        command.extend(["--out", str(args.out.resolve())])
    return subprocess.run(command, cwd=ROOT, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
