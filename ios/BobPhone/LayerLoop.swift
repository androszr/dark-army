import SwiftUI
import UIKit

/// A decoration that repeats for ever, run by Core Animation: the phone's
/// copy of the panel's `LayerLoop`.
///
/// A `TimelineView` at thirty frames a second, or a `repeatForever`
/// animation, makes SwiftUI lay the whole chat out on every frame, however
/// small the piece it moves. The phone's graphics system plays a layer's
/// animation by itself, so here a frame costs the app nothing.
///
/// Every loop takes its phase from the clock, so several carets breathe
/// together. Not moving, the piece is drawn whole and still.
struct LayerLoop: UIViewRepresentable {
    enum Kind: Equatable {
        /// A rounded block breathing between `low` and full, `seconds` for
        /// there and back, on a sine or easing in and out, with a halo of its
        /// own colour where asked.
        case breath(corner: CGFloat, low: Float, seconds: Double, halo: Bool = false,
                    sine: Bool = false)
        /// A glow crossing the strip from left to right.
        case sweep
    }

    let kind: Kind
    let tint: Color
    let moving: Bool

    func makeUIView(context: Context) -> LayerLoopView { LayerLoopView(kind: kind) }

    func updateUIView(_ view: LayerLoopView, context: Context) {
        view.show(tint: UIColor(tint), moving: moving)
    }
}

final class LayerLoopView: UIView {
    static let key = "loop"
    static let sweepSpan: CGFloat = 140
    static let sweepSeconds = 1.6
    /// The sine is sampled this often.
    static let samples = 30.0

    private let kind: LayerLoop.Kind
    private let piece: CALayer
    private var tint = UIColor.clear
    private var moving = false
    private var drawnSize = CGSize(width: -1, height: -1)

    /// Whether Core Animation is playing the loop now.
    var isLooping: Bool { piece.animationKeys()?.contains(Self.key) == true }

    init(kind: LayerLoop.Kind) {
        self.kind = kind
        piece = kind == .sweep ? CAGradientLayer() : CALayer()
        super.init(frame: .zero)
        isUserInteractionEnabled = false
        isAccessibilityElement = false
        layer.masksToBounds = kind == .sweep
        layer.addSublayer(piece)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("not built from a nib") }

    func show(tint: UIColor, moving: Bool) {
        guard tint != self.tint || moving != self.moving else { return }
        self.tint = tint
        self.moving = moving
        paint()
        restart()
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        guard bounds.size != drawnSize else { return }
        drawnSize = bounds.size
        paint()
        restart()
    }

    /// A layer that leaves its window loses its animations.
    override func didMoveToWindow() {
        super.didMoveToWindow()
        paint()
        restart()
    }

    /// Light, dark and more contrast each resolve the colour again.
    override func traitCollectionDidChange(_ previous: UITraitCollection?) {
        super.traitCollectionDidChange(previous)
        paint()
    }

    private func paint() {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        defer { CATransaction.commit() }
        let colour = tint.resolvedColor(with: traitCollection).cgColor
        switch kind {
        case .breath(let corner, _, _, let halo, _):
            piece.frame = bounds
            piece.backgroundColor = colour
            piece.cornerRadius = corner
            guard halo else { return }
            piece.shadowColor = colour
            piece.shadowOpacity = 0.7
            piece.shadowRadius = 4
            piece.shadowOffset = .zero
        case .sweep:
            guard let glow = piece as? CAGradientLayer else { return }
            // Parked off the left edge; the loop carries it across.
            glow.frame = CGRect(x: -Self.sweepSpan, y: 0, width: Self.sweepSpan,
                                height: bounds.height)
            let clear = colour.copy(alpha: 0) ?? colour
            glow.colors = [clear, colour, clear]
            glow.startPoint = CGPoint(x: 0, y: 0.5)
            glow.endPoint = CGPoint(x: 1, y: 0.5)
        }
    }

    private func restart() {
        piece.removeAnimation(forKey: Self.key)
        guard moving, window != nil, bounds.width > 0 else { return }
        let loop: CAAnimation
        let period: Double
        switch kind {
        case .breath(_, let low, let seconds, _, true):
            let steps = max(2, Int((seconds * Self.samples).rounded()))
            let breath = CAKeyframeAnimation(keyPath: "opacity")
            breath.values = (0...steps).map { step -> Float in
                let turn = Double(step) / Double(steps) * 2 * .pi
                return low + (1 - low) * Float(0.5 + 0.5 * sin(turn))
            }
            breath.duration = seconds
            period = seconds
            loop = breath
        case .breath(_, let low, let seconds, _, false):
            let breath = CABasicAnimation(keyPath: "opacity")
            breath.fromValue = low
            breath.toValue = 1
            breath.duration = seconds / 2
            breath.autoreverses = true
            breath.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
            period = seconds
            loop = breath
        case .sweep:
            let cross = CABasicAnimation(keyPath: "position.x")
            cross.fromValue = -Self.sweepSpan / 2
            cross.toValue = bounds.width + Self.sweepSpan / 2
            cross.duration = Self.sweepSeconds
            period = Self.sweepSeconds
            loop = cross
        }
        loop.timeOffset = CACurrentMediaTime().truncatingRemainder(dividingBy: period)
        loop.repeatCount = .infinity
        loop.isRemovedOnCompletion = false
        piece.add(loop, forKey: Self.key)
    }
}
