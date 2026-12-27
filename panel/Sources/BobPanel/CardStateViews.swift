import SwiftUI

// A card's state on the first page of its window: one sentence, how far it is
// and the road it came. The words come from `CardStateRule` and
// `CardJourney`; nothing here decides what is happening.

/// The state card: the sentence in its tone, its detail, the bar where there
/// is an estimate, and what stands under it.
struct CardStatePanel<Track: View>: View {
    private let reading: CardStateReading
    private let track: Track

    init(_ reading: CardStateReading, @ViewBuilder track: () -> Track) {
        self.reading = reading
        self.track = track()
    }

    private var ink: LookColor {
        reading.tone == .plain ? Look.text : reading.tone.ink
    }

    var body: some View {
        LookCard(needsYou: reading.tone == .needsYou) {
            VStack(alignment: .leading, spacing: 12) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(reading.headline)
                        .lookFont(.lead)
                        .foregroundStyle(ink)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityAddTraits(.isHeader)
                    if !reading.detail.isEmpty {
                        Text(reading.detail)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                            .textSelection(.enabled)
                    }
                }
                .accessibilityElement(children: .combine)
                if let progress = reading.progress {
                    LookProgressBar(value: progress, spoken: reading.timeLeft)
                }
                if !reading.timeLeft.isEmpty {
                    Text(reading.timeLeft)
                        .lookFont(.fine)
                        .monospacedDigit()
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                track
            }
        }
    }
}

/// The stops of a card's life, or of one run it goes through: across a wide
/// page, down a narrow one. A stop turned down says why.
struct CardRoad: View {
    struct Stop: Identifiable, Equatable {
        let id: Int
        let name: String
        let time: String
        let mark: CardJourney.Mark
        var why: [String] = []
        var checks: [CardJourney.CheckMark] = []
    }

    /// Where the road turns from down to across.
    static let acrossFrom: CGFloat = 760
    static func isWide(_ width: CGFloat) -> Bool { width >= acrossFrom }

    let stops: [Stop]
    let wide: Bool
    let spoken: String
    var title = ""
    var caption = ""

    static func stops(_ steps: [CardJourney.Step],
                      marks: [CardJourney.CheckMark]) -> [Stop] {
        steps.map { step in
            Stop(id: step.id, name: step.stage.spoken, time: CardJourney.timeWords(step),
                 mark: step.mark, why: step.diverted,
                 checks: step.stage == .check ? marks : [])
        }
    }

