import Foundation

/// Which of the agent detail's two tabs is on show, and the pure rules that
/// decide whether there are tabs at all.
///
/// A session on a terminal Dark Army hosts has two things worth reading — the
/// live screen and everything the pane showed before hosted terminals arrived
/// — and one pane to draw them in. These are the tabs. **`defaultTab` is
/// where a session with no memory lands** — a "fresh open" below means
/// exactly that. On the Mac each session reopens on the tab it was left on
/// (`DetailMemory.swift`, Mac-only, never persisted); those rules live
/// there and not here, because this enum is byte-pinned with the phone.
///
/// `terminalAttached` is the whole of the stream's lifetime, because not
/// drawing `TerminalPane` *is* the disconnect: its `.onDisappear` hands the
/// pty's width back to the phone and its `dismantleNSView` cancels the
/// socket. Nothing on the daemon changes.
enum DetailTab: String, CaseIterable {
    case details = "Details"
    case card = "Card"
    case terminal = "Terminal"

    /// What a fresh open lands on, always.
    static let defaultTab: DetailTab = .details

    /// The tabs a row offers, in order: Details always, Card where the
    /// session is on a board card, Terminal where Dark Army hosts it.
    static func tabs(hosted: Bool, carded: Bool) -> [DetailTab] {
        allCases.filter { $0 == .details || ($0 == .card && carded) || ($0 == .terminal && hosted) }
    }

    /// A row with only Details has nowhere to switch to and draws no tab
    /// bar at all.
    static func showsTabBar(hosted: Bool, carded: Bool = false) -> Bool {
        tabs(hosted: hosted, carded: carded).count > 1
    }

    /// The tab actually drawn. A row that *stops* being hosted mid-view
    /// cannot leave a dead Terminal tab selected, nor a row that leaves its
    /// card a dead Card tab: the pane falls back to Details.
    static func pane(hosted: Bool, tab: DetailTab, carded: Bool = true) -> DetailTab {
        tabs(hosted: hosted, carded: carded).contains(tab) ? tab : .details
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
/// (`originBy == "adhoc"`, the + TERMINAL press, or `"mission"`, Mission
/// Control's standing terminal): that terminal was never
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
