import SwiftUI

/// The one message written to a conversation that is not ready: the Chief
/// Agent while he is off, or a lead while it starts
/// (`docs/comm-composer.md`, *Messages not sent*). It waits in `ChatUnsent`,
/// goes in once when he is ready, by the talk key's own rules (`TalkRules`),
/// and is "not sent" with the reason when the opening is refused or runs out
/// of time.
@MainActor
final class ChatOpener {
    static let shared = ChatOpener()

    enum Target: Equatable {
        case chief
        /// A lead's tab, "" for the main one. Only its own button opens it.
        case lead(String)

        var name: String { self == .chief ? "the Chief Agent" : "Lead Agents" }
        var talk: TalkRules.Target { self == .chief ? .chief : .lead }
    }

    private let store: ChatUnsent
    private let feed: CommChatFeed
    /// Whether the person just took the message away and may take it back:
    /// it neither goes nor ends meanwhile.
    private let paused: (String) -> Bool
    private let sleep: (TimeInterval) async -> Void
    private var waits: [String: Task<Void, Never>] = [:]

    init(store: ChatUnsent = .shared, feed: CommChatFeed = .shared,
         paused: @escaping @MainActor (String) -> Bool = {
             LookPresses.shared.current?.id == NotSentStrip.press($0)
         },
         sleep: @escaping (TimeInterval) async -> Void = {
             try? await Task.sleep(nanoseconds: UInt64($0 * 1_000_000_000))
         }) {
        self.store = store
        self.feed = feed
        self.paused = paused
        self.sleep = sleep
    }

    /// Hold `text` for `chat`: a second one joins the first. False when the
    /// two together are too long, and nothing is held.
    @discardableResult
    func hold(_ text: String, pictures: [String] = [], phrase: Bool = false, chat: String,
              target: Target, transport: TalkTransport) -> Bool {
        if let first = store.records(chat).first(where: { $0.state == .waiting }) {
            guard !CommRules.isOverCap(first.text + "\n" + text) else { return false }
            store.join(first.id, text, pictures: pictures)
            return true
        }
        let record = ChatUnsent.Record(text: text, pictures: pictures, phrase: phrase, state: .waiting)
        store.add(record, chat: chat)
        start(record.id, chat: chat, target: target, transport: transport)
        return true
    }

    /// A held message that was not sent, waiting again.
    func again(_ id: String, chat: String, target: Target, transport: TalkTransport) {
        guard let record = store.find(id)?.record, record.state == .unsent else { return }
        if let first = store.records(chat).first(where: { $0.state == .waiting }) {
            guard !CommRules.isOverCap(first.text + "\n" + record.text) else { return }
            store.join(first.id, record.text, pictures: record.pictures)
            store.remove(id)
            return
        }
        store.wait(id)
        start(id, chat: chat, target: target, transport: transport)
    }

    private func start(_ id: String, chat: String, target: Target, transport: TalkTransport) {
        waits[id]?.cancel()
        waits[id] = Task { @MainActor [weak self] in
            await self?.run(id, chat: chat, target: target, transport: transport)
            self?.waits[id] = nil
        }
    }

    private func waiting(_ id: String) -> Bool { store.find(id)?.record.state == .waiting }

    private func fail(_ id: String, _ reason: String, _ cause: ChatUnsent.Cause = .starting) {
        guard waiting(id) else { return }
        store.refuse(id, reason: reason, cause: cause)
    }

