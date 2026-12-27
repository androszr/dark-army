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
            for (name, view) in try shots() {
                try render(view, variant: variant, style: style,
                           to: out.appendingPathComponent("\(name)--\(scheme)--\(variant).png"))
            }
        }
    }

    private func shots() throws -> [(String, AnyView)] {
        [("old-names", page(AnyView(OldNames()))),
         ("old-buttons", page(AnyView(OldButtons()))),
         ("old-fields", page(AnyView(OldFields()))),
         ("helper-screens", page(AnyView(HelperScreens()))),
         ("typing", page(AnyView(Typing()))),
         ("terminal", try terminal()),
         ("picture", picture())]
    }

    private func page(_ view: AnyView) -> AnyView {
        AnyView(ScrollView { view.padding(16) }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Theme.canvas))
    }

    private func terminal() throws -> AnyView {
        let client = PhoneClient()
        client.snapshot.board.terminalStreamSupported = true
        let agent = try JSONDecoder().decode(Agent.self, from: Data(
            #"{"session_id":"sample","nickname":"Mira"}"#.utf8))
        return AnyView(PhoneTerminalPane(agent: agent, client: client, keyboardOnOpen: false))
    }

    private func picture() -> AnyView {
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
        return AnyView(PicturePopup(client: client,
                                    pick: PicturePick(sessionId: "sample",
                                                      path: "shots/sample.png")))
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
            TextField("At rest", text: .constant("")).foregroundStyle(Theme.text)
                .fieldWell(focused: false)
            TextField("In use", text: $words).foregroundStyle(Theme.text)
                .fieldWell(focused: true)
            Text("A tall field\nholds a few lines\nof what was typed")
                .foregroundStyle(Theme.text)
                .frame(minHeight: 90, alignment: .topLeading)
                .fieldWell(focused: false, multiline: true)
            TextField("Search plans", text: .constant("")).foregroundStyle(Theme.text)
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
