import SwiftUI
import WidgetKit

/// The Lock Screen circular tile: a number and a word. Meaning is carried by
/// form — the word and the number's weight — because vibrant mode flattens
/// every colour to one white material.
struct CircularFleetView: View {
    let summary: FleetSummary
    let stale: Bool

    private var centre: TickRing.Centre {
        TickRing.centre(needsYou: summary.needsYou,
                        working: summary.working,
                        stale: stale)
    }

    /// The word under the number, in the person's words.
    private var word: String {
        if summary.needsYou > 0 { return stale ? "waited" : "wait" }
        if summary.working > 0 { return "work" }
        return "idle"
    }

    var body: some View {
        // Counts stay readable on a locked phone on purpose: this view is
        // the Lock Screen tile, and hiding the counts here would blank the
        // circle permanently. A number and a word, no project or session
        // name.
        VStack(spacing: -2) {
            Text(centre.text)
                .font(.system(size: 24,
                              weight: centre.waiting ? .bold : .regular))
                .minimumScaleFactor(0.6)
                .lineLimit(1)
            Text(word)
                .font(.system(size: 12, weight: .semibold))
                .lineLimit(1)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(TickRing.spoken(needsYou: summary.needsYou,
                                            working: summary.working,
                                            stale: stale))
        .widgetURL(FleetLinks.tagged(URL(string: "bobphone://needs"), from: .widget))
    }
}

/// Never-heard-from-the-Mac placeholder: the mark alone, so the circle
/// is never blank.
struct CircularEmptyView: View {
    var body: some View {
        WidgetBrandMark(size: 22)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("Dark Army, open the app")
            .widgetURL(FleetLinks.tagged(URL(string: "bobphone://needs"), from: .widget))
    }
}
