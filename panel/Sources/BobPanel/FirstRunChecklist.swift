import SwiftUI

/// The two steps a newcomer sees where the panel first opens — **Add a
/// project folder → Start an assistant** — and every decision
/// about them, kept pure so the table in `FirstRunChecklistTests` is the
/// whole contract.
///
/// Three rules hold it together:
///
/// - **One root at a time, and only evidence for that root.** Step 1 is the
///   folder being in the enrolment ledger; step 2 is an admitted main
///   session inside it (`ChecklistRootFacts`, published per root). A tick
///   is never a button press and never inferred from a different folder, a
///   parent or a sibling.
/// - **Decided once per opening.** On the first authoritative snapshot after
///   the panel appears, the checklist is shown, skipped, or left to the
///   ordinary UI. A session that arrives *after* it appeared completes it in
///   place — both ticks and "Setup complete" until the next opening —
///   rather than making it vanish under the reader.
/// - **Remembered, without authority.** Completion is one panel-local flag
///   (`PanelPlacement.checklistCompleted`). Un-enrolling still stops
///   observation the same instant whatever the flag says.
enum FirstRunChecklist {

    // MARK: - Steps

    /// The states a step can be in, spelled as the reader hears them.
    /// The raw value is the accessibility word; colour is never alone.
    enum StepState: String, Equatable {
        case done = "Done"
        case current = "Current step"
        case next = "Next"
    }

    struct Step: Equatable, Identifiable {
        let id: Int
        let title: String
        let state: StepState

        /// "Done: Add a project folder" — what VoiceOver reads for the row.
        var accessibleLabel: String { "\(state.rawValue): \(title)" }
    }

    static let titles = ["Add a project folder", "Start an assistant"]

    struct Progress: Equatable {
        let steps: [Step]
        /// The root the steps were computed for; nil when nothing is enrolled.
        let root: String?

        var complete: Bool {
            !steps.isEmpty && steps.allSatisfy { $0.state == .done }
        }

        var current: Step? { steps.first { $0.state == .current } }
    }

    /// Which enrolled root the checklist follows: the one it followed before
    /// while it is still enrolled, otherwise the first by canonical sort —
    /// deterministic, so two openings pick the same folder.
    static func selectRoot(previous: String?, enrolled: [String]) -> String? {
        if let previous, enrolled.contains(previous) { return previous }
        return enrolled.sorted().first
    }

    /// The folders the checklist may follow and the picker may offer: every
    /// enrolled folder except the ones the daemon marked as Dark Army's own
    /// checkout (`own_checkout`), which `enroll_self()` enrolled on a
    /// source build and the person never chose. Sorted by root, like the
    /// picker. With the checkout alone enrolled this is empty, so step 1
    /// stays current until a folder of the person's own is enrolled.
    static func candidates(enrollment: Enrollment) -> [EnrolledProject] {
        let own = enrollment.checklist?.ownCheckoutRoots ?? []
        return enrollment.enrolled
            .filter { !own.contains($0.root) }
            .sorted { $0.root < $1.root }
    }

    /// Each step's own truth for `root`, then the first not-done step is
    /// **current** and every later not-done one is **next**.
    static func progress(root: String?, enrollment: Enrollment) -> Progress {
        let enrolled = root.map { r in enrollment.enrolled.contains { $0.root == r } } ?? false
        let facts = root.flatMap { enrollment.checklist?.facts(for: $0) }
        let observed = [
            enrolled,
            enrolled && (facts?.sessionObserved ?? false),
        ]
        var seenCurrent = false
        let steps = titles.enumerated().map { index, title -> Step in
            if observed[index] { return Step(id: index, title: title, state: .done) }
            if seenCurrent { return Step(id: index, title: title, state: .next) }
            seenCurrent = true
            return Step(id: index, title: title, state: .current)
        }
        return Progress(steps: steps, root: root)
    }

    // MARK: - The welcome's five steps

    /// What the welcome draws: the hooks, the two completion steps, the first
    /// card and, optionally, a paired iPhone. Completion stays `progress`'s
    /// (a folder and a session); these rows only show the way. Ids 0 and 1
    /// are `progress`'s own steps; the list is drawn in this order.
    static func welcomeSteps(progress: Progress, hooks: String,
                             hasCard: Bool, paired: Bool) -> [Step] {
        let done = [
            hooks == "changed" || hooks == "unchanged",
            progress.steps.first { $0.id == 0 }?.state == .done,
            progress.steps.first { $0.id == 1 }?.state == .done,
            hasCard,
            paired,
        ]
        let ids = [2, 0, 1, 3, 4]
        let names = ["Connected to Claude Code", titles[0], titles[1],
                     "Write your first card", "Pair an iPhone (optional)"]
        var seenCurrent = false
        return names.indices.map { index -> Step in
            let id = ids[index]
            if done[index] { return Step(id: id, title: names[index], state: .done) }
            if seenCurrent || id == 4 { return Step(id: id, title: names[index], state: .next) }
            seenCurrent = true
            return Step(id: id, title: names[index], state: .current)
        }
    }

