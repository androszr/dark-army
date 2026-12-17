"""`dismiss_finished`: a person clears a finished agent off Fleet.

The daemon verb, the capability, the suppress stamp and both doors. House
style (`test_finished.py`): no clock faking, `time.time() - N` offsets.
"""

import json
import time

import pytest

from dark_army_daemon import analytics as analytics_mod
from dark_army_daemon import relay
from dark_army_daemon.api_server import ApiServer, SESSION_ACTIONS
from dark_army_daemon.daemon import (
    BobDaemon,
    DISMISS_EVICTED_REFUSAL,
    DISMISS_LIVE_REFUSAL,
    DISMISS_PROMPT_REFUSAL,
    FINISHED_IDLE_GRACE_SECONDS,
    FINISHED_RETENTION_SECONDS,
)
# The sealed-door case reuses the LAN suite's fixtures and helpers. Fixtures
# only take effect when they are names in this module, so they are imported
# (and the autouse ones apply here exactly as there).
from tests.test_lan_access import (  # noqa: F401  (fixtures used by name, by pytest)
    _home_post,
    _no_fleet_snapshot,
    _pair_plain,
    ledger,
    machine,
    ports,
    server,
    token_path,
)


def make_daemon():
    d = BobDaemon()
    d._schedule_agents_push = lambda: None
    return d


def _live(d, sid, *, state="idle", idle=0.0, pid=4242, project="proj"):
    d._session_states[sid] = {
        "state": state,
        "project": project,
        "pid": pid,
        "last_event": time.time() - idle,
        "last_event_monotonic": time.monotonic() - idle,
    }


def _row(d, sid):
    for stub in d._collect_agent_stubs():
        if stub.get("session_id") == sid:
            return stub
    return None


def _ended(d, sid="s1", reason="ended", idle=120.0):
    _live(d, sid, idle=idle)
    d._forget_session(sid, reason)


# 1-4: the capability

def test_a_tombstone_publishes_can_dismiss():
    d = make_daemon()
    _ended(d)
    assert _row(d, "s1")["can_dismiss"] is True


def test_a_live_quiet_promoted_row_is_not_dismissible():
    d = make_daemon()
    _live(d, "s1", idle=FINISHED_IDLE_GRACE_SECONDS + 60)
    row = _row(d, "s1")
    assert row is not None and row["can_dismiss"] is False


def test_an_evicted_tombstone_is_not_dismissible():
    d = make_daemon()
    _ended(d, reason="evicted")
    assert _row(d, "s1")["can_dismiss"] is False


@pytest.mark.parametrize("state", ["working", "sleeping", "waiting"])
def test_live_rows_are_not_dismissible(state):
    d = make_daemon()
    _live(d, "s1", state=state)
    row = _row(d, "s1")
    assert row is not None and row["can_dismiss"] is False


# 5-9: the verb

def test_dismiss_removes_the_row():
    d = make_daemon()
    _ended(d)
    assert d.dismiss_finished_session("s1") == (True, "dismissed")
    assert "s1" not in d._finished
    assert _row(d, "s1") is None


def test_a_session_that_came_back_is_refused_and_stays():
    d = make_daemon()
    _ended(d)
    _live(d, "s1")
    assert d.dismiss_finished_session("s1") == (False, DISMISS_LIVE_REFUSAL)
    assert "s1" in d._finished


def test_an_evicted_tombstone_is_refused():
    d = make_daemon()
    _ended(d, reason="evicted")
    assert d.dismiss_finished_session("s1") == (False, DISMISS_EVICTED_REFUSAL)
    assert "s1" in d._finished


def test_an_open_permission_prompt_refuses():
    d = make_daemon()
    _ended(d)
    d._permission_requests["r1"] = {"request_id": "r1", "session_id": "s1"}
    assert d.dismiss_finished_session("s1") == (False, DISMISS_PROMPT_REFUSAL)
    assert "s1" in d._finished


def test_unknown_or_already_dismissed_is_idempotent():
    d = make_daemon()
    assert d.dismiss_finished_session("nope") == (True, "already dismissed")
    _ended(d)
    d.dismiss_finished_session("s1")
    assert d.dismiss_finished_session("s1") == (True, "already dismissed")
    assert d._finished == {}


# 10-12: the suppress stamp

def test_the_same_run_reported_again_is_not_retombstoned():
    d = make_daemon()
    _ended(d, idle=300.0)
    finished_at = d._finished["s1"]["finished_at"]
    d.dismiss_finished_session("s1")
    d._record_finished("s1", {"last_event": finished_at}, "closed")
    assert "s1" not in d._finished
    d._record_finished("s1", {"last_event": finished_at + 5}, "closed")
    assert "s1" in d._finished


