import AppKit
import ImageIO
import SwiftUI

/// The files drawn with a chat message: what an agent handed the person
/// (`SendUserFile`), under its words, and the pictures the person sent, above
/// theirs. A picture is drawn and opens large over the panel
/// (`ChatPictureViewer`); anything else reads as its name and opens in its own
/// app. Before this the chat folded an agent's call into the steps line it
/// never draws, so screenshots sent to the person showed as nothing at all
/// (19 Dec 2026). The files are read from this Mac's own disk, never fetched.
struct CommSentFiles: View {
    let files: [String]
    /// `.leading` under an agent's words; `.trailing` above the person's own
    /// message.
    var alignment: HorizontalAlignment = .leading
    /// The paths that came out of the person's words: each is opened only
    /// from inside the attachments folder.
    var guarded: Set<String> = []
    /// Who sent them, `person` or `agent`.
    var from = "agent"

    static func isPicture(_ path: String) -> Bool {
        CommSentPicture.extensions.contains((path as NSString).pathExtension.lowercased())
    }

    /// The journal's files and the pictures named in the words as one list.
    static func merged(_ files: [String], _ sent: [String]) -> [String] {
        var seen = Set<String>()
        return (files + sent).filter {
            seen.insert(($0 as NSString).expandingTildeInPath).inserted
        }
    }

    var body: some View {
        let pictures = files.filter(Self.isPicture)
        let others = files.filter { !Self.isPicture($0) }
        VStack(alignment: alignment, spacing: 8) {
            if !pictures.isEmpty {
                // Laid out whole when the row fits, so the person's pictures
                // sit against the right edge; scrolled sideways when it does not.
                ViewThatFits(in: .horizontal) {
                    row(pictures)
                    ScrollView(.horizontal, showsIndicators: true) {
                        row(pictures)
                    }
                }
            }
            ForEach(others, id: \.self) { CommSentFileRow(path: $0) }
        }
        .frame(maxWidth: .infinity, alignment: alignment == .trailing ? .trailing : .leading)
    }

    private func row(_ pictures: [String]) -> some View {
        HStack(alignment: .top, spacing: 10) {
            ForEach(pictures, id: \.self) {
                CommSentPicture(path: $0, guarded: guarded.contains($0), from: from,
                                siblings: pictures, guardedSiblings: guarded)
            }
        }
        .padding(.bottom, 4)
    }
}

/// The room a picture takes in the chat: the same height while it loads, once
/// it is drawn and when it is gone, so the conversation never jumps.
enum CommPictureSlot {
    static let height: CGFloat = 240
    static let maxWidth: CGFloat = 360
    /// The width held until the file's header is read.
    static let loadingWidth: CGFloat = 120
    static let goneWidth: CGFloat = 200
    static let goneWords = "This picture is no longer on the Mac"

    /// `natural` (in points) fitted inside the slot, never enlarged.
    static func fitted(_ natural: CGSize) -> CGSize {
        guard natural.width > 0, natural.height > 0 else { return .zero }
        let scale = min(1, height / natural.height, maxWidth / natural.width)
        return CGSize(width: (natural.width * scale).rounded(),
                      height: (natural.height * scale).rounded())
    }
}

/// Reading a picture, all of it off the main thread.
enum CommPictureFile {
    /// The picture's own size in points, from its header alone: pixels at
    /// the resolution it states, turned the way it is meant to be seen.
    static func naturalSize(_ path: String) -> CGSize? {
        guard let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil),
              let props = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let width = props[kCGImagePropertyPixelWidth] as? CGFloat,
              let height = props[kCGImagePropertyPixelHeight] as? CGFloat,
              width > 0, height > 0 else { return nil }
        let dpi = (props[kCGImagePropertyDPIWidth] as? CGFloat) ?? 72
        let point = dpi > 72 ? 72 / dpi : 1
        let turned = ((props[kCGImagePropertyOrientation] as? Int) ?? 1) >= 5
        return CGSize(width: (turned ? height : width) * point,
                      height: (turned ? width : height) * point)
    }

    /// The picture decoded at most `pixels` long, never the whole file.
    static func decoded(_ path: String, pixels: Int) -> CGImage? {
        guard let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil)
        else { return nil }
        return CGImageSourceCreateThumbnailAtIndex(source, 0, [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: max(1, pixels),
            kCGImageSourceShouldCacheImmediately: true,
        ] as CFDictionary)
    }
}

/// The person's messages are drawn again about once a second: each one's
/// words and pictures are worked out once.
@MainActor
enum CommSentMemo {
    private static var held: [String: SentPictures.Split] = [:]

    static func split(_ text: String) -> SentPictures.Split {
        if let hit = held[text] { return hit }
        let split = SentPictures.split(text)
        if held.count > 500 { held = [:] }
        held[text] = split
        return split
    }
}

struct CommSentPicture: View {
    let path: String
    /// Named in the person's words: opened only from the attachments folder.
    var guarded = false
    var from = "agent"
    /// The pictures of the same message, for the large picture's arrows.
    var siblings: [String] = []
    var guardedSiblings: Set<String> = []

    static let extensions: Set<String> = TerminalDrop.imageExtensions.union(["heic"])

    private struct Held {
        var image: CGImage
        var size: CGSize
    }

    /// Small pictures already made, so a row drawn again does not blank.
    @MainActor private static var made: [String: Held] = [:]

