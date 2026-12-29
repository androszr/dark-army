import ImageIO
import SwiftUI
import UIKit

/// The agent sheet's Chat page: the chat the leads have (`CommChatView`) for
/// this agent, under a slim bar and over the same message field
/// (`MessageField`), or the question standing where the field stands
/// (`MessageAsk`). A thin container: the chat owns the one watch, catch-up and
/// follow loop, and the person's echoes are mapped onto its bubbles
/// (`ConversationLive.Echo.chatEcho`).
struct ConversationScreen: View {
    let agent: Agent
    @ObservedObject var client: PhoneClient
    /// Words typed into the old reply box, read once into the draft store.
    var retainedReply: PhoneReplyDraft? = nil
    /// The keyboard is up over this screen: the chat scrolls to its foot.
    var typing: Bool = false
    /// The agent is working right now (the live `running` bucket).
    var running: Bool = false
    /// The agent's session has ended (finished or abandoned).
    var ended: Bool = false
    /// A permission or a question waits on the person.
    var waiting: Bool = false
    let back: () -> Void
    /// Opens the raw emulator and the other verbs.
    var menu: [LookVerb] = []
    /// What the sheet around it has to say about a verb from the menu.
    var verbNote: String = ""

    @State private var dismissedAsk = ""
    @State private var focused = false
    @State private var fullHeight = false
    @State private var area: CGFloat = 0
    /// The phone's or the Mac's words about a message that did not go.
    @State private var refused = ""

    /// Over for good: a finished or stopped row whose session no longer runs.
    static func ended(category: Category, alive: Bool) -> Bool {
        (category == .finished || category == .abandoned) && !alive
    }

    private var nickname: String {
        agent.nickname.isEmpty ? String(agent.sessionId.prefix(8)) : agent.nickname
    }

    /// Who speaks in the chat: the agent's name and its provider.
    private var speaker: String {
        "\(nickname) · \(PhoneProviderMark.label(for: agent.provider))"
    }

    private var drafts: ChatDrafts { client.chatDrafts }
    private var key: String { ChatDrafts.agentKey(agent.sessionId) }

    private var status: String {
        if ended { return "ended" }
        return running && !waiting && agent.canTerminalInput ? "thinking" : "ready"
    }

    /// Compacting with no turn running; a running one still says it works.
    private var compactingIdle: Bool {
        !running && CompactingRule.elapsed(since: agent.compactingSince,
                                           now: Date().timeIntervalSince1970) != nil
    }

    /// Messages the person sent that the journal has not recorded yet, as
    /// the Comm chat's echoes.
    private var echoes: [CommChat.Echo] {
        ConversationLive.echoes(receipts: client.receipts.receipts,
                                sessionId: agent.sessionId,
                                turns: client.conversationCache.turns(agent.sessionId),
                                now: Date().timeIntervalSince1970)
            .map(\.chatEcho)
    }

    private var openQuestions: [AgentQuestion] {
        agent.questionList.filter { !$0.text.isEmpty || !$0.options.isEmpty }
    }

    /// What stands where the field stands. A terminal nothing can be typed
    /// into keeps the field: the question is in the chat and on the sheet.
    private var ask: ChatPageRules.Ask {
        let permission = client.snapshot.permissions
            .contains { $0.sessionId == agent.sessionId }
        let open = agent.canType ? openQuestions : []
        return ChatPageRules.ask(
            permission: permission, questions: open.count,
            multiSelect: open.first?.multiSelect ?? false,
            options: open.first?.options.count ?? 0,
            id: open.first?.id ?? "", dismissed: dismissedAsk)
    }

    /// The question the person chose to answer in their own words.
    private var ownWordsQuestion: AgentQuestion? {
        guard agent.canType, !dismissedAsk.isEmpty else { return nil }
        return openQuestions.first { $0.id == dismissedAsk }
    }

