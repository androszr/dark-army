import AppKit
import SwiftUI

/// The palette's sheet, so the key monitor can steer it: ↑ / ↓ / Return /
/// Escape go to `perform`, every other key to the search box. The two-test
/// shape of `ProjectPickerKeys`.
enum CommandPaletteKeys {
    static weak var window: NSWindow?
    static var isOpen = false
    static var handler: ((CommandPalette.Key) -> Void)?

    static func owns(_ candidate: NSWindow?) -> Bool {
        guard let candidate, let window else { return false }
        return candidate === window
    }

    static func perform(_ key: CommandPalette.Key) {
        handler?(key)
    }
}

/// Records the window it lands in as the palette's.
private struct PaletteWindowReader: NSViewRepresentable {
    final class Probe: NSView {
        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            if let window { CommandPaletteKeys.window = window }
        }
    }
    func makeNSView(context: Context) -> Probe { Probe() }
    func updateNSView(_ nsView: Probe, context: Context) {}
}

/// One shortcut drawn as keycap chips: `⌘, ⌘1` is two caps, `⌥⌘0` one.
/// 12pt mono, the shortcut sheet's and the palette's one look.
struct KeyCaps: View {
    let shortcut: String
    var size: CGFloat = 12

    var body: some View {
        HStack(spacing: 3) {
            ForEach(Array(shortcut.split(separator: " ").enumerated()), id: \.offset) { _, cap in
                Text(String(cap))
                    .font(Theme.mono(size, weight: .medium))
                    .foregroundStyle(Theme.text)
                    .padding(.horizontal, 5)
                    .frame(minWidth: 22, minHeight: 20)
                    .background(RoundedRectangle(cornerRadius: 4).fill(Theme.raised))
                    .overlay(RoundedRectangle(cornerRadius: 4).stroke(Theme.control, lineWidth: 1))
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(shortcut)
    }
}

/// The palette's state, one object so the key monitor's handler reaches the
/// live query and cursor.
final class CommandPaletteState: ObservableObject {
    @Published var query = ""
    @Published var cursor = 0
}

/// ⌘K: one search box over every verb the panel already has
/// (`CommandPalette.entries`), each with the key that does the same.
/// Choosing an entry closes the sheet and hands its action to `PanelView`,
/// which performs it once the sheet is gone.
struct CommandPaletteView: View {
    let entries: [CommandPalette.Entry]
    let choose: (CommandPalette.Action) -> Void
    let close: () -> Void
    @StateObject private var state = CommandPaletteState()
    @FocusState private var searchFocused: Bool

    static let width: CGFloat = 560
    static let height: CGFloat = 440

    /// What was lately chosen here, newest first; memory only.
    private static var recent: [String] = []

    private var shown: [CommandPalette.Entry] {
        if state.query.trimmingCharacters(in: .whitespaces).isEmpty {
            return CommandPalette.opening(entries, recent: Self.recent)
        }
        return CommandPalette.filter(entries, query: state.query)
    }

    var body: some View {
        let shown = shown
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                Image(systemName: "magnifyingglass")
                    .foregroundStyle(Theme.muted)
                    .accessibilityHidden(true)
                TextField("Type a view, an agent, a card, a project or a setting",
                          text: $state.query)
                    .textFieldStyle(.plain)
                    .font(Theme.Text.body.prose())
                    .focused($searchFocused)
                    .accessibilityLabel("Search commands")
                KeyCaps(shortcut: "⌘K")
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 11)
            Rectangle().fill(Theme.line).frame(height: 1)
            if shown.isEmpty {
                LookEmptyPage(symbol: "magnifyingglass",
                              title: "Nothing called “\(state.query)”",
                              detail: "Try a view, a project, an agent's name or a card's title.")
            } else {
                list(shown)
            }
            Rectangle().fill(Theme.line).frame(height: 1)
            Text("↑↓ move · ⏎ run · ⎋ close")
                .font(Theme.Text.micro.mono())
                .foregroundStyle(Theme.muted)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 14)
                .padding(.vertical, 6)
        }
        .frame(width: Self.width, height: Self.height)
        .sheetBackground(Theme.bar)
        .background(PaletteWindowReader())
        .preferredColorScheme(.dark)
        .onAppear {
            searchFocused = true
            CommandPaletteKeys.isOpen = true
            CommandPaletteKeys.handler = { key in steer(key) }
        }
        .onDisappear {
            CommandPaletteKeys.isOpen = false
            CommandPaletteKeys.handler = nil
        }
        .onChange(of: state.query) { _, _ in state.cursor = 0 }
        // The handler holds this view as it was when installed; a list that
        // changes while the palette is open (an agent starts, a card lands)
        // gets a handler that steers and chooses on the list now shown.
        .onChange(of: entries) { _, _ in
            CommandPaletteKeys.handler = { key in steer(key) }
        }
    }

    private func list(_ shown: [CommandPalette.Entry]) -> some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 0) {
                    ForEach(Array(shown.enumerated()), id: \.element.id) { index, entry in
                        if index == 0 || shown[index - 1].group != entry.group {
                            Text(entry.group.rawValue)
                                .font(Theme.Text.micro.prose(.semibold))
                                .foregroundStyle(Theme.muted)
                                .padding(.horizontal, 14)
                                .padding(.top, index == 0 ? 6 : 10)
                                .padding(.bottom, 3)
                                .accessibilityAddTraits(.isHeader)
                        }
                        row(entry, lit: index == state.cursor)
                            .id(entry.id)
                    }
                }
                .padding(.bottom, 6)
            }
            .onChange(of: state.cursor) { _, cursor in
                guard shown.indices.contains(cursor) else { return }
                proxy.scrollTo(shown[cursor].id)
            }
        }
    }

    private func row(_ entry: CommandPalette.Entry, lit: Bool) -> some View {
        Button { run(entry) } label: {
            HStack(spacing: 10) {
                Text(entry.title)
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.text)
                    .lineLimit(1)
                    .truncationMode(.tail)
                if !entry.detail.isEmpty {
                    Text(entry.detail)
                        .font(Theme.Text.meta.mono())
                        .foregroundStyle(Theme.muted)
                        .lineLimit(1)
                        .truncationMode(.middle)
                }
                Spacer(minLength: 8)
                if !entry.shortcut.isEmpty {
                    KeyCaps(shortcut: entry.shortcut)
                }
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 5)
            .background(RoundedRectangle(cornerRadius: Theme.controlRadius)
                .fill(lit ? Theme.raised : Color.clear))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .quietHover()
        .clickable()
        .padding(.horizontal, 4)
        .accessibilityLabel(entry.detail.isEmpty ? entry.title : "\(entry.title), \(entry.detail)")
        .accessibilityHint(entry.shortcut.isEmpty ? "" : "Shortcut \(entry.shortcut)")
        .accessibilityAddTraits(lit ? .isSelected : [])
    }

    private func steer(_ key: CommandPalette.Key) {
        let list = shown
        switch key {
        case .up:
            state.cursor = CommandPalette.moved(state.cursor, by: -1, count: list.count)
        case .down:
            state.cursor = CommandPalette.moved(state.cursor, by: 1, count: list.count)
        case .choose:
            guard list.indices.contains(state.cursor) else { return }
            run(list[state.cursor])
        case .close:
            close()
        }
    }

    private func run(_ entry: CommandPalette.Entry) {
        switch entry.action {
        case .agent, .card:
            Self.recent.removeAll { $0 == entry.id }
            Self.recent.insert(entry.id, at: 0)
            Self.recent = Array(Self.recent.prefix(5))
        default: break
        }
        choose(entry.action)
    }
}

