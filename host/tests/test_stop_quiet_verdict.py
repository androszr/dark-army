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

from dark_army_daemon import chief, protocol
from dark_army_daemon import session_stats as ss
from dark_army_daemon.daemon import BobDaemon
from dark_army_menubar.hooks import NOTIFY_SCRIPT


REPORT = ("Done.\n\n## Work done\n**Asked:** x\n**Changed:** y\n"
          "**Verified:** z\n**Unchecked:** Nothing - every check above ran.")
LEFT_OPEN = "All filed.\n\nclose-out: terminal left open; the person closes it"

TABLE = [
    ("a report", REPORT, True, ""),
    ("a report with a tldr", REPORT + "\n<!-- bob-tldr: pick -->", False, "ask"),
    ("a report with actions", REPORT + "\n<!-- bob-actions: A | B -->", False,
     "ask"),
    ("a left-open line", LEFT_OPEN, True, ""),
    ("a left-open line quoted mid-message",
     "close-out: terminal left open\nShall I go on?", False, ""),
    ("a left-open line with a tldr", LEFT_OPEN + "\n<!-- BOB-TLDR: x -->",
     False, "ask"),
    ("plain prose", "The file is at host/x.py.", False, ""),
    ("a heading that is not the report", "## Work done later", False, ""),
    ("empty", "", False, ""),
    ("nothing is needed", "The helper is still out.\n\n**Nothing is needed "
     "from you.**", False, "clear"),
    ("nothing needed said in the tldr", "Still running.\n<!-- bob-tldr: Nothing "
     "is needed from you. -->", False, "clear"),
    ("nothing needed beside a question", "Which one?\nNo action needed.",
     False, ""),
    ("an ask for the Chief Agent alone", "Waiting.\nFor the Chief Agent to "
     "settle: <!-- bob-actions: A | B -->", False, ""),
]


def _script_namespace():
    """NOTIFY_SCRIPT's own rule, exec'd without running its main."""
    src = NOTIFY_SCRIPT.split('if __name__ == "__main__"')[0]
    ns = {"__name__": "notify_under_test"}
    exec(compile(src, "notify", "exec"), ns)  # noqa: S102 - our own script
    return ns


@pytest.mark.parametrize("name,text,want,closing", TABLE,
                         ids=[t[0] for t in TABLE])
def test_the_script_and_the_daemon_agree(name, text, want, closing, tmp_path):
    assert ss.closing_kind(text) == closing
    assert _script_namespace()["_closing_kind"](text) == closing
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
        "Say `go` and I'll start.", "Type `yes` to continue.",
        "Say the word and I'll push it.", "I'm waiting for you to say go.",
        "I still need your approval.", "I'm waiting for you.",
        "Done. Please confirm that I may push.",
        "Which colour do you want?\n\nFor the Chief Agent to settle: may I"
        " press it?",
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

#: An order alone: a card's session asks with it, a staff report does not.
ORDERS = {t for t in ASKS[True] if t.startswith(
    ("Please open", "Press Allow", "Run `./build.sh", "Done. Two steps"))}

#: Ordinary staff reports: asking words, and no question for the person.
STAFF_REPORTS = (
    "I won't press or hand on 4d until you say the pause is over.",
    "**Needs you**\n- The stale card: please dismiss it.",
    "Nothing new needs you.\n\n1. Open the app\n2. Check the menu bar",
    "Tell me if you want step 11 queued too.",
    "Done.\nFor the Chief Agent to settle: may I press it?",
)


