import Foundation
import SwiftUI

/// What happened to every press, from *sent* to *accepted* to
/// *confirmed-by-what-you-can-see*.
///
/// The phone's two-state hold — a button that stops looking busy after twelve
/// seconds whether the Mac acted or not, and a press made out of reach that
/// is simply gone — is what this replaces. A receipt is written down **before**
/// the press goes, carries a one-time mark the Mac remembers for a while
/// (`command_receipts.py`), and closes only on evidence: the snapshot showing
/// what the press did. A press whose effect never turns up goes `stuck` and
/// **stays listed**, which is the whole point of that state.
///
/// The idempotency is the pair: the token makes a replay the same press
/// rather than a second one on the Mac's side, and `Outbox`'s own rule —
/// never resend what you can check — covers the window the Mac's memory-only
/// ledger forgets across a restart.

/// What a receipt watches for, to know its press actually happened.
///
/// The first four cases are **today's four settling predicates**, moved here
/// verbatim rather than restated, so the rules cannot fork: a row leaving the
/// live buckets, a row leaving `waiting` or standing on a different question,
/// a card leaving the board, and a pipeline dial reporting the asked-for
/// value.
enum ReceiptEffect: Codable, Equatable {
    /// The session should shortly stop being listed as live.
    case rowGone(sessionId: String)
    /// The session should shortly be listed **nowhere** — not live, not
    /// finished, not abandoned. The judge for a verb offered on a row that
    /// is *already* out of the live buckets (`delete_abandoned_agent`,
    /// whose subject is abandoned by definition): `.rowGone` would read
    /// "already happened" on the very snapshot that offers the button.
    case rowGoneAnywhere(sessionId: String)
    /// The row's question should shortly go, or change.
    case questionGone(sessionId: String, questionId: String)
    /// A reply typed at a waiting row: judged like `.questionGone` — the
    /// row leaving `waiting` or standing on a different question — **but
    /// it carries a payload** (the person's words), so it is never
    /// dropped unsent as goal-achieved (`evidenceBeforeSending`), and a
    /// row that stays waiting (blocked on a permission, a channel message
    /// not yet consumed) closes it `.done` after `ReceiptLedger.replyHold`
    /// rather than `.stuck` at the effect deadline: the 200 said the Mac
    /// delivered it, and the hold exists only for the duplicate window.
    case replyHold(sessionId: String, questionId: String)
    /// The card should shortly leave the board.
    case cardGone(cardId: String)
    /// The card should shortly be in this column.
    case cardColumn(cardId: String, column: String)
    /// The card's change number should shortly be at least this.
    case cardRevision(cardId: String, atLeast: Int)
    /// The card should shortly carry a session.
    case cardLinked(cardId: String)
    /// The board should shortly report this dial at this value.
    case preference(key: String, want: String)
    /// The store-wide Done set should shortly differ from this count+token.
    case doneScopeChanged(count: Int, token: String)
    /// One project's Done set should shortly differ from this count+token,
    /// or be gone.
    case doneProjectScopeChanged(root: String, count: Int, token: String)
    /// The prompt should shortly stop being listed for that session.
    case permissionGone(sessionId: String, requestId: String)
    /// The card should shortly carry **this** plan approval. The digest
    /// travels with the effect because a card whose plan changed since an
    /// older approval already carries a non-empty `plan_approved`, and
    /// "any approval" would read as landed on the very snapshot that
    /// offers Approve. An empty digest (an older caller) falls back to
    /// "any approval".
    case planApproved(cardId: String, digest: String)
    /// The card should shortly name this assistant. A one-field toggle
    /// with no revision guard used to settle as `.none` on the Mac's 200,
    /// so the switcher went back to the *old* tile until the next board
    /// frame — from away, a minute later — and read as "nothing happened".
    case cardTool(cardId: String, tool: String)
    /// The card should shortly name this model (`""` is Default).
    case cardModel(cardId: String, model: String)
    /// The card should shortly name this effort (`""` is Default), judged by
    /// `card.effort == effort` the way `.cardModel` is.
    case cardEffort(cardId: String, effort: String)
    /// The card should shortly show a refinement at work — a planning
    /// session, a plan, or the card out of Prep — for the same reason:
    /// Refine settling on the 200 alone put the button back to "Refine"
    /// before the frame said a planner had it.
    case cardRefining(cardId: String)
    /// `.cardRefining` for a batch Refine (`board_refine_batch`): judged by
    /// **every** card, so the mark stays SENT until the frame shows each
    /// ticked card's planner at work. A member the board no longer lists
    /// reads not-landed, `.cardRefining`'s own guard, so a card deleted
    /// mid-flight leaves the press SENT until the effect deadline.
    case cardsRefining(cardIds: [String])
    /// The card's merge should shortly read differently from what the person
    /// was looking at: its `merge_state` (`before`) or its `merge_line`
    /// (`line`) moved — `merging`, a stop, `merged`, or a stop with new
    /// words. MERGE's judge — the Mac's 200 only says it started working,
    /// and a merge that ends in the state it began in (conflict to
    /// conflict) still changes the line while it runs.
    case cardMergeState(cardId: String, before: String, line: String)
    /// The card should shortly show a review at work (`review_running`) or
    /// carry a verdict other than `verdict`, the one it had at the press — a
    /// review that answers before the next poll still lands.
    case cardReviewRunning(cardId: String, verdict: String)
    /// The bot's grant should shortly be in this position
    /// (`set_bot_access`), judged against the Mac's `bot_access`. **Never
    /// re-sent**: `evidenceBeforeSending` drops such a record before any
    /// resend, because a change the profile screen already showed as
    /// failed must not land minutes later behind the person's back and
    /// switch the bot on. Pressing again is the retry.
    case botAccess(deviceId: String, side: String, mode: String)
    /// A question in the person's queue should shortly reach `end` on the
    /// Mac's own list (`mission.chief_asks`): `answered` (gone), `snoozed`
    /// (gone or put off) or `awake` (gone or back). A group press names its
    /// `memberIds` instead, and lands when none of them is listed.
    case queueItem(itemId: String, end: String, memberIds: [String])
    /// A link sent to Magpie should be listed under this `send_id`. Given
    /// only where the Mac says it runs a link once per id
    /// (`ReceiptLedger.magpieBaseline`), which is also what lets a lost
    /// reply be sent again. An older build reads it as `.none`.
    case magpieSent(sendId: String)
    /// The alert should shortly be off the Mac's open list
    /// (`access_alert_ack`). An older build reads it as `.none`.
    case alertGone(alertId: String)
    /// Nothing on the board or the fleet says whether this landed
    /// (`register_push_token`, `prepare_card`). Settles on acceptance.
    case none
}

/// One press, written down before it goes.
struct Receipt: Identifiable, Codable, Equatable {
    /// **Is** the `command_token` the Mac dedupes on. A person's RETRY mints
    /// a fresh one, which is what makes recording a refusal safe.
    var id: String = ""
    var action: String = ""
    /// The `post` scope this press was made under — the session, else the
    /// card, else the bare verb. What the PENDING list groups by eye.
    var scope: String = ""
    /// Everything needed to send this press again, exactly as it went.
    var fields: [String: String] = [:]
    var state: State = .sent
    /// When this token was minted — the press, or the RETRY that re-minted
    /// it; what the sender's clock stop (`staleStop`) and the QUEUE order read.
    var createdAt: Double = 0
    var acceptedAt: Double = 0
    var attempts: Int = 0
    /// The Mac's own words about this press, never the phone's rewording,
    /// except for the two sentences below which say what only the phone can
    /// know.
    var lastError: String = ""
    /// The kind of refusal the Mac named for `lastError`
    /// (`RefusalRecovery.codes`), `""` for none and from an older Mac or file.
    var refusalCode: String = ""
    /// A refusal's backoff, `OutboxEntry`'s two fields and its rule.
    var heldUntil: Double = 0
    var retryDelay: Double = 0
    var effect: ReceiptEffect = .none
    /// The pairing this press was minted under. A press that belongs to
    /// another pairing is never replayed against this Mac.
    var pairingToken: String = ""
    /// Face ID (or the passcode) passed at the moment of the press, from
    /// away. The sender hands it to `post`, so a queue that drains later
    /// never raises the sheet again for a press the person already
    /// authorised. Tolerant default false: an older record prompts.
    var authorised: Bool = false
    /// The Mac's time on the picture that closed an accepted queue answer:
    /// an older picture that still lists the question is not asking again
    /// (`ChiefQueueSend`). `0`, the default, holds nothing.
    var landedStamp: Double = 0
    /// The first send a RETRY replaced that may have reached the Mac: its
    /// time, `0` for none. RETRY restarts `attempts` and `createdAt`.
    var lostSince: Double = 0

    enum State: String, Codable {
        /// Written down at the press, never yet attempted. The queue's own
        /// state: the sender takes it in creation order.
        case queued
        /// A transmit is in flight right now. Skipped by the sender; a
        /// relaunch reads it back as `.sent` (an interrupted transmit may
        /// have landed with its reply lost, which is what a token replay
        /// is for).
        case sending
        /// Written down; the Mac has not answered.
        case sent
        /// The Mac answered 200. It has not been seen to have happened.
        case accepted
        /// Something the phone can see says it happened.
        case done
        /// The Mac answered, in words, and the person **read those words on
        /// the screen they pressed from**. Terminal — it is never re-sent —
        /// but deliberately *not listed*: `PENDING (n)` exists so a press
        /// nobody has heard about is visible, and filling it with every
        /// plan-gate refusal and every older-Mac 404 the person has already
        /// been shown inline is how the one row that matters gets lost.
        case refused
        /// Nobody has been told. The Mac accepted it and nothing ever
        /// showed, or a resend nobody was watching was refused, or the
        /// phone gave up. **Stays listed** — this is the state the whole
        /// section exists for, and the only one the machine never drops.
        case stuck
    }

    /// The two states nobody needs to see. Aged and capped; `.stuck` is not.
    static let finishedStates: Set<State> = [.done, .refused]

    /// The states a press is still in play in: nothing the Mac has finally
    /// answered. What `nextSendable`, `duplicate` and `mark` reason over.
    static let unresolved: Set<State> = [.queued, .sending, .sent]
    /// The states a press has stopped in: nothing sends it but a RETRY.
    static let stoppedStates: Set<State> = [.refused, .stuck]

    /// It went out and no answer came back, so whether the Mac did it is not
    /// known. `sent` alone does not say so: a press being sent for the first
    /// time and one waiting for its RETRY stand in it too.
    var unanswered: Bool { state == .sent && retryDelay > 0 }

    enum CodingKeys: String, CodingKey {
        case id, action, scope, fields, state, createdAt, acceptedAt
        case attempts, lastError, heldUntil, retryDelay, effect, pairingToken
        case authorised, refusalCode, landedStamp, lostSince
    }

