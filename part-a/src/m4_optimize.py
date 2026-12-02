"""M4 / E8: self-improving prompt by LLM critique-and-rewrite (Task A5, FR5).

    python src/m4_optimize.py --iterations 4      # optimise on the 20 dev questions (~15 min on CPU)
    python src/m4_ablation.py run --variants optimized && python src/m4_ablation.py summary   # report on test

Loop (dev split only; the test split is never seen by the optimiser or used for selection):
    v0 = the Jinja2 + ontology system template from E7 (src/prompts/templates/answer_system.j2)
    for each iteration:
        1. answer the 20 dev questions with the current best template (local qwen3:1.7b, M2's answer())
        2. judge each answer (gpt-oss-120b, M3's frozen judge prompt) -> correct, faithful, cited
        3. score = 0.5 * correct rate + 0.5 * faithful+cited rate - 0.1 * (mean input tokens / 1,000)
        4. show the optimiser (gpt-oss-120b) the template, the score and the failed cases (question, model answer,
           whether a citation resolved, judge's reason) and ask for ONE targeted rewrite + what it changed and why
        5. reject a rewrite that breaks the template (missing placeholders, does not render) or copies a dev answer
        6. score the rewrite on dev; keep it only if the score improves (greedy hill-climbing), log either way
The winner is saved to results/m4/e8_optimized_prompt.json, which registers the `optimized` prompt variant.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import time
from statistics import mean

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import answer as A                                        # noqa: E402
import evaluate_m3 as M3                                  # noqa: E402
import m4_ablation as E7                                  # noqa: E402  judge, clients, golden-set helpers
import prompts as P                                       # noqa: E402
from llm_client import count_tokens                       # noqa: E402
from retrieve import analyze_query, get_retriever         # noqa: E402

OUT = ROOT / "results" / "m4"
LOG = OUT / "e8_iterations.jsonl"
TOKEN_PENALTY = 0.1                    # score points per 1,000 mean input tokens
REQUIRED = ["{{ refusal }}", "provider_scope", "modality_notes", "equivalence_hints"]

OPTIMIZER_SYSTEM = """You improve the system prompt of a retrieval-augmented question-answering assistant.
The assistant is a small 1.7B-parameter model. It receives your system prompt, then numbered sources [S1]..[S5]
(text, Markdown tables, or architecture-diagram labels from AWS, Azure and Google Cloud documents) and a question.
Its answers are judged for CORRECTNESS (matches the reference answer) and FAITHFULNESS (every claim supported by the
sources it cites; an answer without a valid citation of the form [S1] is never faithful).

The system prompt is a Jinja2 template. It MUST keep these placeholders exactly:
  {{ refusal }}                      the exact refusal sentence the pipeline detects
  {{ provider_scope }}               an instruction about which cloud provider the question is about
  {% for note in modality_notes %}   reading notes for table / figure sources (keep the loop)
  {% if equivalence_hints %} ... {% for h in equivalence_hints %}   equivalent service names (keep the block)
Rules for your rewrite:
- Make ONE focused change that targets the most frequent failure pattern you see. Keep what already works.
- Write general instructions only. Never copy facts, product names or answers from the failure examples into the
  prompt: the prompt must work for unseen questions.
