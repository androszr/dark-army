import SwiftUI

/// The Comm tab's chat (5 Dec 2026, `CommChat`): Mission Control's
/// conversation as bubbles — the person on the right, Mission Control on the
/// left, tool runs folded into one quiet line. The phone **always** draws it;
/// the emulator is no longer mounted on Comm. The words are the session's
/// journal on the one watched conversation (`watchConversation`,
/// `catchUpConversation`), followed about every second while Mission Control
/// works or a sent message waits — at home through `followConversationOnce`,
/// away through the Mac's pushed picture (`tookPush`), never a faster relay
/// loop. A new answer types itself in with the desktop's green decrypt tail
/// and block caret; the history the tab opens onto is simply there. A
/// question or a permission ask is answered with `AnswerBox`'s buttons right
/// under the turns. The composer and every write stay `CommView`'s.
struct CommChatView: View {
    @ObservedObject var client: PhoneClient
    /// The Mission Control session this tab shows: main, or an extra tab's.
    let session: String
    /// Whether the Comm tab is the one showing: the watch follows it.
    let selected: Bool
    /// `CommRules.status`'s word for this session.
    let status: String
    /// What the person sent that the journal has not recorded yet.
    let echoes: [CommChat.Echo]

    @State private var baseline = -1
    @State private var arrived: [Int: Date] = [:]
    @State private var openSteps: Set<Int> = []
    @State private var openHelpers: Set<String> = []
    @State private var atBottom = true
    @State private var unseen = 0
    @State private var jump = 0
    /// How many of the newest bubbles are drawn (`CommChat.shownAtFirst`);
    /// *Show earlier* adds `CommChat.shownPerPress`.
    @State private var shown = CommChat.shownAtFirst
    /// A thumbnail's picture, full screen over the chat (`PicturePopup`).
    @State private var picture: PicturePick?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private static let foot = "commchat.foot"

    private var row: (Agent, String)? { client.snapshot.agents.row(session: session) }
    private var running: Bool { row?.1 == "running" }
    private var stopped: Bool { row.map { $0.1 != "running" } ?? true }
    /// The speaker's live subagents, each drawn as its own working line.
    private var helpers: [CommChat.Helper] {
        (row?.0.subagentRows ?? []).map {
            CommChat.Helper(id: $0.agentId, kind: $0.subagentType, work: $0.description,
                            model: $0.model, activity: $0.activity, depth: $0.depth,
                            card: $0.cardTitle)
        }
    }
    private var turns: [ConversationTurn] { client.conversationCache.turns(session) }

    private var chatTurns: [CommChat.Turn] {
        turns.map { CommChat.Turn(seq: $0.seq, kind: $0.kind, ts: $0.ts, text: $0.text,
                                  tool: $0.tool, brief: $0.brief) }
    }

    private var bubbles: [CommChat.Bubble] { CommChat.bubbles(chatTurns) }

    private var waiting: Int { echoes.filter { $0.refusal.isEmpty }.count }

    private var following: Bool { selected && (running || waiting > 0) }

    /// Caught up: the cursor reached the Mac's last turn.
    private var caughtUp: Bool {
        guard let held = client.conversationCache.conversations[session] else { return false }
        return held.nextSeq >= held.total
    }

    private var ask: String {
        AgentSheetLead.questionText((row?.0.questionList ?? []).map(\.text))
    }

    var body: some View {
        page.picturePopup($picture, client: client)
    }

