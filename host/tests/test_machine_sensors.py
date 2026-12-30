"""`machine_sensors`: the hottest chip sensor and the fan speeds, read off
`AppleSMC`. Driven over a fake transport, so no test touches the real chip."""

from __future__ import annotations

import ctypes
import struct

import pytest

from dark_army_daemon import machine_sensors as ms


def _code(name: str) -> int:
    return int.from_bytes(name.encode("ascii"), "big")


def _flt(value: float) -> bytes:
    return struct.pack("<f", value)


class FakeSMC:
    """A transport over a dict of `name -> [type, raw bytes]`."""

    def __init__(self, keys=None, fans=2):
        self.keys = {}
        self.dead = False
        self.failing = set()
        self.commands = []
        self.closed = 0
        for name, value in (keys or {}).items():
            self.put(name, value)
        self.keys["FNum"] = ["ui8 ", bytes([fans])]
        for i in range(fans):
            self.keys.setdefault(f"F{i}Ac", ["flt ", _flt(2000.0 + i)])

    def put(self, name, value, type_="flt "):
        raw = _flt(value) if isinstance(value, (int, float)) else value
        self.keys[name] = [type_, raw]

    def close(self):
        self.closed += 1

    def _names(self):
        return ["#KEY"] + [n for n in self.keys if n != "#KEY"]

    def call(self, request):
        self.commands.append(request.command)
        if self.dead:
            return None
        out = ms.SMCKeyData()
        if request.command == ms.CMD_INDEX:
            out.key = _code(self._names()[request.index])
            return out
        name = request.key.to_bytes(4, "big").decode("ascii")
        if name in self.failing:
            return None
        if name == "#KEY":
            type_, raw = "ui32", len(self._names()).to_bytes(4, "big")
        elif name in self.keys:
            type_, raw = self.keys[name]
        else:
            out.result = 132
            return out
        if request.command == ms.CMD_INFO:
            out.info.size = len(raw)
            out.info.type = _code(type_)
        else:
            assert request.info.size == len(raw)
            for i, b in enumerate(raw):
                out.data[i] = b
        return out


def _warm(fake, **moved):
    """Two readings with every named key moving between them."""
    reader = ms.SensorReader(transport=fake)
    reader.read()
    for name, value in moved.items():
        fake.put(name, value)
    return reader, reader.read()


def test_the_key_struct_is_the_one_the_kernel_expects():
    assert ctypes.sizeof(ms.SMCKeyData) == 80
    assert ctypes.sizeof(ms.SMCKeyInfo) == 12
    offsets = {n: getattr(ms.SMCKeyData, n).offset for n in
               ("key", "info", "result", "command", "index", "data")}
    assert offsets == {"key": 0, "info": 28, "result": 40, "command": 42,
                       "index": 44, "data": 48}
    assert ms.SMCKeyInfo.size.offset == 0
    assert ms.SMCKeyInfo.type.offset == 4


def test_only_the_three_reading_commands_are_ever_sent():
    fake = FakeSMC({"Tp01": 50.0})
    reader, _ = _warm(fake, Tp01=60.0)
    fake.dead = True
    reader.read()
    fake.dead = False
    reader.read()
    assert set(fake.commands) == {5, 8, 9}


def test_only_the_three_families_of_floats_are_kept():
    fake = FakeSMC({"Tp01": 40.0, "Te01": 41.0, "Tg01": 42.0, "Tf06": 98.48,
                    "Ta01": 99.0})
    fake.put("Tp99", b"\x63", type_="ui8 ")
    _, got = _warm(fake, Tp01=45.0, Te01=46.0, Tg01=47.0, Tf06=99.0, Ta01=100.0)
    assert got["chip_c"] == 47


def test_each_family_alone_is_read():
    for name in ("Tp01", "Te01", "Tg01"):
        _, got = _warm(FakeSMC({name: 40.0}), **{name: 55.0})
        assert got["chip_c"] == 55, name


