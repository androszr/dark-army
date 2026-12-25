import Foundation

/// One per mailbox per process: ordered sending, one reader, answers handed
/// out by name (`docs/phone-contract.md`, *The phone goes relay-first*).
///
/// **One reader is the invariant**: a pop is a removal, so two GETs on one
/// `to-phone` list destroy each other's answers — `BackgroundRefresh` builds
/// a second client over the very same mailbox, which is why the table is
/// `static`. A question no longer waits for another's *answer*: the POSTs go
/// one at a time (the numbers reach the mailbox in order) and whoever is
/// waiting shares the one GET.
///
/// **A GET is never cancelled because its asker left**: the mailbox goes on
/// popping for a caller that has gone, so a cancelled GET can take the next
/// answer and drop it. Only a network change and the background run's end
/// cancel one. **A press is never posted again here** — but for the one
/// resend the Mac itself asks for with `ctr_expected`, under the same token.
@MainActor
final class MailboxLine {
    private static var table: [String: MailboxLine] = [:]

    static func line(for mailbox: String) -> MailboxLine {
        if let line = table[mailbox] { return line }
        let line = MailboxLine()
        table[mailbox] = line
        return line
    }

    /// A test's clean process.
    static func resetAll() {
        for line in table.values { line.abandon() }
        table = [:]
    }

    /// When the last mailbox GET went out, or gone: a time, never a name or
    /// an address. Left behind by a killed app.
    static let killMarkKey = "awayMailboxGetAt"

    private final class Question {
        let order: Int
        let kind: String
        let body: [String: Any]
        let turn: QuestionTurn
        let channel: RelayChannel
        let timeout: TimeInterval
        /// Already asked down the live line: never sent a third time.
        let bothRoads: Bool
        var continuation: CheckedContinuation<RelayChannel.Answer, Never>?
        /// Every copy sent, by frame id, with its number.
        var ids: [String: Int] = [:]
        var ctr = 0
        var toSend = true
        var posted = false
        var done = false
        var reasks = 0
        /// A frame of this question was answered: none of it is loose.
        var answered = false
        /// Numbers of the copies the mailbox took that the Mac has not
        /// refused: while there is one, the question can still be answered.
        var live: Set<Int> = []
        var resent = false
        /// A kill mark was found: ask twice from the start.
        var twice = false
        var sends = 0
        var legs = LinkLegs()
        var limit: Task<Void, Never>?

        init(order: Int, kind: String, body: [String: Any], channel: RelayChannel,
             timeout: TimeInterval, bothRoads: Bool) {
            self.order = order
            self.kind = kind
            self.body = body
            self.turn = QuestionTurn.of(kind: kind, action: body["action"] as? String ?? "")
            self.channel = channel
            self.timeout = timeout
            self.bothRoads = bothRoads
        }
    }

    private var questions: [Question] = []
    private var asked = 0
    private var sending = false
    private var reading = false
    private var get: Task<(Data, URLResponse), Error>?
    /// The GET out was cancelled here, so its failure is not the network's.
    private var cancelledGet = false
    private var failures = 0
    private var lastRefusal = 0
    private var sealFailed = false
    /// A test's process death (`resetAll`): the reader writes nothing more.
    private var dead = false
    /// Numbers that went out and that no question will claim (abandoned or
    /// superseded): an unnamed refusal may be about any of them.
    private var loose: Set<Int> = []
    private var bodyArriving = false
    private var checkedKillMark = false
    /// The numbering both channels on this mailbox share.
    private var sendCtr = 0
    private var recvCtr = 0
    private(set) var lastAnswered: Date?

    /// The next number for `channel`, above everything this mailbox has used.
    func takeCounter(for channel: RelayChannel) -> Int {
        sendCtr = max(sendCtr, channel.sendCtr) + 1
        channel.took(sendCtr)
        return sendCtr
    }

    /// The Mac's `ctr_expected`: move forward.
    func fastForward(to expected: Int, for channel: RelayChannel) {
        sendCtr = max(sendCtr, expected - 1)
        channel.raise(to: sendCtr)
    }

    /// A frame opened on either road.
    func noteReceived(_ ctr: Int) { recvCtr = max(recvCtr, ctr) }
    var received: Int { recvCtr }
    func noteAnswered(_ at: Date) { lastAnswered = at }