@pytest.mark.parametrize("want", [True, False])
def test_asks_person_is_only_a_clear_question(want):
    names = _script_namespace()
    script, outright = names["_asks_person"], names["_asks_outright"]
    for text in ASKS[want]:
        assert (ss.asks_person(text), script(text)) == (want, want), text
        staff = want and text not in ORDERS
        assert (ss.asks_outright(text), outright(text)) == (staff, staff), text
    if not want:
        return  # The rest is the same for both rows: once is enough.
    assert len(ORDERS) == 4
    # The older heading silences a card's session whole; a staff row still
    # reads what stands above it.
    above = "Which colour?\nQuestion for the Chief Agent: may I?"
    assert (ss.asks_person(above), script(above)) == (False, False)
    assert (ss.asks_outright(above), outright(above)) == (True, True)
    counts = [chief.waiting_line(items, prompts, questions)
              for items in ([], [{}], [{"ready": "merge"}, {"ready": "plan"}])
              for prompts in range(3) for questions in range(3)]
    for text in (*STAFF_REPORTS, *counts):
        assert (ss.asks_person(text), script(text)) == (True, True), text
        assert (ss.asks_outright(text), outright(text)) == (False, False), text
    # This thread's own time: a busy machine must not read as a slow rule.
    began = time.thread_time()
    for piece in ("```a\n", '"` ', "https://x", "\u201c", "wait for ", "- ",
                  "* 1. ", "then ", "so ", ". ** "):
        script(piece * (100_000 // len(piece)))
        outright(piece * (100_000 // len(piece)))
    assert time.thread_time() - began < 5.0
    assert ss.asks_person(None) is False
    assert ss.asks_outright(None) is False and outright(None) is False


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
    assert sent["asks_outright"] is msg["asks_outright"] is False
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


#: The Lead's report of 28 Dec: a card title, quoted, holding a quoted question.
TITLE = ('- "iPhone: the "What should change?" box fits the smallest screen" '
         'is already being built')


@pytest.mark.parametrize("text,asks", [
    (TITLE, False),
    (TITLE + ' (see "x"). Which one?', True),
    ('He asked "why? and left the "rest" open', True),
], ids=["the title alone", "a question of its own", "unpaired quotes"])
def test_quoted_title_is_read_as_quoted(text, asks):
    names = _script_namespace()
    assert (ss.asks_outright(text), names["_asks_outright"](text)) == (asks, asks)
    assert (ss.asks_person(text), names["_asks_person"](text)) == (asks, asks)


QUIET_HEADINGS = [
    "Here is the report.\n\n## Is it safe?\nYes, the old file stays as it is.",
    "**Does it cost anything?**\n\nNo, it runs on this Mac.",
    "**Is old work lost?** Very unlikely; the file is copied first.",
]


@pytest.mark.parametrize("text", QUIET_HEADINGS,
                         ids=["heading", "bold line", "run-in"])
def test_an_answered_heading_asks_nobody(text):
    names = _script_namespace()
    assert ss.asks_outright(text) is True
    assert ss.staff_asks_outright(text) is False
    assert names["_staff_asks_outright"](text) is False
    sent = protocol.hook_payload_to_daemon_message(
        {"hook_event_name": "Stop", "session_id": "s", "cwd": "/x",
         "last_assistant_message": text})
    assert sent["asks_outright"] is False
    # The rule is the Stop's alone: how the turn closes is unchanged.
    assert ss.closing_kind(text) == names["_closing_kind"](text) == ""


@pytest.mark.parametrize("text", [
    "All done.\n\n## Is that the last step?",
    "## Is the old way kept?\n\n- keep it\n- drop it",
    "## Is this what you meant?\nYes, it is.",
    "**Is it safe?** No. Tell me which file to keep.",
    "## Is it safe?\n## What comes next\nYes, done.",
    "**Is it safe?** Yes, it is.\n\nAnd the old folder?",
    "**Is it safe?** Probably, but nobody has run it.",
], ids=["last said", "list below", "to the person", "the answer asks",
        "heading below", "open elsewhere", "unsure"])
def test_an_unanswered_heading_still_asks(text):
    names = _script_namespace()
    assert ss.staff_asks_outright(text) is True
    assert names["_staff_asks_outright"](text) is True


def test_the_heading_rule_leaves_the_mark_alone():
    names = _script_namespace()
    reminder = "A card waits.\n<!-- bob-tldr: Press   Merge. -->"
    asking = "Which file?\n<!-- bob-tldr: Press Merge. -->"
    marks = {ss.ask_mark(reminder), names["_ask_mark"](reminder),
             ss.ask_mark(reminder.replace("   ", " "))}
    assert len(marks) == 1 and len(marks.pop()) == 16
    assert ss.ask_mark(asking) == names["_ask_mark"](asking) == ""
    assert ss.ask_mark("Done.") == ""


#: Answers that leave the matter open: each follows a heading question.
STILL_OPEN = (
    "No decision yet.", "No decision has been made.",
    "Not without a yes from Sam.", "Not without your approval.",
    "Not without approval.", "Not until someone signs off.",
    "Not before a person says so.", "No, not until Sam says so.",
    "None of this is decided.", "Only after a go-ahead.", "Only after a yes.",
    "No backup exists, so it waits for a go-ahead.",
    "Not merged. Waiting for the word to go.", "No, unless told otherwise.",
    "No. Waiting on approval:\n\n- the merge\n- the rebuild",
    "Not my call.", "No. It needs a go.", "Only when somebody agrees.",
    "Not merged yet.", "Yes, if Sam agrees.", "Yes or no.",
    "No, a person has to press it.", "Yes is my recommendation.",
)


def test_a_pending_answer_under_a_heading_still_asks():
    names = _script_namespace()
    for answer in STILL_OPEN:
        for head in ("**Is it merged?** ", "## Is it merged?\n\n"):
            text = head + answer
            assert ss.staff_asks_outright(text) is True, text
            assert names["_staff_asks_outright"](text) is True, text
    # A proposal is no heading, however plain the words below it.
    for text in ("**Merge it now?** Yes, it is done.", "## Do it now?\nYes."):
        assert ss.staff_asks_outright(text) is True, text
        assert names["_staff_asks_outright"](text) is True, text
    for answer in ("Only one that is new.", "Very unlikely; nothing runs."):
        text = "**Is it merged?** " + answer
        assert ss.staff_asks_outright(text) is False, text
