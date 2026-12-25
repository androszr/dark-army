"""`preferences.json`: defaults filled in on read, and a write that changes
only the keys it names."""
import json
import pytest
from pathlib import Path
from dark_army_menubar.preferences import (
    load_preferences, save_preferences, DEFAULTS)


@pytest.fixture(name="prefs_file")
def _a_preferences_file_of_its_own(tmp_path):
    return tmp_path.joinpath("preferences.json")


def _on_disk(path):
    """The file as JSON, bypassing the reader and its defaults."""
    return json.loads(path.read_text(encoding="utf-8"))


def _read_back(path):
    return load_preferences(path)


def test_with_no_file_every_default_is_the_answer(prefs_file):
    assert load_preferences(prefs_file) == dict(DEFAULTS)


def test_load_merges_missing_keys_with_defaults(prefs_file):
    """A stored file need not carry every key, and one it does not know about is
    not thrown away — preferences are written by more than one version of the
    app."""
    prefs_file.write_text(json.dumps({"something_older": 7}))
    result = _read_back(prefs_file)
    assert result["something_older"] == 7
    for key, value in DEFAULTS.items():
        assert result[key] == value

def test_save_preserves_existing_keys(prefs_file):
    """Read-modify-write: saving one preference must not drop the others."""
    prefs_file.write_text(json.dumps({"notification_sound": True,
                                      "something_older": 7}))
    save_preferences(path=prefs_file, updates={"notification_sound": False})
    result = _on_disk(prefs_file)
    assert result["notification_sound"] is False
    assert result["something_older"] == 7

def test_save_creates_file_if_missing(prefs_file):
    save_preferences(path=prefs_file, updates={"notification_sound": False})
    result = _on_disk(prefs_file)
    assert result["notification_sound"] is False
    # And reading it back gives the stored value, not the default it overrode.
    assert load_preferences(prefs_file)["notification_sound"] is False


@pytest.mark.parametrize("stored", [0, 1, 7])
def test_a_number_stored_for_a_switch_comes_back_as_that_number(prefs_file, stored):
    """Older builds wrote on/off switches as 0 and 1. The reader hands the
    number back untouched, so callers test truthiness, never `is True`."""
    prefs_file.write_text(json.dumps({"notification_sound": stored}))
    read = load_preferences(prefs_file)["notification_sound"]
    assert type(read) is int and read == stored
    assert bool(read) is bool(stored)


def test_session_timeout_round_trips(tmp_path):
    """It used to live only in the simulator's config store, so with the sim
    disabled there was nothing to read the choice back from and it reverted to
    5 minutes on every launch."""
    path = tmp_path / "preferences.json"
    save_preferences(path, {"session_timeout": 1800})
    assert load_preferences(path)["session_timeout"] == 1800


def test_session_timeout_defaults_to_five_minutes(tmp_path):
    """No stored value must not become 0. It used to be absent from DEFAULTS
    entirely and `app.py` carried the 300 as a `prefs.get` fallback — the
    default of record living in the reader rather than in the defaults. Same
    number, one place, and the guard the old test wanted still holds."""
    loaded = load_preferences(tmp_path / "nope.json")
    assert loaded["session_timeout"] == 300
    assert DEFAULTS["session_timeout"] == 300


def test_dictation_shortcut_is_empty():
    assert DEFAULTS["dictation_shortcut"] == {}
    # Finishing means the tab goes; the report is read in the panel.
    assert DEFAULTS["board_close_terminal"] is True


def test_dictation_shortcut_survives_a_read_modify_write_alongside_an_unknown_key(
        prefs_file):
    """An older build that does not know `dictation_shortcut` must still write
    it back, and a key from a hypothetical newer build must survive too."""
    prefs_file.write_text(json.dumps({
        "dictation_shortcut": {"key_code": 2, "modifiers": 1048576, "label": "D"},
        "from_a_newer_build": True,
    }))
    save_preferences(path=prefs_file, updates={"notification_sound": False})
    stored = json.loads(prefs_file.read_text())
    assert stored["dictation_shortcut"] == {
        "key_code": 2, "modifiers": 1048576, "label": "D"}
    assert stored["from_a_newer_build"] is True
    assert stored["notification_sound"] is False
    loaded = _read_back(prefs_file)
    assert loaded["dictation_shortcut"] == stored["dictation_shortcut"]
    assert loaded["from_a_newer_build"] is True


