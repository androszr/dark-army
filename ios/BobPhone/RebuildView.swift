import SwiftUI

/// What a picture asks Your Mac's pages to open by themselves
/// (`MenuPicturesTests`); the app never sets it.
enum MacPageOpens: Equatable { case question, steps(Double), flag(String) }

private struct MacPageOpensKey: EnvironmentKey {
    static let defaultValue: MacPageOpens? = nil
}

extension EnvironmentValues {
    var macPageOpens: MacPageOpens? {
        get { self[MacPageOpensKey.self] }
        set { self[MacPageOpensKey.self] = newValue }
    }
}

/// Rebuild and restart, on Your Mac: what the Mac sent about its build and one
/// **Rebuild** button, which asks one question and then sends `rebuild_app`
/// once through `post` — never `enqueue`, so a rebuild is never banked and
/// fired later on the phone's clock. Away it is offered only where the Mac
/// says it accepts an away press; otherwise there is no button and the row
/// says why. `RebuildRules` owns every word.
struct RebuildRow: View {
    @ObservedObject var client: PhoneClient
    @State private var pressedAt: Double?
    @State private var note = ""
    @State private var sending = false
    @State private var ask: LookAsk?
    @State private var progress: Progress?
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @Environment(\.lookOptions) private var lookOptions
    @Environment(\.colorScheme) private var scheme
    @Environment(\.macPageOpens) private var opens

    private struct Progress: Identifiable {
        let id = UUID()
        /// `RebuildRules.since`, held for as long as the sheet is up.
        let since: Double?
    }

    private var section: RebuildSection { client.snapshot.rebuild }
    private var away: Bool { client.via == .relay }
    private var awayAllowed: Bool { client.snapshot.board.rebuildAwaySupported }
    private var connected: Bool { client.status == .live }
    private var running: Bool { section.rebuilding || section.restarting }

    private var offered: Bool {
        RebuildRules.offered(section: section, away: away, awayAllowed: awayAllowed)
    }

    private var canPress: Bool {
        RebuildRules.canPress(section: section, away: away, awayAllowed: awayAllowed)
            && connected && !sending
    }

    private var line: String {
        RebuildRules.rowLine(section: section, connected: connected, away: away,
                             awayAllowed: awayAllowed, pressedAt: pressedAt,
                             now: Date().timeIntervalSince1970)
    }

    private var failed: Bool {
        RebuildRules.isFailure(section: section, pressedAt: pressedAt)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize,
                          spacing: Look.Size.gap) {
                face
                if offered {
                    DecryptButton("Rebuild") { question() }
                        .buttonStyle(.look(.plain))
                        .disabled(!canPress)
                        .accessibilityLabel("Rebuild and restart the Mac's Dark Army")
                }
            }
            if !note.isEmpty {
                Text(note)
                    .lookFont(.detail)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .lookAsk($ask)
        .onAppear {
            if opens == .question { question() }
            if case .steps(let at) = opens { progress = Progress(since: at) }
        }
        .sheet(item: $progress) { shown in
            RebuildProgressSheet(client: client, since: shown.since)
                .environment(\.lookOptions, lookOptions)
                .environment(\.colorScheme, scheme)
                .preferredColorScheme(scheme)
        }
    }

    /// The row's words. While a rebuild runs a tap opens its steps again.
    @ViewBuilder
    private var face: some View {
        let words = MacRowFace(symbol: "hammer", title: "Rebuild and restart",
                               detail: line,
                               tone: failed ? Look.warning : Look.accent)
        if running {
            DecryptButton {
                progress = Progress(since: RebuildRules.since(section: section,
                                                              pressedAt: pressedAt))
            } label: { words }
                .buttonStyle(.plain)
                .accessibilityHint("Shows the steps")
        } else {
            words
        }
    }

    private func question() {
        ask = LookAsk(
            id: "rebuild", title: RebuildRules.askTitle,
            detail: RebuildRules.ask(working: client.snapshot.counts.workingWithHelpers, away: away),
            act: "Rebuild and restart", keep: "Not now", perform: { send() })
    }

    private func send() {
        guard canPress else {
            note = RebuildRules.notSentLine
            return
        }
        note = ""
        sending = true
        let at = Date().timeIntervalSince1970
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.rebuildApp)
            sending = false
            if result.ok {
                pressedAt = at
                // Never a second sheet in the turn the question closes: iOS
                // drops it.
                try? await Task.sleep(for: .milliseconds(450))
                progress = Progress(since: at)
            } else if client.status == .live {
                // A refusal in the Mac's own words. A transport failure
                // while the link drops is the restart, not a refusal: the
                // row already says the Mac is not answering.
                note = result.detail
            }
        }
    }
}

/// The steps of one rebuild. Closing it stops nothing.
struct RebuildProgressSheet: View {
    @ObservedObject var client: PhoneClient
    let since: Double?
    @State private var height: CGFloat = 0

    var body: some View {
        let section = client.snapshot.rebuild
        let steps = RebuildRules.steps(section: section,
                                       connected: client.status == .live,
                                       pressedAt: since)
        let failed = steps.contains { $0.state == .failed }
        let back = steps.last?.state == .done
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                Text(failed ? "Rebuild failed"
                     : back ? "Dark Army is back" : "Rebuilding Dark Army")
                    .lookFont(.lead)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                if !failed && !back {
                    words("Your agents keep working. The phone loses the Mac for about a minute.",
                          ink: Look.muted)
                }
                LookCard {
                    VStack(alignment: .leading, spacing: Look.Size.gap) {
                        ForEach(steps) { row($0) }
                    }
                }
                if failed && !section.lastError.isEmpty {
                    words(section.lastError, ink: Look.warning)
                }
            }
            .padding(.horizontal, Look.Size.edge)
            .padding(.top, 28)
            .padding(.bottom, Look.Size.edge)
            .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { height = $0 }
        }
        .scrollBounceBehavior(.basedOnSize)
        .lookSheet(fitted: height > 0 ? height : nil)
    }

    private func words(_ text: String, ink: LookColor) -> some View {
        Text(text)
            .lookFont(.detail)
            .foregroundStyle(ink)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func row(_ step: RebuildRules.Step) -> some View {
        let symbol: String
        let ink: LookColor
        let said: String
        switch step.state {
        case .done: (symbol, ink, said) = ("checkmark.circle.fill", Look.accent, "done")
        case .current: (symbol, ink, said) = ("circle.dotted", Look.text, "now")
        case .waiting: (symbol, ink, said) = ("circle", Look.muted, "to come")
        case .failed: (symbol, ink, said) = ("xmark.circle.fill", Look.warning, "failed")
        }
        return HStack(spacing: Look.Size.gap) {
            Image(systemName: symbol)
                .accessibilityHidden(true)
                .lookFont(.lead)
                .foregroundStyle(ink)
            Text(step.title)
                .lookFont(step.state == .current ? .strong : .body)
                .foregroundStyle(step.state == .waiting ? Look.muted : Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(step.title), \(said)")
    }
}
