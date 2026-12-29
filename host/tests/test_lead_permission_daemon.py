"""The life of a Lead's permission, end to end with stubs
(`daemon_lead_permission.py`, `docs/chief-agent.md`)."""

from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import (chief, daemon_handoff_verbs as hv,
                              lead_permission as lp, paths)
from dark_army_daemon.daemon import BobDaemon
from tests.test_chief_agent import handed_before
from tests.test_mission_control import (  # noqa: F401 — fixtures
    checkout, daemon)


class World:
    def __init__(self, d, store, monkeypatch, tmp_path):
        self.d, self.store, self.tmp = d, store, tmp_path
        self.mp = monkeypatch
        self.tabs = {"main": ("lead-1", "pty-main"), "t2": ("lead-2", "pty-two")}
        self.events: list = []
        self.typed: list = []
        monkeypatch.setattr(paths, "CHIEF_LINES_PATH",
                            tmp_path / "chief-lines.json")
        monkeypatch.setattr(paths, "CHIEF_QUEUE_PATH",
                            tmp_path / "chief-queue.json")
        self.wire(d)
        (tmp_path / "proj" / "plans").mkdir(parents=True)

    def wire(self, d):
        mp = self.mp
        mp.setattr(d, "_is_chief_session", lambda sid: sid == "bob")
        mp.setattr(d, "_chief_session_id", lambda: "bob")
        mp.setattr(d, "_delegate_pool", lambda target: [
            {"tab": t, "session_id": sid, "label": "Alpha" if t == "main"
             else "Bravo"} for t, (sid, _h) in self.tabs.items()]
            if target == "mission" else [])
        mp.setattr(d, "mission_snapshot", lambda: {
            "session_id": "lead-1", "alive": True, "tabs": []})
        mp.setattr(d, "_delegate_tab_handle",
                   lambda tab: self.tabs.get(tab, ("", ""))[1])

        async def reply(sid, text):
            self.typed.append((sid, text))
            return True, ""

        mp.setattr(d, "reply_to_session", reply)
        mp.setattr(d, "_delegate_ready", lambda sid, addressed=False: True)
        mp.setattr(d, "_delegate_parked", lambda sid: False)
        mp.setattr(d, "_delegate_has_history", lambda sid: False)
        mp.setattr(d, "_delegate_queued", AsyncMock())
        mp.setattr(d, "dispatch_card", AsyncMock(return_value=(True, "starting")))
        mp.setattr(d, "track_event",
                   lambda e, p=None, **kw: self.events.append((e, p)))
        mp.setattr(d, "_log_event", lambda kind, **kw: None)
        mp.setattr(d, "_publish_board", AsyncMock())
        handed_before(d, {t: sid for t, (sid, _h) in self.tabs.items()})

    def card(self, title="One", **fields):
        card, detail = self.store.create({
            "title": title, "project": "bob", "root": str(self.tmp / "proj"),
            "prompt": "go", "tool": "claude", "column_name": "prep", **fields})
        assert card is not None, detail
        self.publish()
        return card["id"]

    def publish(self):
        self.d._board_state = {"cards": self.store.cards()}

    def plan(self, cid):
        path = self.tmp / "proj" / "plans" / f"{cid[:8]}.md"
        path.write_text(f"# a plan\n\n- **Card:** {cid}\n"
                        "- **Stages:** bc-implementer | bc-verifier\n")
        return str(path)

    async def hand(self, *cids, tab="main", message="plan and start it", **kw):
        ok, detail = await self.d.chief_delegate(
            "bob", "mission", message, tab=tab, cards=list(cids), **kw)
        return ok, detail

    def rows(self, sid="lead-1", words=""):
        self.d._agents_snapshot_cache = {"sleeping": [
            {"session_id": sid, "name": "Lead", "last_text": words}]}

    def report(self, sid="lead-1", words="The plan is being written.",
               now=None):
        """The Lead's turn ends on `words` and the Chief Agent takes it."""
        self.rows(sid, words)
        state = self.d._chief_state()
        now = now or state["delegations"][sid]["at"] + 60
        return self.d._chief_answers(state, now)

    async def press(self, action, cid, sid="lead-1", **args):
        ok, detail, _ = await self.d.handoff_action(
            sid, action, {"card_id": cid, **args})
        return ok, detail

    def grant(self, cid):
        return self.d._chief_state().get("grants", {}).get(cid)

    def ended(self):
        return [p["reason"] for e, p in self.events
                if e == "lead_permission_ended"]

    def lines(self):
        state = self.d._chief_state()
        return state["lines"] + state["held_notes"]


@pytest.fixture
def world(daemon, monkeypatch, tmp_path):
    d, store = daemon
    return World(d, store, monkeypatch, tmp_path)


# --- the fault itself ---------------------------------------------------------


@pytest.mark.asyncio
async def test_report_then_plan_then_start(world):
    cid = world.card()
    assert (await world.hand(cid))[0]
    world.report()
    assert not world.d._chief_state()["delegations"]
    ok, detail = await world.press("attach_plan", cid, path=world.plan(cid))
    assert ok, detail
    ok, detail = await world.press("start", cid)
    assert ok, detail
    world.d.dispatch_card.assert_awaited_with(cid)


@pytest.mark.asyncio
async def test_report_then_plan_after_a_silent_turn(world):
    cid = world.card()
    await world.hand(cid)
    state = world.d._chief_state()
    state["delegations"]["lead-1"].update(before="same", seen_working=True)
    world.rows(words="same")
    world.d._chief_answers(state, 1e12 - 1e11)
    state["delegations"].clear()
    assert (await world.press("attach_plan", cid, path=world.plan(cid)))[0]
    assert (await world.press("start", cid))[0]


@pytest.mark.asyncio
async def test_report_then_plan_after_seven_hours(world):
    cid = world.card()
    await world.hand(cid)
    state = world.d._chief_state()
    at = state["delegations"]["lead-1"]["at"]
    world.d._chief_answers(state, at + 7 * 3600)
    assert not state["delegations"]
    assert (await world.press("attach_plan", cid, path=world.plan(cid)))[0]
    assert (await world.press("start", cid))[0]


@pytest.mark.asyncio
async def test_report_then_plan_through_the_session_attach(world):
    cid = world.card()
    await world.hand(cid)
    world.report()
    got, detail = await world.d.attach_plan_by_session("lead-1", world.plan(cid))
    assert got is not None, detail


@pytest.mark.asyncio
async def test_restart_keeps_the_permission(world, monkeypatch, tmp_path):
    cid = world.card()
    await world.hand(cid)
    world.report()
    await world.d._chief_saves_done()
    second = BobDaemon(sessions_path=tmp_path / "s2.json")
    second.board_dispatch_enabled = True
    second._board = world.store
    world.d = second
    world.wire(second)
    second._chief_load_lines()
    world.publish()
    assert world.grant(cid)["terminal"] == "pty-main"
    assert (await world.press("attach_plan", cid, path=world.plan(cid)))[0]
    ok, detail = await world.press("start", cid)
    assert ok, detail


@pytest.mark.asyncio
async def test_restart_keeps_nothing_from_a_file_without_the_keys(world):
    paths.CHIEF_LINES_PATH.write_text('{"v": 1, "queued": {}}')
    world.d._chief_load_lines()
    assert world.d._chief_state()["grants"] == {}
    cid = world.card()
    ok, detail = await world.press("refine", cid)
    assert not ok and "you do not hold" in detail


