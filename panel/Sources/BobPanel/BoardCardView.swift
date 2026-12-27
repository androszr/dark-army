import SwiftUI

extension BoardCard {
    /// The score as every board form writes it, "P" keeping it apart from a
    /// place in line. "" is a card nobody scored; "0" is a score.
    var scoreWords: String { priority.isEmpty ? "" : "P\u{00A0}\(priority)" }
    var scoreSpoken: String { priority.isEmpty ? "" : "priority \(priority)" }
}

/// A line's title, then what stands before the state, then the state: the
/// shorter of title and state is drawn whole and the other gets the rest.
/// Neither may take `maxWidth: .infinity`: two such halves cut a title
/// beside an empty half row (27 Dec 2026).
struct BoardLineRoom<Title: View, Middle: View, Words: View>: View {
    /// Short states share this column; it gives way in a narrow row.
    var stateColumn: CGFloat = 112
    /// Where a state shorter than its column stands in it.
    var stateAlignment: Alignment = .leading
    @ViewBuilder var title: Title
    @ViewBuilder var middle: Middle
    @ViewBuilder var state: Words

    var body: some View {
        HStack(spacing: 0) {
            title
            Spacer(minLength: 8).layoutPriority(-1)
            middle
            ZStack(alignment: stateAlignment) {
                Color.clear.frame(maxWidth: stateColumn, maxHeight: 1)
                state
            }
        }
    }
}

/// The ground every one-line row stands on: its height, its inset, its fill
/// and the hairline under it.
struct BoardLineGround<Fill: View>: ViewModifier {
    /// A row of several lines is as tall as they are.
    var tall = false
    @ViewBuilder var fill: Fill

    func body(content: Content) -> some View {
        content
            .padding(.horizontal, 6)
            .frame(minHeight: BoardCardView.lineHeight,
                   maxHeight: tall ? nil : BoardCardView.lineHeight)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background { fill }
            .overlay(alignment: .bottom) {
                Rectangle().fill(Look.line).frame(height: 1)
            }
    }
}

/// One card on the board: what it waits for, its title, its state in words,
/// and its one button (`docs/panel-window-contract.md`, *A card says one
/// state*). Everything else a card can do is in `BoardCardMenu`, behind a
/// right-click or the three dots, and everything else it says is in the card
/// window.
///
/// The state's words are `CardStateRule`'s, the phone's rule byte for byte,
/// and the button is `CardMainVerb`'s. Nothing here decides either.
struct BoardCardView: View {
    /// Held for the presses, **not observed**: a card redraws when its own
    /// inputs below differ, never because the client published a frame about
    /// somebody else.
    let client: DaemonClient
    /// Held for the presses, **not observed** — the client's rule. What the
    /// face reads from it arrives as `facts`.
    let state: BoardState
    /// This card's slice of `BoardState` (`BoardTileFacts`).
    let facts: BoardTileFacts
    let card: BoardCard
    /// The board-wide facts this face reads (`BoardChrome`), as a value.
    let chrome: BoardChrome
    /// Tile or one line (`BoardRowDensity.Face`). Tile unless the row is
    /// compact.
    var face: BoardRowDensity.Face = .tile
    /// Draws the card as if the pointer were on it; for a picture only.
    var drawsHover = false

    /// Whether the pointer is on the card. Held, **not observed**: only the
    /// two pieces that show it (`CardHoverReveal`, `CardHoverFill`) redraw,
    /// so a board scrolled under a still pointer rebuilds no tile.
    @State private var pointer = CardPointer()
    /// The keyboard is on Jump or the three dots, so they are drawn.
    @FocusState private var slotFocus: Bool
    /// Under an agent's detail the board is covered: its tile leaves the
    /// focus chain (`keyboardClaimsSuppressed`).
    @Environment(\.keyboardClaimsSuppressed) private var keyboardSuppressed
    /// Reduce Motion, for the reveal ring and the delete fade.
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var actions: BoardCardActions {
        BoardCardActions(state: state, client: client)
    }
    private var reading: CardStateReading { facts.reading }
    private var calling: Bool { reading.tone == .needsYou }
    private var isDeleting: Bool { facts.deleting }

