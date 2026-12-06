import Combine
import XCTest
@testable import BobPanel

/// **Each agent's detail reopens where it was left.**
///
/// `plans/2026-12-06-remember-detail-tab.md`. The pure rules over the
/// remembered places (`DetailPlaces`), the holder the pane observes
/// (`DetailMemory`, built here with no window), and the agreement between
/// the two tab chords, the tab bar's tooltip and the keys legend — in
/// `DetailTabTests`' shape.
@MainActor
final class DetailMemoryTests: XCTestCase {

    // MARK: the pure rules

    func testAnUnknownSessionIsFresh() {
        XCTAssertEqual(DetailPlaces.place([:], session: "a"), .fresh)
        XCTAssertEqual(DetailPlace.fresh.tab, DetailTab.defaultTab)
        XCTAssertNil(DetailPlace.fresh.chat)
        XCTAssertEqual(DetailMemory().place(for: "never-seen"), .fresh)
    }

    func testAnEmptySessionIdStoresNothing() {
        let set = DetailPlaces.setting([:], session: "",
                                       to: DetailPlace(tab: .terminal, chat: nil))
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
        XCTAssertEqual(memory.place(for: "b").tab, .details)
        XCTAssertEqual(memory.place(for: "a").tab, .terminal)
    }

    func testASetTabIsReadBackForThatSessionAlone() {
        let places = DetailPlaces.setting([:], session: "a",
                                          to: DetailPlace(tab: .terminal, chat: false))
        XCTAssertEqual(DetailPlaces.place(places, session: "a"),
                       DetailPlace(tab: .terminal, chat: false))
        XCTAssertEqual(DetailPlaces.place(places, session: "b"), .fresh)
    }

    func testSettingBackToFreshRemovesTheEntry() {
        let memory = DetailMemory()
        memory.setTab(.terminal, for: "a")
        XCTAssertEqual(memory.places.count, 1)
        memory.setTab(.details, for: "a")
        XCTAssertTrue(memory.places.isEmpty, "nothing to remember is not an entry")
        let places = DetailPlaces.setting(["a": DetailPlace(tab: .terminal)],
                                          session: "a", to: .fresh)
        XCTAssertNil(places["a"])
    }

    /// `chat` is the view chosen by hand; `nil` follows the setting.
    func testFlippedOverEveryChatAndPreference() {
        let rows: [(chat: Bool?, preference: Bool, flipped: Bool)] = [
            (nil, true, false),
            (nil, false, false),
            (true, true, false),
            (true, false, true),
            (false, true, true),
            (false, false, false),
        ]
        for row in rows {
            let place = DetailPlace(tab: .terminal, chat: row.chat)
            XCTAssertEqual(place.flipped(preference: row.preference), row.flipped,
                           "chat \(String(describing: row.chat)), preference \(row.preference)")
        }
    }

    func testTheFlipRemembersTheViewChosenByHand() {
        let memory = DetailMemory()
        // The setting says chat; the flip shows the raw terminal.
        memory.toggleChat(for: "a", preference: true)
        XCTAssertEqual(memory.place(for: "a").chat, false)
        XCTAssertFalse(CommChat.showsChat(
            preference: true, phone: false,
            flipped: memory.place(for: "a").flipped(preference: true)))
        // Flipped again: the chat, chosen by hand this time.
        memory.toggleChat(for: "a", preference: true)
        XCTAssertEqual(memory.place(for: "a").chat, true)
        XCTAssertEqual(memory.place(for: "b"), .fresh)
    }

    /// A session left on the raw terminal stays raw when the setting moves.
    func testAHandChosenRawViewStaysRawWhenThePreferenceChanges() {
        let memory = DetailMemory()
        memory.toggleChat(for: "a", preference: true)       // chat → raw by hand
        let place = memory.place(for: "a")
        for preference in [true, false] {
            XCTAssertFalse(CommChat.showsChat(preference: preference, phone: false,
                                              flipped: place.flipped(preference: preference)),
                           "preference \(preference)")
        }
    }

    func testPrunedDropsExactlyTheIdsThePredicateRefuses() {
        let places: [String: DetailPlace] = [
            "a": DetailPlace(tab: .terminal),
            "b": DetailPlace(tab: .terminal, chat: false),
            "c": DetailPlace(tab: .details, chat: true),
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
        memory.setTab(.details, for: "never-seen")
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
                       .details)
    }

    /// The state that would be *wrong*: the memory still says Terminal for a
    /// row that lost its hosted terminal, and what is drawn is Details, with
    /// no stream attached.
    func testARowThatStoppedBeingHostedDrawsDetailsWhileTheMemorySaysTerminal() {
        let memory = DetailMemory()
        memory.setTab(.terminal, for: "a")
        let tab = memory.place(for: "a").tab
        XCTAssertEqual(tab, .terminal)
        XCTAssertEqual(DetailTab.pane(hosted: false, tab: tab), .details)
        XCTAssertFalse(DetailTab.terminalAttached(hosted: false, tab: tab))
    }

    // MARK: the chords, the tooltip and the legend agree

    func testTheChordWordsAreTheTabBarsLabels() {
        XCTAssertEqual(TriageKeys.detailChords.map(\.word),
                       DetailTab.allCases.map { DetailTabBar.label($0).lowercased() })
        XCTAssertEqual(TriageKeys.detailChords.map(\.intent), [.showSummary, .showCard, .showTerminal])
    }

    func testTheTooltipNamesTheTabAndItsKey() {
        XCTAssertEqual(DetailTabBar.shortcut(.details), "⌥⌘1")
        XCTAssertEqual(DetailTabBar.shortcut(.card), "⌥⌘2")
        XCTAssertEqual(DetailTabBar.shortcut(.terminal), "⌥⌘3")
        for item in DetailTab.allCases {
            let tip = DetailTabBar.tooltip(item)
            XCTAssertTrue(tip.contains(DetailTabBar.label(item)), tip)
            XCTAssertTrue(tip.contains(DetailTabBar.shortcut(item)), tip)
        }
    }

    func testTheLegendListsBothChords() {
        let line = TriageLegend.line
        XCTAssertTrue(line.contains("⌥⌘1 summary"), line)
        XCTAssertTrue(line.contains("⌥⌘2 card"), line)
        XCTAssertTrue(line.contains("⌥⌘3 terminal"), line)
    }

    /// ⌘ and ⌥ down, ⌃ and ⇧ up; key codes 18, 19 and 20, nothing else.
    func testTheChordIsMatchedByKeyCodeWithCommandAndOptionAlone() {
        func chord(_ code: UInt16, command: Bool = true, option: Bool = true,
                   control: Bool = false, shift: Bool = false) -> TriageIntent? {
            TriageKeys.detailChord(keyCode: code, command: command, option: option,
                                   control: control, shift: shift)
        }
        XCTAssertEqual(chord(18), .showSummary)
        XCTAssertEqual(chord(19), .showCard)
        XCTAssertEqual(chord(20), .showTerminal)
        XCTAssertNil(chord(21))                       // ⌥⌘4
        XCTAssertNil(chord(18, option: false))        // ⌘1, the rail's
        XCTAssertNil(chord(18, command: false))       // ⌥1 composes
        XCTAssertNil(chord(18, control: true))        // ⌃⌥⌘1
        XCTAssertNil(chord(19, shift: true))          // ⇧⌥⌘2
    }
}
