import SwiftUI

private extension View {
    /// The Mac's pointing hand (`Cursor.swift`); a finger has none.
    func clickable() -> some View { self }
}

/// The road drawn: the headline, the stages with their piles, and what a
/// pressed stage opens. It decides nothing (`WorkRoad.swift`) and every press
/// is handed back. The two copies (`panel/Sources/BobPanel/WorkRoadView.swift`,
/// `ios/BobPhone/WorkRoadView.swift`) are byte-equal from
/// `struct WorkRoadView: View {` down (`test_work_road.py`).
struct WorkRoadView: View {
    /// Who stands at a card: the face and whether it works now.
    typealias Face = (slug: String, state: LookFace.State)

    let road: WorkRoad.Road
    let now: Double
    let chosen: WorkRoad.Stage?
    /// Side by side where there is room for it; the phone always stacks.
    let mayStandWide: Bool
    let face: (WorkRoad.Row) -> Face?
    let press: (WorkRoad.Stage) -> Void

    @Environment(\.dynamicTypeSize) private var textSize

    static let stageMin: CGFloat = 116
    static let gap: CGFloat = 16

    var body: some View {
        let stages = WorkRoad.stages(road, now: now)
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            headline
            if mayStandWide {
                ViewThatFits(in: .horizontal) {
                    wide(stages)
                    tall(stages)
                }
            } else {
                tall(stages)
            }
            legend(stages)
        }
    }

    // MARK: - the headline

    private var slow: WorkRoad.Stage? { WorkRoad.Stage(rawValue: road.slow) }

    @ViewBuilder
    private var headline: some View {
        if let slow {
            DecryptButton(action: { press(slow) }) {
                words
                    .padding(Look.Size.gap)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(shape.fill(Look.warningSoft))
                    .overlay(shape.strokeBorder(Look.warning.opacity(0.55)))
                    .contentShape(shape)
            }
            .buttonStyle(.plain)
            .clickable()
            .accessibilityElement(children: .combine)
            .accessibilityHint("Shows the cards at \(slow.name)")
        } else if !road.title.isEmpty {
            words.accessibilityElement(children: .combine)
        }
    }

    private var words: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(road.title).lookFont(.lead)
                .foregroundStyle(slow == nil ? Look.accent : Look.warning)
            Text(road.line).lookFont(.body).foregroundStyle(Look.text)
        }
        .multilineTextAlignment(.leading)
        .fixedSize(horizontal: false, vertical: true)
    }

    private var shape: RoundedRectangle {
        RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
    }

    // MARK: - side by side

    private func wide(_ stages: [WorkRoad.Facts]) -> some View {
        HStack(alignment: .top, spacing: 0) {
            ForEach(stages) { facts in
                stage(facts) {
                    VStack(alignment: .leading, spacing: 6) {
                        name(facts)
                        figure(facts)
                        faces(facts)
                        Spacer(minLength: 0)
                        pile(facts)
                        note(facts)
                    }
                    .frame(maxWidth: .infinity, minHeight: 150, maxHeight: .infinity,
                           alignment: .topLeading)
                }
                .frame(minWidth: Self.stageMin, idealWidth: Self.stageMin,
                       maxWidth: .infinity, maxHeight: .infinity)
                if facts.id != stages.last?.id {
                    joint(facts).frame(width: Self.gap, height: 2).padding(.top, 34)
                }
            }
        }
        .fixedSize(horizontal: false, vertical: true)
    }

    // MARK: - top to bottom

    private func tall(_ stages: [WorkRoad.Facts]) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(stages) { facts in
                stage(facts) {
                    // One rule for every stage, so the columns line up.
                    if textSize.isAccessibilitySize {
                        VStack(alignment: .leading, spacing: 6) {
                            name(facts)
                            figure(facts)
                            faces(facts)
                            pile(facts)
                            note(facts)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                    } else {
                        HStack(alignment: .top, spacing: Look.Size.gap) {
                            VStack(alignment: .leading, spacing: 0) {
                                name(facts)
                                figure(facts)
                            }
                            .frame(width: 124, alignment: .leading)
                            VStack(alignment: .leading, spacing: 6) {
                                faces(facts)
                                pile(facts)
                                note(facts)
                            }
                            .frame(maxWidth: .infinity, alignment: .leading)
                        }
                    }
                }
                if facts.id != stages.last?.id {
                    joint(facts).frame(width: 2, height: 10).padding(.leading, 26)
                }
            }
        }
    }

    // MARK: - one stage

    private func stage<Content: View>(_ facts: WorkRoad.Facts,
                                      @ViewBuilder content: () -> Content) -> some View {
        let open = chosen == facts.stage
        return DecryptButton(action: { press(facts.stage) }) {
            content()
                .padding(Look.Size.gap)
                .background(shape.fill(open ? Look.raised : Look.canvas))
                .overlay(shape.strokeBorder(
                    facts.slow ? Look.warning : open ? Look.accent : Look.line,
                    lineWidth: facts.slow || open ? 1.5 : 1))
                .contentShape(shape)
        }
        .buttonStyle(.plain)
        .clickable()
        // Never `.ignore`: on a button it drops the press.
        .accessibilityElement(children: .combine)
        .accessibilityLabel(facts.spoken)
        .accessibilityAddTraits(open ? [.isButton, .isSelected] : .isButton)
        .accessibilityHint("Shows this stage's cards")
    }

    private func name(_ facts: WorkRoad.Facts) -> some View {
        Text(facts.stage.name).lookFont(.strong)
            .foregroundStyle(facts.slow ? Look.warning : Look.muted)
            .multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func figure(_ facts: WorkRoad.Facts) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 5) {
            Text(facts.figure).lookFont(.headline).monospacedDigit()
                .foregroundStyle(Look.text)
            if !facts.unit.isEmpty {
                Text(facts.unit).lookFont(.detail).foregroundStyle(Look.muted)
            }
        }
        .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder
    private func faces(_ facts: WorkRoad.Facts) -> some View {
        let here = facts.rows.compactMap(face).prefix(4)
        if !here.isEmpty {
            HStack(spacing: 4) {
                ForEach(Array(here.enumerated()), id: \.offset) { _, one in
                    LookFace(slug: one.slug, state: one.state, size: 28)
                }
            }
        }
    }

    @ViewBuilder
    private func pile(_ facts: WorkRoad.Facts) -> some View {
        if !facts.ages.isEmpty || facts.free > 0 {
            RoadWrap(spacing: 4) {
                ForEach(Array(facts.ages.enumerated()), id: \.offset) { _, age in
                    RoadBlock(age: age)
                }
                ForEach(0..<facts.free, id: \.self) { _ in RoadBlock(age: nil) }
                if facts.more > 0 {
                    Text("+\(facts.more)").lookFont(.fine).foregroundStyle(Look.muted)
                }
            }
        }
    }

    private func note(_ facts: WorkRoad.Facts) -> some View {
        Text(facts.note).lookFont(.detail)
            .foregroundStyle(facts.warn ? Look.warning : Look.muted)
            .multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
    }

    /// The line to the next stage: broken where work does not leave.
    private func joint(_ facts: WorkRoad.Facts) -> some View {
        RoadLine(broken: facts.stopped)
            .stroke(facts.stopped ? Look.warning : Look.line,
                    style: StrokeStyle(lineWidth: 2, dash: facts.stopped ? [3, 3] : []))
            .accessibilityHidden(true)
    }

    @ViewBuilder
    private func legend(_ stages: [WorkRoad.Facts]) -> some View {
        if stages.contains(where: { $0.stage != .tests && !$0.ages.isEmpty }) {
            RoadWrap(spacing: 14) {
                key(.fresh, "under 4 h")
                key(.waiting, "4 to 10 h")
                key(.old, "over 10 h")
            }
            .accessibilityHidden(true)
        }
    }

    private func key(_ age: WorkRoad.Age, _ words: String) -> some View {
        HStack(spacing: 6) {
            RoadBlock(age: age)
            Text(words).lookFont(.fine).foregroundStyle(Look.muted)
        }
    }
}

