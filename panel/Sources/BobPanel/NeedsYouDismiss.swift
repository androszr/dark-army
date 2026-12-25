import SwiftUI

/// Dismiss on the Mac's Needs you: what is held back until the daemon says
/// so, what it refused, and whether Dismiss all has asked once.
///
/// A held record joins the `acks` `NeedsYou.build` is given, so every number
/// on the Mac counts one way. A permission ask is never dismissed: its agent
/// is stopped behind it.
@MainActor
final class NeedsYouDismiss: ObservableObject {
    typealias Send = @MainActor (String, String, String) async -> ActionResult

    /// Dismissals pressed and not yet in the published list.
    @Published private(set) var held: [InboxAckRecord] = []
    /// The daemon's own words by entry id, where it refused one.
    @Published private(set) var refusals: [String: NeedsRefusal] = [:]
    /// What Dismiss all asked about, each entry with its mark, so a new
    /// question under the same id takes the ask back; nil while not asked.
    @Published private(set) var armed: Set<InboxAckRecord>?

    /// When the daemon accepted each held record still waiting for a frame.
    private var accepted: [InboxAckRecord: Double] = [:]
    private let now: @MainActor () -> Double
    private let presses: LookPresses
    private let send: Send
    private let counted: @MainActor (SessionVerb) -> Void

    init(presses: LookPresses? = nil, send: @escaping Send,
         counted: @escaping @MainActor (SessionVerb) -> Void = {
             PanelUsage.shared.sessionVerb($0, via: .inbox)
         },
         now: @escaping @MainActor () -> Double = { Date().timeIntervalSince1970 }) {
        self.now = now
        self.presses = presses ?? .shared
        self.send = send
        self.counted = counted
    }

    /// Hidden at once, sent after the five seconds Undo is offered for.
    func dismiss(_ item: InboxItem) {
        guard item.wire.dismissable else { return }
        // Read at the press: what was on screen is what is dismissed.
        let record = record(of: item)
        refusals[item.id] = nil
        accepted[record] = nil
        presses.press(
            id: "dismiss:" + item.id, words: "Dismissed · \(item.title)", counts: .other,
            onDrop: { [weak self] in self?.release(record) },
            send: { [weak self] in
                LastSends.run {
                    guard let self else { return }
                    if await self.perform(record, id: item.id) {
                        self.counted(.inboxDismiss)
                    }
                }
            })
        held.append(record)
    }

    /// The first press asks, the second sends one write per entry.
    func dismissAll(_ items: [InboxItem]) {
        let targets = Inbox.dismissable(items)
        let subjects = asked(items)
        guard !subjects.isEmpty else { return }
        guard armed == subjects else {
            armed = subjects
            return
        }
        armed = nil
        let records = targets.map { ($0.id, record(of: $0)) }
        for (id, record) in records {
            refusals[id] = nil
            accepted[record] = nil
            held.append(record)
        }
        LastSends.run { [weak self] in
            var went = false
            for (id, record) in records {
                guard let self else { return }
                if await self.perform(record, id: id) { went = true }
            }
            if went { self?.counted(.inboxDismissAll) }
        }
    }

    /// The N of `Dismiss N?`, or nil while the button has not asked about
    /// exactly the entries listed now.
    func armedCount(_ items: [InboxItem]) -> Int? {
        let subjects = asked(items)
        return armed == subjects ? subjects.count : nil
    }

    /// Any change in what could be dismissed takes the question back.
    func listChanged(_ items: [InboxItem]) {
        if let armed, armed != asked(items) {
            self.armed = nil
        }
    }

    func disarm() {
        if armed != nil { armed = nil }
    }

    /// A held record goes once the published dismissals contain it, or on
    /// any frame the daemon composed after accepting it: by then the
    /// published list is the truth. The daemon may already have dropped the
    /// hide (a new prompt ends a `waiting` one), and a record held past that
    /// would hide every later wait. `at` is the frame's `generated_at`, the
    /// same Mac's clock as the reply's.
    func settle(published: [InboxAckRecord], at frame: Double = 0) {
        guard !held.isEmpty else { return }
        let said = Set(published)
        let left = held.filter { record in
            if said.contains(record) { return false }
            guard let answered = accepted[record] else { return true }
            return frame <= answered
        }
        guard left.count != held.count else { return }
        let gone = Set(held).subtracting(left)
        for record in gone { accepted[record] = nil }
        held = left
    }

