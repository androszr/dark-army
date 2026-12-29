import AppKit
import SwiftUI

// The panel's one keyboard reader. Split out of `main.swift` on 20 Sep 2026;
// the ordering it enforces — a focused hosted terminal first, then the
// switcher, then the triage rungs — is `docs/panel-window-contract.md`'s.
extension AppDelegate {
    /// A board card's question is a pop-up, not a sheet: while one is up, on
    /// the board or in the pop-up's own window, every key is the question's.
    static func handsToCardQuestion(askUp: Bool, boardOnShow: Bool,
                                    inPopover: Bool) -> Bool {
        askUp && (boardOnShow || inPopover)
    }

    /// What has the keyboard, as the board's keys ask it. A sheet, another
    /// window and a focused terminal were all handed their key above.
    func boardContext(_ event: NSEvent) -> BoardKeys.Context {
        let window = event.window ?? NSApp.keyWindow
        return BoardKeys.Context(
            boardShown: windowNav.spot.place == .board,
            agentOpen: windowNav.spot.agent != nil,
            field: keys.editing || DictationFocus.isEditing(window),
            terminal: keys.terminalFocused || TerminalFocus.holdsCaret(window),
            sheet: panel?.attachedSheet != nil,
            question: boardState.cardAsk != nil,
            popup: keys.listOpen || windowNav.commandState.pageCovered
                || BoardMenuWatch.shared.open,
            otherWindow: window != nil && window !== panel)
    }

    /// ⌘↩ on the Board is a key of the board: once a press, and only while
    /// it has a button to press.
    private func boardLets(_ command: WindowCommand, _ event: NSEvent) -> Bool {
        guard command == .mainPress, RailLayout.boardOnShow(windowNav.spot) else { return true }
        return !event.isARepeat && BoardKeys.takes(boardContext(event))
            && BoardPickActions(state: boardState, client: client).mainPress != nil
    }

    /// A key for the hosted terminal that has the caret in `window`; `triage`
    /// hears the window's own keys. Nil: taken.
    private func terminalKey(_ event: NSEvent, in window: NSWindow?,
                             triage: (TriageIntent) -> Void) -> NSEvent? {
        if TerminalFocus.stillHandedOver(keyCode: event.keyCode, isRepeat: event.isARepeat,
                                         command: event.modifierFlags.contains(.command)),
           TerminalFocus.holdsCaret(window) { return nil }
        switch TerminalKeys.verdict(
            keyCode: event.keyCode,
            flags: event.modifierFlags,
            characters: event.charactersIgnoringModifiers) {
        case .type(let bytes):
            return TerminalFocus.send(bytes, to: window)
                ? nil : event
        case .triage(let intent):
            // ⌥⌘1 to ⌥⌘4: the page's tabs. Consumed even where no
            // tabs are on show (Lead Agents' column), so the
            // press never reaches SwiftTerm's unhandled-selector
            // print; the view does nothing with it there.
            triage(intent)
            return nil
        case .app(let action):
            guard let view = TerminalFocus.terminal(in: window) else {
                return event
            }
            switch action {
            case .copy:
                // **Validated, as the Edit menu validates it.**
                // `validateUserInterfaceItem` gates `copy:` on
                // `selection.active`, but calling the method straight
                // bypasses that — and SwiftTerm's `copy(_:)` is
                // unconditional: with no selection it does
                // `clearContents()` and writes an empty string, so
                // ⌘C on an unselected screen would **wipe the system
                // clipboard**. With no selection this does nothing,
                // exactly as VS Code.
                guard view.selection?.active == true else { return nil }
                view.copy(self)
            case .paste: view.paste(self)
            case .selectAll: view.selectAll(self)
            }
            return nil
        case .nobody:
            // Only where a terminal really holds the caret. This
            // branch is entered on the 0.15s poll *or* `holdsCaret`,
            // so for up to 150 ms after the caret leaves the pane the
            // flag is still true — and swallowing ⌘X / ⌘Z there would
            // take them away from the board's search field, which had
            // them before this table existed.
            return TerminalFocus.terminal(in: window) != nil
                ? nil : event
        case .swiftTerm:
            return event
        }
    }