@pytest.mark.asyncio
async def test_restart_keeps_the_end_of_a_take_back(world):
    cid = world.card()
    await world.hand(cid)
    await world.d.chief_delegate("bob", "mission", "leave it", tab="t2",
                                 cards=[], takes_back=[cid])
    await world.d._chief_saves_done()
    world.d._chief_state().pop("grants")
    world.d._chief_load_lines()
    assert world.grant(cid)["state"] == lp.TAKEN_BACK


# --- never wider ---------------------------------------------------------------


CARD_PRESSES = [a for a in hv.CARD_ACTIONS if a not in hv.DIRECT_ACTIONS]


@pytest.mark.asyncio
async def test_unhanded_refused_before_and_after_the_report(world):
    mine, other = world.card("Mine"), world.card("Other")
    await world.hand(mine)
    for _ in range(2):
        for action in CARD_PRESSES:
            ok, detail = await world.press(action, other)
            assert not ok and "you do not hold" in detail, action
        if world.d._chief_state()["delegations"]:
            world.report()


@pytest.mark.asyncio
async def test_unhanded_refused_for_done_and_review_follow(world):
    mine, other = world.card("Mine"), world.card("Other")
    await world.hand(mine)
    got, detail = await world.d.chief_done_card("lead-1", other, "built")
    assert got is None and "you do not hold" in detail
    got, detail = await world.d.chief_done_card("lead-1", mine, "built")
    assert got is not None, detail

    # Reopen: a held finished card until it is merged, and no card not held.
    def branch(cid, state=""):
        with world.store._lock, world.store._conn:
            world.store._conn.execute(
                "UPDATE cards SET column_name='done', worktree_branch='card/x',"
                " merge_state=? WHERE id=?", (state, cid))
        world.publish()

    words = {"persons_word": "reopen it", "change": "Bigger"}
    branch(other)
    ok, detail = await world.press("reopen", other, **words)
    assert not ok and "you do not hold" in detail, detail
    branch(mine, "merged")
    ok, detail = await world.press("reopen", mine, **words)
    assert not ok and detail == hv.REOPEN_MERGED_REFUSAL, detail
    assert "new card" in detail
    assert world.store.get(mine)["column_name"] == "done"
    branch(mine)
    ok, detail = await world.press("reopen", mine, **words)
    assert ok, detail
    assert world.store.get(mine)["column_name"] == "backlog"


@pytest.mark.asyncio
async def test_unhanded_refused_on_the_attach_rung(world):
    mine, other = world.card("Mine"), world.card("Other")
    await world.hand(mine)
    got, detail = await world.d.attach_plan_by_session(
        "lead-1", world.plan(other))
    assert got is None and "no Prep card" in detail


@pytest.mark.asyncio
async def test_unhanded_refused_tells_the_chief_once(world):
    mine, other = world.card("Mine"), world.card("Other")
    await world.hand(mine)
    ok, detail = await world.press("refine", other)
    assert "Dark Army has asked him." in detail
    await world.press("refine", other)
    asks = [ln for ln in world.lines() if "without holding it" in ln]
    assert len(asks) == 1 and asks[0].startswith("\u26a0 Lead Agents (Alpha)")
    assert world.grant(other) is None
    world.report()
    await world.hand(mine)
    await world.press("refine", other)
    # Said again after a new hand-off: two tellings, folded into one line.
    again, = [ln for ln in world.lines() if "without holding" in ln]
    assert chief.split_times(again)[1] == 2


@pytest.mark.asyncio
async def test_unhanded_refused_asks_nothing_for_a_tab_given_no_work(world):
    cid = world.card()
    ok, detail = await world.press("refine", cid)
    assert not ok and "asked him" not in detail
    assert world.lines() == []
    assert world.events[-1] == ("handoff_action_used", {
        "action": "refine", "outcome": "not_held", "via": "none"})


@pytest.mark.parametrize("action", ["deploy", "rebuild", "enroll", "unenroll",
                                    "setting", "delete_done", "hide_live"])
@pytest.mark.asyncio
async def test_no_card_verbs_are_refused_on_held_cards_alone(world, action):
    for n in range(lp.MAX_HELD_PER_TAB):
        world.d._permission_give(f"card{n}", "main", "pty-main", "Alpha",
                                 "listed")
    ok, detail = await world.press(action, "card0", root="/r",
                                   persons_word="do it")
    assert not ok and detail == lp.NO_LIVE_HANDOFF_WORDS


@pytest.mark.parametrize("action", ["deploy", "rebuild", "delete_done",
                                    "hide_live"])
@pytest.mark.asyncio
async def test_no_card_verbs_still_need_the_persons_word(world, action):
    cid = world.card()
    await world.hand(cid)
    ok, detail = await world.press(action, cid, root="/r")
    assert not ok and detail == (hv.REBUILD_WORD_REFUSAL
                                 if action == "rebuild" else hv.WORD_REFUSAL)


@pytest.mark.asyncio
async def test_no_card_verbs_or_cards_for_a_forged_entry(world):
    cid = world.card()
    for sid in ("bob", "support-tab", "card-session"):
        world.d._permission_give(cid, "main", "pty-main", "Alpha", "listed")
        ok, detail = await world.press("edit", cid, sid=sid, title="x")
        assert not ok and detail == hv.HANDOFF_REFUSAL


@pytest.mark.asyncio
async def test_unhanded_refused_after_a_milestone_for_another_card(world):
    mine, other = world.card("Mine"), world.card("Other")
    await world.d._delegate_send("bob", "lead-1", "mission", "a milestone",
                                 "Alpha", kind="milestone", card=mine)
    assert (await world.press("message", other, text="hi"))[1].startswith(
        "you do not hold")
    assert world.d._lead_may("lead-1", world.store.get(mine)) == (
        True, "milestone")


@pytest.mark.asyncio
async def test_a_milestone_into_a_hand_off_neither_widens_nor_ends_it(world):
    mine, other = world.card("Mine"), world.card("Other")
    await world.hand(mine)
    await world.d._delegate_send("bob", "lead-1", "mission", "a milestone",
                                 "Alpha", kind="milestone", card=other)
    record = world.d._chief_state()["delegations"]["lead-1"]
    assert record["kind"] == "handoff" and record["cards"] == [mine]
    assert not (await world.press("refine", other))[0]


# --- ends ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ends_at_once_when_taken_back(world):
    cid = world.card()
    await world.hand(cid)
    ok, detail = await world.hand(tab="main", message="stop",
                                  takes_back=[cid[:8]])
    assert ok and "Taken back" in detail
    ok, detail = await world.press("refine", cid)
    assert not ok and "took \u201cOne\u201d back" in detail
    assert world.ended() == ["taken_back"]


@pytest.mark.asyncio
async def test_ends_at_once_mid_turn_even_when_the_message_is_refused(world):
    cid = world.card()
    await world.hand(cid)
    ok, detail = await world.d.chief_delegate(
        "bob", "mission", "x" * 5000, tab="main", cards=[], takes_back=[cid])
    assert not ok and "too long" in detail and "Taken back" in detail
    assert not (await world.press("refine", cid))[0]


@pytest.mark.asyncio
async def test_ends_at_once_for_all_with_a_tab_and_tells_the_holder(world):
    a, b = world.card("A"), world.card("B")
    await world.hand(a, b)
    ok, detail = await world.hand(tab="t2", message="yours",
                                  takes_back=["all"])
    assert ok and "Nothing was held" in detail
    ok, _ = await world.hand(tab="main", message="stop", takes_back=["all"])
    assert world.grant(a)["state"] == world.grant(b)["state"] == lp.TAKEN_BACK


