# host/tests/test_account_setup.py
"""Preparing another Claude account's folder (`account_setup.py`,
`docs/launch-accounts.md`).

Every folder is under `tmp_path`; the main `settings.json` is a temp file
whose bytes are checked unchanged at the end of every case, and the Claude
CLI is a recorder — nothing here reaches the machine's own account."""

import json
import stat

import pytest

from dark_army_menubar import account_setup as acs
from dark_army_menubar import channel_install as ci
from dark_army_menubar import hooks, statusline

MAIN_BYTES = b'{"env": {"ANTHROPIC_API_KEY": "main-only"}, "theme": "dark"}\n'


@pytest.fixture
def env(tmp_path, monkeypatch):
    main_dir = tmp_path / "main-claude"
    main_dir.mkdir()
    main = main_dir / "settings.json"
    main.write_bytes(MAIN_BYTES)
    state = tmp_path / "state"
    state.mkdir()
    script = state / "statusline.py"
    monkeypatch.setattr(hooks, "CLAUDE_SETTINGS_PATH", main)
    monkeypatch.setattr(statusline, "CLAUDE_SETTINGS_PATH", main)
    monkeypatch.setattr(statusline, "STATUSLINE_SCRIPT_PATH", script)
    monkeypatch.setattr(statusline, "STATUSLINE_CHAIN_PATH", state / "chain")
    monkeypatch.setattr(statusline, "STATUSLINE_COMMAND", str(script))
    monkeypatch.setattr(statusline, "ensure_state_dir", lambda: state)
    monkeypatch.setattr(ci, "CHANNEL_SCRIPT", state / "channel.py")
    monkeypatch.setattr(ci, "STATE_DIR", state)
    monkeypatch.setattr(ci, "_interpreter", lambda: "/usr/bin/python3")
    calls = []

    def fake_claude(*args, config_dir=""):
        calls.append((args, config_dir))
        return True, ""

    monkeypatch.setattr(ci, "_claude", fake_claude)
    yield {"main": main, "tmp": tmp_path, "calls": calls, "state": state}
    assert main.read_bytes() == MAIN_BYTES, "the main settings were touched"
    assert not (state / "chain").exists(), "the main chain file was written"


def _folder(env, name="acct"):
    folder = env["tmp"] / name
    folder.mkdir()
    return folder


def _settings(folder):
    return json.loads((folder / "settings.json").read_text())


def test_refusal_names_the_main_folder_and_home(env, monkeypatch):
    assert "main account" in acs.refusal(str(env["main"].parent))
    assert acs.refusal("") == "choose a folder for the account"
    assert "home folder" in acs.refusal(str(acs.Path.home()))
    assert acs.refusal(str(env["tmp"] / "fine")) == ""


def test_status_reads_no_folder_and_not_set_up(env):
    assert acs.status(str(env["tmp"] / "missing")) == "no_folder"
    folder = _folder(env)
    assert acs.status(str(folder)) == "not_set_up"


def test_set_up_on_a_fresh_folder_reads_current(env):
    folder = _folder(env)
    ok, words = acs.set_up(str(folder))
    assert ok, words
    assert words == ""
    data = _settings(folder)
    assert data["statusLine"]["command"] == statusline.STATUSLINE_COMMAND
    assert hooks._hooks_dict_is_current(data["hooks"], hooks.HOOKS_CONFIG)
    assert acs.status(str(folder)) == "current"


def test_set_up_registers_the_channel_in_that_folder_only(env):
    folder = _folder(env)
    acs.set_up(str(folder))
    dirs = {config_dir for _args, config_dir in env["calls"]}
    assert dirs == {str(folder)}
    adds = [args for args, _ in env["calls"] if args[:2] == ("mcp", "add")]
    removes = [args for args, _ in env["calls"] if args[:2] == ("mcp", "remove")]
    assert len(adds) == len(ci.SERVER_NAMES)
    assert len(removes) == len(ci.SERVER_NAMES)
    # Remove-first: every remove precedes every add.
    kinds = [args[1] for args, _ in env["calls"]]
    assert kinds.index("add") > max(i for i, k in enumerate(kinds) if k == "remove")


def test_set_up_keeps_a_copy_and_the_persons_keys(env):
    folder = _folder(env)
    (folder / "settings.json").write_text(json.dumps({"model": "opus",
                                                      "permissions": {"x": 1}}))
    ok, _ = acs.set_up(str(folder))
    assert ok
    backups = list(folder.glob("settings.json.*.bak"))
    assert len(backups) == 1
    assert json.loads(backups[0].read_text()) == {"model": "opus",
                                                  "permissions": {"x": 1}}
    data = _settings(folder)
    assert data["model"] == "opus" and data["permissions"] == {"x": 1}


