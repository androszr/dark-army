import SwiftUI
import UIKit

/// The Menu's Magpie screen: one field takes a link or a question. Recent
/// links stand above the questions and answers. The Mac composes every word
/// of state; the phone draws the `magpie` section and sends `magpie_add` /
/// `magpie_ask` (all values strings). What the field will do is
/// `MagpieEntry`'s, said above it before the press.
enum MagpieRules {
    static let tooOldLine = "This Mac's Dark Army is too old for Magpie"
    static let missingLine = "Magpie is not installed on the Mac"
    static let offLine =
        "Magpie is switched off — turn on 'Magpie on the phone' in Dark Army's Settings on the Mac"
    static let busyLine = MagpieEntry.busyLine

    /// The unusable state's sentence, or nil when the field may be drawn.
    static func unavailable(_ s: MagpieSection) -> String? {
        if !s.supported { return tooOldLine }
        if !s.installed { return missingLine }
        if !s.enabled { return offLine }
        return nil
    }

    static func unavailableTitle(_ line: String) -> String {
        switch line {
        case tooOldLine: return "Magpie needs a newer Dark Army"
        case missingLine: return "Magpie is not installed"
        default: return "Magpie is switched off"
        }
    }

    /// Whether `text` is a link the Mac will take (http or https with a host).
    static func isWebLink(_ text: String) -> Bool { MagpieEntry.isWebLink(text) }

    static func stateWord(_ state: String) -> String {
        switch state {
        case "waiting": return "Waiting"
        case "queued": return "Queued"
        case "running": return "Reading"
        case "filed": return "Filed"
        case "failed", "lost": return "Failed"
        case "refused": return "Refused"
        case "sending": return "Sending"
        case "sent": return "Sent"
        default: return state.isEmpty ? "Waiting" : state.capitalized
        }
    }

    static func stateTone(_ state: String) -> LookTag.Tone {
        switch state {
        case "filed": return .good
        case "failed", "refused", "lost": return .warning
        default: return .plain
        }
    }

    /// The row's glyph, beside its word — never colour alone.
    static func stateIcon(_ state: String) -> String {
        switch state {
        case "filed": return "checkmark.circle.fill"
        case "failed", "refused", "lost": return "exclamationmark.triangle.fill"
        default: return "link"
        }
    }
}

/// The screen drawn from what it was handed, for a picture.
struct MagpiePreview {
    var draft = ""
    var pasteboardHasLink = false
    var note = ""
    var showAll = false
    /// The Mac has answered, so an empty Recent says so.
    var answered = false
}

struct MagpieScreen: View {
    @ObservedObject var client: PhoneClient
    private let preview: MagpiePreview?

    /// What is typed: a link or a question, kept across a restart.
    @State private var text: String
    /// Why the last press sent nothing, in the Mac's words.
    @State private var note: String
    @State private var asking = false
    /// The answer grows with the words around it.
    @ScaledMetric(relativeTo: .body) private var answerSize: CGFloat = 16
    @State private var sending = false
    @State private var showAll: Bool
    @State private var pasteboardHasLink: Bool
    @Environment(\.openURL) private var openURL
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var typeSize

    static let shownRecent = 4

    init(client: PhoneClient, preview: MagpiePreview? = nil) {
        self.client = client
        self.preview = preview
        _text = State(initialValue: preview?.draft ?? "")
        _note = State(initialValue: preview?.note ?? "")
        _showAll = State(initialValue: preview?.showAll ?? false)
        _pasteboardHasLink = State(initialValue: preview?.pasteboardHasLink ?? false)
    }

    private var section: MagpieSection { client.snapshot.magpie }
    private var place: PhonePlaceStore { .shared }
    private var kind: MagpieEntry.Kind { MagpieEntry.kind(text) }

    /// Before the first answer of this launch a missing section says nothing
    /// about the Mac's version.
    private var unavailableLine: String? {
        if !client.magpieLive && !section.supported { return nil }
        return MagpieRules.unavailable(section)
    }