    /// A typed message that did not go (refused, read or not, or given up
    /// on): this record is the only copy of the words, so it is never aged
    /// out. Edit and Retry take it. `.stuck` after the Mac accepted it is not
    /// one: the words reached the Mac.
    var holdsUnsentWords: Bool {
        guard state == .refused || (state == .stuck && acceptedAt == 0) else { return false }
        return (action == PhoneActions.terminalInput && fields["text"] != nil)
            || (action == PhoneActions.answerQuestion && fields["other_text"] != nil)
    }

    /// Whether a send of this press may have reached the Mac. Only a refusal
    /// in the Mac's words on the one and only send says it did not.
    var mayHaveArrived: Bool {
        if lostSince > 0 { return true }
        guard attempts > 0 else { return false }
        let refusedOnce = (state == .refused || state == .stuck) && attempts == 1
            && !lastError.isEmpty && !ReceiptLedger.phoneAuthored.contains(lastError)
        return !refusedOnce
    }

    init(id: String, action: String, scope: String, fields: [String: String],
         effect: ReceiptEffect, pairingToken: String) {
        self.id = id
        self.action = action
        self.scope = scope
        self.fields = fields
        self.effect = effect
        self.pairingToken = pairingToken
        self.createdAt = Date().timeIntervalSince1970
    }

    /// Tolerant, `OutboxEntry`'s rule: an unknown key is ignored, a
    /// wrong-shaped field reads as its default, and only a missing id makes
    /// the record absent — without a token there is nothing to dedupe on.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        guard !id.isEmpty else {
            throw DecodingError.dataCorruptedError(
                forKey: .id, in: c, debugDescription: "a receipt with no token")
        }
        action = c.value(.action, "")
        scope = c.value(.scope, "")
        fields = c.value(.fields, [:])
        state = State(rawValue: c.value(.state, "sent")) ?? .sent
        createdAt = c.value(.createdAt, 0)
        acceptedAt = c.value(.acceptedAt, 0)
        attempts = c.value(.attempts, 0)
        lastError = c.value(.lastError, "")
        heldUntil = c.value(.heldUntil, 0)
        retryDelay = c.value(.retryDelay, 0)
        effect = (try? c.decode(ReceiptEffect.self, forKey: .effect)) ?? .none
        pairingToken = c.value(.pairingToken, "")
        authorised = c.value(.authorised, false)
        refusalCode = c.value(.refusalCode, "")
        landedStamp = c.value(.landedStamp, 0)
        lostSince = c.value(.lostSince, 0)
    }

    /// Still inside a refusal's backoff window.
    var held: Bool { heldUntil > Date().timeIntervalSince1970 }

    /// The press in plain words. One table, `InboxKind.nextAction`'s shape:
    /// a wire verb (`board_update`, `answer_questions`) names neither the
    /// card nor the agent it was aimed at, and this section exists to be
    /// read by somebody deciding RETRY or DISCARD. A verb with no entry
    /// falls back to its own name rather than to silence — an unknown press
    /// still has to be listable.
    var wording: String {
        switch action {
        case PhoneActions.boardCreate: return "Write a card"
        case PhoneActions.boardUpdate: return "Save a card"
        case PhoneActions.boardReset: return "Unlink a card"
        case PhoneActions.boardDelete: return "Delete a card"
        case PhoneActions.setBotAccess: return "Change the bot's access"
        case PhoneActions.accessAlertAck: return "Answer an access alert"
        case PhoneActions.boardClearDone:
            return (fields["root"] ?? "").isEmpty
                ? "Clear done in every project" : "Clear done in one project"
        case PhoneActions.boardDispatch: return "Start a card"
        case PhoneActions.boardRefine: return "Refine a card"
        case PhoneActions.boardRefineBatch: return "Refine several cards together"
        case PhoneActions.boardApprovePlan: return "Approve a plan"
        case PhoneActions.boardUnqueue: return "Take a card out of the line"
        case PhoneActions.boardQueueMove: return "Move a card in the queue"
        case PhoneActions.setBoardAutostart: return "Change the autostart dial"
        case PhoneActions.setMaintenance: return "Switch scheduled maintenance"
        case PhoneActions.setMaintenanceChore: return "Switch one maintenance chore"
        case PhoneActions.setBoardParallelRoot: return "Change how many run at once"
        case PhoneActions.setLaunchAccountChoice: return "Choose the Claude account sessions start on"
        case PhoneActions.setAccountThresholds: return "Change when Dark Army switches accounts"
        case PhoneActions.setAccountHandoff: return "Turn account hand-off on or off"
        case PhoneActions.reply: return "Send a message"
        case PhoneActions.permissionVerdict: return "Answer a permission prompt"
        case PhoneActions.dismiss: return "Dismiss a card"
        case PhoneActions.closeTerminal: return "Close a terminal"
        case PhoneActions.lowPriority: return "Switch to low priority"
        case PhoneActions.switchLocal: return "Switch to the local model"
        case PhoneActions.hideSession: return "Hide a session"
        case PhoneActions.stopSession: return "Stop an agent"
        case PhoneActions.deleteAgent: return "Retire an agent"
        case PhoneActions.answerQuestion, PhoneActions.answerQuestions:
            return "Answer a question"
        case PhoneActions.prepareCard: return "Prepare a card"
        case PhoneActions.inboxAck: return "Acknowledge a Needs you item"
        case PhoneActions.boardManualClear: return "Mark a check done"
        case PhoneActions.boardManualOutcome: return "Record a check"
        case PhoneActions.boardDecisionAnswer: return "Answer a decision"
        case PhoneActions.chiefQueueAnswer: return "Answer a queued question"
        case PhoneActions.chiefQueueSnooze: return "Snooze a queued question"
        case PhoneActions.boardReview: return "Mark a result reviewed"
        case PhoneActions.boardPromote: return "Promote a report to a build card"
        case PhoneActions.boardMerge: return "Merge a card into main"
        case PhoneActions.boardMergeFix: return "Fix a card's merge"
        case PhoneActions.boardReviewRun: return "Review a card's branch"
        case PhoneActions.boardReviewMerge: return "Review and merge a card"
        case PhoneActions.deployStart: return "Deploy a project"
        case PhoneActions.deployAll: return "Deploy every project"
        case PhoneActions.magpieAdd: return "Send a link to Magpie"
        default: return action
        }
    }

    /// What it was aimed at, for the same reason: the verb alone does not
    /// say *which* card or *which* agent. `scope` is the id `post` resolved
    /// — already on the record and, until now, drawn nowhere.
    var subject: String {
        // A verdict is aimed at a file: its folder names the check.
        if action == PhoneActions.boardManualOutcome, let path = fields["path"], !path.isEmpty {
            return URL(fileURLWithPath: path).deletingLastPathComponent().lastPathComponent
        }
        let id = fields["card_id"] ?? fields["session_id"] ?? scope
        guard !id.isEmpty, !id.hasPrefix("verb:"),
              !id.hasPrefix("queue:"), !id.hasPrefix("queue-group:"),
              !id.hasPrefix("magpie:"), !id.hasPrefix("alert:"), !id.hasPrefix("spawn:")
        else { return "" }
        return String(id.prefix(8))
    }

    /// What the PENDING list says about this press, in one line. The Mac's
    /// own words win wherever it has spoken, `queuedLine(autostart:)`'s rule.
    var line: String {
        if !lastError.isEmpty { return lastError }
        switch state {
        case .queued: return ReceiptLedger.queuedLine
        case .sending: return ReceiptLedger.sendingLine
        case .sent:
            return unanswered ? ReceiptLedger.unansweredLine
                : attempts == 0 ? ReceiptLedger.queuedLine : ReceiptLedger.sendingLine
        case .accepted: return ReceiptLedger.acceptedLine
        case .stuck: return ReceiptLedger.stuckLine
        case .done, .refused: return ""
        }
    }

    /// The one word a row wears for this press — the QUEUE list's tag and
    /// the mark an acting control swaps its label for. Pure. `REFUSED` is
    /// a `.refused` record, or a `.stuck` one carrying the Mac's own words;
    /// a `.stuck` record wearing one of the phone's own sentences
    /// (`ReceiptLedger.phoneAuthored`) is `STUCK`, because nobody refused
    /// it — the phone stopped trying, or the pairing changed.
    var statusWord: String {
        switch state {
        case .queued: return "QUEUED"
        case .sending: return "SENDING…"
        case .sent:
            return unanswered ? "NO ANSWER" : attempts == 0 ? "QUEUED" : "SENDING…"
        case .accepted: return "LANDING"
        case .done: return "DONE"
        case .refused: return "REFUSED"
        case .stuck:
            return ReceiptLedger.phoneAuthored.contains(lastError)
                ? "STUCK" : "REFUSED"
        }
    }

    /// The mark a control wears, as a screen reader says it: `QUEUED` is
    /// "Queued", `SENDING…` is "Sending", `SENT` is "Sent". A control whose
    /// drawn word is QUEUED must not be *spoken* as "Sending" — the two are
    /// different facts about the press. Pure; any other word is spoken as
    /// it is drawn.
    static func spoken(mark: String) -> String {
        switch mark {
        case "QUEUED": return "Queued"
        case "SENDING…": return "Sending"
        case "SENT": return "Sent"
        case "NO ANSWER": return "No answer yet"
        default: return mark
        }
    }
}

/// The Mac's words about one scope's last press, with the receipt they
/// were written on — so a screen can act on a refusal once per press
/// rather than on every redraw.
struct QueueNote: Equatable {
    let id: String
    let action: String
    let text: String
    let refused: Bool
    /// The kind of refusal the Mac named (`RefusalRecovery.codes`), `""`
    /// where it named none.
    var refusal: String = ""

    /// Whether the press behind this note was an answer or a reply — the
    /// verbs the answer box sends (`ReceiptLedger.heldWhileLanding`). A
    /// session's note is one per scope, and the agent screen holds two
    /// readers of it: the answer box takes an answer's refusal, the screen
    /// takes every other verb's, so one refusal is never drawn twice.
    var isAnswer: Bool { ReceiptLedger.heldWhileLanding.contains(action) }
}

@MainActor
final class ReceiptLedger: ObservableObject {
    /// Newest last, so the PENDING list reverses it and `sync` replays in
    /// the order the presses were made.
    @Published private(set) var receipts: [Receipt] = []

    /// Told each time a press newly stops with words on it, screen or none.
    var onStopped: ((Receipt) -> Void)?

    private func tellIfStopped(_ before: Receipt, _ after: Receipt) {
        func stopped(_ one: Receipt) -> Bool {
            (one.state == .stuck || one.state == .refused) && !one.lastError.isEmpty
        }
        if stopped(after) && (!stopped(before) || before.lastError != after.lastError) {
            onStopped?(after)
        }
    }

