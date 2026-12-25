import SwiftUI
import XCTest
@testable import BobPanel

/// The Terminals view's shared rules (`TerminalTabs`, byte-equal on the phone)
/// and the layout rung that draws it.
final class TerminalTabsTests: XCTestCase {
    private func entry(_ sid: String, _ project: String, bucket: String = "running",
                       card: String = "", nick: String = "Zosia",
                       started: Double = 0, origin: String = "") -> TerminalTabs.Entry {
        TerminalTabs.Entry(sessionId: sid, project: project, cardTitle: card,
                           nickname: nick, bucket: bucket, startedAt: started,
                           originBy: origin)
    }

    private func waitingEntry(_ sid: String, _ reason: String) -> TerminalTabs.Entry {
        TerminalTabs.Entry(sessionId: sid, project: "dark-army", cardTitle: sid,
                           nickname: "Zosia", bucket: "waiting", startedAt: 1,
                           waitingReason: reason)
    }

    func testAFailedTurnStillWaitsAndWearsTheFailedMark() {
        let failed = waitingEntry("f", "failure")
        XCTAssertEqual(failed.state, .waiting)
        XCTAssertEqual(failed.mark, .failed)
        XCTAssertEqual(failed.mark.glyph, "✗")
        XCTAssertEqual(failed.mark.word, "failed")
        XCTAssertEqual(TerminalTabs.projects([failed]).map(\.waiting), [1])
        let rows = [entry("a", "dark-army"), failed]
        XCTAssertEqual(TerminalTabs.session(selected: nil, project: "dark-army", in: rows), "f")
    }

    func testAnEntryWithoutAReasonKeepsItsStatesMark() {
        for bucket in ["waiting", "running", "sleeping"] {
            let plain = entry("s", "dark-army", bucket: bucket)
            XCTAssertEqual(plain.mark, plain.state.mark, bucket)
        }
    }

    func testTheSpokenTabSaysFailed() {
        XCTAssertTrue(TerminalTabs.spoken(waitingEntry("f", "failure"), selected: false)
            .hasSuffix(", failed"))
        XCTAssertTrue(TerminalTabs.spoken(waitingEntry("q", "question"), selected: false)
            .hasSuffix(", needs you"))
    }

    func testAFailedTurnAndAQuestionDrawDifferentMarks() {
        let failed = waitingEntry("f", "failure")
        let asking = waitingEntry("q", "question")
        XCTAssertNotEqual(failed.mark.glyph, asking.mark.glyph)
        XCTAssertNotEqual(failed.mark.word, asking.mark.word)
        XCTAssertEqual(asking.mark.glyph, "!")
        XCTAssertEqual(asking.mark.word, "needs you")
        XCTAssertEqual(TerminalsPane<EmptyView, EmptyView>.colour(failed.state),
                       TerminalsPane<EmptyView, EmptyView>.colour(asking.state))
    }

    func testEntriesDropALeadTabStampedMissionWithHelpers() {
        let rows = [entry("d", "dark-army", started: 1, origin: "mission"),
                    entry("c", "dark-army", started: 2, origin: "card"),
                    entry("l", "dark-army", started: 3)]
        let kept = TerminalTabs.entries(rows, mission: "m")
        XCTAssertEqual(kept.map(\.sessionId), ["c", "l"])
    }

    func testEntriesDropAnUnstampedExtraTabById() {
        let rows = [entry("t2", "dark-army", started: 1), entry("c", "dark-army", started: 2)]
        let kept = TerminalTabs.entries(rows, mission: "m", tabs: ["t2"])
        XCTAssertEqual(kept.map(\.sessionId), ["c"])
    }

    func testEntriesDropTheChiefTab() {
        let rows = [entry("chief", "dark-army", started: 1, origin: "mission"),
                    entry("c", "dark-army", started: 2, origin: "card")]
        let kept = TerminalTabs.entries(rows, mission: "m", tabs: ["m", "chief"])
        XCTAssertEqual(kept.map(\.sessionId), ["c"])
    }

    func testProjectsCountNoLeadTabs() {
        let rows = [entry("d", "dark-army", origin: "mission"),
                    entry("c", "dark-army", origin: "card"), entry("l", "dark-army")]
        let projects = TerminalTabs.projects(TerminalTabs.entries(rows, mission: "m"))
        XCTAssertEqual(projects.map(\.count), [2])
    }

    func testEntriesDropMissionAndDuplicatesAndKeepAStableOrder() {
        let rows = [entry("b", "trains", started: 2), entry("m", "dark-army"),
                    entry("a", "trains", started: 1), entry("x", ""),
                    entry("a", "trains", started: 1), entry("c", "army", started: 5)]
        let kept = TerminalTabs.entries(rows, mission: "m")
        XCTAssertEqual(kept.map(\.sessionId), ["c", "a", "b", "x"])
    }

