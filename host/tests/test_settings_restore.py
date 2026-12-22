"""The one-press restore of the settings from the last-good copy.

Files on ``tmp_path`` only, never the real state folder. The app verb runs on
the ``_dispatch`` seam with the restart and the context push stubbed.
"""
import json
import os
import stat
from pathlib import Path

import pytest

from dark_army_daemon import backups, paths
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.daemon import PHONE_PREFERENCES
from dark_army_daemon.setting_asks import PROPOSABLE
from dark_army_menubar import settings_restore as SR

ROOT = Path(__file__).resolve().parents[2]


def _prefs(tmp_path, prev: dict | None, live=None):
    path = tmp_path / "preferences.json"
    prev_path = tmp_path / "preferences.json.prev"
    if prev is not None:
        prev_path.write_text(json.dumps(prev))
    if live is not None:
        path.write_text(live if isinstance(live, str) else json.dumps(live))
    return path, prev_path


def _forty():
    d = {f"key_{i}": i for i in range(38)}
    d["board_parallel"] = 2
    d["relay_ws"] = True
    return d


def _asides(tmp_path):
    return sorted(tmp_path.glob("preferences.json.before-restore-*"))


def test_facts_no_prev(tmp_path):
    path, prev = _prefs(tmp_path, None, {"a": 1})
    assert SR.facts(path, prev) == {"available": False}


def test_facts_damaged_prev_is_unreadable(tmp_path):
    path, prev = _prefs(tmp_path, None, {"a": 1})
    prev.write_text("{nope")
    f = SR.facts(path, prev)
    assert f["available"] and not f["readable"]


def test_facts_same_bytes(tmp_path):
    path, prev = _prefs(tmp_path, {"a": 1}, None)
    path.write_bytes(prev.read_bytes())
    assert SR.facts(path, prev)["same"] is True


def test_facts_counts_and_stamp(tmp_path):
    path, prev = _prefs(tmp_path, _forty(), {"notification_sound": False})
    f = SR.facts(path, prev)
    assert (f["prev_keys"], f["current_keys"]) == (40, 1)
    assert f["stamp"] and f["readable"] and not f["same"]


def test_facts_damaged_current(tmp_path):
    path, prev = _prefs(tmp_path, _forty(), "{garbage")
    assert SR.facts(path, prev)["current_keys"] == -1


def test_facts_never_raises(tmp_path, monkeypatch):
    path, prev = _prefs(tmp_path, _forty(), {"a": 1})

    def boom(*a, **k):
        raise RuntimeError("stat")
    monkeypatch.setattr(SR, "_read", boom)
    assert SR.facts(path, prev) == {"available": False}


def test_restore_puts_every_key_back_and_keeps_the_replaced_file(tmp_path):
    path, prev = _prefs(tmp_path, _forty(), {"notification_sound": False})
    old = path.read_bytes()
    prev_bytes = prev.read_bytes()
    out = SR.restore(path, prev, stamp=SR.facts(path, prev)["stamp"])
    assert out.outcome == "restored"
    assert json.loads(path.read_text()) == _forty()
    asides = _asides(tmp_path)
    assert len(asides) == 1 and asides[0].read_bytes() == old
    assert stat.S_IMODE(asides[0].stat().st_mode) == 0o600
    assert prev.read_bytes() == prev_bytes


def test_damaged_current_is_kept_aside_byte_for_byte(tmp_path):
    path, prev = _prefs(tmp_path, _forty(), b"\xff\xfe not json".decode("latin-1"))
    path.write_bytes(b"\xff\xfe not json")
    corrupt = tmp_path / "preferences.json.corrupt-20261221-165859"
    corrupt.write_bytes(b"evidence")
    out = SR.restore(path, prev, stamp=SR.facts(path, prev)["stamp"])
    assert out.outcome == "restored"
    assert _asides(tmp_path)[0].read_bytes() == b"\xff\xfe not json"
    assert corrupt.read_bytes() == b"evidence"


