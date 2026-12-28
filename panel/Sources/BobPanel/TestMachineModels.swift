import Foundation

// Testing Machines: the other Macs that run tests. What the daemon sends
// (`/api/state["test_machines"]` and `GET /api/test-machines`), every word the
// tile, the page and the sheet say, and the calls. Each field decodes alone
// and a missing one is *not known*, never 0
// (`plans/2026-12-27-testing-machines.md`, *The contract*).

// MARK: - the live section

/// One reading of a Mac. The daemon rounds; nothing is rounded again here.
struct TestMachineReading: Decodable, Equatable {
    /// The system's own thermal state. Colour comes from this alone, never
    /// from the degrees.
    enum Heat: String { case normal, warm, hot, critical }

    var cpu: Int?
    var chipC: Int?
    var memory: Int?
    var thermal = ""
    var charging: Bool?
    var battery: Int?
    var diskGb: Int?
    var lidClosed: Bool?
    /// The disk's whole size, what the folder of tests takes of it, and when
    /// leftovers were last cleared there and how much that freed.
    var diskTotalGb: Double?
    var testsGb: Double?
    var clearedAt: Double?
    var clearedGb: Double?
    /// When the last reading came, once the readings have stopped.
    var oldSince: Double?
    /// The Mac went silent, though too lately for `oldSince` to say so.
    var silent = false

    var heat: Heat? { Heat(rawValue: thermal) }
    /// Under this much free room the page warns.
    static let diskLow = 20
    /// Under this much no tests go there (`machine_link.DISK_LEAST_GB`).
    static let diskLeast = 10
    var diskIsLow: Bool { diskGb.map { $0 < Self.diskLow } ?? false }

    var isOld: Bool { silent || oldSince != nil }
    var isEmpty: Bool {
        cpu == nil && chipC == nil && memory == nil && heat == nil && charging == nil
            && battery == nil && diskGb == nil && lidClosed == nil
    }

    enum CodingKeys: String, CodingKey {
        case cpu, memory, thermal, charging, battery
        case chipC = "chip_c", diskGb = "disk_gb", lidClosed = "lid_closed"
        case oldSince = "old_since"
        case diskTotalGb = "disk_total_gb", testsGb = "tests_gb"
        case clearedAt = "cleared_at", clearedGb = "cleared_gb"
    }

    init() {}

    init(from decoder: Decoder) throws {
        guard let c = try? decoder.container(keyedBy: CodingKeys.self) else { return }
        cpu = c.maybe(.cpu)
        chipC = c.maybe(.chipC)
        memory = c.maybe(.memory)
        thermal = c.value(.thermal, "")
        charging = c.maybe(.charging)
        battery = c.maybe(.battery)
        diskGb = c.maybe(.diskGb)
        lidClosed = c.maybe(.lidClosed)
        diskTotalGb = c.maybe(.diskTotalGb)
        testsGb = c.maybe(.testsGb)
        clearedAt = c.maybe(.clearedAt)
        clearedGb = c.maybe(.clearedGb)
        oldSince = c.maybe(.oldSince)
    }
}

/// A test run going on now.
struct TestMachineRun: Decodable, Equatable {
    var kind = ""
    var card = ""
    var title = ""
    var since: Double = 0
    var percent: Int?
    var commit = ""
    /// This Mac tests the same code at the same time.
    var compare = false
    var trial = false

    enum CodingKeys: String, CodingKey {
        case kind, card, title, since, percent, commit, compare, trial
    }

    init() {}

    init(from decoder: Decoder) throws {
        guard let c = try? decoder.container(keyedBy: CodingKeys.self) else { return }
        kind = c.value(.kind, "")
        card = c.value(.card, "")
        title = c.value(.title, "")
        since = c.value(.since, 0)
        percent = c.maybe(.percent)
        commit = c.value(.commit, "")
        compare = c.value(.compare, false)
        trial = c.value(.trial, false)
    }
}

struct TestMachine: Decodable, Equatable, Identifiable {
    enum State: String {
        case settingUp = "setting_up"
        case testing, free, paused, offline
        case notReady = "not_ready"
        case unknown
    }

