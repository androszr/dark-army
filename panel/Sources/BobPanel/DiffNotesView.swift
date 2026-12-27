import SwiftUI

/// Where a note is being written: one line of one file, or a held note
/// opened again.
struct NoteSpot: Equatable {
    var path: String
    var side: String
    var line: Int
    /// The id of the held note this one replaces.
    var editing: String?
}

/// One file's diff on the card window's Work page, a row per line with its
/// numbers in a narrow margin; a click on a line that can hold a note opens a
/// box under it. The rule is `DiffNotes`'. Held notes and the words being
/// typed live in the window's model, so they survive another file or page.
struct ChangeDiffNotesView: View {
    let path: String
    let tip: String
    let lines: [DiffNotes.Line]
    @Binding var notes: [DiffNotes.Note]
    @Binding var at: NoteSpot?
    /// What was typed when the box opened; a keystroke redraws the box only.
    let words: String
    let write: (String) -> Void
    var takesNotes = true
    static let height: CGFloat = 460
    private static let margin: CGFloat = 82

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        ScrollView([.vertical, .horizontal]) {
            LazyVStack(alignment: .leading, spacing: 0) {
                ForEach(Array(lines.enumerated()), id: \.offset) { pair in
                    row(pair.element)
                }
            }
            .fixedSize(horizontal: true, vertical: false)
            .padding(.vertical, 8)
        }
        .frame(maxWidth: .infinity, maxHeight: Self.height, alignment: .topLeading)
        .background(shape.fill(Look.card))
        .clipShape(shape)
    }

    static func ink(_ kind: ProjectGitRules.LineKind) -> LookColor {
        switch kind {
        case .added: return Look.accent
        case .removed: return Look.danger
        case .hunk, .meta: return Look.muted
        case .plain: return Look.text
        }
    }

    @ViewBuilder
    private func row(_ line: DiffNotes.Line) -> some View {
        let anchor = takesNotes ? DiffNotes.anchor(line) : nil
        HStack(alignment: .top, spacing: 6) {
            number(line.old)
            number(line.new)
            Text(String(line.text))
                .foregroundStyle(Self.ink(line.kind))
                .textSelection(.enabled)
        }
        .lookFont(.fine)
        .monospaced()
        .padding(.vertical, 1)
        .padding(.trailing, 12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background {
            if line.kind == .added { Rectangle().fill(Look.accentSoft) }
            if line.kind == .removed { Rectangle().fill(Look.dangerSoft) }
        }
        .contentShape(Rectangle())
        .onTapGesture {
            guard let anchor else { return }
            let spot = NoteSpot(path: path, side: anchor.side, line: anchor.number)
            write("")
            at = at == spot ? nil : spot
        }
        .clickable(anchor != nil)
        if let anchor {
            ForEach(held(anchor)) { note in
                if at?.editing != note.id { heldNote(note) }
            }
            if let at, at.path == path, at.side == anchor.side, at.line == anchor.number {
                NoteBox(line: at.line, words: words, write: write, add: { add(at, $0) },
                        cancel: { self.at = nil })
                    .id("\(at.side)-\(at.line)-\(at.editing ?? "")")
                    .padding(.leading, Self.margin)
            }
        }
    }

    private func number(_ n: Int?) -> some View {
        Text(n.map(String.init) ?? "")
            .foregroundStyle(Look.muted)
            .frame(width: 34, alignment: .trailing)
    }

    private func heldNote(_ note: DiffNotes.Note) -> some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous)
        return VStack(alignment: .leading, spacing: 4) {
            CardLine("Your note on line \(note.line) \u{00B7} not sent yet", style: .fine)
            CardLine(note.text, ink: Look.text, style: .body)
            HStack(spacing: 6) {
                LookVerbButton(verb: LookVerb(id: "edit-note", title: "Edit", role: .plain) {
                    write(note.text)
                    at = NoteSpot(path: note.path, side: note.side, line: note.line,
                                  editing: note.id)
                }, size: .small)
                LookVerbButton(verb: LookVerb(id: "remove-note", title: "Remove", role: .quiet,
                                              spoken: "Remove this note") {
                    notes.removeAll { $0.id == note.id }
                }, size: .small)
            }
        }
        .padding(10)
        .frame(width: NoteBox.width, alignment: .leading)
        .background(shape.fill(Look.raised))
        .padding(.leading, Self.margin)
        .padding(.vertical, 6)
    }

    private func held(_ anchor: (side: String, number: Int)) -> [DiffNotes.Note] {
        notes.filter { $0.path == path && $0.side == anchor.side && $0.line == anchor.number }
    }

    private func add(_ spot: NoteSpot, _ typed: String) {
        let words = typed.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !words.isEmpty else { return }
        let note = DiffNotes.Note(path: path, side: spot.side, line: spot.line,
                                  text: words, tip: tip)
        if let index = notes.firstIndex(where: { $0.id == spot.editing }) {
            notes[index] = note
        } else if !notes.contains(where: { $0.id == note.id }) {
            notes.append(note)
        }
        write("")
        at = nil
    }
}

/// The box a note is typed in: Return adds it, Escape puts it away.
private struct NoteBox: View {
    static let width: CGFloat = 380
    let line: Int
    let write: (String) -> Void
    let add: (String) -> Void
    let cancel: () -> Void
    @State private var text: String
    @FocusState private var typing: Bool

    init(line: Int, words: String, write: @escaping (String) -> Void,
         add: @escaping (String) -> Void, cancel: @escaping () -> Void) {
        self.line = line
        self.write = write
        self.add = add
        self.cancel = cancel
        _text = State(initialValue: words)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            TextField("", text: $text,
                      prompt: Text("Your note on line \(line)").foregroundStyle(Look.muted))
                .focused($typing)
                .modifier(CardBox(on: typing))
                .accessibilityLabel("Your note on line \(line)")
                .onSubmit { add(text) }
            HStack(spacing: 6) {
                LookVerbButton(verb: LookVerb(id: "add-note", title: "Add", role: .outlined,
                                              key: "\u{23CE}") { add(text) }, size: .small)
                    .disabled(text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                LookVerbButton(verb: LookVerb(id: "cancel-note", title: "Cancel", role: .quiet,
                                              key: "Esc", action: cancel), size: .small)
            }
        }
        .frame(width: Self.width, alignment: .leading)
        .padding(.vertical, 6)
        .onAppear { typing = true }
        .onChange(of: text) { _, new in write(new) }
    }
}
