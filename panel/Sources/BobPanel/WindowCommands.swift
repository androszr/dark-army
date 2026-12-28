import Foundation

// Every key of the window, once (`docs/panel-window-contract.md`, *The
// window's frame*). The key monitor, the menus, the shortcut sheet, the
// sidebar's hints, the palette and the hosted terminal's table all read
// this list, so a key one of them names is a key the others perform.
// Foundation only: no view, no AppKit event.

/// What a key or a menu item asks for.
enum WindowCommand: Hashable {
    case go(WindowPlace)
    case map, nextView, previousView
    /// The sidebar's nth project, 1 to 9.
    case project(Int)
    case allProjects, pickProject
    case back, forward, nextWaiting, needsList, find, searchView
    case column, sidebar, bigger, smaller, actualSize, fullScreen
    case shortcuts, manualChecks, flags, settings, newCard, newTerminal, closeWindow
    case closeTerminal
    case minimise, hide, quit
    /// Read the page again, press its one button, copy what is chosen.
    case refresh, mainPress, copyPath, openWindow
    /// The form of the card whose window is in front, and its Save.
    case editCard, save
    /// The notes on changed lines of the card in front.
    case sendNotes
    /// The message field with the caret: large or small, and a file for it.
    case expandField, attachFile
    /// To the end of the chat on screen.
    case newestMessage
}

/// A chord: a key code for the keys a layout moves (digits, Tab, brackets),
/// else the character.
struct WindowKey: Hashable {
    var character: String
    var keyCode: UInt16?
    var command = false
    var shift = false
    var option = false
    var control = false

    /// As the menus and the hints draw it, in macOS order.
    var glyph: String {
        var out = ""
        if control { out += "⌃" }
        if option { out += "⌥" }
        if shift { out += "⇧" }
        if command { out += "⌘" }
        switch character {
        case "\t": out += "⇥"
        case "\r": out += "↩"
        case Self.down: out += "↓"
        default: out += character.uppercased()
        }
        return out
    }

    /// Whether a press is this chord. `characters` is
    /// `charactersIgnoringModifiers`. A key code wins where the row has one;
    /// otherwise the character, falling back to the ANSI code for a layout
    /// whose letter is not Latin.
    func matches(keyCode pressed: UInt16, characters: String?, command: Bool,
                 option: Bool, control: Bool, shift: Bool) -> Bool {
        guard command == self.command, option == self.option,
              control == self.control else { return false }
        // ⌘+ is ⇧⌘= on a US keyboard: Shift is not part of the match there.
        if character != "+", shift != self.shift { return false }
        if let keyCode { return pressed == keyCode }
        let typed = (characters ?? "").lowercased()
        if typed == character.lowercased() { return true }
        if character == "+", typed == "=" { return true }
        if !typed.isEmpty, typed.unicodeScalars.allSatisfy(\.isASCII) { return false }
        return Self.ansi[character.lowercased()] == pressed
    }

    /// The ↓ key as a menu wants it.
    static let down = "\u{F701}"

    static let ansi: [String: UInt16] = [
        "k": 40, "f": 3, "n": 45, "j": 38, "m": 46, "c": 8, "l": 37, "u": 32,
        "o": 31, "s": 1, "t": 17, "w": 13, "h": 4, "q": 12, ",": 43, "/": 44,
    ]

    /// The digit row's key codes, wherever the layout puts the digits.
    static let digitCodes: [Int: UInt16] = [
        0: 29, 1: 18, 2: 19, 3: 20, 4: 21, 5: 23, 6: 22, 7: 26, 8: 28, 9: 25,
    ]

    static func command(_ character: String, shift: Bool = false, option: Bool = false,
                        control: Bool = false, code: UInt16? = nil) -> WindowKey {
        WindowKey(character: character, keyCode: code, command: true, shift: shift,
                  option: option, control: control)
    }

    static func control(_ character: String, shift: Bool = false,
                        code: UInt16? = nil) -> WindowKey {
        WindowKey(character: character, keyCode: code, command: false, shift: shift,
                  option: false, control: true)
    }
}

