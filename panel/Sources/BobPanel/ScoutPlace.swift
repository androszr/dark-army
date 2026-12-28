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
                    .lookFont(.body)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }
            Toggle("Read every day", isOn: Binding(
                get: { day.on }, set: { set("on", $0) }))
                .toggleStyle(.checkbox)
                .lookFont(.detail)
                .foregroundStyle(Look.text)
                .clickable()
            Toggle("Let the Scout Agent order a plan for a must-steal", isOn: Binding(
                get: { day.orders }, set: { set("orders", $0) }))
                .toggleStyle(.checkbox)
                .lookFont(.detail)
                .foregroundStyle(Look.text)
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
                .lookFont(.detail)
                .foregroundStyle(Look.text)
                .fixedSize()
                .clickable()
                Button(showsSources ? "Hide sources" : "\(day.sources.count) sources") {
                    showsSources.toggle()
                }
                .buttonStyle(.look(.quiet, .small))
                .clickable()
                .reportsKeyboardFocus()
            }
            if showsSources {
                ForEach(day.sources) { source in
                    VStack(alignment: .leading, spacing: 1) {
                        Text(source.title)
                            .lookFont(.body)
                            .foregroundStyle(Look.text)
                        Text(source.trouble.isEmpty
                             ? source.url + (source.read.isEmpty ? "" : " · read \(source.read)")
                             : "Not read: " + source.trouble)
                            .lookFont(.fine)
                            .foregroundStyle(source.trouble.isEmpty ? Look.muted : Look.warning)
                            .lineLimit(1)
                            .truncationMode(.middle)
                    }
                }
                Text("To add or drop one, tell the Scout Agent.")
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
            }
        }
        .disabled(working)
    }
}