    /// How long an accepted press has to show its effect before it is called
    /// stuck. Well over the 12 s the controls stop dimming at — that figure
    /// decides whether a *button* is busy, this one decides whether the
    /// press **worked**, and conflating the two is what made a press that
    /// never happened read as finished.
    static let effectDeadline: TimeInterval = 45
    /// How many presses are remembered at all. A press older than this
    /// nobody has looked at is not a press anybody is waiting on.
    static let cap = 60
    static let retention: TimeInterval = 24 * 3600
    /// How many times one press may be re-sent before the phone stops on its
    /// own and says so. A record that could be replayed for ever is a press
    /// somebody was told was refused hours ago arriving the moment the Mac
    /// comes back — and, away, an unprompted Face ID sheet per attempt.
    static let maxAttempts = 5
    /// How long a replay can still be recognised on the Mac —
    /// `command_receipts.RECEIPT_SECONDS`, restated here because that is the
    /// number this side has to reason about. Past it, and across any daemon
    /// restart, a replay is not a replay: it **executes again**. So a press
    /// whose effect nothing can check (`.none` — `reply`,
    /// `answer_question(s)`) is given up rather than re-sent once the window
    /// has closed. A person can still press RETRY, which is a deliberate
    /// second press and says so.
    nonisolated static let replayWindow: TimeInterval = 900
    /// How long an accepted **reply** stays held on a row that keeps
    /// waiting on the same question. About the away poll cadence: long
    /// enough that a double-tap on SEND is a duplicate rather than a second
    /// keystroke burst, short enough that a row blocked on something else
    /// (a permission, a channel message not yet consumed) does not turn a
    /// delivered message into a STUCK row saying nothing changed.
    static let replyHold: TimeInterval = 10

    /// The Mac's refusals that mean "already done": `inbox_ack.py`'s
    /// `INBOX_ACK_MISSING_REFUSAL` and `INBOX_ACK_STALE_REFUSAL`, byte for
    /// byte. An acknowledgement of an item that has since been cleared —
    /// by Dismiss all, by the Mac, by the row moving on — asks for what
    /// is already true; drawing it REFUSED with RETRY made a queue of red
    /// rows nobody could act on.
    nonisolated static let goalMetRefusals: Set<String> = [
        "that item is not waiting on you",
        "that item has changed or is already gone",
    ]
    nonisolated static func goalAlreadyMet(_ detail: String) -> Bool {
        goalMetRefusals.contains(detail)
    }

    nonisolated static let queuedLine = "queued — will go in turn"
    nonisolated static let sendingLine = "sending…"
    nonisolated static let sentLine = "sent — waiting for the Mac to answer"
    /// A press that went out and got no answer. It may have been done.
    nonisolated static let unansweredLine =
        "The Mac has not answered. This phone will ask again."
    nonisolated static let acceptedLine = "the Mac accepted it"
    nonisolated static let stuckLine =
        "The Mac accepted it, but nothing on the board has changed."
    /// The ceiling's own sentence: tried and tried and never answered.
    /// Phone-authored, and one of the two written on a record the Mac never
    /// refused in words.
    nonisolated static let gaveUpLine =
        "Tried several times and never got an answer. RETRY to try again."
    /// The **other** one, and it is a different fact about a different
    /// record: a press whose replay window closed, which is routinely a
    /// press tried exactly once before the app was closed. Saying "tried
    /// several times" of it would be a count that never happened — and this
    /// wording is the more useful thing to tell somebody anyway, because it
    /// says what RETRY will actually do.
    nonisolated static let tooOldLine =
        "Too long ago to send safely — RETRY to send it as a new press."
    /// The one sentence a pairing change writes. A press made against
    /// another Mac must never be replayed against this one.
    nonisolated static let otherPairingLine = "this was sent to a different pairing"
    /// The away gate's own sentence: Face ID or the passcode was declined
    /// at the sheet. A first press that declines leaves no record; a
    /// **queued or replayed** press that declines — a press queued at home
    /// that fell back to the relay, or a `.sent` press re-taken outside
    /// the grace — is closed `.stuck` carrying this line, so it stays a row
    /// with RETRY rather than vanishing with no mark, no note and no row.
    nonisolated static let faceNeededLine =
        "Face ID or your passcode is needed to act from away."
    /// An accepted queue press whose question a picture asked for
    /// afterwards still lists.
    nonisolated static let queueStillListedLine =
        "The Mac still lists this question, so it may not have your answer. "
        + "Answer it again if it still needs one."
    /// The sentences the phone writes on a `.stuck` record itself. Every
    /// other `lastError` is the Mac's, which is what `statusWord` reads as
    /// a refusal.
    nonisolated static let phoneAuthored: Set<String> = [
        stuckLine, gaveUpLine, tooOldLine, otherPairingLine, faceNeededLine,
        queueStillListedLine, groupGrewLine, groupGrewAgainLine,
        notReplayedLine,
    ]
    /// Verbs a lost reply must never replay: a rebuild banked and re-sent
    /// after the restart would rebuild the Mac a second time, on the phone's
    /// clock rather than the person's (the Mac's receipt ledger is memory-only
    /// and empty after the restart). Closed `.stuck` on `notReplayedLine`
    /// instead; a person's own RETRY is a new press.
    nonisolated static let neverReplayed: Set<String> = [
        PhoneActions.rebuildApp, PhoneActions.spawnTerminal,
        PhoneActions.autopilotFix,
        // Each opens a terminal on the Mac: a lost reply is never sent again.
        PhoneActions.scoutingAdd, PhoneActions.scoutingPlan,
        // Magpie runs a program on the Mac: a lost reply is never sent again.
        PhoneActions.magpieAdd, PhoneActions.magpieAsk,
        // A deploy ends in a push: a lost reply is never sent again.
        PhoneActions.deployStart, PhoneActions.deployAll]
    /// Whether the sender must close this receipt instead of re-sending it: a
    /// never-replayed verb that was **already transmitted** (`attempts > 0`:
    /// `open` writes 1 for a direct press and `markSending` counts each send).
    /// A person's RETRY resets `attempts` to 0 under a fresh token, so it is a
    /// new press and goes out exactly once.
    /// The one exception: a Magpie link whose `send_id` the Mac runs once.
    nonisolated static func neverReplays(_ receipt: Receipt) -> Bool {
        if receipt.action == PhoneActions.magpieAdd,
           case .magpieSent = receipt.effect { return false }
        return neverReplayed.contains(receipt.action) && receipt.attempts > 0
    }
    nonisolated static let notReplayedLine =
        "Not sent again, so the Mac does not do it twice. Look at the Mac, then RETRY if it did not start."
    /// The sender's clock stop, as one rule: the sentence a press past
    /// `replayWindow` closes on, or nil when it may go. The Mac's own ledger
    /// is memory-only and TTL'd, so a `.none` press past that window would
    /// not be deduped there and re-sending it is a second message pushed into
    /// a session. A `.queued` press is stamped at the tap, so a queue that sat
    /// fifteen minutes drops its un-checkable presses the same way a relaunch
    /// does. The answer verbs keep the rule with their hold: a dialog that
    /// moved on proves nothing. A face pass covers its press for the same
    /// window: past it the record closes STUCK on `faceNeededLine` (fails
    /// closed, no sheet) and RETRY, which drops the pass, asks.
    nonisolated static func staleStop(for receipt: Receipt, now: Double) -> String? {
        guard now - receipt.createdAt > replayWindow else { return nil }
        if receipt.effect == .none || heldWhileLanding.contains(receipt.action)
            || queueVerbs.contains(receipt.action) {
            return tooOldLine
        }
        // Past the window the Mac may have forgotten the id (its list holds
        // twenty), so a second copy could run.
        if case .magpieSent = receipt.effect { return tooOldLine }
        if receipt.authorised { return faceNeededLine }
        return nil
    }
    /// The verbs whose press stays held while it lands: an answer or a
    /// reply the Mac accepted is typed into a dialog that the snapshot
    /// still lists for a poll cadence, so `.accepted` counts as a
    /// duplicate for these too — a second copy under a fresh token would
    /// be a second keystroke burst, and `reply` has no daemon-side guard.
    nonisolated static let heldWhileLanding: Set<String> = [
        PhoneActions.answerQuestion, PhoneActions.answerQuestions,
        PhoneActions.reply,
    ]
    // --- a link sent to Magpie ------------------------------------------

    /// The scope one link's press queues under, so two links never share
    /// one; nil for any other verb.
    nonisolated static func magpieScope(action: String,
                                        fields: [String: String]) -> String? {
        guard action == PhoneActions.magpieAdd,
              let id = fields["send_id"], !id.isEmpty else { return nil }
        return "magpie:\(id)"
    }

    /// The id is evidence only where the Mac's section says it takes one.
    static func magpieBaseline(_ effect: ReceiptEffect, action: String,
                               fields: [String: String],
                               in snapshot: Snapshot) -> ReceiptEffect {
        guard action == PhoneActions.magpieAdd, snapshot.magpie.takesSendId,
              let id = fields["send_id"], !id.isEmpty else { return effect }
        return .magpieSent(sendId: id)
    }

    /// Whether this link is already being sent from this phone.
    static func magpieOnItsWay(_ url: String, in receipts: [Receipt]) -> Bool {
        receipts.contains {
            $0.action == PhoneActions.magpieAdd && $0.fields["url"] == url
                && Receipt.unresolved.contains($0.state)
        }
    }

    /// The Mac lists the id: the press is over, whatever this record says
    /// (a lost reply that was given up on, a failure the Mac's own row now
    /// words). And one it accepted never goes `.stuck`: it reached the Mac.
    static func magpieSettled(_ receipt: Receipt, in snapshot: Snapshot,
                              now: Double) -> Bool {
        guard case .magpieSent = receipt.effect else { return false }
        switch receipt.state {
        case .stuck, .refused:
            return landed(receipt.effect, in: snapshot)
        case .accepted:
            return landed(receipt.effect, in: snapshot)
                || (receipt.acceptedAt > 0 && now - receipt.acceptedAt > effectDeadline)
        default:
            return false
        }
    }

    // --- the question queue: one question, one subject -------------------

