import SwiftUI

// Quiet time (`docs/quiet-time.md`): the moon beside the board and its list.
// The daemon composes the state and every line; the panel draws them and
// sends the press.

/// `board.quiet_time`. Absent from an older daemon, which also sends no
/// `quiet_time_writable`, so no moon is drawn.
struct QuietTime: Decodable, Equatable {
    var state = "off"
    var line = ""
    var detail = ""
    var start: Double = 0
    var until: Double = 0
    var paused = 0
    var finishing = 0

    enum CodingKeys: String, CodingKey {
        case state, line, detail, start, until, paused, finishing
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        state = c.value(.state, "off")
        line = c.value(.line, "")
        detail = c.value(.detail, "")
        start = c.value(.start, 0)
        until = c.value(.until, 0)
        paused = c.value(.paused, 0)
        finishing = c.value(.finishing, 0)
    }
}

enum QuietTimeRules {
    struct Verb: Equatable {
        let title: String
        let op: String
        var length = ""
    }

    /// What may be pressed while quiet time is in `state`: the banner's
    /// buttons and the top of the moon's list.
    static func running(_ state: String) -> [Verb] {
        switch state {
        case "on": return [Verb(title: "End now", op: "end"),
                           Verb(title: "One hour more", op: "extend")]
        case "planned": return [Verb(title: "Cancel", op: "end")]
        default: return []
        }
    }

    static let choices = [
        Verb(title: "For 1 hour", op: "start", length: "1h"),
        Verb(title: "For 2 hours", op: "start", length: "2h"),
        Verb(title: "For 4 hours", op: "start", length: "4h"),
        Verb(title: "For 8 hours", op: "start", length: "8h"),
        Verb(title: "Until tomorrow morning", op: "start", length: "morning"),
    ]

    static func wallClock(_ date: Date, calendar: Calendar = .current) -> String {
        let parts = calendar.dateComponents([.hour, .minute], from: date)
        return String(format: "%02d:%02d", parts.hour ?? 0, parts.minute ?? 0)
    }
}

struct QuietTimeMenu: View {
    @ObservedObject var client: DaemonClient
    let close: () -> Void

    @State private var from = Date()
    @State private var to = Date().addingTimeInterval(3600)
    @State private var between = false
    @State private var refusal = ""

    var body: some View {
        let quiet = client.snapshot.board.quietTime
        VStack(alignment: .leading, spacing: 2) {
            Text(quiet.state == "off" ? "Quiet time" : quiet.line)
                .lookFont(.body, .semibold)
                .foregroundStyle(Look.text)
                .padding(.horizontal, 8)
            ForEach(QuietTimeRules.running(quiet.state), id: \.title) { row($0) }
            Divider()
            ForEach(QuietTimeRules.choices, id: \.title) { row($0) }
            // A later window is refused while agents rest.
            if quiet.state != "on" && quiet.state != "easing" {
                Toggle("Between two times…", isOn: $between)
                    .padding(.horizontal, 8)
                    .clickable()
                if between {
                    DatePicker("From", selection: $from, displayedComponents: .hourAndMinute)
                        .padding(.horizontal, 8)
                        .clickable()
                    DatePicker("To", selection: $to, displayedComponents: .hourAndMinute)
                        .padding(.horizontal, 8)
                        .clickable()
                    row(QuietTimeRules.Verb(title: "Set quiet time", op: "start",
                                            length: "between"))
                }
            }
            if !refusal.isEmpty {
                Text(refusal).lookFont(.detail).foregroundStyle(Look.muted)
                    .padding(.horizontal, 8)
            }
        }
        .padding(6)
        .frame(width: 240)
    }

    private func row(_ verb: QuietTimeRules.Verb) -> some View {
        Button {
            Task { @MainActor in
                let result = await client.quietTime(
                    op: verb.op, length: verb.length,
                    from: QuietTimeRules.wallClock(from), to: QuietTimeRules.wallClock(to))
                await client.refresh()
                if result.ok { close() } else { refusal = result.detail }
            }
        } label: {
            HStack {
                Text(verb.title).lookFont(.body).foregroundStyle(Look.text)
                Spacer(minLength: 12)
            }
            .padding(.horizontal, 8)
            .frame(minHeight: 28)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
    }
}
