import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// Pictures of the card screen's states beside their drawings
/// (`tools/phone_look_pictures.py --test CardPicturesTests`), skipped unless
/// `DARK_ARMY_LOOK_OUT` is set. The client is never started and nothing is
/// paired, so nothing leaves the simulator.
@MainActor
final class CardPicturesTests: XCTestCase {

    private struct Shot {
        var name: String
        var card: BoardCard
        var tab = PhoneCardLayout.Tab.summary
        var page = PhoneCardLayout.Page.card
        var plan = ""
        var conflict: [String: Any]?
        /// The card's own session, on the fleet.
        var agent: String?
        var opened: CardWriteKind?
        /// A press held with Undo while the screen is drawn.
        var held: CardVerb?
        var refusal = ""
        /// Recorded as deployed.
        var live = false
        /// The Reopen box already open, holding these words.
        var asking: String?
    }

    /// An invented session of this card, `question` the tail of its JSON.
    private func agent(_ question: String = "") -> String {
        #"{"session_id":"run-1","nickname":"Mira","can_type":true,"can_message":true\#(question)}"#
    }

    private static let planText = """
    ## What this gives you

    A card says in one sentence what is happening, and its button stays under your thumb.

    ## What you will see

    1. The state first.
    2. One bar in every state.

    ## Technical detail

    The rule lives in one Foundation file and the screen draws what it returns.
    """

    private func card(_ column: String, _ change: (inout BoardCard) -> Void = { _ in }) -> BoardCard {
        var card = BoardCard()
        card.id = "sample"
        card.title = "Show the state first on a card"
        card.project = "dark-army"
        card.column = column
        card.tool = "claude"
        card.effort = "high"
        card.area = "phone"
        card.summary = "A card says what is happening and what you can do about it."
        card.prompt = "Build the plan as written."
        card.changeRisk = "ordinary"
        change(&card)
        return card
    }

