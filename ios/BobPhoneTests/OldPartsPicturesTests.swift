import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// Pictures of the old parts, dark beside light
/// (`tools/phone_look_pictures.py --test OldPartsPicturesTests`), skipped
/// unless `DARK_ARMY_LOOK_OUT` is set. The client is never paired or started,
/// so nothing leaves the simulator, and every word is made up.
@MainActor
final class OldPartsPicturesTests: XCTestCase {

    private static let size = CGSize(width: 402, height: 874)

    func testRenderTheOldParts() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to render the old parts.")
        }
        let variant = env["DARK_ARMY_LOOK_VARIANT"] ?? "glass"
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        UIView.setAnimationsEnabled(false)
        defer { UIView.setAnimationsEnabled(true) }

        for (scheme, style) in [("dark", UIUserInterfaceStyle.dark), ("light", .light)] {
            for (name, view) in try shots(app: scheme == "light" ? .light : .dark) {
                try render(view, variant: variant, style: style,
                           to: out.appendingPathComponent("\(name)--\(scheme)--\(variant).png"))
            }
        }
    }

    /// `app` is the look of the page that opened a cover. Handed in: a cover's
    /// own page stands at the root here and would answer dark.
    private func shots(app: ColorScheme) throws -> [(String, AnyView)] {
        [("old-names", page(AnyView(OldNames()))),
         ("old-buttons", page(AnyView(OldButtons()))),
         ("old-fields", page(AnyView(OldFields()))),
         ("helper-screens", page(AnyView(HelperScreens()))),
         ("faces", page(AnyView(Faces()))),
         ("journey", page(AnyView(try Journey()))),
         ("map", try map()),
         ("typing", page(AnyView(Typing()))),
         ("terminal", try terminal(app: app)),
         ("picture", picture(app: app))]
    }

    private func page(_ view: AnyView) -> AnyView {
        AnyView(ScrollView { view.padding(16) }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Theme.canvas))
    }

    private func terminal(app: ColorScheme) throws -> AnyView {
        let client = PhoneClient()
        client.snapshot.board.terminalStreamSupported = true
        let agent = try JSONDecoder().decode(Agent.self, from: Data(
            #"{"session_id":"sample","nickname":"Mira"}"#.utf8))
        return AnyView(VStack(spacing: 0) {
            TerminalPagesHeader(entries: [], current: "sample", fallbackTitle: "Mira",
                                slug: "mira", face: .working, words: "Working",
                                close: {},
                                menu: [LookVerb(id: "chat", title: "Chat", symbol: "message",
                                                role: .plain) {}],
                                pick: { _ in })
                .terminalBar(app: app)
                .lookBarsOverDark(app: app)
                .padding(.horizontal, app == .light ? 8 : 14)
                .padding(.vertical, 8)
            PhoneTerminalPane(agent: agent, client: client, app: app, keyboardOnOpen: false)
        }
        .background(Look.canvas)
        .lookDarkPage())
    }

    /// Today's Map: the drawn one was called off, so this is what light shows.
    private func map() throws -> AnyView {
        let client = PhoneClient()
        func agent(_ id: String, _ name: String, _ extra: [String: Any] = [:]) -> [String: Any] {
            ["session_id": id, "nickname": name, "project": "pocket-weather",
             "provider": "claude", "ctx_used_pct": 40].merging(extra) { $1 }
        }
        func calls(_ station: String, _ seq: Int) -> [String: Any] {
            ["station_counts": [station: 3],
             "calls": [["seq": seq, "station": station, "tool": "Read", "end": "running"]]]
        }
        client.snapshot = try JSONDecoder().decode(Snapshot.self, from: JSONSerialization.data(
            withJSONObject: [
                "generated_at": Date().timeIntervalSince1970,
                "agents": ["running": [agent("s1", "Cipher", ["subagents": 2]), agent("s2", "Mira")],
                           "waiting": [agent("s3", "Vex")], "finished": [agent("s4", "Hex")]],
                "board": ["available": true, "cards": [
                    ["id": "c1", "title": "Draw the forecast offline", "session_id": "s1",
                     "column_name": "in_progress", "project": "pocket-weather"]]],
                "fleet_activity": [
                    "available": true,
                    "stations": [["id": "read", "label": "read"], ["id": "edit", "label": "edit"],
                                 ["id": "shell", "label": "shell"], ["id": "web", "label": "web"]],
                    "sessions": ["s1": calls("edit", 1), "s2": calls("shell", 2)]],
            ] as [String: Any]))
        return AnyView(FleetMapScreen(client: client, selected: true)
            .environmentObject(PhoneSheetRouter()))
    }

    private func picture(app: ColorScheme) -> AnyView {
        let client = PhoneClient()
        let size = CGSize(width: 360, height: 640)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let drawn = UIGraphicsImageRenderer(size: size, format: format).pngData { ctx in
            UIColor.systemTeal.setFill()
            ctx.fill(CGRect(origin: .zero, size: size))
            UIColor.systemYellow.setFill()
            ctx.cgContext.fillEllipse(in: CGRect(x: 80, y: 220, width: 200, height: 200))
        }
        var preview = ImagePreview()
        preview.available = true
        preview.format = "png"
        preview.name = "sample.png"
        preview.width = Int(size.width)
        preview.height = Int(size.height)
        preview.shownWidth = Int(size.width)
        preview.shownHeight = Int(size.height)
        preview.bytes = drawn.count
        preview.data = drawn.base64EncodedString()
        client.imageMemo.put(preview, session: "sample", path: "shots/sample.png")
        return AnyView(PicturePopup(
            client: client, pick: PicturePick(sessionId: "sample", path: "shots/sample.png"),
            app: app))
    }

    private func render(_ view: AnyView, variant: String, style: UIUserInterfaceStyle,
                        to url: URL) throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let before = scene.windows.first(where: \.isKeyWindow)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(origin: .zero, size: Self.size)
        window.windowLevel = .alert + 1
        window.overrideUserInterfaceStyle = style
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
        defer {
            (window.rootViewController as? UIHostingController<AnyView>)?.rootView
                = AnyView(EmptyView())
            wait(0.2)
            window.isHidden = true
            window.rootViewController = nil
            before?.makeKey()
            wait(0.1)
        }
        // Past the decrypting words and the field's first focus.
        wait(DecryptMotion.screenDuration + DecryptMotion.finalHold + 0.8)
        let format = UIGraphicsImageRendererFormat()
        format.scale = window.screen.scale
        format.preferredRange = .standard
        let image = UIGraphicsImageRenderer(bounds: window.bounds, format: format).image { _ in
            _ = window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
        try XCTUnwrap(image.pngData()).write(to: url)
    }

    private func wait(_ seconds: TimeInterval) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
    }
}

