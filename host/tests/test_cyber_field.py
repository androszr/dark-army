# host/tests/test_cyber_field.py
"""The message field's text on the phone (5 Dec 2026,
plans/2026-12-05-comm-cyber-composer.md).

`CyberComposer.swift` holds the text view of `MessageField`. The typing
effects it was named for are gone from both apps, and the chats draw no
"thinking" row under the replies.
"""

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PANEL = REPO / "panel" / "Sources" / "BobPanel"
PHONE = REPO / "ios" / "BobPhone"


def test_neither_app_keeps_the_effects():
    for home in (PANEL, PHONE):
        assert not (home / "CyberField.swift").exists()
        composer = (home / "CyberComposer.swift").read_text()
        # No layer, rain or sweep, and nothing that ticks.
        assert re.findall(r"Cyber\w*(?:Overlay|Layer|Rain|Sweep)|CADisplayLink", composer) == []


def test_the_phones_message_field_is_the_cyber_field_plain():
    # The system's caret and no letter effects, rain or edge sweep.
    field = (PHONE / "MessageField.swift").read_text()
    assert "CyberTextField(text: text" in field
    composer = (PHONE / "CyberComposer.swift").read_text()
    assert "caretRect" not in composer.split("func caretLine(", 1)[0]
    assert "func draw(" not in composer
    assert "tv.tintColor = Look.accent.uiColor" in composer
    # An agent's chat on the phone writes through that same message field.
    assert "MessageField(" in (PHONE / "ConversationView.swift").read_text()
    assert "CyberTextField(" not in (PHONE / "AnswerBox.swift").read_text()


def test_the_thinking_row_under_the_replies_is_gone():
    for path in (PHONE / "CommChatView.swift", PANEL / "MissionChatPane.swift"):
        text = path.read_text()
        assert "if running { thinking }" not in text
        assert "private var thinking: some View" not in text


def test_the_phone_composers_scale_with_dynamic_type():
    """UI audit Q6: the field's UIKit font rides `UIFontMetrics` and
    follows a text-size change live."""
    composer = (PHONE / "CyberComposer.swift").read_text()
    assert "view.textView.adjustsFontForContentSizeCategory = true" in composer
    assert "view.placeholder.adjustsFontForContentSizeCategory = true" in composer
    # Set only when the caller hands in a new font, so UIKit's own rescale
    # is never undone on the next update.
    assert "if coordinator.appliedFont != font {" in composer
    # The message field uses the system face, scaled the same way.
    field = (PHONE / "MessageField.swift").read_text()
    assert "CyberTextField.scaledSystem(17)" in field
    assert "UIFontMetrics(forTextStyle: .body).scaledFont(for: UIFont.systemFont(ofSize: size))" in composer


def test_the_persons_bubble_is_prose_at_body_size():
    chat = (PHONE / "CommChatView.swift").read_text()
    bubble = chat.split("struct ChatPersonBubble: View {", 1)[1].split("\nstruct ", 1)[0]
    assert ".font(Theme.Text.body.prose())" in bubble
    assert "Text(text)\n                    .font(Theme.Text.meta.mono())" not in bubble
