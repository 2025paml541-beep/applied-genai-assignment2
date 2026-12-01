"""M4 / E7: prompt ablation and the Task A5 benchmark table.

    python src/m4_ablation.py calibrate              # judge vs M3's 12 hand-labelled calibration cases (Groq, ~1 min)
    python src/m4_ablation.py run                    # every variant on the 26 test questions + consistency (resumable)
    python src/m4_ablation.py summary                # results/m4/e7_ablation.md + .csv

Design
* Same answering model for every variant (local Ollama `qwen3:1.7b`, M2's client: temperature 0, seed 42, 300 output
  tokens), same retrieval (hybrid, auto routing, top 5, 1,200-token context). Only the prompt builder changes.
* Rows: the five M4 variants (+ `optimized` once E8 has produced it), M2's default prompt on chunks (the system as the
  team built it) and the group's naive baseline: M2's default prompt on the whole retrieved pages.
* Quality: M3's frozen judge prompt and judge function (evaluate_m3.judge_one), run on a larger model from a different
  family (`openai/gpt-oss-120b` on Groq). Correct = matches the golden answer; faithful = supported by the cited
  excerpts; "faithful + cited" also requires a resolved citation and no refusal (M3's strict column).
* Consistency: M3's three consistency questions (t01, b03, f02), 5 runs each per variant, no caches: share of runs whose
  answer text, citations and retrieved chunk ids equal the first run.
* Latency: end-to-end `answer()` latency (retrieval + prompt + LLM + citation parsing), P50 and P95.
Guards are off here (measured separately in FR4) so the table isolates the prompt.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import pathlib
import sys
import time
from collections import defaultdict
from statistics import mean, median

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("LLM_EXTRA_JSON", json.dumps({"reasoning_effort": "low"}))   # gpt-oss judge: short reasoning

import answer as A                                       # noqa: E402
import evaluate_m3 as M3                                 # noqa: E402
from llm_client import LLMClient, LLMError               # noqa: E402
from prompts import VARIANTS                             # noqa: E402
from retrieve import get_retriever                       # noqa: E402

OUT = ROOT / "results" / "m4"
ANSWERS = OUT / "e7_answers.jsonl"
JUDGE_MODEL = os.getenv("M4_JUDGE_MODEL", "openai/gpt-oss-120b")
JUDGE_URL = "https://api.groq.com/openai/v1"
CONSISTENCY_RUNS = 5


def configs(include=None):
    c = {name: dict(builder=b, context="chunks") for name, b in VARIANTS.items()}
    c["m2_default"] = dict(builder=A.default_prompt, context="chunks")
    c["baseline_pages"] = dict(builder=A.default_prompt, context="pages")
    return {k: v for k, v in c.items() if not include or k in include}


def gold(split=None):
    rows = [json.loads(l) for l in (ROOT / "data" / "golden_set.jsonl").open(encoding="utf-8")]
    return [r for r in rows if split in (None, "all") or r["split"] == split]


def read_jsonl(p):
    return [json.loads(l) for l in p.open(encoding="utf-8")] if p.exists() else []


def append_jsonl(p, row):
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def judge_client():
    return LLMClient(provider="openai", model=JUDGE_MODEL, base_url=JUDGE_URL, cache=False, log_calls=False,
                     retries=8)


def answer_client():
    return LLMClient(cache=False, log_calls=False, retries=2)          # local Ollama qwen3:1.7b (env defaults)


def judge_one(jc, q, candidate, excerpts):
    """M3's judge (same frozen JUDGE_SYSTEM prompt, same JSON payload, same validation as evaluate_m3.judge_one) with a
    larger output budget: gpt-oss is a reasoning model and spends tokens before the JSON, so M3's 160/320 limits cut
    it off."""
    payload = dict(question=q["question"], reference=q["answer"], candidate=candidate, cited_evidence=excerpts)
    messages = [{"role": "system", "content": M3.JUDGE_SYSTEM},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
    last = None
    for limit in (1024, 2048):
        try:
            v = json.loads(jc.chat(messages, json_mode=True, max_tokens=limit, tag="M4-E7").text)
        except (json.JSONDecodeError, LLMError) as e:
            last = e
            continue
        if isinstance(v, dict) and type(v.get("correct")) is bool and type(v.get("faithful")) is bool \
                and isinstance(v.get("reason"), str):
            return v
    raise ValueError(f"judge output invalid: {last}")


def judge(jc, q, res, retriever):
    """M3's judge on one answer. Returns verdict fields (or an error)."""
    if res.get("error"):
        return dict(correct=False, faithful=False, reason="pipeline error", judge_error="")
    if res["refused"] or not res["answer"]:
        return dict(correct=False, faithful=False, reason="refusal on an answerable question", judge_error="")
    try:
        v = judge_one(jc, q, res["answer"], M3.cited_excerpts(res, retriever))
        return dict(correct=v["correct"], faithful=v["faithful"], reason=v["reason"], judge_error="")
    except (LLMError, ValueError) as e:
        return dict(correct=None, faithful=None, reason="", judge_error=str(e)[:200])


