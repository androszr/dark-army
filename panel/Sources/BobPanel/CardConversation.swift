import AppKit
import SwiftUI

// A card's messages: its thread and the field that writes to the agent.

extension CardWindowView {
    var threadFetchKey: String {
        "\(live?.id ?? "")-\(live?.threadCount ?? 0)"
    }

    /// Direct when the bound row is a live claude channel; otherwise a helper.
    var asksViaConsultant: Bool {
        guard let live, live.linkState == "live", !live.sessionId.isEmpty,
              let (row, _) = agent(for: live.sessionId), row.channel,
              row.provider.isEmpty || row.provider == "claude"
        else { return true }
        return false
    }

    var askLabel: String {
        asksViaConsultant ? "Ask — starts a helper session" : "Ask"
    }

    /// Whether this corner of the sheet is the *message* box rather than the
    /// *ask* box: an assistant is working this card right now, and the daemon
    /// says it could type at it on this card's behalf.
    ///
    /// Every term is the daemon's own answer, re-checked at the press. The
    /// last is the version marker, so against an older daemon the button is
    /// absent rather than drawn and refused.
    var messagesTerminal: Bool {
        guard let live, live.linkState == "live", !live.sessionId.isEmpty,
              let (row, _) = agent(for: live.sessionId), row.canMessage
        else { return false }
        return true
    }

    @ViewBuilder
    var threadSection: some View {
        if live != nil {
            VStack(alignment: .leading, spacing: 8) {
                Text(messagesTerminal
                     ? "Send a message to the session working this card"
                     : "Ask about this card")
                    .font(Theme.Text.body.prose(.semibold))
                    .foregroundStyle(Theme.phosphor)
                ForEach(thread) { msg in
                    threadRow(msg)
                }
                if !sendNote.isEmpty {
                    Text(sendNote)
                        .font(.system(size: 10))
                        .foregroundStyle(Theme.muted)
                }
                if messagesTerminal {
                    messageBox
                } else if asksViaConsultant && !board.dispatchEnabled {
                    Text("Dark Army may not start sessions, so there is no way "
                         + "to ask this card right now.")
                        .font(.system(size: 11))
                        .foregroundStyle(Theme.muted)
                } else {
                    HStack(spacing: 8) {
                        TextField("Ask a question about this card",
                                  text: $model.message, axis: .vertical)
                            .wrappingBox(lines: 1...5)
                            .font(.system(size: 12))
                            .focused($messageFocused)
                            .onSubmit { ask() }
                        if feed.dictation.available {
                            DictateButton(focus: { messageFocused = true })
                        }
                        Button(askLabel) { ask() }
                            .clickable()
                            .controlSize(.small)
                            .disabled(sending || model.message.trimmingCharacters(
                                in: .whitespacesAndNewlines).isEmpty)
                    }
                    // The third of the three strings that have to move
                    // together — heading, button, caption. Two different acts
                    // share this corner of the sheet, so each says which one
                    // it is doing rather than leaving it to be inferred.
                    Text(asksViaConsultant
                         ? "Answered by a helper session, not by whoever is "
                           + "working this card."
                         : "Sent down this session's own channel, for it to "
                           + "read between turns.")
                        .font(.system(size: 10))
                        .foregroundStyle(Theme.muted)
                }
            }
        }
    }

    /// The message box: a disclosure button, then a single-line field with
    /// Send and Cancel. Single-line on purpose — the daemon refuses a message
    /// containing a line break, because `sendText` ends in a newline and the
    /// tail of a two-line message would be typed at a prompt that had already
    /// moved on.
    @ViewBuilder
    var messageBox: some View {
        HStack(spacing: 8) {
            TextField("Say something to this assistant",
                      text: $model.message, axis: .vertical)
                .wrappingBox(lines: 1...5)
                .font(.system(size: 12))
                .focused($messageFocused)
                .onSubmit { sendToTerminal() }
                .onAppear { messageFocused = true }
            if feed.dictation.available {
                DictateButton(focus: { messageFocused = true })
            }
            Button("Send") { sendToTerminal() }
                .clickable()
                .controlSize(.small)
                .disabled(sending || model.message.trimmingCharacters(
                    in: .whitespacesAndNewlines).isEmpty)
        }
        Text("Typed straight onto that terminal's input line \u{2014} the same "
             + "as typing it there yourself.")
            .font(.system(size: 10))
            .foregroundStyle(Theme.muted)
    }