    struct Last: Decodable, Equatable {
        var at: Double = 0
        var result = ""
        var seconds: Double?

        enum CodingKeys: String, CodingKey { case at, result, seconds }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            at = c.value(.at, 0)
            result = c.value(.result, "")
            seconds = c.maybe(.seconds)
        }
    }

    struct Trust: Decodable, Equatable {
        var matching = 0
        var needed = 10
        var alone = false

        enum CodingKeys: String, CodingKey { case matching, needed, alone }

        init() {}

        init(from decoder: Decoder) throws {
            guard let c = try? decoder.container(keyedBy: CodingKeys.self) else { return }
            matching = max(0, c.value(.matching, 0))
            needed = max(1, c.value(.needed, 10))
            alone = c.value(.alone, false)
        }
    }

    /// Until when it is left alone, for one kind of tests or, with "", for all.
    struct Rest: Decodable, Equatable {
        var kind = ""
        var until = 0.0

        enum CodingKeys: String, CodingKey { case kind, until }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            kind = c.value(.kind, "")
            until = c.value(.until, 0)
        }
    }

    var id = ""
    var name = "Mac"
    var on = false
    var state: State = .unknown
    var why = ""
    var rests: [Rest] = []
    var reading = TestMachineReading()
    var runs: [TestMachineRun] = []
    var last: Last?
    var trust = Trust()

    enum CodingKeys: String, CodingKey {
        case id, name, on, state, why, rests, reading, runs, last, trust
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        rests = c.rows(.rests)
        id = c.value(.id, "")
        name = c.value(.name, "Mac")
        if name.isEmpty { name = "Mac" }
        on = c.value(.on, false)
        state = State(rawValue: c.value(.state, "")) ?? .unknown
        why = c.value(.why, "")
        reading = c.value(.reading, TestMachineReading())
        reading.silent = state == .offline
        runs = c.value(.runs, [])
        last = c.maybe(.last)
        trust = c.value(.trust, Trust())
    }
}

/// One undecodable or unnamed row leaves the list, never the list itself.
private struct TestMachineLossy<Row: Decodable>: Decodable {
    let row: Row?
    init(from decoder: Decoder) throws { row = try? Row(from: decoder) }
}

private extension KeyedDecodingContainer {
    func rows<Row: Decodable>(_ key: Key) -> [Row] {
        value(key, [TestMachineLossy<Row>]()).compactMap(\.row)
    }
}

/// This Mac's side of it: its own runs, what waits in line, and why it is here
/// while another Mac is free.
struct TestMachinesHere: Decodable, Equatable {
    /// One kind of run, the free Mac's id, and the reason it did not go there.
    struct Stay: Decodable, Equatable {
        var kind = ""
        var why = ""
        var machine = ""
        /// When that reason ends, where it is known.
        var until: Double?

        enum CodingKeys: String, CodingKey { case kind, why, machine, until }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            kind = c.value(.kind, "")
            why = c.value(.why, "")
            machine = c.value(.machine, "")
            until = c.maybe(.until)
        }
    }

    var reading = TestMachineReading()
    var runs: [TestMachineRun] = []
    var waiting = 0
    /// The kinds of the runs in line, the first one first.
    var line: [String] = []
    var stays: [Stay] = []

    enum CodingKeys: String, CodingKey { case reading, runs, waiting, line, stays }

    init() {}

    init(from decoder: Decoder) throws {
        guard let c = try? decoder.container(keyedBy: CodingKeys.self) else { return }
        reading = c.value(.reading, TestMachineReading())
        runs = c.value(.runs, [])
        waiting = max(0, c.value(.waiting, 0))
        line = c.value(.line, [])
        stays = c.rows(.stays)
    }
}

struct TestMachinesSection: Decodable, Equatable {
    var available = false
    /// Dark Army's own code is on this Mac. Without it nothing can be sent.
    var usable = false
    var serial = 0
    var machines: [TestMachine] = []
    var here = TestMachinesHere()

    enum CodingKeys: String, CodingKey { case available, usable, serial, machines, here }

    init() {}

