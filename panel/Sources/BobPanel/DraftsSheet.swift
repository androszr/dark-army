import SwiftUI

/// The drafts list: what Dark Army kept, and the two ways out of it.
///
/// A sheet on the panel window rather than a window of its own — see the
/// comment on its presenter in `BoardView.createRow`. Both destructive verbs
/// arm, and an inline pair confirms — the question, Cancel, then the verb,
/// on its own line clear of the arming button, which goes inert while armed
/// (UI audit B2: never a second press on the same spot) — and both arms are
/// **view** `@State`: the surface is modal, and a
/// shared `BoardState` slot would leave something behind it armed after it
/// closed (`BoardCardSheet`'s stated rule).
struct DraftsSheet: View {
    @ObservedObject var client: DaemonClient
    @ObservedObject var state: BoardState
    @Environment(\.dismiss) private var dismiss

    /// The one draft whose Delete is armed, and the Clear all arm. Separate
    /// slots for `deleteArmed`/`armed`'s reason: arming one must never
    /// silently re-aim the other.
    @State private var deleteArmedId: String?
    @State private var clearArmed = false
    /// The store's own refusal, in words. One line, `noteDoneScopeChanged`'s
    /// wording pattern.
    @State private var notice = ""

    /// How many rows Clear all would actually delete. The draft open in the
    /// composer is not one of them.
    private var deletableCount: Int {
        state.drafts.filter { $0.id != state.stagingId }.count
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Drafts")
                .font(Theme.mono(13, weight: .medium))
                .foregroundStyle(Theme.phosphorBright)
            Text("Cards you started and closed without saving. Dark Army keeps a "
                 + "copy on this Mac only — nothing here reaches the board "
                 + "until you save it.")
                .font(Theme.mono(11))
                .foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(state.drafts) { draft in
                        row(draft)
                        Rectangle().fill(Theme.hair).frame(height: 1)
                    }
                }
            }
            .frame(maxHeight: 320)
            .background(Theme.well)
            if !notice.isEmpty {
                Text(notice)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.alarm)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if clearArmed && deletableCount > 0 {
                confirmPair(question: "Delete \(deletableCount) drafts and their files?",
                            verb: "Delete \(deletableCount)") { clearAll() }
            }
            HStack(spacing: 8) {
                if deletableCount > 0 {
                    Button {
                        clearAll()
                    } label: {
                        Text("Clear all")
                    }
                    .buttonStyle(AlarmOutline(color: Theme.danger))
                    .disabled(clearArmed)
                    .clickable(!clearArmed)
                    .help("Throw away every draft here, and the files they "
                          + "carry. Asks once more first.")
                }
                Spacer()
                Button("Close") { dismiss() }
                    .clickable()
                    .keyboardShortcut(.cancelAction)
            }
        }
        .padding(16)
        .frame(width: 460)
        .sheetBackground(Theme.bg)
        .preferredColorScheme(.dark)
        .cursorAffordances(true)
        // Any change under the arm disarms it. The store's own recount is the
        // backstop, not the affordance.
        .onChange(of: state.drafts.count) { _, _ in
            deleteArmedId = nil
            clearArmed = false
        }
    }

    private func row(_ draft: CardDraft) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .top, spacing: 10) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(draft.displayTitle)
                        .font(Theme.mono(12, weight: .medium))
                        .foregroundStyle(Theme.phosphorBright)
                        .lineLimit(1)
                    Text(subtitle(draft))
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                        .lineLimit(1)
                }
                Spacer(minLength: 8)
                Button {
                    state.resumeDraft(draft)
                    dismiss()
                } label: {
                    Text("Open")
                }
                .buttonStyle(AlarmOutline())
                .clickable()
                if draft.id == state.stagingId {
                    // Deleting the folder under a live composer's staged list is
                    // the one way this feature could eat work instead of keeping
                    // it. The row says so instead of offering the press.
                    Text("open in the composer")
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                } else {
                    Button {
                        delete(draft)
                    } label: {
                        Text("Delete")
                    }
                    .buttonStyle(AlarmOutline(color: Theme.danger))
                    .disabled(deleteArmedId == draft.id)
                    .clickable(deleteArmedId != draft.id)
                    .help("Throw this draft away, and the files attached to it.")
                }
            }
            if deleteArmedId == draft.id && draft.id != state.stagingId {
                confirmPair(question: "Delete draft and its files?",
                            verb: "Delete") { delete(draft) }
            }
        }
        .padding(.vertical, 8)
        .padding(.horizontal, 10)
    }

    /// The inline confirmation (UI audit B2, the board tile's `confirmBar`):
    /// the question, Cancel, then the verb, at the leading edge of its own
    /// line — never where the arming button was.
    private func confirmPair(question: String, verb: String,
                             act: @escaping () -> Void) -> some View {
        HStack(spacing: 8) {
            Text(question)
                .font(Theme.prose(11, weight: .medium))
                .foregroundStyle(Theme.attention)
                .fixedSize(horizontal: false, vertical: true)
            Button("Cancel") {
                deleteArmedId = nil
                clearArmed = false
            }
            .buttonStyle(AlarmOutline(variant: .quiet, size: 11))
            .clickable()
            Button(verb, action: act)
                .buttonStyle(AlarmOutline(variant: .danger, size: 11))
                .clickable()
            Spacer(minLength: 0)
        }
    }

    /// Project and how long ago it was last touched.
    private func subtitle(_ draft: CardDraft) -> String {
        var parts: [String] = []
        let project = draft.project.trimmingCharacters(
            in: .whitespacesAndNewlines)
        parts.append(project.isEmpty ? "Other" : project)
        let age = Date().timeIntervalSince1970 - draft.updatedAt
        parts.append(Format.duration(age) + " ago")
        return parts.joined(separator: " · ")
    }

    private func delete(_ draft: CardDraft) {
        notice = ""
        guard deleteArmedId == draft.id else {
            deleteArmedId = draft.id
            clearArmed = false
            return
        }
        deleteArmedId = nil
        let id = draft.id
        CardDrafts.remove(id)
        Task.detached { CardAttachments.discard(id) }
        state.reloadDrafts()
    }

    private func clearAll() {
        notice = ""
        guard clearArmed else {
            clearArmed = true
            deleteArmedId = nil
            return
        }
        clearArmed = false
        guard let gone = CardDrafts.clearAll(expectedCount: deletableCount,
                                             excluding: state.stagingId)
        else {
            notice = "The list changed; nothing was deleted. "
                + "Confirm again against the new count."
            state.reloadDrafts()
            return
        }
        for id in gone {
            Task.detached { CardAttachments.discard(id) }
        }
        state.reloadDrafts()
    }
}