    /// "Step 2 of 5", counted over the rows the welcome draws.
    static func welcomeCounter(_ steps: [Step]) -> String {
        guard let index = steps.firstIndex(where: { $0.state == .current }) else { return "" }
        return "Step \(index + 1) of \(steps.count)"
    }

    // MARK: - The opening

    /// What the first authoritative snapshot of an opening decides.
    enum Decision: Equatable {
        /// No checklist facts on the wire (an older daemon, or no enrolment
        /// section at all): the ordinary enrolment/quiet UI, untouched.
        case unsupported
        /// Setup was completed on an earlier opening: ordinary content.
        case alreadyDone
        /// A main session is already running in a folder of the person's own:
        /// this install is
        /// plainly monitoring, so the tutorial is skipped and completion
        /// recorded — with no invented ticks drawn.
        case skipAndComplete
        /// Draw the checklist.
        case show
    }

    static func decide(enrollment: Enrollment, completed: Bool) -> Decision {
        guard enrollment.available, let checklist = enrollment.checklist,
              checklist.available else { return .unsupported }
        if completed { return .alreadyDone }
        let own = checklist.ownCheckoutRoots
        if checklist.roots.contains(where: {
            $0.sessionObserved && !own.contains($0.root)
        }) { return .skipAndComplete }
        return .show
    }

    /// Where the checklist stands on the screen right now.
    enum Placement: Equatable {
        case none
        case checklist
        case completed
    }

    /// The per-opening state machine, advanced by every snapshot.
    ///
    /// An opening ends when the panel is **put away** (`FocusRouter.hidden`),
    /// never when it is merely covered: the newcomer's own flow is checklist
    /// showing → go to a terminal (panel covered) → start a
    /// session → come back, and a re-decision at that point would find the
    /// session and *skip* the tutorial instead of ticking it. The same rule
    /// holds across a real put-away: a checklist that has appeared is
    /// **sticky** (`resumeChecklist`), so the next opening resumes it and a
    /// session seen meanwhile completes it — `.completed`, never
    /// `.skipAndComplete`. Only a completed or never-shown checklist lets
    /// `decide` run.
    struct Opening: Equatable {
        var decided = false
        var placement: Placement = .none
        var selectedRoot: String?
        /// The checklist was showing, unfinished, when the last opening
        /// ended. Carried across `reset()`; spent by the next decision.
        var resumeChecklist = false

        /// The opening is over: decide afresh on the next snapshot, keeping
        /// only whether an unfinished checklist was on screen — and, when it
        /// was, which folder it followed, so a resumed checklist does not
        /// silently re-pick the first root of several. `selectRoot` still
        /// drops a root that has left the ledger meanwhile.
        mutating func reset() {
            let sticky = placement == .checklist || resumeChecklist
            let followed = sticky ? selectedRoot : nil
            self = Opening()
            resumeChecklist = sticky
            selectedRoot = followed
        }

        /// Whether a snapshot is one this opening may decide on: a real
        /// frame (`generatedAt` stamped) whose enrolment section the daemon
        /// stated.
        static func authoritative(_ snapshot: Snapshot) -> Bool {
            snapshot.generatedAt > 0 && snapshot.enrollment.available
        }

