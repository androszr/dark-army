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

struct MagpieScreen: View {
    @ObservedObject var client: PhoneClient
    private enum Mode: String { case send = "Send", ask = "Ask" }

    @State private var mode: Mode = .send
    @State private var link = ""
    @State private var words = ""
    @State private var sending = false
    @State private var question = ""
    @State private var asking = false
    @State private var askWords = ""
    @State private var pasteboardHasLink = false

    private var section: MagpieSection { client.snapshot.magpie }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            PromptLine(path: "~/magpie")
                .padding(.horizontal, 14)
            if let line = MagpieRules.unavailable(section) {
                Text(line)
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 14)
                Spacer(minLength: 0)
            } else {
                Picker("Magpie", selection: $mode) {
                    Text("Send").tag(Mode.send)
                    Text("Ask").tag(Mode.ask)
                }
                .pickerStyle(.segmented)
                .padding(.horizontal, 14)
                switch mode {
                case .send: sendPane
                case .ask: askPane
                }
            }
        }
        .padding(.vertical, 12)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(Theme.bg)
        .navigationTitle("magpie")
        .navigationBarTitleDisplayMode(.inline)
        .decryptSurface("MagpieScreen")
        .tint(Theme.phosphor)
        .onAppear { pasteboardHasLink = UIPasteboard.general.hasURLs }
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

    // MARK: Send

    private var sendPane: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 8) {
                    TextField("Paste a link", text: $link)
                        .keyboardType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .font(Theme.mono(13))
                        .foregroundStyle(Theme.text)
                        .padding(.horizontal, 8)
                        .frame(minHeight: 44)
                        .overlay(Rectangle().strokeBorder(Theme.control, lineWidth: 1))
                        .hidesKeyboard()
                        .onSubmit { send() }
                    DecryptButton("Send") { send() }
                        .buttonStyle(AlarmOutline(color: Theme.phosphor, size: 12))
                        .disabled(sending || !MagpieRules.isWebLink(link))
                }
                if pasteboardHasLink {
                    DecryptButton("Paste") {
                        if let s = UIPasteboard.general.url?.absoluteString
                            ?? UIPasteboard.general.string {
                            link = s
                        }
                    }
                    .buttonStyle(AlarmOutline(color: Theme.dim, size: 12))
                }
                if !words.isEmpty {
                    Text(words)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
                ForEach(section.sends) { row in sendRow(row) }
            }
            .padding(.horizontal, 14)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func sendRow(_ row: MagpieSend) -> some View {
        let host = URL(string: row.url)?.host ?? row.url
        return HStack(alignment: .top, spacing: 8) {
            VStack(alignment: .leading, spacing: 2) {
                Text(row.title.isEmpty ? host : row.title)
                    .font(Theme.Text.body.prose(.medium))
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
                if !row.title.isEmpty {
                    Text(host).font(Theme.mono(11)).foregroundStyle(Theme.dim)
                }
                if !row.detail.isEmpty {
                    Text(row.detail).font(Theme.mono(11)).foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 4)
            Text(MagpieRules.stateWord(row.state))
                .font(Theme.mono(11, weight: .semibold))
                .foregroundStyle(MagpieRules.stateColor(row.state))
                .padding(.horizontal, 8).padding(.vertical, 3)
                .overlay(Capsule().strokeBorder(MagpieRules.stateColor(row.state), lineWidth: 1))
        }
        .frame(minHeight: 44, alignment: .leading)
        .accessibilityElement(children: .combine)
    }

    private func send() {
        let url = link.trimmingCharacters(in: .whitespacesAndNewlines)
        guard MagpieRules.isWebLink(url), !sending else { return }
        sending = true
        words = "Sending to Magpie…"
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.magpieAdd,
                                           fields: ["url": url])
            sending = false
            if result.ok {
                link = ""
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
                    VStack(alignment: .leading, spacing: 10) {
                        // The section is newest first; the chat reads oldest at top.
                        ForEach(Array(section.asks.reversed())) { ask in
                            bubbles(ask).id(ask.id)
                        }
                    }
                    .padding(.horizontal, 14)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .onChange(of: section.asks.first?.id) { _, id in
                    if let id { withAnimation { proxy.scrollTo(id, anchor: .bottom) } }
                }
            }
            if !askWords.isEmpty {
                Text(askWords)
                    .font(Theme.mono(11)).foregroundStyle(Theme.amber)
                    .padding(.horizontal, 14)
                    .fixedSize(horizontal: false, vertical: true)
            }
            composer
        }
    }

    private var busy: Bool { asking || section.running }

    private var composer: some View {
        HStack(spacing: 8) {
            TextField("Ask your notes", text: $question, axis: .vertical)
                .font(Theme.Text.body.prose())
                .foregroundStyle(Theme.text)
                .padding(.horizontal, 8)
                .frame(minHeight: 44)
                .overlay(Rectangle().strokeBorder(Theme.control, lineWidth: 1))
                .disabled(busy)
                .hidesKeyboard()
                .onChange(of: question) { _, new in
                    if new.count > MagpieRules.questionCap {
                        question = String(new.prefix(MagpieRules.questionCap))
                    }
                }
            DecryptButton("Ask") { ask() }
                .buttonStyle(AlarmOutline(color: Theme.phosphor, size: 12))
                .disabled(busy || question.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }
        .padding(.horizontal, 14)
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
                await client.refreshAfterWrite()
            } else {
                askWords = result.detail
            }
        }
    }

    @ViewBuilder
    private func bubbles(_ ask: MagpieAsk) -> some View {
        HStack {
            Spacer(minLength: 40)
            Text(ask.question)
                .font(Theme.Text.body.prose())
                .foregroundStyle(Theme.text)
                .padding(10)
                .background(Theme.surface, in: RoundedRectangle(cornerRadius: 12))
                .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Theme.phosphor.opacity(0.5), lineWidth: 1))
        }
        HStack {
            answerBubble(ask)
            Spacer(minLength: 40)
        }
    }

    private func answerBubble(_ ask: MagpieAsk) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            switch ask.state {
            case "running":
                Text("Searching your notes…")
                    .font(Theme.mono(11)).foregroundStyle(Theme.amber)
            case "failed":
                Text(ask.detail.isEmpty ? "Magpie could not answer." : ask.detail)
                    .font(Theme.mono(11)).foregroundStyle(Theme.alarm)
                    .fixedSize(horizontal: false, vertical: true)
            default:
                MarkdownText(source: ask.answerMarkdown, base: 14).equatable()
                if !ask.sources.isEmpty {
                    VStack(alignment: .leading, spacing: 2) {
                        ForEach(ask.sources) { s in
                            Text("\(s.n). \(s.title)")
                                .font(Theme.mono(11)).foregroundStyle(Theme.dim)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
                if !ask.notCovered.isEmpty {
                    Text("Not covered: " + ask.notCovered.joined(separator: "; "))
                        .font(Theme.mono(11)).foregroundStyle(Theme.amber)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        .padding(10)
        .background(Theme.surface, in: RoundedRectangle(cornerRadius: 12))
    }
}
