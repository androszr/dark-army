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

/// "Copied", for a moment, over the chat's lower edge. Its own object, so
/// saying it redraws the note alone.
@MainActor
final class ChatCopied: ObservableObject {
    @Published private(set) var shown = false
    private var stamp = 0

    func tell() {
        stamp += 1
        let mine = stamp
        shown = true
        AccessibilityNotification.Announcement("Copied").post()
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: UInt64(CommChat.copiedHold * 1_000_000_000))
            if self.stamp == mine { self.shown = false }
        }
    }
}

struct ChatCopiedNote: View {
    @ObservedObject var copied: ChatCopied
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        Group {
            if copied.shown {
                Label("Copied", systemImage: "checkmark")
                    .lookFont(.detail, .semibold)
                    .foregroundStyle(Look.accent)
                    .padding(.horizontal, 12)
                    .frame(height: Look.Size.control)
                    .lookGlass(in: Capsule(style: .continuous))
                    .transition(.opacity)
            }
        }
        .padding(.bottom, 8)
        .animation(Motion.animation(.easeOut(duration: 0.12), reduced: reduceMotion),
                   value: copied.shown)
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

/// Copy and the time, shown while the pointer is over the message. The rest
/// of what can be done with one is in its right-click menu (`ChatMenuRow`).
private struct CommCopyParts: View {
    let ts: Double
    let copy: () -> Void

    var body: some View {
        HStack(spacing: 4) {
            Button(action: copy) {
                Image(systemName: "doc.on.doc")
                    .frame(width: 22, height: 20)
            }
            .buttonStyle(LookBareStyle(shape: RoundedRectangle(cornerRadius: 6, style: .continuous)))
            .accessibilityLabel("Copy")
            if ts > 0 { Text(CommChat.clock(ts)).monospacedDigit() }
        }
        .lookFont(.fine)
        .foregroundStyle(Look.muted)
        .fixedSize()
    }
}

/// What the pointer finds on a message, for VoiceOver, which never points:
/// the right-click menu's own rows.
struct ChatMessageActions: ViewModifier {
    let rows: [ChatMenuRow]
    let act: (ChatMenuRow) -> Void

    func body(content: Content) -> some View {
        content.accessibilityActions {
            ForEach(rows, id: \.self) { row in
                Button(row.title) { act(row) }
            }
        }
    }
}

/// When a message was written, day and time, for VoiceOver: on screen the
/// time stands only under the pointer.
enum ChatSpokenTime {
    private static let full: DateFormatter = {
        let f = DateFormatter()
        f.dateStyle = .medium
        f.timeStyle = .short
        return f
    }()

    static func words(_ ts: Double) -> String {
        ts > 0 ? full.string(from: Date(timeIntervalSince1970: ts)) : ""
    }
}

/// Under the last paragraph of a run. Its height is always kept, so the row
/// appearing moves nothing.
struct CommCopyRow: View {
    let endId: Int
    let ts: Double
    let markdown: String
    @ObservedObject var hover: CommHover
    let copied: ChatCopied

    var body: some View {
        CommCopyParts(ts: ts) {
            CommClipboard.copy(CommChat.plainText(markdown))
            PanelAnalytics.track("comm_copy_pressed", ["surface": "mac", "what": "reply"])
            copied.tell()
        }
        .opacity(hover.run == endId ? 1 : 0)
    }
}

/// Beside the person's own message.
struct CommSentRow: View {
    let id: Int
    let ts: Double
    let words: String
    @ObservedObject var hover: CommHover
    let copied: ChatCopied

    var body: some View {
        if hover.run == id {
            CommCopyParts(ts: ts) {
                CommClipboard.copy(words)
                PanelAnalytics.track("comm_copy_pressed", ["surface": "mac", "what": "reply"])
                copied.tell()
            }
        }
    }
}

/// A centred day mark: "Today", "Yesterday", "Fri 11 Dec".
struct CommDayDivider: View {
    let label: String

    var body: some View {
        HStack(spacing: 10) {
            line
            Text(label)
                .lookFont(.fine, .semibold)
                .foregroundStyle(Look.muted)
                .fixedSize()
                .accessibilityAddTraits(.isHeader)
            line
        }
        .padding(.vertical, 6)
    }

    private var line: some View {
        Rectangle().fill(Look.line).frame(height: 1).accessibilityHidden(true)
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
