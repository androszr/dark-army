import AppKit
import SwiftUI

/// One terminal tab, and the row of them, drawn the same for the agents'
/// terminals (`TerminalsPane`) and Lead Agents' (`MissionTerminalColumn`):
/// `docs/panel-window-contract.md`, *The Terminals view*. The rows' rules are
/// `TerminalTabRules.swift`'s; this file draws them and owns no verb.

/// One tab, ready to draw.
struct TerminalTabItem: Identifiable, Equatable {
    /// A session id, or a Lead Agents tab id (`""` is main).
    let id: String
    var slug: String
    var face: LookFace.State
    var mark: AgentStateMark
    /// The project's two letters, `""` for none.
    var monogram: String = ""
    var label: String
    /// The short name a question uses.
    var who: String
    var spoken: String
    var closable = true
    /// A close or a stop is on its way: dimmed, the × off.
    var busy = false
    var local = false
    var localSpoken = ""
    var menu: [TerminalTabMenu.Item] = []
}

/// The one question, at its tab. `generation` makes a question asked again a
/// new one, so the pop-up comes back and waits for a new press.
struct TerminalTabQuestion: Equatable {
    let tabId: String
    let generation: Int
    let ask: TerminalCloseRule.Ask
    let words: TerminalCloseRule.Words
    let byKey: Bool
    /// Who it asks about, for the words said if the tab leaves first.
    var name = ""
}

/// The daemon's (or the rule's) own words under the row.
struct TerminalTabRefusal: Equatable {
    let id: String
    var words: String
    var retry = false
    /// About a tab that has left the row: said anyway, until the next press.
    var gone = false
}

/// What the press read again, by session id, at the moment it lands.
struct TerminalCloseFacts {
    var agent: Agent
    var card: BoardCard?
    var permissionOpen: Bool
    var name: String
    /// A close or a stop is already on its way: nothing more is asked.
    var busy = false
    var ended = false

    var ask: TerminalCloseRule.Ask {
        TerminalCloseRule.ask(agent: agent, card: card,
                              permissionOpen: permissionOpen, name: name, ended: ended)
    }
}

/// What a row holds between presses: the open question, the rename field and
/// the last refusal.
@MainActor
final class TerminalTabDesk: ObservableObject {
    @Published var question: TerminalTabQuestion?
    @Published var renaming: String?
    /// The rule's own refusal; the daemon's is `RowActions.refusals`.
    @Published var refusal: TerminalTabRefusal?
    /// Stepped by ⇧⌘W or ⌘W where the column owns the tabs.
    @Published private(set) var keyRequest = 0
    /// Sessions this row asked to close or stop, and the name each wore.
    private(set) var closedHere: [String: String] = [:]
    /// The order the row draws right now.
    var drawn: [String] = []
    /// Sessions whose terminal said it ended; read at the press.
    private(set) var ended: Set<String> = []

    func note(_ id: String, ended on: Bool) {
        if on { ended.insert(id) } else { ended.remove(id) }
    }
    private var generation = 0
    /// A tab to scroll into view, stepped so a second pick scrolls again.
    struct Reveal: Equatable {
        var id = ""
        var count = 0
    }
    @Published private(set) var shown = Reveal()

    func reveal(_ id: String) { shown = Reveal(id: id, count: shown.count + 1) }

    /// The tab left while its question was open.
    func drop(_ asked: TerminalTabQuestion) {
        question = nil
        refusal = TerminalTabRefusal(id: asked.tabId,
                                     words: TerminalCloseRule.gone(name: asked.name),
                                     gone: true)
    }

    func requestCloseByKey() { keyRequest += 1 }

    /// Put a question at a tab.
    func put(_ tabId: String, ask: TerminalCloseRule.Ask, byKey: Bool,
             name: String = "") {
        let words: TerminalCloseRule.Words
        switch ask {
        case .close(let it), .stop(let it): words = it
        case .refuse, .now: return
        }
        generation += 1
        question = TerminalTabQuestion(tabId: tabId, generation: generation,
                                       ask: ask, words: words, byKey: byKey, name: name)
    }

    /// The next press on a tab clears what was said about it.
    func forgetRefusal(_ id: String) {
        if refusal?.id == id || refusal?.gone == true { refusal = nil }
        closedHere.removeValue(forKey: id)
    }

