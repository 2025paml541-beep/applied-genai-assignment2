"""Sanity-check dev queries: the gold page must exist and contain the check phrase (or answer words)."""
import json, pathlib, re, sys
import pymupdf

ROOT = pathlib.Path(__file__).resolve().parents[1]
ok = True
for q in map(json.loads, open(ROOT / "data" / "dev_queries.jsonl", encoding="utf-8")):
    g = q["gold"][0]
    f = next(ROOT.glob(f"corpus/raw/{g['doc_id']}.*"))
    if f.suffix == ".pdf":
        text = pymupdf.open(f)[g["page"] - 1].get_text()
    else:
        from pptx import Presentation
        s = Presentation(str(f)).slides[g["page"] - 1]
        text = " ".join(sh.text_frame.text for sh in s.shapes if sh.has_text_frame)
        text += " " + " ".join(json.loads(l)["text"] for l in open(ROOT / "data" / "elements.jsonl", encoding="utf-8")
                               if l.startswith('{') and f'"doc_id": "{g["doc_id"]}"' in l and f'"page": {g["page"]},' in l)
    norm = lambda s: re.sub(r"\s+", " ", s.replace("ﬁ", "fi")).lower()
    needle = q.get("check") or q["answer"].split(",")[0]
    found = norm(needle) in norm(text)
    ok &= found
    print(("OK  " if found else "MISS"), q["qid"], g["doc_id"], g["page"], needle)
sys.exit(0 if ok else 1)
