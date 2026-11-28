#!/usr/bin/env bash
# Robust full ingestion: one process per document, N in parallel, then merge.
# Usage: bash src/run_ingest.sh [workers]
set -u
cd "$(dirname "$0")/.."
W=${1:-4}
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
mkdir -p data/parts
python3 -c "import json;[print(json.loads(l)['doc_id']) for l in open('data/manifest.jsonl')]" |
  while read d; do [ -f "data/parts/$d.stats.json" ] || echo "$d"; done |
  xargs -P "$W" -I{} sh -c 'timeout 1800 python3 src/ingest.py --part {} 2>&1 | grep -v FontBBox | tail -1 || echo "FAIL {}"'
# merge parts in manifest order
python3 - <<'PY'
import json, pathlib
root = pathlib.Path("data")
ids = [json.loads(l)["doc_id"] for l in open(root / "manifest.jsonl")]
with open(root / "elements.jsonl", "w") as fe, open(root / "ingest_stats.jsonl", "w") as fs:
    for d in ids:
        p = root / "parts" / f"{d}.jsonl"
        if p.exists() and (root / "parts" / f"{d}.stats.json").exists():
            fe.write(p.read_text()); fs.write((root / "parts" / f"{d}.stats.json").read_text() + "\n")
        else:
            print("MISSING", d)
PY
