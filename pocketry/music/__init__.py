"""pocketry.music -- musical time and notes, for instruments.

Nothing is implemented here yet. This is where the opinionated, musical
parts belong, so that pocketry.core stays a general toolkit and
pocketry.audio stays about sound in and out:

  * a shared tempo clock (internal, or following MIDI clock)
  * step sequencing and patterns
  * note handling and voice allocation for polyphonic modules

It may use pocketry.core and pocketry.audio; neither may use it.
"""
