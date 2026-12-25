import Foundation

/// The one mark an agent wears wherever it appears: `!` needs you, `▸`
/// working, `◦` idle, `✗` failed. Foundation only, and copied **byte-equal** into
/// `ios/BobPhone/AgentStateMark.swift` (`test_agent_state_mark.py`), so the
/// Mac and the phone cannot disagree about its shape or its word.
///
/// It is the fleet's own bucket drawn, never a second reading of the
/// session: the three live buckets `categorize()` files a row under. A
/// finished or abandoned row is a record, not a live state, and has no mark.
/// The fourth mark, `failed`, is the waiting bucket wearing the daemon's
/// `waiting_reason`, never judged on the client. The colour is
/// `StateMarkView.colour`'s alone.
enum AgentStateMark: String, Equatable, CaseIterable {
    case waiting, working, idle, failed

    /// The bucket name the snapshot files a row under; nil for any bucket
    /// that is not one of the three live ones.
    init?(bucket: String) {
        switch bucket {
        case "waiting": self = .waiting
        case "running": self = .working
        case "sleeping": self = .idle
        default: return nil
        }
    }

    /// The bucket plus the daemon's reason for a waiting row: a failed turn
    /// wears its own mark, everything else is the bucket's.
    init?(bucket: String, waitingReason: String) {
        if bucket == "waiting" && waitingReason == "failure" {
            self = .failed
        } else {
            self.init(bucket: bucket)
        }
    }

    /// The shape: drawn beside the word, never instead of it.
    var glyph: String {
        switch self {
        case .waiting: return "!"
        case .working: return "▸"
        case .idle: return "◦"
        case .failed: return "✗"
        }
    }

    /// The state's word, the same on every surface.
    var word: String {
        switch self {
        case .waiting: return "needs you"
        case .working: return "working"
        case .idle: return "idle"
        case .failed: return "failed"
        }
    }

    /// The mark in front of a word that is already drawn as text.
    func labelled(_ text: String) -> String {
        glyph + " " + text
    }
}
