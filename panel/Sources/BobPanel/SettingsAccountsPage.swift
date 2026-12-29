import SwiftUI

/// The top of Settings ▸ Accounts: a tile per account with its state, its two
/// limits as rings and its sessions. The words (`state_word`,
/// `sessions_line`) are the daemon's, drawn as they come, so this window and
/// the phone's Accounts page cannot disagree.
struct SettingsAccountTiles: View {
    @ObservedObject var client: DaemonClient

    private var section: AccountsSection { client.snapshot.accounts }

    private let columns = [GridItem(.adaptive(minimum: 230), spacing: 10,
                                    alignment: .top)]

    var body: some View {
        if AccountTileRules.shown(section) {
            LazyVGrid(columns: columns, alignment: .leading, spacing: 10) {
                ForEach(section.accounts) { tile in
                    tileView(tile)
                }
            }
        }
    }

    private func tileView(_ tile: AccountTile) -> some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        return VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(tile.label)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 4)
                if !tile.stateWord.isEmpty {
                    LookTag(words: tile.stateWord, tone: tag(tile.badge)).fixedSize()
                }
            }
            if tile.fiveHourPct == nil, tile.sevenDayPct == nil {
                Text("No reading yet")
                    .lookFont(.body)
                    .foregroundStyle(Look.muted)
            } else {
                HStack(spacing: 18) {
                    ring("5 hours", pct: tile.fiveHourPct, threshold: section.fiveHourPercent)
                    ring("7 days", pct: tile.sevenDayPct, threshold: section.sevenDayPercent)
                }
            }
            VStack(alignment: .leading, spacing: 2) {
                if tile.next { Text("Next sessions start here").foregroundStyle(Look.accent) }
                if !tile.sessionsLine.isEmpty {
                    Text(tile.sessionsLine).foregroundStyle(Look.muted)
                }
            }
            .lookFont(.detail)
            .fixedSize(horizontal: false, vertical: true)
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(shape.fill(Look.card))
        .lookContrastEdge(shape)
        .accessibilityElement(children: .combine)
    }

    private func ring(_ name: String, pct: Double?, threshold: Int) -> some View {
        let ink = color(AccountTileRules.barTone(pct: pct, threshold: threshold))
        return HStack(spacing: 8) {
            ZStack {
                Circle().stroke(Look.track, lineWidth: 4)
                if let pct, pct > 0 {
                    Circle().trim(from: 0, to: min(pct, 100) / 100)
                        .stroke(ink, style: StrokeStyle(lineWidth: 4, lineCap: .round))
                        .rotationEffect(.degrees(-90))
                }
            }
            .frame(width: 34, height: 34)
            .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 0) {
                Text(pct.map { "\(Int($0.rounded()))%" } ?? "—")
                    .lookFont(.body, .semibold)
                    .foregroundStyle(Look.text)
                Text(name)
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
            }
            .fixedSize()
        }
    }

    private func tag(_ badge: String) -> LookTag.Tone {
        switch AccountTileRules.tone(for: badge) {
        case .accent: return .good
        case .attention: return .warning
        case .danger: return .failed
        case .muted: return .plain
        }
    }

    private func color(_ tone: AccountTileRules.Tone) -> LookColor {
        switch tone {
        case .accent: return Look.accent
        case .attention: return Look.warning
        case .danger: return Look.danger
        case .muted: return Look.muted
        }
    }
}

/// *Your accounts*: a row per account with its folder and its presses, then
/// adding one.
struct SettingsAccountList: View {
    let group: SettingsGroup
    let actions: SettingsActions
    @ObservedObject var state: SettingsWindowState

    static let headPrefix = "submenu:account:"

    enum Item: Identifiable, Equatable {
        case line(SettingsLine)
        case account(head: SettingsEntry, entries: [SettingsEntry])

        var id: String {
            switch self {
            case .line(let line): return line.id
            case .account(let head, _): return head.id
            }
        }
    }

    /// Every entry once, an account's own rows under its name. The group's
    /// heading already says *Your accounts*.
    static func items(_ entries: [SettingsEntry]) -> [Item] {
        var out: [Item] = []
        for entry in entries where entry.id != "submenu:account-list" {
            if entry.id.hasPrefix(headPrefix) {
                out.append(.account(head: entry, entries: []))
            } else if case .account(let head, let held)? = out.last,
                      entry.id.hasSuffix(":" + head.id.dropFirst(headPrefix.count)) {
                out[out.count - 1] = .account(head: head, entries: held + [entry])
            } else {
                out.append(.line(.entry(entry)))
            }
        }
        return out
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            SettingsGroupHeading(title: group.title)
                .settingsMarked(["submenu:account-list"], state: state)
            SettingsCard {
                ForEach(Array(Self.items(group.entries).enumerated()),
                        id: \.element.id) { index, item in
                    if index > 0 { SettingsHairline() }
                    switch item {
                    case .line(let line):
                        SettingsLineView(line: line, actions: actions, state: state)
                    case .account(let head, let entries):
                        account(head, entries)
                    }
                }
            }
        }
    }

    private func account(_ head: SettingsEntry, _ entries: [SettingsEntry]) -> some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 3) {
                Text(head.row.title)
                    .lookFont(.body, .semibold)
                    .foregroundStyle(Look.text)
                ForEach(entries.filter { $0.row.kind == .info }) { fact in
                    Text(fact.row.title)
                        .font(SettingsControls.isProseFact(fact.id)
                              ? LookType.detail.font() : Theme.mono(12))
                        .foregroundStyle(Look.muted)
                        .textSelection(.enabled)
                }
                if let login = entries.first(where: { $0.id.hasPrefix("custom:accountLogin:") }) {
                    Text(login.row.tooltip)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                }
                if let repair = entries.first(where: { $0.id.hasPrefix("custom:repairAccount:") }) {
                    Text(repair.row.tooltip)
                        .lookFont(.detail)
                        .foregroundStyle(Look.warning)
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            HStack(spacing: 6) {
                ForEach(entries.filter { $0.row.kind != .info }) { press in
                    if case .custom(let custom) = press.row.kind {
                        SettingsBorderedButton(title: press.row.title,
                                               danger: SettingsControls.drawsDanger(press.row),
                                               disabled: press.row.disabled) {
                            actions.handleCustom(custom)
                        }
                        .fixedSize()
                        .accessibilityLabel("\(press.row.title), \(head.row.title)")
                        .accessibilityHint(press.row.tooltip)
                        .modifier(SettingsAskAnchor(rowId: press.id, actions: actions,
                                                    state: state))
                    }
                }
            }
        }
        .padding(.vertical, 10)
        .padding(.horizontal, 14)
        .settingsMarked([head.id] + entries.map(\.id), state: state)
    }
}
