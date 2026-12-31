import Combine
import SwiftUI

/// The Map's **Flow** view (`docs/fleet-map-contract.md`, *Flow*). It asks
/// while it is on screen and at no other time: at once, on a changed board (at
/// least three seconds apart) and once a minute. It holds the client without
/// observing it, so a fleet frame redraws nothing here.
struct CardFlowPane: View, Equatable {
    let client: DaemonClient
    let projects: [String]
    let visible: Bool
    let press: (CardFlow.Lane) -> Void

    @State private var answer: CardFlow.Answer?
    @State private var failed = false
    @State private var readAt: Date?
    @State private var askedAt = Date.distantPast

    static func == (a: CardFlowPane, b: CardFlowPane) -> Bool {
        a.projects == b.projects && a.visible == b.visible && a.client === b.client
    }

    private struct Key: Equatable {
        let projects: [String]
        let visible: Bool
    }

    var body: some View {
        // A minute is the finest thing a time here says.
        TimelineView(.periodic(from: .now, by: 60)) { context in
            if let answer {
                CardFlowBoard(answer: answer, now: context.date.timeIntervalSince1970,
                              stale: failed ? readAt : nil,
                              press: press)
            } else {
                Text(failed ? "The flow of work could not be read." : "Reading the flow of work")
                    .lookFont(.detail).foregroundStyle(Look.muted)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .task(id: Key(projects: projects, visible: visible)) {
            guard visible else { return }
            while !Task.isCancelled {
                await ask()
                try? await Task.sleep(nanoseconds: 60_000_000_000)
            }
        }
        .task(id: Key(projects: projects, visible: visible)) {
            guard visible else { return }
            // Every start, stop and merge changes the board. The newest change
            // is kept while this waits out the three seconds.
            let changes = client.boardFeed.$board.dropFirst()
                .buffer(size: 1, prefetch: .keepFull, whenFull: .dropOldest)
            for await _ in changes.values {
                let wait = 3 - Date().timeIntervalSince(askedAt)
                if wait > 0 {
                    try? await Task.sleep(nanoseconds: UInt64(wait * 1_000_000_000))
                }
                if Task.isCancelled { return }
                await ask()
            }
        }
    }

    @MainActor
    private func ask() async {
        askedAt = Date()
        let got = await client.cardFlow(projects: projects)
        if Task.isCancelled { return }
        guard let got, got.available else {
            failed = true
            return
        }
        answer = got
        readAt = Date()
        failed = false
    }
}

/// One answer, drawn: the headline, the day's counts, the column heads, a lane
/// for each moving card and the fold.
struct CardFlowBoard: View {
    let answer: CardFlow.Answer
    let now: Double
    var stale: Date?
    let press: (CardFlow.Lane) -> Void

    static let left: CGFloat = 270
    /// The room a lane's colour wash leaves round its words.
    static let inset: CGFloat = 8
    static let narrowBelow: CGFloat = 700

    @State private var width: CGFloat = 900

    private struct Width: PreferenceKey {
        static let defaultValue: CGFloat = 0
        static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) {
            value = max(value, nextValue())
        }
    }

    private static let clock: DateFormatter = {
        let format = DateFormatter()
        format.dateFormat = "HH:mm"
        return format
    }()

    private static func clockWords(_ time: Double) -> String {
        clock.string(from: Date(timeIntervalSince1970: time))
    }

    private var narrow: Bool { width > 0 && width < Self.narrowBelow }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(answer.say.line)
                .lookFont(.strong)
                .foregroundStyle(tone)
                .fixedSize(horizontal: false, vertical: true)
            Text(counts).lookFont(.detail).foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            if let stale {
                Text("Not updated since \(Self.clock.string(from: stale))")
                    .lookFont(.detail).foregroundStyle(Look.warning)
            }
            if !answer.lanes.isEmpty {
                heads
                VStack(spacing: 0) {
                    ForEach(answer.lanes) { lane in
                        CardFlowLane(lane: lane, now: now, narrow: narrow) { press(lane) }
                    }
                }
            }
            if !answer.waiting.line.isEmpty {
                Text(answer.waiting.line + oldest)
                    .lookFont(.detail).foregroundStyle(Look.muted)
            }
            if answer.more > 0 {
                Text("\(answer.more) more lanes are not shown")
                    .lookFont(.detail).foregroundStyle(Look.muted)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(GeometryReader { geo in
            Color.clear.preference(key: Width.self, value: geo.size.width)
        })
        .onPreferenceChange(Width.self) { if abs(width - $0) > 0.5 { width = $0 } }
    }

    private var tone: LookColor {
        switch answer.say.tone {
        case "stopped": return Look.danger
        case "slow": return Look.warning
        default: return Look.text
        }
    }

    private var oldest: String {
        answer.waiting.oldest > 0
            ? ", the oldest for \(CardFlow.time(now - answer.waiting.oldest))" : ""
    }

    private var counts: String {
        let day = answer.sinceStart
        func many(_ n: Int, _ one: String, _ several: String) -> String {
            "\(n) \(n == 1 ? one : several)"
        }
        return "Since \(Self.clockWords(day.since)): \(day.merged) merged, "
            + many(day.stopped, "merge stopped", "merges stopped") + ", "
            + many(day.repairs, "repair", "repairs") + ", "
            + many(day.failedTests, "failed test run", "failed test runs") + ", "
            + "\(day.inTestLine) in the test line now"
    }

    private var heads: some View {
        HStack(spacing: 14) {
            if !narrow { Color.clear.frame(width: Self.left, height: 1) }
            GeometryReader { geo in
                ForEach(answer.columns) { column in
                    let at = CardFlow.index(column.id)
                    let wide = (CardFlow.edges[at + 1] - CardFlow.edges[at]) * geo.size.width
                    VStack(alignment: .leading, spacing: 0) {
                        Text(narrow ? column.short : column.name)
                            .lookFont(.fine, .semibold).foregroundStyle(Look.muted)
                        if column.half > 0 && !narrow {
                            Text("usually \(CardFlow.time(column.half))")
                                .lookFont(.fine).foregroundStyle(Look.subtle)
                        }
                    }
                    .lineLimit(1)
                    .frame(width: wide, alignment: .leading)
                    .offset(x: CardFlow.edges[at] * geo.size.width)
                }
            }
            .frame(height: 28)
        }
        .padding(.horizontal, Self.inset)
        .accessibilityHidden(true)
    }
}

/// One card's lane: its name and words, and its face on the track. One button
/// and one VoiceOver sentence.
private struct CardFlowLane: View {
    let lane: CardFlow.Lane
    let now: Double
    let narrow: Bool
    let action: () -> Void

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        Button(action: action) {
            Group {
                if narrow {
                    VStack(alignment: .leading, spacing: 0) {
                        title
                        track(face: 22).frame(height: 30)
                        words
                    }
                    .frame(height: 78)
                } else {
                    HStack(spacing: 14) {
                        VStack(alignment: .leading, spacing: 2) {
                            title
                            words
                        }
                        .frame(width: CardFlowBoard.left, alignment: .leading)
                        track(face: 32)
                    }
                    .frame(height: 54)
                }
            }
            .padding(.horizontal, CardFlowBoard.inset)
            .background(wash)
            .overlay(alignment: .top) { Rectangle().fill(Look.line).frame(height: 1) }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityElement(children: .ignore)
        .accessibilityAddTraits(.isButton)
        .accessibilityLabel("\(lane.title), \(lane.project). \(CardFlow.words(lane, now: now))")
        .accessibilityAction(.default, action)
    }

