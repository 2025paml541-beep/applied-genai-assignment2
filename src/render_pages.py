"""Render vendor documentation web pages to PDF (Azure and GCP publish architecture docs as HTML).

Usage: python src/render_pages.py data/azure_gcp_pages.json
Appends to data/manifest.jsonl; keeps the source URL and render date for provenance.
"""
import json, sys, pathlib, datetime
from playwright.sync_api import sync_playwright

root = pathlib.Path(__file__).resolve().parents[1]
raw = root / "corpus" / "raw"; man = root / "data" / "manifest.jsonl"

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


def main(path):
    done = {json.loads(l)["source_url"] for l in man.open(encoding="utf-8")} if man.exists() else set()
    counters = {}
    for l in (man.open(encoding="utf-8") if man.exists() else []):
        r = json.loads(l); counters[r["cloud_provider"]] = counters.get(r["cloud_provider"], 0) + 1
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path="/opt/pw-browsers/chromium") if pathlib.Path("/opt/pw-browsers/chromium").is_file() else p.chromium.launch(); pg = b.new_page()
        for prov, dtype, url in json.load(open(path, encoding="utf-8")):
            if url in done: continue
            i = counters.get(prov, 0); counters[prov] = i + 1
            doc_id = f"{prov}_{i:03d}"; dest = raw / f"{doc_id}.pdf"
            try:
                resp = pg.goto(url, wait_until="networkidle", timeout=90000)
                if not resp or resp.status != 200:
                    print("SKIP", resp.status if resp else None, url); counters[prov] -= 1; continue
                pg.evaluate("window.scrollTo(0, document.body.scrollHeight)"); pg.wait_for_timeout(1500)
                title = pg.title().split("|")[0].split(" - ")[0].strip()
                date = pg.evaluate("""() => (document.querySelector('meta[name="ms.date"]')||{}).content
                    || ((document.body.innerText.match(/Last updated (\\d{4}-\\d{2}-\\d{2})/)||[])[1]) || null""")
                # Keep only the article body (GCP pages print their site navigation otherwise)
                pg.evaluate("""() => {
                  const art = document.querySelector('article.devsite-article, devsite-content article, main article');
                  if (art && location.host.includes('cloud.google.com')) {
                    document.querySelectorAll('devsite-header, devsite-book-nav, devsite-toc, devsite-footer-utility, devsite-footer-linkboxes, devsite-footer-promos, footer, devsite-feedback, devsite-thumb-rating, .devsite-banner, devsite-snackbar, cloudx-signin').forEach(e => e.remove());
                    const keep = art.cloneNode(true); document.body.innerHTML = ''; document.body.appendChild(keep);
                  }
                }""")
                pg.emulate_media(media="print")
                pg.pdf(path=str(dest), format="A4", print_background=True, margin={"top":"12mm","bottom":"12mm","left":"10mm","right":"10mm"})
                pg.emulate_media(media="screen")
            except Exception as e:
                print("SKIP", url, str(e)[:100]); counters[prov] -= 1; continue
            rec = dict(doc_id=doc_id, cloud_provider=prov, doc_type=dtype, title=title, source_url=url,
                       publication_date=date, category="", rendered_from_html=True,
                       rendered_on=datetime.date.today().isoformat(), file=dest.name, bytes=dest.stat().st_size)
            with man.open("a", encoding="utf-8") as f: f.write(json.dumps(rec) + "\n")
            print("OK", doc_id, dest.stat().st_size // 1024, "KB", title[:70])
        b.close()

if __name__ == "__main__":
    main(sys.argv[1])
