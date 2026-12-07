"""Build summary, category, error, and repeat stability tables without model calls."""

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean

from eval.metrics import summarize

RESULTS = Path(__file__).resolve().parent / "results" / "extended"
GROUP_COLUMNS = ("model", "prompt_id", "version")
ERROR_COLUMNS = (
    "run", *GROUP_COLUMNS, "case_id", "category", "outcome", "mismatched_fields",
    "expected", "actual", "error", "repair",
)
STABILITY_COLUMNS = (
    *GROUP_COLUMNS, "runs", "run_count", "main_cases", "matched_cases", "case_coverage",
    "all_valid_rate", "identical_valid_output_rate", "always_exact_rate",
)


def group_by(rows, columns):
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(row[column] for column in columns)].append(row)
    return groups


def load_run(directory):
    rows = []
    seen = set()
    for path in sorted(directory.glob("*.jsonl")):
        manifest = path.with_name(path.stem + "-run.json")
        summary = path.with_name(path.stem + "-summary.json")
        if manifest.is_file():
            completed_cases = json.loads(manifest.read_text(encoding="utf-8"))["cases"]
        elif summary.is_file():
            completed_cases = sum(row["cases"] for row in json.loads(summary.read_text(encoding="utf-8")))
        else:
            raise ValueError(f"{path}: no completed model run summary")
        start = len(rows)
        with path.open(encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                    key = tuple(row[column] for column in (*GROUP_COLUMNS, "case_id"))
                    if key in seen:
                        raise ValueError(f"Duplicate model, prompt, version and case: {key}")
                except (KeyError, TypeError, ValueError) as exc:
                    raise ValueError(f"{path}:{line_number}: {exc}") from exc
                seen.add(key)
                rows.append(row)
        if len(rows) - start != completed_cases:
            raise ValueError(f"{path}: logged case count differs from the completed model run")
    return rows


def summary_table(rows, columns):
    return [
        {**dict(zip(columns, key)), **summarize(group)}
        for key, group in sorted(group_by(rows, columns).items())
    ]


def error_table(runs):
    for run, rows in runs.items():
        for row in rows:
            if row["exact_match"]:
                continue
            changed = sorted(field for field, match in row["field_matches"].items() if not match)
            if row["failure"] == "endpoint":
                outcome = "endpoint_failure"
            elif row["rule_violations"]:
                outcome = "business_rule_failure"
            elif not row["valid"]:
                outcome = "schema_failure"
            elif {"decision", "status"} & set(changed):
                outcome = "wrong_decision"
            else:
                outcome = "wrong_fields"
            yield {
                "run": run,
                **{column: row[column] for column in (*GROUP_COLUMNS, "case_id", "category")},
                "outcome": outcome,
                "mismatched_fields": changed,
                **{column: row[column] for column in ("expected", "actual", "error", "repair")},
            }


def stability_table(runs):
    """Compare common cases for groups present in main and at least one repeat."""
    by_group = defaultdict(dict)
    for name, rows in runs.items():
        for group, group_rows in group_by(rows, GROUP_COLUMNS).items():
            by_group[group][name] = {row["case_id"]: row for row in group_rows}

    for group, repeats in sorted(by_group.items()):
        if "main" not in repeats or len(repeats) < 2:
            continue
        cases = set.intersection(*(set(run) for run in repeats.values()))
        comparisons = [[run[case] for run in repeats.values()] for case in sorted(cases)]
        all_valid = [all(row["valid"] for row in items) for items in comparisons]
        identical = [
            valid and all(row["actual"] == items[0]["actual"] for row in items)
            for valid, items in zip(all_valid, comparisons)
        ]
        always_exact = [all(row["exact_match"] for row in items) for items in comparisons]
        yield {
            **dict(zip(GROUP_COLUMNS, group)),
            "runs": list(repeats),
            "run_count": len(repeats),
            "main_cases": len(repeats["main"]),
            "matched_cases": len(cases),
            "case_coverage": len(cases) / len(repeats["main"]),
            "all_valid_rate": mean(all_valid) if cases else None,
            "identical_valid_output_rate": mean(identical) if cases else None,
            "always_exact_rate": mean(always_exact) if cases else None,
        }


def write_csv(path, columns, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({
                key: json.dumps(value, ensure_ascii=False, sort_keys=True)
                if isinstance(value, (dict, list)) else value
                for key, value in row.items()
            })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, default=RESULTS / "runs")
    parser.add_argument("--out", type=Path, default=RESULTS)
    args = parser.parse_args()
    try:
        directories = [args.runs / "main", *sorted(args.runs.glob("repeat-*"))]
        fingerprints = {
            json.loads(path.read_text(encoding="utf-8"))["gold_sha256"]
            for directory in directories for path in directory.glob("*-run.json")
        }
        if len(fingerprints) > 1:
            raise ValueError("Run manifests refer to different golden sets.")
        runs = {directory.name: load_run(directory) for directory in directories}
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    main_rows = runs["main"]
    if not main_rows:
        parser.error(f"No per-case logs found in {args.runs / 'main'}")
    runs = {name: rows for name, rows in runs.items() if rows}

    summary = summary_table(main_rows, GROUP_COLUMNS)
    categories = summary_table(main_rows, (*GROUP_COLUMNS, "category"))
    args.out.mkdir(parents=True, exist_ok=True)
    write_csv(args.out / "summary.csv", tuple(summary[0]), summary)
    write_csv(args.out / "by_category.csv", tuple(categories[0]), categories)
    write_csv(args.out / "error_analysis.csv", ERROR_COLUMNS, error_table(runs))
    write_csv(args.out / "stability.csv", STABILITY_COLUMNS, stability_table(runs))
    print(f"Analysed {len(main_rows)} main rows and {len(runs) - 1} repeat runs in {args.out}.")


if __name__ == "__main__":
    main()
