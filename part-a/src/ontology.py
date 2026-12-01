"""M4: load data/ontology.yaml and turn it into prompt placeholders and guardrail checks.

    from ontology import get_ontology
    onto = get_ontology()
    onto.prompt_context(question, sources, plan)   # -> dict of placeholders for the Jinja2 / CREATE prompts
    onto.in_scope(question)                       # -> True when the question uses cloud vocabulary
    onto.find_services(question)                  # -> equivalence rows whose service names the question mentions

All matching is plain lower-case word-boundary regex, so it is deterministic and takes well under a millisecond.
"""
from __future__ import annotations

import functools
import pathlib
import re

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
ONTOLOGY_PATH = ROOT / "data" / "ontology.yaml"
PROVIDERS = ("aws", "azure", "gcp")


def _term_re(terms) -> re.Pattern:
    """One regex that matches any of the terms as whole words (longest first, so 'Cloud Run functions' beats 'Cloud Run')."""
    alts = sorted({t.lower() for t in terms if t}, key=len, reverse=True)
    return re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(a) for a in alts) + r")(?![\w-])", re.I)


class Ontology:
    def __init__(self, path: pathlib.Path = ONTOLOGY_PATH):
        self.data = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.version = self.data["version"]
        f = self.data["fields"]
        self.fields = f
        self.provider_labels = {p: v["label"] for p, v in f["cloud_provider"]["values"].items()}
        self.reading_notes = {m: v["reading_note"] for m, v in f["modality"]["values"].items()}
        self.routing = self.data["routing"]
        self.equivalents = self.data["service_equivalents"]
        # service name -> list of (row index, provider)
        self._service_index: dict[str, list[tuple[int, str]]] = {}
        for i, row in enumerate(self.equivalents):
            for p in PROVIDERS:
                for name in row.get(p, []):
                    self._service_index.setdefault(name.lower(), []).append((i, p))
        self._service_re = _term_re(self._service_index)
        aliases = [a for v in f["cloud_provider"]["values"].values() for a in v["aliases"]]
        self._scope_re = _term_re(list(self.data["scope_vocabulary"]) + aliases + list(self._service_index))

    # ------------------------------------------------------------------ lookups
    def allowed_values(self, field: str) -> list:
        v = self.fields[field].get("values")
        return list(v) if isinstance(v, dict) else list(v or [])

    def find_services(self, text: str) -> list[dict]:
        """Equivalence rows whose service names appear in `text`, in order of first mention."""
        rows, seen = [], set()
        for m in self._service_re.finditer(text or ""):
            for i, _ in self._service_index.get(m.group(0).lower(), []):
                if i not in seen:
                    seen.add(i)
                    rows.append(self.equivalents[i])
        return rows

    def in_scope(self, text: str) -> bool:
        return bool(self._scope_re.search(text or ""))

    # ------------------------------------------------------------------ prompt placeholders
    def provider_scope(self, plan) -> str:
        providers = list(getattr(plan, "providers", []) or [])
        if getattr(plan, "comparison", False):
            return self.routing["comparison"]
        if len(providers) == 1:
            return self.routing["single_provider"].format(provider_label=self.provider_labels[providers[0]])
        return self.routing["no_provider"]

    def equivalence_hints(self, question: str, plan=None, limit: int = 3) -> list[str]:
        """For comparison questions only: 'workflow orchestration: AWS Step Functions | Azure Logic Apps | ...'.
        Hints help the model recognise that differently named services in the sources are the same concept; the model
        must still cite the sources, never the hint (the prompts say so)."""
        if plan is not None and not getattr(plan, "comparison", False):
            return []
        out = []
        for row in self.find_services(question)[:limit]:
            names = " | ".join(f"{self.provider_labels[p]}: {', '.join(row[p])}" for p in PROVIDERS if row.get(p))
            out.append(f"{row['concept']}: {names}")
        return out

    def modality_notes(self, sources: list[dict]) -> list[str]:
        """Reading instructions only for the modalities actually present in the sources (saves tokens)."""
        present = []
        for s in sources:
            m = s.get("modality")
            if m in self.reading_notes and m != "text" and m not in present:
                present.append(m)
        return [f"{m} sources: {self.reading_notes[m]}" for m in present]

    def prompt_context(self, question: str, sources: list[dict], plan) -> dict:
        """Everything the ontology-driven prompts need, as template placeholders."""
        return dict(provider_scope=self.provider_scope(plan),
                    modality_notes=self.modality_notes(sources),
                    equivalence_hints=self.equivalence_hints(question, plan),
                    providers=[self.provider_labels[p] for p in getattr(plan, "providers", []) or []],
                    ontology_version=self.version)


@functools.lru_cache(maxsize=1)
def get_ontology() -> Ontology:
    return Ontology()


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(ROOT / "src"))
    from retrieve import analyze_query
    o = get_ontology()
    q = " ".join(sys.argv[1:]) or "What is the Azure equivalent of AWS Step Functions?"
    plan = analyze_query(q)
    print("in scope:", o.in_scope(q))
    for k, v in o.prompt_context(q, [{"modality": "table"}, {"modality": "figure"}], plan).items():
        print(f"{k}: {v}")
