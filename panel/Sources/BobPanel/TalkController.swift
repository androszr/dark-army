import AppKit
import SwiftUI

/// One reading of Lead Agents off `/api/state`: the section, the bucket
/// its row sits in (`""` when the row is not on the snapshot) and whether it
/// is on the snapshot at all.
struct TalkMissionReading {
    var mission: MissionSection
    var rowState: String
    var rowSeen: Bool
    /// One tab's own session and status: the Chief Agent's (`fetchChief()`)
    /// or a lead's (`fetchMission(tab:)`); nil for the main Lead Agents.
    var chiefSession: String? = nil
    var chiefStatus: String? = nil
    /// The questions his row waits on (`questionList`), for a spoken pick.
    var questions: [AgentQuestion] = []

    /// The session a line is typed into: the Chief Agent's when read as him.
    var sessionId: String { chiefSession ?? mission.sessionId }

    /// The one status word, `CommRules.status` over the same two fields the
    /// chat reads, so the pill and the chat cannot disagree.
    var status: String {
        if let chiefStatus { return chiefStatus }
        return CommRules.status(available: mission.available, alive: mission.alive,
                                exited: mission.exited, sessionId: mission.sessionId,
                                rowState: rowState)
    }
}

/// What the talk flow needs from the daemon. `DaemonClient` conforms, so every
/// write rides `X-Bob-Token` through the client's own `post` / `request(_:)`.
@MainActor
protocol TalkTransport: AnyObject {
    func fetchMission() async -> TalkMissionReading?
    /// The same for one of Lead Agents' tabs, "" for the main one.
    func fetchMission(tab: String) async -> TalkMissionReading?
    func missionOpen() async -> ActionResult
    /// The Chief Agent's tab and row, decoded and never applied.
    func fetchChief() async -> TalkMissionReading?
    func chiefOpen() async -> ActionResult
    func answerQuestion(_ session: String, questionId: String, index: Int) async -> ActionResult
    /// Answer his open pick-one question in the person's own words: the daemon
    /// types them into the dialog's free-text row (`other_text`).
    func answerQuestionInOwnWords(_ session: String, questionId: String, text: String) async -> ActionResult
    func terminalInput(session: String, text: String) async -> ActionResult
    func conversationPage(session: String, since: Int, key: String) async -> CommChatPage?
}

extension TalkTransport {
    /// A transport that cannot answer in own words refuses in words, so an
    /// older fake still compiles and nothing is typed.
    func answerQuestionInOwnWords(_ session: String, questionId: String, text: String) async -> ActionResult {
        ActionResult(ok: false, detail: "This transport cannot answer in your own words.")
    }

    func fetchMission(tab: String) async -> TalkMissionReading? { await fetchMission() }
}

/// The pill and the bubble, as the controller sees them.
@MainActor
protocol TalkWindowsDriving: AnyObject {
    var onDismiss: (() -> Void)? { get set }
    var onOpenComm: (() -> Void)? { get set }
    /// The refused pill's button: try the same words again.
    var onStart: (() -> Void)? { get set }
    func update(_ state: TalkViewState, anchor: CGRect?)
    func close()
}

/// Everything the pill and the bubble draw.
struct TalkViewState: Equatable {
    var phase: TalkRules.Phase = .idle
    /// The live words while listening.
    var words = ""
    /// A refusal, or the bubble's one-liner for `asking` and the timeout.
    var message = ""
    var bubble: TalkRules.Bubble?
    /// Whom the hold talks to; the windows draw his name.
    var target: TalkRules.Target = .lead
    /// The refused pill carries its button: the opening was refused or ran
    /// out of time and `words` still holds the line.
    var offersStart = false
}

/// Drives `TalkRules` over a transport and a listener: hold → words → one
/// line into the Chief Agent's chat (or Lead Agents') → its answer in a
/// bubble.
///
/// All state is main-actor. A new press, `closeWindows()` and every terminal
/// phase end the old hold through `generation`: a stale flow notices after its
/// next await and leaves without touching anything. The polls are bounded
/// (`startWaitSeconds`, `replyWaitSeconds`) and never `apply` a snapshot —
/// the talk windows are not the panel and must not join `publishSeen()`.
@MainActor
final class TalkController: ObservableObject {
    static let shared = TalkController()

