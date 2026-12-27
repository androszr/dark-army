import AppKit
import SwiftUI

/// Where a card's messages stand and how wide their column is.
enum CardMessagesRule {
    /// From this width of the window on they stand beside the page; below it
    /// they lie over it when their button is pressed.
    static let besideFrom: CGFloat = 1000
    static let standard: CGFloat = 320
    static let least: CGFloat = 280
    static let most: CGFloat = 480
    static let widthKey = "cardMessagesWidth"

    static func beside(_ window: CGFloat) -> Bool { window >= besideFrom }

    /// A width as remembered: one that is missing or odd reads as the
    /// standard.
    static func stored(_ value: Any?) -> CGFloat {
        guard let width = (value as? NSNumber).map({ CGFloat($0.doubleValue) }),
              width.isFinite, width >= least, width <= most else { return standard }
        return width
    }

    static func dragged(from start: CGFloat, by x: CGFloat) -> CGFloat {
        min(most, max(least, start - x))
    }

    /// The daemon types a message on one line: a break in it is a space.
    static func oneLine(_ text: String) -> String {
        text.split(whereSeparator: \.isNewline)
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { !$0.isEmpty }
            .joined(separator: " ")
    }
}

// A card's messages: their column, its rows and the field that writes.

extension CardWindowView {
    var threadFetchKey: String {
        "\(live?.id ?? "")-\(live?.threadCount ?? 0)"
    }

    // MARK: - Where they stand

    var messagesBeside: Bool { CardMessagesRule.beside(windowWidth) }

    /// Whether the messages are on screen now. The form has the whole window.
    var messagesVisible: Bool {
        guard model.page != .edit else { return false }
        return messagesBeside ? model.messagesShown : model.messagesOver
    }

    /// Something arrived that was not on screen.
    var messagesFresh: Bool {
        !(messagesVisible && reader.atBottom)
            && max(live?.threadCount ?? 0, thread.count) > model.messagesSeen
    }

    func toggleMessages() {
        if messagesBeside {
            model.messagesShown.toggle()
        } else {
            model.messagesOver.toggle()
        }
        noteMessagesSeen()
    }

    func noteMessagesSeen() {
        guard messagesVisible, reader.atBottom else { return }
        model.messagesSeen = max(model.messagesSeen, live?.threadCount ?? 0, thread.count)
    }

    /// The column beside the page, with the edge that widens and folds it.
    var messagesColumn: some View {
        HStack(spacing: 0) {
            MessagesEdge(width: $messagesWidth) { model.messagesShown = false }
            conversation
        }
        .frame(width: messagesWidth)
    }

