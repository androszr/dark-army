import Foundation

/// The pages of one agent's sheet: the phone's recorded exception to the
/// Mac's detail tabs (`docs/phone-contract.md`, *One sheet, two buttons*).
///
/// `main` is the sheet itself: who the agent is, what it asks and the
/// answers, at half height. `conversation` (**Chat**) and `details` open from
/// the sheet's two buttons at full height, and Back returns. `terminal` is
/// the raw emulator, a full-screen cover reached from the sheet's menu or the
/// chat's. The raw values are what a saved place holds, so they stay.
enum AgentScreen: String, CaseIterable {
    case main = "Main"
    case conversation = "Conversation"
    case details = "Details"
    case terminal = "Terminal"

    /// Where an agent with no remembered page lands: the sheet. An agent
    /// opened before lands on its remembered page instead
    /// (`AgentPageMemory`, `PhonePlace.swift`).
    static let defaultScreen: AgentScreen = .main

    /// The sheet whatever the Mac serves: it needs no read of its own. The
    /// argument stays so a caller that once chose by the conversation
    /// marker still compiles.
    static func defaultScreen(supported: Bool) -> AgentScreen { .main }

    /// The sheet's two buttons.
    static let buttons: [AgentScreen] = [.conversation, .details]

    /// The word on the button.
    var label: String {
        self == .conversation ? "Chat" : rawValue
    }

    /// Whether the raw screen is offered: only on a terminal Dark Army hosts.
    static func offersRaw(hosted: Bool) -> Bool { hosted }

    /// The screen actually drawn. A row without a hosted terminal cannot
    /// leave the raw screen selected: it falls back to the chat.
    static func pane(hosted: Bool, screen: AgentScreen) -> AgentScreen {
        if screen == .terminal && !hosted { return .conversation }
        return screen
    }

    /// Where closing the raw screen lands when it was not opened from the
    /// sheet, and where a remembered raw screen comes back.
    static let afterRaw: AgentScreen = .conversation

    /// Whether the live screen is on show, and so whether the stream is
    /// connected and the Mac holds that terminal's width. Only the raw
    /// screen's cover answers true.
    static func terminalAttached(hosted: Bool, screen: AgentScreen) -> Bool {
        hosted && screen == .terminal
    }
}
