import SwiftUI
import UIKit
import XCTest

/// What VoiceOver finds on the Lock Screen card and the island: Deny and
/// Allow as their own named buttons, in that order, after the words.
@MainActor
final class LiveCardVoiceTests: XCTestCase {
    private var spokenBefore: Bool?

    override func setUp() async throws {
        spokenBefore = SpokenScreen.set(true)
        XCTAssertNotNil(spokenBefore, "the card's labels cannot be read")
    }

    override func tearDown() async throws {
        SpokenScreen.set(spokenBefore ?? false)
    }

    private var asking: NeedsYouAttributes.ContentState {
        .init(nickname: "Ledger", slug: "ledger", kind: "permission", work: "Run the tests",
              since: Date().timeIntervalSince1970 - 120, sessionId: "s-1", requestId: "r-1",
              toolClass: "bash", working: 3, needsYou: 1, standingBy: 0)
    }

    /// A fresh card has both buttons; an old one has its words and no button.
    func testAllowAndDenyAreTheirOwnNamedButtons() throws {
        let cards = try elements([false, true].map {
            NeedsYouLockScreenView(state: asking, stale: $0)
        })
        let (fresh, old) = (cards[0], cards[1])
        let buttons = fresh.filter { $0.traits.contains(.button) }.map(\.label)
        XCTAssertEqual(buttons, ["Deny, Ledger wants to run a command",
                                 "Allow, Ledger wants to run a command"],
                       "all elements: \(fresh.map(\.label))")
        XCTAssertEqual(old.filter { $0.traits.contains(.button) }.count, 0,
                       "all elements: \(old.map(\.label))")
        XCTAssertTrue(old.contains { $0.label.hasPrefix("Ledger wants to run a command") })
    }

    private struct Found { let label: String; let traits: UIAccessibilityTraits }

    /// What each view offers, all of them up before the one wait.
    private func elements(_ views: [some View]) throws -> [[Found]] {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let windows = views.map { view in
            let window = UIWindow(windowScene: scene)
            window.windowLevel = .alert + 1
            window.rootViewController = UIHostingController(rootView: view.frame(width: 360))
            window.makeKeyAndVisible()
            return window
        }
        defer {
            for window in windows {
                window.isHidden = true
                window.rootViewController = nil
            }
        }
        RunLoop.main.run(until: Date().addingTimeInterval(1.0))
        SpokenScreen.wait {
            windows.allSatisfy { window in
                var out: [Found] = []
                collect(window, into: &out, depth: 0)
                return !out.isEmpty
            }
        }
        return windows.map { window in
            var out: [Found] = []
            collect(window, into: &out, depth: 0)
            return out
        }
    }

    private func collect(_ object: NSObject, into out: inout [Found], depth: Int) {
        guard depth < 40 else { return }
        if object.isAccessibilityElement {
            out.append(Found(label: object.accessibilityLabel ?? "",
                             traits: object.accessibilityTraits))
            return
        }
        if let children = object.accessibilityElements as? [NSObject], !children.isEmpty {
            children.forEach { collect($0, into: &out, depth: depth + 1) }
            return
        }
        let count = object.accessibilityElementCount()
        if count != NSNotFound, count > 0 {
            for index in 0..<count {
                if let child = object.accessibilityElement(at: index) as? NSObject {
                    collect(child, into: &out, depth: depth + 1)
                }
            }
            return
        }
        (object as? UIView)?.subviews.forEach { collect($0, into: &out, depth: depth + 1) }
    }
}
