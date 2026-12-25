import AppIntents
import Foundation
import SwiftUI

/// Siri, the Shortcuts app and the Action button: two App Shortcuts in the
/// app's own process. The decisions live in `VoiceAskRules.swift` (run under
/// `swiftc` in the host suite); this file only wires them to the phone.
/// Documented in `docs/phone-contract.md`, *Siri asks Dark Army*.
///
/// Compiled into the BobPhone target alone. Neither the widget nor the
/// notification extension carries it, so no intent can run where there is no
/// pairing.

/// Says how many agents need you and who is first, from the note the
/// Lock Screen card already reads. Works on a locked phone: it reads the
/// count, the working count, the top waiter's name and its kind of ask (its
/// card may add a second waiting name), and nothing the agent said.
struct WhatNeedsMeIntent: AppIntent {
    static var title: LocalizedStringResource = "What needs me"
    static var description = IntentDescription(
        "Hear how many agents need you and who is first in line.")
    static var openAppWhenRun: Bool { false }
    static var authenticationPolicy: IntentAuthenticationPolicy { .alwaysAllowed }

    init() {}

    @MainActor
    func perform() async throws -> some IntentResult & ProvidesDialog & ShowsSnippetView {
        let started = Date()
        var note = FleetSummary.load()
        var checkedIn = false
        let pairing = PairingStore()
        pairing.load()
        // An old note earns one short check-in before it is read out.
        if let held = note, Date().timeIntervalSince1970 - held.generatedAt
            > VoiceAskRules.freshSeconds, let record = pairing.record {
            checkedIn = true
            _ = await VoiceClient.make(pairing).backgroundRefresh(
                record: record, budget: VoiceAskRules.checkInSeconds)
            note = FleetSummary.load() ?? held
        } else if note == nil, let record = pairing.record {
            checkedIn = true
            _ = await VoiceClient.make(pairing).backgroundRefresh(
                record: record, budget: VoiceAskRules.checkInSeconds)
            note = FleetSummary.load()
        }
        let age = note.map { Date().timeIntervalSince1970 - $0.generatedAt } ?? 0
        let top = note?.top
        let words = top.map { NeedsYouAttributes.ContentState.askLine(
            kind: $0.kind, toolClass: $0.toolClass) } ?? ""
        let label = VoiceAskRules.labelAfter(
            dimAfter: note?.dimAfter ?? 600, checkedIn: checkedIn)
        let line = VoiceAskRules.needsLine(
            needsYou: note?.needsYou ?? 0, working: note?.working ?? 0,
            name: top?.name ?? "", askLine: words, age: age,
            dimAfter: label, hasNote: note != nil)
        let outcome: VoiceAskRules.Outcome = note == nil
            ? .noPicture : (age > label ? .stale : .answered)
        PhoneAnalytics.shared.voiceAsked(
            kind: "needs", outcome: outcome.rawValue,
            durationSeconds: Int(Date().timeIntervalSince(started)))
        // The process may suspend before the queue's own timer fires.
        PhoneAnalytics.shared.flushNow()
        return .result(dialog: IntentDialog(stringLiteral: line),
                       view: NeedsSnippet(waiting: NeedsSnippet.waiting(in: note), line: line))
    }
}

/// The small card under the spoken answer: up to two waiting faces with their
/// names, from the app's note: names only, never what an agent said or is on.
struct NeedsSnippet: View {
    let waiting: [FleetSummary.Face]
    let line: String

    /// The top waiter, then the next waiting face with another name.
    static func waiting(in note: FleetSummary?) -> [FleetSummary.Face] {
        guard let note, note.needsYou > 0 else { return [] }
        var out: [FleetSummary.Face] = []
        if let top = note.top, !top.name.isEmpty {
            out.append(FleetSummary.Face(slug: top.slug, name: top.name))
        }
        for face in note.faces where face.rule == "alert" && !face.name.isEmpty {
            if !out.contains(where: { $0.name == face.name }) { out.append(face) }
        }
        return Array(out.prefix(2))
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            ForEach(Array(waiting.enumerated()), id: \.offset) { _, one in
                HStack(spacing: 10) {
                    if let face = Cast.portrait(one.slug) {
                        Image(uiImage: face)
                            .resizable()
                            .scaledToFill()
                            .frame(width: 44, height: 44)
                            .clipShape(Circle())
                            .accessibilityHidden(true)
                    }
                    Text(one.name)
                        .font(.body.weight(.semibold))
                }
            }
            if waiting.isEmpty {
                Text(line).font(.body)
            }
            if #available(iOS 18.0, *) {
                Button("Open Needs you", intent: OpenURLIntent(FleetLinks.needsYouURL))
            }
        }
        .padding()
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// Sends a spoken question to the Chief, or to Lead Agents where his tab is
/// closed, and reads the start of the reply. The phone must be unlocked: it
/// writes to the Mac. A phone never starts either: if both are off, nothing
/// is sent.
struct AskMissionControlIntent: AppIntent {
    static var title: LocalizedStringResource = "Ask Dark Army"
    static var description = IntentDescription(
        "Ask the Chief, or Lead Agents, a question and hear the start of the reply.")
    static var openAppWhenRun: Bool { false }
    static var authenticationPolicy: IntentAuthenticationPolicy { .requiresAuthentication }

    @Parameter(title: "Question",
               requestValueDialog: IntentDialog("What should I ask?"))
    var question: String

    init() {}

    @MainActor
    func perform() async throws -> some IntentResult & ProvidesDialog {
        let started = Date()
        let pairing = PairingStore()
        pairing.load()
        let mayWrite = IntentWrite.mayWrite(
            protectedDataAvailable: IntentWrite.protectedDataAvailable())
        let (outcome, reply, chief) = await VoiceClient.make(pairing).voiceAsk(
            record: pairing.record, text: question, mayWrite: mayWrite)
        PhoneAnalytics.shared.voiceAsked(
            kind: "ask", outcome: outcome.rawValue,
            durationSeconds: Int(Date().timeIntervalSince(started)))
        PhoneAnalytics.shared.flushNow()
        return .result(dialog: IntentDialog(
            stringLiteral: VoiceAskRules.askLine(for: outcome, reply: reply, chief: chief)))
    }
}

/// The two phrases. Apple requires the application name in each; a phrase
/// cannot carry free speech, so "Ask Dark Army" is followed by Siri's own
/// question for the words.
struct DarkArmyShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(
            intent: WhatNeedsMeIntent(),
            phrases: [
                "What needs me in \(.applicationName)",
                "What needs me on \(.applicationName)",
            ],
            shortTitle: "What needs me",
            systemImageName: "exclamationmark.bubble")
        AppShortcut(
            intent: AskMissionControlIntent(),
            phrases: [
                "Ask \(.applicationName)",
                "Ask \(.applicationName) something",
            ],
            shortTitle: "Ask Dark Army",
            systemImageName: "mic")
    }
}

/// A fresh client for an intent, wired with the same hooks the background
/// refresh wires so the sealed counters never replay.
enum VoiceClient {
    @MainActor
    static func make(_ pairing: PairingStore) -> PhoneClient {
        let client = PhoneClient()
        client.onPromote = { host in pairing.promote(host: host) }
        client.onHosts = { hosts in pairing.learnHosts(hosts) }
        client.onCounters = { token, send, recv in
            pairing.persistCounters(token: token, send: send, recv: recv)
        }
        client.storedCounters = { pairing.storedCounters() }
        client.onHomeCounters = { token, send, recv in
            pairing.persistHomeCounters(token: token, send: send, recv: recv)
        }
        client.storedHomeCounters = { pairing.storedHomeCounters() }
        return client
    }
}
