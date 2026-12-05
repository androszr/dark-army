"""The phone's Worktrees screen: source pins, and the tick rule run.

`WorktreeRows.swift` is Foundation-only and byte-pinned with the Mac
panel's copy (`test_panel_worktrees.py`); it is compiled with `CardMerge.swift` under `swiftc` and its table
is run rather than read (`test_comm_rules.py`'s pattern). The view is pinned
by grep for the wiring only a source read can see.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from dark_army_daemon import api_server

REPO = Path(__file__).resolve().parents[2]
PHONE = REPO / "ios" / "BobPhone"
PROJECT = (REPO / "ios" / "BobPhone.xcodeproj" / "project.pbxproj").read_text()


def _read(name: str) -> str:
    return (PHONE / name).read_text()


def _code(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return "\n".join(line.split("//")[0] for line in text.splitlines())


def test_the_project_compiles_the_new_files():
    for name in ("WorktreeRows.swift", "WorktreesView.swift",
                 "WorktreeRowsTests.swift"):
        assert PROJECT.count(name) >= 3, name


def test_the_menu_section_and_its_tile():
    menu = _read("MenuView.swift")
    assert "designSystem, review, worktrees" in menu
    assert 'case .worktrees: return "Worktrees"' in menu
    assert 'case .worktrees: return "arrow.triangle.branch"' in menu
    assert "worktrees: client.snapshot.board.worktreesSupported" in menu
    assert '.navigationTitle("worktrees")' in menu
    assert "WorktreesView(client: client)" in menu
    assert 'MenuNotYet(path: "~/worktrees"' in menu


def test_the_action_is_named_and_on_both_tuples():
    actions = _read("Actions.swift")
    assert 'static let boardMergeBatch = "board_merge_batch"' in actions
    assert "board_merge_batch" in api_server.ApiServer.LAN_ACTIONS
    assert "board_merge_batch" in api_server.ApiServer.REMOTE_ACTIONS


def test_the_markers_decode_tolerantly():
    models = _read("Models.swift")
    assert 'case worktreesSupported = "worktrees_supported"' in models
    assert 'case mergeBatchWritable = "merge_batch_writable"' in models
    assert "c.value(.worktreesSupported, false)" in models
    assert "c.value(.mergeBatchWritable, false)" in models


def test_the_press_is_posted_never_banked_and_armed_then_confirmed():
    view = _code(_read("WorktreesView.swift"))
    assert "client.post(" in view
    assert "action: PhoneActions.boardMergeBatch" in view
    assert "enqueue(action: PhoneActions.boardMergeBatch" not in view
    assert '"expected_tips"' in view and '"card_ids"' in view
    assert "arm.confirm(.mergeBatch" in view and "arm.arm(.mergeBatch" in view
    assert "board.mergeBatchWritable && board.mergeWritable" in view


def test_fix_is_the_card_screens_own_route():
    view = _code(_read("WorktreesView.swift"))
    assert "PhoneActions.boardMergeFix" in view
    assert "arm.confirm(.mergeFix" in view
    assert "client.enqueue(action: PhoneActions.boardMergeFix" in view
    assert "scope: live.id" in view
    assert "CardMerge.fixOffered(" in view
    assert "client.queueMark(for: live.id)" in view
    assert "client.queueNote(for: live.id)" in view


def test_the_screen_reads_only_when_looked_at_and_never_on_a_timer():
    for name in ("Client.swift",):
        text = _read(name)
        for caller in ("func poll", "func backgroundRefresh"):
            if caller in text:
                body = text[text.index(caller):text.index(caller) + 6000]
                assert "fetchWorktrees(" not in body, caller
    users = [p.name for p in PHONE.glob("*.swift")
             if "fetchWorktrees(" in p.read_text()]
    # The project screen's WORKTREES group asks on appear and on a pull too.
    assert sorted(users) == ["Client.swift", "ProjectScreen.swift", "WorktreesView.swift"]
    client = _read("Client.swift")
    start = client.index("func fetchWorktrees() async -> WorktreesPage? {")
    body = client[start:client.index("\n    }\n", start)]
    assert 'kind: "worktrees"' in body and "!backgroundRun" in body
    assert "knowsItIsAway" in body
    view = _code(_read("WorktreesView.swift"))
    assert "Timer" not in view and ".task(id: fetchKey)" in view
    assert ".refreshable" in view


def test_the_view_clips_no_prose_and_titles_are_literal():
    view = _code(_read("WorktreesView.swift"))
    assert ".lineLimit(" not in view
    assert ".navigationTitle(" not in view
    assert "OPEN CARD" in view and "sheets.show(.card(live))" in view
    assert "WorktreeRows.maximum" in view
    assert "[-]" in view and "Cannot be ticked" in view
    # The tick follows the row's own rule, not the view's.
    assert "WorktreeRows.tickable(" in view


def test_the_row_rule_stays_foundation_only_and_leaves_card_merge_alone():
    rows = _read("WorktreeRows.swift")
    assert "import Foundation" in rows and "SwiftUI" not in rows
    assert "CardMerge.offered(" in rows
    # `CardMerge` itself moved on 30 Nov 2026 (status word, branch line, Fix
    # helper gate) and is pinned by `test_card_merge_rule.py`; the row rule
    # still only reads it.
    assert "enum CardMerge" not in rows


HARNESS = r'''
struct Case: Decodable {
    let name: String
    let mergeable: Bool
    let tip: String
    let writable: Bool
    let hasCard: Bool
    let column: String
    let state: String
    let offered: Bool
    let manualDue: Bool
}
let cases = try! JSONDecoder().decode([Case].self, from: FileHandle.standardInput.readDataToEndOfFile())
var out: [String: Any] = [:]
for c in cases {
    let card: WorktreeRows.CardFacts? = c.hasCard
        ? WorktreeRows.CardFacts(column: c.column, branch: "card/x", mergeState: c.state,
                                 manualDue: c.manualDue, mergeOffered: c.offered)
        : nil
    out[c.name] = WorktreeRows.tickable(rowMergeable: c.mergeable, branchTip: c.tip,
                                        card: card, mergeWritable: c.writable)
}
out["order"] = WorktreeRows.orderedIds(ticked: ["b", "c"], listed: ["c", "a", "b"])
out["tips"] = WorktreeRows.tips(for: ["c", "b"], entries: [
    WorktreeRows.Entry(id: "a", branchTip: "ta", mergeable: true),
    WorktreeRows.Entry(id: "b", branchTip: "tb", mergeable: true),
    WorktreeRows.Entry(id: "c", branchTip: "tc", mergeable: true)])
out["nothing_tick"] = WorktreeRows.tickable(
    rowMergeable: true, branchTip: "ab", card: WorktreeRows.CardFacts(
        column: "done", branch: "card/x", mergeState: "", manualDue: false,
        mergeOffered: true), mergeWritable: true, status: "nothing")
out["done_tick"] = WorktreeRows.tickable(
    rowMergeable: true, branchTip: "ab", card: WorktreeRows.CardFacts(
        column: "done", branch: "card/x", mergeState: "", manualDue: false,
        mergeOffered: true), mergeWritable: true, status: "done")
func word(_ g: WorktreeRows.Group) -> String { "\(g)" }
out["g_nothing_ticked"] = word(WorktreeRows.group(status: "nothing", tickable: true))
out["g_nothing"] = word(WorktreeRows.group(status: "nothing", tickable: false))
out["g_merged"] = word(WorktreeRows.group(status: "merged", tickable: false))
out["g_gone"] = word(WorktreeRows.group(status: "gone", tickable: false))
out["g_no_card"] = word(WorktreeRows.group(status: "no_card", tickable: false))
out["g_done"] = word(WorktreeRows.group(status: "done", tickable: true))
out["g_conflict"] = word(WorktreeRows.group(status: "conflict", tickable: false))
out["g_working"] = word(WorktreeRows.group(status: "working", tickable: false))
out["names"] = WorktreeRows.projectNames(["b", "", "a", "b"])
out["match_all"] = WorktreeRows.matches(project: "x", active: "")
out["match_same"] = WorktreeRows.matches(project: "x", active: "x")
out["match_other"] = WorktreeRows.matches(project: "y", active: "x")
out["counts"] = WorktreeRows.counts(["a", "b", "a"])
out["rm_nothing"] = WorktreeRows.removable(rowRemovable: true, status: "nothing", writable: true)
out["rm_done"] = WorktreeRows.removable(rowRemovable: true, status: "done", writable: true)
out["rm_old_mac"] = WorktreeRows.removable(rowRemovable: true, status: "merged", writable: false)
out["rm_not_offered"] = WorktreeRows.removable(rowRemovable: false, status: "merged", writable: true)
out["rm_words"] = [WorktreeRows.removeVerb(armed: false), WorktreeRows.removeVerb(armed: true)]
out["verb"] = WorktreeRows.verb(count: 2)
out["armed"] = WorktreeRows.armedVerb(count: 3)
out["max"] = WorktreeRows.maximum
out["key_open"] = WorktreeRows.fetchKey(
    cards: [(id: "a", column: "in_progress", mergeState: "", mergeLine: "")], listed: ["a"])
out["key_done"] = WorktreeRows.fetchKey(
    cards: [(id: "a", column: "done", mergeState: "", mergeLine: "")], listed: ["a"])
let data = try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys])
FileHandle.standardOutput.write(data)
'''


def _case(name, **kw):
    base = {"name": name, "mergeable": True, "tip": "a" * 40, "writable": True,
            "hasCard": True, "column": "done", "state": "", "offered": True,
            "manualDue": False}
    base.update(kw)
    return base


def test_the_tick_rule_run_under_swiftc(tmp_path):
    swiftc = shutil.which("swiftc")
    if not swiftc:
        pytest.skip("Swift toolchain unavailable")
    path = tmp_path / "main.swift"
    path.write_text(_read("WorktreeRows.swift") + "\n"
                    + _read("CardMerge.swift") + "\n" + HARNESS)
    exe = tmp_path / "probe"
    built = subprocess.run([swiftc, str(path), "-o", str(exe)],
                           capture_output=True, text=True, timeout=240)
    assert built.returncode == 0, built.stderr
    cases = [
        _case("done_offered"),
        _case("conflict_offered", state="conflict"),
        _case("working_row", mergeable=False, column="in_progress"),
        _case("no_card_row", mergeable=False, hasCard=False),
        _case("live_merging", state="merging"),
        _case("live_queued", state="queued"),
        _case("daemon_not_offering", offered=False),
        _case("not_writable", writable=False),
        _case("no_tip", tip=""),
        _case("manual_due", manualDue=True),
    ]
    ran = subprocess.run([str(exe)], input=json.dumps(cases),
                         capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0, ran.stderr
    got = json.loads(ran.stdout)
    assert got["done_offered"] is True
    assert got["conflict_offered"] is True
    for name in ("working_row", "no_card_row", "live_merging", "live_queued",
                 "daemon_not_offering", "not_writable", "no_tip", "manual_due"):
        assert got[name] is False, name
    assert got["order"] == ["c", "b"]
    assert got["tips"] == ["tc", "tb"]
    assert got["verb"] == "MERGE 2"
    assert got["armed"] == "Merge 3 into main?"
    assert got["max"] == 8
    # An already-merged branch is never ticked and never "ready".
    assert got["nothing_tick"] is False and got["done_tick"] is True
    assert got["g_nothing_ticked"] == "finished"
    for name in ("g_nothing", "g_merged", "g_gone", "g_no_card"):
        assert got[name] == "finished", name
    assert got["g_done"] == "ready" and got["g_conflict"] == "attention"
    assert got["g_working"] == "notReady"
    # The project filter.
    assert got["names"] == ["a", "b"]
    assert got["match_all"] is True and got["match_same"] is True
    assert got["match_other"] is False
    assert got["counts"] == {"a": 2, "b": 1}
    # DELETE.
    assert got["rm_nothing"] is True
    assert got["rm_done"] is False and got["rm_old_mac"] is False
    assert got["rm_not_offered"] is False
    assert got["rm_words"] == ["DELETE", "Delete this folder?"]
    assert got["key_open"] != got["key_done"]


def test_the_read_is_an_unowned_task_that_task_id_cannot_cancel():
    view = _code(_read("WorktreesView.swift"))
    assert ".task(id: fetchKey) { request() }" in view
    assert "readTask = Task { @MainActor in" in view
    assert "reloadPending = true" in view
    assert "guard !Task.isCancelled else { return }" in view
    # A cancelled read is returned from before it can set `failed`.
    body = view[view.index("readTask = Task { @MainActor in"):]
    assert body.index("Task.isCancelled") < body.index("failed = true")
    assert "await readTask?.value" in view


def test_the_press_reply_and_detail_line_are_conditional():
    view = _code(_read("WorktreesView.swift"))
    assert "pressReply" in view and "if showsMerge { mergeBar }" in view
    assert "!detailLine(row).isEmpty" in view
    assert "row.ahead >= 0" in view


def test_the_project_filter_is_the_boards_pattern_and_scopes_the_batch():
    view = _code(_read("WorktreesView.swift"))
    # One shared choice since 1 Dec 2026 (`PhoneProjectChoice`).
    assert "@SceneStorage" not in view
    assert "@EnvironmentObject private var choice: PhoneProjectChoice" in view
    assert "PhoneProjectStrip(" in view
    assert "choice.active(board: board)" in view
    # The batch ticks and sends the visible rows only.
    assert "listed: rows.map(\\.id)" in view
    assert "let count = orderedTicked.count" in view
    assert "WorktreeRows.matches(project:" in view
    assert "ticked = []" in view


def test_delete_is_posted_never_banked_armed_then_confirmed():
    view = _code(_read("WorktreesView.swift"))
    assert "action: PhoneActions.boardWorktreeRemove" in view
    assert "enqueue(action: PhoneActions.boardWorktreeRemove" not in view
    assert "arm.confirm(.worktreeRemove" in view
    assert "arm.arm(.worktreeRemove" in view
    assert "board.worktreeRemoveWritable" in view
    assert '"folder": row.folder' in view and '"project": row.project' in view
    actions = _read("Actions.swift")
    assert 'static let boardWorktreeRemove = "board_worktree_remove"' in actions
    assert "board_worktree_remove" in api_server.ApiServer.LAN_ACTIONS
    assert "board_worktree_remove" in api_server.ApiServer.REMOTE_ACTIONS
    models = _read("Models.swift")
    assert 'case worktreeRemoveWritable = "worktree_remove_writable"' in models
    assert 'case ahead, behind, uncommitted, mergeable, removable' in models


def test_the_grouping_is_the_pure_rule_not_the_views():
    view = _code(_read("WorktreesView.swift"))
    assert "WorktreeRows.group(status:" in view
    assert "private enum Bucket" not in view


def test_behind_decodes_tolerantly_and_the_detail_line_is_the_macs():
    models = _read("Models.swift")
    row = models[models.index("struct WorktreeRow"):models.index("struct WorktreesPage")]
    assert row.count("var behind = -1") == 1
    assert row.count("case ahead, behind, uncommitted, mergeable, removable") == 1
    assert row.count("behind = c.value(.behind, -1)") == 1
    view = _code(_read("WorktreesView.swift"))
    assert view.count("behind main") == 1
    assert view.count("Self.detailLine(row: row, severalProjects: projects.count > 1)") == 1
    sig = "    static func detailLine(row: WorktreeRow, severalProjects: Bool) -> String {"

    def region(path: Path) -> str:
        text = path.read_text()
        start = text.index(sig)
        return text[start:text.index("\n    }\n", start)]

    phone = region(PHONE / "WorktreesView.swift")
    mac = region(REPO / "panel" / "Sources" / "BobPanel" / "WorktreesPane.swift")
    assert phone == mac
    assert "row.behind > 0" in phone