    /// A line's height: one row of type with room to press.
    static let lineHeight: CGFloat = 28
    /// The room the jump and the three dots always keep, so hovering moves
    /// nothing.
    static let hoverSlot: CGFloat = 48
    /// The least the state's words keep beside the button.
    static let stateRoom: CGFloat = 130
    /// A line's button column, so project and state stand in columns.
    static let verbColumn: CGFloat = 124

    #if DEBUG
    /// How many times any tile's `body` ran — the redraw tests' probe
    /// (`BoardScrollRedrawTests`). Debug builds only.
    @MainActor static var bodyEvaluations = 0
    /// The ids whose last drawn face was asking a question.
    @MainActor static var askDrawn: Set<String> = []
    /// The ids whose last drawn face was the drag-targeted one.
    @MainActor static var dropTargetedDrawn: Set<String> = []
    /// The ids whose last drawn face offered its button.
    @MainActor static var verbDrawn: Set<String> = []
    #endif

    var body: some View {
        #if DEBUG
        Self.bodyEvaluations += 1
        if facts.ask != nil { Self.askDrawn.insert(card.id) } else { Self.askDrawn.remove(card.id) }
        if facts.dropTargeted { Self.dropTargetedDrawn.insert(card.id) } else { Self.dropTargetedDrawn.remove(card.id) }
        if facts.verb != nil && !facts.ticking { Self.verbDrawn.insert(card.id) } else { Self.verbDrawn.remove(card.id) }
        #endif
        return Group {
            if face == .line { lineFace } else { tileFace }
        }
        .onHover { pointer.note($0) }
        .opacity(isDeleting ? 0.45 : 1)
        // Nothing on a card that is going anywhere is worth pressing.
        .allowsHitTesting(!isDeleting)
        .overlay {
            if isDeleting {
                AgentChatterView(.line, wait: .deleting, seed: card.id,
                                 spoken: "Deleting this card")
                    .id(card.id)
                    .padding(.horizontal, 10)
            }
        }
        .animation(Motion.animation(.easeOut(duration: 0.15), reduced: reduceMotion),
                   value: isDeleting)
    }

    // MARK: - The words

    /// The state as the card says it: the held word, a press just made, else
    /// the rule's reading. A card that calls for the person says the detail
    /// here, its short words standing above. The group's name stands last:
    /// the end is what a narrow row cuts.
    func stateWords(at now: Date = Date()) -> String {
        var parts: [String] = []
        if facts.starting && reading.kind != .starting {
            parts.append("Starting")
        } else if facts.refiningPressed && reading.kind != .planning {
            parts.append("Planning")
        } else if calling {
            let detail = facts.detail(card, at: now)
            if !detail.isEmpty { parts.append(detail) }
        } else {
            parts.append(reading.short)
        }
        if !reading.timeLeft.isEmpty { parts.append(reading.timeLeft) }
        if !facts.epicName.isEmpty { parts.append(facts.epicName) }
        return parts.joined(separator: " \u{00B7} ")
    }

    /// The caret a card wears while a session is being brought to it.
    private var waitingCaret: AgentChatter.Wait? {
        if facts.starting || reading.kind == .starting { return .starting }
        if facts.refiningPressed || reading.kind == .planning { return .refining }
        return nil
    }

    /// What VoiceOver hears: title, score, project, state, time left, refusal.
    var spoken: String {
        var parts = [card.title.isEmpty ? "untitled" : card.title]
        if !card.scoreSpoken.isEmpty { parts.append(card.scoreSpoken) }
        if !card.project.isEmpty { parts.append(card.project) }
        if !facts.epicName.isEmpty { parts.append(facts.epicName) }
        parts.append(reading.short)
        let detail = facts.detail(card, at: Date())
        if !detail.isEmpty { parts.append(detail) }
        if !reading.timeLeft.isEmpty { parts.append(reading.timeLeft) }
        if let held = facts.held { parts.append(held.words) }
        if !facts.refusal.isEmpty { parts.append(facts.refusal) }
        if facts.ticking { parts.append(facts.ticked ? "selected" : "not selected") }
        return parts.joined(separator: ", ")
    }