    init(from decoder: Decoder) throws {
        // A section that is no object rejects the frame, as every section's does.
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        usable = c.value(.usable, false)
        serial = c.value(.serial, 0)
        machines = c.rows(.machines).filter { (m: TestMachine) in !m.id.isEmpty }
        here = c.value(.here, TestMachinesHere())
    }

    /// This Mac's reading, filled in from the two figures the panel already
    /// holds where the section leaves them out.
    func hereReading(vitals: VitalsSection, power: PowerSection) -> TestMachineReading {
        var reading = here.reading
        if vitals.available {
            reading.cpu = reading.cpu ?? vitals.cpuPct
            reading.memory = reading.memory ?? vitals.ramPct
        }
        if power.available, power.present {
            reading.battery = reading.battery ?? power.percent
        }
        return reading
    }
}

// MARK: - the page's answer

/// One Mac's settings and set-up, by `GET /api/test-machines`.
struct TestMachineDetail: Decodable, Equatable, Identifiable {
    enum Step: String { case address, trust, checks, prepare, trial, done }

    struct Kind: Decodable, Equatable {
        var on = false
        /// It has passed a trial there, so it may be switched on.
        var tried = false
        /// How the last trial went wrong, in the daemon's words.
        var said = ""
        /// What that Mac lacks for this kind in one sentence, what to do about
        /// it, and the line to paste there if there is one.
        var missing = ""
        var fix = ""
        var copy = ""
        var last: TestMachine.Last?

        enum CodingKeys: String, CodingKey { case on, tried, said, missing, fix, copy, last }

        init() {}

        init(from decoder: Decoder) throws {
            guard let c = try? decoder.container(keyedBy: CodingKeys.self) else { return }
            on = c.value(.on, false)
            tried = c.value(.tried, false)
            said = c.value(.said, "")
            missing = c.value(.missing, "")
            fix = c.value(.fix, "")
            copy = c.value(.copy, "")
            last = c.maybe(.last)
        }
    }

    struct Check: Decodable, Equatable, Identifiable {
        enum State: String { case ok, warn, bad, waiting }

        var id = ""
        var state: State = .waiting
        var words = ""
        var fix = ""
        var copy = ""

        enum CodingKeys: String, CodingKey { case id, state, words, fix, copy }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            id = c.value(.id, "")
            state = State(rawValue: c.value(.state, "")) ?? .waiting
            words = c.value(.words, "")
            fix = c.value(.fix, "")
            copy = c.value(.copy, "")
        }
    }

    struct Job: Decodable, Equatable {
        var kind = ""
        /// What a trial is of: `host`, `panel` or `phone`.
        var test = ""
        var percent: Int?
        var words = ""
        var since: Double = 0

        enum CodingKeys: String, CodingKey { case kind, test, percent, words, since }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            kind = c.value(.kind, "")
            test = c.value(.test, "")
            percent = c.maybe(.percent)
            words = c.value(.words, "")
            since = c.value(.since, 0)
        }
    }

    var id = ""
    var address = ""
    var runsAtOnce = 1
    var runsMost = 1
    /// 0 is automatic.
    var sideBySide = 0
    var sideMost = 0
    var cores: Int?
    var when = "free"
    var kinds: [String: Kind] = [:]
    var fingerprintSeen = ""
    var pasteLine = ""
    var step: Step = .done
    var checks: [Check] = []
    /// How Prepare and the trial last ended. They come among the checks, but
    /// each belongs to its own step.
    var notes: [Check] = []
    var job: Job?
    /// Its checks are going on now. They have no bar of their own, so they are
    /// never the `job` of Prepare and the trial.
    var checkGoes = false
    /// A trial going on now. One of the Mac app's or the iPhone's tests is no
    /// step of setting up, so it is never the `job`.
    var trying: Job?
    /// The last hour: when, processor percent, chip degrees.
    var hour: [[Double?]] = []

    enum CodingKeys: String, CodingKey {
        case id, address, cores, when, kinds, step, checks, job, hour
        case runsAtOnce = "runs_at_once", runsMost = "runs_most"
        case sideBySide = "side_by_side", sideMost = "side_most"
        case fingerprintSeen = "fingerprint_seen", pasteLine = "paste_line"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        address = c.value(.address, "")
        runsAtOnce = max(1, c.value(.runsAtOnce, 1))
        runsMost = max(1, c.value(.runsMost, 1))
        sideBySide = max(0, c.value(.sideBySide, 0))
        sideMost = max(0, c.value(.sideMost, 0))
        cores = c.maybe(.cores)
        when = c.value(.when, "free")
        kinds = c.value(.kinds, [:])
        fingerprintSeen = c.value(.fingerprintSeen, "")
        pasteLine = c.value(.pasteLine, "")
        step = Step(rawValue: c.value(.step, "")) ?? .done
        let marks: [Check] = c.rows(.checks)
        checks = marks.filter { !["prepare", "trial"].contains($0.id) }
        notes = marks.filter { ["prepare", "trial"].contains($0.id) }
        job = c.maybe(.job)
        checkGoes = job?.kind == "check"
        trying = job?.kind == "trial" ? job : nil
        if checkGoes || ["panel", "phone"].contains(trying?.test) { job = nil }
        hour = c.value(.hour, [])
    }

    var blocked: Bool { checks.contains { $0.state == .bad } }
    var checking: Bool { checks.isEmpty || checks.contains { $0.state == .waiting } }
    /// What went wrong in the last Prepare or trial, if anything did.
    func trouble(_ kind: String) -> String? {
        notes.first { $0.id == kind && $0.state != .ok && !$0.words.isEmpty }?.words
    }
    var warnings: Int { checks.filter { $0.state == .warn }.count }

    /// What Automatic comes to, where the daemon says how many cores there are.
    var automaticSide: Int? {
        cores.map { min(8, max(2, $0 / max(1, runsAtOnce))) }
    }

    /// The hour's processor readings, a gap where one is missing.
    var hourCPU: [(at: Double, cpu: Double?)] {
        hour.compactMap { row in
            guard let first = row.first, let at = first else { return nil }
            return (at, row.count > 1 ? row[1] : nil)
        }
    }
}