    /// A refusal goes with its entry: a `waiting` mark and a quiet card's
    /// repeat, so the words would otherwise meet the next wait. `items` is
    /// the whole of Needs you, never a project's share of it.
    func keepRefusals(listed items: [InboxItem]) {
        guard !refusals.isEmpty else { return }
        let ids = Set(items.map(\.id))
        let kept = refusals.filter { ids.contains($0.key) }
        if kept.count != refusals.count { refusals = kept }
    }

    /// The two controls' closures, or nil from a Mac that publishes no
    /// dismissals: they are absent then, never greyed.
    func controls(available: Bool) -> NeedsDismissControls? {
        guard available else { return nil }
        return NeedsDismissControls(
            refusals: refusals,
            armedCount: { [weak self] in self?.armedCount($0) },
            dismiss: { [weak self] in self?.dismiss($0) },
            dismissAll: { [weak self] in self?.dismissAll($0) },
            listChanged: { [weak self] in self?.listChanged($0) },
            close: { [weak self] in self?.disarm() })
    }

    private func asked(_ items: [InboxItem]) -> Set<InboxAckRecord> {
        Set(Inbox.dismissable(items).map(record(of:)))
    }

    private func record(of item: InboxItem) -> InboxAckRecord {
        InboxAckRecord(key: item.target.key, kind: item.wire.name, fp: item.fp)
    }

    private func release(_ record: InboxAckRecord) {
        accepted[record] = nil
        held.removeAll { $0 == record }
    }

    private func perform(_ record: InboxAckRecord, id: String) async -> Bool {
        let result = await send(record.key, record.kind, record.fp)
        if !result.ok {
            release(record)
            refusals[id] = NeedsRefusal(fp: record.fp, words: result.detail)
        } else if held.contains(record) {
            accepted[record] = now()
        }
        return result.ok
    }
}

/// A refused dismissal: the daemon's words and the mark they were said
/// about, so a later entry under the same id does not wear them.
struct NeedsRefusal: Equatable {
    let fp: String
    let words: String
}

/// What a list needs to draw Dismiss. Closures only, so a view that takes
/// this writes nothing itself.
struct NeedsDismissControls {
    var refusals: [String: NeedsRefusal] = [:]

    /// The words to draw under `item`, only while it is what was refused.
    func refusal(for item: InboxItem) -> String? {
        guard let refusal = refusals[item.id], refusal.fp == item.fp else { return nil }
        return refusal.words
    }

    var armedCount: @MainActor ([InboxItem]) -> Int?
    var dismiss: @MainActor (InboxItem) -> Void
    var dismissAll: @MainActor ([InboxItem]) -> Void
    var listChanged: @MainActor ([InboxItem]) -> Void
    var close: @MainActor () -> Void
}

/// The small x at an entry's end. Its own button, apart from the one that
/// opens the entry.
struct NeedsDismissButton: View {
    static let side: CGFloat = 24

    let title: String
    var ink = AnyShapeStyle(Look.muted)
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Image(systemName: "xmark")
                .font(.system(size: 9, weight: .bold))
                .foregroundStyle(ink)
                .frame(width: Self.side, height: Self.side)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help("Dismiss")
        .clickable()
        .accessibilityLabel("Dismiss, \(title)")
    }
}

/// `Dismiss all`, then `Dismiss N?` until the second press.
struct NeedsDismissAllButton: View {
    static let help = "Hide every entry here until it changes. "
        + "Asked starts and proposed settings are answered No. A permission ask stays."

    let items: [InboxItem]
    let controls: NeedsDismissControls
    var ink = AnyShapeStyle(Look.muted)
    var armedInk = AnyShapeStyle(Look.danger)

    var body: some View {
        let count = controls.armedCount(items)
        Button { controls.dismissAll(items) } label: {
            Text(count.map { "Dismiss \($0)?" } ?? "Dismiss all")
                .lookFont(.fine)
                .foregroundStyle(count == nil ? ink : armedInk)
                .padding(.horizontal, 6)
                .frame(minHeight: NeedsDismissButton.side)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help(Self.help)
        .clickable()
    }
}
