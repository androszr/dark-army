"""Pins for the phone's agent row and richer board cards.

`ios/` has no test target by explicit decision, so this is a Python lint over
the Swift source — `test_phone_theme_drift.py`'s pattern. It pins the layout
arithmetic, the tolerant-decode rule, wire-key parity with the daemon (the
phone reads nothing the Mac does not publish), the shared manual-check wording,
and that writes go through `/api/action` without opening SSE. A moved file
or an emptied pin must fail loudly.
"""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
DAEMON = ROOT / "host" / "dark_army_daemon"
PANEL_CARD = ROOT / "panel" / "Sources" / "BobPanel" / "BoardCardView.swift"

PROCESS = PHONE / "ProcessTable.swift"
MODELS = PHONE / "Models.swift"
CARD_DETAIL = PHONE / "CardDetailView.swift"
BOARD = PHONE / "BoardView.swift"
ANSWER = PHONE / "AnswerBox.swift"
FLEET = PHONE / "FleetView.swift"
NEEDS_YOU = PHONE / "NeedsYouView.swift"
PANEL_PROCESS = ROOT / "panel" / "Sources" / "BobPanel" / "ProcessTable.swift"
PANEL_VIEW = ROOT / "panel" / "Sources" / "BobPanel" / "PanelView.swift"

WIRE_KEYS = (
    "tool",
    "link_state",
    "dispatch_error",
    "plan_path",
    "queue_state",
    "queue_reason",
    "manual_check_due",
    "needs_you",
    "manual_steps",
    "prompt",
    "prompt_truncated",
    "summary_truncated",
    "close_note",
    "closed_by_name",
    "counts",
    "branch",
    "model",
    "can_type",
    "can_stop",
    "can_close",
    "channel",
    "reply_options",
    "options",
    "header",
    "dispatch_enabled",
    "tools",
    "projects",
    "session_id",
    "refine_state",
    "create_token",
    "notifications",
    "permissions",
    "trend",
    "subagent_rows",
    "card_title",
)

DAEMON_PIN_FILES = (
    DAEMON / "daemon.py",
    DAEMON / "daemon_board.py",   # the board verbs moved here whole (pure move)
    DAEMON / "board.py",
    DAEMON / "session_stats.py",
)

BADGE = "MANUAL CHECK NEEDED"


def _read(path: Path) -> str:
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


def test_the_sources_are_there():
    assert PROCESS.is_file()
    assert MODELS.is_file()
    assert CARD_DETAIL.is_file()
    assert BOARD.is_file()
    assert PANEL_CARD.is_file()
    for path in DAEMON_PIN_FILES:
        assert path.is_file(), f"missing daemon pin file: {path}"
    assert list(PHONE.glob("*.swift")), "no Swift sources under ios/BobPhone"


def test_the_agents_row_is_the_shared_row_with_no_fixed_name_column():
    """Agents draws `LookRow`: face, name, one line, one end word."""
    assert "PhoneProcessRow" not in _read(PROCESS)
    views = _read(PHONE / "AgentsListViews.swift")
    assert "LookRow(" in views
    assert "width: 76" not in views


def test_the_agents_row_caps_no_line():
    """The work description wraps (`test_phone_text_in_full.py`)."""
    for name in ("AgentsListViews.swift", "LookCards.swift"):
        text = _read(PHONE / name)
        assert ".lineLimit(" not in text, name
        assert "fixedSize(horizontal: false, vertical: true)" in text, name


def test_models_and_card_detail_decode_tolerantly():
    banned = "try c.decode("
    for path in (MODELS, CARD_DETAIL):
        text = _read(path)
        assert banned not in text, f"{path.name} uses synthesized-style decode"
        # Anti-vacuous: Models still decodes through the helpers.
        if path == MODELS:
            assert "c.value(" in text
            assert "c.maybe(" in text
            assert "struct WorkRecordHead" in text


def test_the_phone_reads_only_keys_the_daemon_publishes():
    assert WIRE_KEYS, "wire-key list must not be empty"
    daemon = "\n".join(_read(path) for path in DAEMON_PIN_FILES)
    phone = _read(MODELS) + _read(CARD_DETAIL) + _read(BOARD) + _read(ANSWER)
    for key in WIRE_KEYS:
        assert key in daemon, (
            f"wire key {key!r} is not in daemon.py/daemon_board.py/board.py/"
            "session_stats.py "
            "— the phone must not invent fields the Mac does not publish")
        assert key in phone, (
            f"wire key {key!r} is missing from the phone source")