    func run(_ id: String, chat: String, target: Target, transport: TalkTransport) async {
        var opened = false
        var waited: TimeInterval = 0
        while waiting(id) {
            let reading = await read(target, transport)
            guard waiting(id) else { return }
            if let reading {
                // He came back as another session than the one written to.
                if chat != ChatUnsent.chief, !chat.hasPrefix(ChatUnsent.lead("")) {
                    store.move(from: chat, to: reading.sessionId)
                }
                switch TalkRules.decision(status: reading.status, rowSeen: reading.rowSeen,
                                          alreadyOpened: opened) {
                case .send where !paused(id):
                    return await send(id, to: reading, transport: transport)
                case .open where target == .chief:
                    // His first start is asked for where he is opened.
                    guard TalkController.shared.mayStartChief() else {
                        return fail(id, FirstVisit.talkRefusal)
                    }
                    opened = true
                    let result = await transport.chiefOpen()
                    guard result.ok else {
                        return fail(id, result.detail.isEmpty ? "The Chief Agent did not open."
                                                              : result.detail)
                    }
                case .unavailable:
                    return fail(id, target == .chief ? TalkRules.chiefUnavailableLine
                                                     : TalkRules.unavailableLine)
                case .send, .open, .wait: break
                }
            }
            guard waited < TalkRules.startWaitSeconds || paused(id) else {
                return fail(id, Self.late(target))
            }
            await sleep(TalkRules.statePoll)
            waited += TalkRules.statePoll
        }
    }

    static func late(_ target: Target) -> String {
        let name = target.name
        return name.prefix(1).uppercased() + name.dropFirst() + " did not start in time."
    }

    private func read(_ target: Target, _ transport: TalkTransport) async -> TalkMissionReading? {
        switch target {
        case .chief: return await transport.fetchChief()
        case .lead(let tab): return await transport.fetchMission(tab: tab)
        }
    }

    private func send(_ id: String, to reading: TalkMissionReading,
                      transport: TalkTransport) async {
        guard let record = store.claim(id, again: false) else { return }
        let session = reading.sessionId
        // Its bubble, as any message on its way has one.
        feed.addEcho(CommChat.Echo(id: id, text: record.text, sentAt: record.at), session: session)
        let result = await transport.terminalInput(session: session, text: record.text)
        feed.settleEcho(id, session: session, accepted: result.ok)
        if result.ok { ChatUnsent.track(.sentWhenReady, record) }
        store.settle(id, result)
    }
}

/// A conversation without a session: what it says and what it offers.
enum ClosedChat: Equatable {
    /// No picture from Dark Army yet: nothing is claimed about anybody.
    case connecting
    case chief
    case leadOff(refused: String)
    /// On its way up. `target` is nil where the person only reads.
    case starting(name: String, target: ChatOpener.Target?)
    case tooOld

    /// Lead Agents' page. `tab` is an extra tab that is up without a session.
    static func lead(loaded: Bool, available: Bool, starting: Bool, refused: String) -> ClosedChat {
        guard loaded else { return .connecting }
        guard available else { return .tooOld }
        return starting ? .starting(name: CommChat.title, target: .lead("")) : .leadOff(refused: refused)
    }

    var title: String {
        switch self {
        case .connecting: return "Connecting to Dark Army"
        case .chief: return "The Chief Agent is off duty"
        case .leadOff: return "Lead Agents is off"
        case .starting(let name, _): return "Starting \(name)"
        case .tooOld: return "This Mac's Dark Army is too old for Lead Agents"
        }
    }

    var detail: String {
        switch self {
        case .connecting, .starting: return ""
        case .chief: return "He starts again when you write to him or a lead needs him."
        case .leadOff: return "Open it to ask what the agents are doing, in plain words."
        case .tooOld: return "Update Dark Army, then open Lead Agents again."
        }
    }

    /// The one button, "" for none. After a refusal it tries again.
    var verb: String {
        switch self {
        case .chief: return "Start him now"
        case .leadOff(let refused): return refused.isEmpty ? "Open Lead Agents" : LookWords.tryAgain
        default: return ""
        }
    }

    /// Whom a message written here waits for; nil where none can be.
    var target: ChatOpener.Target? {
        switch self {
        case .chief: return .chief
        case .starting(_, let target): return target
        default: return nil
        }
    }
}

/// The page of a conversation without a session, and the field under it where
/// words can already be written.
struct ClosedChatPage: View {
    let page: ClosedChat
    let client: DaemonClient
    /// The daemon's words, where the Chief Agent did not start.
    var refused = ""
    /// The Chief Agent's own column.
    var column = false
    var onInputFocus: (Bool) -> Void = { _ in }
    let open: () -> Void

