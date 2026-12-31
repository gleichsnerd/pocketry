#!/bin/sh
# Bring Prismo Engine across from the Prismo monorepo (its source of truth) into prismo-engine/,
# its drums (Prismo Kit and the Prismo Sampler it uses) into prismo-kit/ and prismo-sampler/, and Prismo Instruments
# into prismo-instruments/. Their presets go into pocketry/prismo/presets/, and the wavetables into
# pocketry/audio/wavetables/.
#
#   tools/sync_prismo_engine.sh            the newest main
#   tools/sync_prismo_engine.sh <ref>      a tag (engine-v1.1.0) or commit
#   PRISMO_REPO=/path/to/prismo tools/sync_prismo_engine.sh   from a local checkout
#
# Copies engine/ over prismo-engine/ (deleting what's gone there, and leaving out the preset converters), rebuilds the
# native libraries, runs the engine tests, and commits. See docs/pocketry.md in Prismo.
set -eu
cd "$(dirname "$0")/.."
REF=${1:-main}
REPO=${PRISMO_REPO:-https://github.com/gleichsnerd/prismo}
if [ -n "$(git status --porcelain prismo-engine prismo-kit prismo-sampler prismo-instruments)" ]; then
  echo "prismo-engine/, prismo-kit/, prismo-sampler/ or prismo-instruments/ has changes of its own: commit or port them to Prismo first" >&2
  exit 1
fi
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
git clone -q --depth 1 --branch "$REF" "$REPO" "$TMP/prismo" 2>/dev/null ||
  { git clone -q "$REPO" "$TMP/prismo" && git -C "$TMP/prismo" checkout -q "$REF"; }
SHA=$(git -C "$TMP/prismo" rev-parse --short HEAD)
rm -rf prismo-engine
cp -R "$TMP/prismo/engine" prismo-engine
# the preset converters stay in Prismo
rm -rf prismo-engine/tools/*_convert.py prismo-engine/tools/serum prismo-engine/tools/serum_compare.py prismo-engine/tools/sounds.py prismo-engine/tools/reaper \
  prismo-engine/tests/test_*_convert.py prismo-engine/tests/test_serum_compare.py prismo-engine/docs/converting.md
grep -v 'docs/converting.md' "$TMP/prismo/engine/README.md" > prismo-engine/README.md
for part in kit sampler instruments; do   # only what the libraries are built from
  mkdir -p "prismo-$part"
  rm -rf "prismo-$part/include" "prismo-$part/src"
  cp -R "$TMP/prismo/$part/include" "$TMP/prismo/$part/src" "$TMP/prismo/$part/README.md" "$TMP/prismo/$part/CHANGELOG.md" "prismo-$part/"
done
rm -rf prismo-sampler/fonts               # and the sampler's reader of SoundFonts and .sfz files
cp -R "$TMP/prismo/sampler/fonts" prismo-sampler/
for folder in "$TMP"/prismo/instruments/presets/*/; do
  rm -rf "pocketry/prismo/presets/$(basename "$folder")"
  cp -R "$folder" "pocketry/prismo/presets/$(basename "$folder")"
done
rm -rf pocketry/prismo/presets/prism
cp -R "$TMP/prismo/engine/presets" pocketry/prismo/presets/prism
cp "$TMP"/prismo/engine/wavetables/*.wav pocketry/audio/wavetables/
python3 tools/build_native.py >/dev/null
python3 -m pytest -q tests/test_prism_package.py tests/test_instruments.py
git add -A prismo-engine prismo-kit prismo-sampler prismo-instruments pocketry/prismo/presets \
  pocketry/audio/wavetables
if git diff --cached --quiet; then
  echo "prismo-engine/ already matches prismo@$SHA"
else
  git commit -q -m "Sync prismo-engine from prismo@$SHA"
  echo "synced prismo-engine from prismo@$SHA"
fi