    /// The two presses on the person's question queue.
    nonisolated static let queueVerbs: Set<String> = [
        PhoneActions.chiefQueueAnswer, PhoneActions.chiefQueueSnooze,
    ]
    /// The scope one question's presses lock and queue under.
    nonisolated static func queueScope(_ itemId: String) -> String {
        "queue:\(itemId)"
    }
    /// The scope a group's answer-all queues under.
    nonisolated static func queueGroupScope(_ key: String) -> String {
        "queue-group:\(key)"
    }
    /// The queue scope a queue press's own fields name, or nil for any other
    /// verb. The wire carries `id` / `group`, which `scopeKey` does not know.
    nonisolated static func queueScope(action: String,
                                       fields: [String: String]) -> String? {
        guard queueVerbs.contains(action) else { return nil }
        if let group = fields["group"], !group.isEmpty { return queueGroupScope(group) }
        if let id = fields["id"], !id.isEmpty { return queueScope(id) }
        return nil
    }
    /// The Mac's refusals that, for a question it no longer lists, mean the
    /// press's goal is already met (`daemon_chief.py`, byte for byte).
    nonisolated static let queueGroupGoneRefusal =
        "nothing in that group can be answered together"
    nonisolated static let queueGoneRefusals: Set<String> = [
        "that question is no longer waiting",
        queueGroupGoneRefusal,
        "that question is not snoozed",
    ]

    /// The Mac's reason out of a group answer it could only partly deliver
    /// (`answered 1; <reason>`, a 200), or nil for any other reply.
    nonisolated static func queuePartialReason(action: String,
                                               fields: [String: String],
                                               detail: String) -> String? {
        guard action == PhoneActions.chiefQueueAnswer,
              !(fields["group"] ?? "").isEmpty,
              detail.hasPrefix("answered "),
              let cut = detail.range(of: "; ") else { return nil }
        let why = String(detail[cut.upperBound...])
        return why.isEmpty ? nil : why
    }

    /// Whether an answer to this question is already in play, its own or a
    /// group's that covers it: what a direct press checks, having no queue.
    static func queueAnswerInPlay(_ itemId: String, in receipts: [Receipt]) -> Bool {
        receipts.contains {
            guard $0.action == PhoneActions.chiefQueueAnswer,
                  Receipt.unresolved.contains($0.state) || $0.state == .accepted
            else { return false }
            if $0.scope == queueScope(itemId) { return true }
            guard case .queueItem(_, _, let members) = $0.effect else { return false }
            return members.contains(itemId)
        }
    }

    /// The group's awake bulk questions, as the Mac would answer them.
    static func queueMembers(_ group: String, in snapshot: Snapshot) -> [String] {
        snapshot.mission.chiefAsks.filter {
            ($0.group.isEmpty ? $0.id : $0.group) == group
                && $0.groupBulk && $0.snoozedUntil <= 0
        }.map(\.id)
    }

    /// Whether a group press would now answer a question it did not name at
    /// the tap. The wire carries the group only, so this is checked before
    /// sending.
    static func queueGroupGrew(_ receipt: Receipt, in snapshot: Snapshot) -> Bool {
        guard receipt.action == PhoneActions.chiefQueueAnswer,
              let group = receipt.fields["group"], !group.isEmpty else { return false }
        var named: [String] = []
        if case .queueItem(_, _, let members) = receipt.effect { named = members }
        return !Set(queueMembers(group, in: snapshot)).isSubset(of: named)
    }
    nonisolated static let groupGrewLine =
        "A question joined this group after your tap, so nothing was sent. "
        + "Press Answer all again to include it."
    /// The same stop on a press that already went out once.
    nonisolated static let groupGrewAgainLine =
        "A question joined this group after your tap, so it was not sent again. "
        + "Press Answer all again to include it."
    nonisolated static func groupGrewWords(attempts: Int) -> String {
        attempts > 0 ? groupGrewAgainLine : groupGrewLine
    }

    /// A group press names the items it is about to answer: its bulk, awake
    /// members as the person saw them. Pure.
    static func queueBaseline(_ effect: ReceiptEffect, action: String,
                              fields: [String: String],
                              in snapshot: Snapshot) -> ReceiptEffect {
        guard action == PhoneActions.chiefQueueAnswer,
              let group = fields["group"], !group.isEmpty else { return effect }
        let members = queueMembers(group, in: snapshot)
        return members.isEmpty
            ? effect : .queueItem(itemId: "", end: "answered", memberIds: members)
    }

    /// A queue press refused with "no longer waiting" whose question the Mac
    /// no longer lists: an answer that landed with its reply lost.
    static func queueAlreadyGone(_ receipt: Receipt, in snapshot: Snapshot) -> Bool {
        // `.refused` too: a card that drew the words has read them by now.
        guard receipt.state == .stuck || receipt.state == .refused,
              queueVerbs.contains(receipt.action),
              queueGoneRefusals.contains(receipt.lastError),
              case .queueItem = receipt.effect else { return false }
        return landed(receipt.effect, in: snapshot)
    }

    /// A failed group press with none of its questions still listed: there is
    /// nothing left to retry, and no card left that could say so.
    static func queueGroupOver(_ receipt: Receipt, in snapshot: Snapshot) -> Bool {
        guard receipt.state == .stuck || receipt.state == .refused,
              receipt.lastError != otherPairingLine,
              case .queueItem(_, _, let members) = receipt.effect,
              !members.isEmpty else { return false }
        return landed(receipt.effect, in: snapshot)
    }

    /// A new press on a question replaces its failed one, so RETRY on the
    /// QUEUE list can never send the old pick later.
    private func retireFailedQueuePress(action: String, scope: String,
                                        fields: [String: String]) {
        guard Self.queueVerbs.contains(action) else { return }
        // A failed group press lets go of a question pressed on its own.
        if let id = fields["id"], !id.isEmpty {
            var emptied = Set<String>()
            for index in receipts.indices
            where receipts[index].state == .stuck || receipts[index].state == .refused {
                guard case .queueItem(let item, let end, var members) = receipts[index].effect,
                      members.contains(id) else { continue }
                members.removeAll { $0 == id }
                if members.isEmpty { emptied.insert(receipts[index].id) }
                receipts[index].effect = .queueItem(itemId: item, end: end,
                                                    memberIds: members)
            }
            receipts.removeAll { emptied.contains($0.id) }
        }
        receipts.removeAll {
            $0.scope == scope && Self.queueVerbs.contains($0.action)
                && ($0.state == .stuck || $0.state == .refused)
        }
    }

    /// How long a refusal the person read stays on the QUEUE list, so the
    /// order of a chain — approved, then refused — can still be read back.
    static let refusedShown: TimeInterval = 600

    private let fm = FileManager.default

    private var support: URL? {
        try? fm.url(for: .applicationSupportDirectory, in: .userDomainMask,
                    appropriateFor: nil, create: true)
    }

    private var storeURL: URL? { support?.appendingPathComponent("receipts.json") }

    // --- persistence ----------------------------------------------------

    func load() {
        guard let url = storeURL, let data = try? Data(contentsOf: url) else { return }
        let tolerated = (try? JSONDecoder().decode([Tolerated].self, from: data)) ?? []
        let floor = Date().timeIntervalSince1970 - Self.retention
        receipts = tolerated.compactMap(\.receipt)
            .filter { $0.createdAt >= floor
                || !Receipt.finishedStates.contains($0.state)
                || $0.holdsUnsentWords }
            .map { receipt in
                // An interrupted transmit may have landed with its reply
                // lost; `.sent` plus the token replay is exactly the state
                // for that, and it is the same fall-through an older
                // build takes for a state it does not know.
                var out = receipt
                if out.state == .sending { out.state = .sent }
                if out.state == .sent, out.attempts > 0, out.retryDelay == 0 {
                    out.retryDelay = OutboxStore.backoffStart
                }
                return out
            }
            .sorted { $0.createdAt < $1.createdAt }
    }

    private struct Tolerated: Decodable {
        let receipt: Receipt?
        init(from decoder: Decoder) throws {
            receipt = try? Receipt(from: decoder)
        }
    }

    private func persist() {
        guard let url = storeURL else { return }
        guard let data = try? JSONEncoder().encode(receipts) else { return }
        try? data.write(to: url, options: [.atomic, .completeFileProtection])
    }

    /// Everything goes: an explicit un-pair, beside
    /// `answerDrafts.prune(keeping: [])`.
    func forget() {
        receipts = []
        if let url = storeURL { try? fm.removeItem(at: url) }
    }

    // --- the three states -----------------------------------------------

    /// Written down **before** the request goes.
    @discardableResult
    func open(action: String, scope: String, fields: [String: String],
              effect: ReceiptEffect, pairingToken: String) -> Receipt {
        var receipt = Receipt(id: UUID().uuidString, action: action,
                              scope: scope, fields: fields, effect: effect,
                              pairingToken: pairingToken)
        receipt.attempts = 1
        retireFailedQueuePress(action: action, scope: scope, fields: fields)
        receipts.append(receipt)
        trim()
        persist()
        return receipt
    }

    /// Written down at the press and **not** sent: the queue's entry. The
    /// same record `open` writes, in `.queued` with no attempt spent; the
    /// sender (`PhoneClient.flushReceipts`) takes it in turn.
    @discardableResult
    func enqueue(action: String, scope: String, fields: [String: String],
                 effect: ReceiptEffect, pairingToken: String,
                 authorised: Bool) -> Receipt {
        var receipt = Receipt(id: UUID().uuidString, action: action,
                              scope: scope, fields: fields, effect: effect,
                              pairingToken: pairingToken)
        receipt.state = .queued
        receipt.attempts = 0
        receipt.authorised = authorised
        retireFailedQueuePress(action: action, scope: scope, fields: fields)
        receipts.append(receipt)
        trim()
        persist()
        return receipt
    }

    /// The sender is taking this one now: `.queued` or `.sent` → `.sending`,
    /// and the attempt is counted here, so the ceiling and the record cannot
    /// disagree about how many there were (`noteAttempt`'s rule).
    func markSending(_ id: String) {
        note(id) {
            guard $0.state == .queued || $0.state == .sent else { return }
            $0.state = .sending
            $0.attempts += 1
        }
    }

    /// The Mac answered 200. Not "it happened" — that is `settled(against:)`.
    ///
    /// `revision` is the card's change number the reply carried
    /// (`board_update` answers it). A save judged by `.cardRevision` is
    /// thereby told what the store holds *now*: a save the store found
    /// nothing to change in — the field already held the words, a press
    /// that had landed and was replayed — answers a number below the
    /// expected step, and waiting for that step made a press that had in
    /// fact landed go STUCK, three times over on one card (21 Sep 2026).
    /// The goal — "the store holds my save" — is met at the number the
    /// Mac names, so the effect is lowered to it and the next frame
    /// closes the record.
    func accept(_ id: String, revision: Int? = nil,
                now: Double = Date().timeIntervalSince1970) {
        note(id) {
            if case .cardRevision(let cardId, let atLeast) = $0.effect,
               let revision, revision < atLeast {
                $0.effect = .cardRevision(cardId: cardId, atLeast: revision)
            }
            $0.state = $0.effect == .none ? .done : .accepted
            $0.acceptedAt = now
            $0.lastError = ""
            $0.heldUntil = 0
            $0.retryDelay = 0
        }
    }

