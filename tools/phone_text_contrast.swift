// Whether every line of text in a light picture can be read.
//
//     xcrun swift -O tools/phone_text_contrast.swift \
//         [--exceptions <file>] <folder of pictures>...
//     xcrun swift -O tools/phone_text_contrast.swift --self-test
//
// Reads the pictures `tools/phone_look_pictures.py` takes
// (`<shot>--<dark|light>--<variant>[--<page>].png`). Vision finds each line in
// a light picture; the ground is the most common colour in its box and the ink
// the strongest contrast that at least 2% of the box has. A line under 4.5:1
// fails, and so does a line the dark picture of the same shot has and the
// light one lacks: text too faint to be found is not text that passed. Such a
// line is first looked for again, enlarged, in its own place in the light
// picture; found there, it is measured like any other.
//
// Exceptions: tab-separated `picture, words, kind, reason`, the first two with
// `*` for anything. `!a|b` as the words is every line that shares no four
// letters in a row with `a` or `b`: those stay measured. The kinds:
//   off       a control that is switched off
//   terminal  the terminal's own output
//   photo     words inside a photograph
//   behind    a page's words sliding behind the glass tab bar: only in the
//             lowest tenth of the picture
//   effect    the typing effect's falling glyphs, which are no words
// `behind` and `effect` must name, with `!`, the real words that stay measured.
//
// Exit 0: all can be read. 1: a line fails. 2: a picture that is missing,
// unreadable or under twice the normal size, or a bad exceptions file.
import AppKit
import Foundation
import Vision

let floorRatio = 4.5
let kinds: Set<String> = ["off", "terminal", "photo", "behind", "effect"]
/// Where a phone's tab bar lies: from here down, as a share of the height.
let tabBarTop = 0.9

struct Line { let words: String; let box: CGRect; let ratio: Double; let ink: String; let ground: String }

struct Raster {
    let width: Int, height: Int
    var bytes: [UInt8]

    init?(_ image: CGImage) {
        width = image.width
        height = image.height
        bytes = [UInt8](repeating: 0, count: width * height * 4)
        let w = width, h = height
        let drawn = bytes.withUnsafeMutableBytes { raw -> Bool in
            guard let space = CGColorSpace(name: CGColorSpace.sRGB),
                  let context = CGContext(
                    data: raw.baseAddress, width: w, height: h, bitsPerComponent: 8,
                    bytesPerRow: w * 4, space: space,
                    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return false }
            context.setFillColor(CGColor(srgbRed: 1, green: 1, blue: 1, alpha: 1))
            context.fill(CGRect(x: 0, y: 0, width: w, height: h))
            context.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
            return true
        }
        if !drawn { return nil }
    }
}

let linear: [Double] = (0...255).map {
    let v = Double($0) / 255
    return v <= 0.04045 ? v / 12.92 : pow((v + 0.055) / 1.055, 2.4)
}

func luminance(_ rgb: Int) -> Double {
    0.2126 * linear[rgb >> 16] + 0.7152 * linear[(rgb >> 8) & 255] + 0.0722 * linear[rgb & 255]
}

func contrast(_ a: Double, _ b: Double) -> Double { (max(a, b) + 0.05) / (min(a, b) + 0.05) }

/// The line's ratio and its two colours. Vision's box, top left, in pixels.
func measure(_ raster: Raster, _ box: CGRect) -> (Double, String, String) {
    let area = box.integral.intersection(CGRect(x: 0, y: 0, width: raster.width, height: raster.height))
    guard !area.isEmpty else { return (21, "", "") }
    var counts: [Int: Int] = [:]
    for y in Int(area.minY)..<Int(area.maxY) {
        for x in Int(area.minX)..<Int(area.maxX) {
            let at = (y * raster.width + x) * 4
            let rgb = Int(raster.bytes[at]) << 16 | Int(raster.bytes[at + 1]) << 8 | Int(raster.bytes[at + 2])
            counts[rgb, default: 0] += 1
        }
    }
    let ground = counts.max { ($0.value, $1.key) < ($1.value, $0.key) }!.key
    let under = luminance(ground)
    let ranked = counts.map { (contrast(luminance($0.key), under), $0.key, $0.value) }.sorted { $0.0 > $1.0 }
    let needed = max(1, Int((area.width * area.height * 0.02).rounded(.up)))
    var seen = 0
    for (ratio, rgb, count) in ranked {
        seen += count
        if seen >= needed { return (ratio, hex(rgb), hex(ground)) }
    }
    return (1, hex(ground), hex(ground))
}

func hex(_ rgb: Int) -> String { String(format: "#%06X", rgb) }

