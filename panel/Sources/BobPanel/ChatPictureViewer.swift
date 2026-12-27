import AppKit
import SwiftUI

/// The large picture: one layer over the whole panel, dark behind it, for a
/// picture pressed in a chat. Escape, Space or a press beside it closes it, and that
/// Escape reaches nothing else; the arrows walk the pictures of the same
/// message; hiding the panel closes it.
@MainActor
final class ChatPictureViewer: ObservableObject {
    static let shared = ChatPictureViewer()

    struct Shown: Equatable {
        var paths: [String]
        var index: Int
        var from: String
        var guarded: Set<String>
        var current: String { paths[index] }
    }

    @Published private(set) var shown: Shown?
    private weak var window: NSWindow?
    private weak var caret: NSResponder?

    func open(_ paths: [String], at index: Int, from: String, guarded: Set<String>) {
        guard paths.indices.contains(index) else { return }
        if shown == nil {
            window = NSApp.keyWindow
            caret = window?.firstResponder
        }
        shown = Shown(paths: paths, index: index, from: from, guarded: guarded)
        count("large")
    }

    func step(_ by: Int) {
        guard var next = shown else { return }
        let to = next.index + by
        guard next.paths.indices.contains(to) else { return }
        next.index = to
        shown = next
    }

    /// Put away, and the caret given back to the composer.
    func close() {
        guard shown != nil else { return }
        shown = nil
        defer { window = nil; caret = nil }
        guard let window, window.isVisible else { return }
        if let field = caret as? CyberNSTextView, field.window === window {
            window.makeFirstResponder(field)
        } else if let field = window.contentView.flatMap(Self.composer) {
            window.makeFirstResponder(field)
        }
    }

    private static func composer(in view: NSView) -> CyberNSTextView? {
        if view.isHiddenOrHasHiddenAncestor { return nil }
        if let field = view as? CyberNSTextView { return field }
        for sub in view.subviews {
            if let found = composer(in: sub) { return found }
        }
        return nil
    }

    /// The panel's keys while a picture is up: true when the press was taken.
    /// Every key without ⌘ or ⌃ is, so nothing behind the layer reads it.
    func handle(keyCode: UInt16, modifiers: NSEvent.ModifierFlags) -> Bool {
        guard shown != nil,
              modifiers.intersection([.command, .control]).isEmpty else { return false }
        switch keyCode {
        case 53, 49: close()
        case 123: step(-1)
        case 124: step(1)
        default: break
        }
        return true
    }

    /// The picture's file, where it may be opened.
    var file: String? {
        shown.flatMap { CommSentPicture.admissible($0.current, guarded: $0.guarded.contains($0.current)) }
    }

    func copy() {
        guard let file, let image = NSImage(contentsOfFile: file) else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.writeObjects([image, URL(fileURLWithPath: file) as NSURL])
    }

    func openInPreview() {
        guard let file else { return }
        count("preview")
        let url = URL(fileURLWithPath: file)
        if let preview = NSWorkspace.shared.urlForApplication(
            withBundleIdentifier: "com.apple.Preview") {
            NSWorkspace.shared.open([url], withApplicationAt: preview,
                                    configuration: NSWorkspace.OpenConfiguration())
        } else {
            NSWorkspace.shared.open(url)
        }
    }

    private func count(_ action: String) {
        PanelAnalytics.track("comm_picture_opened",
                             ["surface": "mac", "from": shown?.from ?? "agent",
                              "action": action])
    }
}

/// Puts the large picture over everything it is applied to, which takes no
/// press and says nothing while one is up.
struct ChatPictureCover: ViewModifier {
    @ObservedObject private var viewer = ChatPictureViewer.shared

    func body(content: Content) -> some View {
        content
            .cursorAffordances(viewer.shown == nil)
            .allowsHitTesting(viewer.shown == nil)
            .accessibilityHidden(viewer.shown != nil)
            .overlay { ChatPictureLayer() }
    }
}

