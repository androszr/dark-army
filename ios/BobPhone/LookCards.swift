import SwiftUI

// The new look's content: solid, never glass.

struct LookCard<Content: View>: View {
    private let needsYou: Bool
    private let content: Content

    init(needsYou: Bool = false, @ViewBuilder content: () -> Content) {
        self.needsYou = needsYou
        self.content = content()
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        content
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(Look.Size.edge)
            .background {
                ZStack {
                    shape.fill(Look.card)
                    if needsYou { LookNeedsWash().clipShape(shape) }
                }
            }
            .lookContrastEdge(shape)
    }
}

/// The soft coral that marks a card waiting for the person.
private struct LookNeedsWash: View {
    @Environment(\.self) private var environment

    var body: some View {
        LinearGradient(colors: [Look.needsSoft.color(in: environment), .clear],
                       startPoint: .topLeading, endPoint: .bottomTrailing)
            .allowsHitTesting(false)
            .accessibilityHidden(true)
    }
}

/// A list row: a glyph, a title, a line under it, and a chevron where a press
/// opens something.
struct LookRow: View {
    static let iconSide: CGFloat = 36

    private let symbol: String
    private let title: String
    private let detail: String
    private let opens: (() -> Void)?
    private let face: (slug: String, state: LookFace.State)?
    private let tone: LookTag.Tone
    private let detailInk: LookColor
    private let trailing: String
    private let trailingTone: LookTag.Tone
    private let note: (words: String, putAway: () -> Void)?
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    /// `face` stands in the symbol's place; `tone` colours the symbol.
    /// `trailing` is the row's end word, in the chevron's place. `note` is a
    /// line under the row, pressed to put away (`putAway`). `opens` stays the
    /// only closure parameter: Swift hands an unlabelled trailing closure to
    /// the last one.
    init(symbol: String, title: String, detail: String, opens: (() -> Void)? = nil,
         face: (slug: String, state: LookFace.State)? = nil,
         tone: LookTag.Tone = .good, detailInk: LookColor = Look.muted,
         trailing: String = "", trailingTone: LookTag.Tone = .plain,
         note: (words: String, putAway: () -> Void)? = nil) {
        self.detailInk = detailInk
        self.trailing = trailing
        self.trailingTone = trailingTone
        self.note = note
        self.symbol = symbol
        self.title = title
        self.detail = detail
        self.opens = opens
        self.face = face
        self.tone = tone
    }

    private var ink: LookColor {
        switch tone {
        case .plain: return Look.muted
        case .good: return Look.accent
        case .needsYou: return Look.needsYou
        case .warning: return Look.warning
        }
    }

    private var ground: LookColor {
        switch tone {
        case .plain: return Look.raised
        case .good: return Look.accentSoft
        case .needsYou: return Look.needsSoft
        case .warning: return Look.warningSoft
        }
    }

    var body: some View {
        if let (note, putAway) = note {
            // The note is its own press, outside the row's.
            VStack(alignment: .leading, spacing: 0) {
                row.accessibilityValue(note)
                noteLine(note, putAway: putAway)
            }
        } else {
            row
        }
    }

    @ViewBuilder
    private var row: some View {
        if let opens {
            DecryptButton(action: opens) { content }
                .buttonStyle(.plain)
                .accessibilityHint("Opens")
        } else {
            content
        }
    }