    /// Whether a hold may start the Chief Agent: false until a person has
    /// once opened him (`FirstVisitGate`; `main.swift` sets it).
    var mayStartChief: () -> Bool = { true }

    @Published private(set) var state = TalkViewState()

    private var transport: TalkTransport?
    private var listener: TalkListening?
    private var windows: TalkWindowsDriving?
    private let track: (String, [String: Any]) -> Void
    private let sleep: (TimeInterval) async -> Void

    private var generation = 0
    private var flowTask: Task<Void, Never>?
    private var anchor: CGRect?
    private var opened = false
    private var tracked = false
    private var lastCombo: TalkShortcut.Combo?
    /// Lead Agents until a context push says otherwise (`talk_to_chief`).
    private(set) var target: TalkRules.Target = .lead
    private var picked = false

    init(transport: TalkTransport? = nil,
         listener: TalkListening? = nil,
         windows: TalkWindowsDriving? = nil,
         track: ((String, [String: Any]) -> Void)? = nil,
         sleep: @escaping (TimeInterval) async -> Void = { seconds in
             try? await Task.sleep(nanoseconds: UInt64(max(0, seconds) * 1e9))
         }) {
        self.transport = transport
        self.listener = listener
        self.windows = windows
        self.track = track ?? { PanelAnalytics.track($0, $1) }
        self.sleep = sleep
        wireWindows()
    }

    /// The process's real parts, once, at launch.
    func attach(client: DaemonClient) {
        guard transport == nil else { return }
        transport = client
        listener = TalkEngine()
        windows = TalkWindows(client: client)
        wireWindows()
        TalkHotKey.shared.onPress = { [weak self] in self?.pressed() }
        TalkHotKey.shared.onRelease = { [weak self] in self?.released() }
        TalkHotKey.shared.onEscape = { [weak self] in self?.dismiss() }
    }

    private func wireWindows() {
        windows?.onDismiss = { [weak self] in self?.dismiss() }
        windows?.onOpenComm = { [weak self] in self?.openComm() }
        windows?.onStart = { [weak self] in self?.startAgain() }
    }

    // MARK: Settings

    /// A context push: register or drop the global key, and keep the anchor.
    func apply(settings: DaemonClient.Settings, anchor: CGRect?) {
        if let anchor { self.anchor = anchor }
        target = settings.talkToChief ? .chief : .lead
        guard transport != nil else { return }
        if settings.talkEnabled {
            if lastCombo != settings.talkShortcut || TalkHotKey.shared.registeredCombo == nil {
                TalkHotKey.shared.register(combo: settings.talkShortcut)
                lastCombo = settings.talkShortcut
            }
        } else if lastCombo != nil {
            TalkHotKey.shared.unregister()
            lastCombo = nil
            closeWindows()
        }
    }

    // MARK: The hold

    /// The key went down. A press while listening is autorepeat: a no-op.
    func pressed() {
        guard state.phase != .listening else { return }
        guard let listener else { return }
        if TalkMic.chatBusy {
            // One microphone: the chat's mic is listening.
            endCurrent()
            generation += 1
            state = TalkViewState(phase: .refused, message: "The microphone is in use in the chat.",
                                  bubble: nil, target: target)
            publish()
            return
        }
        endCurrent()
        generation += 1
        let mine = generation
        opened = false
        tracked = false
        picked = false
        state = TalkViewState(phase: TalkRules.next(state.phase, .pressed))
        state.target = target
        publish()
        listener.start(
            onText: { [weak self] words in
                guard let self, self.generation == mine,
                      self.state.phase == .listening else { return }
                self.state.words = words
                self.publish()
            },
            onFailure: { [weak self] refusal in
                guard let self, self.generation == mine else { return }
                self.finishRefused(refusal.message, tracking: true)
            },
            onCap: { [weak self] in
                guard let self, self.generation == mine else { return }
                self.capped()
            })
    }

    /// The listening cap ran out with no release: a lost key-up must never
    /// send a minute of audio. Stop the engine and end the hold refused —
    /// no open, no typing.
    func capped() {
        guard state.phase == .listening else { return }
        listener?.cancel()
        finishRefused(TalkRules.heldTooLongLine, tracking: true)
    }

