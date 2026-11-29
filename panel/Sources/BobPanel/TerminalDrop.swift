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

    /// The bytes to send: the text, wrapped in the bracketed-paste markers
    /// when the program on the pty turned bracketed paste on.
    static func bytes(_ text: String, bracketed: Bool) -> [UInt8] {
        let body = Array(text.utf8)
        guard bracketed else { return body }
        return [0x1b, 0x5b, 0x32, 0x30, 0x30, 0x7e] + body
            + [0x1b, 0x5b, 0x32, 0x30, 0x31, 0x7e]
    }
}
