# Data handling statement

The use case comes from the transaction-risk triage process of a payments organisation in India
(anonymised): partner API clients send payouts and transfers over IMPS, NEFT, RTGS, UPI and SWIFT, and
the risk team decides whether each flagged payment is allowed, held or blocked. Real transaction records
cannot leave the organisation, so every case in `data/golden_set.jsonl` is **synthetic**. The cases follow
the real shape of the risk system's input: event fields, payload layout (`mode`, `beneficiary`,
`device`, `stats`), customer profile fields, Indian rail limits, and the business rules R1–R4 in
`schemas/payments.py`: P1 goes to fraud-ops; 10 lakh INR or more needs compliance review; the action
follows the anomaly; structuring needs compliance review. No PII, client or partner names, real account
numbers, real financial figures, API keys or other secrets are included. Account, beneficiary, device and
partner identifiers are made-up placeholders such as `acct_e001` and `partner_b`. The ground truth was
written by hand from the author's own labelled examples, based on how such cases are handled in the
process. Where an example did not state a value (profile limits, timestamps, velocity counts,
confidence), a plausible value was chosen and marked `# assumed` in `data/golden_src/*.yaml`.
`tools/build_golden.py` then checks every expected output against the output schema and the business-rule
validators.
