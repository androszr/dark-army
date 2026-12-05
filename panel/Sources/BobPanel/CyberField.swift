import Foundation

/// The cyber composer (5 Dec 2026): the desktop's cyber cursor moved into
/// the field a person types into, and its Enter episode played over the
/// whole dock on send (`plans/2026-12-05-comm-cyber-composer.md`). The
/// numbers are the hosted terminal's own (`CyberLook`, a port of
/// ghostty-cursor-fx's "cyber" effect, MIT); this file holds only the pure
/// rules — which letters are still decrypting, where the rain falls, where
/// the sweep is — so both clients draw the same thing. Foundation only, and
/// copied **byte-equal** into `ios/BobPhone/CyberField.swift`
/// (`host/tests/test_cyber_field.py`, which also runs it under `swiftc`).
enum CyberField {
    // MARK: the numbers (CyberLook's)

    static let decodeTime = 0.22
    static let wordWave = 0.035
    /// The most letters decrypting at once; a dictated chunk is one wave.
    static let maxDecodes = 24
    static let enterTime = 1.5
    static let enterSpread = 0.35
    static let rainSpeed = 6.0
    static let trail = 6
    static let density = 0.5
    static let glyphSize = 0.62
    static let breathPeriod = 3.0
    /// The caret breathes faster while the agent works.
    static let busyBreathPeriod = 1.2
    static let scanPeriod = 2.6
    static let cursorRain = 1.2
    static let cursorShade = 0.3
    static let cursorGlow = 0.6
    static let glowCore = 0.7
    /// How long the sent words take to scramble away.
    static let scatterTime = 0.45
    /// A decrypting glyph changes this often.
    static let glyphFrame = 0.045

    // MARK: the glyphs (CyberGlyph's)

    /// The 14 strokes in a unit box, y up: (x0, y0, x1, y1).
    static let strokes: [(Double, Double, Double, Double)] = [
        (0, 1, 1, 1), (0, 0, 1, 0),
        (0, 1, 0, 0.5), (0, 0.5, 0, 0),
        (1, 1, 1, 0.5), (1, 0.5, 1, 0),
        (0, 0.5, 0.5, 0.5), (0.5, 0.5, 1, 0.5),
        (0.5, 1, 0.5, 0.5), (0.5, 0.5, 0.5, 0),
        (0, 1, 0.5, 0.5), (1, 1, 0.5, 0.5),
        (0, 0, 0.5, 0.5), (1, 0, 0.5, 0.5),
    ]

    static func hash(_ x: UInt32) -> UInt32 {
        var h = x &+ 0x9e3779b9
        h = (h ^ (h >> 16)) &* 0x85ebca6b
        h = (h ^ (h >> 13)) &* 0xc2b2ae35
        return h ^ (h >> 16)
    }

    static func hash(_ a: Int, _ b: Int, _ c: Int = 0) -> UInt32 {
        hash(UInt32(truncatingIfNeeded: a) &* 73856093
             ^ UInt32(truncatingIfNeeded: b) &* 19349663
             ^ UInt32(truncatingIfNeeded: c) &* 83492791)
    }

    static func unit(_ h: UInt32) -> Double { Double(h) / 4294967296.0 }

    /// A glyph as a bit mask over `strokes`, never fewer than four lit.
    static func mask(seed: UInt32) -> UInt16 {
        var m = UInt16(truncatingIfNeeded: hash(seed) & 0x3fff)
        if m.nonzeroBitCount < 4 { m |= 0b0000_0011_0100_0001 }
        return m
    }

    // MARK: typing

    /// One letter decrypting: its index in the draft (in `Character`s) and
    /// the window it stays a glyph for.
    struct Decode: Equatable {
        var index: Int
        var start: Double
        var end: Double
    }

    /// The decodes after the draft went from `old` to `new` at `now`: the
    /// common prefix keeps its own, every new letter after it starts one,
    /// each a `wordWave` later than the one before so a word settles as a
    /// wave. A chunk (dictation, a paste) is capped at `maxDecodes` letters
    /// in flight; the rest land as they are. `reduced` decodes nothing.
    static func decodes(old: String, new: String, held: [Decode], now: Double,
                        reduced: Bool = false) -> [Decode] {
        let a = Array(old), b = Array(new)
        var prefix = 0
        while prefix < a.count, prefix < b.count, a[prefix] == b[prefix] { prefix += 1 }
        var out = held.filter { $0.index < prefix && $0.end > now }
        guard !reduced, b.count > prefix else { return out }
        var inFlight = out.count
        for index in prefix..<b.count {
            guard inFlight < maxDecodes else { break }
            if b[index].isWhitespace { continue }
            let wave = wordWave * Double(inFlight)
            out.append(Decode(index: index, start: now, end: now + decodeTime + wave))
            inFlight += 1
        }
        return out
    }

