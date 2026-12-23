import SwiftUI

// The New look window's page: every shared part of the redesign, working, on
// made-up data. It takes values and closures only, so no press here reaches
// anything real. The sample words match the iPhone's page.

/// What the page remembers while its window is open.
@MainActor
final class NewLookState: ObservableObject {
    enum Part: String, CaseIterable {
        case toolbar, buttons, question, messages, undo, look

        var title: String {
            switch self {
            case .toolbar: return "Toolbar"
            case .buttons: return "Buttons"
            case .question: return "Question"
            case .messages: return "Messages"
            case .undo: return "Undo"
            case .look: return "Look"
            }
        }
    }

    static let answers = [
        LookOption(id: "open-meteo", label: "Open-Meteo",
                   detail: "Free, no key", recommended: true),
        LookOption(id: "weatherkit", label: "WeatherKit",
                   detail: "Apple, needs a key", recommended: false),
        LookOption(id: "later", label: "Ask me again after the layout is done",
                   detail: "Cipher keeps building with sample data until then.",
                   recommended: false),
    ]
    static let sampleTokens = [
        LookSearchToken(id: "needs-you", words: "Needs you", needsYou: true),
        LookSearchToken(id: "magpie", words: "magpie"),
    ]
    static let answerPress = "sample-answer"
    static let donePress = "sample-done"

    @Published var part: Part = .toolbar
    @Published var dark: Bool
    @Published var options = LookOptions()
    @Published var alwaysDark: Bool
    @Published var onScreen = true
    @Published var chosen: String?
    @Published var question: LookAsk?
    @Published var cleared = false
    @Published var moved = false
    @Published var search = ""
    @Published var tokens = NewLookState.sampleTokens
    @Published var layout = "cards"
    let presses: LookPresses
    /// Whether the Mac itself is dark; the window's controller answers.
    var systemDark: () -> Bool = { false }

    init(dark: Bool = true, alwaysDark: Bool = false,
         seconds: Double = BoardUndoOffer.seconds) {
        self.dark = dark
        self.alwaysDark = alwaysDark
        presses = LookPresses(seconds: seconds)
    }

    /// The window was opened again: a fresh page.
    func reset(dark: Bool, alwaysDark: Bool) {
        presses.undo()
        self.dark = dark
        self.alwaysDark = alwaysDark
        part = .toolbar
        options = LookOptions()
        chosen = nil
        question = nil
        cleared = false
        moved = false
        search = ""
        tokens = Self.sampleTokens
        layout = "cards"
    }

    /// The *Always dark* switch: off hands the page back to the Mac.
    func switchAlwaysDark(_ value: Bool) {
        alwaysDark = value
        dark = LookDesk.opensDark(alwaysDark: value, systemDark: systemDark())
    }

    func choose(_ option: LookOption) {
        chosen = option.id
        presses.press(id: Self.answerPress, words: "You chose: \(option.label)",
                      counts: nil) {}
    }

    func moveToDone() {
        moved = true
        presses.press(id: Self.donePress, words: "Moving: Weather widget to Done",
                      counts: nil) {}
    }

    /// Only the press that is held is taken back.
    func takeBack() {
        let held = presses.current?.id
        presses.undo()
        if held == Self.answerPress { chosen = nil }
        if held == Self.donePress { moved = false }
    }

    func askToClear() {
        question = LookAsk(
            id: "sample-clear", title: "Clear 9 finished cards?",
            detail: "They leave the board for good. The merged work itself stays.",
            act: "Clear 9 cards", keep: LookWords.keepThem) { [weak self] in
                self?.cleared = true
            }
    }
}

struct NewLookView: View {
    @ObservedObject var state: NewLookState
    @ObservedObject private var presses: LookPresses
    /// False for a picture of the whole page.
    private let scrolls: Bool
    private let setAlwaysDark: (Bool) -> Void

    init(state: NewLookState, scrolls: Bool = true,
         setAlwaysDark: @escaping (Bool) -> Void) {
        self.state = state
        self.presses = state.presses
        self.scrolls = scrolls
        self.setAlwaysDark = setAlwaysDark
    }