enum WindowCommands {
    /// The menu a command sits in; `.none` is a key with no menu item of
    /// ours (AppKit's own).
    enum Menu: Equatable { case app, file, view, go, none }

    /// The shortcut sheet's groups, in order.
    enum SheetGroup: String, CaseIterable {
        case places = "Places"
        case projects = "Projects"
        case agents = "Agents"
        case going = "Going"
        case window = "Window"
        case card = "On the chosen card"
        case selected = "On the selected agent"
    }

    struct Row {
        let command: WindowCommand
        let title: String
        /// The first is the one drawn.
        let keys: [WindowKey]
        let menu: Menu
        let group: SheetGroup
        /// The `panel_shortcut_used` word. No project name among them.
        let analytics: String

        var key: WindowKey { keys[0] }
    }

    /// Whether a focused hosted terminal lets the chord through: every ⌘
    /// key does; ⌃ digits and Escape do not.
    static func passesTerminal(_ key: WindowKey) -> Bool { key.command }

    /// The keys a Needs you card takes while it has the keyboard. The card
    /// hears them itself (`LookCardKeys`); no window monitor does.
    static let questionKeys: [(glyph: String, word: String)] = [
        ("1–9", "Mark an answer"), ("⏎", "Send it, or Allow"),
        ("O", "Something else"), ("Esc", "Deny, or let go"),
    ]

    /// Keys that a field or a hosted terminal keeps for itself, and that do
    /// nothing outside the page they act on.
    static let pageKeys: Set<WindowCommand> = [.refresh, .mainPress, .copyPath,
                                               .openWindow, .editCard, .save, .sendNotes]
    /// The commands a card's window performs, never the main window.
    static let cardKeys: Set<WindowCommand> = [.editCard, .save]

    /// Keys of a chat and its message field: where they can do nothing, and
    /// in a hosted terminal, they are the press's own.
    static let fieldKeys: Set<WindowCommand> = [.expandField, .attachFile, .newestMessage]

    static let table: [Row] = places + projects + agents + going + window

    private static let places: [Row] = WindowPlace.views.map { place in
        let n = place.number ?? 0
        return Row(command: .go(place), title: place.title,
                   keys: [.command("\(n)", code: WindowKey.digitCodes[n])],
                   menu: .view, group: .places, analytics: "go_\(place.rawValue)")
    } + [
        Row(command: .map, title: "Map", keys: [.command("m", shift: true)],
            menu: .view, group: .places, analytics: "map"),
        Row(command: .nextView, title: "Next View",
            keys: [.control("\t", code: 48)], menu: .none, group: .places,
            analytics: "next_tab"),
        Row(command: .previousView, title: "Previous View",
            keys: [.control("\t", shift: true, code: 48)], menu: .none,
            group: .places, analytics: "prev_tab"),
    ]

    private static let projects: [Row] = (1...9).map { n in
        Row(command: .project(n), title: "Project \(n)",
            keys: [.control("\(n)", code: WindowKey.digitCodes[n])],
            menu: .go, group: .projects, analytics: "project")
    } + [
        Row(command: .allProjects, title: "All Projects",
            keys: [.control("0", code: WindowKey.digitCodes[0])],
            menu: .go, group: .projects, analytics: "all_projects"),
        Row(command: .pickProject, title: "More Projects…",
            keys: [.command("o", shift: true)], menu: .go, group: .projects,
            analytics: "pick_project"),
    ]

    private static let agents: [Row] = [
        Row(command: .go(.chief), title: "Chief Agent",
            keys: [.command("c", shift: true)], menu: .go, group: .agents,
            analytics: "go_chief"),
        Row(command: .go(.delivery), title: "Delivery Agent",
            keys: [.command("d", shift: true)], menu: .go, group: .agents,
            analytics: "go_delivery"),
        Row(command: .go(.leads), title: "Lead Agents",
            keys: [.command("l", shift: true)], menu: .go, group: .agents,
            analytics: "go_leads"),
        Row(command: .go(.support), title: "Support Agents",
            keys: [.command("u", shift: true)], menu: .go, group: .agents,
            analytics: "go_support"),
        Row(command: .go(.scout), title: "Scout Agent",
            keys: [.command("s", shift: true)], menu: .go, group: .agents,
            analytics: "go_scout"),
    ]