        /// Feed one snapshot. Returns `true` when completion should be
        /// **persisted** — the skip on an already-monitoring install, or both
        /// steps observed for the followed root. The followed
        /// root is chosen among `candidates`, never Dark Army's own checkout.
        @discardableResult
        mutating func advance(snapshot: Snapshot, completed: Bool) -> Bool {
            guard Opening.authoritative(snapshot) else { return false }
            let enrollment = snapshot.enrollment
            var persist = false
            if !decided {
                decided = true
                let sticky = resumeChecklist
                resumeChecklist = false
                if sticky, !completed, enrollment.checklist != nil {
                    // Shown before and not finished: resume rather than
                    // re-decide, so a session that arrived meanwhile ticks
                    // step 3 below instead of skipping the tutorial.
                    placement = .checklist
                } else {
                    switch FirstRunChecklist.decide(enrollment: enrollment,
                                                    completed: completed) {
                    case .show:
                        placement = .checklist
                    case .skipAndComplete:
                        placement = .none
                        persist = true
                    case .unsupported, .alreadyDone:
                        placement = .none
                    }
                }
            }
            guard placement == .checklist else { return persist }
            selectedRoot = FirstRunChecklist.selectRoot(
                previous: selectedRoot,
                enrolled: FirstRunChecklist.candidates(enrollment: enrollment).map(\.root))
            let progress = FirstRunChecklist.progress(root: selectedRoot,
                                                      enrollment: enrollment)
            if progress.complete {
                placement = .completed
                persist = true
            }
            return persist
        }

        /// The reader picked another folder: the ticks are recomputed from
        /// that root alone on the next snapshot. Ignored once complete.
        mutating func choose(root: String) {
            guard placement == .checklist else { return }
            selectedRoot = root
        }
    }

    // MARK: - Where it is drawn

    /// B5: while no folder of the person's own is enrolled — step 1 still
    /// current, `candidates` empty — the checklist is drawn centred in the
    /// wide pane, in the board's place, rather than above the rail's tab.
    /// The board's `+ New card` empty state is held back meanwhile: there
    /// is nowhere it could file a card. Once a folder is enrolled the
    /// checklist goes back to the rail for step 2.
    static func centred(placement: Placement, enrollment: Enrollment) -> Bool {
        placement == .checklist && candidates(enrollment: enrollment).isEmpty
    }

    /// The centred checklist's widest.
    static let centredWidth: CGFloat = 520

    /// "Step 1 of 2" — the current step's place, counted over the steps
    /// there are; empty once every step is done.
    static func stepCounter(_ progress: Progress) -> String {
        guard let current = progress.current else { return "" }
        return "Step \(current.id + 1) of \(progress.steps.count)"
    }

    // MARK: - Words

    /// What to do next, under the current step. Step 2 names the folder;
    /// step 1 explains the private key, because enrolling writes one.
    static func instruction(for step: Step, folderLabel: String) -> String {
        switch step.id {
        case 2:
            return "Dark Army adds its own lines to Claude Code's settings when "
                + "it starts, so it can see what your assistants do."
        case 3:
            return "Write a card on the board for \(folderLabel), then press Start to "
                + "hand it to an agent."
        case 4:
            return "Pair an iPhone in Settings, Devices, to answer from your "
                + "pocket. The iPhone app is not on the App Store: you build "
                + "it with Xcode from Dark Army's source code."
        case 0:
            return "Dark Army watches only the folders you add. Adding one puts "
                + "a private key file inside it; everything else stays quiet."
        default:
            return "Claude Code must be installed and signed in once: run the "
                + "command claude in Terminal. Then press New terminal, or start "
                + "Claude Code, Codex or Grok in a terminal inside "
                + "\(folderLabel). It appears here as soon as it starts; you do "
                + "not have to send a prompt."
        }
    }

    static let heading = "Set up Dark Army"
    static let completeHeading = "Setup complete"
    static let completeLine = "Dark Army is watching your first session. "
        + "Next: write your first card on the board — refine it in Prep, then "
        + "press Start in Backlog to hand it to an agent. "
        + "Next time the panel opens as usual."
    /// The button under "Setup complete": opens a blank card, filed under
    /// the folder that was just set up where the board can file there.
    static let firstCardAction = "Write your first card"

    /// What the first card's composer is pre-filled with: the project and
    /// root the board itself offers for the followed folder, or nothing.
    struct FirstCardFiling: Equatable {
        let project: String
        let root: String
    }

    /// The followed root pre-fills the composer **only** when the board
    /// offers it (`board.projects`, the enrolled folders with a live session —
    /// the composer's own picker list, and the only roots `board_create`
    /// accepts), under the board's name for it. Otherwise the composer opens
    /// blank, so the person picks from what the board can actually file
    /// under rather than meeting a refusal on save.
    static func firstCardFiling(selectedRoot: String?,
                                boardProjects: [BoardProject]) -> FirstCardFiling {
        guard let root = selectedRoot, !root.isEmpty,
              let offered = boardProjects.first(where: { $0.root == root }) else {
            return FirstCardFiling(project: "", root: "")
        }
        return FirstCardFiling(project: offered.name, root: offered.root)
    }

    // MARK: - The launch line