def test_a_codex_retire_after_a_dismiss_stays_gone():
    d = make_daemon()
    state = {"project": "p", "cwd": "/x", "pid": None, "state": "idle",
             "provider": "codex", "last_event": time.time() - 200}
    d._record_finished("codex:abc", dict(state), "ended")
    assert d.dismiss_finished_session("codex:abc")[0]
    d._record_finished("codex:abc", dict(state), "stopped")
    assert "codex:abc" not in d._finished


def test_prune_drops_dismissed_stamps_past_retention():
    d = make_daemon()
    d._dismissed_finished["old"] = (
        time.monotonic() - FINISHED_RETENTION_SECONDS - 5, 1.0)
    d._dismissed_finished["new"] = (time.monotonic(), 1.0)
    d._prune_finished()
    assert list(d._dismissed_finished) == ["new"]


# 13: the loopback door

def test_the_panel_door_answers_200_409_and_400():
    d = make_daemon()
    _ended(d)
    srv = ApiServer(d, port=0)
    status, _, body = srv._action({"action": "dismiss_finished", "session_id": "s1"})
    assert status == 200 and json.loads(body) == {"ok": True, "detail": "dismissed"}
    _ended(d, sid="s2", reason="evicted")
    status, _, body = srv._action({"action": "dismiss_finished", "session_id": "s2"})
    assert status == 409 and json.loads(body)["ok"] is False
    for bad in (None, "", "  ", 5, []):
        assert srv._action({"action": "dismiss_finished", "session_id": bad})[0] == 400


# 14: the sealed door, the success-criterion seam

@pytest.mark.asyncio
async def test_sealed_door_phone_dismiss_removes_the_row(server):
    srv, daemon, (_, lan_port) = server
    daemon.lan_access_enabled = True
    await srv.start_lan()
    paired = await _pair_plain(lan_port)
    _ended(daemon)
    assert _row(daemon, "s1") is not None
    status, out = await _home_post(lan_port, paired["key"], "action", {
        "action": "dismiss_finished", "session_id": "s1"}, 1)
    assert status == 200 and json.loads(out)["ok"] is True
    assert _row(daemon, "s1") is None
    # A bad id is a 400 on the same door, and a live one a 409.
    status, _ = await _home_post(lan_port, paired["key"], "action", {
        "action": "dismiss_finished", "session_id": ""}, 2)
    assert status == 400
    _live(daemon, "s2")
    daemon._finished["s2"] = {"finished_at": time.time(), "finished_mono": time.monotonic(),
                              "end_reason": "ended", "stub": {"session_id": "s2"}}
    status, _ = await _home_post(lan_port, paired["key"], "action", {
        "action": "dismiss_finished", "session_id": "s2"}, 3)
    assert status == 409


# 15: the tuples

def test_dismiss_finished_is_on_both_tuples_only():
    assert "dismiss_finished" in ApiServer.LAN_ACTIONS
    assert "dismiss_finished" in ApiServer.REMOTE_ACTIONS
    assert "dismiss_finished" not in SESSION_ACTIONS
    assert "dismiss_finished" not in ApiServer.BOT_NEVER_ACTIONS
    assert set(ApiServer.REMOTE_ACTIONS) <= set(ApiServer.LAN_ACTIONS)
    assert relay is not None


# 16: analytics

def test_a_dismiss_tracks_exactly_four_clean_properties_and_a_refusal_none(monkeypatch):
    d = make_daemon()
    sent = []

    class Tracker:
        def track(self, event, props=None, **kw):
            sent.append((event, props))

    monkeypatch.setattr(d, "analytics", lambda: Tracker())
    _ended(d, reason="no process", idle=190.0)
    _ended(d, sid="s2", reason="evicted")
    assert d.dismiss_finished_session("s2")[0] is False
    assert sent == []
    d.dismiss_finished_session("s1", via="phone")
    assert len(sent) == 1
    event, props = sent[0]
    assert event == "finished_row_dismissed"
    assert set(props) == {"provider", "end_reason", "via", "minutes_since_finish"}
    assert props["end_reason"] == "no_process" and props["via"] == "phone"
    assert props["minutes_since_finish"] >= 3
    assert analytics_mod.clean_props(props) == props
    d.dismiss_finished_session("s1")  # already dismissed: counts nothing
    assert len(sent) == 1
