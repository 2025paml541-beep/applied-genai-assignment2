"""Write golden cases as small YAML files (easier to write by hand), compile them to data/golden_set.jsonl
and check them. One file per case in data/golden_src/, e.g. data/golden_src/cls-007.yaml:

    id: cls-007
    prompt_id: anomaly_classifier
    category: edge            # normal | edge | adversarial | out_of_scope | injection | long_input | missing_fields
    difficulty: hard          # easy | medium | hard
    source: "SOP 4.2 velocity limits; pattern seen in Q3 reviews"     # how the ground truth was produced
    input: {...}              # must validate against the prompt's input schema
    expected: {...}           # must validate against the output schema and break no business rule
    # expect_input_invalid: true   # for cases where the input itself must be rejected (expected: null)

    python tools/build_golden.py           # compile + check; exit code 1 if any check fails
"""
import json, pathlib, sys, collections
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pydantic import ValidationError  # noqa: E402
from registry.registry import Registry  # noqa: E402

EDGE = {"edge", "adversarial", "out_of_scope", "injection", "long_input", "missing_fields"}


def main():
    reg = Registry()
    cases, problems = [], []
    for f in sorted((ROOT / "data" / "golden_src").glob("*.yaml")):
        c = yaml.safe_load(f.read_text(encoding="utf-8"))
        cases.append(c)
        where = f"{f.name}"
        for k in ("id", "prompt_id", "category", "difficulty", "source", "input"):
            if k not in c:
                problems.append(f"{where}: missing '{k}'")
        if c.get("prompt_id") not in reg.specs:
            problems.append(f"{where}: unknown prompt_id {c.get('prompt_id')!r}")
            continue
        p = reg.get(c["prompt_id"])
        inp = None
        try:
            inp = p.input_model.model_validate(c["input"])
            if c.get("expect_input_invalid"):
                problems.append(f"{where}: marked expect_input_invalid but the input is valid")
        except ValidationError as e:
            if not c.get("expect_input_invalid"):
                problems.append(f"{where}: input invalid: {str(e).splitlines()[0]} ...")
        if c.get("expected") is not None:
            try:
                out = p.output_model.model_validate(c["expected"])
                hook = getattr(p.output_model, "business_rule_violations", None)
                if hook and inp is not None:
                    for v in hook(out, inp) or []:
                        problems.append(f"{where}: expected output breaks a business rule: {v}")
            except ValidationError as e:
                problems.append(f"{where}: expected output invalid: {e.errors()[0]['loc']} {e.errors()[0]['msg']}")
    ids = [c.get("id") for c in cases]
    for d, n in collections.Counter(ids).items():
        if n > 1:
            problems.append(f"duplicate id {d}")
    n_edge = sum(1 for c in cases if c.get("category") in EDGE)
    by_prompt = collections.Counter(c.get("prompt_id") for c in cases)
    print(f"{len(cases)} cases, {n_edge} edge/adversarial; per prompt: {dict(by_prompt)}")
    print("by category:", dict(collections.Counter(c.get("category") for c in cases)))
    if len(cases) < 20:
        problems.append(f"need at least 20 cases (have {len(cases)})")
    if n_edge < 4:
        problems.append(f"need at least 4 edge/adversarial cases (have {n_edge})")
    out = ROOT / "data" / "golden_set.jsonl"
    with open(out, "w", encoding="utf-8") as fo:
        for c in cases:
            fo.write(json.dumps(c, ensure_ascii=False, default=str) + "\n")
    print(f"wrote {out.relative_to(ROOT)}")
    for p_ in problems:
        print("PROBLEM:", p_)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
