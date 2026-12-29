import Foundation

// MARK: - A Dark Army-owned terminal's screen

/// One styled run of a terminal row: `[text, fg, bg, attrs]` on the wire
/// (`vtgrid.runs_of`). Colours are `-1` for the default, 0…255 for the
/// palette, or `0x1000000 | rgb` for truecolour; `attrs` is a bitmask
/// (1 bold, 2 dim, 4 underline, 8 inverse, 16 italic).
struct TerminalRun: Decodable, Equatable {
    var text: String
    var fg: Int = -1
    var bg: Int = -1
    var attrs: Int = 0

    init(text: String, fg: Int = -1, bg: Int = -1, attrs: Int = 0) {
        self.text = text
        self.fg = fg
        self.bg = bg
        self.attrs = attrs
    }

    init(from decoder: Decoder) throws {
        var c = try decoder.unkeyedContainer()
        text = (try? c.decode(String.self)) ?? ""
        fg = (try? c.decode(Int.self)) ?? -1
        bg = (try? c.decode(Int.self)) ?? -1
        attrs = (try? c.decode(Int.self)) ?? 0
    }
}

/// One changed row: `[y, [runs…]]` on the wire.
struct TerminalRowChange: Decodable, Equatable {
    var y: Int
    var runs: [TerminalRun]

    init(y: Int, runs: [TerminalRun]) {
        self.y = y
        self.runs = runs
    }

    init(from decoder: Decoder) throws {
        var c = try decoder.unkeyedContainer()
        y = (try? c.decode(Int.self)) ?? -1
        runs = (try? c.decode([TerminalRun].self)) ?? []
    }
}

/// One frame of `GET /api/terminal` (and the phone's sealed `terminal`
/// kind). Every key decodes tolerantly: `rows_changed` is legitimately
/// empty on an unchanged frame, and an absent key must never read as a
/// blank screen — `unchanged` is a **present** key for that reason.
struct TerminalFrame: Decodable, Equatable {
    var available = false
    var session = ""
    var name = ""
    var revision = 0
    var cols = 0
    var rows = 0
    var rowsChanged: [TerminalRowChange] = []
    var more = false
    var overflowed = false
    var unchanged = false
    var cursor: [Int] = []
    var cursorVisible = true
    var title = ""
    var exited = false
    var reason = ""
    /// Lines that have scrolled off the live screen, oldest first. `nil`
    /// means the key was omitted (an unchanged frame) — keep what we hold.
    /// Present-and-empty is a cleared scrollback.
    var history: [[TerminalRun]]? = nil
    /// Raw pty bytes, base64. Absent on the phone's grid poll.
    var data = ""
    var bytesRead = 0
    var ringOverflowed = false

    var dataBytes: Data { Data(base64Encoded: data) ?? Data() }
    var hasData: Bool { !data.isEmpty }

    init() {}

    enum CodingKeys: String, CodingKey {
        case available, session, name, revision, cols, rows, more, overflowed
        case unchanged, cursor, title, exited, reason, history, data
        case rowsChanged = "rows_changed"
        case cursorVisible = "cursor_visible"
        case bytesRead = "bytes_read"
        case ringOverflowed = "ring_overflowed"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        session = c.value(.session, "")
        name = c.value(.name, "")
        revision = c.value(.revision, 0)
        cols = c.value(.cols, 0)
        rows = c.value(.rows, 0)
        rowsChanged = c.value(.rowsChanged, [])
        more = c.value(.more, false)
        overflowed = c.value(.overflowed, false)
        unchanged = c.value(.unchanged, false)
        cursor = c.value(.cursor, [])
        cursorVisible = c.value(.cursorVisible, true)
        title = c.value(.title, "")
        exited = c.value(.exited, false)
        reason = c.value(.reason, "")
        history = c.maybe(.history)
        data = c.value(.data, "")
        bytesRead = c.value(.bytesRead, 0)
        ringOverflowed = c.value(.ringOverflowed, false)
    }
}

