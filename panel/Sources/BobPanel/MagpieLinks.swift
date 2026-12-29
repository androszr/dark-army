import AppKit
import SwiftUI

// The Library's *Magpie links*: the links a paired iPhone sent to Magpie on
// this Mac and how far each one got (`docs/panel-window-contract.md`, *The
// Library*). The daemon's `magpie` section is drawn as it stands; nothing is
// read or sent from here.

struct MagpieSection: Decodable, Equatable {
    /// False from a daemon that sends no such section.
    var supported = false
    var enabled = true
    var installed = false
    var sends: [MagpieSend] = []

    enum CodingKeys: String, CodingKey { case supported, enabled, installed, sends }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        supported = c.value(.supported, false)
        enabled = c.value(.enabled, true)
        installed = c.value(.installed, false)
        sends = c.value(.sends, [])
    }
}

struct MagpieSend: Decodable, Equatable, Identifiable {
    private var row = ""
    var sendId = ""
    var url = ""
    /// ISO 8601, as the daemon wrote it.
    var at = ""
    var state = ""
    var title = ""
    /// The daemon's one sentence.
    var detail = ""

    var id: String { row.isEmpty ? "\(url)\u{1}\(at)" : row }

    enum CodingKeys: String, CodingKey {
        case row = "id"
        case sendId = "send_id"
        case url, at, state, title, detail
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        row = c.value(.row, "")
        sendId = c.value(.sendId, "")
        url = c.value(.url, "")
        at = c.value(.at, "")
        state = c.value(.state, "")
        title = c.value(.title, "")
        detail = c.value(.detail, "")
    }
}

enum MagpieRules {
    static let sendAgain = "Send it again from your iPhone."
    static let switchRow = "toggle:set_magpie_enabled"

    struct Mark: Equatable {
        var symbol: String
        /// Empty for a state this build does not know: its sentence says it.
        var word: String
        var tone: LookTag.Tone
    }

    static func mark(_ state: String) -> Mark {
        switch state {
        case "waiting": return Mark(symbol: "clock", word: "Waiting", tone: .plain)
        case "queued": return Mark(symbol: "clock", word: "In the queue", tone: .plain)
        case "running": return Mark(symbol: "link", word: "Reading now", tone: .plain)
        case "filed": return Mark(symbol: "checkmark.circle.fill", word: "Saved", tone: .good)
        case "failed": return Mark(symbol: "exclamationmark.triangle.fill",
                                   word: "Could not be read", tone: .failed)
        case "refused": return Mark(symbol: "exclamationmark.triangle.fill",
                                    word: "Not taken", tone: .failed)
        default: return Mark(symbol: "link", word: "", tone: .plain)
        }
    }

    /// A web address, or nil: nothing else is ever opened.
    static func link(_ raw: String) -> URL? { ScoutingPane.sourceLink(raw) }

    static func host(_ raw: String) -> String {
        guard let host = link(raw)?.host else { return "" }
        return host.hasPrefix("www.") ? String(host.dropFirst(4)) : host
    }

    static func title(_ send: MagpieSend) -> String {
        if !send.title.isEmpty { return send.title }
        let host = host(send.url)
        return host.isEmpty ? send.url : host
    }

    /// "14:03" today, else the day.
    static func when(_ at: String, now: Date, calendar: Calendar = .current) -> String {
        guard let date = ISO8601DateFormatter().date(from: at) else { return "" }
        let format = DateFormatter()
        format.locale = Locale(identifier: "en_GB")
        format.calendar = calendar
        format.timeZone = calendar.timeZone
        format.dateFormat = calendar.isDate(date, inSameDayAs: now) ? "HH:mm" : "d MMM, HH:mm"
        return format.string(from: date)
    }

    static func place(_ send: MagpieSend, now: Date) -> String {
        [host(send.url), when(send.at, now: now)].filter { !$0.isEmpty }
            .joined(separator: " · ")
    }

    static func shown(_ sends: [MagpieSend], query: String) -> [MagpieSend] {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !needle.isEmpty else { return sends }
        return sends.filter {
            "\($0.title) \($0.url) \($0.detail)".lowercased().contains(needle)
        }
    }

