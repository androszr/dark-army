"""The board as lines: default off, storage, the panel action, no daemon verb."""
import inspect
import json
from pathlib import Path

from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.daemon import PHONE_PREFERENCES
from dark_army_menubar.app import BobCompanionApp
from dark_army_menubar.preferences import DEFAULTS, load_preferences, save_preferences

ROOT = Path(__file__).resolve().parents[2]


def _action_app():
    from dark_army_menubar import app as A
    instance = object.__new__(A.BobCompanionApp)
    instance._settings = {}
    instance._daemon = None
    instance._push_panel_context = lambda: None
    return instance


def _dispatch(instance, name, value=None):
    from dark_army_menubar import app as A
    original = A.callAfter
    A.callAfter = lambda fn, *a: fn(*a)
    try:
        instance._on_panel_action(name, value)
    finally:
        A.callAfter = original


class _RecordingPanel:
    available = True
    executable_path = None

    def __init__(self):
        self.contexts = []

    def set_context(self, **fields):
        self.contexts.append(fields)
        return True

    def alive(self):
        return True


def test_default_is_off_and_matches_the_load_literal(tmp_path):
    assert DEFAULTS["board_compact"] is False
    source = inspect.getsource(BobCompanionApp.__init__)
    assert 'prefs.get("board_compact", False)' in source
    # A file without the key loads the same, its other keys kept.
    prefs = tmp_path / "preferences.json"
    prefs.write_text(json.dumps({"notification_sound": False}),
                     encoding="utf-8")
    loaded = load_preferences(prefs)
    assert loaded["board_compact"] is False
    assert loaded["notification_sound"] is False


def test_set_board_compact_writes_the_key_and_leaves_the_rest(tmp_path, monkeypatch):
    from dark_army_menubar import app as app_mod
    prefs = tmp_path / "preferences.json"
    prefs.write_text(json.dumps({
        "notification_sound": False,
        "board_parallel": 2,
    }), encoding="utf-8")
    instance = _action_app()

    class _Boom:
        def __getattr__(self, name):
            raise AssertionError(f"daemon.{name} should not be called")

    instance._daemon = _Boom()
    monkeypatch.setattr(
        app_mod, "save_preferences",
        lambda updates: save_preferences(path=prefs, updates=updates))
    _dispatch(instance, "set_board_compact", False)

    assert instance._settings["board_compact"] is False
    stored = json.loads(prefs.read_text(encoding="utf-8"))
    assert stored["board_compact"] is False
    assert stored["notification_sound"] is False
    assert stored["board_parallel"] == 2


def test_show_epics_is_saved_told_to_the_daemon_and_published(
        tmp_path, monkeypatch):
    from dark_army_menubar import app as app_mod
    prefs = tmp_path / "preferences.json"
    prefs.write_text(json.dumps({"notification_sound": False,
                                 "board_epics": True}), encoding="utf-8")

    class _Daemon:
        board_epics_enabled = True
        board_show_epics = True

        def _publish_board(self):
            return "publish"

    scheduled = []
    instance = _action_app()
    instance._daemon = _Daemon()
    instance._loop = object()
    monkeypatch.setattr(app_mod.asyncio, "run_coroutine_threadsafe",
                        lambda coro, loop: scheduled.append((coro, loop)))
    monkeypatch.setattr(
        app_mod, "save_preferences",
        lambda updates: save_preferences(path=prefs, updates=updates))
    _dispatch(instance, "set_board_show_epics", False)

    assert instance._settings == {"board_show_epics": False}
    stored = json.loads(prefs.read_text(encoding="utf-8"))
    assert stored["board_show_epics"] is False
    assert stored["board_epics"] is True
    assert stored["notification_sound"] is False
    assert instance._daemon.board_show_epics is False
    assert instance._daemon.board_epics_enabled is True
    assert scheduled == [("publish", instance._loop)]
    source = inspect.getsource(app_mod)
    assert '"board_show_epics": bool(prefs.get("board_show_epics", True))' in source
    assert 'self._settings.get("board_show_epics", True))' in source


