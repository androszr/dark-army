"""A clear gives a Chief, Lead or Support chat its current rules
(`daemon_rules.RulesMixin`, `plans/2026-12-22-chief-rules-after-update.md`).

The brief and the pop-up ban are fixed on the command line at launch, and a
`/clear` keeps the process. So a clear on a chat opened with older rules opens
a new chat first, and closes the old one only after that worked. Real
`PtyHost` children (`test_mission_control.py`'s seams); the new assistant
"reports in" through the same hook message the handler sends.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from dark_army_daemon import (account_handoff, chief, daemon_board, identity,
                              mission, origin)
from tests.test_mission_control import (  # noqa: F401 — fixtures
    _close_all, _enrol, _real_spawn, checkout, daemon)
from tests.test_mission_local import _ready

REPO = Path(__file__).resolve().parents[2]
NEW_RULE = "\n\nA rule written after this chat was opened.\n"


@pytest.fixture
def chief_checkout(checkout):
    (checkout / "docs" / "chief-agent-brief.md").write_text(
        (REPO / "docs" / "chief-agent-brief.md").read_text())
    return checkout


class World:
    def __init__(self, d, checkout, monkeypatch):
        self.d = d
        self.root = checkout
        self.mp = monkeypatch
        self.opened: list = []
        self.events: list = []
        #: Whether a newly spawned assistant sends its SessionStart.
        self.reports = True
        #: Run once a replacement has been spawned, before it reports in.
        self.during_spawn = None
        self.refuse_spawn = False
        _enrol(monkeypatch, checkout)
        _real_spawn(monkeypatch, d, self.opened)
        real = daemon_board.dispatch.spawn_local

        async def spawn(root, argv, name, *, stamp="", **kw):
            if self.refuse_spawn:
                return False, "no host", None
            out = await real(root, argv, name, stamp=stamp, **kw)
            if len(self.opened) > self.first_launches:
                if self.during_spawn is not None:
                    self.during_spawn()
                if self.reports:
                    sid = argv[argv.index("--session-id") + 1]
                    asyncio.ensure_future(self.hook(sid, out[2], "startup"))
            return out

        self.first_launches = 10 ** 6
        monkeypatch.setattr(daemon_board.dispatch, "spawn_local", spawn)
        monkeypatch.setattr(
            d, "track_event",
            lambda event, props=None, **kw: self.events.append(
                (event, dict(props or {}))))
        monkeypatch.setattr(account_handoff, "NEW_SESSION_TIMEOUT_SECONDS",
                            5.0)

    async def hook(self, sid, pid, source):
        await self.d._route_lifecycle({
            "event": "session_start", "hook": "SessionStart",
            "session_id": sid, "pid": pid, "source": source,
            "origin": origin.stamp("mission"), "provider": "claude"})

    def entry(self, tab):
        if tab == "main":
            return self.d._mission
        return next(e for e in self.d._mission_extras() if e["id"] == tab)

    def term(self, tab):
        return self.d._pty.get(self.entry(tab)["handle"])

    async def open(self, kind="chief", **kw):
        _ready(self.d)
        if kind == "main":
            ok, detail = await self.d.open_mission()
            tab = "main"
        else:
            ok, tab = await self.d.open_mission_tab(**(kw or {"chief": True}))
            detail = tab
        assert ok, detail
        await self.hook(self.entry(tab)["session_id"], self.term(tab).pid,
                        "startup")
        _ready(self.d)
        self.first_launches = len(self.opened)
        return tab

    def edit(self, name="chief-agent-brief.md"):
        path = self.root / "docs" / name
        path.write_text(path.read_text() + NEW_RULE)

    async def clear(self, tab, *, pid=None, source="clear", new="cleared-1"):
        await self.hook(new, pid or self.term(tab).pid, source)
        await self.settle()
        return new

    async def settle(self):
        while self.d.__dict__.get("_rules_tasks"):
            await asyncio.gather(*list(self.d._rules_tasks))

    def outcomes(self):
        return [p["outcome"] for e, p in self.events
                if e == "mission_tab_reopened"]

    def live(self):
        return [t for t in self.d._pty.terminals() if not t.exited]


@pytest.fixture
def world(daemon, chief_checkout, monkeypatch):
    d, _store = daemon
    return World(d, chief_checkout, monkeypatch)


def _kept(w, tab, handle, outcome):
    assert w.entry(tab)["handle"] == handle
    assert not w.d._pty.get(handle).exited
    assert len(w.live()) == 1
    assert w.outcomes() == [outcome]
    assert not w.d.__dict__.get("_rules_reopening")


@pytest.mark.asyncio
async def test_a_clear_on_a_stale_chief_reopens_him_on_the_current_rules(world):
    w = world
    try:
        tab = await w.open()
        old = w.entry(tab)["handle"]
        w.edit()
        await w.clear(tab)
        assert w.outcomes() == ["reopened"]
        assert w.entry(tab)["handle"] != old
        assert [t.handle for t in w.live()] == [w.entry(tab)["handle"]]
        assert [e["id"] for e in w.d._mission_extras()
                if e.get("chief")] == [tab]
        argv = w.opened[-1]["argv"]
        assert NEW_RULE.strip() in argv[argv.index("--agents") + 1]
        at = argv.index("--disallowed-tools")
        assert argv[at + 1] == "AskUserQuestion"
        assert argv[-1] == chief.REOPEN_PROMPT
        assert chief.REOPEN_PROMPT.startswith(chief.OPENING_INTRO)
        assert w.d._is_chief_session(w.entry(tab)["session_id"])
        assert "cleared-1" not in w.d._session_states
        assert "cleared-1" not in w.d._finished
        # And it is current now: the next clear replaces nothing.
        await w.clear(tab, new="cleared-2")
        assert len(w.opened) == 2
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
async def test_a_clear_on_current_rules_is_as_it_was(world):
    w = world
    try:
        tab = await w.open()
        handle = w.entry(tab)["handle"]
        await w.clear(tab)
        assert len(w.opened) == 1 and w.outcomes() == []
        assert w.entry(tab)["handle"] == handle
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
async def test_a_chat_with_no_fingerprint_is_stale(world):
    w = world
    try:
        tab = await w.open()
        w.d._set_mission_extras([
            {k: v for k, v in e.items() if k != "rules_digest"}
            for e in w.d._mission_extras()])
        await w.clear(tab)
        assert w.outcomes() == ["reopened"]
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
async def test_a_stale_lead_main_tab_is_replaced_on_its_clear(world):
    w = world
    try:
        tab = await w.open("main")
        old = w.entry(tab)["handle"]
        before = w.d._mission["brief_digest"]
        w.edit("mission-control-brief.md")
        await w.clear(tab)
        assert w.outcomes() == ["reopened"]
        assert w.d._mission["handle"] != old
        assert w.d._mission["brief_digest"] != before
        assert w.events[-1][1]["kind"] == "lead"
        assert w.opened[-1]["argv"][-1] == mission.OPENING_PROMPT
        assert "--disallowed-tools" not in w.opened[-1]["argv"]
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["startup", "compact", "resume"])
async def test_only_a_clear_replaces(world, source):
    w = world
    try:
        tab = await w.open()
        handle = w.entry(tab)["handle"]
        w.edit()
        await w.clear(tab, source=source)
        assert len(w.opened) == 1 and w.outcomes() == []
        assert w.entry(tab)["handle"] == handle
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
async def test_a_nested_assistant_inside_the_terminal_does_not_count(world):
    w = world
    try:
        tab = await w.open()
        w.edit()
        w.mp.setattr(w.d._pty, "owns", lambda pid: w.entry(tab)["handle"])
        await w.clear(tab, pid=w.term(tab).pid + 100000)
        assert len(w.opened) == 1 and w.outcomes() == []
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
async def test_words_typed_before_the_spawn_keep_the_chat(world):
    w = world
    try:
        tab = await w.open()
        handle = w.entry(tab)["handle"]
        w.edit()
        w.d._prompt_submits["cleared-1"] = 1
        await w.clear(tab)
        assert len(w.opened) == 1
        _kept(w, tab, handle, "typed")
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
async def test_words_typed_while_it_opens_keep_the_chat(world):
    w = world
    try:
        tab = await w.open()
        handle = w.entry(tab)["handle"]
        w.edit()
        w.during_spawn = lambda: w.d._prompt_submits.update({"cleared-1": 1})
        await w.clear(tab)
        assert len(w.opened) == 2
        _kept(w, tab, handle, "typed")
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
@pytest.mark.parametrize("what", ["_questions", "_pending_questions", "prompt"])
async def test_an_open_question_or_permission_keeps_the_chat(world, what):
    w = world
    try:
        tab = await w.open()
        handle = w.entry(tab)["handle"]
        w.edit()
        if what == "prompt":
            w.mp.setattr(w.d, "_prompts_by_session",
                         lambda: {"cleared-1": {}})
        else:
            # A SessionStart clears the tracked question; this one is asked
            # right after it.
            w.mp.setattr(w.d, "_track_pending_question", lambda *a: None)
            getattr(w.d, what)["cleared-1"] = {"questions": ["q"]}
        await w.clear(tab)
        assert len(w.opened) == 1
        _kept(w, tab, handle, "refused")
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
async def test_a_refused_spawn_keeps_the_chat_and_the_next_clear_retries(world):
    w = world
    try:
        tab = await w.open()
        handle = w.entry(tab)["handle"]
        w.edit()
        w.refuse_spawn = True
        await w.clear(tab)
        _kept(w, tab, handle, "refused")
        w.refuse_spawn = False
        _ready(w.d)
        await w.clear(tab, new="cleared-2")
        assert w.outcomes() == ["refused", "reopened"]
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
async def test_a_silent_new_chat_is_closed_and_the_old_one_kept(world):
    w = world
    try:
        tab = await w.open()
        handle = w.entry(tab)["handle"]
        w.edit()
        w.reports = False
        w.mp.setattr(account_handoff, "NEW_SESSION_TIMEOUT_SECONDS", 0.2)
        await w.clear(tab)
        assert len(w.opened) == 2
        _kept(w, tab, handle, "refused")
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
async def test_the_start_switch_off_keeps_the_chat(world):
    w = world
    try:
        tab = await w.open()
        handle = w.entry(tab)["handle"]
        w.edit()
        w.d.board_dispatch_enabled = False
        await w.clear(tab)
        assert len(w.opened) == 1
        _kept(w, tab, handle, "refused")
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
async def test_a_support_chat_whose_model_is_gone_is_kept(world):
    w = world
    try:
        w.mp.setattr(w.d, "_mission_local_offer",
                     lambda: {"model": "tiny:1b"})
        tags = ["tiny:1b"]
        w.mp.setattr(w.d, "_local_tags", lambda: list(tags))
        tab = await w.open("support", support=True)
        handle = w.entry(tab)["handle"]
        w.edit("mission-control-brief.md")
        tags.clear()
        await w.clear(tab)
        _kept(w, tab, handle, "refused")
        tags.append("tiny:1b")
        _ready(w.d)
        await w.clear(tab, new="cleared-2")
        assert w.outcomes()[-1] == "reopened"
        argv = w.opened[-1]["argv"]
        assert "tiny:1b" in argv
        assert argv[-1] == mission.SUPPORT_OPENING_PROMPT
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
async def test_the_queue_the_lines_the_permissions_and_the_face_survive(world):
    w = world
    try:
        await w.open("main")
        tab = await w.open("lead", local_model="")
        handle = w.entry(tab)["handle"]
        state = w.d._chief_state()
        state["queued"] = {tab: [
            {"text": "later", "at": 1.0, "conv": "cleared-1", "tied": True}]}
        state["open_asks"] = {"a": {"text": "a question"}}
        w.mp.setattr(w.d, "_delegate_queued",
                     lambda *a: asyncio.sleep(0))
        w.d._grants()["card-1"] = {
            "tab": tab, "terminal": handle, "state": "held"}
        face = sorted(identity.LEAD_FACES)[0]
        w.d._identities._sessions["cleared-1"] = face
        w.d._set_mission_extras([
            {**e, "name": "Mine"} if e["id"] == tab else e
            for e in w.d._mission_extras()])
        w.edit("mission-control-brief.md")
        await w.clear(tab)
        assert w.outcomes() == ["reopened"]
        entry = w.entry(tab)
        new_sid = entry["session_id"]
        assert entry["id"] == tab and entry["name"] == "Mine"
        assert entry["handle"] != handle
        assert [e["text"] for e in state["queued"][tab]] == ["later"]
        assert state["queued"][tab][0]["conv"] == new_sid
        assert state["open_asks"] == {"a": {"text": "a question"}}
        assert w.d._grants()["card-1"]["terminal"] == entry["handle"]
        assert w.d._identities.assigned()[new_sid] == face
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
async def test_a_hand_off_behind_a_clear_lands_once_in_the_new_chat(world):
    w = world
    try:
        tab = await w.open("main")
        old_sid = w.d._mission["session_id"]
        sent: list = []

        async def reply(sid, text, *a, **kw):
            sent.append((sid, text))
            return True, "sent"

        w.mp.setattr(w.d, "reply_to_session", reply)
        w.mp.setattr(w.d, "_reconciled_categories",
                     lambda: {s: "waiting" for s in w.d._session_states})
        w.mp.setattr(w.d, "_chief_row",
                     lambda sid: ({"last_text": "ready"}, ""))
        w.edit("mission-control-brief.md")
        w.d._delegate_later("bob", "mission", tab, old_sid, "do the thing",
                            fresh=False)
        await w.clear(tab)
        new_sid = w.d._mission["session_id"]
        assert new_sid != old_sid
        task = w.d._chief_state()["pending"].get(tab)
        if task:
            await asyncio.wait_for(task, 20)
        assert sent == [(new_sid, "do the thing")]
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
async def test_a_tab_being_replaced_takes_no_words(world):
    w = world
    w.d.__dict__["_rules_reopening"] = {"s"}
    w.mp.setattr(w.d, "_reconciled_categories", lambda: {"s": "waiting"})
    assert not w.d._delegate_ready("s")
    assert not w.d._delegate_ready("s", addressed=True)


@pytest.mark.asyncio
async def test_a_stale_chief_is_told_once_to_reread_his_rules(world):
    w = world
    try:
        await w.open()
        w.edit()
        told: list = []

        async def deliver(bob, text):
            told.append(text)
            return True

        w.mp.setattr(w.d, "_chief_deliver", deliver)
        for i in range(5):
            await w.d._chief_pass(1_800_000_000.0 + i * 700)
        assert sum("Clear" in t and "chief-agent-brief.md" in t
                   for t in told) == 1
        assert "AskUserQuestion" in chief.RULES_LINE
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
async def test_a_current_chief_is_told_nothing(world):
    w = world
    try:
        await w.open()
        told: list = []

        async def deliver(bob, text):
            told.append(text)
            return True

        w.mp.setattr(w.d, "_chief_deliver", deliver)
        for i in range(3):
            await w.d._chief_pass(1_800_000_000.0 + i * 700)
        assert not any(chief.RULES_LINE in t for t in told)
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
async def test_enrolling_a_project_is_not_a_rule_change(world, tmp_path):
    w = world
    try:
        tab = await w.open()
        other = tmp_path / "another"
        other.mkdir()
        _enrol(w.mp, w.root, other)
        assert not await w.d._rules_stale(w.entry(tab))
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
async def test_an_unreadable_brief_is_never_stale(world):
    w = world
    (w.root / "docs" / "chief-agent-brief.md").unlink()
    assert not await w.d._rules_stale({"chief": True})


def test_the_fingerprint_moves_with_every_part_of_the_rules():
    base = ("abc", "name", "what", ["Read"], ["AskUserQuestion"])
    digest = mission.rules_digest(*base)
    assert len(digest) == 16 and digest == mission.rules_digest(*base)
    for i, other in enumerate(("abd", "nome", "why", ["Grep"], [])):
        changed = list(base)
        changed[i] = other
        assert mission.rules_digest(*changed) != digest


def test_an_older_record_defaults_the_fingerprint(tmp_path):
    path = tmp_path / "mission.json"
    path.write_text('{"handle": "h"}')
    assert mission.load_record(path)["rules_digest"] == ""


@pytest.mark.asyncio
@pytest.mark.parametrize("hook_lands", ["before_the_swap", "after_the_swap"])
async def test_the_first_line_typed_at_a_replacement_is_the_persons(
        world, hook_lands):
    """Only the opening prompt is Dark Army's: the next one closes an open
    filing window, whichever side of the swap the opening hook landed."""
    w = world
    try:
        tab = await w.open("main")
        w.edit("mission-control-brief.md")

        def opening_prompt(sid=None):
            argv = w.opened[-1]["argv"]
            sid = sid or argv[argv.index("--session-id") + 1]
            w.d._prompt_submits[sid] = 1

        if hook_lands == "before_the_swap":
            w.during_spawn = opening_prompt
        await w.clear(tab)
        assert w.outcomes() == ["reopened"]
        new_sid = w.d._mission["session_id"]
        work = {"tab": tab, "terminal": w.d._mission["handle"], "open": True}
        w.d._work()[tab] = work
        w.mp.setattr(w.d, "_lead_of",
                     lambda sid: (tab, w.d._mission["handle"], ""))
        if hook_lands == "after_the_swap":
            opening_prompt(new_sid)
        w.d._permission_typed(new_sid)
        assert work["open"], "the opening prompt is Dark Army's own"
        w.d._prompt_submits[new_sid] = 2
        w.d._permission_typed(new_sid)
        assert not work["open"]
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
@pytest.mark.parametrize("which", ["old", "new"])
async def test_a_terminal_whose_close_is_unconfirmed_is_never_adopted(
        world, which):
    w = world
    real = w.d._pty.close
    try:
        tab = await w.open()
        old = w.entry(tab)["handle"]
        w.edit()

        async def unconfirmed(handle, *a, **kw):
            return False

        w.mp.setattr(w.d._pty, "close", unconfirmed)
        if which == "new":
            w.reports = False
            w.mp.setattr(account_handoff, "NEW_SESSION_TIMEOUT_SECONDS", 0.2)
        await w.clear(tab)
        kept = w.entry(tab)["handle"]
        assert (kept == old) == (which == "new")
        (leftover,) = [t.handle for t in w.live() if t.handle != kept]
        assert w.d._adopt_named_mission_terminal() is None
        assert leftover in w.d._rules_spawned
    finally:
        w.mp.setattr(w.d._pty, "close", real)
        await _close_all(w.d)


@pytest.mark.asyncio
async def test_a_second_clear_while_it_opens_still_ends_in_one_new_chat(world):
    w = world
    try:
        tab = await w.open()
        old = w.entry(tab)["handle"]
        pid = w.term(tab).pid
        w.edit()
        w.during_spawn = lambda: asyncio.ensure_future(
            w.hook("cleared-2", pid, "clear"))
        await w.clear(tab)
        assert len(w.opened) == 2
        assert w.outcomes() == ["reopened"]
        assert w.entry(tab)["handle"] != old
        assert [t.handle for t in w.live()] == [w.entry(tab)["handle"]]
        assert not w.d._rules_reopening and not w.d._rules_running
        assert "cleared-2" not in w.d._session_states
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
async def test_a_waiting_line_is_not_typed_before_the_opening_turn_ends(world):
    w = world
    try:
        tab = await w.open("main")
        sent: list = []
        row: dict = {}

        async def reply(sid, text, *a, **kw):
            sent.append((sid, text))
            return True, "sent"

        w.mp.setattr(w.d, "reply_to_session", reply)
        w.mp.setattr(w.d, "_reconciled_categories",
                     lambda: {s: "waiting" for s in w.d._session_states})
        w.mp.setattr(w.d, "_chief_row", lambda sid: (dict(row), ""))
        state = w.d._chief_state()
        state["queued"] = {tab: [{"text": "waiting work", "at": 4e9,
                                  "conv": "cleared-1", "tied": True}]}
        w.edit("mission-control-brief.md")
        await w.clear(tab)
        new_sid = w.d._mission["session_id"]
        task = asyncio.ensure_future(
            w.d._delegate_queued("bob", "mission", tab))
        await asyncio.sleep(4.5)
        assert sent == []
        row["last_text"] = "I run on the current rules."
        await asyncio.wait_for(task, 20)
        assert sent == [(new_sid, "waiting work")]
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
async def test_a_briefing_waits_for_the_new_chiefs_opening_turn(world):
    w = world
    try:
        tab = await w.open()
        told: list = []
        row: dict = {}

        async def deliver(bob, text):
            told.append((bob, text))
            return True

        w.mp.setattr(w.d, "_chief_deliver", deliver)
        w.mp.setattr(w.d, "_chief_row", lambda sid: (dict(row), ""))
        w.mp.setattr(w.d, "_chief_due", lambda state, now: (0.0, "urgent"))
        await w.d._chief_pass(1_800_000_000.0)
        w.edit()
        w.d._chief_state()["held_notes"] = ["gathered before"]
        # A look while he is being replaced types nothing at the old chat,
        # though his terminal is not named for the cleared chat yet.
        await w.hook("cleared-1", w.term(tab).pid, "clear")
        await w.d._chief_pass(1_800_000_050.0)
        assert told == []
        await w.settle()
        assert w.outcomes() == ["reopened"]
        new_sid = w.entry(tab)["session_id"]
        state = w.d._chief_state()
        assert state["sid"] == new_sid
        state["held_notes"] = ["a note for him"]
        await w.d._chief_pass(1_800_000_100.0)
        assert told == []
        row["last_text"] = "I run on the current rules."
        await w.d._chief_pass(1_800_000_200.0)
        assert [sid for sid, _ in told] == [new_sid]
        assert "a note for him" in told[0][1]
        assert "gathered before" in told[0][1]
    finally:
        await _close_all(w.d)


@pytest.mark.asyncio
async def test_a_chief_still_opening_is_already_his_to_the_paired_bot(world):
    """The bot is refused the Chief Agent's terminals; the one opened to
    replace him is on no record until it reports in."""
    w = world
    try:
        tab = await w.open()
        w.edit()
        seen: list = []

        def look():
            handle = next(t.handle for t in w.live()
                          if t.handle != w.entry(tab)["handle"])
            asyncio.get_running_loop().call_later(
                0.1, lambda: seen.append(w.d.chief_owns(handle=handle)))

        w.during_spawn = look
        await w.clear(tab)
        assert w.outcomes() == ["reopened"]
        assert seen == [True]
        assert w.d.chief_owns(handle=w.entry(tab)["handle"])
        assert not w.d.chief_owns(handle="another")
    finally:
        await _close_all(w.d)