    private var shots: [Shot] {
        let planned = card("backlog") { $0.planPath = "/sample/plan.md" }
        let running = card("in_progress") {
            $0.linkState = "live"
            $0.sessionId = "run-1"
            $0.beingWorked = true
            $0.runEstimate = try? JSONDecoder().decode(
                RunEstimate.Estimate.self,
                from: Data(#"{"progress":0.6,"remaining_seconds":420,"basis":5}"#.utf8))
        }
        let done = card("done") {
            $0.worktreeBranch = "card/sample"
            $0.closeNote = "The card now opens on its state."
            $0.closedBy = "session"
        }
        var merge = done
        merge.mergeOffered = true
        merge.reviewMergeOffered = true
        var stopped = done
        stopped.mergeState = "conflict"
        stopped.mergeOffered = true
        var scout = card("done") {
            $0.kind = "scout"
            $0.reportPath = "/sample/report.md"
            $0.reportVerdict = "yes"
            $0.reportRecommendation = "Build it in two steps."
        }
        scout.title = "Can the board draw its state the same way?"
        return [
            Shot(name: "summary", card: planned),
            Shot(name: "idea", card: card("prep")),
            Shot(name: "running", card: running, agent: agent()),
            Shot(name: "decision", card: running, agent: agent(
                #","question":{"id":"q1","text":"Should the old button stay?","options":["Remove it now","Keep it one release"],"details":["Recommended","For people on an older build"]}"#)),
            Shot(name: "decision-long", card: running, agent: agent(
                #","question":{"id":"q3","text":"Which way should the old button go for people who have not updated their phone yet?","options":["Remove it now and say so in the release notes for this version","Keep it for one more release and then remove it without asking","Keep it for good and move it behind the three dots on every card","Ask each person the first time they press it after they update"],"details":["Recommended, the shortest road","For people on an older build","Nothing anybody has learnt is lost","The most work of the four"]}"#)),
            // A question and four choices at the caps the asking tool allows
            // (140, then 40 and 90 characters).
            Shot(name: "parked", card: card("in_progress") {
                $0.decisionDue = true
                let question = "Should the old button stay for people who have "
                    + "not updated their phone yet, or go now with a line about "
                    + "it in the notes of the next release?"
                $0.decisionQuestion = question
                $0.decisionChoices = DecisionChoices(
                    question: question, more: false, risky: false,
                    options: (1...4).map { n in
                        let label = "Choice \(n): keep it for four more releases"
                        let detail = "For people on an older build; nothing they "
                            + "have learnt is lost and the notes all say when."
                        return DecisionChoice(label: label, detail: detail,
                                              answer: "\(label) \u{2014} \(detail)")
                    })
            }),
            Shot(name: "open-agent", card: running, agent: agent(
                #","question":{"id":"q2","text":"Which of these?","options":["A","B"],"multi_select":true}"#)),
            Shot(name: "check", card: card("done") {
                $0.manualCheckDue = true
                $0.manualSteps = "1. Open a card on your iPhone.\n2. Press Start, then Undo.\n\nWhy not automated: feel."
            }),
            Shot(name: "ended", card: card("in_progress") {
                $0.sessionId = "gone"
                $0.beingWorked = false
            }),
            Shot(name: "merge", card: merge),
            Shot(name: "merge-stop", card: stopped),
            Shot(name: "scout", card: scout),
            Shot(name: "plan", card: planned, tab: .plan, plan: Self.planText),
            Shot(name: "work", card: merge, tab: .work),
            Shot(name: "details", card: merge, page: .details),
            Shot(name: "crew", card: card("in_progress") {
                $0.linkState = "live"
                $0.sessionId = "run-1"
                $0.workflow = "bc-implementer, bc-verifier, bc-bug-auditor"
                $0.agentTrail = "bc-implementer"
            }, page: .details, agent: agent()),
            Shot(name: "edit", card: planned, page: .edit),
            Shot(name: "conflict", card: planned, page: .edit, conflict: [
                "revision": 4, "title": "Show the state of a card first",
                "summary": planned.summary, "prompt": planned.prompt]),
            Shot(name: "holding", card: planned, held: .start),
            Shot(name: "refused", card: planned,
                 refusal: "This Mac is not allowed to start sessions."),
            Shot(name: "in-line", card: card("backlog") {
                $0.planPath = "/sample/plan.md"
                $0.queueState = "queued"
                $0.queuePlace = 2
                $0.queueReason = "One card at a time on this project."
            }),
            Shot(name: "starting", card: card("in_progress") {
                $0.linkState = "dispatching"
            }),
            Shot(name: "check-result", card: card("done") {
                $0.manualCheckDue = true
                $0.manualCheckPath = "/sample/check.md"
                $0.manualSteps = "1. Open a card on your iPhone.\n\nWhy not automated: feel."
            }),
            Shot(name: "failed", card: card("done") {
                $0.manualCheckDue = true
                $0.manualCheckPath = "/sample/check.md"
                $0.manualSteps = "1. Open a card on your iPhone."
            }, opened: .failed),
            Shot(name: "not-quite", card: done, opened: .notQuite),
            Shot(name: "answer-own", card: running, agent: agent(
                #","question":{"id":"q1","text":"Should the old button stay?","options":["A","B"]}"#),
                 opened: .answer),
            Shot(name: "merged", card: card("done") {
                $0.worktreeBranch = "card/sample"
                $0.mergeState = "merged"
            }),
            Shot(name: "live", card: card("done") {
                $0.worktreeBranch = "card/sample"
                $0.mergeState = "merged"
            }, live: true),
            Shot(name: "reopen", card: done, asking: ""),
            Shot(name: "reopen-typed", card: done,
                 asking: "Make the empty state one line and move the button under it."),
            Shot(name: "reopen-long", card: done, asking: String(
                repeating: "Make the empty state one line and move the button.\n",
                count: 76) + String(repeating: "x", count: 24)),
            Shot(name: "merging", card: card("done") {
                $0.worktreeBranch = "card/sample"
                $0.mergeState = "merging"
            }),
            Shot(name: "waiting-words", card: card("backlog") {
                $0.planPath = "/sample/plan.md"
                $0.changeRequest = "Make the empty state one line and move the button under it."
            }),
        ]
    }

    private struct Sheet: View {
        let ask: LookAsk
        @State private var shown: LookAsk?
        var body: some View {
            Look.canvas.color(.dark, moreContrast: false)
                .ignoresSafeArea()
                .lookAsk($shown)
                .onAppear { shown = ask }
        }
    }

    /// The bar stands inside the window on every picture, nothing is wider
    /// than the window at the largest text, and no button is under 44 points.
    func testTheBarAndTheButtonsFitTheWindow() throws {
        UIView.setAnimationsEnabled(false)
        defer { UIView.setAnimationsEnabled(true) }
        var screens: [(String, Shot?, AnyView)] = shots.map { ($0.name, $0, screen($0)) }
        let reader = PlanReaderView(client: client(shots[0]), row: try planRow())
            .environmentObject(PhoneSheetRouter())
        screens.append(("plan-reader", nil, AnyView(reader)))
        var heights: [String: CGFloat] = [:]
        for variant in ["glass", "text"] {
            for (name, shot, view) in screens {
                if let verb = shot?.held {
                    LookPresses.shared.press(
                        id: CardPress.id(verb, card: "sample"),
                        words: CardVerbWords.held(verb), send: {})
                }
                defer { if shot?.held != nil { LookPresses.shared.undo() } }
                let seen = Frames()
                let probed = AnyView(view.environment(\.lookProbe) { part, frame in
                    seen.all.append((part, frame))
                })
                var width: CGFloat = 0
                var window = CGRect.zero
                // Layout only: no words to wait for.
                try show(probed, variant: variant, scheme: .dark, settle: 0.6) { shown in
                    window = shown.bounds
                    width = shown.bounds.width
                }
                let at = "\(name), \(variant)"
                let bar = try XCTUnwrap(seen.all.last { $0.0 == "bar" }?.1, "no bar: \(at)")
                XCTAssertTrue(window.insetBy(dx: -0.5, dy: -0.5).contains(bar),
                              "bar \(bar) outside \(window): \(at)")
                if let page = seen.all.last(where: { $0.0 == "page" })?.1 {
                    if name == "summary" { heights[variant] = page.height }
                    XCTAssertLessThanOrEqual(page.width, width + 0.5, "page too wide: \(at)")
                }
                // *Ask for a change* stands on a finished card's own page,
                // above the bar, with no menu opened.
                let askChange = seen.all.last { $0.0 == "askChange" }?.1
                if name == "merge" {
                    let button = try XCTUnwrap(askChange, "no Ask for a change: \(at)")
                    // At the largest text the page scrolls to reach it; at the
                    // normal size it is in view as the card opens.
                    // The look pictures also run with the phone itself set
                    // large, where "glass" is not the normal size.
                    if variant == "glass", !UIApplication.shared
                        .preferredContentSizeCategory.isAccessibilityCategory {
                        XCTAssertTrue(window.insetBy(dx: -0.5, dy: -0.5).contains(button),
                                      "button \(button) outside \(window): \(at)")
                        XCTAssertLessThanOrEqual(button.maxY, bar.minY + 0.5,
                                                 "button under the bar: \(at)")
                    }
                }
                if ["summary", "merging", "reopen-long"].contains(name) {
                    XCTAssertNil(askChange, at)
                }
                // A long paste scrolls inside the box, which stays short.
                if name == "reopen-long" {
                    let box = try XCTUnwrap(seen.all.last { $0.0 == "changeBox" }?.1,
                                            "no change box: \(at)")
                    XCTAssertLessThan(box.height, window.height, at)
                }
                // A parked question is in view at the ordinary size with
                // nothing scrolled, and all four choices with it. A short
                // screen (the iPhone Duo's outer one) has no room for both:
                // there the first choice is whole and the rest scroll.
                if name == "parked" && variant == "glass"
                    && !UIApplication.shared
                        .preferredContentSizeCategory.isAccessibilityCategory {
                    for n in 0..<(window.height < 750 ? 1 : 4) {
                        let option = try XCTUnwrap(
                            seen.all.last { $0.0 == "option.\(n)" }?.1,
                            "no choice \(n): \(at)")
                        XCTAssertTrue(bar.insetBy(dx: -0.5, dy: -0.5).contains(option),
                                      "choice \(option) outside the bar \(bar): \(at)")
                    }
                    let question = try XCTUnwrap(
                        seen.all.last { $0.0 == "question" }?.1, "no question: \(at)")
                    XCTAssertLessThanOrEqual(question.maxY, bar.minY + 0.5,
                                             "question under the bar: \(at)")
                }
                let buttons = seen.all.filter { $0.0 == "button" }.map(\.1)
                XCTAssertFalse(buttons.isEmpty, "no button measured: \(at)")
                for button in buttons {
                    XCTAssertGreaterThanOrEqual(button.width, 43.5, "narrow \(button): \(at)")
                    XCTAssertGreaterThanOrEqual(button.height, 43.5, "low \(button): \(at)")
                    XCTAssertGreaterThanOrEqual(button.minX, -0.5, "off the left \(button): \(at)")
                    XCTAssertLessThanOrEqual(button.maxX, width + 0.5,
                                             "off the right \(button): \(at)")
                }
            }
        }
        // The large size really reached the screen's own words.
        XCTAssertGreaterThan(try XCTUnwrap(heights["text"]),
                             try XCTUnwrap(heights["glass"]) * 1.3)
    }

    private final class Frames {
        var all: [(String, CGRect)] = []
    }

    func testRenderTheCardPictures() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to render the card's pictures.")
        }
        let variant = env["DARK_ARMY_LOOK_VARIANT"] ?? "glass"
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        UIView.setAnimationsEnabled(false)
        defer { UIView.setAnimationsEnabled(true) }

        for light in [false, true] {
            let scheme: UIUserInterfaceStyle = light ? .light : .dark
            func url(_ name: String) -> URL {
                out.appendingPathComponent("\(name)--\(light ? "light" : "dark")--\(variant).png")
            }
            for shot in shots {
                if let verb = shot.held {
                    LookPresses.shared.press(
                        id: CardPress.id(verb, card: shot.card.id),
                        words: CardVerbWords.held(verb), send: {})
                }
                defer { if shot.held != nil { LookPresses.shared.undo() } }
                try render(screen(shot), variant: variant, scheme: scheme, to: url(shot.name))
            }
            let reader = PlanReaderView(client: client(shots[0]), row: try planRow())
                .environmentObject(PhoneSheetRouter())
            try render(AnyView(reader), variant: variant, scheme: scheme,
                       to: url("plan-reader"))
            let rows = VStack(alignment: .leading, spacing: 12) {
                CardFileRow(path: "ios/BobPhone/CardDetailView.swift", counts: "+220 \u{2212}410",
                            share: 1)
                CardFileRow(path: "ios/BobPhone/CardStateRule.swift", counts: "+190 \u{2212}0",
                            share: 0.3)
                CardDiffText(text: "@@ -1,3 +1,4 @@\n import SwiftUI\n-let old = 1\n+let new = 2\n+let more = 3")
            }
            .padding(Look.Size.edge)
            let files = ScrollView { rows.frame(maxWidth: .infinity, alignment: .leading) }
                .background(Look.canvas)
            try render(AnyView(files), variant: variant, scheme: scheme, to: url("files"))
            let ask = LookAsk(id: "remove", title: "Remove this card?",
                              detail: "It leaves the board.", act: "Remove card",
                              keep: "Keep it") {}
            try render(AnyView(Sheet(ask: ask)), variant: variant, scheme: scheme,
                       to: url("confirm"))
        }
    }

    private func planRow() throws -> PlanRow {
        try JSONDecoder().decode(PlanRow.self, from: Data(
            #"{"title":"Card: the state first","path":"/sample/plan.md","card_id":"sample"}"#.utf8))
    }

    private func client(_ shot: Shot) -> PhoneClient {
        let card = shot.card
        let client = PhoneClient()
        var snapshot = (try? DemoShotsTests.mainFrame()) ?? client.snapshot
        snapshot.board.cards = [card]
        snapshot.board.dispatchEnabled = true
        snapshot.board.mergeWritable = true
        snapshot.board.areasSupported = true
        snapshot.board.manualClearWritable = true
        snapshot.board.decisionAnswerWritable = true
        snapshot.board.prioritySupported = true
        snapshot.board.planApprovalSupported = true
        snapshot.board.parityVerbsWritable = true
        snapshot.board.manualOutcomeWritable = true
        snapshot.board.cardMessageWritable = true
        snapshot.board.changeRequestSupported = true
        if shot.live { snapshot.board.live.offDone = [card.id] }
        if let json = shot.agent,
           let agent = try? JSONDecoder().decode(Agent.self, from: Data(json.utf8)) {
            snapshot.agents.running.append(agent)
        }
        client.snapshot = snapshot
        client.status = .live
        client.clock.lastHeard = Date()
        return client
    }

    private func screen(_ shot: Shot) -> AnyView {
        let drafts = PhoneCardDraftState()
        drafts.draftFor = shot.card.id
        drafts.draftTitle = shot.card.title
        drafts.draftSummary = shot.card.summary
        drafts.draftPrompt = shot.card.prompt
        drafts.conflict = CardStated(json: shot.conflict)
        drafts.note = shot.refusal
        if !shot.plan.isEmpty {
            let raw: [String: Any] = ["available": true, "plan": [
                "available": true, "path": "/sample/plan.md", "text": shot.plan,
                "digest": "abc"]]
            var full = try? JSONDecoder().decode(
                CardFull.self, from: JSONSerialization.data(withJSONObject: raw))
            full?.card = shot.card
            drafts.cardFull = full
        }
        return AnyView(PhoneCardDetailView(seed: shot.card, client: client(shot),
                                           retained: drafts, page: shot.page, tab: shot.tab,
                                           opened: shot.opened,
                                           asking: shot.asking.map {
                                               AnotherPass.Draft(text: $0, over: "")
                                           })
            .environmentObject(PhoneSheetRouter()))
    }

    /// The view in a window of its own, laid out, then handed over. The
    /// variants are set on the window, so no simulator setting is changed.
    private func show(_ view: AnyView, variant: String, scheme: UIUserInterfaceStyle,
                      settle: TimeInterval = DecryptMotion.screenDuration
                          + DecryptMotion.finalHold + 0.8,
                      then: (UIWindow) throws -> Void) throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let before = scene.windows.first(where: \.isKeyWindow)
        let window = UIWindow(windowScene: scene)
        window.windowLevel = .alert + 1
        window.overrideUserInterfaceStyle = scheme
        if variant == "text" {
            window.traitOverrides.preferredContentSizeCategory = .accessibilityExtraExtraExtraLarge
        }
        if variant == "contrast" { window.traitOverrides.accessibilityContrast = .high }
        let solid = variant == "solid"
        let sized = variant == "text"
            ? AnyView(view.environment(\.dynamicTypeSize, .accessibility5)) : view
        window.rootViewController = UIHostingController(rootView: AnyView(
            sized.environment(\.lookOptions, LookOptions(solidBars: solid))
                .environment(\.signalGlassAllowed, !solid)))
        window.makeKeyAndVisible()
        // Emptied and the key window handed back, so the tests after this
        // one find the app as it was (`TabsPicturesTests.close`).
        defer {
            (window.rootViewController as? UIHostingController<AnyView>)?.rootView
                = AnyView(EmptyView())
            wait(0.2)
            window.rootViewController?.dismiss(animated: false)
            window.isHidden = true
            window.rootViewController = nil
            before?.makeKey()
            wait(0.1)
        }
        wait(settle)
        try then(window)
    }

    private func render(_ view: AnyView, variant: String, scheme: UIUserInterfaceStyle,
                        to url: URL) throws {
        try show(view, variant: variant, scheme: scheme) { window in
            let format = UIGraphicsImageRendererFormat()
            format.scale = window.screen.scale
            format.preferredRange = .standard
            let image = UIGraphicsImageRenderer(bounds: window.bounds, format: format).image { _ in
                _ = window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
            }
            try XCTUnwrap(image.pngData()).write(to: url)
        }
    }

    private func wait(_ seconds: TimeInterval) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
    }
}