/// One finished run, here or there.
struct TestMachineRow: Decodable, Equatable {
    var at: Double = 0
    /// "" is this Mac.
    var machine = ""
    var kind = ""
    var title = ""
    var seconds: Double?
    var result = ""
    var whyHere = ""
    var compared = ""
    var trial = false

    enum CodingKeys: String, CodingKey {
        case at, machine, kind, title, seconds, result, compared, trial
        case whyHere = "why_here"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        at = c.value(.at, 0)
        machine = c.value(.machine, "")
        kind = c.value(.kind, "")
        title = c.value(.title, "")
        seconds = c.maybe(.seconds)
        result = c.value(.result, "")
        whyHere = c.value(.whyHere, "")
        compared = c.value(.compared, "")
        trial = c.value(.trial, false)
    }
}

/// What stays on a removed Mac, and the line that clears it.
struct TestMachineLeftover: Decodable, Equatable {
    var words = ""
    var copy = ""

    enum CodingKeys: String, CodingKey { case words, copy, line }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        words = c.value(.words, "")
        copy = c.value(.copy, c.value(.line, ""))
    }
}

struct TestMachinesAnswer: Decodable, Equatable {
    var machines: [TestMachineDetail] = []
    var runs: [TestMachineRow] = []
    var leftovers: [TestMachineLeftover] = []

    enum CodingKeys: String, CodingKey { case machines, runs, leftovers }

    init() {}

    init(from decoder: Decoder) throws {
        guard let c = try? decoder.container(keyedBy: CodingKeys.self) else { return }
        machines = c.rows(.machines).filter { (m: TestMachineDetail) in !m.id.isEmpty }
        // "Per id" can also be a dictionary keyed by the id.
        if machines.isEmpty,
           let byId: [String: TestMachineDetail] = c.maybe(.machines) {
            machines = byId.map { id, detail in
                var detail = detail
                detail.id = id
                return detail
            }
        }
        // The daemon sends the oldest first; the newest is read first.
        let rows: [TestMachineRow] = c.rows(.runs)
        runs = rows.sorted { $0.at > $1.at }
        leftovers = c.rows(.leftovers)
        if leftovers.isEmpty, let one: TestMachineLeftover = c.maybe(.leftovers) {
            leftovers = [one]
        }
        leftovers.removeAll { $0.words.isEmpty && $0.copy.isEmpty }
    }

