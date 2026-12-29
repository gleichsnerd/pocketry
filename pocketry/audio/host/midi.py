"""MIDI in and out, on the handheld and on desktops.

Three kinds of port plug into one hub:
  * Linux raw MIDI device nodes (/dev/snd/midiC*D*), read and written as
    plain files. No extra libraries; this is the handheld path and it
    notices devices being plugged in and removed.
  * Desktop ports through pygame.midi (PortMidi), which pygame already
    ships for macOS, Windows and Linux. PortMidi cannot see devices that
    arrive after it starts, so use "Rescan MIDI" after plugging one in.
  * Bluetooth: see blemidi.py.

The hub parses bytes into messages, applies CC-to-parameter bindings on the
MIDI thread (low latency), tracks incoming clock tempo, and queues every
message for the app to read on its main thread with `poll()`.
"""
from __future__ import annotations

import glob
import json
import logging
import os
import queue
import re
import select
import socket
import threading
import time
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("pocketry")

NOTE_OFF, NOTE_ON, POLY_AT, CC, PROGRAM, CHAN_AT, BEND = 0x80, 0x90, 0xA0, 0xB0, 0xC0, 0xD0, 0xE0
CLOCK, START, CONTINUE, STOP = 0xF8, 0xFA, 0xFB, 0xFC
_KINDS = {NOTE_OFF: "note_off", NOTE_ON: "note_on", POLY_AT: "poly_at", CC: "cc",
          PROGRAM: "program", CHAN_AT: "chan_at", BEND: "bend",
          CLOCK: "clock", START: "start", CONTINUE: "continue", STOP: "stop"}
_LEN = {0x80: 2, 0x90: 2, 0xA0: 2, 0xB0: 2, 0xC0: 1, 0xD0: 1, 0xE0: 2}
_SYS_LEN = {0xF1: 1, 0xF2: 2, 0xF3: 1}


@dataclass(frozen=True)
class MidiMessage:
    kind: str
    channel: int = 0  # 0..15
    a: int = 0        # note / controller / program
    b: int = 0        # velocity / value
    port: str = ""

    def to_bytes(self) -> bytes:
        for status, kind in _KINDS.items():
            if kind == self.kind:
                if status >= 0xF8:
                    return bytes([status])
                head = status | (self.channel & 15)
                return bytes([head, self.a & 127] + ([self.b & 127] if _LEN[status] == 2 else []))
        raise ValueError(self.kind)


class MidiParser:
    """Byte stream -> messages. Handles running status, real-time bytes that
    arrive in the middle of another message, and skips SysEx."""

    def __init__(self):
        self._status = 0
        self._need = 0
        self._data: list[int] = []
        self._in_sysex = False

    def feed(self, data: bytes, port: str = "") -> list[MidiMessage]:
        out = []
        for b in data:
            if b >= 0xF8:  # real-time: single byte, may interleave anywhere
                if b in _KINDS:
                    out.append(MidiMessage(_KINDS[b], port=port))
                continue
            if b & 0x80:
                self._data = []
                if b == 0xF0:
                    self._in_sysex, self._status = True, 0
                elif b == 0xF7:
                    self._in_sysex, self._status = False, 0
                elif b >= 0xF0:  # system common cancels running status
                    self._in_sysex, self._status = False, b
                    self._need = _SYS_LEN.get(b, 0)
                else:
                    self._in_sysex, self._status = False, b
                    self._need = _LEN[b & 0xF0]
                continue
            if self._in_sysex or not self._status:
                continue
            self._data.append(b)
            if len(self._data) < self._need:
                continue
            st, d = self._status, self._data
            self._data = []
            if st >= 0xF0:
                self._status = 0
                continue
            hi, ch = st & 0xF0, st & 0x0F
            a, v = d[0], (d[1] if len(d) > 1 else 0)
            if hi == NOTE_ON and v == 0:
                hi = NOTE_OFF  # note-on with velocity 0 means note-off
            out.append(MidiMessage(_KINDS[hi], ch, a, v, port))
        return out


def list_ports() -> list[tuple[str, str]]:
    """Wired MIDI ports as (device path, display name)."""
    names = {}
    try:
        with open("/proc/asound/cards") as f:
            for line in f:
                m = re.match(r"\s*(\d+)\s+\[.*?\]:\s+\S+\s+-\s+(.*)", line)
                if m:
                    names[m.group(1)] = m.group(2).strip()
    except OSError:
        pass
    out = []
    for path in sorted(glob.glob("/dev/snd/midiC*D*")):
        m = re.search(r"midiC(\d+)D(\d+)", path)
        out.append((path, names.get(m.group(1), f"MIDI {m.group(1)}:{m.group(2)}") if m else path))
    return out


