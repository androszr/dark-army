import SwiftUI
import UIKit

/// The Menu tab's Magpie screen: send a link into Magpie's queue on the Mac,
/// or ask its knowledge base a question. The Mac composes every word of
/// state; the phone draws the `magpie` section and sends `magpie_add` /
/// `magpie_ask` (all values strings).
enum MagpieRules {
    static let tooOldLine = "This Mac's Dark Army is too old for Magpie"
    static let missingLine = "Magpie is not installed on the Mac"
    static let offLine =
        "Magpie is switched off — turn on 'Magpie on the phone' in Dark Army's Settings on the Mac"
    static let questionCap = 2000

    /// The unusable state's sentence, or nil when Send and Ask may be drawn.
    static func unavailable(_ s: MagpieSection) -> String? {
        if !s.supported { return tooOldLine }
        if !s.installed { return missingLine }
        if !s.enabled { return offLine }
        return nil
    }

    /// Whether `text` is a link the Mac will take (http or https with a host).
    static func isWebLink(_ text: String) -> Bool {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty, t.count <= 2048,
              t.rangeOfCharacter(from: .whitespacesAndNewlines) == nil,
              let url = URL(string: t), let scheme = url.scheme?.lowercased(),
              scheme == "http" || scheme == "https",
              let host = url.host, !host.isEmpty else { return false }
        return true
    }

    static func stateWord(_ state: String) -> String {
        switch state {
        case "waiting": return "Waiting"
        case "queued": return "Queued"
        case "running": return "Reading"
        case "filed": return "Filed"
        case "failed": return "Failed"
        case "refused": return "Refused"
        default: return state.isEmpty ? "Waiting" : state.capitalized
        }
    }

    static func stateColor(_ state: String) -> Color {
        switch state {
        case "filed": return Theme.phosphor
        case "failed", "refused": return Theme.alarm
        case "running": return Theme.amber
        default: return Theme.dim
        }
    }
}


extension MagpieRules {
    /// The state badge's glyph, beside its word — never colour alone.
    static func stateIcon(_ state: String) -> String {
        switch state {
        case "filed": return "checkmark"
        case "failed", "refused": return "xmark"
        case "running": return "book"
        case "queued": return "tray"
        default: return "clock"
        }
    }

    /// One line under the mode switch saying what the mode does.
    static let sendHint = "Send a link and Magpie reads it into your notes on the Mac."
    static let askHint = "Ask a question and Magpie answers from your notes, with its sources."
}

struct MagpieScreen: View {
    @ObservedObject var client: PhoneClient
    private enum Mode: String, CaseIterable { case send = "Send", ask = "Ask" }

    @State private var mode: Mode = .send
    @State private var link = ""
    @State private var words = ""
    /// Whether the last send landed: true, false, or nil while sending.
    @State private var wordsOk: Bool? = nil
    @State private var sending = false
    @State private var question = ""
    @State private var asking = false
    @State private var askWords = ""
    @State private var pasteboardHasLink = false
    @FocusState private var linkFocused: Bool
    @FocusState private var questionFocused: Bool
    @Environment(\.openURL) private var openURL

