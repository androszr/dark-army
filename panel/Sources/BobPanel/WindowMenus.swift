import AppKit
import Combine

/// **The window's menus**: File, View and Go, built from the one key table
/// (`WindowCommands`), so a menu names the key the monitor performs. An item
/// only sends its command down the same wire a key does; the view performs it.
@MainActor
final class WindowMenus: NSObject, NSMenuDelegate, NSMenuItemValidation {
    private let nav: WindowNav
    private let keys: KeyRouter
    /// The main window, and the way to put it on screen first.
    private let window: () -> NSWindow?
    private let show: () -> Void
    private var items: [(item: NSMenuItem, command: WindowCommand, key: WindowKey?)] = []
    /// Who has the keys; a test stands in for AppKit.
    var keyWindow: () -> NSWindow? = { NSApp.keyWindow }
    private var watching: [AnyCancellable] = []
    /// File ▸ Card.
    let card = CardMenu()

    init(nav: WindowNav, keys: KeyRouter, window: @escaping () -> NSWindow?,
         show: @escaping () -> Void) {
        self.nav = nav
        self.keys = keys
        self.window = window
        self.show = show
        super.init()
        NotificationCenter.default.publisher(for: NSWindow.didBecomeKeyNotification)
            .merge(with: NotificationCenter.default.publisher(for: NSWindow.willBeginSheetNotification),
                   NotificationCenter.default.publisher(for: NSWindow.didEndSheetNotification))
            .receive(on: RunLoop.main)
            .sink { [weak self] _ in self?.refresh() }
            .store(in: &watching)
        MessageFieldFocus.shared.changed.merge(with: ChatNewest.shared.changed)
            .receive(on: RunLoop.main)
            .sink { [weak self] _ in self?.refresh() }
            .store(in: &watching)
        keys.$terminalFocused.removeDuplicates()
            .receive(on: RunLoop.main)
            .sink { [weak self] _ in self?.refresh() }
            .store(in: &watching)
    }

    /// The app menu's additions, above Settings.
    func addAppItems(to menu: NSMenu) {
        add(.shortcuts, to: menu)
        add(.manualChecks, to: menu)
        add(.flags, to: menu)
        menu.addItem(stopItem())
    }

    static let stopTitle = "Stop Everything\u{2026}"

