"""The launch check: settings much smaller than their last-good copy.

Card scenario: a restart came up with one setting where the last-good copy
holds 28. One notice, one warning, and the next launch in the same state says
nothing new (docs/backups.md, *The settings file's own copies*).
"""
import hashlib
import json
import re
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from dark_army_daemon import paths
from dark_army_menubar import app as app_mod
from dark_army_menubar import preferences
from dark_army_menubar.preferences import (SHRINK_WARN_KEYS, ShrinkFinding,
                                           check_shrink_at_launch,
                                           keys_dropped_bucket,
                                           remember_shrink_warned)


def _keys(n):
    return {f"setting_key_{i}": i for i in range(n)}


@pytest.fixture
def files(tmp_path):
    return (tmp_path / "preferences.json",
            tmp_path / "preferences.json.prev",
            tmp_path / "preferences-shrink-warned.json")


def _put(path, obj):
    path.write_text(json.dumps(obj))


def _check(files):
    live, prev, warned = files
    return check_shrink_at_launch(live, prev, warned)


def _app(notifier=None, daemon=None):
    a = app_mod.BobCompanionApp.__new__(app_mod.BobCompanionApp)
    a._notifier = notifier or MagicMock()
    a._daemon = daemon
    return a


class _Daemon:
    def __init__(self, raises=False):
        self.calls = []
        self.raises = raises

    def analytics(self):
        d = self

        class _A:
            def track(self, name, props):
                if d.raises:
                    raise RuntimeError("boom")
                d.calls.append((name, props))
        return _A()


def test_card_scenario_one_notice_and_the_memory(files, monkeypatch):
    live, prev, warned = files
    _put(prev, {**_keys(27), "notification_sound": True})
    _put(live, {"notification_sound": False})
    f = _check(files)
    assert f.reason == "shrank"
    assert (f.live_keys, f.prev_keys, f.dropped) == (1, 28, 27)
    assert f.already_warned is False
    notifier = MagicMock()
    notifier.post_notice.return_value = True
    monkeypatch.setattr(preferences, "PREFS_SHRINK_WARNED_PATH", warned)
    monkeypatch.setattr(
        preferences, "remember_shrink_warned",
        lambda finding: remember_shrink_warned(finding, warned))
    assert _app(notifier)._post_settings_shrink_notice(f) is True
    notifier.post_notice.assert_called_once()
    assert notifier.post_notice.call_args[0][0] == app_mod.SETTINGS_SHRINK_IDENT
    stored = json.loads(warned.read_text())
    assert stored["prev_sha256"] == hashlib.sha256(prev.read_bytes()).hexdigest()


def test_same_state_second_launch_is_quiet(files):
    live, prev, warned = files
    _put(prev, _keys(28))
    _put(live, {"a": 1})
    remember_shrink_warned(_check(files), warned)
    assert _check(files).already_warned is True


def test_same_state_after_a_later_save_adds_a_key(files):
    live, prev, warned = files
    _put(prev, _keys(28))
    _put(live, {"a": 1})
    remember_shrink_warned(_check(files), warned)
    _put(live, {"a": 1, "b": 2})
    assert _check(files).already_warned is True


def test_healthy_again_forgets_and_a_new_wipe_is_fresh(files):
    live, prev, warned = files
    _put(prev, _keys(28))
    _put(live, {"a": 1})
    remember_shrink_warned(_check(files), warned)
    _put(live, _keys(28))
    assert _check(files) is None
    assert not warned.exists()
    _put(live, {"a": 1})
    assert _check(files).already_warned is False


@pytest.mark.parametrize("extra,trips", [(0, False), (1, True)])
def test_boundary_is_the_shared_threshold(files, extra, trips):
    live, prev, _ = files
    full = _keys(20)
    _put(prev, full)
    kept = dict(list(full.items())[:20 - (SHRINK_WARN_KEYS + extra)])
    _put(live, kept)
    assert (_check(files) is not None) is trips


@pytest.mark.parametrize("content", [b"not json{{{", b"", b"\xff\xfe\x00bad",
                                     b"[1, 2]"])
def test_unreadable_live_file(files, content):
    live, prev, _ = files
    _put(prev, _keys(5))
    live.write_bytes(content)
    f = _check(files)
    assert f.reason == "unreadable" and f.live_keys == 0 and f.prev_keys == 5


