"""Lead Agents tabs are named "LA Alpha", and a cleared tab leaves no ghost row
(`plans/2026-12-21-lead-tabs-questions-holds-clears-titles.md`, items 4 and 5).

The person's word, 21 Dec 2026: tab titles start with the name, "LA Alpha:
<work>" or "LA Alpha" while idle; after Alpha's chat was cleared its old row
stayed and was relabelled Delta, so two rows read Delta.
"""

from __future__ import annotations

import time
from pathlib import Path

from dark_army_daemon import identity, mission, origin, terminal_title as tt
from dark_army_daemon.daemon import BobDaemon
from tests.test_chief_agent import _pool
from tests.test_mission_control import _row_named, checkout, daemon  # noqa: F401

REPO = Path(__file__).resolve().parents[2]
MISSION = origin.stamp("mission")


def _live(d, sid, pid):
    d._session_states[sid] = {"state": "idle", "last_event": 1e12, "pid": pid,
                              "origin": MISSION}


def _mission_rows(d):
    rows = []
    for bucket in d.detailed_snapshot().values():
        if isinstance(bucket, list):
            rows.extend(r for r in bucket if r.get("origin_by") == "mission")
    return rows


# --- the name -----------------------------------------------------------------


def test_row_name_wears_la_and_the_face():
    assert mission.row_name("", "", "Alpha") == "LA Alpha"
    assert mission.row_name("fix the map now please and more", "", "Alpha") \
        == "LA Alpha: fix the map now please"
    assert mission.row_name("x", "One two three four five six", "Delta") \
        == "LA Delta: One two three four five"


def test_row_name_without_a_lead_face_is_todays_name():
    assert mission.row_name("") == mission.READY_NAME
    assert mission.row_name("", "", "Gil") == mission.READY_NAME
    assert mission.row_name("fix the map", "", "Gil") == "[Lead]: fix the map"
    assert mission.row_name("fix the map") == "[Lead]: fix the map"


def test_is_ready_name_knows_the_idle_names_only():
    assert mission.is_ready_name("LA Alpha")
    assert mission.is_ready_name(mission.READY_NAME)
    assert not mission.is_ready_name("LA Alpha: x")
    assert not mission.is_ready_name("[Lead]: x")
    assert not mission.is_ready_name("LA Gil")
    assert not mission.is_ready_name("")


def test_an_idle_lead_row_reads_la_and_its_face():
    d = BobDaemon()
    _live(d, "s-m", 1)
    d._session_metrics["s-m"] = {"session_name": "Lead Agents"}
    row = _row_named(d, "s-m")
    assert row["nickname"] in identity.LEAD_FACES
    assert row["name"] == f"LA {row['nickname']}"


def test_a_support_tab_keeps_its_name():
    d = BobDaemon()
    assert d._mission_row_name("s", {"_category": "running"}, None) \
        == mission.READY_NAME


def test_a_cleared_tab_reads_as_used_only_while_it_has_a_request(daemon, monkeypatch):
    d, _ = daemon
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "sleeping"},
          names={"l1": "LA Bravo"})
    assert d._delegate_has_history("l1") is False
    d._agents_snapshot_cache = {"sleeping": [
        {"session_id": "l1", "name": "LA Bravo: fix the map", "last_text": ""}]}
    assert d._delegate_has_history("l1") is True
    d._agents_snapshot_cache = {"sleeping": [
        {"session_id": "l1", "name": mission.READY_NAME, "last_text": ""}]}
    assert d._delegate_has_history("l1") is False


def test_the_terminal_title_of_a_lead_row_is_its_name_alone():
    idle = {"nickname": "Alpha", "name": "LA Alpha", "origin_by": "mission"}
    work = {"nickname": "Alpha", "name": "LA Alpha: fix the map",
            "origin_by": "mission"}
    old = {"nickname": "Alpha", "name": "[Lead]: fix the map",
           "origin_by": "mission"}
    assert tt.title_for(idle) == "LA Alpha"
    assert tt.title_for(work) == "LA Alpha: fix the map"
    assert tt.title_for(old) == "Alp \u00b7 [Lead]: fix the map"
    other = {"nickname": "Gil", "name": "LA Alpha: x", "origin_by": ""}
    assert tt.title_for(other) == "Gil \u00b7 LA Alpha: x"