def test_the_keys_are_listed_once():
    fake = FakeSMC({"Tp01": 40.0})
    reader = ms.SensorReader(transport=fake)
    reader.read()
    listed = fake.commands.count(ms.CMD_INDEX)
    assert listed
    for _ in range(5):
        reader.read()
    assert fake.commands.count(ms.CMD_INDEX) == listed


def test_the_first_reading_has_no_temperature():
    got = ms.SensorReader(transport=FakeSMC({"Tp01": 70.0})).read()
    assert got == {"chip_c": None, "fan_rpm": [2000, 2000]}


def test_a_fixed_value_never_wins():
    fake = FakeSMC({"Tp01": 50.0, "Tp06": 98.48})
    reader, got = _warm(fake, Tp01=60.0)
    assert got["chip_c"] == 60
    fake.put("Tp01", 40.0)
    assert reader.read()["chip_c"] == 40


def test_a_key_that_moved_once_stays_counted():
    fake = FakeSMC({"Tp01": 50.0})
    reader, _ = _warm(fake, Tp01=60.0)
    assert reader.read()["chip_c"] == 60


@pytest.mark.parametrize("wild", [-9199.0, 9.4, 125.6, float("nan")])
def test_values_outside_the_range_are_skipped(wild):
    fake = FakeSMC({"Tp01": 50.0, "Tg01": 51.0})
    _, got = _warm(fake, Tp01=61.6, Tg01=wild)
    assert got["chip_c"] == 62


def test_a_mac_without_fans_has_no_fan_line():
    _, got = _warm(FakeSMC({"Tp01": 50.0}, fans=0), Tp01=60.0)
    assert got["fan_rpm"] == []


@pytest.mark.parametrize("rpm,expected", [
    (0.0, 0), (-1.0, None), (20001.0, None)])
def test_fan_speeds_are_to_the_nearest_ten(rpm, expected):
    fake = FakeSMC({}, fans=1)
    fake.put("F0Ac", rpm)
    assert ms.SensorReader(transport=fake).read()["fan_rpm"] == [expected]
    fake.put("F0Ac", 4949.0)  # to the nearest ten, not down
    assert ms.SensorReader(transport=fake).read()["fan_rpm"] == [4950]


def test_one_failed_fan_is_a_dash_in_its_place():
    fake = FakeSMC({}, fans=2)
    reader = ms.SensorReader(transport=fake)
    reader.read()
    fake.failing.add("F0Ac")
    assert reader.read()["fan_rpm"] == [None, 2000]


def test_an_older_fan_format_is_a_dash():
    fake = FakeSMC({}, fans=1)
    fake.put("F0Ac", b"\x4d\x54", type_="fpe2")
    assert ms.SensorReader(transport=fake).read()["fan_rpm"] == [None]


def test_no_service_gives_nothing_and_is_tried_again():
    fake = FakeSMC({"Tp01": 50.0})
    fake.dead = True
    reader = ms.SensorReader(transport=fake)
    assert reader.read() == {"chip_c": None, "fan_rpm": []}
    fake.dead = False
    assert reader.read()["fan_rpm"] == [2000, 2000]


def test_a_dead_connection_is_closed_and_reopened():
    fake = FakeSMC({"Tp01": 50.0})
    reader, _ = _warm(fake, Tp01=60.0)
    closed = fake.closed
    fake.dead = True
    assert reader.read() == {"chip_c": None, "fan_rpm": [None, None]}
    assert fake.closed == closed + 1
    fake.dead = False
    assert reader.read() == {"chip_c": 60, "fan_rpm": [2000, 2000]}


def test_nothing_raises():
    class Broken:
        def call(self, request):
            raise OSError("no")

        def close(self):
            raise OSError("no")

    assert ms.SensorReader(transport=Broken()).read() == {"chip_c": None,
                                                          "fan_rpm": []}
