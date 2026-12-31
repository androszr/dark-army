import SwiftUI

/// The Dashboard's Map box: the road (**Work**), the org chart (**Team**) or
/// one lane per moving card (**Flow**), and the gauges under it. Every press is the Dashboard's own.
struct DashboardRoadBox: View {
    enum Side: String { case work, team, flow }

    let road: WorkRoad.Road
    let expanded: Bool
    @Binding var side: Side
    @Binding var chosen: WorkRoad.Stage?
    let face: (WorkRoad.Row) -> WorkRoadView.Face?
    let verbs: (WorkRoad.Stage) -> [LookVerb]
    let rowVerb: (WorkRoad.Row) -> LookVerb?
    let open: (WorkRoad.Row) -> Void
    let count: (_ stage: String, _ verb: String) -> Void
    let onExpand: () -> Void
    let team: AnyView
    var flow = AnyView(EmptyView())

    var body: some View {
        LookCard {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                HStack(spacing: Look.Size.gap) {
                    Text("Map").lookFont(.lead).foregroundStyle(Look.text)
                        .accessibilityAddTraits(.isHeader)
                    LookSegments(items: [(Side.work.rawValue, "Work"), (Side.team.rawValue, "Team"),
                                         (Side.flow.rawValue, "Flow")],
                                 choice: Binding(get: { side.rawValue }, set: { word in
                        side = Side(rawValue: word) ?? .work
                        count("map", side.rawValue)
                    }))
                    Spacer(minLength: 0)
                    LookVerbButton(verb: LookVerb(
                        id: "road-expand", title: expanded ? "Collapse" : "Expand",
                        role: .quiet, action: onExpand), size: .small)
                }
                switch side {
                case .work: work
                case .team: team
                case .flow: flow
                }
            }
        }
    }

    private var work: some View {
        // A minute is the finest thing an age says.
        TimelineView(.periodic(from: .now, by: 60)) { context in
            let now = context.date.timeIntervalSince1970
            VStack(alignment: .leading, spacing: Look.Size.edge) {
                WorkRoadView(road: road, now: now, chosen: chosen, mayStandWide: true,
                             face: face) { stage in
                    chosen = chosen == stage ? nil : stage
                    count(stage.rawValue, chosen == nil ? "close" : "open")
                }
                if let chosen {
                    WorkRoadDetail(stage: chosen, road: road, now: now, verbs: verbs(chosen),
                                   face: face, rowVerb: rowVerb, open: open)
                }
            }
        }
    }
}

/// What can slow the road from outside it: a name, a figure, one press.
struct DashboardGauge: View {
    let name: String
    let value: String
    var note = ""
    var warn = false
    let action: () -> Void

    static let minWidth: CGFloat = 170

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        Button(action: action) {
            VStack(alignment: .leading, spacing: 2) {
                Text(name).lookFont(.detail).foregroundStyle(Look.muted)
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(value).lookFont(.lead).monospacedDigit()
                        .foregroundStyle(warn ? Look.warning : Look.text)
                    Text(note).lookFont(.detail).foregroundStyle(Look.muted)
                }
                .lineLimit(1)
            }
            .padding(.horizontal, Look.Size.edge).padding(.vertical, 10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(shape.fill(Look.card))
            .contentShape(shape)
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityElement(children: .combine)
    }
}
