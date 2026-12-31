# Licences

## Third-party code

`native/third_party/miniaudio.h` (audio device access) is by David Reid,
public domain or MIT No Attribution, and `stb_vorbis.c` (Ogg Vorbis) by Sean
Barrett, public domain or MIT. `mpc_vst2_abi.h` is from Akai's MPC Plugin SDK
(MIT). `themes/fonts/` holds DejaVu Sans Mono Bold, Rajdhani, Share Tech Mono
and VT323, each with its licence. The `voice` module and speech
(`native/rust/pk_chimera`) are built on CHIMERA by Jameson Hodge
([chimera-vocal-synth](https://github.com/jamesondh/chimera-vocal-synth), MIT,
`native/rust/pk_chimera/CHIMERA-LICENSE.txt`), fetched by cargo at a pinned
commit; `pocketry/audio/data/cmudict.txt.gz` is the CMU Pronouncing Dictionary
with its licence beside it. The reeds of the `shawm` and `pipes` instruments
follow the Synthesis ToolKit (STK) by Perry R. Cook and Gary P. Scavone
(`prismo-instruments/src/STK-LICENSE.txt`). Everything else is original.

A packaged app has a `licences/` folder with the licence of each of these
that's in it, and a `NOTICE.txt` that says which is whose and whether the GPL
covers the whole. An app's own files are its own to account for.

## Pocketry and Prismo

Pocketry is MIT: see [LICENSE](../LICENSE).

One exception: [`prismo-engine/`](../prismo-engine), the Prism instrument's
engine, is [Prismo Engine](https://github.com/gleichsnerd/prismo), licensed
GPL-3.0-or-later. Builds that include `libpk_prism`, `libpk_prismo_fx`, `libpk_prismo_instruments`, `libpk_kit` or `libpk_sampled` are therefore covered by
the GPL as a whole; `tools/build_native.py --without-prismo` leaves all five out, for a build under MIT alone. The engine's
source of truth is the Prismo repo (as it is for [`prismo-kit/`](../prismo-kit) and [`prismo-sampler/`](../prismo-sampler), the drums, and [`prismo-instruments/`](../prismo-instruments), under the same licence): `tools/sync_prismo_engine.sh` brings
changes across.