/// The grid a pane holds between frames: a dumb renderer's memory, never
/// an emulator. `apply` folds one frame in — a full reset on a new session,
/// a size change or an `overflowed` frame, else only the rows the frame
/// carries — and is pure so it is table-testable.
struct TerminalScreen: Equatable {
    var session = ""
    var cols = 0
    var rows = 0
    var revision = -1
    var lines: [[TerminalRun]] = []
    var cursor: (Int, Int) = (0, 0)
    var cursorVisible = true
    var title = ""
    var exited = false
    /// Scrolled-off lines, oldest first. Replaced only when a frame
    /// carries `history`; an unchanged poll leaves this alone.
    var history: [[TerminalRun]] = []

    static func == (lhs: TerminalScreen, rhs: TerminalScreen) -> Bool {
        lhs.session == rhs.session && lhs.cols == rhs.cols && lhs.rows == rhs.rows
            && lhs.revision == rhs.revision && lhs.lines == rhs.lines
            && lhs.cursor == rhs.cursor && lhs.cursorVisible == rhs.cursorVisible
            && lhs.title == rhs.title && lhs.exited == rhs.exited
            && lhs.history == rhs.history
    }

    mutating func apply(_ frame: TerminalFrame) {
        guard frame.available else {
            self = TerminalScreen()
            return
        }
        let reset = frame.session != session || frame.cols != cols
            || frame.rows != rows || frame.overflowed || lines.count != frame.rows
        if reset {
            session = frame.session
            cols = frame.cols
            rows = frame.rows
            lines = Array(repeating: [], count: max(0, frame.rows))
        }
        for change in frame.rowsChanged where change.y >= 0 && change.y < lines.count {
            lines[change.y] = change.runs
        }
        revision = frame.revision
        if frame.cursor.count >= 2 { cursor = (frame.cursor[0], frame.cursor[1]) }
        cursorVisible = frame.cursorVisible
        title = frame.title
        exited = frame.exited
        if let history = frame.history { self.history = history }
    }

    /// The plain text of one row — the spoken form and the tests' form.
    func text(_ y: Int) -> String {
        guard y >= 0, y < lines.count else { return "" }
        return lines[y].map(\.text).joined()
    }
}


/// Lead Agents' extra terminals — the Comm tab's **+** — as the
/// `mission.tabs` list publishes them: an id the daemon minted (never a
/// terminal handle), the session running in it and whether it is held.
/// Its rules are `MissionTabRules` (`MissionTabs.swift`).
struct MissionTab: Decodable, Equatable, Identifiable {
    var id = ""
    var sessionId = ""
    var alive = false
    var openedAt: Double = 0
    /// A person's name for the tab (the Mac's right-click Rename), `""`
    /// for the numbered default; `""` from an older Mac.
    var name = ""
    /// The Ollama tag the tab runs on, `""` for Claude; `""` from an older
    /// Mac (`docs/local-model.md`).
    var localModel = ""
    /// The rail's **Support Agents** tab — Lead Agents on the local
    /// model, one at most; false from an older Mac.
    var support = false
    /// The rail's **Chief Agent** tab (`chief.py`) — one at most; false
    /// from an older Mac.
    var chief = false
    /// The Scout Agent's tab (`scout_agent.py`), one at most; false from an older Mac.
    var scout = false
    /// What waits for this tab: the Chief Agent's hand-offs in its line and
    /// the terminal's own typing lane (`mission.tabs[].message_queue`); nil
    /// when nothing waits or from an older Mac.
    var messageQueue: MessageQueue?
    /// The Delivery Agent's tab (`DeliveryLead.swift`); false from an older Mac.
    var delivery = false

    enum CodingKeys: String, CodingKey {
        case id, alive, name, support, chief, delivery, scout
        case messageQueue = "message_queue"
        case sessionId = "session_id"
        case openedAt = "opened_at"
        case localModel = "local_model"
    }

