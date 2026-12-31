"""A card that only waits for a test run lends its place, and a helper never
waits inside a shell call (`docs/context-board.md`, *A card that only waits
for a test*; `docs/session-state-contract.md`, *A helper never waits in a
shell call*)."""

import asyncio
import importlib.util
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from dark_army_daemon import dispatch, paths, waiting_places
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon
from dark_army_menubar.hooks import NOTIFY_SCRIPT
from tests.test_notify_script import (_free_port, _replace_once,
                                      _run_notify_script, _script_namespace,
                                      _write_key)

ROOT = "/tmp/alpha"
TREE = "/tmp/alpha/.worktrees/card-one"


@pytest.fixture
def board(tmp_path, monkeypatch):
    """Two cards at a limit of 2, the first with a run in the test line and a
    quiet transcript, and a third card queued."""
    monkeypatch.setattr(paths, "STATE_DIR", tmp_path)
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    d.board_dispatch_enabled = d.board_autostart_enabled = True
    d.board_load_ceiling = 0
    d.set_board_parallel(2)
    for name in ("one", "two"):
        card = _card(store, name, "in_progress")
        store.update(card["id"], {"link_state": "live", "session_id": name})
        store.record_worktree(card["id"], f"{ROOT}/.worktrees/card-{name}",
                              f"card/{name}")
        log = tmp_path / f"{name}.jsonl"
        log.write_text("{}\n")
        d._session_states[name] = {"state": "working", "last_event": time.time(),
                                   "transcript_path": str(log)}
    helpers = tmp_path / "one" / "subagents"
    helpers.mkdir(parents=True)
    (helpers / "agent-a.jsonl").write_text("{}\n")
    _quiet(tmp_path, 300)
    (tmp_path / "heavy-suite.lock.queue").mkdir()
    _ticket(tmp_path, 1, TREE + "/host")
    waiting = _card(store, "three", "backlog")
    store.update(waiting["id"], {"queue_state": "queued", "queued_at": 1.0})
    yield d, store, waiting["id"], tmp_path
    store.close()


def _card(store, title, column):
    card, detail = store.create({
        "title": title, "project": "alpha", "root": ROOT, "prompt": "go",
        "tool": "claude", "column_name": column})
    assert card is not None, detail
    return card


def _ticket(folder, order, cwd):
    body = {"kind": "host"}
    if cwd:
        body["cwd"] = cwd
    (folder / "heavy-suite.lock.queue" / f"{order:020d}-{os.getpid()}").write_text(
        json.dumps(body))


def _quiet(folder, seconds):
    at = time.time() - seconds
    for path in (folder / "one.jsonl", folder / "one/subagents/agent-a.jsonl"):
        os.utime(path, (at, at))


def _next(d, store):
    d._decide_queue_dispatches(store.cards())
    return d._queue_candidates


def test_one_card_starts_on_a_waiting_cards_place_and_never_a_second(board):
    d, store, third, folder = board
    assert _next(d, store) == [third]
    assert not d._slot_refusal(store.get(third), store.cards())
    # The pickers go on showing the limit the person set.
    assert {c["parallel_limit"] for c in d._build_board_state()["cards"]} == {2}
    store.update(third, {"link_state": "live", "session_id": "three",
                         "column_name": "in_progress", "queue_state": ""})
    d._session_states["three"] = {"state": "working", "last_event": time.time()}
    fourth = _card(store, "four", "backlog")
    store.update(fourth["id"], {"queue_state": "queued", "queued_at": 2.0})
    assert _next(d, store) == []
    # The waiting card comes back: three run, nothing is stopped or started.
    _quiet(folder, 5)
    assert _next(d, store) == []
    assert d._slot_refusal(store.get(fourth["id"]), store.cards())


@pytest.mark.parametrize("change", [
    "helper_talks", "long_line", "other_folder", "old_ticket", "many_cards"])
