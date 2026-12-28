# host/tests/test_pairing_goodbye.py
"""The goodbye: the sealed word a removed phone can open, and nothing else.

The ledger half. What the doors hand over is in ``test_home_seal.py``,
``test_lan_upload.py`` and ``test_terminal_stream.py``."""

from __future__ import annotations

import base64
import json
import logging
from pathlib import Path

import pytest

from dark_army_daemon import devices, paths, relay
from dark_army_daemon.access_log import FORBIDDEN_KEYS
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.daemon import BobDaemon

SWIFT_TESTS = (Path(__file__).resolve().parents[2]
               / "ios" / "BobPhoneTests" / "SealedEnvelopeTests.swift")

#: A throwaway key and what was once sealed under it. ``SealedEnvelopeTests``
#: opens the same string in Swift.
VECTOR_KEY = bytes([7]) * 32
VECTOR_WIRE = ("BTuGN7Gs3RjDzKAgYXxYVSxN27Eucy6UnfDOJ2Hh4Hi1GeE+HJgeiLVff6BmIlEe"
               "+XN1yT0vVA==")


@pytest.fixture(autouse=True)
def ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "DEVICES_PATH", tmp_path / "devices.json")
    monkeypatch.setattr(paths, "RELAY_PATH", tmp_path / "relay.json")
    monkeypatch.setattr(paths, "STATE_DIR", tmp_path / "state")
    devices.reset()
    relay.reset()
    yield tmp_path / "devices.json"
    devices.reset()
    relay.reset()


def _pair(name: str = "phone"):
    """``(device_id, home_key, channel)`` of a freshly paired phone."""
    _token, device_id, refusal = devices.redeem(devices.begin(), name)
    assert refusal == ""
    key = devices.home_key(device_id)
    return device_id, key, relay.channel_id(key, ns=relay.HOME)


def _opened(key: bytes, wire: str, *, direction=relay.DIR_MAC_TO_PHONE,
            name: str = "pairing-ended|v1"):
    plain = relay.open_blob(key, direction, name, base64.b64decode(wire),
                            ns=relay.HOME)
    return None if plain is None else json.loads(plain)


def test_the_shared_vector_opens_here_and_is_the_one_the_phone_opens():
    assert _opened(VECTOR_KEY, VECTOR_WIRE) == {"v": 1, "kind": "goodbye"}
    # The Swift literal is split over lines and joined with `+`.
    squashed = SWIFT_TESTS.read_text(encoding="utf-8").replace('"\n', "")
    squashed = "".join(c for c in squashed if c not in ' "')
    assert VECTOR_WIRE.replace("+", "") in squashed.replace("+", "")


def test_removing_a_phone_leaves_one_goodbye_and_nothing_else_of_it(ledger):
    device_id, key, chan = _pair()
    token_digest = devices.paired()[0]["digest"]
    assert devices.unpair(device_id, goodbye=True)[0]
    assert devices.home_key(device_id) is None
    wire = devices.goodbye_for(chan)
    assert _opened(key, wire) == {"v": 1, "kind": "goodbye"}
    text = ledger.read_text()
    assert len(json.loads(text)["goodbyes"]) == 1
    assert base64.b64encode(key).decode() not in text
    assert token_digest not in text and device_id not in text


@pytest.mark.parametrize("wrong", [
    {"key": bytes([9]) * 32},
    {"direction": relay.DIR_PHONE_TO_MAC},
    {"name": "stream|m2p|0"},
], ids=["another-key", "the-other-direction", "a-streams-name"])
def test_a_goodbye_opens_under_nothing_but_its_own_key_and_name(wrong):
    device_id, key, chan = _pair()
    devices.unpair(device_id, goodbye=True)
    wrong = dict(wrong)
    assert _opened(wrong.pop("key", key), devices.goodbye_for(chan),
                   **wrong) is None


def test_a_goodbye_is_kept_ninety_days(monkeypatch):
    device_id, _key, chan = _pair()
    devices.unpair(device_id, goodbye=True)
    now = devices.time.time()
    monkeypatch.setattr(devices.time, "time", lambda: now + 89 * 86400)
    assert devices.goodbye_for(chan)
    monkeypatch.setattr(devices.time, "time", lambda: now + 91 * 86400)
    assert devices.goodbye_for(chan) == ""


def test_only_the_newest_sixteen_goodbyes_are_kept(ledger):
    channels = []
    for n in range(devices.MAX_GOODBYES + 1):
        devices.reset_pairing()
        device_id, _key, chan = _pair(f"phone {n}")
        devices.unpair(device_id, goodbye=True)
        channels.append(chan)
    assert len(json.loads(ledger.read_text())["goodbyes"]) == 16
    assert devices.goodbye_for(channels[0]) == ""
    assert devices.goodbye_for(channels[1]) and devices.goodbye_for(channels[-1])