def test_the_command_line_prefers_the_card_title():
    """The daemon publishes `card_title` only beside its own placeholder name,
    which is non-empty — so a rung below `agent.name` would never fire."""
    body = _func(_read(FLEET), "private func agentFacts(")
    assert "agent.cardTitle.isEmpty ? agent.cardTitle : agent.name" in body


def test_a_due_manual_check_is_named_on_both():
    # The card window keeps the heading; tiles and phone say it in
    # `CardStateRule`'s words.
    sheet = _read(PANEL_CARD.parent / "BoardCardSheet.swift")
    assert f'CardSectionTitle("{BADGE}"' in sheet, (
        f"panel card window no longer carries {BADGE!r}")
    for folder in (PANEL_CARD.parent, BOARD.parent):
        rule = _read(folder / "CardStateRule.swift")
        assert 'say(.check, headline, "Your check"' in rule


def test_the_phone_posts_actions_and_never_opens_sse():
    swift_files = list(PHONE.glob("*.swift"))
    assert swift_files, "no Swift sources to sweep"
    action_files = []
    post_files = []
    for path in swift_files:
        text = path.read_text()
        if "/api/action" in text:
            action_files.append(path.name)
        if 'httpMethod = "POST"' in text:
            post_files.append(path.name)
        assert "/api/events" not in text, path.name
        assert "text/event-stream" not in text, path.name
    assert "Actions.swift" in action_files, (
        "/api/action must live in the actions helper")
    assert "Pairing.swift" in post_files
    # The client's six home legs ride `HomeChannel`, so the POST that used
    # to live in Client.swift is HomeTransport.swift's now.
    assert "HomeTransport.swift" in post_files
    pairing = _read(PHONE / "Pairing.swift")
    assert "/api/pair" in pairing
    assert "/api/action" not in pairing


@pytest.mark.parametrize(
    "path",
    [PROCESS, MODELS, CARD_DETAIL, BOARD, ANSWER, FLEET, PANEL_CARD,
     *DAEMON_PIN_FILES],
)
def test_pin_files_exist(path):
    """A missing file is a failure, never a skip."""
    assert path.is_file(), f"missing file: {path}"


# --- Fleet chips carry a live count -----------------------------------------



def _fleet_is_still_the_fleet(text: str) -> None:
    # Anti-vacuous: the file still declares the strip.
    assert "struct PhoneProjectStrip" in text


def test_fleet_chips_draw_a_live_count():
    text = _read(FLEET)
    _fleet_is_still_the_fleet(text)
    signature = text[text.index("private func chip("):]
    signature = signature[:signature.index("{")]
    assert "count: Int" in signature
    assert text.count('Text("\\(count)")') == 1
    assert text.count(".monospacedDigit()") >= 1
    count_text = text[text.index('Text("\\(count)")'):]
    count_text = count_text[:count_text.index("if working")]
    assert "Theme.mono(10)" in count_text


def test_fleet_chip_order_and_size_are_unchanged():
    text = _read(FLEET)
    _fleet_is_still_the_fleet(text)
    # The chips are the board's open projects since 1 Dec 2026, through the
    # shared choice (`BoardProjects.names` -> `FleetProjects.names`) — still
    # sorted, and the pin follows the sort rather than being dropped.
    assert "choice.names(board: snapshot.board)" in text
    names = text[text.index("static func names("):]
    names = names[:names.index("\n    static func ")]
    assert ".sorted()" in names
    assert text.count("minHeight: 44") == 1
    # The chip's padding, plus the strip's own, which the Board drops when it
    # pins the strip above its list.
    assert text.count("padding(.vertical, 6)") == 1
    assert text.count("padding(.vertical, pinned ? 0 : 6)") == 1
    # The marks are the shared state mark, as on the Mac rail (6 Dec 2026).
    assert "StateMarkView(mark: .waiting)" in text
    assert "StateMarkView(mark: .working)" in text
    assert "Capsule().fill(Theme.needsYou)" not in text
    assert "Circle().fill(Theme.phosphor)" not in text


