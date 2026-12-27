import AppKit
import SwiftUI

/// **The Chief Agent's corner office**: the little scene in his column's
/// header, drawn on a 96 × 28 grid of braille-style dots. Seen side-on from
/// the doorway: an executive in a suit and tie, in a gaming chair, facing
/// his big monitor (its screen faces him, so we see its edge and the light
/// it throws), a laptop, his coffee, a plant, and the skyline through the
/// corner windows. Waiting: rolled back, feet up, sipping. Working: rolled
/// in, typing, lit by the screen. Off duty: the empty office.
/// The design was approved on the page made for it (21 Dec 2026).
enum ChiefOffice {
    static let columns = 96
    static let rows = 28

    enum Scene: Equatable { case waiting, working, away }

    /// The scene for his mood: browsing is work too, and while he asks the
    /// person he sits back and waits for the answer.
    static func scene(_ mood: ChiefBannerRules.Mood) -> Scene {
        switch mood {
        case .working, .browsing: return .working
        case .coffee, .needsYou: return .waiting
        case .offDuty: return .away
        }
    }

    /// One grid of dots.
    struct Dots: Equatable {
        let w: Int
        let h: Int
        var p: [Bool]

        init(_ w: Int, _ h: Int) {
            self.w = w
            self.h = h
            p = Array(repeating: false, count: w * h)
        }

        func on(_ x: Int, _ y: Int) -> Bool {
            x >= 0 && y >= 0 && x < w && y < h && p[y * w + x]
        }

        var count: Int { p.lazy.filter { $0 }.count }

        mutating func set(_ x: Double, _ y: Double) {
            let xi = Int(x.rounded()), yi = Int(y.rounded())
            guard xi >= 0, yi >= 0, xi < w, yi < h else { return }
            p[yi * w + xi] = true
        }

        mutating func line(_ x0: Double, _ y0: Double, _ x1: Double, _ y1: Double) {
            let n = max(abs(x1 - x0), abs(y1 - y0), 1) * 1.5
            for i in 0...Int(n.rounded(.down)) {
                let f = Double(i) / n
                set(x0 + (x1 - x0) * f, y0 + (y1 - y0) * f)
            }
        }

        mutating func arc(_ cx: Double, _ cy: Double, _ rx: Double, _ ry: Double,
                          _ a0: Double, _ a1: Double) {
            let n = max(10, Int((abs(a1 - a0) * max(rx, ry) * 1.8).rounded(.up)))
            for i in 0...n {
                let a = a0 + (a1 - a0) * Double(i) / Double(n)
                set(cx + rx * cos(a), cy + ry * sin(a))
            }
        }
    }

    /// The four colour layers, back to front.
    struct Frame: Equatable {
        var skyline = Dots(columns, rows)
        var figure = Dots(columns, rows)
        var soft = Dots(columns, rows)
        var accent = Dots(columns, rows)
    }

    static func rnd(_ x: Double, _ y: Double, _ n: Double) -> Double {
        let v = sin(x * 12.9898 + y * 78.233 + n * 37.719) * 43758.5453
        return v - v.rounded(.down)
    }

    static func ease(_ x: Double) -> Double {
        let c = min(1, max(0, x))
        return c * c * (3 - 2 * c)
    }

    static func steam(_ c: inout Dots, _ t: Double, _ xs: [Double],
                      _ yTop: Double, _ yBot: Double, _ amp: Double) {
        for (k, bx) in xs.enumerated() {
            let kd = Double(k)
            var y = yBot
            while y >= yTop {
                defer { y -= 1 }
                let h = (yBot - y) / (yBot - yTop + 0.001)
                let ph = t * 0.9 + kd * 2.3
                if sin(y * 0.36 + ph * 2.0 + kd * 1.7) < -0.3 { continue }
                if h > 0.65, (Int(y.rounded()) + k) % 2 == 0 { continue }
                c.set(bx + sin(y * 0.5 + ph * 2.2) * (0.6 + amp * h), y)
            }
        }
    }

    static func mug(_ c: inout Dots, _ x: Double, _ y: Double) {
        c.line(x, y, x + 0.5, y + 3); c.line(x + 4, y, x + 3.5, y + 3)
        c.line(x + 0.5, y + 3, x + 3.5, y + 3); c.line(x, y, x + 4, y)
        c.set(x + 5, y + 1); c.set(x + 5, y + 2)
    }