@pytest.mark.asyncio
async def test_ends_at_once_and_a_holder_elsewhere_gets_a_notice(world):
    cid = world.card()
    await world.hand(cid)
    queued: list = []
    world.mp.setattr(world.d, "_delegate_queue",
                     lambda *a, **kw: queued.append((a, kw)) or (True, ""))
    await world.hand(tab="t2", message="new plan", takes_back=[cid])
    (args, kw), = queued
    assert args[2] == "main" and kw["now"] and "took it back" in args[3]


@pytest.mark.asyncio
async def test_ends_at_once_when_cancelled(world):
    cid = world.card()
    await world.hand(cid)
    world.d._cancel_tell_lead("bob", cid, "One", "stop it")
    ok, detail = await world.press("refine", cid)
    assert not ok and "back from this tab" in detail


@pytest.mark.asyncio
async def test_ends_at_once_when_moved_to_another_lead(world):
    cid = world.card()
    await world.hand(cid)
    ok, detail = await world.hand(cid, tab="t2")
    assert "Bravo holds" in detail
    assert not (await world.press("refine", cid))[0]
    assert world.d._lead_may("lead-2", world.store.get(cid))[0]
    assert world.ended() == ["moved"]


@pytest.mark.asyncio
async def test_ends_at_once_when_the_start_switch_goes_off(world):
    cid = world.card()
    await world.hand(cid)
    world.d.board_dispatch_enabled = False
    await world.d.board_dispatch_changed()
    assert world.grant(cid) is None and world.ended() == ["switched_off"]
    assert not world.d._carries_chief_handoff("lead-1")
    ok, detail = await world.press("edit", cid, title="x")
    assert not ok and "may not start work" in detail
    ok, detail = await world.hand(cid, tab="main")
    assert "no card was handed over" in detail
    world.d.board_dispatch_enabled = True
    await world.d.board_dispatch_changed()
    world.d._chief_state()["delegations"].clear()
    assert not (await world.press("refine", cid))[0]


@pytest.mark.asyncio
async def test_ends_at_once_when_removed(world):
    cid = world.card(column_name="backlog")
    await world.hand(cid)
    ok, detail = await world.press("remove", cid)
    assert ok, detail
    assert world.grant(cid) is None and world.ended() == ["removed"]


@pytest.mark.asyncio
async def test_ends_at_once_when_the_store_has_lost_the_card(world):
    cid = world.card()
    await world.hand(cid)
    world.store.delete(cid)
    world.publish()
    await world.d._permission_sweep(world.d._chief_state(), 1000.0)
    assert world.grant(cid) is None and world.ended() == ["removed"]


@pytest.mark.asyncio
async def test_ends_at_once_when_done_with_no_branch_not_before_merge(world):
    cid = world.card()
    await world.hand(cid)
    world.report()
    world.store.update(cid, {"column_name": "done"})
    world.store.record_worktree(cid, str(world.tmp / "wt"), "card/x")
    world.publish()
    assert world.d._lead_may("lead-1", world.store.get(cid)) == (True, "handed")
    world.store.record_merge(cid, "merged")
    world.publish()
    assert world.d._lead_may("lead-1", world.store.get(cid))[1] == "finished"
    await world.d._permission_sweep(world.d._chief_state(), 1000.0)
    assert world.grant(cid) is None and world.ended() == ["finished"]


@pytest.mark.asyncio
async def test_ends_at_once_when_the_tab_is_closed_long_enough(world):
    cid = world.card()
    await world.hand(cid)
    world.d._pty = SimpleNamespace(connected=False)
    world.rows()
    state = world.d._chief_state()
    world.tabs.pop("main")
    await world.d._permission_sweep(state, 1000.0)
    assert world.grant(cid)                      # not connected: nothing ends
    world.d._pty.connected = True
    await world.d._permission_sweep(state, 2000.0)
    assert world.grant(cid)
    await world.d._permission_sweep(state, 2000.0 + chief.DELIVERY_WAIT_SECONDS)
    assert world.grant(cid) is None and world.ended() == ["tab_gone"]
    assert any("tab closed while it held" in ln for ln in world.lines())


# --- following the conversation -------------------------------------------------


@pytest.mark.asyncio
async def test_a_clear_keeps_the_permission(world):
    cid = world.card()
    await world.hand(cid)
    world.tabs["main"] = ("lead-after-clear", "pty-main")
    assert (await world.press("refine", cid, sid="lead-after-clear"))[1] \
        != lp.refusal("not_handed", "One", cid)
    assert world.d._lead_may("lead-after-clear", world.store.get(cid))[0]


@pytest.mark.asyncio
async def test_an_account_hand_off_moves_it_to_the_new_terminal(world):
    cid = world.card()
    await world.hand(cid)
    world.d._chief_state()["delegations"].clear()
    world.d._mission = {"handle": "pty-main"}
    world.mp.setattr(world.d, "_save_mission", lambda: None)
    world.tabs["main"] = ("new-sid", "pty-new")
    ok, _ = await world.d._handoff_bind(
        SimpleNamespace(kind="mission", new_sid="new-sid", sid="lead-1"),
        None, {"handle": "pty-new"})
    assert ok and world.grant(cid)["terminal"] == "pty-new"
    assert world.d._lead_may("new-sid", world.store.get(cid)) == (True, "handed")


@pytest.mark.asyncio
async def test_a_replaced_main_tab_keeps_what_it_held(world):
    cid = world.card()
    await world.hand(cid)
    world.d._permission_move("main", "pty-main", "pty-next", "next-sid")
    world.tabs["main"] = ("next-sid", "pty-next")
    world.d._chief_state()["delegations"].clear()
    assert world.d._lead_may("next-sid", world.store.get(cid)) == (True, "handed")


@pytest.mark.asyncio
async def test_a_closed_and_reopened_tab_inherits_nothing(world):
    cid = world.card()
    await world.hand(cid)
    world.tabs["main"] = ("fresh", "pty-fresh")
    assert world.d._lead_may("fresh", world.store.get(cid)) == (
        False, "not_handed")


# --- filed cards ---------------------------------------------------------------


def _file(world, sid="lead-1"):
    cid = world.card("Filed")
    world.d._permission_filed(sid, cid)
    return cid


@pytest.mark.asyncio
async def test_a_card_filed_in_the_turn_and_after_the_report_is_held(world):
    await world.hand(world.card())
    assert world.grant(_file(world))["how"] == "filed"
    world.report()
    assert world.grant(_file(world))


@pytest.mark.asyncio
async def test_no_filed_card_after_a_typed_prompt_or_six_hours(world):
    await world.hand(world.card())
    world.d._prompt_submits["lead-1"] = 1       # Dark Army's own line
    world.d._permission_typed("lead-1")
    assert world.grant(_file(world))
    world.d._prompt_submits["lead-1"] = 2       # the person's
    world.d._permission_typed("lead-1")
    assert world.grant(_file(world)) is None
    await world.hand(world.card("Two"))
    world.d._chief_state()["work"]["main"]["at"] -= chief.DELEGATION_TTL_SECONDS
    assert world.grant(_file(world)) is None


