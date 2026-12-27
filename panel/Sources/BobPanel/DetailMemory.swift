import Foundation

/// **Where each agent's detail was left**, so coming back to it shows the
/// same tab.
///
/// `plans/2026-12-06-remember-detail-tab.md`. A session never opened since
/// the panel started lands on `DetailTab.defaultTab`, exactly as before; a
/// session the person left on Terminal reopens there. The memory is the
/// panel process's alone — keyed by session id, never written anywhere, and
/// pruned when the snapshot stops listing the session — so a restart of
/// Dark Army lands every session on Summary again and no persisted shape
/// gains a key.

/// One session's place: the tab last shown.
struct DetailPlace: Equatable {
    var tab: DetailTab = DetailTab.defaultTab

    /// A session with nothing remembered.
    static let fresh = DetailPlace()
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

    /// The window's toolbar has room for the page's tabs and buttons, so the
    /// page draws no row of its own: measured once, by the toolbar.
    @Published private(set) var tabsInToolbar = false

    func toolbarHolds(tabs: Bool) {
        if tabsInToolbar != tabs { tabsInToolbar = tabs }
    }

    func place(for session: String) -> DetailPlace {
        DetailPlaces.place(places, session: session)
    }

    func setTab(_ tab: DetailTab, for session: String) {
        var place = place(for: session)
        place.tab = tab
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
