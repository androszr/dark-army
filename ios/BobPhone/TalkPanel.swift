import SwiftUI
import UIKit

/// The voice panel over the message field: the words as they are heard, the
/// level bars and how to finish. Covers the field while a finger holds, or
/// while a talk link listens.
struct TalkPanel: View {
    /// What was heard so far.
    let words: String
    /// A finger is down (hold to talk); false for a talk link.
    let held: Bool
    /// The finger has slid far enough away to cancel.
    let cancelling: Bool
    let send: () -> Void
    let cancel: () -> Void
    @ObservedObject private var level = DictationLevel.shared
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        ScrollView {
            VStack(spacing: Look.Size.gap) {
                Text(words.isEmpty ? "Listening\u{2026}" : words)
                    .lookFont(.body)
                    .foregroundStyle(Look.text)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
                bars
                Image(systemName: "mic.fill")
                    .lookFont(.headline)
                    .foregroundStyle(Look.accentInk)
                    .frame(width: 72, height: 72)
                    .background(Circle().fill(cancelling ? Look.raised : Look.accent))
                    .accessibilityHidden(true)
                if held {
                    Text(cancelling ? "Let go to cancel" : "Let go to send")
                        .lookFont(.strong)
                        .foregroundStyle(cancelling ? Look.warning : Look.text)
                    Text("Slide away to cancel")
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                } else {
                    AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 8) {
                        DecryptButton("Press to send", action: send)
                            .buttonStyle(.look(.main, wide: true))
                        DecryptButton("Cancel", action: cancel)
                            .buttonStyle(.look(.plain, wide: true))
                    }
                }
            }
            .frame(maxWidth: .infinity)
            .padding(Look.Size.edge)
        }
        .scrollBounceBehavior(.basedOnSize)
        .frame(maxHeight: 340)
        .background(RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
            .fill(Look.card))
        .lookContrastEdge(RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous))
        .padding(.horizontal, 14)
        .padding(.bottom, 4)
        .accessibilityElement(children: .contain)
    }

    /// The level: nine bars, a still ring under Reduce Motion.
    @ViewBuilder
    private var bars: some View {
        if reduceMotion {
            Circle().strokeBorder(Look.accent, lineWidth: 3)
                .frame(width: 24, height: 24)
                .accessibilityHidden(true)
        } else {
            HStack(spacing: 5) {
                ForEach(0..<9, id: \.self) { i in
                    let near = 1 - Double(abs(i - 4)) / 6
                    Capsule().fill(Look.accent)
                        .frame(width: 5, height: 6 + 26 * level.level * near)
                }
            }
            .frame(height: 34)
            .animation(Motion.animation(.easeOut(duration: 0.1), reduced: reduceMotion),
                       value: level.level)
            .accessibilityHidden(true)
        }
    }
}

/// Why the microphone (or the camera) did not start: a solid card above the
/// field. It never touches what was typed.
struct MicNotice: View {
    /// What the refusal was, beside the words; nil for the camera's.
    let kind: DictationRefusal?
    let sentence: String
    let close: () -> Void
    @Environment(\.openURL) private var openURL
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    static let consentLine = "The microphone is off for Dark Army. Turn it on in Settings to talk instead of typing."
    static let cameraLine = "The camera is off for Dark Army. Turn it on in Settings to take a picture."

    private var words: String {
        kind == .consent ? (sentence == MicNotice.cameraLine ? sentence : MicNotice.consentLine) : sentence
    }

    var body: some View {
        LookCard {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                HStack(alignment: .top, spacing: 8) {
                    Image(systemName: sentence == MessageFieldRules.unreadableLine
                            ? "photo" : "mic.slash.fill")
                        .foregroundStyle(Look.warning)
                        .accessibilityHidden(true)
                    Text(words)
                        .lookFont(.detail)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    DecryptButton(action: close) {
                        Image(systemName: "xmark")
                            .foregroundStyle(Look.muted)
                            .frame(width: Look.Size.target, height: Look.Size.target)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Close")
                }
                if kind == .consent {
                    DecryptButton("Open Settings") {
                        if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
                    }
                    .buttonStyle(.look(.main, wide: true))
                }
            }
        }
        .padding(.horizontal, 14)
        .padding(.bottom, 4)
    }
}
