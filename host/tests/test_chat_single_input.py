"""The Mac chat has one input field: its own message field.

19 Dec 2026: a stopped hosted session drawn as a chat showed two text fields,
the chat's own and the page's reply bar. The question above the field is
asked for without its own line, and every reply is written in the chat. A lint
over the Swift source, the pattern of `test_phone_typed_reply.py`.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"


def _read(name: str) -> str:
    path = PANEL / name
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


def test_the_chat_draws_no_second_field():
    src = _read("MissionChatPane.swift")
    bars = src.split("private func answerBars(_ a: CommAnswers)", 1)[1].split("\n    }\n", 1)[0]
    # Own words are written in the chat's one field, which the question
    # gives the caret to.
    assert "ChatAskQuestion(handle: handle," in bars
    assert "ownWords: ownWords ? .host {" in _read("ChatAskBar.swift")
    assert src.count("MessageField(") == 1
    for name in ("AgentVerbBars.swift", "AgentSummary.swift", "RowBars.swift"):
        assert "ReplyBar" not in _read(name), name
