import AppKit
import SwiftUI

// What needs you, at the top of the Dashboard, answered where it is read
// (`docs/panel-window-contract.md`, *Answering in place*). It writes nothing
// of its own: every answer is a card's, through `AskPresses`.

/// What the band and the window say to each other: who holds the keyboard,
/// and where ⌘J moves it.
@MainActor
final class AskBandState: ObservableObject {
    /// One card as drawn: a question replaced in place is another card.
    struct Target: Hashable {
        let key: Ask.Key
        let proof: String

        init(_ ask: Ask) {
            key = ask.id
            proof = ask.proof
        }
    }

    /// Read by the window when it lets the keyboard go (`main.swift`).
    private(set) static var keyboardHeld = false

    /// A card or its field has the keyboard.
    @Published private(set) var holding = false {
        didSet { Self.keyboardHeld = holding }
    }
    /// The card the keyboard is being given to.
    @Published var wanted: Target?
    /// The cards ⌘J can give the keyboard to, in the band's order.
    var targets: [Target] = []
    private var holders: Set<Target> = []

    func hold(_ card: Target, _ on: Bool) {
        if on {
            holders.insert(card)
        } else {
            holders.remove(card)
            if wanted == card { wanted = nil }
        }
        settle()
    }

    /// A card no longer drawn holds nothing and is wanted by nothing.
    func keep(_ drawn: Set<Target>) {
        holders.formIntersection(drawn)
        if let wanted, !drawn.contains(wanted) { self.wanted = nil }
        settle()
    }

    /// Counts the returns after the window was really put away; a window
    /// merely covered counts none.
    @Published private(set) var reopenings = 0
    private(set) var isAway = false
    /// When the keyboard was last offered on a return: no key answers in the
    /// half second after it (`lookKeysSince`).
    var reopenedAt = Date.distantPast

    /// The window was hidden or closed.
    func putAway() {
        isAway = true
        reset()
    }

    /// The window is back on screen; only after `putAway`.
    func comeBack() {
        guard isAway else { return }
        isAway = false
        reopenings += 1
    }

    func reset() {
        holders = []
        wanted = nil
        settle()
    }

    private func settle() {
        let now = !holders.isEmpty
        if holding != now { holding = now }
    }

    /// Gives the keyboard to the card after the one holding it. False past the
    /// last, so ⌘J goes on to the next thing waiting.
    func next() -> Bool {
        let held = targets.firstIndex { holders.contains($0) }
        let index = held.map { $0 + 1 } ?? 0
        guard targets.indices.contains(index) else { return false }
        wanted = targets[index]
        return true
    }
}

enum AskBandRules {
    /// Under this width of content every card is one column.
    static let columnsMinWidth: CGFloat = 760
    /// The leading card against the column beside it.
    static let leadShare: CGFloat = 1.25
    static let besideCap = 3
    /// What a returning window waits before it offers the keyboard, so the
    /// picture that replaced the one it was hidden with leads.
    static let reopenSettle: TimeInterval = 0.3

    static func headline(count: Int, silent: Bool, elsewhere: Int = 0) -> String {
        if count == 0 && silent { return "Dark Army is not answering" }
        if count == 0 && elsewhere > 0 { return "Nothing needs you here" }
        return AskRules.headline(count: count, offline: false)
    }

    /// The press that shows all projects; said in full when nothing waits here.
    static func elsewhereTitle(count: Int, elsewhere: Int) -> String {
        guard count == 0 else { return "+\(elsewhere) elsewhere" }
        return elsewhere == 1 ? "1 waiting in another project"
            : "\(elsewhere) waiting in other projects"
    }

    /// The oldest answerable ask first, else the list's own order.
    static func arranged(_ asks: [Ask], wire: (Ask) -> InboxWireKind) -> [Ask] {
        let forms = asks.map {
            PhoneInboxItem(wire: wire($0), id: $0.itemID, since: $0.since)
        }
        let lead = AskRules.lead(forms) { form in
            asks.first { $0.itemID == form.id }
                .map { $0.answerableHere ? $0.shape : .row } ?? .row
        }
        guard let lead, let at = asks.firstIndex(where: { $0.itemID == lead.id })
        else { return asks }
        var out = asks
        out.insert(out.remove(at: at), at: 0)
        return out
    }

