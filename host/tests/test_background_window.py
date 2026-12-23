"""A background launch far back in the transcript is still seen (22 Dec 2026:
a `run_in_background` suite sat 608 KB from the end, outside the 512 KiB tail,
and its session was flagged as needing the person)."""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time

from dark_army_daemon import background_watch, protocol
from tests.test_background_task_parking import (
    _daemon, _iso, _launch, _notification, _output, _state, _stop, _stop_hook,
    _transcript)


def _filler(total: int) -> list:
    """`total` bytes of the bulky records a model call and a compaction
    write, stamped now."""
    out, size, i = [], 0, 0
    while size < total:
        kind = "attachment" if i % 3 == 0 else "api-request-shape"
        rec = json.dumps({"type": kind, "timestamp": _iso(time.time()),
                          "shape": "a" * 66_000})
        out.append(rec)
        size += len(rec) + 1
        i += 1
    return out


def test_a_launch_700_kb_back_is_still_running(tmp_path):
    out = _output(tmp_path, "bg1")
    tp = _transcript(tmp_path, _launch("bg1", out), *_filler(700_000), _stop())
    assert os.path.getsize(tp) > background_watch.TAIL_BYTES + 200_000
    assert background_watch.running_tasks(tp) == ["bg1"]
    with open(out, "ab") as fh:
        fh.write(b"\n[exited with code 0]\n")
    assert background_watch.running_tasks(tp) == []
    assert "bg1" in background_watch.launched(tp)


def test_its_notification_releases_it(tmp_path):
    out = _output(tmp_path, "bg1")
    tp = _transcript(tmp_path, _launch("bg1", out), *_filler(700_000),
                     _notification("bg1"))
    assert background_watch.launched(tp) == {}


def test_the_read_stops_at_the_cap(tmp_path):
    out = _output(tmp_path, "bg1")
    old = time.time() - background_watch.PARK_MAX_SECONDS - 60
    tp = _transcript(tmp_path, _launch("bg1", out, at=old),
                     *_filler(9 * 1024 * 1024), _stop())
    assert "bg1" not in background_watch.launched(tp)
    assert len(background_watch._read_window(tp)) <= (
        background_watch.TAIL_MAX_BYTES)


def test_the_read_stops_once_it_is_older_than_the_ceiling(tmp_path):
    old = time.time() - background_watch.PARK_MAX_SECONDS - 60
    stale = [json.dumps({"type": "x", "timestamp": _iso(old),
                         "pad": "a" * 66_000}) for _ in range(40)]
    tp = _transcript(tmp_path, *stale)
    assert len(background_watch._read_window(tp)) <= background_watch.TAIL_BYTES


def test_a_fifo_at_the_path_returns_nothing_without_blocking(tmp_path):
    fifo = str(tmp_path / "t.jsonl")
    os.mkfifo(fifo)
    done = []
    worker = threading.Thread(
        target=lambda: done.append(background_watch.launched(fifo)),
        daemon=True)
    worker.start()
    worker.join(30)
    assert done == [{}]


def test_a_stop_parks_and_a_permission_prompt_still_raises(tmp_path, caplog):
    out = _output(tmp_path, "bg1")
    tp = _transcript(tmp_path, _launch("bg1", out), *_filler(700_000), _stop())
    d = _daemon()
    d._session_states["s"] = _state(tp)
    with caplog.at_level("INFO"):
        asyncio.run(d._handle_message(_stop_hook("s")))
    assert "s" not in d._active_notifications
    assert "parked on 1 background task(s)" in caplog.text
    msg = protocol.hook_payload_to_daemon_message({
        "hook_event_name": "Notification", "session_id": "s",
        "notification_type": "permission_prompt", "tool_name": "Bash",
        "message": "Claude needs your permission to use Bash",
        "cwd": str(tmp_path)})
    asyncio.run(d._handle_message(msg))
    assert d._session_states["s"]["state"] == "waiting"
