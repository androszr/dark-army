import SwiftUI

/// The Return that opened an agent, while it is still down. The window comes
/// in front under the finger, so its repeats would reach the agent's terminal.
@MainActor
enum HeldReturn {
    private static var held = false

    static func opened() { held = true }

    /// Whether this key press is that same Return repeating. Any new press
    /// means it was let go.
    static func swallows(code: UInt16, repeats: Bool) -> Bool {
        guard held else { return false }
        if repeats { return code == 36 || code == 76 }
        held = false
        return false
    }
}

/// Where a card's **Chat** and **Terminal** lead, or why they lead nowhere
/// (`docs/panel-window-contract.md`, *Chat and Terminal*). Both open the same
/// agent, so a card never offers two agents side by side.
struct CardSessionDoors: Equatable {
    enum Standing: Equatable {
        /// No agent has worked on the card, one is just starting, or the
        /// fleet has not been read yet: neither buttons nor words.
        case none
        case open
        /// The run is over and its session is off the list.
        case ended
        /// The board still counts it as running, but the fleet has no row.
        case unlisted
    }

    var standing = Standing.none
    /// The session both open; empty unless `standing` is `.open`.
    var session = ""
    /// Whether it has a terminal that can be reached.
    var terminal = false
    /// Whether its page has a chat: only an agent in a terminal of Dark
    /// Army's own. One in an editor has a page and no chat.
    var chat = false

    /// The first button, by what its press shows.
    var firstTitle: String { chat ? "Chat" : "Open agent" }

    /// The sessions asked in order: in Done the reviewing helper and the one
    /// settling the merge, then the planner while it plans, else the card's own.
    static func candidates(_ card: BoardCard) -> [String] {
        let helpers = card.column == BoardColumn.done.rawValue
            ? [card.reviewSessionId, card.mergeFixSessionId] : []
        return (helpers + [card.isRefining ? card.refineSessionId : card.sessionId])
            .filter { !$0.isEmpty }
    }

    /// The first with a reachable terminal, else the first still listed: its
    /// page opens without one. `known` is whether the fleet was read.
    static func read(_ card: BoardCard, known: Bool,
                     row: (String) -> Agent?) -> CardSessionDoors {
        let named = candidates(card)
        let listed = named.compactMap(row)
        if let hit = listed.first(where: \.isJumpable) ?? listed.first {
            return CardSessionDoors(standing: .open, session: hit.sessionId,
                                    terminal: hit.isJumpable, chat: hit.ownTerminal)
        }
        guard known, !named.isEmpty, !card.isDispatching,
              card.refineState != "dispatching" else { return CardSessionDoors() }
        let running = card.isRefining || card.linkState == "live"
        return CardSessionDoors(standing: running ? .unlisted : .ended)
    }

    /// The words in the row, where the buttons would stand.
    var short: String {
        switch standing {
        case .none, .open: return ""
        case .ended: return "Session ended"
        case .unlisted: return "Session not listed"
        }
    }

    /// The same as a sentence, on Summary.
    var sentence: String {
        switch standing {
        case .none, .open: return ""
        case .ended:
            return "The agent's session has ended, so there is no chat or terminal to open."
        case .unlisted:
            return "Dark Army does not see this agent's session now, so there is no chat "
                + "or terminal to open."
        }
    }

    enum Door: String { case chat, terminal }
    /// Where the press was made, for the count.
    enum Place: String { case topBar = "top_bar", summary, key }

    /// What `.panelShowSession` is told: the view named, whatever the chat
    /// setting says, with the main window in front.
    static func userInfo(_ door: Door) -> [String: Bool] {
        door == .chat ? ["chat": true, "front": true]
            : ["terminal": true, "raw": true, "front": true]
    }

    /// The view such a note asks for: true the chat, false the raw screen,
    /// nil whatever the agent showed last.
    static func wantsChat(_ info: [AnyHashable: Any]?) -> Bool? {
        if info?["chat"] as? Bool == true { return true }
        if info?["raw"] as? Bool == true { return false }
        return nil
    }

