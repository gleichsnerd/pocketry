#!/bin/sh
# Build the Pocketry Playground: the C engines and effects to WebAssembly,
# then one self-contained HTML page. Needs clang with the wasm32 target and
# a WASI libc (Debian/Ubuntu: apt install wasi-libc libclang-rt-18-dev-wasm32).
set -e
cd "$(dirname "$0")"
ROOT=..
MODS="bowed chip cluster dbox digital dimension dna drwave dsynth fm frogs goose moo organ osc phase pulse string struck tube voltage wavedraw fx fxbox fxtime"
CC="clang --target=wasm32-wasi --sysroot=/usr -isystem /usr/include/wasm32-wasi -O2 -I$ROOT/native/include"
mkdir -p build/obj
: > build/entries.h
for m in $MODS; do
  echo "ENTRY($m)" >> build/entries.h
  d=instruments; [ -f $ROOT/native/src/effects/$m.c ] && d=effects
  $CC -Dpk_module_entry=pk_entry_$m -c $ROOT/native/src/$d/$m.c -o build/obj/$m.o
done
$CC -Ibuild -c host.c -o build/obj/host.o
clang --target=wasm32-wasi -mexec-model=reactor -O2 -L/usr/lib/wasm32-wasi -nodefaultlibs -Wl,--strip-all \
  -Wl,--gc-sections -o build/pk.wasm build/obj/*.o -lc -lm \
  "$(clang -print-resource-dir)/lib/wasi/libclang_rt.builtins-wasm32.a"
python3 -c "import base64,sys;p=open('page.html').read();b=base64.b64encode(open('build/pk.wasm','rb').read()).decode();open('build/pocketry-playground.html','w').write(p.replace('%%WASM%%',b))"
echo "built build/pocketry-playground.html"
