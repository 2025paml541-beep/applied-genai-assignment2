"""Summarize per-case records for one prompt version and model."""

from math import ceil
from statistics import mean, median


def summarize(rows):
    latencies = sorted(row["latency_s"] for row in rows)
    fields = sorted({field for row in rows for field in row["expected"]})
    classes = {field: class_scores(rows, field) for field in ("decision", "status") if field in fields}
    return {
        "cases": len(rows),
        "first_pass_validity": mean(row["first_pass_valid"] for row in rows),
        "after_repair_validity": mean(row["valid"] for row in rows),
        "exact_match": mean(row["exact_match"] for row in rows),
        "schema_failures": sum(row["failure"] == "schema" for row in rows),
        "endpoint_failures": sum(row["failure"] == "endpoint" for row in rows),
        "business_rule_violations": sum(row["rule_violations"] for row in rows),
        "field_accuracy": {field: mean(row["field_matches"].get(field, False) for row in rows)
                           for field in fields},
        "classification": classes,
        "evidence_ref_micro_f1": evidence_ref_f1(rows) if "source_refs" in fields else None,
        "handoff_contract_match": mean(
            all(row["field_matches"].get(field, False) for field in ("status", "receiving_queue", "next_step"))
            for row in rows
        ) if "receiving_queue" in fields else None,
        "p50_s": median(latencies),
        "p95_s": latencies[ceil(len(latencies) * .95) - 1],
        "mean_input_tokens": token_mean(rows, "input_tokens"),
        "mean_output_tokens": token_mean(rows, "output_tokens"),
    }


def class_scores(rows, field):
    expected = [row["expected"][field] for row in rows]
    predicted = [(row["actual"] or {}).get(field) for row in rows]
    scores = []
    labels = set(expected) | (set(predicted) - {None})
    for label in labels:
        correct = sum(gold == guess == label for gold, guess in zip(expected, predicted))
        count = expected.count(label) + predicted.count(label)
        scores.append(2 * correct / count)
    return {
        "accuracy": mean(gold == guess for gold, guess in zip(expected, predicted)),
        "macro_f1": mean(scores),
    }


def evidence_ref_f1(rows):
    correct = possible = 0
    for row in rows:
        expected = set(row["expected"]["source_refs"])
        predicted = set((row["actual"] or {}).get("source_refs", []))
        correct += len(expected & predicted)
        possible += len(expected) + len(predicted)
    return 2 * correct / possible if possible else None


def token_mean(rows, key):
    counts = [row[key] for row in rows if row[key] is not None]
    return mean(counts) if counts else None
