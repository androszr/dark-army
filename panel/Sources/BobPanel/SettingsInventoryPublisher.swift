import Combine
import CryptoKit
import Foundation

/// Publishes the flattened Settings list to the daemon, so Lead Agents can
/// read "every row's name, where it sits and whether it is on"
/// (`GET /api/settings-list`). A projection of `SettingsMenuModel.rows`
/// (`SettingsLocator.entries`), never a second inventory. It posts only when
/// the digest differs from the one the daemon echoes, at most once per
/// `minInterval`, and caps the list before sending.
@MainActor
final class SettingsInventoryPublisher {
    static let maxEntries = 400
    static let minInterval: TimeInterval = 2

    private let client: DaemonClient
    private let actions: SettingsActions
    private var sinks: [AnyCancellable] = []
    private var lastPostedDigest = ""
    private var lastPostAt = Date.distantPast
    private var pending: Task<Void, Never>?
    private var lookBooked = false

    init(client: DaemonClient, actions: SettingsActions) {
        self.client = client
        self.actions = actions
        // Every live update moves both, and walking the whole Settings list
        // for each cost more main-thread time than any other update handler
        // (26 Dec 2026): one look per `minInterval`, always after the last move.
        sinks.append(client.$context.sink { [weak self] _ in self?.lookSoon() })
        sinks.append(client.$snapshot.sink { [weak self] _ in self?.lookSoon() })
    }

    private func lookSoon() {
        guard !lookBooked else { return }
        lookBooked = true
        DispatchQueue.main.asyncAfter(deadline: .now() + Self.minInterval) { [weak self] in
            self?.lookBooked = false
            self?.consider()
        }
    }

    /// The digest of an entry list: SHA-256 over its canonical JSON, the
    /// algorithm `InboxFingerprint` uses.
    nonisolated static func digest(_ entries: [SettingsLocator.Entry]) -> String {
        let lines = entries.map {
            [$0.id, $0.title, $0.crumb, $0.section, $0.kind,
             $0.on.map { $0 ? "1" : "0" } ?? "-"].joined(separator: "\u{1f}")
        }.joined(separator: "\n")
        return SHA256.hash(data: Data(lines.utf8))
            .map { String(format: "%02x", $0) }.joined()
    }

    /// Whether to post: the digest differs from what the daemon echoed and
    /// from what was last posted.
    nonisolated static func shouldPost(digest: String, echoed: String, lastPosted: String) -> Bool {
        digest != echoed && digest != lastPosted
    }

    private func consider() {
        guard pending == nil else { return }
        var entries = SettingsLocator.entries(rows: actions.rows())
        if entries.count > Self.maxEntries {
            entries = Array(entries.prefix(Self.maxEntries))
        }
        let digest = Self.digest(entries)
        guard Self.shouldPost(
            digest: digest, echoed: client.snapshot.settingAsks.inventoryDigest,
            lastPosted: lastPostedDigest) else { return }
        let wait = max(0, Self.minInterval - Date().timeIntervalSince(lastPostAt))
        pending = Task { @MainActor [weak self] in
            if wait > 0 { try? await Task.sleep(for: .seconds(wait)) }
            guard let self else { return }
            self.pending = nil
            // Re-read: a second of churn may have moved the list again.
            var fresh = SettingsLocator.entries(rows: self.actions.rows())
            if fresh.count > Self.maxEntries {
                fresh = Array(fresh.prefix(Self.maxEntries))
            }
            let freshDigest = Self.digest(fresh)
            guard Self.shouldPost(
                digest: freshDigest,
                echoed: self.client.snapshot.settingAsks.inventoryDigest,
                lastPosted: self.lastPostedDigest) else { return }
            self.lastPostedDigest = freshDigest
            self.lastPostAt = Date()
            let ok = await self.client.postSettingsInventory(
                entries: fresh, digest: freshDigest)
            if !ok { self.lastPostedDigest = "" }
        }
    }
}