    static let terminalKey = "\u{2325}\u{23CE}"
}

/// How the card window's row gives way as it narrows, first that fits: the
/// title, then the words of the verb's place, and only then the two buttons
/// become icons.
enum CardRowFit: CaseIterable {
    case full, short, icons

    var writesDoors: Bool { self != .icons }
    var shortWords: Bool { self != .full }
    /// The least the title keeps.
    var titleLeast: CGFloat { self == .full ? 72 : 24 }
}

extension CardWindowView {
    var doors: CardSessionDoors { live.map { actions.sessionDoors($0) } ?? CardSessionDoors() }

    private func doorVerb(_ door: CardSessionDoors.Door,
                          from place: CardSessionDoors.Place) -> LookVerb {
        LookVerb(id: "\(door.rawValue)-\(place.rawValue)",
                 title: door == .chat ? doors.firstTitle : "Terminal", role: .plain) {
            openDoor(door, from: place)
        }
    }

    /// The two buttons with their words written out.
    @ViewBuilder
    func doorButtons(_ doors: CardSessionDoors, from place: CardSessionDoors.Place) -> some View {
        LookVerbButton(verb: doorVerb(.chat, from: place))
            .fixedSize()
            .clickable()
            .reportsKeyboardFocus()
        if doors.terminal {
            LookVerbButton(verb: doorVerb(.terminal, from: place))
                .fixedSize()
                .clickable()
                .reportsKeyboardFocus()
                .help("Terminal (\(CardSessionDoors.terminalKey))")
        }
    }

    /// The same as icons, in the row's one group.
    var doorIcons: [LookBarButton] {
        let doors = self.doors
        switch doors.standing {
        case .none: return []
        case .ended, .unlisted:
            return [LookBarButton(id: "doors-none", symbol: "terminal", label: doors.short,
                                  enabled: false) {}]
        case .open:
            let chat = LookBarButton(id: "chat", symbol: doors.chat ? "text.bubble" : "person.crop.circle",
                                     label: doors.firstTitle) {
                openDoor(.chat, from: .topBar)
            }
            guard doors.terminal else { return [chat] }
            return [chat, LookBarButton(
                id: "terminal", symbol: "terminal",
                label: "Terminal (\(CardSessionDoors.terminalKey))") {
                    openDoor(.terminal, from: .topBar)
                }]
        }
    }

    /// The agent by name with the two buttons, under the state's headline.
    @ViewBuilder
    var doorsLine: some View {
        let doors = self.doors
        if doors.standing == .open,
           let (row, bucket) = client.snapshot.agents.row(session: doors.session) {
            HStack(spacing: 8) {
                LookFace(slug: Cast.character(for: row),
                         state: bucket == "running" ? .working
                            : bucket == "waiting" ? .needsYou : .quiet, size: 24)
                    .accessibilityHidden(true)
                CardLine(row.nickname.isEmpty ? "The agent" : row.nickname,
                         ink: Look.text, style: .strong)
                if bucket == "finished" { CardLine(bucketLabel(row, bucket)) }
                doorButtons(doors, from: .summary)
                Spacer(minLength: 0)
            }
        } else if !doors.sentence.isEmpty {
            CardLine(doors.sentence)
        }
    }

    /// One press of either, from wherever it was made. The card's window
    /// stays; the main window comes in front of it with the agent open, or
    /// the agent's own editor does.
    func openDoor(_ door: CardSessionDoors.Door, from place: CardSessionDoors.Place) {
        guard let live else { return }
        let doors = actions.sessionDoors(live)
        guard doors.standing == .open, door == .chat || doors.terminal else { return }
        PanelAnalytics.track("card_agent_opened", [
            "door": door.rawValue, "from": place.rawValue, "column": live.column])
        switch door {
        case .chat: actions.openChat(live)
        case .terminal: actions.jump(live, raw: true)
        }
    }
}
