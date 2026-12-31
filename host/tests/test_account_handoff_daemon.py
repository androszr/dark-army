"""The account hand-off wired into the daemon, over stubs
(plans/2026-12-13-account-switch-handoff.md).

Seam: a real `BobDaemon` on a temp `board.db` and a temp `HANDOFFS_DIR`, with
`dispatch.spawn_local`, the pty host, `session_io.send_text` and the close
stubbed. Nothing starts a process and nothing types into a terminal."""
import asyncio
import json
import os
import stat
import time
from types import SimpleNamespace

import pytest

from dark_army_daemon import account_handoff as ah
from dark_army_daemon import agent_models
from dark_army_daemon import chief, identity
from dark_army_daemon import dispatch, enrollment, mission, origin, paths
from dark_army_daemon import session_io, trust_marks
from dark_army_daemon import session_stats as ss
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

MAIN_READING = {"five_hour_pct": 95.0, "five_hour_resets_at": time.time() + 3600,
                "seven_day_pct": 40.0, "seven_day_resets_at": time.time() + 86400,
                "received_at": time.time()}
WORK_READING = {"five_hour_pct": 10.0, "five_hour_resets_at": time.time() + 3600,
                "seven_day_pct": 10.0, "seven_day_resets_at": time.time() + 86400,
                "received_at": time.time()}

BRIEF = ah.MARKER + "\n" + "\n".join(f"## {h}\nbody" for h in ah.BRIEF_HEADINGS)


class FakeTerm:
    def __init__(self, handle, name, pid, session_id=""):
        self.handle, self.name, self.pid = handle, name, pid
        self.session_id = session_id
        self.exited_at = None
        self.root = ""

    @property
    def exited(self):
        return self.exited_at is not None


class FakePty:
    connected = True

    def __init__(self):
        self.terms = {}
        self.closed = []

    def add(self, term):
        self.terms[term.handle] = term
        return term

    def for_session(self, sid):
        for term in self.terms.values():
            if term.session_id == sid:
                return term.handle
        return None

    def get(self, handle):
        return self.terms.get(handle or "")

    def owns(self, pid):
        for term in self.terms.values():
            if term.pid == pid:
                return term.handle
        return None

    def terminals(self):
        return list(self.terms.values())

    def __len__(self):
        return len(self.terms)

    def __bool__(self):
        return True

    def unbind(self, sid):
        for term in self.terms.values():
            if term.session_id == sid:
                term.session_id = ""

    def bind(self, handle, sid):
        if handle in self.terms:
            self.terms[handle].session_id = sid
        return True

    async def close(self, handle):
        self.closed.append(handle)
        self.terms[handle].exited_at = time.time()
        return True


class World:
    """One daemon, one card run on Main, Work ready, every effect stubbed."""

    def __init__(self, tmp_path, monkeypatch):
        self.tmp = tmp_path
        self.root = tmp_path / "proj"
        self.root.mkdir()
        self.work = tmp_path / "claude-work"
        self.work.mkdir()
        self.d = BobDaemon(headless=True, sessions_path=tmp_path / "s.json")
        self.store = BoardStore(tmp_path / "board.db")
        self.store.connect()
        self.d._board = self.store
        self.pty = FakePty()
        self.d._pty = self.pty
        self.spawned = []
        self.typed = []
        self.closed = []
        self.events = []
        self.fail_spawn = False
        self.silent = False
        mp = self.mp = monkeypatch
        mp.setattr(paths, "HANDOFFS_DIR", tmp_path / "handoffs")
        mp.setattr(paths, "MISSION_PATH", tmp_path / "mission.json")
        mp.setattr(dispatch, "resolve_executable", lambda tool: "/bin/claude")
        mp.setattr(enrollment, "enrolled_roots", lambda: [str(self.root)])
        mp.setattr(enrollment, "enrolled_label", lambda root: "proj")
        mp.setattr(enrollment, "root_enrolled", lambda root: True)
        mp.setattr(trust_marks, "trust_enrolled", lambda *a, **k: None)
        mp.setattr(BobDaemon, "_copy_trust_to_account",
                   staticmethod(lambda folder: True))
        mp.setattr(session_io, "send_text", self._send_text)
        mp.setattr(dispatch, "spawn_local", self._spawn)
        self.d.close_session_terminal = self._close
        self.d._log_event = lambda kind, **f: self.events.append((kind, f))
        self.d._event_log = SimpleNamespace()
        self.d.board_dispatch_enabled = True
        self.d.launch_accounts_enabled = True
        self.d.account_handoff_enabled = True
        self.d.launch_accounts = [{
            "id": "ab12", "label": "Work", "config_dir": str(self.work),
            "managed": True, "status": "current"}]
        self.d._account_ledger = {
            "main": {"seen_at": 1.0, "reading": MAIN_READING},
            "ab12": {"seen_at": 1.0, "reading": WORK_READING}}
        self.d._ensure_session_pid = lambda sid, st: st.get("pid")

    async def _send_text(self, pid, tty, text, newline=True, **kw):
        self.typed.append(text)
        return {"sent": True}

    async def _spawn(self, root, argv, name, *, stamp="", cwd=""):
        if self.fail_spawn:
            return False, "no terminal host", None
        self.spawned.append({"root": root, "argv": list(argv), "name": name,
                             "stamp": stamp, "cwd": cwd})
        new_sid = argv[argv.index("--session-id") + 1]
        term = self.pty.add(FakeTerm("h2", name, 5555))
        if not self.silent:
            self.d._session_states[new_sid] = {"pid": 5555, "cwd": cwd or root}
            term.session_id = new_sid
        return True, "", 5555

    async def _close(self, sid, *, by_person=False, check_stopped=True,
                     own_planning=False):
        self.closed.append({"sid": sid, "by_person": by_person,
                            "check_stopped": check_stopped})
        handle = self.pty.for_session(sid)
        if handle:
            self.pty.terms[handle].exited_at = time.time()
        return True, ""

    def run_card(self, sid="old", **extra):
        card, detail = self.store.create({
            "title": "do the thing", "project": "proj", "root": str(self.root),
            "prompt": "go", "tool": "claude", "column_name": "backlog",
            **extra})
        assert card is not None, detail
        self.store.bind_session(card["id"], sid)
        self.cid = card["id"]
        self.d._board_state = {"cards": [self.store.get(self.cid)]}
        self._session(sid, origin.stamp("card-start", self.cid, ""))
        self.pty.add(FakeTerm("h1", "do the thing", 4242, sid))
        return card

    def _session(self, sid, stamp):
        self.d._session_states[sid] = {
            "pid": 4242, "cwd": str(self.root), "transcript_path": "",
            "origin": stamp}

    def row(self, sid="old"):
        return {"session_id": sid, "provider": "claude", "pid": 4242,
                "kind": "interactive"}

    def reply_with(self, text, sid="old"):
        path = self.tmp / "t.jsonl"
        path.write_text(json.dumps({
            "type": "assistant",
            "message": {"content": [{"type": "text", "text": text}]}}) + "\n")
        self.d._session_states[sid]["transcript_path"] = str(path)

    async def flush(self):
        lanes = self.d._steering_lanes()
        futures, real = [], lanes.submit
        lanes.submit = lambda *a, **k: futures.append(real(*a, **k)) or futures[-1]
        await self.d._flush_account_handoffs()
        for future in futures:
            if future is not None:
                await future
        for task in list(self.d.__dict__.get("_handoff_tasks", {}).values()):
            await task

    def kinds(self):
        return [k for k, _ in self.events]


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    yield w
    w.store.close()


async def _ask_and_answer(w, reply=BRIEF):
    """Tick working, tick idle (the ask is typed), then the reply lands."""
    w.d._decide_account_handoffs({"running": [w.row()]})
    assert w.d._handoff_queue_list() == []
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    await w.flush()
    w.d._prompt_submits["old"] = 1            # the ask, taken as a prompt
    w.reply_with(reply)
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    await w.flush()


@pytest.mark.asyncio
async def test_happy_path_a_card_run_is_handed_to_the_other_account(world):
    w = world
    w.run_card()
    await _ask_and_answer(w)
    # The ask was typed once, through the lane, after the kill-line.
    assert len(w.typed) == 1
    assert w.typed[0].startswith("\x15") and ah.MARKER in w.typed[0]
    # One spawn: the other account's lead, the pinned session id, the prompt last.
    assert len(w.spawned) == 1
    argv = w.spawned[0]["argv"]
    assert argv[:2] == ["/usr/bin/env", f"CLAUDE_CONFIG_DIR={os.path.realpath(w.work)}"]
    assert "--session-id" in argv
    assert argv[-1].startswith("You are taking over work")
    assert "## Goal" in argv[-1]
    assert not argv[-1].startswith("-")
    assert w.spawned[0]["stamp"] == origin.stamp("card-start", w.cid, "")
    # The card moved to the new session, on the new account, column unchanged.
    # Remote Control on the account it moves to, and the pane's name.
    assert argv.count("--remote-control=") == 1
    assert argv[argv.index("--name") + 1] == w.spawned[0]["name"]
    new_sid = argv[argv.index("--session-id") + 1]
    card = w.store.get(w.cid)
    assert card["session_id"] == new_sid and card["run_account"] == "Work"
    assert card["column_name"] == "in_progress" and card["link_state"] == "live"
    # The old terminal closed, never as a person.
    assert w.closed == [{"sid": "old", "by_person": False,
                         "check_stopped": False}]
    # The brief file is private.
    files = list(paths.HANDOFFS_DIR.glob("*.md"))
    assert len(files) == 1
    assert stat.S_IMODE(files[0].stat().st_mode) == 0o600
    assert stat.S_IMODE(paths.HANDOFFS_DIR.stat().st_mode) == 0o700
    # The diary says so, and the new row carries the sentence.
    assert w.kinds() == ["session_handed_off"]
    detail = w.events[0][1]["detail"]
    assert detail["status"] == "own_brief" and detail["mode"] == "five_hour"
    w._session(new_sid, "")
    snap = {"running": [w.row(new_sid)]}
    w.d._decide_account_handoffs(snap)
    assert snap["running"][0]["handoff_line"].startswith("Took over from Main")


