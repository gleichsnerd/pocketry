#!/bin/sh
# Bring Prismo Engine across from the Prismo monorepo (its source of truth) into prismo-engine/.
#
#   tools/sync_prismo_engine.sh            the newest main
#   tools/sync_prismo_engine.sh <ref>      a tag (engine-v1.1.0) or commit
#   PRISMO_REPO=/path/to/prismo tools/sync_prismo_engine.sh   from a local checkout
#
# Copies engine/ over prismo-engine/ (deleting what's gone there), rebuilds the
# native libraries, runs the engine tests, and commits. See docs/pocketry.md in Prismo.
set -eu
cd "$(dirname "$0")/.."
REF=${1:-main}
REPO=${PRISMO_REPO:-https://github.com/gleichsnerd/prismo}
if [ -n "$(git status --porcelain prismo-engine)" ]; then
  echo "prismo-engine/ has changes of its own: commit or port them to Prismo first" >&2
  exit 1
fi
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
git clone -q --depth 1 --branch "$REF" "$REPO" "$TMP/prismo" 2>/dev/null ||
  { git clone -q "$REPO" "$TMP/prismo" && git -C "$TMP/prismo" checkout -q "$REF"; }
SHA=$(git -C "$TMP/prismo" rev-parse --short HEAD)
rm -rf prismo-engine
cp -R "$TMP/prismo/engine" prismo-engine
python3 tools/build_native.py >/dev/null
python3 -m pytest -q tests/test_prism_package.py
git add -A prismo-engine
if git diff --cached --quiet; then
  echo "prismo-engine/ already matches prismo@$SHA"
else
  git commit -q -m "Sync prismo-engine from prismo@$SHA"
  echo "synced prismo-engine from prismo@$SHA"
fi