/// Every old name as a filled field with its name in `text`, then the text
/// colours as words on the three grounds.
private struct OldNames: View {
    private var fills: [(String, Color)] {
        [("canvas", Theme.canvas), ("surface", Theme.surface), ("raised", Theme.raised),
         ("card", Theme.card), ("field", Theme.field), ("line", Theme.line),
         ("control", Theme.control), ("accent", Theme.accent), ("accentInk", Theme.accentInk),
         ("attention", Theme.attention), ("danger", Theme.danger),
         ("needsYou", Theme.needsYou), ("onNeedsYou", Theme.onNeedsYou),
         ("muted", Theme.muted), ("subtle", Theme.subtle), ("text", Theme.text)]
    }

    private var words: [(String, Color)] {
        [("text", Theme.text), ("muted", Theme.muted), ("subtle", Theme.subtle),
         ("accent", Theme.accent), ("attention", Theme.attention), ("danger", Theme.danger),
         ("needsYou", Theme.needsYou)]
    }

    /// The colours that are inks: the name on them is the canvas, so it reads.
    private let inks: Set<String> = ["accent", "accentInk", "attention", "danger", "needsYou",
                                     "onNeedsYou", "muted", "subtle", "text", "control"]

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 6) {
                ForEach(fills, id: \.0) { name, fill in
                    VStack(alignment: .leading, spacing: 2) {
                        RoundedRectangle(cornerRadius: 6).fill(fill).frame(height: 18)
                            .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(Theme.control))
                        Text(name).font(Theme.mono(11)).foregroundStyle(Theme.text)
                    }
                }
            }
            ForEach(["canvas", "card", "raised"], id: \.self) { ground in
                VStack(alignment: .leading, spacing: 2) {
                    Text("on \(ground)").font(Theme.mono(11)).foregroundStyle(Theme.text)
                    ForEach(words, id: \.0) { name, ink in
                        Text("\(name): the quick brown fox").font(Theme.prose(13))
                            .foregroundStyle(ink)
                    }
                }
                .padding(8)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(ground == "canvas" ? Theme.canvas
                            : ground == "card" ? Theme.card : Theme.raised)
                .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(Theme.line))
            }
        }
    }
}