@pytest.mark.asyncio
async def test_composed_brief_on_a_limit_card_types_no_ask(world):
    w = world
    w.run_card()
    w.d._active_notifications["old"] = {
        "hook": "StopFailure", "error_kind": "rate_limit", "message": "x"}
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    assert w.typed == []
    assert len(w.spawned) == 1
    prompt = w.spawned[0]["argv"][-1]
    assert "Dark Army wrote this brief itself" in prompt
    assert "usage limit" in prompt
    for heading in ah.BRIEF_HEADINGS:
        assert f"## {heading}" in prompt
    assert w.events[0][1]["detail"]["status"] == "composed_brief"
    assert w.events[0][1]["detail"]["mode"] == "rate_limit"
    assert w.store.get(w.cid)["run_account"] == "Work"


@pytest.mark.asyncio
async def test_a_goal_pilot_on_the_usage_limit_is_handed_off_on_its_charter(world):
    # A pilot stopped on its account's limit stalled the whole goal until the
    # window reset: it is a card run, moved like any other, and its successor
    # opens on `/autopilot <charter>` so the skill loads before the brief.
    w = world
    charter = str(w.root / "goals" / "g" / "charter.md")
    w.run_card(kind="goal")
    w.store._conn.execute("UPDATE cards SET plan_path = ? WHERE id = ?",
                          (charter, w.cid))
    w.store._conn.commit()
    w.d._board_state = {"cards": [w.store.get(w.cid)]}
    assert w.store.get(w.cid)["kind"] == "goal"
    assert w.d._handoff_kind_of("old") == (
        "card", f"card:{w.cid}", w.d._board_state["cards"][0])
    w.d._active_notifications["old"] = {
        "hook": "StopFailure", "error_kind": "rate_limit", "message": "x"}
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    assert w.typed == []
    assert len(w.spawned) == 1
    argv = w.spawned[0]["argv"]
    prompt = argv[-1]
    assert prompt.startswith(f"/autopilot {charter}\n\n")
    assert "You are taking over work" in prompt
    new_sid = argv[argv.index("--session-id") + 1]
    card = w.store.get(w.cid)
    assert card["session_id"] == new_sid and card["run_account"] == "Work"


@pytest.mark.asyncio
async def test_a_silent_new_session_closes_the_new_pane_and_leaves_the_old(
        world, monkeypatch):
    w = world
    w.run_card()
    w.silent = True
    monkeypatch.setattr(ah, "NEW_SESSION_TIMEOUT_SECONDS", 0.2)
    w.d._active_notifications["old"] = {
        "hook": "StopFailure", "error_kind": "rate_limit", "message": "x"}
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    assert w.pty.closed == ["h2"] and w.closed == []
    assert w.store.get(w.cid)["session_id"] == "old"
    assert w.kinds() == ["session_handoff_failed"]
    assert w.events[0][1]["detail"]["reason"] == "new_session_silent"
    assert not w.d._handoff_policy().owns("old")


@pytest.mark.asyncio
async def test_identity_changed_at_the_close_leaves_the_old_terminal(world):
    w = world
    w.run_card()
    real_spawn = w._spawn

    async def spawn_and_swap(root, argv, name, **kw):
        out = await real_spawn(root, argv, name, **kw)
        # The person replaced the old terminal while the successor started.
        w.pty.terms["h1"].pid = 9999
        return out

    w.mp.setattr(dispatch, "spawn_local", spawn_and_swap)
    w.d._active_notifications["old"] = {
        "hook": "StopFailure", "error_kind": "rate_limit", "message": "x"}
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    assert w.closed == []
    assert w.kinds() == ["session_handoff_failed"]
    assert w.events[0][1]["detail"]["reason"] == "identity_changed"


@pytest.mark.asyncio
async def test_a_card_that_moved_to_done_is_not_rebound_and_nothing_closes(world):
    w = world
    w.run_card()
    real_spawn = w._spawn

    async def spawn_then_done(root, argv, name, **kw):
        out = await real_spawn(root, argv, name, **kw)
        w.store.update(w.cid, {"column_name": "done"})
        return out

    w.mp.setattr(dispatch, "spawn_local", spawn_then_done)
    w.d._active_notifications["old"] = {
        "hook": "StopFailure", "error_kind": "rate_limit", "message": "x"}
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    assert w.closed == []
    assert w.store.get(w.cid)["session_id"] == "old"
    assert w.events[0][1]["detail"]["reason"] == "card_done"
    assert w.events[0][1]["detail"]["step"] == "bind"
    assert w.pty.closed == ["h2"]


# ── a finished card stops the move ───────────────────────────────────────
# (plans/2026-12-21-handoff-stops-for-done-card.md)
#
# The board is moved behind the daemon's back: `_board_state` stays stale, so
# what is tested is the fresh read at each step.

def _finish(w):
    w.store.update(w.cid, {"column_name": "done"})


def _stopped(w, reason, step):
    assert w.spawned == []
    assert w.kinds() == ["session_handoff_failed"]
    detail = w.events[0][1]["detail"]
    assert detail["reason"] == reason and detail["step"] == step
    assert not w.d._handoff_policy().owns("old")


@pytest.mark.asyncio
async def test_a_card_finished_before_the_ask_types_nothing_and_starts_nothing(world):
    w = world
    w.run_card()
    w.d._decide_account_handoffs({"running": [w.row()]})
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    _finish(w)
    await w.flush()
    assert w.typed == []
    _stopped(w, "card_done", "asked")
    assert w.d._handoff_policy().episode("old").state == ah.GAVE_UP
    snap = {"sleeping": [w.row()]}
    w.d._decide_account_handoffs(snap)
    assert snap["sleeping"][0]["handoff_line"].endswith(
        "the card is already finished")


@pytest.mark.asyncio
async def test_a_card_finished_while_the_brief_was_awaited_starts_nothing(world):
    w = world
    w.run_card()
    w.d._decide_account_handoffs({"running": [w.row()]})
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    await w.flush()
    assert len(w.typed) == 1
    _finish(w)
    w.d._prompt_submits["old"] = 1
    w.reply_with(BRIEF)
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    await w.flush()
    _stopped(w, "card_done", "spawn")
    assert list(paths.HANDOFFS_DIR.glob("*.md")) == []
    assert w.closed == []


@pytest.mark.asyncio
async def test_a_card_finished_during_the_brief_write_is_caught_under_the_lock(world):
    w = world
    w.run_card()
    _limit(w)
    real_write, real_journal, steps = (w.d._handoff_write_brief,
                                       w.d._handoff_journal, [])

    def write_then_done(ep, card):
        out = real_write(ep, card)
        _finish(w)
        # Close-on-Done takes the old terminal with it.
        w.pty.terms.pop("h1")
        return out

    async def journal(ep, step, payload=None):
        steps.append(step)
        return await real_journal(ep, step, payload)

    w.d._handoff_write_brief = write_then_done
    w.d._handoff_journal = journal
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    _stopped(w, "card_done", "spawn")
    assert steps == []


@pytest.mark.asyncio
async def test_a_card_rebound_to_another_session_starts_nothing(world):
    w = world
    w.run_card()
    _limit(w)
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    w.store.bind_session(w.cid, "other")
    await w.flush()
    _stopped(w, "bind_refused", "spawn")


def test_a_waiting_episode_whose_card_reads_done_gives_up_and_frees_the_slot(world):
    w = world
    card = w.run_card()
    w.d._decide_account_handoffs({"running": [w.row()]})
    policy = w.d._handoff_policy()
    # A card the snapshot leaves out is no verdict.
    w.d._board_state = {"cards": []}
    w.d._decide_account_handoffs({"running": [w.row()]})
    assert policy.episode("old").state == ah.ARMED and w.events == []
    w.d._board_state = {"cards": [
        dict(w.store.get(card["id"]), column_name="done")]}
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    ep = policy.episode("old")
    assert ep.state == ah.GAVE_UP and ep.fail_reason == "card_done"
    assert policy.in_flight() == 0 and w.d._handoff_queue_list() == []
    _stopped(w, "card_done", "armed")


