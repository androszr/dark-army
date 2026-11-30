import Foundation

/// One row of the Worktrees tab: a card's side folder with the daemon's own
/// status word and line, drawn verbatim (`GET /api/worktrees`,
/// `worktree_list.ROW_KEYS`). The phone's `WorktreeRow` field for field, plus
/// `behind`. Every key goes through the tolerant `value` helper, so one
/// absent key never fails the page.
struct WorktreeRow: Decodable, Equatable, Identifiable {
    var cardId = ""
    var title = ""
    var project = ""
    var column = ""
    var branch = ""
    var folder = ""
    var status = ""
    var word = ""
    var line = ""
    /// Commits the branch holds that main lacks; -1 where not read.
    var ahead = 0
    /// Commits main holds that the branch lacks; -1 where not read.
    var behind = -1
    var uncommitted = 0
    var mergeable = false
    var branchTip = ""
    /// The daemon says this folder or branch may be deleted (`removable`).
    var removable = false

    /// A folder with no card has no id: its folder names it. Two projects
    /// may share a label, so the page's position joins it.
    var ordinal = 0
    var id: String {
        cardId.isEmpty ? "folder:" + project + ":" + folder + ":" + String(ordinal) : cardId
    }

    enum CodingKeys: String, CodingKey {
        case title, project, column, branch, folder, status, word, line
        case ahead, behind, uncommitted, mergeable, removable
        case cardId = "card_id"
        case branchTip = "branch_tip"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        cardId = c.value(.cardId, "")
        title = c.value(.title, "")
        project = c.value(.project, "")
        column = c.value(.column, "")
        branch = c.value(.branch, "")
        folder = c.value(.folder, "")
        status = c.value(.status, "")
        word = c.value(.word, "")
        line = c.value(.line, "")
        ahead = c.value(.ahead, 0)
        behind = c.value(.behind, -1)
        uncommitted = c.value(.uncommitted, 0)
        mergeable = c.value(.mergeable, false)
        branchTip = c.value(.branchTip, "")
        removable = c.value(.removable, false)
    }
}

/// The `/api/worktrees` page: `available` false with a `reason` for a Mac
/// that cannot list, else the rows in the daemon's order.
struct WorktreesPage: Decodable, Equatable {
    var available = false
    var rows: [WorktreeRow] = []
    var truncated = false
    var reason = ""

    static let unavailableLine = "Dark Army could not list its worktrees."

    enum CodingKeys: String, CodingKey {
        case available, rows, truncated, reason
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        let lossy: [ReviewLossy<WorktreeRow>] = c.value(.rows, [])
        rows = lossy.compactMap(\.value)
        for index in rows.indices { rows[index].ordinal = index }
        truncated = c.value(.truncated, false)
        reason = c.value(.reason, "")
    }
}
