"""Afterglow's sounds: four Prism patches of its own, the drums, and the mix."""
from __future__ import annotations

# Prism's numbers for the choices used here
LOW24, LADDER, HIGH12 = 2, 14, 3
CHORUS, DIMENSION = 3, 11
SAW, SINE = 2, 0
ENV2, LFO1, VEL, MACRO1, MACRO2 = 2, 4, 8, 10, 11
CUTOFF, PITCH, A_POS = 17, 31, 4
MONO, LEGATO = 1, 2


def routes(*rows) -> dict:
    """(source, dest, amount, options) rows as mod1_ ... controls."""
    out = {}
    for i, (source, dest, amount, *rest) in enumerate(rows, 1):
        out.update({f"mod{i}_source": source, f"mod{i}_dest": dest, f"mod{i}_amount": amount})
        out.update({f"mod{i}_{k}": v for k, v in (rest[0] if rest else {}).items()})
    return out


# MACRO 1 is the right stick on every part: half way is the patch as made, up opens it, down closes it.
OPEN = (MACRO1, CUTOFF, 0.42, {"bipolar": 1})

BASS = {
    "a_level": 0.8, "a_octave": 0, "a_position": 0.5, "a_unison": 2, "a_detune": 9, "a_width": 0.25,
    "b_level": 0.45, "b_octave": 0, "b_position": 0.75, "b_fine": 4, "sub_level": 0.55, "sub_octave": 1, "sub_shape": SINE,
    "f1_type": LADDER, "f1_cutoff": 330, "f1_reso": 0.28, "f1_drive": 0.35, "f1_key": 0.3,
    "env2_attack": 0.5, "env2_decay": 190, "env2_sustain": 0.12, "env2_release": 120,
    "env_attack": 1, "env_decay": 500, "env_sustain": 0.75, "env_release": 70, "play_mode": MONO, "level": 0.72, "out_gain": 12.5,
    **routes((ENV2, CUTOFF, 0.36), OPEN, (VEL, CUTOFF, 0.1)),
}
ARP = {
    "a_level": 0.7, "a_position": 0.62, "a_unison": 3, "a_detune": 11, "a_width": 1.1,
    "b_level": 0.35, "b_octave": 1, "b_position": 0.5, "b_fine": -5,
    "f1_type": LOW24, "f1_cutoff": 620, "f1_reso": 0.3, "f1_key": 0.5,
    "env2_attack": 0.5, "env2_decay": 170, "env2_sustain": 0.0, "env2_release": 160,
    "env_attack": 0.8, "env_decay": 260, "env_sustain": 0.25, "env_release": 180, "level": 0.5, "out_gain": 13.5,
    **routes((ENV2, CUTOFF, 0.4), OPEN, (VEL, CUTOFF, 0.16)),
}
PAD = {
    "a_level": 0.6, "a_position": 0.5, "a_unison": 5, "a_detune": 17, "a_width": 1.4,
    "b_level": 0.5, "b_octave": -1, "b_position": 0.62, "b_unison": 2, "b_detune": 10, "b_width": 1.0,
    "f1_type": LOW24, "f1_cutoff": 1150, "f1_reso": 0.12, "f2_type": HIGH12, "f2_cutoff": 150,
    "lfo1_rate": 0.11, "lfo1_mode": 0, "drift": 5,
    "env_attack": 420, "env_decay": 2500, "env_sustain": 0.85, "env_release": 900, "level": 0.5, "out_gain": 6,
    "fx1_type": CHORUS, "fx1_mix": 0.45,
    **routes((LFO1, CUTOFF, 0.1), OPEN, (LFO1, A_POS, 0.06)),
}
# the lead's choices share the left stick: MACRO 2 is how deep LFO 1 shakes the pitch
_LEAD = {"play_mode": LEGATO, "glide": 45, "lfo1_rate": 5.6, "lfo1_mode": 0, "env_attack": 4, "env_release": 260}
SHAKE = (LFO1, PITCH, 0.03, {"aux": MACRO2})
LEADS = (
    ("NEON", {**_LEAD, "a_level": 0.7, "a_position": 0.5, "a_unison": 5, "a_detune": 16, "a_width": 1.0,
              "b_level": 0.5, "b_octave": -1, "b_position": 0.75, "b_unison": 2, "b_detune": 8,
              "f1_type": LADDER, "f1_cutoff": 2100, "f1_reso": 0.22, "f1_drive": 0.2, "f1_key": 0.4,
              "env2_attack": 2, "env2_decay": 420, "env2_sustain": 0.35, "env_decay": 700, "env_sustain": 0.8,
              "level": 0.56, "out_gain": 6, "fx1_type": DIMENSION, "fx1_mix": 0.4,
              **routes((ENV2, CUTOFF, 0.22), OPEN, SHAKE)}),
    ("BRASS", {**_LEAD, "a_level": 0.75, "a_position": 0.5, "a_unison": 3, "a_detune": 9, "b_level": 0.6,
               "b_position": 0.5, "b_fine": -7, "c_level": 0.35, "c_octave": -1, "c_position": 0.5,
               "f1_type": LOW24, "f1_cutoff": 700, "f1_reso": 0.1, "f1_key": 0.4, "env2_attack": 55,
               "env2_decay": 520, "env2_sustain": 0.5, "env_attack": 14, "env_decay": 900, "env_sustain": 0.85,
               "level": 0.55, "out_gain": 7, "fx1_type": CHORUS, "fx1_mix": 0.3,
               **routes((ENV2, CUTOFF, 0.36), OPEN, SHAKE)}),
    ("GLASS", {**_LEAD, "play_mode": 0, "glide": 0, "a_level": 0.75, "a_position": 0.05, "a_unison": 2, "a_detune": 6,
               "b_level": 0.35, "b_octave": 2, "b_position": 0.1, "c_level": 0.25, "c_octave": 1, "c_semi": 7,
               "f1_type": LOW24, "f1_cutoff": 3600, "f1_reso": 0.1, "f1_key": 0.5, "env2_attack": 0.5,
               "env2_decay": 650, "env2_sustain": 0.0, "env_attack": 1, "env_decay": 1400, "env_sustain": 0.0,
               "env_release": 900, "level": 0.62, "out_gain": 9, "fx1_type": CHORUS, "fx1_mix": 0.4,
               **routes((ENV2, CUTOFF, 0.25), OPEN, SHAKE)}),
    ("SOLO", {**_LEAD, "glide": 70, "a_level": 0.8, "a_position": 0.75, "a_unison": 1, "b_level": 0.55,
              "b_position": 0.5, "b_fine": 6, "sub_level": 0.25, "sub_shape": SAW, "sub_octave": 1,
              "f1_type": LADDER, "f1_cutoff": 1500, "f1_reso": 0.42, "f1_drive": 0.45, "f1_key": 0.5,
              "env2_attack": 1, "env2_decay": 300, "env2_sustain": 0.4, "env_decay": 500, "env_sustain": 0.9,
              "level": 0.5, "out_gain": 11, **routes((ENV2, CUTOFF, 0.26), OPEN, SHAKE)}),
)