    /// "This launch: Claude Code connection in place; start at login turned on."
    /// One clause per installer, from its actual result. A failure
    /// is named first and carries its detail; a pending result reads as
    /// checking; nothing here ever calls an attempt a success.
    static func launchLine(_ report: DaemonClient.LaunchReport) -> String {
        let clauses = [
            clause("Claude Code connection", report.hooks,
                   changed: "set up", unchanged: "in place"),
            clause("start at login", report.loginItem,
                   changed: "turned on", unchanged: "unchanged"),
        ]
        let lead = report.anyFailed ? "This launch had a problem: " : "This launch: "
        return lead + clauses.joined(separator: "; ") + "."
    }

    private static func clause(_ label: String, _ outcome: DaemonClient.LaunchOutcome,
                               changed: String, unchanged: String) -> String {
        let said = outcome.detail.trimmingCharacters(in: .whitespacesAndNewlines)
        switch outcome.status {
        // A change that waits for the next login (a login item written but
        // deliberately not loaded mid-launch) says so in the daemon's words
        // rather than claiming "enabled".
        case "changed" where said.hasPrefix("login item ") && said.contains("next login"):
            return said
        case "changed": return "\(label) \(changed)"
        case "unchanged": return "\(label) \(unchanged)"
        case "skipped": return "\(label) skipped"
        case "pending": return "\(label) checking…"
        case "failed":
            let detail = outcome.detail.trimmingCharacters(in: .whitespacesAndNewlines)
            return detail.isEmpty ? "\(label) failed" : "\(label) failed — \(detail)"
        default: return "\(label) unknown"
        }
    }

    // MARK: - Notifications

    /// Only an explicit **denied** draws the warning. `unknown`,
    /// `not_determined`, `unavailable` and `error` say nothing: the first
    /// three are not a decision and the last is not the person's.
    static func notificationsDenied(_ status: String) -> Bool {
        status == "denied"
    }

    static let deniedLine = "Notifications are off for Dark Army"
    static let deniedAction = "Notification Settings…"
}

// MARK: - The view

/// The checklist as the rail draws it, above the tab's own content. Every
/// word comes from `FirstRunChecklist`; this file arranges them.
struct FirstRunChecklistView: View {
    let progress: FirstRunChecklist.Progress
    let completed: Bool
    /// The folders the checklist may follow (`FirstRunChecklist.candidates`:
    /// enrolled, minus Dark Army's own checkout), for the picker drawn only
    /// when there are two or more.
    let folders: [EnrolledProject]
    let selectedRoot: String?
    let launchLine: String
    let notificationsDenied: Bool
    /// Enrolling is in flight (the chooser was answered, the daemon has not).
    let enrolling: Bool
    /// The daemon's own refusal from the last Enrol press, or empty.
    let enrolError: String
    let onChooseRoot: (String) -> Void
    let onEnrol: () -> Void
    let onNotificationSettings: () -> Void
    /// "Write your first card", under "Setup complete".
    var onFirstCard: () -> Void = {}
    /// The Start step's button, with the followed folder chosen; nil where no
    /// terminal can be opened.
    var onNewTerminal: (() -> Void)? = nil
    /// What the last enrolment said beyond "done", or empty.
    var enrolNote = ""
    /// The launch's hook install, the first card and a paired phone, for the
    /// welcome's three extra rows.
    var hooks = ""
    var hasCard = false
    var paired = false
    /// Drawn centred in the wide pane (B5, `FirstRunChecklist.centred`):
    /// steps at the `body` role, a `Step n of N` line, no rule under it.
    var centred = false

    /// The steps' type: `body` centred, the rail's `meta` otherwise.
    private var stepFont: Theme.Role { centred ? Theme.Text.body : Theme.Text.meta }

    private var folderLabel: String {
        folders.first { $0.root == selectedRoot }?.label
            ?? selectedRoot.map { ($0 as NSString).lastPathComponent }
            ?? "your project"
    }

    var body: some View {
        if centred {
            content
                .padding(.horizontal, 24)
        } else {
            content
                .padding(.horizontal, 12)
                .padding(.vertical, 10)
                .background(Theme.bg)
            Divider()
        }
    }

