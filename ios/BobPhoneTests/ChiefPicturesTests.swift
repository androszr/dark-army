import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// Pictures of the Chief Agent's and the leads' screens beside their drawings
/// (`tools/phone_look_pictures.py --test ChiefPicturesTests`), skipped unless
/// `DARK_ARMY_LOOK_OUT` is set. The client is made here and left idle, every
/// name and project is made up, and nothing leaves the simulator. The system's
/// keyboard cannot be drawn in a test: a plain block of its height stands there.
@MainActor
final class ChiefPicturesTests: XCTestCase {
    private static let keyboard: CGFloat = 336
    private let chief = "chief-s"
    private let lead = "lead-s"

    // MARK: - the states

    private enum Screen {
        case chief, lead, noLead, questions, working, talk, micOff, picker
    }

    private struct Scene {
        var name: String
        var screen = Screen.chief
        var draft = ""
        var pictures = 0
        var reason = ""
        var keyboard = false
        var full = false
        var width: CGFloat = 393
        var chiefAlive = true
        var chiefStarting = false
        var talk: [String] = []
        var ask = ""
        var silent = false
        var working = false
        var failed = false
        var loading = false
        var items = 0
        var parts = false
        var sending = false
        var scrolledUp = false
        /// Every queued question put off until later.
        var snoozed = false
        /// Two messages on their way out: one going, one refused.
        var outgoing = false
    }

    private static let long = String(
        repeating: "Look at the trail search again and tell me what is left to do before Friday. ",
        count: 3)
    private static let past = String(repeating: long, count: 3)

    private static let scenes: [Scene] = [
        Scene(name: "chief-tab", talk: ["reply"]),
        Scene(name: "draft-keyboard-down", draft: long, talk: ["reply"]),
        Scene(name: "field-short", draft: "Check pocket-weather", keyboard: true, talk: ["reply"]),
        Scene(name: "field-long", draft: long, keyboard: true, talk: ["reply"]),
        Scene(name: "field-past-eight", draft: past, keyboard: true, talk: ["reply"]),
        Scene(name: "field-full", draft: past, keyboard: true, full: true, talk: ["reply"]),
        Scene(name: "refused", draft: "Ship the trail search", pictures: 2,
              reason: "Not sent \u{2014} your Mac was away. Your words and both pictures are back in the field.",
              keyboard: true, talk: ["reply"]),
        Scene(name: "field-long-375", draft: long, keyboard: true, width: 375, talk: ["reply"]),
        Scene(name: "slash-list", draft: "/", keyboard: true, talk: ["reply"]),
        Scene(name: "voice", screen: .talk),
        Scene(name: "mic-off", screen: .micOff),
        Scene(name: "photos", pictures: 2, talk: ["reply"]),
        Scene(name: "off", chiefAlive: false),
        Scene(name: "starting", chiefStarting: true),
        Scene(name: "empty", items: 2),
        Scene(name: "offline", talk: ["reply"], silent: true),
        Scene(name: "questions", screen: .questions, items: 3),
        Scene(name: "questions-parts", screen: .questions, items: 1, parts: true),
        Scene(name: "questions-sending", screen: .questions, items: 2, sending: true),
        Scene(name: "questions-empty", screen: .questions),
        Scene(name: "queue-snoozed", screen: .questions, items: 1, snoozed: true),
        Scene(name: "queue-his-question", screen: .questions, ask: "question", items: 2),
        Scene(name: "queue-offline", screen: .questions, silent: true, items: 2),
        Scene(name: "ask-question", talk: ["reply"], ask: "question"),
        Scene(name: "ask-permission", talk: ["reply"], ask: "permission"),
        Scene(name: "card-question", talk: ["question"], items: 1),
        Scene(name: "card-briefing", talk: ["briefing"], items: 1),
        Scene(name: "card-report", talk: ["report"]),
        Scene(name: "folded-lines", talk: ["folded", "reply"]),
        Scene(name: "reply", talk: ["sent", "reply"]),
        Scene(name: "sent-message", talk: ["sent"], outgoing: true),
        Scene(name: "working", talk: ["sent"], working: true),
        Scene(name: "what-he-is-doing", screen: .working, talk: ["sent", "steps"],
              working: true),
        Scene(name: "history", talk: ["many"]),
        Scene(name: "loading", loading: true),
        Scene(name: "failed", failed: true),
        Scene(name: "lead-chat", screen: .lead, talk: ["sent", "reply"]),
        Scene(name: "lead-picker", screen: .picker),
        Scene(name: "no-lead", screen: .noLead),
        Scene(name: "scrolled-up", talk: ["many"], scrolledUp: true),
        Scene(name: "scrolled-up-keyboard", keyboard: true, talk: ["many"], scrolledUp: true),
    ]

