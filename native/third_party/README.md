# Third-party code

| File | What | Version | Licence |
|---|---|---|---|
| `miniaudio.h` | Audio device access (ALSA, PulseAudio, CoreAudio, WASAPI) used by `src/host/audio.c` | 0.11.26 | Public domain (Unlicense) or MIT No Attribution, at your choice. The full text is at the end of the file. |
| `stb_vorbis.c` | Ogg Vorbis decoding, compiled into `src/host/audio.c` beside miniaudio | 1.22 | Public domain (Unlicense) or MIT, at your choice. The full text is at the end of the file. |
| `mpc_vst2_abi.h` | The plugin interface of Akai's MPC Plugin SDK, for `src/mpc/mpc.c` | SDK of 15 December 2026 | MIT, Copyright (c) 2026 inMusic Brands, Inc. (https://github.com/inmusic-software/mpc-plugin-builder-sdk), in `mpc-LICENSE.txt` |

Sources: https://github.com/mackron/miniaudio and https://github.com/nothings/stb

`tools/licences.py` puts their licences in the apps that are packaged with them.