    var body: some View {
        Group {
            if let line = unavailableLine {
                unavailablePage(line)
                    .lookBars(top: { topBar }, bottom: { EmptyView() })
            } else {
                page
                    .lookBars(top: { topBar }, bottom: { composer })
            }
        }
        .background(Look.canvas)
        .toolbar(.hidden, for: .navigationBar)
        .background(SwipeBackKeeper())
        .navigationTitle("magpie")
        .tint(Look.accent)
        .onAppear {
            guard preview == nil else { return }
            pasteboardHasLink = UIPasteboard.general.hasURLs
            if text.isEmpty { text = place.magpieLink }
            Task { await client.refreshAfterWrite() }
        }
        .onChange(of: text) { _, typed in
            place.magpieLink = typed
            if note == MagpieEntry.noLinkLine { note = "" }
        }
        .onChange(of: section.running) { _, running in
            note = MagpieEntry.keptNote(note, running: running)
        }
        .onChange(of: section.asks.first?.state) { _, _ in
            note = MagpieEntry.keptNote(note, running: section.running)
        }
        .task(id: MagpieRecent.unsettled(client.magpieRecent)) {
            // While a send has no end yet, look again every ten seconds.
            guard preview == nil, MagpieRecent.unsettled(client.magpieRecent) else { return }
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 10_000_000_000)
                if Task.isCancelled { break }
                await client.refreshAfterWrite()
            }
        }
        .onReceive(NotificationCenter.default.publisher(
            for: UIApplication.didBecomeActiveNotification)) { _ in
            guard preview == nil else { return }
            pasteboardHasLink = UIPasteboard.general.hasURLs
        }
        .task(id: section.running) {
            // While an ask is running, ask the client for a fresh snapshot
            // every three seconds; the task is cancelled on disappear or as
            // soon as nothing is running.
            guard preview == nil, section.running else { return }
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 3_000_000_000)
                if Task.isCancelled { break }
                await client.refreshAfterWrite()
            }
        }
    }

    private var topBar: LookTopBar {
        LookTopBar(lead: .back { dismiss() }, title: "Magpie")
    }

    // MARK: - The page

    private var page: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: Look.Size.gap) {
                    recent(client.magpieRecent, retry: true)
                    // The section is newest first; the page reads oldest at top.
                    ForEach(Array(section.asks.reversed())) { ask in
                        exchange(ask)
                            .id(ask.id)
                    }
                }
                .padding(.horizontal, Look.Size.edge)
                .padding(.bottom, Look.Size.edge)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .onAppear {
                if let id = section.asks.first?.id { proxy.scrollTo(id, anchor: .bottom) }
            }
            .onChange(of: section.asks.first?.id) { _, id in
                if let id { withAnimation { proxy.scrollTo(id, anchor: .bottom) } }
            }
        }
    }

    private func unavailablePage(_ line: String) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                LookEmptyPage(symbol: "bird",
                              title: MagpieRules.unavailableTitle(line),
                              detail: line,
                              verb: LookVerb(id: "check", title: "Check again",
                                             symbol: "arrow.clockwise", role: .main) {
                                  Task { await client.refreshAfterWrite() }
                              })
                    .frame(minHeight: 320)
                // What was already sent stays listed, with nothing to send.
                let kept = client.magpieRecent
                if !kept.isEmpty { recent(kept, retry: false) }
            }
            .padding(.horizontal, Look.Size.edge)
            .padding(.bottom, Look.Size.edge)
        }
    }

    // MARK: - Recent

    private func recent(_ rows: [MagpieRecentRow], retry: Bool) -> some View {
        let shown = showAll ? rows : Array(rows.prefix(Self.shownRecent))
        return VStack(alignment: .leading, spacing: 8) {
            Text("Recent")
                .lookFont(.lead)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            if rows.isEmpty {
                Text(client.magpieLive || preview?.answered == true
                     ? "Links you send show here, with how far Magpie has got with each."
                     : "Checking with the Mac…")
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                LookCard {
                    VStack(alignment: .leading, spacing: 0) {
                        ForEach(shown) { row in
                            recentRow(row, retry: retry && MagpieRecent.canRetry(row, in: rows))
                            if row.id != shown.last?.id {
                                Rectangle().fill(Look.line).frame(height: 1)
                            }
                        }
                    }
                }
                if !showAll && rows.count > Self.shownRecent {
                    LookVerbButton(verb: LookVerb(id: "all", title: "Show all",
                                                  role: .plain) { showAll = true },
                                   size: .small)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// One sent link. Every web link opens its page; a failed one offers Try
    /// again beside it; every one can be copied.
    @ViewBuilder
    private func recentRow(_ row: MagpieRecentRow, retry: Bool) -> some View {
        let page = MagpieEntry.page(row.url)
        Group {
            if retry {
                // Two presses in one row: the words open the page.
                rowContent(row, retry: true, arrow: false, page: page)
            } else if let page {
                opening(page) {
                    rowContent(row, retry: false, arrow: row.state == "filed")
                }
            } else {
                rowContent(row, retry: false, arrow: false)
                    .accessibilityElement(children: .combine)
            }
        }
        .contextMenu {
            DecryptButton(action: { UIPasteboard.general.string = row.url }) {
                Label("Copy link", systemImage: "doc.on.doc")
            }
        }
    }

    private func opening<Label: View>(_ page: URL,
                                      @ViewBuilder label: () -> Label) -> some View {
        let words = label()
        return DecryptButton { openURL(page) } label: {
            words.accessibilityElement(children: .combine)
        }
        .buttonStyle(.plain)
        .accessibilityHint("Opens the page")
    }

    private func rowDetail(_ row: MagpieRecentRow, retry: Bool) -> String {
        var parts: [String] = []
        if !row.title.isEmpty, let host = URL(string: row.url)?.host { parts.append(host) }
        if row.state != "filed", row.time > 0 {
            parts.append(Date(timeIntervalSince1970: row.time)
                .formatted(date: .omitted, time: .shortened))
        }
        if retry || row.state == "filed" { parts.append(MagpieRules.stateWord(row.state)) }
        if !row.detail.isEmpty { parts.append(row.detail) }
        return parts.joined(separator: " · ")
    }

    private func rowContent(_ row: MagpieRecentRow, retry: Bool, arrow: Bool,
                            page: URL? = nil) -> some View {
        let large = typeSize.isAccessibilitySize
        let tone = MagpieRules.stateTone(row.state)
        return AdaptiveStack(stacked: large, spacing: Look.Size.gap) {
            if let page {
                opening(page) { rowWords(row, retry: retry) }
            } else {
                rowWords(row, retry: retry)
            }
            if retry {
                LookVerbButton(verb: LookVerb(id: "retry-\(row.id)", title: "Try again",
                                              role: .plain) { tryAgain(row) },
                               size: .small)
            } else if arrow {
                if !large {
                    Image(systemName: "chevron.right")
                        .accessibilityHidden(true)
                        .lookFont(.fine, .semibold)
                        .foregroundStyle(Look.subtle)
                }
            } else {
                LookTag(words: MagpieRules.stateWord(row.state), tone: tone)
            }
        }
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, minHeight: Look.Size.row, alignment: .leading)
        .contentShape(Rectangle())
    }

    private func rowWords(_ row: MagpieRecentRow, retry: Bool) -> some View {
        let large = typeSize.isAccessibilitySize
        let tone = MagpieRules.stateTone(row.state)
        let detail = rowDetail(row, retry: retry)
        let title = row.title.isEmpty ? (URL(string: row.url)?.host ?? row.url) : row.title
        return AdaptiveStack(stacked: large, spacing: Look.Size.gap) {
            Image(systemName: MagpieRules.stateIcon(row.state))
                .accessibilityHidden(true)
                .lookFont(.body, .semibold)
                .foregroundStyle(tone == .warning ? Look.warning : Look.accent)
                .frame(minWidth: LookRow.iconSide, minHeight: LookRow.iconSide)
                .background(RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous)
                    .fill(tone == .warning ? Look.warningSoft : Look.accentSoft))
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                if !detail.isEmpty {
                    Text(detail)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .multilineTextAlignment(.leading)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .contentShape(Rectangle())
    }

    // MARK: - A question and its answer

    private func exchange(_ ask: MagpieAsk) -> some View {
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            question(ask)
            answer(ask)
        }
    }

    private func question(_ ask: MagpieAsk) -> some View {
        HStack {
            Spacer(minLength: 48)
            Text(ask.question)
                .lookFont(.body)
                .foregroundStyle(Look.text)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 14).padding(.vertical, 10)
                .background(RoundedRectangle(cornerRadius: Look.Radius.option,
                                             style: .continuous).fill(Look.raised))
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("You asked: \(ask.question)")
    }

    private func answer(_ ask: MagpieAsk) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            switch ask.state {
            case "running":
                HStack(spacing: 6) {
                    Image(systemName: "magnifyingglass")
                        .accessibilityHidden(true)
                    Text("Searching your notes…")
                        .fixedSize(horizontal: false, vertical: true)
                }
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
            case "failed":
                Text(ask.detail.isEmpty ? "Magpie could not answer." : ask.detail)
                    .lookFont(.detail)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
            default:
                MarkdownText(source: ask.answerMarkdown, base: answerSize).equatable()
                    .textSelection(.enabled)
                sources(ask)
                if !ask.notCovered.isEmpty {
                    HStack(alignment: .top, spacing: 6) {
                        Image(systemName: "exclamationmark.triangle")
                            .accessibilityHidden(true)
                        Text("Not covered: " + ask.notCovered.joined(separator: "; "))
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .lookFont(.detail)
                    .foregroundStyle(Look.warning)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// The sources named as sent. One that matches exactly one recent link by
    /// title opens it; the others are words, not buttons.
    @ViewBuilder
    private func sources(_ ask: MagpieAsk) -> some View {
        if !ask.sources.isEmpty {
            let recent = client.magpieRecent.map { (title: $0.title, url: $0.url) }
            VStack(alignment: .leading, spacing: 6) {
                ForEach(ask.sources) { source in
                    if let link = MagpieEntry.match(source: source.title, recent: recent),
                       let url = URL(string: link) {
                        LookVerbButton(verb: LookVerb(
                            id: "source-\(source.n)", title: source.title, symbol: "link",
                            role: .plain, spoken: sourceSpoken(source.title)) {
                                openURL(url)
                            }, size: .small)
                    } else {
                        Text("\(source.n). \(source.title)")
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
    }

    private func sourceSpoken(_ title: String) -> String { "Open source: " + title }

    // MARK: - The field

    private var composer: some View {
        let kind = self.kind
        return VStack(alignment: .leading, spacing: 8) {
            if !note.isEmpty {
                Text(note)
                    .lookFont(.detail)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if pasteboardHasLink && MagpieEntry.trimmed(text).isEmpty {
                LookVerbButton(verb: LookVerb(id: "paste", title: "Paste link",
                                              symbol: "doc.on.clipboard", role: .plain,
                                              action: pasteLink), size: .small)
            }
            if kind != .nothing {
                Text(MagpieEntry.line(for: text))
                    .lookFont(.detail)
                    .foregroundStyle(kind == .nearlyLink || MagpieEntry.tooLong(text)
                                     ? Look.warning : Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            let count = MagpieEntry.counter(text)
            if !count.isEmpty {
                Text(count)
                    .lookFont(.fine)
                    .foregroundStyle(MagpieEntry.tooLong(text) ? Look.warning : Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            LookWriteBar(prompt: "Paste a link or ask a question", text: $text, mic: nil,
                         cancel: text.isEmpty ? nil : clear, sendLabel: MagpieEntry.verb(kind), send: submit)
        }
        .padding(.horizontal, Look.Size.edge)
        .padding(.bottom, 8)
    }

    private func clear() {
        text = ""
        note = ""
    }

    /// The clipboard is read here, at the press, and nowhere else.
    private func pasteLink() {
        let clip = UIPasteboard.general.url?.absoluteString
            ?? UIPasteboard.general.string
        if let link = MagpieEntry.pasted(clip, into: text) {
            text = link
            note = ""
        } else {
            note = MagpieEntry.noLinkLine
        }
    }

    private func submit() {
        guard !MagpieEntry.tooLong(text) else { return }
        switch MagpieEntry.kind(text) {
        case .link: send()
        case .question: ask()
        case .nearlyLink, .nothing: break
        }
    }

    /// The tap writes the press down and returns; the row is what follows it.
    private func send() {
        let url = MagpieEntry.trimmed(text)
        guard !sending else { return }
        sending = true
        note = ""
        Task { @MainActor in
            let queued = await queue(url)
            sending = false
            if queued, MagpieEntry.trimmed(text) == url { text = "" }
        }
    }

    /// A new press under a new id; the failed row's own press goes with it.
    private func tryAgain(_ row: MagpieRecentRow) {
        Task { @MainActor in
            if await queue(row.url) { client.dropMagpie(row) }
        }
    }

    private func queue(_ url: String) async -> Bool {
        if ReceiptLedger.magpieOnItsWay(url, in: client.receipts.receipts) {
            note = MagpieRecent.alreadyLine
            return false
        }
        let sendId = UUID().uuidString
        let result = await client.enqueue(action: PhoneActions.magpieAdd,
                                          fields: ["url": url, "send_id": sendId])
        note = result.ok ? "" : result.detail
        return result.ok
    }

    /// A refused question stays in the field with the Mac's words above it.
    private func ask() {
        let q = MagpieEntry.trimmed(text)
        guard !asking, !section.running else {
            note = MagpieRules.busyLine
            return
        }
        asking = true
        note = ""
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.magpieAsk,
                                           fields: ["question": q])
            asking = false
            if result.ok {
                if MagpieEntry.trimmed(text) == q { text = "" }
                await client.refreshAfterWrite()
            } else {
                note = result.detail
            }
        }
    }
}
