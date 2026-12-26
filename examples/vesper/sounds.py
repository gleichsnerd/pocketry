"""Vesper's sounds: four Prism patches of its own, the drums, and the mix."""
from __future__ import annotations

# Prism's numbers for the choices used here
LOW24, LADDER, HIGH12, FORMANT = 2, 14, 3, 13
CHORUS, FLANGER, PHASER, DIMENSION = 3, 4, 5, 11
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

# a picked bass with a chorus on it: a hard front, then hollow
BASS = {
    "a_level": 0.75, "a_position": 0.75, "a_unison": 1, "b_level": 0.6, "b_position": 0.5, "b_fine": 7,
    "sub_level": 0.45, "sub_octave": 1, "sub_shape": SINE, "noise_level": 0.0,
    "f1_type": LOW24, "f1_cutoff": 520, "f1_reso": 0.22, "f1_drive": 0.45, "f1_key": 0.4,
    "env2_attack": 0.5, "env2_decay": 120, "env2_sustain": 0.18, "env2_release": 90,
    "env_attack": 0.8, "env_decay": 420, "env_sustain": 0.6, "env_release": 80, "play_mode": MONO,
    "fx1_type": CHORUS, "fx1_mix": 0.38, "fx1_wlo": 180, "level": 0.72, "out_gain": 10.5,
    **routes((ENV2, CUTOFF, 0.3), OPEN, (VEL, CUTOFF, 0.12)),
}
# cold drips, left to the echo
ARP = {
    "a_level": 0.7, "a_position": 0.12, "a_unison": 2, "a_detune": 7, "a_width": 1.2,
    "b_level": 0.4, "b_octave": 1, "b_semi": 7, "b_position": 0.05,
    "f1_type": LOW24, "f1_cutoff": 900, "f1_reso": 0.25, "f1_key": 0.6,
    "env2_attack": 0.5, "env2_decay": 210, "env2_sustain": 0.0, "env2_release": 300,
    "env_attack": 0.8, "env_decay": 420, "env_sustain": 0.0, "env_release": 420, "level": 0.6, "out_gain": 15.5,
    **routes((ENV2, CUTOFF, 0.35), OPEN, (VEL, CUTOFF, 0.16)),
}
# a string machine left out in the cold: thin at the bottom, phased, a little out of tune with itself
PAD = {
    "a_level": 0.6, "a_position": 0.5, "a_unison": 4, "a_detune": 13, "a_width": 1.5,
    "b_level": 0.45, "b_octave": 1, "b_position": 0.5, "b_unison": 2, "b_detune": 12, "b_width": 1.2,
    "noise_level": 0.035, "noise_color": -0.3,
    "f1_type": LOW24, "f1_cutoff": 880, "f1_reso": 0.18, "f2_type": HIGH12, "f2_cutoff": 210,
    "lfo1_rate": 0.07, "lfo1_mode": 0, "drift": 11,
    "env_attack": 700, "env_decay": 3000, "env_sustain": 0.9, "env_release": 1600, "level": 0.5, "out_gain": 4.5,
    "fx1_type": PHASER, "fx1_mix": 0.4, "fx2_type": CHORUS, "fx2_mix": 0.5,
    **routes((LFO1, CUTOFF, 0.14), OPEN, (LFO1, A_POS, 0.05)),
}
# the lead's choices share the left stick: MACRO 2 is how deep LFO 1 shakes the pitch
_LEAD = {"play_mode": LEGATO, "glide": 70, "lfo1_rate": 4.8, "lfo1_mode": 0, "env_attack": 8, "env_release": 520,
         "drift": 4}
