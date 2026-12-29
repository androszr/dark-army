import Foundation

/// The Conversation tab kept live while a person watches it (26 Sep 2026):
/// the words they just sent drawn at once, the page followed quickly while
/// the agent works, and one line saying what it is doing right now. Pure
/// rules; the screen and `PhoneClient` only wire them.
enum ConversationLive {
    /// A message the person sent that the agent's journal has not recorded
    /// yet, drawn under the turns until it has.
    struct Echo: Identifiable, Equatable {
        var id: String
        var text: String
        /// The Mac took it (`.accepted` or later); before that it is still
        /// on its way. **Taken is not received**: the Mac's 200 means the
        /// line was written to the session's channel or terminal, and
        /// nothing acknowledges it further (13 Oct 2026 — a message pushed
        /// mid-turn was marked "delivered" and never reached the agent).
        /// Only the journal's own person turn proves the agent has it.
        var delivered: Bool
        /// Taken by the Mac, yet still not in the journal after
        /// `echoLifetime`: the agent never recorded it.
        var unseen: Bool = false
        var createdAt: Double
    }

    /// How long an echo may wait for its turn before it is dropped. A
    /// channel message the agent never records must not sit under the
    /// conversation for ever; three minutes outlasts any real delay.
    static let echoLifetime: TimeInterval = 180
    /// How long a message the Mac took but the agent never recorded stays
    /// drawn, marked `notReceivedMark`, instead of vanishing as if it had
    /// arrived.
    static let unseenKept: TimeInterval = 1800
    static let sendingMark = "sending"
    static let takenMark = "sent · not seen by the agent yet"
    static let notReceivedMark = "not received — the agent never recorded it; send it again or type it in the terminal"
    /// A sent message is matched only to a person's turn written after the
    /// press, less this much for the Mac's and the phone's clocks to differ.
    static let clockSlack: TimeInterval = 30
    /// The quick pace at home while following. Away, the Mac's own pushed
    /// picture is what asks (`kicksOnPush`), never a faster relay loop.
    static let followPause: UInt64 = 1_000_000_000

    /// Words compared the way they are drawn: whitespace runs as one space,
    /// ends trimmed. The journal keeps the person's text as typed, but a
    /// terminal may re-wrap it.
    static func normalised(_ text: String) -> String {
        text.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
    }

    /// The turns as the shared matching reads them (`CommChat.heard`).
    private static func said(_ turns: [ConversationTurn]) -> [CommChat.Turn] {
        turns.map { CommChat.Turn(seq: $0.seq, kind: $0.kind, ts: $0.ts, text: $0.text) }
    }

    /// Has a person's turn in `turns` recorded this message? A turn with no
    /// time still counts: an older Mac sends none, and a duplicate beats a
    /// stuck echo.
    static func landed(text: String, createdAt: Double,
                       turns: [ConversationTurn]) -> Bool {
        CommChat.landed(CommChat.Echo(id: "", text: text, sentAt: createdAt),
                        turns: said(turns))
    }