    // MARK: - The tile

    private var tileFace: some View {
        VStack(alignment: .leading, spacing: 4) {
            LookCard(needsYou: calling) {
                VStack(alignment: .leading, spacing: 6) {
                    words
                    stateRow
                        .modifier(CardAskPopover(question: facts.ask, actions: actions))
                }
            }
            .overlay { ring }
            .overlay(alignment: .topLeading) {
                // Outside the layout: inline it narrowed every title in the
                // row the moment select mode began (28 Sep 2026).
                if facts.ticking {
                    BoardTickBox(ticked: facts.ticked) { pressCard() }
                        .padding(3)
                        .background(RoundedRectangle(cornerRadius: 3).fill(Look.card))
                        .offset(x: -6, y: -6)
                }
            }
            .contentShape(Rectangle())
            .onTapGesture { pressCard() }
            .clickable(!isDeleting)
            .focusable(!keyboardSuppressed, interactions: .activate)
            .reportsKeyboardFocus(keys: [.return, .space],
                                  onPress: isDeleting ? nil : { open() })
            refusalRow
        }
    }

    /// Who, what and the button on one row; where the tile is too narrow to
    /// read the state beside them (a board pane under its usual width), the
    /// button takes a row of its own rather than cutting the words.
    private var stateRow: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 6) {
                badge
                portrait(size: 18)
                stateLine
                    .frame(minWidth: Self.stateRoom, idealWidth: Self.stateRoom,
                           maxWidth: .infinity, alignment: .leading)
                trailing
            }
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 6) {
                    badge
                    portrait(size: 18)
                    stateLine
                        .frame(minWidth: 0, idealWidth: 0, maxWidth: .infinity,
                               alignment: .leading)
                }
                HStack(spacing: 6) {
                    Spacer(minLength: 0)
                    trailing
                }
            }
            // A column at its narrowest: the marks and the button each get a
            // row of their own.
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 6) {
                    badge
                    portrait(size: 18)
                    stateLine
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                hoverControls.frame(maxWidth: .infinity, alignment: .trailing)
                verbButton.frame(maxWidth: .infinity, alignment: .trailing)
            }
        }
    }

    /// The two hover marks and the card's button.
    @ViewBuilder private var trailing: some View {
        hoverControls
        verbButton
    }

    /// The waiting line, the title and the bar: one spoken element, the
    /// card's own.
    private var words: some View {
        VStack(alignment: .leading, spacing: 6) {
            if calling {
                HStack(spacing: 5) {
                    Image(systemName: "hand.raised.fill")
                        .accessibilityHidden(true)
                    Text(reading.short)
                        .lineLimit(1)
                }
                .lookFont(.detail, .semibold)
                .foregroundStyle(Look.needsYou)
            }
            titleText(lines: 2)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
            if let progress = reading.progress {
                LookProgressBar(value: progress, spoken: reading.timeLeft)
            }
        }
        .modifier(CardSpoken(card: card, label: spoken, actions: actions, open: open))
    }

    /// The keyboard's card and the picked ones wear the same ring.
    private var marked: Bool { facts.chosen || facts.ticked }

    private var ring: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        return shape
            .strokeBorder(Look.accent, lineWidth: marked || facts.revealed ? 2 : 1)
            .opacity(facts.revealed || facts.dropTargeted || marked ? 1 : 0)
            .shadow(color: Look.accent.color(.dark, moreContrast: false)
                        .opacity(facts.revealed ? 0.45 : 0),
                    radius: facts.revealed ? 16 : 0)
            .allowsHitTesting(false)
            .animation(Motion.animation(.easeOut(duration: 0.25), reduced: reduceMotion),
                       value: facts.revealed)
    }

    // MARK: - The line

    /// The same facts in one row, in a compact row (`BoardRowDensity`).
    private var lineFace: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 8) {
                if facts.ticking {
                    BoardTickBox(ticked: facts.ticked) { pressCard() }
                        .frame(width: 14)
                }
                portrait(size: 18)
                    .frame(width: 24)
                BoardLineRoom {
                    HStack(spacing: 6) {
                        titleText(lines: 1)
                            .modifier(BoardFrameReport(key: "title:\(card.id)"))
                        if calling {
                            // The words whole, or the hand alone; the
                            // title's hover text and VoiceOver keep them.
                            ViewThatFits(in: .horizontal) {
                                Label(reading.short, systemImage: "hand.raised.fill")
                                    .lineLimit(1)
                                Image(systemName: "hand.raised.fill")
                            }
                            .lookFont(.detail, .semibold)
                            .foregroundStyle(Look.needsYou)
                            .modifier(BoardFrameReport(key: "needs:\(card.id)"))
                        }
                    }
                } middle: {
                    if facts.showsProjectChip && !card.project.isEmpty {
                        // Where room is short the name goes first and its
                        // two letters stay.
                        ViewThatFits(in: .horizontal) {
                            HStack(spacing: 5) {
                                badge
                                Text(card.project)
                                    .lookFont(.detail)
                                    .foregroundStyle(Look.muted)
                                    .lineLimit(1)
                                    .truncationMode(.middle)
                            }
                            .frame(width: 130, alignment: .leading)
                            badge
                        }
                        .modifier(BoardFrameReport(key: "project:\(card.id)"))
                        .padding(.trailing, 8)
                    }
                } state: {
                    stateLine
                        .modifier(BoardFrameReport(key: "state:\(card.id)"))
                }
                .modifier(CardSpoken(card: card, label: spoken, actions: actions, open: open))
                hoverControls
                // The spacer keeps the column where a card has no button.
                HStack(spacing: 0) {
                    Spacer(minLength: 0)
                    verbButton
                }
                .frame(minWidth: 0, idealWidth: Self.verbColumn,
                       maxWidth: Self.verbColumn, alignment: .trailing)
                .modifier(CardAskPopover(question: facts.ask, actions: actions))
            }
            .modifier(BoardLineGround {
                if facts.dropTargeted {
                    Rectangle().fill(Look.accentSoft)
                } else if calling {
                    Rectangle().fill(Look.needsSoft)
                } else {
                    CardHoverFill(pointer: pointer, always: drawsHover)
                }
            })
            .overlay(alignment: .top) {
                // A release on a line lands before it; the bar says where.
                if facts.dropTargeted {
                    Rectangle().fill(Look.accent).frame(height: 2)
                }
            }
            .overlay {
                if facts.revealed || marked {
                    Rectangle().strokeBorder(Look.accent, lineWidth: 2)
                        .allowsHitTesting(false)
                }
            }
            .contentShape(Rectangle())
            .onTapGesture { pressCard() }
            .clickable()
            .focusable(!keyboardSuppressed, interactions: .activate)
            .reportsKeyboardFocus(keys: [.return, .space],
                                  onPress: { open() })
            refusalRow
                .padding(.leading, 40)
        }
    }

    // MARK: - Pieces

    /// The title; resting the pointer on it shows it whole, and on a line
    /// what a narrow one leaves out: what it needs and its project.
    private func titleText(lines: Int) -> some View {
        let title = card.title.isEmpty ? "untitled" : card.title
        var whole = [title]
        if lines == 1 {
            if calling { whole.append(reading.short) }
            if facts.showsProjectChip && !card.project.isEmpty { whole.append(card.project) }
        }
        return Text(title)
            .lookFont(.body, .semibold)
            .foregroundStyle(Look.text)
            .lineLimit(lines)
            .truncationMode(.tail)
            .help(whole.joined(separator: "\n"))
    }

    private var badge: some View {
        Group {
            if facts.showsProjectChip && !card.project.isEmpty {
                Text(ProjectRailRules.monogram(card.project))
                    .lookFont(.fine, .bold)
                    .foregroundStyle(Look.text)
                    .frame(width: 22, height: 18)
                    .background(RoundedRectangle(cornerRadius: 5, style: .continuous)
                        .fill(Look.raised))
                    .accessibilityHidden(true)
            }
        }
    }

    @ViewBuilder
    private func portrait(size: CGFloat) -> some View {
        if facts.faceSlug.isEmpty {
            Image(systemName: reading.kind.symbol)
                .lookFont(.detail)
                .foregroundStyle(reading.tone.ink)
                .frame(width: size, height: size)
                .accessibilityHidden(true)
        } else {
            LookFace(slug: facts.faceSlug, state: facts.lookState, size: size)
                .accessibilityHidden(true)
        }
    }

    /// The state in words, or a held press's word and the seconds left.
    @ViewBuilder
    private var stateLine: some View {
        if let held = facts.held {
            TimelineView(.periodic(from: held.since, by: 1)) { context in
                Text("\(held.words) \u{00B7} "
                     + "\(LookRules.undoLeft(since: held.since, now: context.date, seconds: BoardUndoOffer.seconds)) s")
                    .monospacedDigit()
                    .lookFont(.detail)
                    .foregroundStyle(Look.text)
                    .lineLimit(1)
                    // The seconds left to take it back are never cut.
                    .fixedSize()
            }
        } else {
            HStack(spacing: 5) {
                if waitingCaret == .starting {
                    AgentChatterView(.caret, wait: .starting, seed: card.id,
                                     spoken: "Starting this card")
                        .id(card.id)
                } else if waitingCaret == .refining {
                    AgentChatterView(.caret, wait: .refining, seed: card.id,
                                     spoken: "Refining this card")
                        .id(card.id)
                }
                if facts.waitingSince > 0 {
                    // The wait grows while nothing else about the card moves.
                    TimelineView(.periodic(
                        from: Date(timeIntervalSince1970: facts.waitingSince), by: 60)) {
                        stateText(stateWords(at: $0.date))
                    }
                } else {
                    stateText(stateWords())
                }
            }
            .accessibilityHidden(true)
        }
    }

    private func stateText(_ words: String) -> some View {
        Text(words)
            .lookFont(.detail)
            .foregroundStyle(calling ? Look.muted : reading.tone.ink)
            .lineLimit(1)
            .truncationMode(.tail)
    }

    /// Jump to terminal and the three dots, in a slot that is always there.
    /// The card's score rests in it, so it takes no room from the words.
    private var hoverControls: some View {
        HStack(spacing: 2) {
            if facts.canJump {
                Button { actions.jump(card) } label: {
                    Image(systemName: "arrow.up.forward")
                        .lookFont(.detail, .semibold)
                        .frame(width: 22, height: 22)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .foregroundStyle(Look.muted)
                .clickable()
                .focused($slotFocus)
                .reportsKeyboardFocus()
                .accessibilityLabel("Jump to terminal")
            }
            Menu {
                BoardCardMenuItems(card: card, actions: actions, via: .menu)
            } label: {
                Image(systemName: "ellipsis")
                    .lookFont(.detail, .semibold)
                    .frame(width: 22, height: 22)
            }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize()
            .clickable()
            .focused($slotFocus)
            .accessibilityLabel("More card actions")
        }
        .frame(width: Self.hoverSlot, alignment: .trailing)
        .modifier(CardHoverReveal(pointer: pointer, always: drawsHover,
                                  focused: slotFocus,
                                  resting: card.scoreWords))
    }

    /// The card's one button, outlined, in `CardVerbWords`' words.
    @ViewBuilder
    private var verbButton: some View {
        if let verb = facts.verb, !facts.ticking {
            let word = CardMainVerb.word(verb)
            LookVerbButton(verb: LookVerb(
                id: BoardCardActions.pressID(card.id, word.rawValue),
                title: CardVerbWords.title(word), role: .outlined,
                spoken: CardVerbWords.title(word) + ", " + card.title,
                action: { actions.press(word, card, via: .tile) }),
                size: .small)
                .fixedSize()
                .clickable()
                .reportsKeyboardFocus()
        }
    }

    /// The daemon's words for the press it turned down, under the card.
    @ViewBuilder
    private var refusalRow: some View {
        if !facts.refusal.isEmpty {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(facts.refusal)
                    .lookFont(.detail)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                if facts.offersRetry {
                    Button("Try again") { actions.retry(card) }
                        .buttonStyle(.look(.plain, .small))
                        .clickable()
                        .reportsKeyboardFocus()
                }
                Button { actions.putAway(card.id) } label: {
                    Image(systemName: "xmark")
                        .lookFont(.fine, .bold)
                        .frame(width: 18, height: 18)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .foregroundStyle(Look.muted)
                .clickable()
                .reportsKeyboardFocus()
                .accessibilityLabel("Put the reason away")
            }
            .padding(.horizontal, 8)
        }
    }

    // MARK: - Presses

    private func open() {
        state.disarm()
        state.pick.choose(card.id)
        state.openEditor(card, client: client)
    }

    /// A click opens the card's window and leaves the keyboard on it. With ⌘ or
    /// ⇧, or where the column draws tick boxes, it picks the card.
    private func pressCard() {
        state.disarm()
        if !state.picks(card.id, NSEvent.modifierFlags) { open() }
    }

    /// The label rule, pure so a test can hold it. `""` for the tool is the
    /// unassigned placeholder and a model beside it would be a claim about
    /// nobody.
    ///
    /// The model's own `<tool>-` prefix is dropped, because the chip has just
    /// said it: a pinned id on a 260pt card came out as
    /// `claude · claude-opus-5[1m]`, whose first two thirds are the same word
    /// twice. Display only — the stored value and everything sent to the
    /// daemon is the full id.
    ///
    /// **Only when a family name survives the cut**, which is why the rest is
    /// required to start with a letter: `claude-opus-5` → `opus-5` still says
    /// which model it is, while `grok-4.5` → `4.5` is a bare version number
    /// that names nothing, and losing the word is worse than repeating it.
    ///
    /// The card's effort, when it names one, follows as ` · <effort>`
    /// (`claude · opus · high`); Default adds nothing, so a card from before
    /// the setting reads exactly as it did.
    static func toolChipLabel(tool: String, model: String,
                              effort: String = "") -> String {
        if tool.isEmpty { return "assign…" }
        var label = tool
        if !model.isEmpty {
            var shown = model
            if shown.hasPrefix(tool + "-") {
                let rest = shown.dropFirst(tool.count + 1)
                if rest.first?.isLetter == true { shown = String(rest) }
            }
            label = tool + " · " + shown
        }
        if !effort.isEmpty { label += " · " + effort }
        return label
    }
}