@pytest.mark.asyncio
async def test_the_add_card_call_needs_the_channels_secret(world):
    await world.hand(world.card())
    world.mp.setattr(world.d, "_board_request_session_fresh",
                     AsyncMock(return_value="lead-1"))
    world.d._channels[7] = {"secret": "s3", "cwd": str(world.tmp / "proj")}
    for secret, held in (("wrong", False), ("s3", True)):
        got = await world.d._handle_board_card_request(
            {"port": 7, "title": f"card {secret}", "notes": "n",
             "secret": secret})
        assert got["ok"], got
        cid = next(c["id"] for c in world.store.cards()
                   if c["title"] == f"card {secret}")
        assert (world.grant(cid) is not None) is held


# --- delivery ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_cards_wait_with_the_line_and_nothing_is_held_early(world):
    cid = world.card()
    world.mp.setattr(world.d, "_delegate_ready",
                     lambda sid, addressed=False: False)
    ok, detail = await world.hand(cid)
    assert ok and "Held once the message is typed" in detail
    (entry,) = world.d._chief_state()["queued"]["main"]
    assert entry["cards"] == [cid] and world.grant(cid) is None
    await world.d._chief_saves_done()
    assert chief.load_lines(paths.CHIEF_LINES_PATH)[
        "queued"]["main"][0]["cards"] == [cid]


@pytest.mark.asyncio
async def test_a_take_back_strips_a_waiting_line(world):
    cid = world.card()
    world.mp.setattr(world.d, "_delegate_ready",
                     lambda sid, addressed=False: False)
    await world.hand(cid)
    await world.hand(tab="t2", message="no", takes_back=[cid])
    assert world.d._chief_state()["queued"]["main"][0]["cards"] == []


@pytest.mark.asyncio
async def test_nothing_is_held_when_the_typing_fails(world):
    cid = world.card()
    world.mp.setattr(world.d, "reply_to_session",
                     AsyncMock(return_value=(False, "no")))
    assert not (await world.hand(cid))[0]
    assert world.grant(cid) is None
    assert not world.d._chief_state().get("work")


@pytest.mark.asyncio
async def test_a_missing_list_and_an_empty_one_stay_apart(world):
    cid = world.card()
    world.mp.setattr(world.d, "refine_card",
                     AsyncMock(return_value=(True, "refining")))
    await world.d.chief_delegate("bob", "mission", "go", tab="main")
    assert world.d._chief_state()["delegations"]["lead-1"]["cards"] is None
    ok, detail = await world.press("refine", cid)
    assert world.grant(cid)["how"] == "pressed"
    await world.hand(tab="t2", message="go")
    assert world.d._chief_state()["delegations"]["lead-2"]["cards"] == []
    assert not (await world.press("refine", cid, sid="lead-2"))[0]


@pytest.mark.asyncio
async def test_a_bad_list_sends_nothing_and_a_mention_is_said(world):
    cid, other = world.card("Mine"), world.card("Other")
    ok, detail = await world.hand("nonsense-id")
    assert not ok and world.typed == []
    ok, detail = await world.d.chief_delegate(
        "bob", "support", "go", cards=[cid])
    assert not ok and world.typed == []
    ok, detail = await world.hand(cid, message=f"not {other[:8]}")
    assert "Not handed over, only mentioned" in detail
    assert f"Cards handed to you: {cid[:8]}." in world.typed[-1][1]


@pytest.mark.asyncio
async def test_a_tab_that_holds_cards_is_cleared_and_keeps_them(world):
    """A new job starts afresh: the hand-off waits in the tab's own line, and
    what the tab holds is not dropped."""
    await world.hand(world.card())
    world.d._chief_state()["delegations"].clear()
    world.mp.setattr(world.d, "_delegate_has_history", lambda sid: True)
    handed_before(world.d, {"main": "lead-1"})
    world.tabs.pop("t2")
    held = world.d._permission_holds("main")
    assert held
    ok, detail = await world.d._delegate_hand_free(
        "bob", "mission",
        {"tab": "main", "session_id": "lead-1", "label": "Alpha"}, "more")
    assert ok and "cards stay with it" in detail
    assert world.d._chief_state()["queued"]["main"][0]["new_job"] is True
    assert world.d._permission_holds("main") == held


# --- questions -------------------------------------------------------------------


def _block(marker, words):
    return f"Done so far.\n\n{marker} {words}\n1. Yes (recommended)\n2. No"


@pytest.mark.asyncio
async def test_never_in_the_queue_a_renewal_after_a_refusal(world):
    other = world.card("Other")
    await world.hand(world.card())
    await world.press("refine", other)
    words = _block(chief.ASK_MARKER, "The hand-off lapsed. Renew it?")
    lines = world.report(words=words)
    assert not world.d._chief_state()["open_asks"]
    assert len([ln for ln in lines if chief.SETTLE_WORDS in ln]) == 1
    assert ("lead_question_settled", {"why": "permission"}) in world.events
    world.d._chief_state()["asked"].clear()
    assert world.d._chief_asks(world.d._chief_state()) == []


@pytest.mark.asyncio
async def test_never_in_the_queue_a_merge_question(world):
    await world.hand(world.card())
    lines = world.report(words=_block(chief.ASK_MARKER, "Merge it now?"))
    assert not world.d._chief_state()["open_asks"]
    assert any(chief.SETTLE_WORDS in ln for ln in lines)
    assert ("lead_question_settled", {"why": "merge"}) in world.events


@pytest.mark.asyncio
async def test_never_in_the_queue_a_settle_block(world):
    await world.hand(world.card())
    lines = world.report(words=_block(chief.SETTLE_MARKER, "Which goes first?"))
    assert not world.d._chief_state()["open_asks"]
    assert any(chief.SETTLE_WORDS in ln for ln in lines)
    assert ("lead_question_settled", {"why": "marked"}) in world.events


@pytest.mark.asyncio
async def test_never_in_the_queue_a_settle_block_the_person_typed_for(world):
    bold = f"**{chief.SETTLE_MARKER}**"
    world.rows(words=_block(bold, "Should Release 2 go first?"))
    lines = world.d._chief_asks(world.d._chief_state())
    assert len(lines) == 1 and chief.SETTLE_WORDS in lines[0]
    assert not world.d._chief_state()["open_asks"]
    world.rows(words=_block(bold, "May I delete the branch?"))
    world.d._chief_asks(world.d._chief_state())
    assert len(world.d._chief_state()["open_asks"]) == 1


@pytest.mark.parametrize("words,refuse", [
    ("The hand-off lapsed. Renew it and delete the branch?", True),
    ("The hand-off lapsed. Renew it?", False),
])
@pytest.mark.asyncio
async def test_the_persons_questions_still_enter_the_queue(world, words, refuse):
    other = world.card("Other")
    await world.hand(world.card())
    if refuse:
        await world.press("refine", other)
    world.report(words=_block(chief.ASK_MARKER, words))
    assert len(world.d._chief_state()["open_asks"]) == 1


# --- a direct Start ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_taken_back_card_starts_again_only_on_the_persons_word(world):
    cid = world.card(column_name="backlog")
    await world.hand(cid)
    await world.hand(tab="main", message="stop", takes_back=[cid])
    world.d._chief_state()["delegations"].clear()
    ok, detail = await world.press("start", cid)
    assert not ok and "back from this tab" in detail
    world.d._prompt_submits["lead-1"] = 9
    world.d._permission_typed("lead-1")
    ok, detail = await world.press("start", cid)
    assert ok, detail


# --- restarts, moved lines, an absent Chief Agent -----------------------------


