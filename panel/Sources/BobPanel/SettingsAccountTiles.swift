import SwiftUI

/// Settings ▸ Board ▸ Accounts, under the lines card: one rounded tile per
/// account — name, an outlined badge, the five-hour and seven-day bars, and
/// the sessions line. The words (`state_word`, `reading_line`,
/// `sessions_line`) are the daemon's, drawn verbatim, so this window and the
/// phone's Accounts page cannot disagree. No tooltip (the panel keeps none
/// outside its allowlist, `test_panel_tooltips.py`); the folder is named in
/// the lines card's "Your accounts" list, from the settings push.
struct SettingsAccountTiles: View {
    @ObservedObject var client: DaemonClient

    private var section: AccountsSection { client.snapshot.accounts }


    private let columns = [GridItem(.adaptive(minimum: 200), spacing: 10,
                                    alignment: .top)]

    var body: some View {
        if AccountTileRules.shown(section) {
            VStack(alignment: .leading, spacing: 8) {
                SettingsGroupHeading(title: "Your accounts")
                LazyVGrid(columns: columns, alignment: .leading, spacing: 10) {
                    ForEach(section.accounts) { tile in
                        tileView(tile)
                    }
                }
            }
        }
    }

    private func tileView(_ tile: AccountTile) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(tile.label)
                    .font(Theme.mono(13, weight: .semibold))
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 4)
                Text(tile.stateWord.uppercased())
                    .font(Theme.mono(10, weight: .semibold))
                    .foregroundStyle(color(AccountTileRules.tone(for: tile.badge)))
                    .padding(.horizontal, 7)
                    .padding(.vertical, 2)
                    .overlay(Capsule().stroke(
                        color(AccountTileRules.tone(for: tile.badge)),
                        lineWidth: 1))
                    .fixedSize(horizontal: false, vertical: true)
            }
            bar("5h", pct: tile.fiveHourPct, threshold: section.fiveHourPercent)
            bar("7d", pct: tile.sevenDayPct, threshold: section.sevenDayPercent)
            Text(tile.sessionsLine)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.card)
        .clipShape(RoundedRectangle(cornerRadius: Theme.cardRadius))
        .accessibilityElement(children: .combine)
    }

    private func bar(_ name: String, pct: Double?, threshold: Int) -> some View {
        let tone = AccountTileRules.barTone(pct: pct, threshold: threshold)
        let filled = pct.map { Int((min(100, max(0, $0)) / 10).rounded()) } ?? 0
        return HStack(spacing: 6) {
            Text(name)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.muted)
            Text(String(repeating: "▰", count: filled)
                 + String(repeating: "▱", count: 10 - filled))
                .font(Theme.mono(11))
                .foregroundStyle(color(tone))
            Text(pct.map { "\(Int($0.rounded()))%" } ?? "—")
                .font(Theme.mono(11))
                .foregroundStyle(Theme.muted)
        }
    }

    private func color(_ tone: AccountTileRules.Tone) -> Color {
        switch tone {
        case .accent: return Theme.accent
        case .attention: return Theme.attention
        case .danger: return Theme.danger
        case .muted: return Theme.muted
        }
    }
}