    var body: some View {
        VStack(spacing: 0) {
            header
                .padding(.horizontal, Look.Size.edge)
                .padding(.top, 8)
            olderMacLine
            CommChatView(client: client, session: agent.sessionId, selected: true,
                         status: ended ? "ended" : "ready", echoes: echoes,
                         changed: ConversationLive.changed(
                             receipts: client.receipts.receipts, sessionId: agent.sessionId,
                             turns: client.conversationCache.turns(agent.sessionId),
                             now: Date().timeIntervalSince1970),
                         resend: { send(CommChat.resendLine($0.typed, limit: CommRules.maxChars)) },
                         name: speaker, takenMark: ConversationLive.takenMark,
                         typing: typing, asksInField: true, showsStep: true)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            dock
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { area = $0 }
        // After the reading, so `area` is still the height above the keyboard.
        .chatKeyboardRoom(typing: focused)
        .onAppear {
            client.openChatDrafts()
            adoptOldDraft()
            takeNote()
        }
        .onChange(of: client.queueNote(for: agent.sessionId)) { _, _ in takeNote() }
        .onDisappear { drafts.flushNow() }
    }

    private var header: some View {
        ChatHeader(lead: .back(back), name: nickname,
                   face: LookTopFace(slug: Cast.character(for: agent),
                                     state: waiting ? .needsYou
                                         : (running ? .working : .quiet)),
                   status: ended ? "ended" : compactingIdle ? "compacting"
                       : (running && !waiting ? "thinking" : "ready"),
                   waiting: waiting, session: agent.sessionId,
                   buttons: menu.isEmpty ? []
                       : [LookBarButton(id: "more", symbol: "ellipsis", label: "More",
                                        menu: menu)],
                   client: client)
    }

    @ViewBuilder private var olderMacLine: some View {
        if !client.snapshot.board.conversationSupported {
            note("Older Mac — update Dark Army to read conversations here.", Look.muted)
        }
    }

    private func note(_ words: String, _ ink: LookColor) -> some View {
        Text(words)
            .lookFont(.detail)
            .foregroundStyle(ink)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, Look.Size.edge)
            .padding(.vertical, 4)
    }

    private var dock: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 6) {
                AgentVerbLines(agent: agent, client: client, note: verbNote)
            }
            .padding(.horizontal, Look.Size.edge)
            // A chat that failed with turns already drawn says why here.
            if let reason = client.conversationUnavailable[agent.sessionId],
               !client.conversationCache.turns(agent.sessionId).isEmpty {
                note(reason, Look.warning)
            }
            if !refused.isEmpty { note(refused, Look.warning) }
            // The route word is drawn, never decided from.
            if agent.replyVia == "typed" {
                note("Your message is typed into its terminal.", Look.muted)
            }
            // So SEND is never a silent dead end.
            if !agent.channel {
                note(agent.interactionNote.isEmpty
                     ? "The Mac has no route to this agent right now, so a message may be turned down."
                     : agent.interactionNote, Look.muted)
            }
            if ask != .none {
                MessageAsk(kind: ask, session: agent.sessionId, client: client,
                           limit: max(0, area - 60), dismiss: { id in
                               dismissedAsk = id
                               Task { @MainActor in
                                   try? await Task.sleep(for: .milliseconds(150))
                                   focused = true
                               }
                           })
            } else {
                MessageField(
                    drafts: drafts, key: key, name: nickname, chief: false,
                    status: status, questionOpen: ownWordsQuestion != nil,
                    macSilent: client.macIsSilent, room: max(0, area - 130),
                    armed: false, focused: $focused, full: $fullHeight,
                    send: { send() }, press: { send($0) }, stop: { interrupt() },
                    released: nil,
                    finishTalk: { DictationEngine.shared.stop(.person) },
                    clearChat: {}, cancelled: {},
                    attach: { _, _, _ in }, retry: { _ in },
                    leftEmpty: {
                        if client.queueMark(for: agent.sessionId) == nil { dismissedAsk = "" }
                    },
                    pictures: false, dictationSlot: "agent.ask")
            }
        }
    }

    /// The words go by the reply route, queued. The field empties only once
    /// they are written down.
    private func send(_ pressed: String? = nil) {
        let key = key
        let drafts = drafts
        let typed = pressed ?? drafts.text(key)
        let line = CommRules.message(from: typed)
        guard !line.isEmpty, CommRules.length(of: typed) <= CommRules.maxChars else { return }
        DictationEngine.shared.stop()
        let question = pressed == nil ? ownWordsQuestion : nil
        let session = agent.sessionId
        let client = client
        Task { @MainActor in
            if let question {
                let words = await AnswerBox.answerInOwnWords(
                    text: line, question: question, session: session, client: client)
                refused = words
                guard words.isEmpty else { return }
                dismissedAsk = ""
            } else {
                let result = await AnswerBox.queue(
                    client: client, action: PhoneActions.reply,
                    fields: ["session_id": session, "text": line], scope: session)
                refused = result.ok ? "" : result.detail
                guard result.ok else { return }
            }
            if pressed == nil { drafts.sent(key, text: typed, paths: []) }
        }
    }

    private func interrupt() {
        let session = agent.sessionId
        let client = client
        Task { @MainActor in
            let result = await client.post(
                action: PhoneActions.terminalInput,
                fields: ["session_id": session,
                         "bytes": Data(CommRules.stopKey.utf8).base64EncodedString()])
            if !result.ok { refused = result.detail }
        }
    }

    /// A message the Mac turned down comes back into the field with why.
    private func takeNote() {
        guard let queued = client.queueNote(for: agent.sessionId),
              queued.isAnswer else { return }
        client.keepRefusedWords(queued, agent: agent)
        // The field says the reason beside words that came back; said here
        // only where the field is not drawn or nothing came back.
        refused = ask == .none && drafts.draft(key).reason == queued.text ? "" : queued.text
        client.readQueueNote(for: agent.sessionId)
    }

    /// The old reply box's words, moved once: on disk in the draft store
    /// before the old place is emptied.
    private func adoptOldDraft() {
        drafts.adopt(retainedReply, key: key)
    }
}