def test_missing_live_file_is_a_shrink_to_zero(files):
    live, prev, _ = files
    _put(prev, _keys(10))
    f = _check(files)
    assert f.reason == "shrank" and f.live_keys == 0 and f.dropped == 10


def test_no_comparison_possible_writes_nothing(files):
    live, prev, warned = files
    _put(live, {"a": 1})
    assert _check(files) is None
    prev.write_text("{{{")
    assert _check(files) is None
    prev.write_text("[1]")
    assert _check(files) is None
    assert not warned.exists()


@pytest.mark.parametrize("memory", ["{", "[]", '{"prev_sha256": 5}', '{"x": 1}'])
def test_damaged_memory_reads_as_not_warned(files, memory):
    live, prev, warned = files
    _put(prev, _keys(28))
    _put(live, {"a": 1})
    warned.write_text(memory)
    assert _check(files).already_warned is False


@pytest.mark.parametrize("reason", ["shrank", "unreadable"])
def test_wording_has_counts_and_the_row_but_no_key_names(reason):
    f = ShrinkFinding(reason, 1, 28, 27, "ab" * 32, False)
    body = app_mod.settings_shrink_body(f)
    assert "28" in body and "Restore settings from the last-good copy" in body
    if reason == "shrank":
        assert "1 settings" in body
    assert "setting_key_" not in body
    assert "Dark Army" in app_mod.SETTINGS_SHRINK_TITLE


def test_analytics_event_once(files, monkeypatch):
    _, prev, warned = files
    monkeypatch.setattr(preferences, "PREFS_SHRINK_WARNED_PATH", warned)
    monkeypatch.setattr(
        preferences, "remember_shrink_warned",
        lambda finding: remember_shrink_warned(finding, warned))
    daemon = _Daemon()
    f = ShrinkFinding("shrank", 1, 28, 27, "cd" * 32, False)
    _app(daemon=daemon)._post_settings_shrink_notice(f)
    assert daemon.calls == [("preferences_shrink_warned", {
        "reason": "shrank", "keys_dropped": "20_plus", "posted": True})]


def test_a_raising_tracker_and_no_daemon_still_remember(files, monkeypatch):
    _, _, warned = files
    monkeypatch.setattr(
        preferences, "remember_shrink_warned",
        lambda finding: remember_shrink_warned(finding, warned))
    f = ShrinkFinding("shrank", 1, 28, 27, "cd" * 32, False)
    _app(daemon=_Daemon(raises=True))._post_settings_shrink_notice(f)
    assert warned.exists()
    warned.unlink()
    _app(daemon=None)._post_settings_shrink_notice(f)
    assert warned.exists()


def test_no_banner_possible_still_remembers(files, monkeypatch):
    _, _, warned = files
    monkeypatch.setattr(
        preferences, "remember_shrink_warned",
        lambda finding: remember_shrink_warned(finding, warned))
    notifier = MagicMock()
    notifier.post_notice.return_value = False
    daemon = _Daemon()
    f = ShrinkFinding("unreadable", 0, 9, 9, "ef" * 32, False)
    assert _app(notifier, daemon)._post_settings_shrink_notice(f) is False
    assert warned.exists()
    assert daemon.calls[0][1]["posted"] is False


@pytest.mark.parametrize("n,bucket", [(0, "under_4"), (3, "under_4"),
                                      (4, "4_9"), (9, "4_9"), (10, "10_19"),
                                      (19, "10_19"), (20, "20_plus"),
                                      (500, "20_plus")])
def test_keys_dropped_bucket(n, bucket):
    assert keys_dropped_bucket(n) == bucket


def test_memory_file_is_private():
    assert paths.PREFS_SHRINK_WARNED_PATH.name in paths._PRIVATE_FILES


def test_the_threshold_is_defined_once():
    root = Path(__file__).resolve().parents[1]
    hits = [p for d in ("dark_army_menubar", "dark_army_daemon")
            for p in (root / d).rglob("*.py")
            if re.search(r"^SHRINK_WARN_KEYS = ", p.read_text(), re.M)]
    assert len(hits) == 1
