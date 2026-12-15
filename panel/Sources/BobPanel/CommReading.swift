import SwiftUI
import AppKit

/// Reading and history in the chat (13 Dec 2026, `docs/comm-composer.md`):
/// the copy row under an agent run, the day dividers, the clipboard and the
/// earlier-messages load at the top. The rules (`CommChat.endsRun`,
/// `runMarkdown`, `plainText`, `startsDay`, `dayLabel`) are the shared,
/// byte-pinned ones in `CommChat.swift`; only the drawing is here.

/// Where a copy goes: the general pasteboard, as plain text.
enum CommClipboard {
    static func copy(_ text: String) {
        let board = NSPasteboard.general
        board.clearContents()
        board.setString(text, forType: .string)
    }
}

/// The phone's `DecryptButton`, named so the byte-pinned `Markdown.swift`
/// draws one button on both sides. The Mac has no decrypt feedback: it is
/// a plain `Button`, and the caller dresses it.
struct DecryptButton<Label: View>: View {
    let action: () -> Void
    @ViewBuilder let label: Label

    var body: some View { Button(action: action) { label } }
}

/// Which agent run the pointer is over, by the id of the run's last bubble.
/// A reference the pane holds without observing, so a pointer moving over
/// the chat redraws the copy rows alone, never the conversation.
@MainActor
final class CommHover: ObservableObject {
    @Published private(set) var run: Int?

    /// The row the pointer is on now. A run is several rows and the pointer
    /// leaves one as it enters the next, in either order: an exit clears the
    /// run only if that row is still the current one.
    private var row: Int?

    func set(_ id: Int, row rowId: Int, inside: Bool) {
        if inside {
            row = rowId
            if run != id { run = id }
        } else if row == rowId {
            row = nil
            if run == id { run = nil }
        }
    }
}

/// `copy · copy markdown · 14:07` under the last paragraph of a run, mono 10
/// muted. Its height is always kept, so the row appearing moves nothing; it
/// shows while the pointer is over the run, and for the second a copy says
/// "copied" in mint.
struct CommCopyRow: View {
    let endId: Int
    let ts: Double
    let markdown: String
    @ObservedObject var hover: CommHover
    @State private var copied: (what: String, stamp: Int)?
    @State private var stamps = 0

    var body: some View {
        let shown = hover.run == endId || copied != nil
        HStack(spacing: 6) {
            button("reply", label: "copy") { CommChat.plainText(markdown) }
            Text("·").foregroundStyle(Theme.faint)
            button("markdown", label: "copy markdown") { markdown }
            if ts > 0 {
                Text("·").foregroundStyle(Theme.faint)
                Text(CommChat.clock(ts)).foregroundStyle(Theme.muted)
            }
            Spacer(minLength: 0)
        }
        .font(Theme.mono(10))
        .opacity(shown ? 1 : 0)
    }

    private func button(_ what: String, label: String, text: @escaping () -> String) -> some View {
        Button {
            CommClipboard.copy(text())
            PanelAnalytics.track("comm_copy_pressed", ["surface": "mac", "what": what])
            stamps += 1
            let mine = stamps
            copied = (what, mine)
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: UInt64(CommChat.copiedHold * 1_000_000_000))
                if copied?.stamp == mine { copied = nil }
            }
        } label: {
            Text(copied?.what == what ? "copied" : label)
                .foregroundStyle(copied?.what == what ? Theme.accent : Theme.muted)
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel(label)
    }
}

/// A centred day mark between hairlines: "Today", "Yesterday", "Fri 11 Dec".
struct CommDayDivider: View {
    let label: String

    var body: some View {
        HStack(spacing: 10) {
            Rectangle().fill(Theme.line).frame(height: 1)
            Text(label)
                .font(Theme.mono(10))
                .foregroundStyle(Theme.subtle)
                .fixedSize()
            Rectangle().fill(Theme.line).frame(height: 1)
        }
        .padding(.vertical, 4)
        .accessibilityElement(children: .combine)
    }
}

/// Earlier messages load themselves when the reader scrolls up to the top
/// (macOS 15, which reports the scroll offset); before 15 and wherever the
/// offset is not reported, *Show earlier* stays the way. It fires on the
/// move *to* the top, never for a chat that simply starts there.
struct CommLoadsAtTop: ViewModifier {
    let hidden: Bool
    let load: () -> Void

    /// Within this many points of the top counts as at the top.
    static let slack: CGFloat = 24

    func body(content: Content) -> some View {
        if #available(macOS 15, *) {
            content.onScrollGeometryChange(for: Bool.self) { g in
                g.contentSize.height > g.containerSize.height
                    && g.contentOffset.y <= Self.slack
            } action: { was, now in
                if now, !was, hidden { load() }
            }
        } else {
            content
        }
    }
}