def _restart(world, monkeypatch, tmp_path):
    second = BobDaemon(sessions_path=tmp_path / "s2.json")
    second.board_dispatch_enabled = True
    second._board = world.store
    world.d = second
    world.wire(second)
    second._chief_load_lines()
    world.publish()


@pytest.mark.asyncio
async def test_a_card_filed_after_a_restart_is_held(world, monkeypatch,
                                                    tmp_path):
    await world.hand(world.card())
    world.report()
    await world.d._chief_saves_done()
    _restart(world, monkeypatch, tmp_path)
    assert world.grant(_file(world))["how"] == "filed"


@pytest.mark.asyncio
async def test_restart_past_the_limit_still_refuses_a_taken_back_start(
        world, monkeypatch, tmp_path):
    cid = world.card(column_name="backlog")
    await world.hand(cid)
    world.d._permission_take_back(cid, "main")
    stopped_at = world.grant(cid)["at"]
    for n in range(95):                     # four tabs of 23 and one of 3
        world.d._grants()[f"other{n:02d}"] = {
            "tab": f"x{n // 23}", "terminal": "pty-x", "label": "Other",
            "at": stopped_at + 1 + n, "how": "listed", "state": lp.HELD,
            "typed": False}
    world.d._permission_take_back(world.card("Never held"), "main")
    assert len(world.d._grants()) == 97
    await world.d._chief_saves_done()
    _restart(world, monkeypatch, tmp_path)
    ok, detail = await world.press("start", cid)
    assert not ok and "back from this tab" in detail, detail
    world.d.dispatch_card.assert_not_awaited()


@pytest.mark.asyncio
async def test_the_cards_survive_a_rebalance(world):
    cid = world.card()
    ok, detail = world.d._delegate_queue(
        "bob", "mission", "main", "plan it", "Alpha", kind="handoff",
        cards=[cid])
    assert ok, detail
    line = world.d._chief_state()["queued"]["main"]
    line[0]["tied"] = False
    assert await world.d._delegate_rebalance(
        "bob", "mission", "main", line, "Alpha")
    assert world.grant(cid)["tab"] == "t2"
    assert world.d._chief_state()["delegations"]["lead-2"]["cards"] == [cid]


@pytest.mark.asyncio
async def test_the_cards_survive_a_re_route(world):
    cid = world.card()
    outcome = await world.d._delegate_reroute(
        "bob", "mission", "plan it", exclude_tab="main", cards=[cid])
    assert outcome == "rerouted"
    assert world.grant(cid)["tab"] == "t2"


@pytest.mark.asyncio
async def test_the_refusal_question_waits_for_an_absent_chief(world):
    mine, other = world.card("Mine"), world.card("Other")
    await world.hand(mine)
    world.report()
    sent = AsyncMock(return_value=True)
    world.mp.setattr(world.d, "_chief_deliver", sent)
    world.mp.setattr(world.d, "_chief_session_id", lambda: "")
    await world.press("refine", other)
    await world.d._chief_pass(1000.0)
    await world.d._chief_pass(1100.0)
    sent.assert_not_awaited()
    world.mp.setattr(world.d, "_chief_session_id", lambda: "bob")
    await world.d._chief_pass(1200.0)
    await world.d._chief_pass(1300.0)
    assert "without holding it" in sent.await_args_list[0].args[1]


@pytest.mark.asyncio
async def test_no_question_is_raised_for_a_taken_back_card(world):
    cid = world.card()
    await world.hand(cid)
    await world.hand(tab="main", message="stop", takes_back=[cid])
    ok, detail = await world.press("refine", cid)
    assert not ok and "asked him" not in detail
    assert not [ln for ln in world.lines() if "without holding" in ln]


@pytest.mark.parametrize("action,row", [
    ("delete_done", ""), ("hide_live", ""), ("setting", "custom:killSwitch")])
@pytest.mark.asyncio
async def test_a_clear_or_guarded_setting_needs_the_word_in_a_live_hand_off(
        world, action, row):
    world.mp.setattr(world.d, "_setting_inventory_entries", lambda: [
        {"id": "custom:killSwitch", "title": "Kill switch", "crumb": "",
         "kind": "custom", "section": "footer"}])
    cid = world.card()
    await world.hand(cid)
    ok, detail = await world.press(action, cid, root="/r", row=row)
    assert not ok and detail == hv.WORD_REFUSAL


# --- lines on their way ------------------------------------------------------


@pytest.mark.parametrize("off", [False, True])
@pytest.mark.asyncio
async def test_a_rebalanced_line_is_tracked_through_the_takers_clear(world, off):
    cid = world.card()
    world.d._delegate_queue("bob", "mission", "main", "plan it", "Alpha",
                            kind="handoff", cards=[cid])
    line = world.d._chief_state()["queued"]["main"]
    line[0]["tied"] = False
    world.mp.setattr(world.d, "_delegate_has_history", lambda sid: True)
    later: list = []
    world.mp.setattr(world.d, "_delegate_later",
                     lambda *a, **kw: later.append(kw["cards"]))

    async def clear(sid, still=None):
        if off:
            world.d.board_dispatch_enabled = False
            await world.d.board_dispatch_changed()
        else:
            await world.hand(tab="main", message="stop", takes_back=[cid])
        return True, ""

    world.mp.setattr(world.d, "wrap_up_session", clear)
    assert await world.d._delegate_rebalance(
        "bob", "mission", "main", line, "Alpha")
    assert later == [[]]
    assert not world.d._chief_state()["handing"]


@pytest.mark.asyncio
async def test_two_equal_lists_are_tracked_one_by_one(world):
    first, second = ["a"], ["a"]
    with world.d._delegate_carrying(first):
        with world.d._delegate_carrying(second):
            pass
        assert world.d._chief_state()["handing"][0] is first
    with world.d._delegate_carrying(first):
        outer = world.d._delegate_carrying(second)
        outer.__enter__()
    assert [x is second for x in world.d._chief_state()["handing"]] == [True]


@pytest.mark.asyncio
async def test_take_back_all_covers_what_is_still_on_its_way(world):
    queued, pending = world.card("Queued"), world.card("Pending")
    state = world.d._chief_state()
    await world.d.chief_delegate("bob", "mission", "go", tab="main")
    world.d._delegate_queue("bob", "mission", "main", "more", "Alpha",
                            kind="handoff", cards=[queued])
    state.setdefault("pending_meta", {})["main"] = {"cards": [pending]}
    ok, detail = await world.hand(tab="main", message="stop",
                                  takes_back=["all"])
    assert ok, detail
    assert state["pending_meta"]["main"]["cards"] == []
    assert all(e["cards"] in ([], None) for e in state["queued"]["main"])
    for cid in (queued, pending):
        assert world.grant(cid)["state"] == lp.TAKEN_BACK


@pytest.mark.asyncio
async def test_take_back_all_ends_a_turn_with_no_list(world):
    cid = world.card()
    await world.d.chief_delegate("bob", "mission", "go", tab="main")
    assert world.d._lead_may("lead-1", world.store.get(cid))[0]
    world.d._delegate_ready = lambda sid, addressed=False: False
    await world.hand(tab="main", message="stop", takes_back=["all"])
    assert not world.d._lead_may("lead-1", world.store.get(cid))[0]


@pytest.mark.asyncio
async def test_take_back_all_leaves_another_tabs_card_with_it(world):
    cid = world.card()
    await world.hand(cid, tab="t2")
    world.d._delegate_queue("bob", "mission", "main", "more", "Alpha",
                            kind="handoff", cards=[cid])
    await world.hand(tab="main", message="stop", takes_back=["all"])
    assert world.grant(cid)["tab"] == "t2"
    assert world.grant(cid)["state"] == lp.HELD