    func detail(_ id: String) -> TestMachineDetail? { machines.first { $0.id == id } }

    /// The newest check where that Mac said yes and this one said no.
    func wrongYes(_ id: String) -> TestMachineRow? {
        runs.filter { $0.machine == id && $0.compared == "wrong_yes" }.max { $0.at < $1.at }
    }

    /// How that Mac's newest trial ended, of the kind that setting up ends with.
    func trial(_ id: String) -> TestMachineRow? {
        runs.filter { $0.machine == id && $0.trial && !["panel", "phone"].contains($0.kind) }.max { $0.at < $1.at }
    }
}

// MARK: - the words

/// Every word of the tile, the page and the sheet that depends on what the
/// daemon said. A word this build does not know has a plain answer.
enum TestMachineWords {
    static func state(_ state: TestMachine.State) -> String {
        switch state {
        case .settingUp: return "Setting up"
        case .testing: return "Testing"
        case .free: return "Free"
        case .paused: return "Paused"
        case .offline: return "Offline"
        case .notReady: return "Not ready"
        case .unknown: return "Not known"
        }
    }

    /// Why a Mac takes no tests now. "" says nothing.
    static func whyNow(_ why: String) -> String {
        switch why {
        case "": return ""
        case "off": return "Switched off here, so it takes no tests."
        case "not_ready": return "Setting it up is not finished."
        case "unreachable": return "It does not answer. It may be off, asleep or on another network."
        case "untrusted": return "It does not look like the Mac you trusted, so nothing is sent there."
        case "battery": return "Its battery is under 25%. Tests go there again from 25%."
        case "would_sleep": return "Off its charger with the lid closed it would fall asleep. Plug it in, or open the lid."
        case "unplugged": return "It is off its charger and does not say how full its battery is."
        case "hot": return "It is too hot. Tests wait until it has cooled down."
        case "disk": return "Its disk is nearly full. Make some room there."
        case "asleep": return "It is asleep."
        case "signed_out": return "Nobody is signed in on its screen. Sign in there with the test login."
        case "busy": return "It is busy with other work."
        case "resting": return "The connection broke during a run, so it rests for a while."
        case "not_now": return "Not now: you chose when it gets tests."
        case "kind_off": return "The tests waiting now are of a kind you switched off for it."
        default: return "It takes no tests right now."
        }
    }

    /// Why a finished run stayed on this Mac. "" says nothing.
    static func whyHere(_ why: String) -> String {
        switch why {
        case "": return ""
        case "off": return "the other Mac was switched off here"
        case "not_ready": return "the other Mac was not ready"
        case "unreachable": return "the other Mac did not answer"
        case "untrusted": return "the other Mac was not the one you trusted"
        case "battery": return "the other Mac's battery was under 25%"
        case "would_sleep": return "the other Mac was off its charger with its lid closed"
        case "unplugged": return "the other Mac was off its charger with its battery not known"
        case "hot": return "the other Mac was too hot"
        case "disk": return "the other Mac had too little room"
        case "asleep": return "the other Mac was asleep"
        case "signed_out": return "nobody was signed in on the other Mac"
        case "busy": return "the other Mac was busy"
        case "resting": return "the other Mac was resting after a lost run"
        case "not_now": return "outside the times you chose"
        case "kind_off": return "you keep this kind here"
        case "secret_file": return "a file looked secret, so it did not leave"
        case "test_tools_changed": return "the test tools themselves had changed"
        case "spot_check": return "a check that both Macs still agree"
        case "lost": return "the connection to the other Mac broke"
        case "unclear": return "the other Mac gave no clear answer"
        default: return "it stayed on this Mac"
        }
    }

    static func kind(_ kind: String) -> String {
        switch kind {
        case "cards": return "Python tests"
        case "merges": return "Python tests before a merge"
        case "panel": return "Mac app tests"
        case "phone": return "iPhone tests"
        case "other": return "other work"
        default: return "a test run"
        }
    }

