import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// + TERMINAL's three pure rules, driven with no window.
///
/// The point of `AdhocSpawn` is that the decision to draw the button is a
/// table rather than a `body`, so every way it can be absent is a case here.
final class AdhocTerminalTests: XCTestCase {

    private func project(_ root: String, _ label: String) -> EnrolledProject {
        EnrolledProject(root: root, label: label)
    }

    private var enrolledTwo: [EnrolledProject] {
        [project("/a/bob", "bob"), project("/a/other", "other")]
    }

    // MARK: - shouldOffer

    func testEverythingPresentOffersTheButton() {
        XCTAssertTrue(AdhocSpawn.shouldOffer(
            dispatchEnabled: true, enrollmentAvailable: true,
            enrolled: enrolledTwo, tools: ["claude", "codex"]))
    }

    func testLauncherSwitchedOffDrawsNothing() {
        XCTAssertFalse(AdhocSpawn.shouldOffer(
            dispatchEnabled: false, enrollmentAvailable: true,
            enrolled: enrolledTwo, tools: ["claude"]))
    }

    /// "The daemon did not say" and "nothing is enrolled" stay different
    /// answers — `Enrollment.available` is a stated field, and the button
    /// must not appear against a daemon that publishes no ledger at all.
    func testAnUnstatedEnrolmentLedgerDrawsNothing() {
        XCTAssertFalse(AdhocSpawn.shouldOffer(
            dispatchEnabled: true, enrollmentAvailable: false,
            enrolled: enrolledTwo, tools: ["claude"]))
    }

    func testNoEnrolledFolderDrawsNothing() {
        XCTAssertFalse(AdhocSpawn.shouldOffer(
            dispatchEnabled: true, enrollmentAvailable: true,
            enrolled: [], tools: ["claude"]))
    }

    func testNoLaunchableAssistantDrawsNothing() {
        XCTAssertFalse(AdhocSpawn.shouldOffer(
            dispatchEnabled: true, enrollmentAvailable: true,
            enrolled: enrolledTwo, tools: []))
    }

    // MARK: - candidates

    func testCandidatesKeepTheLedgersOwnOrder() {
        let out = AdhocSpawn.candidates(enrolledTwo)
        XCTAssertEqual(out.map(\.root), ["/a/bob", "/a/other"])
        XCTAssertEqual(out.map(\.label), ["bob", "other"])
    }

    func testCandidatesOfNothingIsNothing() {
        XCTAssertTrue(AdhocSpawn.candidates([]).isEmpty)
    }

    // MARK: - canStart

    func testStartNeedsBothAFolderAndAnAssistant() {
        XCTAssertTrue(AdhocSpawn.canStart(root: "/a/bob", tool: "claude"))
        XCTAssertFalse(AdhocSpawn.canStart(root: "", tool: "claude"))
        XCTAssertFalse(AdhocSpawn.canStart(root: "/a/bob", tool: ""))
        XCTAssertFalse(AdhocSpawn.canStart(root: "", tool: ""))
    }

    // MARK: - the wire

    // MARK: - the bar's "+"

    @MainActor
    func testTheButtonIsTheBarsSquare() {
        _ = NSApplication.shared
        let host = NSHostingView(rootView: AdhocTerminalButton(open: {}))
        host.layoutSubtreeIfNeeded()
        XCTAssertEqual(host.fittingSize.width, SettingsButton.hit)
        XCTAssertEqual(host.fittingSize.height, SettingsButton.hit)
    }

    @MainActor
    func testAPressOpensOnce() throws {
        _ = NSApplication.shared
        let enhanced = NSAccessibility.Attribute(rawValue: "AXEnhancedUserInterface")
        NSApp.accessibilitySetValue(true, forAttribute: enhanced)
        defer { NSApp.accessibilitySetValue(false, forAttribute: enhanced) }
        var opened = 0
        let host = NSHostingView(rootView: AdhocTerminalButton(open: { opened += 1 }))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 60, height: 60),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderFrontRegardless()
        defer { window.orderOut(nil) }
        // Looked for until it is built: a busy machine takes more than one turn.
        let pressed = PumpWait.until(step: 0.1) {
            var queue: [AnyObject] = [host]
            var index = 0
            while index < queue.count, index < 200 {
                let element = queue[index]
                index += 1
                if element.accessibilityPerformPress?() == true { return true }
                queue += (element.accessibilityChildren?() ?? nil ?? []).map { $0 as AnyObject }
            }
            return false
        }
        XCTAssertTrue(pressed)
        PumpWait.until { opened > 0 }
        PumpWait.turn(0.1)
        XCTAssertEqual(opened, 1)
    }
}