def test_removed_keys_on_disk_are_kept_and_ignored(prefs_file):
    """A settings file written by today's Dark Army keeps working after the upgrade:
    load merges the stored keys without raising, save of a surviving key
    keeps them all, and none of them is in DEFAULTS."""
    removed = {
        "terminal_title": False,
        "tldr_hint": False,
        "work_report": False,
        "permission_broker": False,
        "panel_docked": True,
        "dock_summon": "click",
        "dock_ribbon_style": "dots",
        "dock_locked": True,
        "board_wrap_up": True,
        "board_queue": True,
        "card_prepare": False,
        "board_filing": False,
        "statusline": False,
        "launch_at_login": False,
    }
    prefs_file.write_text(json.dumps(removed))
    loaded = _read_back(prefs_file)
    for key, value in removed.items():
        assert loaded[key] == value
        assert key not in DEFAULTS
    save_preferences(path=prefs_file, updates={"notification_sound": False})
    stored = json.loads(prefs_file.read_text())
    for key, value in removed.items():
        assert stored[key] == value
    assert stored["notification_sound"] is False


def test_session_title_stays_in_defaults_so_a_stored_false_wins():
    """The ⋯ row is gone; the key is not. An upgrade must not start sending
    opening-prompt text off the machine behind somebody's back."""
    assert DEFAULTS["session_title"] is True


def test_a_stored_session_title_false_survives_load(prefs_file):
    prefs_file.write_text(json.dumps({"session_title": False}))
    assert load_preferences(prefs_file)["session_title"] is False


def test_board_close_terminal_defaults_on():
    """30 Aug 2026: finishing means the tab goes. Clearing alone left the tab
    open, and the program in it opened a fresh empty session that Dark Army listed as
    a sleeping ghost row."""
    assert DEFAULTS["board_close_terminal"] is True


def test_a_deliberate_close_terminal_off_is_never_overridden(prefs_file):
    """The whole flip discipline, as a test: only the toggle ever writes this
    key, so every stored value is a deliberate press and `load_preferences`
    must hand it back unchanged — no migration, no sentinel."""
    prefs_file.write_text(json.dumps({"board_close_terminal": False}))
    assert load_preferences(prefs_file)["board_close_terminal"] is False


def test_the_per_project_parallel_map_defaults_empty():
    """A project with no entry gets `board_parallel`, the shared default. An
    empty map is the state where every project does — never a missing key."""
    assert DEFAULTS["board_parallel_by_root"] == {}
    assert DEFAULTS["board_parallel"] == 1


def test_the_per_project_parallel_map_round_trips(prefs_file):
    """Read-modify-write, so setting one project's dial disturbs no sibling
    key — including the machine dial the map is an override of."""
    save_preferences(prefs_file,
                     {"board_parallel": 2, "notification_sound": False})
    save_preferences(updates={"board_parallel_by_root": {"/a/proj": 3}},
                     path=prefs_file)

    stored = json.loads(prefs_file.read_text())
    assert stored["board_parallel_by_root"] == {"/a/proj": 3}
    assert stored["board_parallel"] == 2
    assert stored["notification_sound"] is False
    assert load_preferences(prefs_file)["board_parallel_by_root"] == {
        "/a/proj": 3}


def test_a_file_holding_a_json_list_is_treated_as_empty(prefs_file):
    """Valid JSON that is not an object used to raise out of `update` and
    take the whole launch down with it."""
    prefs_file.write_text('["not", "a", "dict"]', encoding="utf-8")
    assert load_preferences(path=prefs_file) == DEFAULTS