func lines(in image: CGImage) throws -> [Line] {
    guard let raster = Raster(image) else { throw NSError(domain: "raster", code: 1) }
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = false
    request.recognitionLanguages = ["en-US"]
    try VNImageRequestHandler(cgImage: image).perform([request])
    let w = CGFloat(image.width), h = CGFloat(image.height)
    return (request.results ?? []).compactMap { found in
        guard let text = found.topCandidates(1).first, text.confidence >= 0.3 else { return nil }
        let words = text.string.trimmingCharacters(in: .whitespacesAndNewlines)
        // A lone sign or letter is an icon Vision read as text.
        guard words.filter({ $0.isLetter || $0.isNumber }).count >= 2 else { return nil }
        let b = found.boundingBox
        let box = CGRect(x: b.minX * w, y: (1 - b.maxY) * h, width: b.width * w, height: b.height * h)
        let (ratio, ink, ground) = measure(raster, box)
        return Line(words: words, box: box, ratio: ratio, ink: ink, ground: ground)
    }
}

// MARK: - a line the light picture lacks

func plain(_ words: String) -> [Character] {
    Array(words.lowercased().filter { $0.isLetter || $0.isNumber })
}

/// How much of `a` is found in `b`, in order: the common subsequence.
func share(_ a: [Character], in b: [Character]) -> Double {
    guard !a.isEmpty else { return 1 }
    var row = [Int](repeating: 0, count: b.count + 1)
    for x in a {
        var before = 0
        for (i, y) in b.enumerated() {
            let kept = row[i + 1]
            row[i + 1] = x == y ? before + 1 : max(row[i + 1], row[i])
            before = kept
        }
    }
    return Double(row[b.count]) / Double(a.count)
}

/// Whether two texts share four letters in a row.
func alike(_ a: String, _ b: String) -> Bool {
    let a = plain(a), b = plain(b)
    guard a.count >= 4, b.count >= 4 else { return false }
    let runs = Set((0...(b.count - 4)).map { String(b[$0..<($0 + 4)]) })
    return (0...(a.count - 4)).contains { runs.contains(String(a[$0..<($0 + 4)])) }
}

/// The line again, in its own place in the light picture and enlarged: Vision
/// passes over short spaced words in a full page. Nil where they are not there.
func again(_ line: Line, in image: CGImage) throws -> Line? {
    let bounds = CGRect(x: 0, y: 0, width: image.width, height: image.height)
    let area = line.box.insetBy(dx: -line.box.height, dy: -line.box.height * 0.5)
        .integral.intersection(bounds)
    guard let part = image.cropping(to: area), let space = CGColorSpace(name: CGColorSpace.sRGB),
          let context = CGContext(data: nil, width: part.width * 3, height: part.height * 3,
                                  bitsPerComponent: 8, bytesPerRow: 0, space: space,
                                  bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
    else { return nil }
    context.interpolationQuality = .high
    context.draw(part, in: CGRect(x: 0, y: 0, width: context.width, height: context.height))
    guard let large = context.makeImage(), let raster = Raster(image) else { return nil }
    let found = try lines(in: large)
    guard share(plain(line.words), in: found.flatMap { plain($0.words) }) >= 0.6 else { return nil }
    // Measured in the picture itself: enlarging makes new colours. The worst counts.
    return found.map { part -> Line in
        let box = CGRect(x: area.minX + part.box.minX / 3, y: area.minY + part.box.minY / 3,
                         width: part.box.width / 3, height: part.box.height / 3)
        let (ratio, ink, ground) = measure(raster, box)
        return Line(words: line.words, box: box, ratio: ratio, ink: ink, ground: ground)
    }.min { $0.ratio < $1.ratio }
}

/// Loosely: Vision misreads, and splits one line in two.
func missing(dark: [Line], light: [Line]) -> [Line] {
    dark.filter { line in
        let own = plain(line.words)
        guard own.count >= 4 else { return false }
        let near = light.filter {
            $0.box.minY < line.box.maxY + line.box.height * 2 && $0.box.maxY > line.box.minY - line.box.height * 2
        }.sorted { ($0.box.minY, $0.box.minX) < ($1.box.minY, $1.box.minX) }
        return share(own, in: near.flatMap { plain($0.words) }) < 0.6
    }
}

// MARK: - exceptions

struct Exception { let picture: String; let words: String; let kind: String }

func matches(_ pattern: String, _ text: String) -> Bool { fnmatch(pattern, text, 0) == 0 }

func covers(_ entry: Exception, _ picture: String, _ line: Line, height: Int) -> Bool {
    guard matches(entry.picture, picture) else { return false }
    if entry.kind == "behind", line.box.minY < CGFloat(height) * tabBarTop { return false }
    guard entry.words.hasPrefix("!") else { return matches(entry.words, line.words) }
    return !entry.words.dropFirst().split(separator: "|").contains { alike(String($0), line.words) }
}

func readExceptions(_ path: String) -> [Exception] {
    guard let text = try? String(contentsOfFile: path, encoding: .utf8) else { fail("cannot read \(path)") }
    return text.split(separator: "\n").filter { !$0.hasPrefix("#") && !$0.allSatisfy(\.isWhitespace) }.map { row in
        let parts = row.split(separator: "\t", omittingEmptySubsequences: false).map(String.init)
        guard parts.count == 4, kinds.contains(parts[2]), !parts[3].isEmpty else {
            fail("not an exception (picture, words, off|terminal|photo|behind|effect, reason): \(row)")
        }
        guard parts[1].hasPrefix("!") == ["behind", "effect"].contains(parts[2]) else {
            fail("`behind` and `effect`, and they alone, name with ! the words that stay measured: \(row)")
        }
        return Exception(picture: parts[0], words: parts[1], kind: parts[2])
    }
}

func fail(_ why: String) -> Never {
    FileHandle.standardError.write(Data((why + "\n").utf8))
    exit(2)
}

// MARK: - pictures

func load(_ path: String) -> CGImage? {
    guard let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil) else { return nil }
    return CGImageSourceCreateImageAtIndex(source, 0, nil)
}

