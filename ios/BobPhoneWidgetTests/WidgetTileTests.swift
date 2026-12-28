import SwiftUI
import XCTest

/// The home-screen tile and the Lock Screen circle, tested for the first
/// time.
///
/// `host/tests/test_phone_widget.py` asserts that `TickRing.spoken(` is
/// *called*, that `rotationHours = 12`, and the hero's literals. None of
/// that reaches the arithmetic: the `max` clamps, the three-way centre, the double-modulus that keeps a
/// pre-1970 bucket in range, or the deliberate exclusion of `faces` from
/// `figures`.
///
/// No `import BobPhone` and no `@testable`: the widget's five sources are
/// compiled into this bundle, so its types are internal to this module.
/// The trade-off is stated in the plan — these exercise a second compilation
/// of those sources rather than the shipped appex binary; the appex is still
/// linked in the same run, because the app target depends on it.
///
/// Seam: plain values and `JSONDecoder` over string literals. Nothing here
/// reads or writes the note on disk — that touches a real App Group
/// container; only the `Codable` half is exercised.
///
/// One consequence to keep in mind before adding a case here: `Bundle.main`
/// in the shipped appex *is* the appex, but this bundle is hosted by
/// `BobPhone.app`, so here it is the **app**. A portrait- or brand-loading
/// test added to this target would therefore read the app's resources and
/// pass even if that resource had fallen out of the appex's own copy phase.
/// Keep such a test in `host/tests/test_portrait_tree.py`, where it can see
/// both trees.
@MainActor
final class WidgetTileTests: XCTestCase {

    // MARK: - the centre

    func testAnIdleCentreDrawsNoFigureAndSaysIdle() {
        let centre = TickRing.centre(needsYou: 0, working: 0, stale: false)
        XCTAssertEqual(centre.text, "")
        XCTAssertEqual(centre.caption, "IDLE")
        XCTAssertFalse(centre.waiting)
    }

    func testSomebodyWaitingOutranksWork() {
        let centre = TickRing.centre(needsYou: 2, working: 3, stale: false)
        XCTAssertEqual(centre.text, "2")
        XCTAssertEqual(centre.caption, "NEEDS")
        XCTAssertTrue(centre.waiting)
    }

    func testWorkAloneCountsTheWorkers() {
        let centre = TickRing.centre(needsYou: 0, working: 3, stale: false)
        XCTAssertEqual(centre.text, "3")
        XCTAssertEqual(centre.caption, "WORK")
        XCTAssertFalse(centre.waiting)
    }

    func testStaleAppendsOneQuestionMarkToTheCaptionAndNothingElse() {
        for (needs, work) in [(0, 0), (2, 3), (0, 3)] {
            let fresh = TickRing.centre(needsYou: needs, working: work,
                                        stale: false)
            let stale = TickRing.centre(needsYou: needs, working: work,
                                        stale: true)
            XCTAssertEqual(stale.caption, fresh.caption + "?")
            XCTAssertEqual(stale.text, fresh.text)
            XCTAssertEqual(stale.waiting, fresh.waiting)
        }
    }

    // MARK: - what VoiceOver reads

    func testTheSpokenSentenceCoversTheThreeStatesAndTheStaleTail() {
        XCTAssertEqual(TickRing.spoken(needsYou: 0, working: 0, stale: false),
                       "no agents running")
        XCTAssertEqual(TickRing.spoken(needsYou: 2, working: 3, stale: false),
                       "2 need you, 3 working")
        XCTAssertEqual(TickRing.spoken(needsYou: 0, working: 3, stale: false),
                       "nobody needs you, 3 working")

        let stale = TickRing.spoken(needsYou: 2, working: 3, stale: true)
        XCTAssertTrue(stale.hasPrefix("2 need you, 3 working"), stale)
        XCTAssertTrue(stale.hasSuffix("a while ago"), stale)
    }

    // MARK: - whose face this hour wears

    func testTheHourIsEpochBucketsAndNotACalendarValue() {
        // No calendar, no time zone, no locale: a local hour repeats once a
        // year at the DST fallback, which is a tile that visibly goes
        // backwards.
        XCTAssertEqual(FaceRotation.hour(Date(timeIntervalSince1970: 7_200)), 2)
        let now = Date(timeIntervalSince1970: 1_700_000_000)
        XCTAssertEqual(FaceRotation.hour(now.addingTimeInterval(3_600))
                       - FaceRotation.hour(now), 1)
    }

    private func faces(_ count: Int) -> [FleetSummary.Face] {
        (0..<count).map { FleetSummary.Face(slug: "slug\($0)", name: "n\($0)") }
    }

