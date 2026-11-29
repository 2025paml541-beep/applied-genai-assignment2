"""M2: the end-to-end query path and the team hand-off function.

    from answer import answer
    out = answer("What is the Azure equivalent of AWS Marketplace?")
    out = answer("And on Google Cloud?", history=memory_or_messages)     # follow-up
    out["answer"], out["citations"], out["chunk_ids"], out["input_tokens"], out["output_tokens"], out["latency_s"]

Signature agreed with M3/M4: answer(question, history) -> {answer, citations, chunk_ids, input_tokens, output_tokens,
latency_s, ...}. Extra keyword arguments let M3/M4 run experiments without touching this file:

    qid, variant              ids written to the log (golden-set id, prompt-variant name)
    prompt_builder            callable(question, sources, history_msgs, plan) -> messages   (M4's prompt variants)
    k, mode, routing, rerank, filters      retrieval settings (see retrieve.py)
    context_mode              "chunks" (default) | "pages" = naive baseline that sends the whole retrieved pages
    token_budget              max context tokens in chunks mode
    use_cache                 long-term answer cache on/off (consistency is reported both ways)
    history_in_prompt         also send the chat history to the answering prompt (default False: the standalone
                              rewrite already carries the context)
    guard_in / guard_out      M4's guardrail callables (see set_guards)
    log                       append one row to results/logs/queries.csv (default True)

Query path:  guard_in -> follow-up rewrite -> answer cache -> hybrid retrieval -> evidence gate (refuse without an
LLM call when nothing relevant is found) -> context assembly -> prompt -> LLM -> citation parsing -> guard_out -> log.
"""
from __future__ import annotations

import csv
import json
import pathlib
import re
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from llm_client import count_tokens, get_client          # noqa: E402
from memory import (AnswerCache, ConversationMemory, answer_from_memory, is_source_question,  # noqa: E402
                    rewrite_followup)
from retrieve import analyze_query, get_retriever          # noqa: E402

QUERY_LOG = ROOT / "results" / "logs" / "queries.csv"
LOG_COLUMNS = ["ts", "run_id", "qid", "variant", "question", "standalone_question", "rewrite", "answer", "refused",
               "grounded", "citations", "chunk_ids", "input_tokens", "output_tokens", "context_tokens",
               "latency_s", "guard_in_s", "rewrite_s", "retrieval_s", "llm_s", "guard_out_s", "cached",
               "model", "provider", "k", "mode", "routing", "rerank", "context_mode", "top_dense", "error"]
REFUSAL = "I could not find this in the indexed cloud architecture documents, so I cannot answer it."
# Evidence gate: best dense cosine below this = no relevant evidence -> refuse with 0 LLM tokens. Calibrated in E3
# (results/e3_evidence_gate.md): in-scope questions >= 0.796, out-of-scope <= 0.578; 0.65 keeps a margin on both sides.
MIN_DENSE = 0.65

DEFAULT_SYSTEM = (
    "You are a cloud architecture assistant for solution architects. Answer ONLY from the numbered sources. "
    "Cite every fact with its source number in square brackets, e.g. [S2]. Be concise: 1-3 sentences. "
    "If the sources do not contain the answer, reply exactly: " + REFUSAL)

_lock = threading.Lock()
_cache: AnswerCache | None = None
_guards = {"in": None, "out": None}


def set_guards(guard_in=None, guard_out=None):
    """Register M4's guardrails once for every call.
    guard_in(question) -> {"allowed": bool, "reason": str, "message": str (optional reply when blocked)}
    guard_out(result_dict, sources) -> result_dict (may set answer/refused/grounded)."""
    _guards["in"], _guards["out"] = guard_in, guard_out


def _strip_header(text: str) -> str:
    """M1 prefixes each chunk with '[Title > Section]'; the source header already carries it, so drop it."""
    if text.startswith("["):
        nl = text.find("\n")
        if 0 < nl and text[nl - 1] == "]":
            return text[nl + 1:]
    return text


def build_sources(hits, retriever, context_mode="chunks", token_budget=1200) -> list[dict]:
    """Turn hits into numbered sources. Each source: id (S1..), doc_id, page, modality, title, section, text."""
    sources = []
    if context_mode == "pages":                               # naive baseline: whole pages of the retrieved hits
        pages: dict[tuple, list] = {}                         # (doc_id, page) -> hits, in rank order
        for h in hits:
            pages.setdefault((h.chunk["doc_id"], h.chunk["page"]), []).append(h)
        for n, ((doc, page), hs) in enumerate(pages.items(), 1):
            c = hs[0].chunk
            sources.append(dict(id=f"S{n}", doc_id=doc, page=page, modality="page", title=c["title"], section="",
                                source_url=c.get("source_url"), chunk_ids=[h.chunk_id for h in hs],
                                text=retriever.page_text(doc, page)))
        return sources
    used = 0
    for h in hits:
        c = h.chunk
        text = _strip_header(c["text"])
        t = count_tokens(text)
        if sources and used + t > token_budget:              # always keep at least the best chunk
            continue
        used += t
        sources.append(dict(id=f"S{len(sources) + 1}", doc_id=c["doc_id"], page=c["page"], modality=c["modality"],
                            title=c["title"], section=c.get("section", ""), source_url=c.get("source_url"),
                            chunk_ids=[c["chunk_id"]], text=text))
    return sources


