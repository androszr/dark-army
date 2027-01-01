#!/usr/bin/env python3
"""suite_budget.py: a change takes out at least as many tests, and as much
test time, as it adds, but for a capped tenth of time (`SHARE`).

    python3 tools/suite_budget.py card
    python3 tools/suite_budget.py check [--collect]
    python3 tools/suite_budget.py landing --base <commit>
    python3 tools/suite_budget.py ask-raise --suite S --reason "..." --asked "..."
    python3 tools/suite_budget.py suggest --cases N --seconds S
    python3 tools/suite_budget.py suggest --refresh [--record <record.rows.jsonl>]
    python3 tools/suite_budget.py ratchet [--times DUMP] [--panel-log L] [--phone-log L]
    python3 tools/suite_budget.py opening
    python3 tools/suite_budget.py settle
    python3 tools/suite_budget.py protected --since <commit>
    python3 tools/suite_budget.py targets
    python3 tools/suite_budget.py swift --log <file> [--suite panel|phone]

The contract is `docs/test-budget.md`. The limits are in
`host/tests/budget/budget.json`. Only the person's press on Dark Army's own
question makes a raised one count (`approvals`); `ask-raise` writes the wish for
it, and only with the person's own words asking. `ratchet` and `suggest --refresh` write too, atomically.

A change is measured from the source of the test files it touched, on both
sides: functions, times the rows of literal tables. A whole host run hands in
its ids as well, which count the computed tables. Time is never a clock
reading: every test has a reference time (`times.json`), and only a test the
change adds is measured, against the known tests of the same run.

A change may be over in time by a tenth of what the test files it changes
already took (`MOST` at most), while what all such overruns add up to stays
under `HELD`. That total is in a git note on the judged commit (`NOTES`).

Stdlib only and Python 3.9-compatible: the merge check runs it under whatever
`python3` the app's shell has.
"""
from __future__ import annotations

import argparse
import ast
import collections
import difflib
import functools
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

SUITES = ("host", "panel", "phone", "other")
#: Where each suite's tests are written, from the repository root.
PLACES = {"host": ("host/tests/",), "panel": ("panel/Tests/",),
          "phone": ("ios/BobPhoneTests/", "ios/BobPhoneWidgetTests/")}
#: `other` is every test file outside those, by its name, but for the copies of
#: somebody else's.
ELSEWHERE = re.compile(r"(?:^|/)(?:test_[^/]*\.py|[^/]*_test\.py|[^/]*\.test\.[cm]?[jt]s|"
                       r"[^/]*Tests\.swift)$")
COPIED = "/skills/security-audit/upstream/"
BUDGET = "host/tests/budget/budget.json"
TIMES = "host/tests/budget/times.json"
RETIRE = "host/tests/budget/retire_next.json"
GUARD = "host/tests/guard_tier.py"
PINS = "host/tests/swift_pin_keep.py"
TOOL = "tools/suite_budget.py"
#: What judges a change: said out loud when the change edits it.
RULE = (TOOL, "tools/landing_check.py", "tools/train_blame.py", "host/tests/budget_watch.py",
        "host/tests/budget/")
#: The raises the person pressed yes to, as Dark Army hands them to a merge
#: check, and its own record, which only a run outside a merge check reads.
RAISES_ENV = "DARK_ARMY_TEST_RAISES"
RAISES_FILE = "~/.dark-army/test-limits.json"
#: The tests proven to fail only on a busy Mac (`tools/flaky_list.py`).
FLAKY_ENV = "DARK_ARMY_FLAKY_TESTS"
FLAKY_FILE = "~/.dark-army/flaky-tests.json"
#: Minutes a merge's suite may take, as first written down (30 Dec 2026); the
#: median of the last `MERGE_LAST` green checks lowers them, nothing raises them.
MERGE_MINUTES = {"host": 5.5, "panel": 2.7, "phone": 16.0}
MERGE_LAST = 20
#: A test under this many reference seconds costs the flat rate.
SLOW = 0.05
FLAT = 0.005
#: A test the change adds is charged its measured time only from here on: one
#: clock reading of a quick test on a busy Mac says nothing.
CLEAR = 0.5
#: Less than this is nothing: it would be printed as 0.00.
TINY = 0.005
#: Before a run's slow reading makes a change red, its dearest tests are timed
#: again, alone: this many functions, all together within this many seconds.
AGAIN_MOST = 8
AGAIN_SECONDS = 60
#: How alike two names or two bodies are for one test renamed and edited.
SIMILAR = 0.6
#: Rows of the retire list, at most.
RETIRE_ROWS = 500
#: How much a change may be over in time: this share of what the test files it
#: changes already took, this many seconds at most, and only while all such
#: overruns together stay under what each suite holds.
SHARE = 0.10
MOST = 5.0
HELD = {"host": 10.0, "panel": 5.0, "phone": 5.0, "other": 0.0}
#: `refs/notes/test-time`: `{suite: [over, used]}` on each commit judged.
NOTES = "test-time"
#: How an `inside the 10%` line ends where its figure is not the source's own.
#: The app reads the first (`merges.OVER_TIME_RUN`).
THIS_RUN = ", measured in this run"
EARLIER = ", measured by an earlier check of this branch"
#: Protected tests that went because their feature did: id -> the reason.
#: An id is `tests/test_x.py::name` or `<swift path>::Class.test`.
PROTECTED_RETIRED: dict = {
    "tests/test_comm_chat.py::test_the_window_is_held_while_the_reader_is_scrolled_up":
        "folded, every assert kept, into test_a_long_chat_draws_only_its_newest_bubbles, "
        "same file",
    "tests/test_comm_chat.py::test_both_chats_draw_day_dividers_copy_and_load_earlier_at_the_top":
        "loading at the top is gone (Load more is a press): "
        "test_both_chats_draw_day_dividers_copy_and_load_earlier_on_a_press, same file, "
        "holds the dividers and the copy; ChatHoldsStillTests on the Mac and the phone "
        "hold that nothing loads by scrolling",
    "tests/test_comm_rules.py::test_mission_control_shows_on_fleet_only_with_live_helpers":
        "the helpers exception went: test_the_mac_table_keeps_mission_control_out_of_the_"
        "project_lists, same file, and PanelRedrawSpeedTests hold that no Team agent is listed",
    "panel/Tests/BobPanelTests/AnswerLayoutTests.swift::"
    "AnswerLayoutTests.testCannotTypeNoteWording":
        "the pane that said it is gone: AskModelTests.testWhatCannotBeAnsweredHere holds the "
        "sentence and that it never says at the Mac",
    "panel/Tests/BobPanelTests/BoardAutopilotTests.swift::"
    "BoardAutopilotTests.testABlankGoalIdIsAPersonsOwnCard":
        "the goal bands are gone: RowSelectionTests.testPicksOutliveASearchAndLeaveWithTheirCard "
        "has the blank goal id",
    "panel/Tests/BobPanelTests/BoardFoldTests.swift::"
    "BoardFoldTests.testRowFlipsAreReadDroppedAndWrittenInRowOrderBesideTheOtherKeys":
        "the board has columns now: testColumnFoldsAreReadAndWrittenBesideTheOtherKeys, same "
        "file",
    "panel/Tests/BobPanelTests/BoardMergeVerbTests.swift::"
    "BoardMergeVerbTests.testArmingReviewMergeDropsEveryOtherArm":
        "a card's presses are not armed any more; "
        "test_mac_card_window.py::test_no_arming_slot_survives_in_the_panel",
    "panel/Tests/BobPanelTests/BoardMergeVerbTests.swift::"
    "BoardMergeVerbTests.testMergeAndFixArmInTheirOwnSlotsAndDisarmTogether":
        "a card's presses are not armed any more; "
        "test_mac_card_window.py::test_no_arming_slot_survives_in_the_panel",
    "panel/Tests/BobPanelTests/BulkClearDoneTests.swift::"
    "BulkClearDoneTests.testBothConfirmationStagesCanBeCancelled":
        "one question instead of two stages: testTheQuestionCanBeCancelled, same file",
    "panel/Tests/BobPanelTests/BulkClearDoneTests.swift::"
    "BulkClearDoneTests.testIntentAndFirstConfirmationCannotSend":
        "one question instead of two stages: testOnlyTheQuestionsYesSends, same file",
    "panel/Tests/BobPanelTests/ChatCardTests.swift::"
    "ChatCardTests.testAPressSendsNothingBeforeTheHoldEnds":
        "the chat's own hold is gone: AskPressesTests.testOnePressSendsOnceAfterTheWait",
    "panel/Tests/BobPanelTests/ChatCardTests.swift::ChatCardTests.testARefusalIsShown":
        "the chat's own hold is gone: AskPressesTests.testARefusalIsKeptRetriedAndPutAway",
    "panel/Tests/BobPanelTests/ChatCardTests.swift::"
    "ChatCardTests.testAnItemThatIsGoneSendsNothing":
        "the chat's own hold is gone: "
        "AskPressesTests.testAChangedOrMissingQuestionSendsNothingAndSaysSo",
    "panel/Tests/BobPanelTests/ChatCardTests.swift::ChatCardTests.testUndoSendsNothing":
        "the chat's own hold is gone: AskPressesTests.testUndoTakesItBack",
    "panel/Tests/BobPanelTests/CodexCapabilityTests.swift::"
    "CodexCapabilityTests.testExplanationPrecedenceAndOlderSnapshotFallback":
        "the pane that said it is gone: AskModelTests.testWhatCannotBeAnsweredHere has the "
        "older snapshot's words, testCodexOwnershipAndQuestionCapabilitiesAreIndependent "
        "Codex's own",
    "panel/Tests/BobPanelTests/FleetTilesTests.swift::"
    "FleetTilesTests.testAPermissionPromptOnARunningRowSaysRunWithTheNeedsYouEdge":
        "its word is needs you now: AgentOrderTests.testAnAgentThatWaitsStandsAboveEveryOther "
        "has a running one that waits, its place and its mark",
    "panel/Tests/BobPanelTests/LedgerLayoutTests.swift::"
    "LedgerLayoutTests.testFigureLineJoinsTokenCostReportedAndDashOnOneLine":
        "the joined line is gone: "
        "LedgerFoldTests.testTheHeadlineIsTheTokenCostOfAllThreeAndTheReportIsNotAdded",
    "panel/Tests/BobPanelTests/RelayDevicesMenuTests.swift::"
    "RelayDevicesMenuTests.testARefusedBotAccessChangeIsNeverSilent":
        "one rule for every device press now: testARefusedPressIsNeverSilent, same file",
    "panel/Tests/BobPanelTests/RowSelectionTests.swift::"
    "RowSelectionTests.testAdmitsRefusesASecondProjectFolder":
        "any card may be ticked, the step is refused: testTheStepCardsShare, same file",
    "panel/Tests/BobPanelTests/RowSelectionTests.swift::"
    "RowSelectionTests.testBacklogRefusesASecondProjectFolder":
        "any card may be ticked, the step is refused: testTheStepCardsShare, same file",
    "tests/test_board_rows.py::test_claude_md_says_rows_and_names_the_key":
        "the key's name changed: test_claude_md_names_the_rule_and_the_key, same file",
    "tests/test_board_rows.py::"
    "test_the_habit_file_gained_a_new_key_and_never_reads_the_retired_one":
        "now two retired keys: "
        "test_the_habit_file_gained_a_new_key_and_never_reads_the_retired_ones, same file",
    "tests/test_card_merge_rule.py::"
    "test_the_board_sends_the_three_verbs_and_the_window_keeps_its_slots":
        "the window's slots are gone: "
        "test_one_file_sends_the_three_verbs_for_the_board_and_the_window, same file",
    "tests/test_card_sections.py::"
    "test_both_views_reset_the_open_set_on_card_swap_and_stage_change":
        "the Mac opens a window for each card: "
        "test_the_phone_resets_its_tab_on_card_swap_and_stage_change, same file",
    "tests/test_card_sections.py::test_closing_the_card_window_disarms_the_tiles_slots":
        "a card's presses are not armed any more: "
        "test_closing_a_card_puts_its_question_away, same file",
    "tests/test_cyber_field.py::test_a_send_stamps_the_episode_and_clears_it_after":
        "neither field plays an episode: test_neither_app_keeps_the_effects, same file",
    "tests/test_cyber_field.py::test_both_comm_composers_are_the_cyber_field":
        "the Mac has its own field: test_the_phones_message_field_is_the_cyber_field_plain, "
        "same file, and test_mac_message_field.py::test_one_field_in_every_chat",
    "tests/test_cyber_field.py::test_the_mac_and_the_phone_share_one_file":
        "both copies are deleted: test_neither_app_keeps_the_effects, same file",
    "tests/test_cyber_field.py::test_the_overlays_take_no_touch_and_respect_reduce_motion":
        "the effects are gone from the phone: "
        "test_neither_app_keeps_the_effects, same file",
    "tests/test_cyber_field.py::test_the_layer_ticks_only_while_there_is_something_to_draw":
        "the effects are gone from the phone: "
        "test_neither_app_keeps_the_effects, same file",
    "tests/test_cyber_field.py::test_the_rules_run":
        "the effects are gone from the phone: "
        "test_neither_app_keeps_the_effects, same file",
    "tests/test_delivery_lead.py::test_a_reply_at_either_door_is_turned_away":
        "the person may write to the Delivery Agent now (plans/2026-12-27-scout-agent- "
        "delivery-agent-2-mac-window-and-writing.md)",
    "tests/test_detail_tabs.py::test_a_row_in_an_editor_kept_its_band_on_the_panel":
        "the band is gone: Jump is in the page's one verb bar, and what each kind of terminal "
        "says is DetailTabTests.testTheWordsNeverSendSomebodyToAnEditorForAGoneTerminal",
    "tests/test_detail_tabs.py::"
    "test_summary_leads_with_needs_you_then_progress_and_the_card_tab_holds_the_rest":
        "the page's new order: "
        "test_summary_puts_the_question_first_and_the_card_tab_holds_the_rest, same file",
    "tests/test_detail_tabs.py::test_the_rules_are_pure_and_live_in_their_own_file":
        "read the names of rules that changed; DetailTabTests runs them",
    "tests/test_detail_tabs.py::test_the_rules_are_tabled_in_swift":
        "read the text of a Swift test; DetailTabTests is that test",
    "tests/test_kill_switch.py::test_the_emergency_menu_leads_with_the_kill_switch":
        "it stands last now, past Quit: test_the_native_rows_end_with_the_kill_switch, same "
        "file",
    "tests/test_own_terminal_spawn.py::test_here_has_its_own_arm_slot":
        "a card's start is not armed on the Mac any more: "
        "test_start_in_a_new_tab_is_a_verb_of_its_own, same file, keeps the phone's half",
    "tests/test_review_merge_all_rule.py::test_refusal_lines_fade_on_their_own":
        "a refusal stays until it is closed: BoardMergeRunTests."
        "testOneRefusedNeedsYouAndTheRestAreMergedAndStayUntilClosed",
    "tests/test_phone_terminal.py::test_the_stream_is_asked_of_the_home_channel_and_a_403_forgets_the_pairing":
        "a plain 403 no longer forgets a pairing; the same test, renamed to "
        "..._and_only_a_goodbye_forgets_the_pairing, pins the stricter rule",
    "tests/test_permission_prompts_providers.py::test_grok_second_ask_replaces_first":
        "said twice: test_permission_text_swap.py::test_grok_takes_a_new_request_s_words "
        "holds that the second request's words replace the first row",
    "tests/test_permission_prompts_providers.py::"
    "test_grok_detail_fallback_carries_a_command_when_present":
        "said twice: test_permission_text_swap.py::test_grok_s_own_record_is_shown_before_the_message "
        "holds that the log's command is the one shown",
}
#: A test whose name or file says it guards access, a secret, a locked door or
#: destruction is never payment, listed in `guard_tier.py` or not.
GUARDS = re.compile(
    r"secret|token|passw|credential|sealed|loopback|40[134]|authori|unauthor|"
    r"forbid|refus|deny|denied|permission|leak|redact|delet|destr|kill|wipe|"
    r"overwrit|clobber|damaged|corrupt|rollback|backup|enrol|pairing|door|"
    r"(?<![a-z])lan_|relay|metachar|travers|symlink|untrusted|poison|inject|nobody|"
    r"cannot|only_the|persons|unsafe|risk|allow|reaches|400|scan|private|outside|"
    r"contain|approv|caller|let_in|scrub|never_print|issue_report|notify_script|"
    r"crash_tally", re.IGNORECASE)
