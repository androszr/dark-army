"""The phone reads the reply route; it never works one out.

`ios/` has no test target by explicit decision, so this is a Python lint over
the Swift source — `test_phone_needs_you.py`'s pattern. It pins that
`Models.swift` decodes `reply_via` tolerantly (an older Mac sends no key),
that `AnswerBox.swift`'s reply gate is still the Mac's `channel` and nothing
derived from `reply_via`, and that the placeholder names the typed route.
"""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
MODELS = PHONE / "Models.swift"
ANSWER = PHONE / "AnswerBox.swift"
PANEL_MODELS = ROOT / "panel" / "Sources" / "BobPanel" / "Models.swift"


def _read(path: Path) -> str:
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


@pytest.mark.parametrize("path", [MODELS, ANSWER, PANEL_MODELS])
def test_the_pinned_files_exist(path):
    _read(path)


def test_models_decode_reply_via_with_an_empty_default():
    src = _read(MODELS)
    assert src.count('case replyVia = "reply_via"') == 1
    assert re.search(r'replyVia = c\.value\(\.replyVia, ""\)', src)
    assert re.search(r'var replyVia = ""', src)


def test_the_panel_decodes_the_same_key_the_same_way():
    src = _read(PANEL_MODELS)
    assert src.count('case replyVia = "reply_via"') == 1
    assert re.search(r'replyVia = c\.value\(\.replyVia, ""\)', src)


def test_can_reply_is_still_stopped_and_channel_with_no_second_derivation():
    # The offered reply buttons keep the stopped-and-channel gate; the route
    # word is drawn, never decided from.
    box = _read(ANSWER)
    assert "stopped, agent.channel, !agent.replyOptions.isEmpty" in box
    assert "replyVia" not in box
    chat = _read(ANSWER.parent / "ConversationView.swift")
    lines = [line for line in chat.splitlines() if "replyVia" in line]
    assert lines == ['            if agent.replyVia == "typed" {']


def test_the_placeholder_names_the_typed_route():
    chat = _read(ANSWER.parent / "ConversationView.swift")
    assert 'note("Your message is typed into its terminal.", Look.muted)' in chat


def test_the_conversation_composer_is_always_drawn_and_never_gated():
    """26 Sep 2026: the chat's message field is pinned under the page and
    drawn whether the agent is working or stopped; only an open ask stands in
    its place. The Mac's own refusal, if any, is the note."""
    chat = _read(ANSWER.parent / "ConversationView.swift")
    dock = chat.split("private var dock: some View", 1)[1].split("\n    }\n", 1)[0]
    drawn = dock.split("if ask != .none {", 1)[1].split("} else {", 1)[1]
    assert drawn.strip().startswith("MessageField(")
    assert "stopped" not in dock and "canReply" not in dock