extension PhoneClient {
    /// The typed words of a press the Mac turned down, back in the agent's
    /// chat field. Called by every reader of the note before it is read, so
    /// the sheet's answer box cannot take the note and lose the words. An
    /// offered reply's own label is not typed words.
    func keepRefusedWords(_ queued: QueueNote, agent: Agent) {
        guard let receipt = receipts.receipts.first(where: { $0.id == queued.id })
        else { return }
        openChatDrafts()
        var words = receipt.fields["other_text"] ?? ""
        if queued.action == PhoneActions.reply {
            let text = receipt.fields["text"] ?? ""
            if !agent.replyOptions.contains(text) { words = text }
        }
        guard !words.isEmpty else { return }
        chatDrafts.restoreOnce(receipt.id, text: words, reason: queued.text,
                               to: ChatDrafts.agentKey(agent.sessionId))
    }
}

extension ChatDrafts {
    /// The agent sheet's old reply box, moved here: written to disk first,
    /// emptied only after. Kept where no pairing lets the store write.
    func adopt(_ old: PhoneReplyDraft?, key: String) {
        guard let old, !old.text.isEmpty, canWrite else { return }
        restore(text: old.text, paths: [], reason: "", to: key)
        flushNow()
        old.text = ""
    }
}

/// A run of consecutive tool calls folded into one dim line —
/// `⚙ 5 tool calls · Bash ×3, Read, Grep`. A tap opens the calls, each
/// still its own `ConversationTurnRow` whose tap shows its brief and result.
struct ConversationRunRow: View {
    let tools: [ConversationTurn]
    /// The speaker's name above the run when it opens one; empty mid-run.
    var header: String = ""
    let open: Bool
    let nickname: String
    let expanded: Set<Int>
    let result: (ConversationTurn) -> ConversationTurn?
    let onToggleRun: () -> Void
    let onToggleTool: (Int) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if !header.isEmpty { ChatAgentHeader(name: header).padding(.top, 6) }
            DecryptButton(action: onToggleRun) {
                ChatStepsPill(line: ConversationFold.summary(tools), open: open)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(ConversationFold.spoken(tools))
            .accessibilityHint(open ? "Hides the calls" : "Shows the calls")
            if open {
                VStack(alignment: .leading, spacing: 10) {
                    ForEach(tools) { tool in
                        ConversationTurnRow(
                            turn: tool,
                            nickname: nickname,
                            expanded: expanded.contains(tool.seq),
                            result: result(tool),
                            onToggle: { onToggleTool(tool.seq) }
                        )
                    }
                }
                .padding(.leading, 12)
            }
        }
        .fixedSize(horizontal: false, vertical: true)
    }
}

