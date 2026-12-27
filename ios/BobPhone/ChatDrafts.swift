import CryptoKit
import Foundation

/// What is written and not yet sent, one page at a time: the words, the
/// staging folder and the pictures, keyed `chief`, `lead:<tab id>`,
/// `agent:<session>`, `own:<session>|<question>` (an answer typed in the
/// sheet's box) or `new` (New terminal's first message).
///
/// Held by `PhoneClient`, so a lock does not take it, and written to a small
/// protected file so a relaunch does not either. Words and the Mac's names
/// for pictures that reached it go to disk; a picture still on the phone stays
/// in memory only. `PhonePlaceStore`'s shape: `.completeFileProtection`, the
/// pairing token's digest, read only after the face check, every field with a
/// default, dropped on un-pair and after seven days.
@MainActor
final class ChatDrafts: ObservableObject {
    nonisolated static let chiefKey = "chief"
    nonisolated static let deliveryKey = "delivery"
    nonisolated static let scoutKey = "scout"
    /// The pages with one agent each: their words outlive their tab.
    nonisolated static let ownPages: Set<String> = [chiefKey, deliveryKey, scoutKey]
    nonisolated static func leadKey(_ tab: String) -> String { "lead:\(tab)" }
    nonisolated static func agentKey(_ session: String) -> String { "agent:\(session)" }
    nonisolated static func ownKey(_ session: String, _ question: String) -> String {
        "own:\(session)|\(question)"
    }
    nonisolated static let newTerminalKey = "new"

    /// A terminal opened with + becomes the showing page once the Mac lists
    /// it, never before; until then the kept one stands.
    nonisolated static func arrive(kept: String, pending: String,
                                   extra: [String]) -> (shown: String, pending: String) {
        if !pending.isEmpty, extra.contains(pending) { return (pending, "") }
        return (kept, pending)
    }

    static let maxAge: TimeInterval = 7 * 24 * 3600

    /// One picture picked for the message: on the Mac (`path`), on its way
    /// (`data`), or turned back (`data` and `failed`).
    struct Picture: Identifiable, Equatable {
        var id = UUID().uuidString
        var path = ""
        var data: Data?
        var name = ""
        var failed = false
        var arrived: Bool { !path.isEmpty }
    }

    struct Draft: Equatable {
        var text = ""
        var stagingId = ""
        var pictures: [Picture] = []
        /// Why the words are back in the field (an Edit), until the next key.
        var reason = ""
        /// When the person last changed it; what the seven days count from.
        var edited = 0.0
        var holdsAnything: Bool { !text.isEmpty || !pictures.isEmpty }
        var paths: [String] { pictures.filter(\.arrived).map(\.path) }
        var uploading: Bool { pictures.contains { !$0.arrived && !$0.failed } }
    }

    @Published private(set) var drafts: [String: Draft] = [:]

    private struct FilePicture: Codable {
        var path = ""
        var name = ""
    }

    private struct FileDraft: Codable {
        var text = ""
        var stagingId = ""
        var pictures: [FilePicture] = []
        var saved = 0.0
        var reason = ""