    /// The scene at `t` seconds: a pure function, so a test can pin it.
    static func frame(_ scene: Scene, t: Double) -> Frame {
        var f = Frame()
        let working = scene == .working
        var boxes: [(Double, Double, Double, Double)] = [(0, 17, 95, 27)]
        // He rolls in to the desk to work, and back out to relax.
        let ox: Double = working ? 7 : 0
        let rec: Double = scene == .waiting ? 1 : 0
        let bx = 9 - rec * 2.5 + ox, by: Double = 2
        // The gaming chair, side view, facing right.
        f.figure.line(bx, by + 2, 11 + ox, 19); f.figure.line(bx + 4.5, by + 1, 14.5 + ox, 19)
        f.figure.arc(bx + 2.2, by + 1.6, 2.3, 1.7, .pi, .pi * 2)
        f.figure.line(bx + 0.3, by + 4.5, bx + 4.2, by + 4.5)
        f.accent.line(bx + 2.3, by + 5.5, 12.8 + ox, 18.5)
        f.figure.line(11 + ox, 19, 27 + ox, 19); f.figure.line(12 + ox, 20, 26 + ox, 20)
        f.figure.line(15 + ox, 15, 23 + ox, 15); f.figure.line(22 + ox, 15, 22 + ox, 19)
        f.figure.line(19 + ox, 21, 19 + ox, 24); f.figure.line(12 + ox, 25, 26 + ox, 25)
        for x in [12.0, 19, 26] { f.figure.set(x + ox, 26); f.figure.set(x + ox + 1, 26) }
        boxes.append((bx, by, 14.5 + ox, 19))
        // The desk, with a drawer pedestal.
        f.figure.line(30, 17, 95, 17); f.figure.line(32, 17, 32, 27)
        f.figure.line(80, 17, 80, 27); f.figure.line(92, 17, 92, 27); f.figure.line(80, 21.5, 92, 21.5)
        f.figure.line(85, 19, 87, 19); f.figure.line(85, 24, 87, 24)
        // The big monitor in profile: its screen faces him.
        f.figure.line(62, 2, 62, 14); f.figure.line(62, 2, 65, 3)
        f.figure.line(65, 3, 65, 13); f.figure.line(62, 14, 65, 13)
        f.figure.line(64.5, 13, 66, 16.5); f.figure.line(60, 16.5, 71, 16.5)
        boxes.append((62, 2, 65, 14))
        // A plant at the end of the desk.
        f.figure.line(83, 12, 89, 12); f.figure.line(83, 12, 84, 16.5)
        f.figure.line(89, 12, 88, 16.5); f.figure.line(84, 16.5, 88, 16.5)
        let sway = scene == .waiting ? sin(t * 0.9) * 0.6 : 0
        f.accent.line(86, 12, 82.5 + sway, 6.5); f.accent.line(86, 12, 86 + sway, 4)
        f.accent.line(86, 12, 89.5 + sway, 6.5); f.accent.line(86, 12, 81 + sway, 9.5)
        f.accent.line(86, 12, 91 + sway, 9.5)

        var head: (x: Double, y: Double)?
        var glowN = 0
        var glowSeed: Double = 0
        switch scene {
        case .away:
            // An empty office: the laptop shut, the screen dark.
            f.figure.line(39, 16.5, 49, 16.5); f.figure.line(39, 15.5, 49, 15.5); f.figure.set(49, 16)
        case .waiting:
            let T = t.truncatingRemainder(dividingBy: 5)
            let k = T < 1.6 ? 0 : T < 2.4 ? ease((T - 1.6) / 0.8) : T < 3.4 ? 1
                : T < 4.2 ? 1 - ease((T - 3.4) / 0.8) : 0
            let hx = 15.5 - k * 0.6, hy = 6.5 + k * 0.2
            head = (hx, hy)
            // Feet up on the desk.
            f.figure.line(16, 18, 26, 16); f.figure.line(26, 16, 32, 15.5)
            f.figure.line(32, 15.5, 32, 12.5); f.figure.line(32, 12.5, 34, 13.5)
            f.figure.line(34, 13.5, 35, 16); f.figure.line(32, 16, 35, 16)
            // The laptop shut.
            f.figure.line(39, 16.5, 49, 16.5); f.figure.line(39, 15.5, 49, 15.5); f.figure.set(49, 16)
            // The cup, sipped.
            let cx = 23 + (hx + 3.6 - 23) * k, cy = 12 + (hy - 1 - 12) * k
            mug(&f.accent, cx, cy)
            let sx = hx + 0.5, sy = hy + 4.5, ex = sx + 2 + k * 2, ey = sy + 4 - k
            f.figure.line(sx, sy, ex, ey); f.figure.line(ex, ey, cx - 0.5, cy + 2)
            if k == 0 { steam(&f.soft, t, [cx + 2], max(0, cy - 8), cy - 2, 1.4) }
            // The monitor idles: a faint, slow glow.
            glowN = 5 + Int((3 * (0.5 + 0.5 * sin(t * 1.2))).rounded())
            glowSeed = (t * 1.5).rounded(.down)
        case .working:
            let hx = 19 + ox + 1, hy = 6.8 + sin(t * 5) * 0.35
            head = (hx, hy)
            f.figure.line(16 + ox, 18, 29 + ox, 18); f.figure.line(29 + ox, 18, 30 + ox, 26)
            f.figure.line(30 + ox, 26, 33 + ox, 26)
            // The laptop open, its lid facing him.
            f.figure.line(39, 16.5, 49, 16.5); f.figure.line(49, 16.5, 51, 9); f.figure.line(50, 16.5, 52, 9.2)
            let tap = Int((t * 12).rounded(.down))
            let sx = hx, sy = hy + 4.5
            f.figure.line(sx, sy, sx + 5, sy + 5.5); f.figure.line(sx + 5, sy + 5.5, 41, 16 - Double(tap % 2))
            f.figure.line(sx + 1, sy + 1, sx + 8, sy + 5.5)
            f.figure.line(sx + 8, sy + 5.5, 44.5, 16 - Double((tap + 1) % 2))
            // The laptop's light on his hands.
            for i in 0..<4 where rnd(Double(i), 3, (t * 6).rounded(.down)) > 0.4 {
                f.soft.set(46.5 - Double(i) * 0.8, 11 + Double(i) * 1.3)
            }
            // His coffee waits on the desk.
            mug(&f.accent, 53, 13)
            steam(&f.soft, t, [55], 5, 11, 1.2)
            // The big screen throws a busy, flickering light toward him.
            glowSeed = (t * 7).rounded(.down)
            glowN = 16 + Int((10 * rnd(1, 2, glowSeed)).rounded())
        }
        if let (hx, hy) = head {
            // The executive: slicked hair, suit, tie, facing his screen.
            f.figure.arc(hx, hy, 3, 3, 0, .pi * 2)
            f.figure.arc(hx - 0.2, hy - 0.4, 3.5, 3.3, .pi * 1.02, .pi * 1.85)
            f.figure.line(hx - 3, hy - 1, hx + 1.5, hy - 3.6)
            f.figure.set(hx + 3.5, hy + 0.6)
            f.figure.line(hx - 2.5, hy + 3.5, 15 + ox, 18); f.figure.line(hx + 2.5, hy + 3, 21 + ox, 18)
            f.figure.line(hx - 0.5, hy + 3.3, hx + 1, hy + 6.5); f.figure.line(hx + 1, hy + 6.5, hx + 2.4, hy + 3.2)
            f.accent.set(hx + 1, hy + 3.6); f.accent.line(hx + 1, hy + 4.4, hx + 1.4, hy + 9.5)
            boxes.append((hx - 3.5, hy - 4, hx + 3.5, 18))
        }
        // The background stays behind everything drawn in front of it.
        let fg = f.figure, ac = f.accent
        func free(_ x: Int, _ y: Int) -> Bool {
            let xd = Double(x), yd = Double(y)
            if boxes.contains(where: { xd >= $0.0 && xd <= $0.2 && yd >= $0.1 && yd <= $0.3 }) { return false }
            for dy in -1...1 { for dx in -1...1 where fg.on(x + dx, y + dy) || ac.on(x + dx, y + dy) {
                return false
            } }
            return true
        }
        func inCone(_ x: Int, _ y: Int) -> Bool {
            guard working, let (hx, hy) = head else { return false }
            let xd = Double(x), yd = Double(y)
            if xd < hx + 4.5 || xd > 61 { return false }
            let u = (61 - xd) / (61 - (hx + 4.5))
            return yd >= 3 + u * (hy - 2 - 3) - 0.5 && yd <= 13 + u * (hy + 4 - 13) + 0.5
        }
        func put(_ c: inout Dots, _ x: Double, _ y: Double, back: Bool) {
            let xi = Int(x.rounded()), yi = Int(y.rounded())
            if back, inCone(xi, yi) { return }
            if free(xi, yi) { c.set(Double(xi), Double(yi)) }
        }
        // Light from the screen's face, spreading toward his face.
        if let (hx, hy) = head {
            for i in 0..<glowN {
                let u = rnd(Double(i), 7, glowSeed), v = rnd(Double(i), 9, glowSeed)
                let x = 61 - u * (61 - (hx + 4.5))
                let yTop = 3 + u * (hy - 2 - 3), yBot = 13 + u * (hy + 4 - 13)
                put(&f.soft, x, yTop + v * (yBot - yTop), back: false)
            }
        }
        // The corner windows and the skyline.
        for x in 0..<columns {
            put(&f.skyline, Double(x), 0, back: true); put(&f.skyline, Double(x), 16, back: true)
        }
        for x in [30.0, 56, 78] { for y in 0...16 { put(&f.skyline, x, Double(y), back: true) } }
        for y in 0...16 where y % 3 != 0 { put(&f.skyline, 93, Double(y), back: true) }
        let towers: [(Int, Int, Int)] = [(0, 5, 9), (7, 12, 4), (14, 19, 11), (21, 25, 6), (27, 33, 8),
                                         (35, 40, 5), (42, 47, 10), (49, 54, 6), (57, 61, 9), (67, 72, 4),
                                         (74, 77, 8), (90, 95, 6)]
        for (i, tower) in towers.enumerated() {
            let (x0, x1, top) = tower
            for x in x0...x1 { put(&f.skyline, Double(x), Double(top), back: true) }
            for y in top..<16 {
                put(&f.skyline, Double(x0), Double(y), back: true)
                put(&f.skyline, Double(x1), Double(y), back: true)
            }
            let n = (t / 1.7 + Double(i) * 0.37).rounded(.down)
            for x in stride(from: x0 + 2, to: x1, by: 2) {
                for y in stride(from: top + 2, to: 15, by: 2) where rnd(Double(x), Double(y), n) > 0.7 {
                    put(&f.skyline, Double(x), Double(y), back: true)
                }
            }
        }
        return f
    }
}

