"""The Mac panel's Worktrees tab: the shared tick rule, and the wiring.

`WorktreeRows.swift` is the phone's rule, byte-pinned from `enum
WorktreeRows {` down; the Mac copy is run under `swiftc` with the Mac
`CardMerge.swift` against the phone test's own harness. The view is pinned by
grep for the wiring only a source read can see (`test_phone_worktrees.py`'s
and `test_review_merge_all_rule.py`'s idioms).
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from . import test_phone_worktrees as phone

REPO = Path(__file__).resolve().parents[2]
PANEL = REPO / "panel" / "Sources" / "BobPanel"
PHONE = REPO / "ios" / "BobPhone"
MARKER = "enum WorktreeRows {"
NEW_FILES = ("WorktreesPane.swift", "WorktreesRail.swift",
             "WorktreesModels.swift")


def _read(name: str) -> str:
    return (PANEL / name).read_text()


def _code(text: str) -> str:
    return phone._code(text)


def _region(text: str) -> str:
    assert text.count("\n" + MARKER) == 1
    return text[text.index("\n" + MARKER) + 1:]


def _body(text: str, signature: str) -> str:
    """The braces after `signature`, matched."""
    start = text.index(signature)
    open_at = text.index("{", start)
    depth = 0
    for index in range(open_at, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[open_at:index + 1]
    raise AssertionError(signature)


def test_the_mac_and_phone_share_one_rule():
    mac = _region(_read("WorktreeRows.swift"))
    ios = _region((PHONE / "WorktreeRows.swift").read_text())
    assert mac == ios and len(mac) >= 1500
    for needle in ("static func tickable(", "static func removable(",
                   "static func orderedIds(", "static func fetchKey(",
                   "CardMerge.offered("):
        assert needle in mac, needle
    assert "SwiftUI" not in mac
    assert "import Foundation" in _read("WorktreeRows.swift")
    assert "SwiftUI" not in _read("WorktreeRows.swift")


def test_the_mac_copy_runs_under_swiftc(tmp_path):
    swiftc = shutil.which("swiftc")
    if not swiftc:
        pytest.skip("Swift toolchain unavailable")
    path = tmp_path / "main.swift"
    path.write_text(_read("WorktreeRows.swift") + "\n"
                    + _read("CardMerge.swift") + "\n" + phone.HARNESS)
    exe = tmp_path / "probe"
    built = subprocess.run([swiftc, str(path), "-o", str(exe)],
                           capture_output=True, text=True, timeout=240)
    assert built.returncode == 0, built.stderr
    cases = [
        phone._case("done_offered"),
        phone._case("conflict_offered", state="conflict"),
        phone._case("working_row", mergeable=False, column="in_progress"),
        phone._case("no_card_row", mergeable=False, hasCard=False),
        phone._case("live_merging", state="merging"),
        phone._case("live_queued", state="queued"),
        phone._case("daemon_not_offering", offered=False),
        phone._case("not_writable", writable=False),
        phone._case("no_tip", tip=""),
        phone._case("manual_due", manualDue=True),
    ]
    ran = subprocess.run([str(exe)], input=json.dumps(cases),
                         capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0, ran.stderr
    got = json.loads(ran.stdout)
    assert got["done_offered"] is True and got["conflict_offered"] is True
    for name in ("working_row", "no_card_row", "live_merging", "live_queued",
                 "daemon_not_offering", "not_writable", "no_tip",
                 "manual_due"):
        assert got[name] is False, name
    assert got["order"] == ["c", "b"] and got["tips"] == ["tc", "tb"]
    assert got["verb"] == "MERGE 2" and got["armed"] == "Merge 3 into main?"
    assert got["max"] == 8
    assert got["nothing_tick"] is False and got["done_tick"] is True
    assert got["g_nothing_ticked"] == "finished"
    for name in ("g_nothing", "g_merged", "g_gone", "g_no_card"):
        assert got[name] == "finished", name
    assert got["g_done"] == "ready" and got["g_conflict"] == "attention"
    assert got["g_working"] == "notReady"
    assert got["names"] == ["a", "b"]
    assert got["match_all"] is True and got["match_same"] is True
    assert got["match_other"] is False
    assert got["counts"] == {"a": 2, "b": 1}
    assert got["rm_nothing"] is True
    assert got["rm_done"] is False and got["rm_old_mac"] is False
    assert got["rm_not_offered"] is False
    assert got["rm_words"] == ["DELETE", "Delete this folder?"]
    assert got["key_open"] != got["key_done"]


def test_the_tab_and_the_pane_are_wired():
    view = _read("PanelView.swift")
    tab = _body(view, "enum Tab: String, CaseIterable")
    cases = re.findall(r"^\s*case (\w+) = ", tab, flags=re.M)
    assert cases[-1] == "worktrees"
    assert 'case worktrees = "Worktrees"' in tab
    code = _code(view)
    assert "WorktreesPane(" in code and "WorktreesRail(" in code
    layout = _read("RailLayout.swift")
    assert "case worktrees" in _body(layout, "enum LeftPane")
    assert "case leaveWorktrees" in layout
    assert "case leaveWorktrees" in _read("Triage.swift")
    assert "worktreesOpen: self.keys.worktreesOpen" in _read("KeyMonitor.swift")
    assert "keys.worktreesOpen = page == .worktrees" in _body(
        view, "func syncKeyFlags()")
    covered = _body(view, "private var boardCovered: Bool")
    assert re.search(r"case [^\n]*\.worktrees[^\n]*: return true", covered)


def test_the_read_is_the_desk_door_and_never_a_poll():
    sources = {p.name: _code(p.read_text()) for p in PANEL.glob("*.swift")}
    callers = [name for name, text in sources.items()
               if "worktreesPage(" in text and name != "BoardClient.swift"]
    assert callers == ["WorktreesPane.swift"]
    body = _body(sources["BoardClient.swift"], "func worktreesPage()")
    assert 'request("/api/worktrees")' in body and "noteAuthRefused" in body
    pane = sources["WorktreesPane.swift"]
    assert "Timer" not in pane and "Timer" not in sources["WorktreesRail.swift"]
    for needle in (".task(id:", "Task.sleep", "followUpWanted("):
        assert needle in pane, needle


def test_the_press_is_the_batch_verb_and_keeps_its_report():
    client = _code(_read("BoardClient.swift"))
    body = _body(client, "func boardMergeBatch(")
    for needle in ('"board_merge_batch"', '"card_ids"', '"expected_tips"',
                   "postReporting("):
        assert needle in body, needle
    # The press lives in the column (the rail), beside Tick all mergeable.
    pane = _code(_read("WorktreesRail.swift"))
    assert "WorktreeRows.orderedIds(" in pane and "WorktreeRows.tips(" in pane
    assert "client.boardMergeBatch(" in pane
    assert not re.search(r"\bpost\(|\bpostAny\(", pane)
    assert "client.boardMergeBatch(" not in _code(_read("WorktreesPane.swift"))


def test_delete_is_the_daemons_verb_armed_then_confirmed():
    client = _code(_read("BoardClient.swift"))
    body = _body(client, "func boardWorktreeRemove(")
    for needle in ('"board_worktree_remove"', '"card_id"', '"folder"',
                   '"project"', "postReporting("):
        assert needle in body, needle
    pane = _code(_read("WorktreesPane.swift"))
    assert "WorktreeRows.removable(" in pane and "WorktreeRows.removeVerb(" in pane
    assert len(re.findall(r"removeArmed = (?!nil)", pane)) == 1
    assert "removeArmed = nil" in _body(pane, "func disarm()")
    for name in NEW_FILES:
        text = _read(name)
        assert "--force" not in text, name
        assert "git" not in text.lower(), name


def test_fix_review_and_card_are_the_tiles_own_routes():
    pane = _code(_read("WorktreesPane.swift"))
    for needle in ("board.armFix(", "client.boardMergeFix(",
                   "CardMerge.fixOffered(", "board.armReviewMerge(",
                   "client.boardReviewMerge(",
                   "CardMerge.reviewMergeOffered(", "board.openEditor("):
        assert needle in pane, needle


def test_the_filter_is_the_boards_picker():
    pane = _code(_read("WorktreesPane.swift"))
    assert "showsProject" in pane and "WorktreeRows.filterLine(" in pane
    assert re.search(r"\.onChange\(of: board\.projectFilter\)[^\n]*\n?[^\n]*prune\(",
                     pane)


def test_post_any_is_untouched():
    daemon = _read("DaemonClient.swift")
    assert ('if code == 200 { return ActionResult(ok: true, detail: "") }'
            in daemon)
    assert daemon.count("func postReporting(") == 1


def test_the_phone_rule_says_it_is_pinned():
    text = (PHONE / "WorktreeRows.swift").read_text()
    head = text[:text.index("\n" + MARKER)]
    assert "no byte pin" not in head
    assert "test_panel_worktrees.py" in head


def test_the_contracts_name_the_tab():
    docs = REPO / "docs"
    panel = (docs / "context-panel.md").read_text()
    assert "test_panel_worktrees.py" in panel
    assert "**Reports** and **Worktrees**" in panel
    worktrees = (docs / "card-worktrees.md").read_text()
    assert "The Mac's Worktrees tab" in worktrees and "`behind`" in worktrees
    assert "Reports → Worktrees" in (
        docs / "panel-window-contract.md").read_text()


def test_card_merge_and_the_daemon_verbs_are_untouched():
    # `CardMerge` gained the status word, the branch line and the Fix
    # helper gate on 30 Nov 2026 (`test_card_merge_rule.py` pins those);
    # the batch rule stays as it was.
    diff = subprocess.run(
        ["git", "diff", "--quiet", "HEAD", "--",
         "panel/Sources/BobPanel/ReviewMergeAll.swift",
         "ios/BobPhone/ReviewMergeAll.swift"], cwd=REPO)
    assert diff.returncode == 0


def test_the_column_opens_with_the_shared_header_and_owns_the_desk():
    rail = _code(_read("WorktreesRail.swift"))
    assert 'PageColumnHeader(page: "worktrees"' in rail
    assert "readAt: state.readAt" in rail and "loading: state.loading" in rail
    assert "onBoard: onBoard" in rail
    # the rail's own heading, Refresh and Board buttons are gone
    assert "# darkarmy" not in rail and '"‹ Board"' not in rail
    assert 'label: "Refresh"' not in rail
    for needle in ("Tick all mergeable", "WorktreeRows.tickAll(",
                   "WorktreeRows.capLine(", "WorktreeRows.deleteAllVerb(",
                   "WorktreeRows.deleteAllReport("):
        assert needle in rail, needle
    assert "readAt = Date()" in _code(_read("WorktreesPane.swift"))


def test_the_columns_project_choice_never_writes_the_boards_filter():
    for name in NEW_FILES:
        text = _code(_read(name))
        assert not re.search(r"projectFilter\s*=[^=]", text), name
        assert "setProjectFilter" not in text, name
    pane = _code(_read("WorktreesPane.swift"))
    assert "projectChoice" in pane and "board.showsProject" in pane


def test_delete_all_is_the_one_folder_verb_looped_two_press_and_stops():
    rail = _code(_read("WorktreesRail.swift"))
    body = _body(rail, "private func pressDeleteAll()")
    assert body.count("client.boardWorktreeRemove(") == 1
    assert "for row in batch" in body and "break" in body
    assert "deleteAllArmed == key" in body
    daemon = _code(_read("BoardClient.swift"))
    assert "board_worktree_remove_all" not in daemon
    assert "board_worktree_remove_all" not in (REPO / "host" / "dark_army_daemon" / "api_server.py").read_text()


def test_a_row_click_only_ticks_and_agent_is_a_visible_button():
    pane = _code(_read("WorktreesPane.swift"))
    body = _body(pane, "private func tickButton(")
    assert "showAgent(" not in body
    assert "toggle(row, canTick: canTick)" in body
    assert "bordered: true" in pane
