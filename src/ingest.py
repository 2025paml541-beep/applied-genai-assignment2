"""M1 ingestion: parse PDFs and PPTX into typed elements (text, table, figure).

Output: data/elements.jsonl, one JSON record per element:
  element_id, doc_id, page, modality (text|table|figure), section, text, bbox,
  image_path (figures only), method (how the text was obtained)

Usage:
  python src/ingest.py                      # all documents in data/manifest.jsonl
  python src/ingest.py --docs aws_000 gcp_006
  python src/ingest.py --workers 4 --captioner none|ollama

Design (see docs/preprocessing_record.md):
  * Text: PyMuPDF text blocks with font sizes; larger/bold short lines become section headings.
    Repeated headers/footers are dropped.
  * Tables: PyMuPDF find_tables() -> Markdown. Text inside a table's box is not repeated as prose.
  * Figures: (a) raster images larger than 150x100 pt, (b) vector diagrams detected by clustering
    drawing paths (a light-weight layout detector). Each figure region is rendered to PNG.
    Figure text = PDF text inside the region (vector) or RapidOCR (raster), plus the nearest
    "Figure N" caption. An optional VLM caption (Ollama, e.g. qwen2.5vl) can be added.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import io
import json
import os
import pathlib
import re
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

import pymupdf

ROOT = pathlib.Path(__file__).resolve().parents[1]
RAW = ROOT / "corpus" / "raw"
FIG_DIR = ROOT / "corpus" / "figures"
OUT = ROOT / "data" / "elements.jsonl"
STATS = ROOT / "data" / "ingest_stats.jsonl"

MIN_FIG_W, MIN_FIG_H = 150, 100          # points; smaller images are icons/logos
MIN_DRAWINGS_FOR_DIAGRAM = 25           # vector paths in a cluster to count as a diagram
BOILERPLATE_RE = re.compile(r"Reviewed for technical accuracy|^©|Amazon Web Services, Inc\. or its affiliates|^AWS Reference Architec|Download a Visio file", re.I)
CAPTION_RE = re.compile(r"^\s*(Figure|Fig\.|Diagram|Table)\s*\d+", re.I)

_ocr = None


def _load_ocr():
    """RapidOCR engine. Python <= 3.12: rapidocr-onnxruntime 1.x (used for the reported results);
    Python >= 3.13: rapidocr 3.x (rapidocr-onnxruntime has no 3.13 build). Same detector/recogniser family."""
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError:
        from rapidocr import RapidOCR
    return RapidOCR()


def _ocr_items(result) -> list[tuple]:
    """Normalise both RapidOCR output formats to [(box, text, score), ...].
    1.x returns (list of [box, text, score], elapsed); 3.x returns an object with .boxes/.txts/.scores."""
    if isinstance(result, tuple):
        return [(b, t, float(s)) for b, t, s in (result[0] or [])]
    if getattr(result, "txts", None) is None:
        return []
    return list(zip(result.boxes, result.txts, (float(s) for s in result.scores)))


def ocr_image(png_bytes: bytes) -> str:
    """OCR an image with RapidOCR (ONNX, CPU). Returns labels in reading order."""
    global _ocr
    if _ocr is None:
        _ocr = _load_ocr()
    items = _ocr_items(_ocr(png_bytes))
    # sort top-to-bottom, then left-to-right (rows ~ 12 px)
    items.sort(key=lambda r: (round(float(r[0][0][1]) / 12), float(r[0][0][0])))
    return " | ".join(t for _, t, conf in items if conf > 0.5)


def ollama_caption(png_bytes: bytes, model: str = None) -> str:
    """Optional: short diagram description from a local vision model served by Ollama."""
    import base64
    import urllib.request
    model = model or os.environ.get("OLLAMA_VLM", "qwen2.5vl:7b")
    host = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
    body = json.dumps({
        "model": model, "stream": False, "options": {"temperature": 0, "seed": 0},
        "prompt": "Describe this cloud architecture figure in at most 3 sentences: what it shows, "
                  "the main services, and how data flows. Do not guess labels you cannot read.",
        "images": [base64.b64encode(png_bytes).decode()],
    }).encode()
    req = urllib.request.Request(f"{host}/api/generate", body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())["response"].strip()


def clean(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("­", "").replace("�", "")
    s = re.sub(r"[-]", "", s)            # private-use glyphs from icon fonts
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def fix_table_md(md: str) -> str:
    """Drop placeholder header rows (Col2, Col3...) that the table finder emits for merged headers."""
    rows = md.splitlines()
    if len(rows) > 3 and re.search(r"\|Col\d+\|", rows[0]):
        body = [r for r in rows[2:]]
        rows = [body[0], "|" + "---|" * (body[0].count("|") - 1)] + body[1:]
    return "\n".join(r.replace("<br>", " ") for r in rows)


def rect_overlap(a, b) -> float:
    """Share of rect a covered by rect b."""
    r = pymupdf.Rect(a) & pymupdf.Rect(b)
    area = pymupdf.Rect(a).get_area()
    return (r.get_area() / area) if (area and not r.is_empty) else 0.0


def find_caption(blocks, region: pymupdf.Rect) -> str:
    best, best_d = "", 1e9
    for b in blocks:
        txt = b["text"]
        if not CAPTION_RE.match(txt):
            continue
        r = pymupdf.Rect(b["bbox"])
        if r.x1 < region.x0 or r.x0 > region.x1:
            continue
        d = min(abs(r.y0 - region.y1), abs(region.y0 - r.y1))
        if d < 80 and d < best_d:
            best, best_d = txt, d
    return best


def repeated_lines(doc) -> set[str]:
    """Header/footer lines: short lines in the top/bottom 7% that repeat on many pages."""
    cnt = collections.Counter()
    n = len(doc)
    for p in doc:
        h = p.rect.height
        for b in p.get_text("blocks"):
            if b[1] < h * 0.07 or b[3] > h * 0.93:
                key = re.sub(r"\d+", "#", b[4].strip())[:80]
                if key:
                    cnt[key] += 1
    return {k for k, c in cnt.items() if n >= 4 and c >= max(3, 0.3 * n)}


TABLE_SKIP = json.load(open(ROOT / "data" / "table_skip.json", encoding="utf-8")) if (ROOT / "data" / "table_skip.json").exists() else {}


def parse_pdf(doc_id: str, path: pathlib.Path, captioner: str = "none"):
    doc = pymupdf.open(path)
    skip_tables = set(TABLE_SKIP.get(doc_id, []))   # pages where MuPDF's table finder segfaults
    rep = repeated_lines(doc)
    elements, stats = [], collections.Counter(pages=len(doc))
    section = ""
    seen_xrefs = set()
    # body font size for heading detection
    sizes = []
    for p in list(doc)[: min(len(doc), 15)]:
        for b in p.get_text("dict")["blocks"]:
            for ln in b.get("lines", []):
                for sp in ln["spans"]:
                    if len(sp["text"].strip()) > 3:
                        sizes.append(round(sp["size"], 1))
    body = statistics.median(sizes) if sizes else 10.0

    for pno, page in enumerate(doc, start=1):
        h = page.rect.height
        # ---- tables -------------------------------------------------------
        table_rects = []
        try:
            if pno in skip_tables:
                raise RuntimeError("table finder skipped (known crash)")
            tabs = page.find_tables()
            for t in tabs.tables:
                md = fix_table_md(t.to_markdown(clean=True).strip())
                if t.row_count < 2 or t.col_count < 2 or len(md) < 40:
                    continue
                table_rects.append(pymupdf.Rect(t.bbox))
                elements.append(dict(doc_id=doc_id, page=pno, modality="table", section=section,
                                     text=clean(md), bbox=list(t.bbox), method="pymupdf.find_tables",
                                     n_rows=t.row_count, n_cols=t.col_count))
                stats["tables"] += 1
        except Exception as e:  # some pages break the table finder
            stats["table_errors"] += 1

        # ---- figures: raster ----------------------------------------------
        fig_rects = []
        icon_rects = []
        for img in page.get_images(full=True):
            xref = img[0]
            try:
                bb = page.get_image_bbox(img)
            except Exception:
                continue
            if bb.is_infinite or bb.is_empty:
                continue
            if bb.width < MIN_FIG_W or bb.height < MIN_FIG_H:
                if 8 <= bb.width <= 120 and 8 <= bb.height <= 120:
                    icon_rects.append(bb)           # service icons in architecture diagrams
                continue
            if xref in seen_xrefs:          # same picture repeated (logos, banners)
                continue
            seen_xrefs.add(xref)
            fig_rects.append(("raster", bb & page.rect))
        # ---- figures: vector diagrams (layout detection by path clustering) --
        try:
            pw = page.rect.width

            def _keep(dr):  # drop bullets, rules and full-width backgrounds that chain clusters together
                r = pymupdf.Rect(dr["rect"])
                if r.width < 6 and r.height < 6:
                    return False
                if (r.height < 2 and r.width > 200) or (r.width < 2 and r.height > 200):
                    return False
                return r.width <= 0.9 * pw
            drawings = [dr for dr in page.get_drawings() if _keep(dr)]
            if len(drawings) >= MIN_DRAWINGS_FOR_DIAGRAM:
                for cl in page.cluster_drawings(drawings=drawings):
                    inside = sum(1 for d in drawings if pymupdf.Rect(d["rect"]) in cl)
                    if (inside >= MIN_DRAWINGS_FOR_DIAGRAM and cl.width >= MIN_FIG_W and cl.height >= MIN_FIG_H
                            and not any(rect_overlap(cl, t) > 0.5 for t in table_rects)):
                        fig_rects.append(("vector", cl & page.rect))
        except Exception:
            stats["drawing_errors"] += 1
        # ---- figures: icon diagrams (many small service icons + labels) -------
        if len(icon_rects) >= 5:
            u = pymupdf.Rect(icon_rects[0])
            for r in icon_rects[1:]:
                u |= r
            u = (u + (-40, -30, 40, 30)) & page.rect
            if not any(rect_overlap(u, r) > 0.6 or rect_overlap(r, u) > 0.6 for _, r in fig_rects):
                fig_rects.append(("icons", u))

        # ---- text blocks ----------------------------------------------------
        blocks = []
        for b in page.get_text("dict")["blocks"]:
            if b.get("type") != 0:
                continue
            txt, max_size, bold = [], 0, True
            for ln in b["lines"]:
                line = "".join(sp["text"] for sp in ln["spans"])
                txt.append(line)
                for sp in ln["spans"]:
                    if sp["text"].strip():
                        max_size = max(max_size, sp["size"])
                        bold &= bool(sp["flags"] & 16) or "Bold" in sp["font"]
            t = clean("\n".join(txt))
            if t:
                blocks.append(dict(text=t, bbox=b["bbox"], size=max_size, bold=bold))

        for kind, r in fig_rects:
            clip = r + (-4, -4, 4, 4)
            pix = page.get_pixmap(clip=clip, dpi=150)
            png = pix.tobytes("png")
            name = f"{doc_id}_p{pno:03d}_{hashlib.md5(png).hexdigest()[:8]}.png"
            FIG_DIR.mkdir(parents=True, exist_ok=True)
            (FIG_DIR / name).write_bytes(png)
            if kind in ("vector", "icons"):
                lines = []
                for b in page.get_text("dict")["blocks"]:
                    if b.get("type") != 0 or rect_overlap(b["bbox"], clip) < 0.9:
                        continue                     # block (paragraph) not inside the diagram = prose
                    for ln in b.get("lines", []):
                        t = "".join(sp["text"] for sp in ln["spans"]).strip()
                        if t and not BOILERPLATE_RE.search(t):
                            lines.append(t)
                short = [clean(l) for l in lines if len(l) <= 45]
                long_chars = sum(len(l) for l in lines if len(l) > 45)
                if len(short) < 3 or long_chars > 2 * sum(len(l) for l in short):
                    stats["figures_rejected_prose"] += 1
                    continue
                labels = " | ".join(short)
                method = ("vector-cluster" if kind == "vector" else "icon-cluster") + " + pdf text"
            else:
                labels = ocr_image(png)
                method = "raster + RapidOCR"
            caption = find_caption(blocks, r)
            vlm = ""
            if captioner == "ollama":
                try:
                    vlm = ollama_caption(png)
                    method += " + ollama caption"
                except Exception as e:
                    stats["caption_errors"] += 1
            parts = [p for p in [caption, vlm, f"Labels: {labels}" if labels else ""] if p]
            if not parts:
                stats["figures_empty"] += 1
                continue
            elements.append(dict(doc_id=doc_id, page=pno, modality="figure", section=section,
                                 text="\n".join(parts), bbox=list(r), image_path=f"corpus/figures/{name}",
                                 method=method, figure_kind=kind, caption=caption))
            stats["figures_" + kind] += 1

        fig_regions = [pymupdf.Rect(e["bbox"]) for e in elements
                       if e["modality"] == "figure" and e["page"] == pno and e.get("figure_kind") != "raster"]
        for b in blocks:
            r = pymupdf.Rect(b["bbox"])
            key = re.sub(r"\d+", "#", b["text"])[:80]
            if (r.y0 < h * 0.07 or r.y1 > h * 0.93) and key in rep:
                stats["header_footer_dropped"] += 1
                continue
            if any(rect_overlap(r, t) > 0.6 for t in table_rects):
                continue
            if len(b["text"]) <= 60 and any(rect_overlap(r, f) > 0.6 for f in fig_regions):
                continue                     # diagram label, already in the figure element
            is_heading = (len(b["text"]) < 120 and "\n" not in b["text"].strip()
                          and (b["size"] >= body * 1.15 or (b["bold"] and b["size"] >= body))
                          and not CAPTION_RE.match(b["text"]))
            if is_heading:
                section = b["text"]
                stats["headings"] += 1
            elements.append(dict(doc_id=doc_id, page=pno, modality="text", section=section,
                                 text=b["text"], bbox=list(b["bbox"]), method="pymupdf.text",
                                 is_heading=is_heading))
    stats["text_blocks"] = sum(1 for e in elements if e["modality"] == "text")
    return elements, stats


def table_to_md(tbl) -> str:
    rows = [[clean(c.text).replace("\n", " ").replace("|", "/") for c in r.cells] for r in tbl.rows]
    if not rows:
        return ""
    out = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join("---" for _ in rows[0]) + " |"]
    out += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join(out)


def parse_pptx(doc_id: str, path: pathlib.Path, captioner: str = "none"):
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    prs = Presentation(str(path))
    elements, stats = [], collections.Counter(pages=len(prs.slides))
    seen = set()

    def walk(shapes):
        for sh in shapes:
            if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
                yield from walk(sh.shapes)
            else:
                yield sh

    for sno, slide in enumerate(prs.slides, start=1):
        title = clean(slide.shapes.title.text) if slide.shapes.title is not None and slide.shapes.title.has_text_frame else ""
        texts, labels = [], []
        for sh in walk(slide.shapes):
            if sh.has_text_frame and sh.text_frame.text.strip():
                (texts if sh.width and sh.width > prs.slide_width * 0.25 else labels).append(clean(sh.text_frame.text))
            if getattr(sh, "has_table", False) and sh.has_table:
                md = table_to_md(sh.table)
                if md:
                    elements.append(dict(doc_id=doc_id, page=sno, modality="table", section=title, text=md,
                                         method="python-pptx table"))
                    stats["tables"] += 1
            if sh.shape_type == MSO_SHAPE_TYPE.PICTURE:
                try:
                    blob = sh.image.blob
                except Exception:
                    continue
                hsh = hashlib.md5(blob).hexdigest()[:8]
                if hsh in seen or sh.width < 914400 * 2:     # < 2 inches wide: icon
                    continue
                seen.add(hsh)
                name = f"{doc_id}_s{sno:03d}_{hsh}.{sh.image.ext}"
                FIG_DIR.mkdir(parents=True, exist_ok=True)
                (FIG_DIR / name).write_bytes(blob)
                lab = ocr_image(blob) if sh.image.ext in ("png", "jpg", "jpeg") else ""
                if lab:
                    elements.append(dict(doc_id=doc_id, page=sno, modality="figure", section=title,
                                         text=f"Labels: {lab}", image_path=f"corpus/figures/{name}",
                                         method="pptx picture + RapidOCR", figure_kind="raster"))
                    stats["figures_raster"] += 1
        # a slide made of many small labelled shapes is itself a diagram (icons + labels)
        if len(labels) >= 8:
            elements.append(dict(doc_id=doc_id, page=sno, modality="figure", section=title,
                                 text=f"Slide diagram '{title}'. Labels: " + " | ".join(labels),
                                 method="pptx shape labels", figure_kind="vector"))
            stats["figures_vector"] += 1
            labels = []
        body = "\n".join([t for t in texts + labels if t and t != title])
        if title or body:
            elements.append(dict(doc_id=doc_id, page=sno, modality="text", section=title,
                                 text=clean((title + "\n" + body).strip()), method="python-pptx text",
                                 is_heading=False))
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip():
            elements.append(dict(doc_id=doc_id, page=sno, modality="text", section=title,
                                 text="Speaker notes: " + clean(slide.notes_slide.notes_text_frame.text),
                                 method="python-pptx notes", is_heading=False))
    stats["text_blocks"] = sum(1 for e in elements if e["modality"] == "text")
    return elements, stats


def process(rec: dict, captioner: str):
    t0 = time.time()
    path = RAW / rec["file"]
    fn = parse_pptx if path.suffix == ".pptx" else parse_pdf
    els, st = fn(rec["doc_id"], path, captioner)
    for i, e in enumerate(els):
        e["element_id"] = f"{rec['doc_id']}:{e['page']}:{i}"
    st = dict(st, doc_id=rec["doc_id"], seconds=round(time.time() - t0, 1))
    return els, st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--docs", nargs="*")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--captioner", default="none", choices=["none", "ollama"])
    ap.add_argument("--part", help="write only this document's output to data/parts/<doc>.jsonl (used by run_ingest.sh)")
    a = ap.parse_args()
    if a.part:                                   # one document, one process: a crash cannot affect others
        rec = next(json.loads(l) for l in open(ROOT / "data" / "manifest.jsonl", encoding="utf-8") if json.loads(l)["doc_id"] == a.part)
        els, st = process(rec, a.captioner)
        parts = ROOT / "data" / "parts"; parts.mkdir(exist_ok=True)
        with open(parts / f"{a.part}.jsonl", "w", encoding="utf-8") as f:
            for e in els:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
        (parts / f"{a.part}.stats.json").write_text(json.dumps(st), encoding="utf-8")
        print(f"{a.part}: {st}", flush=True)
        return
    man = [json.loads(l) for l in open(ROOT / "data" / "manifest.jsonl", encoding="utf-8")]
    if a.docs:
        man = [m for m in man if m["doc_id"] in a.docs]
    # largest first so the pool finishes evenly
    man.sort(key=lambda m: -m["bytes"])
    done = set()
    if OUT.exists() and not a.docs:
        done = {json.loads(l)["doc_id"] for l in open(STATS, encoding="utf-8")} if STATS.exists() else set()
    todo = [m for m in man if m["doc_id"] not in done]
    print(f"{len(todo)} documents to ingest ({len(done)} already done)", flush=True)
    mode = "a" if done else "w"
    with open(OUT, mode, encoding="utf-8") as fo, open(STATS, mode, encoding="utf-8") as fs, ProcessPoolExecutor(a.workers) as ex:
        futs = {ex.submit(process, m, a.captioner): m for m in todo}
        for f in as_completed(futs):
            m = futs[f]
            try:
                els, st = f.result()
            except Exception as e:
                print("FAIL", m["doc_id"], repr(e)[:200], flush=True)
                continue
            for e in els:
                fo.write(json.dumps(e, ensure_ascii=False) + "\n")
            fs.write(json.dumps(st) + "\n")
            fo.flush(); fs.flush()
            print(f"{m['doc_id']}: {st}", flush=True)


if __name__ == "__main__":
    main()
