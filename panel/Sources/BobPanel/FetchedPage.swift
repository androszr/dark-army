import SwiftUI

// The one loading, failed, old and empty state of a fetched page
// (`docs/panel-window-contract.md`, *A fetched page loads and fails one way*).
// The cases, the rule and the holder are the iPhone's
// (`ios/BobPhone/FetchedPage.swift`); the sentences and the view are the Mac's.

enum FetchedState<Value: Equatable>: Equatable {
    case loading, empty
    case failed(reason: String)
    /// `old`: a later read failed; when this copy was read
    /// (`.distantPast` for a held copy whose time is unknown).
    case shown(Value, old: Date?)
}

enum FetchedRule {
    static let noAnswer = "Dark Army did not answer."

    static func failedTitle(_ thing: String) -> String { "\(thing) did not load" }

    /// The daemon's words where it sent any.
    static func reason(_ daemon: String) -> String {
        daemon.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? noAnswer : daemon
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
            copy = "Showing an earlier copy."
        } else {
            let format = DateFormatter()
            format.dateFormat = "HH:mm"
            copy = "Showing what was read at \(format.string(from: readAt))."
        }
        return "\(copy) \(self.reason(reason))"
    }
}

/// A page's state with the two things the rule needs beside it. One per
/// subject.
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
    private let reading: String
    private let fetched: Fetched<Value>
    private let link: WindowLink
    private let empty: LookEmptyPage
    private let retry: () -> Void
    private let content: (Value) -> Content

    init(thing: String, reading: String, state: Fetched<Value>, link: WindowLink,
         empty: LookEmptyPage, retry: @escaping () -> Void,
         @ViewBuilder content: @escaping (Value) -> Content) {
        self.thing = thing
        self.reading = reading
        self.fetched = state
        self.link = link
        self.empty = empty
        self.retry = retry
        self.content = content
    }

    /// The window's own banner says a silent link already: one fault, one
    /// warning.
    static func warns(_ link: WindowLink) -> Bool { !link.isSilent }

    var body: some View {
        switch fetched.state {
        case .loading:
            LookLoading(reading)
                .frame(maxWidth: .infinity)
                .padding(.vertical, Look.Size.edge)
        case .failed(let reason):
            LookFailed(title: FetchedRule.failedTitle(thing), detail: reason,
                       retry: retry)
                .padding(.vertical, Look.Size.edge)
        case .empty:
            empty.frame(minHeight: 220)
        case .shown(let value, let old):
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                if let old, Self.warns(link) {
                    LookBanner(tone: .warning, title: FetchedRule.failedTitle(thing),
                               detail: FetchedRule.oldLine(old, reason: fetched.reason),
                               verb: LookVerb(id: "retry", title: LookWords.tryAgain,
                                              symbol: "arrow.clockwise", role: .plain,
                                              action: retry))
                }
                content(value)
            }
        }
    }
}

/// How fresh a page's data is, in words. Pure, so it is tabled in tests.
enum PageFreshness {
    static func words(readAt: Date?, loading: Bool, now: Date) -> String {
        if loading { return "reading…" }
        guard let readAt else { return "" }
        let seconds = max(0, Int(now.timeIntervalSince(readAt)))
        if seconds < 5 { return "read just now" }
        if seconds < 60 { return "read \(seconds)s ago" }
        let minutes = seconds / 60
        if minutes < 60 { return "read \(minutes) min ago" }
        return "read \(minutes / 60) h ago"
    }
}
