import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The New look page, drawn. The solid renders always run; the pictures
/// beside the signed-off drawings are written when `DARK_ARMY_LOOK_OUT` is
/// set (`DARK_ARMY_LOOK_DRAWINGS` names the drawings' folder).
@MainActor
final class NewLookRenderTests: XCTestCase {

    private func prepare() {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
    }

    private func page(_ state: NewLookState, scrolls: Bool = true) -> NewLookView {
        NewLookView(state: state, scrolls: scrolls, setAlwaysDark: { _ in })
    }

    private func draw(_ state: NewLookState, size: NSSize, offset: CGFloat = 0,
                      to url: URL) throws {
        // A still picture: nothing blinks, so the loading caret is lit.
        state.onScreen = false
        let window = DemoWindow(size: size, appearance: state.dark ? .darkAqua : .aqua) {
            self.page(state, scrolls: false)
                .fixedSize(horizontal: false, vertical: true)
                .frame(width: size.width, height: size.height, alignment: .top)
                .offset(y: -offset)
                .background(Look.canvas)
                .environment(\.colorScheme, state.dark ? .dark : .light)
        }
        defer { window.close() }
        window.settle(0.6)
        try window.write(to: url)
    }

    private func height(_ state: NewLookState, width: CGFloat) -> NSSize {
        let host = NSHostingController(rootView: page(state, scrolls: false))
        return host.sizeThatFits(in: NSSize(width: width, height: 20_000))
    }

    /// The value this machine draws: Increase Contrast has its own two sets.
    private func drawn(_ colour: LookColor, dark: Bool) -> LookRGBA {
        if NSWorkspace.shared.accessibilityDisplayShouldIncreaseContrast {
            return dark ? colour.darkContrast : colour.lightContrast
        }
        return dark ? colour.dark : colour.light
    }

    /// How many pixels of `url` are `value`, within three levels a channel.
    private func pixels(of value: LookRGBA, in url: URL) throws -> Int {
        let rep = try XCTUnwrap(NSBitmapImageRep(data: Data(contentsOf: url)))
        let want = [Int((value.hex >> 16) & 0xFF), Int((value.hex >> 8) & 0xFF),
                    Int(value.hex & 0xFF)]
        var count = 0
        for y in stride(from: 0, to: rep.pixelsHigh, by: 3) {
            for x in stride(from: 0, to: rep.pixelsWide, by: 3) {
                var pixel = [Int](repeating: 0, count: 5)
                rep.getPixel(&pixel, atX: x, y: y)
                if zip(want, pixel).allSatisfy({ abs($0 - $1) <= 3 }) { count += 1 }
            }
        }
        return count
    }

    func testEveryPartDrawsSolidInDarkAndLight() throws {
        prepare()
        let folder = FileManager.default.temporaryDirectory
            .appendingPathComponent("new-look-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        XCTAssertEqual(NewLookState.Part.allCases.map(\.title),
                       ["Toolbar", "Buttons", "Question", "Messages", "Undo", "Look"])
        for dark in [true, false] {
            for part in NewLookState.Part.allCases {
                let state = NewLookState(dark: dark)
                state.part = part
                state.options.solidBars = true
                let url = folder.appendingPathComponent("\(part.rawValue)-\(dark).png")
                try draw(state, size: NSSize(width: 900, height: 700), to: url)
                let canvas = drawn(Look.canvas, dark: dark)
                XCTAssertGreaterThan(try pixels(of: canvas, in: url), 2000,
                                     "\(part) \(dark): the canvas is that set's colour")
                if part == .toolbar {
                    let bar = drawn(Look.bar, dark: dark)
                    XCTAssertGreaterThan(try pixels(of: bar, in: url), 500,
                                         "\(dark): a solid bar is the set's bar colour")
                }
            }
        }
    }

    func testNothingIsWiderThanTheWindowAtItsSmallest() {
        prepare()
        for part in NewLookState.Part.allCases {
            let state = NewLookState(dark: true)
            state.part = part
            XCTAssertLessThanOrEqual(height(state, width: NewLookWindowMetrics.minWidth).width,
                                     NewLookWindowMetrics.minWidth, "\(part)")
        }
    }

    // MARK: - the pictures, on request

    private struct Shot {
        let name: String
        let part: NewLookState.Part
        /// Which signed-off sheet shows this part.
        let sheet: String
        var held = false
    }

    func testRenderPicturesOnRequest() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to write the New look pictures.")
        }
        prepare()
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        let drawings = env["DARK_ARMY_LOOK_DRAWINGS"].map { URL(fileURLWithPath: $0) }
        let shots = [
            Shot(name: "toolbar", part: .toolbar, sheet: "el-sheet"),
            Shot(name: "buttons", part: .buttons, sheet: "el-sheet"),
            Shot(name: "question", part: .question, sheet: "el-sheet-2"),
            Shot(name: "question-undo", part: .question, sheet: "el-sheet-2", held: true),
            Shot(name: "messages", part: .messages, sheet: "el-sheet-2"),
            Shot(name: "undo", part: .undo, sheet: "el-sheet-2"),
            Shot(name: "look", part: .look, sheet: "el-sheet"),
        ]
        var rows: [String] = []
        for shot in shots {
            for dark in [true, false] {
                for solid in [false, true] {
                    let state = NewLookState(dark: dark)
                    state.part = shot.part
                    state.options.solidBars = solid
                    let stem = "\(shot.name)--\(dark ? "dark" : "light")--\(solid ? "solid" : "glass")"
                    let size = NSSize(width: 1100, height: 900)
                    let tall = height(state, width: size.width).height > size.height
                    var files = ["\(stem).png"]
                    // Held just before the picture: it shows the real five
                    // seconds, and is dropped below before they end.
                    if shot.held { state.choose(NewLookState.answers[0]) }
                    try draw(state, size: size, to: out.appendingPathComponent(files[0]))
                    if tall {
                        files.append("\(stem)-2.png")
                        try draw(state, size: size, offset: size.height,
                                 to: out.appendingPathComponent(files[1]))
                    }
                    state.presses.undo()
                    let sheet = dark ? shot.sheet : "\(shot.sheet)--light"
                    let drawing = drawings.map {
                        "<img src=\"\($0.appendingPathComponent("\(sheet).webp").absoluteString)\">"
                    } ?? "(no drawing folder given)"
                    let pictures = files.map { "<img src=\"\($0)\">" }.joined()
                    rows.append("<h2>\(stem)</h2><div class=row><div>\(pictures)</div><div>\(drawing)</div></div>")
                }
            }
        }
        let html = """
        <!doctype html><meta charset="utf-8"><title>New look, step 1</title>
        <style>body{font:13px -apple-system,sans-serif;background:#222;color:#eee;margin:20px}
        .row{display:flex;gap:16px;align-items:flex-start}.row>div{width:50%}
        img{width:100%;margin-bottom:8px}</style>
        <h1>New look: built (left) beside the signed-off sheet (right)</h1>
        \(rows.joined(separator: "\n"))
        """
        try html.write(to: out.appendingPathComponent("index.html"), atomically: true,
                       encoding: .utf8)
        let written = try FileManager.default.contentsOfDirectory(atPath: out.path)
            .filter { $0.hasSuffix(".png") }
        XCTAssertGreaterThanOrEqual(written.count, 28)
    }
}