    /// × (or the menu, or a key) on a session's tab. `close` closes one that
    /// is not asked about.
    func press(_ id: String, byKey: Bool, facts: TerminalCloseFacts?,
               close: (Agent) -> Void = { _ in }) {
        forgetRefusal(id)
        guard let facts, !facts.busy else { return }
        let ask = facts.ask
        if case .refuse(let words) = ask {
            question = nil
            refusal = TerminalTabRefusal(id: id, words: "\(facts.name): \(words)")
            return
        }
        if ask == .now {
            question = nil
            closedHere[id] = facts.name
            if byKey { PanelUsage.shared.stamp(.key) }
            close(facts.agent)
            return
        }
        put(id, ask: ask, byKey: byKey, name: facts.name)
    }

    /// The press on the question. The row is read again and the rule runs
    /// again: gone sends nothing and says so, another answer asks again, and
    /// only the same one is acted on.
    func confirm(_ asked: TerminalTabQuestion, name: String,
                 read: () -> TerminalCloseFacts?,
                 act: (Agent, TerminalCloseRule.Ask) -> Void) {
        question = nil
        guard let facts = read() else {
            refusal = TerminalTabRefusal(id: asked.tabId,
                                         words: TerminalCloseRule.gone(name: name),
                                         gone: true)
            return
        }
        guard !facts.busy else { return }
        let now = facts.ask
        if case .refuse(let words) = now {
            refusal = TerminalTabRefusal(id: asked.tabId, words: "\(facts.name): \(words)")
            return
        }
        // It ended while the question stood: the press already said yes.
        guard now == asked.ask || now == .now else {
            // After the old pop-up has gone, so this one waits for a press.
            Task { @MainActor [weak self] in
                self?.put(asked.tabId, ask: now, byKey: asked.byKey, name: facts.name)
            }
            return
        }
        closedHere[asked.tabId] = facts.name
        act(facts.agent, now)
    }
}

/// The + at the end of the row.
enum TerminalTabNewTab {
    case button(label: String, busy: Bool, press: () -> Void)
    /// *New conversation on*: the choices and the daemon's caveat.
    case menu(label: String, title: String, busy: Bool,
              choices: [(title: String, press: () -> Void)], caveat: String)
}

/// How far the row has scrolled, read from the AppKit scroll view: a geometry
/// preference inside the content is not sent again on a scroll.
private struct TerminalTabScrollWatch: NSViewRepresentable {
    let moved: (CGFloat) -> Void

    final class Probe: NSView {
        var moved: (CGFloat) -> Void = { _ in }
        private var token: NSObjectProtocol?

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            if let token { NotificationCenter.default.removeObserver(token) }
            token = nil
            guard window != nil, let clip = enclosingScrollView?.contentView else { return }
            clip.postsBoundsChangedNotifications = true
            token = NotificationCenter.default.addObserver(
                forName: NSView.boundsDidChangeNotification, object: clip,
                queue: .main) { [weak self, weak clip] _ in
                    MainActor.assumeIsolated {
                        guard let x = clip?.bounds.origin.x else { return }
                        // Not inside the view update a `scrollTo` runs in.
                        DispatchQueue.main.async { self?.moved(x) }
                    }
                }
            // Where the row already stands: a `scrollTo` at mount may have
            // run before anything watched.
            DispatchQueue.main.async { [weak self, weak clip] in
                if let x = clip?.bounds.origin.x { self?.moved(x) }
            }
        }
    }

    func makeNSView(context: Context) -> Probe {
        let probe = Probe()
        probe.moved = moved
        return probe
    }

    func updateNSView(_ probe: Probe, context: Context) { probe.moved = moved }
}

private struct TerminalTabViewportKey: PreferenceKey {
    static var defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) { value = max(value, nextValue()) }
}

/// The row that scrolls: the tabs, "N more", the +, and the refusal under it.
struct TerminalTabRow: View {
    static let rowHeight: CGFloat = 36
    static let leading: CGFloat = 12

    let items: [TerminalTabItem]
    let selected: String?
    @ObservedObject var desk: TerminalTabDesk
    /// Whether the drawn order holds under the pointer. Lead Agents' is fixed.
    var holds = true
    var daemonRefusal: TerminalTabRefusal?
    var newTab: TerminalTabNewTab?
    var renameLimit = TerminalTabNames.maxLength
    var renameLabel = "New name for this terminal"
    var onSelect: (String) -> Void = { _ in }
    var onAction: (String, TerminalTabMenu.Action) -> Void = { _, _ in }
    /// A typed name, `""` to reset.
    var onRename: (String, String) -> Void = { _, _ in }
    var onConfirm: (TerminalTabQuestion) -> Void = { _ in }
    var onRetry: (String) -> Void = { _ in }
    /// The rename field takes, or gives up, the caret.
    var onRenaming: (Bool) -> Void = { _ in }
    /// A tab has, or has lost, the keyboard.
    var onKeyboard: (Bool) -> Void = { _ in }

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var hold = OrderHold<String>()
    @State private var pointer = false
    @State private var offset: CGFloat = 0
    @State private var viewport: CGFloat = 0
    @State private var scrollRelease: Task<Void, Never>?
    @State private var hovered: String?
    @State private var draft = ""
    @FocusState private var renameFocused: Bool
    @FocusState private var focusedTab: String?