private struct OldButtons: View {
    private var buttons: some View {
        VStack(spacing: 8) {
            Button("Primary") {}.buttonStyle(AlarmOutline(variant: .primary))
            Button("Secondary") {}.buttonStyle(AlarmOutline(variant: .secondary))
            Button("Quiet") {}.buttonStyle(AlarmOutline(variant: .quiet))
            Button("Delete card") {}.buttonStyle(AlarmOutline(variant: .danger))
            Button("Answer now") {}.buttonStyle(AlarmOutline(color: Theme.needsYou))
            Button("Switched off") {}.buttonStyle(AlarmOutline(variant: .primary)).disabled(true)
            Button("Switched off") {}.buttonStyle(AlarmOutline(variant: .danger)).disabled(true)
        }
        .frame(maxWidth: .infinity)
    }

    var body: some View {
        VStack(spacing: 16) {
            buttons
            buttons
                .environment(\.signalVerbOnGlassBar, true)
                .padding(10)
                .glassBar()
        }
    }
}

private struct OldFields: View {
    @State private var words = "Words a person typed"
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            TextField("", text: .constant(""), prompt: Text("At rest").foregroundStyle(Look.muted)).foregroundStyle(Theme.text)
                .fieldWell(focused: false)
            TextField("In use", text: $words).foregroundStyle(Theme.text)
                .fieldWell(focused: true)
            Text("A tall field\nholds a few lines\nof what was typed")
                .foregroundStyle(Theme.text)
                .frame(minHeight: 90, alignment: .topLeading)
                .fieldWell(focused: false, multiline: true)
            TextField("", text: .constant(""), prompt: Text("Search plans").foregroundStyle(Look.muted)).foregroundStyle(Theme.text)
                .fieldWell(focused: false, glass: true)
        }
    }
}

private struct HelperScreens: View {
    private func banner(_ role: String, _ window: String) -> AgentBanner {
        var banner = AgentBanner(role: role)
        banner.window = window
        banner.tagline = "YOUR TESTS ARE GREEN. SO WHAT."
        banner.work = "Bug scan (sample)"
        return banner
    }

    var body: some View {
        VStack(spacing: 14) {
            AgentBannerMonitor(banner: banner("BUG AUDITOR", "adversarial"), live: .running,
                               order: 0, base: 13, mono: true)
            AgentBannerMonitor(banner: banner("INTEGRATION", "doors"), live: .done,
                               order: 1, base: 13, mono: true)
            AgentBannerMonitor(banner: banner("REVIEWER", "review"), live: .unknown,
                               order: 2, base: 13, mono: true)
            AgentBannerMonitor(banner: banner("VERIFIER", "acceptance"), live: .done,
                               order: 3, base: 13, mono: true)
        }
    }
}

