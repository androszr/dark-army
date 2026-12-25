import Foundation

/// The words Rebuild & restart wears on the phone, in one place so a test can
/// pin them and the Menu screen and an agent's screen say the same thing.
///
/// The Mac's `rebuild` section (`RebuildSection`) is the only fact; this
/// derives nothing but a sentence. Three things make it more than a lookup:
///
/// * the **held picture** keeps `rebuilding == true` through the gap while the
///   Mac restarts, so a dropped link after a press reads "waiting for the
///   Mac", never "Rebuilding…" as if live;
/// * "Rebuilt at" is only ever claimed for a finish **at or after this press**
///   (`lastFinishedAt >= pressedAt`), or a stamp from last week would read as
///   this press landing;
/// * from away the verb is offered only where the Mac says it accepts an away
///   press (`Board.rebuildAwaySupported`); against an older Mac the screen says
///   so instead of asking for Face ID and being turned away.
enum RebuildRules {
    static let awayLine =
        "This Mac's Dark Army offers Rebuild & restart on home Wi-Fi only."
    static let unavailableLine =
        "This Mac is not running Dark Army from a source checkout, so it has nothing to rebuild."
    static let waitingLine = "Restarting — waiting for the Mac"
    static let rebuildingLine =
        "Rebuilding… the Mac will drop off the link for a minute and come back by itself"
    static let askedLine = "Asked the Mac — waiting for it to start"
    static let idleLabel = "Rebuild & restart"
    static let armedLabel = "Really rebuild and restart?"
    static let armedWarning =
        "Builds from the Mac's working tree as it stands and restarts Dark Army. The Mac drops off the link for about a minute."
    static let awayArmedWarning =
        "Builds from the Mac's working tree as it stands and restarts Dark Army. You are away: the Mac drops off the link for a minute or two, and if the build fails its last lines show here."
    static let agentPrompt =
        "This agent says Dark Army needs rebuilding and restarting to pick up its work."

    /// Whether the tile is lit and the button drawn: the Mac says it can
    /// rebuild, and the phone is home or the Mac accepts the press away.
    static func offered(section: RebuildSection, away: Bool,
                        awayAllowed: Bool) -> Bool {
        section.available && (!away || awayAllowed)
    }

    /// Whether the press may be sent: offered, and no rebuild already running.
    static func canPress(section: RebuildSection, away: Bool,
                         awayAllowed: Bool = false) -> Bool {
        offered(section: section, away: away, awayAllowed: awayAllowed)
            && !section.rebuilding && !section.restarting
    }

