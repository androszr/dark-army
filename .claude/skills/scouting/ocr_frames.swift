// The on-device slide reader for a scouting run: Apple's Vision text
// recognition over every picture of one folder, in ONE process (Vision's
// first picture takes about a minute to warm up, the rest ~0.3 s each).
//
//     ocr_frames <frames-dir>          one JSON line per picture, then {"done":N,...}
//     ocr_frames --draw-sample <dir>   writes dir/f_0001.jpg for the real test
//
// `youtube_read.py` compiles this file with `xcrun swiftc -O -swift-version 5`
// into ~/.dark-army/tools/scouting-ocr/<hash>/ and runs it. It is the borrowed
// twin of Magpie's reader; keep the two in step. Nothing is sent away: no
// network, no file is written except by --draw-sample.
import Foundation
import Vision
import AppKit
import CoreText

let workers = 3

func jsonString(_ obj: Any) -> String {
    guard let d = try? JSONSerialization.data(withJSONObject: obj, options: []),
          let s = String(data: d, encoding: .utf8) else { return "{}" }
    return s
}

func languages() -> [String] {
    let probe = VNRecognizeTextRequest()
    probe.recognitionLevel = .accurate
    let supported = (try? probe.supportedRecognitionLanguages()) ?? []
    let wanted = ["pl-PL", "en-US"].filter { supported.contains($0) }
    return wanted.isEmpty ? ["en-US"] : wanted
}

func readOnce(_ dir: String, _ name: String, _ langs: [String]) -> (String?, String) {
    guard let img = NSImage(contentsOfFile: dir + "/" + name),
          let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
        return (jsonString(["file": name, "error": "unreadable"]), "")
    }
    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.usesLanguageCorrection = true
    req.recognitionLanguages = langs
    let t0 = Date()
    do {
        try VNImageRequestHandler(cgImage: cg, options: [:]).perform([req])
    } catch {
        return (nil, "vision failed: \(error)")
    }
    var lines: [[String: Any]] = []
    for o in req.results ?? [] {
        guard let c = o.topCandidates(1).first else { continue }
        let b = o.boundingBox
        // Vision's origin is the bottom left; the output's is the top left.
        let top = 1.0 - (Double(b.minY) + Double(b.height))
        lines.append(["text": c.string, "conf": Double(c.confidence),
                      "box": [Double(b.minX), top, Double(b.width), Double(b.height)]])
    }
    let ms = Int(Date().timeIntervalSince(t0) * 1000)
    return (jsonString(["file": name, "ms": ms, "lines": lines]), "")
}

// A failed picture is tried once more after a short pause.
func readOne(_ dir: String, _ name: String, _ langs: [String]) -> String {
    return autoreleasepool { () -> String in
        var failure = ""
        for attempt in 0..<2 {
            let (line, err) = readOnce(dir, name, langs)
            if let line = line { return line }
            failure = err
            if attempt == 0 { usleep(200_000) }
        }
        return jsonString(["file": name, "error": failure])
    }
}

func drawSample(_ dir: String) -> Int32 {
    let w = 1568, h = 882
    guard let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8,
                              bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                              bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return 2 }
    ctx.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
    ctx.fill(CGRect(x: 0, y: 0, width: w, height: h))
    func text(_ s: String, _ x: CGFloat, _ yTop: CGFloat, _ size: CGFloat) {
        let font = CTFontCreateWithName("Helvetica-Bold" as CFString, size, nil)
        let attrs: [NSAttributedString.Key: Any] = [
            .font: font,
            .foregroundColor: CGColor(red: 0, green: 0, blue: 0, alpha: 1)]
        let line = CTLineCreateWithAttributedString(NSAttributedString(string: s, attributes: attrs))
        ctx.textPosition = CGPoint(x: x, y: CGFloat(h) - yTop - size)
        CTLineDraw(line, ctx)
    }
    text("Agents share one board", 100, 80, 96)
    text("Plan the work", 100, 360, 48)
    text("Build it", 100, 450, 48)
    text("Review", 850, 360, 48)
    text("Merge", 850, 450, 48)
    text("@sample", 1350, 810, 24)
    guard let cg = ctx.makeImage() else { return 2 }
    let rep = NSBitmapImageRep(cgImage: cg)
    guard let data = rep.representation(using: .jpeg, properties: [.compressionFactor: 0.9]) else { return 2 }
    do {
        try data.write(to: URL(fileURLWithPath: dir + "/f_0001.jpg"))
    } catch { return 2 }
    return 0
}

let args = CommandLine.arguments
if args.count == 3 && args[1] == "--draw-sample" {
    exit(drawSample(args[2]))
}
guard args.count == 2 else {
    FileHandle.standardError.write("usage: ocr_frames <frames-dir>\n".data(using: .utf8)!)
    exit(2)
}
let dir = args[1]
let pattern = try NSRegularExpression(pattern: "^f_[0-9]{4,}\\.jpg$")
let all = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? [])
    .filter { pattern.firstMatch(in: $0, range: NSRange($0.startIndex..., in: $0)) != nil }
    .sorted { (Int($0.dropFirst(2).dropLast(4)) ?? 0) < (Int($1.dropFirst(2).dropLast(4)) ?? 0) }
let langs = languages()

// Results by index; finished prefixes stream out in picture order.
final class Collector: @unchecked Sendable {
    let lock = NSLock()
    var rows: [String?]
    var nextIndex: Int
    var printed = 0
    let count: Int
    init(count: Int, start: Int) {
        self.count = count
        self.nextIndex = start
        rows = [String?](repeating: nil, count: count)
    }
    func take() -> Int? {
        lock.lock(); defer { lock.unlock() }
        let i = nextIndex
        nextIndex += 1
        return i < count ? i : nil
    }
    func put(_ i: Int, _ line: String) {
        lock.lock(); defer { lock.unlock() }
        rows[i] = line
        while printed < count, let r = rows[printed] {
            print(r)
            printed += 1
        }
        fflush(stdout)
    }
}

let collector = Collector(count: all.count, start: 1)
// The first picture alone: Vision's warm-up (about a minute) must not meet
// three workers at once, or most of them fail.
if !all.isEmpty { collector.put(0, readOne(dir, all[0], langs)) }

let group = DispatchGroup()
for _ in 0..<min(workers, max(1, all.count - 1)) {
    group.enter()
    DispatchQueue.global(qos: .utility).async {
        while let i = collector.take() {
            collector.put(i, readOne(dir, all[i], langs))
        }
        group.leave()
    }
}
group.wait()
print(jsonString(["done": all.count, "languages": langs]))
fflush(stdout)
exit(0)