    /// The cards drawn: the leading ones up to the limit, and every card with
    /// something to say, which is never cut. The leading one with nothing to
    /// say is drawn however many others speak.
    static func shown(_ asks: [Ask], speaks: (Ask) -> Bool) -> [Ask] {
        var room = max(1, 1 + besideCap - asks.filter(speaks).count)
        return asks.filter { ask in
            if speaks(ask) { return true }
            room -= 1
            return room >= 0
        }
    }

    /// A text field or a hosted terminal has the caret: the band never takes
    /// the keyboard from it.
    @MainActor
    static func someoneTypes(in window: NSWindow?) -> Bool {
        window?.firstResponder is NSText || TerminalFocus.holdsCaret(window)
    }

    enum Page: Equatable { case loading, quiet, waiting }

    /// Nothing is said to wait nowhere before the first picture, or while
    /// Dark Army is silent.
    static func page(loading: Bool, silent: Bool, count: Int, cards: Int,
                     elsewhere: Int) -> Page {
        if loading { return .loading }
        return count == 0 && cards == 0 && !silent && elsewhere == 0 ? .quiet : .waiting
    }

    /// `asks` in the order already on screen: nothing moves, and what is new
    /// joins at the end.
    static func frozen(_ asks: [Ask], order: [Ask.Key]) -> [Ask] {
        let place = Dictionary(order.enumerated().map { ($0.element, $0.offset) },
                               uniquingKeysWith: { first, _ in first })
        return asks.enumerated().sorted {
            (place[$0.element.id] ?? order.count + $0.offset)
                < (place[$1.element.id] ?? order.count + $1.offset)
        }.map(\.element)
    }

    /// The seconds to the soonest finish among the cards being built, 0 where
    /// none carries an estimate.
    static func nextFinish(_ cards: [BoardCard]) -> Int {
        cards.filter { $0.column == "in_progress" }
            .compactMap(\.runEstimate)
            .filter { !$0.over && $0.remainingSeconds > 0 }
            .map(\.remainingSeconds)
            .min() ?? 0
    }

    static func quietLine(working: Int, nextFinish seconds: Int) -> String {
        var words = "Nothing needs you · "
        if working == 0 { return words + "no agent is working" }
        words += working == 1 ? "1 agent working" : "\(working) agents working"
        guard seconds > 0 else { return words }
        let minutes = max(1, Int((Double(seconds) / 60).rounded()))
        let time = minutes < 60 ? "\(minutes) min"
            : "\(Int((Double(minutes) / 60).rounded())) h"
        return words + ", the next one finishes in about \(time)"
    }
}

/// The Dashboard's own project switch: it names what the page shows and writes
/// the sidebar's choice through `pick` (`nil` is All projects; `""` is the
/// "Other" pile).
struct ProjectScopePicker: View {
    static let labelMaxWidth: CGFloat = 220

    let selected: Set<String>
    /// The projects offered.
    let names: [String]
    /// Every project the page can hold, card-only ones too.
    let allNames: [String]
    let pick: (String?) -> Void

    /// Nothing is left out. One chosen project is always named, not called All.
    private var showsAll: Bool {
        selected.isEmpty
            || (selected.count > 1 && projectFilterShowsAll(selected: selected,
                                                            allNames: allNames))
    }

    /// Read off the same rule as the All tick, so the two never disagree.
    var label: String {
        if showsAll { return "All projects" }
        if selected.count == 1, let only = selected.first {
            return projectFilterDisplayName(only)
        }
        return "\(selected.count) projects"
    }

    /// The menu's rows, the All row ticked while everything is shown.
    var rows: [ProjectFilterItem] {
        projectFilterItems(selected: selected, allNames: names).map { item in
            guard item.name == nil else { return item }
            return ProjectFilterItem(title: item.title, name: nil, ticked: showsAll)
        }
    }

