"""Rebuild corpus/raw exactly as listed in the committed data/manifest.jsonl (same doc_ids and files).

Use this on a fresh clone (Colab or a teammate's machine). The manifest itself was built once, from the AWS
whitepaper directory and a list of Azure/GCP Architecture Center pages; this script only reproduces it.

Usage:
  python src/fetch_corpus.py                 # everything missing
  python src/fetch_corpus.py --docs aws_100 azure_000
  python src/fetch_corpus.py --no-render     # skip the 26 Azure/GCP pages (no browser needed)

Notes: AWS PDFs are downloaded byte-for-byte. Azure/GCP pages are re-rendered from the live site, so their
content (and page breaks) can differ slightly from the version used for the reported results.
"""
import argparse, io, json, pathlib, subprocess, sys, zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
RAW = ROOT / "corpus" / "raw"

# ---- printing Azure/GCP documentation pages to PDF (they are published only as web pages) ----
CLEAN_GCP_JS = """() => {
  const art = document.querySelector('article.devsite-article, devsite-content article, main article');
  if (art && location.host.includes('cloud.google.com')) {
    document.querySelectorAll('devsite-header, devsite-book-nav, devsite-toc, devsite-footer-utility, devsite-footer-linkboxes, devsite-footer-promos, footer, devsite-feedback, devsite-thumb-rating, .devsite-banner, devsite-snackbar, cloudx-signin').forEach(e => e.remove());
    const keep = art.cloneNode(true); document.body.innerHTML = ''; document.body.appendChild(keep);
  }
}"""


def launch(p):
    exe = pathlib.Path("/opt/pw-browsers/chromium")
    return p.chromium.launch(executable_path=str(exe)) if exe.is_file() else p.chromium.launch()


def render_one(pg, url, dest) -> bool:
    """Print one documentation page to an A4 PDF at dest. Returns False if the page did not load."""
    resp = pg.goto(url, wait_until="networkidle", timeout=90000)
    if not resp or resp.status != 200:
        return False
    pg.evaluate("window.scrollTo(0, document.body.scrollHeight)"); pg.wait_for_timeout(1500)
    pg.evaluate(CLEAN_GCP_JS)
    pg.emulate_media(media="print")
    pg.pdf(path=str(dest), format="A4", print_background=True,
           margin={"top": "12mm", "bottom": "12mm", "left": "10mm", "right": "10mm"})
    pg.emulate_media(media="screen")
    return True


def fetch(url, dest, max_mb=60):
    r = subprocess.run(["curl", "-sSfL", "--retry", "3", "--max-time", "300", "--max-filesize",
                        str(max_mb * 1024 * 1024), "-o", str(dest), url], capture_output=True, text=True)
    return r.returncode == 0, r.stderr.strip()[:150]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--docs", nargs="*")
    ap.add_argument("--no-render", action="store_true")
    a = ap.parse_args()
    RAW.mkdir(parents=True, exist_ok=True)
    man = [json.loads(l) for l in open(ROOT / "data" / "manifest.jsonl", encoding="utf-8")]
    if a.docs:
        man = [m for m in man if m["doc_id"] in a.docs]
    todo = [m for m in man if not (RAW / m["file"]).exists()]
    print(f"{len(man) - len(todo)} present, {len(todo)} to fetch")
    to_render, failed = [], []
    for m in todo:
        dest = RAW / m["file"]
        if m.get("rendered_from_html"):
            to_render.append(m)
            continue
        if m.get("zip_member"):
            tmp = RAW / (m["doc_id"] + ".zip")
            ok, err = fetch(m["source_url"], tmp)
            if ok:
                dest.write_bytes(zipfile.ZipFile(tmp).read(m["zip_member"]))
                tmp.unlink()
        else:
            ok, err = fetch(m["source_url"], dest)
        print("OK  " if ok else "FAIL", m["doc_id"], m["title"][:60], "" if ok else err)
        if not ok:
            failed.append(m["doc_id"])
    if to_render and not a.no_render:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = launch(p)
            pg = b.new_page()
            for m in to_render:
                try:
                    ok = render_one(pg, m["source_url"], RAW / m["file"])
                except Exception as e:
                    ok = False
                print("OK  " if ok else "FAIL", m["doc_id"], m["title"][:60])
                if not ok:
                    failed.append(m["doc_id"])
            b.close()
    print(f"done; {len(failed)} failed: {failed}" if failed else "done; all present")


if __name__ == "__main__":
    main()