    private var page: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 12) {
                    if client.refreshing {
                        AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                         spoken: "Checking with the Mac")
                            .id("refresh")
                    }
                    if bubbles.isEmpty, echoes.isEmpty {
                        empty
                    }
                    // Only the newest bubbles are drawn: a long chat held
                    // whole made the phone slow and hungry.
                    let all = bubbles
                    let start = CommChat.firstShown(count: all.count, shown: shown)
                    if start > 0 {
                        earlierButton(hidden: start) {
                            let keep = all[start].id
                            shown = all.count - start + CommChat.shownPerPress
                            // Hold the reader's place: the bubble that was on
                            // top stays on top, the earlier ones above it.
                            DispatchQueue.main.async { proxy.scrollTo(keep, anchor: .top) }
                        }
                    } else if let first = turns.first, first.seq > 0 {
                        Text("— earlier messages are not kept on this phone —")
                            .font(Theme.Text.micro.mono())
                            .foregroundStyle(Theme.faint)
                            .multilineTextAlignment(.center)
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity)
                    }
                    ForEach(Array(all[start...].enumerated()), id: \.element.id) { offset, bubble in
                        bubbleView(bubble, opens: CommChat.opensRun(all, at: start + offset,
                                                                    firstShown: start))
                            .id(bubble.id)
                    }
                    ForEach(echoes) { echo in echoView(echo) }
                    ForEach(helpers) { helper in
                        ChatHelperLine(helper: helper, open: openHelpers.contains(helper.id)) {
                            if openHelpers.contains(helper.id) { openHelpers.remove(helper.id) }
                            else { openHelpers.insert(helper.id) }
                        }
                    }
                    ForEach(client.snapshot.permissions.filter { $0.sessionId == session }) { prompt in
                        ChatPermissionCard(prompt: prompt, client: client)
                    }
                    if !ask.isEmpty { askBlock }
                    Color.clear.frame(height: 1).id(Self.foot)
                        .onAppear { atBottom = true; unseen = 0 }
                        .onDisappear { atBottom = false }
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 12)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .scrollDismissesKeyboard(.interactively)
            .defaultScrollAnchor(.bottom)
            .refreshable {
                await client.refreshNow()
                await client.catchUpConversation(session)
            }
            .tint(Theme.phosphor)
            .background {
                // The empty chat: a quiet matrix rain behind the welcome.
                if bubbles.isEmpty, echoes.isEmpty {
                    CommMatrixRainPhone(paused: !selected)
                }
            }
            .overlay(alignment: .bottom) {
                if !atBottom, unseen > 0 { newPill }
            }
            .onAppear { proxy.scrollTo(Self.foot, anchor: .bottom) }
            .onChange(of: bubbles.last?.lastSeq) { old, new in
                guard new != old else { return }
                // Still catching up with what was said elsewhere: jump to
                // the newest at once, never an animated scroll per page.
                if baseline < 0 || old == nil {
                    proxy.scrollTo(Self.foot, anchor: .bottom)
                } else if atBottom { scrollDown(proxy) } else { unseen += 1 }
            }
            .onChange(of: baseline) { old, new in
                if old < 0, new >= 0 { proxy.scrollTo(Self.foot, anchor: .bottom) }
            }
            .onChange(of: echoes.count) { old, new in
                if new > old { scrollDown(proxy) }
            }
            .onChange(of: running) { _, _ in
                if atBottom { scrollDown(proxy) }
            }
            // A question or permission waiting on the reader is drawn last;
            // one scrolled up must still see it arrive, so it always scrolls.
            .onChange(of: "\(ask)|\(client.snapshot.permissions.filter { $0.sessionId == session }.count)") { old, new in
                if new != old, new != "|0" { scrollDown(proxy) }
            }
            .onChange(of: jump) { _, _ in
                unseen = 0
                scrollDown(proxy)
            }
        }
        .background(Theme.bg)
        .onAppear { take() }
        .onDisappear {
            setFollow(false)
            client.watchConversation(nil, ifWatching: session)
        }
        .onChange(of: selected) { _, isSelected in
            if isSelected { take() } else {
                setFollow(false)
                client.watchConversation(nil, ifWatching: session)
            }
        }
        .onChange(of: client.conversationWatching) { _, watching in
            // Back in front with the watch gone (an agent sheet let go):
            // take it again, never fight for it.
            guard selected, watching == nil else { return }
            take()
        }
        .onChange(of: session) { _, _ in
            baseline = -1
            arrived = [:]
            shown = CommChat.shownAtFirst
            take()
        }
        .onChange(of: turns.count) { _, _ in noteArrivals() }
        .onChange(of: caughtUp) { _, _ in noteArrivals() }
        .task(id: "\(session)|\(following)") {
            // The quick follow: at home a small page about every second;
            // away, the Mac's pushed picture asks instead. Only the showing
            // page writes the flag here: a neighbour mounting beside it
            // touches nothing.
            if selected { setFollow(following) }
            guard following else { return }
            while !Task.isCancelled {
                if !client.knowsItIsAway { await client.followConversationOnce() }
                try? await Task.sleep(nanoseconds: ConversationLive.followPause)
            }
        }
    }

    /// The client's one follow flag, written only by the chat that holds
    /// the watched conversation (or while nobody does): the Comm tab's pages
    /// mount neighbours beside the showing one, and a neighbour's `false`
    /// must never switch the showing page's quick follow off.
    private func setFollow(_ on: Bool) {
        guard on || client.conversationWatching == session
                || client.conversationWatching == nil else { return }
        client.followConversation(on)
    }

    private func take() {
        guard selected, !session.isEmpty else { return }
        client.watchConversation(session)
        // The watch is this page's now, and so is the follow flag: a page
        // that let go after this one took over could not switch it off.
        setFollow(following)
        let own = session
        Task { await client.catchUpConversation(own) }
    }

    /// The first time the page is caught up, everything held is history;
    /// every agent turn after that types itself in.
    private func noteArrivals() {
        let top = turns.map(\.seq).max() ?? -1
        if baseline < 0 {
            if caughtUp { baseline = max(0, top) }
            return
        }
        let now = Date()
        for turn in turns where turn.kind == "agent" && turn.seq > baseline
            && arrived[turn.seq] == nil {
            arrived[turn.seq] = now
        }
    }

    private func scrollDown(_ proxy: ScrollViewProxy) {
        Motion.animate(.easeOut(duration: 0.2), reduced: reduceMotion) {
            proxy.scrollTo(Self.foot, anchor: .bottom)
        }
    }

    // MARK: the rows

    private var empty: some View {
        VStack(spacing: 12) {
            CommPhoneBadge(size: 44)
            Text(CommChat.emptyTitle)
                .font(Theme.Text.body.mono(.semibold))
                .foregroundStyle(Theme.text)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
            Text(emptyHint)
                .font(Theme.Text.meta.mono())
                .foregroundStyle(Theme.dim)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.top, 36)
        .padding(.horizontal, 12)
        .frame(maxWidth: .infinity)
    }

    private var emptyHint: String {
        if let reason = client.conversationUnavailable[session], !reason.isEmpty { return reason }
        return CommChat.emptyHint
    }

    /// The Claude app's shape: the person's words in a soft bubble on the
    /// right, the agent's as plain text across the page under its name,
    /// drawn once per run of its turns.
    @ViewBuilder
    private func bubbleView(_ bubble: CommChat.Bubble, opens: Bool) -> some View {
        switch bubble.role {
        case .person:
            VStack(alignment: .trailing, spacing: 6) {
                ChatPersonBubble(text: ImageLinks.withoutAttachedTail(bubble.text))
                thumbnails(bubble.text, trailing: true)
            }
        case .agent:
            // The thumbnails sit outside the message's combined element, so
            // each is its own button.
            VStack(alignment: .leading, spacing: 6) {
                VStack(alignment: .leading, spacing: 6) {
                    if opens { ChatAgentHeader(name: CommChat.title) }
                    agentText(bubble)
                        .foregroundStyle(Theme.text)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .accessibilityElement(children: .combine)
                .accessibilityLabel("Mission Control: \(bubble.text)")
                thumbnails(bubble.text, trailing: false)
            }
            .padding(.top, opens ? 6 : 0)
        case .steps:
            VStack(alignment: .leading, spacing: 6) {
                if opens { ChatAgentHeader(name: CommChat.title) }
                stepsView(bubble)
            }
            .padding(.top, opens ? 6 : 0)
        case .note:
            Text(bubble.text)
                .font(Theme.Text.micro.mono())
                .foregroundStyle(Theme.faint)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity)
        }
    }

    /// The pictures a message names — the photos the person sent, and any
    /// the agent points at — small under it; a tap opens one full screen.
    @ViewBuilder
    private func thumbnails(_ text: String, trailing: Bool) -> some View {
        let paths = ImageLinks.paths(in: text)
        if !paths.isEmpty {
            ChatThumbnails(client: client, sessionId: session, paths: paths,
                           trailing: trailing,
                           onOpen: { picture = PicturePick(sessionId: session, path: $0) })
        }
    }

    @ViewBuilder
    private func agentText(_ bubble: CommChat.Bubble) -> some View {
        if CommChat.animates(bubble, baseline: baseline), let began = arrived[bubble.id] {
            CommPhoneTyping(text: bubble.text, arrived: began, seed: bubble.id)
        } else {
            MarkdownText(source: bubble.text, base: 13, mono: true).equatable()
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func stepsView(_ bubble: CommChat.Bubble) -> some View {
        let open = openSteps.contains(bubble.id)
        return VStack(alignment: .leading, spacing: 4) {
            DecryptButton(action: {
                if open { openSteps.remove(bubble.id) } else { openSteps.insert(bubble.id) }
            }) {
                ChatStepsPill(line: CommChat.stepsLine(bubble.tools), open: open)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("\(bubble.tools.count) tool steps. \(open ? "Hide" : "Show") them.")
            if open {
                ForEach(Array(zip(bubble.tools, bubble.briefs).enumerated()), id: \.offset) { _, pair in
                    Text(pair.1.isEmpty ? pair.0 : "\(pair.0) · \(pair.1)")
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(Theme.faint)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.leading, 10)
                }
            }
        }
    }

    private func echoView(_ echo: CommChat.Echo) -> some View {
        ChatPersonBubble(text: echo.text,
                         mark: echo.refusal.isEmpty
                             ? (echo.taken ? CommChat.takenMark : CommChat.sendingMark)
                             : echo.refusal,
                         refused: !echo.refusal.isEmpty, pending: true)
    }

    /// The question or permission ask, and `AnswerBox`'s buttons for it.
    private var askBlock: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(CommChat.askLead.uppercased())
                .font(Theme.Text.micro.mono(.semibold))
                .foregroundStyle(Theme.attention)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            if !ask.isEmpty {
                Text(ask)
                    .font(Theme.Text.body.prose(.medium))
                    .foregroundStyle(Theme.text)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let agent = row?.0 {
                AnswerBox(agent: agent, stopped: stopped, client: client, part: .choices)
            }
        }
        .chatAskCard()
    }

    /// *Show earlier*: draws `CommChat.shownPerPress` more of the history.
    private func earlierButton(hidden: Int, action: @escaping () -> Void) -> some View {
        DecryptButton(action: action) {
            Text(CommChat.earlierLabel(hidden: hidden))
                .font(Theme.Text.micro.mono(.semibold))
                .foregroundStyle(Theme.accent)
                .padding(.horizontal, 14)
                .frame(minHeight: 44)
                .background(Capsule().stroke(Theme.accent.opacity(0.4), lineWidth: 1))
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .frame(maxWidth: .infinity)
        .accessibilityHint("\(hidden) earlier messages are hidden")
    }

    private var newPill: some View {
        DecryptButton(action: { jump += 1 }) {
            Text("↓ \(unseen) new")
                .font(Theme.Text.micro.mono(.semibold))
                .foregroundStyle(Theme.accentInk)
                .padding(.horizontal, 14)
                .frame(minHeight: 44)
                .background(Capsule().fill(Theme.accent))
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .padding(.bottom, 8)
        .accessibilityLabel(unseen == 1 ? "1 new message, go to it"
                                        : "\(unseen) new messages, go to them")
    }
}

/// The chat's colours: the cyber cursor's green (`CyberLook.cursorHex` on
/// the Mac) for the caret, the tail and the thinking pulse.
enum CommPhoneLook {
    static let cyber = Color(red: 0x50 / 255, green: 0xe0 / 255, blue: 0x80 / 255)
    static let personFill = Theme.accent.opacity(0.14)
    static let personStroke = Theme.accent.opacity(0.38)
}

/// Mission Control's mark beside its bubbles: its own portrait
/// (`Cast.missionFace`), the monogram only where the art is missing.
/// Decorative.
struct CommPhoneBadge: View {
    var size: CGFloat = 26
    var body: some View {
        ZStack {
            Circle().fill(Theme.accent.opacity(0.16))
            if let face = Cast.portrait(Cast.missionFace) {
                Image(uiImage: face)
                    .resizable()
                    .interpolation(.high)
                    .aspectRatio(contentMode: .fill)
                    .clipShape(Circle())
            } else {
                Text("MC")
                    .font(Theme.mono(size * 0.34, weight: .bold))
                    .foregroundStyle(Theme.accent)
            }
            Circle().stroke(Theme.accent.opacity(0.55), lineWidth: 1)
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

/// A green block caret that breathes; still under Reduce Motion.
struct CommPhoneCaret: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    var body: some View {
        TimelineView(AnimationTimelineSchedule(minimumInterval: 1.0 / 30, paused: reduceMotion)) { context in
            let t = context.date.timeIntervalSinceReferenceDate
            let pulse = reduceMotion ? 1 : 0.45 + 0.55 * (0.5 + 0.5 * sin(t * 2 * .pi / 1.1))
            RoundedRectangle(cornerRadius: 1.5)
                .fill(CommPhoneLook.cyber.opacity(pulse))
                .frame(width: 7, height: 14)
                .shadow(color: CommPhoneLook.cyber.opacity(0.7 * pulse), radius: 4)
        }
        .accessibilityHidden(true)
    }
}

/// An answer typing itself in: settled words, the green decrypt tail and the
/// caret, redrawn from the time since it arrived; then markdown, and the
/// timeline stops — `done` flips once the reveal's own duration has passed.
struct CommPhoneTyping: View {
    let text: String
    let arrived: Date
    let seed: Int
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var done = false

    private var settled: Bool {
        done || reduceMotion
            || Date().timeIntervalSince(arrived) >= CommChat.revealDuration(chars: text.count)
    }

    var body: some View {
        if settled {
            MarkdownText(source: text, base: 13, mono: true).equatable()
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
        } else {
            TimelineView(AnimationTimelineSchedule(minimumInterval: 1.0 / 60)) { context in
                let frame = CommChat.frame(text, elapsed: context.date.timeIntervalSince(arrived),
                                           seed: seed)
                (Text(frame.shown).foregroundStyle(Theme.text)
                    + Text(frame.tail).foregroundStyle(CommPhoneLook.cyber)
                    + Text("▍").foregroundStyle(CommPhoneLook.cyber))
                    .font(Theme.Text.meta.mono())
                    .fixedSize(horizontal: false, vertical: true)
            }
            .accessibilityLabel(text)
            .task {
                let left = CommChat.revealDuration(chars: text.count)
                    - Date().timeIntervalSince(arrived)
                if left > 0 { try? await Task.sleep(nanoseconds: UInt64(left * 1_000_000_000)) }
                done = true
            }
        }
    }
}

// MARK: the chat's look, shared by Comm and every agent's Terminal screen

/// The person's words: a soft rounded bubble on the right, the Claude app's
/// shape. A message not yet in the journal is drawn dimmer with its mark
/// under it — *sending…*, *sent*, or the Mac's refusal in orange.
struct ChatPersonBubble: View {
    let text: String
    var mark = ""
    var refused = false
    var pending = false

    var body: some View {
        HStack {
            Spacer(minLength: 44)
            VStack(alignment: .trailing, spacing: 4) {
                // A person's words are sentences: prose at body size, the
                // Claude app's own bubble (UI audit Q6). Mono stays for the
                // agent's replies, which quote paths and commands.
                Text(text)
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.text.opacity(pending ? 0.7 : 1))
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 10)
                    .background(RoundedRectangle(cornerRadius: 18, style: .continuous)
                        .fill(CommPhoneLook.personFill.opacity(pending ? 0.6 : 1)))
                    .overlay(RoundedRectangle(cornerRadius: 18, style: .continuous)
                        .stroke(refused ? Theme.attention : Color.clear,
                                style: StrokeStyle(lineWidth: 1, dash: [4, 3])))
                if !mark.isEmpty {
                    Text(mark)
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(refused ? Theme.attention : Theme.faint)
                        .multilineTextAlignment(.trailing)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.horizontal, 6)
                }
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(mark.isEmpty ? "You: \(text)" : "You, \(mark): \(text)")
    }
}

/// The agent's name above a run of its turns: a small green mark and the
/// name, drawn once per run (`CommChat.opensRun`). Decorative mark.
struct ChatAgentHeader: View {
    let name: String

    var body: some View {
        HStack(spacing: 6) {
            Text("✻")
                .font(Theme.Text.meta.mono(.bold))
                .foregroundStyle(CommPhoneLook.cyber)
                .accessibilityHidden(true)
            Text(name)
                .font(Theme.Text.meta.mono(.semibold))
                .foregroundStyle(Theme.dim)
        }
    }
}

/// One live subagent as its own working line (5 Dec 2026): the green caret,
/// the helper's trade and piece of work (`CommChat.helperLine`) and a
/// chevron; a tap opens its facts (`CommChat.helperFacts`) beneath. A nested
/// helper is indented by its depth.
struct ChatHelperLine: View {
    let helper: CommChat.Helper
    let open: Bool
    let toggle: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            DecryptButton(action: toggle) {
                HStack(spacing: 8) {
                    CommPhoneCaret()
                    Text(CommChat.helperLine(helper))
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(CommPhoneLook.cyber.opacity(0.85))
                        .fixedSize(horizontal: false, vertical: true)
                        .multilineTextAlignment(.leading)
                    Text(open ? "▾" : "▸")
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(Theme.faint)
                }
                .frame(minHeight: 44, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityElement(children: .combine)
            .accessibilityLabel("Helper \(CommChat.helperLine(helper)) is working")
            .accessibilityHint(open ? "Hides its details" : "Shows its details")
            if open {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(Array(CommChat.helperFacts(helper).enumerated()), id: \.offset) { _, fact in
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            Text(fact.first ?? "")
                                .font(Theme.Text.micro.mono())
                                .foregroundStyle(Theme.faint)
                                .frame(width: 74, alignment: .leading)
                            Text(fact.last ?? "")
                                .font(Theme.Text.micro.mono())
                                .foregroundStyle(Theme.dim)
                                .textSelection(.enabled)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .accessibilityElement(children: .combine)
                    }
                }
                .padding(12)
                .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Theme.raised))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .stroke(Theme.hair, lineWidth: 1))
            }
        }
        .padding(.leading, CGFloat(min(helper.depth, 3)) * 14)
    }
}