# slot, module, channel or bus; the kick has a channel to itself so the others can duck under it
CHAIN = (("kick", "sampler", 0), ("bass", "prism", 1), ("arp", "prism", 2), ("pad", "prism", 3),
         ("lead", "prism", 4), ("drums", "sampler", 5), ("echo", "delay", "a"), ("space", "hall", "b"),
         ("glue", "comp", "master"), ("ceiling", "limiter", "master"))
STRIPS = ((0, "kick_ch"), (1, "bass_ch"), (2, "arp_ch"), (3, "pad_ch"), (4, "lead_ch"), (5, "drums_ch"),
          ("a", "echo_bus"), ("b", "space_bus"))
DUCKED = {"bass_ch": 0.9, "arp_ch": 0.8, "pad_ch": 1.25, "space_bus": 0.7}   # each one's share of PUMP
PUMP_DB = 10.0

MIX = {
    "kick.oneshot": 1, "kick.level": 0.95, "drums.level": 0.8, "drums.oneshot": 1, "drums.p3_level": 5, "drums.p4_level": 3,
    "echo.mix": 1.0, "echo.sync": 8, "echo.feedback": 0.42, "echo.tone": 3200, "echo.pingpong": 1,   # a dotted eighth
    "space.mix": 1.0, "space.size": 0.72, "space.damp": 0.5, "space.predelay": 28,
    "glue.threshold": -14, "glue.ratio": 2, "glue.attack": 25, "glue.release": 160, "glue.makeup": 1.5,
    "ceiling.ceiling": -0.6,
    "kick_ch.level": -6.5, "bass_ch.level": -4.5, "arp_ch.level": -9.0, "pad_ch.level": -9.5, "lead_ch.level": -6.5,
    "drums_ch.level": -7.0, "echo_bus.level": -5.0, "space_bus.level": -4.0,
    "arp_ch.pan": 0.12, "arp_ch.send_a": 0.32, "arp_ch.send_b": 0.22, "pad_ch.send_b": 0.35,
    "lead_ch.send_a": 0.3, "lead_ch.send_b": 0.3, "drums_ch.send_b": 0.07,
}