def test_the_place_is_kept_while(board, monkeypatch, change):
    d, store, _third, folder = board
    line = folder / "heavy-suite.lock.queue"
    if change == "helper_talks":
        os.utime(folder / "one/subagents/agent-a.jsonl")
    elif change == "long_line":
        _ticket(folder, 2, "/elsewhere")
    elif change == "many_cards":
        monkeypatch.setattr(waiting_places, "LIVE_MOST", 2)
    else:
        for path in line.iterdir():
            path.unlink()
        _ticket(folder, 1, TREE + "-other" if change == "other_folder" else "")
    assert _next(d, store) == []


def test_the_test_line_names_the_folder_of_a_run(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "suite_lock_places", Path(__file__).parents[2] / "tools/suite_lock.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    monkeypatch.chdir(tmp_path)
    ticket = tool.join_line(tmp_path / "heavy-suite.lock", kind="host")
    try:
        assert waiting_places.test_line(tmp_path) == (1, [os.getcwd()])
        assert ticket.kind_at(ticket.name) == "host"
    finally:
        ticket.remove()
    assert waiting_places.test_line(tmp_path) == (0, [])


@pytest.mark.parametrize("command,waits", [
    ("sleep 179", True),
    ("cd x; sleep 5m; tail -3 log", True),
    ("until grep -q '^EXIT' $F; do sleep 10; done; tail -3 $F", True),
    ("timeout 178 sh -c 'until grep -q x log; do sleep 15; done'", True),
    ("for i in $(seq 1 17); do grep -q END f && break\nsleep 10; done", True),
    ("open App.app; sleep 5; screencapture a.png", False),
    ("until curl -s localhost:80; do sleep 1; done", False),
    ("ps -ax | grep -E 'pytest|sleep 30'", False),
    ("cat > t.sh <<'EOF'\nsleep 300\nEOF\nchmod +x t.sh", False),
    ("python3 -m pytest -q tests/test_a.py", False),
])
def test_what_counts_as_waiting_in_a_shell_call(command, waits):
    assert _script_namespace()["_waits_in_shell"](command) is waits


@pytest.mark.slow
def test_only_a_helpers_foreground_wait_is_refused(tmp_path):
    _write_key(tmp_path / "p", "k")
    home = tmp_path / "home"
    home.mkdir()

    def said(entry="cli", helper="a1", **tool_input):
        payload = {"hook_event_name": "PreToolUse", "session_id": "s",
                   "cwd": str(tmp_path / "p"), "tool_name": "Bash",
                   "tool_input": dict(command="sleep 179", **tool_input)}
        if helper:
            payload["agent_id"] = helper
        done = _run_notify_script(payload, _free_port(), home=home,
                                  env_extra={"CLAUDE_CODE_ENTRYPOINT": entry})
        assert done.returncode == 0, done.stderr
        return done.stdout.decode()

    out = json.loads(said())["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert "run_in_background" in out["permissionDecisionReason"]
    assert said(run_in_background=True) == ""
    assert said(helper="") == ""
    assert said(entry="sdk-cli") == ""


# A helper waiting on its own command is held awake (`docs/session-state-contract.md`,
# *A waiting helper is held awake*).

def _stamp(ago=0.0):
    return datetime.fromtimestamp(time.time() - ago, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.000Z")


def _record(kind, content, ago=10.0, **extra):
    return dict({"type": kind, "timestamp": _stamp(ago),
                 "message": {"content": content}}, **extra)


def _reply(blocks, ago=10.0, ident="m1", read=0, wrote=500, hour=0, model=None):
    usage = {"input_tokens": 0, "output_tokens": 0,
             "cache_read_input_tokens": read,
             "cache_creation_input_tokens": wrote,
             "cache_creation": {"ephemeral_1h_input_tokens": hour,
                                "ephemeral_5m_input_tokens": wrote - hour}}
    return {"type": "assistant", "timestamp": _stamp(ago), "message": {
        "id": ident, "model": model or "claude-opus-5-6", "content": blocks,
        "usage": usage}}


def _launch(folder, task, ago=10.0, call="t1"):
    path = folder / "tasks" / f"{task}.output"
    return _record("user", [{
        "type": "tool_result", "tool_use_id": call,
        "content": "Command running in background with ID: "
                   f"{task}. Output is being written to: {path}. You will be "
                   "notified when it completes."}], ago)


_TOLD = ("<system-reminder>\nYour final report is delivered through "
         "SubagentHandback: call it when done.\n</system-reminder>")


def _write_lines(path, records):
    path.write_text("".join(json.dumps(r) + "\n" for r in records))


def _waiting_helper(tmp_path, ago=10.0, hour=0, handed_in=False):
    """A helper's transcript with its own command `b1` running, and the
    SubagentStop payload Claude Code sends for it."""
    (tmp_path / "tasks").mkdir(exist_ok=True)
    (tmp_path / "tasks/b1.output").write_text("collected\n")
    records = [_record("user", _TOLD, ago + 5, isMeta=True),
               _reply([{"type": "tool_use", "name": "Bash", "id": "t1",
                        "input": {"command": "pytest"}}], ago, hour=hour),
               _launch(tmp_path, "b1", ago)]
    if handed_in:
        records.append(_reply([{"type": "tool_use", "name": "SubagentHandback",
                                "id": "t2", "input": {}}], ago, "m2"))
    _write_lines(tmp_path / "helper.jsonl", records)
    (tmp_path / "parent.jsonl").write_text("{}\n")
    return {"hook_event_name": "SubagentStop", "session_id": "s",
            "agent_id": "a1", "transcript_path": str(tmp_path / "parent.jsonl"),
            "agent_transcript_path": str(tmp_path / "helper.jsonl"),
            "background_tasks": [
                {"id": "a1", "type": "subagent", "status": "running"},
                {"id": "b1", "type": "shell", "status": "running"}]}


_STOPPED = {"event": "subagent_stop", "provider": "claude", "key": "k",
            "session_id": "s", "agent_id": "a1", "pid": 1}


def _sends(to):
    return _reply([{"type": "tool_use", "name": "SendMessage", "id": "p",
                    "input": {"to": to}}], ago=5.0)


def _held(tmp_path, monkeypatch, hook, world=None, msg=_STOPPED, entry="cli",
          reports=None):
    """Run the hold in process on a stand-in clock; `world` happens during
    the first sleep. Returns what it answered and how often it slept."""
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", entry)
    names = _script_namespace()
    names["HOLD_OFF_PATH"] = str(tmp_path / "waiting-helpers-off")
    clock = [0.0]
    sleeps = []

    def sleep(seconds):
        if not sleeps and world:
            world()
        sleeps.append(seconds)
        clock[0] += seconds

    names["time"] = SimpleNamespace(sleep=sleep, time=time.time,
                                    monotonic=lambda: clock[0])
    names["_hold_report"] = lambda _msg, outcome, _seconds: (
        None if reports is None else reports.append(outcome))
    return names["_hold_waiting_helper"](hook, dict(msg)), len(sleeps)


@pytest.mark.parametrize("what", ["command_exits", "parent_writes", "off_file"])
def test_a_hold_lets_go_when(tmp_path, monkeypatch, what):
    hook = _waiting_helper(tmp_path)

    def world():
        if what == "command_exits":
            with open(tmp_path / "tasks/b1.output", "a") as out:
                out.write("\n[exited with code 0]\n")
        elif what == "parent_writes":
            with open(tmp_path / "parent.jsonl", "a") as out:
                out.write(json.dumps(_sends("a1")) + "\n")
        else:
            (tmp_path / "waiting-helpers-off").write_text("")

    said, sleeps = _held(tmp_path, monkeypatch, hook, world)
    assert said is None
    assert sleeps == 1


@pytest.mark.parametrize("why", [
    "handed_in", "foreground", "another_helpers_command", "one_hour_cache",
    "too_old", "no_project_key", "print_mode", "parent_already_wrote"])
def test_no_hold_when(tmp_path, monkeypatch, why):
    hook = _waiting_helper(
        tmp_path, ago=3000.0 if why == "too_old" else 10.0,
        hour=500 if why == "one_hour_cache" else 0,
        handed_in=why == "handed_in")
    msg = dict(_STOPPED)
    if why == "foreground":
        hook["background_tasks"] = hook["background_tasks"][1:]
    elif why == "another_helpers_command":
        hook["background_tasks"][1]["id"] = "b9"
    elif why == "no_project_key":
        msg["key"] = ""
    elif why == "parent_already_wrote":
        _write_lines(tmp_path / "parent.jsonl", [_sends("a1")])
    reports = []
    said, sleeps = _held(tmp_path, monkeypatch, hook, msg=msg, reports=reports,
                         entry="sdk-cli" if why == "print_mode" else "cli")
    assert (said, sleeps) == (None, 0)
    if why == "parent_already_wrote":
        assert reports == ["message"]
        # Once the helper's own transcript shows it, it is not news again.
        with open(tmp_path / "helper.jsonl", "a") as own:
            own.write(json.dumps(_record(
                "user", "now this", 2.0, isMeta=True,
                origin={"kind": "coordinator"})) + "\n")
        assert _held(tmp_path, monkeypatch, hook)[1] > 0
        # A helper never told to hand its report in is not held.
        own = tmp_path / "helper.jsonl"
        own.write_text(own.read_text().replace("SubagentHandback", "a file"))
        assert _held(tmp_path, monkeypatch, hook)[1] == 0


@pytest.mark.slow
def test_a_waiting_helper_is_answered_with_the_one_word_line(tmp_path):
    _write_key(tmp_path / "p", "k")
    home = tmp_path / "home"
    home.mkdir()
    payload = dict(_waiting_helper(tmp_path), cwd=str(tmp_path / "p"))
    script = _replace_once(NOTIFY_SCRIPT, "HOLD_SECONDS = 255\n",
                           "HOLD_SECONDS = 0.2\n")
    done = _run_notify_script(payload, _free_port(), home=home, script=script,
                              env_extra={"CLAUDE_CODE_ENTRYPOINT": "cli"})
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out == {"decision": "block",
                   "reason": _script_namespace()["HOLD_LINE"]}
    # Quiet time: a helper of a session Dark Army started is left to rest.
    now = time.time()
    (home / ".dark-army").mkdir(exist_ok=True)
    (home / ".dark-army" / "quiet-time.json").write_text(json.dumps(
        {"id": "q", "start": now - 60, "until": now + 600}))
    done = _run_notify_script(payload, _free_port(), home=home, script=script,
                              env_extra={"CLAUDE_CODE_ENTRYPOINT": "cli",
                                         "BOB_COMPANION_ORIGIN": "card|c|main"})
    assert (done.returncode, done.stdout) == (0, b"")


def test_a_hold_is_counted_and_changes_no_session(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    d._session_states["s"] = {"state": "working", "last_event": 1.0}
    counted = []
    d._analytics = SimpleNamespace(
        track=lambda name, props: counted.append((name, props)))
    for outcome in ("finished", "rebooted"):
        asyncio.run(d._route_lifecycle({
            "event": "helper_hold", "session_id": "s", "outcome": outcome,
            "seconds": 254}))
    assert counted == [("helper_hold_ended",
                        {"outcome": "finished", "seconds": 254})]
    assert d._session_states == {"s": {"state": "working", "last_event": 1.0}}


def _builder(folder, name, records, kind="general-purpose"):
    folder.mkdir(parents=True, exist_ok=True)
    _write_lines(folder / f"agent-{name}.jsonl", records)
    (folder / f"agent-{name}.meta.json").write_text(
        json.dumps({"agentType": kind}))


def test_ten_builders_reading_counts_waits_reloads_and_lost_runs(
        tmp_path, capsys):
    spec = importlib.util.spec_from_file_location(
        "waiting_helpers", Path(__file__).parents[2] / "tools/waiting_helpers.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    line = _script_namespace()["HOLD_LINE"]
    assert tool.HOLD_LINE == line
    subagents = tmp_path / "projects/p/session/subagents"
    (tmp_path / "tasks").mkdir()

    def run(call):
        return {"type": "tool_use", "name": "Bash", "id": call,
                "input": {"command": "pytest"}}

    def woken(task, ago):
        return _record("user", f"<task-id>{task}</task-id>", ago, isMeta=True)

    said = [{"type": "text", "text": "ok"}]
    # One wait kept warm by one hold (100k prompt, no reload).
    _builder(subagents, "kept", [
        _reply([run("t1")], 2000, "a", wrote=100_000),
        _launch(tmp_path, "k1", 1999),
        _reply(said, 1990, "b", read=100_000, wrote=0),
        _record("user", "Stop hook feedback:\n" + line, 1735, isMeta=True),
        _reply(said, 1734, "c", read=100_000, wrote=0),
        woken("k1", 1500),
        _reply(said, 1490, "d", read=100_000, wrote=0)])
    # One wait that reloaded, then a pause after a hand-in: not a wait.
    _builder(subagents, "cold", [
        _reply([run("t1")], 3000, "a", wrote=100_000),
        _launch(tmp_path, "c1", 2999),
        _reply(said, 2990, "b", read=100_000, wrote=0),
        woken("c1", 2400),
        _reply(said, 2390, "c", read=10_000, wrote=90_000),
        _reply([{"type": "tool_use", "name": "SubagentHandback", "id": "h",
                 "input": {}}], 2380, "d", read=100_000, wrote=0),
        _record("user", "one more thing", 1400),
        _reply(said, 1390, "f", read=0, wrote=100_000)])
    # A held run nobody ever heard of again, though the helper went on. No
    # wait of 5 minutes: not a builder, its wake-up and lost run still count.
    _builder(subagents, "lost", [
        _reply([run("t1")], 900, "a", wrote=100_000),
        _launch(tmp_path, "gone", 899),
        _reply(said, 890, "b", read=100_000, wrote=0),
        _record("user", "Stop hook feedback:\n" + line, 800, isMeta=True),
        _reply(said, 799, "c", read=100_000, wrote=0),
        _record("user", "stop waiting", 700),
        _reply(said, 699, "d", read=100_000, wrote=0)],
        kind="mt-implementer")
    _builder(subagents, "reader", [
        _reply([run("t1")], 900, "a"), _launch(tmp_path, "r1", 899),
        _reply(said, 890, "b")], kind="bc-verifier")

    assert tool.main(["--from", "2000-01-01", "--builders", "10",
                      "--projects", str(tmp_path / "projects")]) == 0
    out = capsys.readouterr().out
    # Opus 5.6 is $4 a million: a write $5, a read $0.20. The kept wait's full
    # price is 100000 * 5 * 0.93 = $0.465; the cold one's prompt is 100000 too.
    # Reload paid: 90000 * 5 = $0.45. Fall 1 - 0.45/0.93 = 52%. Net: (0.93 -
    # 0.45) - one read $0.02 - two wakes of $0.02 = $0.42.
    assert "builders: 2" in out
    assert "waits: 2" in out
    assert "reloads: 1 ($0.45)" in out
    assert "fall over waits: 52%" in out
    assert "wakes: 2 ($0.04)" in out
    assert "net saving: $0.42" in out
    assert "lost runs: 1" in out
    # The pause after the hand-in (990 s, a reload of $0.50) is one of three:
    # 1 - 0.95/1.395.
    assert "fall over every pause: 32% (3 pauses)" in out
    # A run's output is read only where it is a plain file of that name.
    (tmp_path / "tasks/p1.output").symlink_to("/dev/zero")
    assert tool.output_tail("p1", str(tmp_path / "tasks/p1.output")) is None
