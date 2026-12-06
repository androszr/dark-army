"""Quiet projects and the Needs you number on the Dock.

A quiet project's agents chime nothing, post no banner and buzz no phone,
but still land in Needs you and still count — on the strip and on the panel's
Dock icon, whose number the menu bar pushes over the panel's stdin.
`docs/session-state-contract.md`, *Alerts*; `docs/panel-window-contract.md`,
*The panel is an ordinary window*.
"""
import inspect

import pytest

from dark_army_daemon import daemon as D
from dark_army_daemon import enrollment
from dark_army_daemon.daemon import BobDaemon
from dark_army_menubar import preferences


# --- the preference ----------------------------------------------------------


def test_the_quiet_map_defaults_to_empty():
    assert preferences.DEFAULTS["alerts_quiet_by_root"] == {}


def test_the_quiet_map_survives_a_save_and_a_load(tmp_path):
    prefs = tmp_path / "preferences.json"
    preferences.save_preferences(
        updates={"alerts_quiet_by_root": {"/a/p": True}}, path=prefs)
    assert preferences.load_preferences(prefs)["alerts_quiet_by_root"] == {
        "/a/p": True}


# --- the menu bar's handler and its startup feed -----------------------------


class _QuietDaemon:
    def __init__(self):
        self.switches = []
        self.fed = []

    def set_alerts_quiet_root(self, root, quiet):
        self.switches.append((root, quiet))

    def set_alerts_quiet_roots(self, mapping):
        self.fed.append(dict(mapping))


def _app(**state):
    from dark_army_menubar import app as A
    instance = object.__new__(A.BobCompanionApp)
    instance._settings = {}
    instance._daemon = None
    instance._loop = None
    instance._push_panel_context = lambda: None
    for key, value in state.items():
        setattr(instance, key, value)
    return instance


def test_the_panel_may_send_the_quiet_switch():
    from dark_army_menubar.app import BobCompanionApp
    assert "set_alerts_quiet_root" in BobCompanionApp.PANEL_ACTIONS


def test_switching_a_project_quiet_stores_saves_and_tells_the_daemon(monkeypatch):
    from dark_army_menubar import app as A
    saved = []
    monkeypatch.setattr(A, "save_preferences", lambda updates: saved.append(updates))
    daemon = _QuietDaemon()
    instance = _app(_daemon=daemon)

    A.BobCompanionApp.PANEL_ACTIONS["set_alerts_quiet_root"](
        instance, {"root": "/a/p", "quiet": "true"})
    assert instance._settings["alerts_quiet_by_root"] == {"/a/p": True}
    assert saved == [{"alerts_quiet_by_root": {"/a/p": True}}]
    assert daemon.switches == [("/a/p", True)]

    instance._set_alerts_quiet_root({"root": "/a/p", "quiet": "false"})
    assert instance._settings["alerts_quiet_by_root"] == {}
    assert saved[-1] == {"alerts_quiet_by_root": {}}
    assert daemon.switches[-1] == ("/a/p", False)

    # A real bool works too.
    instance._set_alerts_quiet_root({"root": "/b", "quiet": True})
    assert instance._settings["alerts_quiet_by_root"] == {"/b": True}


def test_an_unusable_quiet_switch_writes_nothing(monkeypatch):
    from dark_army_menubar import app as A
    saved = []
    monkeypatch.setattr(A, "save_preferences", lambda updates: saved.append(updates))
    daemon = _QuietDaemon()
    instance = _app(_daemon=daemon)
    for value in ("/a/p", None, {"quiet": "true"}, {"root": "  ", "quiet": "true"}):
        instance._set_alerts_quiet_root(value)
    assert saved == [] and daemon.switches == []


def test_a_stored_quiet_project_is_what_the_startup_feed_hands_over(monkeypatch):
    """The restart-survival property: the app stores, and its launch re-feeds
    what it stored through the daemon's own setter."""
    from dark_army_menubar import app as A
    monkeypatch.setattr(A, "save_preferences", lambda updates: None)
    daemon = _QuietDaemon()
    instance = _app(_daemon=daemon)
    instance._set_alerts_quiet_root({"root": "/a/p", "quiet": "true"})
    daemon.set_alerts_quiet_roots(instance._settings.get("alerts_quiet_by_root", {}))
    assert daemon.fed == [{"/a/p": True}]
    feed = inspect.getsource(A.BobCompanionApp._start_daemon_thread)
    assert "set_alerts_quiet_roots(" in feed
    assert 'self._settings.get("alerts_quiet_by_root", {})' in feed
    load = inspect.getsource(A.BobCompanionApp.__init__)
    assert '"alerts_quiet_by_root": (' in load


# --- the daemon's setters ----------------------------------------------------


def test_the_startup_feed_keeps_only_real_true_entries():
    daemon = BobDaemon()
    assert daemon.alerts_quiet_roots == frozenset()
    daemon.set_alerts_quiet_roots({"/a/p": True, "/b": "yes", "": True, "/c": 1})
    assert daemon.alerts_quiet_roots == frozenset({"/a/p"})
    daemon.set_alerts_quiet_roots("not a dict")
    assert daemon.alerts_quiet_roots == frozenset()


def test_one_switch_adds_and_removes_by_replacement():
    daemon = BobDaemon()
    daemon.set_alerts_quiet_root("/a/p", True)
    first = daemon.alerts_quiet_roots
    assert first == frozenset({"/a/p"})
    daemon.set_alerts_quiet_root("/b/q", True)
    assert daemon.alerts_quiet_roots == frozenset({"/a/p", "/b/q"})
    assert first == frozenset({"/a/p"})            # never mutated in place
    daemon.set_alerts_quiet_root("/a/p", False)
    assert daemon.alerts_quiet_roots == frozenset({"/b/q"})
    daemon.set_alerts_quiet_root("", True)
    assert daemon.alerts_quiet_roots == frozenset({"/b/q"})


