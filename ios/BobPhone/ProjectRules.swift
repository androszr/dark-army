import Foundation

// The project page's rows and the words of Results (`docs/phone-contract.md`,
// *A project has a screen of its own*). Foundation only.

/// The rows under *About this project*.
enum ProjectRow: String, CaseIterable {
    case changes, plans, notes, results, workFolders
}

/// What this Mac serves for this project.
struct ProjectMarkers: Equatable {
    var git = false
    var plans = false
    var reports = false
    var notes = false
    var outcomes = false
    var workFolders = 0
}

/// One row's read: still out, failed, a number, or the number of a list the
/// Mac cut.
enum ProjectFact: Equatable {
    case loading, failed, count(Int), atLeast(Int)
}

enum ProjectRules {
    static let failedWords = "Did not load"

    static func title(_ row: ProjectRow) -> String {
        switch row {
        case .changes: return "Changes not saved yet"
        case .plans: return "Plans and reports"
        case .notes: return "What agents should know"
        case .results: return "Results, last 30 days"
        case .workFolders: return "Separate work folders"
        }
    }

    /// A row a Mac does not serve is absent, never dimmed.
    static func rows(_ markers: ProjectMarkers) -> [ProjectRow] {
        ProjectRow.allCases.filter {
            switch $0 {
            case .changes: return markers.git
            case .plans: return markers.plans || markers.reports
            case .notes: return markers.notes
            case .results: return markers.outcomes
            case .workFolders: return markers.workFolders > 0
            }
        }
    }

    /// The row's second line; "" while it is being read.
    static func detail(_ row: ProjectRow, _ fact: ProjectFact) -> String {
        switch fact {
        case .loading: return ""
        case .failed: return failedWords
        case .atLeast(let n): return "At least \(n)"
        case .count(let n):
            switch row {
            case .changes: return counted(n, "file", "files")
            case .plans: return String(n)
            case .notes: return counted(n, "note", "notes")
            case .results: return counted(n, "finished", "finished")
            case .workFolders: return counted(n, "folder", "folders")
            }
        }
    }

    static func counted(_ n: Int, _ one: String, _ many: String) -> String {
        "\(n) \(n == 1 ? one : many)"
    }

    static func agentsWorking(_ n: Int) -> String {
        n == 1 ? "1 agent working" : "\(n) agents working"
    }
}

/// What Results says, and nothing it was not told. `accepted` counts first
/// acceptances in the 30 days and `submitted` the cards handed in during
/// them, so an unjudged card is never called unwanted.
struct ResultsWords: Equatable {
    var lines: [String] = []
    /// The share for the bar; nil where the two numbers cannot be compared.
    var fraction: Double?
    var again = ""

    static func make(accepted: Int, submitted: Int, reworked: Int) -> ResultsWords {
        var words = ResultsWords()
        if accepted <= 0 {
            words.lines = ["\(submitted) finished", "None marked yet"]
        } else if accepted > submitted {
            words.lines = ["\(accepted) were what you wanted.", "\(submitted) were handed in."]
        } else {
            words.lines = ["\(accepted) of \(submitted)", "were what you wanted"]
            words.fraction = Double(accepted) / Double(submitted)
        }
        if reworked > 0 { words.again = "\(reworked) needed another try" }
        return words
    }
}