#: Wider, for the retire list alone: what a person should not be offered.
NOT_OFFERED = re.compile(
    r"never|only|stop|close|clear|remove|evict|lost|lose|held|kept|keep|merge|"
    r"push|chief|confirm|guard|trust|recover|crash|owner|person|auth|access|"
    r"secur|_api\.py|ship|press|hand_off|typ|pid_|answer|autocompact", re.IGNORECASE)
#: A test id that holds what a push scanner takes for a key.
SECRET_LIKE = re.compile(
    r"gh[pousr]_|github_pat_|sk-[A-Za-z0-9]|AKIA|xox[abprs]-|eyJ[A-Za-z0-9]|"
    r"-----BEGIN")


class Unreadable(Exception):
    """What changed could not be read: nothing may be called green."""

    def __init__(self, what="the change could not be read"):
        super().__init__(what)

_SWIFT_FUNC = re.compile(r"\bfunc\s+(test[A-Za-z0-9_]*)\s*\(\s*\)")
_SWIFT_TYPE = re.compile(
    r"^\s*(?:@\w+(?:\([^)]*\))?\s+)*(?:(?:public|private|fileprivate|internal|"
    r"final|open)\s+)*(?:class|extension)\s+(\w+)")
_XCTEST = re.compile(
    r"Test Case '-\[(?:\w+\.)?(\w+) (\w+)\]' (?:passed|failed) \(([\d.]+) seconds\)")
_CLONE = re.compile(
    r"Test case '(\w+)\.(\w+)\(\)' (?:passed|failed) on .*\(([\d.]+) seconds\)")
_PANEL_TEST = re.compile(r"^panel time: (\w+) (\w+) ([\d.]+)$")
_PANEL_CLASS = re.compile(r"^panel class: (\w+) ([\d.]+) (\d+)$")
#: The lines of a Swift run that carry a time (`landing_check.Proof`).
TIME_LINE = re.compile(r"Test [Cc]ase '.*seconds\)|^panel (?:time|class): ")


# --- git ------------------------------------------------------------------

