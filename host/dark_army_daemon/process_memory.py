"""The one per-process memory measure the dashboard's boxes share.

Resident size counts a shared page once in every process holding it; the
physical footprint counts a process's compressed and swapped pages. Each errs
high for a different reason, so a process's figure is the smaller of the two,
and resident size where the footprint cannot be read (macOS refuses it for
other users' processes).

The footprint comes from `proc_pid_rusage(pid, 0, buf)` in libproc:
`ri_phys_footprint`, a uint64 at byte 72 of `rusage_info_v0`. Standard library
only. Nothing here raises.
"""

from __future__ import annotations

import ctypes
import struct
from typing import Callable, Mapping, Optional

LIBPROC = "/usr/lib/libproc.dylib"
#: `rusage_info_v0`, 96 bytes.
_FLAVOR = 0
_FOOTPRINT_OFFSET = 72
#: Larger than the struct, so a longer answer never writes past the end.
_BUFFER_BYTES = 256

_lib = None
_lib_failed = False


def _libproc():
    """libproc, loaded once; `None` where it cannot be."""
    global _lib, _lib_failed
    if _lib is None and not _lib_failed:
        try:
            lib = ctypes.CDLL(LIBPROC)
            lib.proc_pid_rusage.argtypes = [ctypes.c_int, ctypes.c_int,
                                            ctypes.c_void_p]
            lib.proc_pid_rusage.restype = ctypes.c_int
            _lib = lib
        except Exception:
            _lib_failed = True
    return _lib


def read_footprint(pid: int, lib=None) -> Optional[int]:
    """The process's physical footprint in bytes, or `None`."""
    try:
        lib = lib if lib is not None else _libproc()
        if lib is None:
            return None
        buf = ctypes.create_string_buffer(_BUFFER_BYTES)
        if lib.proc_pid_rusage(int(pid), _FLAVOR, buf) != 0:
            return None
        value = struct.unpack_from("=Q", buf, _FOOTPRINT_OFFSET)[0]
    except Exception:
        return None
    return value or None


def fair_memory(rss_of: Mapping,
                read: Optional[Callable[[int], Optional[int]]] = None) -> dict:
    """`{pid: bytes}`: the smaller of each process's resident size (the
    bytes given) and its footprint; resident size where the footprint is
    unknown."""
    read = read or read_footprint
    out: dict = {}
    for pid, rss in rss_of.items():
        try:
            footprint = read(pid)
        except Exception:
            footprint = None
        out[pid] = min(rss, footprint) if footprint and footprint > 0 else rss
    return out
