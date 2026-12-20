import Foundation

// Which rows of a goal card's thread are posts, and what a post calls its
// writer. The phone carries a byte-equal copy of `enum GoalThreadRule` at the
// end of `ios/BobPhone/CardDetailView.swift`, pinned by
// `host/tests/test_goal_thread_phone.py`. Edit this copy and paste it; never
// re-baseline one side. Foundation only.

/// A goal's thread (`daemon_goal_thread.py`): a post is a `goal_thread` row
/// that is not a held-wake `note`; the writer is "You" for the person's own
/// copy, else the daemon's name for the session.
enum GoalThreadRule {
    static let via = "goal_thread"
    static let verb = "posted"

    static func isPost(via: String, kind: String) -> Bool {
        via == Self.via && kind != "note"
    }

    static func isPerson(author: String) -> Bool {
        author == "user"
    }

    static func name(author: String, authorName: String) -> String {
        if isPerson(author: author) { return "You" }
        return authorName.isEmpty ? author : authorName
    }
}
