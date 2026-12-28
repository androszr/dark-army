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

    var body: some View {
        // Counts stay readable on a locked phone on purpose: this view is
        // the Lock Screen tile, and hiding the counts here would blank the
        // circle permanently. A number and a word, no project or session
        // name.
        VStack(spacing: -2) {
            if centre.text.isEmpty {
                WidgetBrandMark(size: 22)
                    .padding(.bottom, 2)
            } else {
                Text(centre.text)
                    .font(.system(size: 24,
                                  weight: centre.waiting ? .bold : .regular))
                    .minimumScaleFactor(0.6)
                    .lineLimit(1)
            }
            Text(WidgetWords.circle(summary, stale: stale))
                .font(.system(size: 12, weight: .semibold))
                .lineLimit(1)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(TickRing.spoken(needsYou: summary.needsYou,
                                            working: summary.working,
                                            stale: stale))
        .widgetURL(WidgetPress.address(.circle, summary, stale: stale))
    }
}

/// Never-heard-from-the-Mac placeholder: the mark and one word.
struct CircularEmptyView: View {
    var body: some View {
        VStack(spacing: 0) {
            WidgetBrandMark(size: 22)
            Text("open")
                .font(.system(size: 12, weight: .semibold))
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Dark Army, open the app")
        .widgetURL(WidgetPress.address(.circle, nil, stale: false))
    }
}