class FdPort:
    """A MIDI port backed by file descriptors. `decode` turns what is read
    into plain MIDI bytes and `encode` does the reverse for sending
    (identity for wired ports, BLE framing for Bluetooth)."""

    def __init__(self, name: str, read_fd: int, write_fd: int | None = None, decode=None, encode=None):
        self.name = name
        self.read_fd, self.write_fd = read_fd, write_fd
        self.decode = decode or (lambda b: b)
        self.encode = encode or (lambda b: b)
        self.parser = MidiParser()
        self.down: dict = {}      # keys and pedals held on it: what lets each go
        self.alive = True
        self._wlock = threading.Lock()

    def send(self, data: bytes) -> bool:
        if self.write_fd is None or not self.alive:
            return False
        try:
            with self._wlock:
                os.write(self.write_fd, self.encode(data))
            return True
        except OSError:
            return False

    def close(self) -> None:
        self.alive = False
        for fd in {self.read_fd, self.write_fd}:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass


def open_wired(path: str, name: str = "") -> FdPort:
    fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
    return FdPort(name or path, fd, fd)


class PmPort:
    """A desktop MIDI port through pygame.midi. `pm_in` / `pm_out` are open
    pygame.midi.Input / Output objects (either may be None)."""

    def __init__(self, name: str, pm_in=None, pm_out=None):
        self.name = name
        self.pm_in, self.pm_out = pm_in, pm_out
        self.read_fd = None  # polled, not selected
        self.parser = MidiParser()
        self.down: dict = {}      # keys and pedals held on it: what lets each go
        self.alive = True
        self._sysex = False
        self._lock = threading.Lock()

    def read(self) -> bytes:
        """Whatever has arrived, as plain MIDI bytes."""
        out = bytearray()
        if self.pm_in is None or not self.alive:
            return bytes(out)
        with self._lock:
            while self.pm_in.poll():
                for data, _stamp in self.pm_in.read(32):
                    status = data[0] & 0xFF
                    if self._sysex or status == 0xF0:  # skip system-exclusive, 4 bytes at a time
                        self._sysex = 0xF7 not in [d & 0xFF for d in data]
                        continue
                    if status >= 0xF8:
                        out.append(status)
                    elif status >= 0x80:
                        need = _LEN.get(status & 0xF0, _SYS_LEN.get(status, 0))
                        out.extend(d & 0x7F if i else status for i, d in enumerate(data[:need + 1]))
        return bytes(out)

    def send(self, data: bytes) -> bool:
        if self.pm_out is None or not self.alive or not data:
            return False
        try:
            with self._lock:
                self.pm_out.write_short(data[0], data[1] if len(data) > 1 else 0, data[2] if len(data) > 2 else 0)
            return True
        except Exception:  # PortMidi raises its own error types
            return False

    def close(self) -> None:
        self.alive = False
        with self._lock:
            for dev in (self.pm_in, self.pm_out):
                try:
                    if dev is not None:
                        dev.close()
                except Exception:
                    pass


def _pygame_midi():
    try:
        import pygame.midi as pm
        return pm
    except Exception:
        return None