    /// One message as a quiet card: a header (who, which kind, when), then
    /// the words. A reply's `Key: value` lines read as label and value and
    /// the rest through the shared `MarkdownText`; a question is the
    /// person's own words, drawn plain.
    @ViewBuilder
    func threadRow(_ msg: CardMessage) -> some View {
        // A goal's thread (`daemon_goal_thread.py`): a post draws its writer's
        // face and the daemon's own words about who it woke. A held wake's
        // note (`kind == "note"`) takes the muted branch below, and an older
        // panel draws every one of these as that plain muted text.
        if GoalThreadRule.isPost(via: msg.via, kind: msg.kind) {
            goalPostRow(msg)
        } else if msg.kind == "question" || msg.kind == "answer" {
            let asked = msg.kind == "question"
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(asked ? "You"
                         : (msg.authorName.isEmpty ? msg.author : msg.authorName))
                        .font(Theme.Text.meta.prose(.semibold))
                        .foregroundStyle(asked ? Theme.text : Theme.phosphor)
                    Text(asked ? "asked" : "replied")
                        .font(Theme.Text.meta.prose())
                        .foregroundStyle(Theme.muted)
                    Spacer(minLength: 8)
                    if msg.createdAt > 0 {
                        Text(Date(timeIntervalSince1970: msg.createdAt),
                             format: .dateTime.month(.abbreviated).day().hour().minute())
                            .font(Theme.Text.micro.prose())
                            .foregroundStyle(Theme.subtle)
                    }
                }
                if asked {
                    Text(msg.text)
                        .font(Theme.Text.body.prose())
                        .foregroundStyle(Theme.text)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    messageBody(msg.text)
                }
                // Which of the two acts this was. An older daemon writes
                // no `terminal` via and falls straight past this.
                if asked, msg.via == "terminal" {
                    Text("typed into the session's terminal")
                        .font(Theme.Text.micro.prose())
                        .foregroundStyle(Theme.muted)
                }
                if !asked, msg.via == "consultant" {
                    Text(consultantCaption)
                        .font(Theme.Text.micro.prose())
                        .foregroundStyle(Theme.muted)
                }
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 8)
                .fill(asked ? Theme.hair.opacity(0.5) : Theme.card))
            .overlay(alignment: .leading) {
                Rectangle().fill(asked ? Theme.subtle : Theme.phosphor)
                    .frame(width: 2)
            }
        } else {
            Text(msg.text)
                .font(Theme.Text.meta.prose())
                .foregroundStyle(Theme.muted)
        }
    }

    /// One post on a goal card's thread: the writer's face and name, "posted",
    /// the time, the words, and the daemon's `delivery` line verbatim under
    /// them (who it woke, who it only told).
    @ViewBuilder
    func goalPostRow(_ msg: CardMessage) -> some View {
        let isPerson = GoalThreadRule.isPerson(author: msg.author)
        let name = GoalThreadRule.name(author: msg.author,
                                       authorName: msg.authorName)
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .center, spacing: 6) {
                if !isPerson {
                    AvatarView(character: Cast.character(forNickname: name),
                               state: .sleep, size: 20)
                }
                Text(name)
                    .font(Theme.Text.meta.prose(.semibold))
                    .foregroundStyle(isPerson ? Theme.text : Theme.phosphor)
                Text(GoalThreadRule.verb)
                    .font(Theme.Text.meta.prose())
                    .foregroundStyle(Theme.muted)
                Spacer(minLength: 8)
                if msg.createdAt > 0 {
                    Text(Date(timeIntervalSince1970: msg.createdAt),
                         format: .dateTime.month(.abbreviated).day().hour().minute())
                        .font(Theme.Text.micro.prose())
                        .foregroundStyle(Theme.subtle)
                }
            }
            messageBody(msg.text)
            if !msg.delivery.isEmpty {
                Text(msg.delivery)
                    .font(Theme.Text.micro.prose())
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 8).fill(Theme.card))
        .overlay(alignment: .leading) {
            Rectangle().fill(isPerson ? Theme.subtle : Theme.phosphor)
                .frame(width: 2)
        }
    }

    @ViewBuilder
    func messageBody(_ text: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(Array(CardText.parts(text).enumerated()), id: \.offset) { item in
                switch item.element {
                case .fields(let fields):
                    VStack(alignment: .leading, spacing: 4) {
                        ForEach(Array(fields.enumerated()), id: \.offset) { f in
                            HStack(alignment: .firstTextBaseline, spacing: 10) {
                                Text(f.element.label)
                                    .font(Theme.Text.meta.prose(.semibold))
                                    .foregroundStyle(Theme.dim)
                                    .frame(width: 76, alignment: .leading)
                                Text(Markdown.inline(f.element.value))
                                    .font(Theme.Text.body.prose())
                                    .foregroundStyle(Theme.text)
                                    .textSelection(.enabled)
                                    .fixedSize(horizontal: false, vertical: true)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                            }
                        }
                    }
                case .markdown(let md):
                    MarkdownText(source: md, base: 13)
                        .equatable()
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
    }

    var consultantCaption: String {
        let hadSession = !(live?.sessionId ?? "").isEmpty
        return hadSession
            ? "answered by a new session — not the one that did the work"
            : "answered by a helper session"
    }

    func ask() {
        let text = model.message.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let live, !text.isEmpty else { return }
        sending = true
        sendNote = ""
        PanelUsage.shared.cardVerb(.ask, via: .cardWindow, column: live.column, source: live.source)
        Task { @MainActor in
            let result = await client.boardAsk(cardId: live.id, text: text)
            sending = false
            if result.ok {
                model.message = ""
                sendNote = asksViaConsultant
                    ? "Asked — a helper session is starting."
                    : "Asked."
            } else {
                sendNote = result.detail
            }
        }
    }

    /// `ask()`'s shape exactly, and a different verb. On a refusal the typed
    /// text is left alone — every one of the daemon's seven refusals is
    /// something the person can fix by editing what they wrote or by waiting,
    /// and clearing the field would make them type it again.
    func sendToTerminal() {
        let text = model.message.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let live, !text.isEmpty else { return }
        let sentId = live.id
        sending = true
        sendNote = ""
        PanelUsage.shared.cardVerb(.message, via: .cardWindow, column: live.column, source: live.source)
        Task { @MainActor in
            let result = await client.boardMessage(cardId: sentId, text: text)
            sending = false
            if result.ok {
                model.message = ""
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
        // Held thread for this card first, so a swap never shows the last
        // card's messages and a reopen never flashes empty.
        thread = client.cardHold.thread.value(for: id) ?? []
        if let full = await client.boardCard(id) {
            client.cardHold.thread.store(full.messages, for: id)
            if !Task.isCancelled { thread = full.messages }
        }
    }
}
