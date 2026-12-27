"""A card that only waits for a test run lends its place, and a helper never
waits inside a shell call (`docs/context-board.md`, *A card that only waits
for a test*; `docs/session-state-contract.md`, *A helper never waits in a
shell call*)."""

import importlib.util
import json
import os
import time
from pathlib import Path

import pytest

from dark_army_daemon import dispatch, paths, waiting_places
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon
from tests.test_notify_script import (_free_port, _run_notify_script,
                                      _script_namespace, _write_key)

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
