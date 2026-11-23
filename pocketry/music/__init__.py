"""pocketry.music -- musical time, for instruments.

  Transport   tempo and the beat <-> frame mapping (clock.py)
  Sequencer   tracks of steps scheduled onto the engine's frame clock, with
              swing, gate, chance and parameter locks (sequencer.py)
  Music       the service that attaches both to an app: a scheduling
              thread, project files, menu, header, recording (service.py)
  ui          the step grid, transport bar and header readout (pages are
              the app's to lay out)
  render_wav  a sequence to a WAV file, faster than real time

It may use pocketry.core and pocketry.audio; neither may use it.
"""
from .clock import Transport  # noqa: F401
from .render import render_wav  # noqa: F401
from .sequencer import RATES, Sequencer, Step, Track  # noqa: F401
from .service import Music  # noqa: F401
from .ui import MusicStatus, StepCell, StepGrid, TransportBar, bar_beat_step, use_music  # noqa: F401

__all__ = ["Transport", "Sequencer", "Step", "Track", "RATES", "Music", "render_wav", "MusicStatus", "StepCell",
           "StepGrid", "TransportBar", "bar_beat_step", "use_music"]
