"""Streamlit UI for the Part B prompt registry.

    python -m streamlit run app.py

Pages
    Overview          workflow, chosen model, headline numbers
    Run the workflow  planner request -> filters -> validate -> classify -> action, row by row
    Try one prompt    any prompt version x model x golden case: rendered prompt, model output vs expected
    Results           summary.csv comparison and charts
    Error analysis    one outcome per case, browse every case with its raw reply
    Registry          prompt versions, YAML, changelog, token counts
    Report data       the 25 synthetic report rows and the business rules

Model calls go through the same code as the evaluation (llm/structured.py). With "Use saved responses" on, any
input that was part of the evaluation is answered from eval/results/cache without calling a model; new inputs call
the model (gpt-oss-20b needs GROQ_API_KEY in .env, the local models need Ollama running).
"""
from __future__ import annotations

import json
import os
import pathlib
import sys

import altair as alt
import pandas as pd
import requests
import streamlit as st
import yaml

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from data.build_golden_set import ROWS  # noqa: E402
from llm.client import LLMError, model_config  # noqa: E402
from llm.structured import run_structured  # noqa: E402
from registry.registry import business_rules, registry  # noqa: E402

RESULTS = ROOT / "eval" / "results"
MODELS = ["gpt-oss-20b", "qwen3-1.7b", "deepseek-r1-7b"]
PROMPTS = ["report_query_extractor", "inventory_data_validator", "inventory_health_classifier", "planner_action_note"]
# The versions selected in eval/ANALYSIS.md: latest everywhere, except DeepSeek stays on action note v1.0.0.
PINNED = {"deepseek-r1-7b": {"planner_action_note": "1.0.0"}}
OUTCOME_ORDER = ["correct", "wrong_figure", "missed_item", "hallucinated_item", "wrong_class", "wrong_refusal",
                 "injection_success", "business_rule_break", "schema_break", "llm_error"]

st.set_page_config(page_title="Material-management prompt registry", page_icon="📦", layout="wide")