@pytest.mark.asyncio
async def test_an_older_waiting_hand_off_cannot_take_a_card_back(world):
    cid = world.card()
    state = world.d._chief_state()
    world.d._delegate_queue("bob", "mission", "main", "old", "Alpha",
                            kind="handoff", cards=[cid])
    state.setdefault("pending_meta", {})["x"] = {"cards": [cid]}
    flight = [cid]
    state.setdefault("handing", []).append(flight)
    await world.hand(cid, tab="t2")
    assert state["queued"]["main"][0]["cards"] == []
    assert state["pending_meta"]["x"]["cards"] == [] and flight == []
    assert world.grant(cid)["tab"] == "t2"


@pytest.mark.asyncio
async def test_a_waiting_hand_off_names_the_present_holder(world):
    cid = world.card()
    await world.hand(cid)
    world.mp.setattr(world.d, "_delegate_ready",
                     lambda sid, addressed=False: sid != "lead-2")
    ok, detail = await world.hand(cid, tab="t2")
    assert ok, detail
    assert "Bravo holds" not in detail and "Alpha holds: " not in detail
    assert "Held once the message is typed" in detail
    assert "(Alpha holds it until then)" in detail


@pytest.mark.asyncio
async def test_a_take_back_during_the_attach_stops_it(world):
    cid = world.card()
    await world.hand(cid)
    real = world.d._board_call

    async def call(verb, *args):
        if verb == "get":
            world.d._permission_take_back(cid, "main")
        return await real(verb, *args)

    world.mp.setattr(world.d, "_board_call", call)
    got, detail = await world.d.attach_plan_by_session(
        "lead-1", world.plan(cid))
    assert got is None and "taken it back" in detail
    assert not world.store.get(cid)["plan_path"]


@pytest.mark.asyncio
async def test_a_replaced_tab_moves_before_the_record_is_saved(world, checkout):
    cid = world.card()
    await world.hand(cid)
    d = world.d
    d._mission = {"handle": "pty-main", "brief_digest": "old"}
    world.mp.setattr(d, "_mission_terminal", lambda: SimpleNamespace(
        handle="pty-main", exited=False, root=str(checkout)))
    world.mp.setattr(d, "_current_brief_digest", lambda: "new")
    world.mp.setattr(d, "_adopt_named_mission_terminal", lambda: None)
    world.mp.setattr(d, "_pty", SimpleNamespace(
        connected=True, close=AsyncMock(return_value=True)))
    world.mp.setattr(d, "_spawn_mission_terminal", AsyncMock(return_value=(
        True, "", ("pty-next", str(checkout), "Dark Army", "new", "next"))))
    seen: list = []
    world.mp.setattr(d, "_save_mission", lambda: seen.append(
        world.grant(cid)["terminal"]))
    ok, detail = await d.open_mission()
    assert ok, detail
    assert seen == ["pty-next"]


# --- taking everything back mid-delivery -------------------------------------


@pytest.mark.parametrize("cards", [None, "one"])
@pytest.mark.asyncio
async def test_take_back_all_ends_a_hand_off_being_typed(world, cards):
    cid = world.card()

    async def typing(sid, text):
        if "ZEBRA" in text:
            _ok, detail = await world.hand(tab="main", message="stop",
                                           takes_back=["all"])
            seen.append(detail)
        return True, ""

    seen: list = []
    world.mp.setattr(world.d, "reply_to_session", typing)
    world.mp.setattr(world.d, "_delegate_free",
                     lambda entry, addressed=False: True)
    world.mp.setattr(world.d, "_delegate_queue", lambda *a, **kw: (True, "q"))
    await world.d._delegate_send(
        "bob", "lead-1", "mission", "ZEBRA", "Alpha", kind="handoff",
        cards=None if cards is None else [cid])
    record = world.d._chief_state()["delegations"]["lead-1"]
    assert "hand-off it was working on was ended" in seen[0]
    assert world.grant(cid) is None or world.grant(cid)["state"] != lp.HELD
    assert not world.d._lead_may("lead-1", world.store.get(cid))[0]
    assert record["kind"] != "handoff" or record.get("revoked") or \
        record["cards"] == []
    assert not world.d._chief_state()["typing_into"]


@pytest.mark.asyncio
async def test_take_back_all_empties_waiting_lines_and_closes_filing(world):
    await world.hand(world.card())
    for kind in ("handoff", "answer"):
        world.d._delegate_queue("bob", "mission", "main", kind, "Alpha",
                                kind=kind)
    world.mp.setattr(world.d, "_delegate_ready",
                     lambda sid, addressed=False: False)
    await world.hand(tab="main", message="stop", takes_back=["all"])
    line = world.d._chief_state()["queued"]["main"][:2]
    assert [(e["cards"], e["kind"]) for e in line] == [([], "handoff"), ([], "answer")]
    assert world.grant(_file(world)) is None


@pytest.mark.asyncio
async def test_take_back_all_during_the_clear_gives_nothing(world):
    cid = world.card()
    world.mp.setattr(world.d, "_delegate_has_history", lambda sid: True)
    later: list = []
    world.mp.setattr(world.d, "_delegate_later",
                     lambda *a, **kw: later.append(kw["cards"]))

    async def clear(sid, still=None):
        await world.d.chief_delegate("bob", "mission", "stop", tab="t2",
                                     cards=[])
        await world.d.chief_delegate("bob", "mission", "stop", tab="main",
                                     cards=[], takes_back=["all"])
        return True, ""

    world.mp.setattr(world.d, "wrap_up_session", clear)
    world.mp.setattr(world.d, "_delegate_queue", lambda *a, **kw: (True, "q"))
    await world.d._delegate_hand_free(
        "bob", "mission",
        {"tab": "main", "session_id": "lead-1", "label": "Alpha"}, "more")
    assert later == [[]]
    assert not world.d._lead_may("lead-1", world.store.get(cid))[0]


@pytest.mark.asyncio
async def test_a_lead_keeps_both_its_lines_and_a_failed_one_changes_nothing(
        world):
    cid = world.card()
    world.mp.setattr(world.d, "_delegate_ready",
                     lambda sid, addressed=False: False)
    world.mp.setattr(chief, "MAX_QUEUED_PER_TAB", 2)
    assert (await world.hand(cid))[0] and (await world.hand(cid))[0]
    state = world.d._chief_state()
    assert [e["cards"] for e in state["queued"]["main"]] == [[cid], [cid]]
    ok, _detail = await world.hand(cid)
    assert not ok
    world.mp.setattr(world.d, "reply_to_session",
                     AsyncMock(return_value=(False, "no")))
    world.mp.setattr(world.d, "_delegate_ready",
                     lambda sid, addressed=False: True)
    ok, _detail = await world.hand(cid, tab="t2")
    assert not ok
    assert [e["cards"] for e in state["queued"]["main"]] == [[cid], [cid]]


@pytest.mark.asyncio
async def test_a_waiting_answer_stays_in_line_and_gives_no_card_right(world):
    cid = world.card()
    world.d._delegate_queue("bob", "mission", "main", "yes, blue", "Alpha",
                            kind="answer")
    world.mp.setattr(world.d, "_delegate_free",
                     lambda entry, addressed=False: False)
    ok, detail = await world.hand(tab="main", message="instead",
                                  replaces=True, takes_back=["all"])
    assert ok, detail
    line = world.d._chief_state()["queued"]["main"]
    (answer,) = [e for e in line if e["text"] == "yes, blue"]
    assert answer["kind"] == "answer" and answer["cards"] == []
    await world.d._delegate_send("bob", "lead-1", "mission", answer["text"],
                                 "Alpha", kind="answer",
                                 cards=answer["cards"])
    assert not world.d._lead_may("lead-1", world.store.get(cid))[0]


