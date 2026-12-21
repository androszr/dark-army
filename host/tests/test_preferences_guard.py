"""save_preferences never wipes the settings file (docs/backups.md, *The settings file's own copies*)."""
import json
import logging
import os
import re
from pathlib import Path

import pytest

from dark_army_daemon import paths
from dark_army_menubar import preferences
from dark_army_menubar.preferences import save_preferences

TESTS = Path(__file__).resolve().parent


@pytest.fixture
def prefs(tmp_path):
    return tmp_path / "preferences.json"


@pytest.fixture(autouse=True)
def _no_reporter():
    preferences.set_guard_reporter(None)
    yield
    preferences.set_guard_reporter(None)


def _forty(prefs):
    data = {f"key_{i}": i for i in range(40)}
    prefs.write_text(json.dumps(data), encoding="utf-8")
    return data


def _corrupt_siblings(prefs):
    return sorted(prefs.parent.glob(prefs.name + ".corrupt-*"))


def test_a_save_keeps_every_key_plus_the_change(prefs):
    data = _forty(prefs)
    assert save_preferences(path=prefs, updates={"notification_sound": False}) is True
    stored = json.loads(prefs.read_text(encoding="utf-8"))
    assert stored == {**data, "notification_sound": False}
    prev = prefs.with_name(prefs.name + ".prev")
    assert json.loads(prev.read_text(encoding="utf-8")) == data
    assert prev.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("raw", [b"not json{{{", b"", b"\xff\xfe\x00bad", b"[1, 2]"])
def test_a_save_is_refused_on_a_file_it_cannot_read(prefs, raw, caplog):
    prefs.write_bytes(raw)
    with caplog.at_level(logging.WARNING, logger="dark-army.menubar"):
        assert save_preferences(path=prefs, updates={"a": 1}) is False
    assert prefs.read_bytes() == raw
    copies = _corrupt_siblings(prefs)
    assert len(copies) == 1
    assert copies[0].read_bytes() == raw
    assert copies[0].stat().st_mode & 0o777 == 0o600
    assert any("refused to save" in r.getMessage() for r in caplog.records)
    assert save_preferences(path=prefs, updates={"a": 2}) is False
    assert len(_corrupt_siblings(prefs)) == 1


def test_an_unreadable_file_is_refused_and_left_alone(prefs, monkeypatch):
    prefs.write_text('{"a": 1}', encoding="utf-8")
    before = prefs.read_bytes()

    def _boom(self):
        raise PermissionError("no")

    monkeypatch.setattr(Path, "read_bytes", _boom)
    assert save_preferences(path=prefs, updates={"b": 2}) is False
    monkeypatch.undo()
    assert prefs.read_bytes() == before
    assert _corrupt_siblings(prefs) == []


def test_a_missing_file_writes_the_update_and_no_prev(prefs):
    assert save_preferences(path=prefs, updates={"a": 1}) is True
    assert json.loads(prefs.read_text(encoding="utf-8")) == {"a": 1}
    assert not prefs.with_name(prefs.name + ".prev").exists()


def test_a_big_shrink_warns_and_keeps_the_good_copy(prefs, caplog):
    data = _forty(prefs)
    save_preferences(path=prefs, updates={})
    prefs.write_text(json.dumps({"notification_sound": False}), encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="dark-army.menubar"):
        assert save_preferences(path=prefs, updates={"x": 1}) is True
    assert any("last-good copy" in r.getMessage() for r in caplog.records)
    prev = prefs.with_name(prefs.name + ".prev")
    assert json.loads(prev.read_text(encoding="utf-8")) == data
    assert json.loads(prefs.read_text(encoding="utf-8")) == {
        "notification_sound": False, "x": 1}


def test_a_small_shrink_is_silent_and_moves_prev_forward(prefs, caplog):
    _forty(prefs)
    save_preferences(path=prefs, updates={})
    smaller = {f"key_{i}": i for i in range(37)}
    prefs.write_text(json.dumps(smaller), encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="dark-army.menubar"):
        save_preferences(path=prefs, updates={})
    assert not caplog.records
    prev = prefs.with_name(prefs.name + ".prev")
    assert json.loads(prev.read_text(encoding="utf-8")) == smaller


def test_the_pytest_guard_refuses_the_real_state_folder():
    real = paths.real_state_dirs()[0] / "preferences.json"
    before = real.stat().st_mtime_ns if real.exists() else None
    with pytest.raises(RuntimeError):
        save_preferences(path=real, updates={"a": 1})
    after = real.stat().st_mtime_ns if real.exists() else None
    assert before == after


def test_real_state_dirs_ignores_a_patched_home(monkeypatch, tmp_path):
    before = paths.real_state_dirs()
    monkeypatch.setenv("HOME", str(tmp_path))
    assert paths.real_state_dirs() == before
    assert all(tmp_path not in d.parents for d in before)


def test_the_reporter_hears_the_guards_and_cannot_break_a_save(prefs):
    seen = []
    preferences.set_guard_reporter(lambda g, n: seen.append((g, n)))
    prefs.write_text("not json", encoding="utf-8")
    save_preferences(path=prefs, updates={"a": 1})
    assert seen == [("refused_damaged", 0)]
    prefs.write_text(json.dumps({f"k{i}": i for i in range(10)}), encoding="utf-8")
    save_preferences(path=prefs, updates={})
    prefs.write_text(json.dumps({"k0": 0}), encoding="utf-8")
    save_preferences(path=prefs, updates={})
    assert seen[-1] == ("shrank", 9)

    def _raises(guard, dropped):
        raise ValueError("reporter broke")

    preferences.set_guard_reporter(_raises)
    assert save_preferences(path=prefs, updates={"b": 2}) is True


def test_no_test_writes_through_the_real_prefs_path():
    pattern = re.compile("PREFS_PATH" + r"\.(write_text|write_bytes|unlink|open)\(")
    hits = [p.name for p in TESTS.rglob("*.py") if pattern.search(p.read_text(encoding="utf-8"))]
    assert hits == []


def test_prev_is_a_private_file():
    assert "preferences.json.prev" in paths._PRIVATE_FILES
    assert paths.PREFS_PREV_PATH.name == "preferences.json.prev"
    assert os.path.dirname(paths.PREFS_PREV_PATH) == str(paths.STATE_DIR)


def test_one_incident_is_reported_once_however_many_saves_meet_it(prefs):
    seen = []
    preferences.set_guard_reporter(lambda g, n: seen.append((g, n)))
    _forty(prefs)
    save_preferences(path=prefs, updates={})
    prefs.write_text(json.dumps({"notification_sound": False}), encoding="utf-8")
    for i in range(5):
        save_preferences(path=prefs, updates={f"new_{i}": i})
    assert seen == [("shrank", 40)]
    prefs.write_text("not json", encoding="utf-8")
    for i in range(3):
        save_preferences(path=prefs, updates={"a": i})
    assert seen[1:] == [("refused_damaged", 0)]
    prefs.write_text("other damage", encoding="utf-8")
    save_preferences(path=prefs, updates={"a": 9})
    assert seen[2:] == [("refused_damaged", 0)]