# --- the face follows the tab ---------------------------------------------------


def test_hand_over_gives_the_new_session_the_old_lead_face(tmp_path):
    store = identity.IdentityStore(tmp_path / "ids.json")
    store._sessions["old"] = "Bravo"
    assert store.hand_over("old", "new") is True
    assert store.assigned() == {"new": "Bravo"}
    # A staff face that is not a Lead face is not handed over.
    store._sessions["cast"] = "Vex"
    assert store.hand_over("cast", "new2") is False
    # A successor that already wears a Lead face keeps its own.
    store._sessions["a"] = "Alpha"
    store._sessions["b"] = "Charlie"
    assert store.hand_over("a", "b") is False
    assert store.assigned()["b"] == "Charlie"


def test_a_cleared_lead_tab_drops_its_old_row_and_keeps_its_face():
    d = BobDaemon()
    _live(d, "old", 5)
    old_face = _row_named(d, "old")["nickname"]
    d._forget_session("old", "ended")               # the SessionEnd of the /clear
    assert "old" in d._finished
    _live(d, "new", 5)                              # the successor, same process
    d._forget_cleared_predecessors("new", 5)
    assert "old" not in d._finished
    rows = _mission_rows(d)
    assert [r["session_id"] for r in rows] == ["new"]
    assert rows[0]["nickname"] == old_face
    assert rows[0]["name"] == f"LA {old_face}"


def test_the_successor_arriving_before_the_end_is_handled_too():
    d = BobDaemon()
    _live(d, "old", 5)
    face = _row_named(d, "old")["nickname"]
    _live(d, "new", 5)
    d._session_states["old"]["last_event_monotonic"] = time.monotonic()
    d._forget_cleared_predecessors("new", 5)
    assert "old" not in d._session_states and "old" not in d._finished
    rows = _mission_rows(d)
    assert [r["session_id"] for r in rows] == ["new"]
    assert rows[0]["nickname"] == face


def test_a_tombstone_on_another_pid_is_left_alone():
    d = BobDaemon()
    _live(d, "old", 5)
    _row_named(d, "old")
    d._forget_session("old", "ended")
    _live(d, "new", 6)
    d._forget_cleared_predecessors("new", 6)
    assert "old" in d._finished


def test_four_live_tabs_and_a_tombstone_never_share_a_face():
    d = BobDaemon()
    # An old, finished tab that once wore Alpha.
    _live(d, "ghost", 9)
    assert _row_named(d, "ghost")["nickname"] == "Alpha"
    d._forget_session("ghost", "ended")
    for n, sid in enumerate(("a", "b", "c", "d"), start=1):
        _live(d, sid, n)
    rows = _mission_rows(d)
    live = [r for r in rows if r["session_id"] in ("a", "b", "c", "d")]
    assert sorted(r["nickname"] for r in live) == sorted(identity.LEAD_FACES)
    ghost = [r for r in rows if r["session_id"] == "ghost"]
    for row in ghost:
        assert row["nickname"] not in identity.LEAD_FACES
    shown = [r["nickname"] for r in rows if r["nickname"] in identity.LEAD_FACES]
    assert len(shown) == len(set(shown))


# --- the Swift copies, pinned from the host ---------------------------------------


def _read(rel):
    return (REPO / rel).read_text()


def test_both_mission_tabs_copies_keep_a_la_title_verbatim():
    mac = _read("panel/Sources/BobPanel/MissionTabs.swift")
    phone = _read("ios/BobPhone/MissionTabs.swift")
    assert mac == phone
    assert mac.count('hasPrefix("LA ")') == 1


def test_both_dashboards_strip_the_la_name():
    for rel in ("panel/Sources/BobPanel/DashboardModels.swift",
                "ios/BobPhone/DashboardView.swift"):
        text = _read(rel)
        assert '"LA "' in text, rel


def test_the_map_names_a_lead_node_la_on_both_clients():
    for rel in ("panel/Sources/BobPanel/FleetMap.swift",
                "ios/BobPhone/FleetMap.swift"):
        assert _read(rel).count("func nodeName(") == 1, rel
    assert "FleetMap.nodeName(" in _read(
        "panel/Sources/BobPanel/FleetMapView.swift")
    assert "FleetMap.nodeName(" in _read("ios/BobPhone/FleetMapScreen.swift")
