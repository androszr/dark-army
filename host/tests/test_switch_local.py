"""A person's switch of a limited session to the local model
(plans/2026-12-19-limit-switch-to-local.md).

Seam: `test_account_handoff_daemon.py`'s real `BobDaemon` on a temp
`board.db` and `HANDOFFS_DIR`, a fake pty, `dispatch.spawn_local` and the
close stubbed. Nothing starts a process."""
import asyncio

import pytest

from dark_army_daemon import account_handoff as ah
from dark_army_daemon import analytics, dispatch, origin, paths
from tests.test_account_handoff_daemon import FakeTerm, World, _limit

TAG = "qwen3:8b"


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    type(w.pty).__len__ = lambda self: len(self.terms)
    # Neither account switch is on: the press is its own consent.
    w.d.account_handoff_enabled = False
    w.d.launch_accounts_enabled = False
    w.d._local_reading = {"up": True, "models": [{"name": TAG}]}
    yield w
    w.store.close()


def _flag(w, sid="old"):
    from tests.typing_seam import foreign_terminal
    vr = foreign_terminal(w.mp)
    w.mp.setattr(vr, "can_send_text", lambda pid, tty="": True)
    w.mp.setattr(vr, "can_close_terminal", lambda pid, tty="": True)
    w.d._event_log = None
    stub = {"session_id": sid, "pid": 4242, "_category": "waiting", "cwd": ""}
    out = w.d._enrich_agent_stubs([stub])
    rows = [r for b in out.values() for r in b if r.get("session_id") == sid]
    assert len(rows) == 1
    return rows[0]


def _new_sid(w):
    argv = w.spawned[0]["argv"]
    return argv[argv.index("--session-id") + 1]


def test_offer_flag_on_a_limited_hosted_card_run_with_both_switches_off(world):
    w = world
    w.run_card()
    _limit(w)
    row = _flag(w)
    assert row["can_switch_local"] is True
    assert TAG in row["switch_local_offer"]
    assert "Or carry on now" in row["switch_local_offer"]


def test_offer_flag_is_absent_where_the_switch_cannot_happen(world):
    w = world
    w.run_card()
    _limit(w)
    assert _flag(w).get("can_switch_local") is True
    # a non-limit card
    w.d._active_notifications["old"] = {"hook": "Stop", "message": "x"}
    assert not _flag(w).get("can_switch_local")
    _limit(w)
    # Ollama down
    w.d._local_reading = {"up": False, "models": []}
    assert not _flag(w).get("can_switch_local")
    w.d._local_reading = {"up": True, "models": [{"name": TAG}]}
    # dispatch off
    w.d.board_dispatch_enabled = False
    assert not _flag(w).get("can_switch_local")
    w.d.board_dispatch_enabled = True
    # an open permission prompt
    w.mp.setattr(w.d, "_prompts_by_session", lambda: {"old": {"id": "p"}})
    assert not _flag(w).get("can_switch_local")
    w.mp.undo()
    # already local
    w.d._session_metrics["old"] = {"local_model": TAG}
    assert not _flag(w).get("can_switch_local")


def test_offer_flag_is_absent_for_mission_and_a_goal_pilot_and_a_move_in_flight(world):
    w = world
    w.run_card(kind="goal")
    _limit(w)
    refusal, _tag, _kind = w.d._switch_local_facts("old")
    assert refusal == ah.LOCAL_REFUSALS["kind"]
    # Mission Control
    w2 = w.d
    w2._board_state = {"cards": []}
    w2._mission = {"handle": "h1", "root": str(w.root), "session_id": "old"}
    refusal, _tag, _kind = w2._switch_local_facts("old")
    assert refusal == ah.LOCAL_REFUSALS["kind"]
    # a hand-off already in flight
    w2._mission = {}
    w.run_card(sid="old")
    ep = ah.Episode(sid="other", kind="card", mode="rate_limit", lineage="x",
                    to_id="a", to_label="a", from_id="main", from_label="Main",
                    pct=None, opened_at=0.0, state=ah.LAUNCHING)
    w2._handoff_policy().open(ep)
    refusal, _tag, _kind = w2._switch_local_facts("old")
    assert refusal == ah.LOCAL_REFUSALS["busy"]