- Keep it short; a small model follows a few clear rules better than many. Every token is paid on every query.
- Valid citations look exactly like [S1] or [S2][S4], placed right after the fact. Never wrap a sentence in brackets.
Return JSON: {"diagnosis": "<the failure pattern, 1-2 sentences>", "change": "<what you changed and why, 1 sentence>",
"system_template": "<the full new template>"}"""


def dev_questions():
    return E7.gold("dev")


def builder_ok(template: str, dev) -> str | None:
    """Return an error message if the template is unusable or leaks a dev answer, else None."""
    compact = re.sub(r"\s+", "", template)
    missing = [p for p in REQUIRED if re.sub(r"\s+", "", p) not in compact]
    if missing:
        return f"missing placeholders {missing}"
    try:
        r = get_retriever()
        q = dev[0]["question"]
        srcs = A.build_sources(r.search(q, k=5), r)
        P.from_template(template)(q, srcs, [], analyze_query(q))
    except Exception as e:                                  # noqa: BLE001  any render error rejects the candidate
        return f"does not render: {e}"
    low = template.lower()
    leaked = [g["id"] for g in dev if len(g["answer"]) >= 12 and g["answer"].lower() in low]
    if leaked:
        return f"copies dev answers {leaked}"
    return None


def evaluate(template: str, dev, llm, jc, retriever, label: str):
    build = P.from_template(template)
    rows = []
    for g in dev:
        res = A.answer(g["question"], qid=g["id"], variant=f"e8_{label}", run_id="m4_e8", prompt_builder=build,
                       llm=llm, log=False)
        v = E7.judge(jc, g, res, retriever)
        rows.append(dict(qid=g["id"], modality=g["modality"], question=g["question"], gold=g["answer"],
                         answer=res["answer"], cited=bool(res["citations"]), refused=res["refused"],
                         input_tokens=res["input_tokens"], output_tokens=res["output_tokens"],
                         latency_s=res["latency_s"], **v))
        print(f"   {label} {g['id']} correct={v['correct']} faithful={v['faithful']} cited={bool(res['citations'])}",
              flush=True)
    judged = [r for r in rows if r["correct"] is not None]
    correct = mean(r["correct"] for r in judged)
    faithful_cited = mean(bool(r["faithful"] and r["cited"] and not r["refused"]) for r in judged)
    tin = mean(r["input_tokens"] for r in rows)
    score = 0.5 * correct + 0.5 * faithful_cited - TOKEN_PENALTY * tin / 1000
    return dict(score=round(score, 4), correct=f"{sum(r['correct'] for r in judged)}/{len(judged)}",
                faithful_cited=f"{sum(bool(r['faithful'] and r['cited'] and not r['refused']) for r in judged)}/"
                               f"{len(judged)}",
                cited=f"{sum(r['cited'] for r in rows)}/{len(rows)}", input_tokens=round(tin, 1),
                output_tokens=round(mean(r["output_tokens"] for r in rows), 1),
                template_tokens=count_tokens(template)), rows


def critique(jc, template: str, metrics: dict, rows: list, rejected: list) -> dict:
    fails = [r for r in rows if not (r["correct"] and r["faithful"] and r["cited"])]
    cases = [dict(question=r["question"], modality=r["modality"], model_answer=r["answer"][:400],
                  citation_resolved=r["cited"], correct=r["correct"], faithful=r["faithful"],
                  judge_reason=r["reason"][:300]) for r in fails[:10]]
    user = dict(current_template=template, dev_score=metrics, failed_cases=cases,
                previously_rejected_changes=rejected[-3:])
    msgs = [{"role": "system", "content": OPTIMIZER_SYSTEM},
            {"role": "user", "content": json.dumps(user, ensure_ascii=False)}]
    for limit in (4096, 8192):
        try:
            out = json.loads(jc.chat(msgs, json_mode=True, max_tokens=limit, tag="M4-E8").text)
            if isinstance(out, dict) and isinstance(out.get("system_template"), str):
                return out
        except Exception as e:                              # noqa: BLE001  retry once with a larger budget
            print("   optimiser error:", str(e)[:200], flush=True)
    raise RuntimeError("optimiser returned no usable template")


def log(row):
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--iterations", type=int, default=4, help="number of rewrites to try (v1..vN)")
    ap.add_argument("--recheck", action="store_true", help="re-score v0 and the selected prompt on dev (noise check)")
    a = ap.parse_args()
    if a.recheck:
        return recheck()
    OUT.mkdir(parents=True, exist_ok=True)
    if LOG.exists():
        LOG.rename(LOG.with_suffix(f".{int(time.time())}.bak"))
    dev, llm, jc, retriever = dev_questions(), E7.answer_client(), E7.judge_client(), get_retriever()
    llm.chat([{"role": "user", "content": "Reply with OK."}], max_tokens=4)
    print(f"E8 on {len(dev)} dev questions, {a.iterations} rewrites", flush=True)

    best = P.JINJA2_SYSTEM_TEMPLATE
    print("v0 (Jinja2 template from E7)", flush=True)
    best_m, best_rows = evaluate(best, dev, llm, jc, retriever, "v0")
    log(dict(version="v0", accepted=True, diagnosis="", change="starting point: Jinja2 + ontology template from E7",
             template=best, **best_m))
    print(f"v0 score {best_m}", flush=True)
    rejected: list[str] = []
    for i in range(1, a.iterations + 1):
        tag = f"v{i}"
        cand, err = None, None
        for _attempt in range(2):                           # one retry if the rewrite breaks the template
            out = critique(jc, best, best_m, best_rows, rejected + ([f"broken template: {err}"] if err else []))
            err = builder_ok(out["system_template"], dev)
            if not err:
                cand = out
                break
            print(f"   {tag} rewrite rejected before scoring: {err}", flush=True)
        if cand is None:
            log(dict(version=tag, accepted=False, diagnosis=out.get("diagnosis", ""), change=out.get("change", ""),
                     template=out["system_template"], rejected_reason=err))
            rejected.append(f"{out.get('change', '')} (invalid: {err})")
            continue
        print(f"{tag}: {cand['change']}", flush=True)
        m, rows = evaluate(cand["system_template"], dev, llm, jc, retriever, tag)
        accepted = m["score"] > best_m["score"]
        log(dict(version=tag, accepted=accepted, diagnosis=cand.get("diagnosis", ""), change=cand.get("change", ""),
                 template=cand["system_template"], parent_score=best_m["score"], **m))
        print(f"{tag} score {m} -> {'ACCEPTED' if accepted else 'rejected'} (best {best_m['score']})", flush=True)
        if accepted:
            best, best_m, best_rows = cand["system_template"], m, rows
        else:
            rejected.append(f"{cand.get('change', '')} (dev score {m['score']} <= {best_m['score']})")

    spec = dict(source="E8 critique-and-rewrite on the dev split", started_from="templates/answer_system.j2",
                dev_metrics=best_m, system_template=best, created=time.strftime("%Y-%m-%dT%H:%M:%S"))
    P.OPTIMIZED_PATH.write_text(json.dumps(spec, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"best dev {best_m}; saved {P.OPTIMIZED_PATH.name}", flush=True)
    write_report()


def recheck():
    """Re-score v0 and the selected prompt on dev with identical settings, to measure how much the dev score moves
    between runs (selection noise). Writes results/m4/e8_dev_recheck.md."""
    rows = [json.loads(l) for l in LOG.open(encoding="utf-8")]
    first = {r["version"]: r for r in rows if "score" in r}
    best = json.loads(P.OPTIMIZED_PATH.read_text(encoding="utf-8"))["system_template"]
    best_v = next(r["version"] for r in reversed(rows) if r.get("accepted") and r["template"] == best)
    dev, llm, jc, retriever = dev_questions(), E7.answer_client(), E7.judge_client(), get_retriever()
    llm.chat([{"role": "user", "content": "Reply with OK."}], max_tokens=4)
    md = ["# E8 dev re-check: how stable is the dev score? (M4)", "",
          f"v0 and the selected prompt ({best_v}) re-scored once more on the same 20 dev questions with identical "
          "settings (temperature 0, seed 42, same judge). Differences between the two runs of the same prompt show "
          "the noise in the score the loop used for selection.", "",
          "| Prompt | Run | Dev score | Correct | Faithful + cited | Cited |", "|---|---|---|---|---|---|"]
    per_q = {}
    for v, tpl in (("v0", P.JINJA2_SYSTEM_TEMPLATE), (best_v, best)):
        m, qrows = evaluate(tpl, dev, llm, jc, retriever, f"{v}_recheck")
        per_q[v] = qrows
        f = first[v]
        md.append(f"| {v} | loop | {f['score']} | {f['correct']} | {f['faithful_cited']} | {f['cited']} |")
        md.append(f"| {v} | re-check | {m['score']} | {m['correct']} | {m['faithful_cited']} | {m['cited']} |")
    (OUT / "e8_dev_recheck.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (OUT / "e8_dev_recheck.json").write_text(json.dumps(per_q, indent=1, ensure_ascii=False), encoding="utf-8")
    print("\n".join(md))


def write_report():
    rows = [json.loads(l) for l in LOG.open(encoding="utf-8")]
    md = ["# E8: self-improving prompt, critique-and-rewrite on the dev split (M4)", "",
          "Answering model qwen3:1.7b (local); judge and optimiser openai/gpt-oss-120b (Groq). Score = 0.5 × correct "
          f"rate + 0.5 × faithful+cited rate − {TOKEN_PENALTY} × mean input tokens / 1,000, on the 20 dev questions. "
          "A rewrite is kept only if it raises the dev score.", "",
          "| Version | Kept | Dev score | Correct | Faithful + cited | Cited | Input tok | Output tok | Template tok | "
          "Change made |", "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if "score" not in r:
            md.append(f"| {r['version']} | invalid | – | – | – | – | – | – | – | {r['change']} "
                      f"(rejected: {r.get('rejected_reason', '')}) |")
            continue
        md.append(f"| {r['version']} | {'yes' if r['accepted'] else 'no'} | {r['score']} | {r['correct']} | "
                  f"{r['faithful_cited']} | {r['cited']} | {r['input_tokens']:.0f} | {r['output_tokens']:.0f} | "
                  f"{r['template_tokens']} | {r['change'].replace('|', '/')} |")
    md += ["", "## Diagnosis and prompt at each step", ""]
    for r in rows:
        md += [f"### {r['version']} ({'kept' if r.get('accepted') else 'not kept'})", "",
               f"**Diagnosis:** {r.get('diagnosis') or '-'}", "", f"**Change:** {r.get('change') or '-'}", "",
               "```jinja", r["template"].strip(), "```", ""]
    (OUT / "e8_self_improvement.md").write_text("\n".join(md), encoding="utf-8")


if __name__ == "__main__":
    main()