    /// `HH:mm` in the phone's own time zone.
    static func clock(_ epoch: Double, timeZone: TimeZone = .current) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = timeZone
        formatter.dateFormat = "HH:mm"
        return formatter.string(from: Date(timeIntervalSince1970: epoch))
    }

    /// The one status sentence. `pressedAt` is this screen's own press (epoch
    /// seconds), nil when nothing was pressed here.
    static func line(section: RebuildSection, connected: Bool,
                     away: Bool = false, awayAllowed: Bool = false,
                     pressedAt: Double? = nil,
                     timeZone: TimeZone = .current) -> String {
        if away && !awayAllowed { return awayLine }
        if !section.available { return unavailableLine }
        if !connected, pressedAt != nil || section.rebuilding {
            return waitingLine
        }
        if section.restarting { return waitingLine }
        if section.rebuilding { return rebuildingLine }
        // An outcome only counts for this press when it finished after it.
        let fresh: Bool
        if let pressed = pressedAt {
            fresh = (section.lastFinishedAt ?? 0) >= pressed
        } else {
            fresh = true
        }
        if fresh, section.lastOutcome == "failed" {
            let why = section.lastError.trimmingCharacters(in: .whitespacesAndNewlines)
            return why.isEmpty ? "Rebuild failed" : "Rebuild failed: \(why)"
        }
        if pressedAt != nil {
            if fresh, section.lastOutcome == "ok", let at = section.lastFinishedAt {
                return "Rebuilt at \(clock(at, timeZone: timeZone))"
            }
            return askedLine
        }
        return section.label.isEmpty ? idleLabel : section.label
    }

    /// Whether the line is a failure, so the screen draws it in the alarm
    /// colour.
    static func isFailure(section: RebuildSection, pressedAt: Double? = nil) -> Bool {
        guard !section.rebuilding, section.lastOutcome == "failed" else { return false }
        if let pressed = pressedAt { return (section.lastFinishedAt ?? 0) >= pressed }
        return true
    }

    // MARK: - Your Mac's row, its question and its steps

    static let rowIdle = "Builds the Mac's copy again and reopens it"
    static let askTitle = "Rebuild and restart Dark Army?"

    /// The row's line: the state words above while something is happening or
    /// went wrong, else when it was last rebuilt.
    static func rowLine(section: RebuildSection, connected: Bool, away: Bool = false,
                        awayAllowed: Bool = false, pressedAt: Double? = nil,
                        now: Double, timeZone: TimeZone = .current) -> String {
        let said = line(section: section, connected: connected, away: away,
                        awayAllowed: awayAllowed, pressedAt: pressedAt,
                        timeZone: timeZone)
        guard pressedAt == nil, !section.rebuilding, !section.restarting,
              section.lastOutcome != "failed",
              offered(section: section, away: away, awayAllowed: awayAllowed)
        else { return said }
        guard section.lastOutcome == "ok", let at = section.lastFinishedAt else {
            return rowIdle
        }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = timeZone
        let finished = Date(timeIntervalSince1970: at)
        if calendar.isDate(finished, inSameDayAs: Date(timeIntervalSince1970: now)) {
            return "Last rebuilt at \(clock(at, timeZone: timeZone))"
        }
        let format = DateFormatter()
        format.locale = Locale(identifier: "en_US_POSIX")
        format.timeZone = timeZone
        format.dateFormat = "d MMM"
        return "Last rebuilt on \(format.string(from: finished))"
    }

    /// What the one question says under its title.
    static func ask(working: Int, away: Bool) -> String {
        var words = away ? awayArmedWarning
            : "It builds the Mac's copy as it stands. The phone loses the Mac for about a minute."
        if working == 1 {
            words += " 1 agent is working, and it keeps going."
        } else if working > 1 {
            words += " \(working) agents are working, and they keep going."
        }
        return words
    }

    /// Said when the question was confirmed but the press could no longer go.
    static let notSentLine = "Nothing was sent. Try again when Rebuild can be pressed."

    /// What the steps measure a finish against: this phone's press, else the
    /// start of the run the Mac is showing when the steps are opened (one
    /// begun at the desk, or a press this screen no longer remembers).
    static func since(section: RebuildSection, pressedAt: Double?) -> Double? {
        if let pressedAt { return pressedAt }
        guard section.rebuilding || section.restarting else { return nil }
        // Restarting with no start stamp: the build, if there was one, has
        // already finished, and the Mac that comes back dates it no later
        // than the stamp held now. So the restart itself is what Back waits
        // for, and any finish counts.
        if section.restarting && section.startedAt == nil { return 0 }
        // No start stamp: anything finished after the last one already held.
        return section.startedAt ?? (section.lastFinishedAt ?? 0).nextUp
    }

    struct Step: Equatable, Identifiable {
        enum State: Equatable { case done, current, waiting, failed }
        let title: String
        let state: State
        var id: String { title }
    }

    /// Asked your Mac, Building, Restarting, Back. A step is ticked only on
    /// what the Mac sent, and Back only on a finish at or after this press.
    static func steps(section: RebuildSection, connected: Bool,
                      pressedAt: Double?) -> [Step] {
        let fresh = pressedAt.map { (section.lastFinishedAt ?? 0) >= $0 } ?? false
        // A restarting Mac is past its build: a failure held then is an older one.
        let failed = fresh && section.lastOutcome == "failed"
            && !section.rebuilding && !section.restarting
        let back = fresh && !failed && connected
            && !section.rebuilding && !section.restarting
        let built = back || section.restarting
        let asked = pressedAt != nil || section.rebuilding || section.restarting

        let building: Step.State
        if built { building = .done }
        else if failed { building = .failed }
        else if section.rebuilding && connected { building = .current }
        else { building = .waiting }

        let restarting: Step.State
        if back { restarting = .done }
        else if failed { restarting = .waiting }
        else if section.restarting || (!connected && asked) { restarting = .current }
        else { restarting = .waiting }

        return [Step(title: "Asked your Mac", state: asked ? .done : .current),
                Step(title: "Building", state: building),
                Step(title: "Restarting", state: restarting),
                Step(title: "Back", state: back ? .done : .waiting)]
    }
}