    @State private var handle = FieldHandle()
    @State private var reader = CommReader()
    @State private var height: Double = 0

    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                words
                    .frame(maxWidth: .infinity)
                    .frame(minHeight: max(0, height - (page.target == nil ? 0 : 130)))
            }
            .scrollBounceBehavior(.basedOnSize)
            if let target = page.target { foot(target) }
        }
        .onGeometryChange(for: Double.self) { $0.size.height.rounded() } action: { height = $0 }
        .modifier(ChatDrop(handle: handle))
        .background(Theme.bg)
        // What was left in the session that ended waits here meanwhile.
        .onChange(of: page.target, initial: true) { _, target in
            guard let target else { return }
            ChatUnsent.shared.stands(key(target), in: key(target))
        }
    }

    private var words: some View {
        VStack(spacing: 8) {
            switch page {
            case .connecting:
                LookLoading(page.title)
            case .tooOld:
                Image(systemName: "exclamationmark.triangle.fill")
                    .font(.system(size: 26, weight: .semibold))
                    .foregroundStyle(Look.warning)
                    .frame(width: 56, height: 56)
                    .background(RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
                        .fill(Look.warningSoft))
                    .accessibilityHidden(true)
                title
            case .starting:
                face
                LookLoading(page.title)
            case .chief, .leadOff:
                face
                title
            }
            if !page.detail.isEmpty {
                Text(page.detail)
                    .lookFont(.body)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !page.verb.isEmpty { button }
            if !note.isEmpty { LookRefused(words: note).frame(maxWidth: 420) }
        }
        .multilineTextAlignment(.center)
        .padding(16)
    }

    private var note: String {
        if case .leadOff(let words) = page { return words }
        return refused
    }

    private var face: some View {
        LookFace(slug: page.target == .chief ? "chief" : Cast.leadFace(nickname: ""),
                 state: .quiet, size: 56)
            .padding(.bottom, 4)
            .accessibilityHidden(true)
    }

    private var title: some View {
        Text(page.title)
            .lookFont(.lead)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
    }

    /// ⌘Return is this button's only where no field stands under it.
    @ViewBuilder
    private var button: some View {
        let keyed = page.target == nil
        let verb = LookVerbButton(verb: LookVerb(id: "open", title: page.verb, role: .main,
                                                 key: keyed ? "⌘↩" : nil, action: open), size: .large)
            .padding(.top, 6)
        if keyed {
            verb.keyboardShortcut(.return, modifiers: .command)
        } else {
            verb
        }
    }

    private func key(_ target: ChatOpener.Target) -> String {
        switch target {
        case .chief: return ChatUnsent.chief
        case .lead(let tab): return ChatUnsent.lead(tab)
        }
    }

    private func foot(_ target: ChatOpener.Target) -> some View {
        let chat = key(target)
        let who: MessageFieldDesk.Chat = target == .chief ? .chief : .lead
        let name = target == .chief ? ChiefAgent.title : CommChat.title
        let route = MessageRoute.opening(who: target.name)
        return ChatFoot(handle: handle, column: column, onHeight: {}) {
            EmptyView()
        } line: {
            ChatFootLine(handle: handle, reader: reader)
        } unsent: {
            NotSentStrip(chat: chat, who: target.name, pane: height, handle: handle,
                         canRetry: { !$0.answers },
                         retry: { ChatOpener.shared.again($0.id, chat: chat, target: target,
                                                          transport: client) })
        } question: {
            EmptyView()
        } field: {
            MessageField(session: chat, name: name, chat: who, route: route, working: false,
                         placeholder: MessageFieldDesk.words(chat: who, name: name, route: route,
                                                             linkDown: false, ownWords: false),
                         column: column, pane: height, handle: handle,
                         onInputFocus: onInputFocus,
                         press: { _ = hold($0, chat, target, phrase: true) },
                         send: { hold($0, chat, target, phrase: false) },
                         drafts: FieldDrafts(who: { ChatNames.who($0, client: client) },
                                             open: { ChatNames.open($0, client: client) }))
                .equatable()
        }
    }

    private func hold(_ text: String, _ chat: String, _ target: ChatOpener.Target,
                      phrase: Bool) -> Bool {
        let paths = CommImageRefs.paths(in: text, scope: chat)
        let expanded = CommImageRefs.expand(text, scope: chat)
        let line = CommRules.message(from: expanded)
        guard !line.isEmpty, !CommRules.isKey(line) else { return false }
        guard !CommRules.isOverCap(expanded),
              ChatOpener.shared.hold(line, pictures: paths, phrase: phrase, chat: chat,
                                     target: target, transport: client) else {
            handle.say(CommRules.overCapLine(length: CommRules.length(of: expanded)))
            return false
        }
        return true
    }
}