/// The scene, drawn live. It holds its first frame under Reduce Motion and
/// stops its clock while the panel is not on screen.
///
/// An AppKit view with its own clock, not a `TimelineView`: a tick inside the
/// window's SwiftUI tree laid the whole window out again, twenty times a
/// second, and was most of the panel's processor time (26 Dec 2026). Here a
/// tick repaints this one view.
struct ChiefOfficeView: View {
    let mood: ChiefBannerRules.Mood
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        ChiefOfficeCanvas(scene: ChiefOffice.scene(mood), still: reduceMotion)
            .accessibilityHidden(true)
    }
}

private struct ChiefOfficeCanvas: NSViewRepresentable {
    let scene: ChiefOffice.Scene
    let still: Bool

    func makeNSView(context: Context) -> ChiefOfficeNSView { ChiefOfficeNSView() }

    func updateNSView(_ view: ChiefOfficeNSView, context: Context) {
        view.show(scene, still: still)
    }

    static func dismantleNSView(_ view: ChiefOfficeNSView, coordinator: ()) { view.stop() }
}

final class ChiefOfficeNSView: NSView {
    static let interval: TimeInterval = 1.0 / 20.0

    private var scene = ChiefOffice.Scene.away
    private var still = false
    private var clock: Timer?
    private var occlusion: NSObjectProtocol?