def test_the_entry_leaves_and_the_goodbye_arrives_in_one_save(monkeypatch):
    device_id, _key, chan = _pair()
    saved = []
    real = devices.save

    def spy(data):
        saved.append(json.loads(json.dumps(data)))
        return real(data)

    monkeypatch.setattr(devices, "save", spy)
    devices.unpair(device_id, goodbye=True)
    assert len(saved) == 1
    assert saved[0]["devices"] == []
    assert [row["chan"] for row in saved[0]["goodbyes"]] == [chan]


def test_a_removal_that_cannot_be_saved_serves_no_goodbye(monkeypatch):
    device_id, _key, chan = _pair()
    with monkeypatch.context() as broken:
        broken.setattr(devices, "save", lambda data: False)
        assert devices.unpair(device_id, goodbye=True)[0] is False
    assert devices.home_key(device_id) is not None
    assert devices.goodbye_for(chan) == ""
    assert "goodbyes" not in devices.load()


def test_a_seal_that_fails_never_stops_the_removal(monkeypatch, caplog):
    device_id, _key, chan = _pair()

    def boom(*_args, **_kwargs):
        raise RuntimeError("no cipher")

    monkeypatch.setattr(relay, "seal_blob", boom)
    assert devices.unpair(device_id, goodbye=True)[0] is True
    assert devices.home_key(device_id) is None
    assert devices.goodbye_for(chan) == ""
    assert chan not in caplog.text


@pytest.mark.parametrize("damage", [
    "junk",
    [1, None, "x", {"chan": "c"}, {"chan": "c", "wire": 7, "at": "then"},
     {"chan": "c", "wire": "né", "at": 9e18},
     {"chan": "c", "wire": "w", "at": float("inf")}],
], ids=["a-string", "bad-rows"])
def test_a_damaged_goodbye_list_reads_as_none_and_keeps_the_phones(
        ledger, damage):
    device_id, _key, _chan = _pair()
    data = json.loads(ledger.read_text())
    data["goodbyes"] = damage
    ledger.write_text(json.dumps(data))
    devices.invalidate()
    assert devices.goodbye_for("c") == ""
    assert devices.goodbye_days("c") == 0
    assert devices.is_paired(device_id)
    assert devices.unpair(device_id, goodbye=True)[0]


def test_an_older_builds_rewrite_keeps_the_goodbye():
    device_id, _key, chan = _pair()
    devices.unpair(device_id, goodbye=True)
    wire = devices.goodbye_for(chan)
    # What a build that never heard of the key does: load, edit the
    # phones, save the whole document.
    _other, other_key, _ = _pair("another")
    data = devices.load()
    data["devices"] = []
    devices.save(data)
    assert devices.goodbye_for(chan) == wire


def test_a_live_pairing_on_the_same_channel_beats_its_goodbye(ledger):
    device_id, _key, chan = _pair()
    before = ledger.read_text()
    devices.unpair(device_id, goodbye=True)
    restored = json.loads(before)
    restored["goodbyes"] = json.loads(ledger.read_text())["goodbyes"]
    ledger.write_text(json.dumps(restored))
    devices.invalidate()
    assert devices.goodbye_for(chan) == ""


def test_the_bot_is_left_no_goodbye(ledger):
    daemon = BobDaemon()
    device_id, _key, chan = _pair("bot")
    data = json.loads(ledger.read_text())
    data["devices"][0]["headless"] = True
    ledger.write_text(json.dumps(data))
    devices.invalidate()
    assert daemon.unpair_device(device_id)[0]
    assert devices.goodbye_for(chan) == ""


def test_no_surface_and_no_log_carries_the_goodbye_or_its_channel(caplog):
    daemon = BobDaemon()
    srv = ApiServer(daemon, port=0)
    daemon._api = srv
    device_id, _key, chan = _pair()
    with caplog.at_level(logging.DEBUG, logger="dark-army"):
        assert daemon.unpair_device(device_id)[0]
        status, _type, body = srv._unpaired_answer(chan)
    wire = json.loads(body)["goodbye"]
    assert status == 403
    published = json.dumps([srv.state(), daemon.devices_snapshot()],
                           default=str)
    assert wire not in published and chan not in published
    assert wire not in caplog.text and chan not in caplog.text
    assert {"goodbye", "goodbyes"} <= set(FORBIDDEN_KEYS)
