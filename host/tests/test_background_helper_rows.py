"""Background helpers stay on the chat while they work (5 Dec 2026).

The hook-fed live set loses an async `Agent(...)` child when the spawning
turn ends and again at the next prompt; `subagent_watch.BackgroundSpawns`
reads the parent's transcript instead: launched minus notified, and the
child's own transcript still moving.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from dark_army_daemon import subagent_watch as w


def _launch(aid: str) -> str:
    return json.dumps({
        "type": "user",
        "message": {"role": "user", "content": [
            {"type": "tool_result", "content": "Async agent launched"}]},
        "toolUseResult": {"isAsync": True, "status": "async_launched",
                          "agentId": aid, "description": "Build it"},
    })


def _notified(aid: str) -> str:
    return json.dumps({
        "type": "user",
        "message": {"role": "user",
                    "content": f"<task-notification>\n<task-id>{aid}</task-id>\n"},
    })


def _setup(tmp_path: Path, lines: list[str], children: dict[str, str]) -> str:
    parent = tmp_path / "sess.jsonl"
    parent.write_text("".join(line + "\n" for line in lines))
    sub = tmp_path / "sess" / "subagents"
    sub.mkdir(parents=True)
    for aid, last in children.items():
        (sub / f"agent-{aid}.jsonl").write_text(last + "\n")
    return str(parent)


WORKING = json.dumps({"type": "assistant", "message": {"stop_reason": "tool_use"}})
ENDED = json.dumps({"type": "assistant", "message": {"stop_reason": "end_turn"}})


def test_a_launched_child_still_writing_is_shown(tmp_path):
    path = _setup(tmp_path, [_launch("a1"), _launch("a2")],
                  {"a1": WORKING, "a2": WORKING})
    assert w.BackgroundSpawns().running(path) == ["a1", "a2"]


def test_a_notified_child_is_gone(tmp_path):
    path = _setup(tmp_path, [_launch("a1"), _launch("a2"), _notified("a1")],
                  {"a1": WORKING, "a2": WORKING})
    assert w.BackgroundSpawns().running(path) == ["a2"]


def test_an_ended_stale_or_missing_child_is_not_shown(tmp_path):
    path = _setup(tmp_path, [_launch("done"), _launch("old"), _launch("gone")],
                  {"done": ENDED, "old": WORKING})
    old = tmp_path / "sess" / "subagents" / "agent-old.jsonl"
    then = time.time() - w.STALE_SECONDS - 60
    os.utime(old, (then, then))
    assert w.BackgroundSpawns().running(path) == []


def test_reading_is_incremental_and_a_later_notification_lands(tmp_path):
    path = _setup(tmp_path, [_launch("a1")], {"a1": WORKING})
    spawns = w.BackgroundSpawns()
    assert spawns.running(path) == ["a1"]
    with open(path, "a") as fh:
        fh.write(_notified("a1"))           # half a line: not consumed yet
    assert spawns.running(path) == ["a1"]
    with open(path, "a") as fh:
        fh.write("\n")
    assert spawns.running(path) == []


def test_a_record_longer_than_the_window_does_not_freeze_the_reader(tmp_path, monkeypatch):
    # A single record bigger than the read window (a pasted screenshot, a
    # huge tool result) has no newline inside the window; the reader must
    # step past it, or every look re-reads it and no later launch is seen.
    monkeypatch.setattr(w, "SPAWN_WINDOW_BYTES", 4096)
    path = _setup(tmp_path, [], {"a1": WORKING})
    spawns = w.BackgroundSpawns()
    assert spawns.running(path) == []
    with open(path, "a") as fh:
        fh.write(json.dumps({"type": "user", "blob": "x" * 10_000}) + "\n")
        fh.write(_launch("a1") + "\n")
    seen = []
    for _ in range(6):
        seen = spawns.running(path)
        if seen:
            break
    assert seen == ["a1"]


def test_a_quoted_or_hostile_launch_is_ignored(tmp_path):
    quoted = json.dumps({"type": "assistant", "message": {
        "content": '"status":"async_launched","agentId":"a1"'}})
    hostile = _launch("../../etc")
    path = _setup(tmp_path, [quoted, hostile], {"a1": WORKING})
    assert w.BackgroundSpawns().running(path) == []


def test_a_missing_or_odd_transcript_reads_nothing(tmp_path):
    spawns = w.BackgroundSpawns()
    assert spawns.running("") == []
    assert spawns.running(str(tmp_path / "nope.jsonl")) == []
    assert spawns.running(str(tmp_path)) == []


def test_keep_only_forgets_other_transcripts(tmp_path):
    path = _setup(tmp_path, [_launch("a1")], {"a1": WORKING})
    spawns = w.BackgroundSpawns()
    spawns.running(path)
    spawns.keep_only([])
    assert spawns._seen == {}


# A helper that ends its turn while its own shells run sends an interim
# notification (6 Dec 2026): it stays on screen until its real return.
def _parked(aid: str) -> str:
    return json.dumps({
        "type": "user",
        "message": {"role": "user", "content": (
            f"<task-notification>\n<task-id>{aid}</task-id>\n"
            "<status>completed</status>\n<summary>Agent \"Re-verify\" is "
            "waiting on its own background work</summary>\n<note>This agent "
            "stopped with background work of its own still running. It may "
            "resume on its own.</note>\n</task-notification>")},
    })


def test_a_child_parked_on_its_own_shells_stays_shown(tmp_path):
    path = _setup(tmp_path, [_launch("a1"), _launch("a2"), _parked("a1"),
                             _parked("a2")],
                  {"a1": ENDED, "a2": ENDED})
    child = tmp_path / "sess" / "subagents" / "agent-a2.jsonl"
    quiet = time.time() - 40 * 60          # silent past STALE_SECONDS
    os.utime(child, (quiet, quiet))
    assert w.BackgroundSpawns().running(path) == ["a1", "a2"]


def test_a_parked_child_goes_on_its_real_return(tmp_path):
    path = _setup(tmp_path, [_launch("a1"), _parked("a1")], {"a1": ENDED})
    spawns = w.BackgroundSpawns()
    assert spawns.running(path) == ["a1"]
    with open(path, "a") as fh:
        fh.write(_notified("a1") + "\n")
    assert spawns.running(path) == []
    # A later record quoting the interim note again does not bring it back.
    with open(path, "a") as fh:
        fh.write(_parked("a1") + "\n")
    assert spawns.running(path) == []


def test_a_parked_child_silent_for_hours_is_let_go(tmp_path):
    path = _setup(tmp_path, [_launch("a1"), _parked("a1")], {"a1": ENDED})
    child = tmp_path / "sess" / "subagents" / "agent-a1.jsonl"
    dead = time.time() - w.PARKED_STALE_SECONDS - 60
    os.utime(child, (dead, dead))
    assert w.BackgroundSpawns().running(path) == []


def test_interim_and_final_on_one_record_settle_in_order(tmp_path):
    both = json.dumps({"type": "api-request-blob", "content": (
        json.loads(_parked("a1"))["message"]["content"]
        + json.loads(_notified("a1"))["message"]["content"])})
    path = _setup(tmp_path, [_launch("a1"), both], {"a1": ENDED})
    assert w.BackgroundSpawns().running(path) == []
