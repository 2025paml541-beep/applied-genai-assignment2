"""M1 chunking: turn data/elements.jsonl into chunk records for two configurations.

  fixed      : baseline. Each document's elements are flattened to plain text in reading order
               and cut into 400-token windows with 50-token overlap (tables and figure labels
               become ordinary text; modality is not tracked).
  structured : structure-aware. Prose is grouped by section (max 300 tokens, heading path
               prefixed); every table is its own chunk (large tables split by rows, header
               repeated); every figure is its own chunk (caption + labels + where it appears).

Output: data/chunks_<config>.jsonl in the agreed chunk record format (M1 -> M2):
  chunk_id, doc_id, page, pages, modality, text, section, title, cloud_provider,
  service_category, doc_type, framework_pillar, publication_date, sensitivity,
  source_url, image_path, n_tokens

Usage: python src/chunking.py [fixed|structured|all]
"""
from __future__ import annotations

import collections
import json
import os
import pathlib
import re
import sys

import unicodedata

ROOT = pathlib.Path(__file__).resolve().parents[1]
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
from tokenizers import Tokenizer  # noqa: E402

# Token counts use the tokenizer of the team's answering model (Qwen2.5 via Ollama).
TOK = Tokenizer.from_pretrained("Qwen/Qwen2.5-7B-Instruct")


def encode(s: str) -> list[int]:
    return TOK.encode(s, add_special_tokens=False).ids


def decode(ids: list[int]) -> str:
    return TOK.decode(ids)


def ntok(s: str) -> int:
    return len(encode(s))


# ---------------------------------------------------------------- ontology fields
SERVICE_CATEGORIES = {
    "ai_ml": r"machine learning|\bml\b|generative ai|\bgenai\b|bedrock|sagemaker|openai|foundry|vertex|llm|\bai\b",
    "analytics": r"analytics|data lake|warehouse|redshift|athena|glue|emr|kinesis|bigquery|synapse|streaming|etl",
    "database": r"database|\bsql\b|postgres|mysql|oracle|dynamodb|cosmos|aurora|rds\b|nosql",
    "security": r"security|identity|\biam\b|compliance|encryption|ddos|waf\b|zero trust|privacy|governance",
    "networking": r"network|vpc|hub-spoke|hybrid connectivity|direct connect|cdn|load balanc|dns|landing zone",
    "containers": r"container|kubernetes|\baks\b|\beks\b|\becs\b|\bgke\b|fargate",
    "serverless": r"serverless|lambda|functions|appsync|step functions|event-driven",
    "storage": r"storage|\bs3\b|\bebs\b|backup|archive|file system|fsx",
    "compute": r"compute|\bec2\b|virtual machine|hpc|high performance|batch|app service|web app",
    "devops": r"devops|ci/cd|continuous integration|continuous delivery|developer platform|pipeline",
    "migration": r"migrat|modernization|e-business suite|vmware|mainframe",
    "iot": r"\biot\b|internet of things|greengrass|connected vehicle|edge",
}
PILLARS = {
    "operational_excellence": r"operational excellence",
    "security": r"security pillar|security, privacy",
    "reliability": r"reliability",
    "performance_efficiency": r"performance efficiency|performance optimization",
    "cost_optimization": r"cost optimization",
    "sustainability": r"sustainability",
}


def service_category(title: str, category: str) -> str:
    s = f"{title} {category}".lower()
    for k, rx in SERVICE_CATEGORIES.items():
        if re.search(rx, s):
            return k
    return "general"


def framework_pillar(*texts: str) -> str | None:
    s = " ".join(t for t in texts if t).lower()
    for k, rx in PILLARS.items():
        if re.search(rx, s):
            return k
    return None


def base_meta(m: dict) -> dict:
    return dict(doc_id=m["doc_id"], title=m["title"], cloud_provider=m["cloud_provider"],
                doc_type=m["doc_type"], service_category=service_category(m["title"], m.get("category", "")),
                publication_date=m.get("publication_date"), sensitivity="public", source_url=m["source_url"])


def load():
    man = {json.loads(l)["doc_id"]: json.loads(l) for l in open(ROOT / "data" / "manifest.jsonl", encoding="utf-8")}
    by_doc = collections.defaultdict(list)
    for l in open(ROOT / "data" / "elements.jsonl", encoding="utf-8"):
        e = json.loads(l)
        e["text"] = normalize_text(e["text"])
        e["section"] = normalize_text(e.get("section") or "")
        if e["modality"] == "table":
            e["text"] = normalize_table(e["text"])
        by_doc[e["doc_id"]].append(e)
    for els in by_doc.values():
        # reading order = page, then top-to-bottom position (ingest emits tables/figures before the page's text)
        els.sort(key=lambda e: (e["page"], round(e["bbox"][1]) if e.get("bbox") else 0,
                                int(e["element_id"].rsplit(":", 1)[1])))
        reassign_sections(els)
    return man, by_doc


def reassign_sections(els):
    """Give every element the nearest heading above it in reading order (tables and figures were
    labelled with the section current when ingest reached them, which could be the previous section)."""
    section = ""
    for e in els:
        if e["modality"] == "text" and e.get("is_heading"):
            section = e["text"]
        elif e.get("bbox") is not None or e["modality"] != "text":
            e["section"] = section if section else e.get("section", "")
        if e["modality"] == "text" and not e.get("is_heading") and e.get("bbox") is not None:
            e["section"] = section


# ---------------------------------------------------------------- normalisation
def normalize_text(s: str) -> str:
    return unicodedata.normalize("NFKC", s).replace("\u2610 ", "")     # ligatures (ﬁ -> fi), checkbox glyphs


