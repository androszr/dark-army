import SwiftUI

// Taking a press back, and asking before one that cannot be taken back.

/// The one held press: it waits `PhoneUndo.seconds` with Undo, then is sent.
/// `VerdictHold` is the timer, so there is one mechanism; the instance is its
/// own, never `.shared`, whose screens drop every held id they do not know
/// (`keep(only:)`).
@MainActor
final class LookPresses: ObservableObject {
    static let shared = LookPresses()

    struct Press: Identifiable, Equatable {
        let id: String
        let words: String
        let since: Date
    }

    @Published private(set) var current: Press?
    private let hold: VerdictHold

    /// Nil makes its own wait.
    init(hold: VerdictHold? = nil) {
        self.hold = hold ?? VerdictHold()
    }

    /// Holds `send` for five seconds. A press about to expire goes at once,
    /// with no Undo; a different press sends the first at once, because only
    /// one Undo can be seen. The same id pressed again is a change of mind:
    /// the held one is dropped unsent and the new one takes its place.
    func press(id: String, words: String, expiresIn: TimeInterval? = nil,
               send: @escaping @MainActor () -> Void) {
        if current?.id == id {
            undo()
        } else {
            flush()
        }
        guard LookRules.undoWait(expiresIn: expiresIn, seconds: PhoneUndo.seconds) > 0 else {
            send()
            return
        }
        current = Press(id: id, words: words, since: Date())
        hold.hold(requestId: id, behavior: "send") { [weak self] in
            if self?.current?.id == id { self?.current = nil }
            send()
        }
    }

    /// The held press is dropped unsent.
    func undo() {
        guard let press = current else { return }
        hold.undo(requestId: press.id)
        current = nil
    }

    /// Sends what is held now: the app is leaving the foreground.
    func flush() {
        current = nil
        hold.flush()
    }
}

/// What is held, how long is left, and Undo where the pressed button was.
struct LookUndoBar: View {
    private let words: String
    private let since: Date
    private let undo: () -> Void
    private let face: String?
    private let wide: Bool
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    /// `wide` is the held card's shape: the face, the words, a draining line
    /// and Undo across the card.
    init(words: String, since: Date, face: String? = nil, wide: Bool = false,
         undo: @escaping () -> Void) {
        self.words = words
        self.since = since
        self.face = face
        self.wide = wide
        self.undo = undo
    }

    var body: some View {
        if wide { card } else { row }
    }

    private var card: some View {
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 10) {
                if let face { LookFace(slug: face, state: .quiet) }
                TimelineView(.periodic(from: since, by: 1)) { context in
                    let left = LookRules.undoLeft(since: since, now: context.date,
                                                  seconds: PhoneUndo.seconds)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(words)
                            .lookFont(.strong)
                            .foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                        Text(left == 1 ? "Sending in 1 second" : "Sending in \(left) seconds")
                            .lookFont(.detail)
                            .monospacedDigit()
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .accessibilityElement(children: .combine)
            }
            TimelineView(.periodic(from: since, by: 0.25)) { context in
                let gone = min(1, max(0, context.date.timeIntervalSince(since) / PhoneUndo.seconds))
                GeometryReader { geo in
                    ZStack(alignment: .leading) {
                        Capsule().fill(Look.raised)
                        Capsule().fill(Look.accent)
                            .frame(width: geo.size.width * (1 - gone))
                    }
                }
                .frame(height: 6)
            }
            .accessibilityHidden(true)
            DecryptButton(action: undo) {
                HStack(spacing: 8) {
                    Image(systemName: "arrow.uturn.backward")
                        .accessibilityHidden(true)
                    Text("Undo")
                }
            }
            .buttonStyle(.look(.plain, wide: true))
            .accessibilityHint("Takes the press back before it is sent")
        }
    }

    private var row: some View {
        AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: Look.Size.gap) {
            VStack(alignment: .leading, spacing: 1) {
                Text(words)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                TimelineView(.periodic(from: since, by: 1)) { context in
                    let left = LookRules.undoLeft(since: since, now: context.date,
                                                  seconds: PhoneUndo.seconds)
                    Text(left == 1 ? "1 second to undo" : "\(left) seconds to undo")
                        .lookFont(.fine)
                        .monospacedDigit()
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(.leading, 10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
            DecryptButton("Undo", action: undo)
                .buttonStyle(.look(.plain))
                .accessibilityHint("Takes the press back before it is sent")
        }
        .frame(minHeight: Look.Size.main)
    }
}

/// One question before something that cannot be taken back.
struct LookAsk: Identifiable {
    let id: String
    var title: String
    var detail: String
    var act: String
    var keep: String
    var perform: () -> Void
}

private struct LookAskSheet: View {
    let ask: LookAsk
    let close: () -> Void
    /// The content's own height, which the sheet opens at.
    @State private var height: CGFloat = 0

    var body: some View {
        ScrollView {
            VStack(spacing: Look.Size.gap) {
                Text(ask.title)
                    .lookFont(.lead)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                Text(ask.detail)
                    .lookFont(.body)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.bottom, 4)
                DecryptButton(ask.act) {
                    close()
                    ask.perform()
                }
                .buttonStyle(.look(.destructive, wide: true))
                .accessibilityHint("Cannot be taken back")
                DecryptButton(ask.keep, action: close)
                    .buttonStyle(.look(.main, wide: true))
            }
            .multilineTextAlignment(.center)
            .padding(.horizontal, Look.Size.edge)
            .padding(.top, 28)
            .padding(.bottom, Look.Size.edge)
            .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { height = $0 }
        }
        .scrollBounceBehavior(.basedOnSize)
        .lookSheet(fitted: height > 0 ? height : nil)
    }
}

private struct LookAskModifier: ViewModifier {
    @Binding var ask: LookAsk?
    @Environment(\.lookOptions) private var options
    @Environment(\.colorScheme) private var scheme

    func body(content: Content) -> some View {
        // Swiping the sheet away clears the question, which means keep.
        content.sheet(item: $ask) { question in
            LookAskSheet(ask: question) { ask = nil }
                .environment(\.lookOptions, options)
                .environment(\.colorScheme, scheme)
                .preferredColorScheme(scheme)
        }
    }
}

extension View {
    func lookAsk(_ ask: Binding<LookAsk?>) -> some View {
        modifier(LookAskModifier(ask: ask))
    }
}