    /// A test's hand on a load, awaited before the file is read. Nil in the app.
    @MainActor static var beforeLoad: (@MainActor () async -> Void)?

    /// Whether a sent picture's small copy has been made.
    @MainActor static func isMade(_ path: String) -> Bool { made["1" + path] != nil }

    @State private var size: CGSize?
    @State private var image: CGImage?
    @State private var missing = false

    /// The path to open, or nil: a sent picture's real file must lie inside
    /// the attachments folder and not be a link (`CardAttachments.resolve`'s
    /// rule). An agent's file lives anywhere.
    nonisolated static func admissible(_ path: String, guarded: Bool) -> String? {
        let full = (path as NSString).expandingTildeInPath
        guard guarded else {
            return FileManager.default.fileExists(atPath: full) ? full : nil
        }
        if let kind = (try? FileManager.default.attributesOfItem(atPath: full))?[.type]
            as? FileAttributeType, kind == .typeSymbolicLink { return nil }
        let base = CardAttachments.dir.standardizedFileURL.resolvingSymlinksInPath().path
        let real = URL(fileURLWithPath: full).standardizedFileURL.resolvingSymlinksInPath().path
        let prefix = base.hasSuffix("/") ? base : base + "/"
        guard real.hasPrefix(prefix) else { return nil }
        return CardAttachments.resolve(String(real.dropFirst(prefix.count)))
    }

    var body: some View {
        let held = image == nil ? Self.made[key] : nil
        let shown = image ?? held?.image
        let fitted = (size ?? held?.size).map(CommPictureSlot.fitted)
        Button(action: open) {
            ZStack {
                if let shown, let fitted {
                    Image(decorative: shown, scale: 1)
                        .resizable()
                        .frame(width: fitted.width, height: fitted.height)
                        .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                        .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous)
                            .stroke(Look.line, lineWidth: 1))
                } else if missing {
                    Text(CommPictureSlot.goneWords)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .multilineTextAlignment(.center)
                        .padding(12)
                } else {
                    RoundedRectangle(cornerRadius: 8, style: .continuous)
                        .stroke(Look.line, lineWidth: 1)
                }
            }
            .frame(width: missing ? CommPictureSlot.goneWidth
                          : fitted?.width ?? CommPictureSlot.loadingWidth,
                   height: CommPictureSlot.height)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable(shown != nil)
        // Tab reaches it, Space opens it large; a drag takes the file out.
        .focusable(shown != nil)
        .onKeyPress(.space) {
            open()
            return .handled
        }
        .onDrag {
            Self.admissible(path, guarded: guarded)
                .flatMap { NSItemProvider(contentsOf: URL(fileURLWithPath: $0)) } ?? NSItemProvider()
        }
        .accessibilityLabel(missing ? CommPictureSlot.goneWords
                            : from == "person" ? "Picture you sent"
                            : "Picture: \((path as NSString).lastPathComponent)")
        .task(id: path) { await load() }
    }

    private var key: String { "\(guarded ? 1 : 0)\(path)" }

    private func load() async {
        let guarded = guarded, path = path
        if let hold = Self.beforeLoad { await hold() }
        let found = await Task.detached(priority: .utility) { () -> (String, CGSize)? in
            guard let file = CommSentPicture.admissible(path, guarded: guarded),
                  let size = CommPictureFile.naturalSize(file) else { return nil }
            return (file, size)
        }.value
        guard let (file, natural) = found else {
            image = nil
            missing = true
            Self.made[key] = nil
            return
        }
        size = natural
        missing = false
        if let held = Self.made[key], held.size == natural {
            image = held.image
            return
        }
        let fitted = CommPictureSlot.fitted(natural)
        let pixels = Int((max(fitted.width, fitted.height) * 2).rounded(.up))
        let small = await Task.detached(priority: .utility) {
            CommPictureFile.decoded(file, pixels: pixels)
        }.value
        guard let small else {
            missing = true
            return
        }
        if Self.made.count >= 48 { Self.made = [:] }
        Self.made[key] = Held(image: small, size: natural)
        image = small
    }

    private func open() {
        guard image != nil || Self.made[key] != nil else { return }
        let all = siblings.isEmpty ? [path] : siblings
        ChatPictureViewer.shared.open(all, at: all.firstIndex(of: path) ?? 0, from: from,
                                      guarded: guarded ? guardedSiblings.union([path])
                                                       : guardedSiblings)
    }
}

/// A sent file that is not a picture, or one no longer on disk.
private struct CommSentFileRow: View {
    let path: String

    var body: some View {
        let gone = !FileManager.default.fileExists(atPath: (path as NSString).expandingTildeInPath)
        Button {
            guard !gone else { return }
            NSWorkspace.shared.open(URL(fileURLWithPath: path))
        } label: {
            HStack(spacing: 6) {
                Image(systemName: gone ? "doc.badge.ellipsis" : "doc")
                    .accessibilityHidden(true)
                Text((path as NSString).lastPathComponent)
                    .strikethrough(gone)
                    .lineLimit(1)
                    .truncationMode(.middle)
            }
            .lookFont(.detail)
            .foregroundStyle(gone ? Look.muted : Look.text)
        }
        .buttonStyle(.plain)
        .clickable(!gone)
        .accessibilityLabel(gone ? "No longer on this Mac: \((path as NSString).lastPathComponent)"
                                 : "File: \((path as NSString).lastPathComponent)")
    }
}
