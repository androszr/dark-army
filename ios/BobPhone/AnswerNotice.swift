import Foundation
import UserNotifications

/// The notice for an answer given outside the app (a banner button, a widget,
/// the Lock Screen card) that did not reach the Mac
/// (`docs/phone-contract.md`, *Buttons on the banner*).
///
/// It says only that the answer did not arrive: no ask words, and no claim
/// that the agent still waits, because the Mac may have taken the answer and
/// lost the reply. Nothing is ever sent again by itself. One per session, so a
/// second failure replaces the first.
enum AnswerNotice {
    typealias Post = (UNNotificationRequest) async -> Void
    typealias Remove = ([String]) -> Void

    static let prefix = "answer-notice."
    static let title = "Your answer did not arrive"
    static let body = "Tap to see what is waiting."

    static func identifier(session: String) -> String { prefix + session }

    static func isOurs(_ identifier: String) -> Bool { identifier.hasPrefix(prefix) }

    /// The banner's words and the ids its tap needs, or nil for a press with
    /// no valid session: there would be nothing to open.
    static func content(press: LockScreenActions.Press?,
                        userInfo: [AnyHashable: Any]) -> UNMutableNotificationContent? {
        guard press != nil,
              let session = userInfo["session_id"] as? String,
              LockScreenActions.idOK(session) else { return nil }
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        content.sound = .default
        var info: [String: Any] = ["session_id": session]
        if let receipt = userInfo["receipt_id"] as? String, UUID(uuidString: receipt) != nil {
            info["receipt_id"] = receipt
        }
        if let version = userInfo["destination_version"] as? Int {
            info["destination_version"] = version
        }
        if let run = userInfo["run_id"] as? String, LockScreenActions.idOK(run) {
            info["run_id"] = run
        }
        if let face = userInfo["face"] as? String, FaceFile.place(for: face) != nil {
            info["face"] = face
        }
        content.userInfo = info
        return content
    }

    /// Where a tap goes when the payload names no receipt: the waiting agent.
    /// With a receipt the app's own notification route opens the exact
    /// question, so this answers nil.
    static func target(identifier: String, userInfo: [AnyHashable: Any]) -> URL? {
        guard isOurs(identifier) else { return nil }
        if userInfo["destination_version"] as? Int == 1,
           let receipt = userInfo["receipt_id"] as? String,
           UUID(uuidString: receipt) != nil { return nil }
        let session = userInfo["session_id"] as? String ?? ""
        guard LockScreenActions.idOK(session) else { return nil }
        return FleetLinks.waiter(kind: "", runId: "", sessionId: session)
    }

    /// Called with what became of a press. A landed one clears the older
    /// notice for its session and posts nothing. Returns only once iOS holds
    /// the notice: the process may be suspended straight after.
    static func after(landed: Bool, press: LockScreenActions.Press?,
                      userInfo: [AnyHashable: Any],
                      post: Post = deliver, remove: Remove = withdraw) async {
        guard let content = content(press: press, userInfo: userInfo),
              let session = content.userInfo["session_id"] as? String else { return }
        let id = identifier(session: session)
        guard !landed else {
            remove([id])
            return
        }
        attachFace(to: content)
        await post(UNNotificationRequest(identifier: id, content: content, trigger: nil))
    }

    static func deliver(_ request: UNNotificationRequest) async {
        try? await UNUserNotificationCenter.current().add(request)
    }

    static func withdraw(_ identifiers: [String]) {
        let center = UNUserNotificationCenter.current()
        center.removeDeliveredNotifications(withIdentifiers: identifiers)
        center.removePendingNotificationRequests(withIdentifiers: identifiers)
    }

    /// iOS does not pass a local notice through the notification part, so the
    /// portrait is attached here. A copy: the attachment store moves its file.
    private static func attachFace(to content: UNMutableNotificationContent) {
        guard let face = content.userInfo["face"] as? String,
              let place = FaceFile.place(for: face),
              let folder = Bundle.main.url(forResource: place.folder, withExtension: nil)
        else { return }
        let copy = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString)
            .appendingPathExtension("png")
        guard (try? FileManager.default.copyItem(
                at: folder.appendingPathComponent(place.file), to: copy)) != nil,
              let attachment = try? UNNotificationAttachment(identifier: "portrait",
                                                             url: copy, options: nil)
        else { return }
        content.attachments = [attachment]
    }
}
