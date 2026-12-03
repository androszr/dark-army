import Combine
import Foundation

/// Arm-then-confirm. Separate slots so Start cannot re-aim Delete.
///
/// Setting one slot does not write into another. `arm` clears the rest first
/// so only one verb is waiting; `confirm` is true only when that slot is
/// already armed. Navigating away calls `disarm()`.
@MainActor
final class Arm: ObservableObject {
    /// 30 seconds: long enough to actually read the armed copy — "Really
    /// close the terminal?" plus its warning line — without the arm quietly
    /// lapsing mid-read (8s was shorter than the reading). The expiry itself
    /// stays: a destructive verb armed on a phone in hand must not sit live
    /// indefinitely, and `onDisappear` still disarms on navigation.
    static let timeoutSeconds: TimeInterval = 30

    enum Slot: Equatable {
        case start
        case startHere
        case refine
        case stop
        case deleteCard
        case deleteAgent
        case close
        case permission
        case done
        case lowPriority
        case clearDone
        /// Mark checked / Mark reviewed on the card screen. Their own slots
        /// so Start cannot re-aim an acknowledgement, and vice versa.
        case manualClear
        /// Passed / Failed on a check file — its own slot, so a Mark
        /// checked arm can never confirm an outcome.
        case manualOutcome
        case review
        /// MERGE and Fix on a Done card (`CardMerge`). Their own slots, so
        /// an arm for one can never confirm the other or any verb above.
        case merge
        case mergeFix
        /// Review & merge on a Done card: it ends in a merge onto main, so it
        /// is armed then confirmed, in its own slot.
        case reviewMerge
        /// End on the Comm tab: closes Mission Control's terminal.
        case missionEnd
        /// The Prep row's batch Refine on the Board tab. Its own slot, so a
        /// Refine armed on a card screen can never confirm a batch, nor the
        /// reverse; armed on the joined id list, so a tick changed between
        /// the two presses re-arms rather than fires.
        case refineBatch
        /// The Backlog row's batch Start on the Board tab. Its own slot, so a
        /// Start armed on a card screen can never confirm a batch, nor the
        /// reverse; armed on the joined id list, so a tick changed between
        /// the two presses re-arms rather than fires.
        case startBatch
        /// Rebuild & restart, on the Menu screen and on an agent's screen. Its
        /// own slot, so nothing else armed can confirm a Mac restart.
        case rebuild
        /// Continue on a Review run: the second deliberate press. Its own
        /// slot, armed on the run id.
        case reviewContinue
        /// End on a Review run: closes that run's terminal.
        case reviewEnd
        /// The Worktrees screen's batch MERGE. Its own slot, so a MERGE armed
        /// on a card screen can never confirm a batch, nor the reverse; armed
        /// on the joined ordered id list, so a tick changed between the two
        /// presses re-arms rather than fires.
        case mergeBatch
        /// DELETE on a Worktrees row: removes one leftover folder. Its own
        /// slot, armed on the row's id, so nothing else armed on the screen
        /// can confirm it and a MERGE tick can never fire it.
        case worktreeRemove
        /// The Done page's Review & merge all. Its own slot, so a Review &
        /// merge armed on one card can never confirm the batch, nor the
        /// reverse; armed on the joined id list, so a card offered or
        /// withdrawn between the two presses re-arms rather than fires.
        case reviewMergeAll
        /// Hide from the list on the project screen: takes a project off the
        /// board's list. Its own slot, armed on the project's root, so
        /// nothing else armed can confirm it.
        case projectHide
        /// + Terminal on the Terminals screen: starts an assistant with no
        /// card behind it. Its own slot, armed on the folder and assistant.
        case spawnTerminal
        /// Wrap up on an agent: closes the terminal and finishes its card.
        /// Its own slot, armed on the session, so Close terminal armed beside
        /// it can never confirm it.
        case wrapUp
        /// Accept outcome and Ask for revision on the card screen. Each its
        /// own slot, armed on the card id, so one can never confirm the other.
        case acceptOutcome
        case requestRevision
    }

    @Published private(set) var start: String?
    @Published private(set) var startHere: String?
    @Published private(set) var refine: String?
    @Published private(set) var stop: String?
    @Published private(set) var deleteCard: String?
    @Published private(set) var deleteAgent: String?
    @Published private(set) var close: String?
    @Published private(set) var permission: String?
    @Published private(set) var done: String?
    @Published private(set) var lowPriority: String?
    @Published private(set) var clearDone: String?
    @Published private(set) var manualClear: String?
    @Published private(set) var manualOutcome: String?
    @Published private(set) var review: String?
    @Published private(set) var merge: String?
    @Published private(set) var mergeFix: String?
    @Published private(set) var reviewMerge: String?
    @Published private(set) var missionEnd: String?
    @Published private(set) var refineBatch: String?
    @Published private(set) var startBatch: String?
    @Published private(set) var rebuild: String?
    @Published private(set) var reviewContinue: String?
    @Published private(set) var reviewEnd: String?
    @Published private(set) var mergeBatch: String?
    @Published private(set) var worktreeRemove: String?
    @Published private(set) var reviewMergeAll: String?
    @Published private(set) var projectHide: String?
    @Published private(set) var spawnTerminal: String?
    @Published private(set) var wrapUp: String?
    @Published private(set) var acceptOutcome: String?
    @Published private(set) var requestRevision: String?