def test_set_up_leaves_a_foreign_status_line_and_says_so(env):
    folder = _folder(env)
    line = {"type": "command", "command": "my-own-line"}
    (folder / "settings.json").write_text(json.dumps({"statusLine": line}))
    ok, words = acs.set_up(str(folder))
    assert ok
    assert "status line of its own" in words
    assert _settings(folder)["statusLine"] == line
    assert acs.status(str(folder)) == "foreign_statusline"


def test_set_up_refuses_an_unreadable_settings_file(env):
    folder = _folder(env)
    (folder / "settings.json").write_text("{broken")
    ok, words = acs.set_up(str(folder))
    assert not ok and "could not be read" in words
    assert (folder / "settings.json").read_text() == "{broken"
    assert acs.status(str(folder)) == "unreadable"


def test_set_up_refuses_the_main_folder(env):
    ok, words = acs.set_up(str(env["main"].parent))
    assert not ok and "main account" in words


def test_set_up_refuses_a_missing_folder(env):
    ok, words = acs.set_up(str(env["tmp"] / "missing"))
    assert not ok and "not there" in words


def test_a_channel_failure_is_a_note_not_a_failure(env, monkeypatch):
    folder = _folder(env)
    monkeypatch.setattr(ci, "_claude", lambda *a, **k: (False, "boom"))
    ok, words = acs.set_up(str(folder))
    assert ok
    assert "session channel" in words


def test_a_hand_edited_folder_reads_stale(env):
    folder = _folder(env)
    acs.set_up(str(folder))
    data = _settings(folder)
    first = next(iter(data["hooks"]))
    data["hooks"].pop(first)
    (folder / "settings.json").write_text(json.dumps(data))
    assert acs.status(str(folder)) == "stale"


def test_take_down_removes_ours_and_keeps_the_persons(env):
    folder = _folder(env)
    (folder / "settings.json").write_text(json.dumps({"model": "opus"}))
    acs.set_up(str(folder))
    env["calls"].clear()
    ok, words = acs.take_down(str(folder))
    assert ok, words
    data = _settings(folder)
    assert data.get("model") == "opus"
    assert "statusLine" not in data
    assert not any(isinstance(g, list) and g for g in (data.get("hooks") or {}).values())
    assert folder.is_dir()
    assert {args[1] for args, _ in env["calls"]} == {"remove"}
    assert acs.status(str(folder)) == "not_set_up"


def test_take_down_on_a_vanished_folder_is_fine(env):
    ok, _ = acs.take_down(str(env["tmp"] / "gone"))
    assert ok


def test_create_folder_is_private_and_refuses_an_existing_one(env):
    path = env["tmp"] / "new-acct"
    ok, words = acs.create_folder(str(path))
    assert ok, words
    assert stat.S_IMODE(path.stat().st_mode) == 0o700
    ok, words = acs.create_folder(str(path))
    assert not ok and "already exists" in words


def test_backup_is_deduped_by_content(env):
    folder = _folder(env)
    target = folder / "settings.json"
    target.write_text("{}")
    first = acs.backup_settings(target)
    assert first
    assert acs.backup_settings(target) == ""
    assert acs.backup_settings(folder / "absent.json") == ""


def test_resync_repairs_a_stale_managed_folder_only(env):
    managed = _folder(env, "managed")
    unmanaged = _folder(env, "unmanaged")
    for folder in (managed, unmanaged):
        acs.set_up(str(folder))
        data = _settings(folder)
        data["hooks"].pop(next(iter(data["hooks"])))
        (folder / "settings.json").write_text(json.dumps(data))
    out = acs.resync([
        {"id": "a1", "managed": True, "config_dir": str(managed)},
        {"id": "b2", "managed": False, "config_dir": str(unmanaged)},
        {"id": "c3", "managed": True, "config_dir": str(env["tmp"] / "gone")},
    ])
    assert out == {"a1": "current"}
    assert acs.status(str(unmanaged)) == "stale"
    assert not (env["tmp"] / "gone").exists()


def test_resync_skips_the_channel_when_its_signature_holds(env):
    folder = _folder(env)
    acs.set_up(str(folder))
    env["calls"].clear()
    acs.resync([{"id": "a1", "managed": True, "config_dir": str(folder)}])
    assert env["calls"] == []


def test_status_words_cover_every_status():
    assert set(acs.STATUS_WORDS) == set(acs.STATUSES)


