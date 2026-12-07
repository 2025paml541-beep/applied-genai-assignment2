"""Evaluate the batch rerun benchmark against local Ollama models."""

import argparse
import csv
import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from time import perf_counter

import requests
import yaml
from pydantic import ValidationError

from eval.metrics import summarize
from registry.registry import ROOT, Registry, schema


def request_settings(prompt, model, config):
    overrides = prompt.model_variants.get(model, {})
    variant = {**config, **overrides}
    settings = {"options": {"temperature": 0, "seed": 42, "num_predict": 2048, **prompt.default_params,
                            **config.get("options", {}), **overrides.get("options", {})}}
    if "think" in variant:
        settings["think"] = variant["think"]
    return settings, variant.get("strip_think", False)


def run_case(prompt, messages, expected, model, config, endpoint):
    output = schema(prompt.output_schema)
    settings, strip_think = request_settings(prompt, model, config)
    body = {"model": model, "messages": messages, "stream": False, **settings,
            "format": output.model_json_schema()}
    started = perf_counter()
    row = dict(first_pass_valid=False, valid=False, exact_match=False, rule_violations=0, raw=None,
               failure=None, error=None, input_tokens=None, output_tokens=None, field_matches={},
               actual=None, repair=None)
    try:
        response = requests.post(f"{endpoint}/api/chat", json=body, timeout=240)
        response.raise_for_status()
        reply = response.json()
        row.update(raw=reply["message"]["content"], input_tokens=reply.get("prompt_eval_count"),
                   output_tokens=reply.get("eval_count"))
        candidate = row["raw"]
        try:
            result = output.model_validate_json(candidate)
            row["first_pass_valid"] = True
        except ValidationError:
            if not strip_think:
                raise
            candidate, removed = re.subn(r"^\s*<think>[\s\S]*?</think>\s*", "", candidate, count=1)
            if not removed:
                raise
            row["repair"] = "strip_think"
            result = output.model_validate_json(candidate)
        actual = result.model_dump(mode="json")
        row.update(valid=True, actual=actual, exact_match=actual == expected,
                   field_matches={field: actual.get(field) == value for field, value in expected.items()})
    except ValidationError as error:
        errors = error.errors(include_input=False, include_context=False, include_url=False)
        row.update(failure="schema", error=errors,
                   rule_violations=sum(item["type"].startswith("rule_") for item in errors))
    except (requests.RequestException, KeyError, TypeError, ValueError) as error:
        row.update(failure="endpoint", error=str(error))
    row["latency_s"] = perf_counter() - started
    return row


