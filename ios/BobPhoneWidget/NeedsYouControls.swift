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
