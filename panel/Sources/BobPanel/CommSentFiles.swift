import AppKit
import SwiftUI

/// The files an agent handed the person (`SendUserFile`), drawn under its
/// words in the chat: a picture as a thumbnail, anything else as its name.
/// Both open in their own app on a press. Before this the chat folded the
/// call into the steps line it never draws, so screenshots sent to the person
/// showed as nothing at all (19 Dec 2026). The files are read from this Mac's
/// own disk, never fetched; one that is gone reads as its name, struck out.
struct CommSentFiles: View {
    let files: [String]
    /// `.leading` under an agent's words; `.trailing` under the person's
    /// own message, for the pictures they pasted.
    var alignment: HorizontalAlignment = .leading

    static let thumbHeight: CGFloat = 240

    static func isPicture(_ path: String) -> Bool {
        TerminalDrop.imageExtensions.contains((path as NSString).pathExtension.lowercased())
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
            ForEach(pictures, id: \.self) { CommSentPicture(path: $0) }
        }
        .padding(.bottom, 4)
    }
}

/// One sent picture: loaded off the main thread, scaled to the row's height.
private struct CommSentPicture: View {
    let path: String
    @State private var image: NSImage?
    @State private var missing = false

    var body: some View {
        Button(action: open) {
            Group {
                if let image {
                    Image(nsImage: image)
                        .resizable()
                        .aspectRatio(contentMode: .fit)
                        .frame(height: CommSentFiles.thumbHeight)
                        .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                        .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous)
                            .stroke(Theme.rule, lineWidth: 1))
                } else if missing {
                    CommSentFileRow(path: path, gone: true)
                } else {
                    RoundedRectangle(cornerRadius: 8, style: .continuous)
                        .stroke(Theme.rule, lineWidth: 1)
                        .frame(width: 120, height: CommSentFiles.thumbHeight)
                }
            }
        }
        .buttonStyle(.plain)
        .clickable(image != nil)
        .accessibilityLabel("Picture: \((path as NSString).lastPathComponent)")
        .task(id: path) {
            // The bytes off the main thread (`Data` is Sendable, `NSImage`
            // is not); the picture is made from them here.
            let bytes = await Task.detached(priority: .utility) { [path] in
                try? Data(contentsOf: URL(fileURLWithPath: path))
            }.value
            let loaded = bytes.flatMap { NSImage(data: $0) }
            image = loaded
            missing = loaded == nil
        }
    }

    private func open() {
        guard image != nil else { return }
        NSWorkspace.shared.open(URL(fileURLWithPath: path))
    }
}

/// A sent file that is not a picture, or a picture no longer on disk.
private struct CommSentFileRow: View {
    let path: String
    var gone = false

    var body: some View {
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
            .font(Theme.mono(11))
            .foregroundStyle(gone ? Theme.faint : Theme.dim)
        }
        .buttonStyle(.plain)
        .clickable(!gone)
        .accessibilityLabel(gone ? "No longer on this Mac: \((path as NSString).lastPathComponent)"
                                 : "File: \((path as NSString).lastPathComponent)")
    }
}
