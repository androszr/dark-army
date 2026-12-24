import SwiftUI

/// The Menu tab's Maintenance screen: scheduled maintenance's master switch,
/// one switch per chore and each chore's line, drawn verbatim from the Mac's
/// `maintenance` section. A press is held as `settlingPreferences` until a
/// snapshot reports it, following the autostart switch's shape
/// (`BoardQueueGroup`): it does not flick back for one poll after a 200. The
/// start hour stays at the desk, so there is no control for it here.
struct MaintenanceView: View {
    @ObservedObject var client: PhoneClient

    private var section: MaintenanceSection { client.snapshot.maintenance }
    private var writable: Bool { client.snapshot.board.maintenanceWritable }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                PromptLine(path: "~/maintenance")
                masterSwitch
                ForEach(section.chores) { chore in
                    choreRow(chore)
                }
                Text(writable ? MaintenanceRules.deskLine
                              : MaintenanceRules.readOnlyLine)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.phosphor)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Theme.bg)
        .navigationTitle("maintenance")
        .decryptSurface("MaintenanceView")
        .navigationBarTitleDisplayMode(.inline)
        .tint(Theme.phosphor)
    }

    // MARK: - The master switch

    private var masterShown: Bool {
        if let want = client.settlingPreferences[MaintenanceSection.masterKey] {
            return want == "on"
        }
        return section.enabled
    }

    private var masterSwitch: some View {
        switchRow(label: MaintenanceRules.masterLabel, on: masterShown,
                  key: MaintenanceSection.masterKey) {
            send(action: PhoneActions.setMaintenance,
                 fields: ["enabled": masterShown ? "off" : "on"],
                 key: MaintenanceSection.masterKey, on: !masterShown)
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
        return VStack(alignment: .leading, spacing: 4) {
            switchRow(label: chore.title, on: shown, key: key) {
                send(action: PhoneActions.setMaintenanceChore,
                     fields: ["chore": chore.id, "enabled": shown ? "off" : "on"],
                     key: key, on: !shown)
            }
            Text(chore.line)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.phosphor)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.leading, 28)
        }
    }

    // MARK: - The shared face

    private func switchRow(label: String, on: Bool, key: String,
                           press: @escaping () -> Void) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            DecryptButton {
                if writable { press() }
            } label: {
                HStack(spacing: 10) {
                    Text(on ? "[x]" : "[ ]")
                        .font(Theme.mono(13))
                        .foregroundStyle(Theme.phosphor)
                    Text(client.queueMark(for: key) ?? label)
                        .font(Theme.mono(13))
                        .foregroundStyle(Theme.phosphorBright)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(minHeight: 44)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .disabled(!writable)
            .accessibilityLabel(label)
            .accessibilityValue(on ? "on" : "off")
            .accessibilityAddTraits(on ? .isSelected : [])
            notice(for: key)
            Rectangle().fill(Theme.hair).frame(height: 1)
        }
    }

    @ViewBuilder
    private func notice(for key: String) -> some View {
        if let text = client.queueNote(for: key)?.text ?? client.pipelineNotices[key],
           !text.isEmpty {
            Text(text)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.attention)
                .onAppear { client.readQueueNote(for: key) }
                .onChange(of: text) { _, _ in client.readQueueNote(for: key) }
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
