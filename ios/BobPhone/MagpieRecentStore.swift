import Foundation

/// The phone's own copy of Magpie's Recent, so a link sent is still listed
/// after iOS closed the app, or the Mac's answer no longer names it.
///
/// `HeldPictureStore`'s discipline: Application Support, read once behind
/// the Face ID gate, stamped with the pairing it came from, dropped by
/// `adopt` of another pairing and by `forget`. At most twenty short rows, so
/// each change is written at once; `flush()` before the lock retries a write
/// that failed.
@MainActor
final class MagpieRecentStore {
    struct Record: Codable {
        var pairingToken: String = ""
        var rows: [MagpieRecentRow] = []
    }

    static let fileName = "magpie-recent.json"

    private let directory: URL?
    private var record = Record()
    /// Nothing is written before the file was read: an early answer would
    /// otherwise overwrite it with less.
    private var loaded = false
    private var dirty = false
    private var adopted = ""

    init(directory: URL? = nil) {
        self.directory = directory ?? (try? FileManager.default.url(
            for: .applicationSupportDirectory, in: .userDomainMask,
            appropriateFor: nil, create: true))
    }

    private var url: URL? { directory?.appendingPathComponent(Self.fileName) }

    /// Read behind the Face ID gate, never before it.
    func load() {
        guard !loaded, let url else { return }
        do {
            let data = try Data(contentsOf: url)
            loaded = true
            // A damaged file reads empty.
            record = (try? JSONDecoder().decode(Record.self, from: data)) ?? Record()
            adopt(adopted)
        } catch let error as CocoaError where error.code == .fileReadNoSuchFile {
            loaded = true
        } catch {
            // Protected data not readable yet: the next unlock tries again.
        }
    }

    func rows(for token: String) -> [MagpieRecentRow] {
        !token.isEmpty && record.pairingToken == token ? record.rows : []
    }

    /// Whether the saved rows changed.
    @discardableResult
    func save(_ rows: [MagpieRecentRow], token: String) -> Bool {
        guard loaded, !token.isEmpty else { return false }
        if record.pairingToken == token, record.rows == rows { return false }
        if rows.isEmpty, record.rows.isEmpty { return false }
        record = Record(pairingToken: token, rows: rows)
        dirty = true
        flush()
        return true
    }

    /// One row goes, on the person's own Try again or Discard. `keepingMac`
    /// leaves a row the Mac has listed: that one is its history.
    func drop(_ id: String, keepingMac: Bool = false) {
        guard loaded else { return }
        record.rows.removeAll { $0.id == id && !(keepingMac && $0.fromMac) }
        dirty = true
        flush()
    }

    func flush() {
        guard dirty, let url, let data = try? JSONEncoder().encode(record) else { return }
        do {
            try data.write(to: url, options: [.atomic, .completeFileProtection])
            dirty = false
        } catch {
            // Kept in memory; the next flush tries again.
        }
    }

    /// A pairing became the current one: another Mac's rows go, file and all.
    func adopt(_ token: String) {
        guard !token.isEmpty else { return }
        adopted = token
        if loaded, !record.pairingToken.isEmpty, record.pairingToken != token {
            forget()
            adopted = token
        }
    }

    func forget() {
        record = Record()
        dirty = false
        adopted = ""
        loaded = true
        if let url { try? FileManager.default.removeItem(at: url) }
    }
}
