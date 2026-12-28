import SwiftUI

// A card's state on screen: the chip, who and what, the state card with its
// journey dots and the thin bar. The words come from `CardStateRule`; nothing
// here decides what is happening.

extension CardStateTone {
    var tag: LookTag.Tone {
        switch self {
        case .plain: return .plain
        case .good: return .good
        case .needsYou: return .needsYou
        case .warning: return .warning
        }
    }

    var ink: LookColor {
        switch self {
        case .plain: return Look.text
        case .good: return Look.accent
        case .needsYou: return Look.needsYou
        case .warning: return Look.warning
        }
    }
}

struct CardStateChip: View {
    private let reading: CardStateReading

    init(_ reading: CardStateReading) { self.reading = reading }

    var body: some View {
        LookTag(words: reading.short, tone: reading.tone.tag)
    }
}

/// Face or icon, the whole title, the project.
struct CardIdentityRow: View {
    static let faceSize: CGFloat = 52

    private let title: String
    private let project: String
    private let face: String?
    private let faceState: LookFace.State
    private let symbol: String
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    init(title: String, project: String, face: String?, faceState: LookFace.State,
         symbol: String) {
        self.title = title
        self.project = project
        self.face = face
        self.faceState = faceState
        self.symbol = symbol
    }

    var body: some View {
        AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: Look.Size.gap) {
            if let face {
                LookFace(slug: face, state: faceState, size: Self.faceSize)
            } else {
                Image(systemName: symbol)
                    .accessibilityHidden(true)
                    .lookFont(.lead)
                    .foregroundStyle(Look.accent)
                    .frame(minWidth: Self.faceSize, minHeight: Self.faceSize)
                    .background(Circle().fill(Look.card))
                    .lookContrastEdge(Circle())
            }
            VStack(alignment: .leading, spacing: 2) {
                Text(title.isEmpty ? "untitled" : title)
                    .lookFont(.lead)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                if !project.isEmpty {
                    Text(project)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// The thin bar, spoken as words.
struct LookProgressBar: View {
    private let value: Double
    private let spoken: String

    private let fill: LookColor

    init(value: Double, spoken: String, fill: LookColor = Look.accent) {
        self.value = value
        self.spoken = spoken
        self.fill = fill
    }

    var body: some View {
        GeometryReader { room in
            ZStack(alignment: .leading) {
                Capsule().fill(Look.line)
                Capsule().fill(fill)
                    .frame(width: room.size.width * min(max(value, 0), 1))
            }
        }
        .frame(height: 5)
        .accessibilityElement()
        .accessibilityLabel("Progress")
        .accessibilityValue(spoken)
    }
}

/// The dots that say how far a card has come.
struct CardJourneyTrack: View {
    struct Dot: Identifiable, Equatable {
        enum Mark { case passed, current, ahead, stopped }
        let id: Int
        let label: String
        let mark: Mark
    }

    let dots: [Dot]
    let spoken: String
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    static func dots(_ steps: [CardJourney.Step]) -> [Dot] {
        steps.map { step in
            let mark: Dot.Mark
            switch step.mark {
            case .passed: mark = .passed
            case .current: mark = .current
            case .stopped: mark = .stopped
            case .ahead, .skipped: mark = .ahead
            }
            return Dot(id: step.id, label: step.stage.spoken, mark: mark)
        }
    }

    /// A finished card with a branch: Reviewed, Checked, Merged, Live. A stop
    /// marks the dot it stopped on.
    static func mergeDots(_ card: BoardCard, isLive: Bool) -> [Dot] {
        let merged = card.mergeState == "merged"
        let merging = card.mergeState == "merging" || card.mergeState == "queued"
        let reviewed = card.reviewVerdict == "ship" || merged || merging
        var marks: [Dot.Mark] = [
            reviewed ? .passed : (card.reviewRunning || card.reviewMergeRunning
                                  ? .current : .ahead),
            merged ? .passed : (merging ? .current : .ahead),
            merged ? .passed : .ahead,
            isLive ? .passed : .ahead]
        if card.reviewVerdict == "stop" && !merged && card.limitsStop != "approved" {
            marks[0] = .stopped
        }
        if card.mergeState == "checks_failed" { marks[0] = .passed; marks[1] = .stopped }
        if ["conflict", "unsaved", "folder_dirty", "blocked"].contains(card.mergeState) {
            marks[2] = .stopped
        }
        return zip(["Reviewed", "Checked", "Merged", "Live"], marks).enumerated()
            .map { Dot(id: $0.offset, label: $0.element.0, mark: $0.element.1) }
    }

    static func spokenWords(_ dots: [Dot]) -> String {
        dots.map { dot in
            switch dot.mark {
            case .passed: return dot.label + ", passed"
            case .current: return dot.label + ", now"
            case .stopped: return dot.label + ", stopped"
            case .ahead: return dot.label + ", ahead"
            }
        }.joined(separator: ". ")
    }

    /// "Build, step 3 of 5": the whole track in one line at the largest sizes.
    static func line(_ dots: [Dot]) -> String {
        guard !dots.isEmpty else { return "" }
        let at = dots.firstIndex { $0.mark == .current || $0.mark == .stopped }
            ?? dots.lastIndex { $0.mark == .passed } ?? 0
        return "\(dots[at].label), step \(at + 1) of \(dots.count)"
    }

    var body: some View {
        Group {
            if dynamicTypeSize.isAccessibilitySize {
                Text(Self.line(dots))
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                HStack(alignment: .top, spacing: 4) {
                    ForEach(dots) { dot in
                        VStack(spacing: 4) {
                            mark(dot.mark)
                            Text(dot.label)
                                .lookFont(.fine)
                                .foregroundStyle(dot.mark == .ahead ? Look.subtle : Look.muted)
                                .multilineTextAlignment(.center)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .frame(maxWidth: .infinity)
                    }
                }
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken)
    }

    @ViewBuilder
    private func mark(_ mark: Dot.Mark) -> some View {
        switch mark {
        case .passed: Circle().fill(Look.accent).frame(width: 10, height: 10)
        case .current:
            Circle().strokeBorder(Look.accent, lineWidth: 3).frame(width: 12, height: 12)
        case .stopped: Circle().fill(Look.warning).frame(width: 12, height: 12)
        case .ahead: Circle().fill(Look.line).frame(width: 10, height: 10)
        }
    }
}

/// The state card a card opens on: the sentence, its detail, the dots and,
/// while building, the thin bar. A goal card's mission map stands in the
/// dots' place.
struct CardStatePanel<Track: View>: View {
    private let reading: CardStateReading
    private let track: Track

    init(_ reading: CardStateReading, @ViewBuilder track: () -> Track) {
        self.reading = reading
        self.track = track()
    }

    var body: some View {
        LookCard(needsYou: reading.tone == .needsYou) {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(reading.headline)
                        .lookFont(.lead)
                        .foregroundStyle(reading.tone.ink)
                        .fixedSize(horizontal: false, vertical: true)
                    if !reading.detail.isEmpty {
                        Text(reading.detail)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                            .textSelection(.enabled)
                    }
                }
                .accessibilityElement(children: .combine)
                track
                if let progress = reading.progress {
                    LookProgressBar(value: progress, spoken: reading.timeLeft)
                }
                if !reading.timeLeft.isEmpty {
                    Text(reading.timeLeft)
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }
}
