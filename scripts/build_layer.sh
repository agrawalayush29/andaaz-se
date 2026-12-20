#!/usr/bin/env bash
# Build the Python dependency layer for Lambda (Python 3.12, arm64).
# uv resolves environment markers for the *target* platform, so this works
# from Windows/macOS without Docker (pip --platform does not).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UV="${UV:-$ROOT/backend/.venv/Scripts/uv}"; [ -x "$UV" ] || UV="$ROOT/backend/.venv/bin/uv"; [ -x "$UV" ] || UV=uv
OUT="$ROOT/backend/.build/layer/python"
rm -rf "$ROOT/backend/.build/layer" && mkdir -p "$OUT"
"$UV" pip install --quiet --python-platform aarch64-manylinux2014 --python-version 3.12 \
  --only-binary :all: --target "$OUT" \
  "pydantic==2.14.4" "strands-agents==1.70.0"
# boto3/botocore ship with the Lambda runtime but strands needs recent ones; keep them.
find "$OUT" -name "__pycache__" -type d -prune -exec rm -rf {} +
du -sh "$OUT"
