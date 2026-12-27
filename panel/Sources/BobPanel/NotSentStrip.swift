import SwiftUI

/// The messages of one chat that were not sent, above its field, each word
/// for word with its reason (`ChatUnsent`). Solid and outside the glass bar.
/// With none it is absent.
struct NotSentStrip: View {
    let chat: String
    /// Whom a held message waits for, in a sentence: "the Chief Agent".
    let who: String
    /// The chat's height, for how much of it the rows may take.
    var pane: Double = 0
    let handle: FieldHandle
    /// Whether that message may go out again as it is.
    let canRetry: (ChatUnsent.Record) -> Bool
    let retry: (ChatUnsent.Record) -> Void
    @ObservedObject private var store = ChatUnsent.shared
    @ObservedObject private var presses = LookPresses.shared
    @State private var folded = false
    @State private var whole: Set<String> = []
    @State private var rowsHeight: CGFloat = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    /// The held removal's id, one per message.
    nonisolated static func press(_ id: String) -> String { "unsent:" + id }

    private var hidden: String? {
        presses.current.flatMap { held in
            held.id.hasPrefix(Self.press("")) ? String(held.id.dropFirst(Self.press("").count)) : nil
        }
    }

    /// Two messages in a small window, more where there is room.
    static func most(pane: Double) -> CGFloat {
        pane > 0 ? CGFloat(min(280, max(132, pane * 0.28))) : 280
    }

    static func title(_ records: [ChatUnsent.Record]) -> String {
        let refused = records.filter { $0.state != .waiting }.count
        return refused > 0 ? "Not sent · \(refused)" : "Waiting · \(records.count)"
    }

    var body: some View {
        let records = store.shown(chat, hidden: hidden)
        Group {
            if !records.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    head(records)
                    if !folded {
                        ScrollView {
                            VStack(alignment: .leading, spacing: 4) {
                                ForEach(records) { row($0) }
                            }
                            .onGeometryChange(for: CGFloat.self) { $0.size.height }
                                action: { rowsHeight = $0 }
                        }
                        .scrollBounceBehavior(.basedOnSize)
                        .frame(height: min(max(rowsHeight, 1), Self.most(pane: pane)))
                    }
                }
                .padding(8)
                .background(RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
                    .fill(Look.card))
                .padding(.bottom, 6)
                .transition(.opacity)
                .accessibilityElement(children: .contain)
            }
        }
        .animation(Motion.animation(.easeOut(duration: 0.12), reduced: reduceMotion),
                   value: records.map(\.id))
    }

    private func head(_ records: [ChatUnsent.Record]) -> some View {
        let waiting = records.allSatisfy { $0.state == .waiting }
        return Button { folded.toggle() } label: {
            HStack(spacing: 8) {
                Image(systemName: waiting ? "clock" : "exclamationmark.triangle.fill")
                    .foregroundStyle(waiting ? Look.muted : Look.warning)
                    .accessibilityHidden(true)
                Text(Self.title(records))
                    .lookFont(.body, .semibold)
                    .foregroundStyle(Look.text)
                Spacer(minLength: 0)
                Image(systemName: folded ? "chevron.right" : "chevron.down")
                    .foregroundStyle(Look.muted)
                    .accessibilityHidden(true)
            }
            .padding(.horizontal, 6)
            .frame(minHeight: 24)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityValue(folded ? "folded" : "open")
    }

    private func line(_ record: ChatUnsent.Record) -> String {
        switch record.state {
        case .sending: return "Sending…"
        case .waiting:
            return "Waiting · goes in when \(who) is ready"
        case .unsent: return record.reason
        }
    }

    private func row(_ record: ChatUnsent.Record) -> some View {
        let open = whole.contains(record.id)
        let unsent = record.state == .unsent
        let words = CommRules.chipLabel(for: record.text) ?? record.text
        return AdaptiveRow {
            VStack(alignment: .leading, spacing: 2) {
                Button {
                    if open { whole.remove(record.id) } else { whole.insert(record.id) }
                } label: {
                    Text(words)
                        .lookFont(.body)
                        .foregroundStyle(Look.text)
                        .lineLimit(open ? nil : 3)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .clickable()
                Text(line(record))
                    .lookFont(.detail)
                    .foregroundStyle(unsent ? Look.warning : Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(minWidth: 180, maxWidth: .infinity, alignment: .leading)
            HStack(spacing: 6) {
                ForEach(verbs(record)) { LookVerbButton(verb: $0, size: .small) }
            }
        }
        .padding(8)
        .background(RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
            .fill(unsent ? Look.warningSoft : Look.raised))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(unsent ? "Not sent" : "Message"): \(words). \(line(record))")
        .accessibilityActions {
            ForEach(verbs(record), id: \.title) { verb in
                Button(verb.title) { verb.action() }
            }
        }
    }

    /// What can be done with it now, for the pointer and for VoiceOver.
    private func verbs(_ record: ChatUnsent.Record) -> [LookVerb] {
        guard record.state != .sending else { return [] }
        let stays = [LookVerb(id: "edit", title: "Edit", role: .plain) { edit(record) },
                     LookVerb(id: "remove", title: "Remove", role: .plain) { remove(record) }]
        guard record.state == .unsent, canRetry(record) else { return stays }
        return [LookVerb(id: "retry", title: LookWords.tryAgain, role: .outlined) { again(record) }] + stays
    }

    // MARK: what a press does

    private func again(_ record: ChatUnsent.Record) {
        ChatUnsent.track(.retry, record)
        retry(record)
    }

    /// Back into the field after what is typed, its pictures with it. The
    /// strip lets go only once the draft is on disk.
    private func edit(_ record: ChatUnsent.Record) {
        guard store.find(record.id)?.record.state != .sending else { return }
        ChatUnsent.track(.edit, record)
        let words = CommImageRefs.attached(record.text, paths: record.pictures, scope: chat)
        CommDrafts.append(chat, words)
        handle.say(record.state == .unsent ? record.reason : "", over: CommDrafts.text(chat))
        store.remove(record.id)
        handle.focus()
    }

    private func remove(_ record: ChatUnsent.Record) {
        ChatUnsent.track(.remove, record)
        presses.press(id: Self.press(record.id), words: "Message removed", counts: .other) {
            ChatUnsent.shared.remove(record.id)
        }
    }
}