def _foreign_line_with_old_hooks(env, folder):
    line = {"type": "command", "command": "my-own-line"}
    (folder / "settings.json").write_text(json.dumps({"statusLine": line}))
    acs.set_up(str(folder))
    data = _settings(folder)
    data["hooks"].pop(next(iter(data["hooks"])))
    (folder / "settings.json").write_text(json.dumps(data))
    return line


def test_old_hooks_read_stale_even_with_a_status_line_of_its_own(env):
    """The hooks are judged apart from the status line, so a folder with its
    own line is still offered Repair when Dark Army's groups are out of date."""
    folder = _folder(env)
    _foreign_line_with_old_hooks(env, folder)
    assert acs.status(str(folder)) == "stale"


def test_resync_refreshes_hooks_and_leaves_the_persons_status_line(env):
    folder = _folder(env)
    line = _foreign_line_with_old_hooks(env, folder)
    out = acs.resync([{"id": "a1", "managed": True, "config_dir": str(folder)}])
    assert out == {"a1": "foreign_statusline"}
    data = _settings(folder)
    assert hooks._hooks_dict_is_current(data["hooks"], hooks.HOOKS_CONFIG)
    assert data["statusLine"] == line


def test_repair_refreshes_hooks_beside_a_status_line_of_its_own(env):
    folder = _folder(env)
    line = _foreign_line_with_old_hooks(env, folder)
    ok, words = acs.set_up(str(folder))
    assert ok and "status line of its own" in words
    assert acs.status(str(folder)) == "foreign_statusline"
    assert _settings(folder)["statusLine"] == line


# -- Remote Control and the phone notification ------------------------------

REMOTE, PUSH = "remoteControlAtStartup", "agentPushNotifEnabled"


def _managed(folder, **kw):
    return {"id": "aa11bb22", "label": "Work", "config_dir": str(folder),
            "managed": True, **kw}


def _write(folder, data):
    (folder / "settings.json").write_text(json.dumps(data))


def test_fill_defaults_fills_only_what_is_absent(env):
    folder = _folder(env)
    _write(folder, {"theme": "dark"})
    assert acs.fill_defaults(str(folder), _managed(folder)) is True
    assert _settings(folder) == {"theme": "dark", REMOTE: True, PUSH: True}


@pytest.mark.parametrize("stored", [False, True, None, "off"])
def test_fill_defaults_keeps_a_stored_value(env, stored):
    folder = _folder(env)
    _write(folder, {REMOTE: stored, PUSH: stored})
    before = (folder / "settings.json").read_bytes()
    assert acs.fill_defaults(str(folder), _managed(folder)) is False
    assert (folder / "settings.json").read_bytes() == before


def test_an_account_turned_off_gets_no_remote_control_setting(env):
    folder = _folder(env)
    _write(folder, {})
    acs.fill_defaults(str(folder), _managed(folder, remote_control=False))
    assert _settings(folder) == {PUSH: True}


def test_an_unreadable_settings_file_is_left_as_it_is(env):
    folder = _folder(env)
    (folder / "settings.json").write_text("{not json")
    assert acs.fill_defaults(str(folder), _managed(folder)) is False
    assert (folder / "settings.json").read_text() == "{not json"


def test_the_main_folder_is_never_filled(env):
    assert acs.fill_defaults(str(env["main"].parent), _managed("x")) is False
    # The fixture checks the main file's bytes.


def test_set_up_fills_both_and_honours_a_stored_off(env):
    folder = _folder(env)
    ok, words = acs.set_up(str(folder))
    assert ok, words
    assert _settings(folder)[REMOTE] is True and _settings(folder)[PUSH] is True
    off = _folder(env, "off")
    ok, words = acs.set_up(str(off), _managed(off, remote_control=False))
    assert ok, words
    assert REMOTE not in _settings(off) and _settings(off)[PUSH] is True


def test_resync_fills_a_current_folder_once(env):
    folder = _folder(env)
    acs.set_up(str(folder))
    data = _settings(folder)
    del data[REMOTE], data[PUSH]
    _write(folder, data)
    assert acs.resync([_managed(folder)]) == {"aa11bb22": "current"}
    assert _settings(folder)[REMOTE] is True and _settings(folder)[PUSH] is True
    path = folder / "settings.json"
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    acs.resync([_managed(folder)])
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


def test_resync_leaves_an_unmanaged_folder_alone(env):
    folder = _folder(env)
    _write(folder, {"theme": "dark"})
    acs.resync([_managed(folder, managed=False)])
    assert _settings(folder) == {"theme": "dark"}
