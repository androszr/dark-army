import ActivityKit
import SwiftUI
import WidgetKit

/// The Lock Screen card and the Dynamic Island for the one agent at the top
/// of Needs you: the portrait, the nickname, what it wants, a clock counting
/// from when the row went quiet, and the card or session it is working.
///
/// A tap opens the review (`bobphone://review?run=`) while the card names a
/// review waiting on picks, the agent otherwise (`FleetLinks.waiter`).
///
/// Rendering only — ActivityKit drives every redraw, the app starts and
/// ends the activity and the Mac updates it by push; no timeline provider
/// and no network (`test_phone_widget.py` pins both). The portrait loads
/// off the appex bundle through `WidgetFacePortrait`, which draws the
/// initial on a miss — never a stranger's face. A stale card
/// (`context.isStale`: the Mac went quiet) is dimmed and its clock replaced
/// by a dash, so a frozen count never reads as a live one. A `kind` outside
/// the closed set draws "attention". Nothing here clips; every line wraps.
struct NeedsYouActivityWidget: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: NeedsYouAttributes.self) { context in
            NeedsYouLockScreenView(state: context.state, stale: context.isStale)
                .activityBackgroundTint(WidgetTheme.bg)
                .activitySystemActionForegroundColor(WidgetTheme.accent)
                .widgetURL(FleetLinks.waiter(kind: context.state.kind, runId: context.state.runId, sessionId: context.state.sessionId))
        } dynamicIsland: { context in
            DynamicIsland {
                // The same card, so what VoiceOver finds there is what it
                // finds on the Lock Screen.
                DynamicIslandExpandedRegion(.bottom) {
                    NeedsYouLockScreenView(state: context.state, stale: context.isStale)
                }
            } compactLeading: {
                IslandCompactLeading(state: context.state, stale: context.isStale)
            } compactTrailing: {
                IslandCompactTrailing(state: context.state, stale: context.isStale)
            } minimal: {
                IslandMinimal(state: context.state, stale: context.isStale)
            }
            .widgetURL(FleetLinks.waiter(kind: context.state.kind, runId: context.state.runId, sessionId: context.state.sessionId))
            .keylineTint(WidgetTheme.needsYou)
        }
    }
}

/// The Lock Screen card and the island's expanded view. **Somebody waits**:
/// their face at 50pt in a coral ring, the name, what they want (`askLine`),
/// the card title, a coral clock counting up, the queue line when there is
/// one and, while the card is fresh and offers them, Deny and a filled Allow
/// at 44pt. **Nobody waits**: the mask, how many agents work and how many
/// stand by. Money and tokens are decoded and not drawn.
///
/// iOS caps the card at 160pt and crops anything taller flush to the edge, so
/// the queue line is dropped first and the title second (`ViewThatFits`
/// under `HeightCeiling`); `NeedsYouLockScreenLayoutTests` lays each state
/// out at three widths.
///
/// VoiceOver finds the words as one spoken line and each button as its own
/// element after it: words, Deny, Allow. Nothing above the button row may
/// ignore its children, which is what hid Allow and Deny.
struct NeedsYouLockScreenView: View {
    let state: NeedsYouAttributes.ContentState
    let stale: Bool

    static let ceiling: CGFloat = 160
    static let faceSize: CGFloat = 50

