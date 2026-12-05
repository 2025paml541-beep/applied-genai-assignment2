"""Self-test of registry + evaluation harness with the mock model (no API calls, no real content).

    python tests/test_harness.py
"""
import os, pathlib, subprocess, sys, json, csv, shutil

ROOT = pathlib.Path(__file__).resolve().parents[1]
env = dict(os.environ, REGISTRY_PROMPT_DIR=str(ROOT / "tests" / "fixtures" / "prompts"))
results = ROOT / "eval" / "results" / "mock"
shutil.rmtree(results, ignore_errors=True)
summary = ROOT / "eval" / "results" / "summary.csv"
before = summary.read_text(encoding="utf-8") if summary.exists() else None
r = subprocess.run([sys.executable, "eval/evaluate.py", "--model", "mock", "--golden",
                    "tests/fixtures/golden_demo.jsonl"], cwd=ROOT, env=env, capture_output=True, text=True)
print(r.stdout[-1500:], r.stderr[-1500:])
assert r.returncode == 0, "evaluate.py failed"
recs = [json.loads(l) for l in open(results / "demo_alert@1.0.0.jsonl", encoding="utf-8")]
by = {x["case_id"]: x for x in recs}
assert by["demo-001"]["first_pass_valid"] and by["demo-001"]["scores"]["label:level"] == ["high", "high"]
assert not by["demo-002"]["first_pass_valid"] and by["demo-002"]["repaired"] and not by["demo-002"]["after_repair_valid"], \
    "business-rule validator should reject high level without a window, and repair is attempted"
assert not by["demo-003"]["input_valid"], "invalid input must be rejected before calling the model"
row = list(csv.DictReader(open(summary, encoding="utf-8")))[-1]
assert row["schema_valid_first_pass"] == "0.5" and row["input_rejected"] == "1", row
# leave the real results untouched
shutil.rmtree(results, ignore_errors=True)
if before is None:
    summary.unlink()
else:
    summary.write_text(before, encoding="utf-8")
print("harness self-test passed")
