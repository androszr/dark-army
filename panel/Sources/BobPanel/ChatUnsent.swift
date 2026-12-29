import Foundation

/// The messages a chat could not hand over yet (`docs/comm-composer.md`,
/// *Messages not sent*): on their way, waiting for a conversation that is
/// opening, and refused. A message is written to disk here before its field is
/// emptied, and goes only once Dark Army took it, the journal shows it or the
/// person removes it. Nothing is ever sent again by itself.
@MainActor
final class ChatUnsent: ObservableObject {
    static let shared = ChatUnsent()

    nonisolated static let key = "comm.unsent"
    nonisolated static let mostChats = 40
    nonisolated static let mostPerChat = 10

    /// The chat of a conversation that has no session yet.
    nonisolated static let chief = "chief"
    nonisolated static func lead(_ tab: String) -> String { "lead:" + tab }

    /// The standing conversation a session is now, by a name that outlives its
    /// sessions; nil for any other agent.
    nonisolated static func place(of session: String, in mission: MissionSection) -> String? {
        guard !session.isEmpty else { return nil }
        if session == mission.sessionId { return lead("") }
        guard let tab = mission.tabs.first(where: { $0.sessionId == session }) else { return nil }
        return tab.chief ? chief : tab.scout ? "scout" : tab.delivery ? "delivery" : lead(tab.id)
    }

    /// Which chat each standing conversation was last, by its name.
    nonisolated static let placesKey = "comm.places"

    enum State: String { case sending, waiting, unsent }
    /// Why it was not sent; `rawValue` is the analytics `reason`.
    enum Cause: String { case refused, unreachable, starting }

    struct Record: Codable, Equatable, Identifiable {
        var id = UUID().uuidString
        /// As it goes out: pictures as their paths, never `[image-N]`.
        var text = ""
        /// Those paths as they stand in `text`.
        var pictures: [String] = []
        /// When it last went out, or was written.
        var at: Double = 0
        /// The question it answered or stood under, "" for none.
        var question = ""
        /// It answers that question in the person's own words.
        var answers = false
        /// A pressed phrase, which never answers a question.
        var phrase = false
        var reason = ""
        var cause = Cause.refused
        var state = State.unsent

        init(text: String, pictures: [String] = [], question: String = "",
             answers: Bool = false, phrase: Bool = false, state: State = .sending,
             at: Double = Date().timeIntervalSince1970) {
            self.text = text
            self.pictures = pictures
            self.question = question
            self.answers = answers
            self.phrase = phrase
            self.state = state
            self.at = at
        }

        private enum Keys: String, CodingKey {
            case id, text, pictures, at, question, answers, phrase, reason, cause, state
        }

        /// A key an older or newer build did not write reads as its default.
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            func read<T: Decodable>(_ key: Keys, _ none: T) -> T {
                ((try? c.decodeIfPresent(T.self, forKey: key)) ?? nil) ?? none
            }
            id = read(.id, UUID().uuidString)
            text = read(.text, "")
            pictures = read(.pictures, [])
            at = read(.at, 0)
            question = read(.question, "")
            answers = read(.answers, false)
            phrase = read(.phrase, false)
            reason = read(.reason, "")
            cause = Cause(rawValue: read(.cause, "")) ?? .refused
            state = State(rawValue: read(.state, "")) ?? .unsent
        }