    /// The key came up.
    func released() {
        guard state.phase == .listening, flowTask == nil else { return }
        flowTask = Task { @MainActor [weak self] in await self?.release() }
    }

    /// The whole flow after the key comes up, to a terminal phase. `async`
    /// so a test can await it; the key's handler spawns it through
    /// `released()`.
    func release() async {
        guard state.phase == .listening, let listener, let transport else { return }
        let mine = generation
        let heard = await listener.finish()
        guard alive(mine), state.phase == .listening else { return }

        let line = CommRules.line(from: heard)
        state.phase = TalkRules.next(.listening, .released(heard: !line.isEmpty))
        if line.isEmpty {
            state.words = ""
            finishTerminal(outcome: "empty")
            return
        }
        if CommRules.isOverCap(heard) {
            finishRefused(CommRules.overCapLine(length: CommRules.length(of: heard)),
                          tracking: true)
            return
        }
        state.words = line
        publish()

        await decideAndSend(line, mine: mine, transport: transport)
    }

    /// The refused pill's button: the same words, from the decision on, so
    /// the target is read again, opened at most once and written to once.
    /// Answers the run it started, nil when there is nothing to try (a second
    /// press while it runs does nothing). A new hold, × or `closeWindows()`
    /// ends it as they end a hold.
    @discardableResult
    func startAgain() -> Task<Void, Never>? {
        guard state.phase == .refused, state.offersStart, let transport else { return nil }
        let line = state.words
        let whom = state.target
        endCurrent()
        generation += 1
        let mine = generation
        opened = false
        tracked = false
        picked = false
        state = TalkViewState(phase: .sending, words: line, target: whom)
        publish()
        let run = Task { @MainActor [weak self] () -> Void in
            await self?.decideAndSend(line, mine: mine, transport: transport)
        }
        flowTask = run
        return run
    }

    private func decideAndSend(_ line: String, mine: Int, transport: TalkTransport) async {
        // Decide: read the target once, then send, open or wait.
        guard let first = await read(transport) else {
            if alive(mine) { finishRefused("Dark Army did not answer.", tracking: true) }
            return
        }
        guard alive(mine) else { return }
        var reading = first
        let decision = TalkRules.decision(status: first.status, rowSeen: first.rowSeen,
                                          alreadyOpened: opened)
        state.phase = TalkRules.next(state.phase, .decided(decision))
        publish()

        switch decision {
        case .unavailable:
            finishRefused(state.target == .chief ? TalkRules.chiefUnavailableLine
                                           : TalkRules.unavailableLine, tracking: true)
            return
        case .send:
            break
        case .open, .wait:
            if decision == .open, state.target == .chief, !mayStartChief() {
                state.phase = TalkRules.next(state.phase, .openRefused)
                finishRefused(FirstVisit.talkRefusal, tracking: true)
                return
            }
            if decision == .open {
                // One missionOpen() for this hold, never a second.
                opened = true
                let result = state.target == .chief ? await transport.chiefOpen()
                                              : await transport.missionOpen()
                guard alive(mine) else { return }
                if !result.ok {
                    state.phase = TalkRules.next(state.phase, .openRefused)
                    finishRefused(result.detail.isEmpty
                                      ? (state.target == .chief ? "The Chief Agent did not open." : "Lead Agents did not open.")
                                      : result.detail,
                                  tracking: true,
                                  offersStart: TalkRules.offersStart(after: .openRefused, words: line))
                    return
                }
            }
            guard let ready = await waitForStart(mine, transport: transport) else { return }
            reading = ready
        }
        guard alive(mine) else { return }
        await send(line, reading: reading, mine: mine, transport: transport)
    }