    /// A group the Mac answered only in part (a 200): the record fails with
    /// its reason, so the questions still listed come back live at once.
    /// Called after `accept`; any other reply changes nothing.
    func answeredInPart(_ id: String, detail: String) {
        guard let record = receipts.first(where: { $0.id == id }),
              let why = Self.queuePartialReason(action: record.action,
                                                fields: record.fields,
                                                detail: detail) else { return }
        note(id) {
            $0.state = .stuck
            $0.lastError = why
        }
    }

    /// The Mac answered in words, and that is final about this press: the
    /// record closes carrying what it said, and is never re-sent (a
    /// person's RETRY mints a fresh mark rather than replaying this one).
    ///
    /// `surfaced` is the whole of what decides whether PENDING lists it.
    /// A **first press** was made from a screen that draws the refusal
    /// inline — the plan gate on the card, the lease sentence on the
    /// control — so the person has read it and a second copy in PENDING is
    /// noise that buries the row that matters. A **resend** had no screen
    /// behind it: nobody saw that answer, so it stays listed.
    ///
    /// A queue press refused as "gone" is not a failure yet: it is what a
    /// resend meets when the first reply was lost. It reads as accepted, and
    /// `settled` closes it or fails it on a later picture.
    /// A group's refusal is read so only on a resend: a first send refused
    /// that way had nothing go out, and says so at once.
    func refuse(_ id: String, detail: String, surfaced: Bool = false,
                refusal: String = "",
                now: Double = Date().timeIntervalSince1970) {
        note(id) {
            if Self.queueVerbs.contains($0.action),
               Self.queueGoneRefusals.contains(detail),
               detail != Self.queueGroupGoneRefusal || $0.attempts > 1 {
                $0.state = .accepted
                $0.acceptedAt = now
                $0.lastError = ""
                $0.refusalCode = ""
                $0.heldUntil = 0
                $0.retryDelay = 0
                return
            }
            // A refusal that says the press's goal is already met — the
            // item it would acknowledge is no longer waiting, or the Mac
            // named it `already` — is not a press to retry: the record
            // closes done, with nothing on it.
            if Self.goalAlreadyMet(detail) || refusal == "already" {
                $0.state = .done
                $0.lastError = ""
                $0.refusalCode = ""
                $0.heldUntil = 0
                $0.retryDelay = 0
                return
            }
            $0.state = surfaced ? .refused : .stuck
            $0.lastError = detail
            $0.refusalCode = refusal
            $0.retryDelay = $0.retryDelay > 0
                ? min($0.retryDelay * 2, OutboxStore.backoffCap)
                : OutboxStore.backoffStart
            $0.heldUntil = Date().timeIntervalSince1970 + $0.retryDelay
        }
    }

    /// The Mac put the card in line instead of opening a terminal: the press
    /// did what it is for, and the card's own row says where it stands.
    func putInLine(_ id: String) {
        note(id) {
            $0.state = .done
            $0.lastError = ""
            $0.refusalCode = ""
            $0.heldUntil = 0
            $0.retryDelay = 0
        }
    }

    /// The success tap for a person's first press the Mac accepted — called
    /// beside `accept` by the one caller that knows it was a first press,
    /// never by a replay, a flush or the key stream.
    func tapAccepted() { Haptics.success() }

    /// The error tap for a refusal a person's first press just met. Separate
    /// from `refuse` so a resend, a flush and the key stream (which never
    /// call it) stay silent; a refusal saying the goal is already met is no
    /// failure and taps nothing.
    func tapRefusal(_ detail: String, refusal: String = "") {
        if !Self.goalAlreadyMet(detail) && refusal != "already"
            && !Self.queueGoneRefusals.contains(detail) { Haptics.error() }
    }

    /// A transport failure leaves the receipt in `sent` — the press may have
    /// landed with its reply lost, and only a token replay can tell. Nothing
    /// is painted on the record: `OutboxStore.transportSentences`' rule.
    func holdOff(_ id: String) {
        note(id) {
            // A transmit that ended without a final answer goes back to
            // `sent`, which is the one state the sender re-takes.
            if $0.state == .sending { $0.state = .sent }
            $0.retryDelay = $0.retryDelay > 0
                ? min($0.retryDelay * 2, OutboxStore.backoffCap)
                : OutboxStore.backoffStart
            $0.heldUntil = Date().timeIntervalSince1970 + $0.retryDelay
        }
    }

    func remove(_ id: String) {
        receipts.removeAll { $0.id == id }
        persist()
    }

    func remove(_ ids: Set<String>) {
        guard !ids.isEmpty else { return }
        receipts.removeAll { ids.contains($0.id) }
        persist()
    }

    /// Put discarded records back as they were. One made under another
    /// pairing is left out, and so is one already here.
    func restore(_ rows: [Receipt], pairingToken: String) {
        let here = Set(receipts.map(\.id))
        let back = rows.filter {
            ($0.pairingToken.isEmpty || $0.pairingToken == pairingToken)
                && !here.contains($0.id)
        }
        guard !back.isEmpty else { return }
        receipts = (receipts + back).sorted { $0.createdAt < $1.createdAt }
        persist()
    }

    /// The person has read the Mac's words about this press, on the screen
    /// it was pressed from: a queued press's refusal closes `.stuck` (the
    /// sender has no screen behind it), and drawing it *is* the surfacing
    /// a first press had at the return. It becomes `.refused` — REFUSED on
    /// the QUEUE list for `refusedShown`, aged and capped like any finished
    /// business — rather than a row for ever. A `.stuck` record wearing one
    /// of the phone's own sentences is left alone: nobody refused it, and
    /// RETRY there is what the row exists to offer.
    func read(_ id: String) {
        // Decided before `note` runs: every screen that draws the note
        // calls this on appearance and on change, and a read that changes
        // nothing must neither publish nor rewrite `receipts.json`.
        guard let record = receipts.first(where: { $0.id == id }),
              record.state == .stuck, !record.lastError.isEmpty,
              !Self.phoneAuthored.contains(record.lastError) else { return }
        note(id) { $0.state = .refused }
    }

    /// The transport is back: a poll just went through. Every `.sent`
    /// press's backoff was written by a transport failure (`holdOff`), so
    /// it ends here, and the next sweep re-takes them at poll cadence —
    /// under the same attempt ceiling — instead of a fresh `.queued` press
    /// on the scope waiting up to `OutboxStore.backoffCap` behind a
    /// sibling whose transport trouble is already over.
    func releaseHolds() {
        var changed = false
        for index in receipts.indices
        where receipts[index].state == .sent && receipts[index].heldUntil > 0 {
            receipts[index].heldUntil = 0
            changed = true
        }
        if changed { persist() }
    }

    /// One more try spent. Counted here rather than at the call site so the
    /// ceiling and the record cannot disagree about how many there were.
    func noteAttempt(_ id: String) {
        note(id) { $0.attempts += 1 }
    }

    /// Stop trying, and say which of the two reasons it was. Still listed,
    /// still retryable by hand — `stuck` is the state that does not
    /// disappear. The sentence is the caller's because the two routes are
    /// different facts: `gaveUpLine` counts attempts, `tooOldLine` names a
    /// window, and a record tried once must never wear the first.
    func gaveUp(_ id: String, why: String = ReceiptLedger.gaveUpLine) {
        note(id) {
            $0.state = .stuck
            $0.lastError = why
        }
    }

    /// A person's RETRY: a **fresh token**, the backoff reset, the record
    /// back to `sent`. A fresh token is what stops the Mac replaying the old
    /// refusal at us.
    func retry(_ id: String, now: Double = Date().timeIntervalSince1970) {
        guard let index = receipts.firstIndex(where: { $0.id == id }) else { return }
        // A press still going out keeps its token: re-minting it mid-transmit
        // would make the in-flight answer a no-op on the old id and send the
        // press again under the new one. A queued press has not gone yet.
        guard receipts[index].state != .sending,
              receipts[index].state != .queued else { return }
        var again = receipts[index]
        again.id = UUID().uuidString
        if again.mayHaveArrived, again.lostSince == 0 { again.lostSince = again.createdAt }
        again.state = .sent
        again.lastError = ""
        again.heldUntil = 0
        again.retryDelay = 0
        again.acceptedAt = 0
        again.landedStamp = 0
        // The ceiling is per press, and a person's RETRY *is* a new press.
        again.attempts = 0
        // And a new press is asked for the face again. The check that
        // passed at the original tap covered *that* press; carrying it
        // onto a re-send made hours later would let RETRY skip the away
        // gate for good. The relay rung asks at the sheet, as a first
        // press is asked.
        again.authorised = false
        // A RETRY is a new press under a new token, and the Mac's window is
        // per token: measured from the first tap, a RETRY of a STUCK press
        // older than `replayWindow` closed on `tooOldLine` again, 4 Oct 2026.
        again.createdAt = now
        receipts[index] = again
        persist()
    }

    /// The Mac's clock stepped back: a stamp taken on the old one would hold
    /// every newer picture as older.
    func forgetLandedStamps() {
        guard receipts.contains(where: { $0.landedStamp != 0 }) else { return }
        for index in receipts.indices { receipts[index].landedStamp = 0 }
        persist()
    }

    private func note(_ id: String, _ change: (inout Receipt) -> Void) {
        guard let index = receipts.firstIndex(where: { $0.id == id }) else { return }
        let before = receipts[index]
        change(&receipts[index])
        persist()
        tellIfStopped(before, receipts[index])
    }

    /// Bound the store, in-session as well as across a relaunch.
    ///
    /// `.done` and `.refused` are both finished business and both age out;
    /// `.stuck` never does, because it is exactly the press nobody has been
    /// told about and the machine dropping it is the disappearance this
    /// state exists to prevent. Called on every write, so a long session
    /// bounds itself rather than waiting for the next `load()`.
    private func trim() {
        let floor = Date().timeIntervalSince1970 - Self.retention
        receipts.removeAll {
            Receipt.finishedStates.contains($0.state) && $0.createdAt < floor
                && !$0.holdsUnsentWords
        }
        while receipts.count > Self.cap,
              let index = receipts.firstIndex(
                  where: { Receipt.finishedStates.contains($0.state)
                      && !$0.holdsUnsentWords }) {
            receipts.remove(at: index)
        }
    }

    // --- the effect test ------------------------------------------------

