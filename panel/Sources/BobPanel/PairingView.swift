import AppKit
import Combine
import CoreImage
import CoreImage.CIFilterBuiltins
import SwiftUI

/// What the pairing window shows. The live code is held in `session` alone
/// and goes the moment it ends, so no later state can draw or read it.
@MainActor
final class PairingModel: ObservableObject {
    @Published private(set) var session: PairingSession?
    @Published private(set) var shown: PairingRule.State = .scan
    /// Why a new code was refused, in the daemon's words.
    @Published private(set) var refused = ""
    @Published private(set) var asking = false
    /// How many codes this window has shown, and whether one was to be typed.
    private(set) var codes = 0
    private(set) var typed = false

    private let request: (Bool) async -> PairingResult
    private var known: Set<String> = []
    private var shutAt: Double?
    private var turn = 0

    /// `request` asks for a code: the one call this window makes.
    init(request: @escaping (Bool) async -> PairingResult) {
        self.request = request
    }

    /// The window opens on a first code.
    func open(_ result: PairingResult, devices: Devices) {
        turn += 1
        codes = 0
        typed = false
        asking = false
        known = Set(devices.devices.map(\.id))
        show(result, devices: devices)
    }

    private func show(_ result: PairingResult, devices: Devices) {
        let next = PairingSession(result: result, knownIds: Array(known))
        codes += 1
        typed = typed || next.allowsTyping
        shutAt = nil
        refused = ""
        session = next
        shown = next.allowsTyping ? .typed : .scan
        look(devices)
    }

    /// Every picture and every second: has the code ended, and how?
    func look(_ devices: Devices, now: Double = Date().timeIntervalSince1970) {
        if case .paired = shown { return }
        let phones = devices.devices.map { (id: $0.id, name: $0.name) }
        if let session {
            session.refresh()
            shutAt = session.notePairingOpen(devices.pairingOpen) ? (shutAt ?? now) : nil
            turnTo(PairingRule.state(typed: session.allowsTyping, expiresAt: session.expiresAt,
                                     shutAt: shutAt, known: known, devices: phones, now: now))
        } else if let new = PairingRule.newcomer(known: known, devices: phones) {
            turnTo(new)
        }
    }

    private func turnTo(_ next: PairingRule.State) {
        guard next != shown else { return }
        shown = next
        guard next.ended else { return }
        session = nil
        refused = ""
        // Said once, for a screen reader.
        AccessibilityNotification.Announcement(PairingRule.title(next)).post()
    }

    /// A new code, only ever by a press. The phones known when the window
    /// opened stay the known ones, so one that got in on the last code still
    /// counts as new.
    func newCode(typed: Bool, devices: @escaping @MainActor () -> Devices) {
        guard !asking else { return }
        asking = true
        refused = ""
        turn += 1
        let mine = turn
        Task { @MainActor [weak self] in
            guard let result = await self?.request(typed), let self, self.turn == mine else {
                return
            }
            self.asking = false
            if case .paired = self.shown { return }
            if result.ok {
                self.show(result, devices: devices())
            } else {
                self.refused = result.detail
            }
        }
    }

    /// The window went: the code goes with it. The daemon's own two minutes
    /// still end it.
    func close() {
        turn += 1
        asking = false
        session = nil
        refused = ""
    }
}

/// Pair a device: a square to scan or a code to type, then how it ended.
struct PairingView: View {
    @ObservedObject var client: DaemonClient
    @ObservedObject var model: PairingModel
    var clipboard: NSPasteboard = .general
    let onClose: () -> Void

    static let size = NSSize(width: 400, height: 600)
    private static let squareSide: CGFloat = 220

    var body: some View {
        VStack(spacing: 0) {
            Text("Pair a device")
                .lookFont(.body, .semibold)
                .foregroundStyle(Look.text)
                .frame(height: 48)
                .accessibilityAddTraits(.isHeader)
            main.frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            foot
        }
        .padding(.horizontal, 24)
        .padding(.bottom, 20)
        .frame(width: Self.size.width, height: Self.size.height)
        .background(Look.canvas)
        .ignoresSafeArea()
        .onChange(of: client.snapshot.devices.devices) { _, _ in look() }
        .onChange(of: client.snapshot.devices.pairingOpen) { _, _ in look() }
        .onAppear(perform: look)
    }

    private func look() { model.look(client.snapshot.devices) }

    @ViewBuilder
    private var main: some View {
        VStack(spacing: 12) {
            if let session = model.session {
                PairingCodeView(session: session, clipboard: clipboard,
                                square: Self.squareSide, tick: look)
                cannotScan(session)
            } else {
                ended
            }
            if !model.refused.isEmpty { LookRefused(words: model.refused) }
        }
    }

