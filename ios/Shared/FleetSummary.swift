import Foundation

/// The home-screen tile's whole diet, and the only thing the app and the
/// widget share: a handful of counts, one meter per provider, and the
/// moment the app last heard from the Mac. Written by `PhoneClient` after
/// every decoded snapshot and read by the widget's timeline provider — the
/// provider does **no network** and touches **no Keychain**; staleness is
/// the accepted normal case and the tile says so with an age line instead
/// of pretending.
///
/// Compiled into both targets. Lives in the App Group container
/// (`widget-summary.json`), never in the app's own sandbox, because the
/// widget process cannot see that.
struct FleetSummary: Codable, Equatable {
    /// One provider's worst current window — the number a person would act
    /// on. `percent` is 0–100; `stale` is carried so a summary written from
    /// only-stale bars can say so rather than draw a confident meter.
    struct Bar: Codable, Equatable {
        var provider = ""
        var label = ""
        var percent: Double = 0
        var stale = false
    }

    /// One agent, as much of it as a tile needs: which photograph to draw,
    /// what to call it, what it is doing, and the form of the 2pt rule
    /// underneath. Composed by the app from the daemon's own buckets and
    /// the app's one identity table (`Cast.character(for:)`); the widget
    /// derives none of it — it receives a slug and two words and draws them.
    struct Face: Codable, Equatable {
        /// The portrait file's stem — `Cast.character(for:)`'s answer.
        var slug = ""
        /// What to call it, clamped to `maxNameChars` by the writer.
        var name = ""
        /// "needs you" / "working" / "standing by".
        var doing = ""
        /// "work" | "alert" | "sleep" — `Cast.StateRule`'s form.
        var rule = "sleep"
        /// The session the face stands for, so a tap on it can open that
        /// agent (`bobphone://fleet?session=`); empty for the idle cast.
        var sessionId = ""

        init(slug: String = "", name: String = "", doing: String = "",
             rule: String = "sleep", sessionId: String = "") {
            self.slug = slug
            self.name = name
            self.doing = doing
            self.rule = rule
            self.sessionId = sessionId
        }