/// The box that picks a card for a step with others.
struct BoardTickBox: View {
    let ticked: Bool
    let press: () -> Void

    var body: some View {
        Button(action: press) {
            Image(systemName: ticked ? "checkmark.square.fill" : "square")
                .lookFont(.detail, .semibold)
                .foregroundStyle(ticked ? Look.accent : Look.muted)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel("Pick this card")
        .accessibilityValue(ticked ? "selected" : "not selected")
    }
}

/// Whether the pointer is on one card, as its own object so the card's body
/// never reads it.
@MainActor
final class CardPointer: ObservableObject {
    @Published private(set) var on = false

    func note(_ hovering: Bool) {
        if on != hovering { on = hovering }
    }
}

/// Jump and the three dots, shown under the pointer or the keyboard; the
/// card's score stands in their place the rest of the time.
private struct CardHoverReveal: ViewModifier {
    @ObservedObject var pointer: CardPointer
    let always: Bool
    let focused: Bool
    let resting: String

    func body(content: Content) -> some View {
        content
            .opacity(pointer.on || always || focused ? 1 : 0)
            .allowsHitTesting(pointer.on || always)
            .overlay(alignment: .trailing) {
                if !resting.isEmpty && !(pointer.on || always || focused) {
                    Text(resting)
                        .lookFont(.fine)
                        .monospacedDigit()
                        .foregroundStyle(Look.muted)
                        .fixedSize()
                        .allowsHitTesting(false)
                        .accessibilityHidden(true)
                }
            }
    }
}

/// A line's fill under the pointer.
struct CardHoverFill: View {
    @ObservedObject var pointer: CardPointer
    let always: Bool

