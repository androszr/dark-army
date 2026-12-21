import SwiftUI

/// **The Chief Agent's column** (`plans/2026-12-21-chief-column-dashboard-map.md`):
/// the window's right side on every top view, in place of the Inbox / Agents /
/// Map / Chief tab strip. From the top: his face and mood, a one-line count of
/// the team, a short Needs you list (the inbox, its rows and presses
/// unchanged), the questions his delegates queued for him, then his chat with
/// its fixed question dock and the composer with hold-to-talk filling the rest.
///
/// The column only arranges what the panel hands it; every verb is the
/// panel's own. **Each of his questions shows once, in his chat's dock**
/// (21 Dec 2026, after the first build drew it three times): the Needs you
/// section counts it and points at the dock in one line, never a copy; the
/// transcript keeps a one-line stub (`CommChat.askStub`). His chat is mounted
/// once: here, unless the middle column shows his chat, in which case this
/// slot says so and offers to bring it back (`ChiefPlacement`).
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

    /// Whether the Needs you section is drawn as a list: only while the
    /// inbox holds something. His own question is never a row here — it is
    /// counted and pointed at (`chiefLine`), its words are in his dock.
    static func listsNeeds(count: Int) -> Bool { count > 0 }

    /// The section's number: the inbox plus his own open question.
    static func needsCount(inbox: Int, chiefAsking: Bool) -> Int {
        inbox + (chiefAsking ? 1 : 0)
    }

    /// The one line that stands for his question: where to answer it, never
    /// its words. Nil when he asks nothing.
    static func chiefLine(chiefAsking: Bool, chatHere: Bool) -> String? {
        guard chiefAsking else { return nil }
        return chatHere ? "He is asking you \u{2014} answer in his chat below."
            : "He is asking you \u{2014} answer in his chat in the middle."
    }

    /// "Nothing needs you." only when nothing does — never beside his line.
    static func saysNothing(inbox: Int, chiefAsking: Bool) -> Bool {
        needsCount(inbox: inbox, chiefAsking: chiefAsking) == 0
    }

    /// Whether the delegates' queue is drawn at all: only while it holds a
    /// question — an empty queue is no section. His own question is not in
    /// it: that is the dock's.
    static func showsAsks(_ asks: [ChiefAsk]) -> Bool { !asks.isEmpty }

    /// The chat slot's words while the middle column holds his chat.
    static let chatElsewhere = "His chat is open in the middle column."
    static let bringHere = "Show it here"
}

/// **Where the Chief Agent's chat is mounted** — one place at a time. The
/// middle column's Chief entry honours the chat | terminal switch like every
/// Lead Agents tab (before, it was forced to the terminal while the column
/// showed, so "chat" could not be picked). When the middle shows his chat,
/// the column's slot steps aside; when it shows his terminal, or anything
/// else, the column holds his chat. The two complement, never duplicate.
enum ChiefPlacement {
    /// Whether the middle column is drawing his chat right now.
    static func middleShowsChat(missionShown: Bool, chiefSelected: Bool,
                                preference: Bool, flipped: Bool) -> Bool {
        missionShown && chiefSelected
            && CommChat.showsChat(preference: preference, phone: false, flipped: flipped)
    }

    /// Whether the column mounts his chat.
    static func columnMountsChat(middleShowsChat: Bool) -> Bool { !middleShowsChat }

    /// The `flipped` value that makes the middle draw a terminal, whatever
    /// the setting: "Answer in the terminal" means the terminal.
    static func flippedForTerminal(preference: Bool) -> Bool { preference }

    /// The `flipped` value that makes the middle draw the chat.
    static func flippedForChat(preference: Bool) -> Bool { !preference }
}

struct ChiefColumn<Counts: View, Needs: View, Asks: View, Chat: View>: View {
    @ObservedObject var client: DaemonClient
    /// What the inbox holds, the same number the brand bar draws.
    let inboxCount: Int
    /// The Terminals view is open on Lead Agents (its Chief tab may be the
    /// one showing).
    let missionShown: Bool
    /// Bumped by a jump to Needs you (the bar's status tally, a banner tap):
    /// the section lights for a moment.
    let flash: Int
    let hasOwnQuestion: Bool
    let onOpenChief: () -> Void
    /// Bring his chat back into this column: the middle flips to his terminal.
    let onBringChatHere: () -> Void
    @ViewBuilder let counts: () -> Counts
    @ViewBuilder let needs: () -> Needs
    @ViewBuilder let asks: () -> Asks
    @ViewBuilder let chat: () -> Chat

    @State private var lit = false
    @ObservedObject private var tabChoice = MissionTabChoice.shared
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var mood: ChiefBannerRules.Mood { ChiefBannerRules.mood(in: client.snapshot) }

    private var middleShowsChat: Bool {
        ChiefPlacement.middleShowsChat(
            missionShown: missionShown,
            chiefSelected: tabChoice.extra(in: client.snapshot.mission)?.chief == true,
            preference: client.context.settings.commChat,
            flipped: tabChoice.flipped)
    }
    private var needsCount: Int {
        ChiefColumnRules.needsCount(inbox: inboxCount, chiefAsking: hasOwnQuestion)
    }

    var body: some View {
        VStack(spacing: 0) {
            header
            counts()
            Divider()
            needsSection
            if ChiefColumnRules.showsAsks(client.snapshot.mission.chiefAsks) {
                // Clipped: a capped frame does not clip in SwiftUI, and the
                // first build's taller card drew over Needs you and the chat.
                asks()
                    .frame(maxHeight: ChiefColumnRules.asksMaxHeight)
                    .clipped()
                Divider()
            }
            if ChiefPlacement.columnMountsChat(middleShowsChat: middleShowsChat) {
                chat()
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .clipped()
            } else {
                chatElsewhere
            }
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
            if let line = ChiefColumnRules.chiefLine(chiefAsking: hasOwnQuestion,
                                                     chatHere: !middleShowsChat) {
                Label(line, systemImage: middleShowsChat ? "arrow.left" : "arrow.down")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.needsYou)
                    .labelStyle(.titleAndIcon)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 14)
                    .padding(.bottom, 8)
            }
            if ChiefColumnRules.listsNeeds(count: inboxCount) {
                needs()
                    .frame(maxHeight: ChiefColumnRules.needsMaxHeight)
                    .clipped()
            } else if ChiefColumnRules.saysNothing(inbox: inboxCount,
                                                   chiefAsking: hasOwnQuestion) {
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

    private var chatElsewhere: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(ChiefColumnRules.chatElsewhere)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
            Button(ChiefColumnRules.bringHere, action: onBringChatHere)
                .clickable()
                .controlSize(.small)
                .buttonStyle(.bordered)
        }
        .padding(14)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private func light() {
        Motion.animate(.easeOut(duration: 0.2), reduced: reduceMotion) { lit = true }
        Task { @MainActor in
            try? await Task.sleep(for: .seconds(ChiefColumnRules.flashSeconds))
            Motion.animate(.easeOut(duration: 0.4), reduced: reduceMotion) { lit = false }
        }
    }
}
