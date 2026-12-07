import Foundation

/// The Flags window's three calls (`docs/feature-flags.md`). Writes go
/// through `post`, which sends `X-Bob-Token`; the read is the ungated
/// loopback `GET /api/flags`. The refusal's words are the daemon's.
extension DaemonClient {
    /// The words and the flag as stored when a write was refused.
    struct FlagWriteReply {
        var ok = false
        var detail = ""
        var current: FeatureFlag?
    }

    /// Create (`expectedRevision == nil`) or update one flag. Every value is
    /// a string, as `post` carries; the daemon splits the lists.
    func flagSave(_ draft: FlagDraft, expectedRevision: Int?) async -> FlagWriteReply {
        var body: [String: String] = [
            "action": "flag_save",
            "key": draft.key,
            "description": draft.description,
            "location": draft.location,
            "enabled": draft.enabled ? "true" : "false",
            "projects": draft.everyProject ? "" : draft.projects.sorted().joined(separator: "\n"),
            "from_version": draft.fromVersion,
            "from_commit": draft.fromCommit,
            "audiences": draft.audienceList.joined(separator: ","),
        ]
        if let expectedRevision { body["expected_revision"] = String(expectedRevision) }
        return Self.flagReply(await post(body))
    }

    /// Delete one flag, guarded by the revision the window last drew.
    func flagDelete(key: String, expectedRevision: Int) async -> FlagWriteReply {
        Self.flagReply(await post([
            "action": "flag_delete",
            "key": key,
            "expected_revision": String(expectedRevision),
        ]))
    }

    /// Every project with each flag's answer and reason; nil when the daemon
    /// did not answer.
    func flagReport() async -> FlagReport? {
        var req = request("/api/flags")
        req.timeoutInterval = 10
        guard let (data, response) = try? await URLSession.shared.data(for: req),
              (response as? HTTPURLResponse)?.statusCode == 200 else { return nil }
        return try? JSONDecoder().decode(FlagReport.self, from: data)
    }

    nonisolated static func flagReply(_ result: ActionResult) -> FlagWriteReply {
        var current: FeatureFlag?
        if let raw = result.current,
           JSONSerialization.isValidJSONObject(raw),
           let data = try? JSONSerialization.data(withJSONObject: raw) {
            current = try? JSONDecoder().decode(FeatureFlag.self, from: data)
        }
        return FlagWriteReply(ok: result.ok, detail: result.detail, current: current)
    }
}