    /// Close every accepted receipt whose effect the snapshot now shows, and
    /// call `stuck` the ones past `effectDeadline`. Driven at poll cadence
    /// from the existing `pruneSettling…` call sites.
    ///
    /// `askedAt` is when the picture was asked for, on the phone's clock (`0`
    /// for a push). Only a picture asked for after the Mac accepted the press
    /// can fail it: an older one proves nothing, so a push may confirm and
    /// never fails.
    func settled(against snapshot: Snapshot,
                 askedAt: Double = .greatestFiniteMagnitude,
                 now: Double = Date().timeIntervalSince1970) {
        guard !receipts.isEmpty else { return }
        var changed = false
        for index in receipts.indices {
            if Self.queueAlreadyGone(receipts[index], in: snapshot)
                || Self.queueGroupOver(receipts[index], in: snapshot)
                || Self.magpieSettled(receipts[index], in: snapshot, now: now)
                || Self.alertAlreadyGone(receipts[index], in: snapshot)
                || Self.stopIsOver(receipts[index], in: snapshot, now: now) {
                receipts[index].state = .done
                receipts[index].lastError = ""
                changed = true
                continue
            }
            guard receipts[index].state == .accepted else { continue }
            if Self.landed(receipts[index].effect, in: snapshot)
                || Self.holdExpired(receipts[index], now: now) {
                receipts[index].state = .done
                if receipts[index].action == PhoneActions.chiefQueueAnswer {
                    receipts[index].landedStamp = snapshot.generatedAt
                }
                changed = true
            } else if receipts[index].acceptedAt > 0,
                      now - receipts[index].acceptedAt > Self.effectDeadline,
                      askedAt >= receipts[index].acceptedAt {
                if Self.cardIsGone(receipts[index].effect, in: snapshot) {
                    receipts[index].state = .done
                    changed = true
                    continue
                }
                receipts[index].state = .stuck
                if case .queueItem = receipts[index].effect {
                    receipts[index].lastError = Self.queueStillListedLine
                } else {
                    receipts[index].lastError = Self.stuckLine
                }
                changed = true
                // `receipts[index]` was `.accepted`, so this stop is new.
                onStopped?(receipts[index])
            }
        }
        if changed {
            trim()
            persist()
        }
    }

    /// A stopped press that has nothing left to do closes by itself: the
    /// board shows what it was for, or its card is gone. Never one that holds
    /// words the person typed. A refusal in the Mac's words keeps its place
    /// for `refusedShown` first: the board may have shown the goal already
    /// when the Mac said no, and those words are for reading. Pure.
    static func stopIsOver(_ receipt: Receipt, in snapshot: Snapshot,
                           now: Double) -> Bool {
        guard Receipt.stoppedStates.contains(receipt.state),
              receipt.lastError != otherPairingLine,
              snapshot.generatedAt > 0, !holdsWords(receipt) else { return false }
        if !phoneAuthored.contains(receipt.lastError),
           now - receipt.createdAt < refusedShown { return false }
        if cardIsGone(receipt.effect, in: snapshot) { return true }
        // The Mac took it, so what shows is this press's own effect.
        if receipt.acceptedAt > 0, receipt.effect != .none {
            if case .queueItem = receipt.effect { return false }
            return landed(receipt.effect, in: snapshot)
        }
        // A review at work may be a plain one: only a place in the merge line,
        // a running merge or a merged card is Review & merge.
        if receipt.action == PhoneActions.boardReviewMerge,
           case .cardReviewRunning(let id, _) = receipt.effect {
            return snapshot.board.cards.contains {
                $0.id == id && ($0.reviewMergePlace > 0 || $0.reviewMergeRunning
                                    || $0.mergeState == "merged")
            }
        }
        return goalMet(receipt.effect, in: snapshot)
    }

    /// `holdsUnsentWords`, and a card's save, whose title or prompt is typed
    /// too and which the Mac never took.
    static func holdsWords(_ receipt: Receipt) -> Bool {
        if receipt.holdsUnsentWords { return true }
        guard receipt.acceptedAt == 0 else { return false }
        return ["title", "summary", "prompt", "text", "answer"].contains {
            !(receipt.fields[$0] ?? "").isEmpty
        }
    }

    /// What a press the Mac never took was for, as the board shows it now:
    /// narrower than `landed`, which may read any movement as this press.
    static func goalMet(_ effect: ReceiptEffect, in snapshot: Snapshot) -> Bool {
        func card(_ id: String) -> BoardCard? {
            snapshot.board.cards.first { $0.id == id }
        }
        switch effect {
        case .cardLinked(let id):
            // An ended session, or the column alone, may be older than the
            // press: only one at work now, or a place in line, answers it.
            return card(id)?.isInFlight == true || card(id)?.queueState == "queued"
        case .cardReviewRunning(let id, _):
            guard let card = card(id) else { return false }
            return card.reviewRunning || card.reviewMergePlace > 0
                || card.reviewMergeRunning
                || card.mergeState == "merged"
        case .cardMergeState(let id, _, _):
            return card(id)?.mergeState == "merged"
        case .cardColumn, .cardRefining, .cardsRefining, .planApproved,
             .cardTool, .cardModel, .cardEffort, .preference,
             .rowGone, .rowGoneAnywhere:
            return landed(effect, in: snapshot)
        default:
            return false
        }
    }

    /// Whether the one card an effect names has left the board. A board that
    /// has not all arrived proves nothing.
    static func cardIsGone(_ effect: ReceiptEffect, in snapshot: Snapshot) -> Bool {
        let id: String
        switch effect {
        case .cardGone(let card), .cardColumn(let card, _), .cardRevision(let card, _),
             .cardLinked(let card), .planApproved(let card, _), .cardTool(let card, _),
             .cardModel(let card, _), .cardEffort(let card, _), .cardRefining(let card),
             .cardMergeState(let card, _, _), .cardReviewRunning(let card, _):
            id = card
        default:
            return false
        }
        return snapshot.board.available && !snapshot.board.isMissingCards
            && !snapshot.board.cards.contains { $0.id == id }
    }

    /// The Mac's `access_log.MAX_PUBLISHED_ALERTS`: how many open alerts a
    /// frame carries at most.
    nonisolated static let maxPublishedAlerts = 8

    /// A stopped or refused alert answer closes once the Mac has dropped
    /// that alert: there is nothing left to send. A full list proves nothing,
    /// an older alert being pushed out of it, and a press made against
    /// another pairing is not this Mac's to close. Pure.
    static func alertAlreadyGone(_ receipt: Receipt, in snapshot: Snapshot) -> Bool {
        guard case .alertGone = receipt.effect,
              receipt.state == .stuck || receipt.state == .refused,
              receipt.lastError != otherPairingLine,
              snapshot.security.alerts.count < maxPublishedAlerts else { return false }
        return landed(receipt.effect, in: snapshot)
    }

    /// A reply's hold has run its course: the Mac accepted it
    /// `replyHold` ago and the row still stands on the same question. Only
    /// `.replyHold` ever expires this way — every other effect either
    /// shows or goes `.stuck` at `effectDeadline`. Pure.
    static func holdExpired(_ receipt: Receipt, now: Double) -> Bool {
        guard case .replyHold = receipt.effect else { return false }
        return receipt.acceptedAt > 0 && now - receipt.acceptedAt >= replyHold
    }

    /// Whether an effect is evidence that **this** press landed, rather
    /// than merely that the goal it named has since been reached.
    ///
    /// The distinction only matters *before* sending — `settled(against:)`
    /// runs on a receipt the Mac already answered 200, so there the press
    /// demonstrably landed and every effect is fair evidence. Before
    /// sending, the question is different: may this press be dropped
    /// unsent because somebody can see it already happened?
    ///
    /// `.cardGone`, `.rowGone`, `.cardColumn`, `.cardLinked` and
    /// `.preference` each describe a **goal now achieved** — the card is
    /// gone, the row is gone, the column is right — and re-sending would
    /// only ask for what is already true. `.cardRevision` does not: it
    /// carries a *payload* the predicate does not describe. A save that
    /// transport-failed still holds the person's typed words, and any other
    /// write on that card — the agent's `dark_army_close_card`, a save on the Mac
    /// — moves the number past `atLeast`. Dropping the receipt then would
    /// throw those words away with no line in PENDING, where re-sending
    /// gets a 409 that keeps them *and* shows what moved underneath.
    /// `.doneScopeChanged` is the same shape — any other Done
    /// arrival/departure moves the token, and dropping the receipt would
    /// forget a sweep that never ran; re-sending 409s with the Mac's words.
    /// `.replyHold` is the third: the person's typed words are the
    /// payload, and a row that left `waiting` before the sender took the
    /// press (the plan's own chain — an answer, then a follow-up message)
    /// is no reason to throw them away with no row and no note.
    static func evidenceBeforeSending(_ effect: ReceiptEffect,
                                      in snapshot: Snapshot) -> Bool {
        switch effect {
        case .cardRevision, .doneScopeChanged, .replyHold, .none:
            return false
        case .doneProjectScopeChanged:
            // `.doneScopeChanged`'s shape, for one project.
            return false
        case .cardMergeState, .cardReviewRunning:
            // Never dropped unsent: their "landed" reads the card's line and
            // verdict, which move for reasons that are not this press (a
            // helper leaving the folder flips the line's suffix), and a
            // dropped MERGE or Run review is a press that silently never
            // happened. Resending is safe: the Mac dedupes the receipt token
            // and refuses in words. The comparison settles a press the Mac
            // has already answered 200, nothing more.
            return false
        case .queueItem:
            // Never dropped unsent: a held picture may be older than the
            // question, and a Mac still routing hides it too. A resend of a
            // gone question is refused and then closes done.
            return false
        case .alertGone:
            // The Mac publishes only the newest open alerts, so one missing
            // before the send proves nothing; a repeat is refused, harmlessly.
            return false
        case .cardLinked(let cardId):
            // A card in line is not a started one: the Start still goes.
            return snapshot.board.cards.contains {
                $0.id == cardId && (!$0.sessionId.isEmpty || $0.linkState == "dispatching")
            }
        case .cardGone:
            return cardIsGone(effect, in: snapshot)
        case .botAccess:
            // Dropped, landed or not: see the case's own comment.
            return true
        default:
            return landed(effect, in: snapshot)
        }
    }