SHAKE = (LFO1, PITCH, 0.03, {"aux": MACRO2})
LEADS = (
    # a hollow square, soaked in chorus
    ("WRAITH", {**_LEAD, "a_level": 0.75, "a_position": 0.75, "a_unison": 2, "a_detune": 11, "a_width": 1.2,
                "b_level": 0.35, "b_octave": 1, "b_position": 0.33, "f1_type": LOW24, "f1_cutoff": 1500, "f1_reso": 0.16,
                "f1_key": 0.5, "env2_attack": 12, "env2_decay": 600, "env2_sustain": 0.35, "env_decay": 900,
                "env_sustain": 0.8, "level": 0.56, "out_gain": 6.5, "fx1_type": CHORUS, "fx1_mix": 0.55,
                **routes((ENV2, CUTOFF, 0.2), OPEN, SHAKE)}),
    # voices behind a wall
    ("CHOIR", {**_LEAD, "glide": 110, "a_level": 0.65, "a_position": 0.5, "a_unison": 6, "a_detune": 19, "a_width": 1.5,
               "noise_level": 0.05, "f1_type": FORMANT, "f1_cutoff": 1100, "f1_reso": 0.55, "f1_var": 0.25,
               "f2_type": LOW24, "f2_cutoff": 2600, "env_attack": 130, "env_decay": 1500, "env_sustain": 0.9,
               "env_release": 1100, "level": 0.55, "out_gain": 6, "fx1_type": CHORUS, "fx1_mix": 0.4,
               **routes((LFO1, 42, 0.05), OPEN, SHAKE)}),
    # frozen glass, played as chords if you like
    ("ICE", {**_LEAD, "play_mode": 0, "glide": 0, "a_level": 0.75, "a_position": 0.04, "a_unison": 2, "a_detune": 8,
             "b_level": 0.32, "b_octave": 2, "b_semi": 7, "b_position": 0.02, "c_level": 0.25, "c_octave": 1,
             "c_position": 0.15, "f1_type": LOW24, "f1_cutoff": 2600, "f1_reso": 0.12, "f1_key": 0.5, "env2_attack": 0.5,
             "env2_decay": 900, "env2_sustain": 0.0, "env_attack": 1, "env_decay": 1900, "env_sustain": 0.0,
             "env_release": 1500, "level": 0.62, "out_gain": 9.5, "fx1_type": PHASER, "fx1_mix": 0.35,
             **routes((ENV2, CUTOFF, 0.25), OPEN, SHAKE)}),
    # one torn oscillator pulled along by another
    ("SERPENT", {**_LEAD, "glide": 90, "a_level": 0.8, "a_position": 0.5, "a_warp_mode": 2, "a_warp": 0.28,
                 "b_level": 0.5, "b_position": 0.75, "b_fine": 9, "b_octave": -1, "f1_type": LADDER, "f1_cutoff": 980,
                 "f1_reso": 0.5, "f1_drive": 0.7, "f1_key": 0.5, "env2_attack": 2, "env2_decay": 340, "env2_sustain": 0.3,
                 "env_decay": 600, "env_sustain": 0.85, "level": 0.5, "out_gain": 14, "fx1_type": FLANGER, "fx1_mix": 0.3,
                 **routes((ENV2, CUTOFF, 0.3), OPEN, SHAKE, (ENV2, 5, 0.25))}),
)

# slot, module, channel or bus; the kick has a channel to itself so the others can duck under it
CHAIN = (("kick", "sampler", 0), ("bass", "prism", 1), ("arp", "prism", 2), ("pad", "prism", 3),
         ("lead", "prism", 4), ("drums", "sampler", 5), ("echo", "delay", "a"), ("space", "hall", "b"),
         ("glue", "comp", "master"), ("ceiling", "limiter", "master"))
STRIPS = ((0, "kick_ch"), (1, "bass_ch"), (2, "arp_ch"), (3, "pad_ch"), (4, "lead_ch"), (5, "drums_ch"),
          ("a", "echo_bus"), ("b", "space_bus"))
DUCKED = {"bass_ch": 0.9, "arp_ch": 0.8, "pad_ch": 1.25, "space_bus": 0.7}   # each one's share of PUMP
PUMP_DB = 9.0

MIX = {
    "kick.oneshot": 1, "kick.level": 0.95, "drums.level": 0.8, "drums.oneshot": 1, "drums.p3_level": -1, "drums.p4_level": -1,
    "echo.mix": 1.0, "echo.sync": 8, "echo.feedback": 0.55, "echo.tone": 1900, "echo.pingpong": 1,   # a dotted eighth
    "space.mix": 1.0, "space.size": 0.9, "space.damp": 0.62, "space.predelay": 42,
    "glue.threshold": -14, "glue.ratio": 2, "glue.attack": 25, "glue.release": 160, "glue.makeup": 1.5,
    "ceiling.ceiling": -0.6,
    "kick_ch.level": -6.5, "bass_ch.level": -4.5, "arp_ch.level": -10.0, "pad_ch.level": -8.5, "lead_ch.level": -6.5,
    "drums_ch.level": -7.0, "echo_bus.level": -5.0, "space_bus.level": -4.0,
    "arp_ch.pan": -0.2, "arp_ch.send_a": 0.5, "arp_ch.send_b": 0.35, "pad_ch.send_b": 0.5,
    "lead_ch.send_a": 0.32, "lead_ch.send_b": 0.45, "drums_ch.send_b": 0.16,
}