    static func capital(_ words: String) -> String {
        words.hasPrefix("iPhone") ? words : words.prefix(1).uppercased() + words.dropFirst()
    }

    /// What a run is for: its card, or else its kind.
    static func title(_ title: String, kind: String, trial: Bool) -> String {
        if trial { return "Trial run, \(Self.kind(kind))" }
        return title.isEmpty ? capital(Self.kind(kind)) : title
    }

    static func result(_ result: String) -> String {
        switch result {
        case "passed": return "passed"
        case "failed": return "failed"
        default: return "no result"
        }
    }

    /// The tag of a finished run: both Macs' verdict where both tested.
    static func outcome(_ row: TestMachineRow) -> (words: String, good: Bool?) {
        switch row.compared {
        case "matched": return ("matched", true)
        case "wrong_yes": return ("disagreed", false)
        case "only_there": return ("failed only there", nil)
        default:
            let words = result(row.result)
            return (words, words == "passed" ? true : (words == "failed" ? false : nil))
        }
    }

    static func heat(_ heat: TestMachineReading.Heat) -> String {
        switch heat {
        case .normal: return "running normally"
        case .warm: return "warm"
        case .hot: return "hot"
        case .critical: return "far too hot"
        }
    }

    static func when(_ when: String) -> String {
        switch when {
        case "busy": return "Only when this Mac is busy"
        case "night": return "Only at night, 22:00 to 7:00"
        default: return "Whenever it's free"
        }
    }

    /// Under a trial that has ended: what happens with this Mac from now on.
    static func ready(_ name: String, good: Bool, on: Bool, when: String) -> String {
        guard good else {
            return "\(name) is set up, but its last trial did not pass. Run it again before you rely on it."
        }
        guard on else {
            return "\(name) is ready, but switched off here, so it gets no tests. The switch is on its card."
        }
        let times: String
        switch when {
        case "busy": times = "only when this Mac is busy"
        case "night": times = "only at night, 22:00 to 7:00"
        default: times = "whenever it is free"
        }
        return "\(name) is ready. It gets test runs \(times), and you can change that on its card."
    }

    /// What waits in this Mac's line: "Waiting: Mac app tests (2), iPhone tests".
    static func waiting(_ kinds: [String]) -> String {
        var seen: [String] = []
        for kind in kinds where !seen.contains(kind) { seen.append(kind) }
        return "Waiting: " + seen.map { kind in
            let count = kinds.filter { $0 == kind }.count
            return Self.kind(kind) + (count > 1 ? " (\(count))" : "")
        }.joined(separator: ", ")
    }

    /// Why a run is on this Mac although the Mac `name` is free.
    static func stays(_ why: String, _ name: String, until: Double? = nil) -> String {
        switch why {
        case "not_tried": return "never tried on \(name). Press Try on its card."
        case "kind_off": return "switched off for \(name), on its card."
        case "not_now": return "you chose when \(name) gets tests, and it is not now."
        case "decides": return "a check before a merge always runs here too, because this Mac decides."
        case "resting": return "resting after a failed run" + (until.map { ", until \(time($0))" } ?? "") + "."
        case "review": return "reviews are tested here."
        case "no_suite": return "not a test run."
        case "no_folder": return "only a run from a card's own folder goes to \(name)."
        default: return "it stays on this Mac."
        }
    }

    /// On a Mac's card: how long it is left alone, and by which tests.
    static func rest(_ rest: TestMachine.Rest) -> String {
        (rest.kind.isEmpty ? "Resting after a failed run" : "\(capital(kind(rest.kind))): resting after a failed run")
            + ", until \(time(rest.until))."
    }

    /// Under a kind of tests on a Mac's card: how its last trial went, or that
    /// there was none.
    static func trials(_ kind: TestMachineDetail.Kind, _ name: String) -> String {
        guard let last = kind.last, last.at > 0 else {
            return kind.tried ? "" : "Never tried on \(name)"
        }
        let took = last.seconds.map { ", took \(minutes($0))" } ?? ""
        let passed = last.result == "passed"
        let off = passed && kind.tried && !kind.on ? ". Switch it on to send them there" : ""
        return "Last trial \(passed || last.result == "failed" ? "" : "gave ")"
            + "\(result(last.result)), \(time(last.at))\(took)\(off)"
    }

