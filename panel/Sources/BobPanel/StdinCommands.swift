import AppKit
import SwiftUI

// The commands the menu bar sends this process over stdin, and the EOF that
// ends it. Split out of `main.swift` on 20 Sep 2026.
extension AppDelegate {
    // MARK: - stdin

    /// JSONSerialization boxes numbers as `NSNumber`. `as? Double` then fails
    /// for an integer-valued percent (`26`) and the Grok chip never appears.
    func jsonDouble(_ value: Any?) -> Double? {
        if let number = value as? NSNumber { return number.doubleValue }
        return value as? Double
    }

    /// Read commands off stdin on a background queue. The menu-bar app owns this
    /// process's lifetime, so end-of-file means it has gone and we should too.
    nonisolated func readCommands(quitOnEOF: Bool) {
        DispatchQueue.global(qos: .utility).async { [weak self] in
            while let line = readLine(strippingNewline: true) {
                // This queue never drains a pool of its own, and a voice
                // clip's line must not outlive its turn of the loop.
                let parsed: [String: Any]? = autoreleasepool {
                    line.data(using: .utf8).flatMap {
                        try? JSONSerialization.jsonObject(with: $0)
                            as? [String: Any]
                    }
                }
                guard let obj = parsed,
                      let action = obj["action"] as? String else { continue }
                // A paired device's voice clip: heard out of sight, and it
                // shows nothing and moves no window.
                if action == "clip_words" || action == "clip_drop" {
                    ClipDesk.receive(action: action, obj)
                    continue
                }
                DispatchQueue.main.async {
                  MainActor.assumeIsolated {
                    guard let self else { return }
                    switch action {
                    case "show":
                        self.setAnchor(obj)
                        PanelUsage.shared.stampShown(obj["focus"] == nil ? .toggle : .banner)
                        self.show(x: obj["x"] as? Double, y: obj["y"] as? Double)
                        self.requestFocus(obj)
                    case "hide":
                        PanelUsage.shared.stampHidden(.toggle, ifUnset: true)
                        self.hide()
                    case "toggle":
                        self.setAnchor(obj)
                        // A window that exists but cannot be seen —
                        // miniaturised, covered, behind another app, hidden
                        // with ⌘H, on another Space before the move-to-active
                        // behavior pulls it over — must answer a strip click
                        // by coming to the front, not by hiding. Only a window
                        // already in front of an active Dark Army is put away
                        // (`DockToggle.stripVerdict`).
                        let seen = self.panel.isVisible
                            && self.panel.occlusionState.contains(.visible)
                        let verdict = DockToggle.stripVerdict(
                            seen: seen, active: NSApp.isActive,
                            hidden: NSApp.isHidden)
                        // A toggle that names a session is not a toggle: it came
                        // from a tap that means "show me this one", and hiding
                        // the panel is never that answer.
                        if verdict == .hide, obj["focus"] == nil {
                            PanelUsage.shared.stampHidden(.toggle)
                            self.hide()
                        } else {
                            PanelUsage.shared.stampShown(obj["focus"] == nil ? .toggle : .banner)
                            self.show(x: obj["x"] as? Double, y: obj["y"] as? Double)
                            self.requestFocus(obj)
                        }
                    case "strip_menu":
                        // The strip's right click, and the next one.
                        self.setAnchor(obj)
                        self.toggleStripMenu()
                    case "undo_press":
                        // Undo on the notification of an answer held here.
                        if let id = obj["id"] as? String { self.stripMenu?.undo(id: id) }
                    case "context":
                        // Facts only the menu bar has: build staleness, and the
                        // Grok window, which it fetches from another account.
                        var ctx = self.client.context
                        if let build = obj["build"] as? String { ctx.build = build }
                        if let stale = obj["build_stale"] as? Bool { ctx.buildStale = stale }
                        if let can = obj["can_rebuild"] as? Bool { ctx.canRebuild = can }
                        if let label = obj["rebuild_label"] as? String, !label.isEmpty {
                            ctx.rebuildLabel = label
                        }
                        if let outcome = obj["rebuild_outcome"] as? String {
                            ctx.rebuildOutcome = outcome
                        }
                        if let err = obj["rebuild_error"] as? String {
                            ctx.rebuildError = err
                        }
                        ctx.rebuildStartedAt = self.jsonDouble(obj["rebuild_started_at"])
                        // The desk token: a present, non-empty value replaces;
                        // absent (an older app) or empty keeps what is held,
                        // so a push never blanks the panel's writes.
                        if let tok = obj["desk_token"] as? String, !tok.isEmpty {
                            ctx.deskToken = tok
                        }
                        // Absent (an older app) is not blocked.
                        ctx.apiBlocked = obj["api_blocked"] as? String ?? ""
                        ctx.olderApp = obj["desk_token"] == nil
                        ctx.grokPercent = self.jsonDouble(obj["grok_percent"])
                        // Each Claude account's email, string values only;
                        // absent (an older app) is none.
                        var emails: [String: String] = [:]
                        if let raw = obj["account_emails"] as? [String: Any] {
                            for (key, value) in raw {
                                if let email = value as? String, !email.isEmpty {
                                    emails[key] = email
                                }
                            }
                        }
                        ctx.accountEmails = emails
                        ctx.grokResetsAt = self.jsonDouble(obj["grok_resets_at"])
                        if let raw = obj["settings"] as? [String: Any] {
                            // Qualified: SwiftUI has its own `Settings`, a Scene.
                            ctx.settings = DaemonClient.Settings(raw, base: ctx.settings)
                        }
                        // The status item's frame, for the talk pill and bubble:
                        // four finite numbers, else the last one is kept.
                        if let anchor = TalkRules.anchor(from: obj["status_anchor"]) {
                            ctx.statusAnchor = anchor
                        }
                        self.client.context = ctx
                        TalkController.shared.apply(settings: ctx.settings,
                                                    anchor: ctx.statusAnchor)
                        DictationFocus.logGate(
                            whisper: ctx.settings.macwhisperInstalled,
                            trusted: ctx.settings.accessibilityTrusted,
                            label: ctx.settings.dictationShortcutLabel)
                        self.applyScale(ctx.settings.panelScale)
                        // The Dock badge rides the context push too, so a
                        // freshly spawned panel shows the number at once.
                        if let count = DockBadge.count(from: obj["dock_badge"]) {
                            if DockBadge.apply(count) { self.client.readOnce() }
                        }
                    case "badge":
                        // How many agents need you, the strip's own figure,
                        // pushed whenever it changes — window shown or not.
                        if let count = DockBadge.count(from: obj["count"]) {
                            if DockBadge.apply(count) { self.client.readOnce() }
                        }
                    case "quit":
                        PanelExit.requested("quit on stdin")
                    default:
                        break
                    }
                  }
                }
            }
            // End of stdin means the menu-bar app that launched us has gone, so
            // we should follow it. Only when something was actually on the other
            // end, though: run by hand, stdin is often a tty or /dev/null, and
            // /dev/null is EOF immediately — quitting on that would make the
            // panel impossible to look at on its own. `quitOnEOF` is that test
            // (`stdinIsDriven()`, plus --hidden for a driven instance whose pipe
            // we somehow cannot recognise).
            if quitOnEOF {
                DispatchQueue.main.async {
                    MainActor.assumeIsolated { PanelExit.requested("stdin EOF") }
                }
            }
        }
    }
}
