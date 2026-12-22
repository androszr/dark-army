import AppKit
import SwiftUI

/// A page an agent publishes on claude.ai opens only for the account that
/// published it, so every agent that makes one also saves a copy under the
/// project's `plans/` (`docs/launch-accounts.md`, *A page opens for every
/// account*). This file matches links to copies, opens a copy, puts the
/// accounts' emails on the clipboard and draws the row that does both. The
/// emails come off the menu bar's context push and are never drawn, logged or
/// sent anywhere.
enum PageCopyRules {
    static let maxLinks = 4

    struct Link: Equatable, Identifiable {
        let url: String
        let id: String
    }

    struct Copy: Equatable, Sendable {
        let root: String
        let name: String
        let path: String
        /// The page its `<!-- page: … -->` comment names, if any.
        let pageId: String?
        let modified: Date
    }

    private static let linkPattern = try? NSRegularExpression(
        pattern: #"https://claude\.ai/(?:[A-Za-z0-9_-]+/)*artifact/([A-Za-z0-9_-]{5,64})(?![A-Za-z0-9_-])"#)
    private static let commentPattern = try? NSRegularExpression(
        pattern: #"<!--\s*page:\s*(\S+?)\s*-->"#)
    private static let namePattern = try? NSRegularExpression(
        pattern: #"(?<![A-Za-z0-9_-])plans/([A-Za-z0-9._-]+\.html)(?![A-Za-z0-9])"#)

    private static func matches(_ pattern: NSRegularExpression?, _ text: String) -> [(String, String)] {
        guard let pattern else { return [] }
        let ns = text as NSString
        return pattern.matches(in: text, range: NSRange(location: 0, length: ns.length)).map {
            (ns.substring(with: $0.range), ns.substring(with: $0.range(at: 1)))
        }
    }

    /// The distinct page links in order, at most `maxLinks`.
    static func links(in text: String) -> [Link] {
        guard text.contains("claude.ai/") else { return [] }
        var out: [Link] = []
        for (url, id) in matches(linkPattern, text) where !out.contains(where: { $0.id == id }) {
            out.append(Link(url: url, id: id))
            if out.count == maxLinks { break }
        }
        return out
    }

    static func pageId(inHead head: String) -> String? {
        guard let first = matches(commentPattern, head).first else { return nil }
        return links(in: first.1).first?.id
    }

    /// The `plans/<name>.html` names in the text.
    static func named(in text: String) -> [String] {
        var out: [String] = []
        for (_, name) in matches(namePattern, text) where !out.contains(name) {
            out.append(name)
        }
        return out
    }

    /// The copy for a link: one whose head names the page, else, when the
    /// text holds exactly this one link and names exactly one listed file,
    /// that file, unless its head names another page. The card's own project
    /// wins, then the newest; a bare name held only by several other
    /// projects is nobody's.
    static func copy(for link: Link, text: String, among copies: [Copy],
                     preferring root: String) -> Copy? {
        func best(_ list: [Copy]) -> Copy? {
            list.min { a, b in
                if (a.root == root) != (b.root == root) { return a.root == root }
                return a.modified > b.modified
            }
        }
        if let found = best(copies.filter { $0.pageId == link.id }) { return found }
        guard links(in: text).count == 1 else { return nil }
        let names = Set(named(in: text)).intersection(copies.map(\.name))
        guard names.count == 1, let name = names.first else { return nil }
        let held = copies.filter { $0.name == name }
        let own = held.filter { $0.root == root }
        guard let file = own.first ?? (held.count == 1 ? held.first : nil),
              file.pageId == nil else { return nil }
        return file
    }

    /// A plan's lines above its first `## ` heading.
    static func headerLines(_ plan: String) -> String {
        plan.components(separatedBy: "\n")
            .prefix { !$0.hasPrefix("## ") }
            .joined(separator: "\n")
    }

    /// The enrolled project a folder sits in (the longest match), else "".
    static func projectRoot(for folder: String, among roots: [String]) -> String {
        roots.filter { !$0.isEmpty && (folder == $0 || folder.hasPrefix($0 + "/")) }
            .max { $0.count < $1.count } ?? ""
    }

    /// Main first, then the registered order, duplicates dropped without
    /// regard to case.
    private static func addresses(_ map: [String: String], order: [String]) -> [String] {
        var seen = Set<String>()
        var out: [String] = []
        for key in ["main"] + order + map.keys.sorted() {
            guard let address = map[key], !address.isEmpty,
                  seen.insert(address.lowercased()).inserted else { continue }
            out.append(address)
        }
        return out
    }

    static func emails(_ map: [String: String], order: [String]) -> String {
        addresses(map, order: order).joined(separator: ", ")
    }

    static func emailCount(_ map: [String: String]) -> Int {
        addresses(map, order: []).count
    }

    static func offersEmails(_ map: [String: String]) -> Bool {
        emailCount(map) >= 2
    }

    /// Registered accounts the menu bar has read no email for yet.
    static func missing(_ map: [String: String], order: [String]) -> Int {
        order.filter { (map[$0] ?? "").isEmpty }.count
    }

    static func copiedWords(copied: Int, missing: Int) -> String {
        let of = missing > 0 ? "\(copied) of \(copied + missing)" : "\(copied)"
        return "Copied \(of) emails. Paste them into Share on the page."
    }
}

/// The copies on disk, one index for every row. A scan starts when a row with
/// a link appears, at most once every `interval` for all rows together.
@MainActor
final class PageCopies: ObservableObject {
    static let shared = PageCopies()

    @Published private(set) var copies: [PageCopyRules.Copy] = []

    /// Opens a checked file URL; false when nothing could take it.
    var opener: (URL) -> Bool = PageCopies.openInBrowser

    private let interval: TimeInterval
    private var heads: [String: Head] = [:]
    private var wanted = Set<String>()
    private var lastScan = Date.distantPast
    private var waiting: Task<Void, Never>?
    private var shown = Set<String>()

    init(interval: TimeInterval = 5) {
        self.interval = interval
    }

    /// Look in these projects' `plans/` folders, with whatever else has been
    /// asked for; calls inside the interval share one later scan.
    func refresh(roots: [String]) async {
        wanted.formUnion(roots.filter { !$0.isEmpty })
        if let waiting {
            await waiting.value
            return
        }
        let task = Task {
            let wait = interval - Date().timeIntervalSince(lastScan)
            if wait > 0 { try? await Task.sleep(nanoseconds: UInt64(wait * 1_000_000_000)) }
            waiting = nil
            lastScan = Date()
            let roots = wanted.sorted()
            let held = heads
            let found = await Task.detached(priority: .utility) {
                PageCopies.scan(roots: roots, heads: held)
            }.value
            heads = found.heads
            if found.copies != copies { copies = found.copies }
        }
        waiting = task
        await task.value
    }

    /// True the first time this launch a page's row is shown.
    func firstShowing(_ id: String) -> Bool {
        shown.insert(id).inserted
    }

    // MARK: the scan

    nonisolated static let maxFiles = 200
    nonisolated static let headBytes = 4096

    struct Head: Sendable {
        let size: Int
        let modified: Date
        let pageId: String?
    }

    /// Each root's `plans/*.html`, not nested: the newest `maxFiles`, only
    /// regular files, and nothing behind a symlink.
    nonisolated static func scan(roots: [String], heads: [String: Head])
        -> (copies: [PageCopyRules.Copy], heads: [String: Head]) {
        let keys: Set<URLResourceKey> = [.isRegularFileKey, .isSymbolicLinkKey,
                                         .isDirectoryKey, .fileSizeKey,
                                         .contentModificationDateKey]
        var copies: [PageCopyRules.Copy] = []
        var kept: [String: Head] = [:]
        for root in roots {
            let folder = URL(fileURLWithPath: root).appendingPathComponent("plans")
            guard let values = try? folder.resourceValues(forKeys: keys),
                  values.isSymbolicLink != true, values.isDirectory == true,
                  let names = try? FileManager.default.contentsOfDirectory(atPath: folder.path)
            else { continue }
            var files: [(name: String, path: String, size: Int, modified: Date)] = []
            for name in names where name.hasSuffix(".html") {
                let path = folder.path + "/" + name
                guard let item = try? URL(fileURLWithPath: path).resourceValues(forKeys: keys),
                      item.isSymbolicLink != true, item.isRegularFile == true else { continue }
                files.append((name, path, item.fileSize ?? 0,
                              item.contentModificationDate ?? .distantPast))
            }
            for file in files.sorted(by: { $0.modified > $1.modified }).prefix(maxFiles) {
                let head: Head
                if let held = heads[file.path], held.size == file.size, held.modified == file.modified {
                    head = held
                } else {
                    head = Head(size: file.size, modified: file.modified,
                                pageId: PageCopyRules.pageId(inHead: readHead(file.path)))
                }
                kept[file.path] = head
                copies.append(PageCopyRules.Copy(root: root, name: file.name, path: file.path,
                                                 pageId: head.pageId, modified: file.modified))
            }
        }
        return (copies, kept)
    }

    nonisolated private static func readHead(_ path: String) -> String {
        guard let handle = FileHandle(forReadingAtPath: path) else { return "" }
        defer { try? handle.close() }
        let data = (try? handle.read(upToCount: headBytes)) ?? Data()
        // Lossy on purpose: the cut may land inside a character.
        return String(decoding: data, as: UTF8.self)
    }

    // MARK: opening

    /// The check again, at the press: the file must still be a regular one
    /// sitting exactly at `<resolved root>/plans/<name>`.
    static func openable(_ copy: PageCopyRules.Copy) -> URL? {
        guard let resolved = BoardDocuments.resolve(copy.path, root: copy.root) else { return nil }
        let base = URL(fileURLWithPath: copy.root).standardizedFileURL.resolvingSymlinksInPath()
        let expected = base.appendingPathComponent("plans").appendingPathComponent(copy.name)
        guard resolved == expected.path,
              (try? expected.resourceValues(forKeys: [.isRegularFileKey]))?.isRegularFile == true
        else { return nil }
        return expected
    }

    /// False when the copy has gone or changed; it leaves the index then.
    func open(_ copy: PageCopyRules.Copy) -> Bool {
        guard let url = Self.openable(copy) else {
            copies.removeAll { $0 == copy }
            return false
        }
        return opener(url)
    }

    /// The app that handles `https`: the default for `.html` may be an editor.
    private static func openInBrowser(_ file: URL) -> Bool {
        guard let web = URL(string: "https://claude.ai"),
              let browser = NSWorkspace.shared.urlForApplication(toOpen: web) else { return false }
        NSWorkspace.shared.open([file], withApplicationAt: browser,
                                configuration: NSWorkspace.OpenConfiguration())
        return true
    }

    // MARK: the clipboard

    /// Writes the line for this Mac only, so Universal Clipboard does not
    /// carry it to another device, and returns what to say.
    @discardableResult
    static func copyEmails(_ map: [String: String], order: [String],
                           to pasteboard: NSPasteboard = .general) -> String {
        pasteboard.prepareForNewContents(with: .currentHostOnly)
        pasteboard.setString(PageCopyRules.emails(map, order: order), forType: .string)
        return PageCopyRules.copiedWords(copied: PageCopyRules.emailCount(map),
                                         missing: PageCopyRules.missing(map, order: order))
    }
}

enum PageCopyPlace: String {
    case plan = "plan"
    case instructions = "instructions"
    case chat = "chat"
}

/// Under a text that holds a page link: Open copy where a copy was found, and
/// once per row Copy my accounts' emails. Draws nothing without a link.
struct PageCopyRow: View {
    let text: String
    /// The card's project, or the folder a chat's session sits in.
    let root: String
    let place: PageCopyPlace
    let client: DaemonClient
    @ObservedObject var index: PageCopies = .shared
    @State private var said = ""
    @State private var saidTick = 0

    private var roots: [String] {
        let board = client.snapshot.board
        return (board.projects + board.addableProjects).map(\.root)
    }

    var body: some View {
        let links = PageCopyRules.links(in: text)
        if !links.isEmpty {
            let preferred = PageCopyRules.projectRoot(for: root, among: roots + [root])
            VStack(alignment: .leading, spacing: 4) {
                ForEach(links) { link in
                    if let copy = PageCopyRules.copy(for: link, text: text, among: index.copies,
                                                     preferring: preferred) {
                        openButton(copy)
                    }
                }
                if PageCopyRules.offersEmails(client.context.accountEmails) {
                    Button("Copy my accounts' emails") { copyEmails() }
                        .buttonStyle(.borderless)
                        .controlSize(.small)
                        .font(Theme.prose(11))
                        .clickable()
                }
                if !said.isEmpty {
                    Text(said)
                        .font(Theme.prose(11))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .task(id: root + "\n" + text) { await look(links) }
            .task(id: saidTick) {
                guard !said.isEmpty else { return }
                try? await Task.sleep(nanoseconds: 6_000_000_000)
                if !Task.isCancelled { said = "" }
            }
        }
    }

    private func openButton(_ copy: PageCopyRules.Copy) -> some View {
        HStack(spacing: 8) {
            Button("Open copy") { open(copy) }
                .buttonStyle(.borderless)
                .controlSize(.small)
                .font(Theme.prose(11))
                .clickable()
                .accessibilityLabel("Open the saved copy \(copy.name)")
            Text(copy.name)
                .font(Theme.mono(10))
                .foregroundStyle(Theme.faint)
                .lineLimit(1)
                .truncationMode(.middle)
                .accessibilityHidden(true)
        }
    }

    private func look(_ links: [PageCopyRules.Link]) async {
        let asked = roots + (root.isEmpty || place == .chat ? [] : [root])
        await index.refresh(roots: asked)
        if Task.isCancelled { return }
        for link in links where index.firstShowing(link.id) {
            let found = PageCopyRules.copy(for: link, text: text, among: index.copies,
                                           preferring: PageCopyRules.projectRoot(for: root, among: asked))
            PanelAnalytics.track("page_link_shown",
                                 ["place": place.rawValue, "has_copy": found != nil])
        }
    }

    private func open(_ copy: PageCopyRules.Copy) {
        let ok = index.open(copy)
        PanelAnalytics.track("page_copy_opened", ["place": place.rawValue, "ok": ok])
        if !ok {
            say("The copy is no longer there")
            Task { await index.refresh(roots: roots) }
        }
    }

    private func copyEmails() {
        let emails = client.context.accountEmails
        guard PageCopyRules.offersEmails(emails) else { return }
        say(PageCopies.copyEmails(emails, order: client.snapshot.accounts.accounts.map(\.id)))
        let count = min(PageCopyRules.emailCount(emails), 5)
        PanelAnalytics.track("page_emails_copied", ["place": place.rawValue, "count": count])
    }

    private func say(_ words: String) {
        said = words
        saidTick += 1
    }
}
