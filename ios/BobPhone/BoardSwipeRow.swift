import SwiftUI
import UIKit

/// One button under a card of the Board.
struct BoardSwipeButton: Identifiable {
    let id: String
    var title: String
    var symbol: String
    var destructive = false
    let action: () -> Void
}

/// A card that slides two ways: right for its next step, left for the rest.
/// A side with no button does not open. A full swipe fires nothing. VoiceOver
/// has every button as an action on the card.
struct BoardSwipeRow<Content: View>: View {
    let next: [BoardSwipeButton]
    let rest: [BoardSwipeButton]
    let open: PhoneCardSwipe.Side?
    let onOpen: (PhoneCardSwipe.Side?) -> Void
    /// A finger is on the row, so the list must not reorder under it.
    var onDragging: (Bool) -> Void = { _ in }
    @ViewBuilder let content: () -> Content

    /// iOS 17's drag. Reset by SwiftUI when the gesture ends *or is
    /// cancelled* (the scroll view taking the touch), so the card never
    /// stays part-slid.
    @GestureState private var legacyDrag: CGFloat = 0
    /// iOS 18's pan travel, zeroed by the pan on its end, cancel or failure.
    @State private var panDrag: CGFloat = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var drag: CGFloat { legacyDrag + panDrag }

    private func width(_ buttons: [BoardSwipeButton]) -> CGFloat {
        CGFloat(buttons.count) * PhoneCardSwipe.buttonWidth
    }

    private var offset: CGFloat {
        PhoneCardSwipe.offset(forTranslation: drag, open: open,
                              next: width(next), rest: width(rest))
    }

    var body: some View {
        let at = offset
        slide(content()
            .accessibilityElement(children: .contain)
            .accessibilityActions {
                ForEach(next + rest) { button in
                    DecryptButton(button.title, action: button.action)
                }
            })
            .offset(x: at)
            .background(alignment: .leading) { side(next, shown: at > 0) }
            .background(alignment: .trailing) { side(rest, shown: at < 0) }
            .animation(Motion.animation(.snappy, reduced: reduceMotion), value: drag)
            .animation(Motion.animation(.snappy, reduced: reduceMotion), value: open)
            .onChange(of: drag != 0) { _, moving in onDragging(moving) }
    }

    private func side(_ buttons: [BoardSwipeButton], shown: Bool) -> some View {
        HStack(spacing: 6) {
            ForEach(buttons) { button in
                face(button, main: button.id == next.first?.id)
            }
        }
        .padding(.horizontal, 3)
        .frame(width: width(buttons))
        .opacity(shown ? 1 : 0)
        // The closed side can be neither tapped nor triggered by the row.
        .disabled(!shown)
        .accessibilityHidden(true)
        .allowsHitTesting(shown && open != nil)
    }

    private func face(_ button: BoardSwipeButton, main: Bool) -> some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        return DecryptButton(action: button.action) {
            VStack(spacing: 6) {
                Image(systemName: button.symbol)
                    .accessibilityHidden(true)
                Text(button.title)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .lookFont(.fine, .semibold)
            .foregroundStyle(main ? Look.accentInk
                             : (button.destructive ? Look.needsYou : Look.text))
            .padding(4)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(shape.fill(main ? Look.accent : Look.card))
            .lookContrastEdge(shape)
            .contentShape(shape)
        }
        // Every button of a list row is borderless: a plain one takes the
        // taps meant for its neighbours.
        .buttonStyle(.borderless)
    }

    private func settle(_ translation: CGFloat, velocity: CGFloat = 0) {
        var after = PhoneCardSwipe.openAfter(translation: translation,
                                             velocity: velocity, open: open)
        if after == .next && next.isEmpty { after = nil }
        if after == .rest && rest.isEmpty { after = nil }
        onOpen(after)
    }

    @ViewBuilder private func slide<V: View>(_ tile: V) -> some View {
        if next.isEmpty && rest.isEmpty {
            tile
        } else if #available(iOS 18.0, *) {
            tile.gesture(CardSwipePan(
                onChange: { panDrag = $0 },
                onEnd: { translation, velocity in
                    panDrag = 0
                    settle(translation, velocity: velocity)
                },
                onCancel: { panDrag = 0 }))
        } else {
            tile.simultaneousGesture(DragGesture(minimumDistance: PhoneCardSwipe.minimumDrag)
                .updating($legacyDrag) { value, state, _ in
                    guard PhoneCardSwipe.dominantHorizontal(
                        dx: value.translation.width,
                        dy: value.translation.height) else { return }
                    state = value.translation.width
                }
                .onEnded { value in
                    guard PhoneCardSwipe.dominantHorizontal(
                        dx: value.translation.width,
                        dy: value.translation.height) else { return }
                    settle(value.translation.width)
                })
        }
    }
}

/// The card's sideways pan, as UIKit's own swipe rows do it: it begins only
/// when the finger's first movement is more sideways than up or down
/// (`PhoneCardSwipe.dominantHorizontal` on the velocity), and any enclosing
/// scroll view's pan is made to wait for it to fail, so a vertical drag
/// fails it at once and scrolls, and a sideways one is never stolen. A tap
/// never moves, never begins it, and reaches the card's button untouched.
@available(iOS 18.0, *)
private struct CardSwipePan: UIGestureRecognizerRepresentable {
    let onChange: (CGFloat) -> Void
    let onEnd: (_ translation: CGFloat, _ velocity: CGFloat) -> Void
    let onCancel: () -> Void

    func makeCoordinator(converter: CoordinateSpaceConverter) -> Coordinator {
        Coordinator()
    }

    func makeUIGestureRecognizer(context: Context) -> UIPanGestureRecognizer {
        let pan = UIPanGestureRecognizer()
        pan.maximumNumberOfTouches = 1
        pan.delegate = context.coordinator
        return pan
    }

    func handleUIGestureRecognizerAction(_ recognizer: UIPanGestureRecognizer,
                                         context: Context) {
        let translation = recognizer.translation(in: recognizer.view).x
        switch recognizer.state {
        case .began, .changed:
            onChange(translation)
        case .ended:
            onEnd(translation, recognizer.velocity(in: recognizer.view).x)
        case .cancelled, .failed:
            onCancel()
        default:
            break
        }
    }

    final class Coordinator: NSObject, UIGestureRecognizerDelegate {
        func gestureRecognizerShouldBegin(_ recognizer: UIGestureRecognizer) -> Bool {
            guard let pan = recognizer as? UIPanGestureRecognizer else { return false }
            let velocity = pan.velocity(in: pan.view)
            return PhoneCardSwipe.dominantHorizontal(dx: velocity.x, dy: velocity.y)
        }

        /// The scroll view's pan waits for this one to fail: the
        /// arbitration the system's swipe rows get for free.
        func gestureRecognizer(_ recognizer: UIGestureRecognizer,
                               shouldBeRequiredToFailBy other: UIGestureRecognizer) -> Bool {
            other is UIPanGestureRecognizer && other.view is UIScrollView
        }
    }
}