    /// The app at the two places the daemon looks.
    static func app(exists: (String) -> Bool = FileManager.default.fileExists(atPath:))
        -> URL? {
        ["/Applications/Magpie.app",
         FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Applications/Magpie.app").path]
            .first(where: exists).map { URL(fileURLWithPath: $0) }
    }

    @MainActor
    static func openApp() {
        guard let app = app() else { return }
        NSWorkspace.shared.openApplication(at: app, configuration: .init())
    }

    @MainActor
    static func openSwitch() {
        NotificationCenter.default.post(name: .panelOpenSettingsRow, object: switchRow)
    }
}

/// The links' list: Magpie on this Mac, then each link.
struct MagpieLinksList: View {
    @ObservedObject var state: LibraryState
    let magpie: MagpieSection
    let now: Date
    let noMatch: LookEmptyPage

    var body: some View {
        let sends = MagpieRules.shown(magpie.sends, query: state.query)
        head
        if magpie.enabled {
            if magpie.sends.isEmpty {
                LookEmptyPage(symbol: "link", title: "No links yet",
                              detail: "Send one from your iPhone.")
                    .frame(minHeight: 220)
            } else if sends.isEmpty {
                noMatch.frame(minHeight: 220)
            } else {
                LazyVStack(alignment: .leading, spacing: 4) {
                    ForEach(sends) { row($0) }
                }
            }
        }
    }

    private var head: some View {
        LookCard {
            VStack(alignment: .leading, spacing: 8) {
                Text(magpie.enabled ? "Magpie on this Mac" : "Magpie links are off")
                    .lookFont(.body, .semibold)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                Text(headDetail)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                if !magpie.enabled {
                    LookVerbButton(verb: LookVerb(id: "settings", title: "Open Settings",
                                                  role: .outlined) { MagpieRules.openSwitch() },
                                   size: .small).fixedSize()
                } else if magpie.installed {
                    LookVerbButton(verb: LookVerb(id: "open_magpie", title: "Open Magpie",
                                                  symbol: "arrow.up.right.square",
                                                  role: .plain) { MagpieRules.openApp() },
                                   size: .small).fixedSize()
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var headDetail: String {
        if !magpie.enabled { return "Your iPhone cannot send links while this is off." }
        return magpie.installed ? "Installed · gets links from your phone"
            : "Not installed. Links from your phone wait until it is installed."
    }

    private func row(_ send: MagpieSend) -> some View {
        let mark = MagpieRules.mark(send.state)
        return LibraryRow(symbol: mark.symbol, ink: LibraryRow.ink(mark.tone),
                          title: MagpieRules.title(send), detail: send.detail,
                          fine: MagpieRules.place(send, now: now),
                          chosen: state.chosenLink == send.id) {
            state.chosenLink = send.id
        }
        .contextMenu {
            MagpieLinkMenu(send: send, openWindow: state.openWindow.map { open in
                { open(.link(send.id)) }
            })
        }
        .id(send.id)
    }
}

struct MagpieLinkMenu: View {
    let send: MagpieSend
    var openWindow: (() -> Void)?

    var body: some View {
        if let openWindow { LibraryMenuItem("Open in New Window", openWindow) }
        if let link = MagpieRules.link(send.url) {
            LibraryMenuItem("Open in Browser") { LibraryFiles.openInBrowser(link) }
        }
        LibraryMenuItem("Copy Link") { LibraryFiles.copy(send.url) }
    }
}

/// One link opened.
struct MagpieLinkReader: View {
    let send: MagpieSend
    let now: Date
    var openWindow: (() -> Void)?

    var body: some View {
        let mark = MagpieRules.mark(send.state)
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            LibraryReaderHead(tag: mark.word.isEmpty ? "Magpie link" : mark.word,
                              tone: mark.tone, place: MagpieRules.place(send, now: now),
                              openCard: nil) {
                MagpieLinkMenu(send: send, openWindow: openWindow)
            }
            Text(MagpieRules.title(send))
                .lookFont(.headline)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            LibraryPathLine(path: send.url)
            if !send.detail.isEmpty {
                Text(send.detail)
                    .lookFont(.body)
                    .foregroundStyle(Look.text)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if mark.tone == .failed {
                Text(MagpieRules.sendAgain)
                    .lookFont(.body)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            WrapRow(spacing: 8) {
                if let link = MagpieRules.link(send.url) {
                    LookVerbButton(verb: LookVerb(id: "browser", title: "Open in browser",
                                                  symbol: "safari", role: .outlined) {
                        LibraryFiles.openInBrowser(link)
                    }).fixedSize()
                }
                LookVerbButton(verb: LookVerb(id: "copy_link", title: "Copy link",
                                              role: .plain) {
                    LibraryFiles.copy(send.url)
                }).fixedSize()
            }
        }
    }
}