    init(id: String = "", sessionId: String = "", alive: Bool = false,
         openedAt: Double = 0, name: String = "", localModel: String = "",
         support: Bool = false, chief: Bool = false, delivery: Bool = false,
         scout: Bool = false) {
        self.scout = scout
        self.localModel = localModel
        self.support = support
        self.chief = chief
        self.delivery = delivery
        self.id = id
        self.sessionId = sessionId
        self.alive = alive
        self.openedAt = openedAt
        self.name = name
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decodeIfPresent(String.self, forKey: .id)) ?? ""
        sessionId = (try? c.decodeIfPresent(String.self, forKey: .sessionId)) ?? ""
        alive = (try? c.decodeIfPresent(Bool.self, forKey: .alive)) ?? false
        openedAt = (try? c.decodeIfPresent(Double.self, forKey: .openedAt)) ?? 0
        name = (try? c.decodeIfPresent(String.self, forKey: .name)) ?? ""
        localModel = (try? c.decodeIfPresent(String.self, forKey: .localModel)) ?? ""
        support = (try? c.decodeIfPresent(Bool.self, forKey: .support)) ?? false
        scout = (try? c.decodeIfPresent(Bool.self, forKey: .scout)) ?? false
        chief = (try? c.decodeIfPresent(Bool.self, forKey: .chief)) ?? false
        delivery = (try? c.decodeIfPresent(Bool.self, forKey: .delivery)) ?? false
        messageQueue = c.maybe(.messageQueue)
    }
}

/// What Comm's + offers about the local model, composed by the daemon
/// (`local_models.mission_offer`): the clients never re-derive the switch,
/// Ollama's state or the model order. Every key tolerant; an older Mac sends
/// none and the plus asks nothing.
struct MissionLocalOffer: Decodable, Equatable {
    var offered = false
    var model = ""
    var label = ""
    var suggested = ""
    var caveat = ""

    enum CodingKeys: String, CodingKey {
        case offered, model, label, suggested, caveat
    }

    init(offered: Bool = false, model: String = "", label: String = "",
         suggested: String = "", caveat: String = "") {
        self.offered = offered
        self.model = model
        self.label = label
        self.suggested = suggested
        self.caveat = caveat
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        offered = c.value(.offered, false)
        model = c.value(.model, "")
        label = c.value(.label, "")
        suggested = c.value(.suggested, "")
        caveat = c.value(.caveat, "")
    }
}

/// The `mission` section of `/api/state`: whether Lead Agents — the one
/// standing, read-only lead session — is alive, which session it
/// is and where it lives (`BobDaemon.mission_snapshot`). `available` is
/// stated by the daemon and decodes false when the section is absent (an
/// older daemon); every other key through the tolerant helpers. Never a
/// handle: the panel aims its Comm column by `sessionId` alone.
struct MissionSection: Decodable, Equatable {
    var available = false
    var alive = false
    var exited = false
    var sessionId = ""
    var root = ""
    var name = ""
    var openedAt: Double = 0
    /// The extra terminals opened with the Comm tab's +, oldest first
    /// (`MissionTabs.swift`); `[]` from an older Mac.
    var tabs: [MissionTab] = []
    /// A person's name for the main tab, `""` for `main`; `""` from an
    /// older Mac.
    var mainName = ""
    /// What the + offers: Claude or the local model (`MissionLocalChoice`).
    var localOffer = MissionLocalOffer()
    /// The questions waiting on the person, oldest first
    /// (`plans/2026-12-20-chief-asks-queue.md`): `[]` from an older Mac, and
    /// a malformed entry is skipped, never the section.
    var chiefAsks: [ChiefAsk] = []
    /// What still waits with the Chief Agent and what he settled today
    /// (`chief_held`); empty from an older Mac.
    var chiefHeld = ChiefHeld()
    /// What a Snooze may be (`chief_queue_snooze_choices`), drawn as the
    /// daemon sent it; `[]` from an older Mac, and then no Snooze button.
    var chiefQueueSnoozeChoices: [ChiefSnoozeChoice] = []
    /// The main tab's waiting line (each extra tab carries its own); nil
    /// when nothing waits or from an older Mac.
    var mainMessageQueue: MessageQueue?
    /// The cards the Chief Agent's hand-offs started and the last that
    /// finished (`chief_chain.py`); empty from an older Mac.
    var chiefChain = ChiefChain()
    /// The team agents this Mac has opened before, by kind; `[]` from an
    /// older Mac.
    var opened: [String] = []