    // MARK: - Asking

    func ask(kind: String, body: [String: Any], channel: RelayChannel,
             timeout: TimeInterval, bothRoads: Bool) async -> RelayChannel.Answer {
        if Task.isCancelled { return RelayChannel.Answer(failure: RelayChannel.Trouble.cutShort) }
        asked += 1
        let question = Question(order: asked, kind: kind, body: body, channel: channel,
                                timeout: timeout, bothRoads: bothRoads)
        if question.turn == .checkIn, !checkedKillMark {
            checkedKillMark = true
            let mark = channel.world.defaults.double(forKey: Self.killMarkKey)
            let age = channel.world.now().timeIntervalSince1970 - mark
            question.twice = mark > 0 && age >= 0 && age < AwayRules.killMarkWindow
        }
        return await withTaskCancellationHandler {
            await withCheckedContinuation { continuation in
                question.continuation = continuation
                questions.append(question)
                pump()
            }
        } onCancel: {
            Task { @MainActor [weak self] in
                self?.finish(question, RelayChannel.Answer(failure: RelayChannel.Trouble.cutShort))
            }
        }
    }

    /// `channel`'s session is over: its reads, notes and check-ins end, and
    /// so does the wait on anything it had posted. An unsent press stays.
    func leave(_ channel: RelayChannel) {
        for question in questions where question.channel === channel {
            if question.turn == .press && !question.posted { continue }
            finish(question, RelayChannel.Answer(failure: RelayChannel.Trouble.cutShort))
        }
    }

    /// The network moved: the GET out is on the old one. Reads are asked
    /// again; presses stay waiting.
    func networkChanged() {
        guard get != nil else { return }
        cancelledGet = true
        get?.cancel()
    }

    /// The background run's end: cancel the GET unless somebody else waits.
    func expire(_ channel: RelayChannel) {
        leave(channel)
        if questions.isEmpty { networkChanged() }
    }

    private func abandon() {
        dead = true
        for question in questions {
            finish(question, RelayChannel.Answer(failure: RelayChannel.Trouble.cutShort))
        }
        get?.cancel()
    }

    private func finish(_ question: Question, _ answer: RelayChannel.Answer) {
        guard !question.done else { return }
        question.done = true
        if question.ctr > 0, !question.answered { loose.insert(question.ctr) }
        question.limit?.cancel()
        questions.removeAll { $0 === question }
        let continuation = question.continuation
        question.continuation = nil
        continuation?.resume(returning: answer)
    }

    private func finishAll(_ failure: String, postedOnly: Bool) {
        for question in questions where !postedOnly || question.posted {
            finish(question, RelayChannel.Answer(failure: failure))
        }
    }

    // MARK: - Sending

    private func pump() {
        guard !sending else { return }
        let next = questions.filter { $0.toSend }.min {
            ($0.turn.rawValue, $0.order) < ($1.turn.rawValue, $1.order)
        }
        guard let next else { return }
        sending = true
        next.toSend = false
        Task {
            await post(next)
            sending = false
            pump()
        }
    }