@pytest.mark.asyncio
async def test_card_switch_spawns_local_rebinds_and_closes_the_old_terminal(world):
    w = world
    card = w.run_card(model="sonnet")
    _limit(w)
    ok, words = await w.d.switch_to_local("old")
    assert ok and TAG in words
    # owns from the instant the verb returns, before the task runs
    assert w.d._handoff_policy().owns("old")
    await w.flush()
    assert len(w.spawned) == 1
    argv = w.spawned[0]["argv"]
    assert argv[:2] == ["/usr/bin/env", "ANTHROPIC_BASE_URL=http://127.0.0.1:11434"]
    new_sid = _new_sid(w)
    assert argv[argv.index("--model") + 1] == TAG
    assert not any(a.startswith("CLAUDE_CONFIG_DIR=") for a in argv)
    assert "local model" in argv[-1] and TAG in argv[-1]
    assert argv.index("--session-id") > argv.index("/bin/claude")
    row = w.store.get(w.cid)
    assert row["session_id"] == new_sid
    assert row["run_account"] == ""
    assert row["model"] == card["model"]
    assert w.closed == [{"sid": "old", "by_person": False,
                         "check_stopped": False}]
    assert w.kinds() == ["session_switched_local"]
    detail = w.events[0][1]["detail"]
    assert detail["kind"] == "card" and detail["status"] == "composed_brief"
    assert not w.typed


@pytest.mark.asyncio
async def test_limit_resume_types_nothing_while_the_switch_owns_the_session(world):
    w = world
    w.run_card()
    _limit(w)
    ok, _ = await w.d.switch_to_local("old")
    assert ok
    snap = {"waiting": [w.row()]}
    w.d._decide_limit_resumes(snap)
    assert snap["waiting"][0]["limit_resume_at"] is None
    assert w.d._limit_resume_queue == []
    await w.flush()


@pytest.mark.asyncio
async def test_typing_before_the_bind_calls_the_switch_off_without_a_retry(world):
    w = world
    w.run_card()
    _limit(w)
    w.silent = False
    real = w._spawn

    async def spawn_then_type(root, argv, name, **kw):
        out = await real(root, argv, name, **kw)
        w.d._prompt_submits["old"] = 5
        return out

    w.mp.setattr(dispatch, "spawn_local", spawn_then_type)
    ok, _ = await w.d.switch_to_local("old")
    assert ok
    await w.flush()
    ep = w.d._handoff_policy().episode("old")
    assert ep.state == ah.GAVE_UP and ep.fail_reason == "person_typed"
    assert len(w.spawned) == 1
    assert w.pty.closed == ["h2"]
    assert w.kinds() == ["session_switch_local_failed"]
    assert w.events[0][1]["detail"]["reason"] == "person_typed"
    assert "Switch to the local model" in w.d._handoff_row_line(ep)


@pytest.mark.asyncio
async def test_ollama_vanishing_before_launch_is_local_down_and_spawns_nothing(world):
    w = world
    w.run_card()
    _limit(w)
    real = w.d._handoff_write_brief

    def brief_then_down(ep, card):
        out = real(ep, card)
        w.d._local_reading = {"up": False, "models": []}
        return out

    w.d._handoff_write_brief = brief_then_down
    ok, _ = await w.d.switch_to_local("old")
    assert ok
    await w.flush()
    assert w.spawned == []
    ep = w.d._handoff_policy().episode("old")
    assert ep.fail_reason == "local_down"
    assert w.events[0][1]["detail"]["reason"] == "local_down"


