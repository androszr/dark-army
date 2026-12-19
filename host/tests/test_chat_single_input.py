"""The Mac chat has one input field: its own composer.

19 Dec 2026: a stopped hosted session drawn as a chat showed two text fields,
the chat's composer ("Your turn — message …") and, above it, the detail's
free-text `ReplyBar` ("Reply — typed into its terminal…"). The chat reuses the
detail's `StdoutPane` for its answer bars, and that pane drew `ReplyBar`
whenever the session was stopped. Both type into the same terminal, so the
chat now asks the pane to leave the reply bar out (`composerReplies`), keeping
its buttons, permission and wrap-up bars. A lint over the Swift source, the
pattern of `test_phone_typed_reply.py`.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"


def _read(name: str) -> str:
    path = PANEL / name
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


def test_the_pane_draws_the_reply_bar_only_when_no_composer_replies():
    src = _read("ProcessTable.swift")
    assert "var composerReplies: Bool = false" in src
    assert re.search(r"if layout\.reply, !composerReplies \{\s*ReplyBar\(", src)
    assert "l.composerReplies == r.composerReplies" in src


def test_the_chat_answer_bars_hand_the_reply_to_the_composer():
    src = _read("MissionChatPane.swift")
    bars = src.split("private func answerBars(_ a: CommAnswers)", 1)[1].split("\n    }\n", 1)[0]
    assert "StdoutPane(" in bars
    assert "composerReplies: true" in bars