    private func post(_ question: Question) async {
        guard !question.done else { return }
        let channel = question.channel
        // A copy still answerable: a further one that fails takes nothing
        // back, and the question waits on to its limit. A copy the Mac
        // refused answers nothing, so its re-send fails like a first send.
        let again = !question.live.isEmpty
        let earlier = question.ctr
        func lost(_ failure: String) {
            guard again else {
                finish(question, RelayChannel.Answer(failure: failure))
                return
            }
            loose.insert(question.ctr)
            question.ctr = earlier
        }
        let mailbox = RelayTransport.channelId(key: channel.key)
        guard !channel.pass.isEmpty else {
            finish(question, RelayChannel.Answer(failure: RelayChannel.Trouble.noPass))
            return
        }
        guard let url = RelayTransport.boxURL(base: channel.base, channel: mailbox,
                                              direction: "to-mac", wait: false) else {
            finish(question, RelayChannel.Answer(failure: "Bad relay address."))
            return
        }
        let started = channel.world.now()
        let frameId = UUID().uuidString
        question.ctr = takeCounter(for: channel)
        question.ids[frameId] = question.ctr
        guard let wire = RelayTransport.seal(
            key: channel.key, direction: .phoneToMac, ctr: question.ctr,
            kind: question.kind, body: question.body, frameId: frameId) else {
            finish(question, RelayChannel.Answer(failure: "Could not seal the request."))
            return
        }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("text/plain", forHTTPHeaderField: "Content-Type")
        request.httpBody = Data(wire.utf8)
        request.timeoutInterval = 10
        request.setValue(RelayPass.header(pass: channel.pass, lane: "box", verb: "POST",
                                          channel: mailbox, target: "to-mac"),
                         forHTTPHeaderField: RelayPass.headerName)
        do {
            let (body, response) = try await channel.world.mailbox(request, {})
            let code = (response as? HTTPURLResponse)?.statusCode ?? 0
            guard code == 200 else {
                lost(RelayChannel.Trouble.forPassRefusal(code: code, body: body)
                     ?? RelayChannel.Trouble.forStatus(code))
                return
            }
        } catch {
            lost(RelayChannel.Trouble.words(for: error))
            return
        }
        guard !question.done else { return }
        // The copy before this one may still be refused.
        if again, earlier > 0, earlier != question.ctr { loose.insert(earlier) }
        question.posted = true
        // Zero: refused by name before this POST returned.
        if question.ctr > 0 { question.live.insert(question.ctr) }
        question.sends += 1
        if question.legs.sentAt == nil {
            question.legs = LinkLegs(sentAt: started)
            question.legs.postSeconds = channel.world.now().timeIntervalSince(started)
            startLimit(question)
        }
        if question.turn == .checkIn { channel.tookFrame() }
        if question.twice && question.sends == 1 { question.toSend = true }
        startReader()
    }

    /// The limit runs from the moment the mailbox took the frame, and never
    /// cuts an answer that has begun to arrive before `bodyLimit`.
    private func startLimit(_ question: Question) {
        let world = question.channel.world
        let started = world.now()
        question.limit = Task { [weak self] in
            try? await world.sleep(question.timeout)
            while !Task.isCancelled, self?.bodyArriving == true,
                  world.now().timeIntervalSince(started) < AwayRules.bodyLimit {
                try? await world.sleep(0.5)
            }
            guard !Task.isCancelled, let self else { return }
            let failure = self.sealFailed ? "An envelope failed verification."
                : self.lastRefusal == 0 ? RelayChannel.Trouble.macSilent
                : RelayChannel.Trouble.forStatus(self.lastRefusal)
            self.finish(question, RelayChannel.Answer(failure: failure))
        }
    }

    // MARK: - Reading

    private func startReader() {
        guard !reading else { return }
        reading = true
        sealFailed = false
        lastRefusal = 0
        failures = 0
        Task {
            await read()
            reading = false
        }
    }

    private func read() async {
        while let asker = questions.first(where: { $0.posted })?.channel {
            let world = asker.world
            let mailbox = RelayTransport.channelId(key: asker.key)
            guard let url = RelayTransport.boxURL(base: asker.base, channel: mailbox,
                                                  direction: "to-phone", wait: true) else {
                finishAll("Bad relay address.", postedOnly: false)
                return
            }
            var request = URLRequest(url: url)
            request.timeoutInterval = 30
            request.setValue(RelayPass.header(pass: asker.pass, lane: "box", verb: "GET",
                                              channel: mailbox, target: "to-phone"),
                             forHTTPHeaderField: RelayPass.headerName)
            world.defaults.set(world.now().timeIntervalSince1970, forKey: Self.killMarkKey)
            cancelledGet = false
            let out = Task { try await world.mailbox(request) { [weak self] in
                self?.bodyArriving = true
            } }
            get = out
            let result = await out.result
            // A dead process leaves its kill mark behind.
            if dead { return }
            get = nil
            bodyArriving = false
            world.defaults.removeObject(forKey: Self.killMarkKey)
            switch result {
            case .success(let (body, response)):
                failures = 0
                let code = (response as? HTTPURLResponse)?.statusCode ?? 0
                await handle(code: code, body: body, key: asker.key, world: world)
            case .failure:
                if cancelledGet {
                    reaskReads()
                    continue
                }
                failures += 1
                if failures >= 3 {
                    finishAll(RelayChannel.Trouble.noConnection, postedOnly: false)
                    return
                }
                reaskReads()
                if failures == 2 { try? await world.sleep(1) }
            }
        }
    }

