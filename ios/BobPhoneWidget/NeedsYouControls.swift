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
                Label(Self.title(count), systemImage: "hand.raised.fill")
            }
        }
        .displayName("Needs you")
        .description("How many agents need you. Opens the Needs you tab.")
    }

    /// The control's words for a count; pure.
    static func title(_ count: Int) -> String {
        if count <= 0 { return "Needs you" }
        return count == 1 ? "1 needs you" : "\(count) need you"
    }
}

@available(iOS 18.0, *)
struct NewCardControl: ControlWidget {
    var body: some ControlWidgetConfiguration {
        StaticControlConfiguration(kind: "BobNewCardControl") {
            ControlWidgetButton(action: OpenURLIntent(FleetLinks.newCardURL)) {
                Label("New idea", systemImage: "plus")
            }
        }
        .displayName("New idea")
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
                Label("Talk to the Chief", systemImage: "mic")
            }
        }
        .displayName("Talk to the Chief")
        .description("Opens Dark Army on the Chief's chat, listening.")
    }
}

/// The Chief's tile: his face, the microphone and how many of his questions
/// wait, or how old the note is; a tap opens his chat, listening. The entries
/// read the app's note and never fetch; the app reloads it with the fleet tile, inside the same
/// budget.
struct ChiefTalkWidget: Widget {
    struct Entry: TimelineEntry {
        let date: Date
        var waiting: Int?
        /// When the app last heard from the Mac, for an old note.
        var heard = Date(timeIntervalSince1970: 0)
        var old = false
    }

    /// Now, and the moment the note turns old (`generatedAt + dimAfter`, the
    /// fleet tile's own rule): past it the count gives way to its age.
    static func entries(note: FleetSummary?, now: Date) -> [Entry] {
        guard let note else { return [Entry(date: now)] }
        let heard = Date(timeIntervalSince1970: note.generatedAt)
        let turns = heard.addingTimeInterval(note.dimAfter)
        let first = Entry(date: now, waiting: note.chiefWaiting, heard: heard,
                          old: now >= turns)
        guard !first.old else { return [first] }
        return [first, Entry(date: turns, waiting: note.chiefWaiting, heard: heard, old: true)]
    }

    struct Provider: TimelineProvider {
        func placeholder(in context: Context) -> Entry { Entry(date: Date()) }
        func getSnapshot(in context: Context, completion: @escaping (Entry) -> Void) {
            completion(current()[0])
        }
        func getTimeline(in context: Context, completion: @escaping (Timeline<Entry>) -> Void) {
            completion(Timeline(entries: current(), policy: .never))
        }
        private func current() -> [Entry] {
            ChiefTalkWidget.entries(note: FleetSummary.load(), now: Date())
        }
    }

    static let title = "Talk to the Chief"

    /// "3 questions wait", "No questions wait", or nil where the count is
    /// unknown.
    static func waitingLine(_ count: Int?) -> String? {
        guard let count else { return nil }
        if count <= 0 { return "No questions wait" }
        return count == 1 ? "1 question waits" : "\(count) questions wait"
    }

    struct Face: View {
        @Environment(\.widgetFamily) private var family
        var waiting: Int?
        var heard = Date(timeIntervalSince1970: 0)
        var old = false

        /// The second line: the count while the note is fresh, its age after.
        private var line: Text? {
            if old { return LastHeardLines.line(heard) }
            return ChiefTalkWidget.waitingLine(waiting).map { Text($0) }
        }

        private var spoken: Text {
            let title = Text(ChiefTalkWidget.title)
            guard let line else { return title }
            return Text("\(title), \(line)")
        }

        var body: some View {
            Group {
                if family == .accessoryCircular {
                    Image(systemName: "mic.fill")
                        .font(.system(size: 22, weight: .semibold))
                } else {
                    tile
                }
            }
            .widgetURL(FleetLinks.chiefTalkWidgetURL)
            .containerBackground(for: .widget) {
                if family == .accessoryCircular { Color.clear } else { WidgetTheme.bg }
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(spoken)
        }

        /// The larger face where the phone has the room for it.
        private var tile: some View {
            ViewThatFits(in: .vertical) {
                tile(face: 54)
                tile(face: 38)
            }
        }

        private func tile(face: CGFloat) -> some View {
            VStack(alignment: .leading, spacing: 4) {
                HStack {
                    WidgetRingFace(slug: "chief", rule: "work", size: face)
                    Spacer(minLength: 4)
                    Image(systemName: "mic.fill")
                        .font(.system(size: 18, weight: .semibold))
                        .foregroundStyle(WidgetTheme.accentInk)
                        .frame(width: 40, height: 40)
                        .background(Circle().fill(WidgetTheme.accent))
                        .widgetAccentable()
                }
                Spacer(minLength: 0)
                Text(ChiefTalkWidget.title)
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(WidgetTheme.text)
                    .fixedSize(horizontal: false, vertical: true)
                if let line {
                    line
                        .font(.system(size: 12))
                        .foregroundStyle(old ? WidgetTheme.attention : WidgetTheme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        }
    }

    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "BobChiefTalkWidget", provider: Provider()) { entry in
            Face(waiting: entry.waiting, heard: entry.heard, old: entry.old)
        }
        .configurationDisplayName("Talk to the Chief")
        .description("Opens the Chief's chat, listening.")
        .supportedFamilies([.accessoryCircular, .systemSmall])
    }
}