        func encode(to encoder: Encoder) throws {
            var c = encoder.container(keyedBy: Keys.self)
            try c.encode(id, forKey: .id)
            try c.encode(text, forKey: .text)
            try c.encode(pictures, forKey: .pictures)
            try c.encode(at, forKey: .at)
            try c.encode(question, forKey: .question)
            try c.encode(answers, forKey: .answers)
            try c.encode(phrase, forKey: .phrase)
            try c.encode(reason, forKey: .reason)
            try c.encode(cause.rawValue, forKey: .cause)
            try c.encode(state.rawValue, forKey: .state)
        }
    }

    @Published private(set) var chats: [String: [Record]]
    /// Tried again from the strip, where its row says "Sending…"; a first
    /// send is its bubble in the chat instead, so no message stands twice.
    @Published private(set) var retrying: Set<String> = []
    private let given: UserDefaults?
    /// The drafts' own store, so a test's suite serves both.
    private var defaults: UserDefaults { given ?? CommDrafts.defaults }

    nonisolated static let closedReason = "Dark Army closed before this was confirmed."
    nonisolated static let noReason = "Dark Army did not take it and gave no reason."
    nonisolated static let mayHaveArrived = "Dark Army did not answer. It may still have arrived."

    init(defaults: UserDefaults? = nil) {
        given = defaults
        chats = Self.read(defaults ?? CommDrafts.defaults)
    }

    /// What the last run left. What was on its way or waiting then is not
    /// known to have arrived, and does not go by itself now.
    private static func read(_ defaults: UserDefaults) -> [String: [Record]] {
        struct Loose: Decodable {
            let record: Record?
            init(from decoder: Decoder) throws { record = try? Record(from: decoder) }
        }
        let held = defaults.data(forKey: key)
            .flatMap { try? JSONDecoder().decode([String: [Loose]].self, from: $0) } ?? [:]
        return held.mapValues { list in
            list.compactMap(\.record).filter { !$0.text.isEmpty }.map { record in
                guard record.state != .unsent else { return record }
                var record = record
                record.cause = record.state == .waiting ? .starting : .unreachable
                record.state = .unsent
                record.reason = closedReason
                return record
            }
        }.filter { !$0.value.isEmpty }
    }

    private func write(_ next: [String: [Record]]) {
        guard next != chats else { return }
        chats = next
        if let data = try? JSONEncoder().encode(next) { defaults.set(data, forKey: Self.key) }
    }

    /// Tests: what a fresh start would read.
    func reload() {
        retrying = []
        chats = Self.read(defaults)
    }

    func records(_ chat: String) -> [Record] { chats[chat] ?? [] }

    /// What the strip above that chat's field shows, oldest first.
    func shown(_ chat: String, hidden: String?) -> [Record] {
        records(chat).filter {
            $0.id != hidden && ($0.state != .sending || retrying.contains($0.id))
        }
    }

    /// *Send it again as typed*, beside a field that takes words now: never
    /// while those words are on their way already.
    func canResend(_ change: CommChat.Changed, chat: String, sends: Bool) -> Bool {
        sends && !change.resending && !holds(change.typed, chat: chat)
    }

    /// Whether these words stand in that chat's list, on their way or not
    /// sent: they have a way out there, so nothing else sends them again.
    func holds(_ text: String, chat: String) -> Bool {
        let want = CommChat.normalised(text)
        return !want.isEmpty && records(chat).contains {
            CommChat.normalised($0.text).contains(want)
        }
    }

    func find(_ id: String) -> (chat: String, record: Record)? {
        for (chat, list) in chats {
            if let record = list.first(where: { $0.id == id }) { return (chat, record) }
        }
        return nil
    }

    // MARK: writing one down

    func add(_ record: Record, chat: String) {
        guard !chat.isEmpty, !record.text.isEmpty else { return }
        var next = chats
        next[chat] = Self.trimmed((next[chat] ?? []) + [record], keeping: record.id)
        while next.count > Self.mostChats {
            // The chat left alone longest, never one with a message on its way.
            guard let oldest = next.filter({ $0.key != chat && $0.value.allSatisfy { $0.state == .unsent } })
                .min(by: { ($0.value.last?.at ?? 0) < ($1.value.last?.at ?? 0) })?.key else { break }
            next[oldest] = nil
        }
        write(next)
    }

    /// The oldest refused one goes over the limit, never one that waits.
    private static func trimmed(_ list: [Record], keeping id: String) -> [Record] {
        var list = list
        while list.count > mostPerChat,
              let at = list.firstIndex(where: { $0.state == .unsent && $0.id != id }) {
            list.remove(at: at)
        }
        return list
    }

    private func change(_ id: String, _ edit: (inout Record) -> Void) {
        guard let (chat, _) = find(id), var list = chats[chat],
              let at = list.firstIndex(where: { $0.id == id }) else { return }
        edit(&list[at])
        var next = chats
        next[chat] = list
        write(next)
    }

    /// Takes a message to send it: nil when it is gone or already on its way,
    /// so two quick presses send once.
    func claim(_ id: String, again: Bool = true) -> Record? {
        guard let record = find(id)?.record, record.state != .sending else { return nil }
        if again { retrying.insert(id) }
        change(id) {
            // One that may have arrived is still looked for from its first try.
            if $0.cause != .unreachable { $0.at = Date().timeIntervalSince1970 }
            $0.state = .sending
        }
        return find(id)?.record
    }

    /// A refused one waits again for its conversation to be ready.
    func wait(_ id: String) {
        change(id) {
            $0.state = .waiting
            $0.reason = ""
        }
    }

    /// Words added to the message that waits, on a line of their own.
    func join(_ id: String, _ text: String, pictures: [String]) {
        change(id) {
            $0.text += "\n" + text
            $0.pictures += pictures
        }
    }

    func refuse(_ id: String, reason: String, cause: Cause) {
        retrying.remove(id)
        change(id) {
            $0.state = .unsent
            $0.reason = reason.isEmpty ? Self.noReason : reason
            $0.cause = cause
        }
    }

    /// Dark Army's answer to a send. No answer at all may mean it arrived.
    func settle(_ id: String, _ result: ActionResult) {
        guard !result.ok else { return remove(id) }
        let silent = Self.silent(result)
        refuse(id, reason: silent ? Self.mayHaveArrived : result.detail,
               cause: silent ? .unreachable : .refused)
    }

    nonisolated static func silent(_ result: ActionResult) -> Bool {
        !result.ok && result.detail.hasSuffix("did not answer.")
    }

    func remove(_ id: String) {
        retrying.remove(id)
        guard let (chat, _) = find(id) else { return }
        var next = chats
        next[chat] = next[chat]?.filter { $0.id != id }
        if next[chat]?.isEmpty == true { next[chat] = nil }
        write(next)
    }

    /// The write of one message and what its answer changes: the bubble in
    /// its chat, and this list. One sent again is timed by the press, not by
    /// the answer: the journal can show it before Dark Army has answered.
    func send(_ record: Record, again: Bool, session: String, feed: CommChatFeed,
              now: () -> Double = { Date().timeIntervalSince1970 },
              write: () async -> ActionResult) async {
        let pressed = now()
        let result = await write()
        if !again {
            feed.settleEcho(record.id, session: session, accepted: result.ok)
        } else if result.ok {
            feed.addEcho(CommChat.Echo(id: record.id, text: record.text, sentAt: pressed,
                                       taken: true), session: session)
        }
        // Refused: the words stand above the field, never lost.
        settle(record.id, result)
    }

    /// The turns that answered for a message here, so none answers for two.
    private var spent: Set<String> = []
    private static func mark(_ chat: String, _ turn: CommChat.Turn) -> String {
        "\(chat)|\(turn.ts)|\(turn.text)"
    }

    /// Those nobody confirmed that stand in the journal after all, by the
    /// chat's own rule (`CommChat.heard`): written when they were sent and not
    /// before, one turn for one message, and none that is a bubble's (`taken`).
    /// One that arrived with its words in another order goes to the chat's own
    /// mark (`changed`) before it leaves the strip.
    func landed(_ chat: String, turns: [CommChat.Turn], taken: Set<Int> = [],
                changed: (CommChat.Echo) -> Void) {
        let open = records(chat).filter { $0.state == .unsent && $0.cause == .unreachable }
        guard !open.isEmpty else { return }
        let free = turns.filter {
            $0.ts > 0 && !taken.contains($0.seq) && !spent.contains(Self.mark(chat, $0))
        }
        // A second at most before the press, where a bubble's clock may differ more.
        let sent = open.map {
            CommChat.Sent(needle: CommChat.normalised($0.text),
                          at: $0.at - 1 + CommChat.clockSlack, loose: true)
        }
        for (record, found) in zip(open, CommChat.heard(sent, turns: free)) {
            guard let found else { continue }
            let turn = free[found.turn]
            spent.insert(Self.mark(chat, turn))
            if found.changed {
                changed(CommChat.Echo(id: record.id, text: record.text, sentAt: record.at,
                                      taken: true, turn: turn.seq, changedSeq: turn.seq,
                                      arrived: turn.text))
            }
            remove(record.id)
        }
    }

    // MARK: a session appears

    /// Where a chat's words went since this start (`move`).
    private var moved: [String: String] = [:]

    /// The chat that words written for `chat` belong to by now.
    func whereNow(_ chat: String) -> String {
        var chat = chat
        while let next = moved[chat] { chat = next }
        return chat
    }

    private var places: [String: String] {
        defaults.dictionary(forKey: Self.placesKey) as? [String: String] ?? [:]
    }

    /// The standing conversation `chat` was the last one of.
    func home(_ chat: String) -> String? { places.first { $0.value == chat }?.key }

    /// The standing conversation `place` is `chat` now: what was left in the
    /// one before comes along. Nothing is sent by it.
    func stands(_ place: String, in chat: String) {
        guard !place.isEmpty, !chat.isEmpty else { return }
        var all = places
        if let before = all[place] { move(from: before, to: chat) }
        move(from: place, to: chat)
        guard all[place] != chat else { return }
        all[place] = chat
        defaults.set(all, forKey: Self.placesKey)
    }

    /// Messages not sent to agents that are gone, the newest first.
    func ofGone(than chat: String, who: (String) -> String?) -> [Record] {
        chats.filter { $0.key != chat && who($0.key) == nil }.values
            .flatMap { $0.filter { $0.state == .unsent } }
            .sorted { $0.at > $1.at }
    }

    /// What was written while the conversation had no session goes to it, the
    /// new copy first.
    func move(from old: String, to new: String) {
        guard !old.isEmpty, !new.isEmpty, old != new else { return }
        moved[new] = nil
        moved[old] = new
        if let list = chats[old] {
            var next = chats
            next[new] = Self.trimmed((next[new] ?? []) + list, keeping: list.last?.id ?? "")
            next[old] = nil
            write(next)
        }
        let draft = CommDrafts.text(old)
        guard !draft.isEmpty else { return }
        let words = CommImageRefs.moved(draft, from: old, to: new)
        CommDrafts.append(new, words)
        CommDrafts.set(old, "")
        CommDrafts.flush()
        // A field still open on the old place lets go of them too.
        NotificationCenter.default.post(name: CommDrafts.restored, object: old)
        CommImageRefs.forget(old)
    }

    // MARK: rescued

    enum Rescue: String { case retry, edit, remove, sentWhenReady = "sent_when_ready" }

    static func track(_ action: Rescue, _ record: Record) {
        PanelAnalytics.track("comm_message_rescued", [
            "action": action.rawValue,
            "reason": action == .sentWhenReady || record.state == .waiting
                ? Cause.starting.rawValue : record.cause.rawValue,
        ])
    }
}