    private var title: some View {
        Text(lane.title).lookFont(.body, .semibold).foregroundStyle(Look.text).lineLimit(1)
    }

    private var words: some View {
        // Two lines: a stop says why, and the row has the room.
        Text(CardFlow.words(lane, now: now))
            .lookFont(.detail).foregroundStyle(wordColor).lineLimit(2)
    }

    private var wordColor: LookColor {
        switch lane.state {
        case "slow": return Look.warning
        case "stopped", "retrying": return Look.danger
        default: return Look.muted
        }
    }

    private var mark: LookColor {
        switch lane.state {
        case "slow": return Look.warning
        case "stopped", "retrying": return Look.danger
        case "waiting": return Look.subtle
        default: return Look.accent
        }
    }

    @ViewBuilder
    private var wash: some View {
        switch lane.state {
        case "slow": Rectangle().fill(Look.warningSoft)
        case "stopped", "retrying": Rectangle().fill(Look.dangerSoft)
        default: Color.clear
        }
    }

    private var sign: String {
        switch lane.state {
        case "slow": return "\u{2026}"
        case "stopped", "retrying": return "!"
        case "merged": return "\u{2713}"
        default: return ""
        }
    }

    private func track(face: CGFloat) -> some View {
        GeometryReader { geo in
            let wide = geo.size.width
            let middle = geo.size.height / 2
            let at = CardFlow.index(lane.column)
            let x = CardFlow.face(lane, now: now) * wide
            ZStack {
                ForEach(0..<CardFlow.columnIds.count, id: \.self) { column in
                    bar(column, wide: wide, middle: middle, fill: Look.track)
                }
                ForEach(lane.past.indices, id: \.self) { index in
                    let past = lane.past[index]
                    let column = CardFlow.index(past.column)
                    bar(column, wide: wide, middle: middle, fill: Look.subtle)
                    // Never under the face, which stands in its own column.
                    if !narrow && column != at {
                        Text(CardFlow.time(past.seconds))
                            .lookFont(.fine).foregroundStyle(Look.muted).lineLimit(1)
                            .position(x: (CardFlow.edges[column] + CardFlow.edges[column + 1])
                                          / 2 * wide, y: 9)
                    }
                }
                ForEach(lane.skipped, id: \.self) { name in
                    let column = CardFlow.index(name)
                    Path { path in
                        path.move(to: CGPoint(x: CardFlow.edges[column] * wide + 3, y: middle))
                        path.addLine(to: CGPoint(x: CardFlow.edges[column + 1] * wide - 3,
                                                 y: middle))
                    }
                    .stroke(Look.subtle, style: StrokeStyle(lineWidth: 2, dash: [2, 3]))
                }
                if lane.known {
                    Rectangle().fill(Look.subtle)
                        .frame(width: 2, height: 12)
                        .position(x: CardFlow.place(column: lane.column,
                                                    share: CardFlow.usualShare) * wide,
                                  y: middle)
                }
                let start = CardFlow.edges[at] * wide + 3
                Capsule().fill(mark)
                    .frame(width: max(0, x - start), height: 4)
                    .position(x: (start + x) / 2, y: middle)
                portrait(face)
                    .position(x: x, y: middle)
            }
            .animation(Motion.animation(.easeInOut(duration: 0.7), reduced: reduceMotion),
                       value: CardFlow.slides(reduceMotion: reduceMotion) ? lane.column : "")
        }
    }