    private var liveIds: [String] { items.map(\.id) }

    /// The ids in the order drawn: the held one while something holds it.
    private var order: [String] {
        let live = liveIds
        guard holds, hold.isHeld, let held = hold.drawn.first?.ids else { return live }
        let present = Set(live)
        let kept = held.filter(present.contains)
        return kept + live.filter { !kept.contains($0) }
    }

    private var ordered: [TerminalTabItem] {
        let byId = Dictionary(items.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        return order.compactMap { byId[$0] }
    }

    /// The tabs out of view on the right, the waiting ones first.
    private var hidden: [TerminalTabItem] {
        let drawn = ordered
        let out = TerminalTabOverflow.hidden(count: drawn.count, viewport: Double(viewport),
                                             offset: Double(offset)).map { drawn[$0] }
        return out.filter { $0.face == .needsYou } + out.filter { $0.face != .needsYou }
    }

    private var shownRefusal: TerminalTabRefusal? {
        let present = Set(liveIds)
        return [desk.refusal, daemonRefusal].compactMap { $0 }
            .first { $0.gone || present.contains($0.id) }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            row
            if let refusal = shownRefusal {
                LookRefused(words: refusal.words,
                            retry: refusal.retry ? { onRetry(refusal.id) } : nil)
                    .padding(.horizontal, Self.leading)
                    .padding(.vertical, 4)
            }
        }
        // The tabs' own ground, so their words hold in either appearance.
        .background(Look.canvas)
        .onChange(of: liveIds, initial: true) { _, live in
            hold.update([OrderHold<String>.Group(key: "", ids: live)])
            if let renaming = desk.renaming, !live.contains(renaming) { endRename() }
            if let asked = desk.question, !live.contains(asked.tabId) { desk.drop(asked) }
        }
        .onChange(of: order, initial: true) { _, now in desk.drawn = now }
        .onChange(of: desk.question != nil || desk.renaming != nil, initial: true) { _, on in
            hold.hold(.question, on)
        }
        .onChange(of: focusedTab != nil) { _, has in onKeyboard(has) }
        .onDisappear {
            scrollRelease?.cancel()
            hold = OrderHold<String>()
            desk.question = nil
            if desk.renaming != nil { endRename() }
            onKeyboard(false)
        }
        .onReceive(NotificationCenter.default.publisher(for: NSMenu.didBeginTrackingNotification)) { _ in
            if pointer { hold.hold(.menu, true) }
        }
        .onReceive(NotificationCenter.default.publisher(for: NSMenu.didEndTrackingNotification)) { _ in
            hold.hold(.menu, false)
        }
    }

    private var row: some View {
        HStack(alignment: .bottom, spacing: 8) {
            scroller
            if !hidden.isEmpty { more }
            if let newTab { plus(newTab) }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, Self.leading)
        .frame(height: Self.rowHeight, alignment: .bottom)
        .contentShape(Rectangle())
        .onHover { inside in
            pointer = inside
            hold.hold(.pointer, inside)
        }
    }

