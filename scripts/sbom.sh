#!/usr/bin/env bash

set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

OUT="${1:-sbom.cdx.json}"
if [ -z "${PY:-}" ]; then
  if [ -x .venv/bin/python ]; then
    PY=.venv/bin/python
  elif [ -x .venv/Scripts/python.exe ]; then
    PY=.venv/Scripts/python.exe
  else
    echo "no interpreter in .venv. Run: uv sync --extra dev" >&2
    exit 1
  fi
fi

if [ ! -f uv.lock ]; then
  echo "no uv.lock. Run: uv lock" >&2
  exit 1
fi

echo "sbom: generating from the lockfile"
"$PY" -m cyclonedx_py environment "$PY" \
  --output-format json \
  --output-file "$OUT" \
  --output-reproducible

echo "sbom: $OUT"
"$PY" - "$OUT" <<'EOF'
import json, sys
doc = json.load(open(sys.argv[1]))
components = doc.get("components", [])
print(f"  {len(components)} components")
print(f"  spec: CycloneDX {doc.get('specVersion')}")
EOF