    func testAnEmptyRosterDrawsNoFace() {
        XCTAssertNil(FaceRotation.face([], at: Date()))
    }

    func testTheFaceIsTheHourModuloTheRoster() throws {
        let roster = faces(3)
        let date = Date(timeIntervalSince1970: 7_200)   // hour 2
        XCTAssertEqual(FaceRotation.face(roster, at: date)?.slug, "slug2")
        let next = Date(timeIntervalSince1970: 7_200 + 3_600)   // hour 3
        XCTAssertEqual(FaceRotation.face(roster, at: next)?.slug, "slug0")
    }

    func testAPre1970DateStillGetsAFace() {
        // The whole reason for `((h % n) + n) % n`: a negative bucket would
        // index out of range and trap.
        let roster = faces(3)
        let ancient = Date(timeIntervalSince1970: -7_200)
        XCTAssertNotNil(FaceRotation.face(roster, at: ancient))
    }

    // MARK: - the hero's words (UI audit B3: the slogan went)

    func testTheHeroSaysWhatTheTopAskWants() {
        func line(_ kind: String, _ tool: String = "") -> String {
            NeedsYouAttributes.ContentState(kind: kind, toolClass: tool).askLine
        }
        XCTAssertEqual(line("permission", "bash"), "wants to run a command")
        XCTAssertEqual(line("permission", "edit"), "wants to edit a file")
        XCTAssertEqual(line("permission", "write"), "wants to write a file")
        XCTAssertEqual(line("permission", "web"), "wants to use the web")
        XCTAssertEqual(line("permission", "mcp"), "wants to use a connected tool")
        XCTAssertEqual(line("permission", "other"), "wants to use a tool")
        // An older Mac (no class) or a word this build does not know.
        XCTAssertEqual(line("permission"), "wants permission")
        XCTAssertEqual(line("permission", "rm -rf /"), "wants permission")
        XCTAssertEqual(line("question"), "has a question")
        XCTAssertEqual(line("attention"), "needs you")
    }