    var body: some View {
        WidthCap(width: Self.labelMaxWidth) {
            Menu {
                ForEach(Array(rows.enumerated()), id: \.offset) { _, item in
                    Toggle(item.title, isOn: Binding(
                        get: { item.ticked }, set: { _ in pick(item.name) }))
                }
            } label: {
                HStack(spacing: 4) {
                    Text(label)
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Image(systemName: "chevron.down")
                        .imageScale(.small)
                        .accessibilityHidden(true)
                }
                .lookFont(.strong)
                .foregroundStyle(Look.accent)
                .frame(minHeight: 24)
                .contentShape(Rectangle())
            }
            .menuStyle(.button)
            .buttonStyle(.plain)
            .menuIndicator(.hidden)
            .clickable()
            .accessibilityLabel("Project")
            .accessibilityValue(label)
        }
    }
}

/// Offers its one view no more than `width`, and takes only what it uses
/// (a `maxWidth` frame would take all of it).
private struct WidthCap: Layout {
    let width: CGFloat

    private func offer(_ proposal: ProposedViewSize) -> ProposedViewSize {
        ProposedViewSize(width: min(proposal.width ?? width, width), height: proposal.height)
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews,
                      cache: inout ()) -> CGSize {
        subviews.first?.sizeThatFits(offer(proposal)) ?? .zero
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize,
                       subviews: Subviews, cache: inout ()) {
        subviews.first?.place(at: bounds.origin, anchor: .topLeading,
                              proposal: ProposedViewSize(bounds.size))
    }
}

/// The leading card at the left, the rest stacked beside it; all in one
/// column where the pane is narrow.
struct AskBandLayout: Layout {
    var spacing = DashboardDense.rowGap

    private func widths(_ total: CGFloat, count: Int) -> (lead: CGFloat, side: CGFloat)? {
        guard count > 1, total >= AskBandRules.columnsMinWidth else { return nil }
        let side = (total - spacing) / (1 + AskBandRules.leadShare)
        return (total - spacing - side, side)
    }

    private func height(_ views: Subviews.SubSequence, width: CGFloat) -> CGFloat {
        views.map { $0.sizeThatFits(ProposedViewSize(width: width, height: nil)).height }
            .reduce(0, +) + spacing * CGFloat(max(0, views.count - 1))
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews,
                      cache: inout ()) -> CGSize {
        let total = proposal.width ?? AskBandRules.columnsMinWidth
        guard !subviews.isEmpty else { return CGSize(width: total, height: 0) }
        guard let split = widths(total, count: subviews.count) else {
            return CGSize(width: total, height: height(subviews[...], width: total))
        }
        let lead = subviews[0]
            .sizeThatFits(ProposedViewSize(width: split.lead, height: nil)).height
        return CGSize(width: total,
                      height: max(lead, height(subviews.dropFirst(), width: split.side)))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize,
                       subviews: Subviews, cache: inout ()) {
        var y = bounds.minY
        let split = widths(bounds.width, count: subviews.count)
        for (index, view) in subviews.enumerated() {
            if let split, index == 0 {
                view.place(at: bounds.origin, anchor: .topLeading,
                           proposal: ProposedViewSize(width: split.lead, height: nil))
                continue
            }
            let width = split?.side ?? bounds.width
            let x = split.map { bounds.minX + $0.lead + spacing } ?? bounds.minX
            let size = view.sizeThatFits(ProposedViewSize(width: width, height: nil))
            view.place(at: CGPoint(x: x, y: y), anchor: .topLeading,
                       proposal: ProposedViewSize(width: width, height: size.height))
            y += size.height + spacing
        }
    }
}

struct AskBand: View {
    /// Needs you under the rail's choice.
    let items: [InboxItem]
    /// What waits outside that choice.
    var elsewhere = 0
    var project: ProjectScopePicker?
    let snapshot: Snapshot
    var link: WindowLink = .live
    var working = 0
    var nextFinish = 0
    /// The Map fills the page: the head line alone.
    var headOnly = false
    var dismiss: NeedsDismissControls?
    @ObservedObject var state: AskBandState
    @ObservedObject var presses: AskPresses
    var onOpen: (InboxItem) -> Void
    var onBoard: () -> Void
    var onNext: () -> Void
    var onAll: () -> Void
    var onEverywhere: () -> Void