/// Whose chat a key of the drafts is.
@MainActor
enum ChatNames {
    /// Nil for an agent that is gone.
    static func who(_ id: String, client: DaemonClient) -> String? {
        let mission = client.snapshot.mission
        if id == ChatUnsent.chief { return ChiefAgent.title }
        if id == mission.sessionId || id == ChatUnsent.lead("")
            || mission.tabs.contains(where: { ChatUnsent.lead($0.id) == id }) { return CommChat.title }
        if let tab = mission.tabs.first(where: { $0.sessionId == id }) {
            return tab.chief ? ChiefAgent.title : tab.scout ? "Scout Agent"
                : tab.delivery ? DeliveryLead.title : tab.name.isEmpty ? CommChat.title : tab.name
        }
        guard let agent = client.snapshot.agents.row(session: id)?.0 else {
            // The session a standing conversation had before, or a tab's own key.
            return standing(id, mission: mission).flatMap { who($0, client: client) }
        }
        return agent.nickname.isEmpty ? ProviderMark.displayName(agent.provider) : agent.nickname
    }

    /// The chat that is now the standing conversation `id` was, nil for none.
    private static func standing(_ id: String, mission: MissionSection) -> String? {
        let place = id.hasPrefix(ChatUnsent.lead("")) ? id : ChatUnsent.shared.home(id)
        guard let place else { return nil }
        if place == ChatUnsent.chief || place == ChatUnsent.lead("") { return place }
        return mission.tabs.first {
            !$0.sessionId.isEmpty && $0.sessionId != id
                && (ChatUnsent.place(of: $0.sessionId, in: mission) == place
                    || ChatUnsent.lead($0.id) == place)
        }?.sessionId
    }

    /// The Lead or Support tab a chat is in, `""` for the main one.
    private static func leadTab(_ id: String, mission: MissionSection) -> String? {
        if id == mission.sessionId { return "" }
        let main = ChatUnsent.lead("")
        if id.hasPrefix(main) { return String(id.dropFirst(main.count)) }
        return mission.tabs.first { $0.sessionId == id && !$0.delivery && !$0.scout }?.id
    }

    /// The chat an unsent message was written in.
    static func open(_ id: String, client: DaemonClient) {
        let mission = client.snapshot.mission
        let known = mission.tabs.contains { $0.sessionId == id }
            || client.snapshot.agents.row(session: id) != nil
        let id = known ? id : standing(id, mission: mission) ?? id
        CommFocusGesture.arm()
        if id == ChatUnsent.chief || mission.tabs.first(where: { $0.sessionId == id })?.chief == true {
            NotificationCenter.default.post(name: .panelOpenComm, object: "chief",
                                            userInfo: ["chat": true])
        } else if let tab = leadTab(id, mission: mission) {
            NotificationCenter.default.post(name: .panelOpenComm, object: nil,
                                            userInfo: ["chat": true, "tab": tab])
        } else {
            NotificationCenter.default.post(name: .panelShowSession, object: id,
                                            userInfo: ["chat": true])
        }
    }
}
