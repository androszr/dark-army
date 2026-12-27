import XCTest
@testable import BobPhone

/// The saved place's file discipline and rules over a temporary folder —
/// `docs/phone-contract.md`, *The phone comes back where you left it*.
@MainActor
final class PhonePlaceTests: XCTestCase {
    private let identity = String(repeating: "ab", count: 32)

    private func folder() -> URL {
        let dir = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString, isDirectory: true)
        try! FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }

    private func fixture() -> PhonePlace {
        PhonePlace(tab: "fleet", menuSection: "", push: "",
                   trail: [PhonePlace.Entry(kind: "agent", key: "s1",
                                            agentScreen: "Conversation",
                                            replyText: "half a reply")])
    }

    private func file(_ dir: URL) -> URL {
        dir.appendingPathComponent(PhonePlaceStore.fileName)
    }

    // --- the file ------------------------------------------------------------

    func testAFlushedPlaceRoundTripsThroughTheFile() {
        let dir = folder()
        let store = PhonePlaceStore(directory: dir)
        store.adopt(identity: identity)
        let saved = fixture()
        store.compose = { saved }
        store.flushNow()
        XCTAssertTrue(FileManager.default.fileExists(atPath: file(dir).path))

        let again = PhonePlaceStore(directory: dir)
        again.load()
        again.adopt(identity: identity)
        again.arm()
        let taken = again.take()
        XCTAssertEqual(taken?.tab, "fleet")
        XCTAssertEqual(taken?.pairing, identity)
        XCTAssertEqual(taken?.trail.first?.replyText, "half a reply")
        XCTAssertEqual(taken?.trail.first?.agentScreen, "Conversation")
        // Once per unlock.
        XCTAssertNil(again.take())
    }

    func testFlushWritesNothingWithoutACompose() {
        let dir = folder()
        let store = PhonePlaceStore(directory: dir)
        store.adopt(identity: identity)
        store.flushNow()
        XCTAssertFalse(FileManager.default.fileExists(atPath: file(dir).path))
    }

    func testFlushWritesNothingBeforeAPairingIsAdopted() {
        let dir = folder()
        let store = PhonePlaceStore(directory: dir)
        let saved = fixture()
        store.compose = { saved }
        store.flushNow()
        XCTAssertFalse(FileManager.default.fileExists(atPath: file(dir).path))
    }

    func testAdoptingAnotherPairingDeletesTheFile() {
        let dir = folder()
        let store = PhonePlaceStore(directory: dir)
        store.adopt(identity: identity)
        let saved = fixture()
        store.compose = { saved }
        store.flushNow()

        let again = PhonePlaceStore(directory: dir)
        again.load()
        again.adopt(identity: String(repeating: "cd", count: 32))
        XCTAssertFalse(FileManager.default.fileExists(atPath: file(dir).path))
        again.arm()
        XCTAssertNil(again.take())
    }

    func testForgetDeletesTheFileAndRefusesLaterWrites() {
        let dir = folder()
        let store = PhonePlaceStore(directory: dir)
        store.adopt(identity: identity)
        let saved = fixture()
        store.compose = { saved }
        store.flushNow()
        store.forget()
        XCTAssertFalse(FileManager.default.fileExists(atPath: file(dir).path))
        store.flushNow()
        XCTAssertFalse(FileManager.default.fileExists(atPath: file(dir).path))
        store.arm()
        XCTAssertNil(store.take())
    }

    func testAProtectedReadFailureIsRetriedAtTheNextLoad() {
        let dir = folder()
        let store = PhonePlaceStore(directory: dir)
        store.adopt(identity: identity)
        let saved = fixture()
        store.compose = { saved }
        store.flushNow()

        var locked = true
        let again = PhonePlaceStore(directory: dir, reader: { url in
            if locked { throw CocoaError(.fileReadNoPermission) }
            return try Data(contentsOf: url)
        })
        again.load()
        XCTAssertFalse(again.loaded)
        locked = false
        again.load()
        XCTAssertTrue(again.loaded)
        again.adopt(identity: identity)
        again.arm()
        XCTAssertEqual(again.take()?.tab, "fleet")
    }

    func testAnOlderFileMissingKeysDecodes() throws {
        let data = Data(#"{"version": 1, "pairing": "p", "tab": "board"}"#.utf8)
        let place = try JSONDecoder().decode(PhonePlace.self, from: data)
        XCTAssertEqual(place.tab, "board")
        XCTAssertEqual(place.push, "")
        XCTAssertEqual(place.trail, [])
        XCTAssertEqual(place.menuSection, "")
        XCTAssertEqual(place.magpieLink, "")
        XCTAssertEqual(place.menuHost, "")
    }

    /// The Menu's host rides a new key; an older build ignores it and still
    /// finds `tab`, `menuSection` and the typed link where it looks.
    func testTheMenusHostRoundTripsAndAnOlderBuildStillReadsTheRest() throws {
        let saved = PhonePlace(tab: "menu", menuSection: "plans", push: "profile",
                               trail: [], magpieLink: "https://example.com",
                               menuHost: "board")
        let data = try JSONEncoder().encode(saved)
        XCTAssertEqual(try JSONDecoder().decode(PhonePlace.self, from: data), saved)
        struct Older: Decodable { let tab, menuSection, push, magpieLink: String }
        let older = try JSONDecoder().decode(Older.self, from: data)
        XCTAssertEqual(older.tab, "menu")
        XCTAssertEqual(older.menuSection, "plans")
        XCTAssertEqual(older.push, "profile")
        XCTAssertEqual(older.magpieLink, "https://example.com")
    }

    func testANewerFileWithUnknownKeysDecodes() throws {
        let data = Data(#"""
        {"version": 9, "pairing": "p", "tab": "menu", "menuSection": "plans",
         "scroll": 120, "trail": [{"kind": "card", "key": "c1", "shape": 2,
         "cardDraft": {"title": "t", "for": "c1", "touched": true, "baseRevision": 4,
                       "colour": "red"}}]}
        """#.utf8)
        let place = try JSONDecoder().decode(PhonePlace.self, from: data)
        XCTAssertEqual(place.version, 9)
        XCTAssertEqual(place.menuSection, "plans")
        XCTAssertEqual(place.trail.first?.cardDraft?.title, "t")
        XCTAssertEqual(place.trail.first?.cardDraft?.baseRevision, 4)
        XCTAssertEqual(place.trail.first?.cardDraft?.draftFor, "c1")
        XCTAssertEqual(place.trail.first?.cardDraft?.touched, true)
    }

    /// A place saved by an older build on the Files page, which has no Menu
    /// row any more, still lands on it (now the Changes).
    func testASavedFilesPlaceFromAnOlderBuildLands() throws {
        try assertOlderPlaceLands("files")
    }

    /// A saved `scouting` is the Menu's ideas, not the buzz's reports.
    func testASavedScoutingPlaceFromAnOlderBuildLands() throws {
        try assertOlderPlaceLands("scouting")
    }

    private func assertOlderPlaceLands(_ section: String) throws {
        let data = Data("""
        {"version": 1, "pairing": "p", "tab": "menu", "menuSection": "\(section)"}
        """.utf8)
        let place = try JSONDecoder().decode(PhonePlace.self, from: data)
        let spot = PhoneLanding.place(
            tab: place.tab, section: place.menuSection, push: place.push,
            menuHost: place.menuHost,
            sections: Set(MenuSection.allCases.map(\.rawValue)))
        XCTAssertEqual(spot, PhoneLanding.Spot(tab: "dashboard", menu: true,
                                               section: section))
    }

    // --- the rules -----------------------------------------------------------

    private func entry(_ kind: String, _ key: String) -> PhonePlace.Entry {
        PhonePlace.Entry(kind: kind, key: key)
    }

    func testAnAgentGoneCutsTheTrailThere() {
        let trail = [entry("card", "c1"), entry("agent", "gone"), entry("card", "c2")]
        let cut = PhonePlaceRules.cut(trail, agents: ["s1"], cards: ["c1", "c2"])
        XCTAssertEqual(cut.kept.map(\.key), ["c1"])
        XCTAssertEqual(cut.dropped.first?.1, "agent gone")
        XCTAssertEqual(cut.dropped.count, 2)
    }

    func testADecisionRungStopsTheWalk() {
        let trail = [entry("decision", "d1"), entry("agent", "s1")]
        let cut = PhonePlaceRules.cut(trail, agents: ["s1"], cards: [])
        XCTAssertEqual(cut.kept, [])
        XCTAssertEqual(cut.dropped.first?.1, "kind not restorable")
    }

    func testTheTrailIsCappedAtThree() {
        let trail = [entry("agent", "s1"), entry("card", "c1"),
                     entry("agent", "s2"), entry("card", "c2")]
        let cut = PhonePlaceRules.cut(trail, agents: ["s1", "s2"], cards: ["c1", "c2"])
        XCTAssertEqual(cut.kept.count, 3)
        XCTAssertEqual(cut.dropped.first?.1, "trail depth")
    }

    func testCatchUpAllIsKeptAndAGroupIsNot() {
        XCTAssertEqual(PhonePlaceRules.cut([entry("catchUp", "all")], agents: [], cards: []).kept.count, 1)
        XCTAssertEqual(PhonePlaceRules.cut([entry("catchUp", "r1/r2")], agents: [], cards: []).kept.count, 0)
        XCTAssertEqual(PhonePlaceRules.cut([entry("card", "gone")], agents: [], cards: []).dropped.first?.1,
                       "card gone")
    }

    func testAnythingWaitingWinsOverThePlace() {
        for tab in [false, true] {
            for receipt in [false, true] {
                for composer in [false, true] {
                    XCTAssertEqual(PhonePlaceRules.wins(pendingTab: tab, pendingReceipt: receipt,
                                                        composerResume: composer),
                                   tab || receipt || composer)
                }
            }
        }
    }

    func testTheRawTerminalComesBackAsTheChat() {
        XCTAssertEqual(PhonePlaceRules.restoredScreen(AgentScreen.terminal.rawValue),
                       AgentScreen.conversation.rawValue)
        for screen in [AgentScreen.main, .conversation, .details] {
            XCTAssertEqual(PhonePlaceRules.restoredScreen(screen.rawValue), screen.rawValue)
        }
        XCTAssertEqual(PhonePlaceRules.restoredScreen("bogus"), AgentScreen.main.rawValue)
    }

    // --- precedence and displaced text --------------------------------------

    func testSetAsideKeepsTheTypedTextForOneLaterOpen() {
        let dir = folder()
        let store = PhonePlaceStore(directory: dir)
        store.adopt(identity: identity)
        let saved = fixture()
        store.compose = { saved }
        store.flushNow()
        store.arm()
        store.setAside()
        XCTAssertNil(store.take())
        let orphan = store.takeOrphanDraft(for: "agent/s1")
        XCTAssertEqual(orphan?.replyText, "half a reply")
        // The displaced rung's page is not carried: a later open is a fresh
        // open, which takes the agent's remembered page, else Main.
        XCTAssertEqual(orphan?.agentScreen, "")
        XCTAssertNil(store.takeOrphanDraft(for: "agent/s1"))
    }

    // --- the typed Magpie link ------------------------------------------------

    private let link = "https://x.example/typed"

    /// A store that typed `link` and flushed it, the way the app composes.
    private func storeWithATypedLink(_ dir: URL) -> PhonePlaceStore {
        let store = PhonePlaceStore(directory: dir)
        store.adopt(identity: identity)
        store.magpieLink = link
        let saved = fixture()
        store.compose = { [weak store] in
            var place = saved
            place.magpieLink = store?.magpieLink ?? ""
            return place
        }
        store.flushNow()
        return store
    }

    private func relaunched(_ dir: URL) -> PhonePlaceStore {
        let store = PhonePlaceStore(directory: dir)
        store.load()
        store.adopt(identity: identity)
        store.arm()
        return store
    }

    func testTheTypedLinkRoundTripsThroughTheFile() {
        let dir = folder()
        _ = storeWithATypedLink(dir)
        XCTAssertEqual(relaunched(dir).magpieLink, link)
    }

    /// Magpie's one field keeps a half-typed question in the same place.
    func testAHalfTypedQuestionIsKeptAcrossARestart() {
        let dir = folder()
        let store = storeWithATypedLink(dir)
        store.magpieLink = "what did we decide about the"
        store.flushNow()
        XCTAssertEqual(relaunched(dir).magpieLink, "what did we decide about the")
        struct Older: Decodable { let magpieLink: String }
        let saved = PhonePlace(tab: "menu", menuSection: "magpie", push: "", trail: [],
                               magpieLink: "why", menuHost: "")
        let older = try? JSONDecoder().decode(Older.self, from: JSONEncoder().encode(saved))
        XCTAssertEqual(older?.magpieLink, "why")
    }

    func testTheTypedLinkSurvivesSetAside() {
        let dir = folder()
        _ = storeWithATypedLink(dir)
        let again = relaunched(dir)
        again.setAside()
        XCTAssertNil(again.take())
        XCTAssertEqual(again.magpieLink, link)
    }

    func testForgetDropsTheTypedLink() {
        let dir = folder()
        let store = storeWithATypedLink(dir)
        store.forget()
        XCTAssertEqual(store.magpieLink, "")
        XCTAssertEqual(relaunched(dir).magpieLink, "")
    }

    func testAnotherPairingDropsTheTypedLink() {
        let other = String(repeating: "cd", count: 32)
        // Changed while the app is running.
        let live = storeWithATypedLink(folder())
        live.adopt(identity: other)
        XCTAssertEqual(live.magpieLink, "")
        // Read from a file another pairing saved.
        let dir = folder()
        _ = storeWithATypedLink(dir)
        let again = PhonePlaceStore(directory: dir)
        again.load()
        again.adopt(identity: other)
        XCTAssertEqual(again.magpieLink, "")
    }

    // --- the page each agent was left on ---------------------------------------

    func testAgentPagesAreRememberedPerSession() {
        let store = PhonePlaceStore(directory: folder())
        store.notePage("Conversation", session: "s1")
        store.notePage("Details", session: "s2")
        XCTAssertEqual(store.rememberedPage(session: "s1"), "Conversation")
        XCTAssertEqual(store.rememberedPage(session: "s2"), "Details")
        XCTAssertEqual(store.rememberedPage(session: "s3"), "")
        // The raw terminal is kept as the chat; Main forgets the agent.
        store.notePage("Terminal", session: "s2")
        XCTAssertEqual(store.rememberedPage(session: "s2"), "Conversation")
        store.notePage("Main", session: "s1")
        XCTAssertEqual(store.rememberedPage(session: "s1"), "")
    }

    func testAgentPagesAreNeverWrittenToTheFile() throws {
        let dir = folder()
        let store = PhonePlaceStore(directory: dir)
        store.adopt(identity: identity)
        store.notePage("Details", session: "only-in-memory")
        store.compose = { PhonePlace(tab: "fleet", menuSection: "", push: "", trail: []) }
        store.flushNow()
        let text = try String(contentsOf: file(dir), encoding: .utf8)
        XCTAssertFalse(text.contains("only-in-memory"))
        XCTAssertFalse(text.contains("Details"))
        let again = PhonePlaceStore(directory: dir)
        again.load()
        again.adopt(identity: identity)
        XCTAssertEqual(again.rememberedPage(session: "only-in-memory"), "")
    }

    func testForgetDropsAgentPages() {
        let store = PhonePlaceStore(directory: folder())
        store.adopt(identity: identity)
        store.notePage("Conversation", session: "s1")
        store.forget()
        XCTAssertEqual(store.rememberedPage(session: "s1"), "")
    }

    func testAPairingChangeDropsAgentPagesAndTheSamePairingKeepsThem() {
        let store = PhonePlaceStore(directory: folder())
        store.adopt(identity: identity)
        store.notePage("Conversation", session: "s1")
        store.adopt(identity: identity)
        XCTAssertEqual(store.rememberedPage(session: "s1"), "Conversation")
        store.adopt(identity: String(repeating: "cd", count: 32))
        XCTAssertEqual(store.rememberedPage(session: "s1"), "")
    }

    func testPruneKeepsOnlyListedSessions() {
        let store = PhonePlaceStore(directory: folder())
        store.notePage("Conversation", session: "s1")
        store.notePage("Details", session: "s2")
        store.prunePages(keeping: ["s1"])
        XCTAssertEqual(store.rememberedPage(session: "s1"), "Conversation")
        XCTAssertEqual(store.rememberedPage(session: "s2"), "")
    }

    func testATakenPlaceCarriesItsProfilePushOnce() {
        let dir = folder()
        let store = PhonePlaceStore(directory: dir)
        store.adopt(identity: identity)
        store.compose = { PhonePlace(tab: "board", push: "profile") }
        store.flushNow()
        store.arm()
        XCTAssertEqual(store.take()?.push, "profile")
        XCTAssertNil(store.take())
    }

    // --- the trail as data ---------------------------------------------------

    func testARestoredRungCarriesItsPageAndText() {
        let saved = PhonePlace.Entry(
            kind: "card", key: "c1",
            cardDraft: PhonePlace.CardDraft(title: "New title", draftFor: "c1",
                                            touched: true, baseRevision: 3, editing: true))
        let state = PhoneSheetEntryState(restoring: saved)
        let draft = state.cardDraft(for: "c1")
        // The status line is the Mac's words and never rides the place.
        XCTAssertEqual(draft.note, "")
        XCTAssertEqual(draft.draftTitle, "New title")
        XCTAssertEqual(draft.draftFor, "c1")
        XCTAssertTrue(draft.draftTouched)
        XCTAssertTrue(draft.editing)

        let agent = PhoneSheetEntryState(restoring: PhonePlace.Entry(
            kind: "agent", key: "s1", agentScreen: "Terminal", replyText: "hi"))
        XCTAssertEqual(agent.agentScreen, .conversation)
        XCTAssertEqual(agent.replyDraft(for: "s1").text, "hi")

        XCTAssertEqual(PhoneSheetEntryState().agentScreen, AgentScreen.defaultScreen)
    }

    private func finishedCard(_ id: String) throws -> BoardCard {
        try JSONDecoder().decode(BoardCard.self, from: Data(
            #"{"id":"\#(id)","title":"Done card","column_name":"done"}"#.utf8))
    }

    /// Words typed into *What should change?* come back after the sheet is
    /// closed, and after a restart through the saved place.
    func testTheChangeWordsOutliveTheSheetAndTheSavedPlace() throws {
        let id = "change-\(UUID().uuidString)"
        let sheet = PhoneSheet.card(try finishedCard(id))
        let router = PhoneSheetRouter()
        router.show(sheet)
        let held = try XCTUnwrap(router.topState?.cardDraft(for: id))
        held.changeColumn = "backlog"
        held.changeDraft = AnotherPass.Draft(text: "one line", over: "")
        let entry = try XCTUnwrap(router.topState?.placeEntry(for: sheet))
        let data = try JSONEncoder().encode(entry)
        let restored = PhoneSheetEntryState(restoring: try JSONDecoder().decode(
            PhonePlace.Entry.self, from: data)).cardDraft(for: id)
        XCTAssertEqual(restored.changeColumn, "backlog")
        XCTAssertEqual(restored.changeDraft, held.changeDraft)

        router.close()
        router.show(sheet)
        let again = try XCTUnwrap(router.topState?.cardDraft(for: id))
        XCTAssertFalse(again === held)
        XCTAssertEqual(again.changeColumn, "backlog")
        XCTAssertEqual(again.changeDraft?.text, "one line")
        router.close()
        _ = PhonePlaceStore.shared.takeChangeWords(card: id)
    }

    /// A card opened from a notification or Catch up keeps its words too, and
    /// a route that replaces the sheets does not lose them.
    func testEveryRungThatHoldsACardKeepsItsChangeWords() throws {
        let id = "change-\(UUID().uuidString)"
        let router = PhoneSheetRouter()
        router.show(.catchUp())
        let held = try XCTUnwrap(router.topState?.cardDraft(for: id))
        held.changeColumn = "backlog"
        held.changeDraft = AnotherPass.Draft(text: "one line", over: "")
        router.route(PendingReceipt(receiptId: "r", sequence: 1, generation: "g"))
        let again = try XCTUnwrap(router.topState?.cardDraft(for: id))
        XCTAssertEqual(again.changeDraft?.text, "one line")
        router.close()
        _ = PhonePlaceStore.shared.takeChangeWords(card: id)
    }

    func testAnotherPairingDropsParkedWordsAndTheSameOneKeepsThem() {
        let store = PhonePlaceStore(directory: FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString))
        let words = PhonePlace.CardDraft(changeText: "one line")
        store.adopt(identity: "mac-a")
        store.keepChangeWords(words, card: "c1", pairing: "mac-a")
        store.adopt(identity: "mac-a")
        XCTAssertNotNil(store.takeChangeWords(card: "c1"))
        store.keepChangeWords(words, card: "c1", pairing: "mac-a")
        store.adopt(identity: "mac-b")
        XCTAssertNil(store.takeChangeWords(card: "c1"))
        store.forget()
        store.keepChangeWords(words, card: "c1", pairing: "mac-b")
        XCTAssertNil(store.takeChangeWords(card: "c1"))
    }

    /// A box left open over a reopen that landed meanwhile closes; a refused
    /// one keeps its words.
    func testABoxLeftOpenIsSettledWhenTheCardScreenReturns() {
        let held = PhoneCardDraftState()
        held.changeColumn = "backlog"
        held.changeDraft = AnotherPass.Draft(text: "one line", over: "")
        held.changeDoneAt = 10
        held.settleChange(column: "done", stored: "", doneAt: 10)
        XCTAssertEqual(held.changeDraft?.text, "one line")
        held.settleChange(column: "backlog", stored: "one line", doneAt: 0)
        XCTAssertNil(held.changeColumn)
        XCTAssertNil(held.changeDraft)
    }

    /// Sent, closed, delivered to a run and finished again: the sentence is
    /// not offered a second time. An edit of waiting words stays.
    func testADeliveredSentenceDoesNotComeBackOnTheNextFinishedRound() {
        let held = PhoneCardDraftState()
        held.changeColumn = "backlog"
        held.changeDraft = AnotherPass.Draft(text: "one line", over: "")
        held.changeDoneAt = 10
        held.settleChange(column: "done", stored: "", doneAt: 20)
        XCTAssertNil(held.changeDraft)
        held.changeColumn = "backlog"
        held.changeDraft = AnotherPass.Draft(text: "typed", over: "waiting")
        held.settleChange(column: "backlog", stored: "waiting", doneAt: 0)
        XCTAssertEqual(held.changeDraft?.text, "typed")
    }

    /// The audit's case: a touched edit typed against revision 3, restored
    /// after the Mac moved the card to revision 7. The rung carries 3 — what
    /// `CardDetailView.shownRevision` quotes while touched — so Save is
    /// refused with the Mac's copy rather than overwriting revision 7.
    func testARestoredTouchedDraftKeepsTheRevisionItWasTypedAgainst() {
        let held = PhoneCardDraftState()
        held.draftTitle = "typed on 3"
        held.draftFor = "c1"
        held.draftTouched = true
        held.editRevision = 3
        held.note = "queued"
        let saved = PhonePlace.CardDraft(held: held)
        XCTAssertEqual(saved?.baseRevision, 3)
        XCTAssertEqual(saved?.title, "typed on 3")

        // Through the file and back, then onto a fresh rung.
        let data = try! JSONEncoder().encode(PhonePlace.Entry(kind: "card", key: "c1",
                                                               cardDraft: saved))
        let entry = try! JSONDecoder().decode(PhonePlace.Entry.self, from: data)
        let restored = PhoneSheetEntryState(restoring: entry).cardDraft(for: "c1")
        XCTAssertEqual(restored.editRevision, 3)
        XCTAssertTrue(restored.draftTouched)
        XCTAssertEqual(restored.draftTitle, "typed on 3")
        XCTAssertEqual(restored.note, "")
        XCTAssertFalse(String(data: data, encoding: .utf8)!.contains("queued"))
    }

    /// Touched text with no revision to guard it (an older file) is not
    /// restored: an unguarded Save could overwrite whatever the Mac holds.
    func testTouchedTextWithoutARevisionIsNotRestored() {
        let entry = PhonePlace.Entry(kind: "card", key: "c1", cardDraft: PhonePlace.CardDraft(
            title: "typed", draftFor: "c1", touched: true, messageText: "hello"))
        let restored = PhoneSheetEntryState(restoring: entry).cardDraft(for: "c1")
        XCTAssertFalse(restored.draftTouched)
        XCTAssertEqual(restored.draftTitle, "")
        XCTAssertNil(restored.editRevision)
        XCTAssertEqual(restored.messageText, "hello")

        // And a status note alone is nothing worth keeping.
        let held = PhoneCardDraftState()
        held.note = "refused"
        XCTAssertNil(PhonePlace.CardDraft(held: held))
    }

    /// An editor saved open with nothing typed comes back closed and
    /// untouched: reopened, its fresh seed would mark it edited and a Save
    /// could send the frame's cut-off preview over the full instructions.
    func testAnOpenEditorWithNothingTypedComesBackClosedAndUntouched() {
        let held = PhoneCardDraftState()
        held.editing = true
        let saved = PhonePlace.CardDraft(held: held)
        XCTAssertEqual(saved?.editing, true)
        XCTAssertNil(saved?.baseRevision)
        let restored = PhoneSheetEntryState(restoring: PhonePlace.Entry(
            kind: "card", key: "c1", cardDraft: saved)).cardDraft(for: "c1")
        XCTAssertFalse(restored.editing)
        XCTAssertFalse(restored.draftTouched)
        XCTAssertEqual(restored.draftFor, "")

        // Nor does an older file's touched text with no revision reopen it.
        let older = PhoneSheetEntryState(restoring: PhonePlace.Entry(
            kind: "card", key: "c2", cardDraft: PhonePlace.CardDraft(
                title: "typed", draftFor: "c2", touched: true, editing: true)))
            .cardDraft(for: "c2")
        XCTAssertFalse(older.editing)
        XCTAssertFalse(older.draftTouched)
    }
}