    /// A cut GET can have taken one answer: a waiting read is asked again,
    /// twice at most. A press is left to its limit and its receipt.
    private func reaskReads() {
        for question in questions
        where question.posted && (question.turn == .read || question.turn == .checkIn)
            && question.reasks < 2 {
            question.reasks += 1
            question.toSend = true
        }
        pump()
    }

    private func handle(code: Int, body: Data, key: Data, world: LinkWorld) async {
        // A pass refusal does not heal inside a request: say why at once.
        if let refusal = RelayChannel.Trouble.forPassRefusal(code: code, body: body) {
            finishAll(refusal, postedOnly: true)
            return
        }
        guard code == 200, !body.isEmpty else {
            if code != 200, code != 204 { lastRefusal = code }
            // A refusing relay answers instantly; a 204 is the mailbox's own
            // hold running out, and the next is asked for at once.
            if code != 204 { try? await world.sleep(1) }
            return
        }
        guard let text = String(data: body, encoding: .utf8) else {
            sealFailed = true
            return
        }
        let floor = max(recvCtr, questions.map { $0.channel.recvCtr }.max() ?? 0)
        let (frame, refusal) = RelayTransport.open(
            key: key, direction: .macToPhone,
            wire: text.trimmingCharacters(in: .whitespacesAndNewlines),
            lastCtr: floor)
        guard let frame else {
            if refusal == "seal" { sealFailed = true }
            return
        }
        let ctr = frame["ctr"] as? Int ?? floor
        noteReceived(ctr)
        lastAnswered = world.now()
        for channel in questions.map(\.channel) { channel.noteReceived(ctr) }
        let payload = frame["body"] as? [String: Any] ?? [:]
        let kind = frame["kind"] as? String ?? ""
        let re = payload["re"] as? String ?? ""
        if kind == "err" {
            let expected = payload["ctr_expected"] as? Int
            if re.isEmpty {
                unnamedRefusal(expected: expected, payload: payload)
            } else if let question = questions.first(where: { $0.ids[re] != nil }) {
                question.answered = expected == nil
                if let expected, !question.resent {
                    fastForward(to: expected, for: question.channel)
                    question.resent = true
                    // Named, so that copy is spent.
                    question.live.remove(question.ids[re] ?? 0)
                    question.ctr = 0
                    question.toSend = true
                    pump()
                } else {
                    refuse(question, payload)
                }
            }
        } else if kind == "reply",
                  let question = questions.first(where: { $0.ids[re] != nil }) {
            // The Mac takes numbers in order: nothing older is still unread.
            loose = loose.filter { $0 > question.ids[re] ?? 0 }
            question.answered = true
            let answer = RelayChannel.reply(payload, legs: question.legs, now: world.now())
            question.channel.report(kind: question.kind, answer: answer)
            finish(question, answer)
        }
        // A reply nobody waits for is dropped.
    }

    /// A counter refusal carries an empty `re`: the oldest waiting read or
    /// check-in below the Mac's number is sent again once. **A press is sent
    /// again only when nothing else could be the refused one** — it may be
    /// accepted and still running; otherwise its limit and receipt have it.
    private func unnamedRefusal(expected: Int?, payload: [String: Any]) {
        guard let expected else {
            let posted = questions.filter(\.posted)
            if posted.count == 1, posted[0].turn != .press { refuse(posted[0], payload) }
            return
        }
        sendCtr = max(sendCtr, expected - 1)
        let below = questions.filter { $0.ctr > 0 && $0.ctr < expected }
        let sole = below.count == 1 && !loose.contains { $0 < expected }
        let candidates = below.filter {
            $0.posted && !$0.bothRoads && ($0.turn != .press || sole)
        }
        guard let oldest = candidates.min(by: { $0.ctr < $1.ctr }) else { return }
        oldest.channel.raise(to: sendCtr)
        if oldest.resent {
            refuse(oldest, payload)
        } else {
            oldest.resent = true
            oldest.live.remove(oldest.ctr)
            oldest.toSend = true
            pump()
        }
    }

    private func refuse(_ question: Question, _ payload: [String: Any]) {
        question.answered = true
        let answer = RelayChannel.refusal(payload, legs: question.legs,
                                          now: question.channel.world.now())
        question.channel.report(kind: question.kind, answer: answer)
        finish(question, answer)
    }
}
