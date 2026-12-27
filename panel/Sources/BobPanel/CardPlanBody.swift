import SwiftUI

/// A plan as a page: a calm width whatever the window's, its technical half
/// folded.
struct CardPlanBody: View {
    static let width: CGFloat = 720
    private let source: String
    @Binding private var detailOpen: Bool

    init(source: String, detailOpen: Binding<Bool>) {
        self.source = source
        _detailOpen = detailOpen
    }

    var body: some View {
        let split = PlanSplit.split(source)
        VStack(alignment: .leading, spacing: 14) {
            LookProse(split.summary, reader: .plan)
            if let detail = split.detail {
                CardFold("For the builder", note: "Technical detail", open: $detailOpen) {
                    VStack(alignment: .leading, spacing: 12) {
                        PlanDiagram(source: source, part: .files)
                        LookProse(detail, reader: .plan)
                    }
                }
            } else {
                PlanDiagram(source: source, part: .files)
            }
        }
        .frame(maxWidth: Self.width, alignment: .leading)
    }
}

/// A document in reading type that follows the text size.
struct LookProse: View {
    private let source: String
    private let reader: DocumentProse.Reader
    @ScaledMetric(relativeTo: .body) private var size: CGFloat = Look.TypeSize.body

    init(_ source: String, reader: DocumentProse.Reader) {
        self.source = source
        self.reader = reader
    }

    var body: some View {
        DocumentProseView(source: source, base: size, reader: reader)
            .equatable()
            .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// A part of a page behind its name, shut until it is pressed.
struct CardFold<Content: View>: View {
    private let title: String
    private let note: String
    @Binding private var open: Bool
    private let content: Content

    init(_ title: String, note: String = "", open: Binding<Bool>,
         @ViewBuilder content: () -> Content) {
        self.title = title
        self.note = note
        _open = open
        self.content = content()
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        VStack(alignment: .leading, spacing: 0) {
            DecryptButton { open.toggle() } label: {
                HStack(spacing: 10) {
                    Image(systemName: "chevron.right")
                        .lookFont(.fine, .semibold)
                        .rotationEffect(.degrees(open ? 90 : 0))
                        .foregroundStyle(Look.muted)
                        .accessibilityHidden(true)
                    Text(title).lookFont(.strong).foregroundStyle(Look.text)
                    Spacer(minLength: 8)
                    Text(note).lookFont(.fine).foregroundStyle(Look.muted)
                }
                .padding(.horizontal, 14)
                .frame(minHeight: Look.Size.group)
                .contentShape(shape)
            }
            .buttonStyle(LookBareStyle(shape: shape))
            .accessibilityLabel(note.isEmpty ? title : "\(title), \(note)")
            .accessibilityValue(open ? "shown" : "hidden")
            if open {
                content
                    .padding(.horizontal, 14)
                    .padding(.bottom, 14)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .background(shape.fill(Look.card))
    }
}

/// Where a card's plan stands, from what the daemon sends: the approved
/// digest, the digest of the text on screen and the approval's time. The
/// phone's sentences (`ios/BobPhone/CardPlanBody.swift`).
enum PlanApprovalStatus: Equatable {
    case notYet
    case approved(Date?)
    case changed

    static func decide(approved: String, digest: String,
                       approvedAt: Double) -> PlanApprovalStatus {
        if approved.isEmpty { return .notYet }
        guard approved == digest else { return .changed }
        // 0 is "never stamped".
        return .approved(approvedAt > 0 ? Date(timeIntervalSince1970: approvedAt) : nil)
    }

    var sentence: String {
        switch self {
        case .notYet: return "Not approved yet"
        case .changed: return "Changed since you approved it"
        case .approved(let date):
            guard let date else { return "Approved" }
            return "Approved on " + date.formatted(date: .abbreviated, time: .shortened)
        }
    }

    var tone: LookTag.Tone {
        switch self {
        case .notYet, .changed: return .warning
        case .approved: return .good
        }
    }
}