    @State private var order: [Ask.Key] = []
    @State private var hovered = false
    @State private var fields: Set<Ask.Key> = []
    @State private var offeredKeys = false
    @State private var returned = 0

    private var count: Int { items.count }
    private var silent: Bool { link.isSilent }
    private var loading: Bool { snapshot.generatedAt <= 0 }

    private var asks: [Ask] { AskModel.asks(items, in: snapshot) }

    private var frozen: Bool {
        hovered || state.holding || !fields.isEmpty || !presses.held.isEmpty
    }

    /// The cards to draw: what waits, and the answers still being said about
    /// asks that have left.
    private func cards() -> (shown: [Ask], ghosts: Set<Ask.Key>) {
        let live = asks
        let listed = Set(live.map(\.id))
        let ghosts = presses.kept(besides: listed)
        let wires = Dictionary(items.map { ($0.id, $0.wire) },
                               uniquingKeysWith: { first, _ in first })
        var all = AskBandRules.arranged(live) { wires[$0.itemID] ?? .waiting }
        all += ghosts
        if frozen && !order.isEmpty { all = AskBandRules.frozen(all, order: order) }
        let shown = AskBandRules.shown(all) {
            presses.state(of: $0) != .open || presses.note(for: $0) != nil
        }
        return (shown, Set(ghosts.map(\.id)))
    }

    var body: some View {
        let drawn = cards()
        // A ghost only says what happened: it has nothing to take the keys.
        let targets = headOnly ? [] : drawn.shown
            .filter { !drawn.ghosts.contains($0.id) && takesKeys($0) }
            .map(AskBandState.Target.init)
        VStack(alignment: .leading, spacing: DashboardDense.rowGap) {
            switch AskBandRules.page(loading: loading, silent: silent, count: count,
                                     cards: drawn.shown.count, elsewhere: elsewhere) {
            case .loading:
                LookLoading("Connecting to Dark Army")
            case .quiet:
                quiet
            case .waiting:
                head
                if !headOnly && !drawn.shown.isEmpty {
                    grid(drawn.shown, ghosts: drawn.ghosts)
                }
            }
        }
        .onChange(of: drawn.shown.map(AskBandState.Target.init), initial: true) { _, now in
            order = now.map(\.key)
            state.keep(Set(now))
        }
        .onChange(of: targets, initial: true) { _, now in state.targets = now }
        // The first picture decides, whether or not anything waits in it.
        .onChange(of: loading, initial: true) { _, _ in offerKeys(cards().shown) }
        .onChange(of: headOnly) { _, now in if now { state.reset() } }
        .onChange(of: state.reopenings) { _, _ in
            Task { @MainActor in
                try? await Task.sleep(for: .seconds(AskBandRules.reopenSettle))
                returned += 1
            }
        }
        // Back from being put away: offered once more, on the same terms.
        .onChange(of: returned) { _, _ in
            guard !state.isAway else { return }
            state.reopenedAt = Date()
            offeredKeys = false
            offerKeys(cards().shown)
        }
        .onChange(of: items.map { [$0.id, $0.fp] }) { _, _ in dismiss?.listChanged(items) }
        .onDisappear {
            dismiss?.close()
            state.targets = []
            state.reset()
        }
    }

    /// A held or sending card is not somewhere ⌘J goes.
    private func takesKeys(_ ask: Ask) -> Bool {
        guard ask.answerableHere, ask.shape == .pickOne || ask.shape == .permission
        else { return false }
        switch presses.state(of: ask) {
        case .held, .sending: return false
        case .open, .refused: return true
        }
    }

    /// Once, at the first picture: a question that leads takes the keyboard.
    /// A permission waits for the person to give it, and a question that
    /// comes later never takes it.
    private func offerKeys(_ shown: [Ask]) {
        guard !offeredKeys, !loading else { return }
        offeredKeys = true
        guard !headOnly, let lead = shown.first, lead.answerableHere, lead.shape == .pickOne
        else { return }
        DispatchQueue.main.async {
            guard !AskBandRules.someoneTypes(in: NSApp.keyWindow) else { return }
            state.wanted = AskBandState.Target(lead)
        }
    }

