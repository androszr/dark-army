import SwiftUI

// The pieces of the Agents list (`FleetView`): a row, a heading, the card a
// group's rows stand in, the filter's button, the foot and the Recently page.

/// What one row draws, worked out from the roster before the list sees it.
struct AgentRowFacts {
    var title: String
    var detail: String
    var face: String
    var state: LookFace.State
    var end = AgentsRules.EndWord(words: "")
    /// Why the last press on this agent did not go.
    var note = ""
    /// The press the note answers, so a second one in the same words is new.
    var noteID = ""
}

/// An agent or a lead over `LookRow`.
struct AgentRow: View {
    let facts: AgentRowFacts
    let opens: () -> Void
    var putAway: () -> Void = {}
    /// The row's own note has been drawn: the refusal is read.
    var noted: () -> Void = {}

    private var tone: LookTag.Tone {
        switch facts.end.tone {
        case .needsYou: return .needsYou
        case .good: return .good
        case .warning: return .warning
        case .plain: return .plain
        }
    }

    var body: some View {
        LookRow(symbol: "person", title: facts.title, detail: facts.detail, opens: opens,
                face: (slug: facts.face, state: facts.state),
                trailing: facts.end.words, trailingTone: tone,
                note: facts.note, onNote: putAway)
            .onChange(of: facts.noteID + facts.note, initial: true) { _, _ in
                if !facts.note.isEmpty { noted() }
            }
    }
}

/// A group's name.
struct AgentsHeading: View {
    let title: String

    var body: some View {
        Text(title)
            .lookFont(.lead)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityAddTraits(.isHeader)
    }
}

/// One row's share of its group's card: a list row each, so the swipe works,
/// drawn so the group reads as one `LookCard`.
struct AgentsCardSlice: View {
    let first: Bool
    let last: Bool

    var body: some View {
        UnevenRoundedRectangle(
            topLeadingRadius: first ? Look.Radius.card : 0,
            bottomLeadingRadius: last ? Look.Radius.card : 0,
            bottomTrailingRadius: last ? Look.Radius.card : 0,
            topTrailingRadius: first ? Look.Radius.card : 0,
            style: .continuous)
            .fill(Look.card)
            // `LookCard`'s edge under more contrast.
            .lookContrastEdge(AgentsCardOutline(first: first, last: last))
            .padding(.horizontal, Look.Size.edge)
    }
}

/// The part of a group card's outline one row draws: the two sides, and the
/// top or the foot where the row is the first or the last.
struct AgentsCardOutline: InsettableShape {
    let first: Bool
    let last: Bool
    var inset: CGFloat = 0

    func inset(by amount: CGFloat) -> AgentsCardOutline {
        var next = self
        next.inset += amount
        return next
    }

    func path(in rect: CGRect) -> Path {
        let left = rect.minX + inset, right = rect.maxX - inset
        let top = rect.minY + (first ? inset : 0), foot = rect.maxY - (last ? inset : 0)
        let radius = Look.Radius.card - inset
        var path = Path()
        path.move(to: CGPoint(x: left, y: foot - (last ? radius : 0)))
        path.addLine(to: CGPoint(x: left, y: top + (first ? radius : 0)))
        if first {
            path.addArc(tangent1End: CGPoint(x: left, y: top),
                        tangent2End: CGPoint(x: left + radius, y: top), radius: radius)
            path.addLine(to: CGPoint(x: right - radius, y: top))
            path.addArc(tangent1End: CGPoint(x: right, y: top),
                        tangent2End: CGPoint(x: right, y: top + radius), radius: radius)
        } else {
            path.move(to: CGPoint(x: right, y: top))
        }
        path.addLine(to: CGPoint(x: right, y: foot - (last ? radius : 0)))
        if last {
            path.addArc(tangent1End: CGPoint(x: right, y: foot),
                        tangent2End: CGPoint(x: right - radius, y: foot), radius: radius)
            path.addLine(to: CGPoint(x: left + radius, y: foot))
            path.addArc(tangent1End: CGPoint(x: left, y: foot),
                        tangent2End: CGPoint(x: left, y: foot - radius), radius: radius)
        }
        return path
    }
}

