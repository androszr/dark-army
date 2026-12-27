import SwiftUI

/// Reach this Mac from anywhere: what is typed, what is wrong with it, and
/// the two calls it makes, `set_relay` then `set_relay_ws`. The daemon says
/// what a usable address is, and its refusal stands under the field word for
/// word. The password is never given back, and goes on every close.
@MainActor
final class RelayForm: ObservableObject {
    struct Calls {
        var relay: (_ address: String, _ password: String) async -> ActionResult
        var live: (_ address: String) async -> ActionResult
    }

    @Published var address = "" { didSet { if address != oldValue { addressProblem = "" } } }
    @Published var password = "" { didSet { if password != oldValue { passwordProblem = "" } } }
    @Published var live = "" { didSet { if live != oldValue { liveProblem = "" } } }
    @Published private(set) var addressProblem = ""
    @Published private(set) var passwordProblem = ""
    @Published private(set) var liveProblem = ""
    /// Said when only the first of the two was saved.
    @Published private(set) var note = ""
    @Published var liveOpen: Bool
    @Published var helpOpen = false
    @Published private(set) var busy = false

    static let passwordRefused =
        "The relay said no to this password. Copy it again from your relay."
    static let halfSaved = "The relay address is saved."
    static let maybeSaved = "Dark Army did not answer. The address may or may not be saved."
    static let liveMaybeSaved =
        "Dark Army did not answer. The live link address may or may not be saved."

    private let state: SettingsWindowState
    private let calls: Calls
    private let stored: String
    private let phonePaired: Bool
    private let noPassword: Bool
    private var gone = false

    init(openLive: Bool, devices: Devices, state: SettingsWindowState, calls: Calls) {
        self.state = state
        self.calls = calls
        stored = devices.relayURL
        phonePaired = !devices.devices.isEmpty
        noPassword = devices.pushSecretStated && !devices.pushSecretSet
        liveOpen = openLive
        address = devices.relayURL
        live = devices.relayWSURL
        if devices.relayHealth.isFailing, devices.relayHealth.status == 401 {
            passwordProblem = Self.passwordRefused
        }
    }

    private static func trimmed(_ text: String) -> String {
        text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    var addressHint: String {
        let now = Self.trimmed(address)
        if now.isEmpty, !stored.isEmpty {
            return "Saving this empty turns the relay off and removes its password."
        }
        if phonePaired, now != stored {
            return "Pair your phone again at home after you change this."
        }
        return "It begins with https://."
    }

    var passwordHint: String {
        noPassword ? "No password stored. Away access is off until you add one."
            : "Leave it empty to keep the one you have. It is never shown again."
    }

    /// What was typed is taken here, before anything waits: the sheet can go
    /// at any moment and empties its fields, and an empty address means "turn
    /// the relay off" to the daemon. A sheet that went only stops the drawing:
    /// both calls are still made, and a refusal stands under *Away from home*.
    func save() {
        guard !busy, !gone else { return }
        busy = true
        note = ""
        addressProblem = ""
        liveProblem = ""
        let typed = (address: Self.trimmed(address), password: Self.trimmed(password),
                     live: Self.trimmed(live))
        Task { @MainActor in
            let first = await calls.relay(typed.address, typed.password)
            guard first.ok else {
                let words = first.unanswered ? Self.maybeSaved : first.detail
                if gone { return leave(first.unanswered ? words : "Not saved: " + words) }
                busy = false
                addressProblem = words
                return
            }
            if !gone { password = "" }
            let second = await calls.live(typed.live)
            guard second.ok else {
                let words = second.unanswered ? Self.liveMaybeSaved : second.detail
                if gone {
                    return leave(Self.halfSaved
                        + (second.unanswered ? " " : " The live link is not: ") + words)
                }
                busy = false
                liveOpen = true
                note = Self.halfSaved
                liveProblem = words
                return
            }
            if !gone { close() }
        }
    }

    /// The row whose refusals the Devices page draws under *Away from home*.
    static let rowId = "custom:relayAddress"

    private func leave(_ words: String) { state.refusals[Self.rowId] = words }

    func close() {
        forget()
        if case .relay = state.sheet { state.sheet = nil }
    }

    /// The sheet went, whichever way.
    func forget() {
        gone = true
        address = ""
        password = ""
        live = ""
        busy = false
    }
}

struct RelaySheetView: View {
    @StateObject private var form: RelayForm
    @State private var height: CGFloat = 170
    /// The most the fields may take in the smallest window.
    private static let most: CGFloat = 310

    init(form: @autoclosure @escaping () -> RelayForm) {
        _form = StateObject(wrappedValue: form())
    }

    var body: some View {
        SettingsSheetLayer(
            title: "Reach this Mac from anywhere",
            detail: "Your phone talks to a small relay you run, and the relay passes messages "
                + "to this Mac. Nothing else is opened.",
            act: "Save", canAct: !form.busy, busy: form.busy, busyWords: "Saving",
            onAct: form.save, onCancel: form.close) {
            ScrollView {
                fields
                    .padding(4)
                    .onGeometryChange(for: CGFloat.self) { $0.size.height } action: {
                        height = $0
                    }
            }
            .frame(height: min(height, Self.most))
            .onSubmit(form.save)
        }
        .onDisappear(perform: form.forget)
    }

    private var fields: some View {
        VStack(alignment: .leading, spacing: 12) {
            LookField("Relay address", text: $form.address, hint: form.addressHint, mono: true,
                      problem: form.addressProblem)
            LookField("Relay password", text: $form.password, hint: form.passwordHint,
                      secure: true, problem: form.passwordProblem)
            fold("Trial: live link address", $form.liveOpen)
            if form.liveOpen {
                if !form.note.isEmpty {
                    Text(form.note).lookFont(.detail).foregroundStyle(Look.muted)
                }
                LookField("Live link address", text: $form.live,
                          hint: "It begins with wss://. Leave it empty for no live link. A phone "
                              + "gets it when it is paired while the live link is on; one paired "
                              + "before then needs pairing again at home.",
                          mono: true, problem: form.liveProblem)
            }
            fold("Where do I find these?", $form.helpOpen)
            if form.helpOpen {
                VStack(alignment: .leading, spacing: 8) {
                    Text("The relay address is your own Vercel deployment of the relay/ folder. "
                         + "It carries only sealed envelopes it cannot read.")
                    Text("The password is the PUSH_SECRET that deployment holds, with no spaces "
                         + "around it. It lets only this Mac send phone buzzes, and it is the "
                         + "root of the pass every phone and this Mac show the relay before it "
                         + "touches storage. A changed password reaches each phone the next time "
                         + "it is seen at home.")
                    Text("The live link is a second relay, relay-ws/ on Fly.io, used beside the "
                         + "first. Set the same password on it: "
                         + "fly secrets set PUSH_SECRET=…")
                }
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .textSelection(.enabled)
            }
        }
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func fold(_ title: String, _ open: Binding<Bool>) -> some View {
        Button { open.wrappedValue.toggle() } label: {
            HStack(spacing: 6) {
                Image(systemName: open.wrappedValue ? "chevron.down" : "chevron.right")
                    .accessibilityHidden(true)
                Text(title)
            }
        }
        .buttonStyle(.look(.quiet))
        .accessibilityValue(open.wrappedValue ? "shown" : "hidden")
    }
}