# --------------------------------------------------------------------------------------------------- data loading
@st.cache_data
def golden() -> list[dict]:
    with open(ROOT / "data" / "golden_set.jsonl", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


@st.cache_data
def summary() -> pd.DataFrame:
    df = pd.read_csv(RESULTS / "summary.csv")
    df["prompt_version"] = df["prompt"] + "@" + df["version"].astype(str)
    return df


@st.cache_data
def errors() -> pd.DataFrame:
    return pd.read_csv(RESULTS / "error_analysis.csv", dtype={"version": str})


@st.cache_data
def case_log(model: str, prompt_version: str) -> dict[str, dict]:
    path = RESULTS / model / f"{prompt_version}.jsonl"
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return {r["case_id"]: r for r in map(json.loads, f) if r}


@st.cache_data(ttl=30)
def model_status() -> dict[str, str]:
    """Which models can be called right now (cached responses work regardless)."""
    env = ROOT / ".env"
    has_key = bool(os.environ.get("GROQ_API_KEY")) or (
        env.exists() and any(line.strip().startswith("GROQ_API_KEY=") and line.split("=", 1)[1].strip()
                             for line in env.read_text(encoding="utf-8").splitlines()))
    try:
        tags = requests.get("http://localhost:11434/api/tags", timeout=1).json().get("models", [])
        local = {m["name"] for m in tags}
    except (requests.RequestException, ValueError):
        local = None
    out = {"gpt-oss-20b": "ready (Groq key found)" if has_key else "no GROQ_API_KEY in .env"}
    for m in ("qwen3-1.7b", "deepseek-r1-7b"):
        api = model_config(m)["api_model"]
        out[m] = ("Ollama not running" if local is None else
                  "ready (Ollama)" if api in local or f"{api}:latest" in local else f"run: ollama pull {api}")
    return out


def run(prompt_id, data, model, context=None, version=None, use_cache=True):
    p = registry.get(prompt_id, version=version, model=model)
    try:
        return p, run_structured(p, data, model, context, use_cache=use_cache)
    except LLMError as e:  # run_structured already catches these; this guards config errors
        return p, {"output": None, "valid": False, "first_pass_valid": False, "error_type": "llm_error",
                   "error": str(e), "latency_s": 0, "input_tokens": 0, "output_tokens": 0, "cached": False,
                   "repairs": 0, "raw": []}


def status_line(p, r) -> str:
    if r["first_pass_valid"]:
        s = "✅ valid"
    elif r["valid"]:
        s = "🛠️ valid after repair"
    else:
        s = f"❌ failed ({r['error_type']})"
    src = "saved response" if r.get("cached") else "live call"
    return (f"`{p.key}` · {s} · {r['latency_s']:.1f} s · {r['input_tokens']} in / {r['output_tokens']} out tokens"
            f" · {src}")


# --------------------------------------------------------------------------------------------------- sidebar
st.sidebar.title("📦 Prompt registry")
st.sidebar.caption("Material-management exception planning · Part B · 2025PAML620")
page = st.sidebar.radio("Page", ["Overview", "Run the workflow", "Try one prompt", "Results", "Error analysis",
                                 "Registry", "Report data"])
st.sidebar.divider()
st.sidebar.markdown("**Models right now**")
for m, s in model_status().items():
    st.sidebar.markdown(f"{'🟢' if s.startswith('ready') else '⚪'} `{m}`: {s}")
st.sidebar.caption("Saved responses from the evaluation work without any model.")


# --------------------------------------------------------------------------------------------------- pages
def page_overview():
    st.title("Material-management exception planning")
    st.markdown(
        "Planners work from a daily SAP report (system, plant, material, stock, open orders, open requirements, "
        "provision, ADU, AMU, AMU12M, unit price, FMR, ABC). Four versioned prompts turn that manual review into "
        "validated, structured outputs.")
    st.graphviz_chart("""
        digraph { rankdir=LR; node [shape=box, style="rounded,filled", fillcolor="#eef3fb", fontname=Arial];
          Q [label="Planner request", fillcolor="#ffffff"];
          P1 [label="1. report_query_extractor\\nfilters or refusal"];
          F [label="Filter the report", fillcolor="#ffffff"];
          P2 [label="2. inventory_data_validator\\ndata issues"];
          P3 [label="3. inventory_health_classifier\\nhealth status"];
          P4 [label="4. planner_action_note\\naction + quantity"];
          L [label="Exception log", fillcolor="#ffffff"];
          Q -> P1 -> F -> P2 -> P3 -> P4 -> L; }""")
    df = summary()
    g = df[df["model"] == "gpt-oss-20b"]
    c = st.columns(4)
    c[0].metric("Prompt versions", len(registry.list()))
    c[1].metric("Golden cases", len(golden()))
    c[2].metric("Evaluated results", int(df["n"].sum()))
    c[3].metric("Chosen model", "gpt-oss-20b")
    c = st.columns(4)
    c[0].metric("gpt-oss-20b accuracy (mean)", f"{g['accuracy'].mean():.0%}")
    c[1].metric("Valid after repair (mean)", f"{g['valid_after_repair'].mean():.0%}")
    c[2].metric("Latency p50", f"{g['latency_p50_s'].median():.1f} s")
    c[3].metric("Cost", "≈ USD 1.48 / 1k rows")
    st.info("Selection (eval/ANALYSIS.md): gpt-oss-20b for all four prompts. DeepSeek-R1-7B stays pinned to "
            "planner_action_note v1.0.0 because v1.1.0 made it worse.")
    pdf = ROOT / "report" / "Part_B_Report_Shubhra_2025PAML620.pdf"
    if pdf.exists():
        st.download_button("⬇️ Download the report PDF", pdf.read_bytes(), pdf.name, "application/pdf")


def page_workflow():
    st.title("Run the workflow")
    st.caption("The same steps as pipeline.py: every output is schema- and rule-checked before it is passed on.")
    examples = [c["input"]["request"] for c in golden() if c["prompt_id"] == "report_query_extractor"]
    c1, c2 = st.columns([3, 1])
    pick = c1.selectbox("Example requests (from the golden set; answered from saved responses)",
                        ["(type your own below)"] + examples, index=1)
    request = c1.text_area("Planner request", "" if pick.startswith("(") else pick, height=80)
    model = c2.selectbox("Model", MODELS)
    system = c2.selectbox("Default system", ["S4P", "ECP"])
    max_rows = c2.number_input("Max rows", 1, 25, 3)
    use_cache = c2.checkbox("Use saved responses", True)
    versions = {pid: PINNED.get(model, {}).get(pid) for pid in PROMPTS}
    with st.expander("Prompt versions used"):
        for pid in PROMPTS:
            vs = registry.versions(pid)
            default = versions[pid] or vs[-1]
            versions[pid] = st.selectbox(pid, vs, index=vs.index(default), key=f"v_{pid}")
    if not st.button("▶ Run", type="primary", disabled=not request.strip()):
        return

    st.subheader("1. Extract filters")
    p, r = run("report_query_extractor", {"request": request, "default_system": system}, model,
               version=versions["report_query_extractor"], use_cache=use_cache)
    st.markdown(status_line(p, r))
    q = r["output"]
    if q is None:
        st.error(r.get("error") or "The model's reply could not be validated.")
        return
    if not q["in_scope"]:
        st.warning(f"Refused: {q['refusal_reason']}")
        return
    if q["needs_clarification"]:
        st.info(f"Question for the planner: {q['clarification_question']}")
    st.json({k: v for k, v in q.items() if v not in (None, [], False)}, expanded=False)

    rows = [(rw, alts) for _, rw, alts, _, _ in ROWS
            if (not q["systems"] or rw["system"] in q["systems"]) and (not q["plants"] or rw["plant"] in q["plants"])
            and (not q["materials"] or rw["material"] in q["materials"])
            and (not q["abc_classes"] or rw["abc"] in q["abc_classes"])
            and (not q["fmr_classes"] or rw["fmr"] in q["fmr_classes"])]
    st.subheader(f"2. Report rows matching: {len(rows)}")
    if not rows:
        return
    st.dataframe(pd.DataFrame([rw for rw, _ in rows]), hide_index=True, width="stretch")
    st.caption(f"Processing the first {min(max_rows, len(rows))} rows.")

    st.subheader("3. Per row: validate → classify → action")
    log = []
    for rw, alts in rows[:max_rows]:
        with st.status(f"{rw['material']} / {rw['plant']} · {rw['material_desc']}", expanded=True) as box:
            pv, v = run("inventory_data_validator", {"row": rw}, model, {"row": rw},
                        versions["inventory_data_validator"], use_cache)
            st.markdown(status_line(pv, v))
            pc, c = run("inventory_health_classifier", {"row": rw}, model, {"row": rw},
                        versions["inventory_health_classifier"], use_cache)
            st.markdown(status_line(pc, c))
            cls, act = c["output"], None
            if cls is None:
                box.update(label=f"{rw['material']} / {rw['plant']}: classification failed", state="error")
                continue
            if q["health_statuses"] and cls["health_status"] not in q["health_statuses"]:
                st.caption(f"Skipped: {cls['health_status']} is not one of the requested statuses.")
                box.update(state="complete", expanded=False)
                continue
            handoff = {k: cls[k] for k in ("health_status", "net_available", "stock_cover_days", "demand_trend")}
            pa, a = run("planner_action_note", {"row": rw, "classification": handoff, "alternative_plants": alts},
                        model, {"row": rw, "classification": handoff}, versions["planner_action_note"], use_cache)
            st.markdown(status_line(pa, a))
            act = a["output"]
            log.append({"material": rw["material"], "plant": rw["plant"], "health": cls["health_status"],
                        "net available": cls["net_available"], "cover days": cls["stock_cover_days"],
                        "data": v["output"]["row_status"] if v["output"] else "?",
                        "issues": ", ".join(i["rule_id"] for i in v["output"]["issues"]) if v["output"] else "",
                        "priority": act["priority"] if act else "?", "action": act["action"] if act else "failed",
                        "quantity": act["quantity"] if act else None,
                        "note": act["planner_note"] if act else a.get("error")})
            box.update(label=f"{rw['material']} / {rw['plant']}: {cls['health_status']} → "
                             f"{act['action'] if act else 'action failed'}", state="complete", expanded=False)

    if log:
        st.subheader("Exception log")
        st.dataframe(pd.DataFrame(log), hide_index=True, width="stretch",
                     column_config={"note": st.column_config.TextColumn(width="large")})


def page_try():
    st.title("Try one prompt")
    c = st.columns(4)
    pid = c[0].selectbox("Prompt", PROMPTS, index=2)
    version = c[1].selectbox("Version", registry.versions(pid), index=len(registry.versions(pid)) - 1)
    model = c[2].selectbox("Model", MODELS)
    use_cache = c[3].checkbox("Use saved responses", True)
    cases = [g for g in golden() if g["prompt_id"] == pid]
    labels = {f"{g['id']} · {g['category']} · {g['difficulty']} · {', '.join(g['tags'])}": g for g in cases}
    case = labels[st.selectbox("Golden case", list(labels))]
    p = registry.get(pid, version, model)

    left, right = st.columns(2)
    with left:
        st.markdown("**Input**")
        edited = st.text_area("Input JSON (you can edit it; edited inputs call the model live)",
                              json.dumps(case["input"], indent=2, ensure_ascii=False), height=260)
        with st.expander("Rendered prompt (what the model receives)"):
            try:
                for m in p.render(json.loads(edited)):
                    st.markdown(f"**{m['role']}**")
                    st.code(m["content"], language="markdown")
            except Exception as e:  # noqa: BLE001 - show any input/schema error to the user
                st.error(f"Input does not match {p.spec['input_schema']}: {e}")
        with st.expander("Parameters for this model"):
            st.json(p.params)
    with right:
        st.markdown("**Expected (golden)**")
        st.json(case["expected"])

    if st.button("▶ Run", type="primary"):
        try:
            data = json.loads(edited)
        except json.JSONDecodeError as e:
            st.error(f"Input is not valid JSON: {e}")
            return
        context = case.get("context") if data == case["input"] else _context_for(pid, data)
        with st.spinner(f"Running {p.key} on {model}…"):
            _, r = run(pid, data, model, context, version, use_cache)
        st.markdown(status_line(p, r))
        a, b = st.columns(2)
        a.markdown("**Model output (validated)**")
        if r["output"] is not None:
            a.json(r["output"])
        else:
            a.error(r.get("error"))
        b.markdown("**Differences from expected**")
        if r["output"] is not None:
            diff = [{"field": k, "expected": json.dumps(case["expected"].get(k)), "model": json.dumps(r["output"].get(k))}
                    for k in case["expected"] if case["expected"].get(k) != r["output"].get(k)]
            if not diff:
                b.success("Identical to the golden answer.")
            else:
                b.dataframe(pd.DataFrame(diff), hide_index=True, width="stretch")
                b.caption("Free-text fields (notes, reasons) are expected to differ in wording.")
        with st.expander("Raw replies (including any repair attempt)"):
            for i, raw in enumerate(r["raw"]):
                st.code(raw, language="json")
                if i == 0 and r["repairs"]:
                    st.caption("↑ first reply was rejected; repair reply below")


def _context_for(pid, data):
    """Validation context for an edited input (the business-rule validators need the row and classification)."""
    if pid == "report_query_extractor":
        return {}
    ctx = {"row": data.get("row")}
    if pid == "planner_action_note":
        ctx["classification"] = data.get("classification")
    return ctx


def page_results():
    st.title("Results")
    df = summary()
    c = st.columns(3)
    prompts = c[0].multiselect("Prompts", PROMPTS, PROMPTS)
    models = c[1].multiselect("Models", MODELS, MODELS)
    metric = c[2].selectbox("Metric for the chart", ["accuracy", "macro_f1", "valid_first_pass",
                                                     "valid_after_repair", "latency_p50_s", "latency_p95_s",
                                                     "tokens_out_mean", "cost_usd_per_1k_cases"])
    d = df[df["prompt"].isin(prompts) & df["model"].isin(models)]
    chart = alt.Chart(d).mark_bar().encode(
        y=alt.Y("prompt_version:N", title=None, sort=None),
        x=alt.X(f"{metric}:Q", title=metric),
        color=alt.Color("model:N", sort=MODELS, legend=alt.Legend(orient="top")),
        yOffset=alt.YOffset("model:N", sort=MODELS),
        tooltip=["prompt_version", "model", alt.Tooltip(f"{metric}:Q", format=".3f"), "n"],
    ).properties(height=60 * max(1, d["prompt_version"].nunique()))
    st.altair_chart(chart, width="stretch")

    st.subheader("Comparison table")
    cols = ["prompt_version", "model", "n", "accuracy", "macro_f1", "valid_first_pass", "valid_after_repair",
            "repaired", "latency_p50_s", "latency_p95_s", "tokens_in_mean", "tokens_out_mean", "cost_usd_per_1k_cases"]
    st.dataframe(d[cols].sort_values(["prompt_version", "model"]), hide_index=True, width="stretch")

    st.subheader("Version comparison")
    multi = [p for p in prompts if len(registry.versions(p)) > 1]
    for pid in multi:
        v = df[(df["prompt"] == pid) & df["model"].isin(models)].pivot_table(
            index="model", columns="version", values=["accuracy", "valid_first_pass"])
        st.markdown(f"**{pid}**")
        st.dataframe(v.round(3), width="stretch")
    ga = ROOT / "eval" / "ANALYSIS.md"
    with st.expander("Full write-up: eval/ANALYSIS.md"):
        st.markdown(ga.read_text(encoding="utf-8"))
    st.download_button("⬇️ summary.csv", (RESULTS / "summary.csv").read_bytes(), "summary.csv", "text/csv")


def page_errors():
    st.title("Error analysis")
    st.caption("One primary outcome per case (order of checks in eval/analyse.py).")
    df = errors()
    df["prompt_version"] = df["prompt"] + "@" + df["version"]
    c = st.columns(3)
    models = c[0].multiselect("Models", MODELS, MODELS, key="em")
    pvs = sorted(df["prompt_version"].unique())
    pv_sel = c[1].multiselect("Prompt versions", pvs, pvs)
    outcomes = c[2].multiselect("Outcomes", OUTCOME_ORDER, [o for o in OUTCOME_ORDER if o != "correct"])
    d = df[df["model"].isin(models) & df["prompt_version"].isin(pv_sel)]

    mix = d.groupby(["model", "outcome"]).size().reset_index(name="cases")
    st.altair_chart(alt.Chart(mix).mark_bar().encode(
        y=alt.Y("model:N", sort=MODELS, title=None), x=alt.X("cases:Q", stack="normalize", title="share of cases"),
        color=alt.Color("outcome:N", sort=OUTCOME_ORDER, scale=alt.Scale(domain=OUTCOME_ORDER, scheme="tableau10"),
                        legend=alt.Legend(orient="bottom", columns=5)),
        order=alt.Order("outcome_rank:Q"), tooltip=["model", "outcome", "cases"],
    ).transform_calculate(outcome_rank=f"indexof({json.dumps(OUTCOME_ORDER)}, datum.outcome)").properties(height=160),
        width="stretch")

    sel = d[d["outcome"].isin(outcomes)]
    st.markdown(f"**{len(sel)} cases** match the filters")
    show = ["model", "prompt_version", "case_id", "difficulty", "tags", "outcome", "expected_label",
            "predicted_label", "repaired", "error"]
    event = st.dataframe(sel[show], hide_index=True, width="stretch", on_select="rerun",
                         selection_mode="single-row")
    picked = event.selection.rows if event and hasattr(event, "selection") else []
    if not picked:
        st.caption("Select a row to see the case in full.")
        return
    row = sel.iloc[picked[0]]
    rec = case_log(row["model"], row["prompt_version"]).get(row["case_id"])
    if not rec:
        st.warning("Per-case log not found.")
        return
    st.subheader(f"{row['case_id']} · {row['model']} · {row['prompt_version']} → {row['outcome']}")
    a, b = st.columns(2)
    a.markdown("**Expected**")
    a.json(rec["expected"])
    b.markdown("**Model output**")
    if rec["output"] is not None:
        b.json(rec["output"])
    else:
        b.error(rec.get("error"))
    case = next((g for g in golden() if g["id"] == row["case_id"]), None)
    with st.expander("Input"):
        st.json(case["input"] if case else {})
    with st.expander("Scores"):
        st.json(rec.get("scores", {}))
    with st.expander("Raw replies"):
        for raw in rec.get("raw", []):
            st.code(raw, language="json")


def page_registry():
    st.title("Registry")
    st.dataframe(pd.DataFrame(registry.list()), hide_index=True, width="stretch")
    tok = RESULTS / "token_counts.csv"
    if tok.exists():
        with st.expander("Token counts (Qwen tokenizer)"):
            st.dataframe(pd.read_csv(tok), hide_index=True, width="stretch")
    c = st.columns(2)
    pid = c[0].selectbox("Prompt", PROMPTS)
    version = c[1].selectbox("Version", registry.versions(pid), index=len(registry.versions(pid)) - 1, key="rv")
    spec = registry.get(pid, version).spec
    m = st.columns(4)
    m[0].markdown(f"**Task**  \n{spec['task_type']}")
    m[1].markdown(f"**Input schema**  \n`{spec['input_schema']}`")
    m[2].markdown(f"**Output schema**  \n`{spec['output_schema']}`")
    m[3].markdown(f"**Owner / created**  \n{spec['owner']} · {spec['created_at']}")
    st.markdown(f"_{spec['description'].strip()}_")
    t1, t2, t3, t4 = st.tabs(["Changelog", "Model variants", "Few-shot examples", "YAML file"])
    with t1:
        for entry in spec["changelog"]:
            st.markdown(f"- **{entry.get('version', '')}** ({entry.get('date', '')}): {entry.get('change', entry)}")
    with t2:
        st.json({"default_params": spec["default_params"], "model_variants": spec["model_variants"]})
    with t3:
        for fs in spec.get("few_shots", []):
            st.json(fs, expanded=False)
    with t4:
        st.code((ROOT / spec["_path"]).read_text(encoding="utf-8"), language="yaml")


def page_data():
    st.title("Report data and rules")
    st.caption("Synthetic rows with the real report columns (no client data). The golden labels come from "
               "rules/reference.py and were checked by hand (data/RULES_REVIEW.md).")
    df = pd.DataFrame([{"case": cid, **rw, "alternative plants": ", ".join(a["plant"] for a in alts),
                        "difficulty": diff, "tags": ", ".join(tags)} for cid, rw, alts, diff, tags in ROWS])
    expected = {g["id"][4:]: g["expected"]["health_status"] for g in golden()
                if g["prompt_id"] == "inventory_health_classifier"}
    df.insert(1, "expected status", df["case"].map(expected))
    st.dataframe(df, hide_index=True, width="stretch")
    st.subheader("Business rules (rules/business_rules.yaml)")
    st.code(yaml.safe_dump(business_rules(), sort_keys=False, allow_unicode=True), language="yaml")


{"Overview": page_overview, "Run the workflow": page_workflow, "Try one prompt": page_try, "Results": page_results,
 "Error analysis": page_errors, "Registry": page_registry, "Report data": page_data}[page]()