    static let whens = ["free", "busy", "night"]
    static let kinds = ["cards", "panel", "phone", "merges"]

    static func kindSetting(_ kind: String) -> String {
        switch kind {
        case "cards": return "Python tests"
        case "merges": return "Checks before a merge"
        case "panel": return "Mac app tests"
        default: return "iPhone tests"
        }
    }

    /// The trial that proves a kind; checks before a merge have none of their own.
    static func trialOf(_ kind: String) -> String? {
        ["cards": "host", "panel": "panel", "phone": "phone"][kind]
    }

    /// "3 GB", "0.4 GB": one decimal only where a whole number says too little.
    static func gigabytes(_ value: Double) -> String {
        value > 0 && value < 9.95 && value != value.rounded()
            ? String(format: "%.1f GB", value) : "\(Int(value.rounded())) GB"
    }

    /// The room on a testing Mac: what is free, what the tests take, and when
    /// leftovers were last cleared. Empty where nothing is known.
    static func room(_ reading: TestMachineReading) -> (free: String, tests: String) {
        var free = ""
        if let disk = reading.diskGb {
            free = "\(disk) GB free" + (reading.diskTotalGb.map { " of \(gigabytes($0))" } ?? "")
            if disk < TestMachineReading.diskLeast {
                free += ". No tests go there under \(TestMachineReading.diskLeast) GB"
            } else if reading.diskIsLow {
                free += ". That is little: under \(TestMachineReading.diskLeast) GB no tests go there"
            }
        }
        var tests = reading.testsGb.map { ["Dark Army's tests use \(gigabytes($0))"] } ?? []
        if let at = reading.clearedAt, at > 0 {
            tests.append("Leftovers last cleared \(time(at))"
                         + (reading.clearedGb.map { ", freed \(gigabytes($0))" } ?? ""))
        }
        return (free, tests.joined(separator: ". "))
    }

    static func percent(_ value: Int) -> String { "\(value) percent" }
    static func goOn(_ name: String) -> String { "Go on setting up \(name)" }
    static func tryKind(_ kind: String, _ name: String) -> String { "Try the \(kindSetting(kind)) on \(name)" }
    static func checkAgain(_ name: String, _ words: String) -> String { "Check \(name) again for the \(words)" }
    static func stopTrial(_ kind: String) -> String { "Stop the trial of the \(kindSetting(kind))" }

    static func minutes(_ seconds: Double) -> String {
        guard seconds.isFinite, seconds >= 0 else { return "" }
        let minutes = Int((seconds / 60).rounded())
        if minutes < 1 { return "under a minute" }
        if minutes < 60 { return "\(minutes) min" }
        let rest = minutes % 60
        return rest == 0 ? "\(minutes / 60) h" : "\(minutes / 60) h \(rest) min"
    }

    static func soFar(since: Double, now: Double) -> String {
        guard since > 0 else { return "" }
        let minutes = Int(max(0, now - since) / 60)
        return minutes < 1 ? "Just started" : "\(Self.minutes(Double(minutes) * 60)) so far"
    }

    /// "14:31", or with the day where it was not today.
    static func time(_ at: Double, now: Date = Date(), calendar: Calendar = .current) -> String {
        guard at > 0 else { return "" }
        let date = Date(timeIntervalSince1970: at)
        let clock = date.formatted(date: .omitted, time: .shortened)
        if calendar.isDate(date, inSameDayAs: now) { return clock }
        return date.formatted(.dateTime.day().month(.abbreviated)) + ", " + clock
    }

    static func last(_ last: TestMachine.Last?) -> String {
        guard let last, last.at > 0 else { return "No runs yet" }
        return "Last run \(result(last.result)), \(time(last.at))"
    }

    static func line(runs: Int, waiting: Int) -> String {
        let going = runs == 0 ? "No run going" : (runs == 1 ? "1 run going" : "\(runs) runs going")
        return waiting == 0 ? going : "\(going), \(waiting) waiting in line"
    }

