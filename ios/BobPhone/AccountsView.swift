import SwiftUI

/// The accounts on Your Mac, and their switch points under Advanced. The words
/// are the Mac's, drawn as sent (`AccountsRules.swift` holds the pure rules,
/// `docs/phone-contract.md`, *Your Mac*). A press asks the Mac to save it, at
/// home and away, and the control holds the new value until the next snapshot
/// shows it — a 200 means accepted, not applied.

/// Which account new work starts on: Automatic, Main, then each account, each
/// with its reading. With one account there is nothing to choose.
struct AccountsCard: View {
    @ObservedObject var client: PhoneClient
    /// The row last pressed, which wears the Mac's words about that press.
    @State private var pressed = ""
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    private var section: AccountsSection { client.snapshot.accounts }

    private var chosen: String {
        client.settlingPreferences[PhoneClient.accountsChoiceKey] ?? section.choice
    }

    var body: some View {
        LookCard {
            VStack(alignment: .leading, spacing: 0) {
                if AccountsScreen.published(section) {
                    let rows = AccountsScreen.choiceRows(section)
                    ForEach(rows) { row in
                        if row.id != rows.first?.id { MacDivider() }
                        choice(row)
                        if row.id == (pressed.isEmpty ? chosen : pressed) {
                            MacPressNote(client: client, key: PhoneClient.accountsChoiceKey)
                        }
                    }
                } else {
                    Text("Only Main is switched on, so there is nothing to choose.")
                        .lookFont(.body)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    private func tile(_ row: AccountsScreen.ChoiceRow) -> AccountTile? {
        section.accounts.first { row.id == "main" ? $0.main : $0.id == row.id }
    }

    private func choice(_ row: AccountsScreen.ChoiceRow) -> some View {
        let tile = tile(row)
        let on = chosen == row.id
        let title = row.id == "auto" ? "Automatic" : row.title
        let spoken = ([title] + (row.id == "auto" ? [AccountsScreen.automaticTitle]
                                 : [tile?.stateWord ?? "", tile?.readingLine ?? "",
                                    tile?.sessionsLine ?? ""]))
            .filter { !$0.isEmpty }.joined(separator: ", ")
        return DecryptButton {
            pressed = row.id
            send(PhoneActions.setLaunchAccountChoice, ["choice": row.id],
                 key: PhoneClient.accountsChoiceKey, want: row.id)
        } label: {
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize,
                          spacing: Look.Size.gap) {
                MacIcon(symbol: row.id == "auto" ? "arrow.triangle.branch" : "person.circle")
                VStack(alignment: .leading, spacing: 4) {
                    Text(title)
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    if row.id == "auto" {
                        fine("Main, then an account with room")
                    } else if let tile {
                        if !tile.stateWord.isEmpty {
                            LookTag(words: tile.stateWord, tone: tone(tile.badge))
                        }
                        fine(tile.readingLine)
                        if let share = AccountsScreen.share(tile) {
                            LookProgressBar(value: share, spoken: tile.readingLine)
                        }
                        fine(tile.sessionsLine)
                    }
                }
                .multilineTextAlignment(.leading)
                .frame(maxWidth: .infinity, alignment: .leading)
                Image(systemName: "checkmark")
                    .accessibilityHidden(true)
                    .lookFont(.strong)
                    .foregroundStyle(Look.accent)
                    .opacity(on ? 1 : 0)
            }
            .padding(.vertical, 8)
            .frame(minHeight: Look.Size.row)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(spoken)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    @ViewBuilder
    private func fine(_ words: String) -> some View {
        if !words.isEmpty {
            Text(words)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func tone(_ badge: String) -> LookTag.Tone {
        switch AccountsScreen.tone(for: badge) {
        case .accent: return .good
        case .attention: return .warning
        case .muted: return .plain
        }
    }

    private func send(_ action: String, _ fields: [String: String],
                      key: String, want: String) {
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

/// The two limits Dark Army switches accounts at, and the hand-off switch.
struct AccountDials: View {
    @ObservedObject var client: PhoneClient

    private var section: AccountsSection { client.snapshot.accounts }

    private func shown(_ key: String, _ mac: String) -> String {
        client.settlingPreferences[key] ?? mac
    }

    private var handoffShown: Bool {
        shown(PhoneClient.accountsHandoffKey,
              section.handoffEnabled ? "on" : "off") == "on"
    }

    var body: some View {
        LookCard {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                dial("Switch at, five hours", key: PhoneClient.accountsFiveKey,
                     field: "five_hour", value: section.fiveHourPercent,
                     chips: AccountsScreen.fiveHourChips(section))
                dial("Switch at, seven days", key: PhoneClient.accountsSevenKey,
                     field: "seven_day", value: section.sevenDayPercent,
                     chips: AccountsScreen.sevenDayChips(section))
                Toggle(isOn: Binding(
                    get: { handoffShown },
                    set: { on in
                        send(PhoneActions.setAccountHandoff,
                             ["enabled": on ? "on" : "off"],
                             key: PhoneClient.accountsHandoffKey,
                             want: on ? "on" : "off")
                    })) {
                    Text("Hand off running sessions when their account reaches its limit")
                        .lookFont(.body)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .tint(Look.accent)
                .frame(minHeight: Look.Size.target)
                MacPressNote(client: client, key: PhoneClient.accountsHandoffKey)
            }
        }
    }

    @ViewBuilder
    private func dial(_ label: String, key: String, field: String, value: Int,
                      chips: [Int]) -> some View {
        LookChoiceRow(label, value: "\(shown(key, String(value)))%") {
            ForEach(chips, id: \.self) { chip in
                DecryptButton("\(chip)%") {
                    send(PhoneActions.setAccountThresholds, [field: String(chip)],
                         key: key, want: String(chip))
                }
            }
        }
        MacPressNote(client: client, key: key)
    }

    private func send(_ action: String, _ fields: [String: String],
                      key: String, want: String) {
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
