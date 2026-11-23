"""Bluetooth LE MIDI.

Two parts:
  * `decode` / `encode` convert between BLE MIDI packets and plain MIDI
    bytes. Pure Python and covered by the tests.
  * `BleMidi` talks to BlueZ over D-Bus to scan, connect and open the MIDI
    characteristic as file descriptors, which then plug into MidiHub like a
    wired port. It needs the `dbus` Python module and a running bluetoothd.

    EXPERIMENTAL: the BlueZ part was written against the BlueZ D-Bus API
    documentation and has not yet been run against real hardware.
"""
from __future__ import annotations

import time

from .midi import FdPort

MIDI_SERVICE = "03b80e5a-ede8-4b51-a60c-0fb36a5eb1fa"
MIDI_CHARACTERISTIC = "7772e5db-3868-4112-a1a9-f2669d106bf3"


def decode(packet: bytes) -> bytes:
    """BLE MIDI packet -> plain MIDI bytes (timestamps are dropped).

    Layout: one header byte, then for each message a timestamp byte (high
    bit set) followed by the status byte and data. Data bytes that follow
    without a new timestamp continue the previous message (running status
    or a SysEx continuation)."""
    out = bytearray()
    i, n = 1, len(packet)
    while i < n:
        b = packet[i]
        if b & 0x80:
            i += 1  # this byte is a timestamp
            if i < n and packet[i] & 0x80:
                out.append(packet[i])  # status byte
                i += 1
        else:
            out.append(b)
            i += 1
    return bytes(out)


def encode(midi: bytes, now_ms: int | None = None) -> bytes:
    """One complete MIDI message -> one BLE MIDI packet."""
    t = int(time.monotonic() * 1000) if now_ms is None else now_ms
    t &= 0x1FFF  # 13-bit millisecond timestamp
    return bytes([0x80 | (t >> 7), 0x80 | (t & 0x7F)]) + midi


class BleMidiError(Exception):
    pass


class BleMidi:
    BLUEZ = "org.bluez"

    def __init__(self):
        try:
            import dbus
        except ImportError as exc:
            raise BleMidiError("the 'dbus' Python module is not installed") from exc
        self._dbus = dbus
        try:
            self._bus = dbus.SystemBus()
            self._om = dbus.Interface(self._bus.get_object(self.BLUEZ, "/"),
                                      "org.freedesktop.DBus.ObjectManager")
            self._objects()
        except dbus.DBusException as exc:
            raise BleMidiError(f"BlueZ is not reachable: {exc.get_dbus_message()}") from exc

    def _objects(self) -> dict:
        return self._om.GetManagedObjects()

    def _adapter(self) -> str:
        for path, ifaces in self._objects().items():
            if "org.bluez.Adapter1" in ifaces:
                return path
        raise BleMidiError("no Bluetooth adapter found")

    def scan(self, seconds: float = 6.0) -> list[tuple[str, str]]:
        """Return (object path, name) for nearby devices advertising MIDI."""
        dbus = self._dbus
        adapter = dbus.Interface(self._bus.get_object(self.BLUEZ, self._adapter()), "org.bluez.Adapter1")
        try:
            adapter.SetDiscoveryFilter({"Transport": dbus.String("le"),
                                        "UUIDs": dbus.Array([MIDI_SERVICE], signature="s")})
        except dbus.DBusException:
            pass
        adapter.StartDiscovery()
        time.sleep(seconds)
        try:
            adapter.StopDiscovery()
        except dbus.DBusException:
            pass
        found = []
        for path, ifaces in self._objects().items():
            dev = ifaces.get("org.bluez.Device1")
            if dev and MIDI_SERVICE in [str(u).lower() for u in dev.get("UUIDs", [])]:
                found.append((str(path), str(dev.get("Alias", dev.get("Address", "?")))))
        return found

    def connect(self, device_path: str, timeout: float = 12.0) -> FdPort:
        dbus = self._dbus
        obj = self._bus.get_object(self.BLUEZ, device_path)
        dev = dbus.Interface(obj, "org.bluez.Device1")
        props = dbus.Interface(obj, "org.freedesktop.DBus.Properties")
        if not props.Get("org.bluez.Device1", "Connected"):
            dev.Connect()
        deadline = time.monotonic() + timeout
        while not props.Get("org.bluez.Device1", "ServicesResolved"):
            if time.monotonic() > deadline:
                raise BleMidiError("timed out waiting for the device's services")
            time.sleep(0.2)
        char_path = None
        for path, ifaces in self._objects().items():
            ch = ifaces.get("org.bluez.GattCharacteristic1")
            if ch and str(path).startswith(device_path) and str(ch.get("UUID", "")).lower() == MIDI_CHARACTERISTIC:
                char_path = path
                break
        if not char_path:
            raise BleMidiError("the device has no MIDI characteristic")
        ch = dbus.Interface(self._bus.get_object(self.BLUEZ, char_path), "org.bluez.GattCharacteristic1")
        rfd, _mtu = ch.AcquireNotify({})
        read_fd = rfd.take()
        try:
            wfd, _mtu = ch.AcquireWrite({})
            write_fd = wfd.take()
        except dbus.DBusException:
            write_fd = None  # a receive-only connection is still useful
        name = str(props.Get("org.bluez.Device1", "Alias"))
        return FdPort(f"BLE {name}", read_fd, write_fd, decode=decode, encode=encode)

    def disconnect(self, device_path: str) -> None:
        dbus = self._dbus
        try:
            dbus.Interface(self._bus.get_object(self.BLUEZ, device_path), "org.bluez.Device1").Disconnect()
        except dbus.DBusException:
            pass
