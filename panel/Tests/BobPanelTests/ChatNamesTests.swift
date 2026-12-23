import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// Names drawn in place of codes in the Mac chat's one run of text
/// (`ChatProse.applyNames`): the press attribute, the fence left alone and the
/// ranges that move with a longer name.
@MainActor
final class ChatNamesTests: XCTestCase {
    private let tiles = CommChat.NameRef(code: "3c4112cd", kind: "card",
                                         id: "3c4112cdfull", name: "A much longer card name")

    private func text(_ source: String, plain: Bool = false,
                      titles: [String: String] = [:])
        -> (NSAttributedString, [ChatProse.Code]) {
        guard case .text(let text, let codes)? = ChatProse.segments(
            source, base: 13, plain: plain, names: [tiles], titles: titles).first else {
            XCTFail("expected one text segment")
            return (NSAttributedString(), [])
        }
        return (text, codes)
    }

    func testANameIsDrawnAndPressable() {
        let (drawn, _) = text("Start `3c4112cd` now.")
        XCTAssertEqual(drawn.string, "Start A much longer card name now.")
        let at = (drawn.string as NSString).range(of: "A much").location
        XCTAssertEqual(drawn.attribute(.chatCard, at: at, effectiveRange: nil) as? String,
                       "3c4112cdfull")
        XCTAssertNotNil(drawn.attribute(.link, at: at, effectiveRange: nil))
        // The code span's face goes with its backticks.
        XCTAssertEqual(drawn.attribute(.font, at: at, effectiveRange: nil) as? NSFont,
                       drawn.attribute(.font, at: 0, effectiveRange: nil) as? NSFont)
    }

    func testAPressOnANameOpensItsCardAndAWrittenLinkOpensNothing() {
        var opened: [String] = []
        let coordinator = ChatProseRun.Coordinator()
        coordinator.onOpenCard = { opened.append($0) }
        let view = NSTextView()
        let (drawn, _) = text("Start 3c4112cd, [press](darkarmy-card:other).")
        view.textStorage?.setAttributedString(drawn)
        let at = (drawn.string as NSString).range(of: "A much").location
        XCTAssertTrue(coordinator.textView(view, clickedOnLink: URL(string: "darkarmy-card:x")!,
                                           at: at))
        XCTAssertEqual(opened, ["3c4112cdfull"])
        let written = (drawn.string as NSString).range(of: "press").location
        XCTAssertTrue(coordinator.textView(view, clickedOnLink: URL(string: "darkarmy-card:other")!,
                                           at: written))
        XCTAssertEqual(opened, ["3c4112cdfull"])
    }

    func testAWrittenLinkOfThatKindDoesNothing() {
        let (drawn, _) = text("[press](darkarmy-card:abc)")
        XCTAssertEqual(drawn.string, "press")
        XCTAssertNil(drawn.attribute(.link, at: 0, effectiveRange: nil))
        XCTAssertNil(drawn.attribute(.chatCard, at: 0, effectiveRange: nil))
    }

    func testAFenceIsUntouchedAndItsRangeMovesWithTheNameAboveIt() {
        let (drawn, codes) = text("See 3c4112cd.\n\n```\nrm 3c4112cd\n```")
        XCTAssertTrue(drawn.string.contains("rm 3c4112cd"))
        let code = try? XCTUnwrap(codes.first)
        // A fence's range may run one past the end (the last newline is cut),
        // so it is read the way the text view reads it.
        let all = NSRange(location: 0, length: drawn.length)
        let fenced = code.map {
            (drawn.string as NSString).substring(with: NSIntersectionRange($0.range, all))
        } ?? ""
        XCTAssertTrue(fenced.contains("rm 3c4112cd"), fenced)
        XCTAssertFalse(fenced.contains("See"))
    }

    func testAPersonsOwnWordsAreNamedAndTheBoardsTitleWins() {
        let (drawn, _) = text("is 3c4112cd done", plain: true,
                              titles: ["3c4112cdfull": "Newer"])
        XCTAssertEqual(drawn.string, "is Newer done")
    }

    /// A card renamed to a longer title while its message is on screen: the
    /// remembered size goes with the old title.
    func testARenamedCardIsMeasuredAgain() {
        final class Board: ObservableObject { @Published var title = "Short" }
        struct Host: View {
            @ObservedObject var board: Board
            let name: CommChat.NameRef
            let selection = CommTranscriptSelection()
            var body: some View {
                let titles = [name.id: board.title]
                ChatProseView(source: "Start 3c4112cd", base: 13, messageId: 1,
                              selection: selection, names: [name], titles: titles)
                    .equatable()
                    .measuredOnce(ChatProse.measureKey("Start 3c4112cd", [name], titles))
                    .frame(width: 120)
                    .fixedSize()
            }
        }
        let board = Board()
        let host = NSHostingView(rootView: Host(board: board, name: tiles))
        let short = host.fittingSize.height
        board.title = "A card whose title is long enough for four lines"
        XCTAssertTrue(PumpWait.until { host.fittingSize.height > short + 20 },
                      "the message kept the height of its old title")
    }

    /// A new naming closure on each pass must not redraw a settled message.
    func testAnUnchangedNamingDoesNotDrawTheMessageAgain() {
        final class Count { var applied = 0 }
        final class Beat: ObservableObject {
            @Published var n = 0
            @Published var key = "same"
        }
        struct Host: View {
            @ObservedObject var beat: Beat
            let count: Count
            var body: some View {
                VStack {
                    Text("\(beat.n)")
                    MarkdownText(source: "plain words", base: 13).equatable()
                        .environment(\.markdownNaming, MarkdownNaming(key: beat.key) {
                            count.applied += 1
                            return $0
                        })
                        .environment(\.openURL, OpenURLAction { _ in .handled })
                }
            }
        }
        let beat = Beat(), count = Count()
        let host = NSHostingView(rootView: Host(beat: beat, count: count))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 300, height: 200),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderFront(nil)
        defer { window.orderOut(nil) }
        func settle() {
            for _ in 0..<10 { host.layoutSubtreeIfNeeded(); PumpWait.turn(0.02) }
        }
        settle()
        // One warm-up pass: the window's first update may draw once more.
        beat.n = 1
        settle()
        let first = count.applied
        XCTAssertGreaterThan(first, 0)
        for n in 2...6 { beat.n = n; settle() }
        XCTAssertEqual(count.applied, first)
        // The control: names that did change are drawn.
        beat.key = "other"
        settle()
        XCTAssertGreaterThan(count.applied, first)
    }

    func testASelectionCopiesTheBoardsTitle() {
        let bubble = CommChat.Bubble(id: 1, role: .agent, text: "Start 3c4112cd", ts: 0,
                                     lastSeq: 1, names: [tiles])
        XCTAssertTrue(CommTranscript.copyText([bubble], in: 1...1, name: "Lead",
                                              titles: [tiles.id: "Newer"])
            .contains("Start Newer"))
    }

    func testASelectionCopiesWhatIsOnScreen() {
        let bubble = CommChat.Bubble(id: 1, role: .agent, text: "Start 3c4112cd", ts: 0,
                                     lastSeq: 1, names: [tiles])
        XCTAssertTrue(CommTranscript.copyText([bubble], in: 1...1, name: "Lead")
            .contains("Start A much longer card name"))
        XCTAssertEqual(CommChat.runMarkdown([bubble], endingAt: 0), "Start 3c4112cd")
    }
}
