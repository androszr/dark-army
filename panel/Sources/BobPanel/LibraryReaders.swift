import AppKit
import SwiftUI

// The Library's readers: the plan's, and the parts both readers share.

enum LibraryRowShape {
    static let shape = RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
}

/// The presses that leave the page, and the two clipboard ones.
enum LibraryFiles {
    static func copy(_ path: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(path, forType: .string)
    }

    static func exists(_ path: String) -> Bool {
        !path.isEmpty && FileManager.default.fileExists(atPath: path)
    }

    static func showInFinder(_ path: String) {
        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
    }
}

/// The entries of a row's right-click and of the reader's ⋯. An entry that
/// cannot act is absent.
struct LibraryRowMenu: View {
    let path: String
    var fileAll: (() -> Void)? = nil
    var showOnBoard: (() -> Void)? = nil

    var body: some View {
        if let fileAll {
            Button("File Follow-ups as Cards", action: fileAll)
        }
        if let showOnBoard {
            Button("Show on Board", action: showOnBoard)
        }
        Button("Copy Path") { LibraryFiles.copy(path) }
            .keyboardShortcut("c", modifiers: [.command, .option])
        if LibraryFiles.exists(path) {
            Button("Show in Finder") { LibraryFiles.showInFinder(path) }
        }
    }
}

struct LibraryPathLine: View {
    let path: String

    var body: some View {
        Text(path)
            .font(.system(size: Look.TypeSize.fine, design: .monospaced))
            .foregroundStyle(Look.subtle)
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// Space scrolls the reader: an empty view inside the scroll that pages its
/// enclosing `NSScrollView` each time `request` steps.
struct LibraryPager: NSViewRepresentable {
    let request: Int

    final class Holder {
        var seen: Int?
    }

    func makeCoordinator() -> Holder { Holder() }

    func makeNSView(context: Context) -> NSView {
        context.coordinator.seen = request
        return NSView()
    }

    func updateNSView(_ view: NSView, context: Context) {
        guard context.coordinator.seen != request else { return }
        context.coordinator.seen = request
        guard let scroll = view.enclosingScrollView,
              let document = scroll.documentView else { return }
        let clip = scroll.contentView
        let end = max(0, document.frame.height - clip.bounds.height)
        let step = clip.bounds.height * 0.85
        let y = document.isFlipped ? min(end, clip.bounds.origin.y + step)
            : max(0, clip.bounds.origin.y - step)
        clip.scroll(to: NSPoint(x: 0, y: y))
        scroll.reflectScrolledClipView(clip)
    }
}

/// The line over a reader: the tag, where and when, Open card and ⋯. It
/// stacks where one line has no room.
struct LibraryReaderHead<Menu_: View>: View {
    let tag: String
    var tone: LookTag.Tone = .good
    let place: String
    let openCard: (() -> Void)?
    /// The report failed its shape check.
    var unchecked = false
    @ViewBuilder let menu: () -> Menu_

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 8) {
                words
                Spacer(minLength: 8)
                buttons
            }
            VStack(alignment: .leading, spacing: 6) {
                words
                buttons
            }
        }
    }

    private var words: some View {
        HStack(spacing: 8) {
            LookTag(words: tag, tone: tone)
            if unchecked { LookTag(words: "unchecked", tone: .warning) }
            Text(place)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private var buttons: some View {
        HStack(spacing: 6) {
            if let openCard {
                LookVerbButton(verb: LookVerb(id: "open_card", title: "Open card",
                                              role: .plain, action: openCard))
                    .fixedSize()
            }
            Menu {
                menu()
            } label: {
                Image(systemName: "ellipsis")
                    .accessibilityHidden(true)
            }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize()
            .clickable()
            .accessibilityLabel("More")
        }
    }
}

/// One plan opened: its text as read once, the technical part folded, and
/// Approve the plan above it while the plan waits.
struct LibraryPlanReader: View {
    @ObservedObject var state: LibraryState
    let row: PlanRow
    let document: PlanDocument
    let card: BoardCard?
    /// The filled button while the plan waits and nothing is held.
    let approve: LookVerb?
    let now: Date
    let openCard: (() -> Void)?
    let showOnBoard: (() -> Void)?

    @State private var detailOpen = false

    private var waiting: Bool {
        card.map { LibraryRules.waits($0) && !state.isApproved($0, digest: document.digest) }
            ?? false
    }

    private var tag: String {
        if waiting { return "Waiting for your approval" }
        let column = card.map { LibraryRules.columnWords($0.column) } ?? ""
        return column.isEmpty ? "Plan" : column
    }

    private var place: String {
        [row.project, LibraryRules.dayWords(row.day, now: now)]
            .filter { !$0.isEmpty }.joined(separator: " · ")
    }

    var body: some View {
        let split = PlanSplit.split(document.body)
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            LibraryReaderHead(tag: tag, tone: waiting ? .warning : .good, place: place,
                              openCard: openCard) {
                LibraryRowMenu(path: document.path, showOnBoard: showOnBoard)
            }
            Text(document.title.isEmpty ? row.displayTitle : document.title)
                .lookFont(.headline)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            approval
            text(split.summary)
            if let detail = split.detail {
                Button { detailOpen.toggle() } label: {
                    HStack(spacing: 6) {
                        Image(systemName: detailOpen ? "chevron.down" : "chevron.right")
                            .accessibilityHidden(true)
                        Text("Technical detail")
                    }
                    .lookFont(.strong)
                    .foregroundStyle(Look.accent)
                    .frame(minHeight: Look.Size.control)
                }
                .buttonStyle(LookBareStyle(shape: LibraryRowShape.shape))
                .accessibilityValue(detailOpen ? "shown" : "hidden")
                if detailOpen { text(detail) }
            }
            LibraryPathLine(path: document.path)
        }
    }

    private func text(_ source: String) -> some View {
        DocumentProseView(source: source, base: Look.TypeSize.body, reader: .plan)
            .equatable()
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder
    private var approval: some View {
        if let card {
            let id = LibraryState.approveID(card.id)
            if let approve {
                LookVerbButton(verb: approve, size: .large).fixedSize()
            } else if state.isApproved(card, digest: document.digest) {
                LookTag(words: "Approved", symbol: "checkmark", tone: .good)
            }
            if let words = state.refusals[id] { LookRefused(words: words) }
        }
    }
}