    private func noteLine(_ note: String, putAway: @escaping () -> Void) -> some View {
        DecryptButton(action: putAway) {
            Text(note)
                .lookFont(.detail)
                .foregroundStyle(Look.warning)
                .fixedSize(horizontal: false, vertical: true)
                .multilineTextAlignment(.leading)
                .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                .padding(.leading, dynamicTypeSize.isAccessibilitySize
                    ? 0 : Self.iconSide + Look.Size.gap)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityHint("Puts this away")
    }

    @ViewBuilder
    private var endWord: some View {
        switch trailingTone {
        case .good:
            LookTag(words: trailing, tone: .good)
        case .needsYou:
            Text(trailing)
                .lookFont(.strong)
                .foregroundStyle(Look.needsYou)
                .fixedSize(horizontal: false, vertical: true)
        case .warning:
            Text(trailing)
                .lookFont(.detail)
                .foregroundStyle(Look.warning)
                .fixedSize(horizontal: false, vertical: true)
        case .plain:
            Text(trailing)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    @ViewBuilder
    private var lead: some View {
        if let face {
            LookFace(slug: face.slug, state: face.state, size: 36)
        } else {
            Image(systemName: symbol)
                .accessibilityHidden(true)
                .lookFont(.body, .semibold)
                .foregroundStyle(ink)
                .padding(4)
                .frame(minWidth: Self.iconSide, minHeight: Self.iconSide)
                .background(RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous)
                    .fill(ground))
        }
    }

    private var content: some View {
        AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: Look.Size.gap) {
            lead
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                if !detail.isEmpty {
                    Text(detail)
                        .lookFont(.detail)
                        .foregroundStyle(detailInk)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .multilineTextAlignment(.leading)
            .frame(maxWidth: .infinity, alignment: .leading)
            if !trailing.isEmpty {
                endWord
            } else if opens != nil, !dynamicTypeSize.isAccessibilitySize {
                Image(systemName: "chevron.right")
                    .accessibilityHidden(true)
                    .lookFont(.fine, .semibold)
                    .foregroundStyle(Look.subtle)
            }
        }
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, minHeight: Look.Size.row, alignment: .leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}

/// One answer to a question.
struct LookOption: Identifiable, Equatable {
    let id: String
    var label: String
    var detail: String
    var recommended: Bool

    init(id: String, label: String, detail: String, recommended: Bool) {
        self.id = id
        self.label = label
        self.detail = detail
        self.recommended = recommended
    }
}

struct LookOptionButton: View {
    enum Drawn { case filled, plain, chosen, steppedBack }

    let option: LookOption
    let look: Drawn
    var checked = false
    let action: () -> Void
    @Environment(\.signalOnGlass) private var onGlass

    /// The first recommended option is filled; a second is drawn plain. Once
    /// one is chosen it wears a check mark and the others step back.
    static func look(of option: LookOption, in options: [LookOption],
                     chosen: String?, pickFirst: Bool = false) -> Drawn {
        // Pick, then send: a fill would read as already picked.
        if pickFirst, chosen == nil { return .plain }
        let filled = options.first { $0.recommended }?.id == option.id
        guard let chosen else { return filled ? .filled : .plain }
        if chosen != option.id { return .steppedBack }
        return filled || pickFirst ? .filled : .chosen
    }

    private var ink: LookColor {
        switch look {
        case .filled: return Look.accentInk
        case .plain, .chosen: return Look.text
        case .steppedBack: return Look.muted
        }
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
        let face = DecryptButton(action: action) {
            HStack(spacing: 10) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(option.label)
                        .lookFont(.strong)
                        .fixedSize(horizontal: false, vertical: true)
                    if !option.detail.isEmpty {
                        Text(option.detail)
                            .lookFont(.fine)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .multilineTextAlignment(.leading)
                .frame(maxWidth: .infinity, alignment: .leading)
                if checked {
                    Image(systemName: "checkmark")
                        .accessibilityHidden(true)
                        .lookFont(.strong)
                }
            }
            .foregroundStyle(ink)
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .frame(minHeight: Look.Size.main)
            .background { ground(shape) }
            .contentShape(shape)
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(checked ? .isSelected : [])
        .lookProbe("option." + option.id)
        if look == .filled {
            face
        } else {
            face.lookContrastEdge(shape)
        }
    }

    @ViewBuilder
    private func ground(_ shape: RoundedRectangle) -> some View {
        switch look {
        case .filled: shape.fill(Look.accent)
        case .plain: shape.fill(onGlass ? Look.glassFill : Look.raised)
        case .chosen: shape.fill(Look.accentSoft)
        case .steppedBack: shape.strokeBorder(Look.line, lineWidth: 1)
        }
    }
}

struct LookQuestionCard: View {
    private let face: String
    private let who: String
    private let place: String
    private let question: String
    private let options: [LookOption]
    private let other: String
    private let chosen: String?
    private let pick: (LookOption) -> Void
    private let writeOwn: (() -> Void)?
    private let open: (() -> Void)?
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    /// `open`: the header opens the agent; the answers are never inside it.
    init(face: String, who: String, place: String, question: String,
         options: [LookOption], other: String = "Something else…", chosen: String? = nil,
         pick: @escaping (LookOption) -> Void, writeOwn: (() -> Void)? = nil,
         open: (() -> Void)? = nil) {
        self.face = face
        self.who = who
        self.place = place
        self.question = question
        self.options = options
        self.other = other
        self.chosen = chosen
        self.pick = pick
        self.writeOwn = writeOwn
        self.open = open
    }

    var body: some View {
        LookCard(needsYou: true) {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                LookAskHeader(face: face, who: who, place: place, open: open)
                Text(question)
                    .lookFont(.lead)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                VStack(spacing: 8) {
                    ForEach(options) { option in
                        LookOptionButton(option: option,
                                         look: LookOptionButton.look(of: option, in: options,
                                                                     chosen: chosen),
                                         checked: chosen == option.id) { pick(option) }
                    }
                    if let writeOwn {
                        LookOptionButton(option: LookOption(id: "other", label: other,
                                                            detail: "", recommended: false),
                                         look: chosen == nil || chosen == "other"
                                            ? .plain : .steppedBack,
                                         checked: chosen == "other", action: writeOwn)
                    }
                }
            }
        }
    }
}

/// Who asks and where, on top of an ask card; a press opens the agent.
struct LookAskHeader: View {
    let face: String
    let who: String
    let place: String
    var open: (() -> Void)? = nil
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        if let open {
            DecryptButton(action: open) { row }
                .buttonStyle(.plain)
                .accessibilityHint("Opens the agent")
        } else {
            row
        }
    }

    private var row: some View {
        AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 10) {
            LookFace(slug: face, state: .needsYou)
            VStack(alignment: .leading, spacing: 1) {
                Text(who)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                Text(place)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .multilineTextAlignment(.leading)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
        }
        .contentShape(Rectangle())
    }
}

/// A page with nothing on it, and the one thing to do about that.
struct LookEmptyPage: View {
    static let discSide: CGFloat = 84

    private let symbol: String
    private let title: String
    private let detail: String
    private let verb: LookVerb?

    init(symbol: String, title: String, detail: String, verb: LookVerb? = nil) {
        self.symbol = symbol
        self.title = title
        self.detail = detail
        self.verb = verb
    }

    var body: some View {
        VStack(spacing: 10) {
            Image(systemName: symbol)
                .accessibilityHidden(true)
                .lookFont(.headline, .regular)
                .foregroundStyle(Look.accent)
                .padding(Look.Size.edge)
                .frame(minWidth: Self.discSide, minHeight: Self.discSide)
                .background(Circle().fill(Look.card))
                .lookContrastEdge(Circle())
            Text(title)
                .lookFont(.lead)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            Text(detail)
                .lookFont(.body)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            if let verb {
                LookVerbButton(verb: verb)
                    .padding(.top, Look.Size.gap)
            }
        }
        .multilineTextAlignment(.center)
        .padding(.horizontal, 30)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}
