import AppKit

/// The Dock icon's menu: what waits, and the way in
/// (`docs/panel-window-contract.md`, *The Dock icon*). Plain data, so a test
/// says it without a Dock.
enum DockMenuRules {
    static let limit = 8
    static let titleCap = 70

    enum Pick: Equatable { case need(String), all, window, next }

    struct Row: Equatable {
        var title: String
        /// nil: words only.
        var pick: Pick?
        var enabled = true
        var slug = ""
    }

    /// nil is a line between groups.
    static func rows(in snapshot: Snapshot, now: Double) -> [Row?] {
        let fixed = { (waits: Bool) -> [Row?] in
            [Row(title: "Show Dark Army", pick: .window),
             Row(title: "Next Waiting", pick: .next, enabled: waits)]
        }
        // Before the first picture nothing is known, so nothing is claimed.
        guard snapshot.generatedAt > 0 else { return fixed(false) }
        let needs = NeedsYou.waiting(in: snapshot, now: now)
        guard !needs.items.isEmpty else {
            return [Row(title: "Nothing needs you"), nil] + fixed(false)
        }
        return [Row(title: "Needs you · \(max(needs.count, needs.items.count))")]
            + AskModel.asks(needs.items, in: snapshot).prefix(limit).map {
                Row(title: title($0, now: now), pick: .need($0.itemID), slug: $0.slug)
            }
            + [Row(title: "Show all", pick: .all), nil] + fixed(true)
    }

    /// "Cipher: which forecast source? · 4 min". The time is in the words: the
    /// Dock draws no right-hand column.
    static func title(_ ask: Ask, now: Double) -> String {
        let said = [ask.who, ask.question].filter { !$0.isEmpty }.joined(separator: ": ")
            .split(whereSeparator: \.isWhitespace).joined(separator: " ")
        let short = said.count > titleCap ? said.prefix(titleCap - 1) + "…" : said
        return [short, AskRules.waited(since: ask.since, now: now)]
            .filter { !$0.isEmpty }.joined(separator: " · ")
    }
}

/// The `NSMenu` macOS draws from those rows.
@MainActor
final class DockMenu: NSObject {
    static let face: CGFloat = 18
    private let pick: (DockMenuRules.Pick) -> Void
    private var picks: [DockMenuRules.Pick] = []

    init(pick: @escaping (DockMenuRules.Pick) -> Void) {
        self.pick = pick
    }

    func menu(_ rows: [DockMenuRules.Row?]) -> NSMenu {
        let menu = NSMenu()
        menu.autoenablesItems = false
        picks = []
        for row in rows {
            guard let row else {
                menu.addItem(.separator())
                continue
            }
            let item = NSMenuItem(title: row.title, action: nil, keyEquivalent: "")
            item.isEnabled = row.enabled && row.pick != nil
            if let wanted = row.pick {
                item.action = #selector(press(_:))
                item.target = self
                item.tag = picks.count
                picks.append(wanted)
            }
            if !row.slug.isEmpty, let face = Cast.portrait(row.slug)?.copy() as? NSImage {
                face.size = NSSize(width: Self.face, height: Self.face)
                item.image = face
            }
            menu.addItem(item)
        }
        return menu
    }

    @objc func press(_ sender: NSMenuItem) {
        guard picks.indices.contains(sender.tag) else { return }
        pick(picks[sender.tag])
    }
}