def test_save_leaves_no_temp_sibling_behind(prefs_file):
    save_preferences(path=prefs_file, updates={"notification_sound": False})
    assert load_preferences(path=prefs_file)["notification_sound"] is False
    leftovers = [p for p in prefs_file.parent.iterdir()
                 if p.name != prefs_file.name]
    assert leftovers == []


def test_a_failed_save_keeps_the_old_file_and_cleans_up(prefs_file, monkeypatch):
    """Write-then-rename: with the rename taken away, the stored preferences
    survive untouched and no temp file accumulates."""
    import os as _os
    save_preferences(path=prefs_file, updates={"notification_sound": False})
    first_bytes = prefs_file.read_bytes()
    real_replace = _os.replace

    def _replace(src, dst):
        if str(dst) == str(prefs_file):
            raise OSError("gone")
        return real_replace(src, dst)

    monkeypatch.setattr(_os, "replace", _replace)
    with pytest.raises(OSError):
        save_preferences(path=prefs_file, updates={"notification_sound": True})
    assert load_preferences(path=prefs_file)["notification_sound"] is False
    prev = prefs_file.with_name(prefs_file.name + ".prev")
    assert prev.read_bytes() == first_bytes
    leftovers = [p for p in prefs_file.parent.iterdir()
                 if p.name not in (prefs_file.name, prev.name)]
    assert leftovers == []


def test_typed_reply_defaults_off():
    """The MVP switch: a default install replies exactly as it did before the
    key existed, and an older build ignores the key in `preferences.json`."""
    assert DEFAULTS["typed_reply"] is False


def test_agent_model_keys_default_to_empty_tables():
    assert DEFAULTS["agent_models"] == {}
    assert DEFAULTS["agent_models_by_root"] == {}
    assert DEFAULTS["agent_efforts"] == {}
    assert DEFAULTS["agent_efforts_by_root"] == {}


def test_agent_model_tables_survive_a_save_of_an_unrelated_key(prefs_file):
    """Additive and downgrade-safe: the read-modify-write keeps both maps
    when some other preference is written."""
    prefs_file.write_text(json.dumps({
        "agent_models": {"claude": {"planner": "sonnet"}},
        "agent_models_by_root": {"/tmp/p": {"grok": {"main": "grok-4.5"}}},
    }))
    save_preferences(path=prefs_file, updates={"notification_sound": False})
    result = _on_disk(prefs_file)
    assert result["agent_models"] == {"claude": {"planner": "sonnet"}}
    assert result["agent_models_by_root"] == {"/tmp/p": {"grok": {"main": "grok-4.5"}}}
    loaded = _read_back(prefs_file)
    assert loaded["agent_models"] == {"claude": {"planner": "sonnet"}}


def test_the_card_isolation_map_defaults_empty_and_an_older_file_loads(prefs_file):
    """Card isolation is on for every git project; only a project switched
    **off** is stored. A file written before the key existed loads with the
    empty map, and the map round-trips beside its siblings."""
    assert DEFAULTS["board_isolation_by_root"] == {}
    prefs_file.write_text(json.dumps({"board_parallel": 2}))
    assert load_preferences(prefs_file)["board_isolation_by_root"] == {}
    save_preferences(updates={"board_isolation_by_root": {"/a/proj": False}},
                     path=prefs_file)
    stored = json.loads(prefs_file.read_text())
    assert stored["board_isolation_by_root"] == {"/a/proj": False}
    assert stored["board_parallel"] == 2
    assert load_preferences(prefs_file)["board_isolation_by_root"] == {
        "/a/proj": False}


def test_cyber_cursor_defaults_on(prefs_file):
    assert DEFAULTS["cyber_cursor"] is True
    assert load_preferences(prefs_file)["cyber_cursor"] is True


def test_a_stored_false_cyber_cursor_survives_a_load(prefs_file):
    prefs_file.write_text(json.dumps({"cyber_cursor": False}), encoding="utf-8")
    assert load_preferences(prefs_file)["cyber_cursor"] is False


