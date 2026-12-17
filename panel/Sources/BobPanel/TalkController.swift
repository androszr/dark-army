import AppKit
import SwiftUI

/// One reading of Mission Control off `/api/state`: the section, the bucket
/// its row sits in (`""` when the row is not on the snapshot) and whether it
/// is on the snapshot at all.
struct TalkMissionReading {
    var mission: MissionSection
    var rowState: String
    var rowSeen: Bool

    /// The one status word, `CommRules.status` over the same two fields the
    /// chat reads, so the pill and the chat cannot disagree.
    var status: String {
        CommRules.status(available: mission.available, alive: mission.alive,
                         exited: mission.exited, sessionId: mission.sessionId,
                         rowState: rowState)
    }
}

/// What the talk flow needs from the daemon. `DaemonClient` conforms, so every
/// write rides `X-Bob-Token` through the client's own `post` / `request(_:)`.
@MainActor
protocol TalkTransport: AnyObject {
    func fetchMission() async -> TalkMissionReading?
    func missionOpen() async -> ActionResult
    func terminalInput(session: String, text: String) async -> ActionResult
    func conversationPage(session: String, since: Int, key: String) async -> CommChatPage?
}

/// The pill and the bubble, as the controller sees them.
@MainActor
protocol TalkWindowsDriving: AnyObject {
    var onDismiss: (() -> Void)? { get set }
    var onOpenComm: (() -> Void)? { get set }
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
}

/// Drives `TalkRules` over a transport and a listener: hold → words → one
/// line into Mission Control's chat → its answer in a bubble.
///
/// All state is main-actor. A new press, `closeWindows()` and every terminal
/// phase end the old hold through `generation`: a stale flow notices after its
/// next await and leaves without touching anything. The polls are bounded
/// (`startWaitSeconds`, `replyWaitSeconds`) and never `apply` a snapshot —
/// the talk windows are not the panel and must not join `publishSeen()`.
@MainActor
final class TalkController: ObservableObject {
    static let shared = TalkController()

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
    private var enabled = false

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
        windows = TalkWindows()
        wireWindows()
        TalkHotKey.shared.onPress = { [weak self] in self?.pressed() }
        TalkHotKey.shared.onRelease = { [weak self] in self?.released() }
        TalkHotKey.shared.onEscape = { [weak self] in self?.dismiss() }
    }

    private func wireWindows() {
        windows?.onDismiss = { [weak self] in self?.dismiss() }
        windows?.onOpenComm = { [weak self] in self?.openComm() }
    }

    // MARK: Settings

    /// A context push: register or drop the global key, and keep the anchor.
    func apply(settings: DaemonClient.Settings, anchor: CGRect?) {
        if let anchor { self.anchor = anchor }
        guard transport != nil else { return }
        enabled = settings.talkEnabled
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
        endCurrent()
        generation += 1
        let mine = generation
        opened = false
        tracked = false
        state = TalkViewState(phase: TalkRules.next(state.phase, .pressed))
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

        // Decide: read Mission Control once, then send, open or wait.
        guard let first = await transport.fetchMission() else {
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
            finishRefused(TalkRules.unavailableLine, tracking: true)
            return
        case .send:
            break
        case .open, .wait:
            if decision == .open {
                // One missionOpen() for this hold, never a second.
                opened = true
                let result = await transport.missionOpen()
                guard alive(mine) else { return }
                if !result.ok {
                    state.phase = TalkRules.next(state.phase, .openRefused)
                    finishRefused(result.detail.isEmpty ? "Mission Control did not open." : result.detail,
                                  tracking: true)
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
            if let r = await transport.fetchMission() {
                guard alive(mine) else { return nil }
                if TalkRules.readyToSend(status: r.status, rowSeen: r.rowSeen) { return r }
            }
        }
        guard alive(mine) else { return nil }
        state.phase = TalkRules.next(state.phase, .startTimedOut)
        finishRefused(TalkRules.startTimeoutLine, tracking: true)
        return nil
    }

    private func send(_ line: String, reading: TalkMissionReading, mine: Int,
                      transport: TalkTransport) async {
        let session = reading.mission.sessionId
        // The baseline: only turns at or above it are this hold's.
        guard let page = await transport.conversationPage(session: session, since: 0, key: ""),
              alive(mine) else {
            if alive(mine) { finishRefused("Dark Army did not answer.", tracking: true) }
            return
        }
        let baseline = page.nextSeq
        let result = await transport.terminalInput(session: session, text: line)
        guard alive(mine) else { return }
        if !result.ok {
            state.phase = TalkRules.next(state.phase, .sendRefused)
            finishRefused(result.detail.isEmpty ? "Mission Control did not take it." : result.detail,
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
            if tick % every == 0, let r = await transport.fetchMission() {
                guard alive(mine) else { return }
                bucket = r.rowState
            }
            tick += 1
            var userSeen = false
            if let page = await transport.conversationPage(session: session,
                                                           since: baseline, key: "") {
                guard alive(mine) else { return }
                reply = TalkRules.replyText(turns: page.turns, baseline: baseline)
                userSeen = TalkRules.userTurnSeen(turns: page.turns, baseline: baseline)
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
                state.message = TalkRules.askingLine
                state.bubble = TalkRules.Bubble(text: TalkRules.askingLine, truncated: false)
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

    private func finishRefused(_ message: String, tracking: Bool) {
        state.phase = .refused
        state.message = message
        state.bubble = nil
        if tracking { trackOnce(outcome: "refused") }
        publish()
    }

    /// `talk_used` fires once per hold: the outcome and whether Mission
    /// Control had to be started. Never the words.
    private func trackOnce(outcome: String) {
        guard !tracked else { return }
        tracked = true
        track("talk_used", ["outcome": outcome, "opened": opened])
    }

    /// The bubble's × / Escape / reading timer, or the pill's hold running
    /// out. The window is the last thing to go.
    func dismiss() {
        endCurrent()
        generation += 1
        state = TalkViewState()
        windows?.close()
    }

    /// The bubble's **Open Comm**: show the window on Mission Control's chat
    /// and put the bubble away.
    func openComm() {
        NotificationCenter.default.post(name: .panelOpenComm, object: nil)
        dismiss()
    }

    /// The panel's `hide()` and every exit path: stop the engine, the polls
    /// and both windows. Safe to call at any time and any number of times.
    func closeWindows() {
        dismiss()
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
    func fetchMission() async -> TalkMissionReading? {
        var req = request("/api/state")
        req.timeoutInterval = 8
        guard let (data, response) = try? await URLSession.shared.data(for: req),
              (response as? HTTPURLResponse)?.statusCode == 200,
              let text = String(data: data, encoding: .utf8),
              let prepared = await Self.prepareFrame(text, lastApplied: "", via: "talk")
        else { return nil }
        let mission = prepared.snapshot.mission
        let row = prepared.snapshot.agents.row(session: mission.sessionId)
        return TalkMissionReading(mission: mission, rowState: row?.1 ?? "",
                                  rowSeen: row != nil)
    }
}