    enum CodingKeys: String, CodingKey {
        case available, alive, exited, root, name, tabs, opened
        case chiefAsks = "chief_asks"
        case chiefHeld = "chief_held"
        case chiefQueueSnoozeChoices = "chief_queue_snooze_choices"
        case chiefChain = "chief_chain"
        case mainMessageQueue = "main_message_queue"
        case localOffer = "local_offer"
        case sessionId = "session_id"
        case openedAt = "opened_at"
        case mainName = "main_name"
    }

    init(available: Bool = false, alive: Bool = false, exited: Bool = false,
         sessionId: String = "", root: String = "", name: String = "",
         openedAt: Double = 0) {
        self.available = available
        self.alive = alive
        self.exited = exited
        self.sessionId = sessionId
        self.root = root
        self.name = name
        self.openedAt = openedAt
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        alive = c.value(.alive, false)
        exited = c.value(.exited, false)
        sessionId = c.value(.sessionId, "")
        root = c.value(.root, "")
        name = c.value(.name, "")
        openedAt = c.value(.openedAt, 0)
        tabs = (try? c.decodeIfPresent([MissionTab].self, forKey: .tabs)) ?? []
        mainName = c.value(.mainName, "")
        opened = c.value(.opened, [String]())
        let asks: [ChiefAskLossy] = c.value(.chiefAsks, [])
        chiefAsks = asks.compactMap(\.ask)
        chiefHeld = (try? c.decodeIfPresent(ChiefHeld.self, forKey: .chiefHeld))
            ?? ChiefHeld()
        let choices: [ChiefSnoozeChoiceLossy] = c.value(.chiefQueueSnoozeChoices, [])
        chiefQueueSnoozeChoices = choices.compactMap(\.choice)
        mainMessageQueue = c.maybe(.mainMessageQueue)
        chiefChain = (try? c.decodeIfPresent(ChiefChain.self, forKey: .chiefChain))
            ?? ChiefChain()
        localOffer = (try? c.decodeIfPresent(MissionLocalOffer.self,
                                             forKey: .localOffer)) ?? MissionLocalOffer()
    }
}

/// The questions held with the Chief Agent first and the ones he settled
/// today (`BobDaemon.chief_held_snapshot`). The daemon decides who holds a
/// question and until when; nothing here runs a clock on it. A malformed
/// entry is skipped, never the section.
struct ChiefHeld: Decodable, Equatable {
    struct Waiting: Decodable, Equatable, Identifiable {
        var id = ""
        var who = ""
        var question = ""
        var about = ""
        var at: Double = 0
        var until: Double = 0

        enum CodingKeys: String, CodingKey { case id, who, question, about, at, until }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            id = c.value(.id, "")
            who = c.value(.who, "")
            question = c.value(.question, "")
            about = c.value(.about, "")
            at = c.value(.at, 0)
            until = c.value(.until, 0)
            guard !id.isEmpty, !question.isEmpty else {
                throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath,
                                                        debugDescription: "an empty held ask"))
            }
        }
    }

    struct Settled: Decodable, Equatable {
        var who = ""
        var question = ""
        var answer = ""
        var at: Double = 0

        enum CodingKeys: String, CodingKey { case who, question, answer, at }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            who = c.value(.who, "")
            question = c.value(.question, "")
            answer = c.value(.answer, "")
            at = c.value(.at, 0)
            guard !question.isEmpty else {
                throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath,
                                                        debugDescription: "an empty settled ask"))
            }
        }
    }

    private struct Lossy<Entry: Decodable>: Decodable {
        let entry: Entry?
        init(from decoder: Decoder) throws { entry = try? Entry(from: decoder) }
    }

    var waiting: [Waiting] = []
    var settled: [Settled] = []

    enum CodingKeys: String, CodingKey { case waiting, settled }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let held: [Lossy<Waiting>] = c.value(.waiting, [])
        waiting = held.compactMap(\.entry)
        let done: [Lossy<Settled>] = c.value(.settled, [])
        settled = done.compactMap(\.entry)
    }
}

extension Agent {
    /// A row with only its session id set — what a terminal pane is handed
    /// for a session whose row is not on the snapshot yet (Lead Agents
    /// in the seconds between its spawn and its first hook). Every other
    /// field is the decoder's default, so nothing here says more than the
    /// snapshot would.
    static func stub(sessionId: String) -> Agent {
        Agent(stubSessionId: sessionId)
    }
}
