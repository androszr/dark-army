import SwiftUI

/// One file's diff in the card window's CHANGES, a row per line with its
/// numbers in a narrow margin; a click on a line that can hold a note opens a
/// box under it. The rule is `DiffNotes`'; the colours are the project git
/// page's own (`ProjectGitPane.lineColour`). Held notes live in the caller's
/// binding so they survive opening and closing files.
struct ChangeDiffNotesView: View {
    let path: String
    let tip: String
    let lines: [DiffNotes.Line]
    @Binding var notes: [DiffNotes.Note]

    @State private var draftAt: Int?
    @State private var draft = ""

    var body: some View {
        ScrollView([.vertical, .horizontal]) {
            LazyVStack(alignment: .leading, spacing: 0) {
                ForEach(Array(lines.enumerated()), id: \.offset) { pair in
                    row(pair.offset, pair.element)
                }
            }
            .fixedSize(horizontal: true, vertical: false)
        }
        .frame(maxHeight: 320)
    }

    @ViewBuilder
    private func row(_ index: Int, _ line: DiffNotes.Line) -> some View {
        let anchor = DiffNotes.anchor(line)
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top, spacing: 6) {
                Text(number(line.old))
                    .frame(width: 34, alignment: .trailing)
                    .foregroundStyle(Theme.faint)
                Text(number(line.new))
                    .frame(width: 34, alignment: .trailing)
                    .foregroundStyle(Theme.faint)
                Text(String(line.text))
                    .foregroundStyle(ProjectGitPane.lineColour(line.kind))
                    .textSelection(.enabled)
            }
            .font(Theme.mono(10))
            .contentShape(Rectangle())
            .onTapGesture {
                guard anchor != nil else { return }
                draft = ""
                draftAt = draftAt == index ? nil : index
            }
            .clickable(anchor != nil)
            if let anchor {
                ForEach(held(anchor)) { note in
                    HStack(spacing: 6) {
                        Text(note.text)
                            .font(.system(size: 11))
                            .foregroundStyle(Theme.amber)
                            .fixedSize(horizontal: false, vertical: true)
                        Button("\u{00D7}") { notes.removeAll { $0.id == note.id } }
                            .buttonStyle(.plain)
                            .foregroundStyle(Theme.amber)
                            .clickable()
                            .accessibilityLabel("Remove this note")
                    }
                    .padding(.leading, 82)
                }
                if draftAt == index {
                    TextField("Note on this line, then Return", text: $draft)
                        .textFieldStyle(.plain)
                        .font(.system(size: 11))
                        .padding(.leading, 82)
                        .onSubmit { add(anchor) }
                }
            }
        }
    }

    private func number(_ n: Int?) -> String {
        n.map(String.init) ?? ""
    }

    private func held(_ anchor: (side: String, number: Int)) -> [DiffNotes.Note] {
        notes.filter { $0.path == path && $0.side == anchor.side && $0.line == anchor.number }
    }

    private func add(_ anchor: (side: String, number: Int)) {
        let words = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !words.isEmpty else { return }
        let note = DiffNotes.Note(path: path, side: anchor.side,
                                  line: anchor.number, text: words, tip: tip)
        if !notes.contains(where: { $0.id == note.id }) { notes.append(note) }
        draft = ""
        draftAt = nil
    }
}