    /// Whether one effect can be seen in a snapshot. Pure arithmetic on
    /// purpose — this is the seam `OfflineCacheTests` drives.
    static func landed(_ effect: ReceiptEffect, in snapshot: Snapshot) -> Bool {
        switch effect {
        case .none:
            return true
        case .rowGone(let sessionId):
            let a = snapshot.agents
            let live = Set((a.waiting + a.running + a.sleeping).map(\.sessionId))
            return !live.contains(sessionId)
        case .rowGoneAnywhere(let sessionId):
            let a = snapshot.agents
            let listed = a.waiting + a.running + a.sleeping + a.finished + a.abandoned
            return !listed.contains { $0.sessionId == sessionId }
        case .questionGone(let sessionId, let questionId),
             .replyHold(let sessionId, let questionId):
            var current: [String: String] = [:]
            for agent in snapshot.agents.waiting {
                current[agent.sessionId] = agent.question.id
            }
            return current[sessionId] != questionId
        case .cardGone(let cardId):
            return !snapshot.board.cards.contains { $0.id == cardId }
        case .cardColumn(let cardId, let column):
            guard let card = snapshot.board.cards.first(where: { $0.id == cardId })
            else { return false }
            return card.column == column
        case .cardRevision(let cardId, let atLeast):
            guard let card = snapshot.board.cards.first(where: { $0.id == cardId })
            else { return false }
            return card.revision >= atLeast
        case .cardLinked(let cardId):
            guard let card = snapshot.board.cards.first(where: { $0.id == cardId })
            else { return false }
            // In line counts: the Mac starts it in turn.
            return !card.sessionId.isEmpty || card.linkState == "dispatching"
                || card.queueState == "queued"
        case .preference(let key, let want):
            let board = snapshot.board
            if key == PhoneClient.autostartSettlingKey {
                return (board.autostartEnabled ? "on" : "off") == want
            }
            if key.hasPrefix("parallel:") {
                let root = String(key.dropFirst("parallel:".count))
                return String(board.parallelOverrides[root] ?? 0) == want
            }
            if let landed = MaintenanceSection.landed(
                key: key, want: want, section: snapshot.maintenance) {
                return landed
            }
            return false
        case .doneScopeChanged(let count, let token):
            return snapshot.board.doneCount != count
                || snapshot.board.doneClearToken != token
        case .doneProjectScopeChanged(let root, let count, let token):
            guard let scope = snapshot.board.doneScopes
                .first(where: { $0.root == root }) else { return true }
            return scope.count != count || scope.token != token
        case .permissionGone(let sessionId, let requestId):
            return !snapshot.permissions.contains {
                $0.sessionId == sessionId && $0.requestId == requestId
            }
        case .planApproved(let cardId, let digest):
            guard let card = snapshot.board.cards.first(where: { $0.id == cardId })
            else { return false }
            return digest.isEmpty
                ? !card.planApproved.isEmpty
                : card.planApproved == digest
        case .cardTool(let cardId, let tool):
            guard let card = snapshot.board.cards.first(where: { $0.id == cardId })
            else { return false }
            return card.tool == tool
        case .cardModel(let cardId, let model):
            guard let card = snapshot.board.cards.first(where: { $0.id == cardId })
            else { return false }
            return card.model == model
        case .cardEffort(let cardId, let effort):
            guard let card = snapshot.board.cards.first(where: { $0.id == cardId })
            else { return false }
            return card.effort == effort
        case .cardRefining(let cardId):
            guard let card = snapshot.board.cards.first(where: { $0.id == cardId })
            else { return false }
            // A planner starting or at work, a plan attached, or the card
            // out of Prep. Never `ended` or a leftover `refine_session_id`:
            // those are an *earlier* planner that left without a plan, the
            // very card Refine is offered again on, and reading them as
            // landed dropped the press unsent (4 Oct 2026).
            return card.refineState == "dispatching"
                || card.refineState == "live"
                || !card.planPath.isEmpty
                || card.column != "prep"
        case .cardsRefining(let cardIds):
            return cardIds.allSatisfy { landed(.cardRefining(cardId: $0), in: snapshot) }
        case .cardMergeState(let cardId, let before, let line):
            guard let card = snapshot.board.cards.first(where: { $0.id == cardId })
            else { return false }
            return card.mergeState != before || card.mergeLine != line
        case .cardReviewRunning(let cardId, let verdict):
            guard let card = snapshot.board.cards.first(where: { $0.id == cardId })
            else { return false }
            // A place in the merge line, or its head, is the press at work too.
            return card.reviewRunning || card.reviewMergePlace > 0
                || card.reviewMergeRunning
                || card.reviewVerdict != verdict
                || card.mergeState == "merging" || card.mergeState == "merged"
        case .magpieSent(let sendId):
            // A picture without the section, or switched off, proves nothing.
            return snapshot.magpie.supported && snapshot.magpie.enabled
                && snapshot.magpie.sends.contains { $0.sendId == sendId }
        case .queueItem(let itemId, let end, let memberIds):
            // A picture without the mission section proves nothing.
            guard snapshot.mission.available else { return false }
            let listed = snapshot.mission.chiefAsks
            if !memberIds.isEmpty {
                return !listed.contains { memberIds.contains($0.id) }
            }
            guard let item = listed.first(where: { $0.id == itemId }) else { return true }
            switch end {
            case "snoozed": return item.snoozedUntil > 0
            case "awake": return item.snoozedUntil <= 0
            default: return false
            }
        case .alertGone(let alertId):
            // A picture without the section proves nothing.
            return snapshot.security.available
                && !snapshot.security.alerts.contains { $0.id == alertId }
        case .botAccess(let deviceId, let side, let mode):
            guard let access = snapshot.devices.devices
                .first(where: { $0.id == deviceId })?.botAccess else { return false }
            return (side == "write" ? access.write.mode : access.read.mode) == mode
        }
    }

    /// Which effect a verb's press should be judged by. One table, so a verb
    /// added later has one place to say what proves it happened.
    static func effect(for action: String, fields: [String: String],
                       scope: String) -> ReceiptEffect {
        let session = fields["session_id"] ?? scope
        let card = fields["card_id"] ?? ""
        switch action {
        case PhoneActions.stopSession, PhoneActions.closeTerminal,
             PhoneActions.wrapUp, PhoneActions.hideSession:
            return session.isEmpty ? .none : .rowGone(sessionId: session)
        case PhoneActions.deleteAgent:
            // Offered on an abandoned row only, which is out of the live
            // buckets by definition: judged by the row leaving every list.
            return session.isEmpty ? .none : .rowGoneAnywhere(sessionId: session)
        case PhoneActions.answerQuestion, PhoneActions.answerQuestions:
            // The answer hold: the Mac's 200 proves nothing about the row
            // (`answer_question` touches nothing on success), so the press
            // is judged by the question leaving the row, and the mark stays
            // SENT until the snapshot agrees.
            let question = fields["question_id"] ?? ""
            guard !session.isEmpty, !question.isEmpty else { return .none }
            return .questionGone(sessionId: session, questionId: question)
        case PhoneActions.reply:
            // A reply on a waiting row takes the same hold, decided by the
            // client against the snapshot (`PhoneClient.enqueue`); here,
            // with no row to read, it is unverifiable.
            return .none
        case PhoneActions.permissionVerdict:
            let request = fields["request_id"] ?? ""
            guard !session.isEmpty, !request.isEmpty else { return .none }
            return .permissionGone(sessionId: session, requestId: request)
        case PhoneActions.chiefQueueAnswer, PhoneActions.chiefQueueSnooze:
            // A group's members are filled in by `queueBaseline`.
            let ask = fields["id"] ?? ""
            guard !ask.isEmpty else { return .none }
            let end = action == PhoneActions.chiefQueueAnswer ? "answered"
                : (fields["choice"] == "wake" ? "awake" : "snoozed")
            return .queueItem(itemId: ask, end: end, memberIds: [])
        case PhoneActions.boardApprovePlan:
            return card.isEmpty ? .none
                : .planApproved(cardId: card, digest: fields["plan_digest"] ?? "")
        case PhoneActions.boardDelete:
            return card.isEmpty ? .none : .cardGone(cardId: card)
        case PhoneActions.boardDispatch:
            return card.isEmpty ? .none : .cardLinked(cardId: card)
        case PhoneActions.boardRefine:
            return card.isEmpty ? .none : .cardRefining(cardId: card)
        case PhoneActions.boardRefineBatch:
            // The batch rides one comma-joined `card_ids`, the Mac's own
            // parse: split, trimmed, empties dropped.
            let ids = (fields["card_ids"] ?? "")
                .split(separator: ",")
                .map { $0.trimmingCharacters(in: .whitespaces) }
                .filter { !$0.isEmpty }
            return ids.isEmpty ? .none : .cardsRefining(cardIds: ids)
        case PhoneActions.boardMerge:
            // The card's `merge_state` at the press is filled in by
            // `PhoneClient.enqueue`, which can read the snapshot.
            return card.isEmpty ? .none
                : .cardMergeState(cardId: card, before: "", line: "")
        case PhoneActions.boardReviewRun, PhoneActions.boardReviewMerge:
            return card.isEmpty ? .none
                : .cardReviewRunning(cardId: card, verdict: "")
        case PhoneActions.boardUpdate:
            guard !card.isEmpty else { return .none }
            if let column = fields["column_name"], !column.isEmpty {
                return .cardColumn(cardId: card, column: column)
            }
            // The two one-field toggles on the card screen: judged by the
            // card naming the value asked for, so the control wears the
            // mark until the frame agrees rather than snapping back to
            // the old value on the 200.
            if let tool = fields["tool"], !tool.isEmpty {
                return .cardTool(cardId: card, tool: tool)
            }
            if let model = fields["model"] {
                return .cardModel(cardId: card, model: model)
            }
            if let effort = fields["effort"] {
                return .cardEffort(cardId: card, effort: effort)
            }
            // A field save: the Mac's own change number is the proof, and
            // the guard already told the phone which one to expect.
            guard let expected = Int(fields["expected_revision"] ?? "")
            else { return .none }
            return .cardRevision(cardId: card, atLeast: expected + 1)
        case PhoneActions.setBoardAutostart:
            return .preference(key: PhoneClient.autostartSettlingKey,
                               want: fields["enabled"] ?? "")
        case PhoneActions.setMaintenance:
            return .preference(key: MaintenanceSection.masterKey,
                               want: fields["enabled"] ?? "")
        case PhoneActions.setMaintenanceChore:
            return .preference(
                key: MaintenanceSection.choreKey(fields["chore"] ?? ""),
                want: fields["enabled"] ?? "")
        case PhoneActions.setBoardParallelRoot:
            let root = fields["root"] ?? ""
            return .preference(key: PhoneClient.parallelSettlingKey(root),
                               want: fields["limit"] ?? "")
        case PhoneActions.accessAlertAck:
            let alert = fields["id"] ?? ""
            return alert.isEmpty ? .none : .alertGone(alertId: alert)
        case PhoneActions.setBotAccess:
            let device = fields["device_id"] ?? ""
            guard !device.isEmpty else { return .none }
            return .botAccess(deviceId: device, side: fields["side"] ?? "",
                              mode: fields["mode"] ?? "")
        case PhoneActions.boardClearDone:
            guard let count = Int(fields["expected_count"] ?? "") else {
                return .none
            }
            let token = fields["expected_done_token"] ?? ""
            if token.isEmpty { return .none }
            if let root = fields["root"], !root.isEmpty {
                return .doneProjectScopeChanged(root: root, count: count,
                                                token: token)
            }
            return .doneScopeChanged(count: count, token: token)
        default:
            return .none
        }
    }