    /// Poll `/api/state` every `statePoll` until a line may be typed, or the
    /// wait runs out. Nil when the hold ended here.
    private func waitForStart(_ mine: Int, transport: TalkTransport) async -> TalkMissionReading? {
        var waited: TimeInterval = 0
        while waited < TalkRules.startWaitSeconds {
            await sleep(TalkRules.statePoll)
            guard alive(mine) else { return nil }
            waited += TalkRules.statePoll
            if let r = await read(transport) {
                guard alive(mine) else { return nil }
                if TalkRules.readyToSend(status: r.status, rowSeen: r.rowSeen) { return r }
            }
        }
        guard alive(mine) else { return nil }
        state.phase = TalkRules.next(state.phase, .startTimedOut)
        finishRefused(TalkRules.startTimeoutLine(state.target), tracking: true,
                      offersStart: TalkRules.offersStart(after: .startTimedOut, words: state.words))
        return nil
    }

    private func send(_ line: String, reading: TalkMissionReading, mine: Int,
                      transport: TalkTransport) async {
        let session = reading.sessionId
        // A spoken line while his question is open picks an option, or answers
        // it in the person's own words; it is never typed as a message
        // (`TERMINAL_QUESTION_REFUSAL`). An ask voice cannot answer is refused.
        if state.target == .chief, let open = ChiefTalkPick.openQuestion(reading.questions) {
            guard let index = CommChat.spokenPick(words: line, options: open.options),
                  index >= 0, index < open.options.count else {
                guard ChiefTalkPick.ownWordsQuestion(reading.questions) != nil else {
                    state.phase = .refused
                    finishRefused(TalkRules.askingLine(.chief), tracking: true)
                    return
                }
                guard let page = await transport.conversationPage(session: session, since: 0, key: ""),
                      alive(mine) else {
                    if alive(mine) { finishRefused("Dark Army did not answer.", tracking: true) }
                    return
                }
                AskPresses.shared.drop(session: session)
                let result = await transport.answerQuestionInOwnWords(session, questionId: open.id, text: line)
                guard alive(mine) else { return }
                if !result.ok {
                    state.phase = TalkRules.next(state.phase, .sendRefused)
                    finishRefused(result.detail.isEmpty ? "The Chief Agent did not take it." : result.detail,
                                  tracking: true)
                    return
                }
                picked = true
                state.phase = TalkRules.next(state.phase, .sent)
                state.message = CommChat.ownWordsSentLine
                publish()
                trackOnce(outcome: "other")
                await awaitAnswer(session: session, baseline: page.end, mine: mine, transport: transport)
                return
            }
            guard let page = await transport.conversationPage(session: session, since: 0, key: ""),
                  alive(mine) else {
                if alive(mine) { finishRefused("Dark Army did not answer.", tracking: true) }
                return
            }
            AskPresses.shared.drop(session: session)
            let result = await transport.answerQuestion(session, questionId: open.id, index: index)
            guard alive(mine) else { return }
            if !result.ok {
                state.phase = TalkRules.next(state.phase, .sendRefused)
                finishRefused(result.detail.isEmpty ? "The Chief Agent did not take it." : result.detail,
                              tracking: true)
                return
            }
            picked = true
            state.phase = TalkRules.next(state.phase, .sent)
            publish()
            trackOnce(outcome: "picked")
            await awaitAnswer(session: session, baseline: page.end, mine: mine, transport: transport)
            return
        }
        // The baseline: only turns at or above it are this hold's.
        guard let page = await transport.conversationPage(session: session, since: 0, key: ""),
              alive(mine) else {
            if alive(mine) { finishRefused("Dark Army did not answer.", tracking: true) }
            return
        }
        let baseline = page.end
        let result = await transport.terminalInput(session: session, text: line)
        guard alive(mine) else { return }
        if !result.ok {
            state.phase = TalkRules.next(state.phase, .sendRefused)
            finishRefused(result.detail.isEmpty
                              ? (state.target == .chief ? "The Chief Agent did not take it." : "Lead Agents did not take it.")
                              : result.detail,
                          tracking: true)
            return
        }
        state.phase = TalkRules.next(state.phase, .sent)
        publish()
        trackOnce(outcome: "sent")
        await awaitAnswer(session: session, baseline: baseline, mine: mine, transport: transport)
    }