    private var content: some View {
        VStack(alignment: .leading, spacing: centred ? 12 : 8) {
            // The mask stands here now that no top bar wears it.
            if centred, !completed {
                BrandMark(size: 40)
            }
            Text(completed ? FirstRunChecklist.completeHeading : FirstRunChecklist.heading)
                .font(centred ? Theme.Text.heading.prose(.semibold)
                              : Theme.mono(12, weight: .semibold))
                .foregroundStyle(Theme.phosphorBright)
                .accessibilityAddTraits(.isHeader)
            if centred, !completed {
                let counter = FirstRunChecklist.welcomeCounter(welcome)
                if !counter.isEmpty {
                    Text(counter)
                        .font(Theme.Text.meta.mono())
                        .foregroundStyle(Theme.muted)
                }
            }
            if folders.count > 1, !completed {
                Picker("Folder being set up", selection: Binding(
                    get: { selectedRoot ?? "" },
                    set: { onChooseRoot($0) })) {
                    ForEach(folders.sorted { $0.root < $1.root }) { folder in
                        Text(folder.label).tag(folder.root)
                    }
                }
                .pickerStyle(.menu)
                .font(stepFont.mono())
            }
            ForEach(Array(welcome.enumerated()), id: \.element.id) { index, step in
                stepRow(step, number: index + 1)
            }
            if !enrolNote.isEmpty {
                Text(enrolNote)
                    .font(.caption).foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if hooks == "failed" {
                Button("Open the log") { Panel.send(action: "open_log") }
                    .font(.caption)
                    .clickable()
            }
            if completed {
                Text(FirstRunChecklist.completeLine)
                    .font(.caption).foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
                Button(FirstRunChecklist.firstCardAction, action: onFirstCard)
                    .font(.caption)
                    .clickable()
            }
            Text(launchLine)
                .font(.caption2).foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityLabel(launchLine)
            if notificationsDenied {
                HStack(spacing: 8) {
                    Image(systemName: "bell.slash")
                        .font(.system(size: 10))
                        .accessibilityHidden(true)
                    Text(FirstRunChecklist.deniedLine)
                        .font(.caption2)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 0)
                    Button(FirstRunChecklist.deniedAction, action: onNotificationSettings)
                        .font(.caption2)
                        .clickable()
                }
                .foregroundStyle(Theme.amber)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var welcome: [FirstRunChecklist.Step] {
        FirstRunChecklist.welcomeSteps(progress: progress, hooks: hooks,
                                       hasCard: hasCard, paired: paired)
    }

    @ViewBuilder
    private func stepRow(_ step: FirstRunChecklist.Step, number: Int) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(marker(step.state))
                    .font(stepFont.mono(.bold))
                    .foregroundStyle(tint(step.state))
                    .frame(width: 14, alignment: .leading)
                    .accessibilityHidden(true)
                Text("\(number). \(step.title)")
                    .font(stepFont.mono(step.state == .current ? .semibold : .regular))
                    .foregroundStyle(step.state == .next
                                     ? Theme.muted : Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 4)
                Text(step.state.rawValue)
                    .font(.caption2)
                    .foregroundStyle(tint(step.state))
                    .accessibilityHidden(true)
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(step.accessibleLabel)
            // Enrolling stays on offer while an earlier row is unfinished.
            if step.state == .current || (step.id == 0 && step.state != .done) {
                Text(FirstRunChecklist.instruction(for: step, folderLabel: folderLabel))
                    .font(centred ? Theme.Text.body.prose() : .caption)
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.leading, 20)
                if step.id == 0 {
                    HStack(spacing: 8) {
                        // The step's one verb, `.primary` (B5).
                        Button(enrolling ? "Adding…" : "Add a folder…", action: onEnrol)
                            .buttonStyle(AlarmOutline(variant: .primary,
                                                      size: stepFont.size))
                            .disabled(enrolling)
                            .clickable(!enrolling)
                            .reportsKeyboardFocus()
                    }
                    .padding(.leading, 20)
                    if !enrolError.isEmpty {
                        Text(enrolError)
                            .font(.caption2).foregroundStyle(Theme.attention)
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(.leading, 20)
                    }
                }
                if step.id == 1, step.state == .current, progress.root != nil,
                   let onNewTerminal {
                    Button("New terminal…", action: onNewTerminal)
                        .buttonStyle(AlarmOutline(variant: .primary,
                                                  size: stepFont.size))
                        .clickable()
                        .reportsKeyboardFocus()
                        .padding(.leading, 20)
                }
            }
        }
    }

    private func marker(_ state: FirstRunChecklist.StepState) -> String {
        switch state {
        case .done: return "✓"
        case .current: return "›"
        case .next: return "·"
        }
    }

    private func tint(_ state: FirstRunChecklist.StepState) -> Color {
        switch state {
        case .done: return Theme.phosphor
        case .current: return Theme.amber
        case .next: return Theme.muted
        }
    }
}