def test_fleet_view_is_not_byte_pinned_to_the_panel():
    text = _read(FLEET)
    _fleet_is_still_the_fleet(text)
    drift = _read(Path(__file__).with_name("test_phone_theme_drift.py"))
    assert "FleetView" not in drift, (
        "the panel has no FleetView; a byte pairing would fail on line one")


# --- AGE column, shared FleetAge.text -----------------------------------------

_TEXT_NEEDLE = "static func text(startedAt"
_SPOKEN_NEEDLE = "static func spoken(startedAt"
_ANCHOR_NEEDLE = "static func anchor(startedAt"


def _brace_chunk(text, start):
    brace = text.find("{", start)
    assert brace >= 0, f"no opening brace after {start}"
    depth = 0
    for i, ch in enumerate(text[brace:], brace):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    raise AssertionError("unclosed brace")


def _func(text, needle):
    start = text.find(needle)
    assert start >= 0, f"missing {needle!r}"
    return _brace_chunk(text, start)


def _struct(text, name):
    start = text.find(f"struct {name}")
    assert start >= 0, f"no struct {name}"
    return _brace_chunk(text, start)


def test_fleet_age_text_and_spoken_match_the_panel():
    phone = _read(PROCESS)
    panel = _read(PANEL_PROCESS)
    phone_text = _func(phone, _TEXT_NEEDLE)
    panel_text = _func(panel, _TEXT_NEEDLE)
    assert phone_text == panel_text
    assert '"—"' in phone_text
    assert "< 60" in phone_text
    assert "< 3600" in phone_text
    phone_spoken = _func(phone, _SPOKEN_NEEDLE)
    panel_spoken = _func(panel, _SPOKEN_NEEDLE)
    assert phone_spoken == panel_spoken
    assert "< 60" in phone_spoken
    assert "< 3600" in phone_spoken
    assert 's == 1 ? "1 second"' in phone_spoken
    assert "spokenAge" not in panel


def test_fleet_age_anchor_matches_the_panel_and_both_rows_read_it():
    phone = _read(PROCESS)
    panel = _read(PANEL_PROCESS)
    assert _func(phone, _ANCHOR_NEEDLE) == _func(panel, _ANCHOR_NEEDLE)
    assert phone.count(_ANCHOR_NEEDLE) == 1 and panel.count(_ANCHOR_NEEDLE) == 1
    assert "FleetAge.anchor(" in _struct(panel, "ProcessRow")
    # The agent sheet's head says how long it has waited or worked and no
    # age from the start, so a finished row is never aged from it there.
    head = _read(PHONE / "AgentDetailView.swift").split("private func head(", 1)[1]
    assert "startedAt" not in head.split("private var menu: AgentMenu", 1)[0]


def test_the_panel_sorts_by_start_and_the_phone_by_its_own_rule():
    """Agents has no AGE column; its order is `AgentsRules.arrange`'s
    (`test_phone_agents.py`). The Mac's order is untouched."""
    text = _read(PROCESS)
    assert "startedAt" in text
    assert "durationSeconds" not in text
    assert "AgentsRules.arrange(" in _read(FLEET)
    # The sort moved with the fleet fold (5 Dec 2026, panel-redraw-speed):
    # `PanelView.byStart` delegates to `FleetFold.byStart`.
    fold = _read(ROOT / "panel" / "Sources" / "BobPanel" / "FleetFold.swift")
    by_start = _func(fold, "static func byStart(")
    assert "ka < kb" in by_start
    assert "FleetFold.byStart(" in _read(PANEL_VIEW)


def test_needs_you_draws_compact_rows_that_clip_nothing():
    """The list draws its own row (`AskRow`) — face or glyph, title, project,
    age, detail in full — not the fleet's five-column row, and caps nothing:
    the phone does not clip prose."""
    text = _read(NEEDS_YOU)
    cards = _read(NEEDS_YOU.with_name("AskCards.swift"))
    assert "PhoneProcessRow" not in text + cards
    assert "AskRow(item: item, client: client, inFull: true" in text
    assert "AskRules.waited(since: item.since" in cards
    assert ".lineLimit(" not in text + cards
    assert cards.count("fixedSize(horizontal: false, vertical: true)") >= 4


