import SwiftUI

/// Where the board is kept (`host/dark_army_daemon/offsite.py`,
/// `docs/backups.md`, *The off-machine copy*): `local` (this Mac only) or
/// `remote` (a Postgres database is the source of truth and the board on
/// this Mac its working copy). `GET /api/board-source`'s answer; every key
/// is optional, so an older daemon (404) reads as unavailable.
struct BoardSourceStatus: Decodable, Equatable {
    var source = "local"
    var configured = false
    var lastOk: Double?
    var lastError = ""
    var snapshotDay = ""

    enum CodingKeys: String, CodingKey {
        case source, configured
        case lastOk = "last_ok"
        case lastError = "last_error"
        case snapshotDay = "snapshot_day"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        source = (try? c.decodeIfPresent(String.self, forKey: .source)) ?? nil ?? "local"
        configured = (try? c.decodeIfPresent(Bool.self, forKey: .configured)) ?? nil ?? false
        lastOk = (try? c.decodeIfPresent(Double.self, forKey: .lastOk)) ?? nil
        lastError = (try? c.decodeIfPresent(String.self, forKey: .lastError)) ?? nil ?? ""
        snapshotDay = (try? c.decodeIfPresent(String.self, forKey: .snapshotDay)) ?? nil ?? ""
    }

    var isRemote: Bool { source == "remote" }

    /// The one line under the choice.
    func line(now: Date = Date()) -> String {
        guard isRemote else { return "Kept on this Mac only (with daily copies on this Mac)." }
        if !lastError.isEmpty { return "Remote: the last copy failed — \(lastError)" }
        guard let lastOk else { return "Remote: the first copy is being sent." }
        let minutes = max(0, Int(now.timeIntervalSince1970 - lastOk) / 60)
        let ago = minutes < 1 ? "just now"
            : minutes < 120 ? "\(minutes) min ago" : "\(minutes / 60) h ago"
        return "Remote: copied once a day, at night or when the Mac next starts; last \(ago)."
    }
}

/// `POST /api/action {"action":"board_source_set"}`'s answer.
struct BoardSourceResult: Decodable {
    var ok = false
    var detail = ""
}

extension DaemonClient {
    /// The readout; nil when the daemon is older or did not answer.
    func boardSource() async -> BoardSourceStatus? {
        var req = request("/api/board-source")
        req.timeoutInterval = 15
        guard let (data, response) = try? await URLSession.shared.data(for: req) else {
            return nil
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        noteAuthRefused(code)
        guard code == 200 else { return nil }
        return try? JSONDecoder().decode(BoardSourceStatus.self, from: data)
    }

    /// The choice. The daemon connects to a typed database before saving,
    /// so this can take a few seconds.
    func setBoardSource(_ source: String, databaseURL: String) async -> BoardSourceResult {
        var req = request("/api/action")
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: [
            "action": "board_source_set", "source": source,
            "database_url": databaseURL])
        req.timeoutInterval = 60
        guard let (data, response) = try? await URLSession.shared.data(for: req) else {
            return BoardSourceResult(ok: false, detail: "The daemon did not answer.")
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        noteAuthRefused(code)
        guard code == 200 || code == 409,
              let result = try? JSONDecoder().decode(BoardSourceResult.self, from: data)
        else {
            return BoardSourceResult(ok: false, detail: "This Dark Army cannot change that yet.")
        }
        return result
    }
}

/// The Local / Remote choice, drawn on the first-run checklist and in
/// Settings. Remote asks for the database's connection string unless one is
/// already stored; the string goes to the daemon once and is never shown
/// back.
struct BoardSourceChooser: View {
    @ObservedObject var client: DaemonClient
    var centred = false
    /// Settings draws it in the new look; the first-run checklist as before.
    var look = false

    @State private var status: BoardSourceStatus?
    @State private var wanted = "local"
    @State private var typedURL = ""
    @State private var busy = false
    @State private var message = ""

    private var font: Theme.Role { centred ? Theme.Text.body : Theme.Text.meta }
    private func ink(_ old: Color, _ new: LookColor) -> Color {
        look ? new.color(.dark, moreContrast: false) : old
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Where should your board and plans be kept?")
                .font(look ? LookType.body.font(.semibold) : font.prose(.semibold))
                .foregroundStyle(ink(Theme.phosphorBright, Look.text))
            Picker("Board source", selection: $wanted) {
                Text("Local — this Mac").tag("local")
                Text("Remote — a Postgres database").tag("remote")
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .clickable()
            .disabled(busy || status == nil)
            if wanted == "remote", !(status?.configured ?? false) || !typedURL.isEmpty {
                SecureField("postgresql://user:password@host/database", text: $typedURL)
                    .textFieldStyle(.roundedBorder)
                    .font(font.mono())
            }
            HStack(spacing: 8) {
                if let status {
                    Text(status.line())
                        .font(look ? LookType.detail.font() : .caption2)
                        .foregroundStyle(ink(Theme.muted, Look.muted))
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
                if status != nil, wanted != status?.source || !typedURL.isEmpty {
                    Button(busy ? "Checking…" : "Use \(wanted == "remote" ? "Remote" : "Local")") {
                        apply()
                    }
                    .font(.caption)
                    .disabled(busy)
                    .clickable()
                }
            }
            if !message.isEmpty {
                Text(message)
                    .font(look ? LookType.detail.font() : .caption2)
                    .foregroundStyle(ink(Theme.amber, Look.warning))
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .task { await refresh() }
    }

    private func refresh() async {
        if let fresh = await client.boardSource() {
            status = fresh
            if !busy { wanted = fresh.source }
        }
    }

    private func apply() {
        busy = true
        message = ""
        let source = wanted
        let url = typedURL
        Task { @MainActor in
            let result = await client.setBoardSource(source, databaseURL: url)
            busy = false
            message = result.ok ? "" : result.detail
            if result.ok { typedURL = "" }
            await refresh()
        }
    }
}