    /// Phase `waiting`: the journal every `conversationPoll`, the row's
    /// bucket every `statePoll`, up to `replyWaitSeconds`.
    private func awaitAnswer(session: String, baseline: Int, mine: Int,
                             transport: TalkTransport) async {
        var elapsed: TimeInterval = 0
        var tick = 0
        var bucket = ""
        let every = max(1, Int((TalkRules.statePoll / TalkRules.conversationPoll).rounded()))
        var reply = ""
        while elapsed < TalkRules.replyWaitSeconds {
            await sleep(TalkRules.conversationPoll)
            guard alive(mine) else { return }
            elapsed += TalkRules.conversationPoll
            if tick % every == 0, let r = await read(transport) {
                guard alive(mine) else { return }
                bucket = r.rowState
            }
            tick += 1
            var userSeen = false
            if let page = await transport.conversationPage(session: session,
                                                           since: baseline, key: "") {
                guard alive(mine) else { return }
                if picked {
                    // A pick types no user turn: his words after the baseline are the reply.
                    reply = page.turns.filter { $0.seq >= baseline && $0.kind == "agent" }
                        .map { $0.text.trimmingCharacters(in: .whitespacesAndNewlines) }
                        .filter { !$0.isEmpty }.joined(separator: "\n\n")
                    userSeen = true
                } else {
                    reply = TalkRules.replyText(turns: page.turns, baseline: baseline)
                    userSeen = TalkRules.userTurnSeen(turns: page.turns, baseline: baseline)
                }
            }
            let phase = TalkRules.next(.waiting, .answer(bucket: bucket,
                                                         hasReply: !reply.isEmpty,
                                                         userSeen: userSeen))
            if phase == .reply {
                showBubble(phase: .reply, reply: reply)
                return
            }
            if phase == .asking {
                state.phase = .asking
                state.message = TalkRules.askingLine(state.target)
                state.bubble = TalkRules.Bubble(text: TalkRules.askingLine(state.target), truncated: false)
                publish()
                return
            }
        }
        guard alive(mine) else { return }
        state.phase = TalkRules.next(.waiting, .answerTimedOut)
        if reply.isEmpty {
            state.message = TalkRules.stillWorkingLine
            state.bubble = TalkRules.Bubble(text: TalkRules.stillWorkingLine, truncated: false)
            publish()
        } else {
            showBubble(phase: .reply, reply: reply)
        }
    }

    private func showBubble(phase: TalkRules.Phase, reply: String) {
        state.phase = phase
        state.message = ""
        state.bubble = TalkRules.bubble(reply: CommChat.plainText(reply),
                                        maxLines: 4, maxChars: 320)
        publish()
    }

    // MARK: Ends

    private func finishTerminal(outcome: String) {
        trackOnce(outcome: outcome)
        publish()
    }

    private func finishRefused(_ message: String, tracking: Bool, offersStart: Bool = false) {
        state.phase = .refused
        state.offersStart = offersStart
        state.message = message
        state.bubble = nil
        if tracking { trackOnce(outcome: "refused") }
        publish()
    }

    /// `talk_used` fires once per hold: the outcome and whether Lead
    /// Agents had to be started. Never the words.
    private func trackOnce(outcome: String) {
        guard !tracked else { return }
        tracked = true
        track("talk_used", ["outcome": outcome, "opened": opened,
                            "target": state.target == .chief ? "chief" : "lead"])
    }

    /// The bubble's × / Escape / reading timer, or the pill's hold running
    /// out. The window is the last thing to go.
    func dismiss() {
        endCurrent()
        generation += 1
        state = TalkViewState()
        windows?.close()
    }

    /// The bubble's button: show the window on Lead Agents' chat
    /// and put the bubble away.
    func openComm() {
        NotificationCenter.default.post(name: .panelOpenComm,
                                        object: state.target == .chief ? "chief" : nil)
        dismiss()
    }

    /// The panel's `hide()` and every exit path: stop the engine, the polls
    /// and both windows. Safe to call at any time and any number of times.
    func closeWindows() {
        // The chat's own hold ends with the window too.
        TalkMic.cancelHold?()
        dismiss()
    }

    /// One reading of whoever this hold talks to.
    private func read(_ transport: TalkTransport) async -> TalkMissionReading? {
        state.target == .chief ? await transport.fetchChief() : await transport.fetchMission()
    }

    private func endCurrent() {
        flowTask?.cancel()
        flowTask = nil
        listener?.cancel()
    }

