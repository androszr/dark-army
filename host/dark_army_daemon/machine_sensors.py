"""The hottest chip temperature and each fan's speed, read off `AppleSMC`.

For the dashboard's machine box, through the vitals history only
(`machine_vitals.history_sample`), never the `vitals` section: a figure that
moves each time would resend that section on every state frame.

Read on the snapshot executor inside `BobDaemon._vitals_refresh`. The executor
uses whichever worker is free, so the reader holds a lock. No password, no
helper program: `IOServiceOpen` on `AppleSMC` through `ctypes`, then one call,
`IOConnectCallStructMethod` selector 2, with an 80-byte key struct. **Only the
three reading commands are ever sent**; nothing is written to the chip, so the
fans are never touched.

**Which keys are the temperature** (measured on an M5 Max, 22 Dec 2026): the
highest reading among the `Tp`, `Te` and `Tg` keys of type `flt `. Apple does
not document the names. A key counts only once its raw value has been seen to
change, which keeps fixed values (`Tf06` reads 98.48 for ever) out on a chip
nobody has tested; the first reading after a start therefore has none.

A capability probe, not a platform test: an Intel Mac keeps these values in
other formats, which are not decoded, so its figures are `None`. Nothing here
raises.
"""

from __future__ import annotations

import ctypes
import struct
import threading

#: The three commands this module sends, all of them reads.
CMD_READ = 5
CMD_INDEX = 8
CMD_INFO = 9

#: `IOConnectCallStructMethod`'s selector for every key call.
_SELECTOR = 2

#: The key families that are chip temperature sensors.
CHIP_PREFIXES = ("Tp", "Te", "Tg")

#: A temperature outside this range is not one.
CHIP_MIN_C = 10.0
CHIP_MAX_C = 125.0

#: A fan speed outside 0..this is not one.
FAN_MAX_RPM = 20000.0

#: The most fans read.
MAX_FANS = 8

#: A bound on the key listing (this Mac has 3866).
_MAX_KEYS = 20000


class SMCKeyInfo(ctypes.Structure):
    # Padded to 12 bytes: without it every call fails.
    _fields_ = [("size", ctypes.c_uint32), ("type", ctypes.c_uint32),
                ("attributes", ctypes.c_uint8), ("pad", ctypes.c_uint8 * 3)]


class SMCKeyData(ctypes.Structure):
    _fields_ = [("key", ctypes.c_uint32),            # 0
                ("vers", ctypes.c_uint8 * 8),        # 4
                ("limits", ctypes.c_uint8 * 16),     # 12
                ("info", SMCKeyInfo),                # 28
                ("result", ctypes.c_uint8),          # 40
                ("status", ctypes.c_uint8),          # 41
                ("command", ctypes.c_uint8),         # 42
                ("index", ctypes.c_uint32),          # 44
                ("data", ctypes.c_uint8 * 32)]       # 48


def _fourcc(name: str) -> int:
    return int.from_bytes(name.encode("ascii"), "big")


_FLOAT = _fourcc("flt ")


class _IOKitTransport:
    """The real connection, opened on the first call and kept for the
    daemon's life. `call` answers None when the kernel refuses."""

    def __init__(self) -> None:
        self._iokit = None
        self._conn = 0

    def _open(self) -> bool:
        if self._conn:
            return True
        iokit = ctypes.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        iokit.IOServiceMatching.argtypes = [ctypes.c_char_p]
        iokit.IOServiceMatching.restype = ctypes.c_void_p
        iokit.IOServiceGetMatchingService.argtypes = [ctypes.c_uint32,
                                                      ctypes.c_void_p]
        iokit.IOServiceGetMatchingService.restype = ctypes.c_uint32
        iokit.IOServiceOpen.argtypes = [ctypes.c_uint32, ctypes.c_uint32,
                                        ctypes.c_uint32,
                                        ctypes.POINTER(ctypes.c_uint32)]
        iokit.IOServiceOpen.restype = ctypes.c_int
        iokit.IOObjectRelease.argtypes = [ctypes.c_uint32]
        iokit.IOObjectRelease.restype = ctypes.c_int
        iokit.IOServiceClose.argtypes = [ctypes.c_uint32]
        iokit.IOServiceClose.restype = ctypes.c_int
        iokit.IOConnectCallStructMethod.argtypes = [
            ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_size_t,
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t)]
        iokit.IOConnectCallStructMethod.restype = ctypes.c_int
        # The matching dictionary is consumed by the lookup.
        service = iokit.IOServiceGetMatchingService(
            0, iokit.IOServiceMatching(b"AppleSMC"))
        if not service:
            return False
        task = ctypes.c_uint32.in_dll(libc, "mach_task_self_").value
        conn = ctypes.c_uint32(0)
        status = iokit.IOServiceOpen(service, task, 0, ctypes.byref(conn))
        iokit.IOObjectRelease(service)
        if status != 0:
            return False
        self._iokit = iokit
        self._conn = conn.value
        return True

    def call(self, request: SMCKeyData) -> SMCKeyData | None:
        if not self._open():
            return None
        out = SMCKeyData()
        size = ctypes.c_size_t(ctypes.sizeof(out))
        status = self._iokit.IOConnectCallStructMethod(
            self._conn, _SELECTOR, ctypes.byref(request),
            ctypes.sizeof(request), ctypes.byref(out), ctypes.byref(size))
        return out if status == 0 else None

    def close(self) -> None:
        if self._conn:
            self._iokit.IOServiceClose(self._conn)
            self._conn = 0


