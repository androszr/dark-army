import AppKit
import SwiftUI

/// What only a newcomer's first hour needs to see: what this Mac still lacks,
/// a Claude that has not reported in, and one sentence before an agent is
/// started for the first time (`docs/first-run-checklist.md`).

// MARK: - Setup rows

/// One thing this Mac still lacks (`setup_checks.py`), drawn verbatim.
struct SetupRow: Equatable, Identifiable {
    var id = ""
    var state = ""
    var title = ""
    var detail = ""
    var command = ""

    /// The rows worth drawing: `ok` rows and rows with no words are nothing.
    static func problems(_ rows: [SetupRow]) -> [SetupRow] {
        rows.filter { $0.state == "problem" && !$0.title.isEmpty }
    }

    static func decode(_ raw: [Any]) -> [SetupRow] {
        raw.compactMap { $0 as? [String: Any] }.map { row in
            SetupRow(id: row["id"] as? String ?? "",
                     state: row["state"] as? String ?? "",
                     title: row["title"] as? String ?? "",
                     detail: row["detail"] as? String ?? "",
                     command: row["command"] as? String ?? "")
        }
    }
}

// MARK: - A Claude that has not reported in

/// A started Claude nothing has been heard from (`quiet_launch.py`). `id` is
/// what its terminal is read and typed by.
struct QuietLaunch: Decodable, Equatable, Identifiable {
    var id = ""
    var project = ""
    var cardId = ""
    var title = ""

    enum CodingKeys: String, CodingKey {
        case id, project, title
        case cardId = "card_id"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        project = c.value(.project, "")
        cardId = c.value(.cardId, "")
        title = c.value(.title, "")
    }

    static let line = "Claude has not reported in yet. It may be waiting for "
        + "you to sign in."
    static let action = "Open terminal"

    /// Which start it was: the card's title, else the project.
    var subject: String {
        title.isEmpty ? project : "\(project) · \(title)"
    }
}

// MARK: - The strip over the page

/// Problem rows and quiet launches, over whatever page is showing. Draws
/// nothing at all when there are neither.
struct FirstHourStrip: View {
    var rows: [SetupRow]
    var quiet: [QuietLaunch]
    var onOpen: (QuietLaunch) -> Void = { _ in }

    var body: some View {
        if !rows.isEmpty || !quiet.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                ForEach(quiet) { launch in
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        mark
                        VStack(alignment: .leading, spacing: 2) {
                            said(QuietLaunch.line, Theme.phosphorBright)
                            said(launch.subject, Theme.muted)
                        }
                        Spacer(minLength: 8)
                        Button(QuietLaunch.action) { onOpen(launch) }
                            .clickable()
                    }
                }
                ForEach(rows) { row in
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        mark
                        VStack(alignment: .leading, spacing: 2) {
                            said(row.title, Theme.phosphorBright)
                            if !row.detail.isEmpty { said(row.detail, Theme.muted) }
                            if !row.command.isEmpty {
                                Text(row.command)
                                    .font(Theme.mono(11))
                                    .foregroundStyle(Theme.phosphorBright)
                                    .textSelection(.enabled)
                            }
                        }
                        Spacer(minLength: 8)
                        if !row.command.isEmpty {
                            Button("Copy") {
                                NSPasteboard.general.clearContents()
                                NSPasteboard.general.setString(row.command,
                                                               forType: .string)
                            }
                            .clickable()
                        }
                    }
                }
            }
            .font(.caption)
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Theme.bg)
            .overlay(alignment: .bottom) { Divider() }
        }
    }

    private var mark: some View {
        Image(systemName: "exclamationmark.circle")
            .foregroundStyle(Theme.amber)
            .accessibilityHidden(true)
    }

    private func said(_ words: String, _ colour: Color) -> some View {
        Text(words)
            .foregroundStyle(colour)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// The quiet launch's own terminal: the screen Claude is waiting on, typed
/// into like any other.
struct QuietTerminalSheet: View {
    let launch: QuietLaunch
    @ObservedObject var client: DaemonClient
    var close: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(launch.subject).font(Theme.mono(12, weight: .semibold))
                Spacer(minLength: 8)
                Button("Done", action: close)
                    .keyboardShortcut(.cancelAction)
                    .clickable()
            }
            TerminalPane(agent: .stub(sessionId: launch.id), client: client)
        }
        .padding(12)
        .frame(width: 760, height: 480)
        .background(Theme.bg)
    }
}

// MARK: - Show setup again

extension Foundation.Notification.Name {
    static let panelShowSetup = Foundation.Notification.Name("bob.panelShowSetup")
}

