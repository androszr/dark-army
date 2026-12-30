"""The one reading of the programs running on this Mac.

psutil asks the kernel for the process list (`psutil.pids`, so every
`psutil.process_iter` walk) without letting go of the interpreter lock, and
when macOS is slow to answer the whole app stands still with it. This asks the
same `sysctl` through `ctypes.CDLL`, which releases the lock for the call, and
answers parent, user and start of every process from that one answer. Every
whole-Mac walk goes through here.

Should the answer ever not look as expected (a macOS that laid the row out
differently), it falls back to one psutil walk. When that fails too, `rows`
raises and each caller keeps the failure meaning it has.

A start time here is the raw kernel one; psutil corrects its own after the
system clock was changed. Compare raw with raw and psutil with psutil.
"""

from __future__ import annotations

import ctypes
import errno
import logging
import os
import struct
import threading
from typing import Iterator, NamedTuple

import psutil

logger = logging.getLogger("dark_army.process_table")

#: `struct kinfo_proc` and the places in it this reads.
ROW_SIZE = 648
_STARTED = struct.Struct("<qi")     # at 0: seconds, microseconds
_STATE_AT = 36
_PID_AT = 40
_UID_AT = 392                       # real uid
_PPID_AT = 560
_INT = struct.Struct("<i")
_UINT = struct.Struct("<I")
_ZOMBIE = 5                         # SZOMB

_MIB = (1, 14, 0)                   # CTL_KERN, KERN_PROC, KERN_PROC_ALL
#: Rows of room beyond what the kernel said, and how often a larger buffer is
#: tried when more processes than that started in between.
_SPARE_ROWS = 64
_RETRIES = 3

_libc = ctypes.CDLL(None, use_errno=True)


class Row(NamedTuple):
    pid: int
    ppid: int
    uid: int            # real
    started: float
    zombie: bool


def _sysctl(buffer, size) -> None:
    mib = (ctypes.c_int * len(_MIB))(*_MIB)
    if _libc.sysctl(mib, ctypes.c_uint(len(_MIB)), buffer, ctypes.byref(size),
                    None, ctypes.c_size_t(0)) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def _sysctl_table() -> bytes:
    for attempt in range(_RETRIES + 1):
        size = ctypes.c_size_t(0)
        _sysctl(None, size)
        room = size.value + (_SPARE_ROWS << attempt) * ROW_SIZE
        buffer = ctypes.create_string_buffer(room)
        size = ctypes.c_size_t(room)
        try:
            _sysctl(buffer, size)
        except OSError as exc:
            if exc.errno != errno.ENOMEM or attempt == _RETRIES:
                raise
            continue
        return ctypes.string_at(buffer, size.value)
    raise OSError("the process table kept growing")  # pragma: no cover


def _native_rows() -> dict:
    """`{pid: Row}` from the kernel, or an error when the answer is not a
    table of rows that names this very process as it is."""
    raw = _sysctl_table()
    if len(raw) % ROW_SIZE:
        raise ValueError("unexpected process row size")
    table = {}
    for at in range(0, len(raw), ROW_SIZE):
        seconds, micros = _STARTED.unpack_from(raw, at)
        pid = _INT.unpack_from(raw, at + _PID_AT)[0]
        table[pid] = Row(pid, _INT.unpack_from(raw, at + _PPID_AT)[0],
                         _UINT.unpack_from(raw, at + _UID_AT)[0],
                         seconds + micros / 1e6,
                         raw[at + _STATE_AT] == _ZOMBIE)
    own = table.get(os.getpid())
    if own is None or own.ppid != os.getppid() or own.uid != os.getuid():
        raise ValueError("unexpected process row layout")
    return table


_warned = False


def _warn(exc: Exception) -> None:
    global _warned
    if not _warned:
        _warned = True
        logger.warning("The process table could not be read directly (%s); "
                       "using psutil's walk", exc)


def _psutil_rows() -> dict:
    table = {}
    for proc in psutil.process_iter(["pid", "ppid", "uids", "create_time",
                                     "status"]):
        info = proc.info
        uids = info.get("uids")
        table[info["pid"]] = Row(
            info["pid"], info.get("ppid") or 0,
            -1 if uids is None else uids.real,
            info.get("create_time") or 0.0,
            info.get("status") == psutil.STATUS_ZOMBIE)
    return table


def rows() -> dict:
    """`{pid: Row}` of every process. Raises when it cannot be read at all."""
    try:
        return _native_rows()
    except Exception as exc:
        _warn(exc)
        return _psutil_rows()


#: `{(pid, start): psutil.Process}`, kept between walks: a reused pid gets a
#: new object, an unchanged one costs no new read.
_held: dict = {}
_held_lock = threading.Lock()


def _walk(attrs, uid=None) -> Iterator[psutil.Process]:
    try:
        table = _native_rows()
    except Exception as exc:
        _warn(exc)
        yield from (psutil.process_iter() if attrs is None
                    else psutil.process_iter(attrs))
        return
    with _held_lock:
        live = {(row.pid, row.started) for row in table.values()}
        for key in [key for key in _held if key not in live]:
            del _held[key]
    for pid in sorted(table):
        row = table[pid]
        if uid is not None and row.uid != uid:
            continue
        key = (row.pid, row.started)
        try:
            with _held_lock:
                proc = _held.get(key)
            if proc is None:
                proc = psutil.Process(pid)
                with _held_lock:
                    proc = _held.setdefault(key, proc)
            if attrs is not None:
                proc.info = proc.as_dict(attrs=attrs)
        except psutil.NoSuchProcess:
            with _held_lock:
                _held.pop(key, None)
            continue
        yield proc


def process_iter(attrs=None) -> Iterator[psutil.Process]:
    """psutil's `process_iter`, in pid order, without holding the lock while
    the kernel lists the processes."""
    return _walk(attrs)


def my_processes(attrs=None) -> Iterator[psutil.Process]:
    """This user's processes (by real uid). The fallback yields every one, so
    a caller keeps its own uid check."""
    return _walk(attrs, os.getuid())
