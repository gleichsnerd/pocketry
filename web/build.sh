#!/bin/sh
# Build the Pocketry Playground: the C engines and effects to WebAssembly,
# then one self-contained HTML page (build/pocketry-playground.html).
#
# Needs clang with the wasm32 target and a WASI libc (Debian/Ubuntu:
# apt install wasi-libc libclang-rt-18-dev-wasm32). With the Rust target
# wasm32-wasip1 installed (rustup target add wasm32-wasip1), CHIMERA's
# voice, critters and mouth drums are linked in too.
set -e
cd "$(dirname "$0")"
ROOT=..
MODS="cluster dbox dimension dna drwave dsynth grain osc phase pulse sampler voltage wavedraw wavetable prism
      instruments fx fxbox fxtime gramophone stage ensemble hall"
SYSROOT=${WASI_SYSROOT:-/usr}
INC=${WASI_INCLUDE:-/usr/include/wasm32-wasi}
LIBDIR=${WASI_LIBDIR:-/usr/lib/wasm32-wasi}
CC="clang --target=wasm32-wasi --sysroot=$SYSROOT -isystem $INC -O2 -I$ROOT/native/include"
mkdir -p build/obj
rm -f build/obj/*.o build/*.a
: > build/entries.h
for m in $MODS; do
  echo "ENTRY($m)" >> build/entries.h
  if [ $m = prism ]; then   # Prism: Prismo Engine (its own package) behind its adapter
    PE=$ROOT/prismo-engine
    $CC -I$PE/include -Dpk_module_entry=pk_entry_prism -c $ROOT/native/src/prismo/prism.c -o build/obj/prism.o
    for s in $(find $PE/src -name '*.c'); do
      o=build/obj/prismo_$(echo ${s#$PE/src/} | tr / _ | sed 's/\.c$//').o
      $CC -I$PE/include -I$PE/src -c $s -o $o
    done
    continue
  fi
  if [ $m = instruments ]; then   # Prismo Instruments, all in one
    PI=$ROOT/prismo-instruments
    $CC -I$PI/include -Dpk_module_entry=pk_entry_instruments -c $ROOT/native/src/prismo/instruments.c -o build/obj/instruments.o
    for s in $PI/src/*.c; do
      $CC -I$PI/include -c $s -o build/obj/pi_$(basename $s .c).o
    done
    continue
  fi
  f=$ROOT/native/src/instruments/$m.c; [ -f $ROOT/native/src/effects/$m.c ] && f=$ROOT/native/src/effects/$m.c
  $CC -Dpk_module_entry=pk_entry_$m -c $f -o build/obj/$m.o
done
RUST=""
if command -v rustup >/dev/null && rustup target list --installed 2>/dev/null | grep -q '^wasm32-wasip1$'; then
  echo "CHIMERA: building for wasm32-wasip1"
  cargo rustc --release --manifest-path $ROOT/native/rust/pk_chimera/Cargo.toml --target wasm32-wasip1 \
    --target-dir $ROOT/native/rust/target --crate-type staticlib
  cp $ROOT/native/rust/target/wasm32-wasip1/release/libpk_chimera.a build/
  echo "ENTRY_RAW(pk_module_entry)" >> build/entries.h
  RUST=build/libpk_chimera.a
  # Rust's std wants a newer WASI libc than the distro's (pthread keys): link the one Rust ships
  SC="$(rustc --print sysroot)/lib/rustlib/wasm32-wasip1/lib/self-contained"
  if [ -f "$SC/libc.a" ]; then LIBDIR="$SC -L$LIBDIR"; fi
  # and Rust's own linker, which knows the symbols that libc expects of it
  LLD="$(rustc --print sysroot)/lib/rustlib/$(rustc -vV | sed -n 's/host: //p')/bin/gcc-ld/wasm-ld"
  if [ -x "$LLD" ]; then LDFLAG="-fuse-ld=$LLD"; fi   # clang ignores -B for the wasm linker
else
  echo "CHIMERA: left out (rustup target add wasm32-wasip1 to include it)"
fi
$CC -Ibuild ${RUST:+-DPK_CHIMERA} -c host.c -o build/obj/host.o
clang --target=wasm32-wasi -mexec-model=reactor -O2 ${LDFLAG:-} -L$LIBDIR -nodefaultlibs -Wl,--strip-all \
  -Wl,--gc-sections -o build/pk.wasm build/obj/*.o $RUST -lc -lm \
  "$(clang -print-resource-dir)/lib/wasi/libclang_rt.builtins-wasm32.a"
python3 -c "import base64;p=open('page.html').read();b=base64.b64encode(open('build/pk.wasm','rb').read()).decode();open('build/pocketry-playground.html','w').write(p.replace('%%WASM%%',b))"
python3 - "$ROOT" <<'PY'
import base64, json, sys
from pathlib import Path
root = Path(sys.argv[1])
presets = {}
for folder in sorted((root / "pocketry/prismo/presets").iterdir()):
    if folder.is_dir():
        docs = [json.loads(p.read_text()) for p in sorted(folder.glob("*.json"))]
        presets[folder.name] = [{"name": d["name"], "values": d["values"]} for d in docs]
b = base64.b64encode(open("build/pk.wasm", "rb").read()).decode()
page = open("tracker.html").read().replace("%%WASM%%", b).replace("%%PRESETS%%", json.dumps(presets))
open("build/pocketry-tracker.html", "w").write(page)
PY
ls -la build/pk.wasm build/pocketry-playground.html build/pocketry-tracker.html
