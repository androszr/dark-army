import AppKit

/// **A file the card window lists can be dragged like a file from Finder**
/// — its attachments and its "Referenced files" — onto a hosted terminal or
/// the Comm chat, which then type its path by their one rule
/// (`TerminalDrop`, `CommDrop`). The row offers itself as a file URL, the
/// type both drop targets read; nothing else changes about the row, and its
/// buttons' clicks are untouched.
///
/// Pure apart from the existence check: an empty path or a missing file
/// offers an empty provider, so a stale row drags nothing.
enum PanelFileDrag {
    static func provider(for path: String) -> NSItemProvider {
        guard !path.isEmpty, FileManager.default.fileExists(atPath: path)
        else { return NSItemProvider() }
        let url = URL(fileURLWithPath: path)
        let provider = NSItemProvider(object: url as NSURL)
        provider.suggestedName = url.lastPathComponent
        return provider
    }
}