        enum CodingKeys: String, CodingKey { case text, stagingId, pictures, saved, reason }
        init() {}
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            text = (try? c.decodeIfPresent(String.self, forKey: .text)) ?? ""
            stagingId = (try? c.decodeIfPresent(String.self, forKey: .stagingId)) ?? ""
            pictures = (try? c.decodeIfPresent([FilePicture].self, forKey: .pictures)) ?? []
            saved = (try? c.decodeIfPresent(Double.self, forKey: .saved)) ?? 0
            reason = (try? c.decodeIfPresent(String.self, forKey: .reason)) ?? ""
        }
    }

    private struct File: Codable {
        var pairing = ""
        var drafts: [String: FileDraft] = [:]
        var restored: [String] = []

        enum CodingKeys: String, CodingKey { case pairing, drafts, restored }
        init() {}
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            pairing = (try? c.decodeIfPresent(String.self, forKey: .pairing)) ?? ""
            drafts = (try? c.decodeIfPresent([String: FileDraft].self, forKey: .drafts)) ?? [:]
            restored = (try? c.decodeIfPresent([String].self, forKey: .restored)) ?? []
        }
    }

    private let url: URL
    private var pairing = ""
    /// The refused presses whose words already came back, newest last: a
    /// receipt outlives a relaunch, so this does too.
    private var restored: [String] = []
    static let restoredCap = 100
    /// The clock, replaced by a test.
    var now: () -> Double = { Date().timeIntervalSince1970 }
    private var pending: Task<Void, Never>?
    static let debounce: UInt64 = 600_000_000

    init(directory: URL? = nil) {
        let dir = directory
            ?? FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        url = dir.appendingPathComponent("chat-drafts.json")
    }

    static func digest(_ token: String) -> String {
        SHA256.hash(data: Data(token.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    /// Read the file for this pairing, once unlocked. Another pairing's file,
    /// or one older than seven days, is left behind. Words typed before the
    /// file was read stand after the ones it holds: neither overwrites.
    func open(pairingToken: String, now: Double = Date().timeIntervalSince1970) {
        let digest = Self.digest(pairingToken)
        guard digest != pairing else { return }
        if !pairing.isEmpty {
            drafts = [:]
            restored = []
        }
        pairing = digest
        guard let data = try? Data(contentsOf: url),
              let file = try? JSONDecoder().decode(File.self, from: data),
              file.pairing == digest else { return }
        restored = file.restored + restored
        var joined = false
        for (key, held) in file.drafts where now - held.saved < Self.maxAge {
            let pictures = held.pictures.map { Picture(path: $0.path, name: $0.name) }
            guard var mine = drafts[key], mine.holdsAnything else {
                drafts[key] = Draft(text: held.text, stagingId: held.stagingId,
                                    pictures: pictures, reason: held.reason, edited: held.saved)
                continue
            }
            if !held.text.isEmpty, held.text != mine.text {
                mine.text = mine.text.isEmpty ? held.text : held.text + "\n" + mine.text
            }
            mine.pictures = pictures.filter { !mine.paths.contains($0.path) } + mine.pictures
            drafts[key] = mine
            joined = true
        }
        if joined { save() }
    }

    /// Un-pairing: nothing of it stays.
    func drop() {
        pending?.cancel()
        drafts = [:]
        restored = []
        pairing = ""
        try? FileManager.default.removeItem(at: url)
    }

    func draft(_ key: String) -> Draft { drafts[key] ?? Draft() }
    func text(_ key: String) -> String { drafts[key]?.text ?? "" }

    /// The person's own key, or dictation: the words change and a returned
    /// reason goes.
    func setText(_ text: String, for key: String) {
        guard text != drafts[key]?.text ?? "" else { return }
        change(key) { $0.text = text; $0.reason = "" }
    }

    /// The staging folder this page's next pictures go into.
    func stagingId(for key: String) -> String {
        if let id = drafts[key]?.stagingId, !id.isEmpty { return id }
        let fresh = UUID().uuidString.lowercased()
        change(key) { $0.stagingId = fresh }
        return fresh
    }

    func add(_ picture: Picture, to key: String) {
        change(key) { $0.pictures.append(picture) }
    }

    /// The upload's end, on the page it was picked for whatever shows now.
    func finished(_ id: String, on key: String, path: String) {
        change(key) { draft in
            guard let at = draft.pictures.firstIndex(where: { $0.id == id }) else { return }
            if path.isEmpty {
                draft.pictures[at].failed = true
            } else {
                draft.pictures[at].path = path
                draft.pictures[at].failed = false
            }
        }
    }

    func retrying(_ id: String, on key: String) {
        change(key) { draft in
            if let at = draft.pictures.firstIndex(where: { $0.id == id }) {
                draft.pictures[at].failed = false
            }
        }
    }

    func remove(picture id: String, from key: String) {
        change(key) { $0.pictures.removeAll { $0.id == id } }
    }

    /// What is left of the words once `sent` went: a line typed on to it
    /// while Face ID was up keeps only what was added, so the line already
    /// sent cannot go twice.
    nonisolated static func remaining(now: String, sent: String) -> String {
        guard !sent.isEmpty, now.hasPrefix(sent) else { return now }
        // Added as words of their own: "no" typed on into "nothing" is new.
        let rest = now.dropFirst(sent.count)
        guard rest.first?.isWhitespace ?? true else { return now }
        return rest.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// A message went: the words and the pictures it carried go, and nothing
    /// else does. A picture that did not reach the Mac stays with its
    /// *Not sent*.
    func sent(_ key: String, text: String, paths: [String]) {
        guard var draft = drafts[key] else { return }
        // Written at once: a kill inside the pause would bring back words
        // already queued, and they could be sent twice.
        defer { flushNow() }
        draft.text = Self.remaining(now: draft.text, sent: text)
        draft.pictures.removeAll { $0.arrived && paths.contains($0.path) }
        draft.reason = ""
        guard draft.holdsAnything else { return clear(key) }
        draft.edited = now()
        drafts[key] = draft
        save()
    }

    /// Sent: the page starts again, its next pictures in a new folder.
    func clear(_ key: String) {
        guard drafts[key] != nil else { return }
        drafts[key] = nil
        save()
    }

    /// Whether `flushNow` writes anything: a pairing is open.
    var canWrite: Bool { !pairing.isEmpty }

    /// A refused press's words, back once: every later reading of the same
    /// receipt adds nothing.
    func restoreOnce(_ receipt: String, text: String, reason: String, to key: String) {
        guard !restored.contains(receipt) else { return }
        restored = Array((restored + [receipt]).suffix(Self.restoredCap))
        restore(text: text, paths: [], reason: reason, to: key)
        flushNow()
    }

    /// Words and pictures coming back from a message that did not go: what is
    /// already in the field stays, and the returned words follow on a new line.
    func restore(text: String, paths: [String], reason: String, to key: String) {
        change(key) { draft in
            if !text.isEmpty {
                draft.text = draft.text.isEmpty ? text : draft.text + "\n" + text
            }
            draft.pictures += paths.map { Picture(path: $0, name: ($0 as NSString).lastPathComponent) }
            draft.reason = reason
        }
    }

    func dismissReason(_ key: String) {
        guard drafts[key]?.reason.isEmpty == false else { return }
        change(key) { $0.reason = "" }
    }

    /// The words and pictures of a page that has moved go with it, after
    /// what already stands on the new one. Once: the old page keeps nothing.
    func move(from old: String, to new: String) {
        guard old != new, let held = drafts[old] else { return }
        drafts[old] = nil
        guard held.holdsAnything else { return save() }
        if var there = drafts[new], there.holdsAnything {
            if !held.text.isEmpty {
                there.text = there.text.isEmpty ? held.text : there.text + "\n" + held.text
            }
            there.pictures += held.pictures
            there.edited = max(there.edited, held.edited)
            drafts[new] = there
        } else {
            drafts[new] = held
        }
        flushNow()
    }

    /// A page the Mac no longer lists loses its draft. Only a fresh picture
    /// may say so, so the caller passes `fresh`.
    func prune(keeping keys: Set<String>, fresh: Bool) {
        guard fresh else { return }
        let gone = drafts.keys.filter {
            // An agent's words age out on their own (`maxAge`): the leads'
            // tab list, which prunes, never names an agent.
            !Self.ownPages.contains($0) && $0 != Self.leadKey("") && !$0.hasPrefix("agent:")
                && !$0.hasPrefix("own:") && $0 != Self.newTerminalKey
                && !keys.contains($0)
        }
        guard !gone.isEmpty else { return }
        for key in gone { drafts[key] = nil }
        save()
    }

    /// Answers typed for a question nobody asks any more move into their
    /// agent's chat field, after what stands there. The sessions they moved
    /// for, so the sheet can say so.
    func gatherOwnWords(keeping keys: Set<String>) -> Set<String> {
        let gone = drafts.keys.filter { $0.hasPrefix("own:") && !keys.contains($0) }.sorted()
        guard !gone.isEmpty else { return [] }
        var moved: Set<String> = []
        for key in gone {
            let words = text(key)
            drafts[key] = nil
            let session = String(key.dropFirst("own:".count).prefix { $0 != "|" })
            guard !session.isEmpty,
                  !words.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { continue }
            let chat = Self.agentKey(session)
            restore(text: words, paths: [], reason: draft(chat).reason, to: chat)
            moved.insert(session)
        }
        flushNow()
        return moved
    }

    private func change(_ key: String, _ edit: (inout Draft) -> Void) {
        var draft = drafts[key] ?? Draft()
        edit(&draft)
        draft.edited = now()
        drafts[key] = draft
        save()
    }

    private func save() {
        pending?.cancel()
        pending = Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: Self.debounce)
            if !Task.isCancelled { self?.flushNow() }
        }
    }

    /// Before the lock, which takes the screen with it.
    func flushNow() {
        pending?.cancel()
        pending = nil
        guard !pairing.isEmpty else { return }
        var file = File()
        file.pairing = pairing
        file.restored = restored
        for (key, draft) in drafts where draft.holdsAnything && now() - draft.edited < Self.maxAge {
            var held = FileDraft()
            held.text = draft.text
            held.stagingId = draft.stagingId
            held.pictures = draft.pictures.filter(\.arrived).map {
                FilePicture(path: $0.path, name: $0.name)
            }
            held.saved = draft.edited
            held.reason = draft.reason
            file.drafts[key] = held
        }
        guard !file.drafts.isEmpty || !file.restored.isEmpty else {
            try? FileManager.default.removeItem(at: url)
            return
        }
        try? FileManager.default.createDirectory(at: url.deletingLastPathComponent(),
                                                 withIntermediateDirectories: true)
        if let data = try? JSONEncoder().encode(file) {
            try? data.write(to: url, options: [.atomic, .completeFileProtection])
            // Unsent words stay on this phone, out of its backups. An atomic
            // write makes a new file, so this is said each time.
            var kept = url
            var values = URLResourceValues()
            values.isExcludedFromBackup = true
            try? kept.setResourceValues(values)
        }
    }
}
