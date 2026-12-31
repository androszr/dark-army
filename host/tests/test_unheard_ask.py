"""A permission question Dark Army never heard of: a command open for minutes
with no program behind it shows as "may be waiting for you", and a long test
or build never does (`unheard_ask.py`, `docs/session-state-contract.md`)."""

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from tests.test_permission_broker import (_call, _held, _helper_ask, _launched,
                                          _result)
from dark_army_daemon import chief
from dark_army_daemon import daemon as daemon_mod
from dark_army_daemon import goals
from dark_army_daemon import unheard_ask

NOW = 100000.0


def _shell(command):
    return ["/bin/zsh", "-c", "source /h/snap.sh && eval '"
            + command.replace("'", "'\"'\"'") + "' < /dev/null"]


def _step(command, age=200.0):
    return (NOW - age, "Bash", command)


def _child(command, age=190.0):
    return (NOW - age, _shell(command))


QUOTED = """pytest -k 'a or "b c"' tests"""


@pytest.mark.parametrize("threads,children,blocked", [
    ([[_step("pytest -q")]], [], [0]),
    ([[_step(QUOTED)]], [_child(QUOTED)], []),
    ([[_step("sleep 900"), _step("make")]], [_child("sleep 900")], []),
    ([[_step("make test")], [_step("git push origin")]],
     [_child("make test")], [1]),
    ([[_step("git push origin")]],
     [(NOW - 100, ["caffeinate", "-i", "-t", "300"]),
      (NOW - 100, ["/usr/bin/python3", "/h/.dark-army/dark-army-channel"]),
      (NOW - 900, ["node", "server.js"])], [0]),
    ([[_step("git push origin")]], [(NOW - 10, ["sandbox-wrap", "x"])], []),
    ([[_step("make build")], [_step("make build")]], [_child("make build")],
     []),
], ids=["alone", "long-test", "queued", "two-threads", "only-bystanders",
        "untied", "same-words"])
def test_a_thread_is_blocked_only_when_nothing_of_it_runs(threads, children,
                                                          blocked):
    found = unheard_ask.blocked(threads, children, NOW)
    assert [i for i, t in enumerate(threads) if t in found] == blocked


# ── the daemon's story, on temp files ────────────────────────────────────────

class _Machine:
    """The harness, its record and the clocks, as one session sees them."""

    def __init__(self, tmp_path, monkeypatch):
        self.base = time.time()
        self.t = 0.0
        self.path = tmp_path
        self.registry = tmp_path / "registry"
        self.registry.mkdir()
        self.started = self.base - 3600
        self.children = {}
        self.table_broken = False
        self.events = []
        monkeypatch.setattr(daemon_mod.session_registry, "SESSIONS_DIR",
                            self.registry)
        monkeypatch.setattr(daemon_mod.process_table, "rows", self._rows)
        monkeypatch.setattr(
            daemon_mod.psutil, "Process",
            lambda pid: SimpleNamespace(cmdline=lambda: self.children[pid]))
        self.daemon = daemon = _held(tmp_path)
        daemon._unheard_now = lambda: (self.base + self.t, 1000.0 + self.t)
        daemon._analytics = SimpleNamespace(
            track=lambda name, props=None, **kw:
            self.events.append((name, props)))
        # A terminal of Dark Army's own, so its flags have something to hide.
        monkeypatch.setattr(type(daemon._pty), "__len__", lambda self: 1)
        daemon._pty_handle_for = lambda *a, **kw: "h1"
        daemon._pty_exited = lambda handle: False
        self.pushes = 0
        daemon._schedule_agents_push = self._push
        self.record()

    def _push(self):
        self.pushes += 1

    def _rows(self):
        if self.table_broken:
            raise OSError("no table")
        row = daemon_mod.process_table.Row
        return {4242: row(4242, 1, 501, self.started, False),
                999: row(999, 1, 501, self.started, False),
                **{pid: row(pid, 4242, 501, self.base, False)
                   for pid in self.children}}

    def record(self, **over):
        raw = {"pid": 4242, "sessionId": "s1", "status": "waiting",
               "waitingFor": "permission prompt",
               "statusUpdatedAt": int(self.base * 1000), **over}
        (self.registry / "4242.json").write_text(json.dumps(
            {k: v for k, v in raw.items() if v is not None}))
        self.daemon._registry_memo = None

    def helper_command(self, command="git push origin main"):
        _launched(self.path, "a")
        _call(self.path, "a", command, "t1")

    def main_calls(self, *calls):
        with (self.path / "s1.jsonl").open("a") as handle:
            handle.write(json.dumps({
                "type": "assistant",
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                           time.gmtime(self.base)),
                "message": {"content": [
                    {"type": "tool_use", "id": f"m{i}", "name": name,
                     "input": args} for i, (name, args) in enumerate(calls)]},
            }) + "\n")

    def look(self, at):
        self.t = at
        self.daemon._registry_memo = None
        asked = self.pushes
        snapshot = self.daemon.detailed_snapshot()
        if self.pushes != asked:          # the pass the change asked for
            snapshot = self.daemon.detailed_snapshot()
        return snapshot

    def shown(self, snapshot):
        return any(row.get("maybe_waiting") for row in snapshot["waiting"])

    def two_looks(self, first=200.0):
        self.look(first)
        return self.look(first + 11)