    var body: some View {
        if pointer.on || always { Rectangle().fill(Look.card) }
    }
}

/// The card's words as one element: a button that opens it, with the list's
/// entries as its actions.
private struct CardSpoken: ViewModifier {
    let card: BoardCard
    let label: String
    let actions: BoardCardActions
    let open: () -> Void

    func body(content: Content) -> some View {
        content
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(label)
            .accessibilityAddTraits(.isButton)
            .accessibilityAction { open() }
            .accessibilityActions {
                BoardCardMenuItems(card: card, actions: actions, via: .menu, keys: false)
            }
    }
}

/// The card's question, drawn at its button.
struct CardAskPopover: ViewModifier {
    let question: BoardCardAsk?
    let actions: BoardCardActions

    func body(content: Content) -> some View {
        content.lookAsk(Binding(
            get: { question.map { actions.lookAsk($0) } },
            // Only the question this pop-up drew: one closing because a
            // newer question replaced it must not take the newer one.
            set: { if $0 == nil, let question { actions.cancelAsk(question) } }))
    }
}

/// The card's one list, as a menu: the right-click and the three dots in
/// every row. Built when it opens, from the card as it stands then.
struct BoardCardMenuItems: View {
    let card: BoardCard
    let actions: BoardCardActions
    let via: CardVia
    /// Whether each entry names its key; the spoken actions do not.
    var keys = true