extension CommDrafts {
    /// The words of a hold whose field went, or was written in by another part,
    /// before they were ready: that chat's draft, and never sent. `before` is
    /// the draft as the hold began, `written` what the hold had put there.
    static func keepSpoken(_ words: String, before: String, written: String, chat: String) {
        guard !words.isEmpty else { return }
        let now = text(chat)
        if now == written || now == before {
            set(chat, MessageMicModel.joined(before, words))
            flush()
            NotificationCenter.default.post(name: restored, object: chat)
        } else if written == before {
            append(chat, words)
        } else if now.hasPrefix(written) {
            // Written after them meanwhile: the last words go where they belong.
            set(chat, MessageMicModel.joined(before, words) + now.dropFirst(written.count))
            flush()
            NotificationCenter.default.post(name: restored, object: chat)
        }
    }

    /// Words put after what is typed, on a line of their own, and on disk at
    /// once. A field on screen takes them over.
    static func append(_ session: String, _ words: String) {
        let now = text(session)
        set(session, now.isEmpty ? words : now + "\n" + words)
        flush()
        NotificationCenter.default.post(name: restored, object: session)
    }
}

extension CommImageRefs {
    /// `text` with each of `paths` as a picture of `scope`'s own field again.
    static func attached(_ text: String, paths: [String], scope: String) -> String {
        var out = text
        for path in paths {
            guard let at = out.range(of: path) else { continue }
            out.replaceSubrange(at, with: token(for: path, scope: scope))
        }
        return out
    }

    /// The paths of the pictures in `text`, as a send writes them.
    static func paths(in text: String, scope: String) -> [String] {
        CommThumbs.numbers(in: text).compactMap { typed($0, scope: scope) }
    }

    /// A draft's words and pictures in another chat's field.
    static func moved(_ text: String, from old: String, to new: String) -> String {
        attached(expand(text, scope: old), paths: paths(in: text, scope: old), scope: new)
    }
}
