import SwiftUI

/// The Delivery Agent's and the Scout Agent's window: the Chief Agent's, with
/// the conversation in the middle and this agent's own panel in the Chief
/// column's slot (`docs/panel-window-contract.md`). The button, the keys, the
/// widths, the floating form and the memory are the column's.
enum AgentSide: String {
    case delivery, scout

    init?(_ place: WindowPlace) {
        switch place {
        case .delivery: self = .delivery
        case .scout: self = .scout
        default: return nil
        }
    }

    var place: WindowPlace { self == .scout ? .scout : .delivery }

    var title: String { self == .scout ? "Scouting" : "How the work flows" }

    /// The slot's words on a place: the panel's own, or the Chief column's.
    static func title(at place: WindowPlace) -> String {
        AgentSide(place)?.title ?? "Chief Agent column"
    }

    /// Coming in from another place is one visit; a press while there is none.
    static func visits(_ side: AgentSide, from place: WindowPlace) -> Bool {
        place != side.place
    }

    static let advice = "You can write here. Going through the Chief Agent is the better way."
    static let ask = "Ask the Chief Agent"
}

/// The panel: its name, how old its figures are, and what it holds.
struct AgentSidePanel<Content: View>: View {
    let side: AgentSide
    /// The Scouting page's search and Refresh, which had the toolbar when the
    /// page had the window.
    var page: ScoutingPageState?
    var searchRequest = 0
    var onSearchFocus: (Bool) -> Void = { _ in }
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(spacing: 0) {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 6) {
                    Text(side.title)
                        .lookFont(.body, .semibold)
                        .foregroundStyle(Look.text)
                        .lineLimit(1)
                        .accessibilityAddTraits(.isHeader)
                    if let page { ScoutingFreshness(page: page) }
                    Spacer(minLength: 4)
                    if let page {
                        LookBarGroup([LookBarButton(
                            id: "refresh", symbol: "arrow.clockwise",
                            label: "Refresh — \(WindowCommands.glyph(.refresh))",
                            action: { page.refresh() })])
                    }
                }
                if let page {
                    PageSearchField(page: page.search, focusRequest: searchRequest,
                                    onFocus: onSearchFocus)
                }
            }
            .padding(.horizontal, Look.Size.edge)
            .padding(.vertical, 10)
            .frame(maxWidth: .infinity, alignment: .leading)
            content()
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        }
        .background(Look.canvas)
    }
}

private struct ScoutingFreshness: View {
    @ObservedObject var page: ScoutingPageState

    var body: some View {
        let fresh = page.freshness
        PlaceFreshness(readAt: fresh.readAt, loading: fresh.loading, failed: fresh.failed)
    }
}

/// The middle of either window: the conversation, or one line and an Open
/// button while the agent is not running.
struct StandingPlace<Chat: View>: View {
    let side: AgentSide
    let open: Bool
    let opening: Bool
    let note: String
    let onOpen: () -> Void
    @ViewBuilder let chat: () -> Chat

    private var words: String {
        if opening { return "Opening the \(side.place.title)." }
        return note.isEmpty ? "The \(side.place.title) is not running." : note
    }

    var body: some View {
        if open {
            chat()
        } else {
            VStack(spacing: 10) {
                Text(words)
                    .lookFont(.body)
                    .foregroundStyle(opening || note.isEmpty ? Look.muted : Look.needsYou)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
                LookVerbButton(verb: LookVerb(id: "open", title: "Open the \(side.place.title)",
                                              role: .outlined, action: onOpen))
                    .fixedSize()
                    .disabled(opening)
            }
            .padding(24)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Look.canvas)
        }
    }
}

/// Above the message field in both conversations. It stops nothing.
struct AskChiefAdvice: View {
    let ask: () -> Void

    var body: some View {
        HStack(spacing: 8) {
            Text(AgentSide.advice)
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            LookVerbButton(verb: LookVerb(id: "ask.chief", title: AgentSide.ask,
                                          role: .quiet, action: ask), size: .small)
                .fixedSize()
        }
        .padding(.horizontal, 12)
        .padding(.top, 6)
    }
}
