import SwiftUI

/// The Menu tab's Accounts page: which Claude account sessions start on, the
/// two limits Dark Army switches accounts at, the hand-off switch, and one
/// rounded tile per account by name only, with its readings and state. The
/// words are the Mac's, drawn as sent (`AccountsRules.swift` holds the pure
/// rules, `docs/phone-contract.md`, *The Menu tab's Accounts page*). A press
/// asks the Mac to save it, at home and away, and the control holds the new
/// value until the next snapshot shows it — a 200 means accepted, not applied.
struct AccountsView: View {
    @ObservedObject var client: PhoneClient

    private var section: AccountsSection { client.snapshot.accounts }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                PromptLine(path: "~/accounts")
                if client.refreshing {
                    AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                     spoken: "Checking with the Mac")
                        .id("refresh")
                }
                choiceCard
                limitsCard
                PhoneSectionHeader(title: "ACCOUNTS")
                ForEach(section.accounts) { tile in
                    accountCard(tile)
                }
                if let note = client.pipelineNotices.values.first(where: { !$0.isEmpty }) {
                    Text(note)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.amber)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .refreshable { await client.refreshNow() }
        .tint(Theme.phosphor)
    }

    // MARK: - What the controls show

    private func shown(_ key: String, _ mac: String) -> String {
        client.settlingPreferences[key] ?? mac
    }

    private var choiceShown: String {
        shown(PhoneClient.accountsChoiceKey, section.choice)
    }

    private var fiveShown: String {
        shown(PhoneClient.accountsFiveKey, String(section.fiveHourPercent))
    }

    private var sevenShown: String {
        shown(PhoneClient.accountsSevenKey, String(section.sevenDayPercent))
    }

    private var handoffShown: Bool {
        shown(PhoneClient.accountsHandoffKey,
              section.handoffEnabled ? "on" : "off") == "on"
    }

    // MARK: - Sessions start on

    private var choiceCard: some View {
        card {
            heading("SESSIONS START ON")
            ForEach(AccountsScreen.choiceRows(section)) { row in
                DecryptButton {
                    send(PhoneActions.setLaunchAccountChoice,
                         ["choice": row.id],
                         key: PhoneClient.accountsChoiceKey, want: row.id)
                } label: {
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Text(choiceShown == row.id ? "(•)" : "( )")
                            .font(Theme.mono(13))
                            .foregroundStyle(Theme.phosphor)
                        Text(row.title)
                            .font(Theme.mono(13))
                            .foregroundStyle(Theme.phosphorBright)
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .frame(minHeight: 44)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(row.title)
                .accessibilityAddTraits(choiceShown == row.id ? .isSelected : [])
            }
        }
    }

    // MARK: - Switch accounts at

    private var limitsCard: some View {
        card {
            heading("SWITCH ACCOUNTS AT")
            chipRow(title: "Five hours",
                    chips: AccountsScreen.fiveHourChips(section),
                    selected: fiveShown) { value in
                send(PhoneActions.setAccountThresholds,
                     ["five_hour": String(value)],
                     key: PhoneClient.accountsFiveKey, want: String(value))
            }
            chipRow(title: "Seven days",
                    chips: AccountsScreen.sevenDayChips(section),
                    selected: sevenShown) { value in
                send(PhoneActions.setAccountThresholds,
                     ["seven_day": String(value)],
                     key: PhoneClient.accountsSevenKey, want: String(value))
            }
            Toggle(isOn: Binding(
                get: { handoffShown },
                set: { on in
                    send(PhoneActions.setAccountHandoff,
                         ["enabled": on ? "on" : "off"],
                         key: PhoneClient.accountsHandoffKey,
                         want: on ? "on" : "off")
                })) {
                Text("Hand off running sessions when their account reaches its limit")
                    .font(Theme.mono(13))
                    .foregroundStyle(Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(minHeight: 44)
        }
    }

    private func chipRow(title: String, chips: [Int], selected: String,
                         action: @escaping (Int) -> Void) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title)
                .font(Theme.mono(13))
                .foregroundStyle(Theme.phosphorBright)
                .fixedSize(horizontal: false, vertical: true)
            // Wraps rather than clipping or scrolling sideways: the row is a
            // flow of capsules at every text size.
            AccountsFlow(spacing: 8) {
                ForEach(chips, id: \.self) { value in
                    let on = String(value) == selected
                    DecryptButton { action(value) } label: {
                        Text("\(value)%")
                            .font(Theme.mono(13, weight: on ? .semibold : .regular))
                            .foregroundStyle(on ? Theme.accentInk : Theme.phosphor)
                            .padding(.horizontal, 12)
                            .frame(minHeight: 44)
                            .background(on ? Theme.phosphor : Color.clear)
                            .clipShape(Capsule())
                            .overlay(Capsule().stroke(Theme.phosphor, lineWidth: 1))
                            .contentShape(Capsule())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("\(title) \(value) percent")
                    .accessibilityAddTraits(on ? .isSelected : [])
                }
            }
        }
    }

    // MARK: - One account

    private func accountCard(_ tile: AccountTile) -> some View {
        card {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(tile.label)
                    .font(Theme.mono(13, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityAddTraits(.isHeader)
                Text(tile.stateWord.uppercased())
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(color(for: tile.badge))
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .overlay(Capsule().stroke(color(for: tile.badge), lineWidth: 1))
                    .fixedSize(horizontal: false, vertical: true)
            }
            Text("5h \(AccountsScreen.bar(tile.fiveHourPct))  7d \(AccountsScreen.bar(tile.sevenDayPct))")
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
            Text(tile.readingLine)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
            Text(tile.sessionsLine)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
        }
        .accessibilityElement(children: .combine)
    }

    private func color(for badge: String) -> Color {
        switch AccountsScreen.tone(for: badge) {
        case .accent: return Theme.phosphor
        case .attention: return Theme.amber
        case .muted: return Theme.dim
        }
    }

    // MARK: - Pieces

    private func heading(_ text: String) -> some View {
        Text(text)
            .font(Theme.Text.micro.mono(.semibold))
            .tracking(0.8)
            .foregroundStyle(Theme.faint)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
    }

    /// The board's rounded card: `Theme.card` on a `Theme.cardRadius` corner.
    private func card<Content: View>(@ViewBuilder _ content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 8) { content() }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Theme.card)
            .clipShape(RoundedRectangle(cornerRadius: Theme.cardRadius))
            .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius)
                .stroke(Theme.control, lineWidth: 1))
    }

    // MARK: - Sending

    /// Ask the Mac to save one dial, then hold the value asked for until a
    /// snapshot carries it (`PhoneClient.beginSettlingPreference`).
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

/// A wrapping row: children flow left to right and onto the next line.
private struct AccountsFlow: Layout {
    var spacing: CGFloat = 8

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews,
                      cache: inout ()) -> CGSize {
        let width = proposal.width ?? .infinity
        var x: CGFloat = 0, y: CGFloat = 0, rowHeight: CGFloat = 0
        var widest: CGFloat = 0
        for view in subviews {
            let size = view.sizeThatFits(.unspecified)
            if x > 0 && x + size.width > width {
                x = 0; y += rowHeight + spacing; rowHeight = 0
            }
            x += size.width + spacing
            rowHeight = max(rowHeight, size.height)
            widest = max(widest, x - spacing)
        }
        return CGSize(width: widest, height: y + rowHeight)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize,
                       subviews: Subviews, cache: inout ()) {
        var x = bounds.minX, y = bounds.minY, rowHeight: CGFloat = 0
        for view in subviews {
            let size = view.sizeThatFits(.unspecified)
            if x > bounds.minX && x + size.width > bounds.maxX {
                x = bounds.minX; y += rowHeight + spacing; rowHeight = 0
            }
            view.place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(size))
            x += size.width + spacing
            rowHeight = max(rowHeight, size.height)
        }
    }
}
