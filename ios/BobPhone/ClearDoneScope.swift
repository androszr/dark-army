import Foundation

/// Count and membership token stashed at arm, re-checked at confirm: every
/// project (`root` nil) or one.
struct ClearDoneScope: Equatable {
    var count: Int
    var token: String
    var root: String? = nil
    var project = ""
    /// Words only, never part of the comparison. `displayName` is the
    /// project told apart from a namesake; `live` is nil where unknown.
    var displayName = ""
    var live: Int? = nil
    var retired = 0

    init(count: Int, token: String, root: String? = nil, project: String = "",
         live: Int? = nil) {
        self.count = count
        self.token = token
        self.root = root
        self.project = project
        self.displayName = project
        self.live = live
    }

    static func every(_ board: Board) -> ClearDoneScope {
        ClearDoneScope(count: board.doneCount, token: board.doneClearToken,
                       live: board.doneLive)
    }

    init(_ scope: DoneScope, among scopes: [DoneScope]) {
        count = scope.count
        token = scope.token
        root = scope.root
        project = scope.project
        displayName = DoneScope.name(scope.project, root: scope.root,
                                     among: scopes)
        live = scope.live
        retired = scope.retired
    }

    static func == (a: ClearDoneScope, b: ClearDoneScope) -> Bool {
        a.root == b.root && a.count == b.count && a.token == b.token
    }

    /// What a Clear press asks about: every project for `root` "", else that
    /// project's scope, and nil once it has left Done. Never widened.
    static func asked(root: String, board: Board) -> ClearDoneScope? {
        guard !root.isEmpty else { return .every(board) }
        return board.doneScopes.first { $0.root == root }
            .map { ClearDoneScope($0, among: board.doneScopes) }
    }

    var armId: String { root.map { "clear-done:\($0)" } ?? "clear-done" }

    var warning: String {
        let ending = "There is no undo. Outcome evidence stays in history."
        guard root != nil else {
            let shown = live.map {
                "\($0) of them are shown under Live. "
            } ?? ""
            return "This includes all \(count) Done items across every project, "
                + "including ones not on this page. " + shown + ending
        }
        let left = retired > 0 ? ", and \(retired) have already left Live" : ""
        let shown = live.map {
            "\($0) of them are shown under Live\(left). "
        } ?? ""
        return "This deletes all \(count) finished cards of \(displayName), "
            + "including ones not on this page. " + shown
            + "Other projects' cards are not touched. " + ending
    }

    var word: String {
        root == nil ? "Clear all \(count) now"
                    : "Clear \(count) in \(displayName) now"
    }
}
