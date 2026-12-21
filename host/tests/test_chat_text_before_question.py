"""The chat keeps the words written before a question (21 Dec 2026).

Claude Code writes one journal record per content block, sharing the
message id. A turn that asked a question with no reply text, only thinking,
shows the thinking, labelled, ahead of the question.
"""
from __future__ import annotations

import json
from pathlib import Path

from dark_army_daemon import chief
from dark_army_daemon.conversation import (
    THINKING_LEAD,
    ConversationReader,
    _Accum,
    fold_claude,
)

ROOT = Path(__file__).resolve().parents[2]
MODEL = "claude-opus-5-5"
STATUS = ("### Briefing\n- Alpha is on the design\n\n"
          "| card | state |\n|---|---|\n| One | Done |\n| Two | Running |")
ASK = {"questions": [{"header": "Next", "question": "What next for the board?",
                      "options": [{"label": "Stand by for now"}]}]}


def rec(mid, block, ts="2026-12-21T13:58:57Z"):
    return {"type": "assistant", "timestamp": ts,
            "message": {"id": mid, "model": MODEL, "role": "assistant",
                        "content": [block]}}


def thinking(mid, words):
    return rec(mid, {"type": "thinking", "thinking": words, "signature": "sig"})


def text(mid, words):
    return rec(mid, {"type": "text", "text": words})


def tool(mid, name, tin, tid="t1"):
    return rec(mid, {"type": "tool_use", "id": tid, "name": name, "input": tin})


def fold(records):
    acc = _Accum()
    for r in records:
        fold_claude(r, acc)
    return acc.turns


def kinds(turns):
    return [t.kind for t in turns]


def test_status_text_shows_whole_above_the_question():
    turns = fold([thinking("m1", ""), text("m1", STATUS),
                  tool("m1", "AskUserQuestion", ASK)])
    assert kinds(turns) == ["agent", "agent", "tool"]
    assert turns[0].text == STATUS
    assert turns[1].text.startswith("**Next** · ")


def test_thinking_only_question_shows_the_thinking_labelled():
    turns = fold([thinking("m1", ""), thinking("m1", "Alpha is on the design artifact"),
                  tool("m1", "AskUserQuestion", ASK)])
    assert kinds(turns) == ["agent", "agent", "tool"]
    assert turns[0].text.startswith(THINKING_LEAD)
    assert "Alpha is on the design artifact" in turns[0].text
    assert turns[1].text.startswith("**Next** · ")


def test_thinking_is_not_shown_when_the_message_wrote_text():
    turns = fold([thinking("m1", "x"), text("m1", "status"),
                  tool("m1", "AskUserQuestion", ASK)])
    assert all(THINKING_LEAD not in t.text for t in turns)


def test_thinking_before_an_ordinary_tool_is_never_shown():
    turns = fold([thinking("m1", "plan the read"),
                  tool("m1", "Bash", {"command": "ls"})])
    assert "agent" not in kinds(turns)


def test_empty_thinking_adds_nothing():
    turns = fold([thinking("m1", ""), tool("m1", "AskUserQuestion", ASK)])
    assert kinds(turns) == ["agent", "tool"]


def test_thinking_does_not_carry_into_another_message():
    turns = fold([thinking("a", "secret plan"), tool("a", "Bash", {"command": "ls"}, "t1"),
                  tool("b", "AskUserQuestion", ASK, "t2")])
    assert all(THINKING_LEAD not in t.text for t in turns)
    assert all("secret plan" not in t.text for t in turns)


def test_a_record_with_no_id_carries_no_thinking():
    turns = fold([thinking("", "orphan"), tool("", "AskUserQuestion", ASK)])
    assert all(THINKING_LEAD not in t.text for t in turns)


def test_second_question_in_a_message_adds_no_second_thinking():
    turns = fold([thinking("m1", "why"), tool("m1", "AskUserQuestion", ASK, "t1"),
                  tool("m1", "AskUserQuestion", ASK, "t2")])
    assert sum(THINKING_LEAD in t.text for t in turns) == 1


def test_delta_read_shows_the_thinking_once_before_the_question(tmp_path):
    path = tmp_path / "j.jsonl"
    records = [thinking("m1", ""), thinking("m1", "Alpha is on the design"),
               tool("m1", "AskUserQuestion", ASK)]
    path.write_text("".join(json.dumps(r) + "\n" for r in records[:2]),
                    encoding="utf-8")
    reader = ConversationReader()
    first = reader.page("claude", str(path), 0, "")
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(records[2]) + "\n")
    second = reader.page("claude", str(path), first["next_seq"], first["key"])
    turns = first["turns"] + second["turns"]
    leads = [t for t in turns if THINKING_LEAD in t["text"]]
    assert len(leads) == 1
    order = [t["text"][:12] for t in turns if t["kind"] == "agent"]
    assert order[0].startswith(THINKING_LEAD[:12])
    assert order[1].startswith("**Next**")


def test_the_rule_is_pinned_in_the_brief_and_both_clients():
    swift = (ROOT / "panel/Sources/BobPanel/MissionChatPane.swift").read_text(encoding="utf-8")
    assert f'static let thinkingLead = "{THINKING_LEAD}"' in swift
    rule = "Write the update as your reply's own text; words only in your thinking never reach the person"
    assert rule in chief.NEXT_QUESTION
    assert rule in chief.render(["\u2713 Done: x"])
    brief = (ROOT / "docs/chief-agent-brief.md").read_text(encoding="utf-8")
    assert "reply's own text" in " ".join(brief.split())