struct ChatPictureLayer: View {
    @ObservedObject private var viewer = ChatPictureViewer.shared

    var body: some View {
        if let shown = viewer.shown {
            // A new picture starts fitted, and the last one's pixels go.
            ChatPictureStage(shown: shown)
                .id(shown.current)
        }
    }
}

private struct ChatPictureStage: View {
    let shown: ChatPictureViewer.Shown
    /// Past this many pixels long the file is decoded smaller.
    private static let longest = 8000

    @State private var image: CGImage?
    @State private var natural = CGSize.zero
    @State private var missing = false
    @State private var actual = false

    var body: some View {
        ZStack(alignment: .topTrailing) {
            // The strip beside the buttons is beside the picture too.
            Color.black.opacity(0.9)
                .onTapGesture { ChatPictureViewer.shared.close() }
            GeometryReader { geo in
                ScrollView([.horizontal, .vertical]) {
                    ZStack {
                        // A press beside the picture closes it.
                        Color.clear
                            .contentShape(Rectangle())
                            .onTapGesture { ChatPictureViewer.shared.close() }
                        picture(in: geo.size)
                    }
                    .frame(minWidth: geo.size.width, minHeight: geo.size.height)
                }
            }
            .padding(.top, 48)
            HStack(spacing: 10) {
                if image != nil, let file = ChatPictureViewer.shared.file {
                    ShareLink(item: URL(fileURLWithPath: file)) { word("Share") }
                        .buttonStyle(.plain)
                        .clickable()
                    Button { ChatPictureViewer.shared.copy() } label: { word("Copy") }
                        .buttonStyle(.plain)
                        .clickable()
                }
                Button { ChatPictureViewer.shared.openInPreview() } label: {
                    word("Open in Preview")
                }
                .buttonStyle(.plain)
                .clickable(image != nil)
                .disabled(image == nil)
                Button { ChatPictureViewer.shared.close() } label: {
                    Image(systemName: "xmark")
                        .font(.system(size: 12, weight: .semibold))
                        .frame(width: 30, height: 30)
                        .background(Circle().fill(Color.white.opacity(0.16)))
                        .contentShape(Circle())
                }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityLabel("Close picture")
            }
            .foregroundStyle(Color.white)
            .padding(10)
        }
        .ignoresSafeArea()
        .accessibilityAddTraits(.isModal)
        .task { await load() }
        // A full-size picture stays on a dark ground.
        .environment(\.colorScheme, .dark)
    }

    private func word(_ words: String) -> some View {
        Text(words)
            .font(Theme.prose(12, weight: .medium))
            .padding(.horizontal, 12)
            .padding(.vertical, 6)
            .background(Capsule().fill(Color.white.opacity(0.16)))
    }

    @ViewBuilder
    private func picture(in room: CGSize) -> some View {
        if let image {
            let fit = min(1, (room.width - 32) / natural.width, (room.height - 32) / natural.height)
            let scale = actual ? 1 : max(0, fit)
            Image(image, scale: 1, label: Text("Picture, press for full size"))
                .resizable()
                .frame(width: natural.width * scale, height: natural.height * scale)
                .onTapGesture { actual.toggle() }
                .clickable()
                .accessibilityAddTraits(.isButton)
        } else if missing {
            Text(CommPictureSlot.goneWords)
                .font(Theme.prose(13))
                .foregroundStyle(Color.white.opacity(0.7))
        } else {
            LoadingLine(text: "opening the picture")
        }
    }

    private func load() async {
        let path = shown.current
        let guarded = shown.guarded.contains(path)
        let longest = Self.longest
        let found = await Task.detached(priority: .userInitiated) { () -> (CGImage, CGSize)? in
            guard let file = CommSentPicture.admissible(path, guarded: guarded),
                  let size = CommPictureFile.naturalSize(file),
                  let image = CommPictureFile.decoded(file, pixels: longest) else { return nil }
            return (image, size)
        }.value
        guard let found else {
            missing = true
            return
        }
        natural = found.1
        image = found.0
    }
}
