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


#: What a staff chat or a judged reviewer must say to call the person: it
#: asks. A failure, another language and a question to the Chief Agent do not.
ASKS = {
    True: [
        "Which one should I use?", "Which one\uff1f", "Reply with 1 or 2.",
        "Let me know.", "Done.\n<!-- bob-tldr: pick -->",
        "Done.\n<!-- bob-actions: A | B -->", "Tell me which slide.",
        "I am waiting for your\napproval.", "Please open it.", "Your call.",
        "> Which one do we want?", "```\nWhich one?", "Do it `now? or later",
        'A 5" screen or a 6 one?', "Look: https://x.example/a?",
        "Reply `go` to continue.", "Type yes to delete the branch.",
        "Press Allow on the Mac, then I will retry.",
        "Give me the API key and I'll finish the setup.",
        "Pick one and I will carry on.", "Awaiting input.",
        "Run `./build.sh --install` and check the menu bar.",
        "Done. Two steps left:\n1. Open the app\n2. Check the menu bar",
        "I need a password to continue.",
    ],
    False: [
        "", "  \n", "```\ncode\n```", "The build failed with 3 errors.",
        "Gotowe, wybra\u0142em.", "You've hit your weekly limit.",
        "Done.\nQuestion for the Chief Agent: which one?",
        "Fixed.\n```\nwhy? please\n```\nThe `a?b` flag is added.",
        "Saved at https://x.example/a?b=1 and [it](https://x.example/?q=2).",
        'The slide with "Which one?" and \u201cshall we\u201d is updated.',
        "The film script is open in a new tab.", "Done. Nothing else changed.",
    ],
}


@pytest.mark.parametrize("want", [True, False])
def test_asks_person_is_only_a_clear_question(want):
    script = _script_namespace()["_asks_person"]
    for text in ASKS[want]:
        assert (ss.asks_person(text), script(text)) == (want, want), text
    began = time.monotonic()
    for piece in ("```a\n", '"` ', "https://x", "\u201c", "wait for ", "- ",
                  "* 1. ", "then "):
        script(piece * (200_000 // len(piece)))
    assert time.monotonic() - began < 2.0
    assert ss.asks_person(None) is False


def _seen():
    return {"hook": {}, "event": "Stop", "session_id": "s", "project": "p",
            "pid": 1, "provider": "claude", "tool_name": "", "cwd": "/x",
            "transcript_path": "/t"}


@pytest.mark.parametrize("key", ["last_assistant_message", "lastAssistantMessage"])
def test_protocol_sends_the_verdict_not_the_words(key):
    hook = {"hook_event_name": "Stop", "session_id": "s", "cwd": "/x",
            key: REPORT}
    msg = protocol.hook_payload_to_daemon_message(hook)
    assert msg["quiet_report"] is True and "asks_nothing" not in msg
    sent = _script_namespace()["_on_stop"](hook, _seen())
    assert sent["asks_person"] is msg["asks_person"] is False
    assert "Work done" not in json.dumps(sent)
    assert "Work done" not in json.dumps(msg)


def test_no_message_means_no_key():
    msg = protocol.hook_payload_to_daemon_message(
        {"hook_event_name": "Stop", "session_id": "s", "cwd": "/x"})
    assert "quiet_report" not in msg and "asks_person" not in msg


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


def test_repeated_unclosed_markers_are_read_in_no_time():
    """Two seconds is generous: the old pattern took over twenty here."""
    script = _script_namespace()["_asks_person"]
    for opening in ("<!-- bob-tldr: a ", "<!-- bob-actions: a "):
        text = opening * 10_000
        started = time.monotonic()
        assert (ss.asks_person(text), script(text)) == (False, False)
        assert time.monotonic() - started < 2