struct ConversationTurnRow: View {
    let turn: ConversationTurn
    let nickname: String
    /// The speaker's name above a run of the agent's turns; empty mid-run.
    var header: String = ""
    /// When a reply that arrived while the chat was open came in: it types
    /// itself in, in the cyber green, then settles into markdown.
    var typingSince: Date? = nil
    let expanded: Bool
    let result: ConversationTurn?
    let onToggle: () -> Void
    /// Opens the picture sheet on one picture; nil where no sheet can
    /// open, and then no chips are drawn.
    var onImage: ((String) -> Void)? = nil
    /// Where the pictures are asked for: with both, the pictures a message
    /// names (the agent's, and the photos the person sent) show as
    /// thumbnails under it (`ChatThumbnails`); without, as name chips.
    var client: PhoneClient? = nil
    var sessionId = ""

    var body: some View {
        let drawn = (turn.kind == "agent" || turn.kind == "user") && onImage != nil
        // The pictures the person sent sit above their words; any other
        // picture a message names stays under it.
        let sent = drawn && turn.kind == "user" ? SentPictures.split(turn.text).pictures : []
        let named = drawn ? ImageLinks.paths(in: turn.kind == "user"
            ? ImageLinks.withoutAttachedTail(turn.text) : turn.text) : []
        VStack(alignment: .leading, spacing: 6) {
            pictures(sent, sent: true)
            if turn.kind != "user" || sent.isEmpty
                || !ImageLinks.withoutAttachedTail(turn.text).isEmpty {
                message
            }
            pictures(named, sent: false)
        }
        .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder private func pictures(_ paths: [String], sent: Bool) -> some View {
        if !paths.isEmpty, let onImage {
            if let client, !sessionId.isEmpty {
                ChatThumbnails(client: client, sessionId: sessionId, paths: paths,
                               trailing: turn.kind == "user", sent: sent, onOpen: onImage)
            } else {
                ConversationImageChips(paths: paths, sent: sent, onOpen: { onImage(paths[$0]) })
            }
        }
    }

    private var message: some View {
        let clock = ConversationRows.clock(turn.ts)
        // The chat's words carry no clock, as in the Claude app; a tool line
        // and a note keep theirs.
        let clocked = turn.kind != "user" && turn.kind != "agent"
        return VStack(alignment: .leading, spacing: 4) {
            if turn.kind == "tool", !header.isEmpty {
                ChatAgentHeader(name: header).padding(.top, 6)
            }
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                rowBody
                Spacer(minLength: clocked ? 8 : 0)
                if clocked, !clock.isEmpty {
                    Text(clock)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                }
            }
            if expanded, let result {
                Text(ConversationRows.resultLine(result))
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }
        }
        .fixedSize(horizontal: false, vertical: true)
        .accessibilityElement(children: .combine)
        .accessibilityLabel(spokenRow)
    }

    /// A message with pictures says so and reads the words alone.
    private var spokenRow: String {
        if turn.kind == "user" {
            let split = SentPictures.split(turn.text)
            if !split.pictures.isEmpty {
                return SentPictures.spoken(pictures: split.pictures.count, words: split.words)
            }
        }
        return ConversationRows.spoken(turn, nickname: nickname)
    }

