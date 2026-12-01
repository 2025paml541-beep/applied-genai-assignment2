"""M4: prompt variants for the answering step (Task A5 / E7).

Every variant is a builder with M2's prompt_builder contract:

    builder(question, sources, history_msgs, plan) -> list[{"role", "content"}]

    from prompts import VARIANTS
    answer(q, prompt_builder=VARIANTS["jinja2"], variant="jinja2")

The variants differ only in how the instruction is written. All of them receive the same retrieved sources in the
same format (M2's `format_sources`, except Jinja2, which renders the same fields from its template), ask for the
same citation style [S1] and the same exact refusal sentence, which M2's pipeline and M4's output guard detect.

    zero_shot   one bare user message: task + sources + question, no role, no rules beyond citing and refusing
    fstring     Python f-string with typed slots (role, rules, provider list, sources, question, answer format)
    three_shot  the f-string prompt plus three worked examples as chat turns (table, figure, refusal), taken from
                corpus documents that are not in the golden set, so no evaluation question leaks into the prompt
    jinja2      Jinja2 template (templates/answer.j2) filled from the metadata ontology: provider scope, reading
                notes for the source modalities actually retrieved, equivalence hints for comparison questions
    create      CREATE framework: Character, Request, Examples, Adjustments, Type of output, Extras (ontology hints)
"""
from __future__ import annotations

import json
import pathlib
import sys

import jinja2

SRC = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))

from answer import REFUSAL, format_sources            # noqa: E402  M2's source formatting and refusal sentence
from ontology import get_ontology                      # noqa: E402

from .examples import EXAMPLES                         # noqa: E402

TEMPLATES = pathlib.Path(__file__).resolve().parent / "templates"
OPTIMIZED_PATH = SRC.parent / "results" / "m4" / "e8_optimized_prompt.json"
_env = jinja2.Environment(loader=jinja2.FileSystemLoader(TEMPLATES), trim_blocks=True, lstrip_blocks=True,
                          keep_trailing_newline=False, undefined=jinja2.StrictUndefined)


def _messages(system: str | None, user: str, history_msgs=None, shots=None) -> list[dict]:
    msgs = [{"role": "system", "content": system}] if system else []
    for ex in shots or []:
        msgs += [{"role": "user", "content": ex["user"]}, {"role": "assistant", "content": ex["assistant"]}]
    msgs += list(history_msgs or [])
    msgs.append({"role": "user", "content": user})
    return msgs


# ------------------------------------------------------------------------------------------------ 1. zero-shot
def zero_shot(question, sources, history_msgs=None, plan=None):
    user = (f"Answer the question using these sources and cite them like [S1]. If they do not contain the answer, "
            f"reply: {REFUSAL}\n\nSources:\n{format_sources(sources)}\n\nQuestion: {question}")
    return _messages(None, user, history_msgs)


# ------------------------------------------------------------------------------------------------ 2. f-string
FSTRING_SYSTEM = (
    "You are a cloud architecture assistant for solution architects.\n"
    "Rules:\n"
    "1. Use ONLY the numbered sources. Do not add outside knowledge.\n"
    "2. Put the source number in square brackets after every fact, e.g. [S2].\n"
    "3. Answer directly in 1-3 sentences. No preamble, no analysis of the sources.\n"
    f"4. If the sources do not contain the answer, reply exactly: {REFUSAL}")


def _fstring_user(question: str, sources: list[dict], plan) -> str:
    providers: list[str] = list(getattr(plan, "providers", []) or [])
    n_sources: int = len(sources)
    scope = ", ".join(p.upper() for p in providers) if providers else "any provider"
    return (f"Provider(s) in question: {scope}\n"
            f"Sources ({n_sources}):\n{format_sources(sources)}\n\n"
            f"Question: {question}\n"
            f"Answer (1-3 sentences, cite [S#]):")


def fstring(question, sources, history_msgs=None, plan=None):
    return _messages(FSTRING_SYSTEM, _fstring_user(question, sources, plan), history_msgs)


# ------------------------------------------------------------------------------------------------ 3. three-shot
def three_shot(question, sources, history_msgs=None, plan=None):
    shots = [dict(user=f"Provider(s) in question: {ex['scope']}\nSources (1):\n{ex['source']}\n\n"
                       f"Question: {ex['question']}\nAnswer (1-3 sentences, cite [S#]):",
                  assistant=ex["answer"].replace("{REFUSAL}", REFUSAL)) for ex in EXAMPLES]
    return _messages(FSTRING_SYSTEM, _fstring_user(question, sources, plan), history_msgs, shots)


# ------------------------------------------------------------------------------------------------ 4. Jinja2 + ontology
def jinja2_prompt(question, sources, history_msgs=None, plan=None):
    ctx = get_ontology().prompt_context(question, sources, plan)
    system = _env.get_template("answer_system.j2").render(refusal=REFUSAL, **ctx)
    user = _env.get_template("answer_user.j2").render(question=question, sources=sources, **ctx)
    return _messages(system, user, history_msgs)


# ------------------------------------------------------------------------------------------------ 5. CREATE
def create(question, sources, history_msgs=None, plan=None):
    ctx = get_ontology().prompt_context(question, sources, plan)
    ex = EXAMPLES[0]
    extras = [ctx["provider_scope"]] + ctx["modality_notes"] + [f"Equivalent names (hint only, cite the sources): {h}"
                                                                 for h in ctx["equivalence_hints"]]
    system = (
        "C - Character: You are a precise research assistant for cloud solution architects who answers only from "
        "official AWS, Azure and Google Cloud documents.\n"
        "R - Request: Answer the user's question using only the numbered sources provided.\n"
        f"E - Example: Question: {ex['question']} -> Answer: {ex['answer']}\n"
        "A - Adjustments: 1-3 sentences; put the source number after every fact, e.g. [S2]; no outside knowledge; "
        f"no preamble or analysis; if the sources do not contain the answer, reply exactly: {REFUSAL}\n"
        "T - Type of output: plain text, the direct answer first, citations inline.\n"
        "E - Extras: " + " ".join(extras))
    user = f"Sources:\n{format_sources(sources)}\n\nQuestion: {question}"
    return _messages(system, user, history_msgs)


# ------------------------------------------------------------------------------------------------ 6. optimised (E8)
JINJA2_SYSTEM_TEMPLATE = (TEMPLATES / "answer_system.j2").read_text(encoding="utf-8")   # E8 starts from this text


def from_template(system_template: str):
    """A Jinja2-variant builder with a different system template (same placeholders, same user message).
    E8 uses it to score every candidate the optimiser writes."""
    tpl = _env.from_string(system_template)

    def builder(question, sources, history_msgs=None, plan=None):
        ctx = get_ontology().prompt_context(question, sources, plan)
        system = tpl.render(refusal=REFUSAL, **ctx)
        user = _env.get_template("answer_user.j2").render(question=question, sources=sources, **ctx)
        return _messages(system, user, history_msgs)
    return builder


def optimized(question, sources, history_msgs=None, plan=None):
    """The system template produced by the E8 critique-and-rewrite loop (results/m4/e8_optimized_prompt.json)."""
    spec = json.loads(OPTIMIZED_PATH.read_text(encoding="utf-8"))
    return from_template(spec["system_template"])(question, sources, history_msgs, plan)


VARIANTS = {"zero_shot": zero_shot, "fstring": fstring, "three_shot": three_shot, "jinja2": jinja2_prompt,
            "create": create}
if OPTIMIZED_PATH.exists():
    VARIANTS["optimized"] = optimized
