import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// A picture the person sent shows as a picture above only the words they
/// typed, opens large on a press, and Escape closes it and reaches nothing
/// else. Every picture here is drawn by the test itself.
///
/// `CHAT_PICTURE_RENDERS=<folder>` also writes each rendered chat as a PNG.
@MainActor
final class ChatPicturesTests: XCTestCase {
    private var base = URL(fileURLWithPath: "/")
    private var attachments = URL(fileURLWithPath: "/")
    private var savedDir = CardAttachments.dir
    private var windows: [NSWindow] = []
    private var sessions: [String] = []
    /// How many looks the window server answered in this test.
    private var composites = 0

    override func setUp() async throws {
        try await super.setUp()
        _ = NSApplication.shared
        base = FileManager.default.temporaryDirectory
            .appendingPathComponent("chat-pictures-\(UUID().uuidString)", isDirectory: true)
            .resolvingSymlinksInPath()
        attachments = base.appendingPathComponent(".dark-army/attachments", isDirectory: true)
        try FileManager.default.createDirectory(at: attachments, withIntermediateDirectories: true)
        savedDir = CardAttachments.dir
        CardAttachments.dir = attachments
        ChatPictureViewer.shared.close()
    }

    override func tearDown() async throws {
        ChatPictureViewer.shared.close()
        for window in windows {
            window.contentView = nil
            window.orderOut(nil)
            window.close()
        }
        windows = []
        sessions.forEach { CommChatFeed.shared.forget($0) }
        CardAttachments.dir = savedDir
        try? FileManager.default.removeItem(at: base)
        try await super.tearDown()
    }

    // MARK: - Drawn pictures