    var body: some View {
        VStack(spacing: 0) {
            VStack(alignment: .leading, spacing: 8) {
                Text("A sample page. Nothing here is sent or changed.")
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                LookSegments(
                    items: NewLookState.Part.allCases.map { (id: $0.rawValue, title: $0.title) },
                    choice: Binding(get: { state.part.rawValue },
                                    set: { state.part = NewLookState.Part(rawValue: $0) ?? .toolbar }))
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, Look.Size.edge)
            .padding(.vertical, Look.Size.gap)
            if scrolls {
                ScrollView { content }
                    .overlay(alignment: .bottom) { toast }
            } else {
                content
                toast
            }
        }
        .background(Look.canvas)
        .environment(\.lookOptions, state.options)
        .environment(\.lookOnScreen, state.onScreen)
        .environment(\.colorScheme, state.dark ? .dark : .light)
    }

    @ViewBuilder
    private var toast: some View {
        if let held = presses.current {
            LookUndoToast(press: held, seconds: presses.seconds) { state.takeBack() }
                .padding(.bottom, Look.Size.edge)
        }
    }

    private var content: some View {
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            switch state.part {
            case .toolbar: toolbarPart
            case .buttons: buttonsPart
            case .question: questionPart
            case .messages: messagesPart
            case .undo: undoPart
            case .look: lookPart
            }
        }
        .padding(.horizontal, Look.Size.edge)
        .padding(.bottom, Look.Size.edge)
        .frame(maxWidth: .infinity, alignment: .topLeading)
    }

    private func heading(_ words: String) -> some View {
        Text(words)
            .lookFont(.lead)
            .foregroundStyle(Look.text)
            .padding(.top, 4)
            .accessibilityAddTraits(.isHeader)
    }

    // MARK: - Toolbar

    private var rings: [UsageDialRules.WindowRing] {
        func bar(_ kind: String, _ provider: String, _ label: String,
                 percent: Double, left: Double) -> UsageBar {
            var bar = UsageBar()
            bar.kind = kind
            bar.provider = provider
            bar.shortLabel = label
            bar.title = label
            bar.percent = percent
            bar.resetsAt = Date().timeIntervalSince1970 + left
            return bar
        }
        let claude = bar("session", "claude", "5h", percent: 78, left: 2 * 3600)
        let codex = bar("codex_secondary", "codex", "7d", percent: 41, left: 3 * 86400)
        return [
            .init(dial: .init(id: "claude", provider: "claude", name: "Claude", outer: claude),
                  bar: claude),
            .init(dial: .init(id: "codex", provider: "codex", name: "Codex", outer: codex),
                  bar: codex),
        ]
    }

    private var search: some View {
        LookSearchField(prompt: "Search cards", text: $state.search, tokens: $state.tokens)
    }

    private var ringsPart: some View {
        LookRings(rings: rings, more: 3, openLimits: {}, newTerminal: {})
    }

    private var iconGroups: some View {
        HStack(spacing: 8) {
            LookBarGroup([
                LookBarButton(id: "compose", symbol: "square.and.pencil", label: "New idea") {},
                LookBarButton(id: "column", symbol: "sidebar.right",
                              label: "Chief Agent column", isOn: true) {},
                LookBarButton(id: "more", symbol: "ellipsis.circle", label: "More") {},
            ])
            LookBarGroup([
                LookBarButton(id: "back", symbol: "chevron.left", label: "Back") {},
                LookBarButton(id: "forward", symbol: "chevron.right", label: "Forward") {},
            ])
            LookBarGroup([
                LookBarButton(id: "inspector", symbol: "sidebar.right",
                              label: "Chief Agent is waiting", waiting: true) {},
            ])
        }
    }

    @ViewBuilder
    private var toolbarPart: some View {
        LookCard {
            VStack(spacing: 0) {
                LookToolbar(title: "Board", detail: "24 cards") {
                    LookPillView(pill: LookPill(kind: .needsYou(3)) {})
                    ringsPart
                    iconGroups
                }
                search.padding(.horizontal, Look.Size.gap)
            }
        }
        heading("The pill says")
        HStack(spacing: 10) {
            LookPillView(pill: LookPill(kind: .needsYou(3)) {})
            LookPillView(pill: LookPill(kind: .needsYou(1)) {})
            LookPillView(pill: LookPill(kind: .clear) {})
            LookPillView(pill: LookPill(kind: .notAnswering("As of 12 min ago")) {})
        }
        heading("Rings, icons and search")
        HStack(spacing: 10) {
            ringsPart
            iconGroups
        }
        search
    }

    // MARK: - Buttons

    private static let roles: [(name: String, role: LookButtonStyle.Role)] = [
        ("Start", .main), ("Review & merge", .outlined), ("Later", .plain),
        ("Cancel", .quiet), ("Delete…", .destructive),
    ]

    private func button(_ name: String, _ role: LookButtonStyle.Role,
                        _ size: LookButtonStyle.Size = .regular,
                        key: String? = nil) -> some View {
        LookVerbButton(verb: LookVerb(id: name, title: name, role: role, key: key) {},
                       size: size)
    }

    @ViewBuilder
    private var buttonsPart: some View {
        heading("Roles and sizes")
        ForEach([("Small", LookButtonStyle.Size.small), ("Regular", .regular),
                 ("Large", .large)], id: \.0) { row in
            HStack(spacing: 10) {
                Text(row.0)
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                    .frame(width: 56, alignment: .leading)
                ForEach(Self.roles, id: \.name) { item in
                    button(item.name, item.role, row.1)
                }
            }
        }
        heading("Under the pointer and under the keyboard")
        HStack(spacing: 14) {
            button("Start", .main, key: "⌘↩")
            button("Hover", .plain).environment(\.lookPreview, .hover)
            button("Focus ring", .plain).environment(\.lookPreview, .focus)
        }
        heading("Segments, tags, keys and faces")
        LookSegments(items: [(id: "cards", title: "Cards"), (id: "lines", title: "Lines")],
                     choice: $state.layout)
        HStack(spacing: 8) {
            LookTag(words: "Backlog")
            LookTag(words: "Passed", symbol: "checkmark", tone: .good)
            LookTag(words: "Needs you", symbol: "hand.raised.fill", tone: .needsYou)
            LookTag(words: "Costs money", symbol: "exclamationmark.triangle.fill",
                    tone: .warning)
            LookTag(words: "Failed", symbol: "exclamationmark.circle.fill", tone: .failed)
        }
        HStack(spacing: 8) {
            LookKeys("⌘", "N")
            LookKeys("⌘K")
            LookKeys("↩")
            LookKeys("esc")
        }
        HStack(spacing: 16) {
            face("cipher", .needsYou, "Cipher · waiting for you")
            face("vex", .working, "Vex · building")
            face("mira", .quiet, "Mira · resting")
        }
    }

    private func face(_ slug: String, _ state: LookFace.State, _ words: String) -> some View {
        HStack(spacing: 8) {
            LookFace(slug: slug, state: state)
            Text(words)
                .lookFont(.body)
                .foregroundStyle(Look.text)
        }
    }

    // MARK: - Question

    @ViewBuilder
    private var questionPart: some View {
        LookQuestionCard(
            face: "cipher", who: "Cipher asks", place: "pocket-weather · waiting 4 min",
            question: "Which forecast source should the widget use first?",
            options: NewLookState.answers, chosen: state.chosen, focusOnAppear: true,
            pick: { state.choose($0) }, writeOwn: {}, snooze: {})
            .frame(maxWidth: 520)
        if state.chosen != nil, presses.current == nil {
            LookVerbButton(verb: LookVerb(id: "again", title: "Ask again",
                                          symbol: "arrow.uturn.backward", role: .plain) {
                state.chosen = nil
            })
        }
    }

    // MARK: - Messages

    private func box<Content: View>(@ViewBuilder _ content: () -> Content) -> some View {
        LookCard { content().padding(.vertical, Look.Size.gap) }
            .frame(maxWidth: 420)
    }

    @ViewBuilder
    private var messagesPart: some View {
        HStack(alignment: .top, spacing: Look.Size.gap) {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                heading("Empty")
                box {
                    LookEmptyPage(symbol: "person.2.fill", title: "No agents here",
                                  detail: "Start a card, or open a terminal on your Mac.",
                                  verb: LookVerb(id: "choose", title: "Choose a card",
                                                 role: .outlined) {})
                        .fixedSize(horizontal: false, vertical: true)
                }
                heading("Loading")
                box { LookLoading("Loading the conversation") }
            }
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                heading("Failed")
                box {
                    LookFailed(title: "The plan did not load",
                               detail: "The file moved or Dark Army is not answering.",
                               retry: {}, openLog: {})
                }
                heading("Refused")
                box {
                    VStack(alignment: .leading, spacing: 8) {
                        button("Start", .outlined)
                        LookRefused(words: "The card has no plan yet.", retry: {})
                    }
                }
            }
        }
    }

    // MARK: - Undo and the one question

    @ViewBuilder
    private var undoPart: some View {
        heading("A press you can take back")
        LookVerbButton(verb: LookVerb(id: "done",
                                      title: state.moved ? "Moved to Done" : "Move to Done",
                                      role: .outlined) { state.moveToDone() })
        heading("A press you cannot take back")
        LookVerbButton(verb: LookVerb(id: "clear",
                                      title: state.cleared ? "Cleared. Ask again" : "Clear 9 cards",
                                      role: .destructive) { state.askToClear() })
            .lookAsk($state.question)
        heading("The question it asks")
        LookAskCard(ask: LookAsk(
            id: "still", title: "Clear 9 finished cards?",
            detail: "They leave the board for good. The merged work itself stays.",
            act: "Clear 9 cards", keep: LookWords.keepThem, perform: {}), close: {})
            .lookGlass(in: RoundedRectangle(cornerRadius: Look.Radius.alert, style: .continuous))
    }

    // MARK: - Look

    @ViewBuilder
    private var lookPart: some View {
        LookCard {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                switchRow("Always dark", Binding(get: { state.alwaysDark }, set: { value in
                    state.switchAlwaysDark(value)
                    setAlwaysDark(value)
                }))
                choiceRow("Appearance", ["Dark", "Light"], Binding(
                    get: { state.dark ? "Dark" : "Light" },
                    set: { state.dark = $0 == "Dark" }))
                choiceRow("Bars", ["Glass", "Solid"], Binding(
                    get: { state.options.solidBars ? "Solid" : "Glass" },
                    set: { state.options.solidBars = $0 == "Solid" }))
                switchRow("More contrast", $state.options.moreContrast)
            }
        }
        .frame(maxWidth: 420)
        heading("Colours")
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 130), alignment: .leading)],
                  alignment: .leading, spacing: 8) {
            ForEach(Look.swatches, id: \.name) { swatch in
                HStack(spacing: 8) {
                    let shape = RoundedRectangle(cornerRadius: 7, style: .continuous)
                    shape.fill(swatch.color)
                        .overlay(shape.strokeBorder(Look.line, lineWidth: 1))
                        .frame(width: 22, height: 22)
                    Text(swatch.name)
                        .lookFont(.detail)
                        .foregroundStyle(Look.text)
                }
            }
        }
        heading("Type")
        ForEach(LookType.allCases, id: \.self) { role in
            Text("\(String(describing: role).capitalized) \(Int(role.size))")
                .lookFont(role)
                .foregroundStyle(Look.text)
        }
        Text("git status: the monospaced face, for code only")
            .font(Theme.mono(Look.TypeSize.body))
            .foregroundStyle(Look.text)
    }

    private func switchRow(_ words: String, _ isOn: Binding<Bool>) -> some View {
        HStack {
            Text(words)
                .lookFont(.body)
                .foregroundStyle(Look.text)
            Spacer(minLength: Look.Size.gap)
            Toggle(isOn: isOn) { Text(words) }
                .labelsHidden()
                .toggleStyle(.switch)
                .tint(Look.accent)
                .clickable()
        }
        .frame(minHeight: Look.Size.row)
    }

    private func choiceRow(_ words: String, _ choices: [String],
                           _ choice: Binding<String>) -> some View {
        HStack {
            Text(words)
                .lookFont(.body)
                .foregroundStyle(Look.text)
            Spacer(minLength: Look.Size.gap)
            LookSegments(items: choices.map { (id: $0, title: $0) }, choice: choice)
        }
        .frame(minHeight: Look.Size.row)
    }
}