    /// Card detail hangs plan-gate pending flags here so a timeout cannot
    /// leave `skip_plan_gate` armed for the next Menu tap.
    var onDisarm: (() -> Void)?

    private var timeoutTask: Task<Void, Never>?

    func arm(_ slot: Slot, id: String = "") {
        Haptics.light()
        timeoutTask?.cancel()
        start = nil
        startHere = nil
        refine = nil
        stop = nil
        deleteCard = nil
        deleteAgent = nil
        close = nil
        permission = nil
        done = nil
        lowPriority = nil
        clearDone = nil
        manualClear = nil
        manualOutcome = nil
        review = nil
        merge = nil
        mergeFix = nil
        reviewMerge = nil
        missionEnd = nil
        refineBatch = nil
        startBatch = nil
        rebuild = nil
        reviewContinue = nil
        reviewEnd = nil
        mergeBatch = nil
        worktreeRemove = nil
        reviewMergeAll = nil
        projectHide = nil
        spawnTerminal = nil
        wrapUp = nil
        acceptOutcome = nil
        requestRevision = nil
        switch slot {
        case .start: start = id
        case .startHere: startHere = id
        case .refine: refine = id
        case .stop: stop = id
        case .deleteCard: deleteCard = id
        case .deleteAgent: deleteAgent = id
        case .close: close = id
        case .permission: permission = id
        case .done: done = id
        case .lowPriority: lowPriority = id
        case .clearDone: clearDone = id
        case .manualClear: manualClear = id
        case .manualOutcome: manualOutcome = id
        case .review: review = id
        case .merge: merge = id
        case .mergeFix: mergeFix = id
        case .reviewMerge: reviewMerge = id
        case .missionEnd: missionEnd = id
        case .refineBatch: refineBatch = id
        case .startBatch: startBatch = id
        case .rebuild: rebuild = id
        case .reviewContinue: reviewContinue = id
        case .reviewEnd: reviewEnd = id
        case .mergeBatch: mergeBatch = id
        case .worktreeRemove: worktreeRemove = id
        case .reviewMergeAll: reviewMergeAll = id
        case .projectHide: projectHide = id
        case .spawnTerminal: spawnTerminal = id
        case .wrapUp: wrapUp = id
        case .acceptOutcome: acceptOutcome = id
        case .requestRevision: requestRevision = id
        }
        timeoutTask = Task { [weak self] in
            let nanos = UInt64(Self.timeoutSeconds * 1_000_000_000)
            try? await Task.sleep(nanoseconds: nanos)
            if Task.isCancelled { return }
            self?.disarm()
        }
    }

    /// True only when this slot is already armed **for this id**. Disarms on
    /// success so a third press does not fire again.
    ///
    /// The id is the half that was missing. One `Arm` is drawn across a
    /// *list* — the outbox's waiting cards — and a slot armed on one row
    /// used to confirm the very first press on another: the second row's
    /// button still read `REMOVE`, and that single tap destroyed a card
    /// holding the person's own words, with no undo. A caller with no id in
    /// hand (a detail screen owns one subject and disarms on navigation)
    /// passes nothing and behaves exactly as before.
    func confirm(_ slot: Slot, id: String = "") -> Bool {
        let armed: String?
        switch slot {
        case .start: armed = start
        case .startHere: armed = startHere
        case .refine: armed = refine
        case .stop: armed = stop
        case .deleteCard: armed = deleteCard
        case .deleteAgent: armed = deleteAgent
        case .close: armed = close
        case .permission: armed = permission
        case .done: armed = done
        case .lowPriority: armed = lowPriority
        case .clearDone: armed = clearDone
        case .manualClear: armed = manualClear
        case .manualOutcome: armed = manualOutcome
        case .review: armed = review
        case .merge: armed = merge
        case .mergeFix: armed = mergeFix
        case .reviewMerge: armed = reviewMerge
        case .missionEnd: armed = missionEnd
        case .refineBatch: armed = refineBatch
        case .startBatch: armed = startBatch
        case .rebuild: armed = rebuild
        case .reviewContinue: armed = reviewContinue
        case .reviewEnd: armed = reviewEnd
        case .mergeBatch: armed = mergeBatch
        case .worktreeRemove: armed = worktreeRemove
        case .reviewMergeAll: armed = reviewMergeAll
        case .projectHide: armed = projectHide
        case .spawnTerminal: armed = spawnTerminal
        case .wrapUp: armed = wrapUp
        case .acceptOutcome: armed = acceptOutcome
        case .requestRevision: armed = requestRevision
        }
        guard let armedId = armed, id.isEmpty || armedId == id else {
            return false
        }
        disarm()
        Haptics.medium()
        return true
    }

    func disarm() {
        timeoutTask?.cancel()
        timeoutTask = nil
        start = nil
        startHere = nil
        refine = nil
        stop = nil
        deleteCard = nil
        deleteAgent = nil
        close = nil
        permission = nil
        done = nil
        lowPriority = nil
        clearDone = nil
        manualClear = nil
        manualOutcome = nil
        review = nil
        merge = nil
        mergeFix = nil
        reviewMerge = nil
        missionEnd = nil
        refineBatch = nil
        startBatch = nil
        rebuild = nil
        reviewContinue = nil
        reviewEnd = nil
        mergeBatch = nil
        worktreeRemove = nil
        reviewMergeAll = nil
        projectHide = nil
        spawnTerminal = nil
        wrapUp = nil
        acceptOutcome = nil
        requestRevision = nil
        onDisarm?()
    }
}
