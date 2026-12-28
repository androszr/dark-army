"""Which macOS app group (coalition) a process is in. Read only.

A Force Quit ends a whole coalition, so two processes that share one end
together. `proc_pidinfo`'s reading is not documented by Apple: an answer it
will not give is None, "not known", and nothing here ever raises or signals.
"""
from __future__ import annotations

import ctypes

_LIBSYSTEM = "/usr/lib/libSystem.B.dylib"
_PROC_PIDCOALITIONINFO = 20


class _Coalitions(ctypes.Structure):
    _fields_ = [("ids", ctypes.c_uint64 * 2), ("reserved", ctypes.c_uint64 * 3)]


def ids(pid: int) -> tuple | None:
    """(resource, jetsam) ids of `pid`, or None."""
    try:
        lib = ctypes.CDLL(_LIBSYSTEM)
        info = _Coalitions()
        got = lib.proc_pidinfo(
            int(pid), _PROC_PIDCOALITIONINFO, ctypes.c_uint64(0),
            ctypes.byref(info), ctypes.sizeof(info))
    except (OSError, AttributeError, ValueError, OverflowError,
            ctypes.ArgumentError):
        return None
    return (info.ids[0], info.ids[1]) if got > 0 else None


def shared(a: int, b: int) -> bool | None:
    """Whether `a` and `b` share either group; None when one cannot be read."""
    first, second = ids(a), ids(b)
    if first is None or second is None:
        return None
    return first[0] == second[0] or first[1] == second[1]
