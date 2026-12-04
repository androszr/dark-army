import Foundation

/// The widget extension's stand-in for `BobPhone/IntentWrite.swift`.
///
/// The extension compiles `Shared/WriteIntents.swift` so a `Button(intent:)`
/// can name the intents, but it never runs them: every one is a
/// `LiveActivityIntent` or opens the app, and iOS performs those in the
/// app's process. This copy exists so the shared file links, and it holds
/// no pairing and reaches no network (`test_phone_widget.py`).
enum IntentWrite {
    @MainActor @discardableResult
    static func send(_ button: NeedsYouButtons.Button, sessionId: String,
                     requestId: String) async -> Bool { false }
}