    /// **A plain item, never a `WindowCommand`**: the commands grey while
    /// another Dark Army window is key, and stopping must not. Tag -1, since
    /// tag 0 is the first command's. It only opens Settings at the row with
    /// its question showing; it never stops anything itself.
    private func stopItem() -> NSMenuItem {
        let item = NSMenuItem(title: Self.stopTitle,
                              action: #selector(askToStop(_:)), keyEquivalent: "")
        item.target = self
        item.tag = -1
        return item
    }

    @objc private func askToStop(_ sender: NSMenuItem) {
        Self.postStopAsk()
    }

    /// The menus' and More's press.
    static func postStopAsk() {
        NotificationCenter.default.post(name: .panelOpenSettingsRow,
                                        object: SettingsMenuModel.killRowId,
                                        userInfo: ["ask": true])
    }

    func fileMenu() -> NSMenu {
        let menu = make("File")
        add(.newCard, to: menu)
        menu.addItem(card.item { [weak self] in
            self.map { !$0.otherWindowIsKey && !$0.sheetUp } ?? false
        })
        add(.newTerminal, to: menu)
        add(.openWindow, to: menu)
        add(.attachFile, to: menu)
        add(.closeTerminal, to: menu)
        menu.addItem(.separator())
        add(.editCard, to: menu)
        add(.save, to: menu)
        menu.addItem(.separator())
        // Aimed here, not at the first responder: a hosted terminal's view
        // answers menu checks itself, and ⌘W there asks about its tab.
        let close = NSMenuItem(title: "Close", action: #selector(pressClose(_:)),
                               keyEquivalent: "w")
        close.target = self
        close.tag = -1
        menu.addItem(close)
        return menu
    }

    func viewMenu() -> NSMenu {
        let menu = make("View")
        for place in WindowPlace.views { add(.go(place), to: menu) }
        add(.map, to: menu)
        add(.refresh, to: menu)
        menu.addItem(.separator())
        for command in [WindowCommand.sidebar, .column] { add(command, to: menu) }
        menu.addItem(.separator())
        for command in [WindowCommand.bigger, .smaller, .actualSize, .expandField, .fullScreen] {
            add(command, to: menu)
        }
        return menu
    }

    func goMenu() -> NSMenu {
        let menu = make("Go")
        for command in [WindowCommand.back, .forward, .nextWaiting, .needsList, .newestMessage] {
            add(command, to: menu)
        }
        menu.addItem(.separator())
        add(.find, to: menu)
        add(.searchView, to: menu)
        menu.addItem(.separator())
        add(.allProjects, to: menu)
        for number in 1...9 { add(.project(number), to: menu) }
        add(.pickProject, to: menu)
        menu.addItem(.separator())
        for place in WindowPlace.agents { add(.go(place), to: menu) }
        return menu
    }

    private func make(_ title: String) -> NSMenu {
        let menu = NSMenu(title: title)
        menu.delegate = self
        return menu
    }

    private func add(_ command: WindowCommand, to menu: NSMenu) {
        guard let row = WindowCommands.row(command) else { return }
        let key = row.keys.first
        let item = NSMenuItem(title: row.title, action: #selector(press(_:)),
                              keyEquivalent: "")
        item.target = self
        item.tag = items.count
        apply(key, to: item)
        menu.addItem(item)
        items.append((item, command, key))
    }

    private func apply(_ key: WindowKey?, to item: NSMenuItem) {
        guard let key else {
            item.keyEquivalent = ""
            return
        }
        var mask: NSEvent.ModifierFlags = []
        if key.command { mask.insert(.command) }
        if key.shift { mask.insert(.shift) }
        if key.option { mask.insert(.option) }
        if key.control { mask.insert(.control) }
        // A capital is Shift to AppKit: lowercase "w" with a Shift mask also
        // answers a plain ⌘W, which is Close's.
        item.keyEquivalent = key.shift && key.character == "w"
            ? "W" : key.character.lowercased()
        item.keyEquivalentModifierMask = mask
    }

    /// Whether another of Dark Army's windows has the keys: the card screen,
    /// Settings and the rest keep theirs.
    private var otherWindowIsKey: Bool {
        guard let key = keyWindow(), let main = window() else { return false }
        return key !== main && key.sheetParent !== main
    }

    /// A sheet on the main window is a question in front of everything the
    /// menus act on.
    private var sheetUp: Bool { window()?.attachedSheet != nil }

    /// The card whose window has the keys; its own two items act on it.
    var frontCard: () -> CardWindowModel? = { nil }

    private func enabled(_ command: WindowCommand) -> Bool {
        if WindowCommands.cardKeys.contains(command) {
            guard let card = frontCard() else { return false }
            return (card.page == .edit) == (command == .save)
        }
        return pageEnabled(command)
    }

    private func pageEnabled(_ command: WindowCommand) -> Bool {
        !otherWindowIsKey && !sheetUp && nav.commandState.enabled(command)
    }

    /// A greyed item gives its key up, so the press reaches whoever owns it.
    func refresh() {
        for (item, command, key) in items {
            let terminalOwns = keys.terminalFocused
                && (!(key.map(WindowCommands.passesTerminal) ?? true)
                    || WindowCommands.pageKeys.contains(command)
                    || WindowCommands.fieldKeys.contains(command))
            if WindowCommands.cardKeys.contains(command) {
                if enabled(command) { apply(key, to: item) } else { item.keyEquivalent = "" }
            } else if otherWindowIsKey || sheetUp || terminalOwns || !nav.commandState.enabled(command) {
                item.keyEquivalent = ""
            } else {
                apply(key, to: item)
            }
        }
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        for (item, command, _) in items {
            guard case .project(let number) = command else { continue }
            let names = nav.commandState.projects
            item.isHidden = number > names.count
            if number <= names.count { item.title = names[number - 1] }
        }
        refresh()
    }

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        guard items.indices.contains(item.tag) else { return true }
        return enabled(items[item.tag].command)
    }

    /// ⌘W: with the main window key, the caret in a hosted terminal and a
    /// tab that can be closed, it asks about that tab; while a question is
    /// open it does nothing; otherwise the window that has the keys closes,
    /// as it always did.
    @objc private func pressClose(_ sender: NSMenuItem) {
        let key = keyWindow()
        // Only where the question is: Settings, opened over it, still closes.
        if keys.tabQuestionOpen,
           key == nil || key === window() || KeyRouter.popupKeepsKeys(key, main: window()) {
            return
        }
        if let main = window(), key === main, main.attachedSheet == nil,
           keys.terminalFocused, nav.commandState.closableTab {
            nav.noteAsked()
            keys.send(.window(.closeTerminal), fromMenu: true)
            return
        }
        key?.performClose(sender)
    }

