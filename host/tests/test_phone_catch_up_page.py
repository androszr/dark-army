"""The phone's Catch up page: source pins, and its rule file under swiftc."""
from pathlib import Path
import subprocess

import pytest

from tests import swift_build
from tests.test_detail_tabs import _block, _code

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"

HARNESS = r'''
import Foundation
struct Line: CatchUpDiaryLine {
    var id = "", ts = 0.0, kind = "", text = "", project = "", nickname = ""
    var sessionId = "", cardId = "", detail: [String: String] = [:]
}
struct Record: CatchUpRecord {
    var id = "", cursor = 0, root = "", project = "", sessionId = "", cardId = ""
    var kind = "", title = "", questionText = "", status = "", outcome = "", provenance = ""
    var openedAt = 0.0, updatedAt = 0.0
    var unresolved: Bool { status == "open" }
}
var line = Line(); line.id = "l"; line.ts = 100; line.kind = "card_done"; line.cardId = "c"
var record = Record(); record.id = "d"; record.kind = "card_done"; record.cardId = "c"
record.updatedAt = 40; record.cursor = 5
let one = CatchUpTimeline.rows(log: [line], decisions: [record], mark: CatchUpMark())
precondition(one.count == 1 && one[0].recordId == "d" && one[0].isNew)
record.updatedAt = 400
precondition(CatchUpTimeline.rows(log: [line], decisions: [record], mark: CatchUpMark()).count == 2)
let seen = CatchUpTimeline.rows(log: [line], decisions: [Record](), mark: CatchUpMark(cursor: 9, at: 200))
precondition(CatchUpTimeline.newCount(seen) == 0)
precondition(CatchUpBar.state(loaded: true, failed: false, filtered: false, newCount: 1,
                              hasMore: false, loadingRest: false) == .mark)
precondition(CatchUpBar.state(loaded: true, failed: false, filtered: true, newCount: 1,
                              hasMore: false, loadingRest: false) == .showEverything)
precondition(CatchUpBar.state(loaded: true, failed: false, filtered: false, newCount: 0,
                              hasMore: false, loadingRest: false) == .caughtUp)
precondition(PastQuestion.sourceWords("agent declaration") == "The agent said so")
'''


def _read(name: str) -> str:
    return _code((PHONE / name).read_text())


def test_the_rule_file_runs_under_swiftc(tmp_path):
    binary = swift_build.build([PHONE / "CatchUpTimeline.swift"], name="rules",
                               harness=HARNESS, missing="skip", into=tmp_path)
    subprocess.run([str(binary)], check=True)


def test_one_catch_up_row_on_agents_and_no_recently():
    lists = _read("AgentsListViews.swift")
    fleet = _read("FleetView.swift")
    assert lists.count('title: "Catch up"') == 1
    assert fleet.count("AgentsFoot(") == 1
    assert "RecentlySection" not in lists + fleet
    assert "RecentlyPage" not in lists + fleet
    assert "CatchUpView(client: client)" in fleet
    assert not (PHONE / "RecentlyView.swift").exists()


def test_i_am_caught_up_is_in_the_bar_at_the_foot():
    page = _read("CatchUpView.swift")
    view = _block(page, "struct CatchUpView")
    bar = _block(view, "private var barState: LookBarState")
    assert '"I am caught up"' in bar
    assert view.count('"I am caught up"') == 1
    assert "LookActionBar(state: barState)" in view
    # The list is the scroll view's content; the bar stands under it.
    assert ".lookBars(" in view
    assert "I am caught up" not in _block(view, "private var listContent")


def test_the_agents_row_recounts_on_pull_and_after_the_press():
    fleet = _read("FleetView.swift")
    assert "if old == CatchUpPress.id" in fleet
    assert "await countCatchUp()" in _block(fleet, ".refreshable")


def test_where_time_went_settles_with_no_project():
    view = _read("LifecycleReportView.swift")
    load = _block(view, "private func load(refresh: Bool) async")
    assert "fetched.take(LifecycleReport(), isEmpty:" in load
    assert "LifecycleFormat.noProject" in view


def test_the_three_pages_draw_through_fetched_page():
    assert "FetchedPage(thing: \"Catch up\"" in _read("CatchUpView.swift")
    assert "FetchedPage(" in _read("AgentReportView.swift")
    assert "FetchedPage(" in _read("LifecycleReportView.swift")


def test_the_mark_waits_with_undo_and_is_the_checkpoint_rule():
    page = _read("CatchUpView.swift")
    assert "LookPresses.shared" in page
    assert 'checkpoint(project: "", timeFilter: "since")' in page
    assert "undoPressed(\"caught_up\")" in page


def test_change_my_answer_sends_nothing():
    page = _read("CatchUpView.swift")
    view = _block(page, "struct DecisionDetailView")
    for needle in ["client.post(", "client.enqueue(", "sendHeld", ".reply("]:
        assert needle not in view
    assert "PastQuestion.write(" in view
