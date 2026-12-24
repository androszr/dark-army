import Foundation

/// **The coral count's one source.** The only caller of `Inbox.items`; every
/// number in the window that says "need you" comes from here, so the toolbar
/// label, the sidebar rows and the Dashboard cannot disagree. Foundation only.
struct NeedsYou {
    /// Every entry, in the inbox's rank order, one per subject.
    let items: [InboxItem]

    var count: Int { items.count }

    /// Entries under one project name, as the sidebar's row says them.
    func count(project: String) -> Int {
        items.reduce(0) { $0 + ($1.project == project ? 1 : 0) }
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
                      proposals: [SettingProposal] = []) -> NeedsYou {
        NeedsYou(items: Inbox.items(rows: rows, prompts: prompts, cards: cards,
                                    answered: answered, now: now, acks: acks,
                                    fleet: fleet, review: review, trips: trips,
                                    proposals: proposals))
    }
}
