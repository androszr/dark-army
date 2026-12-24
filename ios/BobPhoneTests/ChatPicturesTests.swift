import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// Holds the `.utility` lane full until it is released, as a phone busy
/// saving does.
private final class BusyLane: @unchecked Sendable {
    private let lock = NSLock()
    private var released = false
    private var left = 0
    private var controlRan = false

    var running: Int { lock.withLock { left } }
    var ran: Bool { lock.withLock { controlRan } }

    func fill() {
        for _ in 0..<(ProcessInfo.processInfo.activeProcessorCount * 2) {
            lock.withLock { left += 1 }
            Task.detached(priority: .utility) {
                while !self.lock.withLock({ self.released }) { usleep(10_000) }
                self.lock.withLock { self.left -= 1 }
            }
        }
        // Queued behind them: it runs only if the lane was never full.
        lock.withLock { left += 1 }
        Task.detached(priority: .utility) {
            self.lock.withLock {
                self.controlRan = true
                self.left -= 1
            }
        }
    }

    func release() { lock.withLock { released = true } }
}

/// A picture the person sent shows as a picture above only the words they
/// typed, on the phone as on the Mac, with no path and no file name seen or
/// spoken. Every picture here is drawn by the test itself.
///
/// `TEST_RUNNER_CHAT_PICTURE_RENDERS=<folder>` also writes each rendered
/// message as a PNG.
@MainActor
final class ChatPicturesTests: XCTestCase {
    private let root = "/Users/sam/.dark-army/attachments/0a1b2c3d-4e5f"

    func testTheSamePicturesLeaveTheWordsAsOnTheMac() {
        let a = root + "/a.png", b = root + "/b.png"
        XCTAssertEqual(SentPictures.split(a + "when?"),
                       SentPictures.Split(words: "when?", pictures: [a]))
        XCTAssertEqual(SentPictures.split(a + " " + b),
                       SentPictures.Split(words: "", pictures: [a, b]))
        XCTAssertEqual(ImageLinks.attached(in: "look " + a), [a])
        XCTAssertEqual(ImageLinks.withoutAttachedTail(a + " look"), "look")
        XCTAssertEqual(ImageLinks.withoutAttachedTail(
            "Look at the attached file (attached: " + a + ")"), "")
    }

    func testASentPictureCarriesNoNameOrPath() {
        let path = root + "/IMG_secret.png"
        let label = ChatThumbnail.label(path: path, sent: true)
        XCTAssertFalse(label.contains("IMG_secret"))
        XCTAssertFalse(label.contains("attachments"))
        XCTAssertTrue(ChatThumbnail.label(path: path, sent: false).contains("IMG_secret.png"))
        var preview = ImagePreview()
        preview.name = "IMG_secret.png"
        preview.path = path
        preview.width = 40
        preview.height = 20
        XCTAssertEqual(ImagePreviewWords.spoken(preview, sent: true),
                       "Picture you sent, 40 by 20")
        XCTAssertEqual(ImagePreviewWords.spoken(preview), "Picture IMG_secret.png, 40 by 20")
        XCTAssertEqual(SentPictures.spoken(pictures: 1, words: "when?"),
                       "You sent a picture. when?")
        XCTAssertEqual(SentPictures.spoken(pictures: 2, words: ""), "You sent 2 pictures")
    }

    func testAGonePictureSaysSo() {
        XCTAssertEqual(ChatThumbnail.refusedWords("Not there any more (moved or deleted)",
                                                  sent: true),
                       "This picture is no longer on the Mac")
        XCTAssertEqual(ChatThumbnail.refusedWords("Outside this agent's project", sent: true), "")
        XCTAssertNil(ChatThumbnail.refusedWords("Not there any more (moved or deleted)",
                                                sent: false))
    }

    func testAPictureFromTheChatOpensAsOneYouSent() {
        let pick = PicturePick(sessionId: "s", path: root + "/a.png", sent: true)
        XCTAssertTrue(pick.sent)
        XCTAssertFalse(PicturePick(sessionId: "s", path: "a.png").sent)
    }

    // MARK: - Drawn

    private func red(_ width: Int, _ height: Int) -> Data {
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        return UIGraphicsImageRenderer(size: CGSize(width: width, height: height), format: format)
            .pngData { ctx in
                UIColor(red: 1, green: 0, blue: 0, alpha: 1).setFill()
                ctx.fill(CGRect(x: 0, y: 0, width: width, height: height))
            }
    }