    private static let going: [Row] = [
        Row(command: .back, title: "Back", keys: [.command("[")], menu: .go,
            group: .going, analytics: "back"),
        Row(command: .forward, title: "Forward", keys: [.command("]")], menu: .go,
            group: .going, analytics: "forward"),
        Row(command: .nextWaiting, title: "Next Waiting", keys: [.command("j")],
            menu: .go, group: .going, analytics: "next_waiting"),
        Row(command: .needsList, title: "Needs You List",
            keys: [.command("n", shift: true)], menu: .go, group: .going,
            analytics: "needs_list"),
        Row(command: .newestMessage, title: "Newest Message",
            keys: [.command(WindowKey.down, code: 125)], menu: .go, group: .going,
            analytics: "newest_message"),
        Row(command: .find, title: "Find Anything…", keys: [.command("k")],
            menu: .go, group: .going, analytics: "open_palette"),
        Row(command: .searchView, title: "Search This View", keys: [.command("f")],
            menu: .go, group: .going, analytics: "search_view"),
        Row(command: .mainPress, title: "Press the Page's Button",
            keys: [.command("\r", code: 36)], menu: .none, group: .going,
            analytics: "main_press"),
        Row(command: .copyPath, title: "Copy Path",
            keys: [.command("c", option: true, code: 8)], menu: .none, group: .going,
            analytics: "other"),
        Row(command: .openWindow, title: "Open in New Window",
            keys: [.command("o", option: true, code: 31)], menu: .file, group: .going,
            analytics: "other"),
    ]

    private static let window: [Row] = [
        Row(command: .column, title: "Chief Agent Column",
            keys: [.command("0", option: true, code: WindowKey.digitCodes[0])],
            menu: .view, group: .window, analytics: "chief_column"),
        Row(command: .sidebar, title: "Sidebar",
            keys: [.command("s", control: true)], menu: .view, group: .window,
            analytics: "sidebar"),
        Row(command: .bigger, title: "Bigger Text", keys: [.command("+")],
            menu: .view, group: .window, analytics: "text_bigger"),
        Row(command: .smaller, title: "Smaller Text", keys: [.command("-")],
            menu: .view, group: .window, analytics: "text_smaller"),
        Row(command: .actualSize, title: "Actual Size",
            keys: [.command("0", code: WindowKey.digitCodes[0])], menu: .view,
            group: .window, analytics: "text_actual"),
        Row(command: .expandField, title: "Expand message field",
            keys: [.command("e", option: true, code: 14)], menu: .view, group: .window,
            analytics: "expand_field"),
        Row(command: .fullScreen, title: "Full Screen",
            keys: [.command("f", control: true)], menu: .view, group: .window,
            analytics: "full_screen"),
        Row(command: .refresh, title: "Refresh",
            keys: [.command("r", shift: true, code: 15)], menu: .view, group: .window,
            analytics: "refresh"),
        Row(command: .shortcuts, title: "Keyboard Shortcuts",
            keys: [.command("/")], menu: .app, group: .window,
            analytics: "toggle_keys"),
        Row(command: .manualChecks, title: "Manual Checks",
            keys: [.command("k", shift: true)], menu: .app, group: .window,
            analytics: "manual_checks"),
        Row(command: .flags, title: "Flags", keys: [.command("f", shift: true)],
            menu: .app, group: .window, analytics: "flags"),
        Row(command: .settings, title: "Settings…", keys: [.command(",")],
            menu: .app, group: .window, analytics: "settings"),
        Row(command: .newCard, title: "New Card", keys: [.command("n")],
            menu: .file, group: .window, analytics: "new_card"),
        Row(command: .newTerminal, title: "New Terminal", keys: [.command("t")],
            menu: .file, group: .window, analytics: "new_terminal"),
        Row(command: .editCard, title: "Edit Card", keys: [.command("e")],
            menu: .file, group: .window, analytics: "card_edit"),
        Row(command: .save, title: "Save", keys: [.command("s")],
            menu: .file, group: .window, analytics: "card_save"),
        Row(command: .sendNotes, title: "Send the Notes on a Card",
            keys: [.command("\r", shift: true, code: 36)], menu: .none, group: .window,
            analytics: "other"),
        Row(command: .attachFile, title: "Attach a File…",
            keys: [.command("a", shift: true, code: 0)], menu: .file, group: .window,
            analytics: "attach_file"),
        Row(command: .closeTerminal, title: "Close Terminal\u{2026}",
            keys: [.command("w", shift: true)], menu: .file, group: .window,
            analytics: "wrap_up"),
        Row(command: .closeWindow, title: "Close", keys: [.command("w")],
            menu: .file, group: .window, analytics: "close_window"),
        Row(command: .minimise, title: "Minimise", keys: [.command("m")],
            menu: .none, group: .window, analytics: "minimise"),
        Row(command: .hide, title: "Hide Dark Army", keys: [.command("h")],
            menu: .none, group: .window, analytics: "hide"),
        Row(command: .quit, title: "Quit", keys: [.command("q")], menu: .none,
            group: .window, analytics: "quit"),
    ]

