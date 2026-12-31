import Foundation

extension DaemonClient {
    /// The Checks section: every enrolled project's manual checks, open
    /// first then newest first, narrowed by a search and a status word.
    /// `knowledgeReport(root:)`'s shape: the token rides `request(_:)`, a
    /// 403 is noted, anything else is `nil`.
    func manualChecks(root: String = "", query: String = "",
                      status: String = "") async -> ManualChecksReport? {
        var parts: [String] = []
        for (key, value) in [("root", root), ("q", query), ("status", status)]
        where !value.isEmpty {
            guard let encoded = value.addingPercentEncoding(
                withAllowedCharacters: Self.knowledgeRootUnreserved)
            else { return nil }
            parts.append("\(key)=\(encoded)")
        }
        let path = "/api/manual-checks"
            + (parts.isEmpty ? "" : "?" + parts.joined(separator: "&"))
        var req = request(path)
        req.timeoutInterval = 15
        guard let (data, response) = try? await URLSession.shared.data(for: req) else {
            return nil
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        noteAuthRefused(code)
        guard code == 200 else { return nil }
        return try? JSONDecoder().decode(ManualChecksReport.self, from: data)
    }

    /// The Flow view's answer for these project names (none is all), or nil
    /// where it could not be read (`CardFlow.swift`).
    func cardFlow(projects: [String]) async -> CardFlow.Answer? {
        let names = projects.compactMap {
            $0.addingPercentEncoding(withAllowedCharacters: Self.knowledgeRootUnreserved)
        }
        var req = request("/api/flow"
            + (names.isEmpty ? "" : "?projects=" + names.joined(separator: ",")))
        req.timeoutInterval = 15
        guard let (data, response) = try? await URLSession.shared.data(for: req) else {
            return nil
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        noteAuthRefused(code)
        guard code == 200 else { return nil }
        return try? JSONDecoder().decode(CardFlow.Answer.self, from: data)
    }

    /// One check file's text. The daemon re-checks the place and the shape;
    /// outside an enrolled project's folder the answer is `available: false`
    /// with the reason in words.
    func manualCheckText(path: String) async -> ManualCheckDocument? {
        guard !path.isEmpty,
              let encoded = path.addingPercentEncoding(
                withAllowedCharacters: Self.knowledgeRootUnreserved)
        else { return nil }
        var req = request("/api/manual-checks?path=\(encoded)")
        req.timeoutInterval = 15
        guard let (data, response) = try? await URLSession.shared.data(for: req) else {
            return nil
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        noteAuthRefused(code)
        guard code == 200 else { return nil }
        return try? JSONDecoder().decode(ManualCheckDocument.self, from: data)
    }

    /// One frame of a Dark Army-owned terminal's screen: the rows dirtied since
    /// `since`, on loopback, with the pane's own size — this read is what
    /// sizes the pty, and the panel is the one owner of that size. Nil on
    /// any transport or decode failure; a 5s timeout so a hung daemon never
    /// wedges the pane's poll.
    func terminalFrame(session: String, since: Int, cols: Int, rows: Int,
                       sinceBytes: Int = 0) async -> TerminalFrame? {
        guard !session.isEmpty,
              let encoded = session.addingPercentEncoding(
                withAllowedCharacters: .alphanumerics) else { return nil }
        var req = request("/api/terminal?session=\(encoded)&since=\(since)&cols=\(cols)&rows=\(rows)&since_bytes=\(sinceBytes)")
        req.timeoutInterval = 5
        guard let (data, response) = try? await URLSession.shared.data(for: req),
              (response as? HTTPURLResponse)?.statusCode == 200,
              let frame = try? JSONDecoder().decode(TerminalFrame.self, from: data)
        else { return nil }
        return frame
    }

    /// Type one line into a Dark Army-owned terminal. `X-Bob-Token` on the
    /// request, set by `request()` — never a bearer header, which the daemon
    /// ignores and answers with a silent 403. The refusal is the daemon's
    /// own sentence.
    func terminalInput(session: String, text: String) async -> ActionResult {
        var req = request("/api/action")
        req.httpMethod = "POST"
        req.timeoutInterval = 10
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let body: [String: String] = ["action": "terminal_input",
                                      "session_id": session, "text": text]
        req.httpBody = try? JSONSerialization.data(withJSONObject: body)
        guard let (data, response) = try? await URLSession.shared.data(for: req),
              let http = response as? HTTPURLResponse
        else { return ActionResult(ok: false, detail: "Dark Army did not answer.") }
        let parsed = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        let detail = parsed?["detail"] as? String ?? ""
        if http.statusCode == 200 { return ActionResult(ok: true, detail: detail) }
        return ActionResult(ok: false, detail: detail.isEmpty
                            ? "Dark Army refused it (HTTP \(http.statusCode))." : detail)
    }

    /// Raw keystrokes from the native terminal view. No extra Enter.
    func terminalBytes(session: String, data: Data) async -> ActionResult {
        var req = request("/api/action")
        req.httpMethod = "POST"
        req.timeoutInterval = 10
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let body: [String: String] = ["action": "terminal_input",
                                      "session_id": session,
                                      "bytes": data.base64EncodedString()]
        req.httpBody = try? JSONSerialization.data(withJSONObject: body)
        guard let (resp, response) = try? await URLSession.shared.data(for: req),
              let http = response as? HTTPURLResponse
        else { return ActionResult(ok: false, detail: "Dark Army did not answer.") }
        let parsed = (try? JSONSerialization.jsonObject(with: resp)) as? [String: Any]
        let detail = parsed?["detail"] as? String ?? ""
        if http.statusCode == 200 { return ActionResult(ok: true, detail: detail) }
        return ActionResult(ok: false, detail: detail.isEmpty
                            ? "Dark Army refused it (HTTP \(http.statusCode))." : detail)
    }

    /// The dashboard's last hour of machine readings
    /// (`GET /api/vitals-history`, an ungated loopback read). Nil on any
    /// transport failure, a non-200 — an older daemon answers 404 — or a
    /// body that will not decode; the caller keeps what it holds. A 5s
    /// timeout so a hung daemon never wedges the dashboard's poll.
    func vitalsHistory() async -> VitalsHistory? {
        var req = request("/api/vitals-history")
        req.timeoutInterval = 5
        guard let (data, response) = try? await URLSession.shared.data(for: req) else {
            return nil
        }
        guard (response as? HTTPURLResponse)?.statusCode == 200 else { return nil }
        return try? JSONDecoder().decode(VitalsHistory.self, from: data)
    }

    /// What is using this Mac, process by process (`GET /api/processes`,
    /// an ungated loopback read, `process_census.py`). Nil on any transport
    /// failure, a non-200 — an older daemon answers 404 — or a body that
    /// will not decode; the caller keeps what it holds. A first reading
    /// waits a second on the daemon for its delta, hence 8s.
    func processCensus() async -> ProcessCensus? {
        var req = request("/api/processes")
        req.timeoutInterval = 8
        guard let (data, response) = try? await URLSession.shared.data(for: req) else {
            return nil
        }
        guard (response as? HTTPURLResponse)?.statusCode == 200 else { return nil }
        return try? JSONDecoder().decode(ProcessCensus.self, from: data)
    }

    /// Poll the account's limit windows. Separate from the SSE stream because
    /// `/api/events` fires on *structural* change and a session quietly burning
    /// budget makes none — the same reason the menu bar polls rather than waits.
    func refreshUsage() async {
        guard let (data, _) = try? await URLSession.shared.data(for: request("/api/usage")),
              let report = try? JSONDecoder().decode(UsageReport.self, from: data)
        else { return }
        usage = report.bars
    }

    /// Fetch the history report for a range.
    ///
    /// Deliberately **not** part of the SSE refresh loop and not prefetched: this
    /// is a full scan of `history.db` and takes seconds, not milliseconds, so it
    /// runs when someone actually asks for the History tab and holds its result
    /// until they ask for a different range. Re-entry is guarded — the range
    /// buttons are easy to drum on, and each press is a multi-second query.
    func loadHistory(range: String, root: String = "") async {
        // Superseded, not serialised. The old guard was `if case .loading
        // { return }`, which read "one at a time" but meant "the second range
        // you pick is ignored": `.task(id:)` cancels the in-flight fetch and
        // starts a new one, the new one bailed here, and then the cancelled
        // request's continuation wrote *its* result — 30-day figures under the
        // 90d button, or a `.failed` for a range nobody asked for, stuck until
        // a third range was picked. A repeat of the range already in flight is
        // still nothing to do.
        //
        // What it may **not** be keyed on is `historyRange` / `historyRoot`,
        // and that is the second bug this guard has had. Both are `@Published`
        // and both are written by the controls — the project picker binds
        // `$historyRoot` directly — so by the time `.task(id:)` re-fires and
        // calls in, the state already says what was just picked. The guard
        // then read "this exact fetch is in flight", found `.loading` from the
        // *previous* project, and returned; `.task(id:)` had already cancelled
        // that request and `publish` drops a late answer to a question nobody
        // is asking, so `historyLoad` stayed `.loading` for the life of the
        // panel and every later pick re-entered the same early return. The
        // report takes seconds, so picking a project during the first load was
        // the ordinary path into it.
        //
        // So the key is the request actually in flight, which no control can
        // write.
        let key = "\(range)\u{1}\(root)"
        if historyFetching == key { return }
        historyFetching = key
        defer { if historyFetching == key { historyFetching = nil } }
        historyRange = range
        historyRoot = root
        // A report already read for this range and project shows at once;
        // the read below replaces it when it lands, and a failure keeps it.
        // Held reports age out (`HistoryHold`): ten minutes, and a `today`
        // never into another local day.
        historyHeld.removeAll {
            let own = $0.key.split(separator: "\u{1}", omittingEmptySubsequences: false)
            return !HistoryHold.usable(range: own.first.map(String.init) ?? "",
                                       heldAt: $0.at)
        }
        let held = historyHeld.last { $0.key == key }?.report
        historyRefreshFailed = false
        historyRefreshReason = ""
        if let held {
            historyStamp &+= 1
            historyLoad = .loaded(held)
            historyRefreshing = true
            // Stale until the read below lands.
            historyStale = true
            historyLoadedAt = historyHeld.last { $0.key == key }?.at
        } else {
            historyLoad = .loading
            historyStale = false
        }
        defer { if historyRange == range, historyRoot == root { historyRefreshing = false } }
        // The project rides the query. Percent-encoded because a path may
        // carry a space, and an unescaped one would make the whole query
        // unparseable rather than merely wrong.
        let escaped = root.addingPercentEncoding(
            withAllowedCharacters: .alphanumerics) ?? ""
        var req = request("/api/history?range=\(range)"
                          + (escaped.isEmpty ? "" : "&root=\(escaped)"))
        // The stream must never time out, so `request` sets no interval at all;
        // a report that is merely slow still has to be allowed to finish, but
        // not forever.
        req.timeoutInterval = 90
        // Every write below goes through this: by the time a 90-second request
        // returns, the range on screen may be someone else's. A late answer to
        // a question nobody is asking any more is dropped, never published.
        func publish(_ state: HistoryLoad) {
            guard historyRange == range, historyRoot == root else { return }
            // A failed refresh of a held report keeps the report on screen.
            if case .failed(let why) = state, held != nil {
                let flags = HistoryHold.flags(after: .failed)
                historyStale = flags.stale
                historyRefreshReason = why
                historyRefreshFailed = flags.failed
                return
            }
            historyStamp &+= 1
            historyLoad = state
        }
        guard let (data, response) = try? await URLSession.shared.data(for: req) else {
            // Leaving History cancels the ask: that is not a failure to show
            // or to count, and the next visit asks again.
            if Task.isCancelled {
                if historyRange == range, historyRoot == root {
                    if held == nil { historyLoad = .idle }
                    historyStale = HistoryHold.flags(after: .cancelled).stale
                }
                return
            }
            PanelUsage.shared.readFailed(.history, code: 0)
            publish(.failed(""))
            return
        }
        guard (response as? HTTPURLResponse)?.statusCode == 200 else {
            PanelUsage.shared.readFailed(.history, code: (response as? HTTPURLResponse)?.statusCode ?? 0)
            publish(.failed("History is unavailable (HTTP "
                            + "\((response as? HTTPURLResponse)?.statusCode ?? 0))."))
            return
        }
        guard let report = try? JSONDecoder().decode(HistoryReport.self, from: data) else {
            publish(.failed("History came back in a shape this panel could not read."))
            return
        }
        guard report.available else {
            publish(.empty)
            return
        }
        historyHeld.removeAll { $0.key == key }
        historyHeld.append((key: key, report: report, at: Date()))
        if historyHeld.count > Self.historyHeldLimit {
            historyHeld.removeFirst(historyHeld.count - Self.historyHeldLimit)
        }
        if historyRange == range, historyRoot == root {
            let flags = HistoryHold.flags(after: .landed)
            historyStale = flags.stale
            historyRefreshFailed = flags.failed
            historyLoadedAt = Date()
        }
        publish(.loaded(report))
    }

    /// How many reports `historyHeld` keeps.
    static let historyHeldLimit = 6
}

/// The insights read's states, as `HistoryLoad` is the report's.
enum InsightsLoad {
    case idle
    case loading
    case loaded(Insights.Report)
    case failed(String)
}

extension DaemonClient {
    /// Fetch History's insights for a range and project.
    ///
    /// `loadHistory`'s shape exactly: superseded, not serialised (a repeat of
    /// the request in flight is nothing to do; a different one replaces it),
    /// a held answer shows at once while it is read again, a late answer to a
    /// question nobody is asking is dropped, and a failure reports as the
    /// `history` read. Never on the SSE loop.
    func loadInsights(range: String, root: String = "") async {
        let key = "\(range)\u{1}\(root)"
        if insightsFetching == key { return }
        insightsFetching = key
        defer { if insightsFetching == key { insightsFetching = nil } }
        historyRange = range
        historyRoot = root
        insightsHeld.removeAll { !HistoryHold.usable(range: range, heldAt: $0.at) }
        let held = insightsHeld.last { $0.key == key }?.report
        insightsRefreshFailed = false
        insightsRefreshReason = ""
        if let held {
            insightsLoad = .loaded(held)
            insightsLoadedAt = insightsHeld.last { $0.key == key }?.at
            insightsRefreshing = true
        } else {
            insightsLoad = .loading
        }
        defer { if historyRange == range, historyRoot == root { insightsRefreshing = false } }
        let escaped = root.addingPercentEncoding(
            withAllowedCharacters: .alphanumerics) ?? ""
        var req = request("/api/history-insights?range=\(range)"
                          + (escaped.isEmpty ? "" : "&root=\(escaped)"))
        req.timeoutInterval = 90
        func publish(_ state: InsightsLoad) {
            guard historyRange == range, historyRoot == root else { return }
            // A failed refresh of a held answer keeps it on screen and says why.
            if case .failed(let why) = state, held != nil {
                insightsRefreshReason = why
                insightsRefreshFailed = true
                return
            }
            insightsLoad = state
        }
        guard let (data, response) = try? await URLSession.shared.data(for: req) else {
            // Leaving History cancels the ask: that is not a failure to show
            // or to count.
            if Task.isCancelled {
                if historyRange == range, historyRoot == root, held == nil { insightsLoad = .idle }
                return
            }
            PanelUsage.shared.readFailed(.history, code: 0)
            publish(.failed(""))
            return
        }
        guard (response as? HTTPURLResponse)?.statusCode == 200 else {
            PanelUsage.shared.readFailed(.history,
                                         code: (response as? HTTPURLResponse)?.statusCode ?? 0)
            publish(.failed("The insights are unavailable (HTTP "
                            + "\((response as? HTTPURLResponse)?.statusCode ?? 0))."))
            return
        }
        guard let report = try? JSONDecoder().decode(Insights.Report.self, from: data) else {
            publish(.failed("The insights came back in a shape this panel could not read."))
            return
        }
        guard report.available else {
            publish(.failed(report.reason.isEmpty
                            ? "The insights could not be read." : report.reason))
            return
        }
        insightsHeld.removeAll { $0.key == key }
        insightsHeld.append((key: key, report: report, at: Date()))
        if insightsHeld.count > Self.historyHeldLimit {
            insightsHeld.removeFirst(insightsHeld.count - Self.historyHeldLimit)
        }
        if historyRange == range, historyRoot == root { insightsLoadedAt = Date() }
        publish(.loaded(report))
    }

    /// Refresh and Try again: both halves are read again, also over an answer
    /// History still holds.
    func refreshHistory() async {
        let range = historyRange
        let root = historyRoot
        async let insights: Void = loadInsights(range: range, root: root)
        await loadHistory(range: range, root: root)
        await insights
    }
}

extension DaemonClient {
    // The Library (`LibraryView.swift`).
    /// The plans the daemon lists, newest first, no bodies; anything but a
    /// 200 is nil. The text of a plan is read from its file.
    func plansIndex() async -> PlanIndex? {
        var req = request("/api/plans")
        req.timeoutInterval = 15
        guard let (data, response) = try? await URLSession.shared.data(for: req) else {
            PanelUsage.shared.readFailed(.plans, code: 0)
            return nil
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        noteAuthRefused(code)
        guard code == 200 else {
            PanelUsage.shared.readFailed(.plans, code: code)
            return nil
        }
        return try? JSONDecoder().decode(PlanIndex.self, from: data)
    }
}

extension DaemonClient {
    // Settings ▸ Advanced ▸ Temporary folders (`ScratchSpace.swift`).
    /// The readout. `manualChecks`' shape: the token rides `request(_:)`, a
    /// 403 is noted and anything but a 200 is `nil` (an older daemon's 404
    /// included). A large walk takes time; 60 s.
    func scratchSpaceReport(fresh: Bool) async -> ScratchSpaceReport? {
        var req = request("/api/scratch-space" + (fresh ? "?fresh=1" : ""))
        req.timeoutInterval = 60
        guard let (data, response) = try? await URLSession.shared.data(for: req) else {
            return nil
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        noteAuthRefused(code)
        guard code == 200 else { return nil }
        return try? JSONDecoder().decode(ScratchSpaceReport.self, from: data)
    }

    /// The Free press. Decodes the body on a 200 and on a 409; a large delete
    /// takes time, so 300 s — on a client timeout the next measure tells the
    /// truth.
    func freeScratchSpace() async -> ScratchFreeResult {
        var req = request("/api/action")
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(
            withJSONObject: ["action": "scratch_free"])
        req.timeoutInterval = 300
        guard let (data, response) = try? await URLSession.shared.data(for: req) else {
            return ScratchFreeResult(ok: false, detail: "The daemon did not answer.")
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        noteAuthRefused(code)
        guard code == 200 || code == 409,
              let result = try? JSONDecoder().decode(ScratchFreeResult.self, from: data)
        else {
            return ScratchFreeResult(ok: false, detail: ActionResult.refusalText(detail: ""))
        }
        return result
    }
}

extension DaemonClient {
    // Autopilot ▸ Lessons for every pilot (`PilotLessonsEditor.swift`).
    /// The page and its kept versions. `scratchSpaceReport`'s shape: the desk
    /// token rides `request(_:)`, a 403 is noted, anything but a 200 is nil.
    func pilotLessons() async -> PilotLessonsReport? {
        var req = request("/api/pilot-lessons")
        req.timeoutInterval = 15
        guard let (data, response) = try? await URLSession.shared.data(for: req) else {
            return nil
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        noteAuthRefused(code)
        guard code == 200 else { return nil }
        return try? JSONDecoder().decode(PilotLessonsReport.self, from: data)
    }

    /// Save the whole text, based on the version the page last read.
    func savePilotLessons(text: String, basedOn: Int) async -> PilotLessonsResult {
        await postPilotLessons(["action": "pilot_lessons_save", "text": text,
                                "based_on": String(basedOn)])
    }

    /// Restore a kept version as a new one, based on the version last read.
    func restorePilotLessons(version: Int, basedOn: Int) async -> PilotLessonsResult {
        await postPilotLessons(["action": "pilot_lessons_restore",
                                "version": String(version),
                                "based_on": String(basedOn)])
    }

    private func postPilotLessons(_ body: [String: String]) async -> PilotLessonsResult {
        var req = request("/api/action")
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: body)
        req.timeoutInterval = 15
        guard let (data, response) = try? await URLSession.shared.data(for: req) else {
            return PilotLessonsResult(ok: false, detail: "The daemon did not answer.")
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        noteAuthRefused(code)
        guard code == 200 || code == 409,
              let result = try? JSONDecoder().decode(PilotLessonsResult.self, from: data)
        else {
            return PilotLessonsResult(
                ok: false, detail: ActionResult.refusalText(detail: ""))
        }
        return result
    }

    // Lead Agents' Settings proposals (`SettingProposalBar.swift`,
    // `SettingsInventoryPublisher.swift`). Two bookkeeping posts, each with
    // the desk token on `request(_:)`: neither carries a preference.
    private func postSettingsAsk(_ body: [String: Any]) async -> Bool {
        var req = request("/api/action")
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: body)
        req.timeoutInterval = 15
        guard let (_, response) = try? await URLSession.shared.data(for: req) else {
            return false
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        noteAuthRefused(code)
        return code == 200
    }

    /// The flattened Settings list, so Lead Agents can read it.
    func postSettingsInventory(entries: [SettingsLocator.Entry],
                               digest: String) async -> Bool {
        await postSettingsAsk(["action": "settings_inventory",
                               "entries": entries.map(\.json),
                               "digest": digest])
    }

    /// "This proposal was applied": the daemon drops it. Sent after the row's
    /// own toggle, never instead of it.
    func applySettingProposal(setting: String, proposalId: String) async -> Bool {
        await postSettingsAsk(["action": "setting_proposal_apply",
                               "setting": setting, "proposal_id": proposalId])
    }
}
