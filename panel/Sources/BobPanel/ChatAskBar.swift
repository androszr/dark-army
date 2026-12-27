import SwiftUI

/// The open question, in the glass bar above the message field
/// (`docs/comm-composer.md`, *The question above the field*). Always in the
/// layout: its height is the largest its content measured within one run of
/// questions, capped (`CommChat.askDockHeight`), so a new question changes the
/// words in place and the messages above never move. For
/// `CommChat.askSettle` after the last ask clears it stays and says the answer
/// went in. The card is solid inside the glass.
struct ChatAskBar<Content: View>: View {
    let hasAsk: Bool
    /// The most of the pane the bar's question may take, its edges included.
    let cap: Double
    let key: String
    @ViewBuilder let content: () -> Content

    @State private var shown = false
    @State private var measured: Double = 0
    @State private var held: Double = 0
    @State private var clearedAt: Double?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    /// What the card and the bar put around the words.
    private static var edges: Double { 2 * Double(Look.Size.gap) + 2 * Double(inset) }
    private static var inset: CGFloat { 6 }

    private var height: Double {
        CommChat.askDockHeight(measured: measured, held: held, cap: max(80, cap - Self.edges))
    }

    private var measuredContent: some View {
        ZStack {
            if hasAsk {
                content().id(key).transition(.opacity)
            } else {
                Text(CommChat.askAnsweredLine)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .transition(.opacity)
            }
        }
        .animation(Motion.animation(.easeInOut(duration: 0.15), reduced: reduceMotion),
                   value: hasAsk ? key : "")
        // The keyboard's ring stands just outside the question.
        .padding(4)
        .background(GeometryReader { geo in
            Color.clear.preference(key: ChatAskHeight.self, value: geo.size.height)
        })
    }

    var body: some View {
        Group {
            if shown || hasAsk {
                LookCard(needsYou: hasAsk) {
                    if height > 0 {
                        ScrollView { measuredContent }
                            .scrollBounceBehavior(.basedOnSize)
                            .frame(height: height)
                    } else {
                        // Before the first measure: size to the content, never
                        // to everything a ScrollView is offered.
                        measuredContent
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .padding(Self.inset)
            }
        }
        .onPreferenceChange(ChatAskHeight.self) { h in
            guard abs(h - measured) > 1 else { return }
            measured = h
            held = max(held, min(h, cap - Self.edges))
        }
        .onChange(of: hasAsk, initial: true) { _, now in
            if now {
                clearedAt = nil
                shown = true
            } else if shown {
                let at = Date().timeIntervalSince1970
                clearedAt = at
                Task { @MainActor in
                    try? await Task.sleep(nanoseconds: UInt64(CommChat.askSettle * 1_000_000_000) + 50_000_000)
                    guard clearedAt == at,
                          !CommChat.askDockShows(hasAsk: hasAsk, clearedAt: at,
                                                 now: Date().timeIntervalSince1970) else { return }
                    shown = false
                    measured = 0
                    held = 0
                    clearedAt = nil
                }
            }
        }
    }
}

private struct ChatAskHeight: PreferenceKey {
    static let defaultValue: Double = 0
    static func reduce(value: inout Double, nextValue: () -> Double) { value = max(value, nextValue()) }
}

/// The question view as a chat places it: its keys rest while the field below
/// has the caret, so a digit, Return or Escape never acts on both, and
/// *Something else…* is written in that field.
struct ChatAskQuestion: View {
    @ObservedObject var handle: FieldHandle
    let ask: Ask
    let parts: [AgentQuestion]
    /// Words sent from the field answer this question.
    let ownWords: Bool
    var jump: (() -> Void)?
    var onHold: (Bool) -> Void = { _ in }

    var body: some View {
        AgentAskView(ask: ask, from: .chat, parts: parts, keyboard: !handle.focused,
                     ownWords: ownWords ? .host { [handle] in handle.focus() } : .hidden,
                     jump: jump, onHold: onHold)
            .equatable()
    }
}