    func testEachStateDrawsItsOwnMark() {
        XCTAssertEqual(TerminalTabs.State.waiting.glyph, "!")
        XCTAssertEqual(TerminalTabs.State.working.glyph, "▸")
        XCTAssertEqual(TerminalTabs.State.idle.glyph, "◦")
        let marks = [TerminalTabs.State.waiting, .working, .idle].map(\.glyph)
        XCTAssertEqual(Set(marks).count, 3, "the three marks must differ by shape")
    }

    func testAnUnknownBucketStaysIdle() {
        // The mark follows the fleet's bucket; nothing outside the three live
        // buckets earns a mark of its own.
        XCTAssertEqual(TerminalTabs.State(bucket: "finished"), .idle)
        XCTAssertEqual(TerminalTabs.State(bucket: "abandoned"), .idle)
        XCTAssertEqual(TerminalTabs.State(bucket: ""), .idle)
        XCTAssertEqual(TerminalTabs.State(bucket: "waiting").glyph, "!")
        XCTAssertEqual(TerminalTabs.State(bucket: "running").glyph, "▸")
    }

    func testProjectsCountTerminalsAndWaiters() {
        let rows = TerminalTabs.entries([
            entry("a", "trains", bucket: "waiting"), entry("b", "trains"),
            entry("c", "army", bucket: "sleeping")], mission: "")
        XCTAssertEqual(TerminalTabs.projects(rows), [
            TerminalTabs.Project(name: "army", count: 1, waiting: 0),
            TerminalTabs.Project(name: "trains", count: 2, waiting: 1)])
    }

    func testTheChosenProjectAndSessionStickWhileTheyExist() {
        let rows = TerminalTabs.entries([
            entry("a", "army"), entry("b", "trains"),
            entry("c", "trains", bucket: "waiting", started: 9)], mission: "")
        // Nothing chosen: the project with a waiter, then its waiter.
        XCTAssertEqual(TerminalTabs.project(selected: nil, in: rows), "trains")
        XCTAssertEqual(TerminalTabs.session(selected: nil, project: "trains", in: rows), "c")
        // A choice holds.
        XCTAssertEqual(TerminalTabs.project(selected: "army", in: rows), "army")
        XCTAssertEqual(TerminalTabs.session(selected: "b", project: "trains", in: rows), "b")
        // A choice that left falls back.
        XCTAssertEqual(TerminalTabs.project(selected: "gone", in: rows), "trains")
        XCTAssertEqual(TerminalTabs.session(selected: "a", project: "trains", in: rows), "c")
        XCTAssertNil(TerminalTabs.project(selected: nil, in: []))
        XCTAssertNil(TerminalTabs.session(selected: nil, project: nil, in: rows))
    }

    func testATabSaysItsCardAndItsState() {
        let carded = entry("a", "p", bucket: "waiting", card: "Add a lane", nick: "Zosia")
        XCTAssertEqual(carded.title, "Add a lane")
        XCTAssertEqual(carded.state.word, "needs you")
        XCTAssertEqual(TerminalTabs.spoken(carded, selected: true),
                       "Add a lane, Zosia, needs you, showing")
        let bare = entry("b", "p", bucket: "sleeping", nick: "Hex")
        XCTAssertEqual(bare.title, "Hex")
        XCTAssertEqual(bare.state, .idle)
        XCTAssertEqual(entry("c", "p", bucket: "running").state, .working)
        XCTAssertEqual(TerminalTabs.label(""), "Other")
    }

    func testTheTerminalsViewCoversTheBoardButNotTheWidePages() {
        XCTAssertEqual(RailLayout.leftPane(tab: .inbox, selected: nil, terminals: true), .terminals)
        XCTAssertEqual(RailLayout.leftPane(tab: .agents, selected: "s", terminals: true), .terminals)
        XCTAssertEqual(RailLayout.leftPane(tab: .reports, selected: nil, terminals: true), .reports)
        XCTAssertEqual(RailLayout.leftPane(tab: .agents, selected: "s"), .detail("s"))
    }

    func testTheTerminalsFollowTheRailWithNoProjectTabs() {
        let rows = TerminalTabs.entries([
            entry("a", "army", bucket: "running"),
            entry("b", "trains", bucket: "waiting"),
            entry("c", "trains", bucket: "running"),
        ], mission: "")
        // A choice still in scope holds, whatever its project.
        XCTAssertEqual(TerminalsScope.session(selected: "a", in: rows), "a")
        // Gone: the first waiting on a person, across every project in scope.
        XCTAssertEqual(TerminalsScope.session(selected: "gone", in: rows), "b")
        XCTAssertNil(TerminalsScope.session(selected: nil, in: []))
    }
}