    private func held(_ client: PhoneClient, _ path: String, _ size: (Int, Int)?) {
        var preview = ImagePreview()
        if let size {
            preview.available = true
            preview.format = "png"
            preview.width = size.0
            preview.height = size.1
            preview.data = red(size.0, size.1).base64EncodedString()
        } else {
            preview.reason = "Not there any more (moved or deleted)"
        }
        client.imageMemo.put(preview, session: "s", path: path)
    }

    /// What a drawn message covers, in pixels: the red of a picture, and
    /// every row that holds anything at all on the black ground.
    private struct Drawn {
        let width: Int
        let height: Int
        let bytes: [UInt8]

        init?(_ image: UIImage) {
            guard let cg = image.cgImage else { return nil }
            var data = [UInt8](repeating: 0, count: cg.width * cg.height * 4)
            let made = data.withUnsafeMutableBytes { buffer -> Bool in
                guard let context = CGContext(
                    data: buffer.baseAddress, width: cg.width, height: cg.height,
                    bitsPerComponent: 8, bytesPerRow: cg.width * 4,
                    space: CGColorSpaceCreateDeviceRGB(),
                    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return false }
                context.draw(cg, in: CGRect(x: 0, y: 0, width: cg.width, height: cg.height))
                return true
            }
            guard made else { return nil }
            width = cg.width
            height = cg.height
            bytes = data
        }

        /// The first and last rows holding a pixel `test` accepts.
        func rows(_ test: (UInt8, UInt8, UInt8) -> Bool) -> ClosedRange<Int>? {
            var first: Int?, last = 0
            for y in 0..<height {
                for x in 0..<width {
                    let i = (y * width + x) * 4
                    if test(bytes[i], bytes[i + 1], bytes[i + 2]) {
                        first = first ?? y
                        last = y
                        break
                    }
                }
            }
            return first.map { $0...last }
        }

        var red: ClosedRange<Int>? { rows { $0 > 200 && $1 < 90 && $2 < 90 } }
        func inked(from top: Int) -> ClosedRange<Int>? {
            var first: Int?, last = 0
            for y in max(0, top)..<height
            where (0..<width).contains(where: { x in
                let i = (y * width + x) * 4
                return bytes[i] > 8 || bytes[i + 1] > 8 || bytes[i + 2] > 8
            }) {
                first = first ?? y
                last = y
            }
            return first.map { $0...last }
        }

        /// How many pixels differ between two runs of rows of equal length.
        func differing(_ mine: ClosedRange<Int>, _ other: Drawn, _ theirs: ClosedRange<Int>) -> Int {
            guard mine.count == theirs.count, width == other.width else { return .max }
            var count = 0
            for offset in 0..<mine.count {
                let a = (mine.lowerBound + offset) * width * 4
                let b = (theirs.lowerBound + offset) * width * 4
                for x in 0..<width where (0..<3).contains(where: {
                    abs(Int(bytes[a + x * 4 + $0]) - Int(other.bytes[b + x * 4 + $0])) > 24
                }) {
                    count += 1
                }
            }
            return count
        }
    }

