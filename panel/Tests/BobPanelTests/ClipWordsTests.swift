import AVFoundation
import XCTest
@testable import BobPanel

/// A paired device's voice clip, inside the panel: which language it is heard
/// in, why it is refused, and that each clip is answered once. No test here
/// touches the Mac's recogniser or needs a permission.
@MainActor
final class ClipWordsTests: XCTestCase {
    private final class FakeRecogniser: ClipRecognising {
        var frames: [Int] = []
        var languages: [String?] = []
        var done: ((ClipOutcome) -> Void)?
        var cancels = 0

        func start(_ buffer: AVAudioPCMBuffer, lang: String?,
                   done: @escaping (ClipOutcome) -> Void) {
            frames.append(Int(buffer.frameLength))
            languages.append(lang)
            self.done = done
        }

        func cancel() { cancels += 1 }
    }

    private var sent: [[String: String]] = []
    private let clip = Data(repeating: 1, count: 9_600)

    override func setUp() async throws {
        sent = []
        Panel.record = { [unowned self] action, value in
            XCTAssertEqual(action, "clip_words_done")
            sent.append(value as? [String: String] ?? [:])
        }
    }

    override func tearDown() async throws {
        Panel.record = nil
    }

    func testTheLanguageIsTheAskedOrTheMacsAndNeverAnotherOne() {
        let available: Set<String> = ["en-GB", "en-US", "de-DE"]
        let here: (String) -> Bool = { $0 == "en-US" }
        func pick(_ asked: String?, own: String) -> String? {
            ClipRules.locale(asked: asked, own: own, available: available,
                             onDevice: here)
        }
        XCTAssertEqual(pick("de_DE", own: "en-US"), "de-DE")
        // Another region of the same language, the one that works here.
        XCTAssertEqual(pick("en-AU", own: "de-DE"), "en-US")
        // None named: the Mac's own.
        XCTAssertEqual(pick(nil, own: "de_DE"), "de-DE")
        // Polish with no Polish on the Mac is nothing, never English.
        XCTAssertNil(pick("pl-PL", own: "en-US"))
        XCTAssertNil(pick(nil, own: "pl_PL"))
        // Named, but only another region works here.
        XCTAssertEqual(pick("en-GB", own: "en-GB"), "en-US")
        // Nothing of the language works here: the named one, to be refused.
        XCTAssertEqual(pick("de-AT", own: "en-US"), "de-DE")
        XCTAssertEqual(ClipRules.locale(asked: "en-GB", own: "en-US",
                                        available: available,
                                        onDevice: { _ in false }), "en-GB")
        // Several regions work: the Mac's own, else the usual one.
        func english(preferred: [String]) -> String? {
            ClipRules.locale(asked: "en", own: "de-DE",
                             available: ["en-ID", "en-GB", "en-US"],
                             preferred: preferred, onDevice: { _ in true })
        }
        XCTAssertEqual(english(preferred: ["pl-PL", "en-GB"]), "en-GB")
        XCTAssertEqual(english(preferred: ["pl-PL", "en-PL"]), "en-US")
    }

    func testRefusalsComeInTheirOrder() {
        XCTAssertEqual(ClipRules.refusal(speech: .denied, onDevice: false,
                                         listening: true), "busy")
        XCTAssertEqual(ClipRules.refusal(speech: .notDetermined, onDevice: false,
                                         listening: false), "mic_consent")
        XCTAssertEqual(ClipRules.refusal(speech: .authorized, onDevice: false,
                                         listening: false), "not_on_device")
        XCTAssertNil(ClipRules.refusal(speech: .authorized, onDevice: true,
                                       listening: false))
        XCTAssertEqual(ClipRules.failure(domain: "kAFAssistantErrorDomain",
                                         code: 1110), "nothing_heard")
        XCTAssertEqual(ClipRules.failure(domain: "kAFAssistantErrorDomain",
                                         code: 203), "not_ready")
        // Silence after the words keeps them; a break midway never passes
        // half a sentence on as the whole.
        func ends(_ text: String, _ failed: String?) -> ClipOutcome {
            ClipRules.outcome(text: text, lang: "en-US", failed: failed)
        }
        XCTAssertEqual(ends("yes", nil), .words("yes", lang: "en-US"))
        XCTAssertEqual(ends("yes", "nothing_heard"), .words("yes", lang: "en-US"))
        XCTAssertEqual(ends("yes", "not_ready"), .refused("not_ready"))
        XCTAssertEqual(ends("", nil), .refused("nothing_heard"))
        XCTAssertEqual(ends("", "not_ready"), .refused("not_ready"))
    }

    func testTheBufferHoldsTheSameSamples() throws {
        let samples: [Int16] = [0, 1, -1, 32_767, -32_768]
        let data = samples.withUnsafeBytes { Data($0) }
        let buffer = try XCTUnwrap(ClipRules.buffer(data))
        XCTAssertEqual(buffer.format.sampleRate, 16_000)
        XCTAssertEqual(buffer.format.channelCount, 1)
        let channel = try XCTUnwrap(buffer.int16ChannelData)[0]
        XCTAssertEqual(Array(UnsafeBufferPointer(start: channel,
                                                 count: Int(buffer.frameLength))),
                       samples)
        XCTAssertNil(ClipRules.buffer(Data()))
        XCTAssertNil(ClipRules.buffer(Data([1, 2, 3])))
    }

    func testEachClipIsAnsweredOnceAndNeverAfterADrop() {
        let fake = FakeRecogniser()
        let desk = ClipDesk(recogniser: fake)
        desk.take("a", pcm: clip, lang: "en-US")
        XCTAssertEqual(fake.frames, [4_800])
        XCTAssertEqual(fake.languages, ["en-US"])
        let first = fake.done
        first?(.words("go ahead", lang: "en-US"))
        first?(.words("again", lang: "en-US"))
        XCTAssertEqual(sent, [["id": "a", "words": "go ahead", "lang": "en-US"]])

        desk.take("b", pcm: clip, lang: nil)
        let second = fake.done
        let cancels = fake.cancels
        desk.drop("b")
        second?(.words("too late", lang: "en-US"))
        XCTAssertGreaterThan(fake.cancels, cancels)
        XCTAssertEqual(sent.count, 1)
    }

    func testASecondClipIsBusyAndTheNextOneWorks() {
        let fake = FakeRecogniser()
        let desk = ClipDesk(recogniser: fake)
        desk.take("a", pcm: clip, lang: nil)
        desk.take("b", pcm: clip, lang: nil)
        desk.drop("b")
        fake.done?(.words("  ", lang: "en-US"))
        desk.take("c", pcm: nil, lang: nil)
        desk.take("d", pcm: clip, lang: nil)
        fake.done?(.refused("not_on_device"))
        XCTAssertEqual(sent, [["id": "b", "reason": "busy"],
                              ["id": "a", "reason": "nothing_heard"],
                              ["id": "c", "reason": "not_ready"],
                              ["id": "d", "reason": "not_on_device"]])
    }
}
