import SwiftUI

/// The Scout Agent's place (`docs/scout-agent.md`): his conversation and, beside it,
/// the Scouting list with his day above it. In a narrow window the two take
/// turns; with no conversation open the list has the whole width.
struct ScoutPlace<Chat: View, Ideas: View>: View {
    let open: Bool
    let note: String
    let onOpen: () -> Void
    @ViewBuilder let chat: () -> Chat
    @ViewBuilder let ideas: () -> Ideas

    @State private var width: CGFloat = 0
    @State private var showsIdeas = false

    var body: some View {
        VStack(spacing: 0) {
            if !open {
                HStack(spacing: 10) {
                    Text(note.isEmpty ? "The Scout Agent's conversation is not open." : note)
                        .lookFont(.fine)
                        .foregroundStyle(note.isEmpty ? Look.muted : Look.needsYou)
                        .fixedSize(horizontal: false, vertical: true)
                    Button("Open the Scout Agent", action: onOpen)
                        .buttonStyle(AlarmOutline(color: Theme.accent))
                        .clickable()
                        .reportsKeyboardFocus()
                    Spacer(minLength: 0)
                }
                .padding(.horizontal, 22)
                .padding(.vertical, 8)
            } else if !ScoutLayout.bothFit(width) {
                Picker("Show", selection: $showsIdeas) {
                    Text("Conversation").tag(false)
                    Text("Ideas").tag(true)
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                .clickable()
                .padding(.horizontal, 12)
                .padding(.vertical, 6)
            }
            HStack(spacing: 0) {
                if open, ScoutLayout.bothFit(width) || !showsIdeas {
                    chat().frame(maxWidth: .infinity, maxHeight: .infinity)
                }
                if ScoutLayout.bothFit(width), open {
                    Rectangle().fill(Theme.rule).frame(width: 1)
                }
                if !open || ScoutLayout.bothFit(width) || showsIdeas {
                    ideas()
                        .frame(maxWidth: open && ScoutLayout.bothFit(width)
                               ? ScoutLayout.ideas(width) : .infinity,
                               maxHeight: .infinity)
                }
            }
        }
        .background(Theme.bg)
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
    }
}

enum ScoutLayout {
    /// The narrowest his conversation and the list each read well in.
    static let chatMin: CGFloat = 460
    static let ideasMin: CGFloat = 380

    static func bothFit(_ width: CGFloat) -> Bool { width >= chatMin + ideasMin + 1 }

    /// The list's width beside the conversation.
    static func ideas(_ width: CGFloat) -> CGFloat {
        Swift.min(Swift.max(width * 0.45, ideasMin), width - chatMin - 1)
    }
}

/// His day, his two switches and his sources, above the list. Every sentence
/// about the day is the daemon's (`ScoutDay.line`).
struct ScoutDayStrip: View {
    let day: ScoutDay
    let working: Bool
    let set: (String, Any) -> Void
    @State private var showsSources = false

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if !day.line.isEmpty {
                Text(day.day.isEmpty ? day.line : "\(day.day): \(day.line)")
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }
            Toggle("Read every day", isOn: Binding(
                get: { day.on }, set: { set("on", $0) }))
                .toggleStyle(.checkbox)
                .clickable()
            Toggle("Let the Scout Agent order a plan for a must-steal", isOn: Binding(
                get: { day.orders }, set: { set("orders", $0) }))
                .toggleStyle(.checkbox)
                .clickable()
            Text("At most one a day and three a week. Only you can start what he orders.")
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 10) {
                Picker("Reads after", selection: Binding(
                    get: { day.hour }, set: { set("hour", $0) })) {
                    ForEach(0..<24, id: \.self) { Text("\($0):00").tag($0) }
                }
                .fixedSize()
                .clickable()
                Button(showsSources ? "Hide sources" : "\(day.sources.count) sources") {
                    showsSources.toggle()
                }
                .buttonStyle(AlarmOutline(variant: .quiet))
                .clickable()
                .reportsKeyboardFocus()
            }
            if showsSources {
                ForEach(day.sources) { source in
                    VStack(alignment: .leading, spacing: 1) {
                        Text(source.title)
                            .font(Theme.Text.body.prose())
                            .foregroundStyle(Theme.text)
                        Text(source.trouble.isEmpty
                             ? source.url + (source.read.isEmpty ? "" : " · read \(source.read)")
                             : "Not read: " + source.trouble)
                            .font(Theme.mono(10))
                            .foregroundStyle(source.trouble.isEmpty ? Theme.faint : Theme.amber)
                            .lineLimit(1)
                            .truncationMode(.middle)
                    }
                }
                Text("To add or drop one, tell the Scout Agent.")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.dim)
            }
        }
        .disabled(working)
    }
}