    @ViewBuilder private var rowBody: some View {
        switch turn.kind {
        case "user":
            // The person's words in a soft bubble on the right (the Claude
            // app's shape), rendered like the agent's turns: a prompt is
            // often a pasted plan or handoff, and verbatim it reads as
            // asterisks and fences.
            HStack {
                Spacer(minLength: 44)
                MarkdownText(source: ImageLinks.withoutAttachedTail(turn.text), base: 13, mono: true)
                    .equatable()
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 10)
                    .background(RoundedRectangle(cornerRadius: 18, style: .continuous)
                        .fill(CommPhoneLook.personFill))
            }
        case "agent":
            VStack(alignment: .leading, spacing: 6) {
                if !header.isEmpty { ChatAgentHeader(name: header).padding(.top, 6) }
                // A reply that arrived while open fades in whole
                // (`CommPhoneArrival`); history is simply there.
                MarkdownText(source: turn.text, base: 13, mono: true)
                    .equatable()
                    .foregroundStyle(Theme.text)
                    .modifier(CommPhoneArrival(arrived: typingSince, edged: false))
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        case "tool":
            DecryptButton(action: onToggle) {
                Text(ConversationRows.toolLine(turn))
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .buttonStyle(.plain)
            if expanded {
                Text(turn.brief)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }
        case "result":
            EmptyView()
        case "note":
            Text(turn.text)
                .font(Theme.mono(12))
                .italic()
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
        default:
            Text(turn.text)
                .font(Theme.mono(12))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

/// The pictures an agent's message names, as a row of chips under it
/// (`ImageLinks`). A tap opens the picture sheet on that one picture, and
/// only a tapped picture is ever asked of the Mac. Drawn outside the message's own
/// combined accessibility element, so each chip is its own button.
struct ConversationImageChips: View {
    let paths: [String]
    var sent = false
    let onOpen: (Int) -> Void

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(Array(paths.enumerated()), id: \.offset) { pair in
                    DecryptButton(action: {
                        // Put the reply keyboard away first: UIKit would
                        // hand focus back when the picture closes, and the
                        // rising keyboard scrolls the page to the bottom.
                        UIApplication.shared.sendAction(
                            #selector(UIResponder.resignFirstResponder),
                            to: nil, from: nil, for: nil)
                        onOpen(pair.offset)
                    }) {
                        HStack(spacing: 6) {
                            Image(systemName: "photo")
                                .font(Theme.mono(11))
                                .accessibilityHidden(true)
                            Text(sent ? "Picture" : ImageLinks.name(pair.element))
                                .font(Theme.mono(11))
                        }
                        .foregroundStyle(Theme.phosphor)
                        .padding(.horizontal, 10)
                        .frame(minHeight: 44)
                        .overlay(RoundedRectangle(cornerRadius: 6)
                            .stroke(Theme.hair, lineWidth: 1))
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(ChatThumbnail.label(path: pair.element, sent: sent))
                    .accessibilityHint(sent ? "" : pair.element)
                }
            }
        }
    }
}

/// A picture from the Mac as a `UIImage`: an animated GIF becomes an
/// animated image (at most 300 frames), everything else decodes as it is.
enum PreviewPicture: Sendable {
    /// All frames of an animation together, decoded — the Mac's own
    /// `GIF_MAX_TOTAL_PIXELS`, held here too so an older Mac cannot exceed it.
    nonisolated static let maxAnimatedPixels = 40_000_000

    nonisolated static func image(_ preview: ImagePreview) -> UIImage? {
        guard let data = preview.pictureData else { return nil }
        if preview.format == "gif",
           let source = CGImageSourceCreateWithData(data as CFData, nil),
           CGImageSourceGetCount(source) > 1 {
            var frames: [UIImage] = []
            var total = 0.0
            var pixels = 0
            // Each frame is decoded at most 1024 pixels long, whatever the
            // file says: a phone screen needs no more.
            let options = [kCGImageSourceCreateThumbnailFromImageAlways: true,
                           kCGImageSourceThumbnailMaxPixelSize: 1024] as CFDictionary
            for i in 0..<min(CGImageSourceGetCount(source), 300) {
                guard let frame = CGImageSourceCreateThumbnailAtIndex(source, i, options) else { continue }
                // Every frame stays decoded while it plays: past the budget
                // the phone shows the first frame instead of running out.
                pixels += frame.width * frame.height
                if pixels > maxAnimatedPixels { frames = []; break }
                let props = CGImageSourceCopyPropertiesAtIndex(source, i, nil) as? [CFString: Any]
                let gif = props?[kCGImagePropertyGIFDictionary] as? [CFString: Any]
                let delay = (gif?[kCGImagePropertyGIFUnclampedDelayTime] as? Double)
                    ?? (gif?[kCGImagePropertyGIFDelayTime] as? Double) ?? 0.1
                total += max(delay, 0.02)
                frames.append(UIImage(cgImage: frame))
            }
            if frames.count > 1 { return UIImage.animatedImage(with: frames, duration: total) }
        }
        return UIImage(data: data)
    }
}

/// Pinch to zoom, double-tap to zoom in or back to fit, and an animated
/// GIF still moves: a `UIScrollView` around a `UIImageView`, which SwiftUI's
/// own `Image` cannot do.
struct ZoomablePicture: UIViewRepresentable {
    let image: UIImage
    let spoken: String

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeUIView(context: Context) -> UIScrollView {
        let scroll = UIScrollView()
        scroll.minimumZoomScale = 1
        scroll.maximumZoomScale = 6
        scroll.showsHorizontalScrollIndicator = false
        scroll.showsVerticalScrollIndicator = false
        scroll.delegate = context.coordinator
        scroll.backgroundColor = .clear
        let view = UIImageView(image: image)
        view.contentMode = .scaleAspectFit
        view.frame = scroll.bounds
        view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        view.accessibilityIgnoresInvertColors = true
        scroll.addSubview(view)
        context.coordinator.imageView = view
        let tap = UITapGestureRecognizer(target: context.coordinator,
                                         action: #selector(Coordinator.doubleTap(_:)))
        tap.numberOfTapsRequired = 2
        scroll.addGestureRecognizer(tap)
        scroll.isAccessibilityElement = true
        scroll.accessibilityTraits = .image
        scroll.accessibilityLabel = spoken
        return scroll
    }

    func updateUIView(_ scroll: UIScrollView, context: Context) {
        scroll.accessibilityLabel = spoken
        guard context.coordinator.imageView?.image !== image else { return }
        scroll.setZoomScale(1, animated: false)
        context.coordinator.imageView?.image = image
    }

    final class Coordinator: NSObject, UIScrollViewDelegate {
        weak var imageView: UIImageView?

        func viewForZooming(in scrollView: UIScrollView) -> UIView? { imageView }

        @objc func doubleTap(_ tap: UITapGestureRecognizer) {
            guard let scroll = tap.view as? UIScrollView else { return }
            if scroll.zoomScale > 1.01 {
                scroll.setZoomScale(1, animated: true)
            } else {
                let point = tap.location(in: imageView)
                let size = CGSize(width: scroll.bounds.width / 2.5,
                                  height: scroll.bounds.height / 2.5)
                scroll.zoom(to: CGRect(x: point.x - size.width / 2,
                                       y: point.y - size.height / 2,
                                       width: size.width, height: size.height),
                            animated: true)
            }
        }
    }
}

/// One picture a chip opened: which session's project, which path.
struct PicturePick: Identifiable, Equatable {
    let sessionId: String
    let path: String
    /// One the person sent: shown with no path and no file name.
    var sent = false
    var id: String { sessionId + "/" + path }
}

/// The picture full screen, presented by the conversation that opened it
/// rather than pushed onto the phone's one sheet trail: a rung on that
/// trail replaces the agent screen, which comes back rebuilt on Main at
/// the top. The X returns to the conversation untouched; pinch to zoom.
struct PicturePopup: View {
    @ObservedObject var client: PhoneClient
    let pick: PicturePick
    /// The look of the page the picture was opened from.
    var app: ColorScheme = .dark
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        ZStack(alignment: .topTrailing) {
            Color.black.ignoresSafeArea()
            PhoneImageSheetView(client: client, sessionId: pick.sessionId, path: pick.path,
                                sent: pick.sent)
                .padding(.top, 52)
            close
                .padding(.trailing, 14)
                .padding(.top, 6)
        }
        .onAppear {
            PhoneAnalytics.shared.chatPictureOpened(from: pick.sent ? "person" : "agent")
        }
        // A full-size picture stays dark on a light phone.
        .environment(\.colorScheme, .dark)
        .lookDarkPage()
    }

    /// Solid and light on a light phone; white on the picture in dark.
    @ViewBuilder
    private var close: some View {
        if app == .light {
            LookRoundButton(symbol: "xmark", label: "Close picture") { dismiss() }
                .lookBarsOverDark(app: app)
        } else {
            DecryptButton(action: { dismiss() }) {
                Image(systemName: "xmark")
                    .font(Theme.mono(17, weight: .semibold))
                    .foregroundStyle(Color.white)
                    .frame(width: 44, height: 44)
                    .background(Circle().fill(Color.white.opacity(0.16)))
                    .contentShape(Circle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Close picture")
        }
    }
}

private struct PicturePopupPresenter: ViewModifier {
    @Binding var pick: PicturePick?
    @ObservedObject var client: PhoneClient
    @Environment(\.colorScheme) private var scheme

    func body(content: Content) -> some View {
        content.fullScreenCover(item: $pick) {
            PicturePopup(client: client, pick: $0, app: scheme)
        }
    }
}

extension View {
    /// Presents a picture full screen over this view, leaving this view mounted.
    func picturePopup(_ pick: Binding<PicturePick?>, client: PhoneClient) -> some View {
        modifier(PicturePopupPresenter(pick: pick, client: client))
    }
}

/// The pictures a message names, small, in a row under it: each asks the
/// Mac for its picture once it shows (`PhoneClient.imagePreview`, held a
/// day in memory on this phone and never saved), and a tap opens it full
/// screen. A picture the Mac will not show keeps its name on a plain tile,
/// and the tap says why. The person's own sit on the right, under their
/// bubble.
struct ChatThumbnails: View {
    @ObservedObject var client: PhoneClient
    let sessionId: String
    let paths: [String]
    var trailing = false
    var sent = false
    let onOpen: (String) -> Void

    var body: some View {
        ViewThatFits(in: .horizontal) {
            row
            ScrollView(.horizontal, showsIndicators: false) { row }
        }
        .frame(maxWidth: .infinity, alignment: trailing ? .trailing : .leading)
    }

    private var row: some View {
        HStack(spacing: 8) {
            ForEach(paths, id: \.self) { path in
                ChatThumbnail(client: client, sessionId: sessionId, path: path, sent: sent,
                              onOpen: onOpen)
            }
        }
    }
}

struct ChatThumbnail: View {
    @ObservedObject var client: PhoneClient
    let sessionId: String
    let path: String
    var sent = false
    let onOpen: (String) -> Void
    @State private var picture: UIImage?
    @State private var refusal: String?

    static let side: CGFloat = 104
    static let goneWords = "This picture is no longer on the Mac"

    /// What a tile is called: a picture the person sent carries no name.
    static func label(path: String, sent: Bool) -> String {
        sent ? "Open the picture you sent" : "Open picture \(ImageLinks.name(path))"
    }

    /// The words on a refused tile of a sent picture, `""` for a plain mark;
    /// nil for any other tile, which keeps its name.
    static func refusedWords(_ reason: String, sent: Bool) -> String? {
        guard sent else { return nil }
        // `image_preview.MISSING`.
        return reason.hasPrefix("Not there any more") ? goneWords : ""
    }

    var body: some View {
        DecryptButton(action: {
            // Put the reply keyboard away first, as the chips do.
            UIApplication.shared.sendAction(
                #selector(UIResponder.resignFirstResponder),
                to: nil, from: nil, for: nil)
            onOpen(path)
        }) {
            ZStack {
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill(Theme.well)
                if let picture {
                    Image(uiImage: picture)
                        .resizable()
                        .scaledToFill()
                        .frame(width: Self.side, height: Self.side)
                        .accessibilityHidden(true)
                } else {
                    let words = refusal.flatMap { Self.refusedWords($0, sent: sent) }
                        ?? (sent ? "" : ImageLinks.name(path))
                    VStack(spacing: 6) {
                        Image(systemName: refusal != nil ? "photo.badge.exclamationmark" : "photo")
                            .font(Theme.mono(18))
                            .accessibilityHidden(true)
                        if !words.isEmpty {
                            Text(words)
                                .font(Theme.mono(9))
                                .minimumScaleFactor(0.7)
                                .multilineTextAlignment(.center)
                        }
                    }
                    .foregroundStyle(Theme.dim)
                    .padding(6)
                }
            }
            .frame(width: Self.side, height: Self.side)
            .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous)
                .stroke(Theme.hair, lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(refusal.flatMap { Self.refusedWords($0, sent: sent) }
            .flatMap { $0.isEmpty ? nil : $0 } ?? Self.label(path: path, sent: sent))
        .task(id: sessionId + "|" + path) { await load() }
    }

    private func load() async {
        let preview: ImagePreview?
        if let held = client.cachedImage(session: sessionId, path: path) {
            preview = held
        } else {
            preview = await client.imagePreview(session: sessionId, path: path)
        }
        guard let preview, !Task.isCancelled else { return }
        guard preview.available else { refusal = preview.reason; return }
        // A person is waiting for it, and the phone's saves fill the utility lane.
        picture = await Task.detached(priority: .userInitiated) {
            ChatThumbnail.small(preview)
        }.value
    }

    /// The first frame, at most 312 pixels long: a tile needs no more.
    nonisolated static func small(_ preview: ImagePreview) -> UIImage? {
        guard let data = preview.pictureData,
              let source = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
        let options = [kCGImageSourceCreateThumbnailFromImageAlways: true,
                       kCGImageSourceCreateThumbnailWithTransform: true,
                       kCGImageSourceThumbnailMaxPixelSize: 312] as CFDictionary
        guard let frame = CGImageSourceCreateThumbnailAtIndex(source, 0, options) else { return nil }
        return UIImage(cgImage: frame)
    }
}

/// The picture sheet: the one picture that was tapped, the Mac's facts
/// about the file and what was shrunk. It is asked of the Mac when the sheet
/// opens and at no other time; the phone keeps it in memory only, for a day
/// at most (`PhoneClient.cachedImage`), and offers no way to save it.
struct PhoneImageSheetView: View {
    @ObservedObject var client: PhoneClient
    let sessionId: String
    let path: String
    var sent = false
    @State private var preview: ImagePreview?
    @State private var picture: UIImage?
    @State private var failed = false

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if !sent {
                Text(path)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            content
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            facts
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .task(id: path) { await load() }
    }

    @ViewBuilder private var content: some View {
        if let picture, let preview {
            ZoomablePicture(image: picture, spoken: ImagePreviewWords.spoken(preview, sent: sent))
        } else if let preview, !preview.available {
            let gone = ChatThumbnail.refusedWords(preview.reason, sent: sent) ?? ""
            message(!gone.isEmpty ? gone
                    : preview.reason.isEmpty ? "The Mac could not show this picture" : preview.reason,
                    retry: false)
        } else if preview != nil {
            message("The phone could not draw this picture", retry: false)
        } else if failed {
            message("No answer from the Mac", retry: true)
        } else {
            Text("// asking the Mac…")
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
        }
    }

    private func message(_ words: String, retry: Bool) -> some View {
        VStack(spacing: 12) {
            Text(words)
                .font(Theme.mono(12))
                .foregroundStyle(Theme.dim)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
            if retry {
                DecryptButton(action: { Task { await load() } }) {
                    Text("Try again")
                        .font(Theme.mono(12))
                        .frame(minHeight: 44)
                }
                .buttonStyle(.plain)
                .foregroundStyle(Theme.phosphor)
            }
        }
        .padding(20)
    }

    @ViewBuilder private var facts: some View {
        if let preview, preview.available {
            VStack(alignment: .leading, spacing: 4) {
                Text(ImagePreviewWords.meta(preview))
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
                let reduced = ImagePreviewWords.reducedLine(preview)
                if !reduced.isEmpty {
                    Text(reduced)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    private func load() async {
        failed = false
        if preview == nil, let held = client.cachedImage(session: sessionId, path: path) {
            await accept(held)
            return
        }
        guard let fresh = await client.imagePreview(session: sessionId, path: path) else {
            if !Task.isCancelled, preview == nil { failed = true }
            return
        }
        await accept(fresh)
    }

    /// Decoding (an animation's every frame) happens off the main actor.
    private func accept(_ fresh: ImagePreview) async {
        let drawn = await Task.detached(priority: .userInitiated) {
            PreviewPicture.image(fresh)
        }.value
        preview = fresh
        picture = drawn
    }
}
