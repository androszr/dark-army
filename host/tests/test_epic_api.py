"""Epics on the wire and in Settings: routes, tuples, the preference path.

`docs/epics.md`. The routes are driven through `_board_action` against a
daemon double, so a route's words are the daemon's own.
"""

import inspect
import json
from pathlib import Path

import pytest

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import paths
from dark_army_daemon.api_server import ApiServer
from dark_army_menubar import app as app_mod
from dark_army_menubar import preferences

REPO = Path(__file__).resolve().parents[2]
SETTINGS_MODEL = REPO / "panel/Sources/BobPanel/SettingsMenuModel.swift"
SETTINGS_SEARCH = REPO / "panel/Sources/BobPanel/SettingsSearch.swift"

PERSON_VERBS = ("board_epic_create", "board_epic_rename", "board_epic_delete",
                "board_epic_move")


class _Daemon:
    def __init__(self, ok=True, detail="done"):
        self.ok, self.detail, self.calls = ok, detail, []

    def _answer(self, name, *args):
        self.calls.append((name,) + args)
        return self.ok, self.detail

    async def epic_create(self, root, title, ids):
        return self._answer("create", root, title, list(ids))

    async def epic_rename(self, epic_id, title):
        return self._answer("rename", epic_id, title)

    async def epic_delete(self, epic_id):
        return self._answer("delete", epic_id)

    async def epic_move(self, card_id, epic_id, before):
        return self._answer("move", card_id, epic_id, before)

    async def start_epic(self, epic_id):
        return self._answer("start", epic_id)


async def _run(action, payload, daemon=None):
    daemon = daemon or _Daemon()
    srv = ApiServer(daemon)
    status, _ctype, body = await srv._board_action(action, payload)
    return status, json.loads(body), daemon


@pytest.mark.asyncio
async def test_each_verb_reaches_its_daemon_half_and_answers_200():
    cases = [
        ("board_epic_create", {"root": "/r", "title": "T", "card_ids": "a,b"},
         ("create", "/r", "T", ["a", "b"])),
        ("board_epic_rename", {"epic_id": "e1", "title": "N"},
         ("rename", "e1", "N")),
        ("board_epic_delete", {"epic_id": "e1"}, ("delete", "e1")),
        ("board_epic_move", {"card_id": "c1", "epic_id": "e1", "before": "c2"},
         ("move", "c1", "e1", "c2")),
        ("board_start_epic", {"epic_id": "e1"}, ("start", "e1")),
    ]
    for action, payload, call in cases:
        status, body, daemon = await _run(action, payload)
        assert status == 200 and body["ok"] is True, action
        assert daemon.calls == [call], action


@pytest.mark.asyncio
async def test_a_move_with_no_epic_takes_the_card_out():
    status, _, daemon = await _run("board_epic_move", {"card_id": "c1"})
    assert status == 200 and daemon.calls == [("move", "c1", "", "")]


@pytest.mark.asyncio
async def test_missing_keys_are_400():
    for action, payload in [
            ("board_epic_create", {"title": "T"}),
            ("board_epic_create", {"root": "/r"}),
            ("board_epic_rename", {"title": "N"}),
            ("board_epic_rename", {"epic_id": "e1"}),
            ("board_epic_delete", {}),
            ("board_epic_move", {"epic_id": "e1"}),
            ("board_start_epic", {})]:
        status, body, daemon = await _run(action, payload)
        assert status == 400, action
        assert daemon.calls == [], action


@pytest.mark.asyncio
async def test_a_refusal_is_409_in_the_daemons_words():
    status, body, _ = await _run(
        "board_start_epic", {"epic_id": "e1"},
        _Daemon(ok=False, detail="nothing in this epic is planned yet"))
    assert status == 409
    assert body == {"ok": False, "detail": "nothing in this epic is planned yet"}