    private func cannotScan(_ session: PairingSession) -> some View {
        Button {
            model.newCode(typed: !session.allowsTyping) { client.snapshot.devices }
        } label: {
            HStack(spacing: 6) {
                Image(systemName: session.allowsTyping ? "chevron.down" : "chevron.right")
                    .accessibilityHidden(true)
                Text(PairingRule.cannotScan)
            }
        }
        .buttonStyle(.look(.quiet))
        .disabled(model.asking)
        .accessibilityValue(session.allowsTyping ? "typing the code" : "")
        .accessibilityHint("Makes a new code")
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder
    private var ended: some View {
        if case .paired(let id, _) = model.shown {
            Image(systemName: "checkmark")
                .font(.system(size: 34, weight: .semibold))
                .foregroundStyle(Look.accentInk)
                .frame(width: 84, height: 84)
                .background(RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
                    .fill(Look.accent))
                .padding(.top, 36)
                .accessibilityHidden(true)
            words
            if let away = awayLine(id) {
                Text(away)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
            }
        } else {
            // A plain mark in the square's place, never the old code.
            Image(systemName: "qrcode")
                .font(.system(size: 64))
                .foregroundStyle(Look.muted)
                .frame(width: Self.squareSide + 16, height: Self.squareSide + 16)
                .background(RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
                    .fill(Look.raised))
                .accessibilityHidden(true)
            words
            if client.snapshot.devices.lanEnabled {
                LookVerbButton(verb: LookVerb(id: "new", title: PairingRule.newCode,
                                              symbol: "arrow.clockwise", role: .main, key: "↩") {
                    model.newCode(typed: false) { client.snapshot.devices }
                })
                .keyboardShortcut(.defaultAction)
                .disabled(model.asking)
            } else {
                Text(PairingRule.accessOff)
                    .lookFont(.body)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private var words: some View {
        VStack(spacing: 6) {
            Text(PairingRule.title(model.shown))
                .lookFont(.lead)
                .foregroundStyle(Look.text)
                .accessibilityAddTraits(.isHeader)
            Text(PairingRule.detail(model.shown))
                .lookFont(.body)
                .foregroundStyle(Look.muted)
        }
        .multilineTextAlignment(.center)
        .fixedSize(horizontal: false, vertical: true)
    }

    private func awayLine(_ id: String) -> String? {
        let devices = client.snapshot.devices
        guard devices.remoteStated, let phone = devices.devices.first(where: { $0.id == id })
        else { return nil }
        return SettingsMenuModel.leaseLine(phone, remoteEnabled: devices.remoteEnabled) + "."
    }

    private var foot: some View {
        HStack {
            Spacer(minLength: 0)
            if case .paired = model.shown {
                // Escape closes too.
                Button("", action: onClose)
                    .frame(width: 0, height: 0).opacity(0)
                    .keyboardShortcut(.cancelAction)
                    .accessibilityHidden(true)
                LookVerbButton(verb: LookVerb(id: "done", title: "Done", role: .main, key: "↩",
                                              action: onClose))
                    .keyboardShortcut(.defaultAction)
            } else {
                LookVerbButton(verb: LookVerb(id: "close", title: "Close", role: .plain,
                                              key: "esc", action: onClose))
                    .keyboardShortcut(.cancelAction)
            }
        }
    }
}

/// The live code, with its clock.
private struct PairingCodeView: View {
    @ObservedObject var session: PairingSession
    let clipboard: NSPasteboard
    let square: CGFloat
    let tick: () -> Void

    private var state: PairingRule.State { session.allowsTyping ? .typed : .scan }

    var body: some View {
        VStack(spacing: 12) {
            if session.allowsTyping { typed } else { scan }
        }
        .onReceive(session.tick) { _ in tick() }
    }

    @ViewBuilder
    private var scan: some View {
        if let image = session.qrImage {
            Image(nsImage: image)
                .interpolation(.none)
                .resizable()
                .scaledToFit()
                .frame(width: square, height: square)
                .padding(8)
                .background(RoundedRectangle(cornerRadius: Look.Radius.card,
                                             style: .continuous).fill(Color.white))
                .accessibilityLabel("The code to scan")
        }
        VStack(spacing: 6) {
            Text(PairingRule.title(state))
                .lookFont(.lead)
                .foregroundStyle(Look.text)
            Text(PairingRule.detail(state))
                .lookFont(.body)
                .foregroundStyle(Look.muted)
        }
        .multilineTextAlignment(.center)
        .fixedSize(horizontal: false, vertical: true)
        clock
    }

    private var clock: some View {
        HStack(spacing: 8) {
            ZStack {
                Circle().stroke(Look.track, lineWidth: 3)
                Circle().trim(from: 0, to: min(Double(session.remaining) / 120, 1))
                    .stroke(Look.accent, style: StrokeStyle(lineWidth: 3, lineCap: .round))
                    .rotationEffect(.degrees(-90))
            }
            .frame(width: 16, height: 16)
            .accessibilityHidden(true)
            Text(PairingRule.timeLeft(session.remaining))
                .lookFont(.body, .semibold)
                .monospacedDigit()
                .foregroundStyle(Look.text)
            Text("left").lookFont(.body).foregroundStyle(Look.muted)
        }
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private var typed: some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 3) {
                Text(PairingRule.title(state)).foregroundStyle(Look.text)
                Text(PairingRule.detail(state)).foregroundStyle(Look.muted)
            }
            .lookFont(.body)
            VStack(alignment: .leading, spacing: 12) {
                line("Address", session.hostPort, size: 15) {
                    clipboard.clearContents()
                    clipboard.setString(session.typedAddress, forType: .string)
                }
                line("Code", PairingRule.grouped(session.code), size: 26) {
                    // Kept out of clipboard histories, and gone in a minute.
                    DeskTokenClipboard.copy(session.code, to: clipboard)
                }
            }
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
                .fill(Look.raised))
            Text(PairingRule.warning(session.remaining))
                .lookFont(.body)
                .monospacedDigit()
                .foregroundStyle(Look.muted)
            Text(PairingRule.nothingSecret)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
        }
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func line(_ label: String, _ value: String, size: CGFloat,
                      copy: @escaping () -> Void) -> some View {
        HStack(alignment: .bottom, spacing: 8) {
            VStack(alignment: .leading, spacing: 2) {
                Text(label).lookFont(.detail).foregroundStyle(Look.muted)
                Text(value)
                    .font(.system(size: size, weight: .semibold, design: .monospaced))
                    .foregroundStyle(Look.text)
                    .minimumScaleFactor(0.6)
                    .lineLimit(1)
            }
            .accessibilityElement(children: .combine)
            Spacer(minLength: 0)
            LookVerbButton(verb: LookVerb(id: "copy", title: "Copy", role: .quiet,
                                          spoken: "Copy the \(label.lowercased())",
                                          action: copy), size: .small)
        }
    }
}

@MainActor
final class PairingSession: ObservableObject {
    let code: String
    let host: String
    /// Every address the phone may try, best first — LAN addresses then
    /// the Bonjour name. A tunnel address is never among them: the Mac's
    /// door closes a knock on one unanswered, so it is not worth a try.
    let hosts: [String]
    let port: Int
    let expiresAt: Double
    /// The pairing's home key, base64 — rides the QR and nothing else, so a
    /// phone that scans the square seals its very first request under it and
    /// the key never crosses the Wi-Fi. Empty on an older daemon.
    let homeKey: String
    /// Whether the daemon armed this pairing for a typed-address pair — the
    /// tick's state, read off the daemon's echo and never derived here.
    let allowsTyping: Bool
    let knownIds: Set<String>
    let qrImage: NSImage?
    let tick = Timer.publish(every: 1, on: .main, in: .common).autoconnect()

    @Published var remaining: Int = 0
    /// A true we have actually seen. A stale ``pairing_open: false`` that
    /// arrives just after present must not close the square we just opened.
    private var sawOpen = false

    init(result: PairingResult, knownIds: [String]) {
        code = result.code
        host = result.host
        let list = result.hosts.isEmpty
            ? (result.host.isEmpty ? [] : [result.host])
            : result.hosts
        hosts = list
        port = result.port
        expiresAt = result.expiresAt
        homeKey = result.homeKey
        allowsTyping = result.allowTyped
        self.knownIds = Set(knownIds)
        qrImage = Self.makeQR(hosts: list, port: result.port, code: result.code,
                              homeKey: result.homeKey)
        remaining = Self.secondsLeft(expiresAt)
    }

    /// The address the phone will try first, and how many more are behind
    /// it — the count is what tells somebody staring at a failed pair that
    /// the Mac offered alternatives at all.
    var hostPort: String {
        let extra = hosts.count - 1
        return extra > 0 ? "\(typedAddress) +\(extra) more" : typedAddress
    }
    /// The first address alone, as it is typed.
    var typedAddress: String {
        guard let first = hosts.first, !first.isEmpty else { return "port \(port)" }
        return "\(first):\(port)"
    }

    func refresh() {
        remaining = Self.secondsLeft(expiresAt)
    }

    /// Latch: ``true`` then ``false`` means the daemon burned the code.
    /// Returns whether the door stands shut now.
    func notePairingOpen(_ open: Bool) -> Bool {
        if open {
            sawOpen = true
            return false
        }
        return sawOpen
    }

    private static func secondsLeft(_ expiresAt: Double) -> Int {
        max(0, Int(expiresAt - Date().timeIntervalSince1970))
    }

    /// The loopback request that begins a pairing. `["action":
    /// "begin_pairing"]` alone when typing is off — **byte-identical** to
    /// what every earlier build sent, so an older daemon sees nothing new —
    /// and `allow_typed: true` beside it when the tick is on. The seam
    /// `PairingPayloadTests` pins.
    static func beginPayload(allowTyped: Bool) -> [String: Any] {
        var payload: [String: Any] = ["action": "begin_pairing"]
        if allowTyped {
            payload["allow_typed"] = true
        }
        return payload
    }

    /// The bytes the QR carries. Split out from `makeQR` because a
    /// `CIImage` is not something a test can read back — this is the seam
    /// `PairingPayloadTests` decodes.
    ///
    /// `host` is kept beside `hosts` deliberately: a phone build from before
    /// the ordered list reads only `host`, and dropping it would unpair
    /// every installed app for the price of a few QR bytes.
    ///
    /// `home_key` is added **only when non-empty**: an older daemon's QR and
    /// the existing payload cases stay byte-identical, and a phone that
    /// finds no key falls back to the plain pair the Mac still answers.
    static func qrPayload(hosts: [String], port: Int, code: String,
                          homeKey: String = "") -> Data? {
        var payload: [String: Any] = [
            "host": hosts.first ?? "",
            "hosts": hosts,
            "port": port,
            "code": code,
        ]
        if !homeKey.isEmpty {
            payload["home_key"] = homeKey
        }
        return try? JSONSerialization.data(withJSONObject: payload)
    }

    private static func makeQR(hosts: [String], port: Int, code: String,
                               homeKey: String) -> NSImage? {
        guard let data = qrPayload(hosts: hosts, port: port, code: code,
                                   homeKey: homeKey) else {
            return nil
        }
        let filter = CIFilter.qrCodeGenerator()
        filter.message = data
        filter.correctionLevel = "M"
        guard let output = filter.outputImage else { return nil }
        let scaled = output.transformed(by: CGAffineTransform(scaleX: 10, y: 10))
        let rep = NSCIImageRep(ciImage: scaled)
        let image = NSImage(size: rep.size)
        image.addRepresentation(rep)
        return image
    }
}

@MainActor
final class PairingWindowController: NSObject, NSWindowDelegate {
    /// The pairing window currently on screen, if any. The panel's hide/close
    /// paths call `forceClose` through this rather than holding a second
    /// window manager — the coordinator still owns the object.
    static weak var current: PairingWindowController?

    private let client: DaemonClient
    let model: PairingModel
    private var window: NSWindow?

    static var style: LookWindowStyle {
        LookWindowStyle(name: "pair", title: "Pair a device", open: PairingView.size,
                        least: PairingView.size, resizable: false)
    }

    init(client: DaemonClient) {
        self.client = client
        model = PairingModel { [client] typed in
            await client.beginPairing(allowTyped: typed)
        }
        super.init()
    }

    /// A first code. Pressed again while the window is up, it starts over in
    /// the same window.
    func present(_ result: PairingResult) {
        PairingWindowController.current = self
        model.open(result, devices: client.snapshot.devices)
        if let window {
            window.makeKeyAndOrderFront(nil)
            return
        }
        let window = Self.style.make(
            content: PairingView(client: client, model: model,
                                 onClose: { [weak self] in self?.close() })
                .signalLook(client))
        window.styleMask.remove(.miniaturizable)
        window.delegate = self
        Self.style.place(window, on: nil)
        window.makeKeyAndOrderFront(nil)
        self.window = window
    }

    /// Whether this key press belongs to the pairing window. Identity
    /// against our own window; a nil window is not ours by this test —
    /// `isKey` is the total one that covers it. Card window's shape.
    func owns(_ candidate: NSWindow?) -> Bool {
        LookWindowStyle.owns(candidate, window: window)
    }

    var isKey: Bool { LookWindowStyle.isKey(window) }

    /// Closing does not cancel a live code: it ends by itself.
    func close() {
        guard let going = window else { return }
        window = nil
        PanelAnalytics.track("pairing_window_closed", [
            "outcome": model.shown.outcome, "typed": model.typed,
            "codes": min(model.codes, 20),
        ])
        Self.style.remember(going)
        model.close()
        going.delegate = nil
        going.orderOut(nil)
        if PairingWindowController.current === self {
            PairingWindowController.current = nil
        }
    }

    /// Panel teardown: take it off screen the same way `hide` takes the
    /// card window. The object is reused for the next Pair.
    func forceClose() {
        close()
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        close()
        return false
    }
}
