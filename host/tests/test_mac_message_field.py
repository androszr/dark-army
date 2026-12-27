"""One message field in every chat on the Mac (step 7b, 27 Dec 2026).

A lint over the Swift source; what the field does is `MessageFieldTests` and
what it says `MessageFieldDeskTests`.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
PHONE = ROOT / "ios" / "BobPhone"


def _code(path: Path) -> str:
    return re.sub(r"^\s*//.*$", "", path.read_text(encoding="utf-8"), flags=re.M)


SOURCES = {p.name: _code(p) for p in sorted(PANEL.glob("**/*.swift"))}


def _users(needle: str) -> list[str]:
    return [name for name, text in SOURCES.items() if needle in text]


def test_one_field_in_every_chat():
    assert _users("struct MessageField: View") == ["MessageField.swift"]
    assert _users("CyberTextFieldMac(") == ["MessageField.swift"]
    assert SOURCES["MessageField.swift"].count("CyberTextFieldMac(") == 1
    assert _users(" MessageField(session:") == ["MissionChatPane.swift"]
    for gone in ("ReplyBar", "struct CommRail:", "CommComposerMac", "CyberDockRainMac",
                 "CyberEdgeSweepMac", "CyberFieldOverlay"):
        assert _users(gone) == [], gone


def test_the_chat_that_is_open_is_the_one_written_to():
    """The words, the draft and the answer all carry the pane's own session."""
    pane = SOURCES["MissionChatPane.swift"]
    field = pane[pane.index("private var field: some View"):]
    assert "MessageField(session: session," in field[:field.index("\n    }\n")]
    body = SOURCES["MessageField.swift"]
    assert "CommDrafts.set(session, text)" in body
    assert "a.session == b.session" in body, "a changed chat is never skipped"


def test_stop_is_the_only_key_the_field_types():
    body = SOURCES["MessageField.swift"]
    assert body.count("press(CommRules.stopKey)") == 2  # its button and Escape
    assert "terminalInput" not in body and "typeKeys" not in body


def test_its_two_keys_live_in_the_one_table():
    table = SOURCES["WindowCommands.swift"]
    for event in ("expand_field", "attach_file"):
        assert table.count(f'"{event}"') == 1, event
    assert ".keyboardShortcut(" not in SOURCES["MessageField.swift"].replace(
        ".keyboardShortcut(.return, modifiers: .command)", "")


def test_the_line_rule_is_the_phones():
    assert (PANEL / "FieldLines.swift").read_bytes() == (PHONE / "FieldLines.swift").read_bytes()


def test_the_new_files_name_no_stream():
    for name in ("MessageField.swift", "MessageFieldDesk.swift", "FieldLines.swift"):
        assert "panel_terminal" not in SOURCES[name], name
    desk = (PANEL / "MessageFieldDesk.swift").read_text()
    assert re.findall(r"^import (\w+)", desk, flags=re.M) == ["Foundation"]


def test_the_jump_is_the_phones():
    assert (PANEL / "ChatJump.swift").read_bytes() == (PHONE / "ChatJump.swift").read_bytes()
    # The key is the table's alone, and the glide is moved in one place.
    assert SOURCES["WindowCommands.swift"].count('"newest_message"') == 1
    assert _users("ChatJump.position(") == ["ChatNewest.swift"]


def test_a_chat_that_did_not_load_says_so_in_the_phones_words():
    title = re.search(r'failedTitle = "([^"]+)"', SOURCES["MessageFieldDesk.swift"]).group(1)
    assert f'"{title}"' in (PHONE / "CommChatView.swift").read_text()


def test_the_old_chat_parts_are_gone():
    for gone in ("ChatAnswerHold", "CommMatrixRain", "CommPhaseBar", "CommNewPill",
                 "CommAskDock", "CommChatClock"):
        assert _users(gone) == [], gone
