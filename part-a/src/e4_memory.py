"""M2 experiment E4: multi-turn conversation with follow-up queries (memory demonstration).

    python src/e4_memory.py

Runs scripted conversations through answer() with a ConversationMemory. As a control, every follow-up turn is also
asked WITHOUT memory, to show what the memory layer changes. Writes results/e4_memory_transcript.md and
results/e4_memory_log.json; every turn is also appended to results/logs/queries.csv (run_id e4).
"""
from __future__ import annotations

import copy
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from answer import answer             # noqa: E402
from llm_client import get_client     # noqa: E402
from memory import ConversationMemory  # noqa: E402

CONVERSATIONS = {
    "C1 cross-cloud service mapping (tables)": [
        "What is the Azure equivalent of AWS Marketplace?",
        "And what about Google Cloud?",
        "Which document says that, and on what page?",
    ],
    "C2 architecture diagram (figure)": [
        "In the centralized internet egress architecture, which service connects the workload VPCs to the egress "
        "VPC with the NAT gateway?",
        "What does the NAT gateway in it do?",
        "Is communication between the workload VPCs allowed in that design?",
    ],
    "C3 framework pillar across providers (text)": [
        "What are the core principles of the Google Cloud reliability pillar?",
        "How does AWS describe the same pillar?",
    ],
}


def cite(out):
    return ", ".join(f"{c['doc_id']} p.{c['page']}" for c in out["citations"]) or "-"


def main():
    llm = get_client()
    log, md = [], ["# E4: multi-turn memory transcript\n",
                   f"Model: `{llm.model}` via {llm.provider}, temperature 0, seed 42. Retrieval: hybrid + auto routing, k=5. "
                   "Memory: last 3 turns; follow-ups are rewritten into standalone questions before retrieval; "
                   "questions about the previous answer's sources are answered from memory.\n"]
    for name, turns in CONVERSATIONS.items():
        mem = ConversationMemory(max_turns=3)
        md += [f"## {name}\n", "| Turn | User | Standalone query (method) | Answer | Sources | Tokens in/out | "
               "Latency s |", "|---|---|---|---|---|---|---|"]
        controls = []
        for i, q in enumerate(turns, 1):
            before = copy.deepcopy(mem)                      # state before this turn, for the history-in-prompt control
            out = answer(q, mem, qid=f"e4-{name[:2]}-{i}", variant="e4_memory", run_id="e4")
            log.append(dict(conversation=name, turn=i, memory=True, **{k: out[k] for k in (
                "question", "standalone_question", "rewrite", "answer", "citations", "chunk_ids", "input_tokens",
                "output_tokens", "latency_s", "refused")}))
            ans = out["answer"].replace("|", "/").replace("\n", " ")
            md.append(f"| {i} | {q} | {out['standalone_question']} ({out['rewrite']}) | {ans} | {cite(out)} | "
                      f"{out['input_tokens']}/{out['output_tokens']} | {out['latency_s']} |")
            print(f"[{name}] {i}. {q}\n   -> {out['standalone_question']} ({out['rewrite']})\n   A: {out['answer'][:200]}")
            if i > 1:                                        # control: same follow-up, no conversation history
                ctl = answer(q, None, qid=f"e4-{name[:2]}-{i}-nomem", variant="e4_no_memory", run_id="e4")
                log.append(dict(conversation=name, turn=i, memory=False, **{k: ctl[k] for k in (
                    "question", "standalone_question", "rewrite", "answer", "citations", "chunk_ids", "input_tokens",
                    "output_tokens", "latency_s", "refused")}))
                hst = answer(q, before, qid=f"e4-{name[:2]}-{i}-hist", variant="e4_history_in_prompt", run_id="e4",
                             history_in_prompt=True, update_memory=False)
                log.append(dict(conversation=name, turn=i, memory="history_in_prompt", **{k: hst[k] for k in (
                    "question", "standalone_question", "rewrite", "answer", "citations", "chunk_ids", "input_tokens",
                    "output_tokens", "latency_s", "refused")}))
                flat = lambda o: o["answer"].replace("|", "/").replace(chr(10), " ")
                controls.append(f"| {i} | {q} | no memory | {flat(ctl)} | {cite(ctl)} | {ctl['input_tokens']} |")
                controls.append(f"| {i} | {q} | memory + chat history in prompt | {flat(hst)} | {cite(hst)} | "
                                f"{hst['input_tokens']} |")
                controls.append(f"| {i} | {q} | **memory, rewrite only (chosen)** | {flat(out)} | {cite(out)} | "
                                f"{out['input_tokens']} |")
        md += ["\nControl, the same follow-ups **without memory**:\n", "| Turn | User | Answer | Sources |",
               "|---|---|---|---|", *controls, ""]
    md += ["## Design note\n",
           "* **Short-term memory** (`memory.ConversationMemory`): a window of the last 3 turns storing the user "
           "question, the standalone rewrite, the answer and its citations. Only standalone questions and answers "
           "truncated to 400 characters are replayed to the LLM; old retrieved chunks are never re-sent, so memory "
           "adds a bounded number of tokens per turn.",
           "* **Follow-up rewriting**: a regex test (pronouns such as *it/that/the same*, openers such as *what "
           "about / and*, or a question of 5 words or fewer) decides whether a question depends on the conversation. "
           "Only then a few-shot prompt (~200 tokens, 4 examples) asks the LLM for a standalone question, which is "
           "what retrieval sees. Without the examples the 1.7B model echoed the follow-up unchanged. If the LLM call "
           "fails, a rule-based fallback appends the previous standalone question as context.",
           "* **No chat history in the answering prompt** (default `history_in_prompt=False`): the standalone "
           "rewrite already carries the context, so the answer step is stateless. In the first E4 run, sending the "
           "history made the model copy its previous answer (C3 turn 2 repeated the Google Cloud principles for AWS); "
           "the controls above compare both settings, and leaving history out also saves input tokens.",
           "* **Provider filter on follow-ups**: even without history, C3 turn 2 first cited the Google Cloud page "
           "(its heading 'Core principles' matched the wording). Retrieval now uses routing='auto' (a hard "
           "`cloud_provider` filter when one provider is named and the question is not a comparison; see E3 config I), "
           "so an AWS question can only cite AWS documents.",
           "* **Source questions** (*which document / page / citation*) are answered from the citations stored "
           "in memory: no retrieval and no LLM call.",
           "* **Long-term memory** (`memory.AnswerCache`, `answer(..., use_cache=True)`): final answers keyed by the "
           "normalised standalone question, model, prompt variant and retrieval settings; a repeat costs 0 LLM "
           "tokens and returns the identical answer. The LLM client has a second, request-level cache "
           "(`LLM_CACHE=1`). Both are off by default so experiments measure real model calls.",
           ""]
    out_md = ROOT / "results" / "e4_memory_transcript.md"
    out_md.write_text("\n".join(md), encoding="utf-8")
    json.dump(log, open(ROOT / "results" / "e4_memory_log.json", "w", encoding="utf-8"), indent=1)
    print(f"wrote {out_md}")


if __name__ == "__main__":
    main()