@pytest.mark.parametrize("case", ["missing", "unreadable", "empty", "same", "changed"])
def test_each_refusal_changes_nothing(tmp_path, case):
    path, prev = _prefs(tmp_path, _forty(), {"a": 1})
    stamp = SR.facts(path, prev)["stamp"]
    if case == "missing":
        prev.unlink()
        want = "refused_missing"
    elif case == "unreadable":
        prev.write_text("{bad")
        want = "refused_unreadable"
        stamp = SR.facts(path, prev)["stamp"]
    elif case == "empty":
        prev.write_text("{}")
        want = "refused_empty"
        stamp = SR.facts(path, prev)["stamp"]
    elif case == "same":
        path.write_bytes(prev.read_bytes())
        want = "refused_same"
    else:
        prev.write_text(json.dumps({"other": 1, "more": 2}))
        want = "refused_changed"
    live_before = path.read_bytes()
    names_before = sorted(p.name for p in tmp_path.iterdir())
    out = SR.restore(path, prev, stamp=stamp)
    assert out.outcome == want
    assert path.read_bytes() == live_before
    assert sorted(p.name for p in tmp_path.iterdir()) == names_before
    assert not _asides(tmp_path)


def test_failed_aside_copy_leaves_the_file(tmp_path, monkeypatch):
    path, prev = _prefs(tmp_path, _forty(), {"a": 1})
    before = path.read_bytes()

    def boom(dest, data):
        raise OSError("disk")
    monkeypatch.setattr(SR, "_write_private_copy", boom)
    out = SR.restore(path, prev, stamp=SR.facts(path, prev)["stamp"])
    assert out.outcome == "failed"
    assert path.read_bytes() == before


def test_live_consent_key_is_kept(tmp_path):
    path, prev = _prefs(tmp_path, {"lan_access": True, "a": 1}, {"lan_access": False})
    out = SR.restore(path, prev, stamp=SR.facts(path, prev)["stamp"])
    assert json.loads(path.read_text())["lan_access"] is False
    assert out.consent_returned == 0


def test_lost_consent_key_comes_back_and_is_named(tmp_path):
    path, prev = _prefs(tmp_path, {"relay_ws": True, "a": 1}, {"a": 2})
    assert SR.facts(path, prev)["consent_back"] == [SR.CONSENT_WORDS["relay_ws"]]
    out = SR.restore(path, prev, stamp=SR.facts(path, prev)["stamp"])
    assert json.loads(path.read_text())["relay_ws"] is True
    assert out.consent_returned == 1


def test_consent_words_cover_the_consent_keys():
    assert set(SR.CONSENT_WORDS) == set(backups.CONSENT_PREFERENCE_KEYS)


def test_two_restores_in_one_second_keep_both_copies(tmp_path):
    path, prev = _prefs(tmp_path, _forty(), {"a": 1})
    SR.restore(path, prev, stamp=SR.facts(path, prev)["stamp"], now=1_800_000_000)
    path.write_text(json.dumps({"b": 2}))
    SR.restore(path, prev, stamp=SR.facts(path, prev)["stamp"], now=1_800_000_000)
    assert len(_asides(tmp_path)) == 2


def test_under_pytest_the_real_state_folder_is_refused():
    real = paths.real_state_dirs()[0]
    with pytest.raises(RuntimeError):
        SR.restore(real / "preferences.json", real / "preferences.json.prev",
                   stamp="x")


def test_row_words_end_with_the_panels_title():
    swift = (ROOT / "panel/Sources/BobPanel/SettingsMenuModel.swift").read_text()
    title = [ln for ln in swift.splitlines() if "static let restoreTitle" in ln][0]
    title = title.split('"')[1]
    assert SR.ROW_WORDS.endswith("▸ " + title)


# --- the app verb --------------------------------------------------------

class _Analytics:
    def __init__(self):
        self.events = []

    def track(self, name, props):
        self.events.append((name, props))


