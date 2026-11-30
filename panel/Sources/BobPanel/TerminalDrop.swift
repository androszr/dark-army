import AppKit

/// **A file dropped on the hosted terminal types its path**, the way
/// Terminal.app and VS Code's terminal do: each path shell-escaped, several
/// joined by a space, one trailing space so the next word does not run into
/// the last path. Dropped text that is not a file is typed as it is.
///
/// Pure, so every case is a test without a window. `PaneTerminalView` reads
/// the pasteboard, asks `text(paths:string:)` what to type and sends it
/// through the pane's own `send`, so a dropped path goes to the pty exactly
/// as a paste would: bracketed when the program asked for bracketed paste
/// (which is how Claude Code recognises a dragged image path), through the
/// same frame chunking, and refused with the same note while reconnecting.
enum TerminalDrop {

    /// The pasteboard types the pane accepts: files first, then plain text.
    static let types: [NSPasteboard.PasteboardType] = [.fileURL, .string]

    /// What a drop types, or `nil` when it carries nothing to type.
    static func text(paths: [String], string: String?) -> String? {
        let files = paths.filter { !$0.isEmpty }
        if !files.isEmpty {
            return files.map(escaped).joined(separator: " ") + " "
        }
        guard let string, !string.isEmpty else { return nil }
        return string
    }

    /// ASCII characters a shell reads as themselves. Everything else in
    /// the ASCII range is backslash-escaped, as Terminal.app does; a letter
    /// outside ASCII (`ł`, `é`, an emoji) is left alone.
    private static let plain = Set(
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/._-+,:@%"
    )

    /// One path, made safe to type into a shell.
    ///
    /// A control character (a newline in a file name) cannot be
    /// backslash-escaped — backslash-newline is a line continuation — so a
    /// path holding one is single-quoted whole instead, with each `'` closed,
    /// escaped and reopened.
    static func escaped(_ path: String) -> String {
        if path.unicodeScalars.contains(where: { $0.value < 0x20 || $0.value == 0x7f }) {
            return "'" + path.replacingOccurrences(of: "'", with: "'\\''") + "'"
        }
        var out = ""
        for ch in path {
            if ch.isASCII && !plain.contains(ch) { out.append("\\") }
            out.append(ch)
        }
        return out
    }

    // MARK: Files from a protected folder are typed as a readable copy

    /// The home folders macOS guards per app (privacy & security → Files
    /// and Folders). The assistant on a hosted terminal runs under Dark
    /// Army's terminal host, which holds none of these grants, so a path
    /// into one of them reaches it as "Operation not permitted" — a
    /// screenshot dragged off the Desktop arrived as an unreadable path.
    /// The panel itself may read a file the person dropped on it (the drop
    /// is the consent), so it copies such a file out and types the copy.
    static let protectedFolders = [
        "Desktop", "Documents", "Downloads", "Pictures", "Movies", "Music",
        "Library/Mobile Documents",
    ]

    /// Copies are kept at most this long, then swept on the next drop.
    static let stageMaxAge: TimeInterval = 24 * 60 * 60
    /// A file larger than this is typed by its own path, never copied: the
    /// copy runs inside the drop, on the main thread, so it stays small.
    static let stageMaxBytes = 25 * 1024 * 1024

    /// Whether `path` lies inside one of `protectedFolders` under `home`.
    static func isProtected(_ path: String, home: String) -> Bool {
        let base = home.hasSuffix("/") ? String(home.dropLast()) : home
        guard !base.isEmpty else { return false }
        return protectedFolders.contains { folder in
            let root = base + "/" + folder
            return path == root || path.hasPrefix(root + "/")
        }
    }

    /// The paths to type: a protected path replaced by `stage`'s copy, every
    /// other path — a protected one inside a project (`inProject`), whose
    /// edits must land in the real file, and one `stage` could not copy —
    /// unchanged.
    static func typedPaths(_ paths: [String], home: String,
                           inProject: (String) -> Bool = { _ in false },
                           stage: (String) -> String?) -> [String] {
        paths.map { path in
            guard isProtected(path, home: home), !inProject(path) else { return path }
            return stage(path) ?? path
        }
    }

    /// Whether `path` lies in a git work tree below its guarded folder — a
    /// project kept under Documents, say. A session working there can read
    /// it already, and a copy would send its edits to a throwaway file.
    static func inProject(_ path: String, home: String) -> Bool {
        let base = home.hasSuffix("/") ? String(home.dropLast()) : home
        guard let folder = protectedFolders.first(where: {
            path.hasPrefix(base + "/" + $0 + "/") }) else { return false }
        let stop = base + "/" + folder
        let fm = FileManager.default
        var dir = (path as NSString).deletingLastPathComponent
        while dir.count > stop.count, dir.hasPrefix(stop + "/") {
            if fm.fileExists(atPath: dir + "/.git") { return true }
            dir = (dir as NSString).deletingLastPathComponent
        }
        return false
    }

    /// The folder the copies go in: the panel's own temporary folder, which
    /// is private to this user and in no guarded folder.
    static var stageRoot: URL {
        FileManager.default.temporaryDirectory
            .appendingPathComponent("dark-army-drops", isDirectory: true)
    }

    /// Copy one dropped regular file to `<root>/<uuid>/<its name>` and
    /// return the copy's path, or `nil` (a folder, too large, unreadable),
    /// in which case the original path is typed.
    static func stage(_ path: String, root: URL = stageRoot,
                      now: Date = Date()) -> String? {
        let fm = FileManager.default
        guard let attrs = try? fm.attributesOfItem(atPath: path),
              attrs[.type] as? FileAttributeType == .typeRegular,
              let size = attrs[.size] as? NSNumber,
              size.intValue <= stageMaxBytes else { return nil }
        // An iCloud file not on this Mac yet would block the drop while it
        // downloads; type its own path instead.
        if let status = try? URL(fileURLWithPath: path).resourceValues(
                forKeys: [.ubiquitousItemDownloadingStatusKey])
                .ubiquitousItemDownloadingStatus,
           status != .current { return nil }
        sweep(root, now: now)
        let folder = root.appendingPathComponent(UUID().uuidString, isDirectory: true)
        do {
            try fm.createDirectory(at: folder, withIntermediateDirectories: true,
                                   attributes: [.posixPermissions: 0o700])
            let target = folder.appendingPathComponent(
                (path as NSString).lastPathComponent)
            try fm.copyItem(atPath: path, toPath: target.path)
            return target.path
        } catch {
            try? fm.removeItem(at: folder)
            return nil
        }
    }

    /// Remove copies older than `stageMaxAge`.
    static func sweep(_ root: URL, now: Date = Date()) {
        let fm = FileManager.default
        guard let entries = try? fm.contentsOfDirectory(
            at: root, includingPropertiesForKeys: [.creationDateKey]) else { return }
        for entry in entries {
            let made = (try? entry.resourceValues(forKeys: [.creationDateKey]))?
                .creationDate ?? now
            if now.timeIntervalSince(made) > stageMaxAge {
                try? fm.removeItem(at: entry)
            }
        }
    }

    /// The bytes to send: the text, wrapped in the bracketed-paste markers
    /// when the program on the pty turned bracketed paste on.
    static func bytes(_ text: String, bracketed: Bool) -> [UInt8] {
        let body = Array(text.utf8)
        guard bracketed else { return body }
        return [0x1b, 0x5b, 0x32, 0x30, 0x30, 0x7e] + body
            + [0x1b, 0x5b, 0x32, 0x30, 0x31, 0x7e]
    }
}