    static func row(_ command: WindowCommand) -> Row? {
        table.first { $0.command == command }
    }

    /// The key drawn beside a command, or `""`.
    static func glyph(_ command: WindowCommand) -> String {
        row(command)?.keys.first?.glyph ?? ""
    }

    /// Commands AppKit performs itself: the menu's own items, never taken by
    /// the monitor.
    static let appKitOwn: Set<WindowCommand> = [.closeWindow, .settings, .minimise,
                                                .hide, .quit]

    /// The command a press is, or nil. `terminal` is whether a hosted
    /// terminal holds the caret, in which case only ⌘ chords count.
    static func command(keyCode: UInt16, characters: String?, command: Bool,
                        option: Bool, control: Bool, shift: Bool,
                        terminal: Bool = false) -> WindowCommand? {
        for row in table where !appKitOwn.contains(row.command) {
            for key in row.keys {
                if terminal, !passesTerminal(key) || pageKeys.contains(row.command)
                    || fieldKeys.contains(row.command) { continue }
                if key.matches(keyCode: keyCode, characters: characters,
                               command: command, option: option,
                               control: control, shift: shift) {
                    return row.command
                }
            }
        }
        return nil
    }
}

/// What the menus and the sheet need to know to enable an item.
struct WindowCommandState: Equatable {
    var needs = 0
    var canBack = false
    var canForward = false
    var projects: [String] = []
    var canNewTerminal = false
    /// The place on show has a Refresh and a main button (the Library,
    /// History and Scouting).
    var pageKeys = false
    /// The Board is on show: its main button is the chosen card's, or the
    /// bar's (`BoardPickActions.mainPress`).
    var boardKeys = false
    /// What it has chosen has no path to copy.
    var pathless = false
    /// Something is drawn over the page, so its main button waits.
    var pageCovered = false
    /// The Terminals view shows a tab a close or a stop can be asked of.
    var closableTab = false
    /// A message field has the caret.
    var messageField = false
    /// A chat on screen is scrolled up, and no words stand after its caret.
    var newestMessage = false

    /// Whether a command can do anything now.
    func enabled(_ command: WindowCommand) -> Bool {
        switch command {
        case .back: return canBack
        case .forward: return canForward
        case .nextWaiting, .needsList: return needs > 0
        case .project(let n): return n <= projects.count
        case .newTerminal: return canNewTerminal
        case .refresh: return pageKeys
        case .copyPath, .openWindow: return pageKeys && !pathless
        case .mainPress: return (pageKeys || boardKeys) && !pageCovered
        case .closeTerminal: return closableTab
        case .editCard, .save, .sendNotes: return false
        case .expandField, .attachFile: return messageField
        case .newestMessage: return newestMessage
        default: return true
        }
    }
}