    private func alive(_ mine: Int) -> Bool {
        generation == mine && !Task.isCancelled
    }

    private func publish() {
        windows?.update(state, anchor: anchor)
    }
}

// MARK: - The real transport

extension DaemonClient: TalkTransport {
    /// `GET /api/state` decoded through `prepareFrame` and **never applied**:
    /// the talk windows are not the panel, and applying would publish to
    /// views nobody sees and fight the stream's carry state.
    func fetchMission() async -> TalkMissionReading? { await fetchMission(tab: "") }

    func fetchMission(tab id: String) async -> TalkMissionReading? {
        var req = request("/api/state")
        req.timeoutInterval = 8
        guard let (data, response) = try? await URLSession.shared.data(for: req),
              (response as? HTTPURLResponse)?.statusCode == 200,
              let text = String(data: data, encoding: .utf8),
              let prepared = await Self.prepareFrame(text, lastApplied: "", via: "talk")
        else { return nil }
        let mission = prepared.snapshot.mission
        guard !id.isEmpty else {
            let row = prepared.snapshot.agents.row(session: mission.sessionId)
            return TalkMissionReading(mission: mission, rowState: row?.1 ?? "",
                                      rowSeen: row != nil)
        }
        let tab = mission.tabs.first { $0.id == id }
        let sid = tab?.sessionId ?? ""
        let row = prepared.snapshot.agents.row(session: sid)
        let status = CommRules.status(available: mission.available, alive: tab?.alive ?? false,
                                      exited: false, sessionId: sid, rowState: row?.1 ?? "")
        return TalkMissionReading(mission: mission, rowState: row?.1 ?? "", rowSeen: row != nil,
                                  chiefSession: sid, chiefStatus: status)
    }

    /// The same read, for the Chief Agent's tab (`ProjectRailRules.chiefTab`)
    /// and his row's open questions. Decoded, never applied.
    func fetchChief() async -> TalkMissionReading? {
        var req = request("/api/state")
        req.timeoutInterval = 8
        guard let (data, response) = try? await URLSession.shared.data(for: req),
              (response as? HTTPURLResponse)?.statusCode == 200,
              let text = String(data: data, encoding: .utf8),
              let prepared = await Self.prepareFrame(text, lastApplied: "", via: "talk")
        else { return nil }
        let mission = prepared.snapshot.mission
        let tab = ProjectRailRules.chiefTab(in: mission)
        let sid = tab?.sessionId ?? ""
        let row = prepared.snapshot.agents.row(session: sid)
        let status = CommRules.status(available: mission.available, alive: tab?.alive ?? false,
                                      exited: false, sessionId: sid, rowState: row?.1 ?? "")
        return TalkMissionReading(mission: mission, rowState: row?.1 ?? "", rowSeen: row != nil,
                                  chiefSession: sid, chiefStatus: status,
                                  questions: row?.0.questionList ?? [])
    }
}

/// Which of his questions a spoken line may pick: one pick-one question with
/// options. A multi-question or multi-select ask is never answered by voice.
enum ChiefTalkPick {
    static func openQuestion(_ questions: [AgentQuestion]) -> AgentQuestion? {
        let open = questions.filter { !$0.text.isEmpty || !$0.options.isEmpty }
        guard !open.isEmpty else { return nil }
        guard open.count == 1, !open[0].multiSelect, !open[0].options.isEmpty else {
            // An open ask that voice cannot pick: still an open ask.
            return AgentQuestion.unpickable
        }
        return open[0]
    }
}

extension ChiefTalkPick {
    /// The open question a line that matches none of its options answers in
    /// the person's own words (`CommChat.answersInOwnWords`), or nil.
    static func ownWordsQuestion(_ questions: [AgentQuestion]) -> AgentQuestion? {
        let open = questions.filter { !$0.text.isEmpty || !$0.options.isEmpty }
        guard let first = open.first,
              CommChat.answersInOwnWords(questionCount: open.count, multiSelect: first.multiSelect,
                                         optionCount: first.options.count) else { return nil }
        return first
    }
}

extension AgentQuestion {
    /// A stand-in for an ask voice cannot answer: no options, so a pick never matches.
    static var unpickable: AgentQuestion { AgentQuestion() }
}
