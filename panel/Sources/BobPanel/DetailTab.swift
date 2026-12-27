import Foundation

/// Which tab of an agent's page is on show, and the pure rules that decide
/// which tabs there are (`docs/panel-window-contract.md`, *One agent, four
/// tabs*). The Mac's own rule: the iPhone's page has two buttons, so the two
/// no longer share it. `TerminalWhereabouts` below stays byte-equal.
///
/// Each session reopens on the tab it was left on (`DetailMemory.swift`,
/// never persisted); one with no memory lands on `defaultTab`.
///
/// `terminalAttached` is the whole of the stream's lifetime, because not
/// drawing `TerminalPane` *is* the disconnect: its `.onDisappear` hands the
/// pty's width back to the phone and its `dismantleNSView` cancels the
/// socket. Chat reads the journal and never attaches it.
enum DetailTab: String, CaseIterable, Hashable {
    case summary, card, chat, terminal

    static let defaultTab: DetailTab = .summary

    var title: String {
        switch self {
        case .summary: return "Summary"
        case .card: return "Card"
        case .chat: return "Chat"
        case .terminal: return "Terminal"
        }
    }

    /// Whether Dark Army reads this session's conversation: every hosted one,
    /// and any other of a harness whose journal the daemon opens.
    static func readable(hosted: Bool, provider: String) -> Bool {
        hosted || ["claude", "codex", "grok"].contains(provider.lowercased())
    }

    /// The tabs a page offers, in order: Summary always, Card where the
    /// session is on a board card, Chat where its conversation can be read,
    /// Terminal where Dark Army hosts it.
    static func tabs(hosted: Bool, carded: Bool, readable: Bool) -> [DetailTab] {
        allCases.filter { tab in
            switch tab {
            case .summary: return true
            case .card: return carded
            case .chat: return readable
            case .terminal: return hosted
            }
        }
    }

    /// The tab actually drawn: a remembered one that is no longer offered
    /// answers Summary.
    static func pane(hosted: Bool, tab: DetailTab, carded: Bool, readable: Bool) -> DetailTab {
        tabs(hosted: hosted, carded: carded, readable: readable).contains(tab) ? tab : .summary
    }

    /// Whether the live screen is on show — and so whether the stream is
    /// connected and the Mac is holding that terminal's width.
    static func terminalAttached(hosted: Bool, tab: DetailTab) -> Bool {
        hosted && tab == .terminal
    }
}

/// What the detail says about a terminal the Mac is **not** drawing.
///
/// A row without a hosted terminal is, almost always, a session in an
/// editor window — but not when Dark Army itself opened its terminal
/// (`originBy == "adhoc"`, the + TERMINAL press, or `"mission"`, Lead
/// Agents' standing terminal): that terminal was never
/// in an editor, and if the daemon no longer holds it the session inside
/// died with it. Saying "find it in the editor yourself" about it sent a
/// person looking for a tab that does not exist. The daemon retires such a
/// row on its own (`_retire_hostless_sessions`); this is the wording for the
/// frames in between, and it is one pure table both clients read.
enum TerminalWhereabouts: Equatable {
    /// The session runs in a terminal Dark Army did not open (an editor, iTerm, a window started by hand); Jump raises it only when the daemon found its window.
    case editor
    /// Dark Army opened this terminal and no longer holds it.
    case gone
    /// The session's tab is gone. The turn may still be working.
    case lost
    /// The session runs in a plain macOS Terminal window.
    case window

    static func of(originBy: String, hosted: Bool, tabGone: Bool = false,
                   terminalApp: Bool = false) -> TerminalWhereabouts {
        if tabGone { return .lost }
        if hosted { return .editor }
        if terminalApp { return .window }
        if originBy == "mission" { return .gone }
        return originBy == "adhoc" ? .gone : .editor
    }

    /// The short label beside `# terminal`.
    var label: String {
        switch self {
        case .editor: return "runs in its own terminal"
        case .gone: return "terminal gone"
        case .lost: return "tab gone"
        case .window: return "runs in a Terminal window"
        }
    }

    /// The dim line under the state, where the Mac cannot raise anything.
    var hint: String {
        switch self {
        case .editor:
            return "Dark Army did not open this terminal, so it cannot raise it — reply here, or find it where you started it."
        case .gone:
            return "Dark Army opened this terminal and no longer holds it — the session inside it has ended."
        case .lost:
            return "The tab is gone, so there is nowhere to open and nowhere to type; the session can still be working."
        case .window:
            return "Jump raises the window. Dark Army cannot type into it — answer questions and tidy up there. Close works on a window with one tab."
        }
    }
}