@pytest.mark.asyncio
async def test_mission_control_main_is_replaced_and_keeps_its_extras(world):
    w = world
    w.d._mission = {"handle": "h1", "root": str(w.root), "session_id": "old",
                    "opened_at": 1.0, "main_name": "Chief",
                    "extras": [{"id": "t1", "handle": "hx", "root": str(w.root),
                                "session_id": "tab", "name": "Side"}]}
    w._session("old", origin.stamp("mission"))
    w.pty.add(FakeTerm("h1", mission.PTY_NAME, 4242, "old"))
    import dark_army_daemon.daemon_board as db
    w.mp.setattr(db, "_find_own_checkout", lambda: str(w.root))
    w.mp.setattr(mission, "read_brief", lambda root: ("brief", ""))
    w.d._active_notifications["old"] = {
        "hook": "StopFailure", "error_kind": "rate_limit", "message": "x"}
    w.d._mission["brief_digest"] = "old-brief"
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    record = w.d._mission
    digest = mission.brief_digest("brief")
    assert record["brief_digest"] == digest
    assert record["rules_digest"] == w.d._rules_digest_for(
        "lead", digest, dispatch.normalise_root(str(w.root)))
    assert record["handle"] == "h2" and record["session_id"] != "old"
    assert record["main_name"] == "Chief"
    assert [e["id"] for e in record["extras"]] == ["t1"]
    assert record["extras"][0]["name"] == "Side"
    assert w.pty.closed == ["h1"]
    assert w.spawned[0]["argv"][-1].startswith("You are taking over work")
    assert w.kinds() == ["session_handed_off"]
    assert w.events[0][1]["detail"]["kind"] == "mission"


@pytest.mark.asyncio
async def test_a_mission_tab_keeps_its_id_and_name_when_replaced(world):
    w = world
    w.d._mission = {"handle": "h0", "root": str(w.root), "session_id": "main-sid",
                    "main_name": "Chief",
                    "extras": [{"id": "t1", "handle": "h1", "root": str(w.root),
                                "session_id": "old", "name": "Side"}]}
    w._session("old", origin.stamp("mission"))
    w.pty.add(FakeTerm("h1", mission.PTY_NAME, 4242, "old"))
    import dark_army_daemon.daemon_board as db
    w.mp.setattr(db, "_find_own_checkout", lambda: str(w.root))
    w.mp.setattr(mission, "read_brief", lambda root: ("brief", ""))
    w.d._active_notifications["old"] = {
        "hook": "StopFailure", "error_kind": "rate_limit", "message": "x"}
    w.d._mission["brief_digest"] = "old-brief"
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    tab = w.d._mission["extras"][0]
    assert tab["rules_digest"] == w.d._rules_digest_for(
        "lead", mission.brief_digest("brief"),
        dispatch.normalise_root(str(w.root)))
    assert w.d._mission["brief_digest"] == "old-brief"
    assert tab["id"] == "t1" and tab["name"] == "Side"
    assert tab["handle"] == "h2" and tab["session_id"] != "old"
    assert w.d._mission["session_id"] == "main-sid"
    assert w.pty.closed == ["h1"]
    assert w.events[0][1]["detail"]["kind"] == "mission_tab"


def test_a_tab_is_found_by_its_session_and_keeps_its_id(world):
    w = world
    w.d._mission = {"handle": "h1", "session_id": "main-sid", "extras": [
        {"id": "t1", "handle": "hx", "session_id": "tab-sid", "name": "Side"}]}
    assert w.d._handoff_kind_of("tab-sid") == ("mission_tab", "tab:t1", None)
    assert w.d._handoff_kind_of("main-sid")[0] == "mission"
    assert w.d._handoff_kind_of("nobody")[0] == ""


@pytest.mark.asyncio
async def test_the_switch_off_opens_nothing_and_changes_no_argv(world):
    w = world
    w.run_card()
    w.d.account_handoff_enabled = False
    snap = {"running": [w.row()]}
    w.d._decide_account_handoffs(snap)
    await w.flush()
    assert "handoff_line" not in snap["running"][0]
    assert w.spawned == [] and w.typed == []
    assert not w.d._handoff_policy().seen("old")


@pytest.mark.asyncio
async def test_nothing_advances_while_a_permission_prompt_is_open(world):
    w = world
    w.run_card()
    w.d._prompts_by_session = lambda: {"old": {"id": "p1"}}
    w.d._decide_account_handoffs({"running": [w.row()]})
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    await w.flush()
    assert w.typed == [] and w.spawned == []


@pytest.mark.asyncio
async def test_a_session_outside_dark_armys_terminals_is_not_handed_off(world):
    w = world
    w.run_card()
    w.pty.terms.clear()
    w.d._decide_account_handoffs({"running": [w.row()]})
    assert not w.d._handoff_policy().seen("old")


def test_the_limit_resume_skips_a_session_the_handoff_owns(world):
    w = world
    w.run_card()
    w.d._active_notifications["old"] = {
        "hook": "StopFailure", "error_kind": "rate_limit",
        "message": "limit reached|1000000000"}
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    assert w.d._handoff_policy().owns("old")
    snap = {"waiting": [w.row()]}
    w.d._decide_limit_resumes(snap)
    assert snap["waiting"][0]["limit_resume_at"] is None
    assert w.d._limit_resume_queue == []
    assert "old" not in w.d.__dict__["_limit_resume"]._episodes


def test_the_reply_to_the_ask_is_withheld_only_while_asked(world):
    w = world
    w.run_card()
    assert w.d._handoff_reply("old", {"last_assistant_message": ah.MARKER}) is False
    w.d._decide_account_handoffs({"running": [w.row()]})
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    # Asked: only a reply that carries the marker is withheld.
    assert w.d._handoff_reply("old", {"last_assistant_message": "unrelated"}) is False
    assert w.d._handoff_reply("old", {"last_assistant_message": ah.MARKER + "x"}) is True
    assert w.d._handoff_reply("someone-else") is False


def test_a_second_ask_is_not_typed_when_a_person_typed_first(world):
    w = world
    w.run_card()
    w.d._decide_account_handoffs({"running": [w.row()]})
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    w.d._prompt_submits["old"] = 2           # the ask and a person
    snap = {"sleeping": [w.row()]}
    w.d._decide_account_handoffs(snap)
    ep = w.d._handoff_policy().episode("old")
    assert ep.fail_reason == ""
    assert ep.state == ah.PAUSED
    assert snap["sleeping"][0]["handoff_line"].endswith(
        "waiting until you have finished")
    assert snap["sleeping"][0]["handoff_line"] == \
        "Handing off to Work: waiting until you have finished"
    assert len(w.d._handoff_queue_list()) == 1      # only the one ask


@pytest.mark.asyncio
async def test_an_ask_refused_for_a_draft_waits_and_closes_nothing(
        world, monkeypatch):
    w = world
    w.run_card()

    async def draft(*a, **k):
        return False

    monkeypatch.setattr(w.d, "_input_line_ready", draft)
    w.d._decide_account_handoffs({"running": [w.row()]})
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    await w.flush()
    assert w.d._handoff_policy().episode("old").state == ah.PAUSED
    monkeypatch.setattr(ah, "BRIEF_TIMEOUT_SECONDS", 0.0)
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    await w.flush()
    assert w.typed == [] and w.spawned == [] and w.closed == []


@pytest.mark.asyncio
async def test_account_handoff_now_marks_only_hosted_claude_sessions(world):
    w = world
    w.run_card()
    w._session("stranger", "")
    w.d._session_states["codexy"] = {"provider": "codex", "pid": 1}
    w.pty.add(FakeTerm("h9", "codex", 77, "codexy"))
    ok, words = await w.d.account_handoff_now()
    assert ok and words == "Handing off 1 session to Work"
    assert w.d._handoff_manual_set() == {"old"}
    w.d.account_handoff_enabled = False
    assert await w.d.account_handoff_now() == (False, "Turn on hand-off first")


@pytest.mark.asyncio
async def test_a_manual_handoff_ignores_the_thresholds(world):
    w = world
    w.run_card()
    w.d._account_ledger["main"]["reading"] = dict(
        MAIN_READING, five_hour_pct=5.0)
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    assert not w.d._handoff_policy().seen("old")
    await w.d.account_handoff_now()
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    ep = w.d._handoff_policy().episode("old")
    assert ep is not None and ep.mode == "manual"


def test_the_journal_declares_the_three_steps(world):
    from dark_army_daemon import action_journal
    assert set(action_journal.ACTIONS["account_handoff"]) == {
        "ask", "spawn", "close"}
    assert all(v == action_journal.NEVER
               for v in action_journal.ACTIONS["account_handoff"].values())