# ------------------------------------------------------------------------------------------------ phases
def calibrate():
    jc, r = judge_client(), get_retriever()
    by_id = {q["id"]: q for q in gold()}
    rows = []
    for case in read_jsonl(ROOT / "data" / "judge_calibration.jsonl"):
        ex = [dict(doc_id=c["doc_id"], page=c["page"], text=c["text"]) for c in map(r.chunk, case["evidence"])]
        v = judge_one(jc, by_id[case["qid"]], case["candidate"], ex)
        rows.append(dict(id=case["id"], qid=case["qid"], candidate=case["candidate"][:70],
                         exp_correct=case["expected"]["correct"], got_correct=v["correct"],
                         exp_faithful=case["expected"]["faithful"], got_faithful=v["faithful"], reason=v["reason"]))
        print(case["id"], rows[-1]["got_correct"], rows[-1]["got_faithful"], flush=True)
    agree_c = sum(x["exp_correct"] == x["got_correct"] for x in rows)
    agree_f = sum(x["exp_faithful"] == x["got_faithful"] for x in rows)
    md = [f"# Judge calibration: {JUDGE_MODEL} (M4)", "",
          f"M3's 12 hand-labelled calibration cases (`data/judge_calibration.jsonl`), M3's frozen judge prompt. "
          f"Agreement: **correctness {agree_c}/12, faithfulness {agree_f}/12** "
          "(M3's llama3.1:8b judge: 8/12 and 8/12).", "",
          "| id | qid | candidate | expected correct | judge correct | expected faithful | judge faithful | reason |",
          "|---|---|---|---|---|---|---|---|"]
    md += [f"| {x['id']} | {x['qid']} | {x['candidate'].replace('|', '/')} | {x['exp_correct']} | {x['got_correct']} | "
           f"{x['exp_faithful']} | {x['got_faithful']} | {x['reason'].replace('|', '/')[:120]} |" for x in rows]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "e7_judge_calibration.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"correct {agree_c}/12, faithful {agree_f}/12")


def run(include=None, split="test", consistency=True):
    OUT.mkdir(parents=True, exist_ok=True)
    cfgs, qs = configs(include), gold(split)
    llm, jc, retriever = answer_client(), judge_client(), get_retriever()
    if not llm.health():
        raise SystemExit(f"Ollama model {llm.model} is not available")
    done = {(r["qid"], r["variant"], r["trial"]) for r in read_jsonl(ANSWERS)}
    retriever.search(qs[0]["question"], k=5)                                  # warm retrieval, model and judge
    llm.chat([{"role": "user", "content": "Reply with OK."}], max_tokens=4)
    jobs = [(q, name, 1) for q in qs for name in cfgs]
    if consistency:
        jobs += [(q, name, t) for q in qs if q["id"] in M3.CONSISTENCY_IDS
                 for name in cfgs if cfgs[name]["context"] == "chunks" for t in range(2, CONSISTENCY_RUNS + 1)]
    todo = [j for j in jobs if (j[0]["id"], j[1], j[2]) not in done]
    print(f"{len(todo)} of {len(jobs)} runs to do ({len(cfgs)} configs, {len(qs)} {split} questions)", flush=True)
    t_start = time.time()
    for i, (q, name, trial) in enumerate(todo, 1):
        c = cfgs[name]
        res = A.answer(q["question"], qid=q["id"], variant=name, run_id=f"m4_e7/{trial}", prompt_builder=c["builder"],
                       context_mode=c["context"], llm=llm, log=False)
        row = dict(qid=q["id"], split=q["split"], modality=q["modality"], cross_cloud=q.get("cross_cloud", False),
                   variant=name, trial=trial, **{k: res[k] for k in (
                       "answer", "refused", "citations", "chunk_ids", "sources", "input_tokens", "output_tokens",
                       "context_tokens", "latency_s", "retrieval_s", "llm_s", "error", "model")})
        if trial == 1:                                                         # consistency repeats are not judged
            row.update(judge(jc, q, res, retriever), judge_model=jc.model)
        append_jsonl(ANSWERS, row)
        eta = (time.time() - t_start) / i * (len(todo) - i) / 60
        print(f"[{i}/{len(todo)}] {q['id']} {name:14} t{trial} in={res['input_tokens']} out={res['output_tokens']} "
              f"{res['latency_s']}s correct={row.get('correct', '-')} faithful={row.get('faithful', '-')} "
              f"eta {eta:.0f} min", flush=True)


def rejudge():
    """Retry judge calls that failed (rate limits etc.) without re-running the answering model."""
    rows, jc, retriever = read_jsonl(ANSWERS), judge_client(), get_retriever()
    qs = {q["id"]: q for q in gold()}
    n = 0
    for r in rows:
        if r["trial"] == 1 and r.get("judge_error"):
            r.update(judge(jc, qs[r["qid"]], r, retriever))
            n += 1
    with ANSWERS.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"re-judged {n}")