@pytest.mark.asyncio
async def test_an_adhoc_terminal_gets_the_local_model_flag_after_the_session_id(world):
    w = world
    w._session("old", origin.stamp("adhoc"))
    w.pty.add(FakeTerm("h1", "term", 4242, "old"))
    w.d._board_state = {"cards": []}
    _limit(w)
    ok, words = await w.d.switch_to_local("old")
    assert ok, words
    await w.flush()
    argv = w.spawned[0]["argv"]
    i = argv.index("/bin/claude")
    assert argv[i:i + 5] == ["/bin/claude", "--session-id", _new_sid(w),
                             "--model", TAG]
    assert "local model" in argv[-1]


@pytest.mark.asyncio
async def test_a_refusal_comes_back_in_words_and_opens_nothing(world):
    w = world
    w.run_card()
    ok, words = await w.d.switch_to_local("old")
    assert not ok and words == ah.LOCAL_REFUSALS["limit"]
    assert not w.d._handoff_policy().seen("old")


def test_diary_lines_map_with_only_the_enumerated_properties():
    ev, props = analytics.event_from_diary(
        "session_switched_local",
        {"detail": {"kind": "card", "status": "composed_brief",
                    "duration_seconds": 12, "secret": "x"}})
    assert ev == "session_switched_local"
    assert props == {"kind": "card", "status": "composed_brief",
                     "duration_seconds": 12}
    ev, props = analytics.event_from_diary(
        "session_switch_local_failed",
        {"detail": {"kind": "adhoc", "reason": "a sentence the person typed",
                    "step": "spawn"}})
    assert ev == "session_switch_local_failed"
    assert props["reason"] == "other"
    _, props = analytics.event_from_diary(
        "session_switch_local_failed",
        {"detail": {"kind": "card", "reason": "local_down", "step": "spawn"}})
    assert props["reason"] == "local_down"


class _StubDaemon:
    def __init__(self):
        self.calls = []

    async def switch_to_local(self, session_id):
        self.calls.append(session_id)
        return False, "nope"


def test_switch_local_is_on_both_doors_and_never_the_bot():
    from dark_army_daemon.api_server import ApiServer
    assert "switch_local" in ApiServer.LAN_ACTIONS
    assert "switch_local" in ApiServer.REMOTE_ACTIONS
    assert "switch_local" in ApiServer.BOT_NEVER_ACTIONS
    assert set(ApiServer.REMOTE_ACTIONS) <= set(ApiServer.LAN_ACTIONS)


@pytest.mark.asyncio
async def test_the_loopback_press_needs_the_token_and_a_refusal_is_409():
    from dark_army_daemon import api_server
    daemon = _StubDaemon()
    server = api_server.ApiServer(daemon)
    server.token = "t"
    body = b'{"action": "switch_local", "session_id": "s1"}'
    bare = api_server._Request("POST", "/api/action", "", {}, body)
    assert server._switch_local_request(bare) is None
    assert daemon.calls == []
    ok = api_server._Request("POST", "/api/action", "", {"x-bob-token": "t"}, body)
    assert server._switch_local_request(ok) == "s1"
    status, _ctype, out = await server._switch_local("s1")
    assert status == 409 and b"nope" in out
    status, _c, _b = await server._lan_run("switch_local", {}, "dev")
    assert status == 400
    status, _c, _b = await server._lan_run("switch_local", {"session_id": "s2"}, "dev")
    assert status == 409 and daemon.calls == ["s1", "s2"]


# --- the model router as the target (plans/2026-12-20-model-router.md) -----------

RNAME = "deepseek/deepseek-chat"


def _router_on(w, models=(RNAME,), up=True):
    w.d.set_model_router(True, [])
    w.d._router_reading = ({"up": True, "needs_key": False, "listed": True,
                            "models": list(models)} if up
                           else {"up": False, "models": []})


def test_router_offer_names_the_router_model(world):
    w = world
    _router_on(w)
    w.run_card()
    _limit(w)
    row = _flag(w)
    assert row["can_switch_local"] is True
    assert RNAME in row["switch_local_offer"]
    assert "model router" in row["switch_local_offer"]
    assert TAG not in row["switch_local_offer"]