    func testWithNobodyWaitingTheHeroCountsTheWorkers() throws {
        let idle = try summary(#"{"needsYou":0,"working":3,"todo":418}"#)
        XCTAssertFalse(idle.heroIsNeedsYou)
        XCTAssertEqual(idle.heroLine, "3 working")
        let busy = try summary(#"{"needsYou":2,"working":3,"todo":418}"#)
        XCTAssertTrue(busy.heroIsNeedsYou)
        XCTAssertEqual(busy.heroLine, "2 need you")
    }

    func testTheLargeTileNamesAnEmptyFleetInWords() throws {
        let empty = try summary(#"{"needsYou":0,"working":0,"todo":4}"#)
        XCTAssertEqual(empty.largeHead, "Nobody is working")
        XCTAssertEqual(try summary(#"{"needsYou":0,"working":3}"#).largeHead, "3 working")
        XCTAssertEqual(try summary(#"{"needsYou":2,"working":0}"#).largeHead, "2 need you")
    }

    func testTheTopItemCarriesTheWaiterAndAnOlderNoteHasNone() throws {
        let note = try summary("""
        {"needsYou":1,"top":{"kind":"permission","session_id":"s1","request_id":"r1",\
        "name":"Cipher","slug":"cipher","tool_class":"bash"}}
        """)
        XCTAssertEqual(note.top?.name, "Cipher")
        XCTAssertEqual(note.top?.slug, "cipher")
        XCTAssertEqual(note.top?.toolClass, "bash")
        let old = try summary(#"{"needsYou":1,"top":{"kind":"permission","session_id":"s1"}}"#)
        XCTAssertEqual(old.top?.name, "")
        XCTAssertEqual(old.top?.toolClass, "")
    }

    // MARK: - the note the app leaves for the tile

    private func summary(_ json: String) throws -> FleetSummary {
        try JSONDecoder().decode(FleetSummary.self, from: Data(json.utf8))
    }

    func testANoteFromAnOlderAppKeepsTheDefaultDimAfter() throws {
        // Six hundred, not "open Dark Army": a summary written before `dimAfter`
        // existed must still draw.
        let note = try summary("{}")
        XCTAssertEqual(note.dimAfter, 600)
        XCTAssertEqual(note.needsYou, 0)
        XCTAssertEqual(note.working, 0)
        XCTAssertEqual(note.todo, 0)
        XCTAssertTrue(note.bars.isEmpty)
        XCTAssertTrue(note.faces.isEmpty)
    }

    func testAStatedDimAfterWins() throws {
        XCTAssertEqual(try summary(#"{"dimAfter": 900}"#).dimAfter, 900)
    }

    func testAnUnknownExtraKeyStillDecodes() throws {
        let note = try summary(#"{"needsYou": 2, "somethingNew": "later"}"#)
        XCTAssertEqual(note.needsYou, 2)
    }

    func testAFaceFromNothingStandsBy() throws {
        let face = try JSONDecoder().decode(FleetSummary.Face.self,
                                            from: Data("{}".utf8))
        XCTAssertEqual(face.rule, "sleep")
        XCTAssertEqual(face.slug, "")
    }

    func testASummaryRoundTripsThroughItsOwnEncoder() throws {
        let note = FleetSummary(
            needsYou: 2, working: 3, todo: 4, generatedAt: 1_700_000_000,
            dimAfter: 900,
            bars: [FleetSummary.Bar(provider: "claude", label: "week",
                                    percent: 41, stale: false)],
            faces: [FleetSummary.Face(slug: "cipher", name: "Cipher",
                                      doing: "working", rule: "work")])
        let data = try JSONEncoder().encode(note)
        XCTAssertEqual(try JSONDecoder().decode(FleetSummary.self, from: data),
                       note)
    }

    // MARK: - what "the numbers changed" means

    func testFiguresExcludesTheRoster() {
        // Deliberate, and must stay so: a roster flaps at turn cadence, and a
        // `faces` term here would spend a reload every poll while the numbers
        // a person acts on never moved.
        let one = FleetSummary(
            needsYou: 1, working: 2, todo: 3,
            faces: [FleetSummary.Face(slug: "cipher")])
        let two = FleetSummary(
            needsYou: 1, working: 2, todo: 3,
            faces: [FleetSummary.Face(slug: "vex")])
        XCTAssertNotEqual(one, two)
        XCTAssertEqual(one.figures.0, two.figures.0)
        XCTAssertEqual(one.figures.1, two.figures.1)
        XCTAssertEqual(one.figures.2, two.figures.2)
        XCTAssertEqual(one.figures.3, two.figures.3)
    }

    func testAChangedCountIsAChangedFigure() {
        let one = FleetSummary(needsYou: 1, working: 2, todo: 3)
        let two = FleetSummary(needsYou: 9, working: 2, todo: 3)
        XCTAssertNotEqual(one.figures.0, two.figures.0)
    }

    // MARK: - the dashboard blocks: live fleet and pipeline

    func testAnOlderNoteDecodesWithNoFleetAndNoStages() throws {
        let note = try JSONDecoder().decode(
            FleetSummary.self, from: Data(#"{"needsYou":1,"working":2,"todo":3}"#.utf8))
        XCTAssertTrue(note.fleet.isEmpty)
        XCTAssertTrue(note.stages.isEmpty)
        XCTAssertNil(note.toReview)
        XCTAssertTrue(note.nextUp.isEmpty)
        let junk = try summary("""
        {"toReview":"x","nextUp":"y","fleet":[{"project":7}],\
        "bars":[{"provider":"claude","label":"7d","percent":12,"account":3}]}
        """)
        XCTAssertNil(junk.toReview)
        XCTAssertTrue(junk.nextUp.isEmpty)
        XCTAssertEqual(junk.fleet.first?.project, "")
        XCTAssertEqual(junk.bars.first?.account, "")
        XCTAssertEqual(junk.bars.first?.window, "the week")
    }

    func testAStageMissingKeysStillDecodes() throws {
        let note = try JSONDecoder().decode(
            FleetSummary.self,
            from: Data(#"{"stages":[{"column":"done","count":3}]}"#.utf8))
        XCTAssertEqual(note.stages, [FleetSummary.Stage(column: "done", count: 3)])
    }

    // MARK: - the new note keys and the tiles

    func testAnOlderNoteHasNoWaitStartAndNoChiefCount() throws {
        let old = try summary(#"{"needsYou":1,"top":{"kind":"permission","session_id":"s1"}}"#)
        XCTAssertEqual(old.top?.since, 0)
        XCTAssertNil(old.chiefWaiting)
        let junk = try summary(#"{"chiefWaiting":"x","top":{"since":"y"}}"#)
        XCTAssertNil(junk.chiefWaiting)
        XCTAssertEqual(junk.top?.since, 0)
        let new = try summary(#"{"chiefWaiting":3,"top":{"since":1700000000}}"#)
        XCTAssertEqual(new.chiefWaiting, 3)
        XCTAssertEqual(new.top?.since, 1_700_000_000)
    }

    func testTheTilesWords() {
        XCTAssertEqual(FleetSummary(needsYou: 3).oldLine, "3 needed you")
        XCTAssertEqual(FleetSummary(working: 4).oldLine, "4 were working")
        XCTAssertEqual(FleetSummary(working: 1).oldLine, "1 was working")
        XCTAssertEqual(FleetSummary(needsYou: 3).moreWaiting, "2 more wait")
        XCTAssertEqual(FleetSummary(needsYou: 2).moreWaiting, "1 more waits")
        XCTAssertEqual(FleetSummary(needsYou: 1).moreWaiting, "")
        XCTAssertNil(ChiefTalkWidget.waitingLine(nil))
        XCTAssertEqual(ChiefTalkWidget.waitingLine(0), "No questions wait")
        XCTAssertEqual(ChiefTalkWidget.waitingLine(1), "1 question waits")
        XCTAssertEqual(ChiefTalkWidget.waitingLine(3), "3 questions wait")
    }

    /// A review run no session is bound to has no cast face: the small tile
    /// never puts another agent's face beside "<project> asks".
    func testAWaiterWithNoFaceNeverWearsAnotherAgents() {
        let worker = FleetSummary.Face(slug: "vex", name: "Vex", rule: "work")
        var note = FleetSummary(needsYou: 1, working: 1, faces: [worker])
        note.top = FleetSummary.Top(kind: "review", name: "dark-army")
        XCTAssertEqual(note.leadingFace?.slug, "")
        XCTAssertEqual(note.leadingFace?.rule, "alert")
        note.top = FleetSummary.Top(kind: "permission", name: "Ledger", slug: "ledger")
        XCTAssertEqual(note.leadingFace?.slug, "ledger")
        // An older note names no waiter, and a quiet one has none.
        note.top = nil
        XCTAssertEqual(note.leadingFace, worker)
        XCTAssertEqual(FleetSummary(working: 1, faces: [worker]).leadingFace, worker)
    }

    func testTheChiefsTileTurnsOldAtTheNotesOwnTime() {
        var note = FleetSummary(generatedAt: 1_000, dimAfter: 900)
        note.chiefWaiting = 3
        let fresh = ChiefTalkWidget.entries(note: note, now: Date(timeIntervalSince1970: 1_100))
        XCTAssertEqual(fresh.map(\.old), [false, true])
        XCTAssertEqual(fresh.last?.date, Date(timeIntervalSince1970: 1_900))
        let late = ChiefTalkWidget.entries(note: note, now: Date(timeIntervalSince1970: 5_000))
        XCTAssertEqual(late.map(\.old), [true])
        XCTAssertEqual(ChiefTalkWidget.entries(note: nil, now: Date()).map(\.waiting), [nil])
    }

    /// A tile is dark in both looks: every pixel on a light iPhone is the
    /// pixel on a dark one. The Lock Screen circle and wide tile are left
    /// out, because iOS tints those itself.
    func testEveryTileDrawsTheSameOnALightAndADarkIPhone() throws {
        let now = Date().timeIntervalSince1970
        var asking = FleetSummary(needsYou: 3, working: 4, generatedAt: now, faces: faces(4))
        asking.top = FleetSummary.Top(kind: "permission", sessionId: "s1", requestId: "r1",
                                      name: "Ledger", slug: "ledger", toolClass: "bash",
                                      since: now - 120)
        let quiet = FleetSummary(working: 4, generatedAt: now,
                                 bars: [FleetSummary.Bar(provider: "claude", label: "5h",
                                                         percent: 34, stale: false)],
                                 faces: faces(4))
        var old = asking
        old.generatedAt = now - 7200
        let small = CGSize(width: 170, height: 170)
        let medium = CGSize(width: 364, height: 170)
        let large = CGSize(width: 364, height: 382)
        let tiles: [(String, AnyView, CGSize)] = [
            ("small asking", AnyView(SmallFleetView(summary: asking, stale: false)), small),
            ("medium asking", AnyView(MediumFleetView(summary: asking, stale: false,
                                                      face: asking.faces.first)), medium),
            ("large asking", AnyView(LargeFleetView(summary: asking, stale: false)), large),
            ("small quiet", AnyView(SmallFleetView(summary: quiet, stale: false)), small),
            ("medium quiet", AnyView(MediumFleetView(summary: quiet, stale: false,
                                                     face: quiet.faces.first)), medium),
            ("large quiet", AnyView(LargeFleetView(summary: quiet, stale: false)), large),
            ("old numbers", AnyView(MediumFleetView(summary: old, stale: true, face: nil)), medium),
            ("not connected", AnyView(NotConnectedView()), medium),
            ("chief", AnyView(ChiefTalkWidget.Face(waiting: 3)), small),
        ]
        let framed = tiles.map { name, tile, size in
            (name, AnyView(tile.padding(14).frame(width: size.width, height: size.height)
                .background(WidgetTheme.bg)), size)
        }
        try TileLooks.assertSame(framed, contrasts: [false, true])
    }

    /// The words of a tile read on the tile's ground, which never turns light.
    func testEveryTextRoleReadsOnTheTile() throws {
        let light = UITraitCollection(userInterfaceStyle: .light)
        for (ink, name) in [(WidgetTheme.text, "text"), (WidgetTheme.muted, "muted"),
                            (WidgetTheme.accent, "accent"), (WidgetTheme.attention, "attention"),
                            (WidgetTheme.danger, "danger"), (WidgetTheme.needsYou, "needsYou")] {
            for (ground, groundName) in [(WidgetTheme.bg, "bg"), (WidgetTheme.raised, "raised")] {
                XCTAssertGreaterThanOrEqual(TileLooks.contrast(ink, ground, light), 4.5,
                                            "\(name) on \(groundName)")
            }
        }
        XCTAssertGreaterThanOrEqual(
            TileLooks.contrast(WidgetTheme.accentInk, WidgetTheme.accent, light), 4.5)
    }

    /// Every tile in every state lays out inside its width and height, on the
    /// widest, the SE and the zoomed SE phones. Sizes are the whole tile; the
    /// content is inset as the pictures inset it.
    func testEveryTileLaysOut() {
        let now = Date().timeIntervalSince1970
        let sizes: [(small: CGSize, medium: CGSize, large: CGSize)] = [
            (CGSize(width: 170, height: 170), CGSize(width: 364, height: 170),
             CGSize(width: 364, height: 382)),
            (CGSize(width: 148, height: 148), CGSize(width: 321, height: 148),
             CGSize(width: 321, height: 324)),
            (CGSize(width: 141, height: 141), CGSize(width: 292, height: 141),
             CGSize(width: 292, height: 311)),
        ]
        for (name, note, stale) in states(now) {
            for size in sizes {
                var tiles: [(String, AnyView, CGSize)] = []
                if let note {
                    tiles = [
                        ("small", AnyView(SmallFleetView(summary: note, stale: stale)), size.small),
                        ("medium", AnyView(MediumFleetView(summary: note, stale: stale,
                                                          face: note.faces.first)), size.medium),
                        ("large", AnyView(LargeFleetView(summary: note, stale: stale)), size.large),
                    ]
                } else {
                    tiles = [("small", AnyView(NotConnectedView()), size.small),
                             ("medium", AnyView(NotConnectedView()), size.medium),
                             ("large", AnyView(NotConnectedView()), size.large)]
                }
                for (family, tile, box) in tiles {
                    assertFits(tile.padding(14), box, "\(name) \(family) \(box.width)")
                }
            }
            if let note {
                assertFits(AnyView(WideFleetView(summary: note, stale: stale)).padding(0),
                           CGSize(width: 153, height: 68), "\(name) wide")
                assertFits(AnyView(CircularFleetView(summary: note, stale: stale)).padding(0),
                           CGSize(width: 68, height: 68), "\(name) circle")
            }
        }
    }

    private func assertFits(_ view: some View, _ box: CGSize, _ name: String) {
        let fit = UIHostingController(rootView: view).sizeThatFits(in: box)
        XCTAssertLessThanOrEqual(fit.width, box.width + 0.5, name)
        XCTAssertLessThanOrEqual(fit.height, box.height + 0.5, name)
    }

    /// Every state a tile can be in, with the longest words it carries.
    private func states(_ now: Double) -> [(String, FleetSummary?, Bool)] {
        let long = "Faster trail search on very long routes across the whole region"
        let rows = ["ledger", "cipher", "vex", "relay"].map {
            FleetSummary.Face(slug: $0, name: $0.capitalized, doing: "trails \u{00B7} " + long,
                              rule: "work", sessionId: $0, project: "trails")
        }
        let fresh = FleetSummary.Bar(provider: "claude", label: "5h", percent: 61, stale: false,
                                     account: "Claude work", window: "5 hours")
        let stages = ["prep", "backlog", "in_progress", "done"].map {
            FleetSummary.Stage(column: $0, name: $0, count: 188)
        }
        func note(working: Int, needs: Int, fleet: Int, bar: FleetSummary.Bar,
                  question: Bool = false) -> FleetSummary {
            var note = FleetSummary(needsYou: needs, working: working, generatedAt: now,
                                    bars: [bar], fleet: Array(rows.prefix(fleet)),
                                    stages: stages, chiefWaiting: 3)
            note.toReview = 188
            note.nextUp = (0..<3).map {
                FleetSummary.Next(id: "c\($0)", title: long, queued: $0 == 2)
            }
            if needs > 0 {
                note.top = FleetSummary.Top(kind: question ? "question" : "permission",
                                            sessionId: "ledger",
                                            requestId: question ? "" : "r1",
                                            name: "Ledger", slug: "ledger", toolClass: "mcp",
                                            since: now - 120)
            }
            return note
        }
        var unread = fresh
        unread.stale = true
        var old = note(working: 4, needs: 3, fleet: 4, bar: fresh)
        old.generatedAt = now - 7200
        return [
            ("asking permission", note(working: 4, needs: 3, fleet: 4, bar: fresh), false),
            ("asking question", note(working: 1, needs: 3, fleet: 4, bar: fresh,
                                     question: true), false),
            ("quiet", note(working: 4, needs: 0, fleet: 4, bar: fresh), false),
            ("quiet one", note(working: 1, needs: 0, fleet: 1, bar: fresh), false),
            ("nobody", note(working: 0, needs: 0, fleet: 0, bar: fresh), false),
            ("no limits", note(working: 4, needs: 0, fleet: 4, bar: unread), false),
            ("older note", FleetSummary(working: 4, generatedAt: now, faces: faces(4)), false),
            ("old", old, true),
            ("never heard", nil, false),
        ]
    }

    // MARK: - nothing bare, and every press lands

    func testNoStateSaysADashOrDrawsAnEmptyBar() {
        let now = Date().timeIntervalSince1970
        var said: [String] = []
        for (name, note, stale) in states(now) {
            guard let note else { continue }
            said += [WidgetWords.head(note), WidgetWords.counts(note), note.oldLine,
                     WidgetWords.toReview(note) ?? "", note.moreWaiting,
                     WidgetWords.circle(note, stale: stale),
                     TickRing.centre(needsYou: note.needsYou, working: note.working,
                                     stale: stale).text]
            said += WidgetWords.cells(note).map(\.name)
            said.append(WidgetWords.limit(note.bars.first))
            XCTAssertEqual(WidgetWords.hasBar(note.bars.first),
                           note.bars.first?.stale == false, name)
        }
        // Nothing to review beside a finished column is not a warning.
        let merged = FleetSummary(
            stages: [.init(column: "done", name: "Done", count: 54, warn: true)], toReview: 0)
        XCTAssertEqual(WidgetWords.cells(merged).map(\.warn), [false])
        XCTAssertFalse(WidgetWords.hasBar(nil))
        XCTAssertEqual(WidgetWords.limit(nil), "Limits not read yet")
        XCTAssertEqual(WidgetWords.limit(FleetSummary.Bar(provider: "claude", percent: 60,
                                                          account: "bob", window: "5 hours")),
                       "60% of 5 hours \u{00B7} bob")
        XCTAssertEqual(WidgetWords.limit(FleetSummary.Bar(provider: "claude", label: "7d",
                                                          percent: 47)),
                       "47% of the week \u{00B7} Claude")
        for working in [nil, 0, 1, 6] {
            for needs in [nil, 0, 1] {
                for standing in [nil, 2] {
                    let state = NeedsYouAttributes.ContentState(
                        working: working, needsYou: needs, standingBy: standing)
                    for stale in [false, true] {
                        said += [state.quietTitle(stale: stale), state.quietDetail(stale: stale),
                                 state.quietMark(stale: stale).spoken]
                    }
                }
            }
        }
        for count in [nil, 0, 1, 3] { said.append(ChiefTalkWidget.waitingLine(count) ?? "") }
        for words in said {
            XCTAssertFalse(words.contains("\u{2013}") || words.contains("\u{2014}"), words)
        }
        func quiet(_ working: Int?, _ needs: Int?) -> NeedsYouAttributes.ContentState {
            .init(working: working, needsYou: needs, standingBy: 2)
        }
        XCTAssertEqual(quiet(6, 0).quietTitle(stale: false), "6 agents working")
        XCTAssertEqual(quiet(6, 0).quietDetail(stale: false),
                       "Nobody needs you \u{00B7} 2 standing by")
        XCTAssertEqual(quiet(1, 1).quietDetail(stale: false), "1 needs you \u{00B7} 2 standing by")
        XCTAssertEqual(quiet(0, 0).quietTitle(stale: false), "Nobody is working")
        XCTAssertEqual(quiet(nil, 0).quietTitle(stale: false), "Working count not known")
        XCTAssertEqual(quiet(6, 0).quietTitle(stale: true), "6 agents were working")
        XCTAssertEqual(quiet(6, 0).quietMark(stale: false).symbol, "checkmark")
        XCTAssertEqual(quiet(6, 0).quietMark(stale: true).symbol, "clock")
    }

    func testEveryPressOpensWhatItNames() throws {
        let now = Date().timeIntervalSince1970
        var asking = FleetSummary(needsYou: 1, working: 2, generatedAt: now)
        asking.top = FleetSummary.Top(kind: "question", sessionId: "s1", name: "Ledger")
        let quiet = FleetSummary(working: 2, generatedAt: now)
        let nobody = FleetSummary(generatedAt: now)
        let needs = "bobphone://needs?from=widget"
        let agents = "bobphone://fleet?from=widget"
        let board = "bobphone://board?from=widget"
        let named = "bobphone://fleet?session=s1&from=widget"
        let table: [(WidgetPress.Family, [String])] = [
            (.small, [named, agents, board, needs, needs]),
            (.wide, [named, agents, board, needs, needs]),
            (.circle, [needs, agents, agents, needs, needs]),
            (.medium, [needs, agents, board, needs, needs]),
            (.large, [needs, agents, board, needs, needs]),
        ]
        for (family, wanted) in table {
            let got = [(asking, false), (quiet, false), (nobody, false), (quiet, true)]
                .map { WidgetPress.address(family, $0.0, stale: $0.1).absoluteString }
                + [WidgetPress.address(family, nil, stale: false).absoluteString]
            XCTAssertEqual(got, wanted, "\(family)")
        }
        // The large tile's buttons sit under the asker, listed or not.
        for listed in [["s1"], ["other", "s1"], ["other", "another"]] {
            var note = asking
            note.fleet = listed.map { .init(name: "Vex", sessionId: $0) }
            let first = LargeFleetView(summary: note, stale: false).ordered.first
            XCTAssertEqual(first?.sessionId, "s1", "\(listed)")
            XCTAssertEqual(first?.name, listed.contains("s1") ? "Vex" : "Ledger")
        }
        // An ask still listed while the Mac counts nobody waiting draws no row.
        var settled = asking
        settled.needsYou = 0
        settled.fleet = [.init(name: "Vex", sessionId: "other")]
        XCTAssertEqual(LargeFleetView(summary: settled, stale: false).ordered.map(\.sessionId),
                       ["other"])
        XCTAssertEqual(FleetLinks.card("a1b2").absoluteString,
                       "bobphone://board?card=a1b2&from=widget")
        XCTAssertEqual(FleetLinks.card("a b&c").absoluteString, board)
        let stages = ["prep", "backlog", "in_progress", "done"]
            .map { FleetLinks.stage($0).absoluteString }
        XCTAssertEqual(stages, ["prep", "backlog", "active", "done"]
            .map { "bobphone://board?stage=\($0)&from=widget" })
        XCTAssertEqual(FleetLinks.usageURL.absoluteString, "bobphone://usage?from=widget")
        // The live card and the island: the waiter, else Needs you or Agents.
        func live(_ session: String, _ needsYou: Int?) -> String {
            FleetLinks.liveCard(kind: "question", runId: "", sessionId: session,
                                needsYou: needsYou).absoluteString
        }
        XCTAssertEqual(live("s1", 1), "bobphone://fleet?session=s1&from=live_activity")
        XCTAssertEqual(live("", 2), "bobphone://needs?from=live_activity")
        XCTAssertEqual(live("", 0), "bobphone://fleet?from=live_activity")
        XCTAssertEqual(live("", nil), "bobphone://fleet?from=live_activity")
    }
}

/// Views drawn on a dark and on a light iPhone, and compared. The views stand
/// under each other in one window a look, and every look's window is up before
/// the one wait, so a set waits once and not once a picture.
@MainActor
enum TileLooks {
    typealias Tile = (name: String, view: AnyView, size: CGSize)

    /// How long a view has to settle, so a colour that arrives late is seen.
    private static let settle: TimeInterval = 0.6

    private static func window(_ tiles: [Tile], size: CGSize, style: UIUserInterfaceStyle,
                               more: Bool) throws -> UIWindow {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(origin: .zero, size: size)
        window.windowLevel = .alert + 1
        window.overrideUserInterfaceStyle = style
        window.traitOverrides.accessibilityContrast = more ? .high : .normal
        let column = VStack(alignment: .leading, spacing: 0) {
            ForEach(tiles.indices, id: \.self) { tiles[$0].view }
        }
        .frame(width: size.width, height: size.height, alignment: .topLeading)
        .background(Color.black)  // beside a narrow view: the window itself turns light
        window.rootViewController = UIHostingController(rootView: column.ignoresSafeArea())
        window.makeKeyAndVisible()
        window.layoutIfNeeded()
        return window
    }

    private static func picture(_ window: UIWindow) throws -> [UInt8] {
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.preferredRange = .standard
        let drawn = UIGraphicsImageRenderer(bounds: window.bounds, format: format).image { _ in
            _ = window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
        let cg = try XCTUnwrap(drawn.cgImage)
        XCTAssertEqual(cg.width, Int(window.bounds.width))
        XCTAssertEqual(cg.height, Int(window.bounds.height))
        var bytes = [UInt8](repeating: 0, count: cg.width * cg.height * 4)
        bytes.withUnsafeMutableBytes { buffer in
            let context = CGContext(data: buffer.baseAddress, width: cg.width, height: cg.height,
                                    bitsPerComponent: 8, bytesPerRow: cg.width * 4,
                                    space: CGColorSpaceCreateDeviceRGB(),
                                    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
            context?.draw(cg, in: CGRect(x: 0, y: 0, width: cg.width, height: cg.height))
        }
        return bytes
    }

    /// Dark, light and dark again: a clock that moved between the two darks
    /// is tried once more, after a whole wait, rather than blamed on the look.
    static func assertSame(_ tiles: [Tile], contrasts: [Bool] = [false],
                           file: StaticString = #filePath, line: UInt = #line) throws {
        let size = CGSize(width: tiles.map(\.size.width).max() ?? 0,
                          height: tiles.map(\.size.height).reduce(0, +))
        var looks: [[[UInt8]]] = []
        for _ in 0..<3 {
            var windows: [[UIWindow]] = []
            defer {
                for window in windows.joined() {
                    window.isHidden = true
                    window.rootViewController = nil
                }
            }
            for more in contrasts {
                windows.append(try [UIUserInterfaceStyle.dark, .light, .dark].map {
                    try window(tiles, size: size, style: $0, more: more)
                })
            }
            RunLoop.main.run(until: Date().addingTimeInterval(settle))
            looks = try windows.map { try $0.map(picture) }
            if looks.allSatisfy({ $0[0] == $0[2] }) { break }
        }
        for (more, look) in zip(contrasts, looks) {
            compare(look[0], look[1], tiles, width: Int(size.width), more, file, line)
        }
    }

    static func assertSame(_ view: some View, size: CGSize, _ name: String,
                           file: StaticString = #filePath, line: UInt = #line) throws {
        try assertSame([(name, AnyView(view), size)], file: file, line: line)
    }

    private static func compare(_ dark: [UInt8], _ light: [UInt8], _ tiles: [Tile], width: Int,
                                _ more: Bool, _ file: StaticString, _ line: UInt) {
        let row = width * 4
        var top = 0
        for tile in tiles {
            let rows = top..<(top + Int(tile.size.height))
            top = rows.upperBound
            let inside = (Int(tile.size.width) - 1) * 4
            // Two neighbours of different colour: more than an empty ground.
            let drew = dark.withUnsafeBytes { all in
                rows.contains { memcmp(all.baseAddress! + $0 * row,
                                       all.baseAddress! + $0 * row + 4, inside) != 0 }
            }
            XCTAssertTrue(drew, "nothing drawn: \(tile.name)", file: file, line: line)
            let bytes = (rows.lowerBound * row)..<(rows.upperBound * row)
            guard dark[bytes] != light[bytes] else { continue }
            let differing = bytes.filter { abs(Int(dark[$0]) - Int(light[$0])) > 2 }.count
            XCTAssertEqual(differing, 0, "\(tile.name), more contrast \(more): a light iPhone "
                           + "draws it differently", file: file, line: line)
        }
    }

    static func contrast(_ ink: Color, _ ground: Color, _ traits: UITraitCollection) -> Double {
        func parts(_ color: Color) -> [Double] {
            var r: CGFloat = 0, g: CGFloat = 0, b: CGFloat = 0, a: CGFloat = 0
            UIColor(color).resolvedColor(with: traits).getRed(&r, green: &g, blue: &b, alpha: &a)
            return [Double(r), Double(g), Double(b)]
        }
        func luminance(_ c: [Double]) -> Double {
            let l = c.map { $0 <= 0.04045 ? $0 / 12.92 : pow(($0 + 0.055) / 1.055, 2.4) }
            return 0.2126 * l[0] + 0.7152 * l[1] + 0.0722 * l[2]
        }
        let a = luminance(parts(ink)), b = luminance(parts(ground))
        return (max(a, b) + 0.05) / (min(a, b) + 0.05)
    }
}
