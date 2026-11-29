"""M2 (Task A2, E4): conversation memory, follow-up rewriting and the long-term answer cache.

Three layers:

1. Short-term conversational memory (`ConversationMemory`): a sliding window of the last `max_turns` question /
   answer pairs, each with its citations. Only a compact form (question, answer text) is ever sent to the model,
   never the old retrieved chunks, so memory costs a bounded number of tokens per query.
2. Follow-up rewriting (`rewrite_followup`): retrieval needs a standalone query ("What about Google Cloud?" retrieves
   nothing useful). A cheap regex test decides whether a question depends on the conversation; only then is the LLM
   asked to rewrite it (few-shot, temperature 0, <=64 output tokens). Provider swaps ("What about Azure?") are
   rewritten by a deterministic rule instead, and LLM rewrites are validated; on failure a rule-based fallback joins the
   follow-up to the previous standalone question.
3. Long-term memory (`AnswerCache`): a persistent JSON cache of final answers keyed by the normalised standalone
   question + model + prompt variant + retrieval settings. Repeated questions cost zero LLM tokens and return the
   identical answer (NFR1). It is switchable so consistency can be reported with and without it.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
import threading
from collections import deque
from dataclasses import dataclass, field

ROOT = pathlib.Path(__file__).resolve().parents[1]
ANSWER_CACHE = ROOT / "results" / "cache" / "answer_cache.json"

FOLLOWUP_RE = re.compile(
    r"^(and|also|what about|how about|and what|same for|now|then|ok|okay)\b|"
    r"\b(it|its|it's|they|them|their|that|this|those|these|there|he|she|former|latter|above|previous|"
    r"same|one|ones|else|instead|too)\b",
    re.I)
REWRITE_SYSTEM = (
    "Rewrite the follow-up as ONE standalone question. Resolve 'it', 'that', 'the same' and 'what about X' from "
    "the previous question. If the follow-up names a different cloud provider, ask the same thing about THAT "
    "provider and drop the old one, unless the question is about an equivalent of a specific product. Keep all "
    "product names. Output only the question.")
# Few-shot examples: a 1.7B model echoes the follow-up unchanged without them (see results/e4_memory_transcript.md).
REWRITE_SHOTS = [
    ("What is the Azure equivalent of AWS Lambda?", "What about Google Cloud?",
     "What is the Google Cloud equivalent of AWS Lambda?"),
    ("Which AWS service provides managed Kubernetes?", "What about Azure?",
     "Which Azure service provides managed Kubernetes?"),
    ("What does AWS Shield Advanced protect against?", "Does it cost extra?", "Does AWS Shield Advanced cost extra?"),
    ("In the serverless scheduler architecture, what triggers the Lambda function?",
     "And where are the results stored?", "In the serverless scheduler architecture, where are the results stored?"),
    ("What are the design principles of the AWS security pillar?", "How does Google Cloud describe the same pillar?",
     "What are the design principles of the Google Cloud security pillar?"),
]
# Questions about the previous answer's sources are answered from memory, with no retrieval and no LLM call.
SOURCE_Q_RE = re.compile(r"\b(which|what) (document|doc|source|whitepaper|page)s?\b|\bwhere (did|does|is) "
                         r"(that|this|it)\b.*\b(come from|say|stated)|\b(cite|citation|reference)s?\b", re.I)

# Provider swaps ("What about Azure?", "How does AWS describe the same pillar?") are the core cross-cloud follow-up.
# The 1.7B model got them wrong in E4, so they are rewritten deterministically (no LLM call, 0 tokens).
PROVIDER_NAMES = {"aws": "AWS", "azure": "Azure", "gcp": "Google Cloud"}
PROVIDER_MENTION = re.compile(r"\b(Amazon Web Services|AWS|Microsoft Azure|Azure|Google Cloud Platform|Google Cloud|"
                              r"GCP)\b", re.I)
SWAP_RE = re.compile(r"^\s*(and\s+|so\s+)?((what|how)\s+about|(and\s+)?(for|on|in|with))\s+(the\s+)?"
                     r"(aws|amazon|azure|microsoft azure|google cloud|gcp|google)\s*\??\s*$|\bsame\b", re.I)
EQUIV_RE = re.compile(r"\b(Amazon Web Services|AWS|Microsoft Azure|Azure|Google Cloud|GCP)(\s+(?:equivalent|"
                      r"counterpart|alternative|version))\b", re.I)


def providers_in(text: str) -> list[str]:
    from retrieve import analyze_query
    return analyze_query(text).providers


def provider_swap(question: str, previous: str) -> str | None:
    """Deterministic rewrite for follow-ups that only change the cloud provider; None when not applicable."""
    new = providers_in(question)
    if len(new) != 1 or not SWAP_RE.search(question):
        return None
    target = PROVIDER_NAMES[new[0]]
    old = providers_in(previous)
    if new[0] in old and len(old) == 1:
        return None                                          # same provider: not a swap
    if EQUIV_RE.search(previous):                            # "the Azure equivalent of AWS X" -> swap only "Azure"
        return EQUIV_RE.sub(lambda m: target + m.group(2), previous, count=1)
    if len(old) == 1:                                        # "the Google Cloud reliability pillar" -> AWS
        return PROVIDER_MENTION.sub(target, previous)
    return None


@dataclass
class Turn:
    question: str              # what the user typed
    standalone: str            # the rewritten, self-contained question used for retrieval
    answer: str
    citations: list = field(default_factory=list)


class ConversationMemory:
    """Short-term memory for one conversation (one per user session)."""

    def __init__(self, max_turns: int = 3, max_answer_chars: int = 400):
        self.turns: deque[Turn] = deque(maxlen=max_turns)
        self.max_answer_chars = max_answer_chars

    def add(self, question, standalone, answer, citations=None):
        self.turns.append(Turn(question, standalone, answer, list(citations or [])))

    def clear(self):
        self.turns.clear()

    def __len__(self):
        return len(self.turns)

    def to_messages(self) -> list[dict]:
        """Compact chat history for the answering prompt (answers truncated to bound the token cost)."""
        msgs = []
        for t in self.turns:
            msgs.append({"role": "user", "content": t.standalone})
            a = t.answer if len(t.answer) <= self.max_answer_chars else t.answer[: self.max_answer_chars] + " ..."
            msgs.append({"role": "assistant", "content": a})
        return msgs

    def transcript(self) -> str:
        return "\n".join(f"User: {t.standalone}\nAssistant: {t.answer[:self.max_answer_chars]}" for t in self.turns)

    @property
    def last_citations(self) -> list:
        return self.turns[-1].citations if self.turns else []

    @classmethod
    def from_history(cls, history) -> "ConversationMemory":
        """Accept a ConversationMemory, None, or an OpenAI-style list of {role, content} messages."""
        if isinstance(history, ConversationMemory):
            return history
        mem = cls()
        if history:
            q = None
            for m in history:
                if m.get("role") == "user":
                    q = m["content"]
                elif m.get("role") == "assistant" and q is not None:
                    mem.add(q, q, m["content"], m.get("citations"))
                    q = None
        return mem


def needs_rewrite(question: str, memory: ConversationMemory) -> bool:
    if not len(memory):
        return False
    words = re.findall(r"\w+", question)
    return bool(FOLLOWUP_RE.search(question)) or len(words) <= 5


def is_source_question(question: str, memory: ConversationMemory) -> bool:
    return bool(len(memory) and memory.last_citations and SOURCE_Q_RE.search(question))


def answer_from_memory(memory: ConversationMemory) -> tuple[str, list]:
    cites = memory.last_citations
    refs = "; ".join(f"{c['title']} ({c['doc_id']}), page {c['page']}" + (f", {c['source_url']}"
                                                                          if c.get("source_url") else "")
                     for c in cites)
    return f"The previous answer came from: {refs}.", cites


def heuristic_rewrite(question: str, memory: ConversationMemory) -> str:
    """Fallback when the LLM is unavailable or its rewrite fails validation: carry the previous question as context."""
    prev = memory.turns[-1].standalone
    return provider_swap(question, prev) or f"{question.rstrip('?')} (context: {prev})"


def valid_rewrite(text: str, question: str) -> bool:
    """Reject echoes and rewrites that drop or contradict the provider named in the follow-up."""
    if len(text) < 8 or normalise(text) == normalise(question):
        return False
    new = providers_in(question)
    return not new or set(new) <= set(providers_in(text))


def rewrite_followup(question: str, memory: ConversationMemory, llm=None) -> tuple[str, str, dict]:
    """Return (standalone_question, method, usage). method: none | rule | llm | heuristic."""
    if not needs_rewrite(question, memory):
        return question, "none", {}
    swapped = provider_swap(question, memory.turns[-1].standalone)
    if swapped:
        return swapped, "rule", {}
    try:
        if llm is None:
            from llm_client import get_client
            llm = get_client()
        msgs = [{"role": "system", "content": REWRITE_SYSTEM}]
        for prev, fu, out in REWRITE_SHOTS:
            msgs += [{"role": "user", "content": f"Previous question: {prev}\nFollow-up: {fu}"},
                     {"role": "assistant", "content": out}]
        # only the previous *standalone* question is needed (it already carries the earlier context): ~200 tokens
        msgs.append({"role": "user", "content": f"Previous question: {memory.turns[-1].standalone}\n"
                                                f"Follow-up: {question}"})
        r = llm.chat(msgs, max_tokens=64, tag="rewrite")
        text = r.text.strip().strip('"').splitlines()[0].strip() if r.text.strip() else ""
        usage = dict(input_tokens=r.input_tokens, output_tokens=r.output_tokens, latency_s=r.latency_s)
        if not valid_rewrite(text, question):
            return heuristic_rewrite(question, memory), "heuristic", usage
        return text, "llm", usage
    except Exception:
        return heuristic_rewrite(question, memory), "heuristic", {}


# ------------------------------------------------------------------------------------------------ long-term cache
def normalise(q: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", q.lower())).strip()


class AnswerCache:
    """Persistent cache of final answers (long-term memory). Thread-safe, one JSON file."""

    def __init__(self, path=ANSWER_CACHE):
        self.path = pathlib.Path(path)
        self._lock = threading.Lock()
        self.data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}

    @staticmethod
    def key(standalone: str, **settings) -> str:
        blob = json.dumps(dict(q=normalise(standalone), **settings), sort_keys=True, default=str)
        return hashlib.sha256(blob.encode()).hexdigest()[:24]

    def get(self, key):
        return self.data.get(key)

    def put(self, key, value: dict):
        with self._lock:
            self.data[key] = value
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, indent=0), encoding="utf-8")

    def clear(self):
        with self._lock:
            self.data = {}
            if self.path.exists():
                self.path.unlink()