    /// Under the ten marks.
    static func trust(_ trust: TestMachine.Trust) -> String {
        if trust.alone { return "Trusted. Its yes counts alone." }
        if trust.matching >= trust.needed {
            return "Both Macs still test every check, and this Mac decides."
        }
        return "Until then both Macs test each check, and this Mac decides."
    }
}

// MARK: - the calls

enum TestMachinesRead {
    case answer(TestMachinesAnswer)
    /// The daemon is older than this window.
    case tooOld
    case failed
}

/// What `test_machine_set` may change.
struct TestMachineChange {
    let wire: [String: Any]

    static func name(_ value: String) -> Self { Self(wire: ["name": value]) }
    static func address(_ value: String) -> Self { Self(wire: ["address": value]) }
    static func on(_ value: Bool) -> Self { Self(wire: ["on": value]) }
    static func runsAtOnce(_ value: Int) -> Self { Self(wire: ["runs_at_once": value]) }
    static func sideBySide(_ value: Int) -> Self { Self(wire: ["side_by_side": value]) }
    static func when(_ value: String) -> Self { Self(wire: ["when": value]) }
    /// Only the kinds named here change.
    static func kinds(_ value: [String: Bool]) -> Self { Self(wire: ["kinds": value]) }

    func and(_ other: Self) -> Self {
        Self(wire: wire.merging(other.wire) { _, new in new })
    }
}

/// One press of the page or the sheet, as the daemon's action.
enum TestMachineAction {
    case add(name: String, address: String)
    case look(String)
    case trust(String, fingerprint: String)
    case check(String)
    case prepare(String)
    /// `kind` is `host`, `panel` or `phone`.
    case trial(String, kind: String = "host")
    case stop(String)
    case set(String, TestMachineChange)
    case remove(String)

    var body: [String: Any] {
        switch self {
        case .add(let name, let address):
            return ["action": "test_machine_add", "name": name, "address": address]
        case .look(let id): return ["action": "test_machine_look", "id": id]
        case .trust(let id, let fingerprint):
            return ["action": "test_machine_trust", "id": id, "fingerprint": fingerprint]
        case .check(let id): return ["action": "test_machine_check", "id": id]
        case .prepare(let id): return ["action": "test_machine_prepare", "id": id]
        case .trial(let id, let kind):
            return ["action": "test_machine_trial", "id": id, "kind": kind]
        case .stop(let id): return ["action": "test_machine_stop", "id": id]
        case .set(let id, let change):
            return ["action": "test_machine_set", "id": id, "changes": change.wire]
        case .remove(let id): return ["action": "test_machine_remove", "id": id]
        }
    }
}

extension DaemonClient {
    func testMachines() async -> TestMachinesRead {
        var req = request("/api/test-machines")
        req.timeoutInterval = 10
        guard let (data, response) = try? await URLSession.shared.data(for: req) else {
            return .failed
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        noteAuthRefused(code)
        if code == 404 { return .tooOld }
        guard code == 200,
              let answer = try? JSONDecoder().decode(TestMachinesAnswer.self, from: data)
        else { return .failed }
        return .answer(answer)
    }

    /// The desk token's own path. `id` names the machine an add made.
    func testMachine(_ action: TestMachineAction) async -> (result: ActionResult, id: String) {
        let body = action.body
        var req = request("/api/action")
        req.httpMethod = "POST"
        // Looking at another Mac and checking it take their time.
        req.timeoutInterval = 120
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: body)
        guard let (data, response) = try? await URLSession.shared.data(for: req) else {
            PanelUsage.shared.requestFailed(kind: body["action"] as? String, code: 0)
            return (ActionResult(ok: false, detail: "Dark Army did not answer. Try again."), "")
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        noteAuthRefused(code)
        let result = Self.reportingResult(code: code, data: data)
        if code != 200 {
            PanelUsage.shared.requestFailed(kind: body["action"] as? String, code: code,
                                            refusal: result.refusalCode)
        }
        let id = (try? JSONSerialization.jsonObject(with: data))
            .flatMap { $0 as? [String: Any] }?["id"] as? String ?? ""
        return (result, id)
    }
}