    // MARK: - the head

    /// The picker stands after the words, or on a line of its own where the
    /// pane is too narrow for one.
    @ViewBuilder
    private var head: some View {
        if let project {
            ViewThatFits(in: .horizontal) {
                headLine(picker: project)
                VStack(alignment: .leading, spacing: 4) {
                    headLine(picker: nil)
                    project
                }
            }
        } else {
            headLine(picker: nil)
        }
    }

    private func headLine(picker: ProjectScopePicker?) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Text(AskBandRules.headline(count: count, silent: silent, elsewhere: elsewhere))
                .lookFont(.headline)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            if let picker { picker }
            Spacer(minLength: 8)
            if elsewhere > 0 {
                let heard = "Show all projects, \(elsewhere) more waiting"
                LookVerbButton(verb: LookVerb(
                    id: "elsewhere",
                    title: AskBandRules.elsewhereTitle(count: count, elsewhere: elsewhere),
                    role: count == 0 ? .outlined : .quiet, spoken: heard,
                    action: onEverywhere))
            }
            if count > 1 + AskBandRules.besideCap {
                LookVerbButton(verb: LookVerb(id: "all", title: "All \(count)", role: .quiet,
                                              action: onAll))
            }
            if let dismiss, !Inbox.dismissable(items).isEmpty {
                NeedsDismissAllButton(items: items, controls: dismiss)
            }
            if count > 0 {
                LookVerbButton(verb: LookVerb(id: "next", title: "Next waiting", role: .quiet,
                                              key: WindowCommands.glyph(.nextWaiting),
                                              action: onNext))
            }
        }
    }

    // MARK: - nothing waits

    private var quiet: some View {
        HStack(spacing: 10) {
            Text(AskBandRules.quietLine(working: working, nextFinish: nextFinish))
                .lookFont(.body)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            if let project { project }
            Spacer(minLength: 8)
            LookVerbButton(verb: LookVerb(id: "board", title: "Open the board",
                                          role: .outlined, action: onBoard))
        }
    }

    // MARK: - the cards

    private func grid(_ shown: [Ask], ghosts: Set<Ask.Key>) -> some View {
        AskBandLayout {
            ForEach(shown) { ask in
                card(ask, live: !ghosts.contains(ask.id))
            }
        }
        .environment(\.lookKeysSince, state.reopenedAt)
        .onHover { hovered = $0 }
        // The window's Undo toast stays away while these cards are on screen.
        .onAppear { presses.showing(.band, true) }
        .onDisappear {
            presses.showing(.band, false)
            // Taken away under the pointer, it is never told the pointer left.
            hovered = false
        }
    }

    private func item(_ ask: Ask) -> InboxItem? {
        items.first { $0.id == ask.itemID }
            ?? (ask.session.isEmpty ? nil : items.first { $0.sessionId == ask.session })
    }

    @ViewBuilder
    private func card(_ ask: Ask, live: Bool) -> some View {
        let item = item(ask)
        VStack(alignment: .leading, spacing: 4) {
            AskCard(ask: ask, from: .band,
                    wantsKeys: state.wanted == AskBandState.Target(ask),
                    wire: item?.wire, live: live,
                    onHold: { state.hold(AskBandState.Target(ask), $0) },
                    onField: { open in
                        if open { fields.insert(ask.id) } else { fields.remove(ask.id) }
                    },
                    dismiss: dismissButton(item),
                    open: item.map { item in { _ in onOpen(item) } },
                    presses: presses)
                // A question replaced in place starts clean: no focus, mark
                // or elapsed guard of the one before it.
                .id(ask.proof)
            if let item, let refusal = dismiss?.refusal(for: item) {
                Text(refusal)
                    .lookFont(.fine)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func dismissButton(_ item: InboxItem?) -> AnyView? {
        guard let dismiss, let item, item.wire.dismissable else { return nil }
        return AnyView(NeedsDismissButton(title: item.title) { dismiss.dismiss(item) })
    }
}
