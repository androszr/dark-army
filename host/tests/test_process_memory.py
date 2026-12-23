"""The one per-process memory measure (`process_memory.py`): the footprint
read at its place in the Mac's answer, and the smaller of it and resident
size. Over a fake library, never this Mac's processes."""

import struct

from dark_army_daemon import process_memory

#: The real reader, taken before conftest's autouse fence replaces it.
read_footprint = process_memory.read_footprint


class _FakeLib:
    def __init__(self, footprint=0, rss=0, code=0, error=None):
        self.footprint, self.rss = footprint, rss
        self.code, self.error = code, error
        self.calls = []

    def proc_pid_rusage(self, pid, flavor, buf):
        self.calls.append((pid, flavor))
        if self.error is not None:
            raise self.error
        # rusage_info_v0: resident size at byte 64, footprint at byte 72.
        buf[64:80] = struct.pack("=QQ", self.rss, self.footprint)
        return self.code


def test_the_footprint_is_read_at_byte_72():
    lib = _FakeLib(footprint=123_456_789, rss=999)
    assert read_footprint(42, lib=lib) == 123_456_789
    assert lib.calls == [(42, 0)]


def test_a_refused_call_is_unknown():
    assert read_footprint(42, lib=_FakeLib(footprint=5, code=-1)) is None


def test_a_zero_figure_is_unknown():
    assert read_footprint(42, lib=_FakeLib(footprint=0)) is None


def test_an_exception_is_unknown():
    assert read_footprint(42, lib=_FakeLib(error=OSError("gone"))) is None


def test_fair_memory_takes_the_smaller_and_keeps_resident_size_when_unread():
    footprints = {1: 100, 2: 900, 3: None, 4: 0}
    got = process_memory.fair_memory({1: 500, 2: 500, 3: 500, 4: 500},
                                     footprints.get)
    assert got == {1: 100, 2: 500, 3: 500, 4: 500}


def test_fair_memory_never_raises():
    def read(pid):
        raise RuntimeError("no")

    assert process_memory.fair_memory({1: 500}, read) == {1: 500}


def test_fair_memory_looks_the_reader_up_when_called(monkeypatch):
    monkeypatch.setattr(process_memory, "read_footprint", lambda pid: 7)
    assert process_memory.fair_memory({1: 500}) == {1: 7}