# --- which sessions are quiet ------------------------------------------------


@pytest.fixture
def placed(monkeypatch):
    """Two enrolled projects, `/a/p` (quiet) and `/b/q` (not)."""
    def root_enrolled(cwd):
        for root in ("/a/p", "/b/q"):
            if cwd == root or cwd.startswith(root + "/"):
                return root
        return ""
    monkeypatch.setattr(enrollment, "root_enrolled", root_enrolled)
    daemon = BobDaemon()
    daemon.set_alerts_quiet_roots({"/a/p": True})
    return daemon


def test_a_session_in_a_quiet_project_is_quiet_and_others_are_not(placed):
    out = {"waiting": [{"session_id": "s1", "cwd": "/a/p/sub"},
                       {"session_id": "s2", "cwd": "/b/q"}],
           "running": [{"session_id": "s3", "cwd": "/elsewhere"}],
           "sleeping": [{"session_id": "s4", "cwd": ""}],
           "counts": {"waiting": 2}}
    placed._session_place = lambda sid: ("", "")
    assert placed._quiet_session_ids(out) == {"s1"}


def test_an_unknown_folder_falls_towards_sound(placed):
    """No cwd anywhere, or a root no longer enrolled: not quiet."""
    placed._session_place = lambda sid: ("", "proj")
    assert placed._quiet_session_ids({"s1", "s2"}) == set()
    placed._session_place = lambda sid: ("/gone/p", "p")
    assert placed._quiet_session_ids(["s1"]) == set()


def test_a_bare_session_id_is_placed_through_the_session_place(placed):
    places = {"s1": ("/a/p", "p"), "s2": ("/b/q/x", "q")}
    placed._session_place = lambda sid: places.get(sid, ("", ""))
    assert placed._quiet_session_ids({"s1", "s2", "s9"}) == {"s1"}


def test_nothing_is_resolved_while_no_project_is_quiet(monkeypatch):
    daemon = BobDaemon()
    monkeypatch.setattr(enrollment, "root_enrolled",
                        lambda cwd: pytest.fail("no quiet project, no lookup"))
    assert daemon._quiet_session_ids(
        {"waiting": [{"session_id": "s1", "cwd": "/a/p"}]}) == set()


def test_the_alert_block_hands_the_quiet_set_in_before_it_evaluates():
    source = inspect.getsource(BobDaemon._enrich_agent_stubs)
    at = source.index("policy.set_project_quiet(self._quiet_session_ids(out))")
    assert at < source.index("raised = policy.evaluate(")


# --- the chime ---------------------------------------------------------------


async def _chime(daemon, monkeypatch, sids):
    played = []
    monkeypatch.setattr(D, "_play_notification_sound", lambda: played.append(1))
    monkeypatch.setattr(D, "NOTIFICATION_SOUND_DEBOUNCE_SECONDS", 0)
    for sid in sids:
        daemon._active_notifications[sid] = {"session_id": sid, "message": "hi"}
        daemon._pending_sound_sessions.add(sid)
    daemon._schedule_notification_sound()
    await daemon._sound_task
    return played


@pytest.mark.asyncio
async def test_chime_a_quiet_projects_card_plays_nothing(placed, monkeypatch):
    placed._session_place = lambda sid: ("/a/p/sub", "p")
    played = await _chime(placed, monkeypatch, ["s1"])
    assert played == []
    assert "s1" in placed._active_notifications   # still in Needs you


@pytest.mark.asyncio
async def test_chime_a_card_from_a_project_that_is_not_quiet_plays_once(
        placed, monkeypatch):
    places = {"s1": ("/a/p", "p"), "s2": ("/b/q", "q")}
    placed._session_place = lambda sid: places[sid]
    played = await _chime(placed, monkeypatch, ["s1", "s2"])
    assert played == [1]


# --- the Dock badge hop ------------------------------------------------------


class _Panel:
    def __init__(self):
        self.badges = []

    def set_badge(self, count):
        self.badges.append(count)
        return True


def test_the_badge_follows_the_attention_count_on_the_main_thread(monkeypatch):
    from dark_army_menubar import app as A
    hops = []

    def call_after(fn, *args):
        hops.append(fn.__name__)
        fn(*args)

    monkeypatch.setattr(A, "callAfter", call_after)
    panel = _Panel()
    instance = _app(_panel=panel)
    instance._animate_icon = lambda _timer: None

    instance.on_activity_change(1, 0, 2, 0)
    instance.on_activity_change(1, 0, 2, 0)
    assert panel.badges == [2]
    assert "_badge_wake" in hops
    instance.on_activity_change(3, 1, 2, 0)        # other counts: no badge
    assert panel.badges == [2]
    instance.on_activity_change(1, 0, 0, 0)
    assert panel.badges == [2, 0]


def test_the_context_push_carries_the_badge():
    from dark_army_menubar import app as A
    source = inspect.getsource(A.BobCompanionApp._push_panel_context)
    assert 'dock_badge=int(getattr(self, "_attention_count", 0) or 0)' in source


def test_quiet_never_changes_a_count():
    """The quiet set is read at the two delivery gates only: nothing in the
    bucket or count path consults it."""
    for fn in (BobDaemon._activity_counts,):
        assert "alerts_quiet_roots" not in inspect.getsource(fn)
        assert "_quiet_session_ids" not in inspect.getsource(fn)


def test_the_quiet_switch_never_reaches_the_phone():
    assert "alerts_quiet_by_root" not in D.PHONE_PREFERENCES
