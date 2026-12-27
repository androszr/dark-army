"""The one need-you number (`docs/session-state-contract.md`): the rule on the
table all three copies are held to, and where the number goes. The two Swift
copies read the same table in `test_phone_inbox.py`."""
import json
from pathlib import Path

import pytest

from dark_army_daemon import api_server, live_activity, needs_you
from dark_army_daemon.daemon import BobDaemon

CASES = json.loads((Path(__file__).parent / "fixtures" /
                    "needs_you_cases.json").read_text(encoding="utf-8"))


class _Relay:
    pass


def _show(d, picture, monkeypatch):
    """Put one picture where the daemon publishes from."""
    d._agents_snapshot_cache = picture["agents"]
    d._board_state = picture["board"]
    d._mission = picture["mission"]
    d._mission_tabs = picture["mission"]["tabs"]
    d._review_published = picture["review"]["runs"]
    for name, value in (
            ("_notification_snapshot", picture["notifications"]),
            ("_permission_snapshot", picture["permissions"]),
            ("setting_asks_snapshot", picture["setting_asks"]),
            ("_inbox_ack_records", picture["inbox"]["acks"]),
            ("_lead_tab_session_ids",
             {picture["mission"]["session_id"],
              *(t["session_id"] for t in picture["mission"]["tabs"])} - {""})):
        monkeypatch.setattr(d, name, lambda value=value: value)


def _strip(monkeypatch):
    from dark_army_menubar import app as A
    monkeypatch.setattr(A, "callAfter", lambda fn, *a: fn(*a))
    app = object.__new__(A.BobCompanionApp)
    app.badges = []
    app._panel = _Relay()
    app._panel.set_badge = app.badges.append
    app._animate_icon = lambda _timer: None
    return app


def test_every_surface_shows_the_tables_number(monkeypatch):
    d = BobDaemon()
    app = _strip(monkeypatch)
    d.add_observer(app)
    for case in CASES:
        name, want = case["name"], case["expected"]
        _show(d, case["picture"], monkeypatch)
        keys = [e["key"] for e in d._needs_you_reading()[1]]
        assert keys == want["keys"], name
        section = d.needs_you_snapshot()
        assert section == {"available": True, "count": want["count"],
                           "mac_only": want["mac_only"],
                           "projects": want["projects"]}, name
        assert sum(p["count"] for p in section["projects"]) == want["count"], name
        d._needs_you_tell()
        assert app._attention_count == want["count"], name
        assert app.badges[-1] == want["count"], name
        assert d._needs_you_count() == want["count"], name
        # A card alone never puts the Lock Screen card up; up, it says all.
        monkeypatch.setattr(d, "_activity_counts", lambda: {
            "working": 1, "idle": 0, "attention": 0, "subagents": 0})
        state = d._activity_fleet_state(case["picture"]["agents"])
        assert state["needs_you"] == want["count"], name
    assert not live_activity.is_up({"working": 0, "attention": 0, "idle": 3})


def test_a_quiet_lead_has_no_face_and_an_asking_one_has():
    for case in CASES:
        if "Lead" not in case["name"] or case["name"].startswith("a question"):
            continue
        picture = case["picture"]
        face = live_activity.fleet_face(
            picture["agents"], {}, staff={"l1", "l2"})
        assert (face is not None) == bool(case["expected"]["count"]), case["name"]


@pytest.mark.asyncio
async def test_a_burst_is_one_call_and_a_still_number_is_none(monkeypatch):
    import asyncio
    d = BobDaemon()
    told, sent = [], []

    class Seer:
        def on_needs_you_change(self, count):
            told.append(count)

    class Counter:
        def track(self, name, props):
            sent.append((name, props))

    d.add_observer(Seer())
    monkeypatch.setattr(d, "analytics", Counter)
    d._notify_observers("on_board_change", {})
    await asyncio.sleep(0)
    assert told == []           # nothing to count before the first agents push
    assert d.needs_you_snapshot() == {"available": False}
    by_name = {c["name"]: c["picture"] for c in CASES}
    for name in ("a check by hand", "a stopped agent", "nothing"):
        _show(d, by_name[name], monkeypatch)
        for method in ("on_agents_change", "on_notification_change",
                       "on_board_change"):
            d._notify_observers(method, {})
        await asyncio.sleep(0)
    assert told == [1, 0]
    assert [n for n, _ in sent] == ["needs_you_cleared"]
    assert sent[0][1]["peak"] == 1 and sent[0][1]["held_by"] == "both"
    # A fault serves no old number: the apps count their own lists, and the
    # menu bar gets the waiting agents. Over, the count is told again.
    _show(d, by_name["a check by hand"], monkeypatch)
    d._needs_you_tell()
    assert told == [1, 0, 1]
    with monkeypatch.context() as broken:
        broken.setattr(needs_you, "entries", lambda **_: 1 / 0)
        assert d.needs_you_snapshot() == {"available": False}
        d._needs_you_tell()
        assert told[3:] == [0]
    d._needs_you_tell()
    assert told[4:] == [1]


def test_the_section_rides_to_the_phone():
    assert "needs_you" in api_server._OMITTABLE_SECTIONS
    assert "needs_you" in api_server.phone_picture({"needs_you": {}, "spend": {}})