/// The **?** button's sheet (UI audit B4): every key the panel answers to,
/// in four groups — Navigation, Agent, Board, Window — each key a keycap
/// chip beside its word, at 12pt. Composed from `TriageLegend.groups`, the
/// tables the key monitor reads, so it cannot name a key that does nothing.
/// It replaced the one-line legend under the bar.
struct ShortcutSheet: View {
    let close: () -> Void
    @State private var query = ""

    static let width: CGFloat = 600
    static let type: CGFloat = 12
    static let listHeight: CGFloat = 420

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Text("Keyboard shortcuts")
                    .font(Theme.Text.title.prose(.semibold))
                    .foregroundStyle(Theme.text)
                    .accessibilityAddTraits(.isHeader)
                Spacer()
                Button("Done", action: close)
                    .buttonStyle(AlarmOutline(variant: .secondary))
                    .keyboardShortcut(.cancelAction)
                    .clickable()
            }
            TextField("Search the keys", text: $query)
                .textFieldStyle(.roundedBorder)
                .accessibilityLabel("Search the keys")
            // Every row of the table is more than the smallest window is
            // tall: the groups scroll, the title, Done and search stay.
            ScrollView(.vertical) {
                LazyVGrid(columns: [GridItem(.flexible(), alignment: .topLeading),
                                    GridItem(.flexible(), alignment: .topLeading)],
                          alignment: .leading, spacing: 18) {
                    ForEach(TriageLegend.matching(query), id: \.title) { group in
                        VStack(alignment: .leading, spacing: 6) {
                            Text(group.title)
                                .font(Theme.prose(Self.type, weight: .semibold))
                                .foregroundStyle(Theme.muted)
                                .accessibilityAddTraits(.isHeader)
                            ForEach(group.keys, id: \.glyph) { key in
                                HStack(spacing: 10) {
                                    KeyCaps(shortcut: key.glyph, size: Self.type)
                                        .frame(minWidth: 64, alignment: .leading)
                                    Text(key.word)
                                        .font(Theme.prose(Self.type))
                                        .foregroundStyle(Theme.text)
                                }
                                .accessibilityElement(children: .ignore)
                                .accessibilityLabel("\(key.glyph), \(key.word)")
                            }
                        }
                    }
                }
            }
            .frame(height: Self.listHeight)
        }
        .padding(20)
        .frame(width: Self.width)
        .sheetBackground(Theme.bar)
        .preferredColorScheme(.dark)
    }
}
