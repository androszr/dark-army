import SwiftUI

/// Whether there is anything to send out or that has gone out, and how much
/// waits, among the shown projects. What the toolbar's box and the panel read.
enum BoardShip {
    static func offered(deploy: DeployGroup, live: LiveGroup, shows: (String) -> Bool) -> Bool {
        let out = deploy.available
            && (deploy.projects.contains { shows($0.project) }
                || deploy.releases.contains { shows($0.project) })
        return out || (live.available && live.cards.contains { shows($0.project) })
    }

    /// What a press on the whole panel came to, still to be read: there is a
    /// note, or its answer is on the way (""). It holds the open panel up
    /// after the last row went.
    static func reports(_ notes: [String: String]) -> Bool {
        notes[ShipNote.report] != nil || notes[ShipNote.live] != nil
    }

    static func count(_ deploy: DeployGroup, shows: (String) -> Bool) -> Int {
        guard deploy.available else { return 0 }
        var shown = deploy
        shown.projects = deploy.projects.filter { shows($0.project) }
        return DeployRules.count(shown)
    }

    /// The branches no card owns, the ones past the page included.
    static func branches(_ deploy: DeployGroup, shows: (String) -> Bool) -> Int {
        guard deploy.available else { return 0 }
        return deploy.projects.filter { shows($0.project) }
            .reduce(0) { $0 + $1.branches.count + $1.branchesMore }
    }

    /// "2 merged, not yet out \u{00B7} 3 branches with no card", the first
    /// half in the phone's words: only cards are called merged.
    static func words(_ deploy: DeployGroup, live: LiveGroup,
                      shows: (String) -> Bool) -> String {
        let shown = deploy.available ? deploy.projects.filter { shows($0.project) } : []
        let merged = ShipWords.rowDetail(
            merged: shown.reduce(0) { $0 + $1.cards.count },
            other: shown.contains { DeployRules.otherLine($0) != nil },
            live: live.available && live.cards.contains { shows($0.project) })
        let loose = branches(deploy, shows: shows)
        guard loose > 0 else { return merged }
        return merged + " \u{00B7} \(branchWords(loose)) with no card"
    }

    static func branchWords(_ count: Int) -> String {
        "\(count) \(count == 1 ? "branch" : "branches")"
    }

    static let nothing = "Nothing to ship"
    static func nothingDetail(days: Int) -> String {
        "Every merged change is out. Live changes stay listed for \(days) days."
    }

    /// What one Ship does on the way out, in its question.
    static let road = "Dark Army reviews it, fixes what the review finds, checks for secrets, "
        + "commits and pushes. A push cannot be taken back from here."

    static let width: CGFloat = 340

    /// Under this much left for the columns the panel lies over them.
    static func over(_ room: CGFloat) -> Bool {
        room - width < CGFloat(BoardColumnsRule.stageBelow)
    }
}

/// The board with the panel at its right edge: beside the columns, which keep
/// their own rule with what is left, or over them where that is too little.
struct ShipLayout: Layout {
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews,
                      cache: inout ()) -> CGSize {
        proposal.replacingUnspecifiedDimensions(by: CGSize(width: 600, height: 400))
    }

    /// No guide of its own, as `BoardBeside`: the default asks every child.
    func explicitAlignment(of guide: HorizontalAlignment, in bounds: CGRect,
                           proposal: ProposedViewSize, subviews: Subviews,
                           cache: inout ()) -> CGFloat? { nil }

    func explicitAlignment(of guide: VerticalAlignment, in bounds: CGRect,
                           proposal: ProposedViewSize, subviews: Subviews,
                           cache: inout ()) -> CGFloat? { nil }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize,
                       subviews: Subviews, cache: inout ()) {
        let open = subviews.count > 1
        let side = min(BoardShip.width, bounds.width)
        let beside = open && !BoardShip.over(bounds.width)
        subviews.first?.place(
            at: bounds.origin, anchor: .topLeading,
            proposal: ProposedViewSize(width: bounds.width - (beside ? side : 0),
                                       height: bounds.height))
        if open {
            subviews[1].place(at: CGPoint(x: bounds.maxX - side, y: bounds.minY),
                              anchor: .topLeading,
                              proposal: ProposedViewSize(width: side, height: bounds.height))
        }
    }
}

/// What is merged but not sent out, and what is live (`docs/deploy.md`). Not
/// a column: no card moves into it.
struct ShipPanel<Groups: View>: View {
    let words: String
    let close: () -> Void
    @ViewBuilder let groups: Groups

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 10) {
                Image(systemName: "shippingbox.fill")
                    .lookFont(.strong)
                    .foregroundStyle(Look.accent)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 1) {
                    Text("Ship")
                        .lookFont(.body, .semibold)
                        .foregroundStyle(Look.text)
                    Text(words)
                        .lookFont(.detail)
                        .monospacedDigit()
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 4)
                Button(action: close) {
                    Image(systemName: "xmark")
                        .lookFont(.detail, .bold)
                        .foregroundStyle(Look.muted)
                        .frame(width: 24, height: 24)
                }
                .buttonStyle(LookBareStyle(shape: Circle()))
                .accessibilityLabel("Close Ship")
            }
            .padding(12)
            ScrollView(.vertical) {
                groups
                    .padding(.horizontal, 12)
                    .padding(.bottom, Look.Size.edge)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .background(Look.raised)
        .overlay(alignment: .leading) { Rectangle().fill(Look.line).frame(width: 1) }
        .modifier(BoardFrameReport(key: "ship"))
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Ship")
    }
}