def test_hand_over_run_moves_only_a_card_still_on_the_old_session(world):
    w = world
    w.run_card()
    before = w.store.get(w.cid)["revision"]
    card, detail = w.store.hand_over_run(w.cid, "old", "new", "Work")
    assert card["session_id"] == "new" and card["run_account"] == "Work"
    assert card["revision"] == before       # no person's change
    assert card["column_name"] == "in_progress" and detail == "handed over"
    # Not the old session any more: nothing is written.
    assert w.store.hand_over_run(w.cid, "old", "newer", "Side")[0] is None
    assert w.store.get(w.cid)["session_id"] == "new"
    # A card in Done is never rebound.
    w.store.update(w.cid, {"column_name": "done"})
    assert w.store.hand_over_run(w.cid, "new", "x", "Work")[0] is None


def test_handoff_argv_pins_the_session_id_after_the_executable_and_keeps_the_prompt_last():
    argv = dispatch.handoff_argv(["/bin/claude", "--model", "opus", "the prompt"],
                                 "uuid-1")
    assert argv == ["/bin/claude", "--session-id", "uuid-1", "--model", "opus",
                    "the prompt"]
    assert dispatch.handoff_argv(argv, "uuid-2") == argv
    assert dispatch.handoff_argv([], "x") == []


# ── review fixes: consent while a hand-off runs ──────────────────────────

def _limit(w):
    w.d._active_notifications["old"] = {
        "hook": "StopFailure", "error_kind": "rate_limit", "message": "x"}


@pytest.mark.asyncio
async def test_switching_off_mid_launch_closes_the_new_pane_and_keeps_the_old(world):
    w = world
    w.run_card()
    real = w._spawn

    async def spawn_then_off(root, argv, name, **kw):
        out = await real(root, argv, name, **kw)
        w.d.account_handoff_enabled = False
        return out

    w.mp.setattr(dispatch, "spawn_local", spawn_then_off)
    _limit(w)
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    assert w.pty.closed == ["h2"] and w.closed == []
    assert w.store.get(w.cid)["session_id"] == "old"
    assert w.events[0][1]["detail"]["reason"] == "switched_off"


def _spawn_typed_once(w, submits=1, times=1):
    """A spawn after which the person types to the old session `times` times."""
    real = w._spawn
    left = {"n": times}

    async def spawn_then_typed(root, argv, name, **kw):
        out = await real(root, argv, name, **kw)
        if left["n"] > 0:
            left["n"] -= 1
            w.d._prompt_submits["old"] = int(
                w.d._prompt_submits.get("old", 0)) + submits
        return out

    w.mp.setattr(dispatch, "spawn_local", spawn_then_typed)


@pytest.mark.asyncio
async def test_typing_mid_launch_closes_the_new_pane_and_retries(world, monkeypatch):
    w = world
    w.run_card()
    _spawn_typed_once(w)
    _limit(w)
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    # The new pane is closed, the card stays, nothing is logged, it waits.
    assert w.pty.closed == ["h2"] and w.closed == []
    assert w.store.get(w.cid)["session_id"] == "old"
    assert w.events == []
    policy = w.d._handoff_policy()
    assert policy.episode("old").state == ah.PAUSED and policy.owns("old")
    assert len(w.spawned) == 1
    # Quiet long enough: the second try finishes the move.
    monkeypatch.setattr(ah, "QUIET_SECONDS", 0.0)
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    assert len(w.spawned) == 2
    assert w.kinds() == ["session_handed_off"]
    assert w.events[0][1]["detail"]["tries"] == 2
    new_sid = w.spawned[1]["argv"][w.spawned[1]["argv"].index("--session-id") + 1]
    assert w.store.get(w.cid)["session_id"] == new_sid
    names = sorted(p.name for p in paths.HANDOFFS_DIR.glob("*.md"))
    assert len(names) == 2
    assert names[0].endswith("-2.md") or names[1].endswith("-2.md")


@pytest.mark.asyncio
async def test_typing_after_the_ask_pauses_then_retries_and_hands_off(
        world, monkeypatch):
    w = world
    w.run_card()
    w.d._decide_account_handoffs({"running": [w.row()]})
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    await w.flush()
    assert len(w.typed) == 1
    w.d._prompt_submits["old"] = 3           # the ask and the person, twice
    snap = {"sleeping": [w.row()]}
    w.d._decide_account_handoffs(snap)
    await w.flush()
    assert snap["sleeping"][0]["handoff_line"].endswith(
        "waiting until you have finished")
    assert w.events == [] and len(w.typed) == 1
    # About two quiet minutes later (the clock is the policy's own constant).
    monkeypatch.setattr(ah, "QUIET_SECONDS", 0.0)
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    await w.flush()
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    await w.flush()
    assert len(w.typed) == 2
    w.d._prompt_submits["old"] = 4           # the second ask
    w.reply_with(BRIEF)
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    await w.flush()
    assert len(w.spawned) == 1
    assert w.kinds() == ["session_handed_off"]
    assert w.events[0][1]["detail"]["tries"] == 2
    assert w.store.get(w.cid)["run_account"] == "Work"


@pytest.mark.asyncio
async def test_the_third_interruption_logs_person_typed_with_tries_and_step(world):
    w = world
    w.run_card()
    _spawn_typed_once(w)
    _limit(w)
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    w.d._handoff_policy().episode("old").tries = ah.MAX_TRIES
    await w.flush()
    assert w.pty.closed == ["h2"] and w.closed == []
    assert w.kinds() == ["session_handoff_failed"]
    assert w.events[0][1]["detail"] == {
        "kind": "card", "mode": "rate_limit", "reason": "person_typed",
        "tries": 3, "step": "report"}
    assert not w.d._handoff_policy().owns("old")


@pytest.mark.asyncio
async def test_a_policy_side_timeout_is_logged_once(world):
    w = world
    w.run_card()
    w.d._decide_account_handoffs({"running": [w.row()]})
    ep = w.d._handoff_policy().episode("old")
    assert ep.state == ah.ARMED
    ep.opened_at -= ah.GIVE_UP_SECONDS + 1
    w.d._decide_account_handoffs({"running": [w.row()]})
    assert w.kinds() == ["session_handoff_failed"]
    assert w.events[0][1]["detail"] == {
        "kind": "card", "mode": "five_hour", "reason": "timed_out",
        "tries": 1, "step": "armed"}
    w.d._decide_account_handoffs({"running": [w.row()]})
    assert w.kinds() == ["session_handoff_failed"]


@pytest.mark.asyncio
async def test_a_person_typing_after_the_bind_is_not_retried(world, monkeypatch):
    w = world
    w.run_card()
    real_bind = w.d._handoff_bind

    async def bind_then_typed(ep, card, spawned):
        out = await real_bind(ep, card, spawned)
        w.d._prompt_submits["old"] = 9
        return out

    monkeypatch.setattr(w.d, "_handoff_bind", bind_then_typed)
    _limit(w)
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    assert w.kinds() == ["session_handoff_failed"]
    detail = w.events[0][1]["detail"]
    assert detail["reason"] == "person_typed" and detail["step"] == "close"
    assert w.d._handoff_policy().episode("old").state == ah.GAVE_UP
    assert w.closed == []
    monkeypatch.setattr(ah, "QUIET_SECONDS", 0.0)
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    assert len(w.spawned) == 1


def _pause_old(w):
    w.d._decide_account_handoffs({"running": [w.row()]})
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    w.d._prompt_submits["old"] = 3
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    assert w.d._handoff_policy().episode("old").state == ah.PAUSED


def test_the_limit_resume_stays_off_a_paused_session(world):
    w = world
    w.run_card()
    _pause_old(w)
    _limit(w)
    snap = {"waiting": [w.row()]}
    w.d._decide_limit_resumes(snap)
    assert snap["waiting"][0]["limit_resume_at"] is None
    assert w.d._limit_resume_queue == []


def test_a_paused_episode_holds_the_one_slot(world):
    w = world
    w.run_card()
    _pause_old(w)
    # A second card run on the same account, past its threshold too.
    card, _ = w.store.create({
        "title": "other", "project": "proj", "root": str(w.root),
        "prompt": "go", "tool": "claude", "column_name": "backlog"})
    w.store.bind_session(card["id"], "old2")
    w.d._board_state = {"cards": [w.store.get(w.cid), w.store.get(card["id"])]}
    w._session("old2", origin.stamp("card-start", card["id"], ""))
    w.pty.add(FakeTerm("h3", "other", 4343, "old2"))
    snap = {"running": [w.row("old2")], "sleeping": [w.row()]}
    w.d._decide_account_handoffs(snap)
    assert w.d._handoff_policy().episode("old2") is None
    assert w.d._handoff_policy().in_flight() == 1


@pytest.mark.asyncio
async def test_a_prompt_opening_before_the_spawn_stops_it_and_says_why(world):
    w = world
    w.run_card()
    _limit(w)
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    w.d._prompts_by_session = lambda: {"old": {"id": "p"}}
    await w.flush()
    assert w.spawned == []
    assert w.events[0][1]["detail"]["reason"] == "prompt_open"


@pytest.mark.asyncio
async def test_the_limit_resume_stays_off_a_session_whose_switch_flipped_mid_launch(world):
    w = world
    w.run_card()
    _limit(w)
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    w.d.account_handoff_enabled = False
    snap = {"waiting": [w.row()]}
    w.d._decide_account_handoffs(snap)
    assert w.d._handoff_policy().owns("old")
    w.d._decide_limit_resumes(snap)
    assert snap["waiting"][0]["limit_resume_at"] is None


