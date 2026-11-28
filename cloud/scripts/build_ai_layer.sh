#!/usr/bin/env bash
# Build the Lambda layer with the Anthropic SDK for the AI diagnosis worker.
#
#   cloud/scripts/build_ai_layer.sh
#
# Downloads Linux arm64 wheels for Python 3.13 (what the Lambda runs on),
# whatever machine you run this on, so it works the same on an Apple
# Silicon Mac, an Intel Mac or CI. Output: cloud/build/ai-layer/python/.
# Only needed before `cdk deploy -c aiDiagnosis=true`.
set -euo pipefail

here="$(cd "$(dirname "$0")/.." && pwd)"
out="$here/build/ai-layer"
rm -rf "$out"
mkdir -p "$out/python"

python3 -m pip install \
  --quiet \
  --requirement "$here/requirements-ai-layer.txt" \
  --target "$out/python" \
  --platform manylinux2014_aarch64 \
  --implementation cp \
  --python-version 3.13 \
  --only-binary=:all: \
  --upgrade

# Smaller layer, faster cold start: tests, caches and type stubs aren't needed.
find "$out/python" -type d -name "__pycache__" -prune -exec rm -rf {} +
find "$out/python" -type d \( -name "tests" -o -name "test" \) -prune -exec rm -rf {} +

size="$(du -sh "$out" | cut -f1)"
echo "AI layer ready: $out ($size)"
