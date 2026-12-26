import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The parts that still wear the old colour names, drawn with made-up data,
/// in light beside dark and on glass beside solid. The windows force dark, so
/// the parts are drawn, not whole windows. Written only when
/// `DARK_ARMY_LOOK_OUT` is set (`DARK_ARMY_LOOK_DRAWINGS` names the signed-off
/// drawings' folder).
@MainActor
final class OldPartsPicturesTests: XCTestCase {

    private static let size = NSSize(width: 760, height: 480)

    private struct Shot {
        let name: String
        /// The signed-off drawing to stand beside it, where there is one.
        var drawing: String? = nil
    }

    private let shots = [
        Shot(name: "old-names"), Shot(name: "old-buttons"), Shot(name: "old-glass"),
        Shot(name: "chat-marks"), Shot(name: "faces"),
        Shot(name: "terminal", drawing: "agents-terminal-tab"), Shot(name: "picture"),
    ]

    func testRenderPicturesOnRequest() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to write the old parts' pictures.")
        }
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        let drawings = env["DARK_ARMY_LOOK_DRAWINGS"].map { URL(fileURLWithPath: $0) }
        let sample = try samplePicture()
        defer { try? FileManager.default.removeItem(at: sample) }

        var rows: [String] = []
        for shot in shots {
            for solid in [false, true] {
                var pictures: [String] = []
                for dark in [true, false] {
                    let stem = "\(shot.name)--\(dark ? "dark" : "light")--\(solid ? "solid" : "glass")"
                    try draw(shot.name, dark: dark, solid: solid, sample: sample,
                             to: out.appendingPathComponent("\(stem).png"))
                    pictures.append("<div><h3>\(dark ? "dark" : "light")</h3><img src=\"\(stem).png\"></div>")
                }
                var beside = ""
                if let name = shot.drawing, let drawings {
                    beside = ["", "--light"].map {
                        "<div><h3>drawing</h3><img src=\"\(drawings.appendingPathComponent("\(name)\($0).webp").absoluteString)\"></div>"
                    }.joined()
                }
                rows.append("<h2>\(shot.name), \(solid ? "solid" : "glass")</h2><div class=row>\(pictures.joined())\(beside)</div>")
            }
        }
        let html = """
        <!doctype html><meta charset="utf-8"><title>Old parts, light beside dark</title>
        <style>body{font:13px -apple-system,sans-serif;background:#777;color:#111;margin:20px}
        .row{display:flex;gap:16px;align-items:flex-start;flex-wrap:wrap}.row>div{width:48%}
        img{width:100%}</style>
        <h1>Old parts: dark beside light, with the signed-off drawing where there is one</h1>
        \(rows.joined(separator: "\n"))
        """
        try html.write(to: out.appendingPathComponent("index.html"), atomically: true,
                       encoding: .utf8)
        let written = try FileManager.default.contentsOfDirectory(atPath: out.path)
            .filter { $0.hasSuffix(".png") }
        XCTAssertGreaterThanOrEqual(written.count, shots.count * 4)
    }

    /// A made-up picture to hang in the full-size viewer.
    private func samplePicture() throws -> URL {
        let image = NSImage(size: NSSize(width: 420, height: 280))
        image.lockFocus()
        NSColor.systemTeal.setFill()
        NSRect(x: 0, y: 0, width: 420, height: 280).fill()
        NSColor.systemYellow.setFill()
        NSBezierPath(ovalIn: NSRect(x: 150, y: 80, width: 120, height: 120)).fill()
        image.unlockFocus()
        let data = try XCTUnwrap(image.tiffRepresentation
            .flatMap { NSBitmapImageRep(data: $0) }?
            .representation(using: .png, properties: [:]))
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent("old-parts-\(UUID().uuidString).png")
        try data.write(to: url)
        return url
    }

    private func draw(_ shot: String, dark: Bool, solid: Bool, sample: URL,
                      to url: URL) throws {
        // Never started: it asks port 0 and reads no running Dark Army. Not
        // visible, so nothing blinks while the picture is taken.
        let client = DaemonClient()
        client.visible = false
        if shot == "picture" {
            ChatPictureViewer.shared.open([sample.path], at: 0, from: "agent", guarded: [])
        }
        defer { if shot == "picture" { ChatPictureViewer.shared.close() } }
        let window = DemoWindow(size: Self.size, appearance: dark ? .darkAqua : .aqua) {
            self.part(shot, client: client)
                .frame(width: Self.size.width, height: Self.size.height, alignment: .topLeading)
                .background(Theme.canvas)
                .environment(\.signalGlassAllowed, !solid)
        }
        defer { window.close() }
        window.settle(shot == "picture" ? 1.0 : 0.5)
        if shot == "terminal" {
            let terminal = every(window.host).compactMap { $0 as? PaneTerminalView }.first
            let coordinator = terminal?.terminalDelegate as? NativeTerminalHost.Coordinator
            try XCTUnwrap(coordinator, "the pane drew no terminal").onNote(
                "A made-up note: this terminal is not open yet.")
            window.settle(0.3)
        }
        try window.write(to: url)
    }

    private func every(_ view: NSView) -> [NSView] {
        [view] + view.subviews.flatMap(every)
    }

    @ViewBuilder
    private func part(_ shot: String, client: DaemonClient) -> some View {
        switch shot {
        case "old-names": names
        case "old-buttons": buttons
        case "old-glass": glass
        case "chat-marks": chatMarks
        case "faces": faces
        case "terminal":
            TerminalPane(agent: Agent.stub(sessionId: "made-up-session"), client: client)
        default:
            ZStack {
                VStack(alignment: .leading, spacing: 8) {
                    Text("A page under the picture").foregroundStyle(Theme.text)
                    Text("made-up words").foregroundStyle(Theme.muted)
                }
                .padding(20)
                ChatPictureLayer()
            }
        }
    }

    private var names: some View {
        let fields: [(String, Color)] = [
            ("canvas", Theme.canvas), ("surface", Theme.surface), ("card", Theme.card),
            ("raised", Theme.raised), ("field", Theme.field), ("line", Theme.line),
            ("control", Theme.control), ("accent", Theme.accent), ("needsYou", Theme.needsYou),
        ]
        let words: [(String, Color)] = [
            ("text", Theme.text), ("muted", Theme.muted), ("subtle", Theme.subtle),
            ("accent", Theme.accent), ("control", Theme.control),
            ("attention", Theme.attention), ("danger", Theme.danger),
            ("needsYou", Theme.needsYou),
        ]
        return VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 6) {
                ForEach(fields, id: \.0) { name, colour in
                    VStack(spacing: 3) {
                        RoundedRectangle(cornerRadius: 6).fill(colour).frame(width: 70, height: 40)
                            .overlay(RoundedRectangle(cornerRadius: 6).stroke(Theme.line))
                        Text(name).font(Theme.mono(10)).foregroundStyle(Theme.text)
                    }
                }
            }
            HStack(spacing: 8) {
                Text("onNeedsYou").foregroundStyle(Theme.onNeedsYou)
                    .padding(6).background(Capsule().fill(Theme.needsYou))
                Text("accentInk").foregroundStyle(Theme.accentInk)
                    .padding(6).background(Capsule().fill(Theme.accent))
            }
            .font(Theme.prose(12, weight: .semibold))
            HStack(alignment: .top, spacing: 8) {
                ForEach([("canvas", Theme.canvas), ("card", Theme.card),
                         ("raised", Theme.raised)], id: \.0) { ground, colour in
                    VStack(alignment: .leading, spacing: 6) {
                        Text("on \(ground)").foregroundStyle(Theme.text)
                        ForEach(words, id: \.0) { name, ink in
                            Text("\(name): a made-up line").foregroundStyle(ink)
                        }
                    }
                    .font(Theme.prose(13))
                    .padding(10)
                    .background(RoundedRectangle(cornerRadius: 8).fill(colour))
                    .overlay(RoundedRectangle(cornerRadius: 8).stroke(Theme.line))
                }
            }
        }
        .padding(20)
    }

    private var buttons: some View {
        let kinds: [(String, AlarmOutline.Variant)] = [
            ("primary", .primary), ("secondary", .secondary), ("quiet", .quiet),
            ("danger", .danger),
        ]
        return VStack(alignment: .leading, spacing: 12) {
            ForEach(kinds, id: \.0) { name, variant in
                HStack(spacing: 12) {
                    Button("\(name), live") {}.buttonStyle(AlarmOutline(variant: variant))
                    Button("\(name), held") {}.buttonStyle(AlarmOutline(variant: variant))
                        .disabled(true)
                }
            }
            HStack(spacing: 12) {
                Button("Capsule") {}.buttonStyle(GlassCapsuleButtonStyle())
                Button("Capsule, the verb") {}
                    .buttonStyle(GlassCapsuleButtonStyle(prominent: true))
                Button("Capsule, needs you") {}
                    .buttonStyle(GlassCapsuleButtonStyle(tint: .needsYou))
            }
            HStack(spacing: 12) {
                Button("Outline") {}.buttonStyle(GlassOutlineButtonStyle())
                Button("Outline, the verb") {}
                    .buttonStyle(GlassOutlineButtonStyle(prominent: true))
                Button("Outline, held") {}.buttonStyle(GlassOutlineButtonStyle())
                    .disabled(true)
            }
        }
        .padding(20)
    }

    private var glass: some View {
        let tints: [(String, GlassTint)] = [
            ("plain", .none), ("accent", .accent), ("needs you", .needsYou), ("well", .well),
        ]
        return VStack(alignment: .leading, spacing: 14) {
            ForEach(tints, id: \.0) { name, tint in
                VStack(alignment: .leading, spacing: 4) {
                    Text("Words on the \(name) glass").foregroundStyle(Theme.text)
                    Text("and a quieter line").foregroundStyle(Theme.muted)
                }
                .padding(12)
                .frame(width: 320, alignment: .leading)
                .signalGlass(in: RoundedRectangle(cornerRadius: 12), tint: tint)
            }
            VStack(alignment: .leading, spacing: 8) {
                Text("A pane").foregroundStyle(Theme.text)
                Text("a chip inside it")
                    .foregroundStyle(Theme.accent)
                    .padding(.horizontal, 12)
                    .padding(.vertical, 6)
                    .glassCapsule(tint: .accent)
            }
            .padding(12)
            .frame(width: 320, alignment: .leading)
            .glassPane()
        }
        .font(Theme.prose(13))
        .padding(20)
    }

    private struct RainMoment: View {
        @Environment(\.colorScheme) private var scheme

        var body: some View {
            let atlas = CommMatrixRain.atlas(font: Theme.mono(CommMatrixRain.glyphSize),
                                             head: Theme.text, trail: CommChatLook.cyber,
                                             scheme: scheme)
            Canvas { context, size in
                CommMatrixRain.paint(&context, size: size, time: 100, atlas: atlas)
            }
        }
    }

    private var chatMarks: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Working: reading made-up.swift").foregroundStyle(CommChatLook.cyber)
            Text("Your turn").foregroundStyle(CommChatLook.turn)
            HStack(spacing: 10) {
                CommChatClock(ts: 1_800_000_000, mine: true)
                CommChatClock(ts: 1_800_000_000, mine: false)
            }
            RainMoment().frame(width: 700, height: 340)
        }
        .font(Theme.mono(13, weight: .semibold))
        .padding(20)
    }

    private var faces: some View {
        VStack(alignment: .leading, spacing: 18) {
            ForEach(["cipher", "made-up"], id: \.self) { character in
                HStack(spacing: 18) {
                    ForEach([Cast.State.work, .sleep, .alert], id: \.self) { state in
                        PixelMark(character: character, state: state, size: 48)
                        AvatarView(character: character, state: state, size: 72)
                    }
                    Text(character).foregroundStyle(Theme.muted)
                }
            }
        }
        .font(Theme.prose(13))
        .padding(20)
    }
}