def test_router_down_falls_back_to_the_ollama_tag(world):
    w = world
    _router_on(w, up=False)
    w.run_card()
    _limit(w)
    row = _flag(w)
    assert TAG in row["switch_local_offer"]
    assert "model router" not in row["switch_local_offer"]


def test_neither_router_nor_ollama_means_no_offer_and_new_words(world):
    w = world
    _router_on(w, up=False)
    w.d._local_reading = {"up": False, "models": []}
    w.run_card()
    _limit(w)
    assert not _flag(w).get("can_switch_local")
    refusal, target, _kind = w.d._switch_local_facts("old")
    assert target == ""
    assert refusal == ah.LOCAL_REFUSALS["tag"]
    assert "model router" in refusal


def test_a_router_row_cannot_be_switched_again(world):
    w = world
    _router_on(w)
    w.run_card()
    _limit(w)
    w.d._session_metrics["old"] = {"router_model": RNAME}
    assert not _flag(w).get("can_switch_local")


@pytest.mark.asyncio
async def test_card_switch_to_the_router_spawns_with_the_router_lead(world):
    w = world
    card = w.run_card(model="sonnet")
    _router_on(w)
    _limit(w)
    ok, words = await w.d.switch_to_local("old")
    assert ok and RNAME in words and "model router" in words
    ep = w.d._handoff_policy().episode("old")
    assert ep.to_id == "router:" + RNAME and ep.mode == "local"
    await w.flush()
    argv = w.spawned[0]["argv"]
    assert argv[:2] == ["/usr/bin/env", "ANTHROPIC_BASE_URL=http://127.0.0.1:3456"]
    assert argv[argv.index("--model") + 1] == RNAME
    assert not any(a.startswith("CLAUDE_CONFIG_DIR=") for a in argv)
    assert "model router" in argv[-1] and RNAME in argv[-1]
    assert w.store.get(w.cid)["model"] == card["model"]
    assert "session_switched_local" in w.kinds()
    done = [f for k, f in w.events if k == "session_switched_local"][0]
    assert done["detail"]["backend"] == "router"
    assert "router_launch_started" in w.kinds()


@pytest.mark.asyncio
async def test_the_router_vanishing_before_launch_is_local_down(world):
    w = world
    w.run_card()
    _router_on(w)
    _limit(w)
    ok, _words = await w.d.switch_to_local("old")
    assert ok
    _router_on(w, up=False)
    await w.flush()
    assert w.spawned == []
    failed = [f for k, f in w.events if k == "session_switch_local_failed"]
    assert failed and failed[0]["detail"]["reason"] == "local_down"
    assert failed[0]["detail"]["backend"] == "router"


@pytest.mark.asyncio
async def test_a_router_switch_took_over_line_says_router(world):
    w = world
    w.run_card(model="sonnet")
    _router_on(w)
    _limit(w)
    ok, _words = await w.d.switch_to_local("old")
    assert ok
    await w.flush()
    lines = list(w.d._handoff_took().values())
    assert lines and all("through the model router" in x for x in lines)
    assert not any("local model" in x for x in lines)
    # the minted session is recognised as a router session by its id
    new_sid = list(w.d._handoff_took())[0]
    assert new_sid in w.d._router_sids


@pytest.mark.asyncio
async def test_a_failed_switch_stays_on_the_row_with_account_switches_off(world):
    w = world
    w.run_card()
    _router_on(w)
    _limit(w)
    ok, _words = await w.d.switch_to_local("old")
    assert ok
    _router_on(w, up=False)
    await w.flush()
    entry = {"session_id": "old", "provider": "claude", "kind": ""}
    snap = {"waiting": [entry]}
    w.d._decide_account_handoffs(snap)
    assert "stopped" in entry.get("handoff_line", "")
    entry2 = {"session_id": "old", "provider": "claude", "kind": ""}
    w.d._decide_account_handoffs({"waiting": [entry2]})
    assert "stopped" in entry2.get("handoff_line", "")