extension View {
    /// The place a row takes in a group's card.
    func agentsCardRow(first: Bool, last: Bool) -> some View {
        self
            .padding(.horizontal, Look.Size.edge * 2)
            .padding(.top, first ? 4 : 0)
            .padding(.bottom, last ? 4 : 0)
            .listRowInsets(EdgeInsets())
            .listRowSeparator(.hidden)
            .listRowBackground(AgentsCardSlice(first: first, last: last))
    }

    /// A row that stands on the page itself.
    func agentsPageRow(top: CGFloat = 0, bottom: CGFloat = 0) -> some View {
        self
            .listRowInsets(EdgeInsets(top: top, leading: Look.Size.edge,
                                      bottom: bottom, trailing: Look.Size.edge))
            .listRowSeparator(.hidden)
            .listRowBackground(Look.canvas.adaptive)
    }
}

/// The one filter button beside the headline.
struct AgentsFilterButton: View {
    let projects: [String]
    let active: String
    let terminalsOnly: Bool
    let offersTerminal: Bool
    let choose: (String) -> Void
    let toggleTerminals: () -> Void
    let newTerminal: () -> Void
    let catchUp: () -> Void

    private var on: Bool { !active.isEmpty || terminalsOnly }

    var body: some View {
        Menu {
            item("All projects", on: active.isEmpty) { choose("") }
            ForEach(projects, id: \.self) { name in
                item(name, on: active == name) { choose(name) }
            }
            Divider()
            item("Only with a terminal", on: terminalsOnly, action: toggleTerminals)
            if offersTerminal {
                DecryptButton(action: newTerminal) {
                    Label("New terminal…", systemImage: "plus")
                }
            }
            DecryptButton(action: catchUp) {
                Label("Catch up", systemImage: "clock.arrow.circlepath")
            }
        } label: {
            Image(systemName: "line.3.horizontal.decrease")
                .accessibilityHidden(true)
                .lookFont(.body, .semibold)
                .foregroundStyle(on ? Look.accent : Look.text)
                .padding(10)
                .frame(minWidth: 44, minHeight: 44)
                .background(Circle().fill(on ? Look.accentSoft : Look.card))
                .lookContrastEdge(Circle())
                .contentShape(Circle())
        }
        .accessibilityLabel("Filter")
        .accessibilityValue(on ? "on" : "off")
        .accessibilityHint("Narrows the list, or starts a terminal")
    }

    private func item(_ title: String, on: Bool, action: @escaping () -> Void) -> some View {
        DecryptButton(action: action) {
            if on {
                Label(title, systemImage: "checkmark")
            } else {
                Text(title)
            }
        }
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

/// Catch up and Recently, at the foot.
struct AgentsFoot: View {
    let catchUp: () -> Void
    let recently: () -> Void

    var body: some View {
        LookCard {
            VStack(spacing: 0) {
                LookRow(symbol: "clock.arrow.circlepath", title: "Catch up",
                        detail: "What happened across your projects", opens: catchUp)
                MacDivider()
                LookRow(symbol: "list.bullet", title: "Recently",
                        detail: "What your agents did", opens: recently)
            }
        }
    }
}

/// The Mac's diary on a page of its own, until Catch up takes it in.
struct RecentlyPage: View {
    @ObservedObject var client: PhoneClient

    var body: some View {
        List {
            if client.refreshing {
                AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                 spoken: "Checking with the Mac")
                    .id("refresh")
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            if client.log.isEmpty {
                CommentLine(text: "nothing yet")
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            RecentlySection(client: client)
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .background(Theme.bg)
        .tint(Theme.phosphor)
        .navigationTitle("recently")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar(.visible, for: .navigationBar)
        .task { await client.fetchLog(force: true) }
        .refreshable {
            PhoneAnalytics.shared.pulled()
            await client.refreshNow()
            await client.fetchLog(force: true)
        }
    }
}
