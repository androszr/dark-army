import SwiftUI

/// One warning in a full sentence, with its one button where there is one.
/// Solid, never glass: it lies over content. The window's banners stand
/// under the toolbar (`WindowBanners`); a project's stand above its content.
struct LookBanner: View {
    enum Tone: Equatable { case plain, warning, failed }

    let tone: Tone
    let title: String
    var detail: String = ""
    var verb: LookVerb? = nil
    /// A second button (the log beside Restart).
    var second: LookVerb? = nil
    var busy: Bool = false
    /// The daemon's refusal of the press, in its words.
    var refusal: String = ""

    private var symbol: String {
        switch tone {
        case .plain: return "info.circle.fill"
        case .warning: return "exclamationmark.triangle.fill"
        case .failed: return "wifi.slash"
        }
    }

    private var ink: LookColor {
        switch tone {
        case .plain: return Look.muted
        case .warning: return Look.warning
        case .failed: return Look.danger
        }
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous)
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .center, spacing: 10) {
                Image(systemName: symbol)
                    .foregroundStyle(ink)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 1) {
                    Text(title)
                        .lookFont(.body, .semibold)
                        .foregroundStyle(tone == .failed ? Look.danger : Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    if !detail.isEmpty {
                        Text(detail)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                if let verb {
                    LookVerbButton(verb: verb)
                        .disabled(busy)
                        .fixedSize()
                }
                if let second {
                    LookVerbButton(verb: second)
                        .fixedSize()
                }
            }
            if !refusal.isEmpty {
                LookRefused(words: refusal)
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(shape.fill(Look.raised))
        .lookContrastEdge(shape)
        .accessibilityElement(children: .contain)
    }
}
