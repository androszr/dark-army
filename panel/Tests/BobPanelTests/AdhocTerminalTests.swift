import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// + TERMINAL's three pure rules, driven with no window.
///
/// The point of `AdhocSpawn` is that the decision to draw the button is a
/// table rather than a `body`, so every way it can be absent is a case here.
final class AdhocTerminalTests: XCTestCase {

    private func project(_ root: String, _ label: String) -> EnrolledProject {
        EnrolledProject(root: root, label: label)
    }

    private var enrolledTwo: [EnrolledProject] {
        [project("/a/bob", "bob"), project("/a/other", "other")]
    }

    // MARK: - shouldOffer

    func testEverythingPresentOffersTheButton() {
        XCTAssertTrue(AdhocSpawn.shouldOffer(
            dispatchEnabled: true, enrollmentAvailable: true,
            enrolled: enrolledTwo, tools: ["claude", "codex"]))
    }

    func testLauncherSwitchedOffDrawsNothing() {
        XCTAssertFalse(AdhocSpawn.shouldOffer(
            dispatchEnabled: false, enrollmentAvailable: true,
            enrolled: enrolledTwo, tools: ["claude"]))
    }

    /// "The daemon did not say" and "nothing is enrolled" stay different
    /// answers — `Enrollment.available` is a stated field, and the button
    /// must not appear against a daemon that publishes no ledger at all.
    func testAnUnstatedEnrolmentLedgerDrawsNothing() {
        XCTAssertFalse(AdhocSpawn.shouldOffer(
            dispatchEnabled: true, enrollmentAvailable: false,
            enrolled: enrolledTwo, tools: ["claude"]))
    }

    func testNoEnrolledFolderDrawsNothing() {
        XCTAssertFalse(AdhocSpawn.shouldOffer(
            dispatchEnabled: true, enrollmentAvailable: true,
            enrolled: [], tools: ["claude"]))
    }

    func testNoLaunchableAssistantDrawsNothing() {
        XCTAssertFalse(AdhocSpawn.shouldOffer(
            dispatchEnabled: true, enrollmentAvailable: true,
            enrolled: enrolledTwo, tools: []))
    }

    // MARK: - candidates

    func testCandidatesKeepTheLedgersOwnOrder() {
        let out = AdhocSpawn.candidates(enrolledTwo)
        XCTAssertEqual(out.map(\.root), ["/a/bob", "/a/other"])
        XCTAssertEqual(out.map(\.label), ["bob", "other"])
    }

    func testCandidatesOfNothingIsNothing() {
        XCTAssertTrue(AdhocSpawn.candidates([]).isEmpty)
    }

    // MARK: - canStart

    func testStartNeedsBothAFolderAndAnAssistant() {
        XCTAssertTrue(AdhocSpawn.canStart(root: "/a/bob", tool: "claude"))
        XCTAssertFalse(AdhocSpawn.canStart(root: "", tool: "claude"))
        XCTAssertFalse(AdhocSpawn.canStart(root: "/a/bob", tool: ""))
        XCTAssertFalse(AdhocSpawn.canStart(root: "", tool: ""))
    }

    // MARK: - the new terminal's tab

    private func entry(_ id: String, _ project: String) -> TerminalTabs.Entry {
        TerminalTabs.Entry(sessionId: id, project: project, cardTitle: "", nickname: id,
                           bucket: "running", startedAt: 1)
    }

    func testTheFirstNewTerminalOfTheProjectIsTheOneAskedFor() {
        let asked = AdhocArrival(project: "bob", known: ["old"])
        XCTAssertNil(asked.arrived(in: [entry("old", "bob"), entry("x", "other")]))
        XCTAssertEqual(asked.arrived(in: [entry("old", "bob"), entry("new", "bob")]), "new")
        XCTAssertEqual(AdhocArrival.project(root: "/a/bob", roots: ["bob-2": "/a/bob"],
                                            enrolled: enrolledTwo), "bob-2")
        XCTAssertEqual(AdhocArrival.project(root: "/a/other", roots: [:],
                                            enrolled: enrolledTwo), "other")
    }

    private final class Shown: ObservableObject {
        @Published var entries: [TerminalTabs.Entry] = []
        @Published var session: String?
        @Published var git = true
        @Published var arrival: AdhocArrival?
    }

    private struct Host: View {
        @ObservedObject var shown: Shown
        let client = DaemonClient()
        var body: some View {
            TerminalsPane(entries: shown.entries, session: $shown.session, showGit: $shown.git,
                          missionShown: false, tabDesk: TerminalTabDesk(),
                          tabItem: { TerminalTabItem(id: $0.sessionId, slug: "vex",
                                                     face: .working, mark: .working,
                                                     label: $0.nickname, who: $0.nickname,
                                                     spoken: $0.nickname) },
                          arrival: $shown.arrival, gitRoots: [:], client: client,
                          mission: { EmptyView() }) { Text($0) }
        }
    }

    /// Its tab is shown when its row comes, and not where another tab was
    /// chosen meanwhile (a choice clears `arrival`).
    @MainActor
    func testTheNewTabIsShownWhenItArrives() {
        _ = NSApplication.shared
        for chosen in [false, true] {
            let shown = Shown()
            shown.entries = [entry("a", "bob")]
            shown.session = "a"
            shown.arrival = chosen ? nil : AdhocArrival(project: "bob", known: ["a"])
            let window = DemoWindow(size: NSSize(width: 700, height: 300)) { Host(shown: shown) }
            defer { window.close() }
            window.settle(0.3)
            shown.entries.append(entry("b", "bob"))
            window.settle(0.3)
            XCTAssertEqual(shown.session, chosen ? "a" : "b")
            XCTAssertEqual(shown.git, chosen, "a new terminal ends the look at git")
            XCTAssertNil(shown.arrival)
        }
    }
}