/// A folded run of tool steps — a quiet pill with a chevron, opened by a tap.
struct ChatStepsPill: View {
    let line: String
    let open: Bool

    var body: some View {
        HStack(spacing: 6) {
            Text(line)
                .font(Theme.Text.micro.mono())
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
            Text(open ? "▾" : "▸")
                .font(Theme.Text.micro.mono())
                .foregroundStyle(Theme.faint)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(Capsule().fill(Theme.raised))
        .overlay(Capsule().stroke(Theme.hair, lineWidth: 1))
        .frame(minHeight: 44, alignment: .leading)
        .contentShape(Rectangle())
    }
}

extension View {
    /// The card a waiting ask sits in: rounded, edged in the attention tone.
    /// Off, the content is drawn bare.
    @ViewBuilder
    func chatAskCard(_ on: Bool = true) -> some View {
        if on { askCarded } else { self }
    }

    private var askCarded: some View {
        self
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(Theme.attention.opacity(0.08)))
            .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous)
                .stroke(Theme.attention.opacity(0.5), lineWidth: 1))
    }
}

/// A permission ask inside the chat: what the agent wants to run, and Allow
/// and Deny — the press holds the verdict five seconds behind an Undo
/// (`VerdictHold`, shared with Needs you, UI audit B2), then sends the one
/// `permission_verdict` the agent screen and Needs you send — or the Mac's
/// note where the phone cannot answer it (a Codex approval; a Grok terminal
/// Dark Army does not host).
struct ChatPermissionCard: View {
    let prompt: PermissionPrompt
    @ObservedObject var client: PhoneClient
    @ObservedObject private var verdicts = VerdictHold.shared
    @State private var inPlay: String?
    @State private var note = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("wants to run \(prompt.toolName.isEmpty ? "a tool" : prompt.toolName)")
                .font(Theme.Text.meta.mono(.semibold))
                .foregroundStyle(Theme.attention)
                .fixedSize(horizontal: false, vertical: true)
            if !prompt.detail.isEmpty {
                Text(prompt.detail)
                    .font(Theme.Text.meta.mono())
                    .foregroundStyle(Theme.text)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if prompt.answerable {
                // Needs you's pair, byte for byte (UI audit Q2): Deny
                // leading, Allow trailing, equal halves, 48pt, 12pt apart.
                HStack(spacing: PermissionVerdictRow.spacing) {
                    button("deny").buttonStyle(AlarmOutline(variant: .danger))
                    button("allow").buttonStyle(AlarmOutline(variant: .primary))
                }
            } else if !prompt.answerNote.isEmpty {
                Text(prompt.answerNote)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !note.isEmpty {
                Text(note)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.attention)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .chatAskCard()
    }

    /// Needs you's half, word for word: unheld the verdict; held, the
    /// pressed half says so (inert) and the other half is Undo.
    private func button(_ behavior: String) -> some View {
        let requestId = prompt.requestId
        let held = verdicts.behavior(for: requestId)
        let label: String
        let spoken: String
        if inPlay == behavior {
            label = client.queueMark(for: prompt.sessionId) ?? "SENDING…"
            spoken = label
        } else if let held {
            label = held == behavior ? PhoneInboxVerdict.heldLabel(behavior)
                : PhoneInboxVerdict.undoLabel
            spoken = held == behavior ? PhoneInboxVerdict.heldSpoken(behavior)
                : PhoneInboxVerdict.undoSpoken(held)
        } else {
            label = PhoneInboxVerdict.pressLabel(behavior)
            spoken = PhoneInboxVerdict.pressSpoken(behavior)
        }
        return DecryptButton(action: {
            if let held {
                if held != behavior { verdicts.undo(requestId: requestId) }
                return
            }
            verdicts.hold(requestId: requestId, behavior: behavior) {
                inPlay = behavior
                Task {
                    let result = await client.enqueue(
                        action: PhoneActions.permissionVerdict,
                        fields: ["request_id": requestId, "behavior": behavior],
                        scope: prompt.sessionId)
                    if result.ok { note = "" } else { inPlay = nil; note = result.detail }
                }
            }
        }) {
            Text(label).frame(maxWidth: .infinity)
        }
        .disabled(inPlay != nil || held == behavior)
        .frame(minHeight: 44)
        .accessibilityLabel(spoken)
    }
}

/// The empty chat's backdrop: the panel's `CommMatrixRainMac` on the phone —
/// slow green glyph columns behind the welcome, faded at the edges, still
/// under Reduce Motion and paused while the Comm tab is not showing.
struct CommMatrixRainPhone: View {
    var paused: Bool = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 15, paused: paused || reduceMotion)) { context in
            Canvas { ctx, size in
                CommMatrixRain.paint(&ctx, size: size,
                                     time: reduceMotion ? 0 : context.date.timeIntervalSinceReferenceDate,
                                     font: Theme.mono(CommMatrixRain.glyphSize), head: Theme.text,
                                     trail: CommPhoneLook.cyber)
            }
            .accessibilityHidden(true)
        }
        .mask(LinearGradient(stops: [.init(color: .clear, location: 0),
                                     .init(color: .black, location: 0.15),
                                     .init(color: .black, location: 0.7),
                                     .init(color: .clear, location: 1)],
                             startPoint: .top, endPoint: .bottom))
        .opacity(0.22)
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