/// A whole phone is at least 375 pt wide, a tile 72.
func tooSmall(_ image: CGImage) -> Bool {
    image.width < (Double(image.height) > Double(image.width) * 1.6 ? 750 : 144)
}

final class Report: @unchecked Sendable {
    private let lock = NSLock()
    private var said: [(String, String)] = []
    private(set) var faint = 0, broken = 0, checked = 0
    private(set) var used: Set<Int> = []

    func add(_ picture: String, lines: Int, faint: [String], broken: [String], used: Set<Int>) {
        lock.lock()
        defer { lock.unlock() }
        checked += lines
        self.faint += faint.count
        self.broken += broken.count
        self.used.formUnion(used)
        said += (faint + broken).map { (picture, $0) }
    }

    func print() { for (picture, what) in said.sorted(by: { $0 < $1 }) { Swift.print("\(picture)\t\(what)") } }
}

func check(_ paths: [String], _ exceptions: [Exception]) -> Report {
    let report = Report()
    DispatchQueue.concurrentPerform(iterations: paths.count) { index in
        autoreleasepool {
            let path = paths[index]
            let name = URL(fileURLWithPath: path).lastPathComponent
            guard let image = load(path) else {
                return report.add(name, lines: 0, faint: [], broken: ["cannot be read"], used: [])
            }
            guard !tooSmall(image) else {
                return report.add(name, lines: 0, faint: [], broken: ["under twice the normal size"], used: [])
            }
            do {
                let found = try lines(in: image)
                var used: Set<Int> = []
                func excused(_ line: Line) -> Bool {
                    let hit = exceptions.indices.filter {
                        covers(exceptions[$0], name, line, height: image.height)
                    }
                    used.formUnion(hit)
                    return !hit.isEmpty
                }
                func place(_ line: Line) -> String {
                    "\(line.words)\tat \(Int(line.box.midX / CGFloat(image.width) * 100))% \(Int(line.box.midY / CGFloat(image.height) * 100))%"
                }
                func said(_ line: Line) -> String {
                    String(format: "%.2f\t%@ on %@\t%@", line.ratio, line.ink, line.ground, place(line))
                }
                var faint = found.filter { $0.ratio < floorRatio && !excused($0) }.map(said)
                let twin = path.replacingOccurrences(of: "--light--", with: "--dark--")
                if FileManager.default.fileExists(atPath: twin), let dark = load(twin) {
                    for line in missing(dark: try lines(in: dark), light: found) {
                        let seen = try again(line, in: image)
                        if let seen, seen.ratio >= floorRatio { continue }
                        if excused(seen ?? line) { continue }
                        faint.append(seen.map(said) ?? "missing\tonly in the dark picture\t\(place(line))")
                    }
                }
                report.add(name, lines: found.count, faint: faint, broken: [], used: used)
            } catch {
                report.add(name, lines: 0, faint: [], broken: ["Vision failed: \(error)"], used: [])
            }
        }
    }
    return report
}

// MARK: - the tool's own test

func drawn(_ rows: [(String, Int, Int)]) -> CGImage {
    let w = 1200, h = 160 * rows.count
    let context = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
                            space: CGColorSpace(name: CGColorSpace.sRGB)!,
                            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    func colour(_ rgb: Int) -> NSColor {
        NSColor(srgbRed: CGFloat(rgb >> 16) / 255, green: CGFloat((rgb >> 8) & 255) / 255,
                blue: CGFloat(rgb & 255) / 255, alpha: 1)
    }
    NSGraphicsContext.current = NSGraphicsContext(cgContext: context, flipped: false)
    for (index, row) in rows.enumerated() {
        let y = CGFloat(h - 160 * (index + 1))
        colour(row.2).setFill()
        CGRect(x: 0, y: y, width: CGFloat(w), height: 160).fill()
        (row.0 as NSString).draw(at: CGPoint(x: 40, y: y + 50), withAttributes: [
            .font: NSFont.systemFont(ofSize: 45), .foregroundColor: colour(row.1)])
    }
    return context.makeImage()!
}