    @objc private func press(_ sender: NSMenuItem) {
        guard items.indices.contains(sender.tag) else { return }
        let command = items[sender.tag].command
        guard enabled(command) else { return }
        if WindowCommands.cardKeys.contains(command) {
            _ = frontCard()?.onKey?(command == .save ? .save : .edit)
            return
        }
        if window()?.isVisible != true { show() }
        nav.noteAsked()
        keys.send(.window(command), fromMenu: true)
    }
}

/// File ▸ Card: the chosen card's own list, built as the menu opens.
/// **It answers no key while it is closed**: the board's keys are the
/// monitor's (`BoardKeys`), which knows whether somebody is typing, and an
/// item left with its key would fire over a field or a terminal.
@MainActor
final class CardMenu: NSObject, NSMenuDelegate {
    static let none = "Choose a card first"

    /// The chosen card's list, or nothing.
    var entries: () -> [BoardCardMenu.Entry] = { [] }
    var press: (BoardCardMenu.Act) -> Void = { _ in }
    private var allowed: () -> Bool = { true }
    private let menu = NSMenu(title: "Card")
    private var acts: [BoardCardMenu.Act] = []

    func item(allowed: @escaping () -> Bool) -> NSMenuItem {
        self.allowed = allowed
        menu.delegate = self
        menu.autoenablesItems = false
        fill([])
        let item = NSMenuItem(title: "Card", action: nil, keyEquivalent: "")
        item.submenu = menu
        return item
    }

    func menuNeedsUpdate(_ menu: NSMenu) { fill(allowed() ? entries() : []) }

    func menuDidClose(_ menu: NSMenu) { Self.dropKeys(menu) }

    func menuHasKeyEquivalent(_ menu: NSMenu, for event: NSEvent,
                              target: AutoreleasingUnsafeMutablePointer<AnyObject?>,
                              action: UnsafeMutablePointer<Selector?>) -> Bool { false }

    private static func dropKeys(_ menu: NSMenu) {
        for item in menu.items {
            item.keyEquivalent = ""
            if let inner = item.submenu { dropKeys(inner) }
        }
    }

    private func fill(_ entries: [BoardCardMenu.Entry]) {
        menu.removeAllItems()
        acts = []
        guard !entries.isEmpty else {
            let line = NSMenuItem(title: Self.none, action: nil, keyEquivalent: "")
            line.isEnabled = false
            menu.addItem(line)
            return
        }
        add(entries, to: menu)
    }

    private func add(_ entries: [BoardCardMenu.Entry], to menu: NSMenu) {
        for entry in entries {
            let item = NSMenuItem(title: entry.title, action: nil, keyEquivalent: "")
            if !entry.children.isEmpty {
                let inner = NSMenu(title: entry.title)
                inner.autoenablesItems = false
                add(entry.children, to: inner)
                item.submenu = inner
            } else if let act = entry.act {
                item.action = #selector(pressed(_:))
                item.target = self
                item.tag = acts.count
                acts.append(act)
                item.state = entry.ticked ? .on : .off
                Self.key(entry.key, on: item)
            }
            menu.addItem(item)
        }
    }

    /// The table's key, as AppKit writes it.
    private static func key(_ glyph: String?, on item: NSMenuItem) {
        guard let key = BoardKeys.table.first(where: { $0.glyph == glyph }),
              let code = key.keyCodes.min() else { return }
        let characters: [UInt16: Int] = [
            123: NSLeftArrowFunctionKey, 124: NSRightArrowFunctionKey,
            125: NSDownArrowFunctionKey, 126: NSUpArrowFunctionKey,
            36: 13, 49: 32, 51: 8,
        ]
        item.keyEquivalent = key.character
            ?? characters[code].flatMap(UnicodeScalar.init).map(String.init) ?? ""
        var mask: NSEvent.ModifierFlags = []
        if key.command { mask.insert(.command) }
        if key.option { mask.insert(.option) }
        item.keyEquivalentModifierMask = mask
    }

    @objc private func pressed(_ sender: NSMenuItem) {
        guard acts.indices.contains(sender.tag) else { return }
        press(acts[sender.tag])
    }
}
