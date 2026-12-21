import AppIntents
import SwiftUI
import WidgetKit

/// Control Center and Lock Screen controls (iOS 18). Both only **open** the
/// app with `OpenURLIntent` (the system opens the URL, so it works whichever
/// process runs the control) — through the router, behind the Face-ID gate like any link — and
/// write nothing: no pairing, no network, no verb. "Pause everything" is
/// not offered: the phone has no such verb in `PhoneActions` (and the Mac's
/// kill switch is not a phone write).
///
/// The count is the App Group note's `needsYou`, read in the control's
/// value provider; the app reloads the control with the tile
/// (`FleetLinks.needsYouControlKind`).
@available(iOS 18.0, *)
struct NeedsYouControl: ControlWidget {
    struct Provider: ControlValueProvider {
        var previewValue: Int { 0 }
        func currentValue() async throws -> Int {
            FleetSummary.load()?.needsYou ?? 0
        }
    }

    var body: some ControlWidgetConfiguration {
        StaticControlConfiguration(kind: FleetLinks.needsYouControlKind,
                                   provider: Provider()) { count in
            ControlWidgetButton(action: OpenURLIntent(FleetLinks.needsYouURL)) {
                Label(Self.title(count), systemImage: "exclamationmark.bubble")
            }
        }
        .displayName("Needs you")
        .description("How many agents need you. Opens the Needs you tab.")
    }

    /// The control's words for a count; pure.
    static func title(_ count: Int) -> String {
        count == 1 ? "1 needs you" : "\(count) need you"
    }
}

@available(iOS 18.0, *)
struct NewCardControl: ControlWidget {
    var body: some ControlWidgetConfiguration {
        StaticControlConfiguration(kind: "BobNewCardControl") {
            ControlWidgetButton(action: OpenURLIntent(FleetLinks.newCardURL)) {
                Label("New card", systemImage: "plus")
            }
        }
        .displayName("New card")
        .description("Opens Dark Army on a new card.")
    }
}

/// Opens the Chief Agent's chat already listening (`bobphone://chief?talk=1`).
/// A control cannot record: the microphone starts in the app, behind its face
/// check. `OpenURLIntent`, so no App Intent of Dark Army's own is added.
@available(iOS 18.0, *)
struct ChiefTalkControl: ControlWidget {
    var body: some ControlWidgetConfiguration {
        StaticControlConfiguration(kind: FleetLinks.chiefTalkControlKind) {
            ControlWidgetButton(action: OpenURLIntent(FleetLinks.chiefTalkURL)) {
                Label("Talk to Chief Agent", systemImage: "mic")
            }
        }
        .displayName("Talk to Chief Agent")
        .description("Opens Dark Army on the Chief Agent's chat, listening.")
    }
}

/// A mic glyph on the Lock Screen or Home Screen that opens the Chief Agent's
/// chat, listening. One entry that never reloads: no network, no note read.
struct ChiefTalkWidget: Widget {
    struct Entry: TimelineEntry { let date: Date }

    struct Provider: TimelineProvider {
        func placeholder(in context: Context) -> Entry { Entry(date: Date()) }
        func getSnapshot(in context: Context, completion: @escaping (Entry) -> Void) {
            completion(Entry(date: Date()))
        }
        func getTimeline(in context: Context, completion: @escaping (Timeline<Entry>) -> Void) {
            completion(Timeline(entries: [Entry(date: Date())], policy: .never))
        }
    }

    struct Face: View {
        @Environment(\.widgetFamily) private var family
        var body: some View {
            VStack(spacing: 4) {
                Image(systemName: "mic.fill")
                    .font(.system(size: family == .accessoryCircular ? 22 : 34, weight: .semibold))
                if family != .accessoryCircular {
                    Text("Chief Agent")
                        .font(.system(.footnote, design: .monospaced).weight(.semibold))
                }
            }
            .widgetURL(FleetLinks.chiefTalkWidgetURL)
            .containerBackground(for: .widget) { Color.clear }
            .accessibilityLabel("Talk to the Chief Agent")
        }
    }

    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "BobChiefTalkWidget", provider: Provider()) { _ in
            Face()
        }
        .configurationDisplayName("Talk to Chief Agent")
        .description("Opens the Chief Agent's chat, listening.")
        .supportedFamilies([.accessoryCircular, .systemSmall])
    }
}
