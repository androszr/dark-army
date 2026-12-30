import SwiftUI

/// **The Chief Agent's two sides, Queue and Chat** (`docs/context-panel.md`):
/// the Mac's own part. The words and counts are `ChiefPaneRules`, the
/// iPhone's file. One side is mounted at a time, never hidden: a mounted chat
/// says it is being read, and a mounted terminal owns the pty's width.
enum ChiefSide: String {
    case queue, chat
}

enum ChiefSideRules {
    /// The number is coral only on the side not chosen, while awake questions
    /// wait, he does not ask (his card is that signal) and Increase Contrast
    /// is off (coral on the track is then unreadable).
    static func coral(calls: Bool, chosen: Bool, asking: Bool, contrast: Bool) -> Bool {
        calls && !chosen && !asking && !contrast
    }

    /// The side a press about a question lands on.
    static func landing(asking: Bool, awake: Int) -> ChiefSide {
        !asking && awake > 0 ? .queue : .chat
    }

    static func badge(_ snapshot: Snapshot) -> ChiefPaneRules.Badge {
        ChiefPaneRules.queue(awake: ChiefQueueRules.awakeCount(snapshot.mission.chiefAsks),
                             snoozed: ChiefQueueRules.snoozedCount(snapshot.mission.chiefAsks),
                             known: snapshot.generatedAt != 0)
    }
}

/// What is half written in his queue and on his own question. It outlives the
/// views, which come and go with the side picked.
@MainActor
final class ChiefQueueDesk: ObservableObject {
    static let shared = ChiefQueueDesk()

    /// By queue item id; dropped only when the id leaves the wire.
    @Published var drafts: [String: String] = [:]
    @Published var picks: [String: [ChiefQueueRules.PartPick]] = [:]
    @Published var refusals: [String: String] = [:]
    /// His own question's typed words, by `Ask.proof`.
    @Published var words: [String: String] = [:]
}

/// The switch itself: Queue with its count on the left, Chat on the right.
struct ChiefSideSwitch: View {
    @ObservedObject var client: DaemonClient
    let asking: Bool
    @ObservedObject private var tabChoice = MissionTabChoice.shared
    @Environment(\.colorSchemeContrast) private var contrast
    @Environment(\.lookOptions) private var options

    var body: some View {
        let badge = ChiefSideRules.badge(client.snapshot)
        var short = badge
        short.rest = ""
        return ViewThatFits(in: .horizontal) {
            segments(badge)
            // Too narrow for the put-off part: the hover and VoiceOver keep it.
            segments(short, hover: ChiefPaneRules.words(badge))
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func segments(_ badge: ChiefPaneRules.Badge, hover: String = "") -> some View {
        let queue = ChiefSide.queue.rawValue
        let coral = ChiefSideRules.coral(
            calls: badge.calls, chosen: tabChoice.chiefSide == .queue, asking: asking,
            contrast: contrast == .increased || options.moreContrast)
        return LookSegments(
            items: [(queue, ChiefPaneRules.queueName),
                    (ChiefSide.chat.rawValue, ChiefPaneRules.chatName)],
            choice: Binding(get: { tabChoice.chiefSide.rawValue },
                            set: { tabChoice.chiefSide = ChiefSide(rawValue: $0) ?? .chat }),
            badges: [queue: badge], coral: coral ? [queue] : [],
            hints: hover.isEmpty ? [:] : [queue: hover])
    }
}

/// The switch over the middle on his own page. Off his page it draws its
/// content alone, which keeps its place in the tree either way.
struct ChiefMiddlePage<Asks: View, Content: View>: View {
    @ObservedObject var client: DaemonClient
    let place: WindowPlace
    /// The dashboard draws over the middle: no queue is mounted there.
    let covered: Bool
    let hasOwnQuestion: Bool
    let onOpenChief: () -> Void
    var onShowNow: (String) async -> String = { _ in "" }
    @ViewBuilder let asks: () -> Asks
    @ViewBuilder let content: () -> Content
    @ObservedObject private var tabChoice = MissionTabChoice.shared

    /// The questions read as a column, however wide the middle is.
    static var questionsWidth: CGFloat { 720 }

    private var onHisPage: Bool {
        ChiefPlacement.chiefSelected(at: place, chosen: tabChoice.selected,
                                     mission: client.snapshot.mission)
    }

    var body: some View {
        VStack(spacing: 0) {
            if onHisPage {
                ChiefSideSwitch(client: client, asking: hasOwnQuestion)
                    .stalePicture(client.link)
                Divider()
            }
            if onHisPage, tabChoice.chiefSide == .queue {
                if covered {
                    Color.clear.frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    queue
                }
            } else {
                content()
            }
        }
        .background(Look.canvas)
    }

    private var queue: some View {
        ScrollView(.vertical) {
            VStack(spacing: 0) {
                ChiefQuestionSlot(client: client, shows: hasOwnQuestion, onOpen: onOpenChief)
                asks()
                ChiefHeldLine(held: client.snapshot.mission.chiefHeld, onShowNow: onShowNow)
            }
            .frame(maxWidth: Self.questionsWidth)
            .frame(maxWidth: .infinity)
        }
        .scrollBounceBehavior(.basedOnSize)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}
