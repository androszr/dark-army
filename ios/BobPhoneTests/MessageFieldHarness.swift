import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// The real `MessageField` in a window of the test app, over a temporary
/// draft store. Nothing is started and nothing is paired.
@MainActor
final class MessageFieldHarness {
    final class Box: ObservableObject {
        @Published var focused = false
        @Published var full = false
        @Published var room: CGFloat = 500
    }

    private struct Host: View {
        @ObservedObject var box: Box
        let drafts: ChatDrafts

        var body: some View {
            VStack(spacing: 0) {
                Spacer(minLength: 0)
                MessageField(
                    drafts: drafts, key: ChatDrafts.chiefKey, name: "Chief Agent", chief: true,
                    status: "ready", questionOpen: false, macSilent: false, room: box.room,
                    armed: false, focused: $box.focused, full: $box.full,
                    send: {}, press: { _ in }, stop: {}, released: nil, finishTalk: {},
                    clearChat: {}, cancelled: {}, attach: { _, _, _ in }, retry: { _ in })
            }
        }
    }

    let box = Box()
    let drafts = ChatDrafts(directory: FileManager.default.temporaryDirectory
        .appendingPathComponent(UUID().uuidString, isDirectory: true))
    let window: UIWindow

    init(width: CGFloat, height: CGFloat = 800,
         size: UIContentSizeCategory = .large) throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: width, height: height)
        window.traitOverrides.preferredContentSizeCategory = size
        window.rootViewController = UIHostingController(rootView: Host(box: box, drafts: drafts))
        window.makeKeyAndVisible()
        // `width` is what the field may use. The iPhone Duo keeps 84 points
        // of its right side for itself, in a window of any width.
        let kept = window.safeAreaInsets
        window.frame.size.width = width + kept.left + kept.right
        settle()
    }

    func close() {
        window.endEditing(true)
        window.isHidden = true
        window.rootViewController = nil
    }

    /// A turn of `seconds`, then on until `done` holds (`SpokenScreen.wait`).
    func settle(_ seconds: TimeInterval = 0.4, until done: () -> Bool = { true }) {
        window.layoutIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
        SpokenScreen.wait {
            window.layoutIfNeeded()
            return done()
        }
    }

    var textView: CyberTextView? {
        func find(_ view: UIView) -> CyberTextView? {
            if let hit = view as? CyberTextView { return hit }
            return view.subviews.lazy.compactMap(find).first
        }
        return find(window)
    }

    /// The character count of every line but the last, as the view lays them.
    func fullLines(_ view: UITextView) -> [Int] {
        var out: [Int] = []
        let manager = view.layoutManager
        manager.ensureLayout(for: view.textContainer)
        manager.enumerateLineFragments(
            forGlyphRange: NSRange(location: 0, length: manager.numberOfGlyphs)
        ) { _, _, _, glyphs, _ in
            out.append(manager.characterRange(forGlyphRange: glyphs,
                                              actualGlyphRange: nil).length)
        }
        return Array(out.dropLast())
    }
}