    var body: some View {
        ForEach(actions.menu(card)) { entry in
            if entry.id == "moveTo" || entry.id == "copyTitle" || entry.danger { Divider() }
            row(entry)
        }
    }

    private func row(_ entry: BoardCardMenu.Entry) -> AnyView {
        if !entry.children.isEmpty {
            return AnyView(Menu {
                ForEach(entry.children) { row($0) }
            } label: {
                label(entry)
            })
        }
        if entry.ticked || entry.id == "startWhenPlanned" {
            return AnyView(Toggle(isOn: Binding(
                get: { entry.ticked },
                set: { _ in press(entry) })) { label(entry) })
        }
        return AnyView(Button(role: entry.danger ? .destructive : nil) {
            press(entry)
        } label: {
            label(entry)
        })
    }

    @ViewBuilder
    private func label(_ entry: BoardCardMenu.Entry) -> some View {
        if let symbol = entry.symbol {
            Label { words(entry) } icon: { Image(systemName: symbol) }
        } else {
            words(entry)
        }
    }

    /// The key is drawn as words, never bound: a list that is closed must
    /// answer no key.
    private func words(_ entry: BoardCardMenu.Entry) -> Text {
        guard keys, let key = entry.key else { return Text(entry.title) }
        return Text(entry.title) + Text("   " + key).foregroundStyle(Look.muted)
    }