    private var scroller: some View {
        ScrollViewReader { proxy in
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: CGFloat(TerminalTabOverflow.gap)) {
                    ForEach(ordered) { item in
                        tab(item).id(item.id)
                    }
                }
                .animation(Motion.animation(.snappy(duration: 0.18), reduced: reduceMotion), value: order)
                .background(TerminalTabScrollWatch { scrolled($0) })
            }
            .background(GeometryReader { geo in
                Color.clear.preference(key: TerminalTabViewportKey.self, value: geo.size.width)
            })
            .onPreferenceChange(TerminalTabViewportKey.self) { viewport = $0 }
            // Only as wide as its tabs, so the + stands after the last one.
            .frame(maxWidth: contentWidth)
            .onChange(of: selected, initial: true) { _, now in
                if let now { proxy.scrollTo(now) }
            }
            .onChange(of: desk.question) { _, asked in
                if let asked { proxy.scrollTo(asked.tabId) }
            }
            // "N more" may pick the tab already shown, scrolled out of view.
            .onChange(of: desk.shown) { _, asked in proxy.scrollTo(asked.id) }
        }
    }

    private var contentWidth: CGFloat {
        let count = CGFloat(items.count)
        guard count > 0 else { return 0 }
        return count * CGFloat(TerminalTabOverflow.width)
            + (count - 1) * CGFloat(TerminalTabOverflow.gap)
    }

    private func scrolled(_ now: CGFloat) {
        guard abs(now - offset) > 0.5 else { return }
        offset = now
        hold.hold(.scroll, true)
        scrollRelease?.cancel()
        scrollRelease = Task { @MainActor in
            try? await Task.sleep(for: .milliseconds(500))
            guard !Task.isCancelled else { return }
            hold.hold(.scroll, false)
        }
    }

    // MARK: one tab

    private var shape: UnevenRoundedRectangle {
        UnevenRoundedRectangle(topLeadingRadius: 9, topTrailingRadius: 9, style: .continuous)
    }

    @ViewBuilder
    private func tab(_ item: TerminalTabItem) -> some View {
        if desk.renaming == item.id {
            renameField(item)
        } else {
            let on = item.id == selected
            Button {
                desk.forgetRefusal(item.id)
                onSelect(item.id)
            } label: {
                face(item, on: on)
            }
            .buttonStyle(.plain)
            .clickable()
            // The whole name, under the name this Mac gives it, and its state.
            .help("\(item.label)\n\(item.mark.word)")
            .focused($focusedTab, equals: item.id)
            .modifier(ClaimsKeyboardFocus(focused: focusedTab == item.id,
                                          onPress: { onAction(item.id, .openAgent) }))
            .onKeyPress(.leftArrow) { step(from: item.id, by: -1) }
            .onKeyPress(.rightArrow) { step(from: item.id, by: 1) }
            .accessibilityLabel(item.spoken)
            .accessibilityAddTraits(on ? .isSelected : [])
            .accessibilityActions {
                ForEach(item.menu.filter { $0.action != nil }, id: \.title) { entry in
                    Button(entry.title) { choose(entry.action, on: item) }
                }
            }
            .overlay(alignment: .trailing) { if item.closable { cross(item, on: on) } }
            .contextMenu { menu(item) }
            .opacity(item.busy ? 0.45 : 1)
            .lookAsk(question(item))
        }
    }

    private func face(_ item: TerminalTabItem, on: Bool) -> some View {
        HStack(spacing: 4) {
            LookFace(slug: item.slug, state: item.face, size: 18)
            StateMarkView(mark: item.mark, size: 10)
            if !item.monogram.isEmpty {
                Text(item.monogram)
                    .lookFont(.fine, .semibold)
                    .foregroundStyle(Look.muted)
                    .padding(.horizontal, 3)
                    .background(RoundedRectangle(cornerRadius: 4, style: .continuous)
                        .fill(Look.raised))
            }
            Text(item.label)
                .lookFont(.detail, on ? .semibold : .regular)
                .foregroundStyle(on ? Look.text : Look.muted)
                .lineLimit(1)
                .truncationMode(.tail)
            if item.local {
                Text(LocalMark.local)
                    .lookFont(.fine, .semibold)
                    .foregroundStyle(Look.muted)
                    .accessibilityLabel(item.localSpoken)
            }
            Spacer(minLength: 0)
        }
        .padding(.leading, 6)
        // The × stands over the last 28 points.
        .padding(.trailing, item.closable ? 28 : 6)
        .frame(width: CGFloat(TerminalTabOverflow.width), height: 32)
        .background(shape.fill(on ? Look.selected : Look.raised))
        .contentShape(shape)
    }

    private func cross(_ item: TerminalTabItem, on: Bool) -> some View {
        Button {
            choose(.close, on: item)
        } label: {
            Text("\u{00D7}")
                .lookFont(.strong)
                .foregroundStyle(on || hovered == item.id ? Look.text : Look.muted)
                .frame(width: 20, height: 20)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(item.busy)
        .clickable(!item.busy)
        .onHover { hovered = $0 ? item.id : nil }
        .padding(.trailing, 8)
        .help("Close \(item.who)'s terminal")
        // The tab is the one element; its close is a custom action on it.
        .accessibilityHidden(true)
    }

    @ViewBuilder
    private func menu(_ item: TerminalTabItem) -> some View {
        ForEach(Array(item.menu.enumerated()), id: \.offset) { _, entry in
            if entry.action == nil {
                Divider()
            } else if entry.action == .close {
                Button(entry.title, role: .destructive) { choose(.close, on: item) }
                    // Drawn beside the word; `WindowCommands` performs it.
                    .keyboardShortcut("w", modifiers: [.command, .shift])
                    .disabled(item.busy)
            } else {
                Button(entry.title) { choose(entry.action, on: item) }
            }
        }
    }

    private func choose(_ action: TerminalTabMenu.Action?, on item: TerminalTabItem) {
        guard let action else { return }
        desk.forgetRefusal(item.id)
        switch action {
        case .rename: startRename(item)
        case .resetName: onRename(item.id, "")
        case .close:
            guard item.closable, !item.busy else { return }
            onAction(item.id, .close)
        default: onAction(item.id, action)
        }
    }

    private func step(from id: String, by delta: Int) -> KeyPress.Result {
        let ids = order
        guard let at = ids.firstIndex(of: id), ids.indices.contains(at + delta) else {
            return .handled
        }
        focusedTab = ids[at + delta]
        onSelect(ids[at + delta])
        return .handled
    }

    private func question(_ item: TerminalTabItem) -> Binding<LookAsk?> {
        let asked = desk.question
        return Binding(
            get: {
                guard let asked, asked.tabId == item.id, desk.question == asked else { return nil }
                return LookAsk(id: "\(asked.tabId)#\(asked.generation)",
                               title: asked.words.title, detail: asked.words.detail,
                               act: asked.words.verb, keep: TerminalCloseRule.keep,
                               perform: { onConfirm(asked) })
            },
            set: { value in
                if value == nil, let asked, desk.question == asked { desk.question = nil }
            })
    }

    // MARK: rename

    private func renameField(_ item: TerminalTabItem) -> some View {
        TextField("", text: $draft)
            .textFieldStyle(.plain)
            .lookFont(.detail, .semibold)
            .foregroundStyle(Look.text)
            .focused($renameFocused)
            .padding(.horizontal, 10)
            .frame(width: CGFloat(TerminalTabOverflow.width), height: 32)
            .background(shape.fill(Look.selected))
            .overlay(shape.strokeBorder(Look.accent, lineWidth: 1))
            .onSubmit { commitRename() }
            .onExitCommand { endRename() }
            .onChange(of: renameFocused) { _, focused in
                // Clicking away keeps what was typed, Finder's way.
                if !focused, desk.renaming == item.id { commitRename() }
            }
            .onChange(of: draft) { _, typed in
                if typed.count > renameLimit { draft = String(typed.prefix(renameLimit)) }
            }
            .accessibilityLabel(renameLabel)
            .onAppear { if draft.isEmpty { draft = String(item.who.prefix(renameLimit)) } }
    }

    private func startRename(_ item: TerminalTabItem) {
        draft = String(item.who.prefix(renameLimit))
        desk.renaming = item.id
        desk.question = nil
        onRenaming(true)
        DispatchQueue.main.async { renameFocused = true }
    }

    private func commitRename() {
        guard let id = desk.renaming else { return }
        let typed = draft
        endRename()
        onRename(id, typed)
    }

    private func endRename() {
        desk.renaming = nil
        renameFocused = false
        onRenaming(false)
    }

    // MARK: past the end

    private var more: some View {
        let out = hidden
        return Menu {
            ForEach(out) { item in
                Button(item.label) {
                    desk.forgetRefusal(item.id)
                    desk.reveal(item.id)
                    onSelect(item.id)
                }
            }
        } label: {
            Text(TerminalTabWords.more(out.count))
                .lookFont(.detail, .semibold)
                .foregroundStyle(out.contains { $0.face == .needsYou } ? Look.needsYou : Look.muted)
        }
        .menuStyle(.borderlessButton)
        .fixedSize()
        .frame(height: 32)
        .clickable()
        .accessibilityLabel("\(out.count) more terminals")
    }

    @ViewBuilder
    private func plus(_ newTab: TerminalTabNewTab) -> some View {
        switch newTab {
        case .button(let label, let busy, let press):
            Button(action: press) { plusFace(busy) }
                .buttonStyle(.plain)
                .disabled(busy)
                .clickable(!busy)
                .frame(height: 32)
                .accessibilityLabel(label)
        case .menu(let label, let title, let busy, let choices, let caveat):
            Menu {
                Section(title) {
                    ForEach(Array(choices.enumerated()), id: \.offset) { _, choice in
                        Button(choice.title, action: choice.press)
                    }
                    if !caveat.isEmpty { Text(caveat) }
                }
            } label: {
                plusFace(busy)
            }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize()
            .disabled(busy)
            .clickable(!busy)
            .frame(height: 32)
            .accessibilityLabel(label)
        }
    }

    private func plusFace(_ busy: Bool) -> some View {
        Text(busy ? "\u{2026}" : "+")
            .lookFont(.strong)
            .foregroundStyle(Look.accent)
            .frame(width: 24, height: 24)
            .contentShape(Rectangle())
    }
}
