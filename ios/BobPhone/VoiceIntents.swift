import AppIntents
import Foundation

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
/// count, the working count, the top waiter's name and its kind of ask, and
/// nothing the agent said.
struct WhatNeedsMeIntent: AppIntent {
    static var title: LocalizedStringResource = "What needs me"
    static var description = IntentDescription(
        "Hear how many agents need you and who is first in line.")
    static var openAppWhenRun: Bool { false }
    static var authenticationPolicy: IntentAuthenticationPolicy { .alwaysAllowed }

    init() {}

    @MainActor
    func perform() async throws -> some IntentResult & ProvidesDialog {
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
        return .result(dialog: IntentDialog(stringLiteral: line))
    }
}

/// Sends a spoken question to Mission Control and reads the start of its
/// reply. The phone must be unlocked: it writes to the Mac. A phone never
/// starts Mission Control: if it is off, nothing is sent.
struct AskMissionControlIntent: AppIntent {
    static var title: LocalizedStringResource = "Ask Dark Army"
    static var description = IntentDescription(
        "Ask Mission Control a question and hear the start of its reply.")
    static var openAppWhenRun: Bool { false }
    static var authenticationPolicy: IntentAuthenticationPolicy { .requiresAuthentication }

    @Parameter(title: "Question",
               requestValueDialog: IntentDialog("What should I ask Mission Control?"))
    var question: String

    init() {}

    @MainActor
    func perform() async throws -> some IntentResult & ProvidesDialog {
        let started = Date()
        let pairing = PairingStore()
        pairing.load()
        let mayWrite = IntentWrite.mayWrite(
            protectedDataAvailable: IntentWrite.protectedDataAvailable())
        let (outcome, reply) = await VoiceClient.make(pairing).voiceAsk(
            record: pairing.record, text: question, mayWrite: mayWrite)
        PhoneAnalytics.shared.voiceAsked(
            kind: "ask", outcome: outcome.rawValue,
            durationSeconds: Int(Date().timeIntervalSince(started)))
        PhoneAnalytics.shared.flushNow()
        return .result(dialog: IntentDialog(
            stringLiteral: VoiceAskRules.askLine(for: outcome, reply: reply)))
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
