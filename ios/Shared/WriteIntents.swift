import AppIntents
import Foundation

/// Buttons without opening the app: which write a waiting subject offers,
/// and the App Intents the Live Activity, the Needs-you tile and the
/// controls press.
///
/// Compiled into the app, the widget extension and the widget tests. No
/// pairing, no Keychain, no network is reachable from here: a write intent
/// is a `LiveActivityIntent`, which iOS runs **in the app's process** where
/// the pairing lives, and its `perform` hands one verb to `IntentWrite`
/// (`BobPhone/IntentWrite.swift` in the app; an inert stand-in in the
/// widget, which never runs it). The app then makes the one write the
/// banner's buttons make — `LockScreenActions.perform` — and the Mac
/// re-checks the pairing, the lease and the verb as it does for any press.
/// Every write demands the device unlock (`authenticationPolicy`), which
/// replaces the arm / confirm step the same way the banner's
/// `.authenticationRequired` does. Documented in `docs/phone-contract.md`,
/// *Buttons without opening the app*.
enum NeedsYouButtons {
    enum Button: String, Equatable {
        case allow, deny, acknowledge

        var title: String {
            switch self {
            case .allow: return "Allow"
            case .deny: return "Deny"
            case .acknowledge: return "Acknowledge"
            }
        }
    }

    /// The Mac's `relay_client.PUSH_ID_SHAPE`; `LockScreenActions.idOK`
    /// restates it app-side and a test holds the two equal.
    static func idOK(_ id: String) -> Bool {
        guard !id.isEmpty, id.count <= 120 else { return false }
        return id.unicodeScalars.allSatisfy {
            ($0.value >= 48 && $0.value <= 57) || ($0.value >= 65 && $0.value <= 90)
                || ($0.value >= 97 && $0.value <= 122) || ".-_:".unicodeScalars.contains($0)
        }
    }

    /// The buttons a card offers, restating the Mac's `_compose_push_act`:
    /// a `permission` subject with the ask's id offers Allow and Deny (a
    /// permission ask is never acknowledged); a `question` or `attention`
    /// subject with a session offers Acknowledge; everything else — a
    /// review run, a card with no session, an unknown word, a card from a
    /// relay that never carried the ask's id — offers nothing. Pure.
    static func offered(kind: String, sessionId: String,
                        requestId: String) -> [Button] {
        switch kind {
        case "permission":
            return idOK(requestId) && idOK(sessionId) ? [.allow, .deny] : []
        case "question", "attention":
            return idOK(sessionId) ? [.acknowledge] : []
        default:
            return []
        }
    }

    /// The verbs, spelled as `PhoneActions` spells them (a host test holds
    /// the two equal; `PhoneActions` is not compiled into the widget).
    static let permissionVerdictVerb = "permission_verdict"
    static let dismissVerb = "dismiss"

    /// The one write a button means: the verb and its fields.
    static func write(_ button: Button, sessionId: String,
                      requestId: String) -> (action: String, fields: [String: String]) {
        switch button {
        case .allow, .deny:
            return (permissionVerdictVerb,
                    ["request_id": requestId,
                     "behavior": button == .allow ? "allow" : "deny"])
        case .acknowledge:
            return (dismissVerb, ["session_id": sessionId])
        }
    }
}

extension NeedsYouAttributes.ContentState {
    /// The buttons this card draws.
    var buttons: [NeedsYouButtons.Button] {
        NeedsYouButtons.offered(kind: kind, sessionId: sessionId, requestId: requestId)
    }
}

// MARK: - the write intents

/// Allow the open permission ask. One write, `permission_verdict`.
struct AllowAskIntent: LiveActivityIntent {
    static var title: LocalizedStringResource = "Allow"
    static var description = IntentDescription("Allow the permission ask an agent is waiting on.")
    static var isDiscoverable: Bool { false }
    static var authenticationPolicy: IntentAuthenticationPolicy { .requiresAuthentication }

    @Parameter(title: "Request") var requestId: String
    @Parameter(title: "Session") var sessionId: String

    init() {}
    init(requestId: String, sessionId: String) {
        self.requestId = requestId
        self.sessionId = sessionId
    }

    @MainActor
    func perform() async throws -> some IntentResult {
        await IntentWrite.send(.allow, sessionId: sessionId, requestId: requestId)
        return .result()
    }
}

/// Deny the open permission ask. One write, `permission_verdict`.
struct DenyAskIntent: LiveActivityIntent {
    static var title: LocalizedStringResource = "Deny"
    static var description = IntentDescription("Deny the permission ask an agent is waiting on.")
    static var isDiscoverable: Bool { false }
    static var authenticationPolicy: IntentAuthenticationPolicy { .requiresAuthentication }

    @Parameter(title: "Request") var requestId: String
    @Parameter(title: "Session") var sessionId: String

    init() {}
    init(requestId: String, sessionId: String) {
        self.requestId = requestId
        self.sessionId = sessionId
    }

    @MainActor
    func perform() async throws -> some IntentResult {
        await IntentWrite.send(.deny, sessionId: sessionId, requestId: requestId)
        return .result()
    }
}

/// Acknowledge a waiting agent. One write, `dismiss`.
struct AcknowledgeAgentIntent: LiveActivityIntent {
    static var title: LocalizedStringResource = "Acknowledge"
    static var description = IntentDescription("Dismiss an agent that is waiting on you.")
    static var isDiscoverable: Bool { false }
    static var authenticationPolicy: IntentAuthenticationPolicy { .requiresAuthentication }

    @Parameter(title: "Session") var sessionId: String

    init() {}
    init(sessionId: String) {
        self.sessionId = sessionId
    }

    @MainActor
    func perform() async throws -> some IntentResult {
        await IntentWrite.send(.acknowledge, sessionId: sessionId, requestId: "")
        return .result()
    }
}