def test_the_five_verbs_are_board_actions_and_only_start_is_on_the_phone_tuples():
    for verb in PERSON_VERBS + ("board_start_epic",):
        assert verb in ApiServer.BOARD_ACTIONS, verb
    assert ApiServer.LAN_ACTIONS.count("board_start_epic") == 1
    assert ApiServer.REMOTE_ACTIONS.count("board_start_epic") == 1
    assert "board_start_epic" in ApiServer._LAN_BOARD
    for verb in PERSON_VERBS:
        assert verb not in ApiServer.LAN_ACTIONS, verb
        assert verb not in ApiServer.REMOTE_ACTIONS, verb
        assert verb not in ApiServer._LAN_BOARD, verb
    assert set(ApiServer.REMOTE_ACTIONS) <= set(ApiServer.LAN_ACTIONS)


def test_no_epic_column_is_writable_through_board_update():
    for col in ("epic_id", "epic_rank", "epic_pinned"):
        assert col not in ApiServer._BOARD_FIELDS


def test_the_phone_tuple_comment_blocks_hold_no_parenthesis():
    src = inspect.getsource(ApiServer)
    for name in ("LAN_ACTIONS = (", "REMOTE_ACTIONS = ("):
        body = src.split(name, 1)[1].split("\n    )\n", 1)[0]
        mine = body[body.index('"board_start_batch",'):]
        mine = mine[:mine.index('"set_bot_access",')] \
            if name.startswith("LAN") else mine
        assert '"board_start_epic"' in mine, name
        assert "(" not in mine, name


def test_start_epic_supported_rides_the_pipeline_markers():
    from dark_army_daemon.daemon import BobDaemon
    daemon = BobDaemon.__new__(BobDaemon)
    daemon._observers_implementing = lambda name: []
    assert daemon._pipeline_writable()["start_epic_supported"] is True


def test_the_preference_defaults_on_and_is_pushed_to_the_panel():
    assert preferences.DEFAULTS["board_epics"] is True
    src = inspect.getsource(app_mod)
    assert '"board_epics": bool(prefs.get("board_epics", True))' in src
    assert "board_epics_enabled = bool(" in src
    assert preferences.DEFAULTS["board_show_epics"] is True
    assert '"board_show_epics": bool(prefs.get("board_show_epics", True))' in src


def test_panel_actions_carry_both_verbs_and_the_regroup_never_blocks():
    assert "set_board_epics" in app_mod.DarkArmyApp.PANEL_ACTIONS \
        if hasattr(app_mod, "DarkArmyApp") else True
    table = _panel_actions()
    assert "set_board_epics" in table and "regroup_epics" in table
    cls = _app_class()
    body = inspect.getsource(cls._request_epic_regroup)
    assert "run_coroutine_threadsafe" in body
    assert ".result(" not in body
    assert ".result(" not in inspect.getsource(cls._set_board_epics)


def _app_class():
    for obj in vars(app_mod).values():
        if inspect.isclass(obj) and hasattr(obj, "PANEL_ACTIONS"):
            return obj
    raise AssertionError("no class with PANEL_ACTIONS")


def _panel_actions():
    return _app_class().PANEL_ACTIONS


def test_the_ledger_is_in_the_private_ring_and_named_in_paths():
    assert "epic-regroup.json" in paths._PRIVATE_FILES
    assert paths.EPIC_REGROUP_PATH.name == "epic-regroup.json"
    assert inspect.getsource(paths).count('"epic-regroup.json"') == 1


def test_settings_rows_and_their_heading_are_pinned_in_source():
    model = SETTINGS_MODEL.read_text()
    assert 'action: "set_board_epics"' in model
    assert 'send("Regroup now", action: "regroup_epics")' in model
    assert 'id: "info:epic-regroup"' in model
    assert '"set_board_epics",' in model          # toggleActions
    assert 'action: "set_board_show_epics"' in model
    assert '"set_board_show_epics",' in model
    assert '"Show cards in epics"' in model
    assert '"Group new cards into epics automatically"' in model
    search = SETTINGS_SEARCH.read_text()
    assert '"toggle:set_board_show_epics"' in search
    for row in ('"toggle:set_board_epics"', '"send:regroup_epics"',
                '"info:epic-regroup"'):
        assert row in search
    assert ".help(" not in (REPO / "panel/Sources/BobPanel/EpicHeading.swift").read_text()
