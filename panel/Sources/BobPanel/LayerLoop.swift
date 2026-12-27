import AppKit
import SwiftUI

/// A decoration that repeats for ever, run by Core Animation.
///
/// A `TimelineView` at thirty frames a second makes SwiftUI lay the whole
/// window out on every frame, however small the piece it moves, and a
/// `repeatForever` animation does so at the screen's own rate (26 Dec 2026:
/// the work card's live dot and the Chief Agent's banner). The window server
/// plays a layer's animation by itself, so here a frame costs the panel
/// nothing.
struct LayerLoop: NSViewRepresentable {
    enum Kind: Equatable {
        /// A rounded block breathing between `low` and full, `seconds` for
        /// there and back, with a halo of its own colour where asked.
        case breath(corner: CGFloat, low: Float, seconds: Double, halo: Bool = false)
        /// A glow crossing the strip from left to right.
        case sweep
    }

    let kind: Kind
    let tint: Color
    let moving: Bool

    func makeNSView(context: Context) -> LayerLoopView { LayerLoopView(kind: kind) }

    func updateNSView(_ view: LayerLoopView, context: Context) {
        view.show(tint: NSColor(tint), moving: moving)
    }
}

final class LayerLoopView: NSView {
    static let key = "loop"
    static let sweepSpan: CGFloat = 220
    static let sweepSeconds = 1.6

    private let kind: LayerLoop.Kind
    private let piece: CALayer
    private var tint = NSColor.clear
    private var moving = false
    private var drawnSize = CGSize(width: -1, height: -1)

    /// Whether Core Animation is playing the loop now.
    var isLooping: Bool { piece.animationKeys()?.contains(Self.key) == true }

    init(kind: LayerLoop.Kind) {
        self.kind = kind
        piece = kind == .sweep ? CAGradientLayer() : CALayer()
        super.init(frame: .zero)
        wantsLayer = true
        layer?.masksToBounds = kind == .sweep
        layer?.addSublayer(piece)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("not built from a nib") }

    override var isFlipped: Bool { true }
    override func hitTest(_ point: NSPoint) -> NSView? { nil }

    func show(tint: NSColor, moving: Bool) {
        guard tint != self.tint || moving != self.moving else { return }
        self.tint = tint
        self.moving = moving
        paint()
        restart()
    }

    override func layout() {
        super.layout()
        guard bounds.size != drawnSize else { return }
        drawnSize = bounds.size
        paint()
        restart()
    }

    /// A layer that leaves its window loses its animations.
    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        restart()
    }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        paint()
    }

    private func paint() {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        defer { CATransaction.commit() }
        var colour = tint.cgColor
        effectiveAppearance.performAsCurrentDrawingAppearance { colour = tint.cgColor }
        switch kind {
        case .breath(let corner, _, _, let halo):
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
        let loop: CABasicAnimation
        switch kind {
        case .breath(_, let low, let seconds, _):
            loop = CABasicAnimation(keyPath: "opacity")
            loop.fromValue = low
            loop.toValue = 1
            loop.duration = seconds / 2
            loop.autoreverses = true
            loop.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
        case .sweep:
            loop = CABasicAnimation(keyPath: "position.x")
            loop.fromValue = -Self.sweepSpan / 2
            loop.toValue = bounds.width + Self.sweepSpan / 2
            loop.duration = Self.sweepSeconds
        }
        loop.repeatCount = .infinity
        loop.isRemovedOnCompletion = false
        piece.add(loop, forKey: Self.key)
    }
}
