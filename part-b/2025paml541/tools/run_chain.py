"""Run the whole chain on one transaction: extractor -> classifier -> validator -> summarizer.

    python tools/run_chain.py --model gpt-oss-20b --event data/examples/event.json --profile data/examples/profile.json

Each step's output is validated against its schema before it is passed on; the chain stops at the first
step that fails (after one repair attempt) and says where. Prints a JSON trace with tokens and latency.
"""
import argparse, json, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from eval.evaluate import run_case  # noqa: E402
from models.client import ModelClient  # noqa: E402
from registry.registry import Registry  # noqa: E402

STEPS = ["txn_extractor", "anomaly_classifier", "policy_validator", "case_summarizer"]


def run_chain(event: dict, profile: dict, model: str, versions: dict | None = None):
    reg, client, versions = Registry(), ModelClient(model), versions or {}
    trace, state = [], {"profile": profile}
    inputs = {
        "txn_extractor": lambda s: event,
        "anomaly_classifier": lambda s: {"facts": s["facts"], "profile": s["profile"]},
        "policy_validator": lambda s: {"facts": s["facts"], "profile": s["profile"], "assessment": s["assessment"]},
        "case_summarizer": lambda s: {"facts": s["facts"], "assessment": s["assessment"], "decision": s["decision"]},
    }
    keys = {"txn_extractor": "facts", "anomaly_classifier": "assessment", "policy_validator": "decision",
            "case_summarizer": "case_note"}
    for step in STEPS:
        p = reg.get(step, versions.get(step), model=model)
        rec, out = run_case(p, client, {"id": step, "input": inputs[step](state)})
        trace.append({k: rec[k] for k in ("case_id", "first_pass_valid", "after_repair_valid", "input_tokens",
                                          "output_tokens", "latency_s", "errors")} | {"rule_violations": rec.get("rule_violations")})
        if out is None:
            return {"stopped_at": step, "trace": trace, "state": state}
        state[keys[step]] = out
    return {"stopped_at": None, "trace": trace, "state": state}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--event", required=True)
    ap.add_argument("--profile", required=True)
    a = ap.parse_args()
    res = run_chain(json.load(open(a.event, encoding="utf-8")), json.load(open(a.profile, encoding="utf-8")), a.model)
    print(json.dumps(res, indent=2, ensure_ascii=False, default=str))