    private static let repeated = ["chief-tab", "field-long", "voice", "ask-question", "questions"]

    func testRenderTheChiefAndTheLeads() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to draw the chats.")
        }
        XCTAssertEqual(Self.scenes.count, 41)
        let variant = env["DARK_ARMY_LOOK_VARIANT"] ?? "glass"
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        UIView.setAnimationsEnabled(false)
        defer { UIView.setAnimationsEnabled(true) }
        let scenes = variant == "glass"
            ? Self.scenes : Self.scenes.filter { Self.repeated.contains($0.name) }
        for light in [false, true] {
            for scene in scenes {
                let file = "\(scene.name)--\(light ? "light" : "dark")--\(variant).png"
                try render(scene, light: light, solid: variant == "solid",
                           to: out.appendingPathComponent(file))
            }
        }
    }

    // MARK: - the made-up fleet

    private func decode<T: Decodable>(_ type: T.Type, _ object: Any) throws -> T {
        try JSONDecoder().decode(type, from: JSONSerialization.data(withJSONObject: object))
    }

    private func snapshot(_ scene: Scene) throws -> Snapshot {
        let now = Date().timeIntervalSince1970
        var tabs: [[String: Any]] = []
        if scene.chiefAlive {
            tabs.append(["id": "chief-t", "chief": true, "alive": true,
                         "session_id": scene.chiefStarting ? "" : chief])
        }
        let asks: [[String: Any]] = (0..<scene.items).map { n in
            var item: [String: Any] = [
                "id": "q\(n)", "who": ["Cipher", "Vex", "Mira"][n % 3],
                "question": "Which trail search should inkwell keep?",
                "about": "pocket-weather", "lane": n == 1 ? "risky" : "blocking",
                "options": [["label": "The new one (Recommended)", "detail": "Faster"],
                            ["label": "The old one", "detail": "Known"]],
            ]
            if scene.snoozed { item["snoozed_until"] = now + 3600 }
            if scene.parts {
                item["questions"] = [
                    ["header": "Name", "question": "What is it called?",
                     "options": [["label": "Trail"], ["label": "Path"]]],
                    ["header": "When", "question": "When does it ship?",
                     "options": [["label": "Friday"], ["label": "Monday"]]],
                ]
            }
            return item
        }
        var rows: [[String: Any]] = []
        func row(_ session: String, _ nickname: String) -> [String: Any] {
            var out: [String: Any] = ["session_id": session, "nickname": nickname,
                                      "project": "trailhead-api"]
            if scene.ask == "question" {
                out["questions"] = [["id": "ask-1", "text": "Keep the old trail search?",
                                     "options": ["Keep it (Recommended)", "Remove it"]]]
            }
            if scene.screen == .working {
                out["subagents"] = 2
                out["subagent_rows"] = [
                    ["agent_id": "h1", "subagent_type": "verifier",
                     "description": "Check the empty result", "activity": "Running the tests"],
                    ["agent_id": "h2", "subagent_type": "auditor",
                     "description": "Read the map pin change", "activity": "Reading 3 files"],
                ]
            }
            return out
        }
        if scene.chiefAlive { rows.append(row(chief, "Chief")) }
        var missionTabs = tabs
        if scene.screen == .lead || scene.screen == .picker {
            rows.append(row(lead, "Mira"))
            missionTabs.append(["id": "lead-t", "alive": true, "session_id": "other-s"])
        }
        var mission: [String: Any] = ["available": true, "tabs": missionTabs,
                                      "chief_asks": asks]
        if scene.screen == .lead || scene.screen == .picker {
            mission["alive"] = true
            mission["session_id"] = lead
        }
        var raw: [String: Any] = ["generated_at": now, "mission": mission]
        let waiting = scene.ask.isEmpty ? [] : rows
        raw["agents"] = ["running": scene.ask.isEmpty && scene.working ? rows : [],
                         "waiting": waiting,
                         "sleeping": scene.ask.isEmpty && !scene.working ? rows : []]
        if scene.ask == "permission" {
            raw["permissions"] = [["request_id": "r1", "session_id": chief,
                                   "tool_name": "Bash", "description": "swift build"]]
        }
        if scene.talk.contains("report") {
            // The one card the report names, offered for Review & merge.
            raw["board"] = ["enabled": true, "merge_writable": true,
                            "cards": [["id": "c1", "title": "Trail search",
                                       "column_name": "done",
                                       "worktree_branch": "card/c1-trail-search",
                                       "review_merge_offered": true]]]
        }
        return try decode(Snapshot.self, raw)
    }

    private func turns(_ kinds: [String]) throws -> [ConversationTurn] {
        let now = Date().timeIntervalSince1970
        var out: [ConversationTurn] = []
        func add(_ kind: String, _ text: String, shape: [String: Any]? = nil) {
            var turn = ConversationTurn(seq: out.count, kind: kind, ts: now - 60, text: text)
            turn.shape = CommChat.shape(fromJSON: shape)
            out.append(turn)
        }
        for kind in kinds {
            switch kind {
            case "sent": add("user", "What is left on the trail search?")
            case "reply": add("agent", "Two things are left: the empty result and the map pin. Cipher has both.")
            case "question":
                // The asker and words of the queue's first item, so the card
                // is that question and carries its buttons.
                add("agent", "Cipher asks which search to keep.",
                    shape: ["kind": "question", "who": "Cipher",
                            "question": "Which trail search should inkwell keep?",
                            "options": [["label": "The new one", "detail": "Faster"],
                                        ["label": "The old one", "detail": "Known"]]])
            case "briefing":
                add("user", "BRIEFING from Dark Army: two changes.",
                    shape: ["kind": "briefing", "more": 2,
                            "rows": [["mark": "\u{2753}", "needs": true, "who": "Cipher",
                                      "text": "Cipher asks which search to keep.",
                                      "ask": "Which trail search should inkwell keep?"],
                                     ["mark": "\u{2705}", "who": "Cipher",
                                      "text": "The map pin is fixed."]]])
            case "report":
                add("agent", "The trail search is merged.",
                    shape: ["kind": "report", "verdicts": ["SHIP"],
                            "cards": [["id": "c1", "title": "Trail search"]],
                            "checks": ["Tests pass"]])
            case "folded":
                add("user", "Goal thread: two cards finished on inkwell.")
            case "steps":
                for (tool, brief) in [("Read", "the trail search"), ("Grep", "empty result"),
                                      ("Bash", "run the search tests")] {
                    var turn = ConversationTurn(seq: out.count, kind: "tool",
                                                ts: now - 30, text: "")
                    turn.tool = tool
                    turn.brief = brief
                    out.append(turn)
                }
            default:
                for n in 0..<20 {
                    add(n % 2 == 0 ? "user" : "agent", "M\(n). The trail search is read again here.")
                }
            }
        }
        return out
    }

    private func client(_ scene: Scene) throws -> PhoneClient {
        let client = PhoneClient()
        client.snapshot = try snapshot(scene)
        client.status = scene.silent ? .unreachable : .live
        client.clock.lastHeard = Date().addingTimeInterval(scene.silent ? -720 : 0)
        let session = scene.screen == .lead ? lead : chief
        if scene.failed {
            // Never read and out of reach: the chat says it did not load.
            client.status = .unreachable
        } else if !scene.loading {
            let list = try turns(scene.talk)
            let next = (list.last?.seq ?? -1) + 1
            client.conversationCache.apply(
                ConversationPage(available: true, provider: "claude", key: "1", reset: true,
                                 turns: list, nextSeq: next, total: next),
                session: session)
        }
        let key = scene.screen == .lead ? ChatDrafts.leadKey("") : ChatDrafts.chiefKey
        client.chatDrafts.clear(key)
        if !scene.draft.isEmpty { client.chatDrafts.setText(scene.draft, for: key) }
        for n in 0..<scene.pictures {
            client.chatDrafts.add(ChatDrafts.Picture(path: "s/\(n).jpg", name: "\(n).jpg"), to: key)
        }
        if !scene.reason.isEmpty {
            client.chatDrafts.restore(text: "", paths: [], reason: scene.reason, to: key)
        }
        if scene.outgoing {
            for (text, refused) in [("Check the map pin too", true),
                                    ("And the empty result", false)] {
                let id = client.receipts.open(
                    action: PhoneActions.terminalInput, scope: session,
                    fields: ["session_id": session, "text": text],
                    effect: .rowGone(sessionId: "sample"), pairingToken: "sample").id
                if refused {
                    client.receipts.refuse(id, detail: "The agent\u{2019}s terminal is closed.")
                }
            }
        }
        if scene.sending {
            _ = client.receipts.open(action: PhoneActions.chiefQueueAnswer,
                                     scope: ReceiptLedger.queueScope("q0"),
                                     fields: ["id": "q0", "option": "1"],
                                     effect: .rowGone(sessionId: "sample"),
                                     pairingToken: "sample")
        }
        return client
    }

    // MARK: - drawing

    private func view(_ scene: Scene, _ client: PhoneClient) -> AnyView {
        switch scene.screen {
        case .chief, .questions:
            // The Queue side is the real tab, asked for before it stands.
            if scene.screen == .questions { PhoneRouter.shared.openQuestions() }
            return AnyView(NavigationStack {
                CommView(client: client, selected: true, chief: true)
                    .modifier(PhoneTopBar(tab: .chief, answersSignals: true, client: client,
                                          outbox: OutboxStore(), pairing: PairingStore(),
                                          onForget: {}, onMask: {}))
                    .toolbar(.hidden, for: .navigationBar)
            })
        case .lead, .noLead:
            return AnyView(NavigationStack {
                CommView(client: client, selected: true).toolbar(.hidden, for: .navigationBar)
            })
        case .working:
            return AnyView(WorkingSheet(client: client, session: chief, openHelper: { _ in })
                .background(Look.canvas))
        case .talk:
            return AnyView(VStack {
                Spacer()
                TalkPanel(words: "Check the trail search before Friday", held: true,
                          cancelling: false, send: {}, cancel: {})
            }.background(Look.canvas))
        case .micOff:
            return AnyView(VStack {
                Spacer()
                MicNotice(kind: .consent, sentence: MicNotice.consentLine, close: {})
            }.background(Look.canvas))
        case .picker:
            let leads = [
                LeadPicker.Lead(id: "", name: "Mira", slug: "mira", waiting: false,
                                line: "Trail search"),
                LeadPicker.Lead(id: "b", name: "Vex", slug: "vex", waiting: true,
                                line: "Asks you something"),
                LeadPicker.Lead(id: "c", name: "Cipher", slug: "cipher", waiting: false,
                                line: "Resting"),
            ]
            return AnyView(LeadPicker(leads: leads, shown: "", choose: { _ in }, open: {})
                .background(Look.canvas))
        }
    }

    private func render(_ scene: Scene, light: Bool, solid: Bool, to url: URL) throws {
        let client = try client(scene)
        defer { client.receipts.receipts.forEach { client.receipts.remove($0.id) } }
        let content = view(scene, client)
            .environmentObject(PhoneSheetRouter())
            .environmentObject(PhoneProjectChoice())
            .environment(\.lookOptions, LookOptions(solidBars: solid))
            .environment(\.signalGlassAllowed, !solid)
        let connected = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: connected)
        // The phone's own height: a shorter window puts the keyboard's block
        // over the field's buttons.
        window.frame = CGRect(x: 0, y: 0, width: scene.width,
                              height: connected.screen.bounds.height)
        window.windowLevel = .alert + 1
        window.overrideUserInterfaceStyle = light ? .light : .dark
        LookVariant.dress(window)
        window.rootViewController = UIHostingController(rootView: AnyView(content))
        window.makeKeyAndVisible()
        defer {
            _ = PhoneRouter.shared.takeQueue()
            window.endEditing(true)
            window.isHidden = true
            window.rootViewController = nil
            ChatChrome.shared.fieldOwner = ""
            ChatChrome.shared.jumpLabel = ""
            wait(0.3)
        }
        wait(1.2)
        if scene.scrolledUp, let scroll = chatScroll(window) {
            let probe = all(ChatPlaceProbe.View.self, in: window).first
            probe?.keeper?.touchedInTest = true
            scroll.setContentOffset(CGPoint(x: 0, y: 0), animated: false)
            wait(0.4)
            probe?.keeper?.touchedInTest = false
        }
        if scene.keyboard, let field = all(CyberTextView.self, in: window).first {
            // A stand-in of the keyboard's height, so the layout is the same
            // on every machine.
            field.inputView = UIView(frame: CGRect(x: 0, y: 0, width: scene.width,
                                                   height: Self.keyboard))
            field.becomeFirstResponder()
            wait(0.8)
        }
        if scene.full {
            ChatChrome.shared.standIn = "full"
            wait(0.8)
        }
        wait(0.8)
        let format = UIGraphicsImageRendererFormat()
        format.scale = window.screen.scale
        format.preferredRange = .standard
        let image = UIGraphicsImageRenderer(bounds: window.bounds, format: format).image { context in
            _ = window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
            guard scene.keyboard else { return }
            UIColor.systemGray3.setFill()
            context.fill(CGRect(x: 0, y: window.bounds.height - Self.keyboard,
                                width: window.bounds.width, height: Self.keyboard))
        }
        try XCTUnwrap(image.pngData()).write(to: url)
    }

    private func chatScroll(_ window: UIWindow) -> UIScrollView? {
        var view: UIView? = all(ChatPlaceProbe.View.self, in: window).first
        while let next = view, !(next is UIScrollView) { view = next.superview }
        return view as? UIScrollView
    }

    private func all<T: UIView>(_ type: T.Type, in view: UIView) -> [T] {
        var out: [T] = []
        if let hit = view as? T { out.append(hit) }
        for sub in view.subviews { out += all(type, in: sub) }
        return out
    }

    private func wait(_ seconds: TimeInterval) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
    }
}