    /// The same over the page, in a window too narrow for both.
    var messagesFloat: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        return conversation
            .frame(width: min(messagesWidth, max(0, windowWidth - 40)))
            .background(shape.fill(Look.canvas))
            .overlay(shape.strokeBorder(Look.line, lineWidth: 1))
            .clipShape(shape)
            .shadow(color: .black.opacity(0.35), radius: 18, y: 6)
            .padding(.trailing, 12)
            .padding(.bottom, 12)
    }

    private var conversation: some View {
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                Text("Conversation")
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .accessibilityAddTraits(.isHeader)
                Spacer(minLength: 8)
                if !thread.isEmpty {
                    Text(thread.count == 1 ? "1 message" : "\(thread.count) messages")
                        .lookFont(.fine)
                        .monospacedDigit()
                        .foregroundStyle(Look.muted)
                }
            }
            .padding(.horizontal, 14)
            .frame(height: Look.Size.group)
            Rectangle().fill(Look.line).frame(height: 1)
            messageList
            writeField
                .padding(12)
        }
    }

    // MARK: - The list

    private static let foot = "card.messages.foot"

    @ViewBuilder
    private var messageList: some View {
        if thread.isEmpty {
            LookEmptyPage(symbol: "bubble.left.and.bubble.right", title: "No messages yet",
                          detail: "What you write here goes to the agent on this card.")
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else {
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        ForEach(thread) { message in
                            threadRow(message)
                                .background(CommPlaceMark(keeper: keeper))
                        }
                        Color.clear.frame(height: 1).id(Self.foot)
                            .onAppear {
                                if #unavailable(macOS 15) { reader.reached() }
                            }
                            .onDisappear {
                                if #unavailable(macOS 15) { reader.left() }
                            }
                    }
                    .padding(14)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(CommPlaceProbe(keeper: keeper))
                }
                .defaultScrollAnchor(.bottom)
                .modifier(CommFollowsBottom(atBottom: reader.atBottomBinding,
                                            unseen: reader.unseenBinding, keeper: keeper) {
                    proxy.scrollTo(Self.foot, anchor: .bottom)
                })
                .onAppear {
                    keeper.reading = { [reader] in !reader.atBottom }
                    reader.jump = {
                        keeper.release()
                        reader.reached()
                        proxy.scrollTo(Self.foot, anchor: .bottom)
                    }
                    proxy.scrollTo(Self.foot, anchor: .bottom)
                }
                .onChange(of: thread.count) { old, new in
                    if reader.atBottom {
                        proxy.scrollTo(Self.foot, anchor: .bottom)
                    } else if new > old {
                        reader.unseen += new - old
                    }
                }
                .overlay(alignment: .bottom) { NewMessages(reader: reader) }
            }
        }
    }

    /// One message: who, when and the words. The person's own stand at the
    /// right; a goal's post (`daemon_goal_thread.py`) wears its writer's face
    /// and the daemon's words about who it woke.
    @ViewBuilder
    func threadRow(_ msg: CardMessage) -> some View {
        if GoalThreadRule.isPost(via: msg.via, kind: msg.kind) {
            goalPostRow(msg)
        } else if msg.kind == "question" {
            VStack(alignment: .trailing, spacing: 4) {
                Text(msg.text)
                    .lookFont(.body)
                    .foregroundStyle(Look.text)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 12)
                    .padding(.vertical, 8)
                    .background(RoundedRectangle(cornerRadius: Look.Radius.card,
                                                 style: .continuous).fill(Look.raised))
                note(msg.via == "terminal"
                     ? "typed into the session's terminal" : "asked", msg)
            }
            .frame(maxWidth: .infinity, alignment: .trailing)
            .padding(.leading, 40)
            .accessibilityElement(children: .combine)
            .accessibilityLabel("You asked: " + msg.text)
        } else if msg.kind == "answer" {
            VStack(alignment: .leading, spacing: 6) {
                writer(msg.authorName.isEmpty ? msg.author : msg.authorName, msg)
                messageBody(msg.text)
                if msg.via == "consultant" { note(consultantCaption, nil) }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        } else {
            Text(msg.text)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
        }
    }

    /// One post on a goal card's thread, with the daemon's `delivery` line
    /// verbatim under it (who it woke, who it only told).
    @ViewBuilder
    func goalPostRow(_ msg: CardMessage) -> some View {
        let isPerson = GoalThreadRule.isPerson(author: msg.author)
        let name = GoalThreadRule.name(author: msg.author, authorName: msg.authorName)
        VStack(alignment: .leading, spacing: 6) {
            writer(name, msg, said: GoalThreadRule.verb, face: !isPerson)
            messageBody(msg.text)
            if !msg.delivery.isEmpty { note(msg.delivery, nil) }
        }
        .padding(.vertical, 10)
        .padding(.leading, 14)
        .padding(.trailing, 12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Look.card)
        .overlay(alignment: .leading) {
            Rectangle().fill(isPerson ? Look.muted : Look.accent).frame(width: 3)
        }
        .clipShape(RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous))
    }

    private func writer(_ name: String, _ msg: CardMessage, said: String = "",
                        face: Bool = true) -> some View {
        HStack(spacing: 7) {
            if face {
                LookFace(slug: Cast.character(forNickname: name), state: .quiet, size: 20)
                    .accessibilityHidden(true)
            }
            Text(name).lookFont(.detail, .semibold).foregroundStyle(Look.text)
            if !said.isEmpty {
                Text(said).lookFont(.fine).foregroundStyle(Look.muted)
            }
            when(msg)
            Spacer(minLength: 0)
        }
    }

    @ViewBuilder
    private func when(_ msg: CardMessage) -> some View {
        if msg.createdAt > 0 {
            Text(Date(timeIntervalSince1970: msg.createdAt),
                 format: .dateTime.month(.abbreviated).day().hour().minute())
                .lookFont(.fine)
                .monospacedDigit()
                .foregroundStyle(Look.muted)
        }
    }

    private func note(_ words: String, _ msg: CardMessage?) -> some View {
        HStack(spacing: 6) {
            Text(words)
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            if let msg { when(msg) }
        }
    }

    /// An agent's words: `Key: value` lines read as label and value, the rest
    /// through the shared `MarkdownText`.
    @ViewBuilder
    func messageBody(_ text: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(Array(CardText.parts(text).enumerated()), id: \.offset) { item in
                switch item.element {
                case .fields(let fields):
                    VStack(alignment: .leading, spacing: 4) {
                        ForEach(Array(fields.enumerated()), id: \.offset) { field in
                            HStack(alignment: .firstTextBaseline, spacing: 10) {
                                Text(field.element.label)
                                    .lookFont(.detail, .semibold)
                                    .foregroundStyle(Look.muted)
                                    .frame(width: 76, alignment: .leading)
                                Text(Markdown.inline(field.element.value))
                                    .lookFont(.body)
                                    .foregroundStyle(Look.text)
                                    .textSelection(.enabled)
                                    .fixedSize(horizontal: false, vertical: true)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                            }
                        }
                    }
                case .markdown(let words):
                    MarkdownText(source: words, base: 13)
                        .equatable()
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
    }

    var consultantCaption: String {
        (live?.sessionId ?? "").isEmpty
            ? "answered by a helper session"
            : "answered by a new session — not the one that did the work"
    }

    // MARK: - Writing

    /// Direct when the bound row is a live claude channel; otherwise a helper.
    var asksViaConsultant: Bool {
        guard let live, live.linkState == "live", !live.sessionId.isEmpty,
              let (row, _) = agent(for: live.sessionId), row.channel,
              row.provider.isEmpty || row.provider == "claude"
        else { return true }
        return false
    }

    /// Whether the field writes to the assistant working this card: every
    /// term is the daemon's own answer, asked again at the press. Else it
    /// asks, and says who answers.
    var messagesTerminal: Bool {
        guard let live, live.linkState == "live", !live.sessionId.isEmpty,
              let (row, _) = agent(for: live.sessionId), row.canMessage
        else { return false }
        return true
    }

    @ViewBuilder
    private var writeField: some View {
        VStack(alignment: .leading, spacing: 6) {
            if messagesTerminal {
                field("Say something to this assistant") { sendToTerminal() }
                    .help("Typed straight onto that terminal's input line \u{2014} the same "
                          + "as typing it there yourself.")
            } else if asksViaConsultant && !board.dispatchEnabled {
                said("Dark Army may not start sessions, so there is no way "
                     + "to ask this card right now.")
            } else {
                said(asksViaConsultant
                     ? "Answered by a helper session, not by whoever is working this card."
                     : "Sent down this session's own channel, for it to read between turns.")
                field("Ask a question about this card") { ask() }
            }
            if !sendNote.isEmpty { said(sendNote) }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func field(_ prompt: String, _ send: @escaping () -> Void) -> some View {
        LookWriteBar(prompt: prompt, text: $model.message,
                     mic: feed.dictation.available ? "card.message" : nil,
                     cancel: nil) { if !sending { send() } }
            .opacity(sending ? 0.6 : 1)
    }

    private func said(_ words: String) -> some View {
        Text(words)
            .lookFont(.fine)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
    }

    func ask() {
        let typed = model.message
        let text = CardMessagesRule.oneLine(typed)
        guard let live, !text.isEmpty else { return }
        let model = self.model
        sending = true
        sendNote = ""
        PanelUsage.shared.cardVerb(.ask, via: .cardWindow, column: live.column, source: live.source)
        Task { @MainActor in
            let result = await client.boardAsk(cardId: live.id, text: text)
            sending = false
            if result.ok {
                // What was typed since then stays.
                if model.message == typed { model.message = "" }
                sendNote = asksViaConsultant
                    ? "Asked — a helper session is starting."
                    : "Asked."
            } else {
                sendNote = result.detail
            }
        }
    }

    /// `ask()`'s shape and another verb. A refusal leaves the typed words
    /// alone: each can be answered by editing them or by waiting.
    func sendToTerminal() {
        let typed = model.message
        let text = CardMessagesRule.oneLine(typed)
        guard let live, !text.isEmpty else { return }
        let model = self.model
        sending = true
        sendNote = ""
        PanelUsage.shared.cardVerb(.message, via: .cardWindow, column: live.column, source: live.source)
        Task { @MainActor in
            let result = await client.boardMessage(cardId: live.id, text: text)
            sending = false
            if result.ok {
                if model.message == typed { model.message = "" }
                sendNote = "Sent."
                await loadThread()
            } else {
                sendNote = result.detail
            }
        }
    }

    func loadThread() async {
        guard let live else { return }
        let id = live.id
        // Held thread for this card first, so a reopen never flashes empty.
        if thread.isEmpty { thread = client.cardHold.thread.value(for: id) ?? [] }
        if let full = await client.boardCard(id) {
            client.cardHold.thread.store(full.messages, for: id)
            if !Task.isCancelled { thread = full.messages }
        }
        noteMessagesSeen()
    }
}

/// The edge of the column: dragged it widens it, pressed twice it folds it.
private struct MessagesEdge: View {
    @Binding var width: CGFloat
    let fold: () -> Void
    @State private var start: CGFloat?
    @State private var over = false

    var body: some View {
        Rectangle()
            .fill(over || start != nil ? Look.accent : Look.line)
            .frame(width: over || start != nil ? 2 : 1)
            .frame(width: 7)
            .contentShape(Rectangle())
            .onHover { over = $0 }
            .gesture(
                DragGesture(minimumDistance: 1, coordinateSpace: .global)
                    .onChanged { drag in
                        let from = start ?? width
                        start = from
                        width = CardMessagesRule.dragged(from: from, by: drag.translation.width)
                    }
                    .onEnded { _ in
                        start = nil
                        UserDefaults.standard.set(Double(width),
                                                  forKey: CardMessagesRule.widthKey)
                    })
            .simultaneousGesture(TapGesture(count: 2).onEnded(fold))
            .help("Drag to widen, double-click to fold")
            .accessibilityLabel("Width of the conversation")
            .accessibilityValue("\(Int(width))")
            .accessibilityAdjustableAction { direction in
                let by: CGFloat = direction == .increment ? -20 : 20
                width = CardMessagesRule.dragged(from: width, by: by)
                UserDefaults.standard.set(Double(width), forKey: CardMessagesRule.widthKey)
            }
    }
}

/// Over the foot of the list while the reader is further up.
private struct NewMessages: View {
    @ObservedObject var reader: CommReader

    var body: some View {
        if !reader.atBottom, reader.unseen > 0 {
            LookVerbButton(verb: LookVerb(id: "newest", title: "New messages",
                                          symbol: "arrow.down", role: .main) {
                reader.jump?()
            })
            .fixedSize()
            .padding(.bottom, 8)
        }
    }
}
