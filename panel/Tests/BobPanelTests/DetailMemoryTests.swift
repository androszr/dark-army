import Combine
import XCTest
@testable import BobPanel

/// **Each agent's detail reopens where it was left.**
///
/// `plans/2026-12-06-remember-detail-tab.md`. The pure rules over the
/// remembered places (`DetailPlaces`), the holder the pane observes
/// (`DetailMemory`, built here with no window), and the agreement between
/// the tab chords, their hover text and the keys legend — in
/// `DetailTabTests`' shape.
@MainActor
final class DetailMemoryTests: XCTestCase {

    // MARK: the pure rules

    func testAnUnknownSessionIsFresh() {
        XCTAssertEqual(DetailPlaces.place([:], session: "a"), .fresh)
        XCTAssertEqual(DetailPlace.fresh.tab, DetailTab.defaultTab)
        XCTAssertEqual(DetailMemory().place(for: "never-seen"), .fresh)
    }

    func testAnEmptySessionIdStoresNothing() {
        let set = DetailPlaces.setting([:], session: "",
                                       to: DetailPlace(tab: .terminal))
        XCTAssertTrue(set.isEmpty)
        XCTAssertEqual(DetailPlaces.place(["": DetailPlace(tab: .terminal)], session: ""),
                       .fresh)
        let memory = DetailMemory()
        memory.setTab(.terminal, for: "")
        XCTAssertTrue(memory.places.isEmpty)
    }

    /// The success criterion: leave A on Terminal, look at B, come back to A.
    func testComingBackToAnAgentShowsTheTabItWasLeftOn() {
        let memory = DetailMemory()
        memory.setTab(.terminal, for: "a")
        XCTAssertEqual(memory.place(for: "b").tab, .summary)
        XCTAssertEqual(memory.place(for: "a").tab, .terminal)
    }

    func testASetTabIsReadBackForThatSessionAlone() {
        let places = DetailPlaces.setting([:], session: "a",
                                          to: DetailPlace(tab: .terminal))
        XCTAssertEqual(DetailPlaces.place(places, session: "a"),
                       DetailPlace(tab: .terminal))
        XCTAssertEqual(DetailPlaces.place(places, session: "b"), .fresh)
    }

    func testSettingBackToFreshRemovesTheEntry() {
        let memory = DetailMemory()
        memory.setTab(.terminal, for: "a")
        XCTAssertEqual(memory.places.count, 1)
        memory.setTab(.summary, for: "a")
        XCTAssertTrue(memory.places.isEmpty, "nothing to remember is not an entry")
        let places = DetailPlaces.setting(["a": DetailPlace(tab: .terminal)],
                                          session: "a", to: .fresh)
        XCTAssertNil(places["a"])
    }

    func testPrunedDropsExactlyTheIdsThePredicateRefuses() {
        let places: [String: DetailPlace] = [
            "a": DetailPlace(tab: .terminal),
            "b": DetailPlace(tab: .terminal),
            "c": DetailPlace(tab: .chat),
        ]
        let kept = DetailPlaces.pruned(places, keeping: { $0 != "b" })
        XCTAssertEqual(Set(kept.keys), ["a", "c"])
        XCTAssertEqual(kept["a"], places["a"])
        XCTAssertEqual(kept["c"], places["c"])
    }

    /// The prune runs on every snapshot: one that drops nothing, and a write
    /// that changes nothing, must publish nothing.
    func testAnUnchangedWritePublishesNothing() {
        let memory = DetailMemory()
        memory.setTab(.terminal, for: "a")
        var published = 0
        let watch = memory.objectWillChange.sink { _ in published += 1 }
        memory.prune(keeping: { _ in true })
        memory.setTab(.terminal, for: "a")
        memory.setTab(.summary, for: "never-seen")
        XCTAssertEqual(published, 0)
        memory.prune(keeping: { $0 != "a" })
        XCTAssertEqual(published, 1)
        XCTAssertTrue(memory.places.isEmpty)
        watch.cancel()
    }

    // MARK: with the pane's own rules

    /// A plain open — no Jump — keeps the remembered Terminal.
    func testARememberedTerminalIsKeptWithNoJump() {
        let memory = DetailMemory()
        memory.setTab(.terminal, for: "a")
        XCTAssertEqual(AgentDetailPane.landing(hosted: true, terminalAsked: false,
                                               current: memory.place(for: "a").tab),
                       .terminal)
        XCTAssertEqual(AgentDetailPane.landing(hosted: true, terminalAsked: false,
                                               current: memory.place(for: "b").tab),
                       .summary)
    }

    /// The state that would be *wrong*: the memory still says Terminal for a
    /// row that lost its hosted terminal, and what is drawn is Summary, with
    /// no stream attached.
    func testARowThatStoppedBeingHostedDrawsSummaryWhileTheMemorySaysTerminal() {
        let memory = DetailMemory()
        memory.setTab(.terminal, for: "a")
        let tab = memory.place(for: "a").tab
        XCTAssertEqual(tab, .terminal)
        XCTAssertEqual(DetailTab.pane(hosted: false, tab: tab, carded: false, readable: true),
                       .summary)
        XCTAssertFalse(DetailTab.terminalAttached(hosted: false, tab: tab))
    }

    // MARK: the chords, the tooltip and the legend agree

    func testTheChordsAreTheTabsInOrder() {
        XCTAssertEqual(TriageKeys.detailChords.map(\.word),
                       DetailTab.allCases.map { $0.title.lowercased() })
        XCTAssertEqual(TriageKeys.detailChords.map(\.intent),
                       DetailTab.allCases.map(AgentPaneBar.intent))
        XCTAssertEqual(DetailTab.allCases.map(AgentPaneBar.shortcut),
                       ["⌥⌘1", "⌥⌘2", "⌥⌘3", "⌥⌘4"])
        XCTAssertEqual(AgentTabs.hints([.terminal]), ["terminal": "Terminal — ⌥⌘4"])
        for tab in DetailTab.allCases {
            XCTAssertEqual(AgentPaneBar.tab(AgentPaneBar.intent(tab)), tab)
            XCTAssertTrue(TriageLegend.line.contains(
                "\(AgentPaneBar.shortcut(tab)) \(tab.title.lowercased())"), TriageLegend.line)
        }
    }

    /// ⌘ and ⌥ down, ⌃ and ⇧ up; key codes 18 to 21, nothing else.
    func testTheChordIsMatchedByKeyCodeWithCommandAndOptionAlone() {
        func chord(_ code: UInt16, command: Bool = true, option: Bool = true,
                   control: Bool = false, shift: Bool = false) -> TriageIntent? {
            TriageKeys.detailChord(keyCode: code, command: command, option: option,
                                   control: control, shift: shift)
        }
        XCTAssertEqual(chord(18), .showSummary)
        XCTAssertEqual(chord(19), .showCard)
        XCTAssertEqual(chord(20), .showChat)
        XCTAssertEqual(chord(21), .showTerminal)
        XCTAssertNil(chord(23))                       // ⌥⌘5
        XCTAssertNil(chord(18, option: false))        // ⌘1, the rail's
        XCTAssertNil(chord(18, command: false))       // ⌥1 composes
        XCTAssertNil(chord(18, control: true))        // ⌃⌥⌘1
        XCTAssertNil(chord(19, shift: true))          // ⇧⌥⌘2
    }
}
