import Foundation

/// The rules behind the 3 Dec 2026 phone-and-Mac parity verbs: an ad-hoc
/// terminal, accepting an outcome or asking for a revision, Move up and Move
/// down on a card line, renaming a Lead Agents tab, the Comm tab's
/// history of replies and how often a screen re-reads while it is showing.
/// Foundation only and pure, so a test tables each one without a screen.

/// Starting an assistant with no card behind it, from the Terminals screen.
/// The Mac's `AdhocSpawn`, answered the same way: the daemon re-runs every
/// guard at the press and its refusal is drawn verbatim.
enum PhoneAdhocTerminal {
    static let title = "New terminal"
    static let blurb = "An assistant in one of your projects, with no card behind it."
    static let startLabel = "Start"

    /// Why no new agent is looked for, and nothing typed, once the queue has
    /// finished with the press; nil where the Mac took it. A lost reply
    /// claims neither way.
    static func halt(state: Receipt.State?, lastError: String, note: String) -> String? {
        switch state {
        case .none:
            return "Not started."
        case .refused:
            let said = note.isEmpty ? lastError : note
            return said.isEmpty ? "The Mac did not start it." : said
        case .stuck:
            return lastError.isEmpty
                ? "No answer from the Mac. Look at the Mac before starting another."
                : lastError
        default:
            return nil
        }
    }

    /// Whether + Terminal is drawn. **Absent, never inert**: the version
    /// marker, the launcher switch, the enrolment ledger being stated, a
    /// folder to start in and an assistant this Mac can launch.
    static func shouldOffer(parityWritable: Bool, dispatchEnabled: Bool,
                            enrollmentAvailable: Bool, enrolled: [EnrolledProject],
                            tools: [String]) -> Bool {
        parityWritable && dispatchEnabled && enrollmentAvailable
            && !enrolled.isEmpty && !tools.isEmpty
    }

    /// A folder and an assistant, both chosen. Everything else is the Mac's.
    static func canStart(root: String, tool: String) -> Bool {
        !root.isEmpty && !tool.isEmpty
    }

    /// The "Run on" choices: the Mac's local choices (`local:<tag>`), for
    /// Claude only and only where the Mac says it takes a model on
    /// `spawn_terminal` — an older Mac would ignore the field and start on
    /// Claude's servers, so the row is **absent, never inert** there.
    /// Byte-equal with the panel's `AdhocSpawn.localChoices`.
    static func localChoices(tool: String, models: [String],
                             terminalSupported: Bool) -> [String] {
        tool == "claude" && terminalSupported ? models : []
    }

    /// What the press sends as `model`: the Ollama tag of the picked local
    /// choice, the whole `router:<name>` of a model router pick, `""`
    /// otherwise. Byte-equal with the panel's `AdhocSpawn.model`.
    static func model(tool: String, picked: String, models: [String]) -> String {
        guard tool == "claude", models.contains(picked) else { return "" }
        if picked.hasPrefix("local:") { return String(picked.dropFirst(6)) }
        if picked.hasPrefix("router:") { return picked }
        return ""
    }

    /// The caveat drawn under the "Run on" row for a pick: the model
    /// router's for a `router:` pick, the local model's for a `local:` one,
    /// nothing for Claude's own servers. Byte-equal with the phone's.
    static func note(picked: String, localNote: String,
                     routerNote: String) -> String {
        if picked.hasPrefix("router:") { return routerNote }
        if picked.hasPrefix("local:") { return localNote }
        return ""
    }

    /// The default folder: the shared project choice when it names an
    /// enrolled project, else the first enrolled one, else nothing.
    static func defaultRoot(active: String, enrolled: [EnrolledProject]) -> String {
        if !active.isEmpty,
           let hit = enrolled.first(where: { $0.label == active || $0.root == active }) {
            return hit.root
        }
        return enrolled.first?.root ?? ""
    }

    /// The default assistant: the first one the Mac lists that is installed.
    static func defaultTool(tools: [String], installed: [String: Bool]) -> String {
        tools.first(where: { installed[$0] ?? true }) ?? tools.first ?? ""
    }

    /// Mac and phone clocks differ a little: a row counts as started by this
    /// press when it began no earlier than the press less this much.
    static let clockSlack: Double = 30

    /// The id the new terminal's agent is told apart by: not on the snapshot
    /// in **any** bucket before the press, in the folder's own project, and
    /// started no earlier than the press. No guess beyond that: a first
    /// prompt typed into the wrong agent is worse than one not typed.
    static func newSession(
        before: Set<String>,
        now: [(session: String, project: String, startedAt: Double)],
        projectLabel: String, pressedAt: Double) -> String? {
        guard !projectLabel.isEmpty else { return nil }
        let fresh = now.filter {
            !before.contains($0.session) && $0.project == projectLabel
                && $0.startedAt >= pressedAt - clockSlack
        }
        // Two equally new agents in the project: no guess.
        return fresh.count > 1 ? nil : fresh.first?.session
    }

    /// How long and how often the phone looks for the new agent after the
    /// Mac said `started`: the row arrives with the session's first hook.
    static let findAttempts = 8
    static let findPauseSeconds: Double = 1.5

    /// The one line a first prompt types, or `""` when none was written.
    static func promptLine(_ text: String) -> String { CommRules.line(from: text) }
}

/// Wrap up on an agent: the Mac's Wrap up, which closes the terminal and
/// finishes the session's card. Offered beside Close terminal, where the row
/// says `can_close` and the Mac says `parity_verbs_writable`.
enum PhoneWrapUp {
    static let label = "Wrap up"
    static let armedLabel = "Really wrap up?"
    static let hint = "Closes the terminal tab and finishes the card"