    func installKeyMonitor() {
        NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            guard let self else { return event }
            // A copy that starts with the talk key finds its marked words.
            DictationFocus.giveBack(event)
            if HeldReturn.swallows(code: event.keyCode, repeats: event.isARepeat) { return nil }
            // **The strip's menu owns every key it is sent**, before anything
            // of the window behind it: Escape there closes the menu alone.
            if self.stripMenu?.owns(event.window) == true || self.stripMenu?.isKey == true {
                return event
            }
            // **A sheet owns every key it is sent.** The card sheet is a form of
            // text fields, and none of them publish to `KeyRouter` — only the
            // panel's filter, the reply strip and the board search do — so
            // `keys.editing` is false while somebody is typing a title, and the
            // letter verbs below ate the press: Space, S, D, R, W and `/` never
            // reached the field, which is a form that silently refuses half the
            // alphabet. Two tests, because one of them is narrow and the other
            // is total. `event.window?.isSheet` is the direct one — true of
            // exactly the presses aimed at a sheet, however the sheet is
            // presented and whichever window it is attached to — but `window`
            // is optional and an event that arrives without one would fall
            // straight through it into the verbs. `panel.attachedSheet` closes
            // that: while a sheet is up nothing typed anywhere is triage, and
            // the tracked content view is `panel.contentView`. Escape is
            // covered by this
            // guard too, and is handed back for AppKit to dismiss the sheet
            // with rather than consumed.
            // **Find anything floats over the frame and steers its own list**:
            // ↑ / ↓ move the cursor, Return runs the entry and Escape closes,
            // while every other key types into its search box. A sheet over it
            // (⌘T's) keeps its own keys. Above the caret guards, which would
            // otherwise hand the arrows to the field editor (`CommandPaletteKeys`, `CommandPalette.key`).
            if CommandPaletteKeys.isOpen,
               self.panel?.attachedSheet == nil, CommandPaletteKeys.owns(event.window),
               let key = CommandPalette.key(for: event.keyCode) {
                CommandPaletteKeys.perform(key)
                return nil
            }
            // **Escape ends a hold of a chat's microphone first of all**, and
            // sends nothing.
            if event.keyCode == 53, let cancel = TalkMic.cancelHold {
                cancel()
                return nil
            }
            if event.window?.isSheet == true || self.panel?.attachedSheet != nil {
                return event
            }
            // **And a card's question**, which the sheet test does not see:
            // Return would jump to an agent and a letter would triage one.
            if AppDelegate.handsToCardQuestion(
                askUp: self.boardState.cardAsk != nil,
                boardOnShow: self.windowNav.spot.place == .board
                    && self.windowNav.spot.agent == nil,
                inPopover: event.window !== self.panel
                    && event.window?.parent === self.panel) {
                return event
            }
            // **A pop-up of the main window keeps its keys** — a tab's close
            // question takes Return and Escape, and the triage rungs below
            // must not jump to an agent in its place.
            if KeyRouter.popupKeepsKeys(event.window, main: self.panel) {
                return event
            }
            // A terminal tab's rename field keeps every key, Escape included.
            if self.keys.tabRenaming { return event }
            // **And the card window owns every key it is sent**, for exactly
            // the reason above: it is that same form of text fields, moved out
            // of the sheet into its own window (`CardWindow.swift`), so both
            // tests above go false while somebody types a title and the letter
            // verbs would eat the alphabet again. Same two-test shape — `owns`
            // is the narrow one (identity against the controller's window) and
            // `isKey` the total one, covering an event that arrives with no
            // window while the card window is key, exactly `attachedSheet`'s
            // role above. **Below** the sheet guard on purpose: a file chooser
            // or dialog sheet attached to the card window has to satisfy
            // `isSheet` first.
            if self.cardWindow?.owns(event.window) == true
                || self.cardWindow?.isKey == true {
                return event
            }
            // **And so does every card's own window**, with its pop-ups and
            // its sheets.
            if self.cardWindows?.owns(event.window) == true
                || self.cardWindows?.isKey == true {
                return event
            }
            // **And the Library's own window owns every key it is sent**,
            // same two-test shape beside the card-window guard: a note is
            // edited there, and a press there must never fire a triage key on
            // the page behind it. Escape is its own (`take`): it leaves the
            // note being edited, or closes the window.
            if self.libraryWindow?.owns(event.window) == true
                || self.libraryWindow?.isKey == true {
                let modified = !event.modifierFlags
                    .intersection([.command, .control, .option]).isEmpty
                return self.libraryWindow?.take(keyCode: event.keyCode,
                                                modified: modified) == true ? nil : event
            }
            // **And the Flags window**, same two-test shape: its key, version
            // and commit fields are editors with no caret guard of their own.
            if self.flagsWindow?.owns(event.window) == true
                || self.flagsWindow?.isKey == true {
                return event
            }
            // **And the New look window** and its pop-up question: its
            // digits, Return and Esc are the sample's own.
            if self.newLookWindow?.owns(event.window) == true
                || self.newLookWindow?.isKey == true {
                return event
            }
            // **And a terminal in its own window**: its terminal types as the
            // main window's does, ⇧⌘W asks there, and nothing pressed in it
            // reaches the agents behind.
            if let own = TerminalWindows.shared.owner(of: event.window ?? NSApp.keyWindow) {
                return own.key(event) { self.terminalKey($0, in: $1) { _ in } }
            }
            // **And the Checks window**, same two-test shape: its search and
            // note fields are editors with no caret guard of their own.
            if self.manualChecksWindow?.owns(event.window) == true
                || self.manualChecksWindow?.isKey == true {
                return event
            }
            // **And the project picker**, same two-test shape: its search box
            // has no caret guard of its own, and Escape there closes the list
            // rather than hiding the panel (`ProjectPicker.swift`).
            if ProjectPickerKeys.owns(event.window)
                || (ProjectPickerKeys.isOpen && event.window !== self.panel) {
                return event
            }
            // **And the pairing QR owns every key it is sent**, same two-test
            // shape, **below** the sheet and card-window guards: S/R/D/W must
            // not fire while the QR is key, and Escape must close the pairing
            // window (it is closable) rather than hide the panel.
            if PairingWindowController.current?.owns(event.window) == true
                || PairingWindowController.current?.isKey == true {
                return event
            }
            // **And the settings window owns every key it is sent**, same
            // two-test shape, **below** the sheet guard: the enrolment
            // `NSOpenPanel` and any alert have to satisfy `isSheet` first.
            // Without this, `s`/`d`/`r`/`w`/`/` typed into the search field
            // would fire as triage on the agent list behind it, and Escape
            // would hide the panel instead of clearing the box.
            if self.settingsWindow?.owns(event.window) == true
                || self.settingsWindow?.isKey == true {
                return event
            }
            // **A large picture over the panel owns every key** (`ChatPictureViewer`):
            // Escape closes it and reaches nothing else, not the chat's Stop,
            // the terminal or the panel.
            if event.window == nil || event.window === self.panel,
               ChatPictureViewer.shared.handle(keyCode: event.keyCode,
                                               modifiers: event.modifierFlags) {
                return nil
            }
            // **A focused native terminal owns every key it is sent** — not
            // Escape alone. Space, Tab, ↑ ↓ ← →, Return and the letter verbs
            // are all keys the agent on the other end of the pty reads, and
            // every one of them was consumed here before it reached the pane.
            // The `keys.editing` floor further down does not cover it: that
            // flag is raised from a 0.15s focus *poll* through the one
            // `stripEditing` boolean the reply strip also writes and the
            // selection watcher clears, so at any moment it reads false with
            // the caret in the pane, Space vanished and typing a word with a
            // "w" in it pressed **Close terminal** — twice, arm then confirm,
            // and the terminal the person was typing into ended. Two tests,
            // the shape the window guards above use: the published flag, and
            // the floor that cannot lag — AppKit's own answer about who holds
            // the caret at the instant of the press.
            let terminalWindow = event.window ?? NSApp.keyWindow
            if self.keys.terminalFocused || TerminalFocus.holdsCaret(terminalWindow) {
                // …and a handful of them AppKit will not carry there by
                // itself: ⌘⌫ and its family arrive as editing selectors
                // SwiftTerm has no case for and are dropped in silence, and
                // ⇧⏎ arrives with its modifiers already discarded. One pure
                // table decides for every combination — `TerminalKeys` —
                // and this is the only place its verdicts are performed.
                return self.terminalKey(event, in: terminalWindow) { self.keys.send($0) }
            }
            // **The window's own keys** (`WindowCommands`, the one table).
            // Below the terminal branch, which takes only the ⌘ rows; above
            // the switcher and caret guards, since none of these types.
            let chordFlags = event.modifierFlags
            if let command = WindowCommands.command(
                keyCode: event.keyCode,
                characters: event.charactersIgnoringModifiers,
                command: chordFlags.contains(.command),
                option: chordFlags.contains(.option),
                control: chordFlags.contains(.control),
                shift: chordFlags.contains(.shift)) {
                // A page's keys stay with a field that has the caret, and
                // with whoever owns them where the page has none.
                let field = WindowCommands.fieldKeys.contains(command)
                if field {
                    if self.windowNav.commandState.enabled(command),
                       self.panel?.attachedSheet == nil {
                        self.keys.send(.window(command))
                        return nil
                    }
                } else if !WindowCommands.pageKeys.contains(command)
                    || (!self.keys.editing
                        && !DictationFocus.isEditing(event.window ?? NSApp.keyWindow)
                        && self.windowNav.commandState.enabled(command)
                        && self.boardLets(command, event)) {
                    self.keys.send(.window(command))
                    return nil
                }
            }
            // **A focused control owns every key it is sent** — the rung
            // below the terminal and above Escape and the verbs. Today that
            // is the card face's assistant switcher (`ProviderSwitch`),
            // which handles ← / → / Space / Return / Escape itself; consumed
            // here, the arrows would move the row selection and the switcher
            // would look focused and do nothing.
            if self.keys.controlFocused { return event }
            // ← and → on a focused terminal tab show the next one.
            if self.keys.tabRowFocused, event.keyCode == 123 || event.keyCode == 124 {
                return event
            }
            // The keys of a question on the open agent's page.
            if self.keys.askHeld,
               event.modifierFlags.intersection([.command, .control, .option]).isEmpty,
               TriageKeys.askOwns(keyCode: event.keyCode, characters: event.characters) {
                return event
            }
            // **⌥⌘1 to ⌥⌘4 show the open agent's tabs**, each only while its
            // tab is on offer. Above the
            // modifier and caret guards on purpose: the chord types nothing,
            // so it works with the caret in a reply box or the chat
            // composer. Any other press falls through unchanged.
            if !self.keys.detailTabsShown.isEmpty {
                let flags = event.modifierFlags
                if let intent = TriageKeys.detailChord(keyCode: event.keyCode,
                                                       command: flags.contains(.command),
                                                       option: flags.contains(.option),
                                                       control: flags.contains(.control),
                                                       shift: flags.contains(.shift)),
                   self.keys.detailTabsShown.contains(intent) {
                    self.keys.send(intent)
                    return nil
                }
            }
            // Anything with a command or control modifier belongs to the system
            // or to the field editor (⌘A, ⌘V, ⌘Q), never to triage.
            let modified = event.modifierFlags
                .intersection([.command, .control, .option])
                .isEmpty == false

            if event.keyCode == 53 {                     // Escape
                // Ordering documentation, and nothing else: a sheet is the
                // innermost thing Escape backs out of — before the filter,
                // before a drilled-in project, before the panel itself — so the
                // rank is written where the ladder is. The guard at the top of
                // this monitor tests the same `attachedSheet` — and the card
                // window beside it — and returns
                // first, so this line cannot fire; it is kept because the
                // sequence below is the thing a reader is here for, and the
                // reason Escape must not be consumed with a card open (it would
                // collapse the whole sidebar and take the card with it) belongs
                // beside the rungs it outranks. With the card in its own
                // window, its Close button carries `.cancelAction`, so a
                // passed-through Escape presses it — and is refused while a
                // create is on the wire, like every other close route. Delete it if you would rather
                // read that as prose — but do not delete the top guard on the
                // strength of it: this one covers Escape only.
                if self.panel?.attachedSheet != nil { return event }
                // **The chat composer gets Escape first** (13 Dec 2026): with
                // the caret in it, Escape puts a completion popover away or
                // stops a running turn, and only otherwise falls to the
                // ladder below, whose first rung gives the caret up. This
                // monitor sees the key before the view's own
                // `.keyboardShortcut(.escape)`, which therefore never fired.
                if let field = self.panel?.firstResponder as? CyberNSTextView,
                   field.onEscape() { return nil }
                // A popover of this window (the limits, More) closes itself.
                if let popover = event.window, popover !== self.panel,
                   popover.parent === self.panel { return event }
                // The rank is `RailLayout.escapeRung`'s, table-tested: a
                // text box is given up first, then the list under the coral
                // label, the floating Chief column, an open report, the open
                // agent and the drill; then Back. It never hides the window.
                self.backOut()
                return nil
            }
            // **The board's own keys** (`BoardKeys`, the one table), before
            // the agents' arrows and letters. A control Tabbed onto keeps
            // Return and Space, as below.
            if let action = self.boardAction(event),
               modified || !TriageKeys.handsToControl(
                keyCode: event.keyCode, characters: event.charactersIgnoringModifiers,
                controlFocused: FocusedControls.shared.holdsFocus) {
                // The choice and the keyboard focus are never two cards.
                if TriageKeys.endsControlFocus(keyCode: event.keyCode) {
                    FocusedControls.shared.clear()
                    self.panel?.makeFirstResponder(nil)
                }
                PanelUsage.shared.boardKey(action)
                self.boardState.keyPresses.send(action)
                return nil
            }
            // **Tab is AppKit's**: a plain Tab or ⇧Tab walks the keyboard
            // focus between the drawn buttons (Full Keyboard Access), so it
            // is never consumed here.
            guard !modified else { return event }

            // A focused message field or filter keeps the caret. Arrows and
            // Enter used to sit above this guard and retarget the waiter
            // (destroying the draft) while Space was already gated.
            guard !self.keys.editing else { return event }
            // …and so does a caret the view never published. `KeyRouter`
            // is raised by exactly three fields — the fleet filter, the reply
            // strip, the board search — so a caret anywhere else left the
            // letter verbs eating the alphabet, and an outside dictation app
            // inserting by simulated keystrokes had its transcript read as
            // triage: a dictated "stop" armed **Stop**. Asking AppKit who
            // holds the caret only ever *widens* the pass-through and never
            // narrows it, so the rule above stands and this is its floor:
            // `DictationFocus.isEditing` answers for the window's own first
            // responder, which is the field editor SwiftUI edits every
            // `TextField` through and the `NSTextView` behind every
            // `TextEditor` — a hidden or unparented one answering no, so a
            // search field that has scrolled out of existence cannot hold
            // the keyboard hostage.
            guard !DictationFocus.isEditing(event.window ?? NSApp.keyWindow) else {
                return event
            }
            // A control Tabbed onto (Full Keyboard Access) takes Return and
            // Space: they press it, not the selected row. The decision is
            // `TriageKeys.handsToControl`'s; with nothing focused it is no.
            if TriageKeys.handsToControl(keyCode: event.keyCode,
                                         characters: event.charactersIgnoringModifiers,
                                         controlFocused: FocusedControls.shared.holdsFocus) {
                return event
            }
            // The question over a terminal let go of the keyboard and the
            // terminal does not have it yet: a letter for it never triages.
            if TerminalFocus.meantForQuestion(keyCode: event.keyCode, in: terminalWindow) {
                return nil
            }
            // An arrow moves the selection, so it ends the focused control's
            // claim and takes the focus off it: the selection and the focus
            // are never two cursors (`TriageKeys.endsControlFocus`).
            if TriageKeys.endsControlFocus(keyCode: event.keyCode) {
                FocusedControls.shared.clear()
                self.panel?.makeFirstResponder(nil)
            }

            switch event.keyCode {
            case 126: self.keys.send(.up);   return nil   // ↑
            case 125: self.keys.send(.down); return nil   // ↓
            case 36, 76: self.keys.send(.jump); return nil // Return / Enter
            default: break
            }
            switch event.keyCode {
            case 123: self.keys.send(.left);  return nil  // ←
            case 124: self.keys.send(.right); return nil  // →
            default: break
            }
            // The letter verbs are one table (`TriageKeys`), the same list
            // the keys legend draws; a character it does not name — a plain
            // Tab among them — is handed back to AppKit.
            if let chars = event.charactersIgnoringModifiers?.lowercased(),
               let intent = TriageKeys.intent(for: chars) {
                self.keys.send(intent)
                return nil
            }
            return event
        }
    }

    /// The board's own key this press is, or nil: not one, or something else
    /// has the keyboard.
    func boardAction(_ event: NSEvent) -> BoardKeys.Action? {
        let flags = event.modifierFlags
        guard let action = BoardKeys.action(
            keyCode: event.keyCode, characters: event.charactersIgnoringModifiers,
            command: flags.contains(.command), option: flags.contains(.option),
            control: flags.contains(.control), shift: flags.contains(.shift),
            repeats: event.isARepeat),
              BoardKeys.takes(self.boardContext(event)) else { return nil }
        // Marked words are what ⌘C copies, and with no chosen card the
        // board has nothing to copy: the key is Edit ▸ Copy's.
        if action == .copyTitle,
           MarkedWords.held(in: event.window ?? NSApp.keyWindow)
               || boardState.chosenCard(in: client.snapshot.board) == nil {
            return nil
        }
        return action
    }

    /// Escape in the main window: the one thing that is innermost goes.
    func backOut() {
        let onBoard = RailLayout.boardOnShow(windowNav.spot)
        switch RailLayout.escapeRung(editing: keys.editing,
                                     filterActive: keys.filterActive,
                                     listOpen: keys.listOpen,
                                     columnOpen: windowNav.column.overlayOpen,
                                     boardLook: onBoard && boardState.look != nil,
                                     boardShip: onBoard && boardState.shipOpen,
                                     boardSearching: onBoard && boardState.searching,
                                     boardPicked: onBoard && !boardState.pick.isEmpty,
                                     detailOpen: keys.detailOpen,
                                     drilledIn: keys.drilledIn) {
        case .endEditing:
            // Ends typing, or clears the search that is left: a
            // filter is a thing you back out of even when the field
            // no longer has focus. A focused reply field's caret
            // lives inside its own view, so it is resigned here too.
            if onBoard, boardState.searchFocused { boardState.clearWords() }
            keys.escapeText()
            panel?.makeFirstResponder(nil)
        case .closeList:
            keys.send(.closeList)
        case .closeColumn:
            windowNav.column.overlayOpen = false
        case .closeLook:
            boardState.look = nil
        case .closeShip:
            boardState.shipOpen = false
        case .clearSearch:
            boardState.clearSearch()
        case .clearChoice:
            boardState.pick.clear()
            boardState.pickRefusal = ""
        case .deselect:
            keys.send(.deselect)
        case .popDrill:
            keys.send(.back)
        case .back:
            keys.send(.leavePlace)
        }
    }
}