    static func stops(_ rail: CardJourney.RunRail) -> [Stop] {
        rail.stops.map { stop in
            Stop(id: stop.index, name: stop.label.capitalized,
                 time: CardJourney.stopWords(stop, last: stop.index == rail.stops.count - 1),
                 mark: stop.mark)
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if !title.isEmpty {
                Text(title)
                    .lookFont(.fine, .semibold)
                    .foregroundStyle(Look.muted)
            }
            if wide { across } else { down }
            if !caption.isEmpty {
                Text(caption)
                    .lookFont(.detail)
                    .foregroundStyle(stops.contains { $0.mark == .stopped }
                                     ? Look.warning : Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken + (caption.isEmpty ? "" : ". " + caption))
    }

    private var across: some View {
        HStack(alignment: .top, spacing: 0) {
            ForEach(stops) { stop in
                VStack(spacing: 5) {
                    HStack(spacing: 4) {
                        line(before: stop)
                        dot(stop.mark)
                        line(after: stop)
                    }
                    .frame(height: 14)
                    words(stop, centred: true)
                }
                .frame(maxWidth: .infinity)
            }
        }
    }

    private var down: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(stops) { stop in
                HStack(alignment: .top, spacing: 10) {
                    VStack(spacing: 2) {
                        dot(stop.mark).frame(height: 18)
                        if stop.id != stops.last?.id {
                            Rectangle().fill(lit(after: stop) ? Look.accent : Look.line)
                                .frame(width: 2)
                                .frame(minHeight: 10, maxHeight: .infinity)
                        }
                    }
                    .frame(width: 14)
                    words(stop, centred: false)
                        .padding(.bottom, 8)
                }
                .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    @ViewBuilder
    private func words(_ stop: Stop, centred: Bool) -> some View {
        VStack(alignment: centred ? .center : .leading, spacing: 2) {
            Text(stop.name)
                .lookFont(.detail, stop.mark == .current ? .semibold : .regular)
                .foregroundStyle(stop.mark == .current ? Look.text
                                 : stop.mark == .stopped ? Look.warning : Look.muted)
            if !stop.time.isEmpty {
                Text(stop.time)
                    .lookFont(.fine)
                    .monospacedDigit()
                    .foregroundStyle(Look.muted)
            }
            if !stop.checks.isEmpty { checks(stop.checks) }
            ForEach(stop.why, id: \.self) { why in
                Text(why)
                    .lookFont(.fine)
                    .foregroundStyle(Look.warning)
            }
        }
        .multilineTextAlignment(centred ? .center : .leading)
        .fixedSize(horizontal: false, vertical: true)
        .padding(.horizontal, centred ? 2 : 0)
    }

    /// What the run's own checks came to, six in a line.
    private func checks(_ marks: [CardJourney.CheckMark]) -> some View {
        WrapLayout(spacing: 3, lineSpacing: 3) {
            ForEach(marks) { mark in
                switch mark.tone {
                case .pass: Circle().fill(Look.accent).frame(width: 6, height: 6)
                case .warn: Circle().fill(Look.warning).frame(width: 6, height: 6)
                case .block: Circle().fill(Look.danger).frame(width: 6, height: 6)
                case .skipped:
                    Circle().stroke(Look.muted, lineWidth: 1).frame(width: 6, height: 6)
                case .repair:
                    Text(mark.text).lookFont(.fine).foregroundStyle(Look.warning)
                }
            }
        }
        .frame(maxWidth: 54)
    }

    private func lit(after stop: Stop) -> Bool { stop.mark == .passed && stop.why.isEmpty }

    @ViewBuilder
    private func line(after stop: Stop) -> some View {
        Rectangle().fill(lit(after: stop) ? Look.accent : Look.line)
            .frame(height: 2)
            .opacity(stop.id == stops.last?.id ? 0 : 1)
    }

    @ViewBuilder
    private func line(before stop: Stop) -> some View {
        let at = stops.firstIndex(of: stop) ?? 0
        Rectangle().fill(at > 0 && lit(after: stops[at - 1]) ? Look.accent : Look.line)
            .frame(height: 2)
            .opacity(at == 0 ? 0 : 1)
    }

    @ViewBuilder
    private func dot(_ mark: CardJourney.Mark) -> some View {
        switch mark {
        case .passed: Circle().fill(Look.accent).frame(width: 12, height: 12)
        case .current:
            Circle().strokeBorder(Look.accent, lineWidth: 3).frame(width: 14, height: 14)
        case .stopped: Circle().fill(Look.warning).frame(width: 12, height: 12)
        case .ahead: Circle().fill(Look.line).frame(width: 12, height: 12)
        case .skipped:
            Circle().stroke(Look.line, lineWidth: 1.5).frame(width: 11, height: 11)
        }
    }
}

/// One part of a page: its name and what stands under it, on a card.
struct CardPart<Content: View>: View {
    private let title: String
    private let content: Content

    init(_ title: String, @ViewBuilder content: () -> Content) {
        self.title = title
        self.content = content()
    }

    var body: some View {
        LookCard {
            VStack(alignment: .leading, spacing: 10) {
                Text(title)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .accessibilityAddTraits(.isHeader)
                content
            }
        }
    }
}

/// A plain line of a page.
struct CardLine: View {
    private let words: String
    private let ink: LookColor
    private let style: LookType

    init(_ words: String, ink: LookColor = Look.muted, style: LookType = .detail) {
        self.words = words
        self.ink = ink
        self.style = style
    }

    var body: some View {
        Text(words)
            .lookFont(style)
            .foregroundStyle(ink)
            .fixedSize(horizontal: false, vertical: true)
            .textSelection(.enabled)
    }
}

/// A label and what it says, in one column with its neighbours.
struct CardFact<Value: View>: View {
    static var labelWidth: CGFloat { 124 }
    private let label: String
    private let value: Value

    init(_ label: String, @ViewBuilder value: () -> Value) {
        self.label = label
        self.value = value()
    }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Text(label)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .frame(width: Self.labelWidth, alignment: .leading)
            value.frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// A box a page's words are typed in.
struct CardBox: ViewModifier {
    let on: Bool

    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous)
        content
            .textFieldStyle(.plain)
            .lookFont(.body)
            .foregroundStyle(Look.text)
            .padding(.horizontal, 10)
            .padding(.vertical, 8)
            .background(shape.fill(Look.raised))
            .lookFocusRing(shape, on: on)
    }
}
