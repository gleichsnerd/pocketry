"""pocketry.prismo -- Prismo's engines and effects in a Pocketry app.

    from pocketry.audio import Audio
    from pocketry.prismo import Prismo
    audio = Audio(app)
    prismo = Prismo(audio)
    audio.load_plugin("pk_prism")      # Prism, the synth
    audio.load_plugin("pk_sampled")    # Prismo Sampler
    audio.load_plugin("pk_kit")        # Prismo Kit, the drums
    audio.load_plugin("pk_prismo_fx")  # the effects: prismo_delay, prismo_hall ...
    audio.load_plugin("pk_prismo_instruments")   # harp, gurdy, carnyx, drone, frogs ...

  service.py      Prismo, which looks after Prism's samples, drawings and presets
  drone.py        the drone's samples
  recorded.py     recordings for the sampler's keys and the kit's pads
  instruments.py  SoundFonts, .sfz and MPC programs, read for those two
  ui.py           Prism's screens
  drone_ui.py     the drone's
  faces.py        a face each for the cow, the goose, the frogs, the chip, the organ and the struck bars

The engines are Prismo's own (github.com/gleichsnerd/prismo), GPL-3.0-or-later:
an app that ships any of these five libraries is covered by the GPL as a
whole. Nothing in pocketry.core or pocketry.audio needs them.
"""
from .drone_ui import DroneFace, DronePages, drone_pages  # noqa: F401
from .faces import ChipFace, FrogsView, GooseView, MooView, OrganView, StruckView  # noqa: F401
from .recorded import Zone, load_layers, load_zones  # noqa: F401
from .service import Prismo  # noqa: F401
from .ui import FxSlots, PrismFace, PrismPages, RouteList, prism_pages  # noqa: F401

__all__ = ["Prismo", "Zone", "load_zones", "load_layers", "PrismFace", "PrismPages", "RouteList", "FxSlots", "prism_pages",
           "DroneFace", "DronePages", "drone_pages", "ChipFace", "FrogsView", "GooseView", "MooView", "OrganView", "StruckView"]