def format_sources(sources: list[dict]) -> str:
    blocks = []
    for s in sources:
        where = f"{s['title']}" + (f" > {s['section']}" if s.get("section") else "")
        blocks.append(f"[{s['id']}] {s['doc_id']} p.{s['page']} ({s['modality']}) {where}\n{s['text']}")
    return "\n\n".join(blocks)


def default_prompt(question, sources, history_msgs, plan) -> list[dict]:
    """Default grounded prompt (M4's variants replace this through prompt_builder)."""
    msgs = [{"role": "system", "content": DEFAULT_SYSTEM}]
    msgs += history_msgs
    msgs.append({"role": "user", "content": f"Sources:\n{format_sources(sources)}\n\nQuestion: {question}"})
    return msgs


CITE_RE = re.compile(r"\[(S\d+(?:\s*,\s*S\d+)*)\]")


def resolve_citations(text: str, sources: list[dict]) -> tuple[str, list[dict]]:
    """Replace [S2] / [S1, S3] with [doc_id p.N] and return the cited sources (in order of first use)."""
    by_id = {s["id"]: s for s in sources}
    cited = []

    def sub(m):
        refs = []
        for sid in re.split(r"\s*,\s*", m.group(1)):
            s = by_id.get(sid)
            if s:
                if s not in cited:
                    cited.append(s)
                refs.append(f"{s['doc_id']} p.{s['page']}")
        return "[" + "; ".join(refs) + "]" if refs else ""
    out = CITE_RE.sub(sub, text)
    cites = [dict(doc_id=s["doc_id"], page=s["page"], title=s["title"], modality=s["modality"],
                  source_url=s.get("source_url"), chunk_ids=s["chunk_ids"]) for s in cited]
    return out.strip(), cites