@pytest.mark.asyncio
async def test_a_prompt_that_met_the_limit_while_waiting_does_not_stop_the_move(world):
    """16 Dec 2026: a helper's hand-back woke an agent whose hand-off was
    waiting, the turn hit the limit, and the move stopped as `person_typed`."""
    w = world
    w.run_card()
    w.d._decide_account_handoffs({"running": [w.row()]})
    w.d._prompt_submits["old"] = 1
    _limit(w)
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    assert len(w.spawned) == 1
    assert w.d._handoff_policy().episode("old").fail_reason == ""


_PROMPT = {"event": "dismiss", "hook": "UserPromptSubmit",
           "session_id": "old", "provider": "claude"}


@pytest.mark.asyncio
async def test_dark_army_s_own_lines_are_not_counted_as_the_person(world):
    w = world
    w.run_card()
    w.d._session_states["old"]["state"] = "working"
    # A helper's hand-back is no submit at all.
    await w.d._handle_message({**_PROMPT, "machine_prompt": True})
    assert w.d._prompt_submits.get("old", 0) == 0
    await w.d._handle_message({**_PROMPT, "own_prompt": True})
    assert w.d._prompt_submits["old"] == 1
    assert w.d._handoff_submits("old") == 0
    await w.d._handle_message(_PROMPT)
    assert w.d._prompt_submits["old"] == 2
    assert w.d._handoff_submits("old") == 1
    w.d._forget_session("old", reason="closed")
    assert "old" not in w.d._prompt_submits
    assert "old" not in w.d._own_submits


async def _briefed_after_the_ask(w, **mark):
    """The ask is typed and taken, then a second line lands, then the brief."""
    w.run_card()
    w.d._session_states["old"]["state"] = "idle"
    w.d._decide_account_handoffs({"running": [w.row()]})
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    await w.flush()
    await w.d._handle_message(_PROMPT)                  # the ask
    await w.d._handle_message({**_PROMPT, **mark})
    w.reply_with(BRIEF)
    ep = w.d._handoff_policy().episode("old")
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    return ep


@pytest.mark.asyncio
async def test_a_briefing_after_the_ask_does_not_pause_the_move(world):
    w = world
    ep = await _briefed_after_the_ask(w, own_prompt=True)
    assert ep.state == ah.LAUNCHING
    assert w.d._handoff_consent(ep) == ""
    await w.flush()
    assert len(w.spawned) == 1


@pytest.mark.asyncio
async def test_a_persons_line_after_the_ask_still_pauses(world):
    w = world
    ep = await _briefed_after_the_ask(w)
    assert ep.state == ah.PAUSED
    await w.flush()
    assert w.spawned == []


@pytest.mark.asyncio
async def test_an_own_line_mid_launch_does_not_abort_it(world):
    w = world
    w.run_card()
    w.d._session_states["old"]["state"] = "idle"
    real = w._spawn

    async def spawn_then_briefed(root, argv, name, **kw):
        out = await real(root, argv, name, **kw)
        await w.d._handle_message({**_PROMPT, "own_prompt": True})
        return out

    w.mp.setattr(dispatch, "spawn_local", spawn_then_briefed)
    _limit(w)
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    assert w.pty.closed == []
    assert w.store.get(w.cid)["session_id"] != "old"
    assert w.kinds() == ["session_handed_off"]


@pytest.mark.asyncio
async def test_the_successor_is_recorded_as_a_run_so_both_halves_count(world):
    w = world
    w.run_card()
    seen = []
    w.d._record_outcome_binding = lambda card, sid, phase, late=False: seen.append(
        (card["id"], sid, phase, late))
    _limit(w)
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    assert len(seen) == 1 and seen[0][0] == w.cid
    assert seen[0][1] == w.store.get(w.cid)["session_id"]
    assert seen[0][2:] == ("implementation", False)


@pytest.mark.asyncio
async def test_an_unknown_card_model_falls_back_to_default(world):
    w = world
    w.run_card()
    w.store.update(w.cid, {"model": "not-a-model"})
    _limit(w)
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    argv = w.spawned[0]["argv"]
    # The unknown name never reaches the argv; the card runs on its role's
    # table model, the builder session's (`agent_models.ROLE_TABLE`).
    assert "not-a-model" not in argv
    assert argv[argv.index("--model") + 1] == (
        agent_models.SHIPPED["claude"]["main"])


def test_the_brief_file_is_never_written_through_a_link_or_over_a_file(world, tmp_path):
    w = world
    ep = ah.Episode(sid="s", kind="card", mode="five_hour", lineage="card:c",
                    to_id="ab12", to_label="Work", from_id="main",
                    from_label="Main", pct=None, opened_at=0.0,
                    episode_id="fixed")
    ep.own_brief = "# brief"
    w.d._handoff_write_brief(ep, None)
    with pytest.raises(FileExistsError):
        w.d._handoff_write_brief(ep, None)
    target = paths.HANDOFFS_DIR / "linked.md"
    os.symlink(tmp_path / "elsewhere", target)
    ep.episode_id = "linked"
    with pytest.raises(OSError):
        w.d._handoff_write_brief(ep, None)
    assert not (tmp_path / "elsewhere").exists()


@pytest.mark.asyncio
async def test_the_hand_off_prompt_is_checked_before_a_mission_spawn(world):
    w = world
    ep = ah.Episode(sid="s", kind="mission", mode="five_hour", lineage="mission",
                    to_id="ab12", to_label="Work", from_id="main",
                    from_label="Main", pct=None, opened_at=0.0)
    out = await w.d._handoff_spawn_mission(ep, "n", {"id": "ab12"}, "--model x")
    assert isinstance(out, str) and w.spawned == []


# ── a launch refused as busy waits and tries again ───────────────────────
# (plans/2026-12-21-handoff-retry-busy-launch.md)

COOLDOWN_WORDS = "that card was just started — give it a moment"


def _lead_agents(w, tab=False):
    import dark_army_daemon.daemon_board as db
    if tab:
        w.d._mission = {"handle": "h0", "root": str(w.root),
                        "session_id": "main-sid", "main_name": "Chief",
                        "extras": [{"id": "t1", "handle": "h1",
                                    "root": str(w.root), "session_id": "old",
                                    "name": "Side"}]}
    else:
        w.d._mission = {"handle": "h1", "root": str(w.root),
                        "session_id": "old", "opened_at": 1.0,
                        "main_name": "Chief", "extras": []}
    w._session("old", origin.stamp("mission"))
    w.pty.add(FakeTerm("h1", mission.PTY_NAME, 4242, "old"))
    w.mp.setattr(db, "_find_own_checkout", lambda: str(w.root))
    w.mp.setattr(mission, "read_brief", lambda root: ("brief", ""))
    w.d._active_notifications["old"] = {
        "hook": "StopFailure", "error_kind": "rate_limit", "message": "x"}


async def _refused_on_the_cooldown_then_retried(w, monkeypatch):
    w.d._mission_attempt = time.time()        # the other move, seconds ago
    snap = {"waiting": [w.row()]}
    w.d._decide_account_handoffs(snap)
    await w.flush()
    # Refused, not given up: nothing spawned, nothing failed, one slot held.
    assert w.spawned == [] and w.events == []
    policy = w.d._handoff_policy()
    ep = policy.episode("old")
    assert ep.state == ah.PAUSED and ep.retry_at > time.time()
    assert policy.owns("old")
    snap = {"waiting": [w.row()]}
    w.d._decide_account_handoffs(snap)
    assert "waiting for another start to finish" in snap["waiting"][0]["handoff_line"]
    # The cooldown passes and the wait is over.
    w.d._mission_attempt = time.time() - 60
    monkeypatch.setattr(ah, "BUSY_RETRY_SECONDS", 0.0)
    ep.retry_at = 1.0
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    assert len(w.spawned) == 1
    assert w.kinds() == ["session_handed_off"]
    detail = w.events[0][1]["detail"]
    assert detail["tries"] == 2 and detail["busy_retries"] == 1


@pytest.mark.asyncio
async def test_lead_agents_refused_on_the_cooldown_retries_and_hands_off(
        world, monkeypatch, caplog):
    w = world
    _lead_agents(w)
    with caplog.at_level("INFO", logger="dark-army.handoff"):
        await _refused_on_the_cooldown_then_retried(w, monkeypatch)
    assert (f'refused at spawn: "{COOLDOWN_WORDS}"; retrying in 30s'
            in caplog.text)
    assert w.d._mission["handle"] == "h2" and w.d._mission["session_id"] != "old"
    assert w.pty.closed == ["h1"]


@pytest.mark.asyncio
async def test_a_lead_agents_tab_refused_on_the_cooldown_retries_and_hands_off(
        world, monkeypatch):
    w = world
    _lead_agents(w, tab=True)
    await _refused_on_the_cooldown_then_retried(w, monkeypatch)
    tab = w.d._mission["extras"][0]
    assert tab["id"] == "t1" and tab["handle"] == "h2"
    assert tab["session_id"] != "old"
    assert w.pty.closed == ["h1"]


