import SwiftUI

/// A plan in reading type, its technical half folded behind one row.
struct CardPlanBody: View {
    private let source: String
    @Binding private var detailOpen: Bool

    init(source: String, detailOpen: Binding<Bool>) {
        self.source = source
        self._detailOpen = detailOpen
    }

    var body: some View {
        let split = PlanSplitMemo.split(source)
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            text(split.summary)
            if let detail = split.detail {
                DecryptButton { detailOpen.toggle() } label: {
                    HStack(spacing: 8) {
                        Image(systemName: "chevron.right")
                            .rotationEffect(.degrees(detailOpen ? 90 : 0))
                            .accessibilityHidden(true)
                        Text("Technical detail")
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 0)
                    }
                    .lookFont(.strong)
                    .foregroundStyle(Look.accent)
                    .frame(minHeight: Look.Size.target)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Technical detail")
                .accessibilityValue(detailOpen ? "shown" : "hidden")
                .accessibilityHint(detailOpen ? "Hides the technical half of the plan"
                                              : "Shows the technical half of the plan")
                if detailOpen { text(detail) }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func text(_ source: String) -> some View { LookProse(source) }
}

/// A document in reading type that follows the phone's text size: the shared
/// renderer's system face takes a plain point size, so the size is scaled here.
struct LookProse: View {
    private let source: String
    @ScaledMetric(relativeTo: .body) private var size: CGFloat = Look.TypeSize.body

    init(_ source: String) { self.source = source }

    var body: some View {
        MarkdownText(source: source, base: size, mono: false)
            .equatable()
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// Where a card's plan stands, decided from what the Mac already sends: the
/// approved digest, the plan's current digest and the approval time. The
/// digest rule is the panel's `approveControl` verbatim, and `.changed` is
/// exactly the state the Mac's plan gate refuses a Start with. Pure.
enum PlanApprovalStatus {
    case notYet
    case approved(Date?)
    case changed

    static let notYetWords = "Not approved yet"
    static let changedWords = "Changed since you approved it"
    static let approvedPrefix = "Approved on "

    static func decide(approved: String, digest: String,
                       approvedAt: Double) -> PlanApprovalStatus {
        if approved.isEmpty { return .notYet }
        if approved == digest {
            // `0` is "never stamped", not the first second of 1970.
            return .approved(approvedAt > 0
                             ? Date(timeIntervalSince1970: approvedAt) : nil)
        }
        return .changed
    }

    var sentence: String {
        switch self {
        case .notYet:
            return PlanApprovalStatus.notYetWords
        case .changed:
            return PlanApprovalStatus.changedWords
        case .approved(let date):
            guard let date else { return "Approved" }
            return PlanApprovalStatus.approvedPrefix
                + FormatterMemo.string(date, dateStyle: .medium, timeStyle: .short)
        }
    }

    var ink: LookColor {
        switch self {
        case .notYet: return Look.muted
        case .approved: return Look.accent
        case .changed: return Look.warning
        }
    }

    var offersButton: Bool {
        if case .approved = self { return false }
        return true
    }

    var hint: String {
        switch self {
        case .notYet:
            return "Records this wording of the plan as the one that may be started."
        case .changed:
            return "The plan was edited after it was approved. "
                + "Approving records this wording as the one that may be started."
        case .approved:
            return ""
        }
    }
}
