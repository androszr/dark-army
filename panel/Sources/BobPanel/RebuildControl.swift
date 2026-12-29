import Foundation

/// How the running build stands, and the words for it on the window's banner,
/// on Settings ▸ This Mac and on an agent's own bar. Foundation-only so a test
/// can pin them; the menu bar owns the in-flight flag and the outcome, and
/// both reach the panel on the context push, so this derives nothing.
enum RebuildControl {
    enum State: Equatable {
        case current, older, building
        /// With everything the rebuild said.
        case failed(String)
    }

    static let name = "Rebuild and restart"
    static let staleNote = "The running build is older than the source."
    static let failedTitle = "The last rebuild failed"

    /// A running rebuild wins over an old failure, a failure over an old build.
    static func state(stale: Bool, rebuilding: Bool, outcome: String,
                      error: String) -> State {
        if rebuilding { return .building }
        if outcome == "failed" {
            return .failed(error.trimmingCharacters(in: .whitespacesAndNewlines))
        }
        return stale ? .older : .current
    }

    static func line(_ state: State) -> String {
        switch state {
        case .current: return "Runs the newest code here."
        case .older: return staleNote
        case .building: return "Rebuilding…"
        case .failed(let words):
            return words.split(whereSeparator: \.isNewline).first.map(String.init)
                ?? failedTitle + "."
        }
    }

    static func verb(_ state: State) -> String {
        switch state {
        case .current, .older: return "Rebuild"
        case .building: return "Rebuilding…"
        case .failed: return "Try again"
        }
    }

    /// What it really does, which the menu bar's label says: one of the two
    /// replaces the app in Applications.
    static func explanation(label: String) -> String {
        (label.contains("Deploy")
            ? "Builds Dark Army from its source, puts it in Applications and restarts it. "
            : "Builds Dark Army from its source and restarts it; the app in Applications "
                + "stays as it is. ")
            + "It takes a few minutes, and agents keep going."
    }

    /// The short title on an agent's own bar.
    static func title(label: String, rebuilding: Bool, outcome: String) -> String {
        if rebuilding { return "Rebuilding…" }
        if outcome == "failed" { return "Rebuild failed — try again" }
        return label
    }
}