@pytest.mark.asyncio
async def test_a_card_run_refused_as_busy_gives_up_after_max_tries(
        world, monkeypatch, caplog):
    w = world
    w.run_card()
    _limit(w)
    monkeypatch.setattr(ah, "BUSY_RETRY_SECONDS", 0.0)
    w.d._launch_inflight = lambda cards: [{"project": "proj"}]
    with caplog.at_level("INFO", logger="dark-army.handoff"):
        for _ in range(ah.MAX_TRIES + 2):
            w.d._decide_account_handoffs({"waiting": [w.row()]})
            await w.flush()
            ep = w.d._handoff_policy().episode("old")
            if ep.retry_at:
                ep.retry_at = 1.0
    assert w.spawned == []
    assert w.kinds() == ["session_handoff_failed"]
    assert w.events[0][1]["detail"] == {
        "kind": "card", "mode": "rate_limit", "reason": "launch_refused",
        "tries": 3, "step": "spawn", "busy_retries": 2}
    assert not w.d._handoff_policy().owns("old")
    assert "giving up after try 3 of 3" in caplog.text


@pytest.mark.asyncio
async def test_a_permanent_refusal_still_gives_up_at_once(world, caplog):
    w = world
    w.run_card()
    _limit(w)
    w.mp.setattr(dispatch, "resolve_executable", lambda tool: None)
    with caplog.at_level("INFO", logger="dark-army.handoff"):
        w.d._decide_account_handoffs({"waiting": [w.row()]})
        await w.flush()
    assert w.kinds() == ["session_handoff_failed"]
    detail = w.events[0][1]["detail"]
    assert detail["reason"] == "launch_refused" and detail["tries"] == 1
    assert "busy_retries" not in detail
    assert not w.d._handoff_policy().owns("old")
    assert any(r.getMessage().endswith("not retried") for r in caplog.records)


@pytest.mark.asyncio
async def test_a_limited_session_with_no_room_is_logged_once(world, caplog):
    w = world
    w.run_card()
    _limit(w)
    w.d._account_ledger["ab12"]["reading"] = dict(
        WORK_READING, five_hour_pct=100.0, seven_day_pct=100.0)
    with caplog.at_level("INFO", logger="dark-army.handoff"):
        w.d._decide_account_handoffs({"waiting": [w.row()]})
        w.d._decide_account_handoffs({"waiting": [w.row()]})
    lines = [r.getMessage() for r in caplog.records
             if "not moved" in r.getMessage()]
    assert len(lines) == 1
    assert "no account has room" in lines[0]
    assert "Work" in lines[0] and "100" in lines[0]
    assert w.d._handoff_policy().episode("old") is None


@pytest.mark.asyncio
async def test_a_local_switch_refused_as_busy_is_not_retried(world, monkeypatch):
    w = world
    w.d.account_handoff_enabled = False
    w.d.launch_accounts_enabled = False
    w.d._local_reading = {"up": True, "models": [{"name": "qwen3:8b"}]}
    w.run_card()
    _limit(w)
    monkeypatch.setattr(ah, "BUSY_RETRY_SECONDS", 0.0)
    w.d._launch_inflight = lambda cards: [{"project": "proj"}]
    ok, _ = await w.d.switch_to_local("old")
    assert ok
    await w.flush()
    ep = w.d._handoff_policy().episode("old")
    assert ep.state == ah.GAVE_UP and ep.fail_reason == "launch_refused"
    assert w.kinds() == ["session_switch_local_failed"]
    assert ep.busy_retries == 0 and ep.retry_at == 0.0


@pytest.mark.asyncio
async def test_a_retry_that_raises_before_its_spawn_is_not_read_as_busy(
        world, monkeypatch):
    """The busy test reads this try's refusal only: a retry that raises
    before it reaches the spawn gives up, never waits again on the last
    try's sentence."""
    w = world
    _lead_agents(w)
    w.d._mission_attempt = time.time()
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    ep = w.d._handoff_policy().episode("old")
    assert ep.state == ah.PAUSED and ep.refusal == COOLDOWN_WORDS

    def boom(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(w.d, "_handoff_write_brief", boom)
    ep.retry_at = 1.0
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    assert w.spawned == []
    assert w.kinds() == ["session_handoff_failed"]
    detail = w.events[0][1]["detail"]
    assert detail["reason"] == "launch_refused" and detail["busy_retries"] == 1
    assert not w.d._handoff_policy().owns("old")


# ── what waits for a moving Chief Agent or Lead, and what follows ────────
# (plans/2026-12-28-early-account-move-chief-lead-1-carry-over.md)


def _moving_tab(w, **entry):
    """A tab of Lead Agents' record on session `old`, asked for its brief."""
    import dark_army_daemon.daemon_board as db
    w.d._mission = {"handle": "h0", "root": str(w.root),
                    "session_id": "main-sid", "main_name": "Lead",
                    "extras": [{"id": "t1", "handle": "h1",
                                "root": str(w.root), "session_id": "old",
                                "name": "Side", **entry}]}
    w._session("old", origin.stamp("mission"))
    w.pty.add(FakeTerm("h1", mission.PTY_NAME, 4242, "old"))
    w.mp.setattr(db, "_find_own_checkout", lambda: str(w.root))
    w.mp.setattr(mission, "read_brief", lambda root: ("brief", ""))
    w.mp.setattr(chief, "read_brief", lambda root: ("brief", ""))


async def _ask(w):
    w.d._decide_account_handoffs({"running": [w.row()]})
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    await w.flush()
    w.d._prompt_submits["old"] = 1            # the ask, taken as a prompt
    w.reply_with(BRIEF)


async def _move(w):
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    await w.flush()
    return w.d._mission["extras"][0]["session_id"]


@pytest.mark.asyncio
async def test_the_chief_moves_as_himself_and_his_held_lines_follow(world):
    w = world
    _moving_tab(w, chief=True)
    delivered = []

    async def deliver(bob, text):
        delivered.append((bob, text))
        return True

    w.d._chief_deliver = deliver
    await _ask(w)
    state = w.d._chief_state()
    state.update(sid="old", cards={}, wait={})
    w.d._chief_gather(state, ["an update for him", chief.RULES_LINE], 0.0)
    await w.d._chief_pass(time.time())
    assert delivered == [] and "an update for him" in state["lines"]
    new_sid = await _move(w)
    assert chief.AGENT_NAME in w.spawned[0]["argv"]
    assert state["sid"] == new_sid and "an update for him" in state["lines"]
    assert chief.RULES_LINE not in state["lines"]      # he opened on them
    await w.d._chief_pass(time.time())
    assert delivered == []                  # his opening turn is not over
    w.d._agents_snapshot_cache = {
        "sleeping": [{"session_id": new_sid, "last_text": "on it"}]}
    await w.d._chief_pass(time.time())
    assert delivered[0][0] == new_sid
    assert "an update for him" in delivered[0][1]


@pytest.mark.asyncio
async def test_a_delegation_waits_while_the_lead_is_moved(world, monkeypatch):
    w = world
    _moving_tab(w)
    sent = []

    async def send(session_id, sid, target, text, label, **kw):
        sent.append((sid, text))
        return True, ""

    w.d._delegate_send = send
    w.d._reconciled_categories = lambda: SimpleNamespace(
        get=lambda *_: "sleeping")
    assert w.d._delegate_ready("old", addressed=True)
    await _ask(w)
    assert not w.d._delegate_ready("old", addressed=True)
    now = time.time()
    state = w.d._chief_state()
    item = {"text": "next job", "at": now, "conv": "old", "tied": True,
            "kind": "handoff", "now": True, "cards": None}
    line = [item]
    await w.d._delegate_mid_turn("chief-sid", "old", "mission", "Side", line)
    assert line == [item] and sent == []
    w.d._chief_session_id = lambda: "chief-sid"
    await w.d._lead_wait_nudge("t1", "old", line)
    assert not state["wait_checked"]        # not even looked at
    state.setdefault("queued", {})["t1"] = [dict(item, now=False)]
    # A long brief reaches the row cut, its marker gone with the start.
    cut = ss._tail_prose(BRIEF + "\nmore" * 2000)
    assert ah.MARKER not in cut
    w.d._agents_snapshot_cache = {
        "sleeping": [{"session_id": "old", "last_text": cut}]}
    # The brief it writes is neither a later report nor the answer owed.
    state["follow_ups"] = {"old": {"target": "mission", "at": now,
                                   "count": 0, "typed": 0, "route": ""}}
    assert w.d._chief_asks(state, now=now) == []
    state["delegations"]["old"] = {"target": "mission", "at": now,
                                   "before": "", "submits": 0,
                                   "seen_working": True}
    assert w.d._chief_answers(state, now) == []
    # Given up, the brief closes the hand-off: the tab is not held for hours.
    ep = w.d._handoff_policy().episode("old")
    owed = dict(state["delegations"]["old"])
    ep.state = ah.GAVE_UP
    assert w.d._chief_answers(state, now) and not state["delegations"]
    ep.state = ah.ASKED
    state["delegations"]["old"] = owed
    state["follow_ups"] = {"old": {"target": "mission", "at": now,
                                   "count": 0, "typed": 0, "route": ""}}
    # A question it left with the person stays its own.
    state["open_asks"] = [{"id": "q1", "source": "delegate",
                           "session_id": "old", "question": "Which one?"}]
    state["told"] = {"old": ["d1"]}
    new_sid = await _move(w)
    assert state["open_asks"][0]["session_id"] == new_sid
    assert state["told"] == {new_sid: ["d1"]}
    assert state["queued"]["t1"][0]["conv"] == new_sid
    assert list(state["delegations"]) == [new_sid]
    assert list(state["follow_ups"]) == [new_sid]
    # Its opening prompt, however late its hook lands, spends neither.
    assert w.d._chief_follow_up(state, new_sid, now) is None  # no row yet
    state["follow_ups"][new_sid] = {"target": "mission", "at": now,
                                    "count": 0, "typed": 1, "route": ""}
    # Nothing is typed until its opening turn is over.
    assert not w.d._delegate_ready(new_sid, addressed=True)
    await w.d._delegate_mid_turn("chief-sid", new_sid, "mission", "Side", line)
    assert line == [item] and sent == []
    w.d._agents_snapshot_cache = {
        "sleeping": [{"session_id": new_sid, "last_text": "on it"}]}
    assert w.d._chief_follow_up(state, new_sid, now)
    assert state["delegations"].pop(new_sid)["submits"] == 0
    real = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda _s: real(0))
    await w.d._delegate_queued("chief-sid", "mission", "t1")
    assert sent == [(new_sid, "next job")]
    assert not any("cleared" in str(n)
                   for n in state["lines"] + state["held_notes"])