/// The small faces, a face with no portrait too, in each state.
private struct Faces: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            ForEach(["cipher", "mira", "unknown"], id: \.self) { name in
                HStack(spacing: 14) {
                    PixelMark(character: name, state: .work, size: 44)
                    PixelMark(character: name, state: .sleep, size: 44)
                    PixelMark(character: name, state: .alert, size: 44)
                    PixelMark(character: name, state: .work)
                    Text(name).lookFont(.detail).foregroundStyle(Look.text)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// The journey, a run's own rail and the work report, every mark drawn.
private struct Journey: View {
    private let report: WorkReport.Parsed

    init() throws {
        report = try JSONDecoder().decode(WorkReport.Parsed.self, from: Data(#"""
            {"labelled":true,"cut":true,"asked":"Draw the forecast with no network.",
             "changed":["The last forecast is kept.","A grey cloud marks an old one."],
             "changed_total":4,"verified":["12 checks passed."],
             "unchecked":["Open the widget with the network off."],
             "why_not_automated":"Why not automated: it needs a real phone.",
             "card":"Moved to Done."}
            """#.utf8))
    }

    private let marks: [CardJourney.CheckMark] = [
        .init(id: 0, step: "tests", tone: .pass, text: "", label: "tests"),
        .init(id: 1, step: "bugs", tone: .warn, text: "", label: "bugs"),
        .init(id: 2, step: "plan", tone: .block, text: "", label: "plan"),
        .init(id: 3, step: "security", tone: .skipped, text: "", label: "security"),
        .init(id: 4, step: "repair", tone: .repair, text: "2", label: "repair"),
    ]

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Group {
                JourneyRail(steps: [.init(stage: .idea, mark: .passed, time: "4m"),
                                    .init(stage: .plan, mark: .passed, time: "12m"),
                                    .init(stage: .build, mark: .current, time: "48m"),
                                    .init(stage: .check, mark: .ahead, time: ""),
                                    .init(stage: .done, mark: .ahead, time: "")],
                            caption: "Assistant working \u{00B7} 48m", marks: marks)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .phoneTile()
            Group {
                JourneyRail(steps: [.init(stage: .idea, mark: .passed, time: "4m"),
                                    .init(stage: .plan, mark: .skipped, time: ""),
                                    .init(stage: .build, mark: .passed, time: "48m"),
                                    .init(stage: .check, mark: .stopped, time: "3m",
                                          diverted: ["no checks ran"]),
                                    .init(stage: .done, mark: .ahead, time: "")],
                            caption: nil, marks: marks)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .phoneTile()
            Group {
                RunRailView(rail: .init(kind: .reviewMerge, stops: [
                    .init(index: 0, label: "REVIEW", mark: .passed),
                    .init(index: 1, label: "FIX", mark: .stopped),
                    .init(index: 2, label: "MERGE", mark: .ahead),
                ], caption: "One check failed"))
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .phoneTile()
            PhoneWorkReportBlock(parsed: report, flagged: true, onOpenCheck: {})
        }
    }
}

private struct Typing: View {
    @State private var words = "Ship the fix after the tests"
    // Off until the field stands in a window: a field asked to take the
    // keyboard before that does not, and then draws no cursor.
    @State private var focused = false
    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            CyberTextField(text: $words, placeholder: "Message", focused: $focused,
                           font: CyberTextField.scaledMono(15), textColor: UIColor(Theme.text),
                           placeholderColor: UIColor(Theme.muted), fill: UIColor(Theme.well))
                .padding(10)
                .background(Theme.well)
                .onAppear {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { focused = true }
                }
            // One moment of the rain, drawn still.
            Canvas { ctx, size in
                CyberDockRain.paint(&ctx, size: size, cell: CGSize(width: 7.8, height: 17.5),
                                    ground: Theme.well, elapsed: 0.45)
            }
            .frame(height: 220)
            .background(Theme.well)
        }
    }
}
