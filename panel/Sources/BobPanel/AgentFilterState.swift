import Combine
import SwiftUI

/// The Agents rail's filter line. Held by `PanelView` in a plain `@State` —
/// which does not observe it — and observed by `AgentFilterRail`, the shell
/// around the rail, so typing in the filter redraws the rail and not the
/// whole window (`plans/2026-12-05-panel-redraw-speed.md`, item 5).
/// `PanelView` follows `text` through its publisher: the emptiness for the
/// key flags at once, and the settled text after a pause so the detail pane
/// catches up with what the rail shows.
@MainActor
final class AgentFilterState: ObservableObject {
    @Published var text = ""
    /// `text` after a typing pause, built once here so the debounce survives
    /// every redraw of the window (a chain rebuilt in a view body restarts its
    /// timer whenever the body runs). A subject, not `@Published`: the window
    /// follows it through `onReceive`, and the rail's shell, which observes
    /// this object, is not redrawn a second time for it.
    let settled = CurrentValueSubject<String, Never>("")
    private var bag = Set<AnyCancellable>()

    init() {
        $text
            .debounce(for: .milliseconds(250), scheduler: RunLoop.main)
            .removeDuplicates()
            .sink { [settled] in settled.send($0) }
            .store(in: &bag)
    }
}

/// A shell that observes the filter and draws the rail. The rail's builder
/// is a closure over the panel's own state, run again only when the filter
/// moves (or the panel itself redraws).
struct AgentFilterRail<Content: View>: View {
    @ObservedObject var filter: AgentFilterState
    /// Called with the new text the moment it changes, before the window's
    /// settled redraw: the panel drops a selection whose row the filter hid.
    var onText: (String) -> Void = { _ in }
    let content: () -> Content

    var body: some View {
        content()
            .onChange(of: filter.text) { _, text in onText(text) }
    }
}