    /// Every press nobody has been told about, newest first — what PENDING
    /// draws. A refusal the person read on the screen they pressed from is
    /// finished business, not a pending press.
    var outstanding: [Receipt] {
        receipts.filter { !Receipt.finishedStates.contains($0.state) }.reversed()
    }

    /// What the QUEUE list draws, **oldest first** so the order can be read:
    /// every press still in play or stuck, plus a refusal the person read
    /// on the screen they pressed from while it is younger than
    /// `refusedShown` — so "approved, then the start was refused" reads as
    /// the chain it was.
    var queueRows: [Receipt] {
        Self.listRows(in: receipts, now: Date().timeIntervalSince1970)
    }

    /// What the pill and its figures count: `queueRows`' window alone.
    var pillRows: [Receipt] {
        Self.queueRows(in: receipts, now: Date().timeIntervalSince1970)
    }

    /// The window's rows and every refused message of any age, so words the
    /// Mac turned down are always on a list with Retry and Discard.
    static func listRows(in receipts: [Receipt], now: Double) -> [Receipt] {
        let held = queueRows(in: receipts, now: now)
        let ids = Set(held.map(\.id))
        return (held + receipts.filter { row in row.holdsUnsentWords && !ids.contains(row.id) })
            .sorted { $0.createdAt < $1.createdAt }
    }

    /// `queueRows`' arithmetic, on the array so the harness can drive it.
    static func queueRows(in receipts: [Receipt], now: Double) -> [Receipt] {
        let floor = now - refusedShown
        return receipts
            .filter {
                !Receipt.finishedStates.contains($0.state)
                    || ($0.state == .refused && $0.createdAt >= floor)
            }
            .sorted { $0.createdAt < $1.createdAt }
    }

    // --- the queue's arithmetic, pure ------------------------------------

    /// The next press the sender should take, or nil: the oldest eligible
    /// receipt whose scope has nothing older still in play.
    ///
    /// Walked in `createdAt` order. A receipt minted under another pairing
    /// is skipped; one in `.sending` is skipped (it is out right now); a
    /// `.sent` one is eligible only past its backoff and under the ceiling;
    /// a `.queued` one always. **A scope waits for its own earlier press**:
    /// a candidate whose scope has an older receipt in `unresolved` is not
    /// returned and the walk moves on to the next scope, which is what
    /// puts "approve, then start" on one card through in that order while
    /// two cards' presses may interleave — the mailbox serialises them
    /// anyway.
    ///
    /// `holding` is the scopes the sender must leave alone this sweep — a
    /// subject whose synchronous press (`post`'s own per-scope lock) is
    /// still out. Such a scope waits like one with a press in flight, so
    /// the sweep neither spends an attempt on a transmit that cannot start
    /// nor doubles its backoff for it.
    static func nextSendable(in receipts: [Receipt], pairingToken: String,
                             now: Double, holding: Set<String> = []) -> Receipt? {
        let ordered = receipts.sorted { $0.createdAt < $1.createdAt }
        var busyScopes = holding
        for receipt in ordered {
            guard receipt.pairingToken.isEmpty
                || receipt.pairingToken == pairingToken else { continue }
            guard Receipt.unresolved.contains(receipt.state) else { continue }
            // Whatever this one is, an earlier unresolved press on the
            // scope makes every later one on it wait.
            if busyScopes.contains(receipt.scope) { continue }
            busyScopes.insert(receipt.scope)
            switch receipt.state {
            case .queued:
                return receipt
            case .sent:
                if receipt.heldUntil <= now
                    && receipt.attempts < maxAttempts {
                    return receipt
                }
            default:
                break
            }
        }
        return nil
    }

    /// *Approve and start* is two presses written down in one moment. Where
    /// the approval did not go through, the Start that came with it is not
    /// sent: with no approval on record the Mac starts a plan as it reads
    /// now, which may not be the text the person approved. Nil for any other
    /// Start, one pressed by itself after a refused approval included.
    nonisolated static func approvalStop(for receipt: Receipt,
                                         in receipts: [Receipt]) -> String? {
        guard receipt.action == PhoneActions.boardDispatch,
              let approval = receipts.last(where: {
                  $0.action == PhoneActions.boardApprovePlan
                      && $0.scope == receipt.scope
                      && ($0.state == .stuck || $0.state == .refused)
                      && abs(receipt.createdAt - $0.createdAt) < 1
              }) else { return nil }
        return "The plan was not approved, so nothing was started. "
            + approval.lastError
    }

    /// Whether the same press — same scope **and** same action — is already
    /// in play. Wider than "queued and not yet sent" on purpose: the bug the
    /// old per-scope lock existed for was a double-tap on a confirmed
    /// button, and a second copy sent after the first returned would
    /// execute twice under a fresh token.
    ///
    /// For the answer verbs (`heldWhileLanding`) an `.accepted` copy counts
    /// too: the Mac said yes, the question is still listed for a poll
    /// cadence, and a second copy would be typed again.
    ///
    /// **The payload counts.** A true double-tap carries identical
    /// `fields`; a genuinely different press on the same subject and verb
    /// — a reply with other words, a verdict on a second prompt, a
    /// `board_update` of the tool and then the model, ▲ then ▼, the
    /// autostart dial on then off — queues behind the first. The two answer
    /// verbs are keyed on `question_id` alone: a second answer to the same
    /// dialog is the same keystroke burst whichever option it picks.
    static func duplicate(action: String, scope: String,
                          fields: [String: String],
                          in receipts: [Receipt]) -> Bool {
        // One question takes one answer, whichever option it picks.
        let oneAnswer = action == PhoneActions.chiefQueueAnswer
        let held = heldWhileLanding.contains(action) || oneAnswer
        let byQuestion = action == PhoneActions.answerQuestion
            || action == PhoneActions.answerQuestions
        return receipts.contains {
            $0.scope == scope && $0.action == action
                && (Receipt.unresolved.contains($0.state)
                    || (held && $0.state == .accepted))
                && (oneAnswer || (byQuestion
                    ? $0.fields["question_id"] == fields["question_id"]
                    : $0.fields == fields))
        }
    }

    /// The press a scope's controls are wearing right now: the newest
    /// receipt for the scope that is unresolved or accepted. `.accepted`
    /// counts — the Mac said yes, the effect has not shown yet — and is
    /// drawn as `SENT` by `mark`.
    static func marked(for scope: String, in receipts: [Receipt]) -> Receipt? {
        receipts
            .filter { $0.scope == scope
                && (Receipt.unresolved.contains($0.state) || $0.state == .accepted) }
            .max { $0.createdAt < $1.createdAt }
    }

    /// The word a scope's pressed control wears — `QUEUED`, `SENDING…` or
    /// `SENT`, or `NO ANSWER` for one the Mac never answered — or nil when
    /// nothing of that scope is in play.
    static func mark(for scope: String, in receipts: [Receipt]) -> String? {
        guard let receipt = marked(for: scope, in: receipts) else { return nil }
        switch receipt.state {
        case .queued: return "QUEUED"
        case .sending: return "SENDING…"
        case .sent: return receipt.statusWord
        case .accepted: return "SENT"
        default: return nil
        }
    }

    /// The Mac's own words about a scope's last press, drawn under the
    /// row: the newest receipt for the scope carrying a `lastError`, and
    /// only while it is **the newest receipt for the scope in any state** —
    /// a fresh press queued behind a refusal is the person moving on, and a
    /// later press the Mac accepted or that landed has superseded it, so
    /// the note goes rather than resurfacing once that press closes.
    ///
    /// Two things are never the note. A record older than `refusedShown`:
    /// every screen re-reads the note on appearance, and a Start refused
    /// hours ago ("no plan yet") would otherwise re-arm "Start unplanned?"
    /// on a card that has a plan by now — the same window the QUEUE list
    /// keeps a read refusal for. And a `.stuck` record wearing one of the
    /// phone's own `phoneAuthored` sentences: nobody refused it, the QUEUE
    /// list is where it lives with its RETRY, and an answer that stalled
    /// is not the box's note for ever.
    static func note(for scope: String, in receipts: [Receipt],
                     now: Double) -> QueueNote? {
        let scoped = receipts.filter { $0.scope == scope }
        guard let refused = scoped
            .filter({ !$0.lastError.isEmpty })
            .max(by: { $0.createdAt < $1.createdAt })
        else { return nil }
        let superseded = scoped.contains {
            $0.createdAt >= refused.createdAt && $0.id != refused.id
        }
        guard !superseded,
              now - refused.createdAt <= refusedShown,
              !(refused.state == .stuck
                  && phoneAuthored.contains(refused.lastError))
        else { return nil }
        return QueueNote(id: refused.id, action: refused.action,
                         text: refused.lastError, refused: true,
                         refusal: refused.refusalCode)
    }

    /// Presses this pairing may still act on. A record minted under another
    /// pairing's token is moved straight to `stuck` and never re-sent.
    func rebase(to pairingToken: String) {
        var changed = false
        for index in receipts.indices
        where !receipts[index].pairingToken.isEmpty
            && receipts[index].pairingToken != pairingToken {
            if receipts[index].state != .stuck {
                receipts[index].state = .stuck
                receipts[index].lastError = Self.otherPairingLine
                changed = true
            }
        }
        if changed { persist() }
    }

    /// Presses still in `sent` that may be re-sent now: the same token, so
    /// the Mac's ledger answers with the original result rather than doing
    /// it twice. `accepted` and `stuck` receipts are **never** re-sent — the
    /// Mac already answered one and gave up on the other — and a press past
    /// `maxAttempts` is not either.
    func resendable(pairingToken: String) -> [Receipt] {
        let now = Date().timeIntervalSince1970
        return receipts.filter {
            $0.state == .sent && $0.heldUntil <= now
                && $0.attempts < Self.maxAttempts
                && ($0.pairingToken.isEmpty || $0.pairingToken == pairingToken)
        }
    }

    /// Presses at the ceiling that have not yet been told so.
    ///
    /// The pairing test is `resendable`'s, and it is here for the same
    /// reason rather than because it currently changes an answer: `rebase`
    /// has already moved a foreign-pairing record out of `.sent` by the time
    /// this runs, so today the two agree — but a parameter that looks like a
    /// guard and is not one is how the next caller gets it wrong.
    func exhausted(pairingToken: String) -> [Receipt] {
        receipts.filter {
            $0.state == .sent && $0.attempts >= Self.maxAttempts
                && ($0.pairingToken.isEmpty || $0.pairingToken == pairingToken)
        }
    }
}