    private var section: MagpieSection { client.snapshot.magpie }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            PromptLine(path: "~/magpie")
                .padding(.horizontal, 14)
            if let line = MagpieRules.unavailable(section) {
                unavailableCard(line)
                    .padding(.horizontal, 14)
                Spacer(minLength: 0)
            } else {
                modeSwitch
                    .padding(.horizontal, 14)
                Text(mode == .send ? MagpieRules.sendHint : MagpieRules.askHint)
                    .font(Theme.Text.meta.prose())
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 14)
                switch mode {
                case .send: sendPane
                case .ask: askPane
                }
            }
        }
        .padding(.top, 12)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(Theme.bg)
        .navigationTitle("magpie")
        .navigationBarTitleDisplayMode(.inline)
        .decryptSurface("MagpieScreen")
        .tint(Theme.phosphor)
        .onAppear { pasteboardHasLink = UIPasteboard.general.hasURLs }
        .onReceive(NotificationCenter.default.publisher(
            for: UIApplication.didBecomeActiveNotification)) { _ in
            pasteboardHasLink = UIPasteboard.general.hasURLs
        }
        .task(id: section.running) {
            // While an ask is running, ask the client for a fresh snapshot
            // every three seconds; the task is cancelled on disappear or as
            // soon as nothing is running.
            guard section.running else { return }
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 3_000_000_000)
                if Task.isCancelled { break }
                await client.refreshAfterWrite()
            }
        }
    }

    // MARK: Pieces

    private func unavailableCard(_ line: String) -> some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: "bird")
                .font(Theme.Text.title.prose())
                .foregroundStyle(Theme.amber)
                .accessibilityHidden(true)
            Text(line)
                .font(Theme.Text.body.prose())
                .foregroundStyle(Theme.amber)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Theme.amber.opacity(0.5), lineWidth: 1))
    }

    /// Send and Ask as two halves of one capsule, the picked one filled —
    /// the app's own colours, not the system's grey segmented control.
    private var modeSwitch: some View {
        HStack(spacing: 4) {
            ForEach(Mode.allCases, id: \.self) { m in
                let picked = m == mode
                DecryptButton(action: {
                    mode = m
                    linkFocused = false
                    questionFocused = false
                }) {
                    HStack(spacing: 6) {
                        Image(systemName: m == .send ? "link" : "questionmark.bubble")
                            .accessibilityHidden(true)
                        Text(m.rawValue)
                    }
                    .font(Theme.Text.body.prose(picked ? .semibold : .regular))
                    .foregroundStyle(picked ? Theme.accentInk : Theme.dim)
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .background(Capsule().fill(picked ? Theme.phosphor : Color.clear))
                    .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(m.rawValue)
                .accessibilityAddTraits(picked ? [.isButton, .isSelected] : .isButton)
            }
        }
        .padding(3)
        .frame(minHeight: 50)
        .background(Capsule().fill(Theme.card))
        .overlay(Capsule().strokeBorder(Theme.hair, lineWidth: 1))
    }

    private func sectionHeader(_ title: String, count: Int? = nil) -> some View {
        HStack(spacing: 6) {
            Text(title)
                .font(Theme.Text.micro.mono(.semibold))
                .tracking(0.8)
                .foregroundStyle(Theme.phosphor)
            if let count, count > 0 {
                Text("\(count)")
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.dim)
            }
        }
        .accessibilityAddTraits(.isHeader)
    }

    // MARK: Send

    private var linkReady: Bool { MagpieRules.isWebLink(link) }

    private var sendPane: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                addCard
                VStack(alignment: .leading, spacing: 8) {
                    sectionHeader("RECENT", count: section.sends.count)
                    if section.sends.isEmpty {
                        Text("Links you send show here, with how far Magpie has got with each.")
                            .font(Theme.Text.meta.prose())
                            .foregroundStyle(Theme.faint)
                            .fixedSize(horizontal: false, vertical: true)
                    } else {
                        ForEach(section.sends) { row in sendRow(row) }
                    }
                }
            }
            .padding(.horizontal, 14)
            .padding(.bottom, 20)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    /// The link field, Paste and Send in one raised box.
    private var addCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Image(systemName: "link")
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(linkReady ? Theme.phosphor : Theme.faint)
                    .accessibilityHidden(true)
                TextField("https://…", text: $link)
                    .keyboardType(.URL)
                    .textContentType(.URL)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .submitLabel(.send)
                    .font(Theme.mono(14))
                    .foregroundStyle(Theme.text)
                    .focused($linkFocused)
                    .hidesKeyboard()
                    .onSubmit { send() }
                    .accessibilityLabel("Link to send")
                if !link.isEmpty {
                    DecryptButton(action: { link = "" }) {
                        Image(systemName: "xmark.circle.fill")
                            .font(Theme.Text.body.prose())
                            .foregroundStyle(Theme.faint)
                            .frame(width: 44, height: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Clear the link")
                }
            }
            .padding(.leading, 12)
            .frame(minHeight: 48)
            .background(Theme.bg, in: RoundedRectangle(cornerRadius: 10))
            .overlay(RoundedRectangle(cornerRadius: 10)
                .strokeBorder(linkFocused ? Theme.phosphor : Theme.control, lineWidth: 1))
            if !link.isEmpty && !linkReady {
                Text("That is not a web link — it needs to start with http:// or https://.")
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
            }
            HStack(spacing: 10) {
                if pasteboardHasLink {
                    DecryptButton(action: pasteLink) {
                        Label("Paste link", systemImage: "doc.on.clipboard")
                            .font(Theme.Text.meta.prose(.medium))
                            .frame(maxWidth: .infinity, minHeight: 44)
                    }
                    .buttonStyle(AlarmOutline(variant: .secondary, size: 13))
                }
                DecryptButton(action: send) {
                    Label(sending ? "Sending…" : "Send to Magpie",
                          systemImage: "paperplane.fill")
                        .font(Theme.Text.meta.prose(.semibold))
                        .frame(maxWidth: .infinity, minHeight: 44)
                }
                .buttonStyle(AlarmOutline(variant: .primary, size: 13))
                .disabled(sending || !linkReady)
            }
            if !words.isEmpty {
                HStack(alignment: .top, spacing: 6) {
                    if let ok = wordsOk {
                        Image(systemName: ok ? "checkmark.circle.fill" : "xmark.circle.fill")
                            .foregroundStyle(ok ? Theme.phosphor : Theme.alarm)
                            .accessibilityHidden(true)
                    }
                    Text(words)
                        .foregroundStyle(wordsOk == false ? Theme.alarm : Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .font(Theme.Text.meta.prose())
                .accessibilityElement(children: .combine)
            }
        }
        .padding(12)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Theme.hair, lineWidth: 1))
    }

    private func pasteLink() {
        if let s = UIPasteboard.general.url?.absoluteString
            ?? UIPasteboard.general.string {
            link = s.trimmingCharacters(in: .whitespacesAndNewlines)
        }
    }

    /// One sent link as a card: what it is, where it is from, Magpie's word
    /// on it, and a press that opens the page.
    private func sendRow(_ row: MagpieSend) -> some View {
        let host = URL(string: row.url)?.host ?? row.url
        let color = MagpieRules.stateColor(row.state)
        return DecryptButton(action: {
            if let url = URL(string: row.url), MagpieRules.isWebLink(row.url) { openURL(url) }
        }) {
            HStack(alignment: .top, spacing: 10) {
                Image(systemName: "globe")
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.dim)
                    .frame(width: 22)
                    .padding(.top, 2)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 3) {
                    Text(row.title.isEmpty ? host : row.title)
                        .font(Theme.Text.body.prose(.medium))
                        .foregroundStyle(Theme.text)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                    if !row.title.isEmpty {
                        Text(host)
                            .font(Theme.Text.micro.mono())
                            .foregroundStyle(Theme.dim)
                    }
                    if !row.detail.isEmpty {
                        Text(row.detail)
                            .font(Theme.Text.meta.prose())
                            .foregroundStyle(Theme.dim)
                            .multilineTextAlignment(.leading)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                HStack(spacing: 4) {
                    Image(systemName: MagpieRules.stateIcon(row.state))
                        .accessibilityHidden(true)
                    Text(MagpieRules.stateWord(row.state))
                }
                .font(Theme.Text.micro.mono(.semibold))
                .foregroundStyle(color)
                .padding(.horizontal, 8).padding(.vertical, 4)
                .background(Capsule().fill(color.opacity(0.12)))
                .overlay(Capsule().strokeBorder(color.opacity(0.6), lineWidth: 1))
            }
            .padding(12)
            .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
            .background(Theme.card, in: RoundedRectangle(cornerRadius: 12))
            .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Theme.hair, lineWidth: 1))
            .contentShape(RoundedRectangle(cornerRadius: 12))
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityHint("Opens the page")
        .contextMenu {
            DecryptButton(action: { UIPasteboard.general.string = row.url }) {
                Label("Copy link", systemImage: "doc.on.doc")
            }
        }
    }

    private func send() {
        let url = link.trimmingCharacters(in: .whitespacesAndNewlines)
        guard MagpieRules.isWebLink(url), !sending else { return }
        sending = true
        wordsOk = nil
        words = "Sending to Magpie…"
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.magpieAdd,
                                           fields: ["url": url])
            sending = false
            wordsOk = result.ok
            if result.ok {
                link = ""
                linkFocused = false
                words = result.detail.isEmpty ? "Sent to Magpie." : result.detail
            } else {
                words = result.detail
            }
        }
    }

    // MARK: Ask

    private var askPane: some View {
        VStack(spacing: 8) {
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        if section.asks.isEmpty {
                            askEmpty
                        }
                        // The section is newest first; the chat reads oldest at top.
                        ForEach(Array(section.asks.reversed())) { ask in
                            VStack(alignment: .leading, spacing: 8) {
                                bubbles(ask)
                            }
                            .id(ask.id)
                        }
                    }
                    .padding(.horizontal, 14)
                    .padding(.vertical, 4)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .onAppear {
                    if let id = section.asks.first?.id { proxy.scrollTo(id, anchor: .bottom) }
                }
                .onChange(of: section.asks.first?.id) { _, id in
                    if let id { withAnimation { proxy.scrollTo(id, anchor: .bottom) } }
                }
            }
            if !askWords.isEmpty {
                Text(askWords)
                    .font(Theme.Text.meta.prose())
                    .foregroundStyle(Theme.alarm)
                    .padding(.horizontal, 14)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .fixedSize(horizontal: false, vertical: true)
            }
            composer
        }
    }

    private var askEmpty: some View {
        VStack(spacing: 10) {
            Image(systemName: "bird")
                .font(Theme.Text.display.prose())
                .foregroundStyle(Theme.phosphor.opacity(0.7))
                .accessibilityHidden(true)
            Text("Nothing asked yet")
                .font(Theme.Text.body.prose(.semibold))
                .foregroundStyle(Theme.text)
            Text("Questions and Magpie's answers stay here. Each answer spends Claude usage on the Mac.")
                .font(Theme.Text.meta.prose())
                .foregroundStyle(Theme.dim)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 40)
        .padding(.horizontal, 20)
    }

    private var busy: Bool { asking || section.running }

    private var questionReady: Bool {
        !question.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    private var composer: some View {
        VStack(alignment: .trailing, spacing: 4) {
            HStack(alignment: .bottom, spacing: 8) {
                TextField(busy ? "Magpie is answering…" : "Ask your notes",
                          text: $question, axis: .vertical)
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.text)
                    .focused($questionFocused)
                    .hidesKeyboard()
                    .padding(.horizontal, 14)
                    .padding(.vertical, 11)
                    .frame(minHeight: 44)
                    .background(Theme.card, in: RoundedRectangle(cornerRadius: 22))
                    .overlay(RoundedRectangle(cornerRadius: 22)
                        .strokeBorder(questionFocused ? Theme.phosphor : Theme.control, lineWidth: 1))
                    .disabled(busy)
                    .onChange(of: question) { _, new in
                        if new.count > MagpieRules.questionCap {
                            question = String(new.prefix(MagpieRules.questionCap))
                        }
                    }
                DecryptButton(action: ask) {
                    Image(systemName: "arrow.up")
                        .font(Theme.Text.body.prose(.bold))
                        .foregroundStyle(questionReady && !busy ? Theme.accentInk : Theme.faint)
                        .frame(width: 44, height: 44)
                        .background(Circle().fill(questionReady && !busy ? Theme.phosphor : Theme.card))
                        .overlay(Circle().strokeBorder(Theme.hair, lineWidth: questionReady && !busy ? 0 : 1))
                        .contentShape(Circle())
                }
                .buttonStyle(.plain)
                .disabled(busy || !questionReady)
                .accessibilityLabel("Ask")
            }
            // The cap in words once it is near, never a silent cut.
            if question.count > MagpieRules.questionCap - 200 {
                Text("\(question.count) / \(MagpieRules.questionCap)")
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(question.count >= MagpieRules.questionCap ? Theme.amber : Theme.faint)
            }
        }
        .padding(.horizontal, 14)
        .padding(.bottom, 8)
    }

    private func ask() {
        let q = question.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !q.isEmpty, !busy else { return }
        asking = true
        askWords = ""
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.magpieAsk,
                                           fields: ["question": q])
            asking = false
            if result.ok {
                question = ""
                questionFocused = false
                await client.refreshAfterWrite()
            } else {
                askWords = result.detail
            }
        }
    }

    @ViewBuilder
    private func bubbles(_ ask: MagpieAsk) -> some View {
        HStack {
            Spacer(minLength: 48)
            Text(ask.question)
                .font(Theme.Text.body.prose())
                .foregroundStyle(Theme.text)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 12).padding(.vertical, 9)
                .background(Theme.phosphor.opacity(0.14), in: RoundedRectangle(cornerRadius: 16))
                .overlay(RoundedRectangle(cornerRadius: 16).strokeBorder(Theme.phosphor.opacity(0.45), lineWidth: 1))
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("You asked: \(ask.question)")
        HStack {
            answerBubble(ask)
            Spacer(minLength: 24)
        }
    }

    private func answerBubble(_ ask: MagpieAsk) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 5) {
                Image(systemName: "bird")
                    .accessibilityHidden(true)
                Text("MAGPIE")
                    .tracking(0.8)
            }
            .font(Theme.Text.micro.mono(.semibold))
            .foregroundStyle(Theme.phosphor)
            switch ask.state {
            case "running":
                HStack(spacing: 6) {
                    Image(systemName: "magnifyingglass")
                        .accessibilityHidden(true)
                    Text("Searching your notes…")
                }
                .font(Theme.Text.meta.prose())
                .foregroundStyle(Theme.amber)
            case "failed":
                Text(ask.detail.isEmpty ? "Magpie could not answer." : ask.detail)
                    .font(Theme.Text.meta.prose())
                    .foregroundStyle(Theme.alarm)
                    .fixedSize(horizontal: false, vertical: true)
            default:
                MarkdownText(source: ask.answerMarkdown, base: 14).equatable()
                    .textSelection(.enabled)
                if !ask.sources.isEmpty {
                    Rectangle().fill(Theme.hair).frame(height: 1)
                    VStack(alignment: .leading, spacing: 4) {
                        Text("SOURCES")
                            .font(Theme.Text.micro.mono(.semibold))
                            .tracking(0.8)
                            .foregroundStyle(Theme.faint)
                            .accessibilityAddTraits(.isHeader)
                        ForEach(ask.sources) { s in
                            HStack(alignment: .firstTextBaseline, spacing: 6) {
                                Text("\(s.n)")
                                    .font(Theme.Text.micro.mono(.semibold))
                                    .foregroundStyle(Theme.phosphor)
                                    .frame(minWidth: 16, alignment: .trailing)
                                Text(s.title)
                                    .font(Theme.Text.meta.prose())
                                    .foregroundStyle(Theme.dim)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            .accessibilityElement(children: .combine)
                        }
                    }
                }
                if !ask.notCovered.isEmpty {
                    HStack(alignment: .top, spacing: 6) {
                        Image(systemName: "exclamationmark.triangle")
                            .accessibilityHidden(true)
                        Text("Not covered: " + ask.notCovered.joined(separator: "; "))
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .font(Theme.Text.meta.prose())
                    .foregroundStyle(Theme.amber)
                }
            }
        }
        .padding(12)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 16))
        .overlay(RoundedRectangle(cornerRadius: 16).strokeBorder(Theme.hair, lineWidth: 1))
    }
}
