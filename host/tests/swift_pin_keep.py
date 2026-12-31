"""The keep registry of the Swift-pin audit: the checks no batch may delete.

`tools/swift_pin_audit.py` reads it to sort a test into category **A**;
`test_swift_pin_keep.py` holds it to `CLAUDE.md` and to the tests on disk, so
a rule added to the project's byte-pinned list without a pin turns the suite
red, and a pin removed by a later batch is named by node id.

Not a test module (no `test_` prefix): pytest never collects it.

Paths are repository-relative. An entry is a test file (every test in it is
kept), a node id `host/tests/<file>.py::<function>` (that function alone,
every parametrised case of it) or a Swift test file where the rule's only
pin is an XCTest.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

_T = "host/tests/"

#: Rule name -> the test files or node ids that pin it.
INVARIANT_PINS: dict[str, tuple[str, ...]] = {
    # CLAUDE.md, *Shared rules are byte-pinned across clients*.
    "BoardRowFold": (_T + "test_board_rows.py",),
    "BoardEpics": (_T + "test_board_epics_pin.py",),
    "TerminalWhereabouts": (_T + "test_detail_tabs.py",),
    "CardSections": (_T + "test_card_sections.py",),
    "CardTimeline": (_T + "test_card_timeline.py",),
    "ProviderChoice": (_T + "test_provider_switcher.py",),
    "Markdown": (_T + "test_phone_theme_drift.py",),
    "MarkdownBlocks": (_T + "test_markdown_blocks.py",),
    "Areas": (_T + "test_crew.py",),
    "Specialists": (_T + "test_phone_theme_drift.py",),
    "AgentChatter": (_T + "test_agent_chatter.py",),
    "LedgerWeek": (_T + "test_ledger_week.py",),
    "CostBreakdown": (_T + "test_agent_state_mark.py",),
    "Insights": (_T + "test_insights_pin.py",),
    "PrepareClock": (_T + "test_prepare_clock.py",),
    "LimitPressure": (_T + "test_limit_pressure.py",),
    "CastQuotes": (_T + "test_cast_quotes.py",),
    "WorkReport": (_T + "test_work_report_parse.py",),
    "BoardCardDelta": (_T + "test_board_card_delta.py",),
    "Inbox.oneEntryPerSubject": (
        _T + "test_live_activity.py::"
        "test_a_card_bound_to_a_stopped_session_takes_its_entry_the_phones_one_entry_rule",
        "ios/BobPhoneTests/PhoneInboxTests.swift",
    ),
    "FlagRules": (_T + "test_feature_flag_rules.py",),
    "GoalThreadRule": (_T + "test_goal_thread_phone.py",),
    "SentPictures": (_T + "test_sent_pictures.py",),
    "LookRules": (_T + "test_mac_look.py",),
    "AskRules": (_T + "test_mac_ask_first.py",),
    "ChiefPaneRules": (_T + "test_mac_ask_first.py",),
    "AnotherPass": (_T + "test_change_request.py",),
    "RefusalRecovery": (_T + "test_refusal_recovery.py",),
    "AgentStateMark": (_T + "test_agent_state_mark.py",),
    "WorkRoad": (_T + "test_work_road.py",),
    "WorkInHand": (_T + "test_work_in_hand_swift.py",),
    "BoardQueueLine": (_T + "test_board_queue_column.py",),
    "BoardQueueRules": (_T + "test_mac_board_columns.py",),
    "BoardSort": (_T + "test_mac_board_columns.py",),
    "MergeRunRule": (_T + "test_mac_board_lines.py",),
    "ShipWords": (_T + "test_mac_board_lines.py",),
    "IdeaCard": (_T + "test_mac_board_lines.py",),
    # The other invariants a Swift-reading test guards.
    "DetailTab": (_T + "test_detail_tabs.py",),
    "CardActionWeight": (_T + "test_card_action_weight.py",
                         _T + "test_phone_parity_verbs.py"),
    "product name": (_T + "test_product_name.py",),
    "cast roster": (_T + "test_cast.py", _T + "test_identity.py"),
    "X-Bob-Token": (
        _T + "test_composer_priority.py",
        _T + "test_phone_composer_attach_prepare.py",
        _T + "test_phone_quick_decisions.py",
        _T + "test_phone_terminal.py",
        _T + "test_phone_writes.py",
        _T + "test_terminal_socket.py",
        _T + "test_terminal_stream.py",
        _T + "test_source_conventions.py::"
        "test_the_panel_sends_x_bob_token_and_never_authorization",
    ),
    "CommRules": (_T + "test_comm_rules.py",),
    "CommChat": (_T + "test_comm_chat.py",),
    "RunFigures": (_T + "test_run_figures.py",),
    "CardMerge": (_T + "test_card_merge_rule.py",),
    "CardStateRule": (_T + "test_mac_board_cards.py",),
    "CardCheckRule": (_T + "test_mac_board_cards.py",),
    "CardVerbWords": (_T + "test_mac_board_cards.py",),
    "HowSoonRule": (_T + "test_mac_card_window.py",),
    "FieldLines": (_T + "test_mac_message_field.py",),
    "ChatJump": (_T + "test_mac_message_field.py",),
}

#: What a pin's text must contain to be said to name the rule, where the
#: rule's own name is not a word in the test (any one of them will do).
NEEDLES: dict[str, tuple[str, ...]] = {
    "Inbox.oneEntryPerSubject": ("oneEntryPerSubject",),
    "product name": ("Dark Army",),
    "cast roster": ("NAMES",),
}

#: What a batch may never touch, beyond `INVARIANT_PINS`.
KEEP_RULES: tuple[str, ...] = (
    "every file and node id in INVARIANT_PINS",
    "every test that imports tests.swift_source (a byte pin by construction)",
    "every test that compiles or runs Swift (tests.swift_build, or a traced "
    "swiftc / xcrun / xcodebuild spawn)",
    "test_ui_counts.py and ui_counts.py (the deliberate UI-count table)",
)

#: Test helpers whose users are kept, by module name.
KEEP_HELPERS = frozenset({"swift_source", "swift_build", "ui_counts"})
#: Whole files kept by `KEEP_RULES`.
KEEP_FILES = frozenset({"tests/test_ui_counts.py", "tests/ui_counts.py"})


def _split(entry: str) -> tuple[str, str | None]:
    path, _, node = entry.partition("::")
    return path, (node or None)


def pin_index(pins: dict[str, tuple[str, ...]] | None = None
              ) -> tuple[frozenset[str], frozenset[str]]:
    """`(files, nodes)` in the form pytest prints under `host/`:
    `tests/test_x.py` and `tests/test_x.py::name`."""
    files: set[str] = set()
    nodes: set[str] = set()
    for entries in (pins or INVARIANT_PINS).values():
        for entry in entries:
            path, node = _split(entry)
            if not path.startswith("host/"):
                continue
            rel = path[len("host/"):]
            (nodes if node else files).add(f"{rel}::{node}" if node else rel)
    return frozenset(files), frozenset(nodes)


def is_pinned(nodeid: str,
              index: tuple[frozenset[str], frozenset[str]] | None = None) -> bool:
    """Is the pytest node id (`tests/test_x.py::name[case]`) an invariant pin?"""
    files, nodes = index or pin_index()
    path = nodeid.split("::", 1)[0]
    if path in files or path in KEEP_FILES:
        return True
    return re.sub(r"\[.*\]$", "", nodeid) in nodes


def claude_md_rules(text: str) -> list[str]:
    """The rule names in CLAUDE.md's *Shared rules are byte-pinned* bullet:
    every backticked word that starts with a capital letter."""
    start = text.find("- **Shared rules are byte-pinned")
    if start < 0:
        return []
    end = text.find("\n- **", start + 1)
    bullet = text[start:end if end > 0 else len(text)]
    seen: list[str] = []
    for word in re.findall(r"`([A-Z][A-Za-z0-9_.]*)`", bullet):
        if word not in seen:
            seen.append(word)
    return seen


def _functions(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(node.name)
    return names


def problems(root: Path, rules: list[str] | None = None,
             pins: dict[str, tuple[str, ...]] | None = None,
             swift_text: bool = True) -> list[str]:
    """Everything wrong with the registry against the tree at `root`.

    Empty when every rule in `rules` has an entry, every entry's file exists
    and names the rule, and every node id resolves to a function in its file.
    `swift_text=False` checks a Swift test file's existence alone, so a caller
    that is not itself a reader of the apps' Swift opens none.
    """
    pins = INVARIANT_PINS if pins is None else pins
    out: list[str] = []
    for rule in rules or []:
        if rule not in pins:
            out.append(f"{rule}: no INVARIANT_PINS entry")
    for rule, entries in pins.items():
        if not entries:
            out.append(f"{rule}: no pin listed")
        needles = NEEDLES.get(rule, (rule,))
        for entry in entries:
            path, node = _split(entry)
            file = root / path
            if not file.is_file():
                out.append(f"{rule}: {entry} does not exist")
                continue
            if path.endswith(".swift") and not swift_text:
                continue
            text = file.read_text(encoding="utf-8")
            if not any(n in text for n in needles):
                out.append(f"{rule}: {entry} does not name it")
            if node is not None and node not in _functions(file):
                out.append(f"{rule}: {entry} is gone")
    return out