    private func drawn(_ name: String, _ width: Int, _ height: Int,
                       folder: String = "0a1b2c3d-4e5f") throws -> String {
        let dir = attachments.appendingPathComponent(folder, isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let url = dir.appendingPathComponent(name)
        let rep = try XCTUnwrap(NSBitmapImageRep(
            bitmapDataPlanes: nil, pixelsWide: width, pixelsHigh: height, bitsPerSample: 8,
            samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
            colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0))
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
        NSColor(deviceRed: 1, green: 0, blue: 0, alpha: 1).setFill()
        NSRect(x: 0, y: 0, width: width, height: height).fill()
        NSGraphicsContext.restoreGraphicsState()
        try XCTUnwrap(rep.representation(using: .png, properties: [:])).write(to: url)
        return url.path
    }

    // MARK: - The hosted chat

    private func mount<V: View>(_ view: V, width: CGFloat = 900, height: CGFloat = 640)
        -> (NSHostingView<V>, NSWindow) {
        let host = NSHostingView(rootView: view)
        host.sizingOptions = []
        let window = NSWindow(contentRect: NSRect(x: -20_000, y: -20_000,
                                                  width: width, height: height),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.appearance = NSAppearance(named: .darkAqua)
        window.contentView = host
        window.setContentSize(NSSize(width: width, height: height))
        window.orderFront(nil)
        windows.append(window)
        return (host, window)
    }

    private func settle(_ host: NSView, _ turns: Int = 25) {
        for _ in 0..<turns {
            host.layoutSubtreeIfNeeded()
            host.window?.displayIfNeeded()
            PumpWait.turn(0.02)
        }
    }

    private func chat(_ text: String) -> (NSView, NSWindow) {
        let session = "comm-pictures-\(UUID().uuidString)"
        sessions.append(session)
        let client = DaemonClient()
        var row = Agent.stub(sessionId: session)
        row.nickname = "Holds"
        row.canTerminalInput = true
        var snap = Snapshot()
        snap.generatedAt = 1
        snap.agents.sleeping = [row]
        client.apply(snap, normalized: "pictures", via: "test")
        CommChatFeed.shared.adopt(turns: [
            CommChat.Turn(seq: 0, kind: "user", ts: Date().timeIntervalSince1970, text: text),
        ], session: session)
        let (host, window) = mount(MissionChatPane(session: session, client: client,
                                                   status: "ready", name: "Holds",
                                                   canSend: true, chips: false))
        settle(host)
        return (host, window)
    }

    /// One look at the view, or nil when the window server gave no image this
    /// time (a loaded machine): the caller looks again. `cacheDisplay` draws
    /// the whole chat blank under Liquid Glass, so it stands in only where
    /// the window-server read does not exist at all.
    private func bitmap(_ view: NSView, _ name: String) throws -> NSBitmapImageRep? {
        let rep: NSBitmapImageRep
        if let window = view.window, Self.createImage != nil {
            guard let composited = Self.windowImage(window) else { return nil }
            composites += 1
            rep = NSBitmapImageRep(cgImage: composited)
        } else {
            rep = try XCTUnwrap(view.bitmapImageRepForCachingDisplay(in: view.bounds))
            view.cacheDisplay(in: view.bounds, to: rep)
        }
        if let folder = ProcessInfo.processInfo.environment["CHAT_PICTURE_RENDERS"],
           let png = rep.representation(using: .png, properties: [:]) {
            try png.write(to: URL(fileURLWithPath: folder).appendingPathComponent("mac-\(name).png"))
        }
        return rep
    }

    private typealias CreateImage = @convention(c) (CGRect, UInt32, UInt32, UInt32)
        -> Unmanaged<CGImage>?

    private static let createImage: CreateImage? = dlsym(UnsafeMutableRawPointer(bitPattern: -2),
                                                         "CGWindowListCreateImage")
        .map { unsafeBitCast($0, to: CreateImage.self) }

    /// This test's own window as the window server composited it, or nil
    /// (`DemoShotsTests` reads its windows the same way).
    private static func windowImage(_ window: NSWindow) -> CGImage? {
        let image = createImage?(.null, 1 << 3, UInt32(window.windowNumber),
                                 (1 << 0) | (1 << 3))?.takeRetainedValue()
        return (image?.width ?? 0) > 1 ? image : nil
    }

    /// The box the drawn (pure red) pictures cover, in the view's points from
    /// its top left.
    private func redBox(_ view: NSView, _ name: String) throws -> CGRect? {
        // A test's run loop drains no pool: every look would keep its image
        // and its hundred thousand colours until the test ended.
        try autoreleasepool { try lookForRed(view, name) }
    }

    /// The image's bytes are read straight from one buffer: a colour object
    /// per pixel made a look take seconds, and a wait then held few of them.
    private func lookForRed(_ view: NSView, _ name: String) throws -> CGRect? {
        guard let image = try bitmap(view, name)?.cgImage else { return nil }
        let width = image.width, height = image.height
        var bytes = [UInt8](repeating: 0, count: width * height * 4)
        let drawn = bytes.withUnsafeMutableBytes { buffer -> Bool in
            guard let space = CGColorSpace(name: CGColorSpace.sRGB), let context = CGContext(
                data: buffer.baseAddress, width: width, height: height, bitsPerComponent: 8,
                bytesPerRow: width * 4, space: space,
                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return false }
            context.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
            return true
        }
        XCTAssertTrue(drawn)
        var minX = width, minY = height, maxX = -1, maxY = -1
        bytes.withUnsafeBufferPointer { pixels in
            for y in stride(from: 0, to: height, by: 2) {
                for x in stride(from: 0, to: width, by: 2) {
                    let i = (y * width + x) * 4
                    guard pixels[i] > 204, pixels[i + 1] < 77, pixels[i + 2] < 77 else { continue }
                    minX = min(minX, x); maxX = max(maxX, x)
                    minY = min(minY, y); maxY = max(maxY, y)
                }
            }
        }
        guard maxX >= 0 else { return nil }
        let scale = CGFloat(width) / view.bounds.width
        return CGRect(x: CGFloat(minX) / scale, y: CGFloat(minY) / scale,
                      width: CGFloat(maxX - minX) / scale + 1,
                      height: CGFloat(maxY - minY) / scale + 1)
    }

    /// The pictures' box once two looks in a row agree, so the box measured
    /// is the one waited for.
    private func pictureBox(_ view: NSView, _ name: String, file: StaticString = #filePath,
                            line: UInt = #line) throws -> CGRect {
        var last: CGRect?
        var found: CGRect?
        var looks = 0, without = 0
        PumpWait.looks(minimum: 30, floor: 30, timeout: 90, step: 0.05) { _ in
            view.layoutSubtreeIfNeeded()
            view.window?.displayIfNeeded()
            looks += 1
            guard let box = try? self.redBox(view, name) else {
                without += 1
                return false
            }
            if box == last { found = box }
            last = box
            return found != nil
        }
        if found == nil { try skipWhereNoWindowIsDrawn() }
        return try XCTUnwrap(found, "\(name): no picture was drawn (\(looks) looks, \(without) "
            + "without one, words \(textViews(view).map(\.string)))", file: file, line: line)
    }

    /// A machine whose window server never hands a window's image back (a CI
    /// runner with no screen session) cannot be asked what was drawn.
    private func skipWhereNoWindowIsDrawn() throws {
        if Self.createImage != nil, composites == 0 {
            throw XCTSkip("The window server gave no image of the test's window")
        }
    }

    private func textViews(_ view: NSView) -> [NSTextView] {
        var out: [NSTextView] = []
        if let text = view as? NSTextView { out.append(text) }
        for sub in view.subviews { out += textViews(sub) }
        return out
    }

    // MARK: - Above the words

    func testThePictureIsDrawnAboveOnlyTheWordsThatWereTyped() throws {
        let path = try drawn("shot.png", 500, 400)
        let (host, _) = chat(path + "when does this happen?")
        let box = try pictureBox(host, "one")
        let words = try XCTUnwrap(textViews(host).first { $0.string.contains("when does") })
        XCTAssertFalse(textViews(host).contains { $0.string.contains("attachments") },
                       "no path is drawn as words")
        XCTAssertEqual(words.string, "when does this happen?")
        let top = host.bounds.height - words.convert(words.bounds, to: nil).maxY
        XCTAssertLessThan(box.maxY, top, "the picture sits above the words")
        XCTAssertEqual(box.height, CommPictureSlot.height, accuracy: 3)
    }

    func testPicturesAloneDrawNoEmptyBubble() throws {
        let a = try drawn("a.png", 300, 300)
        let b = try drawn("b.png", 300, 300)
        let (host, _) = chat(a + " " + b)
        let box = try pictureBox(host, "two")
        XCTAssertGreaterThan(box.width, box.height * 1.8, "two side by side")
        XCTAssertFalse(textViews(host).contains { $0.string.contains(".png") })
    }

    func testFiveTallWideAndGonePicturesAllDraw() throws {
        let five = try (0..<5).map { try drawn("p\($0).png", 300, 200) }
        let (many, _) = chat(five.joined(separator: " ") + " five of them")
        _ = try pictureBox(many, "five")

        let tall = try drawn("tall.png", 200, 1200)
        let (narrow, _) = chat(tall + " a tall one")
        let t = try pictureBox(narrow, "tall")
        XCTAssertLessThan(t.width, t.height / 4, "a tall one is not cut")

        let wide = try drawn("wide.png", 2400, 200)
        let (long, _) = chat(wide + " a wide one")
        let w = try pictureBox(long, "wide")
        XCTAssertLessThanOrEqual(w.width, CommPictureSlot.maxWidth + 3)

        let (gone, _) = chat(attachments.path + "/0a1b2c3d-4e5f/gone.png where is it")
        XCTAssertTrue(PumpWait.until { (try? self.bitmap(gone, "gone")) != nil })
    }

    // MARK: - The slot

    func testAPictureFitsAndASmallOneIsNotBlownUp() {
        XCTAssertEqual(CommPictureSlot.fitted(CGSize(width: 1000, height: 4000)),
                       CGSize(width: 60, height: 240))
        XCTAssertEqual(CommPictureSlot.fitted(CGSize(width: 4000, height: 500)),
                       CGSize(width: 360, height: 45))
        XCTAssertEqual(CommPictureSlot.fitted(CGSize(width: 40, height: 30)),
                       CGSize(width: 40, height: 30))
    }

    func testTheSlotIsTheSameHeightLoadingLoadedAndGone() throws {
        let path = try drawn("shot.png", 500, 100)
        let gone = attachments.path + "/0a1b2c3d-4e5f/gone.png"
        for (file, label) in [(path, "loaded"), (gone, "gone")] {
            // A plain hosting view: `fittingSize` is the view's own.
            let host = NSHostingView(rootView: CommSentPicture(path: file, guarded: true,
                                                               from: "person", siblings: [file]))
            XCTAssertEqual(host.fittingSize.height, CommPictureSlot.height, accuracy: 0.5,
                           "while loading (\(label))")
            settle(host)
            XCTAssertEqual(host.fittingSize.height, CommPictureSlot.height, accuracy: 0.5, label)
        }
    }

    // MARK: - What may be opened

    func testOnlyAFileReallyInsideTheFolderIsOpened() throws {
        let path = try drawn("shot.png", 10, 10)
        let outside = base.appendingPathComponent("outside.png")
        try Data([1]).write(to: outside)
        let link = attachments.appendingPathComponent("link.png")
        try FileManager.default.createSymbolicLink(at: link, withDestinationURL: outside)
        XCTAssertEqual(CommSentPicture.admissible(path, guarded: true), path)
        XCTAssertNil(CommSentPicture.admissible(link.path, guarded: true))
        XCTAssertNil(CommSentPicture.admissible(outside.path, guarded: true))
        XCTAssertNil(CommSentPicture.admissible(attachments.path + "/../gone.png", guarded: true))
        XCTAssertNil(CommSentPicture.admissible(attachments.path + "/gone.png", guarded: true))
        XCTAssertEqual(CommSentPicture.admissible(outside.path, guarded: false), outside.path,
                       "a file an agent handed over lives anywhere")
    }

    func testTheJournalsFilesAndTheSentPicturesAreOneList() {
        XCTAssertEqual(CommSentFiles.merged(["/a/x.png"], ["/a/x.png", "/a/y.png"]),
                       ["/a/x.png", "/a/y.png"])
    }

    // MARK: - The press and Escape

    func testAPressOpensThePictureLargeAndEscapeClosesItAlone() throws {
        let a = try drawn("a.png", 300, 200)
        let b = try drawn("b.png", 300, 200)
        let (host, window) = chat(a + " " + b + " look")
        let box = try pictureBox(host, "press")
        // The middle of the first picture.
        let at = NSPoint(x: box.minX + box.height * 0.75,
                         y: host.bounds.height - box.midY)
        for type in [NSEvent.EventType.leftMouseDown, .leftMouseUp] {
            window.sendEvent(try XCTUnwrap(NSEvent.mouseEvent(
                with: type, location: at, modifierFlags: [], timestamp: 0,
                windowNumber: window.windowNumber, context: nil, eventNumber: 1,
                clickCount: 1, pressure: 1)))
        }
        XCTAssertTrue(PumpWait.until { ChatPictureViewer.shared.shown != nil },
                      "a press opens the picture")
        XCTAssertEqual(ChatPictureViewer.shared.shown?.current, a)
        XCTAssertEqual(ChatPictureViewer.shared.shown?.paths, [a, b])

        let viewer = ChatPictureViewer.shared
        XCTAssertTrue(viewer.handle(keyCode: 124, modifiers: []), "right arrow")
        XCTAssertEqual(viewer.shown?.current, b)
        XCTAssertTrue(viewer.handle(keyCode: 124, modifiers: []))
        XCTAssertEqual(viewer.shown?.current, b, "it stops at the last")
        XCTAssertTrue(viewer.handle(keyCode: 123, modifiers: []), "left arrow")
        XCTAssertEqual(viewer.shown?.current, a)
        XCTAssertTrue(viewer.handle(keyCode: 13, modifiers: []), "a letter does nothing behind it")
        XCTAssertFalse(viewer.handle(keyCode: 13, modifiers: .command), "⌘W is still the app's")
        XCTAssertTrue(viewer.handle(keyCode: 53, modifiers: []), "Escape is taken")
        XCTAssertNil(viewer.shown)
        XCTAssertFalse(viewer.handle(keyCode: 53, modifiers: []),
                       "with nothing open Escape goes where it always did")
    }

    func testTheLargePictureDraws() throws {
        let a = try drawn("a.png", 900, 600)
        ChatPictureViewer.shared.open([a], at: 0, from: "person", guarded: [a])
        let (host, _) = mount(ChatPictureLayer())
        let drew = PumpWait.until { (try? self.redBox(host, "large")) != nil }
        if !drew { try skipWhereNoWindowIsDrawn() }
        XCTAssertTrue(drew)
    }

    /// The viewer reads the key before the composer (whose Escape stops a
    /// running agent), the terminal and the Escape ladder.
    func testEscapeReachesTheViewerBeforeAnythingElse() throws {
        let source = try String(contentsOf: URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("Sources/BobPanel/KeyMonitor.swift"), encoding: .utf8)
        // The helpers above the reader are called from it.
        let start = try XCTUnwrap(source.range(of: "addLocalMonitorForEvents")).lowerBound
        let reader = source[start...]
        let viewer = try XCTUnwrap(reader.range(of: "ChatPictureViewer.shared.handle("))
        let composer = try XCTUnwrap(reader.range(of: "field.onEscape()"))
        // The last one is the main window's; a terminal in its own window
        // has no picture over it.
        let terminal = try XCTUnwrap(reader.range(of: "terminalKey(", options: .backwards))
        XCTAssertLessThan(viewer.lowerBound, terminal.lowerBound)
        XCTAssertLessThan(viewer.lowerBound, composer.lowerBound)
    }

    // MARK: - Copy, send and the echo

    func testCopyingGivesTheWordsThatAreShown() {
        let path = "/Users/sam/.dark-army/attachments/0a1b2c3d-4e5f/shot.png"
        let bubbles = CommChat.bubbles([
            CommChat.Turn(seq: 0, kind: "user", ts: 0, text: path + " when?"),
            CommChat.Turn(seq: 1, kind: "user", ts: 0, text: path),
        ])
        XCTAssertEqual(CommTranscript.copyText(bubbles, in: 0...1, name: "Chief"), "You\n\nwhen?")
    }

    func testTheEchoStillSettlesOnTheWordsThatWereSent() {
        let path = "/Users/sam/.dark-army/attachments/0a1b2c3d-4e5f/shot.png"
        let echo = CommChat.Echo(id: "1", text: path + " when?", sentAt: 100)
        let turns = [CommChat.Turn(seq: 3, kind: "user", ts: 101, text: path + " when?")]
        XCTAssertTrue(CommChat.pending([echo], turns: turns, now: 102).isEmpty)

        // The same words damaged on the way: a piece left at the end.
        let long = "please look at the whole of the release notes, which I pressed"
        let damaged = "please look at the whole of the release noteshich I pressed, w"
        let user = { (seq: Int, text: String) in
            CommChat.Turn(seq: seq, kind: "user", ts: 101, text: text)
        }
        let a = CommChat.Echo(id: "a", text: long, sentAt: 100)
        XCTAssertTrue(CommChat.pending([a], turns: [user(1, damaged)], now: 102).isEmpty)
        // Short words are never taken for their own letters in another order.
        let no = CommChat.Echo(id: "n", text: "no", sentAt: 100)
        XCTAssertEqual(CommChat.pending([no], turns: [user(1, "on")], now: 102), [no])
        // One turn takes one bubble, the best match first, and keeps it: the
        // same words sent twice need two turns, settled or not.
        let b = CommChat.Echo(id: "b", text: long, sentAt: 101)
        XCTAssertEqual(CommChat.pending([a, b], turns: [user(1, long)], now: 102), [b])
        let held = CommChat.settled([a, b], turns: [user(1, long)], now: 102)
        XCTAssertEqual(CommChat.pending(held, turns: [user(1, long)], now: 103), [b])
        XCTAssertTrue(CommChat.pending(held, turns: [user(1, long), user(2, damaged)], now: 103).isEmpty)
        let other = CommChat.Echo(id: "o", text: damaged, sentAt: 101)
        XCTAssertEqual(CommChat.pending([a, other], turns: [user(1, damaged)], now: 102), [a])
        // Refused or never recorded, it stays.
        var refused = a
        refused.refusal = "no"
        XCTAssertEqual(CommChat.pending([refused], turns: [user(1, long)], now: 102), [refused])
        XCTAssertEqual(CommChat.pending([a], turns: [], now: 102), [a])
    }
}