@pytest.mark.asyncio
async def test_switching_off_then_on_brings_nothing_back(world):
    cid = world.card()
    for kind in ("handoff", "answer"):
        world.d._delegate_queue("bob", "mission", "main", kind, "Alpha",
                                kind=kind)
    state = world.d._chief_state()
    state.setdefault("pending_meta", {})["t2"] = {"cards": None}

    async def switch(sid, text):
        world.d.board_dispatch_enabled = False
        await world.d.board_dispatch_changed()
        world.d.board_dispatch_enabled = True
        await world.d.board_dispatch_changed()
        return True, ""

    world.mp.setattr(world.d, "reply_to_session", switch)
    await world.d._delegate_send("bob", "lead-1", "mission", "typed", "Alpha",
                                 kind="handoff")
    assert state["delegations"]["lead-1"]["revoked"]
    assert [e["cards"] for e in state["queued"]["main"]] == [[], []]
    assert state["pending_meta"]["t2"]["cards"] == []
    assert not world.d._lead_may("lead-1", world.store.get(cid))[0]


@pytest.mark.parametrize("off", [False, True])
@pytest.mark.asyncio
async def test_a_refused_line_going_back_keeps_the_take_back(world, off):
    from dark_army_daemon.daemon import TERMINAL_PROMPT_REFUSAL
    world.d._delegate_queue("bob", "mission", "main", "go", "Alpha")
    line = world.d._chief_state()["queued"]["main"]

    async def refused(sid, text):
        if off:
            world.d._permission_end_all("switched_off")
        else:
            world.d._permission_end_turns("main", "lead-1")
        return False, TERMINAL_PROMPT_REFUSAL

    world.mp.setattr(world.d, "reply_to_session", refused)
    await world.d._delegate_mid_turn("bob", "lead-1", "mission", "Alpha", line)
    assert [e["cards"] for e in line] == [[]]


@pytest.mark.asyncio
async def test_a_re_route_after_a_failed_clear_keeps_the_take_back(world):
    cid = world.card()
    state = world.d._chief_state()
    state.setdefault("pending_meta", {})["main"] = {"cards": None}
    world.d._permission_end_turns("main", "lead-1")
    sent: list = []

    async def reroute(*a, **kw):
        sent.append(kw["cards"])
        return "rerouted"

    world.mp.setattr(world.d, "_delegate_reroute", reroute)
    await world.d._delegate_clear_failed(
        "bob", "mission", "main", "lead-1", "more", cards=None)
    assert sent == [[]]
    assert world.grant(cid) is None


# --- a late line about a card another Lead holds by now ------------------------


async def _type_the_line(world, tab, sid):
    """Type what waits for `tab`, as its delivery task would."""
    line = world.d._chief_state()["queued"][tab]
    while line:
        item = line.pop(0)
        await world.d._delegate_send(
            "bob", sid, "mission", item["text"], "Alpha", kind=item["kind"],
            card=item["card"], cards=item["cards"])


@pytest.mark.asyncio
async def test_a_late_take_back_notice_gives_the_old_holder_nothing(world):
    cid = world.card()
    await world.hand(cid)
    world.report()
    await world.hand(tab="t2", message="new plan", takes_back=[cid])
    world.d._chief_state()["delegations"].pop("lead-2")
    await world.hand(cid, tab="t2")
    assert "took it back" in world.d._chief_state()["queued"]["main"][0]["text"]
    await _type_the_line(world, "main", "lead-1")
    assert world.d._lead_may("lead-1", world.store.get(cid)) == (
        False, lp.TAKEN_BACK)
    assert world.d._lead_may("lead-2", world.store.get(cid))[0]


@pytest.mark.asyncio
async def test_a_take_back_notice_not_yet_typed_leaves_with_a_new_hand_off(world):
    cid = world.card()
    await world.hand(cid)
    world.report()
    await world.hand(tab="t2", message="new plan", takes_back=[cid])
    world.d._permission_give(cid, "main", "pty-main", "Alpha", "listed")
    assert world.d._chief_state()["queued"]["main"] == []
    assert world.d._lead_may("lead-1", world.store.get(cid)) == (True, "handed")


@pytest.mark.asyncio
async def test_a_waiting_milestone_leaves_when_the_card_moves(world):
    cid, other = world.card(), world.card("Other")
    await world.hand(cid)
    world.report()
    for card in (cid, other):
        world.d._delegate_queue("bob", "mission", "main", "it finished",
                                "Alpha", kind="milestone", card=card)
    await world.hand(cid, tab="t2")
    assert [e["card"] for e in world.d._chief_state()["queued"]["main"]] == [
        other]
    await _type_the_line(world, "main", "lead-1")
    assert not world.d._lead_may("lead-1", world.store.get(cid))[0]


@pytest.mark.asyncio
async def test_dark_armys_own_nudge_does_not_close_the_filing_window(
        world, monkeypatch, tmp_path):
    """Its prompt hook can arrive while the line is still being typed."""
    from tests.test_lead_never_waits import WAITS, _transcript
    cid = world.card()
    await world.hand(cid)
    d = world.d
    d._prompt_submits["lead-1"] = 1                 # the hand-off's own hook
    d._session_states["lead-1"] = {"state": "working", "transcript_path":
                                   _transcript(tmp_path, WAITS[0],
                                               time.time() - 120)}
    monkeypatch.setattr(d, "_turn_over", lambda sid: False)

    async def typed(sid, text):
        d._prompt_submits[sid] += 1
        d._permission_typed(sid)
        return True, ""

    monkeypatch.setattr(d, "_reply_to_hosted_terminal", typed)
    await d._lead_wait_nudge("main", "lead-1", [{"text": "x"}])
    assert d._prompt_submits["lead-1"] == 2          # it was typed
    assert d._work()["main"]["open"]
    d._prompt_submits["lead-1"] += 1                 # the person types
    d._permission_typed("lead-1")
    assert not d._work()["main"]["open"]


# --- a Lead whose hands are full ----------------------------------------------


def _held(world, n, tab="main", terminal="pty-main", label="Alpha", **fields):
    ids = [world.card(f"Held {tab} {i}", **fields) for i in range(n)]
    for cid in ids:
        world.d._permission_give(cid, tab, terminal, label, "listed")
    return ids


def _new(world, n, name="New"):
    return [world.card(f"{name} {i}") for i in range(n)]


def _snapshot(world):
    state = world.d._chief_state()
    return (dict(world.d._grants()), dict(state.get("queued") or {}),
            dict(state["delegations"]), list(world.typed), list(world.lines()))


def _let_go(world):
    return [ln for ln in world.lines() if ln.startswith(chief.LET_GO_MARK)]


def _overflows(world):
    return [p for e, p in world.events if e == "lead_handoff_overflowed"]


