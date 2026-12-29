import Foundation

/// The board's own keys, once (`docs/panel-window-contract.md`, *Searching
/// and picking cards*). The key monitor, the card's list, the Card menu and
/// the shortcut sheet all read this table. Foundation only.
enum BoardKeys {
    enum Action: Equatable {
        case move(BoardPick.Way)
        case open, look, jump
        /// The window's ⌘↩ (`WindowCommand.mainPress`): named here for the
        /// sheet and the lists, performed there.
        case press
        /// To the stage before or after.
        case stage(forward: Bool)
        case order(up: Bool)
        case copyTitle, remove
    }

    struct Key: Equatable {
        let glyph: String
        let keyCodes: Set<UInt16>
        /// The letter, where the key is one a layout moves.
        var character: String? = nil
        var command = false
        var option = false
        let action: Action
    }

    static let table: [Key] = [
        Key(glyph: "\u{2190}", keyCodes: [123], action: .move(.left)),
        Key(glyph: "\u{2192}", keyCodes: [124], action: .move(.right)),
        Key(glyph: "\u{2191}", keyCodes: [126], action: .move(.up)),
        Key(glyph: "\u{2193}", keyCodes: [125], action: .move(.down)),
        Key(glyph: "\u{23CE}", keyCodes: [36, 76], action: .open),
        Key(glyph: "Space", keyCodes: [49], action: .look),
        Key(glyph: "\u{2325}\u{23CE}", keyCodes: [36, 76], option: true, action: .jump),
        Key(glyph: "\u{2318}\u{23CE}", keyCodes: [36], command: true, action: .press),
        Key(glyph: "\u{2325}\u{2318}\u{2190}", keyCodes: [123], command: true, option: true,
            action: .stage(forward: false)),
        Key(glyph: "\u{2325}\u{2318}\u{2192}", keyCodes: [124], command: true, option: true,
            action: .stage(forward: true)),
        Key(glyph: "\u{2325}\u{2318}\u{2191}", keyCodes: [126], command: true, option: true,
            action: .order(up: true)),
        Key(glyph: "\u{2325}\u{2318}\u{2193}", keyCodes: [125], command: true, option: true,
            action: .order(up: false)),
        Key(glyph: "\u{2318}C", keyCodes: [8], character: "c", command: true, action: .copyTitle),
        Key(glyph: "\u{2318}\u{232B}", keyCodes: [51], command: true, action: .remove),
    ]

    /// The shortcut sheet's rows, in its order.
    static let sheet: [(glyph: String, word: String)] = [
        ("\u{2190} \u{2192} \u{2191} \u{2193}", "Move between cards and columns"),
        (glyph(.open), "Open it in its window"),
        (glyph(.look), "Quick look"),
        (glyph(.jump), "Jump to its terminal"),
        (glyph(.press), "Press its button, or the one for several cards"),
        (glyph(.stage(forward: false)) + " \u{2192}", "Move it to the stage before or after"),
        (glyph(.order(up: true)) + " \u{2193}", "Move it up or down its column"),
        ("\u{2318}-click", "Pick several cards"),
        ("\u{21E7}-click", "Pick a run of cards"),
        (glyph(.copyTitle), "Copy its title"),
        (glyph(.remove), "Remove it, which asks first"),
        ("Esc", "Close the quick look, clear the search, then the choice"),
    ]

    static func glyph(_ action: Action) -> String {
        table.first { $0.action == action }?.glyph ?? ""
    }

    /// What has the keyboard when a key goes down.
    struct Context: Equatable {
        var boardShown = false
        /// An agent's page is over the board.
        var agentOpen = false
        var field = false
        var terminal = false
        var sheet = false
        /// A card is asking something.
        var question = false
        /// A pop-up or a list is open.
        var popup = false
        var otherWindow = false
    }

    /// Whether the board may take a key now.
    static func takes(_ context: Context) -> Bool {
        context.boardShown && !context.agentOpen && !context.field && !context.terminal
            && !context.sheet && !context.question && !context.popup && !context.otherWindow
    }

    /// The action a press is, or nil: not a key of the board, or a held key
    /// repeating anything but a move.
    static func action(keyCode: UInt16, characters: String?, command: Bool, option: Bool,
                       control: Bool, shift: Bool, repeats: Bool) -> Action? {
        guard !control, !shift else { return nil }
        let key = table.first { key in
            guard key.command == command, key.option == option else { return false }
            guard let character = key.character else { return key.keyCodes.contains(keyCode) }
            let typed = (characters ?? "").lowercased()
            if typed == character { return true }
            // A layout whose letters are not Latin answers by place.
            return !typed.unicodeScalars.allSatisfy(\.isASCII) && key.keyCodes.contains(keyCode)
        }
        guard let action = key?.action, action != .press else { return nil }
        if repeats {
            guard case .move = action else { return nil }
        }
        return action
    }

    /// The `panel_shortcut_used` word, or nil for a key counted elsewhere.
    static func analytics(_ action: Action) -> String? {
        switch action {
        case .move, .copyTitle: return nil
        case .open: return "open"
        case .jump: return "jump"
        case .press: return "main_press"
        case .look: return "board_look"
        case .stage: return "board_stage"
        case .order: return "board_order"
        case .remove: return "board_delete"
        }
    }
}