def normalize_table(md: str) -> str:
    """Repair tables whose cells wrap onto several physical rows.

    * a row with an empty first cell, or with fewer than half its cells filled, is a continuation
      of the row above (or of the header) and is merged into it;
    * placeholder columns that are empty in every row (Col2, Col4 ...) are dropped.
    """
    rows = [r for r in md.splitlines() if r.strip()]
    if len(rows) < 3:
        return md

    def cells(r):
        r = r.strip()
        return r[1:-1].split("|") if r.startswith("|") and r.endswith("|") else r.split("|")

    header = cells(rows[0])
    width = len(header)
    body: list[list[str]] = []
    for r in rows[2:]:
        c = cells(r)
        if len(c) != width:
            body.append(c)
            continue
        filled = sum(1 for x in c if x.strip())
        continuation = (not c[0].strip()) or filled < width / 2
        target = body[-1] if body else header
        into_header = not body and all(len(x.strip()) <= 25 for x in c)
        if continuation and (body or into_header) and len(target) == width:
            for i, x in enumerate(c):
                if x.strip():
                    target[i] = (target[i].strip() + " " + x.strip()).strip()
        else:
            body.append(c)
    keep = [i for i in range(width)
            if (header[i].strip() and not re.fullmatch(r"Col\d+", header[i].strip()))
            or any(i < len(b) and b[i].strip() for b in body)]
    def fmt(c):
        return "|" + "|".join(c[i].strip() if i < len(c) else "" for i in keep) + "|"
    hdr = [("" if re.fullmatch(r"Col\d+", h.strip()) else h) for h in header]
    return "\n".join([fmt(hdr), "|" + "---|" * len(keep)] + [fmt(b) for b in body])


# ---------------------------------------------------------------- config A: fixed windows
def chunk_fixed(m, els, size=400, overlap=50):
    toks, pages = [], []
    for e in els:
        t = encode(e["text"] + "\n")
        toks += t
        pages += [e["page"]] * len(t)
    out, i, n = [], 0, 0
    while i < len(toks):
        win = toks[i:i + size]
        pg = sorted(set(pages[i:i + size]))
        text = decode(win).strip()
        if text:
            out.append(dict(base_meta(m), chunk_id=f"{m['doc_id']}#F{n:04d}", page=pg[0], pages=pg,
                            modality="text", section="", text=text, n_tokens=len(win),
                            framework_pillar=framework_pillar(m["title"], text[:300]), image_path=None))
            n += 1
        i += size - overlap
    return out


# ---------------------------------------------------------------- config B: structure-aware
def split_table(md: str, max_tokens=400):
    rows = md.splitlines()
    if ntok(md) <= max_tokens or len(rows) < 4:
        return [md]
    head, body = rows[:2], rows[2:]
    parts, cur = [], []
    for r in body:
        if cur and ntok("\n".join(head + cur + [r])) > max_tokens:
            parts.append("\n".join(head + cur))
            cur = []
        cur.append(r)
    if cur:
        parts.append("\n".join(head + cur))
    return parts


def chunk_structured(m, els, max_prose=300):
    out, n = [], 0
    meta = base_meta(m)

    def add(modality, text, page, pages, section, **kw):
        nonlocal n
        prefix = f"[{m['title']}" + (f" > {section}" if section else "") + "]\n"
        text = prefix + text.strip()
        out.append(dict(meta, chunk_id=f"{m['doc_id']}#S{n:04d}", page=page, pages=pages, modality=modality,
                        section=section, text=text, n_tokens=ntok(text),
                        framework_pillar=framework_pillar(m["title"], section, text[:300]), **kw))
        n += 1

    buf, buf_pages, buf_sec = [], [], None

    def flush():
        nonlocal buf, buf_pages
        if buf and sum(len(b) for b in buf) > 40:
            add("text", "\n".join(buf), buf_pages[0], sorted(set(buf_pages)), buf_sec or "", image_path=None)
        buf, buf_pages = [], []

    for e in els:
        if e["modality"] == "text":
            if e.get("is_heading"):
                flush()
                buf_sec = e["section"]
                buf.append(e["text"])
                buf_pages.append(e["page"])
                continue
            if e["section"] != buf_sec:
                flush()
                buf_sec = e["section"]
            if buf and ntok("\n".join(buf + [e["text"]])) > max_prose:
                flush()
            buf.append(e["text"])
            buf_pages.append(e["page"])
        elif e["modality"] == "table":
            flush()
            for part in split_table(e["text"]):
                add("table", "Table:\n" + part, e["page"], [e["page"]], e["section"], image_path=None)
        elif e["modality"] == "figure":
            flush()
            where = f"Architecture diagram / figure on page {e['page']}"
            add("figure", f"{where}.\n{e['text']}", e["page"], [e["page"]], e["section"],
                image_path=e.get("image_path"))
    flush()
    return out


def main(which="all"):
    man, by_doc = load()
    configs = {"fixed": chunk_fixed, "structured": chunk_structured}
    for name, fn in configs.items():
        if which not in ("all", name):
            continue
        path = ROOT / "data" / f"chunks_{name}.jsonl"
        c = collections.Counter()
        with open(path, "w", encoding="utf-8") as f:
            for doc_id, els in sorted(by_doc.items()):
                for ch in fn(man[doc_id], els):
                    f.write(json.dumps(ch, ensure_ascii=False) + "\n")
                    c[ch["modality"]] += 1
                    c["tokens"] += ch["n_tokens"]
        total = sum(v for k, v in c.items() if k != "tokens")
        print(f"{name}: {total} chunks {dict(c)} avg tokens {c['tokens'] / max(total, 1):.0f}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "all")
