import SwiftUI

// The one loading, failed, old and empty state of a fetched page
// (`docs/phone-contract.md`, *A fetched page loads and fails one way*).

enum FetchedState<Value: Equatable>: Equatable {
    case loading, empty
    case failed(reason: String)
    /// `old`: a later read failed; when this copy was read
    /// (`.distantPast` for a held copy whose time is unknown).
    case shown(Value, old: Date?)
}

enum FetchedRule {
    static let noAnswer = "Your Mac did not answer."

    static func failedTitle(_ thing: String) -> String { "\(thing) did not load" }

    /// The Mac's words where it sent any.
    static func reason(_ mac: String) -> String {
        mac.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? noAnswer : mac
    }

    static func next<V: Equatable>(_ now: FetchedState<V>, reply: V?, reason: String,
                                   isEmpty: (V) -> Bool, readAt: Date) -> FetchedState<V> {
        if let reply { return isEmpty(reply) ? .empty : .shown(reply, old: nil) }
        if case .shown(let value, let old) = now { return .shown(value, old: old ?? readAt) }
        return .failed(reason: self.reason(reason))
    }

    static func oldLine(_ readAt: Date, reason: String) -> String {
        let copy: String
        if readAt == .distantPast {
            copy = "An earlier copy."
        } else {
            let format = DateFormatter()
            format.dateFormat = "HH:mm"
            copy = "From \(format.string(from: readAt))."
        }
        return "\(copy) \(self.reason(reason))"
    }
}

/// A page's state with the two things the rule needs beside it.
struct Fetched<Value: Equatable>: Equatable {
    var state: FetchedState<Value> = .loading
    private(set) var readAt = Date.distantPast
    private(set) var reason = ""

    init() {}

    /// A page handed its data, for a picture or a preview.
    init(state: FetchedState<Value>, reason: String = "") {
        self.state = state
        self.reason = reason
    }

    var value: Value? {
        if case .shown(let value, _) = state { return value }
        return nil
    }

    /// *Try again* on a failed page: it reads as loading until the reply.
    mutating func retrying() {
        if case .failed = state { state = .loading; reason = "" }
    }

    /// The last copy draws at once; no line until a read has failed.
    mutating func hold(_ held: Value?, isEmpty: (Value) -> Bool) {
        guard let held, value == nil, !isEmpty(held) else { return }
        state = .shown(held, old: nil)
        readAt = .distantPast
    }

    mutating func take(_ reply: Value?, reason why: String = "",
                       isEmpty: (Value) -> Bool, now: Date = Date()) {
        state = FetchedRule.next(state, reply: reply, reason: why,
                                 isEmpty: isEmpty, readAt: readAt)
        if reply != nil { readAt = now; reason = "" } else { reason = why }
    }

    /// Another subject is on screen: nothing held carries over.
    mutating func reset() { self = Fetched() }
}

struct FetchedPage<Value: Equatable, Content: View>: View {
    private let thing: String
    private let fetched: Fetched<Value>
    private let empty: LookEmptyPage
    private let retry: () -> Void
    private let content: (Value) -> Content

    init(thing: String, state: Fetched<Value>, empty: LookEmptyPage,
         retry: @escaping () -> Void, @ViewBuilder content: @escaping (Value) -> Content) {
        self.thing = thing
        self.fetched = state
        self.empty = empty
        self.retry = retry
        self.content = content
    }

    var body: some View {
        switch fetched.state {
        case .loading:
            VStack(spacing: Look.Size.gap) {
                ForEach(0..<3, id: \.self) { _ in
                    LookCard {
                        Color.clear.frame(height: Look.Size.row)
                    }
                }
            }
            .accessibilityElement(children: .combine)
            .accessibilityLabel("Loading")
        case .failed(let reason):
            LookEmptyPage(symbol: "wifi.slash", title: FetchedRule.failedTitle(thing),
                          detail: reason, verb: tryAgain(.main))
                .frame(minHeight: 280)
        case .empty:
            empty.frame(minHeight: 280)
        case .shown(let value, let old):
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                if let old {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(FetchedRule.oldLine(old, reason: fetched.reason))
                            .lookFont(.detail)
                            .foregroundStyle(Look.warning)
                            .fixedSize(horizontal: false, vertical: true)
                        LookVerbButton(verb: tryAgain(.plain), size: .small)
                    }
                }
                content(value)
            }
        }
    }

    private func tryAgain(_ role: LookButtonStyle.Role) -> LookVerb {
        let why = fetched.reason
        let retry = retry
        return LookVerb(id: "retry", title: "Try again", symbol: "arrow.clockwise",
                        role: role) {
            PhoneAnalytics.shared.retryPressed(refusal: why)
            retry()
        }
    }
}

/// Against a Mac that does not serve a page.
struct FetchedNotYet: View {
    let title: String
    /// The page's own name, in its bar.
    let page: String
    @ObservedObject var client: PhoneClient
    @Environment(\.dismiss) private var dismiss

    private var offered: Bool {
        RebuildRules.offered(section: client.snapshot.rebuild,
                             away: client.via == .relay,
                             awayAllowed: client.snapshot.board.rebuildAwaySupported)
    }

    var body: some View {
        LookEmptyPage(
            symbol: "arrow.triangle.2.circlepath",
            title: "\(title) need a newer Dark Army",
            detail: "The one on your Mac does not have them yet.",
            verb: offered ? LookVerb(id: "rebuild", title: "Rebuild on your Mac",
                                     role: .main) {
                if let url = URL(string: "bobphone://rebuild") {
                    PhoneRouter.shared.open(url)
                }
            } : nil)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Look.canvas)
            .lookBars(top: { LookTopBar(lead: .back { dismiss() }, title: page) },
                      bottom: { EmptyView() })
            .toolbar(.hidden, for: .navigationBar)
    }
}

/// A held press that is not a card's verb: Face ID at the tap when the phone
/// is away, then five seconds with Undo. The closure carries fields and the
/// client, never a view.
@MainActor
enum HeldPress {
    /// False when Face ID was declined: nothing is held.
    static func hold(id: String, words: String, client: PhoneClient,
                     send: @escaping @MainActor () -> Void) async -> Bool {
        if CardPress.isAway(client) {
            guard await CardPress.authorise() else { return false }
        }
        CardPress.presses.press(id: id, words: words, send: send)
        return true
    }

    static func current(_ id: String) -> LookPresses.Press? {
        CardPress.presses.current?.id == id ? CardPress.presses.current : nil
    }

    static func undo(_ id: String, action: String) {
        guard current(id) != nil else { return }
        PhoneAnalytics.shared.undoPressed(action)
        CardPress.presses.undo()
    }
}