        /// Tolerant for the same reason the summary is: a note written by a
        /// build that later adds a fifth key must still decode here.
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            slug = try c.decodeIfPresent(String.self, forKey: .slug) ?? ""
            name = try c.decodeIfPresent(String.self, forKey: .name) ?? ""
            doing = try c.decodeIfPresent(String.self, forKey: .doing) ?? ""
            rule = try c.decodeIfPresent(String.self, forKey: .rule) ?? "sleep"
            sessionId = try c.decodeIfPresent(String.self, forKey: .sessionId) ?? ""
        }
    }

    /// The one item at the top of Needs you, as much of it as the tile's
    /// hero and buttons need: who it is (name and portrait slug), what kind
    /// of ask it is (the kind word and, for a permission ask, its
    /// `tool_class`), and the opaque ids a verdict or a dismissal aims at —
    /// never the ask's words. Composed by the app from
    /// the same rule the Live Activity uses (`NeedsYouActivityRule.subject`);
    /// the widget decides nothing and offers `NeedsYouButtons.offered(...)`
    /// for it. Absent from an older app's note, and the tile then draws no
    /// buttons.
    struct Top: Codable, Equatable {
        /// `permission`, `question` or `attention` — the card's kind word.
        var kind = ""
        var sessionId = ""
        /// The open permission ask's id; empty for every other kind.
        var requestId = ""
        /// The waiter's name, clamped to `maxNameChars`; empty from an older
        /// app, and the tile's hero then names nobody.
        var name = ""
        /// The waiter's portrait slug; empty draws no portrait.
        var slug = ""
        /// A permission ask's class (`NeedsYouAttributes.ToolClass.words`);
        /// empty for every other kind and from an older app.
        var toolClass = ""
        /// When the wait began, epoch seconds; 0 from an older app, and no
        /// time is drawn.
        var since: Double = 0

        init(kind: String = "", sessionId: String = "", requestId: String = "",
             name: String = "", slug: String = "", toolClass: String = "",
             since: Double = 0) {
            self.kind = kind
            self.sessionId = sessionId
            self.requestId = requestId
            self.name = name
            self.slug = slug
            self.toolClass = toolClass
            self.since = since
        }

        enum CodingKeys: String, CodingKey {
            case kind, name, slug, since
            case sessionId = "session_id"
            case requestId = "request_id"
            case toolClass = "tool_class"
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            kind = (try? c.decodeIfPresent(String.self, forKey: .kind)) ?? ""
            sessionId = (try? c.decodeIfPresent(String.self, forKey: .sessionId)) ?? ""
            requestId = (try? c.decodeIfPresent(String.self, forKey: .requestId)) ?? ""
            name = (try? c.decodeIfPresent(String.self, forKey: .name)) ?? ""
            slug = (try? c.decodeIfPresent(String.self, forKey: .slug)) ?? ""
            toolClass = (try? c.decodeIfPresent(String.self, forKey: .toolClass)) ?? ""
            since = (try? c.decodeIfPresent(Double.self, forKey: .since)) ?? 0
        }

        /// The buttons the tile draws for this item.
        var buttons: [NeedsYouButtons.Button] {
            NeedsYouButtons.offered(kind: kind, sessionId: sessionId, requestId: requestId)
        }
    }

    /// One board stage for the tile's pipeline strip — the dashboard's own
    /// `DashboardRules.stages` reading (name, count, and whether it is the
    /// amber one: Done awaiting review, In progress idle while Backlog
    /// waits). The widget derives nothing; it draws three fields.
    struct Stage: Codable, Equatable {
        /// `prep` / `backlog` / `in_progress` / `done` / `deploy`.
        var column = ""
        /// The short name the tile prints ("Prep", "Run", "Done").
        var name = ""
        var count = 0
        var warn = false

        init(column: String = "", name: String = "", count: Int = 0, warn: Bool = false) {
            self.column = column
            self.name = name
            self.count = count
            self.warn = warn
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            column = (try? c.decodeIfPresent(String.self, forKey: .column)) ?? ""
            name = (try? c.decodeIfPresent(String.self, forKey: .name)) ?? ""
            count = (try? c.decodeIfPresent(Int.self, forKey: .count)) ?? 0
            warn = (try? c.decodeIfPresent(Bool.self, forKey: .warn)) ?? false
        }
    }

    /// The Mac's one need-you number (`Snapshot.glanceNeedsYou`), the one
    /// the menu-bar strip draws. The widget derives nothing.
    var needsYou = 0
    /// `counts.working`, same source.
    var working = 0
    /// Prep + Backlog, each read on its own — the menu bar's to-do recipe.
    var todo = 0
    /// When the app wrote this note, epoch seconds on the phone's clock.
    /// The tile's age line and its dimming both read this.
    var generatedAt: Double = 0
    /// How long after `generatedAt` the tile should start admitting its
    /// age: the app's background-refresh floor plus slack, never under
    /// 600. The app writes it; the widget reads it and derives nothing.
    var dimAfter: Double = 600
    var bars: [Bar] = []
    /// Who the agents are, for the tile's face column — the ones who need
    /// you, else the ones working, else the whole cast standing by. Empty
    /// from an older app, and the widget draws no column at all rather than
    /// a blank one.
    var faces: [Face] = []
    /// The top Needs-you item, for the tile's Allow / Deny / Dismiss
    /// buttons; nil when nobody waits or from an older app.
    var top: Top?
    /// The live fleet for the tile's list: waiting agents first, then the
    /// working ones, each `doing` the project and the card or task it is on
    /// ("dark-army · Speed up the suite") — the dashboard's live-fleet row.
    /// Unlike `faces` it is never the idle cast: an empty list draws no
    /// rows. Empty from an older app.
    var fleet: [Face] = []
    /// The board's pipeline, Prep → Deploy; empty from an older app, and
    /// the tile then falls back to the to-do line.
    var stages: [Stage] = []
    /// How many of the Chief's questions wait, for his tile; 0 from an older
    /// app, and no number is drawn.
    var chiefWaiting = 0
    /// The large tile lists this many agents; the medium one fewer.
    static let maxFleet = 6
    /// At most half a day of hourly rotation is worth carrying.
    static let maxFaces = 8
    /// A nickname longer than this does not fit the 84pt column.
    static let maxNameChars = 14

    init(needsYou: Int = 0, working: Int = 0, todo: Int = 0,
         generatedAt: Double = 0, dimAfter: Double = 600, bars: [Bar] = [],
         faces: [Face] = [], top: Top? = nil, fleet: [Face] = [],
         stages: [Stage] = [], chiefWaiting: Int = 0) {
        self.needsYou = needsYou
        self.working = working
        self.todo = todo
        self.generatedAt = generatedAt
        self.dimAfter = dimAfter
        self.bars = bars
        self.faces = faces
        self.top = top
        self.fleet = fleet
        self.stages = stages
        self.chiefWaiting = chiefWaiting
    }

    /// Tolerant on every key: a synthesized decoder throws on a missing one
    /// even with a default, and a summary written by an older app (no
    /// `dimAfter`) must still draw rather than fall back to "open Dark Army".
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        needsYou = try c.decodeIfPresent(Int.self, forKey: .needsYou) ?? 0
        working = try c.decodeIfPresent(Int.self, forKey: .working) ?? 0
        todo = try c.decodeIfPresent(Int.self, forKey: .todo) ?? 0
        generatedAt = try c.decodeIfPresent(Double.self, forKey: .generatedAt) ?? 0
        dimAfter = try c.decodeIfPresent(Double.self, forKey: .dimAfter) ?? 600
        bars = try c.decodeIfPresent([Bar].self, forKey: .bars) ?? []
        faces = try c.decodeIfPresent([Face].self, forKey: .faces) ?? []
        top = (try? c.decodeIfPresent(Top.self, forKey: .top)) ?? nil
        fleet = (try? c.decodeIfPresent([Face].self, forKey: .fleet)) ?? []
        stages = (try? c.decodeIfPresent([Stage].self, forKey: .stages)) ?? []
        chiefWaiting = (try? c.decodeIfPresent(Int.self, forKey: .chiefWaiting)) ?? 0
    }

    /// The App Group the app and the widget share. Read from the
    /// `DarkArmyAppGroup` Info.plist key (`group.$(DARK_ARMY_BUNDLE_ID)`,
    /// set once in ios/Config/Identity.xcconfig); with the key missing, it
    /// is derived from the running bundle's id, the extension suffix dropped.
    static let appGroup: String = {
        if let value = Bundle.main.object(forInfoDictionaryKey: "DarkArmyAppGroup") as? String,
           !value.isEmpty, !value.contains("$(") {
            return value
        }
        var base = Bundle.main.bundleIdentifier ?? ""
        for suffix in [".widget", ".notification"] where base.hasSuffix(suffix) {
            base = String(base.dropLast(suffix.count))
        }
        return "group." + base
    }()
    static let fileName = "widget-summary.json"

    /// Everything but the clock — what "the numbers changed" means for the
    /// app's reload throttle.
    ///
    /// `faces` is deliberately **not** a term here, and must not become one.
    /// A roster flaps at turn cadence: an agent moving `running` →
    /// `waiting` → `running` inside a minute would spend a reload every poll
    /// while the numbers a person actually acts on never moved. The note is
    /// written on every check-in regardless, so a changed roster rides the
    /// next reload the counts earn, or the freshness rung at the latest.
    var figures: (Int, Int, Int, [Bar], Int) { (needsYou, working, todo, bars, chiefWaiting) }

    /// Whether the tile's hero names the waiters. "0 need you" says nothing
    /// a person can act on, so with nobody waiting the hero counts the
    /// working agents instead (`heroLine`), and the usage column's count
    /// line drops its now-repeated working figure (`countsLine`).
    var heroIsNeedsYou: Bool { needsYou > 0 }

    /// The medium tile's hero sentence: the waiters, else the workers.
    var heroLine: String {
        heroIsNeedsYou ? "\(needsYou) need you" : "\(working) working"
    }

    /// The usage column's count line under the meters: never repeats the
    /// figure the hero already says.
    var countsLine: String {
        heroIsNeedsYou ? "\(working) working \u{00B7} \(todo) to-do" : "\(todo) to-do"
    }

    /// The fleet list a tile draws: the top waiter left out (the tile
    /// already names it above the list), at most `cap` rows.
    func fleetRows(cap: Int) -> [Face] {
        let skip = top?.sessionId ?? ""
        return Array(fleet.filter { skip.isEmpty || $0.sessionId != skip }
            .prefix(max(0, cap)))
    }

    /// The medium tile's four stages: Prep, Backlog, Run, Done — Deploy
    /// only on the large tile, which has the width for five.
    var tileStages: [Stage] {
        stages.filter { $0.column != "deploy" }
    }

    /// "3 to review" while Done holds cards awaiting the person's review;
    /// nil otherwise, and from an older note.
    var reviewLine: String? {
        guard let done = stages.first(where: { $0.column == "done" }),
              done.count > 0 else { return nil }
        return "\(done.count) to review"
    }

    /// The top item **only while it carries a button**: what the tile's
    /// reload throttle also watches, because a tile that still offers Allow
    /// for an ask that is gone is worse than one a minute behind. An item
    /// with no button (a review run, an unknown kind) is not a term.
    var actionTop: Top? {
        guard let top, !top.buttons.isEmpty else { return nil }
        return top
    }

    static func fileURL() -> URL? {
        FileManager.default
            .containerURL(forSecurityApplicationGroupIdentifier: appGroup)?
            .appendingPathComponent(fileName)
    }

    /// nil for a phone that has never opened Dark Army (or has no App Group in a
    /// mis-provisioned build) — the widget draws its "open Dark Army" placeholder.
    static func load() -> FleetSummary? {
        guard let url = fileURL(),
              let data = try? Data(contentsOf: url) else { return nil }
        return try? JSONDecoder().decode(FleetSummary.self, from: data)
    }

    /// Best-effort, atomic. A failed write keeps the previous note, which
    /// the age line then reports honestly — and the writer is told why, in
    /// words the profile screen can show (`PhoneClient.widgetWriteReport`):
    /// a tile stuck on yesterday's note looked exactly like a budget problem
    /// for a day before anyone could ask the phone whether the file was
    /// being written at all.
    @discardableResult
    func store() -> String {
        guard let url = Self.fileURL() else {
            return "no shared container"
        }
        let data: Data
        do { data = try JSONEncoder().encode(self) } catch {
            return "encode failed: \(error.localizedDescription)"
        }
        do { try data.write(to: url, options: .atomic) } catch {
            return "write failed: \(error.localizedDescription)"
        }
        return ""
    }
}

