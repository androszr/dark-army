import Foundation

/// Product analytics from the panel (`docs/analytics.md`).
///
/// The panel never talks to PostHog. It posts `track_event` to the daemon's
/// loopback door with the desk token, and the daemon cleans every property,
/// adds the anonymous id and batches the send. That happens only when the
/// person has configured a key and left *Share anonymous usage analytics*
/// on. An event is a fixed `object_verb` name, and a property is an enum,
/// a count or a bool: never a title, a project name, a path or a word
/// anybody typed. The daemon drops any string with a space in it anyway.
/// Every name used here is in `analytics/events.md`, which
/// `analytics_check.py` enforces.
@MainActor
enum PanelAnalytics {
    /// The process's one client, set once at launch by `AppDelegate`.
    static weak var client: DaemonClient?

    /// Fire and forget. Never awaits on the caller's path and never fails it.
    static func track(_ event: String, _ props: [String: Any] = [:]) {
        guard let client else { return }
        var body: [String: Any] = ["action": "track_event", "event": event]
        if !props.isEmpty { body["props"] = props }
        Task { _ = await client.postAny(body) }
    }
}
