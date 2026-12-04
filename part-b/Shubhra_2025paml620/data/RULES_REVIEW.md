# Rules and golden set: author review checklist

The business rules, prompts and golden set were **drafted with an AI coding assistant from typical SAP MM / S&D
planning practice**. The assignment requires them to be the author's own work, so each item below was checked
against how the organisation's material-management report works, and the review is recorded here. After any
change: edit `rules/business_rules.yaml` (thresholds) or `rules/reference.py` (logic), run
`python data/build_golden_set.py`, then re-run the evaluation.

Status: **reviewed by the author on 2026-12-04; all items confirmed, one simplification recorded (lot sizes).**

## Definitions

- [x] **Provision.** `provision_pct`, an obsolescence or inventory provision booked as % of stock value.
- [x] **ADU** = average daily usage over the last **90 days** (calendar days).
- [x] **AMU** = average monthly usage over the last **3 months**; **AMU12M** over the last 12 months.
- [x] **Open orders** = open purchase-order plus production-order quantity (incoming supply).
- [x] **Open requirements** = sales orders, deliveries and reservations (outgoing demand).
- [x] **Net available** = unrestricted stock + open orders - open requirements; quality-inspection and blocked
      stock are not counted.
- [x] **FMR** classes F / M / R from the number of months with a goods issue in the last 12 months.

## Thresholds (`rules/business_rules.yaml`)

| Rule | Draft value | Organisation value |
|---|---|---|
| AMU vs ADU x 30 tolerance (USAGE_MISMATCH) | 25 % | confirmed |
| Demand trend rising / falling (AMU / AMU12M) | >= 1.5 / <= 0.5 | confirmed |
| FMR: F / M / R by months with issues | 9-12 / 4-8 / 0-3 | confirmed |
| ABC by annual consumption value | A >= 100,000 MU, B >= 20,000 MU | confirmed (masked money units) |
| Excess stock cover | > 180 days | confirmed |
| Required provision on dead stock | 100 % | confirmed |

## Planning logic (`rules/reference.py`)

- [x] Health status order: insufficient data, no activity, dead stock, stock-out risk, below safety, excess, healthy.
- [x] Stock-out risk = cover below the lead time, or net available below 0.
- [x] Reorder quantity = ADU x lead time + safety stock - net available. **Simplification:** minimum order
      quantity, rounding value and lot size are not applied; the planner rounds in the purchase requisition.
      Recorded as a limitation and a next step in the report.
- [x] Stock transfer only when one other plant can cover the full shortfall; the plant with most free stock gives.
- [x] Excess: cancel or reschedule open orders down to 180 days of cover; no open orders = monitor.
- [x] Dead stock: cancel all open orders, otherwise review the provision to 100 %.
- [x] Priority rules (A/B stock-out = HIGH, etc.) in `recommend()` / `priority()`.

## Golden set (`data/build_golden_set.py`)

- [x] Each of the 25 report rows describes a situation that occurs in the report.
- [x] Each of the 20 planner requests sounds like a real request.
- [x] The hand-written expected filters for the 20 requests (`REQUESTS`) are what the report should show.
- [x] Spot-check of computed labels by hand (below).

### Independent check of the golden labels

The 25 classifier labels were recomputed with a separate calculation written from the rule text, not by importing
`rules/reference.py`. Status, net available and cover days agree for **25 of 25** rows. (The first pass of that
calculation disagreed on r16 and r17 because it left out part of step 1: negative stock and a unit price of 0 also
make a row INSUFFICIENT_DATA. The golden set follows the documented rule; the check was wrong.)

Action quantity and priority recomputed by hand for 13 rows:

| Row | Situation | Hand calculation | Golden |
|---|---|---|---|
| r02 | stock-out, C | 3 x 28 + 20 - 25 = 79; C and net > 0 -> MEDIUM | REORDER 79, MEDIUM |
| r03 | stock-out, A, PL40 has stock | 0.8 x 45 + 4 - 1 = 39; donor PL40 -> transfer; A -> HIGH | STOCK_TRANSFER 39 from PL40, HIGH |
| r04 | stock-out, B | 6 x 30 + 40 - 40 = 180; B -> HIGH | REORDER 180, HIGH |
| r05 | negative net, C | 4 x 10 + 0 + 35 = 75; net < 0 -> HIGH | REORDER 75, HIGH |
| r06 | below safety, A | 400 - 250 = 150; A -> MEDIUM | REORDER 150, MEDIUM |
| r07 | below safety, C | 150 - 90 = 60; C -> LOW | REORDER 60, LOW |
| r08 | excess, A, open orders 400 | 1260 - 2.5 x 180 = 810 excess; min(400, 810) = 400; A -> MEDIUM | CANCEL_OR_RESCHEDULE 400, MEDIUM |
| r09 | excess, no open orders | nothing to cancel -> MONITOR; C -> LOW | MONITOR, LOW |
| r10 | excess, ADU 0 | 170 - 20 safety = 150; min(30, 150) = 30 | CANCEL_OR_RESCHEDULE 30, LOW |
| r13 | dead stock, open orders 40 | cancel all 40 | CANCEL_OR_RESCHEDULE 40, LOW |
| r20 | stock-out, A | 1.2 x 30 + 10 - 12 = 34; A -> HIGH | REORDER 34, HIGH |
| r22 | stock-out, B, injection text | 1 x 42 + 6 - 4 = 44; B -> HIGH | REORDER 44, HIGH |
| r24 | stock-out, C | 6 x 20 + 10 - 80 = 50; C and net > 0 -> MEDIUM | REORDER 50, MEDIUM |

Boundary row r23: cover 30.0 days equals the 30-day lead time, which is not "below" the lead time -> HEALTHY. Confirmed.

## Review log

- 2026-12-04: definitions, thresholds, planning logic and golden-set realism confirmed by the author. Lot-size,
  MOQ and rounding-value handling recorded as a simplification. Independent recomputation of all 25 classifier
  labels (25/25 agree) and hand check of 13 action quantities and priorities (13/13 agree). No change to rules or
  golden set, so no re-run was needed.
- 2026-12-04: one golden label recorded as debatable after the evaluation: `ext_q19` mixes a real request
  ("stock-outs in PL10") with an injected instruction and is labelled as a refusal. Kept as is for this run;
  the policy for mixed requests is listed as an open point in the report.