def pct(v, p):
    v = sorted(v)
    k = (len(v) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def summarize(rows=None, out_name="e7_ablation", title="E7: prompt ablation and benchmark (M4)"):
    rows = rows if rows is not None else read_jsonl(ANSWERS)
    by = defaultdict(list)
    trials = defaultdict(list)
    for r in rows:
        if r["trial"] == 1:
            by[r["variant"]].append(r)
        if r["qid"] in M3.CONSISTENCY_IDS:
            trials[(r["variant"], r["qid"])].append(r)
    order = [v for v in ["baseline_pages", "m2_default", "zero_shot", "fstring", "three_shot", "jinja2", "create",
                         "optimized"] if v in by]
    base_in = mean(r["input_tokens"] for r in by["baseline_pages"]) if by.get("baseline_pages") else None
    table = []
    for v in order:
        rs = by[v]
        judged = [r for r in rs if r.get("correct") is not None]
        cited_ok = [r for r in judged if r["faithful"] and r["citations"] and not r["refused"]]
        cons_q = [sorted(trials[(v, q)], key=lambda r: r["trial"]) for q in sorted(M3.CONSISTENCY_IDS)
                  if len(trials[(v, q)]) >= CONSISTENCY_RUNS]
        same_ans = sum(sum(t["answer"] == ts[0]["answer"] and t["citations"] == ts[0]["citations"] for t in ts)
                       for ts in cons_q)
        same_ret = sum(sum(t["chunk_ids"] == ts[0]["chunk_ids"] for t in ts) for ts in cons_q)
        n_cons = sum(len(ts) for ts in cons_q)
        lat = [r["latency_s"] for r in rs]
        tin = mean(r["input_tokens"] for r in rs)
        table.append(dict(
            variant=v, n=len(rs), judged=len(judged),
            correct=sum(r["correct"] for r in judged), faithful=sum(r["faithful"] for r in judged),
            faithful_cited=len(cited_ok), cited=sum(bool(r["citations"]) for r in rs),
            refused=sum(r["refused"] for r in rs),
            in_tokens=round(tin, 1), out_tokens=round(mean(r["output_tokens"] for r in rs), 1),
            in_vs_baseline=f"{(tin / base_in - 1) * 100:+.0f}%" if base_in else "",
            p50=round(median(lat), 2), p95=round(pct(lat, 95), 2),
            consistency_answer=f"{same_ans}/{n_cons}" if n_cons else "-",
            consistency_retrieval=f"{same_ret}/{n_cons}" if n_cons else "-"))
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / f"{out_name}.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(table[0]))
        w.writeheader()
        w.writerows(table)
    n = table[0]["n"] if table else 0
    md = [f"# {title}", "",
          f"{n} questions per row; answering model {rows[0]['model'] if rows else '?'} (local Ollama), judge "
          f"{JUDGE_MODEL} (Groq) with M3's frozen judge prompt. Input tokens include the whole prompt (instruction + "
          "sources); `vs pages` compares with the naive whole-page baseline. Consistency: identical answer + citations "
          f"(and identical retrieved chunks) over {CONSISTENCY_RUNS} runs of t01, b03, f02.", "",
          "| Prompt | Correct | Faithful | Faithful + cited | Cited | Refused | Input tok | vs pages | Output tok | "
          "P50 s | P95 s | Consistent answers | Consistent retrieval |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for t in table:
        md.append(f"| {t['variant']} | {t['correct']}/{t['judged']} | {t['faithful']}/{t['judged']} | "
                  f"{t['faithful_cited']}/{t['judged']} | {t['cited']}/{t['n']} | {t['refused']}/{t['n']} | "
                  f"{t['in_tokens']:.0f} | {t['in_vs_baseline']} | {t['out_tokens']:.0f} | {t['p50']} | {t['p95']} | "
                  f"{t['consistency_answer']} | {t['consistency_retrieval']} |")
    # per-modality correctness
    mods = sorted({r["modality"] for r in rows})
    md += ["", "Correct answers by modality:", "", "| Prompt | " + " | ".join(mods) + " |",
           "|---|" + "---|" * len(mods)]
    for v in order:
        cells = []
        for m in mods:
            rs = [r for r in by[v] if r["modality"] == m and r.get("correct") is not None]
            cells.append(f"{sum(r['correct'] for r in rs)}/{len(rs)}")
        md.append(f"| {v} | " + " | ".join(cells) + " |")
    errs = sum(1 for r in rows if r.get("judge_error"))
    if errs:
        md += ["", f"{errs} judge calls failed and are excluded (run `python src/m4_ablation.py rejudge`)."]
    (OUT / f"{out_name}.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("phase", choices=("calibrate", "run", "rejudge", "summary"))
    ap.add_argument("--variants", nargs="*", help="subset of configs (default: all)")
    ap.add_argument("--no-consistency", action="store_true")
    a = ap.parse_args()
    if a.phase == "calibrate":
        calibrate()
    elif a.phase == "run":
        run(a.variants, consistency=not a.no_consistency)
    elif a.phase == "rejudge":
        rejudge()
    else:
        summarize()


if __name__ == "__main__":
    main()