def _log(row: dict):
    QUERY_LOG.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        new = not QUERY_LOG.exists()
        with QUERY_LOG.open("a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=LOG_COLUMNS, extrasaction="ignore")
            if new:
                w.writeheader()
            w.writerow({k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in row.items()})


def answer(question: str, history=None, *, qid: str = "", variant: str = "default", run_id: str = "",
           prompt_builder=None, k: int = 5, mode: str = "hybrid", routing: str = "auto", rerank: bool = False,
           filters: dict | None = None, context_mode: str = "chunks", token_budget: int = 1200,
           use_cache: bool = False, guard_in=None, guard_out=None, min_dense: float = MIN_DENSE,
           max_tokens: int = 300, log: bool = True, llm=None, update_memory: bool = True,
           history_in_prompt: bool = False) -> dict:
    global _cache
    t_start = time.perf_counter()
    llm = llm or get_client()
    memory = ConversationMemory.from_history(history)
    guard_in = guard_in or _guards["in"]
    guard_out = guard_out or _guards["out"]
    res = dict(qid=qid, variant=variant, run_id=run_id, question=question, standalone_question=question,
               rewrite="none", answer="", refused=False, grounded=None, citations=[], chunk_ids=[], sources=[],
               input_tokens=0, output_tokens=0, context_tokens=0, latency_s=0.0, guard_in_s=0.0, rewrite_s=0.0,
               retrieval_s=0.0, llm_s=0.0, guard_out_s=0.0, cached=False, model=llm.model, provider=llm.provider,
               k=k, mode=mode, routing=routing, rerank=rerank, context_mode=context_mode, top_dense=None, error="")

    def finish():
        res["latency_s"] = round(time.perf_counter() - t_start, 3)
        if update_memory and isinstance(history, ConversationMemory) and not res["error"]:
            history.add(question, res["standalone_question"], res["answer"], res["citations"])
        if log:
            _log(dict(res, ts=time.strftime("%Y-%m-%dT%H:%M:%S"),
                      citations=[f"{c['doc_id']} p.{c['page']}" for c in res["citations"]]))
        return res

    # 1. input guardrail (M4) -------------------------------------------------------------------------------
    if guard_in:
        t = time.perf_counter()
        verdict = guard_in(question) or {"allowed": True}
        res["guard_in_s"] = round(time.perf_counter() - t, 4)
        if not verdict.get("allowed", True):
            res.update(answer=verdict.get("message") or f"Request blocked: {verdict.get('reason', 'guardrail')}.",
                       refused=True, grounded=True, error=f"blocked:{verdict.get('reason', '')}")
            return finish()

    # 2. follow-up rewriting (short-term memory) ------------------------------------------------------------
    if is_source_question(question, memory):                 # "which document/page was that?": no retrieval, no LLM
        text, cites = answer_from_memory(memory)
        res.update(answer=text, citations=cites, grounded=True, rewrite="memory",
                   standalone_question=memory.turns[-1].standalone,
                   chunk_ids=[cid for c in cites for cid in c.get("chunk_ids", [])])
        return finish()
    t = time.perf_counter()
    standalone, method, usage = rewrite_followup(question, memory, llm)
    res.update(standalone_question=standalone, rewrite=method, rewrite_s=round(time.perf_counter() - t, 3))
    res["input_tokens"] += usage.get("input_tokens", 0)
    res["output_tokens"] += usage.get("output_tokens", 0)

    # 3. long-term answer cache ----------------------------------------------------------------------------
    cache_key = None
    if use_cache:
        _cache = _cache or AnswerCache()
        cache_key = AnswerCache.key(standalone, model=llm.model, variant=variant, k=k, mode=mode, routing=routing,
                                    rerank=rerank, filters=filters, context_mode=context_mode,
                                    history=bool(len(memory)))
        hit = _cache.get(cache_key)
        if hit:
            res.update({f: hit[f] for f in ("answer", "refused", "grounded", "citations", "chunk_ids", "top_dense")},
                       cached=True)
            return finish()

    # 4. retrieval -----------------------------------------------------------------------------------------
    t = time.perf_counter()
    retriever = get_retriever()
    plan = analyze_query(standalone)
    try:
        hits = retriever.search(standalone, k=k, mode=mode, routing=routing, rerank=rerank, filters=filters)
    except Exception as e:                                   # bad filter etc.: fail closed with a refusal
        hits, res["error"] = [], f"retrieval:{e}"
    res["retrieval_s"] = round(time.perf_counter() - t, 3)
    res["chunk_ids"] = [h.chunk_id for h in hits]
    res["top_dense"] = round(max((h.dense for h in hits), default=0.0), 4)

    # 5. evidence gate: nothing relevant -> refuse without spending LLM tokens -------------------------------
    if not hits or res["top_dense"] < min_dense:
        res.update(answer=REFUSAL, refused=True, grounded=True)
        return finish()

    # 6-8. context assembly, prompt, LLM ---------------------------------------------------------------------
    sources = build_sources(hits, retriever, context_mode, token_budget)
    res["sources"] = [{kk: s[kk] for kk in ("id", "doc_id", "page", "modality", "title", "chunk_ids")} for s in sources]
    res["context_tokens"] = sum(count_tokens(s["text"]) for s in sources)
    builder = prompt_builder or default_prompt
    # The standalone rewrite already carries the conversation context, so by default no chat history is sent to the
    # answering prompt: fewer tokens, the same prompt for the same standalone question (NFR1), and no copying of the
    # previous answer (E4 failure C3 turn 2). history_in_prompt=True restores it for comparison.
    messages = builder(standalone, sources, memory.to_messages() if history_in_prompt else [], plan)
    try:
        r = llm.chat(messages, max_tokens=max_tokens, tag=f"answer:{variant}")
    except Exception as e:
        res.update(answer="The answering model is unavailable right now; please retry.", refused=True,
                   error=f"llm:{e}"[:300])
        return finish()
    res["llm_s"] = r.latency_s
    res["input_tokens"] += r.input_tokens
    res["output_tokens"] += r.output_tokens
    res["cached"] = r.cached

    # 9. citations + basic output check ------------------------------------------------------------------------
    text, cites = resolve_citations(r.text, sources)
    refused = REFUSAL.lower()[:40] in text.lower() or not text
    res.update(answer=text or REFUSAL, citations=cites, refused=refused, grounded=bool(cites) or refused)

    # 10. output guardrail (M4) ------------------------------------------------------------------------------
    if guard_out:
        t = time.perf_counter()
        res = guard_out(res, sources) or res
        res["guard_out_s"] = round(time.perf_counter() - t, 4)

    if cache_key and not res["error"]:
        _cache.put(cache_key, {f: res[f] for f in ("answer", "refused", "grounded", "citations", "chunk_ids",
                                                   "top_dense")})
    return finish()


def ask(question: str, memory: ConversationMemory | None = None, **kw) -> dict:
    """Convenience for the notebook/demo: answer and print with sources."""
    out = answer(question, memory, **kw)
    print(f"Q: {question}")
    if out["rewrite"] != "none":
        print(f"   (standalone: {out['standalone_question']})")
    print(f"A: {out['answer']}")
    for c in out["citations"]:
        print(f"   - {c['doc_id']} p.{c['page']} [{c['modality']}] {c['title']}  {c['source_url'] or ''}")
    print(f"   tokens in/out {out['input_tokens']}/{out['output_tokens']}, latency {out['latency_s']} s "
          f"(retrieval {out['retrieval_s']} s, LLM {out['llm_s']} s)")
    return out


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Ask the Part A system one question")
    ap.add_argument("question")
    ap.add_argument("--pages", action="store_true", help="naive baseline: send whole pages")
    ap.add_argument("--rerank", action="store_true")
    a = ap.parse_args()
    ask(a.question, context_mode="pages" if a.pages else "chunks", rerank=a.rerank, variant="cli")