    private func press(_ entry: BoardCardMenu.Entry) {
        if let act = entry.act { actions.perform(act, card, via: via) }
    }
}

/// A tile redraws when what it draws differs: its card, the board-wide
/// chrome and its `BoardTileFacts`. The client and the state are the same
/// objects for every tile and are held for the presses, so they take no part
/// (`.equatable()` at the call site).
extension BoardCardView: Equatable {
    static func == (a: BoardCardView, b: BoardCardView) -> Bool {
        a.card == b.card && a.chrome == b.chrome && a.facts == b.facts
            && a.face == b.face
    }
}

/// The running preparation's step line: the daemon's own `line`, plus the
/// setup step's running time through `PrepareClock` while the window is on
/// screen (`client.visible`, the `InboxView` gate). A leaf, so only a
/// preparing card observes the client; the tile itself still observes nothing.
struct PrepareStepLine: View {
    let prep: WorktreePrepare
    @ObservedObject var client: DaemonClient
    let font: Font

    var body: some View {
        if prep.stepStartedAt > 0, !prep.failed, client.visible {
            TimelineView(Clocks.SecondHand()) { context in
                text(now: context.date.timeIntervalSince1970)
            }
        } else if prep.stepStartedAt > 0, !prep.failed {
            text(now: Date().timeIntervalSince1970)
        } else {
            text(now: 0)
        }
    }

    private func text(now: Double) -> some View {
        Text(PrepareClock.line(prep.line, running: !prep.failed,
                               startedAt: prep.stepStartedAt, now: now))
            .font(font)
            .monospacedDigit()
            .foregroundStyle(Theme.dim)
            .fixedSize(horizontal: false, vertical: true)
    }
}