    var body: some View {
        HeightCeiling(height: Self.ceiling) {
            ViewThatFits(in: .vertical) {
                card(queue: true, title: true)
                card(queue: false, title: true)
                card(queue: false, title: false)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .opacity(stale ? 0.6 : 1)
        .accessibilityElement(children: .contain)
    }

    private var who: String {
        state.nickname.isEmpty ? "an agent" : state.nickname
    }

    private func card(queue: Bool, title: Bool) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            if let row = state.buttonRow(stale: stale, subject: who + " " + state.askLine) {
                HStack(alignment: .top, spacing: 10) {
                    face
                    VStack(alignment: .leading, spacing: 2) {
                        NeedsYouWords(state: state, stale: stale)
                        if title && !state.work.isEmpty {
                            Text(state.work)
                                .font(.system(size: 12))
                                .foregroundStyle(WidgetTheme.muted)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    Spacer(minLength: 4)
                    NeedsYouClock(state: state, stale: stale)
                }
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(NeedsYouSpoken.label(state: state, stale: stale))
                if queue { QueueLine(state: state, stale: stale) }
                row
            } else {
                summary(title: title)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(NeedsYouSpoken.label(state: state, stale: stale))
                if queue { QueueLine(state: state, stale: stale) }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
    }

    private var face: some View {
        WidgetFacePortrait(slug: state.slug, size: Self.faceSize)
            .clipShape(Circle())
            .overlay(Circle().strokeBorder(stale ? WidgetTheme.muted : WidgetTheme.needsYou,
                                           lineWidth: 2))
    }

    /// The card with nothing to press: the waiter when there is one, else the
    /// mask and the fleet.
    @ViewBuilder private func summary(title: Bool) -> some View {
        if state.hasFace {
            HStack(alignment: .top, spacing: 10) {
                face
                VStack(alignment: .leading, spacing: 2) {
                    NeedsYouWords(state: state, stale: stale)
                    if title && !state.work.isEmpty {
                        Text(state.work)
                            .font(.system(size: 12))
                            .foregroundStyle(WidgetTheme.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if stale { CardLastHeard(updated: state.updatedDate) }
                }
                Spacer(minLength: 4)
                NeedsYouClock(state: state, stale: stale)
            }
        } else {
            HStack(alignment: .center, spacing: 12) {
                WidgetBrandMark(size: 40)
                VStack(alignment: .leading, spacing: 2) {
                    Text(state.workingLine)
                        .font(.system(size: 16, weight: .bold))
                        .foregroundStyle(stale ? WidgetTheme.muted : WidgetTheme.text)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(state.standingByLine)
                        .font(.system(size: 12))
                        .foregroundStyle(WidgetTheme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 4)
                if stale { FleetFreshness(updated: state.updatedDate, stale: stale) }
            }
        }
    }
}

/// An old card with a waiter says how old, in amber; an unstamped one (an
/// older relay) says only that it is a while.
struct CardLastHeard: View {
    let updated: Date?

    var body: some View {
        line
            .font(.system(size: 12))
            .foregroundStyle(WidgetTheme.attention)
            .fixedSize(horizontal: false, vertical: true)
    }

    private var line: Text {
        guard let updated else { return Text("Last heard a while ago") }
        return LastHeardLines.line(updated)
    }
}

/// Proposes at most `height` to its one child and takes the child's own size,
/// so `ViewThatFits` inside it chooses against the system's ceiling however
/// tall a proposal it is handed.
struct HeightCeiling: Layout {
    let height: CGFloat

    private func proposal(_ given: ProposedViewSize) -> ProposedViewSize {
        ProposedViewSize(width: given.width, height: min(given.height ?? height, height))
    }

    func sizeThatFits(proposal given: ProposedViewSize, subviews: Subviews,
                      cache: inout ()) -> CGSize {
        subviews.first?.sizeThatFits(proposal(given)) ?? .zero
    }

    func placeSubviews(in bounds: CGRect, proposal given: ProposedViewSize,
                       subviews: Subviews, cache: inout ()) {
        subviews.first?.place(at: bounds.origin, proposal: proposal(given))
    }
}

extension NeedsYouAttributes.ContentState {
    /// "4 agents working"; a count the card does not carry is a dash, never
    /// zero.
    var workingLine: String {
        guard let working else { return "\u{2013} working" }
        return working == 1 ? "1 agent working" : "\(working) agents working"
    }

    var standingByLine: String {
        "\(standingBy.map(String.init) ?? "\u{2013}") standing by"
    }
}

/// The question queue's line on the card:
/// "3 queued · an agent's question · 14 min". The count, the asker kind and
/// the wait only; never the question's words, which never leave the Mac.
/// One line, truncating, at a lower layout priority than the freshness text,
/// so the card keeps its height at every width. Alarm ink while a blocking
/// question waits, muted when the card is stale. Draws nothing when the
/// count is unknown or zero (an older Mac, or an empty queue).
struct QueueLine: View {
    let state: NeedsYouAttributes.ContentState
    let stale: Bool

    var body: some View {
        if let words = state.queueWords {
            let blocking = NeedsYouAttributes.QueueSource.phrase(state.queueTopSource) != nil
            // Its own link: the rest of the card opens the waiting agent.
            Link(destination: FleetLinks.chiefQueueURL) {
                Group {
                    if state.queueTopSince > 0 {
                        Text(words + " · ")
                            + Text(Date(timeIntervalSince1970: state.queueTopSince), style: .relative)
                    } else {
                        Text(words)
                    }
                }
                .font(.system(size: 12))
                .lineLimit(1)
                .foregroundStyle(blocking && !stale ? WidgetTheme.needsYou : WidgetTheme.muted)
            }
            .accessibilityHidden(true)
        }
    }
}

/// The island's left pill: the waiting face when somebody waits, else the
/// mask and the working count behind the play glyph.
struct IslandCompactLeading: View {
    let state: NeedsYouAttributes.ContentState
    let stale: Bool

    var body: some View {
        HStack(spacing: 4) {
            if state.hasFace {
                WidgetFacePortrait(slug: state.slug, size: 22)
                    .clipShape(Circle())
                    .accessibilityLabel(state.nickname)
            } else {
                WidgetBrandMark(size: 16)
                    .opacity(stale ? 0.5 : 1)
                IslandCount(value: state.working, glyph: "play.fill",
                            alarm: false, stale: stale)
            }
        }
    }
}

/// The island's right pill: the wait clock when somebody waits, else the
/// need-you count behind the raised hand, alarm ink only above zero.
struct IslandCompactTrailing: View {
    let state: NeedsYouAttributes.ContentState
    let stale: Bool

    var body: some View {
        if state.hasFace {
            NeedsYouClock(state: state, stale: stale, size: 12)
        } else {
            IslandCount(value: state.needsYou, glyph: "hand.raised.fill",
                        alarm: (state.needsYou ?? 0) > 0, stale: stale)
        }
    }
}

/// The island's single dot, shared with another app: the waiting face, the
/// need-you count while anybody needs you, else the mask.
struct IslandMinimal: View {
    let state: NeedsYouAttributes.ContentState
    let stale: Bool

    var body: some View {
        if state.hasFace {
            WidgetFacePortrait(slug: state.slug, size: 20)
                .clipShape(Circle())
                .accessibilityHidden(true)
        } else if let waiting = state.needsYou, waiting > 0 {
            FleetCountMark(value: waiting, alarm: true, stale: stale)
        } else {
            WidgetBrandMark(size: 20)
                .opacity(stale ? 0.5 : 1)
        }
    }
}

/// A glyph and a number, the Lock Screen count row's cell in miniature.
struct IslandCount: View {
    let value: Int?
    let glyph: String
    let alarm: Bool
    let stale: Bool

    var body: some View {
        HStack(spacing: 3) {
            Image(systemName: glyph)
                .font(.system(size: 12, weight: .bold))
                .foregroundStyle(alarm && !stale ? WidgetTheme.needsYou : WidgetTheme.muted)
                .accessibilityHidden(true)
            FleetCountMark(value: value, alarm: alarm, stale: stale)
        }
    }
}

/// How old the card is: "3 min ago", counted by the system from the last
/// refresh, in whole minutes on iOS 18 (iOS 17's relative style also counts
/// seconds, "3 min, 12 sec ago" — accepted there). It replaced "live",
/// which a card could wear for half an hour without a word from the Mac.
/// The dot is green until the card goes stale, grey after; the words carry
/// the meaning, so colour is never the only signal. An unstamped card (an
/// older relay) draws a dash rather than a guess.
struct FleetFreshness: View {
    let updated: Date?
    let stale: Bool

    var body: some View {
        HStack(spacing: 4) {
            Circle()
                .fill(stale ? WidgetTheme.muted : WidgetTheme.accent)
                .frame(width: 6, height: 6)
            age
                .font(.system(size: 12))
                .foregroundStyle(WidgetTheme.muted)
        }
        .accessibilityHidden(true)
    }

    @ViewBuilder private var age: some View {
        if let updated {
            if #available(iOS 18.0, *) {
                Text(.currentDate, format: .reference(to: updated,
                                                      allowedFields: [.hour, .minute],
                                                      maxFieldCount: 1))
            } else {
                Text("\(Text(updated, style: .relative)) ago")
            }
        } else {
            Text("\u{2013}")
        }
    }
}

/// The nickname and what it wants — `askLine`: "wants to run a command",
/// "edit a file", … for a classed permission ask, the kind's own words
/// otherwise. The words are spelled, never colour alone.
struct NeedsYouWords: View {
    let state: NeedsYouAttributes.ContentState
    let stale: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(state.nickname.isEmpty ? "an agent" : state.nickname)
                .font(.system(size: 12))
                .foregroundStyle(WidgetTheme.muted)
                .fixedSize(horizontal: false, vertical: true)
            Text(state.askLine)
                .font(.system(size: 16, weight: .bold))
                .foregroundStyle(stale ? WidgetTheme.muted : WidgetTheme.text)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

/// The running wait clock, counting up from the moment the row went quiet;
/// a dash once the card is stale.
struct NeedsYouClock: View {
    let state: NeedsYouAttributes.ContentState
    let stale: Bool
    /// The island's pill passes 12: an outer `.font` cannot shrink it,
    /// because the inner one wins.
    var size: CGFloat = 15

    var body: some View {
        if stale || state.since <= 0 {
            Text("\u{2013}")
                .font(.system(size: size, design: .monospaced))
                .foregroundStyle(WidgetTheme.muted)
        } else {
            Text(state.sinceDate, style: .timer)
                .font(.system(size: size, design: .monospaced))
                .monospacedDigit()
                .foregroundStyle(WidgetTheme.needsYou)
                .multilineTextAlignment(.trailing)
        }
    }
}

/// One count, for the island's compact and minimal slots.
struct FleetCountMark: View {
    let value: Int?
    let alarm: Bool
    let stale: Bool

    var body: some View {
        Text(value.map(String.init) ?? "\u{2013}")
            .font(.system(size: 15, weight: .bold, design: .monospaced))
            .foregroundStyle(stale ? WidgetTheme.muted : (alarm ? WidgetTheme.needsYou : WidgetTheme.text))
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// One sentence for a screen reader, assembled only from what the card
/// draws — the system reads the timer itself, so it is not restated.
enum NeedsYouSpoken {
    static func label(state: NeedsYouAttributes.ContentState, stale: Bool) -> String {
        var parts: [String] = []
        if state.hasFace {
            parts.append((state.nickname.isEmpty ? "an agent" : state.nickname)
                         + " " + state.askLine)
            if !state.work.isEmpty { parts.append(state.work) }
        } else {
            parts.append(state.workingLine)
            parts.append(state.standingByLine)
        }
        if let count = state.queueCount, count > 0 {
            var queued = count == 1 ? "1 question queued" : "\(count) questions queued"
            if let top = NeedsYouAttributes.QueueSource.phrase(state.queueTopSource) {
                queued += ", the oldest blocking one is \(top)"
            }
            parts.append(queued)
        }
        if stale { parts.append("last heard a while ago") }
        return parts.joined(separator: ", ")
    }
}
