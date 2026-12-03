import SwiftUI

/// Re-reads a screen on its own while it is showing and the app is in front
/// (3 Dec 2026): Worktrees, History, Plans and Scouting used to read once
/// and then only on a pull. `.task` is tied to the view's appearance, so a
/// hidden screen never polls, and the scene phase stops it in the background.
/// The pace is `PhoneLiveRefresh.listSeconds`; the read is the screen's own.
private struct RereadWhileShowing: ViewModifier {
    let every: Double
    let reload: () async -> Void
    @Environment(\.scenePhase) private var phase

    func body(content: Content) -> some View {
        content.task(id: phase) {
            guard phase == .active else { return }
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: UInt64(every * 1_000_000_000))
                if Task.isCancelled { return }
                await reload()
            }
        }
    }
}

extension View {
    /// `reload` runs about every `every` seconds while this view is on
    /// screen and the app is active; never while hidden.
    func rereadWhileShowing(every: Double = PhoneLiveRefresh.listSeconds,
                            _ reload: @escaping () async -> Void) -> some View {
        modifier(RereadWhileShowing(every: every, reload: reload))
    }
}
