import Foundation

/// Product analytics from the panel (`docs/analytics.md`).
///
/// The panel never talks to PostHog. It posts `track_event` to the daemon's
/// loopback door with the desk token, and the daemon passes on only an event
/// whose **name and every value** are on its allow-list
/// (`panel_analytics.PANEL_EVENTS`), then adds the anonymous id and batches the
/// send. That happens only when the person has configured a key and left
/// *Share anonymous usage analytics* on. An event is a fixed `object_verb`
/// name, and a property is an enum, a count or a bool: never a title, a
/// project name, a path or a word anybody typed. A new event needs its schema
/// row in `panel_analytics.py` in the same change, or it is dropped quietly.
/// Every name used here is in `analytics/events.md`, which `analytics_check.py`
/// enforces.
///
/// **The hold.** The panel sends before it holds the desk token (the context
/// push arrives after launch), and the daemon may be restarting. An event is
/// held in memory, at most 100 and at most an hour old
/// (`PanelUsageRules.HeldEvents`), while the token is empty or when its post
/// is refused (403) or unanswered, and drains oldest first when the token
/// arrives or any post lands. A held event carries `age_ms` so the daemon dates
/// it when it happened. Nothing is persisted.
@MainActor
enum PanelAnalytics {
    /// The process's one client, set once at launch by `AppDelegate`.
    static weak var client: DaemonClient?

    private static var held = PanelUsageRules.HeldEvents()

    /// Fire and forget. Never awaits on the caller's path and never fails it.
    static func track(_ event: String, _ props: [String: Any] = [:]) {
        guard let client else { return }
        let item = PanelUsageRules.Held(event: event, props: props, made: Date())
        if client.context.deskToken.isEmpty {
            held.append(item, now: Date())
            return
        }
        post(item)
    }

    /// Drain the hold, oldest first, one post per event. Called when the
    /// desk token arrives and after a post that landed.
    static func flushHeld() {
        guard let client, !client.context.deskToken.isEmpty else { return }
        for item in held.drain(now: Date()) { post(item) }
    }

    private static func post(_ item: PanelUsageRules.Held) {
        guard let client else { return }
        Task {
            var body: [String: Any] = ["action": "track_event", "event": item.event]
            if !item.props.isEmpty { body["props"] = item.props }
            let age = Int(Date().timeIntervalSince(item.made) * 1000)
            if age > 0 { body["age_ms"] = age }
            let result = await client.postAny(body)
            if result.ok {
                flushHeld()
            } else if result.status == 403 || result.status == 0 {
                held.append(item, now: Date())
            }
        }
    }
}
