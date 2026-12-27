import AppKit
import SwiftUI

/// Which of a card's presses lead to the agent on it: its chat and its live
/// terminal, one press each, on every page of the card window.
enum CardSessionLinks {
    struct Link: Equatable, Identifiable {
        enum Kind: String { case chat, terminal }
        let kind: Kind
        let title: String
        let spoken: String
        var id: String { kind.rawValue }
    }

    /// Nothing for a card no listed session belongs to. The chat is drawn
    /// only over a terminal Dark Army hosts; any other session's page is
    /// offered by what it is.
    static func links(for row: Agent?) -> [Link] {
        guard let row, !row.sessionId.isEmpty else { return [] }
        let name = row.nickname.isEmpty ? "this agent" : row.nickname
        var out = [row.ownTerminal
            ? Link(kind: .chat, title: "Chat", spoken: "Open the chat with \(name)")
            : Link(kind: .chat, title: "Open agent", spoken: "Open the page of \(name)")]
        if row.isJumpable {
            out.append(Link(kind: .terminal, title: "Terminal",
                            spoken: "Jump to the terminal of \(name)"))
        }
        return out
    }

    /// What `.panelShowSession` is told, read by `wantsChat`.
    static func userInfo(_ kind: Link.Kind) -> [String: Bool] {
        kind == .chat ? ["chat": true] : ["terminal": true, "raw": true]
    }

    /// The view the agent's Terminal tab is asked to draw: true the chat,
    /// false the raw screen, nil whatever it showed last.
    static func wantsChat(_ info: [AnyHashable: Any]?) -> Bool? {
        if info?["chat"] as? Bool == true { return true }
        if info?["raw"] as? Bool == true { return false }
        return nil
    }
}

/// The card window's Chat and Terminal.
struct CardSessionButtons: View {
    let row: Agent?
    let press: (CardSessionLinks.Link.Kind) -> Void

    var body: some View {
        ForEach(CardSessionLinks.links(for: row)) { link in
            Button(link.title) { press(link.kind) }
                .controlSize(.small)
                .clickable()
                .accessibilityLabel(link.spoken)
        }
    }

    /// The agent opens in the main window, which the card may be covering.
    @MainActor
    static func frontMainWindow() {
        NSApp?.windows.first {
            $0.identifier?.rawValue == CommFocusRules.panelIdentifier
        }?.makeKeyAndOrderFront(nil)
    }
}
