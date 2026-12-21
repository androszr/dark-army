import SwiftUI

/// **The Chief Agent's column** (`plans/2026-12-21-chief-column-dashboard-map.md`):
/// the window's right side on every top view, in place of the Inbox / Agents /
/// Map / Chief tab strip. From the top: his face and mood, a one-line count of
/// the team, a short Needs you list (the inbox, its rows and presses
/// unchanged), the questions his delegates queued for him, then his chat with
/// its fixed question dock and the composer with hold-to-talk filling the rest.
///
/// The column only arranges what the panel hands it; every verb is the
/// panel's own. His chat is mounted here and only here — while the column is
/// showing, the Terminals view's Chief entry draws his terminal instead
/// (`MissionTerminalColumn.chiefInColumn`).
enum ChiefColumnRules {
    /// Needs you rows visible before the list scrolls: about four.
    static let needsMaxHeight: CGFloat = 232
    /// The delegates' queue's cap, so the chat keeps the room.
    static let asksMaxHeight: CGFloat = 150
    /// How long a jump to Needs you lights it.
    static let flashSeconds: Double = 1.4

    /// The header's second line: his mood in plain words.
    static func headline(_ mood: ChiefBannerRules.Mood) -> String {
        ChiefBannerRules.line(mood)
    }

    /// Whether the Needs you section is drawn as a list (something needs
    /// the person) or as one quiet line.
    static func listsNeeds(count: Int) -> Bool { count > 0 }

    /// Whether the delegates' queue is drawn at all: only while it holds a
    /// question — an empty queue is no section.
    static func showsAsks(_ asks: [ChiefAsk], ownQuestion: Bool) -> Bool {
        !asks.isEmpty || ownQuestion
    }
}

struct ChiefColumn<Counts: View, Needs: View, Asks: View, Chat: View>: View {
    @ObservedObject var client: DaemonClient
    /// What needs the person, the same number the brand bar draws.
    let needsCount: Int
    /// Bumped by a jump to Needs you (the bar's status tally, a banner tap):
    /// the section lights for a moment.
    let flash: Int
    let hasOwnQuestion: Bool
    let onOpenChief: () -> Void
    @ViewBuilder let counts: () -> Counts
    @ViewBuilder let needs: () -> Needs
    @ViewBuilder let asks: () -> Asks
    @ViewBuilder let chat: () -> Chat

    @State private var lit = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var mood: ChiefBannerRules.Mood { ChiefBannerRules.mood(in: client.snapshot) }

    var body: some View {
        VStack(spacing: 0) {
            header
            counts()
            Divider()
            needsSection
            if ChiefColumnRules.showsAsks(client.snapshot.mission.chiefAsks,
                                          ownQuestion: hasOwnQuestion) {
                asks()
                    .frame(maxHeight: ChiefColumnRules.asksMaxHeight)
                Divider()
            }
            chat()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .backgroundUnlessGlass(Theme.bg)
        .onChange(of: flash) { _, _ in light() }
    }

    private var header: some View {
        let alert = mood == .needsYou
        let tint = alert ? Theme.needsYou : Theme.phosphor
        return Button(action: onOpenChief) {
            HStack(spacing: 10) {
                Image(systemName: ChiefAgent.railSymbol)
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(tint)
                    .frame(width: 30, height: 30)
                    .background(Circle().fill(tint.opacity(0.14)))
                VStack(alignment: .leading, spacing: 1) {
                    Text(ChiefAgent.title)
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(Theme.text)
                        .lineLimit(1)
                    Text(ChiefColumnRules.headline(mood))
                        .font(Theme.mono(10))
                        .foregroundStyle(alert ? Theme.needsYou : Theme.muted)
                        .lineLimit(1)
                }
                Spacer(minLength: 6)
                Image(systemName: ChiefBannerRules.symbol(mood))
                    .font(.system(size: 12))
                    .foregroundStyle(alert ? Theme.needsYou : Theme.faint)
            }
            .padding(.horizontal, 14)
            .padding(.top, 10)
            .padding(.bottom, 6)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel("\(ChiefAgent.title). \(ChiefColumnRules.headline(mood))")
        .accessibilityHint(ChiefAgent.openHint)
    }

    private var needsSection: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 6) {
                Text("NEEDS YOU")
                    .font(Theme.mono(10, weight: .semibold))
                    .tracking(0.8)
                    .foregroundStyle(needsCount > 0 ? Theme.needsYou : Theme.faint)
                if needsCount > 0 {
                    Text("\(needsCount)")
                        .font(Theme.mono(10, weight: .semibold))
                        .foregroundStyle(Theme.needsYou)
                }
                Spacer()
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 6)
            if ChiefColumnRules.listsNeeds(count: needsCount) {
                needs()
                    .frame(maxHeight: ChiefColumnRules.needsMaxHeight)
            } else {
                Text("Nothing needs you.")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .padding(.horizontal, 14)
                    .padding(.bottom, 8)
            }
            Divider()
        }
        .background(lit ? Theme.needsYou.opacity(0.12) : Color.clear)
    }

    private func light() {
        Motion.animate(.easeOut(duration: 0.2), reduced: reduceMotion) { lit = true }
        Task { @MainActor in
            try? await Task.sleep(for: .seconds(ChiefColumnRules.flashSeconds))
            Motion.animate(.easeOut(duration: 0.4), reduced: reduceMotion) { lit = false }
        }
    }
}