def test_a_missed_question_shows_and_leaves(tmp_path, monkeypatch):
    m = _Machine(tmp_path, monkeypatch)
    m.helper_command()
    # Neither is a step: only the helper's own command may be waiting.
    m.main_calls(("Agent", {"prompt": "push it"}),
                 ("Bash", {"command": "make serve",
                           "run_in_background": True}))
    m.daemon._session_states["s1"]["ask_note"] = "an old note"
    assert not m.shown(m.look(160.0))
    assert not m.shown(m.look(179.0))         # two looks, not yet three minutes
    m.daemon.__dict__.pop("_unheard_asks", None)
    assert not m.shown(m.look(200.0))         # old enough, but one look
    snapshot = m.look(211.0)
    [row] = snapshot["waiting"]
    since = time.strftime("%H:%M", time.localtime(m.base))
    assert row["last_summary"] == (
        '"git push origin main" may be waiting for you in its terminal, '
        f"since {since}.")
    assert row["waiting_reason"] == "question"
    assert row["reply_options"] == [] and row["ask_note"] == ""
    assert row["can_close"] is False and row["can_terminal_input"] is False
    assert m.daemon._activity_counts()["attention"] == 1
    assert m.daemon._question_open("s1") is True
    assert m.daemon._waiting_on_human("s1", m.daemon._session_states["s1"])
    assert m.daemon._standing_unquiet([]) != "prompt"
    # Nothing is handed to it or typed at it, and the words say why.
    assert m.daemon._delegate_ready("s1", addressed=True) is False
    assert m.daemon._delegate_state_words(
        {"session_id": "s1", "tab": "x"}) == "may be waiting for you"
    refusal = daemon_mod.UNHEARD_ASK_REFUSAL
    assert m.daemon._turn_over("s1") is False
    assert m.daemon._lead_asking("s1") is True
    assert m.daemon._goal_thread_gate_up("s1") is True
    assert asyncio.run(m.daemon._wrap_up_session_now("s1")) == (False, refusal)
    assert asyncio.run(m.daemon._reply_by_typing("s1", "go")) == (
        False, refusal)
    # A hand-off to it stays owed: these words are no report.
    m.daemon._agents_snapshot_cache = snapshot
    assert m.daemon.open_asks_for_person() == (0, 0, 0)   # no known question
    handoffs = m.daemon._chief_state()
    handoffs["delegations"]["s1"] = {"at": time.time(), "tab": "x"}
    assert m.daemon._chief_answers(handoffs, time.time()) == []
    assert "s1" in handoffs["delegations"]
    m.daemon._board = object()
    m.daemon._typing_pid = lambda sid: 4242
    assert asyncio.run(m.daemon._lead_line_now("s1", "go"))[:2] == (
        False, refusal)

    async def card(*a, **kw):
        return ([{"kind": "goal", "column_name": "in_progress",
                  "start_requested_at": 1}]
                if a[0] == "by_session" else {"id": "c1", "session_id": "s1"})

    m.daemon._board_call = card
    m.daemon._message_card_session = lambda c, lead: "s1"
    assert asyncio.run(m.daemon._message_card_now("c1", "go")) == (
        False, refusal)
    monkeypatch.setattr(goals, "goal_running", lambda c: True)
    assert asyncio.run(m.daemon._type_goal_wake("s1", "AUTOPILOT: go")) == "busy"
    assert m.daemon._goal_draft_since() == {}      # no "unsent words"
    assert chief.waiting_marks(snapshot)["s1"][2] == row["last_summary"]
    assert m.events == []

    _result(tmp_path, "a", "t1")
    assert not m.shown(m.look(221.0))
    assert [name for name, _ in m.events] == ["unheard_ask_ended"]
    assert m.events[0][1]["how"] == "moved_on"
    assert m.events[0][1]["helper"] is True
    assert m.daemon._session_states["s1"]["state"] == "working"

    # Two open steps are counted, never picked from; a long one is cut.
    long = "git push origin " + "x" * 60
    _call(tmp_path, "a", long, "t2")
    _call(tmp_path, "a", "make", "t3")
    [row] = m.two_looks(230.0)["waiting"]
    assert row["last_summary"].startswith(
        "One of its 2 open steps may be waiting for you")
    _result(tmp_path, "a", "t3")
    m.look(250.0)
    [row] = m.look(251.0)["waiting"]
    assert row["last_summary"].startswith(
        f'"{long[:47]}…" may be waiting for you')