/// The deep links the widget may aim at the app. One builder, compiled into
/// both targets, so the widget composes no URL by hand and the app's
/// `PhoneRouter.open` reads the same shape.
enum FleetLinks {
    static let scheme = "bobphone"

    /// The Control Center "Talk to Chief Agent" button's kind, and the link
    /// both it and the widget open: his chat, listening on arrival.
    static let chiefTalkControlKind = "BobChiefTalkControl"
    static let chiefTalkURL = tagged(URL(string: "bobphone://chief?talk=1")!, from: .control)
    static let chiefTalkWidgetURL = tagged(URL(string: "bobphone://chief?talk=1")!, from: .widget)

    /// The Lock Screen card's line about queued questions: his chat tab, on
    /// its Queue side.
    static let chiefQueueURL = tagged(URL(string: "bobphone://chief?pane=queue")!, from: .liveActivity)

    /// The Control Center "Needs you" button's kind, shared so the app can
    /// reload it when the count moves.
    static let needsYouControlKind = "BobNeedsYouControl"

    /// How the app was opened: a quiet `from=<raw>` label every producer of
    /// a link attaches, read by `entry(of:)` when the link arrives. It
    /// carries no identifier and routes nothing (`PhoneRouter.open` ignores
    /// it). The raw values equal `ENTRIES` in `phone_analytics.py`.
    enum Entry: String {
        case direct
        case widget
        case liveActivity = "live_activity"
        case control
        case notification
        case link
    }