    /// The message drawn in a real window, as the chat draws it, looked at
    /// until `done` holds: a picture is decoded off the main thread.
    private func render(_ name: String, _ text: String, pictures: [(String, (Int, Int)?)],
                        until done: (Drawn) -> Bool) throws -> Drawn {
        let client = PhoneClient()
        for (path, size) in pictures { held(client, path, size) }
        let view = ChatPersonMessage(client: client, sessionId: "s", text: text,
                                     onOpen: { _ in })
            .padding(12)
            .frame(width: 390, height: 360, alignment: .top)
            .background(Color.black)
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: 390, height: 360)
        window.windowLevel = .alert + 1
        window.rootViewController = UIHostingController(rootView: view.ignoresSafeArea())
        window.makeKeyAndVisible()
        defer { window.isHidden = true }
        let deadline = Date().addingTimeInterval(20)
        var image = UIImage()
        var drawn: Drawn?
        repeat {
            RunLoop.main.run(until: Date().addingTimeInterval(0.6))
            image = UIGraphicsImageRenderer(bounds: window.bounds).image { _ in
                window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
            }
            drawn = Drawn(image)
        } while !(drawn.map(done) ?? false) && Date() < deadline
        if let folder = ProcessInfo.processInfo.environment["CHAT_PICTURE_RENDERS"],
           !folder.isEmpty, let png = image.pngData() {
            try png.write(to: URL(fileURLWithPath: folder)
                .appendingPathComponent("phone-\(name).png"))
        }
        return try XCTUnwrap(drawn)
    }

    /// Under the pictures is the bubble a message of those words alone draws,
    /// pixel for pixel: no path and no file name is written there.
    private func assertOnlyTheWords(_ drawn: Drawn, under picture: ClosedRange<Int>,
                                    _ words: String, file: StaticString = #filePath,
                                    line: UInt = #line) throws {
        let plain = try render("plain", words, pictures: []) { $0.inked(from: 0) != nil }
        let alone = try XCTUnwrap(plain.inked(from: 0), file: file, line: line)
        // A few rows past the tile's own edge.
        let bubble = try XCTUnwrap(drawn.inked(from: picture.upperBound + 8),
                                   "no words under the picture", file: file, line: line)
        XCTAssertLessThan(drawn.differing(bubble, plain, alone), 200,
                          "\(words): the bubble is not the words alone", file: file, line: line)
    }

    /// The rows of the drawn picture. A failure names the render and what was
    /// on screen: "tile and words, no picture" is not "nothing drawn".
    private func picture(_ drawn: Drawn, in name: String, file: StaticString = #filePath,
                         line: UInt = #line) throws -> ClosedRange<Int> {
        let inked = drawn.inked(from: 0).map { "\($0)" } ?? "none"
        return try XCTUnwrap(
            drawn.red, "\(name): no picture was drawn before the deadline; inked rows \(inked)",
            file: file, line: line)
    }

    func testTheMessagesDraw() throws {
        let a = root + "/a.png", b = root + "/b.png", gone = root + "/gone.png"
        let hasRed: (Drawn) -> Bool = { $0.red != nil }

        let one = try render("one", a + "when does this happen?",
                             pictures: [(a, (300, 200))], until: hasRed)
        try assertOnlyTheWords(one, under: try picture(one, in: "one"), "when does this happen?")

        let two = try render("two-no-words", a + " " + b,
                             pictures: [(a, (300, 200)), (b, (200, 300))], until: hasRed)
        XCTAssertNil(two.inked(from: try picture(two, in: "two-no-words").upperBound + 8),
                     "pictures alone draw nothing under them: no bubble, name or path")

        let five = (0..<5).map { root + "/p\($0).png" }
        let many = try render("five", five.joined(separator: " ") + " five of them",
                              pictures: five.map { ($0, (300, 200)) }, until: hasRed)
        try assertOnlyTheWords(many, under: try picture(many, in: "five"), "five of them")

        let tall = try render("tall", a + " a tall one", pictures: [(a, (200, 1200))],
                              until: hasRed)
        try assertOnlyTheWords(tall, under: try picture(tall, in: "tall"), "a tall one")

        let wide = try render("wide", a + " a wide one", pictures: [(a, (1200, 200))],
                              until: hasRed)
        try assertOnlyTheWords(wide, under: try picture(wide, in: "wide"), "a wide one")

        // No picture to find: the tile says it is gone, above the words.
        let lost = try render("gone", gone + " where is it", pictures: [(gone, nil)]) {
            ($0.inked(from: 0)?.count ?? 0) > 300
        }
        XCTAssertNil(lost.red)
        let top = try XCTUnwrap(lost.inked(from: 0)).lowerBound
        // The tile is 104 pt tall.
        try assertOnlyTheWords(lost, under: top...(top + Int(104 * UIScreen.main.scale)),
                               "where is it")
    }

    func testAPictureDrawsWhileThePhoneIsSaving() throws {
        let a = root + "/a.png"
        let lane = BusyLane()
        // No later test may inherit a full lane.
        defer {
            lane.release()
            let limit = Date().addingTimeInterval(10)
            while lane.running > 0 && Date() < limit {
                RunLoop.main.run(until: Date().addingTimeInterval(0.05))
            }
            if lane.running > 0 { XCTFail("\(lane.running) lane tasks did not end") }
        }
        lane.fill()

        let drawn = try render("saving", a + "when does this happen?",
                               pictures: [(a, (300, 200))]) { $0.red != nil }
        XCTAssertNotNil(drawn.red, "no picture was drawn while the phone was saving")
        XCTAssertFalse(lane.ran, "the lane was never full, so this proved nothing")
    }
}
