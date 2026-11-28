"""Download corpus files listed in a candidates JSON into corpus/raw and write a manifest.

Usage: python src/download.py data/aws_candidates.json [max_mb]
Skips files that fail or exceed max_mb. Idempotent: existing files are kept.
"""
import json, os, sys, subprocess, pathlib

def main(cands_path, max_mb=25):
    root = pathlib.Path(__file__).resolve().parents[1]
    raw = root / "corpus" / "raw"; raw.mkdir(parents=True, exist_ok=True)
    manifest_path = root / "data" / "manifest.jsonl"
    done = {}
    if manifest_path.exists():
        for line in manifest_path.open(encoding="utf-8"):
            r = json.loads(line); done[r["doc_id"]] = r
    for c in json.load(open(cands_path, encoding="utf-8")):
        if c["doc_id"] in done: continue
        ext = ".pptx" if c["source_url"].lower().split("?")[0].endswith(".pptx") else ".pdf"
        dest = raw / f"{c['doc_id']}{ext}"
        if not dest.exists():
            r = subprocess.run(["curl", "-sSfL", "--max-time", "120", "--max-filesize", str(int(max_mb) * 1024 * 1024),
                                "-o", str(dest), c["source_url"]], capture_output=True, text=True)
            if r.returncode != 0 or dest.stat().st_size < 10_000 if dest.exists() else True:
                print("SKIP", c["doc_id"], c["source_url"], r.stderr.strip()[:120]); dest.unlink(missing_ok=True); continue
        with dest.open("rb") as f: head = f.read(4)
        if head not in (b"%PDF", b"PK\x03\x04"):
            print("SKIP not pdf/pptx", c["doc_id"]); dest.unlink(); continue
        c = dict(c, file=dest.name, bytes=dest.stat().st_size)
        with manifest_path.open("a", encoding="utf-8") as f: f.write(json.dumps(c) + "\n")
        print("OK", c["doc_id"], c["bytes"] // 1024, "KB", c["title"][:60])

if __name__ == "__main__":
    main(sys.argv[1], *(sys.argv[2:3]))