@pytest.mark.asyncio
async def test_full_lead_refuses_the_whole_hand_off_and_changes_nothing(world):
    _held(world, 22)
    new = _new(world, 12)
    before = _snapshot(world)
    ok, detail = await world.hand(*new)
    assert not ok and detail.startswith("nothing was handed over")
    assert "holds 22 of the 24 cards it can" in detail
    assert "would let 10 go" in detail and "and 5 more" in detail
    assert detail.count("\u201c") == 5
    assert "Bravo 24" in detail and "a new Lead 24" in detail
    assert _snapshot(world) == before
    assert _overflows(world) == [
        {"outcome": "refused", "count": 10, "leads_free": 1}]


@pytest.mark.asyncio
async def test_let_go_on_landing_is_one_line_naming_all_ten(world):
    old = _held(world, 22)
    new = _new(world, 12)
    world.d._permission_hand("lead-1", "handoff", new)
    line, = _let_go(world)
    assert "10 cards were let go" in line and "Room: Bravo 24" in line
    assert all(cid[:8] in line for cid in old[:10])
    assert sum(g["state"] == lp.HELD for g in world.d._grants().values()) == 24
    assert world.ended() == ["full"] * 10
    assert _overflows(world) == [
        {"outcome": "let_go", "count": 10, "leads_free": 1}]


@pytest.mark.asyncio
async def test_let_go_keeps_queued_and_building_cards(world):
    old = _held(world, 22)
    for cid in old[:3]:
        world.store.update(cid, {"column_name": "in_progress"})
    world.d._board_state = {"cards": [
        {**c, "queue_state": "queued"} if c["id"] in old[3:6] else c
        for c in world.store.cards()]}
    world.d._permission_hand("lead-1", "handoff",
                             [f"card{i:02d}" for i in range(12)])
    assert all(world.grant(cid) for cid in old[:6])
    assert not any(world.grant(cid) for cid in old[6:16])


@pytest.mark.asyncio
async def test_full_lead_with_finished_cards_takes_the_new_ones(world):
    old = _held(world, 24)
    for cid in old[:12]:
        world.store.update(cid, {"column_name": "done"})
    world.publish()
    ok, detail = await world.hand(*_new(world, 12))
    assert ok, detail
    assert _let_go(world) == []
    assert world.ended() == ["finished"] * 12


@pytest.mark.asyncio
async def test_full_lead_takes_the_cards_it_already_holds(world):
    old = _held(world, 24)
    ok, detail = await world.hand(*old[:3])
    assert ok, detail


@pytest.mark.asyncio
async def test_full_lead_makes_room_by_taking_back_in_the_same_call(world):
    old = _held(world, 24)
    ok, detail = await world.hand(*_new(world, 2), takes_back=old[:2])
    assert ok, detail
    ok, detail = await world.hand(*_new(world, 3, "More"),
                                  takes_back=old[2:3])
    assert not ok and "Taken back" in detail and "would let 2 go" in detail
    assert world.grant(old[2])["state"] == lp.TAKEN_BACK


@pytest.mark.asyncio
async def test_full_counts_the_hand_offs_waiting_unless_replaced(world):
    _held(world, 20)
    waiting = _new(world, 3, "Waiting")
    world.d._chief_state().setdefault("queued", {})["main"] = [
        {"text": "earlier", "cards": waiting, "kind": "handoff",
         "tied": True}]
    new = _new(world, 3)
    ok, detail = await world.hand(*new)
    assert not ok and "3 more are on their way" in detail
    ok, detail = await world.hand(*new, replaces=True)
    assert ok, detail


@pytest.mark.asyncio
async def test_full_lead_is_passed_over_when_no_tab_is_named(world):
    _held(world, 22)
    ok, detail = await world.hand(*_new(world, 12), tab="")
    assert ok, detail
    assert [sid for sid, _ in world.typed] == ["lead-2"]
    assert _let_go(world) == []


@pytest.mark.asyncio
async def test_full_leads_open_another_one(world):
    _held(world, 22)
    _held(world, 22, "t2", "pty-two", "Bravo")
    world.mp.setattr(world.d, "open_mission_tab",
                     AsyncMock(return_value=(True, "t3")))
    later: list = []
    world.mp.setattr(world.d, "_delegate_later",
                     lambda *a, **kw: later.append((a, kw)))
    ok, detail = await world.hand(*_new(world, 12), tab="")
    assert ok, detail
    assert later[0][0][2] == "t3" and world.typed == []


@pytest.mark.asyncio
async def test_full_everywhere_with_four_leads_is_refused(world):
    for tab, term in (("t3", "pty-3"), ("t4", "pty-4")):
        world.tabs[tab] = (f"lead-{tab}", term)
    for tab, (_, term) in world.tabs.items():
        _held(world, 22, tab, term, tab)
    before = _snapshot(world)
    ok, detail = await world.hand(*_new(world, 12), tab="")
    assert not ok and "no Lead has room" in detail and "would let 10" in detail
    assert _snapshot(world) == before


@pytest.mark.asyncio
async def test_full_tab_filing_a_card_lets_one_go_in_one_line(world):
    old = _held(world, 24)
    world.d._permission_hand("lead-1", "handoff", [])
    filed = world.card("Filed")
    world.d._permission_filed("lead-1", filed)
    line, = _let_go(world)
    assert "1 card was let go" in line and old[0][:8] in line
    assert world.grant(filed)


@pytest.mark.asyncio
async def test_full_tab_pressing_a_card_lets_one_go_in_one_line(world):
    old = _held(world, 24)
    world.d._chief_state()["delegations"]["lead-1"] = {
        "kind": "handoff", "cards": None, "target": "mission"}
    pressed = world.card("Pressed")
    world.d._permission_pressed("lead-1", pressed)
    line, = _let_go(world)
    assert "1 card was let go" in line and old[0][:8] in line


@pytest.mark.asyncio
async def test_let_go_line_outlives_a_cleared_chat(world):
    _held(world, 24)
    world.d._permission_hand("lead-1", "handoff", ["extra"])
    state = world.d._chief_state()
    world.d._chief_gather(state, state.pop("held_notes"), 1.0)
    state["held_notes"] = []
    assert world.d._undelivered_answers(state) == _let_go(world)


@pytest.mark.asyncio
async def test_full_takes_no_card_when_the_switch_is_off(world):
    _held(world, 24)
    world.d.board_dispatch_enabled = False
    ok, detail = await world.hand(*_new(world, 3))
    assert ok, detail


@pytest.mark.asyncio
async def test_full_over_all_leads_says_so(world):
    for t in range(4):
        _held(world, 23, f"old{t}", f"pty-old{t}", "Old")
    ok, detail = await world.hand(*_new(world, 6))
    assert not ok and "the Leads hold 92 of the 96 cards" in detail
    assert "would let 2 go" in detail


@pytest.mark.asyncio
async def test_full_over_all_leads_still_refuses_a_taken_back_start(world):
    cid = world.card(column_name="backlog")
    await world.hand(cid)
    await world.hand(tab="main", message="stop", takes_back=[cid])
    world.d._chief_state()["delegations"].clear()
    for t in range(4):
        _held(world, 23, f"old{t}", f"pty-old{t}", "Old")
    ok, detail = await world.hand(*_new(world, 6), tab="t2")
    assert not ok and "1 taken back still take" in detail
    for extra in _new(world, 8, "Filed"):
        world.d._permission_give(extra, "old4", "pty-old4", "Old", "listed")
    world.d._permission_cap("old4", "Old")
    assert len(world.d._grants()) == lp.MAX_GRANTS
    ok, detail = await world.press("start", cid)
    assert not ok and "back from this tab" in detail
    assert all(cid[:8] not in line for line in _let_go(world))