    private func bar(_ column: Int, wide: CGFloat, middle: CGFloat,
                     fill: LookColor) -> some View {
        let from = CardFlow.edges[column] * wide + 3
        let to = CardFlow.edges[column + 1] * wide - 3
        return Capsule().fill(fill)
            .frame(width: max(0, to - from), height: 4)
            .position(x: (from + to) / 2, y: middle)
    }

    private func portrait(_ size: CGFloat) -> some View {
        ZStack {
            // The dark set's canvas in both looks: the portraits are lit for it.
            Circle().fill(Look.canvas.color(.dark, moreContrast: false))
            if !lane.face.isEmpty, let image = Cast.portrait(lane.face) {
                Image(nsImage: image).interpolation(.high).resizable().scaledToFill()
            }
        }
        .frame(width: size, height: size)
        .clipShape(Circle())
        .saturation(lane.state == "waiting" ? 0.3 : 1)
        .overlay(Circle().stroke(mark, lineWidth: 2).padding(-2))
        .overlay(alignment: .bottomTrailing) {
            if !sign.isEmpty {
                Text(sign).lookFont(.fine, .bold).foregroundStyle(Look.card)
                    .frame(width: 15, height: 15)
                    .background(Circle().fill(mark))
                    .offset(x: 5, y: 5)
            }
        }
    }
}
