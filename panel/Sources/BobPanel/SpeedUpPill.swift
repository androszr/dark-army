import SwiftUI

/// What the top bar shows of a speed-up, and when. Pure, so a test can say
/// it without a window: the pill is absent with an empty list, and Stop is
/// absent on a daemon that never announced it (`speed_up_stop_writable`).
enum SpeedUpPillRules {
    /// The speed-up the bar draws: the first, since one runs at a time
    /// (`SPEED_UP_MAX_ACTIVE`); the wire is a list so a later card can widen it.
    static func shown(_ list: [SpeedUp]) -> SpeedUp? { list.first }

    static func showsStop(writable: Bool) -> Bool { writable }
}

/// The top bar's speed-up strip: the daemon's `line` verbatim and **Stop**.
/// Stop is one press with no arming (it only narrows: nothing running is
/// stopped) and its refusal, if any, is worded beside it. The next
/// board frame removes the pill.
struct SpeedUpPill: View {
    @ObservedObject var client: DaemonClient
    let speedUp: SpeedUp
    var stopWritable: Bool = false

    @State private var busy = false
    @State private var refusal = ""

    var body: some View {
        // Whole where it fits, then a cut line, then the hare and Stop,
        // then one glyph that is Stop:
        // on a narrow bar the pill gives way, never the tools after it.
        ViewThatFits(in: .horizontal) {
            pill { words(speedUp.line).fixedSize() }
            pill { words(speedUp.line).frame(minWidth: 0, idealWidth: 60) }
            pill(showsRefusal: false) { EmptyView() }
            glyph
        }
        .help(refusal.isEmpty ? speedUp.line : refusal)
        .accessibilityElement(children: .contain)
        .accessibilityLabel(speedUp.line)
    }

    private func words(_ line: String) -> some View {
        Text(line)
            .font(Theme.mono(10))
            .foregroundStyle(Theme.attention)
            .lineLimit(1)
            .truncationMode(.tail)
    }

    private func pill<Line: View>(showsRefusal: Bool = true,
                                  @ViewBuilder line: () -> Line) -> some View {
        HStack(spacing: 6) {
            Image(systemName: "hare")
                .font(.system(size: 11))
                .foregroundStyle(refusal.isEmpty ? Theme.attention : Theme.danger)
                .accessibilityHidden(true)
            line()
            if SpeedUpPillRules.showsStop(writable: stopWritable) {
                stopping(Button(busy ? "Stopping…" : "Stop", action: stop)
                    .buttonStyle(AlarmOutline(color: Theme.attention, size: 10))
                    .clickable(!busy))
                if showsRefusal, !refusal.isEmpty {
                    // The daemon's refusal, in its words, beside the button;
                    // the short form keeps it in the hover text.
                    Text(refusal)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.danger)
                        .lineLimit(1)
                }
            }
        }
        .padding(.horizontal, 6)
        .padding(.vertical, 2)
        .overlay(RoundedRectangle(cornerRadius: 3)
            .stroke(Theme.attention.opacity(0.6), lineWidth: 1))
    }

    private func stopping(_ button: some View) -> some View {
        button
            .fixedSize()
            .disabled(busy)
            .accessibilityLabel("Stop the speed-up on \(speedUp.project)")
            .accessibilityHint("Every agent that is working keeps working")
            .accessibilityValue(refusal)
            .reportsKeyboardFocus()
    }

    /// The narrowest form: Stop's own glyph, or the hare where Stop is not offered.
    @ViewBuilder
    private var glyph: some View {
        let tint = refusal.isEmpty ? Theme.attention : Theme.danger
        if SpeedUpPillRules.showsStop(writable: stopWritable) {
            stopping(Button(action: stop) {
                Image(systemName: "stop.circle")
                    .font(.system(size: 13))
                    .foregroundStyle(tint)
                    .frame(width: 20, height: SettingsButton.hit)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .clickable(!busy))
        } else {
            Image(systemName: "hare")
                .font(.system(size: 11))
                .foregroundStyle(tint)
                .accessibilityHidden(true)
        }
    }

    private func stop() {
        guard !busy else { return }
        busy = true
        Task { @MainActor in
            let result = await client.stopSpeedUp(root: speedUp.root)
            refusal = result.ok ? "" : result.detail
            busy = false
            await client.refresh()
        }
    }
}