def test_the_key_is_not_a_daemon_or_phone_thing():
    assert "set_board_compact" not in ApiServer.LAN_ACTIONS
    assert "set_board_compact" not in ApiServer.REMOTE_ACTIONS
    assert "set_board_compact" not in ApiServer.BOARD_ACTIONS
    assert "board_compact" not in PHONE_PREFERENCES
    daemon_dir = ROOT / "host" / "dark_army_daemon"
    for path in daemon_dir.rglob("*.py"):
        if path.name == "setting_asks.py":
            # The one exception: Lead Agents' closed list of six
            # proposable switches names the key as an *id*, never reads or
            # writes the preference (`setting_asks.PROPOSABLE`).
            continue
        assert "board_compact" not in path.read_text(encoding="utf-8"), path
    # The panel decodes the key and offers the switch.
    sources = ROOT / "panel" / "Sources" / "BobPanel"
    settings = (sources / "Settings.swift").read_text(encoding="utf-8")
    assert 'raw["board_compact"] as? Bool' in settings
    menu = (sources / "SettingsMenuModel.swift").read_text(encoding="utf-8")
    assert menu.count('"set_board_compact"') == 2
    search = (sources / "SettingsSearch.swift").read_text(encoding="utf-8")
    assert '"toggle:set_board_compact"' in search
    # One choice for the whole board: no per-row switch and no habit key.
    for path in sources.glob("*.swift"):
        assert "board_row_density_flips" not in path.read_text(encoding="utf-8"), path


def test_the_sort_is_saved_checked_and_published(tmp_path, monkeypatch):
    from dark_army_daemon.board import BoardStore
    from dark_army_daemon.daemon import BobDaemon
    from dark_army_daemon.daemon_board import BOARD_SORTS
    from dark_army_menubar import app as app_mod
    prefs = tmp_path / "preferences.json"
    prefs.write_text(json.dumps({}), encoding="utf-8")
    assert load_preferences(prefs)["board_sort"] == "score"
    assert load_preferences(prefs)["board_sort_turned"] is False

    daemon = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    daemon._board = store
    monkeypatch.setattr(daemon, "_claiming_session_ids", lambda: set())
    monkeypatch.setattr(daemon, "_publish_board", lambda: "publish")
    def queue(title, score):
        card, _ = store.create({"title": title, "project": "proj",
                                "root": str(tmp_path), "priority": score,
                                "column_name": "backlog"})
        store.update(card["id"], {"queue_state": "queued"}, bump=False)

    queue("beta", "10")
    queue("Alpha", "90")
    queue("gamma", "")

    instance = _action_app()
    instance._daemon = daemon
    instance._loop = object()
    monkeypatch.setattr(app_mod.asyncio, "run_coroutine_threadsafe",
                        lambda coro, loop: None)
    monkeypatch.setattr(
        app_mod, "save_preferences",
        lambda updates: save_preferences(path=prefs, updates=updates))

    def published():
        state = daemon._build_board_state()
        return (state["sort_by"], state["sort_turned"],
                [(c["title"], c.get("queue_place")) for c in state["cards"]])

    try:
        first = published()
        assert first[:2] == ("score", False)
        assert sorted(place for _, place in first[2]) == [1, 2, 3]
        # Every choice, ending on Score.
        for name in reversed(BOARD_SORTS):
            _dispatch(instance, "set_board_sort", name)
            _dispatch(instance, "set_board_sort_turned", name != "score")
            stored = load_preferences(prefs)
            assert (stored["board_sort"], stored["board_sort_turned"]) == (
                name, name != "score")
            # The cards and their places in the start line never move.
            assert published() == (name, name != "score", first[2])
        _dispatch(instance, "set_board_sort", "cost")
        assert load_preferences(prefs)["board_sort"] == "score"
        assert published()[0] == "score"
    finally:
        store.close()
    source = inspect.getsource(app_mod)
    assert 'prefs.get("board_sort", "score")' in source
    assert 'prefs.get("board_sort_turned", False)' in source
    assert 'self._settings.get("board_sort", "score")' in source
