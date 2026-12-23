import SwiftUI

/// Profile's **new look** page: every shared part of the redesign, working,
/// on made-up data (`docs/phone-contract.md`, *The new look's shared parts*).
/// It takes no client and no pairing, its presses keep their own wait, and
/// its switches are not saved.
struct NewLookView: View {
    enum Part: String, CaseIterable {
        case ask, act, lists, empty, look

        var title: String { rawValue.prefix(1).uppercased() + rawValue.dropFirst() }
    }

    @Environment(\.dismiss) private var dismiss
    @StateObject private var presses = LookPresses()
    @State private var part: Part
    @State private var options: LookOptions
    @State private var light: Bool
    /// The sample question's chosen answer, until Undo takes it back.
    @State private var chosen: String?
    @State private var question: LookAsk?
    @State private var cleared = false
    /// When the gallery's held bar last started counting.
    @State private var opened = Date()
    @State private var started = false
    private let startAnswer: String?
    private let startAsking: Bool

    /// `answer` opens the page with the sample question just answered, and
    /// `asking` with the one question up: the pictures' two extra states.
    init(part: Part = .ask, options: LookOptions = LookOptions(), light: Bool = false,
         answer: String? = nil, asking: Bool = false) {
        _part = State(initialValue: part)
        _options = State(initialValue: options)
        _light = State(initialValue: light)
        startAnswer = answer
        startAsking = asking
    }

    private var scheme: ColorScheme { light ? .light : .dark }

    private let answers = [
        LookOption(id: "open-meteo", label: "Open-Meteo",
                   detail: "Free, no key. Recommended", recommended: true),
        LookOption(id: "weatherkit", label: "WeatherKit",
                   detail: "Apple, needs a key", recommended: false),
    ]

    var body: some View {
        page
            .lookBars(top: { topBar }, bottom: { bottomBar })
            .background(backdrop)
            .lookAsk($question)
            .environment(\.lookOptions, options)
            .environment(\.colorScheme, scheme)
            .preferredColorScheme(scheme)
            .onAppear {
                PhoneAnalytics.shared.pushOverlay("new_look")
                open()
            }
            .onDisappear { PhoneAnalytics.shared.popOverlay("new_look") }
    }

    private func open() {
        guard !started else { return }
        started = true
        if let startAnswer, let option = answers.first(where: { $0.id == startAnswer }) {
            choose(option)
        }
        if startAsking { askToClear() }
    }

    private var backdrop: some View {
        ZStack {
            Rectangle().fill(Look.canvas)
            Backglow()
        }
        .ignoresSafeArea()
    }

    private struct Backglow: View {
        @Environment(\.self) private var environment

        var body: some View {
            RadialGradient(colors: [Look.glow.color(in: environment), .clear],
                           center: UnitPoint(x: 0.2, y: -0.05),
                           startRadius: 0, endRadius: 420)
                .allowsHitTesting(false)
                .accessibilityHidden(true)
        }
    }

    // MARK: - bars

    private var topBar: some View {
        LookTopBar(lead: .close { dismiss() }, title: "New look",
                   pill: LookPill(kind: .needsYou(3)) { part = .ask })
    }

    @ViewBuilder
    private var bottomBar: some View {
        switch part {
        case .ask: LookActionBar(state: askState)
        case .act: LookActionBar(state: actState)
        case .lists, .empty, .look: EmptyView()
        }
    }

    private var askState: LookBarState {
        if let held = presses.current {
            return .holding(words: held.words, since: held.since, undo: takeBack)
        }
        if chosen != nil {
            return .verbs(main: nil, second: LookVerb(
                id: "again", title: "Ask again", symbol: "arrow.uturn.backward",
                role: .plain) { chosen = nil })
        }
        return .waiting(words: "Choose an answer above", symbol: "hand.raised")
    }

    private var actState: LookBarState {
        if let held = presses.current {
            return .holding(words: held.words, since: held.since, undo: takeBack)
        }
        return .verbs(
            main: LookVerb(id: "start", title: "Start", symbol: "play.fill", role: .main) {
                presses.press(id: "sample-start", words: "Starting: Weather widget") {}
            },
            more: [
                LookVerb(id: "plan", title: "Plan it again", symbol: "hammer.fill",
                         role: .plain) {},
                LookVerb(id: "remove", title: "Remove…", symbol: "trash.fill",
                         role: .destructive) { askToRemove() },
            ])
    }

