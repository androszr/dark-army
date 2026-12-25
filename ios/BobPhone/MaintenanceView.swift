import SwiftUI

/// Night maintenance, under Your Mac: the schedule's master switch, one switch
/// per chore and each chore's title and line, drawn verbatim from the Mac's
/// `maintenance` section. A press is held as `settlingPreferences` until a
/// snapshot reports it, following the autostart switch's shape
/// (`BoardQueueGroup`): it does not flick back for one poll after a 200. The
/// start hour stays at the desk, so there is no control for it here.
struct MaintenanceView: View {
    @ObservedObject var client: PhoneClient
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    private var section: MaintenanceSection { client.snapshot.maintenance }
    private var writable: Bool { client.snapshot.board.maintenanceWritable }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                LookCard { masterSwitch }
                MacHeading(words: "What it does")
                LookCard {
                    VStack(alignment: .leading, spacing: 0) {
                        ForEach(section.chores) { chore in
                            if chore.id != section.chores.first?.id { MacDivider() }
                            choreRow(chore)
                        }
                    }
                }
                Text(writable ? MaintenanceRules.deskLine
                              : MaintenanceRules.readOnlyLine)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 6)
            }
            .padding(Look.Size.edge)
            .containerRelativeFrame(.horizontal, alignment: .leading)
        }
        .background(Look.canvas)
        .lookBars(top: {
            LookTopBar(lead: .back { dismiss() }, title: "Night maintenance")
        }, bottom: { EmptyView() })
        .toolbar(.hidden, for: .navigationBar)
        .background(SwipeBackKeeper())
    }

    // MARK: - The master switch

    private var masterShown: Bool {
        if let want = client.settlingPreferences[MaintenanceSection.masterKey] {
            return want == "on"
        }
        return section.enabled
    }

    private var masterSwitch: some View {
        switchRow(symbol: "moon.stars", title: MaintenanceRules.masterLabel,
                  line: client.queueMark(for: MaintenanceSection.masterKey) ?? "",
                  on: masterShown, key: MaintenanceSection.masterKey) { on in
            send(action: PhoneActions.setMaintenance,
                 fields: ["enabled": on ? "on" : "off"],
                 key: MaintenanceSection.masterKey, on: on)
        }
    }

    // MARK: - One chore

    private func choreShown(_ chore: MaintenanceChore) -> Bool {
        if let want = client.settlingPreferences[MaintenanceSection.choreKey(chore.id)] {
            return want == "on"
        }
        return chore.enabled
    }

    private func choreRow(_ chore: MaintenanceChore) -> some View {
        let key = MaintenanceSection.choreKey(chore.id)
        let shown = choreShown(chore)
        // While a press waits the title stays and the waiting word goes on
        // the second line.
        return switchRow(symbol: shown ? "checkmark.circle" : "circle",
                         title: chore.title,
                         line: client.queueMark(for: key) ?? chore.line,
                         on: shown, key: key) { on in
            send(action: PhoneActions.setMaintenanceChore,
                 fields: ["chore": chore.id, "enabled": on ? "on" : "off"],
                 key: key, on: on)
        }
    }

    // MARK: - The shared face

    private func switchRow(symbol: String, title: String, line: String, on: Bool,
                           key: String, press: @escaping (Bool) -> Void) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize,
                          spacing: Look.Size.gap) {
                MacRowFace(symbol: symbol, title: title, detail: line)
                Toggle(title, isOn: Binding(get: { on }, set: { press($0) }))
                    .labelsHidden()
                    .accessibilityLabel(title)
                    .tint(Look.accent)
                    .disabled(!writable)
            }
            MacPressNote(client: client, key: key)
        }
    }

    private func send(action: String, fields: [String: String], key: String,
                      on: Bool) {
        let want = on ? "on" : "off"
        Task { @MainActor in
            let result = await client.enqueue(action: action, fields: fields,
                                              scope: key)
            if result.ok {
                client.beginSettlingPreference(key, want: want)
            } else if !result.detail.isEmpty {
                client.notePipeline(key, result.detail)
            }
        }
    }
}
