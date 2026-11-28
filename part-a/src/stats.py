"""E1 corpus inventory: documents, pages/slides, tables, figures and chunks.

Usage: python src/stats.py   -> results/e1_corpus_inventory.md (+ .json)
"""
import collections, json, pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]


def main():
    man = {json.loads(l)["doc_id"]: json.loads(l) for l in open(ROOT / "data" / "manifest.jsonl", encoding="utf-8")}
    st = {json.loads(l)["doc_id"]: json.loads(l) for l in open(ROOT / "data" / "ingest_stats.jsonl", encoding="utf-8")}
    els = [json.loads(l) for l in open(ROOT / "data" / "elements.jsonl", encoding="utf-8")]
    rows = collections.defaultdict(collections.Counter)
    for d, m in man.items():
        for key in (m["cloud_provider"], "total"):
            r = rows[key]
            r["documents"] += 1
            r["pdf" if m["file"].endswith(".pdf") else "pptx"] += 1
            r["rendered_from_html"] += int(bool(m.get("rendered_from_html")))
            r["pages_or_slides"] += st.get(d, {}).get("pages", 0)
            r["MB"] += m["bytes"] / 1e6
    for e in els:
        prov = man[e["doc_id"]]["cloud_provider"]
        for key in (prov, "total"):
            r = rows[key]
            if e["modality"] == "text":
                r["text_blocks"] += 1
            elif e["modality"] == "table":
                r["tables"] += 1
            else:
                r["figures"] += 1
                r["figures_" + e.get("figure_kind", "raster")] += 1
    by_type = collections.Counter(m["doc_type"] for m in man.values())
    docs_with = collections.Counter()
    for d in man:
        mods = {e["modality"] for e in els if e["doc_id"] == d}
        for mod in mods:
            docs_with[mod] += 1
    chunks = {}
    for cfg in ("fixed", "structured"):
        p = ROOT / "data" / f"chunks_{cfg}.jsonl"
        if p.exists():
            cs = [json.loads(l) for l in open(p, encoding="utf-8")]
            chunks[cfg] = dict(n=len(cs), by_modality=dict(collections.Counter(c["modality"] for c in cs)),
                               avg_tokens=round(sum(c["n_tokens"] for c in cs) / len(cs)),
                               total_tokens=sum(c["n_tokens"] for c in cs))
    cols = ["documents", "pdf", "pptx", "rendered_from_html", "pages_or_slides", "MB", "text_blocks", "tables",
            "figures", "figures_raster", "figures_vector", "figures_icons"]
    out = ["# E1 corpus inventory", "", "| Provider | " + " | ".join(cols) + " |", "|---" * (len(cols) + 1) + "|"]
    for key in ("aws", "azure", "gcp", "total"):
        r = rows[key]
        out.append(f"| {key} | " + " | ".join(f"{r[c]:.0f}" if c == "MB" else str(r[c]) for c in cols) + " |")
    out += ["", "Documents by type: " + ", ".join(f"{k} {v}" for k, v in by_type.most_common()),
            "", "Documents containing at least one: " + ", ".join(f"{k} {v}" for k, v in docs_with.items()), ""]
    for cfg, c in chunks.items():
        out.append(f"Chunks ({cfg}): {c['n']} chunks, avg {c['avg_tokens']} tokens, by modality {c['by_modality']}")
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / "e1_corpus_inventory.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    json.dump(dict(rows={k: dict(v) for k, v in rows.items()}, by_type=by_type, docs_with=docs_with, chunks=chunks),
              open(ROOT / "results" / "e1_corpus_inventory.json", "w", encoding="utf-8"), indent=1)
    print("\n".join(out))


if __name__ == "__main__":
    main()
