"""The Stop hook's own verdict on a finished report.

At Stop time the transcript may not yet hold the closing report, so the hook
handler works the verdict out from the payload's last message and sends only
a bool, `quiet_report`. The daemon prefers it and reads the file only when
the key is missing.
"""
import asyncio
import json
import time

import pytest

from dark_army_daemon import protocol
from dark_army_daemon import session_stats as ss
from dark_army_daemon.daemon import BobDaemon
from dark_army_menubar.hooks import NOTIFY_SCRIPT


REPORT = ("Done.\n\n## Work done\n**Asked:** x\n**Changed:** y\n"
          "**Verified:** z\n**Unchecked:** Nothing - every check above ran.")
LEFT_OPEN = "All filed.\n\nclose-out: terminal left open; the person closes it"

TABLE = [
    ("a report", REPORT, True),
    ("a report with a tldr", REPORT + "\n<!-- bob-tldr: pick -->", False),
    ("a report with actions", REPORT + "\n<!-- bob-actions: A | B -->", False),
    ("a left-open line", LEFT_OPEN, True),
    ("a left-open line quoted mid-message",
     "close-out: terminal left open\nShall I go on?", False),
    ("a left-open line with a tldr", LEFT_OPEN + "\n<!-- BOB-TLDR: x -->", False),
    ("plain prose", "The file is at host/x.py.", False),
    ("a heading that is not the report", "## Work done later", False),
    ("empty", "", False),
]


def _script_namespace():
    """NOTIFY_SCRIPT's own rule, exec'd without running its main."""
    src = NOTIFY_SCRIPT.split('if __name__ == "__main__"')[0]
    ns = {"__name__": "notify_under_test"}
    exec(compile(src, "notify", "exec"), ns)  # noqa: S102 - our own script
    return ns


@pytest.mark.parametrize("name,text,want", TABLE, ids=[t[0] for t in TABLE])
def test_the_script_and_the_daemon_agree(name, text, want, tmp_path):
    tp = tmp_path / "s.jsonl"
    tp.write_text(json.dumps({"type": "assistant", "message": {
        "role": "assistant", "content": [{"type": "text", "text": text}]}}) + "\n")
    assert ss.finished_quietly(str(tp)) is want
    assert ss.quiet_report(text) is want
    assert _script_namespace()["_quiet_report"](text) is want


def _seen():
    return {"hook": {}, "event": "Stop", "session_id": "s", "project": "p",
            "pid": 1, "provider": "claude", "tool_name": "", "cwd": "/x",
            "transcript_path": "/t"}


@pytest.mark.parametrize("key", ["last_assistant_message", "lastAssistantMessage"])
def test_protocol_sends_the_verdict_not_the_words(key):
    hook = {"hook_event_name": "Stop", "session_id": "s", "cwd": "/x",
            key: REPORT}
    msg = protocol.hook_payload_to_daemon_message(hook)
    assert msg["quiet_report"] is True
    assert "Work done" not in json.dumps(msg)


def test_no_message_means_no_key():
    msg = protocol.hook_payload_to_daemon_message(
        {"hook_event_name": "Stop", "session_id": "s", "cwd": "/x"})
    assert "quiet_report" not in msg


def _stop(**extra):
    return {"event": "add", "hook": "Stop", "session_id": "s",
            "message": "Waiting for input", **extra}


def _daemon(tmp_path, transcript_text=None):
    tp = tmp_path / "s.jsonl"
    if transcript_text is not None:
        tp.write_text(json.dumps({"type": "assistant", "message": {
            "role": "assistant",
            "content": [{"type": "text", "text": transcript_text}]}}) + "\n")
    d = BobDaemon()
    d._session_states["s"] = {"state": "working", "last_event": time.time(),
                              "prompted": True, "subagents": set(),
                              "transcript_path": str(tp)}
    return d


def test_a_quiet_verdict_wins_over_a_transcript_without_the_report(tmp_path):
    d = _daemon(tmp_path)  # no file: the report is not flushed yet
    asyncio.run(d._handle_message(_stop(quiet_report=True)))
    assert "s" not in d._active_notifications
    assert d._session_states["s"]["state"] == "idle"


def test_a_false_verdict_raises_the_card(tmp_path):
    d = _daemon(tmp_path, REPORT)
    asyncio.run(d._handle_message(_stop(quiet_report=False)))
    assert "s" in d._active_notifications


def test_a_missing_or_non_bool_verdict_falls_back_to_the_transcript(tmp_path):
    for extra in ({}, {"quiet_report": "yes"}):
        d = _daemon(tmp_path, REPORT)
        asyncio.run(d._handle_message(_stop(**extra)))
        assert "s" not in d._active_notifications
        d = _daemon(tmp_path, "plain")
        asyncio.run(d._handle_message(_stop(**extra)))
        assert "s" in d._active_notifications


def test_a_grok_verdict_is_not_trusted(tmp_path):
    d = _daemon(tmp_path)
    asyncio.run(d._handle_message(_stop(quiet_report=True, provider="grok")))
    assert "s" in d._active_notifications