    private func choose(_ option: LookOption) {
        chosen = option.id
        presses.press(id: "sample-answer", words: "You chose: \(option.label)") {}
    }

    private func takeBack() {
        // Only the answer's own Undo takes the answer back: a held Start
        // leaves an answer already sent as it is.
        let held = presses.current?.id
        presses.undo()
        if held == "sample-answer" { chosen = nil }
    }

    private func askToRemove() {
        question = LookAsk(
            id: "remove", title: "Remove this card?",
            detail: "The sample card leaves the board for good.",
            act: "Remove card", keep: "Keep it") {}
    }

    private func askToClear() {
        question = LookAsk(
            id: "clear", title: "Clear 9 finished cards?",
            detail: "They leave the board for good. The merged work itself stays.",
            act: "Clear 9 cards", keep: "Keep them") { cleared = true }
    }

    // MARK: - parts

    private var page: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                Text("A sample page. Nothing here is sent or changed.")
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                LookSegments(items: Part.allCases.map { (id: $0.rawValue, title: $0.title) },
                             choice: Binding(get: { part.rawValue },
                                             set: { part = Part(rawValue: $0) ?? .ask }))
                switch part {
                case .ask: askPart
                case .act: actPart
                case .lists: listsPart
                case .empty: emptyPart
                case .look: lookPart
                }
            }
            .padding(.horizontal, Look.Size.edge)
            // The top's space is the bar's own (`LookTopBar.fadeTail`).
            .padding(.bottom, Look.Size.gap)
        }
    }

    private func headline(_ words: String) -> some View {
        Text(words)
            .lookFont(.headline)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
    }

    private func heading(_ words: String) -> some View {
        Text(words)
            .lookFont(.lead)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.top, 8)
            .accessibilityAddTraits(.isHeader)
    }

    @ViewBuilder
    private var askPart: some View {
        headline("3 things need you")
        LookQuestionCard(
            face: "cipher", who: "Cipher asks", place: "pocket-weather · waiting 4 min",
            question: "Which forecast source should the widget use first?",
            options: answers, chosen: chosen, pick: choose,
            writeOwn: {
                chosen = "other"
                presses.press(id: "sample-answer", words: "You chose: your own answer") {}
            })
    }

    @ViewBuilder
    private var actPart: some View {
        headline("Buttons")
        LookCard {
            VStack(spacing: Look.Size.gap) {
                LookVerbButton(verb: LookVerb(id: "main", title: "Start", symbol: "play.fill",
                                              role: .main) {}, wide: true)
                LookVerbButton(verb: LookVerb(id: "plain", title: "Chat",
                                              symbol: "text.bubble.fill", role: .plain) {},
                               wide: true)
                LookVerbButton(verb: LookVerb(id: "clear",
                                              title: cleared ? "Cleared. Ask again" : "Clear 9 cards",
                                              role: .destructive) { askToClear() },
                               wide: true)
                LookVerbButton(verb: LookVerb(id: "small", title: "Small",
                                              role: .plain) {}, size: .small)
            }
        }
        heading("The top bar says")
        VStack(alignment: .leading, spacing: 8) {
            LookPillView(pill: LookPill(kind: .needsYou(3)) {})
            LookPillView(pill: LookPill(kind: .clear) {})
            LookPillView(pill: LookPill(kind: .notSent(2)) {})
            LookPillView(pill: LookPill(kind: .away) {})
            LookPillView(pill: LookPill(kind: .notAnswering("As of 12 min ago")) {})
        }
        LookTopBar(lead: .back {}, title: "Questions", detail: "3 waiting",
                   buttons: [LookBarButton(id: "more", symbol: "ellipsis", label: "More") {}])
            .padding(.horizontal, -Look.Size.edge)
        LookTopBar(lead: .menu {},
                   buttons: [LookBarButton(id: "add", symbol: "plus", label: "Add") {}])
            .padding(.horizontal, -Look.Size.edge)
        heading("The action bar holds")
        VStack(spacing: Look.Size.gap) {
            // A preview: it counts its five seconds round again, and Undo
            // starts it over, so it never stands at zero.
            TimelineView(.periodic(from: opened, by: PhoneUndo.seconds)) { context in
                LookActionBar(state: .holding(words: "Merging: Faster trail search",
                                              since: context.date,
                                              undo: { opened = Date() }))
            }
            LookActionBar(state: .waiting(words: "Second in line", symbol: "clock"))
            LookActionBar(state: .refused(
                words: "The Mac did not take it",
                retry: LookVerb(id: "retry", title: "Try again", role: .plain) {}))
            LookActionBar(state: .answers(answers, chosen: nil, pick: { _ in }))
        }
        .padding(.horizontal, -14)
    }

    @ViewBuilder
    private var listsPart: some View {
        headline("Lists")
        LookCard(needsYou: true) {
            VStack(alignment: .leading, spacing: 8) {
                LookRow(symbol: "terminal.fill", title: "Ledger wants to run a command",
                        detail: "trailhead-api · 2 min", opens: {})
                LookTag(words: "Waiting for your answer", tone: .needsYou)
            }
        }
        LookCard {
            VStack(spacing: 0) {
                LookRow(symbol: "checklist", title: "Check the new sign-in by hand",
                        detail: "inkwell · 1 h", opens: {})
                divider
                LookRow(symbol: "gauge.with.dots.needle.50percent", title: "On pace for today",
                        detail: "Claude 34% · Codex 12%", opens: {})
                divider
                LookRow(symbol: "desktopcomputer", title: "Mac is fine",
                        detail: "Plugged in · 23% busy")
            }
        }
        heading("Tags")
        LookCard {
            VStack(alignment: .leading, spacing: 8) {
                LookTag(words: "Backlog")
                LookTag(words: "Passed", symbol: "checkmark", tone: .good)
                LookTag(words: "Needs you", symbol: "hand.raised.fill", tone: .needsYou)
                LookTag(words: "Costs money", symbol: "exclamationmark.triangle.fill",
                        tone: .warning)
            }
        }
        heading("Faces")
        LookCard {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                face("cipher", .needsYou, "Cipher · waiting for you")
                face("vex", .working, "Vex · building")
                face("mira", .quiet, "Mira · resting")
            }
        }
    }

    private var divider: some View {
        Rectangle()
            .fill(Look.line)
            .frame(height: 1)
            .accessibilityHidden(true)
    }

    private func face(_ slug: String, _ state: LookFace.State, _ words: String) -> some View {
        HStack(spacing: Look.Size.gap) {
            LookFace(slug: slug, state: state, size: 46)
            Text(words)
                .lookFont(.body)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private var emptyPart: some View {
        LookEmptyPage(symbol: "person.2.fill", title: "No agents here",
                      detail: "Start a card, or open a terminal on your Mac.",
                      verb: LookVerb(id: "choose", title: "Choose a card",
                                     symbol: "rectangle.stack.fill", role: .main) {})
            .frame(minHeight: 440)
    }

    @ViewBuilder
    private var lookPart: some View {
        headline("Look")
        LookCard {
            VStack(spacing: Look.Size.gap) {
                switchRow("Light", $light)
                switchRow("Solid bars", $options.solidBars)
                switchRow("More contrast", $options.moreContrast)
            }
        }
        heading("Colours")
        LookCard {
            VStack(alignment: .leading, spacing: 8) {
                ForEach(Look.swatches, id: \.name) { swatch in
                    HStack(spacing: Look.Size.gap) {
                        RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous)
                            .fill(swatch.color)
                            .overlay(RoundedRectangle(cornerRadius: Look.Radius.icon,
                                                      style: .continuous)
                                .strokeBorder(Look.subtle, lineWidth: 1))
                            .frame(width: 44, height: 28)
                            .accessibilityHidden(true)
                        Text(swatch.name)
                            .font(Theme.mono(13))
                            .foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
        heading("Type")
        LookCard {
            VStack(alignment: .leading, spacing: 8) {
                ForEach(LookType.allCases, id: \.self) { role in
                    Text("\(String(describing: role).capitalized) \(Int(role.size))")
                        .lookFont(role)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    private func switchRow(_ words: String, _ on: Binding<Bool>) -> some View {
        Toggle(isOn: on) {
            Text(words)
                .lookFont(.strong)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
        }
        .tint(Look.accent.color(scheme, moreContrast: options.moreContrast))
        .frame(minHeight: Look.Size.target)
        .accessibilityLabel(words)
    }
}
