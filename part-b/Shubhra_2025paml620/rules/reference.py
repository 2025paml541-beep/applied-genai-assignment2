"""Reference implementation of the material-management SOP (the "definition of correct").

Deterministic Python version of the rules in business_rules.yaml. It produces the expected outputs of the golden set
(data/build_golden_set.py) for the three row-level prompts:

    validate(row)                         -> inventory_data_validator expected output
    classify(row)                         -> inventory_health_classifier expected output (numbers + status)
    recommend(row, classification, alts)  -> planner_action_note expected output (action, priority, quantity, ...)

The LLM prompts must reach the same results by reasoning from the rules in their instructions; this file is never
shown to the models. Keep it in step with business_rules.yaml.
"""
from __future__ import annotations

import math
import pathlib

import yaml

RULES_PATH = pathlib.Path(__file__).with_name("business_rules.yaml")
RULES = yaml.safe_load(RULES_PATH.read_text(encoding="utf-8"))
T = RULES["thresholds"]

REQUIRED = ("unrestricted_stock", "lead_time_days", "adu", "amu", "amu12m", "unit_price")


def _num(v):
    return 0.0 if v is None else float(v)


# ------------------------------------------------------------------------------------------------ derived figures
def expected_fmr(months: int | None) -> str | None:
    if months is None:
        return None
    if months >= T["fmr_fast_min_months"]:
        return "F"
    if months >= T["fmr_medium_min_months"]:
        return "M"
    return "R"


def expected_abc(amu12m: float, unit_price: float) -> str:
    value = amu12m * 12 * unit_price
    if value >= T["abc_a_min_value"]:
        return "A"
    if value >= T["abc_b_min_value"]:
        return "B"
    return "C"


def demand_trend(amu: float, amu12m: float) -> str:
    if amu12m == 0:
        return "NO_DEMAND" if amu == 0 else "NEW_DEMAND"
    ratio = amu / amu12m
    if ratio >= T["trend_rising_ratio"]:
        return "RISING"
    if ratio <= T["trend_falling_ratio"]:
        return "FALLING"
    return "STABLE"


def net_available(row: dict) -> float:
    return _num(row["unrestricted_stock"]) + _num(row.get("open_orders")) - _num(row.get("open_requirements"))


# ------------------------------------------------------------------------------------------------ 1. validator
def validate(row: dict) -> dict:
    """Data-quality issues of one row. ERROR = row cannot be planned on; WARNING = plan, but fix master data."""
    issues = []

    def add(rule, field, severity, msg):
        issues.append(dict(rule_id=rule, field=field, severity=severity, message=msg))

    for f in REQUIRED:
        if row.get(f) is None:
            add("MISSING_FIELD", f, "ERROR", f"{f} is missing, so the row cannot be planned.")
    stock = row.get("unrestricted_stock")
    if stock is not None and stock < 0:
        add("NEGATIVE_STOCK", "unrestricted_stock", "ERROR",
            f"Unrestricted stock is negative ({stock:g}); stock postings must be corrected.")
    price = row.get("unit_price")
    if price is not None and price <= 0:
        add("INVALID_PRICE", "unit_price", "ERROR", "Unit price must be greater than zero.")
    lt = row.get("lead_time_days")
    if lt is not None and lt <= 0:
        add("INVALID_LEAD_TIME", "lead_time_days", "ERROR", "Lead time must be at least 1 day.")

    adu, amu, amu12m = row.get("adu"), row.get("amu"), row.get("amu12m")
    if adu is not None and amu is not None and max(adu * T["days_per_month"], amu) > 0:
        implied = adu * T["days_per_month"]
        base = max(implied, amu)
        if abs(amu - implied) / base * 100 > T["usage_tolerance_pct"]:
            add("USAGE_MISMATCH", "amu", "WARNING",
                f"AMU {amu:g} differs from ADU x 30 = {implied:g} by more than {T['usage_tolerance_pct']} %.")
    months = row.get("months_with_issue_12m")
    exp_fmr = expected_fmr(months)
    if exp_fmr and row.get("fmr") and row["fmr"] != exp_fmr:
        add("FMR_MISMATCH", "fmr", "WARNING",
            f"FMR is {row['fmr']} but {months} months with issues means {exp_fmr}.")
    if amu12m is not None and price is not None and price > 0 and row.get("abc"):
        exp_abc = expected_abc(amu12m, price)
        if row["abc"] != exp_abc:
            add("ABC_MISMATCH", "abc", "WARNING",
                f"ABC is {row['abc']} but annual consumption value {amu12m * 12 * price:,.0f} MU means {exp_abc}.")
    prov = row.get("provision_pct", 0) or 0
    if prov > 0 and months is not None and months >= T["fmr_medium_min_months"]:
        add("PROVISION_ON_MOVING", "provision_pct", "WARNING",
            f"A {prov:g} % provision is booked on a material with issues in {months} of 12 months.")
    if (stock or 0) > 0 and (amu12m == 0) and (months in (0, None)) and prov < T["dead_stock_provision_pct"]:
        add("PROVISION_MISSING", "provision_pct", "WARNING",
            f"Stock has had no usage for 12 months but provision is {prov:g} % "
            f"(required {T['dead_stock_provision_pct']} %).")

    status = "INVALID" if any(i["severity"] == "ERROR" for i in issues) else ("WARNING" if issues else "VALID")
    return dict(row_status=status, issues=issues)


