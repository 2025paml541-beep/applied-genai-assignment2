# Working notes (to do before submission; delete this file before submitting)

## Pending

1. **Prompt instructions** in all 5 files in `registry/prompts/`: `role`, `business_rules` (your own words),
   `output_guidance`, 2–3 `few_shots` each. Cover what the baseline run got wrong: severity definitions
   (P1/P2/P3), structuring vs velocity spike, hold vs manual review for P2, when to contact the customer.
   Target 500+ tokens per prompt and 4,000+ total (`python token_count.py`; baseline is 838).
2. **Decisions:**
   - [ ] `ext-003` / `cls-004` / `val-004`: keep IMPS (real limit 5,00,000 per payment) or switch to NEFT?
   - [ ] Structuring below 10 lakh: compliance review too (new R4)?
   - [ ] Escalation team for P2 holds (`val-003`, `val-004` have none)?
   - [ ] R2 for INR only (current code)?
   - [ ] normal → allow (inferred from your labels, coded in R3)?
3. **Check `# assumed` values** in `data/golden_src/*.yaml` (profiles, timings, confidence, flag names).
4. **Schema** `schemas/payments.py`: rails, KYC tiers, anomaly types; any extra validators.
5. **`data/DATA_STATEMENT.md`**: one paragraph in your words (synthetic data following the real schema).
6. **Prices** in `models/config.yaml` (groq.com/pricing); the Qwen entry still has the old model's price.
7. **Runs:** DeepSeek on your Mac, then re-run Qwen and gpt-oss after the instructions are written:
   `python eval/evaluate.py --model all --prompt all --prompt-version all`, then push `eval/results/`.
8. **Report** (≤ 8 pages): error analysis, migration plan or per-prompt model choice, reflection, AI-use
   declaration (draft in README; check it matches what you did). Tables: `python tools/report_tables.py
   --baseline gpt-oss-20b --candidate qwen3.8-27b`.
9. **Mark PR #3 ready** and get it merged.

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
