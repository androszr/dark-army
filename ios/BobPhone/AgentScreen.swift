import Foundation

/// The phone's container around `DetailTab`.
///
/// Main, Terminal and Details are the phone's own screens, in that order
/// along the top of the agent sheet. Main is the sheet's lead — the still,
/// who this is, the card and every verb — as one scrolling page; the others
/// keep only the card's title above them. `DetailTab` stays the Mac-shared
/// rule for the stream and is never a case here.
///
/// **Terminal is the chat** (5 Dec 2026): the session's conversation drawn
/// as a chat, answered from the same screen. Its case keeps the name and the
/// stored word `Conversation`, so a saved place still restores onto it; the
/// chip reads `label`. The raw emulator is `.terminal`, never a chip: a
/// press inside the chat opens it full screen, and closing it comes back to
/// the chat.
enum AgentScreen: String, CaseIterable {
    case main = "Main"
    case conversation = "Conversation"
    case details = "Details"
    case terminal = "Terminal"

    /// Where an agent with no remembered page lands: Main, the first tab. An
    /// agent opened before lands on its remembered page instead
    /// (`AgentPageMemory`, `PhonePlace.swift`).
    static let defaultScreen: AgentScreen = .main

    /// Main whatever the Mac serves: it needs no read of its own. The
    /// argument stays so a caller that once chose by the conversation
    /// marker still compiles.
    static func defaultScreen(supported: Bool) -> AgentScreen { .main }

    /// The chips drawn: Main, Terminal (the chat) and Details, hosted or
    /// not — a session in an editor still has a conversation to read and
    /// answer. The raw screen is opened from inside the chat.
    static func chips(hosted: Bool) -> [AgentScreen] {
        [.main, .conversation, .details]
    }

    /// The word on the chip.
    var label: String {
        self == .conversation ? "Terminal" : rawValue
    }

    /// Whether the chat offers the raw screen: only on a terminal Dark Army
    /// hosts.
    static func offersRaw(hosted: Bool) -> Bool { hosted }

    /// The screen actually drawn. A row without a hosted terminal cannot
    /// leave the raw screen selected: it falls back to the chat.
    static func pane(hosted: Bool, screen: AgentScreen) -> AgentScreen {
        if screen == .terminal && !hosted { return .conversation }
        return screen
    }

    /// Where closing the raw screen lands: back on the chat it opened from.
    static let afterRaw: AgentScreen = .conversation

    /// Whether the fixed top keeps only the card's title: every tab but Main,
    /// whose page is the whole lead.
    static func titleOnly(_ screen: AgentScreen) -> Bool { screen != .main }

    /// Which stream tab the screen implies. Only the raw screen is a stream.
    static func detailTab(_ screen: AgentScreen) -> DetailTab {
        screen == .terminal ? .terminal : .details
    }
}