# ------------------------------------------------------------------------------------------------ 2. classifier
def classify(row: dict) -> dict:
    """Health status of one row, with the figures it is based on."""
    if validate(row)["row_status"] == "INVALID":
        return dict(health_status="INSUFFICIENT_DATA", net_available=None, stock_cover_days=None,
                    demand_trend=None)
    stock, oo, req = _num(row["unrestricted_stock"]), _num(row.get("open_orders")), _num(row.get("open_requirements"))
    adu, amu, amu12m = float(row["adu"]), float(row["amu"]), float(row["amu12m"])
    safety, lt = _num(row.get("safety_stock")), int(row["lead_time_days"])
    net = stock + oo - req
    cover = round(net / adu, 1) if adu > 0 else None
    trend = demand_trend(amu, amu12m)

    if stock == 0 and oo == 0 and req == 0 and amu12m == 0 and amu == 0:
        status = "NO_ACTIVITY"
    elif stock > 0 and amu12m == 0 and amu == 0 and req == 0:
        status = "DEAD_STOCK"
    elif net < 0 or (cover is not None and cover < lt):
        status = "STOCKOUT_RISK"
    elif net < safety:
        status = "BELOW_SAFETY"
    elif (cover is not None and cover > T["excess_cover_days"]) or (adu == 0 and net > safety):
        status = "EXCESS"
    else:
        status = "HEALTHY"
    return dict(health_status=status, net_available=round(net, 2), stock_cover_days=cover, demand_trend=trend)


# ------------------------------------------------------------------------------------------------ 3. action
def priority(status: str, abc: str | None, net: float | None) -> str:
    if status == "STOCKOUT_RISK":
        return "HIGH" if (abc in ("A", "B") or (net is not None and net < 0)) else "MEDIUM"
    if status == "BELOW_SAFETY":
        return "MEDIUM" if abc == "A" else "LOW"
    if status == "DEAD_STOCK":
        return "MEDIUM" if abc in ("A", "B") else "LOW"
    if status == "EXCESS":
        return "MEDIUM" if abc == "A" else "LOW"
    if status == "INSUFFICIENT_DATA":
        return "LOW"
    return "NONE"


def recommend(row: dict, cls: dict, alternatives: list[dict] | None = None) -> dict:
    """Planner action for one classified row. Quantities are in base UoM, rounded to whole units."""
    status, net = cls["health_status"], cls.get("net_available")
    out = dict(action="NO_ACTION", priority=priority(status, row.get("abc"), net), quantity=None, source_plant=None,
               provision_target_pct=None)
    if status == "INSUFFICIENT_DATA":
        out["action"] = "FIX_MASTER_DATA"
    elif status == "STOCKOUT_RISK":
        target = float(row["adu"]) * int(row["lead_time_days"]) + _num(row.get("safety_stock"))
        shortfall = max(1, math.ceil(target - net))
        donors = sorted((a for a in alternatives or [] if a["free_qty"] >= shortfall),
                        key=lambda a: -a["free_qty"])
        if donors:
            out.update(action="STOCK_TRANSFER", quantity=shortfall, source_plant=donors[0]["plant"])
        else:
            out.update(action="REORDER", quantity=shortfall)
    elif status == "BELOW_SAFETY":
        out.update(action="REORDER", quantity=max(1, math.ceil(_num(row.get("safety_stock")) - net)))
    elif status == "EXCESS":
        adu = float(row["adu"])
        keep = adu * T["excess_cover_days"] if adu > 0 else _num(row.get("safety_stock"))
        excess = math.floor(net - keep)
        oo = _num(row.get("open_orders"))
        if oo > 0 and excess > 0:
            out.update(action="CANCEL_OR_RESCHEDULE", quantity=min(oo, excess))
        else:
            out["action"] = "MONITOR"
    elif status == "DEAD_STOCK":
        oo = _num(row.get("open_orders"))
        if oo > 0:
            out.update(action="CANCEL_OR_RESCHEDULE", quantity=oo)
        else:
            out.update(action="PROVISION_REVIEW", provision_target_pct=T["dead_stock_provision_pct"])
    if out["quantity"] is not None:
        out["quantity"] = float(out["quantity"])
    return out