@pytest.mark.asyncio
async def test_a_report_on_the_row_when_the_lead_is_asked_reaches_him(world):
    """The ask's turn and the brief replace the row's words, so a finished
    report is taken before the ask is typed."""
    w = world
    _moving_tab(w)
    w.d._mission["extras"].append(
        {"id": "c1", "handle": "h9", "root": str(w.root),
         "session_id": "bob", "name": "Chief Agent", "chief": True})
    w.pty.add(FakeTerm("h9", mission.PTY_NAME, 777, "bob"))
    state = w.d._chief_state()
    state.update(sid="bob", cards={}, wait={})
    state["delegations"]["old"] = {
        "target": "mission", "at": time.time(), "before": "", "submits": 0,
        "seen_working": True, "label": "Side"}
    w.d._prompt_submits["old"] = 1            # the hand-off's own prompt
    w.d._agents_snapshot_cache = {"sleeping": [
        {"session_id": "old", "last_text": "The job is finished."}]}
    w.d._decide_account_handoffs({"running": [w.row()]})
    w.d._decide_account_handoffs({"sleeping": [w.row()]})
    await w.flush()
    assert w.typed and "old" not in state["delegations"]
    assert any("The job is finished." in line for line in state["lines"])
    # The ask is Dark Army's own prompt, not a later turn of the Lead's.
    assert state["follow_ups"]["old"]["typed"] == 2


@pytest.mark.asyncio
async def test_the_lead_keeps_its_face_across_the_move(world, monkeypatch):
    w = world
    _lead_agents(w, tab=True)
    alpha, bravo = identity.LEAD_FACES[:2]
    assert w.d._identities.claim_face("old", alpha)
    spawn = dispatch.spawn_local

    async def spawn_and_name(root, argv, name, **kw):
        out = await spawn(root, argv, name, **kw)
        new_sid = argv[argv.index("--session-id") + 1]
        assert w.d._identities.claim_face(new_sid, bravo)
        return out

    monkeypatch.setattr(dispatch, "spawn_local", spawn_and_name)
    w.d._decide_account_handoffs({"waiting": [w.row()]})
    await w.flush()
    new_sid = w.d._mission["extras"][0]["session_id"]
    assert new_sid != "old"
    assert w.d._identities.assigned()[new_sid] == alpha


# ── before the limit: the Chief Agent and Lead Agents ────────────────────
# (plans/2026-12-28-early-account-move-chief-lead-2-early-move.md)


def _near(w, five=82.0, work=10.0, **over):
    """Main nearing its five-hour limit, Work with room; the tab's category
    is what `w.category` says."""
    w.category = "sleeping"
    w.d._account_ledger["main"]["reading"] = dict(
        MAIN_READING, five_hour_pct=five, **over)
    w.d._account_ledger["ab12"]["reading"] = dict(
        WORK_READING, five_hour_pct=work)
    w.d._reconciled_categories = lambda: SimpleNamespace(
        get=lambda *_: w.category)


def _early_tab(w, five=82.0, **entry):
    _moving_tab(w, **entry)
    _near(w, five=five)


async def _tick(w, category="sleeping", sid="old"):
    snap = {category: [w.row(sid)]}
    w.d._decide_account_handoffs(snap)
    await w.flush()
    return snap[category][0].get("handoff_line", "")


async def _quiet_ask(w):
    """The quiet wait is over at once: one tick to start it, one to ask."""
    w.mp.setattr(ah, "QUIET_SECONDS", 0.0)
    await _tick(w)
    await _tick(w)
    w.d._prompt_submits["old"] = 1            # the ask, taken as a prompt
    w.reply_with(BRIEF)


@pytest.mark.asyncio
async def test_early_a_lead_tab_at_82_moves_to_the_roomiest_account(world):
    w = world
    _early_tab(w)
    await _tick(w, "running")
    assert w.typed == []
    assert await _tick(w) == (
        "Moving to Work before the limit: waiting for a quiet moment")
    await _tick(w)
    assert w.typed == []                      # not quiet for long enough
    await _quiet_ask(w)
    assert len(w.typed) == 1 and ah.MARKER in w.typed[0]
    await _tick(w, "running")
    assert w.spawned == []                    # still writing its notes
    new_sid = await _move(w)
    assert len(w.spawned) == 1
    argv = w.spawned[0]["argv"]
    assert argv[:2] == ["/usr/bin/env",
                        f"CLAUDE_CONFIG_DIR={os.path.realpath(w.work)}"]
    assert "was nearing its limit" in argv[-1]
    entry = w.d._mission["extras"][0]
    assert new_sid != "old" and (entry["id"], entry["name"]) == ("t1", "Side")
    detail = dict(w.events)
    assert detail["session_handed_off"]["detail"]["mode"] == "approaching"
    assert detail["session_moved_early"]["detail"] == {
        "kind": "lead_tab", "outcome": "moved", "window": "five_hour",
        "margin": 72, "tries": 1}
    assert await _tick(w, sid=new_sid) == (
        "Took over from Main at 82% of five hours, before its limit")


@pytest.mark.asyncio
async def test_early_the_chief_moves_as_himself_and_his_held_lines_follow(world):
    w = world
    _early_tab(w, chief=True)
    delivered = []

    async def deliver(bob, text):
        delivered.append((bob, text))
        return True

    w.d._chief_deliver = deliver
    await _quiet_ask(w)
    state = w.d._chief_state()
    state.update(sid="old", cards={}, wait={})
    w.d._chief_gather(state, ["an update for him"], 0.0)
    await w.d._chief_pass(time.time())
    assert delivered == []
    new_sid = await _move(w)
    assert chief.AGENT_NAME in w.spawned[0]["argv"]
    assert state["sid"] == new_sid and "an update for him" in state["lines"]
    assert dict(w.events)["session_moved_early"]["detail"]["kind"] == "chief"


@pytest.mark.asyncio
async def test_early_no_move_without_margin_or_with_an_unknown_reading(world):
    w = world
    _early_tab(w)
    for work in ({"five_hour_pct": 63.0}, {}):
        w.d._account_ledger["ab12"]["reading"] = work
        assert await _tick(w) == ""
        assert w.d._handoff_policy().episode("old") is None
    # A resting move is let go when the reason for it goes.
    _near(w)
    await _tick(w)
    assert w.d._handoff_policy().episode("old") is not None
    _near(w, work=70.0)
    assert await _tick(w) == ""
    assert w.d._handoff_policy().episode("old") is None
    assert w.typed == [] and w.events == []


@pytest.mark.asyncio
async def test_early_never_while_a_question_prompt_or_unread_reply_is_open(world):
    w = world
    _early_tab(w)
    w.mp.setattr(ah, "QUIET_SECONDS", 0.0)

    async def ticks(category="sleeping"):
        for _ in range(3):
            await _tick(w, category)
        assert w.typed == [] and w.spawned == []

    await ticks("running")
    await ticks("waiting")
    w.d._pending_questions["old"] = {"question": "which?"}
    await ticks()
    w.d._pending_questions.clear()
    w.d._questions["old"] = {"id": "q", "text": "which?"}
    await ticks()
    w.d._questions.clear()
    w.d._active_notifications["old"] = {"hook": "Stop", "message": "done"}
    await ticks()
    w.d._active_notifications.clear()
    w.mp.setattr(w.d, "_prompts_by_session", lambda: {"old": [{}]})
    await ticks()
    w.mp.setattr(w.d, "_prompts_by_session", lambda: {})
    w.d._chief_state()["delegations"]["old"] = {"target": "mission"}
    assert w.d._handoff_policy().episode("old") is not None
    await ticks()                             # a hand-off of the Chief's open
    assert w.d._handoff_policy().episode("old") is None
    w.d._chief_state()["delegations"].clear()
    w.d._input_draft = lambda sid="", handle="": True     # words unsent
    await ticks()
    assert w.d._handoff_policy().episode("old").state == ah.ARMED