class _Daemon:
    def __init__(self):
        self.a = _Analytics()

    def analytics(self):
        return self.a


def _app(monkeypatch, tmp_path, prev, live):
    from dark_army_menubar import app as A
    path, prev_path = _prefs(tmp_path, prev, live)
    monkeypatch.setattr(SR, "PREFS_PATH", path)
    monkeypatch.setattr(SR, "PREFS_PREV_PATH", prev_path)
    inst = object.__new__(A.BobCompanionApp)
    inst._settings = {}
    inst._daemon = _Daemon()
    inst._panel_probes = {}
    inst.calls = {"restart": 0, "push": []}
    inst._on_restart = lambda _v: inst.calls.__setitem__("restart", inst.calls["restart"] + 1)
    inst._push_panel_context = lambda respawn=True: inst.calls["push"].append(respawn)
    return inst, path, prev_path


def _dispatch(inst, value):
    from dark_army_menubar import app as A
    original = A.callAfter
    A.callAfter = lambda fn, *a: fn(*a)
    try:
        inst._on_panel_action("restore_preferences", value)
    finally:
        A.callAfter = original


def test_good_press_restarts_and_does_not_push(monkeypatch, tmp_path):
    inst, path, prev = _app(monkeypatch, tmp_path, _forty(), {"a": 1})
    _dispatch(inst, {"stamp": SR.facts(path, prev)["stamp"]})
    assert inst.calls["restart"] == 1 and inst.calls["push"] == []
    name, props = inst._daemon.a.events[0]
    assert name == "settings_restore_pressed"
    assert props["outcome"] == "restored"
    assert all(isinstance(v, (str, int)) for v in props.values())


def test_changed_stamp_does_not_restart_and_pushes_once(monkeypatch, tmp_path):
    inst, path, prev = _app(monkeypatch, tmp_path, _forty(), {"a": 1})
    before = path.read_bytes()
    _dispatch(inst, {"stamp": "stale"})
    assert inst.calls["restart"] == 0 and inst.calls["push"] == [False]
    assert inst._settings_restore_note
    assert path.read_bytes() == before


def test_busy_press_touches_no_file(monkeypatch, tmp_path):
    inst, path, prev = _app(monkeypatch, tmp_path, _forty(), {"a": 1})
    inst._restarting = True
    before = path.read_bytes()
    _dispatch(inst, {"stamp": SR.facts(path, prev)["stamp"]})
    assert inst.calls["restart"] == 0
    assert inst._daemon.a.events[0][1]["outcome"] == "refused_busy"
    assert path.read_bytes() == before and not _asides(tmp_path)


def test_the_verb_is_on_no_door():
    from dark_army_menubar.app import BobCompanionApp
    assert "restore_preferences" in BobCompanionApp.PANEL_ACTIONS
    for table in (ApiServer.LAN_ACTIONS, ApiServer.REMOTE_ACTIONS,
                  ApiServer.BOARD_ACTIONS, PHONE_PREFERENCES):
        assert "restore_preferences" not in table
    assert len(PROPOSABLE) == 6
    assert "restore" not in json.dumps(PROPOSABLE, default=str).lower()
    for sub in ("host/dark_army_daemon", "ios"):
        for f in (ROOT / sub).rglob("*"):
            if f.suffix in (".py", ".swift") and f.is_file():
                assert "restore_preferences" not in f.read_text(errors="ignore"), f


@pytest.mark.parametrize("reason", ["shrank", "unreadable"])
def test_the_launch_notice_points_at_the_row(reason):
    from dark_army_menubar import app as A
    if not hasattr(A, "settings_shrink_body"):
        pytest.skip("card 124ed1a0's notice has not landed")
    finding = type("F", (), {"reason": reason, "prev_keys": 40,
                             "keys": 1, "dropped": 39})()
    body = A.settings_shrink_body(finding)
    assert SR.ROW_WORDS in body and "preferences.json.prev" not in body