    /// The echoes to draw for one session: its messages (`reply` presses
    /// carrying words) not refused, not stuck, younger than `echoLifetime`
    /// and not yet in the journal, oldest first. A refused or stuck message
    /// is the answer box's note and the Queue's row, never an echo.
    static func echoes(receipts: [Receipt], sessionId: String,
                       turns: [ConversationTurn], now: Double) -> [Echo] {
        guard !sessionId.isEmpty else { return [] }
        let live: Set<Receipt.State> = [.queued, .sending, .sent, .accepted, .done]
        let mine = receipts
            .filter { r in
                r.action == PhoneActions.reply
                    && (r.fields["session_id"] ?? "") == sessionId
                    && live.contains(r.state)
                    && now - r.createdAt < (taken(r.state) ? unseenKept : echoLifetime)
            }
            .sorted { $0.createdAt < $1.createdAt }
            .map { r in
                (r, (r.fields["text"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines))
            }
            .filter { !$0.1.isEmpty }
        // All at once, so one turn answers for one message. One still queued
        // here never left the phone: only the very words are it.
        let heard = CommChat.heard(mine.map { r, text in
            CommChat.Sent(needle: normalised(text), at: r.createdAt, loose: r.state != .queued)
        }, turns: said(turns))
        return zip(mine, heard).compactMap { pair, found in
            guard found == nil else { return nil }
            let (r, text) = pair
            let delivered = taken(r.state)
            return Echo(id: r.id, text: text,
                        delivered: delivered,
                        unseen: delivered && now - r.createdAt >= echoLifetime,
                        createdAt: r.createdAt)
        }
    }

    /// The messages the Mac took that the agent recorded with their words in
    /// another order (`CommChat.heard`), however old.
    static func changed(receipts: [Receipt], sessionId: String,
                        turns: [ConversationTurn], now: Double) -> [CommChat.Changed] {
        guard !sessionId.isEmpty else { return [] }
        let live: Set<Receipt.State> = [.queued, .sending, .sent, .accepted, .done]
        let mine = receipts
            .filter { r in
                r.action == PhoneActions.reply
                    && (r.fields["session_id"] ?? "") == sessionId && live.contains(r.state)
            }
            .sorted { $0.createdAt < $1.createdAt }
            .map { r in
                (r, (r.fields["text"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines))
            }
        guard !mine.isEmpty else { return [] }
        let all = said(turns)
        let heard = CommChat.heard(mine.map { r, text in
            CommChat.Sent(needle: normalised(text), at: r.createdAt, loose: r.state != .queued)
        }, turns: all)
        let waiting = zip(mine, heard).compactMap { pair, found -> CommChat.Echo? in
            let (r, text) = pair
            guard found == nil, !taken(r.state) || now - r.createdAt < CommChat.resendHold
            else { return nil }
            return CommChat.Echo(id: r.id, text: text, sentAt: r.createdAt)
        }
        return zip(mine, heard).compactMap { pair, found in
            let (r, text) = pair
            guard let found, found.changed, taken(r.state) else { return nil }
            let turn = all[found.turn]
            guard !CommChat.madeGood(text, after: turn.seq, turns: all) else { return nil }
            return CommChat.Changed(
                id: r.id, seq: turn.seq, typed: text, arrived: turn.text,
                resending: CommChat.resending(text, after: r.createdAt, in: waiting))
        }
    }

    /// The Mac answered 200 for it.
    static func taken(_ state: Receipt.State) -> Bool {
        state == .accepted || state == .done
    }

    /// The echoes still worth following quickly for: an unseen one has
    /// stopped waiting, so it no longer holds the fast pace.
    static func waiting(_ echoes: [Echo]) -> Int {
        echoes.filter { !$0.unseen }.count
    }

    /// Follow quickly while the agent is working or a sent message has not
    /// shown yet; otherwise the ordinary check-in is enough.
    static func follows(running: Bool, echoes: Int) -> Bool {
        running || echoes > 0
    }

    /// A pushed picture away from home asks for the watched conversation
    /// only while it is being followed and no ask is already out.
    static func kicksOnPush(following: Bool, watching: String?,
                            inFlight: Bool) -> Bool {
        following && !(watching ?? "").isEmpty && !inFlight
    }

    /// The echo's mark, drawn and spoken.
    static func mark(_ echo: Echo) -> String {
        if echo.unseen { return notReceivedMark }
        return echo.delivered ? takenMark : sendingMark
    }

    /// The one line under the turns while the agent works — the fleet
    /// row's own words (`PhoneAgentFacts.head`), and nothing when it is
    /// not working.
    static func nowLine(running: Bool, head: String) -> String {
        guard running else { return "" }
        return head.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// The pill shown when new rows arrived while the person was scrolled
    /// up: "↓ 1 new", "↓ 3 new"; nothing for none.
    static func newPill(_ count: Int) -> String {
        count > 0 ? "↓ \(count) new" : ""
    }
}

extension ConversationLive.Echo {
    /// The agent chat's echo as the Comm chat draws it: the sentence
    /// "not received" rides `refusal` (orange, spoken), "taken" rides `taken`.
    var chatEcho: CommChat.Echo {
        CommChat.Echo(id: id, text: text, sentAt: createdAt, taken: delivered,
                      refusal: unseen ? ConversationLive.notReceivedMark : "")
    }
}