@pytest.mark.asyncio
async def test_early_turn_running_at_spawn_pauses_and_closes_nothing_old(world):
    w = world
    _early_tab(w)
    await _quiet_ask(w)
    spawn = dispatch.spawn_local

    async def spawn_as_a_watch_begins(root, argv, name, **kw):
        w.category = "running"
        return await spawn(root, argv, name, **kw)

    w.mp.setattr(dispatch, "spawn_local", spawn_as_a_watch_begins)
    await _move(w)
    ep = w.d._handoff_policy().episode("old")
    assert ep.state == ah.PAUSED
    assert await _tick(w, "running") == (
        "Moving to Work before the limit: waiting until the agent has "
        "finished its step")
    assert w.pty.closed == ["h2"] and not w.pty.terms["h1"].exited
    assert w.d._mission["extras"][0]["session_id"] == "old"
    assert "session_moved_early" not in w.kinds()


@pytest.mark.asyncio
async def test_early_not_needed_when_the_source_reset_before_the_launch(world):
    w = world
    _early_tab(w)
    await _quiet_ask(w)
    write = w.d._handoff_write_brief

    def reset_then_write(ep, card):
        _near(w, five=5.0)
        return write(ep, card)

    w.mp.setattr(w.d, "_handoff_write_brief", reset_then_write)
    await _move(w)
    assert w.spawned == []
    assert dict(w.events)["session_moved_early"]["detail"] == {
        "kind": "lead_tab", "outcome": "failed", "window": "five_hour",
        "margin": 72, "tries": 1, "reason": "not_needed"}
    # A move that gave up never holds back the limit's own.
    w.mp.setattr(w.d, "_handoff_write_brief", write)
    _near(w, five=100.0)
    w.d._session_states["old"]["transcript_path"] = ""     # Main's own again
    w.d._active_notifications["old"] = {
        "hook": "StopFailure", "error_kind": "rate_limit", "message": "x"}
    await _tick(w, "waiting")
    ep = w.d._handoff_policy().episode("old")
    assert len(w.spawned) == 1


@pytest.mark.asyncio
async def test_early_does_not_move_back_before_the_left_account_resets(world):
    w = world
    _early_tab(w)
    await _quiet_ask(w)
    new_sid = await _move(w)
    policy = w.d._handoff_policy()
    policy._lineage["tab:t1"] -= ah.LINEAGE_COOLDOWN_SECONDS + 1
    _near(w, five=0.0, work=85.0)
    w.d._session_account = lambda sid: "ab12"
    await _tick(w, sid=new_sid)
    assert policy.episode(new_sid) is None
    policy._left["tab:t1"]["main"] = time.time() - 1
    await _tick(w, sid=new_sid)
    assert policy.episode(new_sid).to_id == "main"


@pytest.mark.asyncio
async def test_early_switch_off_or_master_off_opens_nothing(world):
    w = world
    _early_tab(w)
    for name in ("account_early_move_enabled", "launch_accounts_enabled"):
        setattr(w.d, name, False)
        assert await _tick(w) == ""
        assert w.d._handoff_policy().episode("old") is None
        setattr(w.d, name, True)
    # Switched off over a resting move, it goes.
    await _tick(w)
    w.d.account_early_move_enabled = False
    await _tick(w)
    assert w.d._handoff_policy().episode("old") is None
    # "Hand off running sessions now" outranks a resting move.
    w.d.account_early_move_enabled = True
    await _tick(w)
    ok, _words = await w.d.account_handoff_now()
    assert ok
    await _tick(w)
    policy = w.d._handoff_policy()
    assert policy.episode("old").mode == "manual"
    # So does the hand-off switch's own move, once a working tab passes the
    # person's limit: a busy one may never be quiet for two minutes.
    policy._episodes.clear()
    for on, mode in ((False, "approaching"), (True, "five_hour")):
        w.d.account_handoff_enabled = on
        _near(w)
        await _tick(w)
        _near(w, five=91.0)
        await _tick(w, "running")
        assert policy.episode("old").mode == mode


@pytest.mark.asyncio
async def test_early_the_delivery_lead_scout_and_cards_are_untouched(world):
    w = world
    w.d.account_handoff_enabled = False
    for mark in ("delivery", "scout"):
        _early_tab(w, **{mark: True})
        await _tick(w)
        assert w.d._handoff_policy().episode("old") is None
    w.d._mission = {}
    w.run_card("card-sid")
    await _tick(w, sid="card-sid")
    assert w.d._handoff_policy().episode("card-sid") is None


@pytest.mark.asyncio
async def test_early_on_a_lead_stopped_on_its_limit_moves_without_handoff(world):
    w = world
    w.d.account_handoff_enabled = False
    _early_tab(w, five=100.0)
    w.d._active_notifications["old"] = {
        "hook": "StopFailure", "error_kind": "rate_limit", "message": "x"}
    await _tick(w, "waiting")
    assert len(w.spawned) == 1
    assert w.kinds() == ["session_handed_off"]
    assert w.events[0][1]["detail"]["mode"] == "rate_limit"


@pytest.mark.asyncio
async def test_early_moves_on_the_rows_as_the_daemon_buckets_them(world):
    """A tab resting two minutes is filed under finished, and a brief that
    asks something files it under waiting. Both are a turn that has ended."""
    w = world
    _early_tab(w)
    # Only a move before the limit reads a resting row: an ordinary move that
    # gave up is forgotten there, and a card run's resting row is left alone,
    # "hand off now" or not.
    policy = w.d._handoff_policy()
    w.run_card("card-sid")
    w.pty.add(FakeTerm("h3", "do the thing", 4242, "card-sid"))
    policy.open(ah.Episode(sid="old", kind="mission_tab", mode="five_hour",
                           lineage="tab:a", to_id="b", to_label="B",
                           from_id="a", from_label="A", pct=90.0,
                           opened_at=time.time(), state=ah.GAVE_UP))

    def resting(sid):
        w.d._decide_account_handoffs(
            {"finished": [dict(w.row(sid), alive=True)]})
        return policy.episode(sid)

    assert resting("old") is None and not w.d._handoff_queue_list()
    w.d._handoff_manual_set().add("card-sid")
    assert resting("card-sid") is None and not w.d._handoff_queue_list()
    w.d._handoff_manual_set().clear()
    del w.d._session_states["card-sid"], w.pty.terms["h3"]
    w.pty.terms["h1"].session_id = "old"
    del w.d._reconciled_categories
    w.d._event_log = None
    w.mp.setattr(ah, "QUIET_SECONDS", 0.0)
    w.mp.setattr(session_io, "can_send_text", lambda pid: False)

    def rest(state, seconds=200.0):
        w.d._session_states[state].update(
            state="idle", last_event=time.time() - seconds,
            last_event_monotonic=time.monotonic() - seconds)

    async def tick():
        snap = w.d._enrich_agent_stubs(w.d._collect_agent_stubs())
        await w.flush()
        return [b for b, rows in snap.items()
                for r in rows if r.get("session_id") == "old"]

    rest("old")
    assert await tick() == ["finished"]
    # Past the staleness timeout a tab in Dark Army's own terminal is kept,
    # so no roster-only row replaces it and its move waits on.
    rest("old", 400.0)
    w.d._evict_stale_sessions()
    assert "old" in w.d._session_states
    assert await tick() == ["finished"]
    assert len(w.typed) == 1
    w.d._prompt_submits["old"] = 1
    w.reply_with(BRIEF + "\nShall we? Yes?")
    rest("old", 10.0)
    w.d._session_states["old"]["turn_asked"] = True
    assert await tick() == ["waiting"]
    assert len(w.spawned) == 1
    assert w.d._mission["extras"][0]["session_id"] != "old"


@pytest.mark.asyncio
async def test_a_card_limit_opens_beside_a_resting_early_episode(world):
    w = world
    _early_tab(w)
    await _tick(w)
    w.run_card("card-sid")
    w.pty.terms["h1"].session_id = "old"
    w.pty.add(FakeTerm("h3", "do the thing", 4242, "card-sid"))
    w.d._active_notifications["card-sid"] = {
        "hook": "StopFailure", "error_kind": "rate_limit", "message": "x"}
    w.d._decide_account_handoffs({"sleeping": [w.row()],
                                  "waiting": [w.row("card-sid")]})
    policy = w.d._handoff_policy()
    assert policy.episode("card-sid").mode == "rate_limit"
    assert [v for v, *_ in w.d._handoff_queue_list()] == [ah.COMPOSE]
    assert policy.episode("old").state == ah.ARMED
