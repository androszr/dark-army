import AppKit
import SwiftUI

// The panel's one keyboard reader. Split out of `main.swift` on 20 Sep 2026;
// the ordering it enforces — a focused hosted terminal first, then the
// switcher, then the triage rungs — is `docs/panel-window-contract.md`'s.
extension AppDelegate {
    func installKeyMonitor() {
        NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            guard let self else { return event }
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
            // **The command palette is a sheet that steers its own list**:
            // ↑ / ↓ move the cursor, Return runs the entry and Escape closes,
            // while every other key types into its search box. Above the
            // sheet guard, which would otherwise hand the arrows to the
            // field editor (`CommandPaletteKeys`, `CommandPalette.key`).
            if CommandPaletteKeys.isOpen,
               event.window?.isSheet == true || CommandPaletteKeys.owns(event.window),
               let key = CommandPalette.key(for: event.keyCode) {
                CommandPaletteKeys.perform(key)
                return nil
            }
            if event.window?.isSheet == true || self.panel?.attachedSheet != nil {
                return event
            }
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
            // **And the knowledge window owns every key it is sent**, same
            // two-test shape beside the card-window guard: an editor there
            // without a caret guard eats triage keys. `owns` is the narrow
            // one and `isKey` the total one, **below** the sheet test so a
            // file chooser attached to it satisfies `isSheet` first.
            if self.knowledgeWindow?.owns(event.window) == true
                || self.knowledgeWindow?.isKey == true {
                return event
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
            // **And the Hard rules window**, same two-test shape as the
            // Checks window's: it is a read-only list, but a press there must
            // never fire a triage key on the board behind it.
            if self.hardRulesWindow?.owns(event.window) == true
                || self.hardRulesWindow?.isKey == true {
                return event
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
            // **And the access-log window**, same two-test shape and the
            // same place in the ladder.
            if self.accessLogWindow?.owns(event.window) == true
                || self.accessLogWindow?.isKey == true {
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
                switch TerminalKeys.verdict(
                    keyCode: event.keyCode,
                    flags: event.modifierFlags,
                    characters: event.charactersIgnoringModifiers) {
                case .type(let bytes):
                    return TerminalFocus.send(bytes, to: terminalWindow)
                        ? nil : event
                case .triage(let intent):
                    // ⌥⌘1 / ⌥⌘2: the detail's tabs. Consumed even where no
                    // tabs are on show (Lead Agents' column), so the
                    // press never reaches SwiftTerm's unhandled-selector
                    // print; the view does nothing with it there.
                    self.keys.send(intent)
                    return nil
                case .app(let action):
                    guard let view = TerminalFocus.terminal(in: terminalWindow) else {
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
                    return TerminalFocus.terminal(in: terminalWindow) != nil
                        ? nil : event
                case .swiftTerm:
                    return event
                }
            }
            // **⌘K opens the command palette and ⌥⌘0 hides or shows the
            // fleet rail** (`TriageKeys.windowChord`). Below the terminal
            // branch, which keeps ⌘K as its clear and hands ⌥⌘0 back as
            // `.triage`; above the switcher guard, whose keys these are
            // not, and above the caret guards, since neither chord types.
            // Never ⌘J: the jump list is its own card.
            let chordFlags = event.modifierFlags
            if let intent = TriageKeys.windowChord(keyCode: event.keyCode,
                                                   command: chordFlags.contains(.command),
                                                   option: chordFlags.contains(.option),
                                                   control: chordFlags.contains(.control),
                                                   shift: chordFlags.contains(.shift)) {
                self.keys.send(intent)
                return nil
            }
            // **A focused control owns every key it is sent** — the rung
            // below the terminal and above Escape and the verbs. Today that
            // is the card face's assistant switcher (`ProviderSwitch`),
            // which handles ← / → / Space / Return / Escape itself; consumed
            // here, the arrows would move the row selection and the switcher
            // would look focused and do nothing.
            if self.keys.controlFocused { return event }
            // **⌥⌘1 / ⌥⌘2 show the agent detail's Summary and Terminal
            // tabs**, while a detail with tabs is on show. Above the
            // modifier and caret guards on purpose: the chord types nothing,
            // so it works with the caret in a reply box or the chat
            // composer. Any other press falls through unchanged.
            if self.keys.detailTabsShown {
                let flags = event.modifierFlags
                if let intent = TriageKeys.detailChord(keyCode: event.keyCode,
                                                       command: flags.contains(.command),
                                                       option: flags.contains(.option),
                                                       control: flags.contains(.control),
                                                       shift: flags.contains(.shift)) {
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
                // The rank is `RailLayout.escapeRung`'s, table-tested: a
                // text box is given up first, then an open History run,
                // then a chosen History day, then History itself, then an
                // open report, then the Reports tab, then
                // the selected agent's detail, then the drill, then the
                // panel hides.
                switch RailLayout.escapeRung(editing: self.keys.editing,
                                             filterActive: self.keys.filterActive,
                                             detailOpen: self.keys.detailOpen,
                                             drilledIn: self.keys.drilledIn,
                                             historyOpen: self.keys.historyOpen,
                                             reportOpen: self.keys.reportOpen,
                                             reportsOpen: self.keys.reportsOpen,
                                             autopilotOpen: self.keys.autopilotOpen,
                                             scoutingOpen: self.keys.scoutingOpen,
                                             terminalsOpen: self.keys.terminalsOpen) {
                case .endEditing:
                    // A filter is a thing you back out of before the panel is,
                    // even when the field itself no longer has focus.
                    self.keys.send(.clearFilter)
                    // …and a focused reply field is a *second* thing Escape has
                    // to be able to leave. `clearFilter` only ever touched the
                    // filter, so with a reply field focused this branch
                    // swallowed the press and changed nothing: Escape neither
                    // released the caret nor closed the panel, and clicking
                    // outside was the only way out. Resigning first responder
                    // here rather than in the view because the field's focus
                    // lives inside `ReplyBar`; the intent clears the flag that
                    // tells this monitor letters are being typed.
                    self.keys.send(.endEditing)
                    self.panel?.makeFirstResponder(nil)
                case .leaveHistory:
                    self.keys.send(.leaveHistory)
                case .closeReport:
                    self.keys.send(.closeReport)
                case .leaveReports:
                    self.keys.send(.leaveReports)
                case .leaveAutopilot:
                    self.keys.send(.leaveAutopilot)
                case .leaveScouting:
                    self.keys.send(.leaveScouting)
                case .closeTerminals:
                    self.keys.send(.closeTerminals)
                case .deselect:
                    self.keys.send(.deselect)
                case .back:
                    self.keys.send(.back)
                case .hide:
                    PanelUsage.shared.stampHidden(.escape)
                    self.hide()
                }
                return nil
            }
            // **Tab is AppKit's**: a plain Tab or ⇧Tab walks the keyboard
            // focus between the drawn buttons (Full Keyboard Access), so it
            // is never consumed here. The rail's tabs moved to ⌃Tab / ⌃⇧Tab,
            // the browser's chord, and only while no text box holds the caret.
            switch event.keyCode {
            case 48:                                          // ⌃Tab / ⌃⇧Tab
                let chord = event.modifierFlags.intersection([.command, .control, .option])
                guard chord == .control, !self.keys.editing,
                      !DictationFocus.isEditing(event.window ?? NSApp.keyWindow) else {
                    return event
                }
                self.keys.send(event.modifierFlags.contains(.shift) ? .prevTab : .nextTab)
                return nil
            default: break
            }
            guard !modified else { return event }

            // A focused ReplyBar or filter keeps the caret. Arrows and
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
}
