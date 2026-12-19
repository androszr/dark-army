import Foundation

// Mission Control's Settings proposals and open request, as the daemon
// publishes them (`setting_asks` on the loopback door only; the phone gets
// nothing). Every key goes through the tolerant helpers in `Models.swift`:
// one absent key never throws and never blanks the panel.

/// One proposal: Mission Control suggesting one switch be turned on or off.
/// The daemon composes `sentence`; the panel draws it verbatim.
struct SettingProposal: Decodable, Equatable, Identifiable, Hashable {
    var id = ""
    /// The preference key (`board_compact`).
    var setting = ""
    var on = false
    /// "Turn Compact cards on?"
    var sentence = ""
    /// The Settings row it is about (`toggle:set_board_compact`).
    var rowId = ""
    /// The `PANEL_ACTIONS` name the row sends.
    var action = ""
    var askedAt: Double = 0

    enum CodingKeys: String, CodingKey {
        case id, setting, on, sentence, action
        case rowId = "row_id"
        case askedAt = "asked_at"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        setting = c.value(.setting, "")
        on = c.value(.on, false)
        sentence = c.value(.sentence, "")
        rowId = c.value(.rowId, "")
        action = c.value(.action, "")
        askedAt = c.value(.askedAt, 0)
    }

    init(id: String = "", setting: String = "", on: Bool = false,
         sentence: String = "", rowId: String = "", action: String = "",
         askedAt: Double = 0) {
        self.id = id
        self.setting = setting
        self.on = on
        self.sentence = sentence
        self.rowId = rowId
        self.action = action
        self.askedAt = askedAt
    }
}

/// The open request: which row Mission Control asked Settings to open, and
/// the serial that steps once per request (`SettingsOpenWatcher`).
struct SettingOpenRequest: Decodable, Equatable {
    var rowId = ""
    var serial = 0
    /// UTC epoch the request was made.
    var at: Double = 0

    enum CodingKeys: String, CodingKey {
        case serial, at
        case rowId = "row_id"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        rowId = c.value(.rowId, "")
        serial = c.value(.serial, 0)
        at = c.value(.at, 0)
    }

    init(rowId: String = "", serial: Int = 0, at: Double = 0) {
        self.rowId = rowId
        self.serial = serial
        self.at = at
    }
}

struct SettingAsksSection: Decodable, Equatable {
    var available = false
    var proposals: [SettingProposal] = []
    var open = SettingOpenRequest()
    /// The digest of the Settings list the daemon holds, echoed so the
    /// publisher posts only on a change.
    var inventoryDigest = ""

    enum CodingKeys: String, CodingKey {
        case available, proposals, open
        case inventoryDigest = "inventory_digest"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        let rows: [ReviewLossy<SettingProposal>] = c.value(.proposals, [])
        proposals = rows.compactMap(\.value)
        open = c.value(.open, SettingOpenRequest())
        inventoryDigest = c.value(.inventoryDigest, "")
    }

    init(available: Bool = false, proposals: [SettingProposal] = [],
         open: SettingOpenRequest = SettingOpenRequest(),
         inventoryDigest: String = "") {
        self.available = available
        self.proposals = proposals
        self.open = open
        self.inventoryDigest = inventoryDigest
    }

    func proposal(setting: String) -> SettingProposal? {
        proposals.first { $0.setting == setting }
    }
}
