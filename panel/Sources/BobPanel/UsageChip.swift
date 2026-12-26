import AppKit
import SwiftUI

/// One rate-limit window as a chip: four lines — the name, then the percentage
/// in larger type, then a meter the width of the chip, then the reset time.
/// A chip's width is a share of a resizable window, so any width argument is a
/// guess and wrapping is refused structurally (one line per text view, trimmed
/// with a trailing ellipsis). Hover still carries the full title.
struct UsageChip: View {
    let bar: UsageBar
    var showsMark = false
    /// Whether the name line leads with the account's name — the chip
    /// opening one account's run, with more than one Claude account.
    var accountName = false
    /// The hover's account line (`UsageAccountRules.hoverLine`), or empty.
    var accountHover = ""

    /// The strip's tiers, and the same rule with them: neutral up to 75%, amber
    /// to 90%, red above — and at red the digits change colour *and* weight,
    /// because a 3pt bar is not where you put the news.
    private var tint: Color {
        guard let percent = bar.percent, !bar.stale else { return Theme.faint }
        return percent >= 90 ? Theme.danger : percent >= 75 ? Theme.attention : Theme.phosphor
    }

    private var critical: Bool {
        guard let percent = bar.percent, !bar.stale else { return false }
        return percent >= 90
    }

    private var label: String {
        let base = UsageChipText.label(kind: bar.kind, shortLabel: bar.shortLabel,
                                       title: bar.title)
        // Only the chip opening an account's run carries its name.
        guard accountName else { return base }
        return UsageAccountRules.chipLabel(bar: bar, base: base, several: true)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 4) {
                if showsMark {
                    ProviderMark(provider: bar.provider, size: 8)
                }
                Text(label)
                    .font(.system(size: 11))
                    .foregroundStyle(Theme.faint)
                    .lineLimit(1)
                    .truncationMode(.tail)
            }

            Text(figure)
                .font(.system(size: 13, weight: critical ? .semibold : .regular)
                    .monospacedDigit())
                .foregroundStyle(tint)
                .lineLimit(1)
                .truncationMode(.tail)

            // The meter takes the chip's width — a flexible column — with no
            // GeometryReader: the shape is "as wide as the chip".
            meter
                .frame(height: 3)

            Text(resetLabel)
                .font(.system(size: 9).monospacedDigit())
                .foregroundStyle(Theme.subtle)
                .lineLimit(1)
                .truncationMode(.tail)
        }
        // Vertically fixed — the four lines are what they are. Never
        // horizontally: locking width would collapse the column back to the
        // digits and take the wide meter with it.
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
        .help(helpText)
    }

    /// A stale window shows a dash and **no fill**: the figure we hold did not
    /// merely age, it restarted at zero and ours is wrong. The track is still
    /// drawn so the chip keeps its height and the row keeps one baseline —
    /// vanishing would be indistinguishable from a broken feature.
    @ViewBuilder
    private var meter: some View {
        if let percent = bar.percent, !bar.stale {
            ZStack(alignment: .leading) {
                Rectangle().fill(Theme.hair.opacity(0.45))
                GeometryReader { geo in
                    Rectangle().fill(tint)
                        .frame(width: max(2, geo.size.width * min(percent, 100) / 100))
                }
            }
        } else {
            Rectangle().fill(Theme.hair.opacity(0.35))
        }
    }

    private var figure: String {
        UsageChipText.figure(percent: bar.percent, stale: bar.stale)
    }

    /// Short form on screen — "resets 19:20" today, "resets 13 Dec, 01:00"
    /// on another day (`UsageResetText`, English whatever the Mac's
    /// locale). The full sentence is in `help`.
    private var resetLabel: String {
        var text = "—"
        if let at = bar.resetsAt, !bar.stale {
            text = UsageResetText.label(at: Date(timeIntervalSince1970: at))
        }
        // The line already refuses to wrap and trims with a trailing ellipsis,
        // so a chip too narrow for both loses the tail of the note rather than
        // changing height. The whole sentence is in `help` either way.
        if let note = UsageChipText.ageNote(asOf: bar.asOf, source: bar.source) {
            text += " · \(note)"
        }
        return text
    }

    private var helpText: String {
        var text = bar.title.isEmpty ? label : bar.title
        if bar.stale {
            text += " — this window has already reset, so the figure held is wrong, not old."
        } else if let at = bar.resetsAt {
            text += " — " + UsageResetText.label(at: Date(timeIntervalSince1970: at))
        }
        if let note = UsageChipText.ageNote(asOf: bar.asOf, source: bar.source) {
            text += " (\(note); the last refresh did not get through)"
        }
        if !accountHover.isEmpty {
            text += "\n" + accountHover
        }
        return text
    }
}