/// One waiting card: brighter the longer it waits. No age is a free place.
struct RoadBlock: View {
    let age: WorkRoad.Age?

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 3, style: .continuous)
        Group {
            switch age {
            case .fresh: shape.fill(Look.subtle.opacity(0.55))
            case .waiting: shape.fill(Look.warning.opacity(0.5))
            case .old: shape.fill(Look.warning)
            case nil: shape.strokeBorder(Look.subtle, style: StrokeStyle(lineWidth: 1, dash: [3, 2]))
            }
        }
        .frame(width: 16, height: 11)
    }
}

/// A straight line along the longer side of its frame.
private struct RoadLine: Shape {
    let broken: Bool

    func path(in rect: CGRect) -> Path {
        var path = Path()
        if rect.width > rect.height {
            path.move(to: CGPoint(x: rect.minX, y: rect.midY))
            path.addLine(to: CGPoint(x: rect.maxX, y: rect.midY))
        } else {
            path.move(to: CGPoint(x: rect.midX, y: rect.minY))
            path.addLine(to: CGPoint(x: rect.midX, y: rect.maxY))
        }
        return path
    }
}

/// Children in rows, wrapping at the width they are given.
struct RoadWrap: Layout {
    var spacing: CGFloat = 4

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews,
                      cache: inout Void) -> CGSize {
        place(subviews, width: proposal.width ?? .infinity).size
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize,
                       subviews: Subviews, cache: inout Void) {
        let spots = place(subviews, width: bounds.width).spots
        for (view, spot) in zip(subviews, spots) {
            view.place(at: CGPoint(x: bounds.minX + spot.x, y: bounds.minY + spot.y),
                       proposal: .unspecified)
        }
    }

    private func place(_ subviews: Subviews, width: CGFloat) -> (size: CGSize, spots: [CGPoint]) {
        var spots: [CGPoint] = []
        var x: CGFloat = 0, y: CGFloat = 0, tallest: CGFloat = 0, widest: CGFloat = 0
        for view in subviews {
            let size = view.sizeThatFits(.unspecified)
            if x > 0, x + size.width > width {
                x = 0
                y += tallest + 4
                tallest = 0
            }
            spots.append(CGPoint(x: x, y: y))
            x += size.width + spacing
            tallest = max(tallest, size.height)
            widest = max(widest, x - spacing)
        }
        return (CGSize(width: min(widest, width), height: y + tallest), spots)
    }
}