def write_summary(path, report):
    path.with_name(path.name + ".json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    with path.with_name(path.name + ".csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(report[0]))
        writer.writeheader()
        for row in report:
            writer.writerow({key: json.dumps(value) if isinstance(value, dict) else value
                             for key, value in row.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", nargs="+", default=[])
    parser.add_argument("--prompt-id", help="Evaluate every version of just this prompt")
    parser.add_argument("--prompt-version", help="Evaluate this version wherever it exists")
    parser.add_argument("--gold", type=Path, default=ROOT / "data" / "golden_set.jsonl")
    parser.add_argument("--out", type=Path, default=ROOT / "eval" / "results")
    parser.add_argument("--endpoint", help="Override the model's Ollama endpoint")
    parser.add_argument("--check", action="store_true", help="Validate prompts and cases without model calls")
    args = parser.parse_args()
    registry = Registry()
    config = yaml.safe_load((ROOT / "models" / "config.yaml").read_text(encoding="utf-8"))
    if set(args.model) - config.keys():
        parser.error("Select model tags defined in models/config.yaml.")
    if not args.gold.is_file():
        parser.error(f"Build the golden-set file before evaluating: {args.gold}")
    gold_bytes = args.gold.read_bytes()
    cases = [json.loads(line) for line in gold_bytes.decode("utf-8").splitlines() if line.strip()]
    if len({case["id"] for case in cases}) != len(cases):
        parser.error("Golden case IDs must be unique.")
    tasks = defaultdict(list)
    for prompt_id, version in registry.list():
        if args.prompt_id and args.prompt_id != prompt_id:
            continue
        if args.prompt_version and version != args.prompt_version:
            continue
        prompt = registry.get(prompt_id, version)
        for case in cases:
            if case["prompt_id"] == prompt_id:
                expected = schema(prompt.output_schema).model_validate(case["expected"]).model_dump(mode="json")
                messages = registry.render(prompt_id, version, case["input"])
                tasks[prompt_id, version].append((case, messages, expected))
    unmatched = {case["prompt_id"] for case in cases} - {prompt_id for prompt_id, _ in registry.list()}
    if unmatched:
        parser.error(f"Unregistered prompt IDs: {sorted(unmatched)}")
    if not tasks:
        parser.error("No prompt versions match any golden cases.")
    print(f"Validated {sum(map(len, tasks.values()))} case/version combinations.")
    if args.check:
        return 0
    models = args.model or [model for model, options in config.items() if options.get("include_by_default", True)]
    endpoints = {model: (args.endpoint or config[model].get("endpoint", "http://localhost:11434")).rstrip("/")
                 for model in models}
    installed = {}
    unavailable = []
    for model, endpoint in endpoints.items():
        try:
            if endpoint not in installed:
                response = requests.get(f"{endpoint}/api/tags", timeout=10)
                response.raise_for_status()
                installed[endpoint] = {entry["name"]: entry for entry in response.json()["models"]}
        except (requests.RequestException, KeyError, TypeError, ValueError) as error:
            parser.error(f"Could not list Ollama models at {endpoint}: {error}")
        if model not in installed[endpoint]:
            unavailable.append(f"{model} at {endpoint}")
    if unavailable:
        parser.error("Ollama models missing: " + ", ".join(unavailable)
                     + ". Install the missing tags or select an installed model with --model.")

    args.out.mkdir(parents=True, exist_ok=True)
    endpoint_failures = 0
    for model in models:
        report = []
        name = model.replace(":", "-")
        started_at = datetime.now(timezone.utc).isoformat()
        with (args.out / f"{name}.jsonl").open("w", encoding="utf-8") as stream:
            for (prompt_id, version), items in tasks.items():
                prompt = registry.get(prompt_id, version)
                rows = []
                for case, messages, expected in items:
                    row = run_case(prompt, messages, expected, model, config[model], endpoints[model])
                    row.update(model=model, prompt_id=prompt_id, version=version, case_id=case["id"],
                               category=case["category"], expected=expected)
                    stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                    stream.flush()
                    rows.append(row)
                metrics = summarize(rows)
                endpoint_failures += metrics["endpoint_failures"]
                report.append(dict(prompt_id=prompt_id, version=version, model=model, **metrics))
                print(f"{model} {prompt_id}@{version}: {len(rows)} cases, "
                      f"{metrics['after_repair_validity']:.0%} valid, "
                      f"{metrics['exact_match']:.0%} exact.", flush=True)
        write_summary(args.out / f"{name}-summary", report)
        metadata = {
            "started_at_utc": started_at,
            "finished_at_utc": datetime.now(timezone.utc).isoformat(),
            "model": installed[endpoints[model]][model],
            "endpoint": endpoints[model],
            "gold_sha256": sha256(gold_bytes).hexdigest(),
            "settings": {
                f"{prompt_id}@{version}": request_settings(registry.get(prompt_id, version), model, config[model])[0]
                for prompt_id, version in tasks
            },
            "cases": sum(map(len, tasks.values())),
        }
        (args.out / f"{name}-run.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    if endpoint_failures:
        print(f"Recorded {endpoint_failures} endpoint failures. Inspect the per-case logs.")
    return int(bool(endpoint_failures))


if __name__ == "__main__":
    raise SystemExit(main())
