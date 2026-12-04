# Data handling statement

**Source.** The use case is the material-management report used by planners in the sales and distribution
organisation: SAP tables joined per system, plant and material (plant stock, open purchase and production orders,
open sales-order and delivery requirements, consumption history and material master data). No data from the
organisation's SAP systems leaves the organisation. Every row in this repository is **synthetic**: it keeps the real
report schema (column names, units, value ranges, SAP key formats) and is designed to trigger the real business rules,
but every value was written for this assignment.

**Masking.**

| Real field | In this repository |
|---|---|
| SAP system id (SID) | Synthetic 3-character ids `S4P`, `ECP` |
| Plant (WERKS) | Synthetic codes `PL10` to `PL50` |
| Material number (MATNR) | `MAT-` plus 6 digits, not mapped to any real material |
| Material description | Generic engineering item names, no customer, supplier or project names |
| Unit price, stock value | Masked money units (MU), not a real currency and not real prices |
| Planner, owner, customer names | Not present; the prompt owner is a masked id (`shubhra.mm-analytics`) |

No personal data (names, e-mail addresses, phone numbers, employee ids), client names, real financial figures or
credentials appear in the prompts, the golden set, the few-shot examples or the evaluation logs. API keys are read
from environment variables or a git-ignored `.env` file and are never committed.

**Ground truth.** Expected outputs for the three row-level prompts are computed by `rules/reference.py`, the
deterministic version of the planning SOP in `rules/business_rules.yaml`. Expected outputs for the request extractor
were written by hand. Every case is validated against the prompt's Pydantic input and output schemas by
`data/build_golden_set.py`. The definitions, thresholds and planning logic were reviewed by the author against the
organisation's practice, and the labels were re-checked with an independent calculation (see `data/RULES_REVIEW.md`).

**Models.** Only open-weight models are used (Qwen, DeepSeek, OpenAI gpt-oss). Local models run on the author's
laptop through Ollama. The hosted model (gpt-oss-20b on Groq) receives only the synthetic rows above.
