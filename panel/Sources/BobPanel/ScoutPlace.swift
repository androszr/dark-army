import SwiftUI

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