    /// The confirmation's title for a row.
    static func question(_ name: String) -> String {
        "Wrap up \(name)? This closes its terminal and finishes its card, with no undo."
    }
}

/// Accept outcome and Ask for revision on the card screen. The Mac's
/// `OutcomeEditor`: one note per decision, the outcome's revision echoed so a
/// decision judged against an outcome that moved is refused in words.
enum PhoneOutcomeDecision {
    static let acceptLabel = "Accept outcome"
    static let reviseLabel = "Ask for revision"
    static let acceptArmed = "Really accept?"
    static let reviseArmed = "Really ask?"
    static let acceptPrompt = "Evidence of success"
    static let revisePrompt = "Reason for revision"
    static let footnote = "These decisions change no column and start no work."

    /// The note's words, trimmed. The Mac refuses an empty one for both.
    static func note(_ text: String) -> String {
        text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Whether a decision may be sent: the report is the Mac's own and
    /// available, and the note says something.
    static func canDecide(reportAvailable: Bool, note: String) -> Bool {
        reportAvailable && !Self.note(note).isEmpty
    }

    /// The wire fields. `expected_outcome_revision` is the revision the
    /// screen drew; `request_key` is one per press, so a replay is one
    /// decision.
    static func fields(cardId: String, revision: Int, key: String,
                       note: String) -> [String: String] {
        ["card_id": cardId,
         "expected_outcome_revision": String(revision),
         "request_key": key,
         "evidence": Self.note(note)]
    }
}

/// Move up and Move down on an opened card line. The Mac moves a card by
/// dropping it before another (`board_reorder`: `before_id`, empty appends);
/// the phone does the same with a button, one place at a time.
enum PhoneCardReorder {
    static let upLabel = "Move up"
    static let downLabel = "Move down"

    struct Slot: Equatable {
        var column: String
        var beforeId: String
    }

    /// The column's order is the daemon's (`CARD_ORDER_SQL`: priority first,
    /// then position), so a card only trades places with a neighbour of the
    /// **same priority** — anything else would move nothing the person can
    /// see. `column` lists `(id, priority)` for the cards the person sees,
    /// top first. Nil where there is nowhere to go.
    static func slot(moving id: String, up: Bool, column name: String,
                     in column: [(id: String, priority: String)]) -> Slot? {
        guard let at = column.firstIndex(where: { $0.id == id }) else { return nil }
        let priority = column[at].priority
        if up {
            guard at > 0, column[at - 1].priority == priority else { return nil }
            return Slot(column: name, beforeId: column[at - 1].id)
        }
        guard at + 1 < column.count, column[at + 1].priority == priority else { return nil }
        // Down: drop before the card after the next, or append at the end.
        if at + 2 < column.count, column[at + 2].priority == priority {
            return Slot(column: name, beforeId: column[at + 2].id)
        }
        // The next card is the last of its priority. Appending would also
        // cross lower priorities, which the store orders after it anyway,
        // so the append lands in the same place.
        return Slot(column: name, beforeId: "")
    }

    static func fields(cardId: String, slot: Slot) -> [String: String] {
        ["card_id": cardId, "column_name": slot.column, "before_id": slot.beforeId]
    }
}

/// Renaming a Lead Agents tab: the Mac's long-press Rename and Reset name.
enum PhoneTabRename {
    static let renameLabel = "Rename…"
    static let resetLabel = "Reset name"
    /// `mission.TAB_NAME_MAX`. The Mac cleans and caps again; this keeps the
    /// field honest.
    static let maxChars = 24

    /// One line, control characters dropped, trimmed, at most `maxChars`.
    static func clean(_ text: String) -> String {
        var out = String.UnicodeScalarView()
        for scalar in text.unicodeScalars {
            if scalar == "\n" || scalar == "\r" || scalar == "\t" {
                out.append(" ")
            } else if scalar.value >= 32 && scalar.value != 127 {
                out.append(scalar)
            }
        }
        let flat = String(out).trimmingCharacters(in: .whitespacesAndNewlines)
        return String(flat.prefix(maxChars)).trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// `main` is the empty id on the wire.
    static func fields(tab: String, name: String) -> [String: String] {
        ["tab": tab, "name": clean(name)]
    }

    /// Whether a name is worth sending: it changed, or it is being reset.
    static func changes(current: String, to name: String) -> Bool {
        clean(name) != current
    }
}

/// How often a screen looks again while it is showing.
enum PhoneLiveRefresh {
    /// Worktrees, History, Plans and Scouting re-read on their own at this
    /// pace while on screen, and never while hidden or in the background.
    static let listSeconds: Double = 30
    /// The open terminal, away: the sealed `terminal` read on its own faster
    /// loop while the pane is up, instead of waiting for the 8 s check-in.
    static let awayTerminalSeconds: Double = 4
    /// The relay admits `RELAY_MAX_FRAMES_PER_MINUTE` (60) frames a minute
    /// per device. A check-in every 8 s spends at most four of its five
    /// frames (the terminal leg is the follow loop's while it runs) and the
    /// loop one per `awayTerminalSeconds`: 7.5 x 4 + 15 = 45, leaving room
    /// for writes. Pinned by `test_phone_parity_verbs.py`.
    static let checkInSeconds: Double = 8
    static let checkInFramesWhileFollowing = 4

    /// Whether another read is due: showing, the app in front, long enough
    /// since the last one.
    static func due(showing: Bool, active: Bool, since last: Date, now: Date,
                    every: Double = listSeconds) -> Bool {
        showing && active && now.timeIntervalSince(last) >= every
    }

    /// Whether the away terminal loop should ask: a watched session, the
    /// pane listening, away, in the foreground.
    static func awayTerminalAsks(watching: Bool, listening: Bool, away: Bool,
                                 foreground: Bool) -> Bool {
        watching && listening && away && foreground
    }
}
