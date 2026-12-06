# Working notes (to do before submission; delete this file before submitting)

## Pending (updated 2026-12-06)

Done: prompts (8,777 tokens), rules R1–R4 + C1, golden set (20 cases), data statement, prices, declaration,
evaluation on all three models, report tables.

1. **Decide on DeepSeek:** keep the current run (13 of 26 cases ran out of the 2,048-token budget; a valid
   finding about reasoning models) or re-run on your Mac with a larger budget:
   `python eval/evaluate.py --model deepseek-r1-8b --prompt all --prompt-version all --max-tokens 8192`
   (slower; the override is recorded in summary.csv), then `python tools/report_tables.py --baseline
   gpt-oss-20b --candidate qwen3.8-27b` and refresh the tables in `docs/report.md`.
2. **Write the [Write] sections of `docs/report.md`:** anchor (process, pain point, "correct"), versioning
   policy, prompt-engineering choices, why R3, golden-set provenance, your Mac's hardware, error analysis with
   2–3 annotated examples, migration plan or per-prompt model choice, reflection. Keep it ≤ 8 pages.
3. **Export the report to `report.pdf`** in this folder (e.g. `pandoc docs/report.md -o report.pdf`, or
   paste into a document editor and save as PDF).
4. **Before submitting:** delete this file, mark PR #3 ready for review, get it merged.

## How to write each prompt slot

| Slot | What to write | Fixes |
|---|---|---|
| `role` | Who the model is, what this step does in your process, who reads the output | Vague answers |
| `business_rules` | Rules with an ID, a condition and an outcome | Rule violations |
| `output_guidance` | Per field: meaning, allowed values, **how to choose between similar values**, edge cases | Wrong labels |
| `few_shots` | 2–3 full input → output examples, one borderline | Format errors, borderline decisions |

Pattern (other domain, IT tickets) for the "X vs Y" lines that fix label confusion:

```yaml
output_guidance: |
  severity:
    S1 = production down or money cannot move. Example: API returns 5xx for all partners.
    S2 = degraded but working, or one partner affected. Example: latency 3x normal.
    If two levels seem possible, choose the higher one and say why in rationale.
  category:
    "outage" vs "performance": outage = requests FAIL; performance = requests SUCCEED but slowly.
```

Few-shots: use borderline situations, and **never copy golden-set cases** into them.

Rough token sizes per prompt: template + schema ~200, role ~80, rules ~150, guidance ~300, 2–3 few-shots
~450, so ~1,100 per prompt and well over 4,000 across 5 files, with no padding.

## Two versions of policy_validator (R3 is the only rule difference)

1. Write v1.0.0 fully, with R1 + R2 only (no R3 in rules, guidance or examples).
2. `cp registry/prompts/policy_validator@1.0.0.yaml registry/prompts/policy_validator@1.1.0.yaml`
3. In v1.1.0 change only: `version`, add the R3 line, changelog line, `created_at`.
4. `diff registry/prompts/policy_validator@1.0.0.yaml registry/prompts/policy_validator@1.1.0.yaml`
5. `python eval/evaluate.py --model all --prompt policy_validator --prompt-version all`, then
   `python tools/report_tables.py` → "Version comparison" table.

Suggested order: anomaly_classifier → policy_validator v1.0.0 → copy to v1.1.0 → txn_extractor →
case_summarizer, running `python token_count.py` after each.