    /// How strongly a decrypting letter's glyph shows: full, then fading
    /// over the last part of its window (CyberCursor's `drawDecode`).
    static func decodeAlpha(_ d: Decode, now: Double) -> Double {
        let left = d.end - now
        guard left > 0 else { return 0 }
        return min(1, max(0, left / max(d.end - d.start, 0.001) * 1.4))
    }

    /// Which glyph a decrypting letter shows at `now`.
    static func decodeGlyph(_ d: Decode, now: Double) -> UInt16 {
        mask(seed: hash(d.index, 3, Int(max(0, now - d.start) / glyphFrame)))
    }

    // MARK: the caret

    /// The glow's strength: a breath between 0.45 and 1 of `cursorGlow`,
    /// held at its midpoint under Reduce Motion.
    static func glow(at t: Double, busy: Bool, reduced: Bool) -> Double {
        let period = busy ? busyBreathPeriod : breathPeriod
        let breath = reduced ? 0.5 : 0.5 + 0.5 * sin(2 * .pi * t / period)
        return cursorGlow * (0.45 + 0.55 * breath)
    }

    /// The scanline's height inside the caret, 0 at the top to 1 at the
    /// bottom, or nil while it rests (70% of each period).
    static func scan(at t: Double) -> Double? {
        let phase = (t / scanPeriod).truncatingRemainder(dividingBy: 1)
        return phase < 0.3 ? phase / 0.3 : nil
    }

    // MARK: the send

    /// Whether the send episode is still on screen `elapsed` seconds in.
    static func episodeActive(_ elapsed: Double) -> Bool {
        elapsed >= 0 && elapsed < enterTime
    }

    /// 1 until the last 0.3 s of the episode, then down to 0.
    static func episodeFade(_ elapsed: Double) -> Double {
        max(0, min(1, (enterTime - elapsed) / 0.3))
    }

    struct RainCell: Equatable {
        var col: Int
        var row: Int
        var brightness: Double
        var isHead: Bool
        var glyph: UInt16
    }

    /// The glyph rain over a dock of `cols × rows` cells: about half the
    /// columns carry a drop, each starting up to `enterSpread` after the
    /// first, a white head and a fading tail of `trail` (CyberEpisode's).
    static func rain(elapsed t0: Double, cols: Int, rows: Int) -> [RainCell] {
        guard episodeActive(t0), cols > 0, rows > 0 else { return [] }
        let period = Double(rows + trail) / rainSpeed + 0.1
        let fade = episodeFade(t0)
        var out: [RainCell] = []
        for c in 0..<cols {
            guard unit(hash(c, 11)) < density else { continue }
            let t = t0 - unit(hash(c, 23)) * enterSpread
            if t < 0 { continue }
            let head = t.truncatingRemainder(dividingBy: period) * rainSpeed
            for k in 0..<trail {
                let pos = Int(head.rounded(.down)) - k
                guard pos >= 0, pos < rows else { continue }
                out.append(RainCell(col: c, row: pos,
                                    brightness: (1 - Double(k) / Double(trail)) * fade,
                                    isHead: k == 0,
                                    glyph: mask(seed: hash(c, pos, Int(t0 * 14)))))
            }
        }
        return out
    }

    /// The bright bar running along the field's edges, left to right, in
    /// points across `width`; nil before it starts or once it has passed.
    static func sweep(elapsed t: Double, width: Double, cell: Double) -> (x0: Double, x1: Double)? {
        guard episodeActive(t), width > 0 else { return nil }
        let bar = max(8 * cell, width * 0.2)
        let p = min(1, t / (enterTime * 0.8))
        let head = p * (width + bar)
        let x0 = max(0, head - bar), x1 = min(width, head)
        return x1 > x0 ? (x0, x1) : nil
    }

    /// How strongly the sent letter at `index` still shows as a glyph while
    /// the words scramble away: later letters a hair later, all gone by
    /// `scatterTime`.
    static func scatterAlpha(index: Int, elapsed: Double) -> Double {
        guard elapsed >= 0, elapsed < scatterTime else { return 0 }
        let lag = min(0.3, Double(index) * 0.012)
        return max(0, min(1, 1 - (elapsed - lag) / (scatterTime - lag)))
    }

    /// The glyph a sent letter scrambles through.
    static func scatterGlyph(index: Int, elapsed: Double) -> UInt16 {
        mask(seed: hash(index, 7, Int(max(0, elapsed) / glyphFrame)))
    }
}
