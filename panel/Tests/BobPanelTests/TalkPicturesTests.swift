import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// Pictures of the voice window, drawn only when `DARK_ARMY_LOOK_OUT` names a
/// folder (`DARK_ARMY_LOOK_DRAWINGS` names the signed-off drawings'). The
/// words are made up; there is no client and no microphone.
@MainActor
final class TalkPicturesTests: XCTestCase {
    private struct Shot {
        let name: String
        let state: TalkViewState
        let holds: String
        var scale: CGFloat = 1
        var solidToo = false
    }

    private var shots: [Shot] {
        let answer = "Two: pocket-weather needs a forecast source for its widget, and "
            + "trailhead-api wants to run the closures migration on staging."
        let long = "pocket-weather-forecast-notifications-for-trailhead-api is waiting on you. "
            + String(repeating: "Its closures migration has run on staging and the numbers hold. ",
                     count: 6)
        func bubble(_ text: String) -> TalkRules.Bubble {
            TalkRules.bubble(reply: text, maxLines: 4, maxChars: 320)
        }
        let largest = PanelScale.factor(PanelScale.steps.last!.percent)
        return [
            Shot(name: "talk-pill",
                 state: TalkViewState(phase: .listening,
                                      words: "which cards are waiting on me today", target: .chief),
                 holds: "which cards are waiting on me today"),
            Shot(name: "talk-bubble",
                 state: TalkViewState(phase: .reply, bubble: bubble(answer), target: .chief),
                 holds: "Open the chat", solidToo: true),
            Shot(name: "talk-asks",
                 state: TalkViewState(phase: .asking,
                                      bubble: TalkRules.Bubble(
                                          text: TalkRules.askingLine(.chief), truncated: false),
                                      target: .chief),
                 holds: "Answer the Chief Agent"),
            Shot(name: "talk-empty",
                 state: TalkViewState(phase: .empty, target: .chief),
                 holds: TalkRules.emptyLine),
            Shot(name: "talk-refused",
                 state: TalkViewState(phase: .refused, words: "which cards are waiting",
                                      message: "The Chief Agent did not open.", target: .chief,
                                      offersStart: true),
                 holds: "Start him"),
            Shot(name: "talk-long",
                 state: TalkViewState(phase: .reply, bubble: bubble(long), target: .chief),
                 holds: "pocket-weather-forecast", scale: largest),
        ]
    }

    func testDrawTheVoiceWindow() throws {
        let env = ProcessInfo.processInfo.environment
        guard let folder = env["DARK_ARMY_LOOK_OUT"], !folder.isEmpty else {
            throw XCTSkip("DARK_ARMY_LOOK_OUT names no folder")
        }
        _ = NSApplication.shared
        defer {
            TalkLevel.shared.set(0)
            DemoWindow.stopAccessibility()
        }
        let out = URL(fileURLWithPath: folder, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        let drawings = env["DARK_ARMY_LOOK_DRAWINGS"] ?? ""
        var rows = ""
        for shot in shots {
            for light in [false, true] {
                for solid in shot.solidToo ? [false, true] : [false] {
                    let model = TalkWindowModel()
                    model.state = shot.state
                    model.textScale = shot.scale
                    let level = TalkLevel()
                    level.set(0.8)
                    var look = LookOptions()
                    look.solidBars = solid
                    let isBubble = shot.state.phase == .reply || shot.state.phase == .asking
                    let view = Group {
                        if isBubble {
                            TalkBubbleView(model: model)
                        } else {
                            TalkPillView(model: model, level: level)
                        }
                    }
                    .environment(\.lookOptions, look)
                    let height = NSHostingView(rootView: view).fittingSize.height
                    let size = NSSize(width: TalkRules.windowWidth + 32, height: height + 32)
                    let window = DemoWindow(size: size,
                                            appearance: light ? .aqua : .darkAqua) {
                        view.padding(16)
                            .frame(maxWidth: .infinity, maxHeight: .infinity)
                            .background(Look.canvas)
                    }
                    window.settle(0.6)
                    let file = "\(shot.name)--\(light ? "light" : "dark")--\(solid ? "solid" : "glass").png"
                    try window.write(to: out.appendingPathComponent(file))
                    XCTAssertTrue(window.words().contains(shot.holds),
                                  "\(file): \(window.words())")
                    window.close()
                    DemoWindow.stopAccessibility()
                    let drawing = drawings.isEmpty ? "(no drawing folder given)"
                        : "<img src=\"\(drawings)/agents-chief-talk\(light ? "--light" : "").webp\">"
                    rows += "<h2>\(file)</h2><div class=row><img src=\"\(file)\">\(drawing)</div>"
                }
            }
        }
        let page = """
        <!doctype html><meta charset="utf-8"><title>The voice window</title>
        <style>body{font:13px -apple-system,sans-serif;background:#222;color:#eee;margin:20px}
        .row{display:flex;gap:16px;align-items:flex-start}
        .row img:first-child{width:392px}.row img+img{width:900px}</style>
        <h1>The voice window: built (left) beside the signed-off drawing (right)</h1>
        \(rows)
        """
        try page.write(to: out.appendingPathComponent("index.html"), atomically: true,
                       encoding: .utf8)
    }
}
