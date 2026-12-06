import SwiftUI

/// The one opening every tucked page's controls column draws (Reports,
/// Review, Worktrees): `# <page>`, how fresh the page's data is, Refresh and
/// ‹ Board, in that order — learned once, the same on every page
/// (`plans/2026-12-05-pages-usability.md`, X1). The page's own controls
/// follow it.
struct PageColumnHeader: View {
    /// The page's name, lower case: "reports", "review", "worktrees".
    let page: String
    /// When the page's data was last read, or nil for "not yet" / live data
    /// that needs no age (Review follows the snapshot).
    var readAt: Date? = nil
    /// A read is in flight: draws the loading mark beside the age.
    var loading: Bool = false
    /// Refresh's press; nil draws no Refresh (a live page has nothing to
    /// read again).
    var onRefresh: (() -> Void)? = nil
    /// ‹ Board's press: leave the page, the board comes back.
    var onBoard: (() -> Void)? = nil
    /// Where that press lands: "Board", or "Dashboard" when the dashboard
    /// opened the page.
    var boardTitle = "Board"

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text("# \(page)")
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                Spacer(minLength: 4)
                if loading {
                    // A read in flight wears the small spinner beside its
                    // words (Q9): a wait never looks like an empty answer.
                    LoadingLine(text: PageFreshness.words(readAt: readAt, loading: true,
                                                          now: Date()),
                                font: Theme.Text.micro.mono(),
                                color: Theme.faint)
                } else if readAt != nil {
                    // Ticks on its own so the age keeps counting while the
                    // page is quiet.
                    TimelineView(.periodic(from: .now, by: 5)) { context in
                        Text(PageFreshness.words(readAt: readAt, loading: loading,
                                                 now: context.date))
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.faint)
                            .accessibilityLabel(PageFreshness.words(
                                readAt: readAt, loading: loading, now: context.date))
                    }
                }
            }
            HStack(spacing: 8) {
                if let onRefresh {
                    Button(action: onRefresh) {
                        Text("Refresh")
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.dim)
                            .padding(.horizontal, 8)
                            .padding(.vertical, 3)
                            .overlay(RoundedRectangle(cornerRadius: 3)
                                .stroke(Theme.control, lineWidth: 1))
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .clickable()
                    .reportsKeyboardFocus()
                    .accessibilityHint("Reads the \(page) again")
                }
                if let onBoard {
                    Button(action: onBoard) {
                        Text("‹ \(boardTitle)")
                            .font(Theme.mono(10, weight: .semibold))
                            .foregroundStyle(Theme.phosphor)
                            .padding(.horizontal, 8)
                            .padding(.vertical, 3)
                            .overlay(RoundedRectangle(cornerRadius: 3)
                                .stroke(Theme.control, lineWidth: 1))
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .clickable()
                    .reportsKeyboardFocus()
                    .accessibilityLabel("Back to the \(boardTitle.lowercased())")
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// How fresh a page's data is, in words. Pure, so it is tabled in tests.
enum PageFreshness {
    static func words(readAt: Date?, loading: Bool, now: Date) -> String {
        if loading { return "reading…" }
        guard let readAt else { return "" }
        let seconds = max(0, Int(now.timeIntervalSince(readAt)))
        if seconds < 5 { return "read just now" }
        if seconds < 60 { return "read \(seconds)s ago" }
        let minutes = seconds / 60
        if minutes < 60 { return "read \(minutes) min ago" }
        return "read \(minutes / 60) h ago"
    }
}