/// The rain's arithmetic, shared by every frame: each column's speed,
/// start and glyphs come from its index, so a frame is a pure function of
/// the clock and nothing is stored between frames.
enum CommMatrixRain {
    static let glyphs = Array("ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾉﾊﾋﾌﾍﾎﾏﾐﾑﾒﾓﾔﾕﾖﾗﾘﾙﾚﾛﾜ0123456789").map(String.init)
    static let glyphSize: CGFloat = 13
    static let cell = CGSize(width: 16, height: 18)
    static let trail = 14

    static func mix(_ a: Int, _ b: Int) -> Int {
        var h = UInt64(bitPattern: Int64(a &* 73_856_093 ^ b &* 19_349_663))
        h ^= h >> 33; h &*= 0xff51afd7ed558ccd; h ^= h >> 33
        return Int(h % 1_000_003)
    }

    static func paint(_ ctx: inout GraphicsContext, size: CGSize, time: Double,
                      font: Font, head: Color, trail trailColor: Color) {
        let cols = Int(size.width / cell.width) + 1
        let rows = Int(size.height / cell.height) + 1
        let span = rows + trail
        let lit = glyphs.map { ctx.resolve(Text($0).font(font).foregroundColor(trailColor)) }
        let bright = glyphs.map { ctx.resolve(Text($0).font(font).foregroundColor(head)) }
        for col in 0..<cols {
            let seed = mix(col, 7)
            if seed % 3 == 0 { continue }                    // a third of the columns rest
            let speed = 3.0 + Double(seed % 70) / 10         // rows per second
            let headRow = Int((time * speed + Double(seed % span))
                .truncatingRemainder(dividingBy: Double(span)))
            let tick = Int(time * 4)
            for k in 0..<trail {
                let row = headRow - k
                guard row >= 0, row < rows else { continue }
                let g = mix(col &* 31 &+ row, tick / (k == 0 ? 1 : 3) &+ seed) % glyphs.count
                var c = ctx
                c.opacity = k == 0 ? 1 : 0.85 * (1 - Double(k) / Double(trail))
                c.draw(k == 0 ? bright[g] : lit[g],
                       at: CGPoint(x: CGFloat(col) * cell.width + cell.width / 2,
                                   y: CGFloat(row) * cell.height + cell.height / 2))
            }
        }
    }
}