// MARK: - An agent's first visit

extension WindowPlace: Identifiable {
    var id: String { rawValue }
}

/// The team places that start an agent on the first press. Somebody who has
/// opened one before is never asked.
enum FirstVisit {
    /// The places asked about, by `WindowPlace`'s raw name.
    static let places: [WindowPlace] = [.chief, .delivery, .support, .scout]

    static let openWord = "Open"

    /// Said by a spoken hold that would have started him.
    static let talkRefusal = "Open the Chief Agent from the window once first."

    /// The one sentence shown before the first start.
    static func sentence(_ place: WindowPlace) -> String {
        switch place {
        case .chief:
            return "The Chief Agent runs on your Claude account and may start "
                + "cards."
        case .delivery:
            return "This agent runs on your Claude account, watches how your "
                + "cards move and may repair small causes itself."
        case .support:
            return "Support Agents run on a smaller model on this Mac, through "
                + "Ollama, not on your Claude account."
        case .scout:
            return "Scout runs on your Claude account, and once you open him "
                + "he reads every day."
        default:
            return ""
        }
    }

    /// Whether this start shows the sentence first. `visited` is the panel's
    /// own record, `opened` what the Mac has seen opened.
    static func asks(_ place: WindowPlace, visited: [String],
                     opened: [String]) -> Bool {
        places.contains(place) && !visited.contains(place.rawValue)
            && !opened.contains(place.rawValue)
    }

    /// Whether a spoken hold may start the Chief Agent. It is let through
    /// while nothing has settled who this person is (no record yet, or no
    /// picture read), so it never refuses somebody who uses him daily.
    static func talkMayStart(saved: [String]?, read: Bool,
                             opened: [String]) -> Bool {
        guard let saved, read else { return true }
        return !asks(.chief, visited: saved, opened: opened)
    }

    /// What to record once the opening has decided what this Mac is, or nil
    /// to record nothing: a list already saved stands; a newcomer who was
    /// shown the setup list has visited none, so completing it later never
    /// counts for them; a Mac already set up has visited all.
    static func settled(saved: [String]?, listShown: Bool,
                        completed: Bool) -> [String]? {
        if saved != nil { return nil }
        if listShown { return [] }
        return completed ? places.map(\.rawValue) : nil
    }
}

/// The one gate every start of a team agent passes, wherever it was pressed.
/// Opening one that already runs never comes here.
@MainActor
final class FirstVisitGate: ObservableObject {
    static let shared = FirstVisitGate()

    struct Ask: Identifiable {
        let place: WindowPlace
        let start: () -> Void
        var id: String { place.rawValue }
    }

    /// The question on screen.
    @Published var pending: Ask?

    /// Run `start` now, or ask first.
    func start(_ place: WindowPlace, opened: [String],
               _ start: @escaping () -> Void) {
        guard FirstVisit.asks(place,
                              visited: PanelPlacement.agentsVisited() ?? [],
                              opened: opened) else {
            start()
            return
        }
        pending = Ask(place: place, start: start)
    }

    /// The person answered **Open**.
    func confirm(_ ask: Ask) {
        pending = nil
        var visited = PanelPlacement.agentsVisited() ?? []
        if !visited.contains(ask.place.rawValue) {
            visited.append(ask.place.rawValue)
            PanelPlacement.saveAgentsVisited(visited)
        }
        PanelAnalytics.track("first_hour_pressed",
                             ["what": "first_agent", "agent": ask.place.rawValue])
        ask.start()
    }

    /// The opening has decided (`FirstVisit.settled`).
    func settle(listShown: Bool, completed: Bool) {
        if let record = FirstVisit.settled(
            saved: PanelPlacement.agentsVisited(), listShown: listShown,
            completed: completed) {
            PanelPlacement.saveAgentsVisited(record)
        }
    }
}

struct FirstVisitSheet: View {
    let place: WindowPlace
    var cancel: () -> Void
    var open: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(place.title).font(Theme.mono(14, weight: .semibold))
                .accessibilityAddTraits(.isHeader)
            Text(FirstVisit.sentence(place))
                .font(.body)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 8) {
                Spacer(minLength: 0)
                Button("Not now", action: cancel)
                    .keyboardShortcut(.cancelAction)
                    .clickable()
                Button(FirstVisit.openWord, action: open)
                    .keyboardShortcut(.defaultAction)
                    .clickable()
            }
        }
        .foregroundStyle(Theme.phosphorBright)
        .padding(20)
        .frame(width: 420)
        .background(Theme.bg)
    }
}