def test_board_launcher_defaults_to_empty_and_the_legacy_tick_stays_false(prefs_file):
    """`""` means "read `board_own_terminal`": an install that never chose, and
    an older build that only knows the tick, keep today's answer."""
    loaded = load_preferences(prefs_file)
    assert loaded["board_launcher"] == ""
    assert loaded["board_own_terminal"] is False
    assert DEFAULTS["board_launcher"] == ""
    assert DEFAULTS["board_own_terminal"] is False


def test_board_launcher_round_trips_beside_the_legacy_key(prefs_file):
    save_preferences(prefs_file, updates={"board_launcher": "terminal",
                                          "board_own_terminal": False})
    assert _on_disk(prefs_file) == {"board_launcher": "terminal",
                                    "board_own_terminal": False}
    assert load_preferences(prefs_file)["board_launcher"] == "terminal"


# --- the other Claude accounts (docs/launch-accounts.md) ---------------------


def test_launch_accounts_default_off_on_automatic_and_empty():
    assert DEFAULTS["launch_accounts_enabled"] is False
    assert DEFAULTS["launch_accounts"] == []
    assert DEFAULTS["launch_account_choice"] == "auto"


def test_a_hand_edited_account_list_is_cleaned_on_read(prefs_file, tmp_path):
    folder = tmp_path / "acct"
    prefs_file.write_text(json.dumps({
        "launch_accounts_enabled": "yes",          # not exactly True
        "launch_accounts": "not a list",
        "launch_account_choice": "deadbeef",       # a gone account
    }))
    got = _read_back(prefs_file)
    assert got["launch_accounts_enabled"] is False
    assert got["launch_accounts"] == []
    assert got["launch_account_choice"] == "main"
    prefs_file.write_text(json.dumps({
        "launch_accounts_enabled": True,
        "launch_accounts": [
            {"id": "a1b2c3d4", "label": "Work", "config_dir": str(folder),
             "managed": True},
            {"id": "bad", "label": "x", "config_dir": "/x"}],
        "launch_account_choice": "a1b2c3d4",
    }))
    got = _read_back(prefs_file)
    assert got["launch_accounts_enabled"] is True
    assert [a["id"] for a in got["launch_accounts"]] == ["a1b2c3d4"]
    assert got["launch_account_choice"] == "a1b2c3d4"


def test_the_agent_issues_map_defaults_to_empty_and_round_trips(prefs_file):
    assert DEFAULTS["agent_issues_by_root"] == {}
    save_preferences(updates={"agent_issues_by_root": {"/a/p": True}},
                     path=prefs_file)
    assert _read_back(prefs_file)["agent_issues_by_root"] == {"/a/p": True}


def test_the_repo_economy_switches_default_as_decided():
    """Learned command facts, the stuck-turn watch and unused-tool-server
    suggestions are on; the nudge, which sends a session a message, is off
    until a person turns it on."""
    assert DEFAULTS["repo_facts_enabled"] is True
    assert DEFAULTS["stuck_turn_enabled"] is True
    assert DEFAULTS["tool_suggestions_enabled"] is True
    assert DEFAULTS["stuck_nudge_enabled"] is False


def test_helper_account_choice_default_cleaning_and_a_gone_id(prefs_file, tmp_path):
    assert DEFAULTS["helper_account_choice"] == "main"
    folder = tmp_path / "acct"
    accounts = [{"id": "a1b2c3d4", "label": "Work", "config_dir": str(folder),
                 "managed": True}]
    for stored, want in (("auto", "main"), ("deadbeef", "main"), (7, "main"),
                         ("a1b2c3d4", "a1b2c3d4")):
        prefs_file.write_text(json.dumps({
            "launch_accounts": accounts, "helper_account_choice": stored}))
        assert _read_back(prefs_file)["helper_account_choice"] == want


def test_fast_track_is_off_by_default():
    assert DEFAULTS["fast_track"] is False


def test_the_chiefs_rebuild_switch_is_on_by_default():
    assert DEFAULTS["chief_rebuilds"] is True
