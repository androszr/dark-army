import Foundation

/// **Where each agent's detail was left**, so coming back to it shows the
/// same tab and the same Terminal view.
///
/// `plans/2026-12-06-remember-detail-tab.md`. A session never opened since
/// the panel started lands on `DetailTab.defaultTab`, exactly as before; a
/// session the person left on Terminal reopens there. The memory is the
/// panel process's alone — keyed by session id, never written anywhere, and
/// pruned when the snapshot stops listing the session — so a restart of
/// Dark Army lands every session on Summary again and no persisted shape
/// gains a key. `DetailTab` (byte-pinned with the phone) is not touched:
/// these rules live beside it, Mac-only.

/// One session's place: the tab last shown, and the Terminal view last
/// chosen **by hand** (`true` chat, `false` raw terminal, `nil` following
/// the setting).
///
/// The view is stored, not a "flipped" bit: a session left on the raw
/// terminal stays on the raw terminal when the `comm_chat` setting changes
/// later, where a flip bit would turn it into the chat.
struct DetailPlace: Equatable {
    var tab: DetailTab = DetailTab.defaultTab
    var chat: Bool? = nil

    /// A session with nothing remembered.
    static let fresh = DetailPlace()

    /// Whether this place draws the Terminal tab the other way from the
    /// setting — the `flipped` argument `CommChat.showsChat` takes.
    func flipped(preference: Bool) -> Bool {
        chat != nil && chat != preference
    }
}

/// The pure rules over the remembered places. No SwiftUI, no storage.
enum DetailPlaces {
    /// The place for `session`: `.fresh` for one never set, or an empty id.
    static func place(_ places: [String: DetailPlace], session: String) -> DetailPlace {
        guard !session.isEmpty else { return .fresh }
        return places[session] ?? .fresh
    }

    /// `places` with `session` set to `place`. An empty id stores nothing,
    /// and a place equal to `.fresh` removes the entry — nothing to
    /// remember is not an entry.
    static func setting(_ places: [String: DetailPlace], session: String,
                        to place: DetailPlace) -> [String: DetailPlace] {
        guard !session.isEmpty else { return places }
        var next = places
        if place == .fresh {
            next.removeValue(forKey: session)
        } else {
            next[session] = place
        }
        return next
    }

    /// `places` keeping only the sessions `keep` accepts.
    static func pruned(_ places: [String: DetailPlace],
                       keeping keep: (String) -> Bool) -> [String: DetailPlace] {
        places.filter { keep($0.key) }
    }
}

/// The holder the pane observes and the panel prunes.
///
/// `PanelView` keeps two — the Agents detail's and the Terminals view's,
/// because the Terminals view puts every session it shows on Terminal and
/// sharing would rewrite what the Agents detail remembers — and holds them
/// in `@State` without observing them, so a tab press redraws the pane and
/// not the panel. **Every writer assigns only on a change**
/// (`KeyRouter.announce`'s rule): the prune runs on every snapshot, and an
/// unchanged assignment would publish every time.
@MainActor
final class DetailMemory: ObservableObject {
    @Published private(set) var places: [String: DetailPlace] = [:]

    func place(for session: String) -> DetailPlace {
        DetailPlaces.place(places, session: session)
    }

    func setTab(_ tab: DetailTab, for session: String) {
        var place = place(for: session)
        place.tab = tab
        store(DetailPlaces.setting(places, session: session, to: place))
    }

    /// Show the Terminal tab the other way from what it shows now, and
    /// remember that view as the one chosen by hand.
    func toggleChat(for session: String, preference: Bool) {
        var place = place(for: session)
        let showing = CommChat.showsChat(preference: preference, phone: false,
                                         flipped: place.flipped(preference: preference))
        place.chat = !showing
        store(DetailPlaces.setting(places, session: session, to: place))
    }

    /// The Terminal tab, as the chat or as the raw screen, whichever a card's
    /// button named.
    func showTerminalTab(chat: Bool, for session: String) {
        var place = place(for: session)
        place.tab = .terminal
        place.chat = chat
        store(DetailPlaces.setting(places, session: session, to: place))
    }

    /// Forget every session `keep` refuses.
    func prune(keeping keep: (String) -> Bool) {
        store(DetailPlaces.pruned(places, keeping: keep))
    }

    private func store(_ next: [String: DetailPlace]) {
        if next != places { places = next }
    }
}