    var ticking: Bool { clock != nil }

    override var isFlipped: Bool { true }
    override var isOpaque: Bool { false }
    override func hitTest(_ point: NSPoint) -> NSView? { nil }

    func show(_ scene: ChiefOffice.Scene, still: Bool) {
        guard scene != self.scene || still != self.still else { return }
        self.scene = scene
        self.still = still
        needsDisplay = true
        settleClock()
    }

    func stop() {
        clock?.invalidate()
        clock = nil
        if let occlusion { NotificationCenter.default.removeObserver(occlusion) }
        occlusion = nil
    }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        stop()
        guard window != nil else { return }
        occlusion = NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeOcclusionStateNotification, object: nil,
            queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.settleClock() }
            }
        settleClock()
    }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        needsDisplay = true
    }

    private func settleClock() {
        let runs = window != nil && !still && NSApp.occlusionState.contains(.visible)
        guard runs != ticking else { return }
        clock?.invalidate()
        clock = nil
        guard runs else { return }
        let timer = Timer(timeInterval: Self.interval, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.needsDisplay = true }
        }
        timer.tolerance = Self.interval / 5
        RunLoop.main.add(timer, forMode: .common)
        clock = timer
    }

    override func draw(_ dirtyRect: NSRect) {
        guard let gc = NSGraphicsContext.current?.cgContext else { return }
        let frame = ChiefOffice.frame(scene, t: still ? 0 : Date().timeIntervalSinceReferenceDate)
        let cols = CGFloat(ChiefOffice.columns), rows = CGFloat(ChiefOffice.rows)
        let step = min(bounds.width / cols, bounds.height / rows)
        let x0 = (bounds.width - step * cols) / 2, y0 = (bounds.height - step * rows) / 2
        let d = step * 0.78
        let layers: [(ChiefOffice.Dots, Color)] = [
            (frame.skyline, Theme.line), (frame.figure, Theme.muted),
            (frame.soft, Theme.subtle), (frame.accent, Theme.accent),
        ]
        for (dots, colour) in layers {
            let path = CGMutablePath()
            for y in 0..<dots.h {
                for x in 0..<dots.w where dots.p[y * dots.w + x] {
                    path.addEllipse(in: CGRect(x: x0 + CGFloat(x) * step + (step - d) / 2,
                                               y: y0 + CGFloat(y) * step + (step - d) / 2,
                                               width: d, height: d))
                }
            }
            gc.addPath(path)
            gc.setFillColor(NSColor(colour).cgColor)
            gc.fillPath()
        }
    }
}