/// What a pressed stage opens: why, the buttons that exist for it, its cards.
struct WorkRoadDetail: View {
    let stage: WorkRoad.Stage
    let road: WorkRoad.Road
    let now: Double
    let verbs: [LookVerb]
    let face: (WorkRoad.Row) -> WorkRoadView.Face?
    /// A row's own button, nil where the card has none to offer here.
    let rowVerb: (WorkRoad.Row) -> LookVerb?
    let open: (WorkRoad.Row) -> Void
    @State private var all = false

    static let rowCap = 6

    var body: some View {
        let rows = WorkRoad.stages(road, now: now)
            .first { $0.stage == stage }?.rows ?? []
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            VStack(alignment: .leading, spacing: 4) {
                Text(stage.name).lookFont(.lead).foregroundStyle(Look.text)
                    .accessibilityAddTraits(.isHeader)
                Text(WorkRoad.detail(stage, road: road)).lookFont(.body)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !verbs.isEmpty {
                RoadWrap(spacing: 8) {
                    ForEach(verbs) { LookVerbButton(verb: $0, size: .small) }
                }
            }
            if !rows.isEmpty {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(all ? rows : Array(rows.prefix(Self.rowCap))) { row in
                        Divider().overlay(Look.line)
                        line(row)
                    }
                    if rows.count > Self.rowCap, !all {
                        Divider().overlay(Look.line)
                        DecryptButton(action: { all = true }) {
                            Text("Show all \(rows.count)").lookFont(.strong)
                                .foregroundStyle(Look.accent)
                                .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .clickable()
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .id(stage)
    }

    private func line(_ row: WorkRoad.Row) -> some View {
        HStack(alignment: .center, spacing: Look.Size.gap) {
            DecryptButton(action: { open(row) }) {
                HStack(alignment: .center, spacing: Look.Size.gap) {
                    Group {
                        if let one = face(row) {
                            LookFace(slug: one.slug, state: one.state, size: 28)
                        } else {
                            RoadBlock(age: stage == .main ? .fresh
                                      : WorkRoad.Age.of(since: row.since, now: now))
                        }
                    }
                    .frame(width: 28)
                    .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(row.title).lookFont(.body).foregroundStyle(Look.text)
                        if !row.line.isEmpty {
                            Text(row.line).lookFont(.detail).foregroundStyle(Look.muted)
                        }
                    }
                    .multilineTextAlignment(.leading)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    Text(WorkRoad.age(since: row.since, now: now))
                        .lookFont(.detail).monospacedDigit()
                        .foregroundStyle(Look.muted).layoutPriority(1)
                }
                .padding(.vertical, 8)
                .frame(minHeight: 44)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .clickable()
            .accessibilityElement(children: .combine)
            .accessibilityHint("Opens the card")
            if let verb = rowVerb(row) {
                LookVerbButton(verb: verb, size: .small).layoutPriority(1)
            }
        }
    }
}
