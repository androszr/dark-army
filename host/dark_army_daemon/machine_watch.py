"""Sent to a testing machine and run there: how busy, how warm, on what power
(`docs/testing-machines.md`). Never run on this Mac but for its thermal state.

Standard library only, Python 3.9: it runs under the other Mac's own
`/usr/bin/python3`, after the text of `machine_sensors.py`. It writes one JSON
line per reading and nothing else, and touches no file. On its input each line
is its pace in seconds, and a new line is answered with a reading at once. The
end of the input, or `SILENT` seconds without a line, ends it.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import select
import shutil
import subprocess
import time

if __package__:
    from . import machine_sensors
else:
    import machine_sensors

SILENT = 660.0
THERMAL = ("normal", "warm", "hot", "critical")


def ticks() -> "tuple | None":
    """The processor's `(user, system, idle, nice)` ticks since it started."""
    lib = ctypes.CDLL(None)
    found = (ctypes.c_uint32 * 4)()
    count = ctypes.c_uint32(4)
    lib.mach_host_self.restype = ctypes.c_uint32
    if lib.host_statistics(ctypes.c_uint32(lib.mach_host_self()), 3,
                           found, ctypes.byref(count)):
        return None
    return tuple(found)


def busy(before, after) -> "float | None":
    """The busy percent between two readings of `ticks`."""
    if not before or not after:
        return None
    spent = [(b - a) % 2 ** 32 for a, b in zip(before, after)]
    return 100.0 * (sum(spent) - spent[2]) / sum(spent) if sum(spent) else None


def thermal() -> str:
    """The system's own word for its heat: an index of `THERMAL`, or ""."""
    try:
        objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        ctypes.CDLL("/System/Library/Frameworks/Foundation.framework/Foundation")
        objc.objc_getClass.restype = objc.sel_registerName.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = [ctypes.c_char_p]
        at = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
        ask = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(at)
        info = ask(objc.objc_getClass(b"NSProcessInfo"),
                   objc.sel_registerName(b"processInfo"))
        state = ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p)(at)(
            info, objc.sel_registerName(b"thermalState"))
        return THERMAL[state] if 0 <= state < len(THERMAL) else ""
    except (OSError, AttributeError, TypeError, ValueError):
        return ""


def said(*argv: str) -> str:
    """What a small program of the system prints, "" when it fails."""
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=10).stdout.decode(
                                  "utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return ""


def power(text: "str | None" = None) -> tuple:
    """`(on the charger or None, battery percent or None)`. A Mac with no
    battery is on the charger."""
    text = said("/usr/bin/pmset", "-g", "batt") if text is None else text
    source = re.search(r"drawing from '([^']*)'", text)
    percent = re.search(r"(\d{1,3})%", text)
    return (source.group(1) == "AC Power" if source else None,
            int(percent.group(1)) if percent else None)


def memory(text: "str | None" = None, total: "int | None" = None) -> "float | None":
    """The percent of memory in use: neither free, inactive nor speculative."""
    try:
        text = said("/usr/bin/vm_stat") if text is None else text
        total = total or os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
        page = int(re.search(r"page size of (\d+)", text).group(1))
        spare = sum(int(re.search(r"Pages %s:\s+(\d+)" % k, text).group(1))
                    for k in ("free", "inactive", "speculative"))
        return max(0.0, min(100.0, 100.0 * (1 - spare * page / total)))
    except (AttributeError, ValueError, OSError, ZeroDivisionError):
        return None


def lid_closed() -> "bool | None":
    found = re.search(r'"AppleClamshellState" = (Yes|No)',
                      said("/usr/sbin/ioreg", "-r", "-k", "AppleClamshellState", "-d", "1"))
    return found.group(1) == "Yes" if found else None


def disk_gb() -> "int | None":
    try:
        return int(shutil.disk_usage(os.path.expanduser("~")).free / 1e9)
    except OSError:
        return None


def on_screen() -> bool:
    """Whether this login is the one signed in at the screen."""
    try:
        return os.stat("/dev/console").st_uid == os.getuid()
    except OSError:
        return False


def main() -> None:
    reader = machine_sensors.SensorReader()
    reader.read()  # the first never has a temperature
    before = ticks()
    time.sleep(1.0)
    pace, buffer = 300.0, b""
    spoke = due = time.monotonic()
    while True:
        now = time.monotonic()
        if now >= due:
            after = ticks()
            charging, battery = power()
            line = {"cpu": busy(before, after), "chip_c": reader.read()["chip_c"],
                    "memory": memory(), "thermal": thermal(), "charging": charging,
                    "battery": battery, "disk_gb": disk_gb(),
                    "lid_closed": lid_closed(), "screen": on_screen()}
            before = after
            os.write(1, (json.dumps(line) + "\n").encode())
            due = now + pace
        if now - spoke > SILENT:
            return
        ready, _, _ = select.select([0], [], [], max(0.1, min(due - now, 30.0)))
        if not ready:
            continue
        got = os.read(0, 256)
        if not got:
            return
        buffer = (buffer + got)[-256:]
        *lines, buffer = buffer.split(b"\n")
        for word in lines:
            if word.strip() in (b"30", b"300"):
                spoke = now
                if float(word) != pace:
                    pace, due = float(word), min(due, now + 1.0)