def _git(root, *args):
    """Git's answer as text, or None when it could not give one."""
    try:
        done = subprocess.run(["git", "-C", str(root), *args],
                              stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode:
        return None
    return done.stdout.decode("utf-8", "replace")


def find_base(root):
    """`(comparison commit or None, mode)`. A card branch is measured from
    where it left main, a detached merge or landing commit from its first
    parent, and main's uncommitted edits from `HEAD`."""
    branch = (_git(root, "symbolic-ref", "-q", "--short", "HEAD") or "").strip()
    if branch == "main":
        return ("HEAD" if _git(root, "rev-parse", "-q", "--verify", "HEAD")
                else None), "main"
    if branch:
        for other in ("main", "origin/main"):
            found = _git(root, "merge-base", other, "HEAD")
            if found:
                return found.strip(), "branch"
        return None, "branch"
    parent = _git(root, "rev-parse", "-q", "--verify", "HEAD^1")
    return (parent.strip() if parent else None), "commit"


def changed_files(root, base):
    """Every path that differs between `base` and the working tree."""
    one = _git(root, "diff", "--name-only", "--no-renames", "-z", base, "--")
    two = _git(root, "ls-files", "--others", "--exclude-standard", "-z")
    if one is None or two is None:
        raise Unreadable()
    return sorted(set(p for p in (one + two).split("\0") if p))


def _at(root, base, rel):
    """The file at `base`, `""` only where `base` has none."""
    found = _git(root, "show", "%s:%s" % (base, rel))
    if found is None:
        there = _git(root, "ls-tree", "--name-only", base, "--", rel)
        if there is None or there.strip():
            raise Unreadable()
    return found or ""


def _now(root, rel):
    try:
        return (Path(root) / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def is_test_file(suite, rel):
    if suite == "other":
        return bool(ELSEWHERE.search(rel)) and COPIED not in "/" + rel \
            and not rel.startswith(sum(PLACES.values(), ()))
    if not rel.startswith(PLACES[suite]):
        return False
    if suite == "host":
        name = rel.rsplit("/", 1)[-1]
        return name.endswith("_test.py") \
            or name.startswith("test_") and name.endswith(".py")
    return rel.endswith(".swift")


def test_files(root, suite):
    if suite == "other":
        if not (Path(root) / ".git").exists():
            return []
        listed = _git(root, "ls-files", "-z")
        if listed is None:
            raise Unreadable()
        return [rel for rel in listed.split("\0")
                if is_test_file(suite, rel) and (Path(root) / rel).is_file()]
    found = []
    for place in PLACES[suite]:
        for path in sorted((Path(root) / place).rglob("*")):
            rel = path.relative_to(root).as_posix()
            if is_test_file(suite, rel) and path.is_file():
                found.append(rel)
    return found


# --- reading tests from source ---------------------------------------------

def _rows(node, names):
    """How many rows a table expression holds, or None when only a run can
    say."""
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        if any(isinstance(e, ast.Starred) for e in node.elts):
            return None
        return len(node.elts)
    if isinstance(node, ast.Dict):
        return None if any(k is None for k in node.keys) else len(node.keys)
    if isinstance(node, ast.Name):
        held = names.get(node.id)
        if held is None:
            return None
        return _rows(held, {k: v for k, v in names.items() if k != node.id})
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _rows(node.left, names), _rows(node.right, names)
        return None if left is None or right is None else left + right
    if isinstance(node, ast.Call) and not node.keywords:
        func = node.func
        if isinstance(func, ast.Name) and func.id in ("list", "tuple", "sorted") \
                and len(node.args) == 1:
            return _rows(node.args[0], names)
        if isinstance(func, ast.Attribute) and not node.args \
                and func.attr in ("items", "keys", "values"):
            return _rows(func.value, names)
    return None


def _marked(decorator, names):
    """The rows one decorator multiplies a test by; None when computed."""
    if not (isinstance(decorator, ast.Call)
            and isinstance(decorator.func, ast.Attribute)
            and decorator.func.attr == "parametrize"):
        return 1
    values = decorator.args[1] if len(decorator.args) > 1 else next(
        (k.value for k in decorator.keywords if k.arg == "argvalues"), None)
    found = None if values is None else _rows(values, names)
    return None if found is None else max(1, found)


def _times(decorators, names, start=1):
    total = start
    for decorator in decorators:
        found = _marked(decorator, names)
        total = None if found is None or total is None else total * found
    return total


def _assigned(body):
    out = {}
    for node in body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    out[target.id] = node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None \
                and isinstance(node.target, ast.Name):
            out[node.target.id] = node.value
    return out


@functools.lru_cache(maxsize=4)
def _parsed(source):
    return ast.parse(source)


def must_parse(rel, source):
    """A test file this Python cannot read holds nobody knows how many."""
    if rel.endswith(".py"):
        try:
            _parsed(source)
        except (SyntaxError, ValueError):
            raise Unreadable("Python %d.%d cannot read %s, so its tests cannot "
                             "be counted" % (*sys.version_info[:2], rel))
    return source


def host_functions(source):
    """`{name or Class::name: cases, or None when computed}` for one file."""
    try:
        tree = _parsed(source)
    except (SyntaxError, ValueError):
        return {}
    names = _assigned(tree.body)
    marks = names.get("pytestmark")
    start = 1 if marks is None else _times(
        marks.elts if isinstance(marks, (ast.List, ast.Tuple)) else [marks],
        names)
    out = {}

    def walk(body, prefix, names, factor):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name.startswith("test"):
                    out[prefix + node.name] = _times(
                        node.decorator_list, names, factor)
            elif isinstance(node, ast.ClassDef):
                walk(node.body, prefix + node.name + "::",
                     dict(names, **_assigned(node.body)),
                     _times(node.decorator_list, names, factor))

    walk(tree.body, "", names, start)
    return out


def swift_tests(source):
    """`{Class.test: how often written}` for one Swift file."""
    out = collections.Counter()
    owner = ""
    for line in source.splitlines():
        line = line.split("//", 1)[0]
        kind = _SWIFT_TYPE.match(line)
        if kind and kind.group(1) != "func":
            owner = kind.group(1)
        for name in _SWIFT_FUNC.findall(line):
            out["%s.%s" % (owner, name)] += 1
    text = "\n".join(line.split("//", 1)[0] for line in source.splitlines())
    for name in re.findall(r"@Test\b[^{}]*?\bfunc\s+(\w+)", text):
        out["@Test." + name] += 1
    return dict(out)


_SWIFT_CHILD = re.compile(r"\bclass\s+(\w+)\s*:\s*(\w+)")


def inherited(root, base, suite, changed):
    """The tests that a Swift class new in this change takes over from
    another class of its suite."""
    new = collections.Counter()
    for rel in changed:
        if suite in ("panel", "phone") and is_test_file(suite, rel):
            new.update(_SWIFT_CHILD.findall(_now(root, rel)))
            new.subtract(_SWIFT_CHILD.findall(_at(root, base, rel)))
    new = [pair for pair, n in new.items() if n > 0 and pair[1] != "XCTestCase"]
    if not new:
        return 0
    parents, tests = {}, collections.Counter()
    for rel in test_files(root, suite):
        source = _now(root, rel)
        parents.update(_SWIFT_CHILD.findall(source))
        for key, n in swift_tests(source).items():
            tests[key.split(".", 1)[0]] += n
    total = 0
    for _child, above in new:
        seen = set()
        while above and above not in seen:
            seen.add(above)
            total += tests[above]
            above = parents.get(above)
    return total


def _looped(test, names):
    """The rows a test hides in loops: every entry but the first of a list
    written out in the file, where the loop's body checks something."""
    names = dict(names, **_assigned(test.body))
    return sum(max(0, (_rows(node.iter, names) or 1) - 1)
               for node in ast.walk(test) if isinstance(node, ast.For)
               and any(isinstance(n, ast.Assert) for n in ast.walk(node)))


def _makes_tests(node):
    """A fixture with values, or a hook that decides what is collected."""
    return isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
        node.name == "pytest_generate_tests"
        or node.name.startswith(("pytest_collect", "pytest_pycollect"))
        or any(k.arg == "params" for d in node.decorator_list
               if isinstance(d, ast.Call) for k in d.keywords))


def _reaches_every_file(rel, source):
    """What this file says about tests in others, or None: pytest's settings,
    a `conftest.py`'s fixtures and hooks, a helper that holds tests."""
    name = rel.rsplit("/", 1)[-1]
    if rel in ("host/pytest.ini", "host/tox.ini", "host/setup.cfg",
               "host/pyproject.toml", "host/.pytest.ini"):
        return [line for line in source.splitlines()
                if line.strip() and not line.lstrip().startswith("#")]
    if not (rel.startswith("host/") and name.endswith(".py")):
        return None
    if name == "conftest.py":
        return [ast.dump(node) for node in _parsed(must_parse(rel, source)).body
                if _makes_tests(node) or isinstance(node, ast.ImportFrom)
                and any(a.name == "*" for a in node.names)
                or isinstance(node, ast.Assign) and "pytest_plugins" in ast.dump(node)]
    if rel.startswith("host/tests/") and not is_test_file("host", rel):
        return host_functions(source)
    return None


def whole_growth(root, base, changed):
    """How many more host tests a run finds than at `base`, where this change
    touched what decides about other files' tests; None otherwise."""
    if not any(_reaches_every_file(rel, _at(root, base, rel))
               != _reaches_every_file(rel, _now(root, rel)) for rel in changed):
        return None
    python = _python(root)
    now = collect_counts(root, python, None)
    with tempfile.TemporaryDirectory(prefix="dark-army-budget-") as dest:
        was = collect_counts(dest, python, None) \
            if base_tree(root, base, dest) else None
    if was is None or now is None:
        raise Unreadable("the host tests could not be collected: run the check "
                         "again")
    return sum(now.values()) - sum(was.values())


def only_a_run_can_count(source):
    """Whether pytest finds tests here that the source does not show as such:
    a computed table, a test made by an assignment or inside a branch, tests a
    class inherits, a fixture with values, or tests generated by a hook."""
    if None in host_functions(source).values():
        return True
    try:
        body = _parsed(source).body
    except (SyntaxError, ValueError):
        return False
    for node in body:
        if isinstance(node, ast.ClassDef):
            if node.name.startswith("Test") and node.bases:
                return True
            body = body + node.body
        elif isinstance(node, (ast.If, ast.Try, ast.For, ast.While, ast.With)) \
                and any(getattr(n, "name", "") and n.name.lower().startswith("test")
                        for n in ast.walk(node)):
            return True
        elif _makes_tests(node) or isinstance(node, ast.ImportFrom) and any(
                (a.asname or a.name).startswith(("*", "test", "Test"))
                for a in node.names):
            return True
    return any(name.startswith(("test", "Test")) for name in _assigned(body))


def host_loops(source):
    """`{name or Class::name: rows in its loops}`, only where there are any."""
    try:
        tree = _parsed(source)
    except (SyntaxError, ValueError):
        return {}
    out = {}

    def walk(body, prefix, names):
        for node in body:
            if isinstance(node, ast.ClassDef):
                walk(node.body, prefix + node.name + "::",
                     dict(names, **_assigned(node.body)))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                rows = _looped(node, names)
                if rows:
                    out[prefix + node.name] = rows

    walk(tree.body, "", _assigned(tree.body))
    return out


def _bracket(text, start):
    """`(where the bracket at `start` closes, its commas outside any other)`."""
    depth = commas = 0
    for at in range(start, len(text)):
        depth += {"[": 1, "(": 1, "{": 1, "]": -1, ")": -1, "}": -1}.get(text[at], 0)
        commas += text[at] == "," and depth == 1
        if not depth:
            return at, commas
    return len(text), commas


def swift_loops(does):
    """The same for the text of one Swift test."""
    text = re.sub(r'"(?:\\.|[^"\\])*"', '""', does)
    out = 0
    for loop in re.finditer(r"\bfor\b[^{}]*?\bin\s*(\[|(\w+)\s*\{)", text):
        table, body = loop.end() - 1, loop.end() - 1
        if loop.group(2):  # a list with a name, written in the test
            held = re.search(r"\blet\s+%s\b[^=]*=\s*\[" % loop.group(2), text)
            if not held:
                continue
            table = held.end() - 1
        else:
            body = text.find("{", _bracket(text, table)[0])
        end, rows = _bracket(text, table)
        rows += not text[table + 1:end].rstrip().endswith(",")
        if body >= 0 and "XCT" in text[body:_bracket(text, body)[0]]:
            out += max(0, rows - 1)
    return out


def host_helpers(source):
    """What a host file holds beside its tests."""
    try:
        tree = _parsed(source)
    except (SyntaxError, ValueError):
        return source
    return [ast.dump(part) for node in tree.body
            for part in (node.body if isinstance(node, ast.ClassDef) else [node])
            if not getattr(part, "name", "").startswith("test")]


def host_marks(source):
    """`{name or Class::name: what the test does}`, so a renamed test is
    known as the same one. An empty body has none."""
    try:
        tree = _parsed(source)
    except (SyntaxError, ValueError):
        return {}
    out = {}

    def walk(body, prefix):
        for node in body:
            if isinstance(node, ast.ClassDef):
                walk(node.body, prefix + node.name + "::")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                does = list(node.body)
                if does and isinstance(does[0], ast.Expr) \
                        and isinstance(does[0].value, ast.Constant):
                    does = does[1:]
                if any(not isinstance(n, ast.Pass) for n in does):
                    out[prefix + node.name] = "\n".join(
                        map(ast.unparse, [node.args, *does]))

    walk(tree.body, "")
    return out


def swift_marks(source):
    """The same for one Swift file, by the text between the test's braces."""
    text = "\n".join(line.split("//", 1)[0] for line in source.splitlines())
    owners = []
    at = 0
    for line in text.split("\n"):
        kind = _SWIFT_TYPE.match(line)
        if kind and kind.group(1) != "func":
            owners.append((at, kind.group(1)))
        at += len(line) + 1
    out = {}
    for found in _SWIFT_FUNC.finditer(text):
        start = text.find("{", found.end())
        if start < 0:
            continue
        depth, end = 0, start
        for end in range(start, len(text)):
            depth += {"{": 1, "}": -1}.get(text[end], 0)
            if not depth:
                break
        does = " ".join(text[start + 1:end].split())
        owner = next((name for where, name in reversed(owners)
                      if where < found.start()), "")
        if does:
            out["%s.%s" % (owner, found.group(1))] = does
    return out


def items_of(suite, rel, source):
    """`{key: (cases or None, repository path, bare name, mark, rows in
    loops)}` of one file."""
    if suite == "other":
        if rel.endswith(".py"):
            found = host_functions(source)
        elif rel.endswith(".swift"):
            found = swift_tests(source)
        else:
            found = collections.Counter(re.findall(
                r"^\s*(?:test|it)(?:\.\w+)?\(\s*([\"'`].*?[\"'`])", source, re.M))
        return {"%s::%s" % (rel, k): (n, rel, "%s::%s" % (rel, k), "", 0)
                for k, n in found.items()}
    if suite == "host":
        short = rel[len("host/"):]
        marks, loops = host_marks(source), host_loops(source)
        return {"%s::%s" % (short, q): (n, rel, q.rsplit("::", 1)[-1],
                                        marks.get(q, ""), loops.get(q, 0))
                for q, n in host_functions(source).items()}
    marks = swift_marks(source)
    return {k: (n, rel, k.rsplit(".", 1)[-1], marks.get(k, ""),
                swift_loops(marks.get(k, "")))
            for k, n in swift_tests(source).items()}


def pairs(before, after):
    """`{new key: old key}` for the tests that were renamed or moved: the same
    body first, then the same name."""
    gone = sorted(k for k in before if k not in after)
    new = sorted(k for k in after if k not in before)
    out, used = {}, set()
    for part in (3, 2):
        held = collections.defaultdict(list)
        for key in gone:
            if key not in used and before[key][part]:
                held[before[key][part]].append(key)
        for key in new:
            if key not in out and held.get(after[key][part]):
                out[key] = held[after[key][part]].pop(0)
                used.add(out[key])
    return out


# --- the protected list -----------------------------------------------------

def _value(node, names):
    """A registry's literal, read from source and never run."""
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return names[node.id]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _value(node.left, names) + _value(node.right, names)
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return [_value(e, names) for e in node.elts]
    if isinstance(node, ast.Dict):
        return {_value(k, names): _value(v, names)
                for k, v in zip(node.keys, node.values)}
    if isinstance(node, ast.Call) and len(node.args) == 1:
        return _value(node.args[0], names)
    raise ValueError("not a literal")


def _registry(source, wanted):
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return {}
    names, found = {}, {}
    for name, node in _assigned(tree.body).items():
        try:
            names[name] = _value(node, names)
        except (ValueError, KeyError, TypeError):
            continue
        if name in wanted:
            found[name] = names[name]
    return found


def protected_set(root, base=None):
    """Every `tests/<file>`, node id and Swift path that may never be payment,
    on either side of the change."""
    out = set()
    sides = [lambda rel: _now(root, rel)]
    if base:
        sides.append(lambda rel: _at(root, base, rel))
    for read in sides:
        guard = _registry(read(GUARD),
                          ("SAFETY", "PROTECTED_EXTRA", "PROTECTED_SWIFT"))
        for name in guard.get("SAFETY", []) + guard.get("PROTECTED_EXTRA", []):
            out.add("tests/" + name)
        out.update(guard.get("PROTECTED_SWIFT", []))
        pins = _registry(read(PINS), ("INVARIANT_PINS",))
        for entries in pins.get("INVARIANT_PINS", {}).values():
            out.update(e[len("host/"):] for e in entries
                       if e.startswith("host/"))
    return out


def is_protected(suite, key, path, protected):
    if suite == "host":
        return key in protected or key.split("::", 1)[0] in protected
    return path in protected


def flaky_marks():
    """A mark for each test on the flaky list, to stand in a protected set:
    taking one out pays nothing. A missing or damaged list marks nothing."""
    try:
        rows = json.loads(Path(os.environ.get(FLAKY_ENV) or os.path.expanduser(
            FLAKY_FILE)).read_text("utf-8"))["tests"]
        return {_flaky(r["suite"], r["id"]) for r in rows
                if r["state"] == "proven"}
    except (OSError, ValueError, KeyError, TypeError):
        return set()


def _flaky(suite, key):
    return "flaky:%s:%s" % (suite, key)


def no_payment(suite, key, path, protected):
    """Whether taking this test out pays nothing."""
    if _flaky(suite, key) in protected:
        return True
    return is_protected(suite, key, path, protected) \
        or bool(GUARDS.search(key)) or bool(GUARDS.search(path))


def _alike(old, new):
    """How alike two tests are, by bare name or by body, from 0 to 1."""
    def ratio(a, b):
        if not a or not b:
            return 0.0
        return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()

    names = [re.sub(r"^test_?", "", item[2]) for item in (old, new)]
    return max(ratio(*names), ratio(old[3], new[3]))


def stand_ins(suite, before, after, moved, protected):
    """`{new key: old key}` for a test renamed and edited at once: both pay
    nothing, sit in one file and are alike in name or body. The new one owes
    only what it has more of, and never yields credit."""
    taken = set(moved.values())
    gone, new = (
        [k for k in sorted(here) if k not in other and k not in skip
         and no_payment(suite, k, here[k][1], protected)]
        for here, other, skip in ((before, after, taken),
                                  (after, before, moved)))
    found = sorted(
        (-score, key, was) for key in new for was in gone
        if before[was][1] == after[key][1]
        for score in (_alike(before[was], after[key]),) if score >= SIMILAR)
    out: dict = {}
    for _score, key, was in found:
        if key not in out and was not in out.values():
            out[key] = was
    return out


def protected_gone(root, base, changed=None):
    """The protected tests of `base` that no protected file holds now."""
    protected = protected_set(root, base)
    changed = changed_files(root, base) if changed is None else changed
    out = []
    for suite in SUITES:
        gone, fresh = {}, {}
        for rel in changed:
            if not is_test_file(suite, rel):
                continue
            before = items_of(suite, rel, _at(root, base, rel))
            after = items_of(suite, rel, _now(root, rel))
            for here, other, found in ((after, before, fresh),
                                       (before, after, gone)):
                for key, item in here.items():
                    if key not in other \
                            and is_protected(suite, key, item[1], protected):
                        name = key if suite == "host" \
                            else "%s::%s" % (item[1], key)
                        found[name] = item
        # The tree's own list too: main's copy of this tool judges a merge.
        listed = _registry(_now(root, TOOL), ("PROTECTED_RETIRED",))
        for name in [*PROTECTED_RETIRED, *listed.get("PROTECTED_RETIRED", ())]:
            gone.pop(name, None)
        # One new test excuses one gone one, by its body or its name.
        excused = set(pairs(gone, fresh).values())
        out += [name for name in gone if name not in excused]
    return sorted(out)


# --- limits and reference times ---------------------------------------------

def _json(path, default):
    try:
        found = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return found if isinstance(found, dict) else default


def _write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    spare = path.with_name(".%s.%d" % (path.name, os.getpid()))
    text = json.dumps(value, indent=0, sort_keys=True)
    # One entry a line: a pair of numbers stays on its own.
    text = re.sub(r"\[\n((?:(?:null|[\d.]+),\n)*[\d.]+)\n\]",
                  lambda m: "[%s]" % m.group(1).replace("\n", " "), text)
    spare.write_text(text + "\n", encoding="utf-8")
    os.replace(str(spare), str(path))


def load_budget(root):
    """The limits. One that is no finite number from 0 up is not there."""
    suites = _json(Path(root) / BUDGET, {}).get("suites")
    return {suite: {name: value for name, value in held.items()
                    if type(value) in (int, float) and math.isfinite(value)
                    and value >= 0}
            for suite, held in (suites if isinstance(suites, dict) else {}).items()
            if isinstance(held, dict)}


def load_times(root, base=None):
    """The reference times: `base`'s own where it has them, so no change sets
    the prices it is judged by."""
    if base is not None:
        try:
            found = json.loads(_at(root, base, TIMES) or "null")
        except ValueError:
            found = None
        if isinstance(found, dict):
            return found
    return _json(Path(root) / TIMES, {})


def approvals(root):
    """The raises the person pressed yes to. A merge check is told by Dark Army,
    from its own memory; any other run only reads the record, for its branch."""
    told = os.environ.get(RAISES_ENV)
    try:
        rows = json.loads(told) if told is not None else json.loads(
            Path(os.path.expanduser(RAISES_FILE)).read_text("utf-8"))["raises"]
        if told is None:
            branch = (_git(root, "symbolic-ref", "-q", "--short", "HEAD")
                      or "").strip()
            rows = [r for r in rows if r["stage"] == "allowed"
                    and branch and r["branch"] == branch]
        return [r for r in rows if r["suite"] in SUITES and r["tests"]
                and r["cases"] >= 0 and r["seconds"] >= 0]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def allowed(raises, suite, found, lift=(0, 0.0)):
    """Whether the person said yes to exactly this: the same tests, and no
    more of them, of their time or of the limits than the question named."""
    return any(r["suite"] == suite and r["tests"] == found.tests
               and max(found.cases, lift[0]) <= r["cases"]
               and max(found.seconds, lift[1]) <= r["seconds"] + 1e-6
               for r in raises)


class Table:
    """One suite's reference times."""

    def __init__(self, suite, times):
        held = times.get(suite) or {}
        self.suite = suite
        self.flat = float(held.get("flat", FLAT))
        self.units = held.get("functions" if suite == "host" else "classes") or {}
        self.rows = held.get("rows") or {}

    def cases(self, key, written):
        """The cases of a function the source says holds `written`."""
        stored = self.rows.get(key)
        if stored and stored[0] == written:
            return stored[1]
        return 1 if written is None else written

    def unit(self, key):
        return key if self.suite == "host" else key.split(".", 1)[0]

    def known(self, key):
        return self.unit(key) in self.units

    def price(self, key, n):
        """Reference seconds of `n` cases of `key`."""
        held = self.units.get(self.unit(key))
        if held and held[1]:
            return held[0] * n / float(held[1])
        return self.flat * n


def load_factor(table, measured, head, new):
    """How much slower than the table this run's known tests were."""
    took = expected = 0.0
    for key, n in head.items():
        if key in new or key not in measured or not table.known(key):
            continue
        took += measured[key]
        expected += table.price(key, n)
    return took / expected if expected > 0 and took > 0 else 1.0


# --- a change ---------------------------------------------------------------

class Change:
    """What one suite gained and lost."""

    def __init__(self):
        self.added = self.removed = 0
        self.cost = self.paid = 0.0
        #: What the test files this change touches took before it.
        self.basis = 0.0
        self.slower: list = []
        #: `{key: seconds}` charged for this run's reading of a test, and how
        #: much slower than the table the run was.
        self.read: dict = {}
        self.factor = 1.0
        #: More rows inside loops than before.
        self.loops = 0
        #: Cases of listed flaky tests this change takes out.
        self.flaky_gone = 0
        #: What two whole collections say, where the change calls for them.
        self.grown = None
        #: Which tests came, went or changed size: what a yes is bound to.
        self.tests = ""

    @property
    def cases(self):
        """What it adds. Rows inside loops count against what was taken out,
        so a table folded into a loop pays for nothing."""
        return self.added - self.removed + max(0, self.loops)

    @property
    def seconds(self):
        return self.cost - self.paid


def change(root, base, suite, times, protected, ids=None, measured=None,
           changed=None, counted=None, factor=None):
    """`ids` is `{key: cases}` from a run, `measured` `{key: seconds}`,
    `counted` what `computed_counts` collected on both sides."""
    table = Table(suite, times)
    before, after = {}, {}
    changed = changed_files(root, base) if changed is None else changed
    reworked = set()  # files whose shared part changed
    for rel in changed:
        if is_test_file(suite, rel):
            was, now = _at(root, base, rel), must_parse(rel, _now(root, rel))
            before.update(items_of(suite, rel, was))
            after.update(items_of(suite, rel, now))
            if measured and host_helpers(was) != host_helpers(now):
                reworked.add(rel)
    a_run = ids is not None  # what a whole run found is judged at the gate
    was_run, ids_now = counted or ({}, {})
    if suite == "host" and counted:  # tests only the run found
        for rel in computed_files(root, base, changed):
            for ran, here in ((was_run, before), (ids_now, after)):
                for key in ran:
                    if "host/" + key.split("::", 1)[0] == rel:
                        here.setdefault(key, (None, rel, key.rsplit("::", 1)[-1],
                                              "", 0))
    ids, measured = dict(ids_now, **(ids or {})), measured or {}
    moved = pairs(before, after)
    new = {k for k in after if k not in before}

    def held(key):
        return was_run.get(key) or table.cases(key, before[key][0])

    head = {k: ids.get(k) or table.cases(k, after[k][0]) for k in new}
    everything = dict(ids)
    everything.update(head)
    if factor is None:
        factor = load_factor(table, measured, everything, new)
    out = Change()
    out.factor = factor
    out.basis = sum(table.price(key, held(key)) for key in before)

    def add(cases, seconds, guarded):
        if cases > 0:
            out.added += cases
        elif not guarded:
            out.removed -= cases
        if seconds > 0:
            out.cost += seconds
        elif not guarded:
            out.paid -= seconds

    def took_longer(key, known):
        """A test that is much slower than its price: charged where this
        change edited it or its file's helpers, else only said. Half a second
        and three times over, as one reading of a clock says little less."""
        took = measured.get(key, 0.0) / factor
        if suite != "host" or took <= 3 * known or took <= known + CLEAR:
            return
        was, now = before[key], after[key]
        if was[3] != now[3] or now[1] in reworked:
            out.cost += took - known
            out.read[key] = took - known
        elif table.known(key):
            out.slower.append(key)

    for key in sorted(before):
        written, path = before[key][:2]
        if key not in after:
            continue
        now = after[key][0]
        n0 = held(key)
        if was_run.get(key) and ids.get(key):
            n1 = ids[key]
        elif written is not None and now is not None:
            n1 = n0 + now - written
        elif now is None and written is not None and key in ids:
            n1 = ids[key]
        elif now is not None:
            n1 = now
        else:
            n1 = n0
        add(n1 - n0, table.price(key, n1) - table.price(key, n0),
            no_payment(suite, key, path, protected))
        took_longer(key, table.price(key, n1))

    def fresh(key, n):
        """Reference seconds of a test that was not there before."""
        if suite == "host" and not table.known(key):
            took = measured.get(key, 0.0) / factor
            if took >= CLEAR:
                out.read[key] = took
                return took
            return table.flat * n
        return table.price(key, n)  # a Swift one: `swift_time` measures

    stood = stand_ins(suite, before, after, moved, protected)
    for key in sorted(new):
        n = head[key]
        was = stood.get(key) or moved.get(key)
        if not was:
            add(n, fresh(key, n), False)
            continue
        n0 = held(was)
        if key in stood:  # only what it has more of; never a credit
            add(max(0, n - n0),
                max(0.0, fresh(key, n) - table.price(was, n0)), False)
        else:
            add(n - n0, table.price(was, n) - table.price(was, n0),
                no_payment(suite, was, before[was][1], protected))
    for key in sorted(set(before) - set(after) - set(moved.values())
                      - set(stood.values())):
        n0 = held(key)
        if _flaky(suite, key) in protected:
            out.flaky_gone += n0
        add(-n0, -table.price(key, n0),
            no_payment(suite, key, before[key][1], protected))

    said = []
    for key in sorted(set(before) | set(after)):
        old = before.get(key) if key in before \
            else before.get(stood.get(key) or moved.get(key))
        if key not in after and key in {*moved.values(), *stood.values()}:
            continue
        now = after.get(key)
        more = (now[4] if now else 0) - (old[4] if old else 0)
        if more > 0 or not no_payment(suite, key, (now or old)[1], protected):
            out.loops += more
        sizes = [item and (item[0], item[4])
                 for item in (before.get(key), now)]
        if sizes[0] != sizes[1]:
            said.append([key, *sizes])
    more = inherited(root, base, suite, changed)
    out.added += more
    out.cost += table.flat * more
    if more:
        said.append(["inherited", more])
    if suite == "host" and not a_run:
        out.grown = whole_growth(root, base, changed)
    if out.grown is not None:
        more = max(0, out.grown - (out.added - out.removed))
        out.added += more
        out.cost += table.flat * more
        said.append(["grown", out.grown])
    out.tests = hashlib.sha256(json.dumps(said).encode()).hexdigest()
    return out


_READING = re.compile(r"\s*([\d.]+)s (?:setup|call|teardown)\s+(tests/[^\[\s]+)")


def clean_git():
    """This environment with nothing in it that points git at another
    repository, nor the person's own git settings."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return dict(env, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")


def own_repository(tree):
    """Makes an unpacked tree a repository: many tests ask git about theirs."""
    for args in (["init", "-q", "--template="], ["add", "-A", "-f"],
                 ["commit", "-q", "--no-verify", "-m", "base"]):
        try:
            done = subprocess.run(
                ["git", "-C", str(tree), "-c", "user.name=t",
                 "-c", "user.email=t@example.com", "-c", "core.hooksPath=/dev/null",
                 "-c", "maintenance.auto=false", "-c", "gc.auto=0", *args],
                env=clean_git(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=120)
        except (OSError, subprocess.SubprocessError):
            return False
        if done.returncode:
            return False
    return True


def time_again(root, keys, python=None, env=None):
    """`{key: seconds}` of these host tests run alone, or {} when they could not
    be: too many for the time, or one is red."""
    if not keys:
        return {}
    env = {k: v for k, v in (os.environ if env is None else env).items()
           if k != "DARK_ARMY_BUDGET_TIMES" and not k.startswith("PYTEST_")}
    try:
        done = subprocess.run(
            [python or _python(root), "-m", "pytest", "-vv", "--durations=0", "-p",
             "no:cacheprovider", *keys], cwd=str(Path(root) / "host"), env=env,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=AGAIN_SECONDS)
    except (OSError, subprocess.SubprocessError):
        return {}
    took = collections.defaultdict(float)
    for line in done.stdout.decode("utf-8", "replace").splitlines():
        found = _READING.match(line)
        if found and found.group(2) in keys:
            took[found.group(2)] += float(found.group(1))
    return dict(took) if done.returncode == 0 else {}


def read_again(root, found, measured, before, base, known):
    """`(measured, lines)` with the lower of two readings of each charged test.
    One that was there before and cannot be timed again is only said: a busy Mac
    is no reason to hold a change that adds nothing. One that was there and has
    no reference time yet is timed as it was at `base` too: only what it takes
    longer than that is this change's."""
    dearest = sorted(found.read, key=found.read.get, reverse=True)
    again = time_again(root, dearest[:AGAIN_MOST])
    unpriced = [k for k in again if k in before and not known(k)]
    was = {}
    if unpriced:
        with tempfile.TemporaryDirectory(prefix="dark-army-budget-") as dest:
            if base_tree(root, base, dest) and own_repository(dest):
                python, env = _python(root), clean_git()
                was = time_again(dest, unpriced, python, env)
                until = time.monotonic() + (0 if was else AGAIN_SECONDS)
                for key in unpriced:  # one of them red there: each by itself
                    if time.monotonic() < until:
                        was.update(time_again(dest, [key], python, env))
    measured, lines = dict(measured), []
    for key in dearest:
        if key in again and (key in was or key not in unpriced):
            took = again[key] * found.factor
            measured[key] = max(0.0, min(measured[key], took)
                                - was.get(key, 0.0) * found.factor)
        elif key in before:
            measured[key] = 0.0
            lines.append("test budget: warning: slow in this run and not timed "
                         "%s, so not counted: %s"
                         % ("as it was before" if key in again else "again", key))
    return measured, lines


# --- computed tables ----------------------------------------------------------

def computed_files(root, base, changed):
    """The host test files of this change that hold a table only a run can
    count."""
    return [rel for rel in changed if is_test_file("host", rel)
            and any(only_a_run_can_count(text)
                    for text in (_now(root, rel), _at(root, base, rel)))]


def base_tree(root, base, dest):
    """`base`'s tree unpacked into `dest`; False when it could not be."""
    try:
        git = subprocess.Popen(["git", "-C", str(root), "archive", base],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        done = subprocess.run(["tar", "-x", "-C", str(dest)], stdin=git.stdout,
                              timeout=300)
        git.stdout.close()
        return git.wait(timeout=60) == 0 and done.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def collect_counts(tree, python, files):
    """`{key: cases}` as pytest collects `files` in `tree`, or None."""
    env = dict(os.environ)
    env.pop("DARK_ARMY_BUDGET_TIMES", None)
    there = []  # all of them
    if files is not None:
        there = [f[len("host/"):] for f in files if (Path(tree) / f).is_file()]
        if not there:
            return {}
    try:
        done = subprocess.run(
            [python, "-m", "pytest", "--collect-only", "-q", "-p",
             "no:cacheprovider", *there], cwd=str(Path(tree) / "host"), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=600)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode not in (0, 5):
        return None
    return dict(collections.Counter(
        line.split("[", 1)[0]
        for line in done.stdout.decode("utf-8", "replace").splitlines()
        if line.startswith("tests/") and "::" in line))


def computed_counts(root, base, changed, ids=None):
    """`(cases at base, cases now)` of the computed tables this change
    touched; None when a side could not be collected."""
    files = computed_files(root, base, changed)
    if not files:
        return {}, {}
    python = _python(root)
    now = ids if ids is not None else collect_counts(root, python, files)
    with tempfile.TemporaryDirectory(prefix="dark-army-budget-") as dest:
        was = collect_counts(dest, python, files) \
            if base_tree(root, base, dest) else None
    return None if was is None or now is None else (was, now)


def suite_items(root, suite):
    out = {}
    for rel in test_files(root, suite):
        out.update(items_of(suite, rel, must_parse(rel, _now(root, rel))))
    return out


def totals(root, suites=SUITES, times=None):
    """`{suite: {count, seconds, ceiling, promise}}` from the source."""
    times = load_times(root) if times is None else times
    budget = load_budget(root)
    out = {}
    for suite in suites:
        table = Table(suite, times)
        count, seconds = 0, 0.0
        for key, (written, *_) in suite_items(root, suite).items():
            n = table.cases(key, written)
            count += n
            seconds += table.price(key, n)
        held = budget.get(suite) or {}
        out[suite] = {"count": count, "seconds": round(seconds, 1),
                      "ceiling": held.get("ceiling"),
                      "promise": held.get("promise")}
    return out


def gap_lines(budget, suites=SUITES):
    out = []
    for suite in suites:
        held = budget.get(suite) or {}
        ceiling, promise = held.get("ceiling"), held.get("promise")
        if ceiling is not None and promise is not None and ceiling > promise:
            out.append("test budget: %s ceiling %d is above the promise by %d"
                       % (suite, ceiling, ceiling - promise))
    return out


def base_budget(root, base):
    try:
        return json.loads(_at(root, base, BUDGET) or "{}").get("suites") or {}
    except ValueError:
        return {}


def limits_raised(root, base, budget):
    """`{suite: {limit: by how much}}` this change lifts; infinitely, for one
    it takes away. Only the person may."""
    out = {}
    for suite, limits in sorted(base_budget(root, base).items()):
        for name, was in limits.items():
            now = (budget.get(suite) or {}).get(name, math.inf)
            if now > was:
                out.setdefault(suite, {})[name] = now - was
    return out


def _over(root, suite, cases, seconds):
    cases = max(0, cases)
    seconds = max(0.0, seconds)
    how = "test budget: python3 tools/suite_budget.py suggest --cases %d " \
        "--seconds %.2f" % (cases, seconds) if suite == "host" else \
        "test budget: the tests must come from the %s suite's own files" % suite
    return [
        "test budget: %s is over: still owes %d tests and %.2f s"
        % (suite, cases, seconds)] + ([
        "test budget: this branch is older than the limits and has no %s yet: "
        "merge main into it first, then use the commands below" % TOOL]
        if _git(root, "rev-parse", "-q", "--verify", "HEAD^2")
        and not _git(root, "ls-tree", "--name-only", "HEAD^2", "--", TOOL)
        else []) + [how,
        "test budget: the limit is not raised: take other tests out "
        "(docs/test-budget.md)"]


# --- the running total of the tenth -----------------------------------------

def _figures(text):
    """A note's `{suite: [over, used]}`; a shape nobody knows counts as none."""
    try:
        found = json.loads(text)
    except (ValueError, RecursionError):
        return {}
    if not isinstance(found, dict):
        return {}
    return {suite: held for suite, held in found.items()
            if suite in SUITES and isinstance(held, list) and len(held) == 2
            and all(type(v) in (int, float) and math.isfinite(v) for v in held)
            and held[1] >= 0}


def _nearest(root, commits):
    """The figures of the nearest note on the first-parent line of `commits`."""
    found = _git(root, "log", "--first-parent", "-n", "300", "--no-notes",
                 "--notes=refs/notes/" + NOTES, "--format=%N%x00", commits)
    for note in (found or "").split("\0"):
        if note.strip():
            return _figures(note)
    return {}


def held_total(root, base):
    """The figures a change is judged against: the comparison commit's, main's
    tip's for a card branch, none for edits on main itself."""
    branch = (_git(root, "symbolic-ref", "-q", "--short", "HEAD") or "").strip()
    if branch == "main":
        return {}
    if branch:
        for other in ("main", "origin/main"):
            if _git(root, "rev-parse", "-q", "--verify", other):
                return _nearest(root, other)
    return _nearest(root, base)


def allowance(basis, suite, used):
    """The seconds over that a change is let through with."""
    return max(0.0, min(SHARE * basis, MOST, HELD[suite] - used))


def _inside(suite, over, allow, used, how=""):
    return "test budget: %s: %.2f s over, inside the %d%% (%.2f s); " \
        "%.1f of %g s used%s" % (suite, max(0.0, over), round(SHARE * 100),
                                 allow, max(0.0, used), HELD[suite], how)


def _only(suite, allow, basis, used):
    return "test budget: only %.2f s over is allowed here (%d%% of %.1f s; " \
        "%.1f of %g s left)" % (allow, round(SHARE * 100), basis,
                                max(0.0, HELD[suite] - used), HELD[suite])


def keep_total(root, base, own, carry):
    """Write this commit's figures, `own` being `{suite: net seconds}`, on the
    judged commit and, for a merge, on the branch's tip. Only in a detached
    `HEAD` that is not the comparison commit. `carry` (the source gate) keeps
    the higher figure an earlier check of the branch measured, for a suite
    that is not run again. False where it could not be written."""
    if (_git(root, "symbolic-ref", "-q", "--short", "HEAD") or "").strip():
        return True
    head = _git(root, "rev-parse", "-q", "--verify", "HEAD^{commit}")
    there = _git(root, "rev-parse", "-q", "--verify", base + "^{commit}")
    if not head or not there:
        return False
    if head == there:
        return True
    before = _nearest(root, there.strip())
    note = {suite: [0.0, held[1]] for suite, held in before.items()}
    note.update(_figures(_git(root, "notes", "--ref=" + NOTES, "show",
                              "HEAD") or ""))
    # The branch's tip is this change's own only where one merge is judged.
    merge = _git(root, "rev-parse", "-q", "--verify", "HEAD^2") \
        and _git(root, "rev-parse", "-q", "--verify", "HEAD^1") == there
    earlier = _nearest(root, "HEAD^1..HEAD^2") if merge and carry else {}
    for suite, net in own.items():
        if suite in earlier:
            net = max(net, earlier[suite][0])
        used = (before.get(suite) or (0.0, 0.0))[1]
        note[suite] = [round(net, 4), round(max(0.0, used + net), 4)]
    text = json.dumps(note, sort_keys=True)
    return all(_git(root, "-c", "user.name=Dark Army",
                    "-c", "user.email=dark-army@localhost", "notes",
                    "--ref=" + NOTES, "add", "-f", "-m", text, at) is not None
               for at in ["HEAD"] + (["HEAD^2"] if merge else []))


_UNWRITTEN = ("test budget: the %d%% was used and could not be written down "
              "(git notes): run the check again" % round(SHARE * 100))


def judge(root, base=None, suites=SUITES, ids=None, measured=None, timed=True,
          protected=True, keep=False):
    """`(red, lines)`. `ids` (every collected host id) and `measured` come
    from a whole run. `keep` writes the running total down: only a merge
    check's own judgements do."""
    try:
        return _judge(root, base, suites, ids, measured, timed, protected, keep)
    except Unreadable as error:
        return True, ["test budget: %s" % error]


def _judge(root, base, suites, ids, measured, timed, protected, keep):
    budget = load_budget(root)
    mode = ""
    named = base is not None
    if not named:
        base, mode = find_base(root)
    if base is not None and _git(root, "rev-parse", "-q", "--verify",
                                 base + "^{commit}") is None:
        if named:  # the merge check's own first parent is always there
            raise Unreadable()
        base = None
    raised = {} if base is None else limits_raised(root, base, budget)
    if not (Path(root) / BUDGET).is_file() and raised:
        return True, ["test budget: the limits are gone; only the person may"]
    if not (Path(root) / BUDGET).is_file():
        return False, ["test budget: no limits in this tree, nothing judged"]
    times = load_times(root, base)
    red, lines, raises = False, [], approvals(root)
    changed = [] if base is None else changed_files(root, base)
    edited = [rel for rel in changed if rel.startswith(RULE)]
    if TOOL in changed:
        was, now = (_registry(text, ("PROTECTED_RETIRED",)).get(
            "PROTECTED_RETIRED", {}) for text in (_at(root, base, TOOL),
                                                  _now(root, TOOL)))
        lines += ["test budget: newly listed as retired, read it: %s" % name
                  for name in sorted(set(now) - set(was))]
    if edited:
        lines.append("test budget: this change edits the rule itself, read it: "
                     + ", ".join(edited))
    counted = collections.Counter(
        i.split("[", 1)[0] for i in ids) if ids is not None else None
    guarded = protected_set(root, base) | flaky_marks()
    # The change that brings the limits: what came before them is no debt, and
    # each suite is held to the number it opens with.
    first = base is not None and not _at(root, base, BUDGET)
    if first:
        lines.append("test budget: the limits begin with this change")
    if base is None:
        lines.append("test budget: no comparison point here, no change judged")
    total = {} if base is None or first or not timed else held_total(root, base)
    own: dict = {}  # net seconds of each suite that passed
    tolerated = False
    # An earlier check's figure is said only where the source gate carries it.
    earlier = _nearest(root, "HEAD^1..HEAD^2") if keep and measured is None \
        and total and _git(root, "rev-parse", "-q", "--verify", "HEAD^2") else {}
    # A whole run states its own figure, 0.00 included, so an earlier line
    # about a suite it ran again is not left standing.
    run = keep and measured is not None
    for suite in suites:
        cases = seconds = 0
        found = figure = None
        passed = True
        if base is not None and not first:
            host = suite == "host"
            tables = None
            if host and changed:
                tables = computed_counts(root, base, changed, counted)
                if tables is None:
                    red = True
                    passed = False
                    lines.append("test budget: the computed tables could not "
                                 "be counted: run the check again")
            def look(measured, factor=None):
                return change(root, base, suite, times, guarded,
                              ids=counted if host else None,
                              measured=measured if host else None,
                              changed=changed, counted=tables, factor=factor)
            found = look(measured)
            if timed and found.read and found.seconds >= TINY:
                there = {k for rel in changed if is_test_file(suite, rel)
                         for k in items_of(suite, rel, _at(root, base, rel))}
                again, said = read_again(root, found, measured, there, base,
                                         Table(suite, times).known)
                found, lines = look(again, found.factor), lines + said
            lines.append("test budget: %s: %d tests added, %d taken out; "
                         "net %+d and %+.2f s" % (suite, found.added,
                                                  found.removed, found.cases,
                                                  found.seconds))
            lines += ["test budget: warning: much slower than its reference "
                      "time: %s" % k for k in found.slower]
            if found.grown is not None:
                lines.append("test budget: host: this change decides which "
                             "tests are found: %+d by a run" % found.grown)
            if host and counted is not None:
                more = len(ids) - totals(root, ("host",), times)["host"]["count"]
                if more > 0:  # product code's rows, or a shape nobody knows
                    lines.append("test budget: warning: this run found %d more "
                                 "host tests than the source shows" % more)
            if found.loops > 0:
                lines.append("test budget: %s: %d more rows inside loops, "
                             "counted as tests" % (suite, found.loops))
            cases = found.cases
            seconds = found.seconds if timed else 0.0
            if found.flaky_gone:
                was = (base_budget(root, base).get(suite) or {}).get("ceiling")
                most = None if was is None else was - found.flaky_gone
                if most is not None and (budget.get(suite) or {}).get(
                        "ceiling", most) > most:
                    red = True
                    passed = False
                    lines.append("test budget: %s: %d listed flaky tests go, so "
                                 "the ceiling goes to %d or lower"
                                 % (suite, found.flaky_gone, most))
            lifted = dict(raised.get(suite) or {})
            lift = (lifted.pop("ceiling", 0), lifted.pop("seconds", 0.0))
            if (lift > (0, 0.0) or cases > 0 or seconds >= TINY) \
                    and not lifted and allowed(raises, suite, found, lift):
                lines.append("test budget: %s: the person said yes to this "
                             "raise" % suite)
                if passed:
                    own[suite] = 0.0  # a raise the person allowed costs nothing
                if run and suite in total:
                    lines.append(_inside(suite, 0.0, 0.0, total[suite][1],
                                         THIS_RUN))
                continue
            if raised.get(suite):
                red = True
                passed = False
                lines += ["test budget: the %s %s was %s; only the person may"
                          % (suite, name, "taken away" if by == math.inf
                             else "raised by %g" % round(by, 2))
                          for name, by in raised[suite].items()]
            if not timed and found.seconds >= TINY:
                lines.append("test budget: %s time is over, printed only here"
                             % suite)
            figure = total.get(suite)
            if figure:
                allow = allowance(found.basis, suite, figure[1])
                carried = (earlier.get(suite) or (0.0,))[0]
                over = max(seconds, carried)
                if seconds <= allow + 1e-9 and over <= allow + 1e-9 \
                        and (run or over >= TINY):
                    lines.append(_inside(
                        suite, over, allow,
                        figure[1] + (found.seconds if run else over),
                        THIS_RUN if run else
                        EARLIER if carried > seconds else ""))
                if TINY <= seconds <= allow + 1e-9:
                    seconds, tolerated = 0.0, True
        ceiling = (budget.get(suite) or {}).get("ceiling")
        if (first or mode == "main") and ceiling is not None:
            count = len(ids) if ids is not None and suite == "host" \
                else totals(root, (suite,), times)[suite]["count"]
            lines.append("test budget: %s: %d tests, ceiling %d"
                         % (suite, count, ceiling))
            red = red or first and count > ceiling
            if count > ceiling:  # on main never red: it is no one change's debt
                lines.append("test budget: warning: %s is %d over its ceiling"
                             % (suite, count - ceiling))
        if cases > 0 or seconds >= TINY:
            red = True
            said = _over(root, suite, cases, seconds)
            if figure and seconds >= TINY:
                said.insert(1, _only(suite, allowance(
                    found.basis, suite, figure[1]), found.basis, figure[1]))
            lines += said
        elif found is not None and passed:
            own[suite] = found.seconds
    if keep and timed and own \
            and not keep_total(root, base, own, measured is None) and tolerated:
        red = True
        lines.append(_UNWRITTEN)
    if protected and base is not None:
        gone = protected_gone(root, base, changed)
        if gone:
            red = True
            lines += ["test budget: a protected test is gone: %s" % g
                      for g in gone]
            lines.append("test budget: put it back or move it to another "
                         "protected file; if its feature went or a new test "
                         "says the same, list it in PROTECTED_RETIRED with "
                         "the reason")
    return red, lines + gap_lines(budget, suites)


# --- Swift runs -------------------------------------------------------------

def swift_run(lines):
    """`({Class.test: seconds}, {Class: (seconds, tests)}, suite)` from the
    lines of a Swift run."""
    tests, classes, suite = {}, {}, "phone"
    for line in lines:
        line = line.rstrip()
        found = _PANEL_CLASS.match(line)
        if found:
            suite = "panel"
            classes[found.group(1)] = (float(found.group(2)), int(found.group(3)))
            continue
        found = _PANEL_TEST.match(line)
        if found:
            suite = "panel"
        found = found or _CLONE.search(line) or _XCTEST.search(line)
        if found:
            owner, name, seconds = found.groups()
            tests["%s.%s" % (owner, name)] = float(seconds)
    if not classes:
        held = collections.defaultdict(lambda: [0.0, 0])
        for key, seconds in tests.items():
            entry = held[key.split(".", 1)[0]]
            entry[0] += seconds
            entry[1] += 1
        classes = {k: (v[0], v[1]) for k, v in held.items()}
    return tests, classes, suite


def swift_time(root, suite, lines, base):
    """The time rule on a green Swift run: `(red, lines)`."""
    if not (Path(root) / BUDGET).is_file():
        return False, []
    try:
        if not _at(root, base, BUDGET):  # the limits begin with this change
            return False, []
    except Unreadable:
        return True, ["test budget: the change could not be read"]
    tests, classes, _ = swift_run(lines)
    before, after = {}, {}
    try:
        times = load_times(root, base)
        changed = changed_files(root, base)
        for rel in changed:
            if is_test_file(suite, rel):
                before.update(items_of(suite, rel, _at(root, base, rel)))
                after.update(items_of(suite, rel, _now(root, rel)))
        protected = protected_set(root, base) | flaky_marks()
        found = change(root, base, suite, times, protected, changed=changed)
    except Unreadable:
        return True, ["test budget: the change could not be read"]
    table = Table(suite, times)
    moved = pairs(before, after)
    new = set(after) - set(before) - set(moved)
    edited = {k.split(".", 1)[0] for k in set(before) & set(after)
              if before[k][3] != after[k][3]}
    slower: list = []
    stood = stand_ins(suite, before, after, moved, protected)
    took = expected = 0.0
    for owner, (seconds, n) in classes.items():
        if owner not in table.units:
            continue
        mine = [k for k in new if k.split(".", 1)[0] == owner]
        seconds -= sum(tests.get(k, 0.0) for k in mine)
        known = table.price(owner + ".x", max(0, n - len(mine)))
        took += seconds
        expected += known
        if owner in edited:
            slower.append((seconds, known))
    factor = took / expected if took > 0 and expected > 0 else 1.0
    measured = {k: tests[k] / factor for k in new if k in tests}
    # What `change` already charged: the class price, or a stand-in's old one.
    paid = {k: max(table.price(k, 1),
                   table.price(stood[k], 1) if k in stood else 0.0)
            for k in measured}
    extra = sum(v - paid[k] for k, v in measured.items()
                if v >= CLEAR and v > paid[k])
    # A class whose tests this change edited, slower as a whole.
    extra += sum(s / factor - known for s, known in slower
                 if s / factor > max(3 * known, known + CLEAR))
    net = found.seconds + extra
    out = ["test budget: %s: net %+.2f s after measuring the new tests"
           % (suite, net)]
    found.cost += extra
    kept, tolerated = net, False
    figure = held_total(root, base).get(suite)
    allow = allowance(found.basis, suite, figure[1]) if figure else 0.0
    if net >= TINY and allowed(approvals(root), suite, found):
        kept = 0.0  # a raise the person allowed costs nothing
    elif net >= TINY:
        if net <= allow + 1e-9:
            tolerated = True
        elif extra > 0:
            said = _over(root, suite, found.cases, net)
            if figure:
                said.insert(1, _only(suite, allow, found.basis, figure[1]))
            return True, out + said
    if figure and (tolerated or kept < TINY):
        out.append(_inside(suite, kept, allow, figure[1] + kept, THIS_RUN))
    if not keep_total(root, base, {suite: kept}, False) and tolerated:
        return True, out + [_UNWRITTEN]
    return False, out


# --- commands ---------------------------------------------------------------

def _python(root):
    for base in (Path(root), Path((_git(root, "rev-parse", "--path-format=absolute",
                                        "--git-common-dir") or "").strip()).parent):
        found = base / "host/.venv/bin/python"
        if found.is_file():
            return str(found)
    return sys.executable


def collected(root):
    """Every host id pytest collects, or None when it could not."""
    env = dict(os.environ)
    env.pop("DARK_ARMY_BUDGET_TIMES", None)
    done = subprocess.run(
        [_python(root), "-m", "pytest", "--collect-only", "-q", "-p",
         "no:cacheprovider"], cwd=str(Path(root) / "host"), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=600)
    if done.returncode:
        return None
    return [line for line in done.stdout.decode("utf-8", "replace").splitlines()
            if line.startswith("tests/") and "::" in line]


def rows_table(root, ids):
    """The functions whose cases the source alone does not say."""
    counted = collections.Counter(i.split("[", 1)[0] for i in ids)
    out = {}
    for key, (written, *_) in suite_items(root, "host").items():
        if counted.get(key) and counted[key] != written:
            out[key] = [written, counted[key]]
    return out


def host_times(root, dump):
    seconds, counts = dump["seconds"], dump["count"]
    slow = {k: [round(v, 3), counts.get(k, 1)]
            for k, v in seconds.items() if v > SLOW}
    rest = [(v, counts.get(k, 1)) for k, v in seconds.items() if v <= SLOW]
    cases = sum(n for _v, n in rest)
    return {"flat": round(sum(v for v, _n in rest) / cases, 4) if cases else FLAT,
            "functions": slow, "rows": rows_table(root, dump["ids"])}


def swift_times(root, suite, tests, classes):
    """Every class of the source: its run's seconds where the run has them."""
    wrote = collections.Counter()
    for key, (n, *_) in suite_items(root, suite).items():
        wrote[key.split(".", 1)[0]] += n
    per_test = sorted(s / n for s, n in classes.values() if n)
    flat = round(per_test[len(per_test) // 2], 4) if per_test else FLAT
    held = {}
    for owner, n in wrote.items():
        seconds, ran = classes.get(owner, (flat * n, n))
        held[owner] = [round(seconds, 3), ran]
    return {"flat": flat, "classes": held}


def panel_slow_classes(root):
    """Class seconds from the panel's own record of its slow tests."""
    slow = _json(Path(root) / "panel/Tests/slow-tests.json", {})
    held = collections.defaultdict(float)
    for key, seconds in slow.items():
        owner, _, name = key.split(".", 1)[-1].partition("/")
        held["%s.%s" % (owner, name)] = float(seconds)
    out = collections.defaultdict(lambda: [0.0, 0])
    for key, (n, *_) in suite_items(root, "panel").items():
        owner = key.split(".", 1)[0]
        out[owner][0] += held.get(key, 0.004 * n)
        out[owner][1] += n
    return {k: (v[0], v[1]) for k, v in out.items()}


def ask_raise(root, suite, reason, seconds=0.0, asked=""):
    """`(exit code, lines)`. Only where the person asked for a raise, their
    words in `asked`: writes it into this change's own `budget.json` and
    prints the line the Chief Agent files. The limit counts only once the
    person has pressed yes to that question."""
    if not " ".join(str(asked).split()):
        return 1, ["test budget: the limit is not raised: take other tests out "
                   "(docs/test-budget.md). Only where the person asked for a "
                   "raise: --asked \"<their own words>\""]
    base, _mode = find_base(root)
    branch = (_git(root, "symbolic-ref", "-q", "--short", "HEAD") or "").strip()
    reason = " ".join(str(reason).split())
    if base is None or branch in ("", "main") or not reason:
        return 1, ["test budget: a raise is asked from a card's branch, with a "
                   "reason"]
    try:
        changed = changed_files(root, base)
        found = change(root, base, suite, load_times(root, base),
                       protected_set(root, base), changed=changed,
                       counted=computed_counts(root, base, changed)
                       if suite == "host" else None)
        held = base_budget(root, base).get(suite) or {}
    except Unreadable:
        return 1, ["test budget: the change could not be read"]
    cases = max(0, found.cases)
    if not cases and max(found.seconds, seconds) < TINY:
        return 1, ["test budget: %s owes nothing, nothing to ask" % suite]
    # Rounded up, so that the yes covers the whole of it.
    seconds = math.ceil(max(0.0, found.seconds, seconds) * 100 - 1e-6) / 100
    budget = _json(Path(root) / BUDGET, {"version": 1})
    now = budget.setdefault("suites", {}).setdefault(suite, {})
    for name, by in (("ceiling", cases), ("seconds", seconds)):
        if name in held:
            now[name] = round(held[name] + by, 2)
    _write(Path(root) / BUDGET, budget)
    return 0, [
        "%s +%d tests +%.2f s on %s as %s because %s"
        % (suite, cases, seconds, branch, found.tests, reason[:200]),
        "test budget: commit %s. The line above goes to the Chief Agent, who "
        "files it with dark_army_queue_ask, card_id test-limits and the "
        "person's words as persons_word. Until they press yes the change stays "
        "red; on a no, put the limit back."
        % BUDGET]


def settle(root):
    """`(exit code, lines)`. A merge stopped on two changed `budget.json`: the
    other side's numbers plus what this branch moved since they parted, so a
    raise is asked for once and a lowered limit stays lowered. `merge_minutes`
    is a median, never a sum: the lower of the two sides."""
    parted = _git(root, "merge-base", "HEAD", "MERGE_HEAD")
    if not parted:
        return 1, ["test budget: no merge is going on here"]
    old, mine, theirs = (base_budget(root, at) for at in (
        parted.strip(), "HEAD", "MERGE_HEAD"))
    if not theirs:
        return 1, ["test budget: the other side has no limits: keep these"]
    for suite, held in theirs.items():
        ours = (mine.get(suite) or {}).get("merge_minutes")
        if ours is not None:
            held["merge_minutes"] = min(held.get("merge_minutes", ours), ours)
        for name in ("ceiling", "seconds"):
            was, now = ((side.get(suite) or {}).get(name) for side in (old, mine))
            if name in held and was is not None and now is not None:
                held[name] = round(held[name] + now - was, 2)
    _write(Path(root) / BUDGET, {"version": 1, "suites": theirs})
    return 0, ["test budget: %s: ceiling %s, %s s"
               % (suite, held.get("ceiling"), held.get("seconds"))
               for suite, held in theirs.items()] + [
        "test budget: now `git add %s` and finish the merge" % BUDGET]


def merge_minutes():
    """`{suite: minutes}`, the median of the last green merge checks on record
    beside the test queue; a suite with none is left out."""
    try:
        import suite_lock  # beside this file

        path = suite_lock.lock_path().parent / suite_lock.RECORD_NAME
        text = path.read_text(encoding="utf-8", errors="replace")
    except (ImportError, OSError):
        return {}
    held = collections.defaultdict(list)
    for line in text.splitlines():
        try:
            row = json.loads(line)
            suite = "phone" if row.get("kind") == "phone" else row.get("suite")
            if suite in MERGE_MINUTES and row["front"] and row["code"] == 0:
                held[suite].append(float(row["held_s"]))
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    out = {}
    for suite, seconds in held.items():
        last = sorted(seconds[-MERGE_LAST:])
        middle = (last[(len(last) - 1) // 2] + last[len(last) // 2]) / 2.0
        out[suite] = round(middle / 60.0, 1)
    return out


def ratchet(root, dump=None, panel_log=None, phone_log=None):
    """Write fresh reference times where given and lower each ceiling to the
    tree's numbers. A limit that exists is never raised: a tree over it keeps
    the old limit, which `check` then reports."""
    times = load_times(root)
    fresh = dict(times, version=1)
    if dump:
        fresh["host"] = host_times(root, dump)
    for suite, log in (("panel", panel_log), ("phone", phone_log)):
        if log:
            tests, classes, _ = swift_run(_now(root, log).splitlines())
            fresh[suite] = swift_times(root, suite, tests, classes)
        elif suite == "panel" and suite not in fresh:
            fresh[suite] = swift_times(root, suite, {}, panel_slow_classes(root))
    budget = load_budget(root)
    found = totals(root, times=fresh)
    if dump:
        found["host"]["count"] = len(dump["ids"])
    out, lines = {}, []
    minutes = merge_minutes()
    for suite in SUITES:
        held = dict(budget.get(suite) or {})
        now = found[suite]
        for name, value in (("ceiling", now["count"]), ("seconds", now["seconds"])):
            old = held.get(name)
            held[name] = value if old is None else min(old, value)
        held.setdefault("promise", held["ceiling"])
        if suite in MERGE_MINUTES:
            held["merge_minutes"] = min(
                held.get("merge_minutes", MERGE_MINUTES[suite]),
                minutes.get(suite) or math.inf)
        out[suite] = held
        lines.append("test budget: %s: %d tests, ceiling %d, %.1f s, promise %d"
                     % (suite, now["count"], held["ceiling"], held["seconds"],
                        held["promise"]))
    if fresh != times:
        _write(Path(root) / TIMES, fresh)
    _write(Path(root) / BUDGET, {"version": 1, "suites": out})
    return lines


def opening(root):
    """`(exit code, lines)`. Sets every limit to exactly this tree's collected
    numbers, up or down. Only while main has no limits yet: after that they
    are the person's."""
    there = _git(root, "ls-tree", "--name-only", "main", "--", BUDGET)
    if there is None or there.strip():
        return 1, ["test budget: main has its limits, only a ratchet or the "
                   "person's yes changes them"]
    ids = collected(root)
    if ids is None:
        return 1, ["test budget: the host tests could not be collected"]
    times = load_times(root)
    times["host"] = dict(times.get("host") or {}, rows=rows_table(root, ids))
    held, lines = load_budget(root), []
    for suite, now in totals(root, times=times).items():
        count = len(ids) if suite == "host" else now["count"]
        if count != now["count"]:  # the deploy's look counts the source
            return 1, ["test budget: the source says %d host tests and the run "
                       "%d" % (now["count"], count)]
        held[suite] = dict({"promise": count}, **(held.get(suite) or {}))
        held[suite].update(ceiling=count, seconds=now["seconds"])
        lines.append("test budget: %s opens at %d tests, %.1f s"
                     % (suite, count, now["seconds"]))
    _write(Path(root) / TIMES, times)
    _write(Path(root) / BUDGET, {"version": 1, "suites": held})
    return 0, lines


def offered(name, protected):
    """Whether a row may be put in front of somebody to take out."""
    key = name.split("[", 1)[0]
    return not (no_payment("host", key, "host/" + key.split("::", 1)[0],
                           protected)
                or NOT_OFFERED.search(key) or SECRET_LIKE.search(name))


def suggest(root, cases, seconds):
    """Rows of the retire list until both sums are reached: each still there
    and none protected. Each branch starts at its own place in the list, as
    two changes that take out the same row cannot both be paid by it; only a
    change that owes much time gets the dearest first."""
    held = _json(Path(root) / RETIRE, {}).get("rows") or []
    each = sum(float(r.get("seconds", 0.0)) for r in held) / (len(held) or 1)
    if held and seconds <= 2 * cases * each:
        branch = _git(root, "symbolic-ref", "-q", "--short", "HEAD") or ""
        start = zlib.crc32(branch.strip().encode()) % len(held)
        held = held[start:] + held[:start]
    protected = protected_set(root) | flaky_marks()
    there: dict = {}
    out, total = [], 0.0
    for row in held:
        if len(out) >= cases and total >= seconds:
            break
        key = str(row.get("id", "")).split("[", 1)[0]
        short = key.split("::", 1)[0]
        if short not in there:
            there[short] = set(items_of("host", "host/" + short,
                                        _now(root, "host/" + short)))
        if key not in there[short] or not offered(row.get("id", ""), protected):
            continue
        out.append(row)
        total += float(row.get("seconds", 0.0))
    return out


def refresh(root, record, ids=None):
    """The retire list from a line record: rows of one function that run the
    same lines, take the same jumps and open the same files."""
    table = Table("host", load_times(root))
    items = suite_items(root, "host")
    protected = protected_set(root) | flaky_marks()
    last = {}
    with open(record, "rb") as handle:
        for line in handle:
            try:
                row = json.loads(line)
                key = row["id"].split("[", 1)[0]
            except (ValueError, KeyError):
                continue
            if key not in items or not offered(row["id"], protected) \
                    or "[" not in row["id"]:
                continue
            if ids is not None and row["id"] not in ids:
                continue
            clean = row.get("outcome") == "passed" and row.get("lines") \
                and not row.get("program")
            last[row["id"]] = (key, json.dumps(
                [row.get("lines"), row.get("jumps"), row.get("files")],
                sort_keys=True)) if clean else None
    groups = collections.defaultdict(list)
    for name, mark in last.items():
        if mark:
            groups[mark].append(name)
    found = []
    for (key, _mark), names in groups.items():
        names.sort()
        cost = round(table.price(key, 1), 4)
        for name in names[1:]:
            found.append((-cost, -len(names), name, {
                "id": name, "seconds": cost,
                "why": "runs the same lines and takes the same jumps as %s"
                       % names[0]}))
    rows = [f[3] for f in sorted(found, key=lambda f: f[:3])][:RETIRE_ROWS]
    _write(Path(root) / RETIRE, {"version": 1, "rows": rows})
    return rows


def newest_record():
    base = Path(os.path.expanduser("~/.dark-army/test-quality"))
    found = sorted(base.glob("*/record.rows.jsonl"),
                   key=lambda p: p.stat().st_mtime)
    return found[-1] if found else None


def main(argv=None, root=None):
    ask = argparse.ArgumentParser(description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--root", default=root or str(Path(__file__).resolve().parents[1]))
    verbs = ask.add_subparsers(dest="verb", required=True)
    verbs.add_parser("card")
    verbs.add_parser("targets")
    verbs.add_parser("opening")
    verbs.add_parser("settle")
    verbs.add_parser("check").add_argument("--collect", action="store_true")
    verbs.add_parser("landing").add_argument("--base", required=True)
    one = verbs.add_parser("ask-raise")
    one.add_argument("--suite", choices=SUITES, required=True)
    one.add_argument("--reason", required=True)
    one.add_argument("--asked", default="")
    one.add_argument("--seconds", type=float, default=0.0)
    one = verbs.add_parser("suggest")
    one.add_argument("--cases", type=int, default=0)
    one.add_argument("--seconds", type=float, default=0.0)
    one.add_argument("--refresh", action="store_true")
    one.add_argument("--record")
    one = verbs.add_parser("ratchet")
    one.add_argument("--times")
    one.add_argument("--panel-log")
    one.add_argument("--phone-log")
    verbs.add_parser("protected").add_argument("--since", required=True)
    one = verbs.add_parser("swift")
    one.add_argument("--log", required=True)
    one.add_argument("--suite", choices=("panel", "phone"))
    given = ask.parse_args(argv)
    try:
        return _run(given, Path(given.root).resolve())
    except Unreadable as error:
        print("test budget: %s" % error)
        return 1


def _run(given, root):

    if given.verb in ("card", "landing"):
        red, lines = judge(root, base=getattr(given, "base", None),
                           keep=given.verb == "landing")
        print("\n".join(lines))
        return 1 if red else 0
    if given.verb in ("opening", "settle"):
        code, lines = (opening if given.verb == "opening" else settle)(root)
        print("\n".join(lines))
        return code
    if given.verb == "ask-raise":
        code, lines = ask_raise(root, given.suite, given.reason, given.seconds,
                                given.asked)
        print("\n".join(lines))
        return code
    if given.verb in ("check", "targets"):
        found = totals(root)
        if getattr(given, "collect", False):
            ids = collected(root)
            if ids is None:
                print("test budget: the host tests could not be collected")
                return 1
            found["host"]["count"] = len(ids)
        red = False
        for suite, held in found.items():
            print("%s: %d tests, ceiling %s, promise %s, %.1f reference seconds"
                  % (suite, held["count"], held["ceiling"], held["promise"],
                     held["seconds"]))
            if held["ceiling"] is not None and held["count"] > held["ceiling"]:
                red = True
        print("\n".join(gap_lines(load_budget(root))))
        return 1 if red and given.verb == "check" else 0
    if given.verb == "suggest":
        if given.refresh:
            record = given.record or newest_record()
            if record is None:
                print("test budget: no line record; run tools/fault_check.py record")
                return 1
            ids = collected(root)
            rows = refresh(root, record, None if ids is None else set(ids))
            print("test budget: %d rows in %s" % (len(rows), RETIRE))
            return 0
        rows = suggest(root, given.cases, given.seconds)
        for row in rows:
            print("%s  %.4f s  %s" % (row["id"], row["seconds"], row["why"]))
        total = sum(r["seconds"] for r in rows)
        print("test budget: %d tests, %.2f s. Read each row before taking it out."
              % (len(rows), total))
        return 0 if len(rows) >= given.cases and total >= given.seconds else 1
    if given.verb == "ratchet":
        dump = None
        if given.times:
            dump = _json(given.times, None)
            if dump is None:
                print("test budget: %s is not a timing dump" % given.times)
                return 1
        print("\n".join(ratchet(root, dump, given.panel_log, given.phone_log)))
        return 0
    if given.verb == "protected":
        if _git(root, "rev-parse", "-q", "--verify",
                given.since + "^{commit}") is None:
            print("test budget: no such commit here, nothing judged")
            return 1
        try:
            gone = protected_gone(root, given.since)
        except Unreadable:
            print("test budget: the change could not be read")
            return 1
        print("gone: %d" % len(gone))
        print("".join("  %s\n" % g for g in gone), end="")
        return 1 if gone else 0
    lines = Path(given.log).read_text(encoding="utf-8", errors="replace").splitlines()
    suite = given.suite or swift_run(lines)[2]
    base = find_base(root)[0]
    if base is None:
        print("test budget: no comparison point here, nothing judged")
        return 0
    red, said = swift_time(root, suite, lines, base)
    print("\n".join(said))
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
