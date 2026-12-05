"""Worktrees desk rules (plans/2026-12-05-pages-usability.md, W1-W6).

The new pure rules live in the byte-pinned `enum WorktreeRows {` region on
both clients; they run here under `swiftc` against the Mac copy, and the
phone's wiring is pinned by grep.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from . import test_phone_worktrees as phone

REPO = Path(__file__).resolve().parents[2]
MAC_ROWS = REPO / "panel" / "Sources" / "BobPanel" / "WorktreeRows.swift"
PHONE_VIEW = REPO / "ios" / "BobPhone" / "WorktreesView.swift"

MAIN = r'''
import Foundation
let ids = (1...11).map { "c\($0)" }
let all = WorktreeRows.tickAll(mergeable: ids)
let few = WorktreeRows.tickAll(mergeable: ["a", "b"])
let out: [String: Any] = [
  "all_count": all.ids.count, "all_capped": all.capped,
  "all_first": all.ids.first ?? "", "all_last": all.ids.last ?? "",
  "few": few.ids, "few_capped": few.capped,
  "cap_none": WorktreeRows.capLine(mergeable: 8) as Any? == nil,
  "cap_line": WorktreeRows.capLine(mergeable: 11) ?? "",
  "word_all": WorktreeRows.wordMatches(word: "Merged", active: ""),
  "word_same": WorktreeRows.wordMatches(word: "Merged", active: "Merged"),
  "word_other": WorktreeRows.wordMatches(word: "Merged", active: "Conflict"),
  "del_plain": WorktreeRows.deleteAllVerb(count: 3, armed: false),
  "del_armed": WorktreeRows.deleteAllVerb(count: 3, armed: true),
  "del_one": WorktreeRows.deleteAllVerb(count: 1, armed: true),
  "rep_ok": WorktreeRows.deleteAllReport(deleted: 3, total: 3, refusal: nil),
  "rep_stop": WorktreeRows.deleteAllReport(deleted: 1, total: 3, refusal: "In use"),
  "rep_blank": WorktreeRows.deleteAllReport(deleted: 0, total: 2, refusal: ""),
]
let data = try JSONSerialization.data(withJSONObject: out)
print(String(data: data, encoding: .utf8)!)
'''


def test_the_desk_rules_run():
    swiftc = shutil.which("swiftc")
    if not swiftc:
        pytest.skip("Swift toolchain unavailable")
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "main.swift"
        card = REPO / "panel" / "Sources" / "BobPanel" / "CardMerge.swift"
        path.write_text(MAC_ROWS.read_text() + "\n" + card.read_text()
                        + "\n" + MAIN)
        exe = Path(tmp) / "probe"
        built = subprocess.run([swiftc, str(path), "-o", str(exe)],
                               capture_output=True, text=True, timeout=240)
        assert built.returncode == 0, built.stderr
        ran = subprocess.run([str(exe)], capture_output=True, text=True,
                             timeout=30)
    assert ran.returncode == 0, ran.stderr
    got = json.loads(ran.stdout)
    assert got["all_count"] == 8 and got["all_capped"] is True
    assert got["all_first"] == "c1" and got["all_last"] == "c8"
    assert got["few"] == ["a", "b"] and got["few_capped"] is False
    assert got["cap_none"] is True
    assert "8 of 11" in got["cap_line"]
    assert got["word_all"] and got["word_same"] and not got["word_other"]
    assert got["del_plain"] == "DELETE ALL 3"
    assert got["del_armed"] == "Delete 3 leftover folders?"
    assert got["del_one"] == "Delete 1 leftover folder?"
    assert got["rep_ok"] == "Deleted 3 leftover folders."
    assert got["rep_stop"] == "Deleted 1 of 3, then stopped: In use"
    assert got["rep_blank"] == "Deleted 0 of 2, then stopped: the Mac refused"


def _view():
    return phone._code(PHONE_VIEW.read_text())


def test_phone_shows_freshness_and_refresh_beside_it():
    view = _view()
    assert "readAt = Date()" in view
    assert "static func readWords(" in view and "TimelineView(" in view
    assert '"Refresh"' in view


def test_phone_review_merge_is_the_boards_verb_two_press():
    view = _view()
    assert "arm.confirm(.reviewMerge" in view and "arm.arm(.reviewMerge" in view
    assert "action: PhoneActions.boardReviewMerge" in view
    assert "CardMerge.reviewMergeOffered(" in view
    assert "CardMerge.reviewMergeLabel(" in view
    assert "board.mergeWritable" in view


def test_phone_delete_all_loops_the_single_remove_two_press():
    view = _view()
    assert "pressDeleteAll" in view and "arm.confirm(.worktreeRemove" in view
    body = view[view.index("func sendDeleteAll("):]
    body = body[:body.index("\n    }\n")]
    assert body.count("PhoneActions.boardWorktreeRemove") == 1
    assert "for row in batch" in body and "break" in body
    assert "WorktreeRows.deleteAllReport(" in body
    assert "canRemove" in view
    # no batch action was invented
    api = (REPO / "host" / "dark_army_daemon" / "api_server.py").read_text()
    assert "worktree_remove_all" not in api and "worktree_remove_batch" not in api


def test_phone_row_press_only_ticks_and_targets_are_44pt():
    view = _view()
    body = view[view.index("private func rowView("):]
    body = body[:body.index("private func removeButton(")]
    assert "sheets.show(.agent(agent, category))" in body  # OPEN AGENT button
    first = body[:body.index("HStack(spacing: 14)")]
    assert "sheets.show(.agent" not in first
    assert "toggle(row, canTick: canTick)" in first
    assert ".lineLimit(" not in view and ".navigationTitle(" not in view
    assert view.count("minHeight: 44") >= 8


def test_a_row_tick_stopped_by_the_cap_is_said():
    """W1: the cap line also appears when a single row's tick is refused at
    eight, not only after Tick all."""
    pane = (REPO / "panel" / "Sources" / "BobPanel" / "WorktreesPane.swift").read_text()
    toggle = pane[pane.index("private func toggle(_ row: WorktreeRow, canTick: Bool) {"):]
    toggle = toggle[:toggle.index("\n    }\n")]
    refused = toggle[toggle.index("} else if state.ticked.count < WorktreeRows.maximum {"):]
    assert "} else {" in refused and "state.capNote = " in refused.split("} else {", 1)[1]
