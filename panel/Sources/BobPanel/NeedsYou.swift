import Foundation

/// **The coral count's one source.** The only caller of `Inbox.items`; every
/// number in the window that says "need you" comes from here, so the toolbar
/// label, the sidebar rows and the Dashboard cannot disagree. Foundation only.
struct NeedsYou {
    /// Every entry, in the inbox's rank order, one per subject.
    let items: [InboxItem]
    /// The daemon's own count, the number the menu bar and the Dock show too
    /// (`docs/session-state-contract.md`, *The need-you number*).
    var section = NeedsYouSection()

    /// The daemon's number; the list's length on an older daemon. The two
    /// differ only until the frame after an answer or a dismissal.
    var count: Int { section.available ? section.count : items.count }

    /// Entries under one project name, as the sidebar's row says them.
    func count(project: String) -> Int {
        projects.reduce(0) { $0 + ($1 == project ? 1 : 0) }
    }

    /// One project name for each entry counted.
    var projects: [String] {
        guard section.available else { return items.map(\.project) }
        return section.projects.flatMap {
            Array(repeating: $0.name, count: max(0, min($0.count, 999)))
        }
    }

    /// The live rows the rule lets in, a staff row under no project: it is
    /// not work on Dark Army's own checkout. No dwell: that belongs to a
    /// table.
    static func rows(agents: Agents, notified: [Notification],
                     prompts: [PermissionPrompt], answered: Set<String>,
                     mission: MissionSection) -> [SectionRow] {
        let carded = Set(notified.map(\.sessionId))
        let prompted = Set(prompts.filter { !answered.contains($0.requestId) }
            .map(\.sessionId))
        let tabs = mission.tabs.map(\.sessionId)
        return Category.live.flatMap { category in
            category.rows(agents).compactMap { agent in
                let id = agent.sessionId
                let staff = CommRules.isMissionRow(
                    sessionId: id, originBy: agent.originBy,
                    missionSessionId: mission.sessionId, tabSessionIds: tabs)
                guard !id.isEmpty,
                      Inbox.admits(waiting: category == .waiting,
                                   notified: carded.contains(id),
                                   prompted: prompted.contains(id),
                                   asked: agent.asked, staff: staff)
                else { return nil }
                var row = agent
                if staff { row.project = "" }
                return SectionRow(agent: row, category: category)
            }
        }
    }

    /// Whether a card entry opens the card even while its agent is live: what
    /// it asks about, a parked question, a review's STOP or a finished card's
    /// stopped merge or an unsent answer, is on the card.
    static func opensCard(_ item: InboxItem, _ card: BoardCard) -> Bool {
        item.wire == .decision
            || (item.wire == .endedWork
                && (card.reviewVerdict == "stop" || card.column == "done"
                    || card.answerUnsent))
    }

    /// The entry after `id` in rank order, wrapping; the first when `id` is
    /// nil or no longer listed. ⌘J walks this.
    func next(after id: String?) -> InboxItem? {
        guard let id, let index = items.firstIndex(where: { $0.id == id }) else {
            return items.first
        }
        return items[(index + 1) % items.count]
    }

    static func build(rows: [SectionRow],
                      prompts: [PermissionPrompt],
                      cards: [BoardCard],
                      answered: Set<String> = [],
                      now: Double = 0,
                      acks: [InboxAckRecord] = [],
                      fleet: Agents = Agents(),
                      review: ReviewSection = ReviewSection(),
                      trips: [MergeTrip] = [],
                      proposals: [SettingProposal] = [],
                      section: NeedsYouSection = NeedsYouSection()) -> NeedsYou {
        NeedsYou(items: Inbox.items(rows: rows, prompts: prompts, cards: cards,
                                    answered: answered, now: now, acks: acks,
                                    fleet: fleet, review: review, trips: trips,
                                    proposals: proposals),
                 section: section)
    }
}