def test_a_listed_question_never_shows_twice(tmp_path, monkeypatch):
    m = _Machine(tmp_path, monkeypatch)
    m.helper_command()
    daemon = m.daemon
    state = daemon._session_states["s1"]

    def helper_row():
        _helper_ask(daemon, "a", "git push origin main")
        return lambda: daemon._end_helper_ask("hook-a", "here")

    def restored_row():
        daemon._permission_requests["r1"] = {
            "request_id": "r1", "session_id": "s1", "tool_name": "Bash",
            "description": "", "input_preview": "", "asked_at": time.time(),
            "via": "hook", "provider": "claude", "agent_id": "a",
            "call_id": "t1", "claim_sha": "x", "last_poll_at": 0.0,
            "hold_until": time.time() + 600}
        return lambda: daemon._permission_requests.pop("r1")

    def held_question():
        daemon._pending_questions["s1"] = {"id": "q1", "text": "Which?"}
        return lambda: daemon._pending_questions.pop("s1")

    def notification_card():
        daemon._active_notifications["s1"] = {
            "session_id": "s1", "hook": "Notification", "message": "Look"}
        return lambda: daemon._active_notifications.pop("s1")

    def stopped_state():
        state["state"] = "waiting"
        return lambda: state.update(state="working")

    def silent(listed, at):
        end = listed()
        daemon.__dict__.pop("_unheard_asks", None)
        assert not m.shown(m.two_looks(at)), listed.__name__
        end()
        state["state"] = "working"
        state.pop("under_ask", None)
        # One look more: the listed one dropped the entry, so it starts over.
        assert not m.shown(m.look(at + 22)), listed.__name__

    silent(helper_row, 200.0)
    silent(restored_row, 250.0)
    silent(held_question, 300.0)
    silent(stopped_state, 350.0)
    silent(notification_card, 400.0)
    assert m.shown(m.two_looks(450.0))
    daemon._forget_session("s1")
    assert m.events[-1][0] == "unheard_ask_ended"
    assert m.events[-1][1]["how"] == "session_ended"


def test_doubt_shows_nothing(tmp_path, monkeypatch):
    m = _Machine(tmp_path, monkeypatch)
    m.helper_command()
    daemon = m.daemon
    main = tmp_path / "s1.jsonl"
    records = main.read_text()

    def doubt(label, at):
        daemon.__dict__.pop("_unheard_asks", None)
        assert not m.shown(m.two_looks(at)), label

    m.started = m.base + 5
    doubt("harness younger than the record", 200.0)
    m.started = m.base - 3600
    m.record(pid=999)
    doubt("another pid", 250.0)
    m.record(waitingFor=None)
    doubt("a record without the field", 300.0)
    m.record()
    m.table_broken = True
    doubt("no process table", 350.0)
    m.table_broken = False
    main.unlink()
    doubt("no transcript", 400.0)
    main.write_text(records)
    daemon._session_states["s1"]["provider"] = "codex"
    doubt("a Codex row", 450.0)
    daemon._session_states["s1"]["provider"] = "claude"

    assert m.shown(m.two_looks(500.0))
    m.table_broken = True
    assert m.shown(m.look(520.0))             # one unread look
    assert m.shown(m.look(545.0))
    assert not m.shown(m.look(551.0))         # thirty seconds of them
    assert m.events[-1][1]["how"] == "unread"