class SensorReader:
    """`read()` answers `{"chip_c": int | None, "fan_rpm": [int | None, …]}`:
    the hottest counted chip sensor in whole degrees, and each fan to the
    nearest 10 rpm (0 is a stopped fan). `transport` is the test seam."""

    def __init__(self, transport=None) -> None:
        self._transport = transport if transport is not None else _IOKitTransport()
        self._lock = threading.Lock()
        #: The temperature keys as `(key, size)`; None until listed.
        self._temps: list | None = None
        #: One `(key, size)` per fan, size None where the format is not read.
        self._fans: list = []
        #: Each temperature key's first raw value, and those seen to change.
        self._first: dict[int, bytes] = {}
        self._moved: set[int] = set()

    def read(self) -> dict:
        with self._lock:
            try:
                if self._temps is None and not self._list_keys():
                    self._close()
                    return {"chip_c": None, "fan_rpm": []}
                return self._read_values()
            except Exception:
                self._close()
                return {"chip_c": None, "fan_rpm": [None] * len(self._fans)}

    def _close(self) -> None:
        try:
            self._transport.close()
        except Exception:
            pass

    def _call(self, command: int, *, key: int = 0, index: int = 0,
              size: int = 0) -> SMCKeyData | None:
        """One key call; None when the kernel or the chip refused it."""
        request = SMCKeyData()
        request.key = key
        request.command = command
        request.index = index
        request.info.size = size
        out = self._transport.call(request)
        return out if out is not None and out.result == 0 else None

    def _info(self, key: int) -> tuple[int, int] | None:
        out = self._call(CMD_INFO, key=key)
        return (out.info.type, out.info.size) if out is not None else None

    def _bytes(self, key: int, size: int) -> bytes | None:
        out = self._call(CMD_READ, key=key, size=size)
        return bytes(out.data[:min(size, 32)]) if out is not None else None

    def _number(self, name: str) -> int | None:
        """A whole-number key (`#KEY`, `FNum`), or None."""
        info = self._info(_fourcc(name))
        if info is None:
            return None
        raw = self._bytes(_fourcc(name), info[1])
        return int.from_bytes(raw, "big") if raw else None

    def _list_keys(self) -> bool:
        """List the chip's keys once, keeping the sensors and the fans.
        False, keeping nothing, when the connection did not last."""
        count = self._number("#KEY")
        if not count:
            return False
        temps = []
        for index in range(min(count, _MAX_KEYS)):
            out = self._call(CMD_INDEX, index=index)
            if out is None:
                continue
            name = int(out.key).to_bytes(4, "big").decode("ascii", "replace")
            if not name.startswith(CHIP_PREFIXES):
                continue
            info = self._info(out.key)
            if info == (_FLOAT, 4):
                temps.append((int(out.key), 4))
        fans = []
        for n in range(min(self._number("FNum") or 0, MAX_FANS)):
            key = _fourcc(f"F{n}Ac")
            fans.append((key, 4 if self._info(key) == (_FLOAT, 4) else None))
        if self._number("#KEY") is None:
            return False
        self._temps, self._fans = temps, fans
        return True

    def _float(self, key: int) -> tuple[bytes, float] | None:
        raw = self._bytes(key, 4)
        if raw is None or len(raw) != 4:
            return None
        return raw, struct.unpack("<f", raw)[0]

    def _read_values(self) -> dict:
        tried = answered = 0
        hottest = None
        for key, _size in self._temps:
            tried += 1
            got = self._float(key)
            if got is None:
                continue
            answered += 1
            raw, value = got
            if self._first.setdefault(key, raw) != raw:
                self._moved.add(key)
            if key in self._moved and CHIP_MIN_C <= value <= CHIP_MAX_C:
                hottest = value if hottest is None else max(hottest, value)
        fans: list = []
        for key, size in self._fans:
            rpm = None
            if size is not None:
                tried += 1
                got = self._float(key)
                if got is not None:
                    answered += 1
                    if 0 <= got[1] <= FAN_MAX_RPM:
                        rpm = int(round(got[1] / 10) * 10)
            fans.append(rpm)
        if tried and not answered:
            # A dead connection: open again at the next reading.
            self._close()
        return {"chip_c": None if hottest is None else int(round(hottest)),
                "fan_rpm": fans}