func selfTest() -> Int32 {
    // A grey on white at 4.4:1 and one at 4.6:1, by the formula.
    func grey(_ wanted: Double) -> Int {
        let level = (0...255).min { abs(contrast(linear[$0], 1) - wanted) < abs(contrast(linear[$1], 1) - wanted) }!
        return level << 16 | level << 8 | level
    }
    let rows = [("Just under the line", grey(4.4), 0xFFFFFF), ("Just over the line", grey(4.6), 0xFFFFFF),
                ("White words on green", 0xFFFFFF, 0x0F6B3A)]
    guard let found = try? lines(in: drawn(rows)), found.count == 3 else { print("FAIL: lines not found"); return 1 }
    var bad = 0
    func expect(_ ok: Bool, _ what: String) { if !ok { bad += 1; print("FAIL: \(what)") } }
    let sorted = found.sorted { $0.box.minY < $1.box.minY }
    expect(sorted[0].ratio < floorRatio && sorted[0].ratio > 4.2, "4.4:1 read as \(sorted[0].ratio)")
    expect(sorted[1].ratio >= floorRatio && sorted[1].ratio < 4.8, "4.6:1 read as \(sorted[1].ratio)")
    expect(sorted[2].ratio >= floorRatio, "white on green read as \(sorted[2].ratio)")
    let light = (try? lines(in: drawn([rows[0], ("", 0, 0xFFFFFF), rows[2]]))) ?? []
    expect(missing(dark: found, light: light).map(\.words) == [sorted[1].words], "a missing line is not reported")
    expect(missing(dark: found, light: found).isEmpty, "a line that is there is reported missing")
    // A line passed over is found again in its own place, and measured there.
    let page = drawn(rows)
    let passed = try? again(sorted[1], in: page), failed = try? again(sorted[0], in: page)
    expect((passed?.ratio ?? 0) >= floorRatio, "a readable line passed over is not found again")
    expect((failed?.ratio ?? 21) < floorRatio, "a faint line passed over is excused")
    expect((try? again(sorted[1], in: drawn([rows[0], ("", 0, 0xFFFFFF), rows[2]]))) == nil,
           "a line that is not there is found")
    // `behind` holds in the bar's strip alone and never for the bar's own names.
    func at(_ words: String, _ y: CGFloat) -> Line {
        Line(words: words, box: CGRect(x: 0, y: y, width: 90, height: 20), ratio: 2, ink: "", ground: "")
    }
    let behind = Exception(picture: "a--*", words: "!Dashboard|Board", kind: "behind")
    expect(covers(behind, "a--light", at("se to the lim", 950), height: 1000), "a line behind the bar is not excused")
    expect(!covers(behind, "a--light", at("se to the lim", 700), height: 1000), "a line above the bar is excused")
    expect(!covers(behind, "a--light", at("Dashboarc", 950), height: 1000), "the bar's own name is excused")
    if bad == 0 { print("self-test: ok") }
    return bad == 0 ? 0 : 1
}

var arguments = Array(CommandLine.arguments.dropFirst())
if arguments.contains("--self-test") { exit(selfTest()) }
var exceptions: [Exception] = []
if let at = arguments.firstIndex(of: "--exceptions") {
    guard at + 1 < arguments.count else { fail("--exceptions needs a file") }
    exceptions = readExceptions(arguments[at + 1])
    arguments.removeSubrange(at...(at + 1))
}
guard !arguments.isEmpty else { fail("no folder of pictures") }
let pictures = arguments.flatMap { folder in
    ((try? FileManager.default.contentsOfDirectory(atPath: folder)) ?? [])
        .filter { $0.hasSuffix(".png") && $0.contains("--light--") }.sorted().map { "\(folder)/\($0)" }
}
guard !pictures.isEmpty else { fail("no light picture in \(arguments.joined(separator: ", "))") }
let report = check(pictures, exceptions)
report.print()
for (index, entry) in exceptions.enumerated() where !report.used.contains(index) {
    print("unused exception: \(entry.picture)\t\(entry.words)")
}
print("\(pictures.count) light pictures, \(report.checked) lines, \(report.faint) faint or missing, \(report.broken) broken")
exit(report.broken > 0 ? 2 : report.faint > 0 ? 1 : 0)
