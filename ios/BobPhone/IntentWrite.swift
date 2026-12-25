import Foundation
import UIKit
import WidgetKit

/// The app's half of `Shared/WriteIntents.swift`: what runs when iOS runs a
/// `LiveActivityIntent` in this process.
///
/// A write is exactly the banner's press — the one verb through
/// `LockScreenActions.perform` → `PhoneClient.lockScreenWrite`, on the
/// pairing in this process's Keychain — after the same id-shape check the
/// banner makes. An id out of shape, or no pairing, sends nothing. The Mac
/// re-checks everything (a gone ask answers "no longer open"). The
/// widget's own copy of the note then drops its buttons at once, so a
/// second press on the same tile cannot repeat the verb.
enum IntentWrite {
    /// Whether protected data (the device's data-protection keys) is
    /// available right now; a seam so a test can say "locked".
    @MainActor static var protectedDataAvailable: () -> Bool = {
        UIApplication.shared.isProtectedDataAvailable
    }

    /// The fail-closed gate, pure: the pairing's Keychain item is readable
    /// after the first unlock even on a locked phone, so the intent's own
    /// `.requiresAuthentication` is not the only wall — a write with
    /// protected data unavailable sends nothing.
    static func mayWrite(protectedDataAvailable: Bool) -> Bool {
        protectedDataAvailable
    }

    /// Whether a write's result means the Mac took it. `LockScreenActions
    /// .perform` answers a `Bool` once the banner work lands; until then it
    /// answers nothing, which reads as landed (the old behaviour).
    static func landed(_ result: Any) -> Bool {
        (result as? Bool) ?? true
    }

    /// Where a press that did or did not land is said; a seam for the tests.
    @MainActor static var notify: (_ landed: Bool, _ press: LockScreenActions.Press,
                                   _ userInfo: [AnyHashable: Any]) async -> Void = {
        await AnswerNotice.after(landed: $0, press: $1, userInfo: $2)
    }

    /// Returns whether the write landed. False is a send that failed or a
    /// locked phone, and either is said (`AnswerNotice`); ids out of shape
    /// send and say nothing.
    @MainActor @discardableResult
    static func send(_ button: NeedsYouButtons.Button, sessionId: String,
                     requestId: String) async -> Bool {
        guard let press = press(button, sessionId: sessionId, requestId: requestId)
        else { return false }
        var sent = false
        if mayWrite(protectedDataAvailable: protectedDataAvailable()) {
            let result: Any = await LockScreenActions.perform(press)
            sent = landed(result)
        }
        // Awaited: the intent's process may be suspended straight after.
        await notify(sent, press, ["session_id": sessionId])
        if sent { settleTile(sessionId: sessionId, requestId: requestId) }
        return sent
    }

    /// The press a button means, or nil when the ids are out of shape. Pure.
    static func press(_ button: NeedsYouButtons.Button, sessionId: String,
                      requestId: String) -> LockScreenActions.Press? {
        let offered = NeedsYouButtons.offered(
            kind: button == .acknowledge ? "attention" : "permission",
            sessionId: sessionId, requestId: requestId)
        guard offered.contains(button) else { return nil }
        let write = NeedsYouButtons.write(button, sessionId: sessionId,
                                          requestId: requestId)
        return LockScreenActions.Press(action: write.action, fields: write.fields)
    }

    /// The tile's note stops offering the item just answered.
    @MainActor
    private static func settleTile(sessionId: String, requestId: String) {
        guard var note = FleetSummary.load(), let top = note.top,
              top.sessionId == sessionId, requestId.isEmpty || top.requestId == requestId
        else { return }
        note.top = nil
        _ = note.store()
        WidgetCenter.shared.reloadTimelines(ofKind: "BobFleetTile")
    }
}