class MidiHub:
    def __init__(self, params=None, bindings_path=None):
        self.params = params
        self.bindings_path = Path(bindings_path) if bindings_path else None
        self.bindings: dict[str, str] = {}  # "<channel>:<cc>" -> param id
        self.ports: dict[str, FdPort] = {}
        self.learn_target: str | None = None
        self.bpm = 0.0
        self.running = False     # transport state from START/STOP
        self.last_activity = 0.0
        self.rt_handlers = []    # called on the MIDI thread; keep them fast
        self.claimers = []       # fn(msg) -> True to take a message before anything else sees it
        self._queue: queue.Queue = queue.Queue(maxsize=2048)
        self._ticks: list[float] = []
        self._lock = threading.Lock()
        self._handle_lock = threading.Lock()
        self._run = True
        # a socket pair wakes the reader; unlike a pipe it works with select on Windows
        self._wake_r, self._wake_w = socket.socketpair()
        self._last_scan = 0.0
        self.pm = None            # pygame.midi once desktop ports are in use
        self._pm_ready = False
        if self.bindings_path and self.bindings_path.exists():
            try:
                stored = json.loads(self.bindings_path.read_text())
                self.bindings = stored if isinstance(stored, dict) else {}
            except (OSError, ValueError):
                self.bindings = {}
        self._thread = threading.Thread(target=self._loop, name="pk-midi", daemon=True)
        self._thread.start()

    # -- ports -------------------------------------------------------------
    def add_port(self, key: str, port: FdPort) -> None:
        with self._lock:
            self.ports[key] = port
        self._wake_w.send(b"x")

    def remove_port(self, key: str) -> None:
        with self._lock:
            port = self.ports.pop(key, None)
        if port:
            port.close()
            if self._run:                        # keys down when it was pulled out won't come up by themselves
                for msg in list(port.down.values()):
                    self._heard(msg)

    def rescan_desktop(self, pm=None) -> list[str]:
        """(Re)open every desktop MIDI port through pygame.midi. PortMidi
        only lists devices present when it starts, so this restarts it;
        call it at startup and when the user asks to rescan."""
        pm = pm or self.pm or _pygame_midi()
        if pm is None:
            return []
        for key in [k for k in list(self.ports) if k.startswith("pm:")]:
            self.remove_port(key)
        try:
            if self._pm_ready:
                pm.quit()
            pm.init()
            self.pm, self._pm_ready = pm, True
        except Exception:
            self._pm_ready = False
            return []
        ins, outs = {}, {}
        for i in range(pm.get_count()):
            _interface, name, is_in, is_out, _opened = pm.get_device_info(i)
            name = name.decode(errors="replace") if isinstance(name, bytes) else str(name)
            if is_in:
                ins.setdefault(name, i)
            if is_out:
                outs.setdefault(name, i)
        opened = []
        for name in sorted(set(ins) | set(outs)):
            try:
                port = PmPort(name, pm.Input(ins[name]) if name in ins else None,
                              pm.Output(outs[name]) if name in outs else None)
            except Exception:
                continue
            self.add_port(f"pm:{name}", port)
            opened.append(name)
        return opened

    def rescan_wired(self, min_interval: float = 2.0) -> None:
        """Keep the port list current. On Linux, opens newly plugged raw
        MIDI ports and drops unplugged ones. Elsewhere, opens the desktop
        ports once. Cheap to call every frame."""
        now = time.monotonic()
        if now - self._last_scan < min_interval:
            return
        self._last_scan = now
        if not os.path.isdir("/dev/snd"):
            if not self._pm_ready and self.pm is not False:
                if not self.rescan_desktop() and not self._pm_ready:
                    self.pm = False  # no pygame.midi here: stop trying
            return
        present = dict(list_ports())
        for path in [k for k in list(self.ports) if k.startswith("/dev/snd/") and k not in present]:
            self.remove_port(path)
        for path, name in present.items():
            if path not in self.ports:
                try:
                    self.add_port(path, open_wired(path, name))
                except OSError:
                    pass

    def port_names(self) -> list[str]:
        return [p.name for p in list(self.ports.values())]

    # -- sending -----------------------------------------------------------
    def send(self, msg: MidiMessage) -> None:
        data = msg.to_bytes()
        for port in list(self.ports.values()):
            port.send(data)

    # -- learn and bindings --------------------------------------------------
    def learn(self, param_id: str | None) -> None:
        self.learn_target = param_id

    def unbind(self, param_id: str) -> None:
        self.bindings = {k: v for k, v in self.bindings.items() if v != param_id}
        self._save()

    def binding_for(self, param_id: str) -> str | None:
        for k, v in self.bindings.items():
            if v == param_id:
                return k
        return None

    def _save(self) -> None:
        if self.bindings_path:
            try:
                self.bindings_path.write_text(json.dumps(self.bindings, indent=2))
            except OSError:
                pass

    # -- receive -----------------------------------------------------------
    def poll(self) -> list[MidiMessage]:
        out = []
        while True:
            try:
                out.append(self._queue.get_nowait())
            except queue.Empty:
                return out

    def handle(self, msg: MidiMessage) -> None:
        """Process one message. Public so tests and virtual ports can inject."""
        with self._handle_lock:
            self._handle(msg)

    def _handle(self, msg: MidiMessage) -> None:
        self.last_activity = time.monotonic()
        if msg.kind == "clock":
            now = time.perf_counter()
            if self._ticks and now - self._ticks[-1] > 0.25:    # slower than 10 BPM: it had stopped
                self._ticks.clear()
            self._ticks.append(now)
            if len(self._ticks) > 25:
                self._ticks.pop(0)
            if len(self._ticks) >= 13:
                span = self._ticks[-1] - self._ticks[0]
                if span > 0:
                    self.bpm = 60.0 * (len(self._ticks) - 1) / (24.0 * span)
            return  # clock is too frequent to queue
        if msg.kind in ("start", "continue"):
            self.running = True
            self._ticks.clear()
        elif msg.kind == "stop":
            self.running = False
        for fn in self.claimers:  # e.g. a control surface: its buttons must not play notes
            if fn(msg):
                return
        if msg.kind == "cc":
            key = f"{msg.channel}:{msg.a}"
            if self.learn_target:
                self.bindings = {k: v for k, v in self.bindings.items() if v != self.learn_target}
                self.bindings[key] = self.learn_target
                self.learn_target = None
                self._save()
            pid = self.bindings.get(key)
            if pid and self.params is not None and pid in self.params:
                self.params.set_norm(pid, msg.b / 127.0)
        for fn in self.rt_handlers:
            fn(msg)
        try:
            self._queue.put_nowait(msg)
        except queue.Full:
            pass

    def _heard(self, msg: MidiMessage) -> None:
        """One message on the MIDI thread, which has to outlive whatever a handler does."""
        try:
            self.handle(msg)
        except Exception:  # noqa: BLE001
            log.exception("midi: %s", msg)

    def _feed(self, port, data: bytes) -> None:
        for msg in port.parser.feed(data, port.name):
            if msg.kind == "note_on":
                port.down[msg.channel, msg.a] = MidiMessage("note_off", msg.channel, msg.a, 0, port.name)
            elif msg.kind == "note_off":
                port.down.pop((msg.channel, msg.a), None)
            elif msg.kind == "cc" and msg.a == 64:
                if msg.b >= 64:
                    port.down[msg.channel, "pedal"] = MidiMessage("cc", msg.channel, 64, 0, port.name)
                else:
                    port.down.pop((msg.channel, "pedal"), None)
            self._heard(msg)

    def _loop(self) -> None:
        while self._run:
            with self._lock:
                fds = {p.read_fd: (k, p) for k, p in self.ports.items() if p.alive and p.read_fd is not None}
                polled = [p for p in self.ports.values() if p.alive and p.read_fd is None]
            try:
                # with polled (desktop) ports wake often; otherwise sleep until data arrives
                ready, _, _ = select.select(list(fds) + [self._wake_r], [], [], 0.002 if polled else 0.5)
            except (OSError, ValueError):
                time.sleep(0.05)
                continue
            for fd in ready:
                if fd is self._wake_r:
                    self._wake_r.recv(64)
                    continue
                key, port = fds[fd]
                try:
                    data = os.read(fd, 512)
                except BlockingIOError:
                    continue
                except OSError:
                    data = b""
                if not data:  # unplugged or disconnected
                    self.remove_port(key)
                    continue
                try:
                    data = port.decode(data)
                except Exception:  # noqa: BLE001
                    log.exception("midi: %s", port.name)
                    continue
                self._feed(port, data)
            for port in polled:
                try:
                    data = port.read()
                except Exception:
                    continue
                self._feed(port, data)

    def close(self) -> None:
        self._run = False
        self._wake_w.send(b"x")
        self._thread.join(timeout=1.5)
        for key in list(self.ports):
            self.remove_port(key)
        self._wake_r.close()
        self._wake_w.close()
        if self._pm_ready and self.pm:
            try:
                self.pm.quit()
            except Exception:
                pass


class ClockOut:
    """Sends MIDI clock (24 pulses per quarter note) to every port."""

    def __init__(self, hub: MidiHub, bpm: float = 120.0):
        self.hub, self.bpm = hub, bpm
        self._run = False
        self._thread = None

    def start(self) -> None:
        if self._run:
            return
        self._run = True
        self.hub.send(MidiMessage("start"))
        self._thread = threading.Thread(target=self._loop, name="pk-midi-clock", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._run:
            self._run = False
            self._thread.join(timeout=1.0)
            self.hub.send(MidiMessage("stop"))

    def _loop(self) -> None:
        tick = MidiMessage("clock")
        nxt = time.perf_counter()
        while self._run:
            self.hub.send(tick)
            nxt += 60.0 / (max(20.0, self.bpm) * 24.0)
            delay = nxt - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            else:
                nxt = time.perf_counter()