    /// `url` with `from=<entry>` added, beside any query it already has.
    static func tagged(_ url: URL, from entry: Entry) -> URL {
        guard var parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return url }
        var items = (parts.queryItems ?? []).filter { $0.name != "from" }
        items.append(URLQueryItem(name: "from", value: entry.rawValue))
        parts.queryItems = items
        return parts.url ?? url
    }

    static func tagged(_ url: URL?, from entry: Entry) -> URL? {
        url.map { tagged($0, from: entry) }
    }

    /// The label a link carries. An absent or unknown one is `.link`: the
    /// link came from somewhere we did not tag.
    static func entry(of url: URL) -> Entry {
        let items = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems
        guard let raw = items?.first(where: { $0.name == "from" })?.value,
              let entry = Entry(rawValue: raw) else { return .link }
        return entry
    }

    /// `bobphone://needs`: the Needs you tab. The control's open.
    static let needsYouURL = tagged(URL(string: "bobphone://needs")!, from: .control)

    /// `bobphone://compose`: the new-card composer. The control's open.
    static let newCardURL = tagged(URL(string: "bobphone://compose")!, from: .control)

    /// `bobphone://board`: the Kanban board. The pipeline strip's open.
    static let boardURL = tagged(URL(string: "bobphone://board")!, from: .widget)

    /// `bobphone://fleet`: every live session. The fleet list's "more".
    static let fleetURL = URL(string: "bobphone://fleet")!

    /// `bobphone://fleet?session=<id>`, or nil for an empty id.
    static func agent(_ sessionId: String, from entry: Entry = .widget) -> URL? {
        guard !sessionId.isEmpty else { return nil }
        var parts = URLComponents()
        parts.scheme = scheme
        parts.host = "fleet"
        parts.queryItems = [URLQueryItem(name: "session", value: sessionId),
                            URLQueryItem(name: "from", value: entry.rawValue)]
        return parts.url
    }

    /// `bobphone://review?run=<id>`, or nil for an empty id. The phone has
    /// no review screen: the link lands on Needs you, where the run's entry
    /// is listed (`PhoneTab.retired`).
    static func review(_ runId: String, from entry: Entry = .widget) -> URL? {
        guard !runId.isEmpty else { return nil }
        var parts = URLComponents()
        parts.scheme = scheme
        parts.host = "review"
        parts.queryItems = [URLQueryItem(name: "run", value: runId),
                            URLQueryItem(name: "from", value: entry.rawValue)]
        return parts.url
    }

    /// The Lock Screen card's link, chosen by its kind: the review for a
    /// `picks` subject that names a run, the agent otherwise.
    static func waiter(kind: String, runId: String, sessionId: String) -> URL? {
        if kind == "picks", !runId.isEmpty { return review(runId, from: .liveActivity) }
        return agent(sessionId, from: .liveActivity)
    }
}

