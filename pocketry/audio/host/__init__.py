"""pocketry.audio.host -- the plumbing: the engine and its module format,
the audio device, parameters, the mixer, MIDI and control surfaces,
samples and the sample library, bouncing, and the Audio service.

It never imports pocketry.audio.sequencing, so the host can be used on its
own (for example under an existing app's own sequencer). The Audio service
reaches into pocketry.audio.ui only for its header and the sample browser.
"""
