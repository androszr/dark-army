import SwiftUI
import UIKit

// The pages behind Settings (`docs/phone-contract.md`, *Settings*). Each draws
// its own bar with Back, keeps the edge swipe and reports the screen
// `profile`.

/// The frame every Settings page shares.
private struct SettingsFrame<Bottom: View>: ViewModifier {
    let title: String
    let detail: String?
    let bottom: () -> Bottom
    @Environment(\.dismiss) private var dismiss

    func body(content: Content) -> some View {
        content
            .background(Look.canvas)
            .lookBars(top: {
                LookTopBar(lead: .back { dismiss() }, title: title, detail: detail)
            }, bottom: bottom)
            .toolbar(.hidden, for: .navigationBar)
            .background(SwipeBackKeeper())
            .onAppear { PhoneAnalytics.shared.pushOverlay("profile") }
            .onDisappear { PhoneAnalytics.shared.popOverlay("profile") }
    }
}

extension View {
    func settingsPage(_ title: String, detail: String? = nil) -> some View {
        modifier(SettingsFrame(title: title, detail: detail, bottom: { EmptyView() }))
    }

    func settingsPage<Bottom: View>(_ title: String,
                                    @ViewBuilder bottom: @escaping () -> Bottom) -> some View {
        modifier(SettingsFrame(title: title, detail: nil, bottom: bottom))
    }
}

/// The scrolling column of a Settings page.
struct SettingsScroll<Content: View>: View {
    /// A long page builds its column as it is scrolled.
    var lazy = false
    @ViewBuilder var content: Content

    var body: some View {
        ScrollView {
            column
                .padding(Look.Size.edge)
                .containerRelativeFrame(.horizontal, alignment: .leading)
        }
    }

    @ViewBuilder
    private var column: some View {
        if lazy {
            LazyVStack(alignment: .leading, spacing: Look.Size.gap) { content }
        } else {
            VStack(alignment: .leading, spacing: Look.Size.gap) { content }
        }
    }
}

/// One fact: its name over its value.
struct SettingsFact: View {
    let label: String
    let value: String
    var warning = false

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(label)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            Text(value)
                .lookFont(.body)
                .foregroundStyle(warning ? Look.warning : Look.text)
                .monospacedDigit()
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.vertical, 6)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
    }
}

private func row(label: String, value: String, warning: Bool = false) -> SettingsFact {
    SettingsFact(label: label, value: value, warning: warning)
}

/// A card of facts.
private struct FactCard<Content: View>: View {
    @ViewBuilder var content: Content

    var body: some View {
        LookCard {
            VStack(alignment: .leading, spacing: 0) { content }
        }
    }
}

// MARK: - the phone's outbox

private struct PhoneOutboxKey: EnvironmentKey {
    static let defaultValue: OutboxStore? = nil
}

extension EnvironmentValues {
    /// The cards waiting on the phone, for the count the top label makes and
    /// the sheet of presses not sent.
    var phoneOutbox: OutboxStore? {
        get { self[PhoneOutboxKey.self] }
        set { self[PhoneOutboxKey.self] = newValue }
    }
}

// MARK: - Connection details

/// What the pairing says about the Mac: addresses and identity, never a key,
/// a pass or a channel id.
struct ConnectionFacts: Equatable {
    var address = ""
    var fallbacks: [String] = []
    var deviceId = ""
    var oldKey = false
    var hasRelay = false
}

extension ConnectionFacts {
    init?(record: PairingRecord?) {
        guard let record else { return nil }
        address = "\(record.host):\(record.port)"
        fallbacks = record.hosts.filter { $0 != record.host }.map { "\($0):\(record.port)" }
        deviceId = record.deviceId
        oldKey = record.homeKeyCrossedInClear
        hasRelay = !record.relayKey.isEmpty
    }
}

struct ConnectionDetailsPage: View {
    @ObservedObject var client: PhoneClient
    let facts: ConnectionFacts?
    @ObservedObject private var away: AwayState = .shared
    @ObservedObject private var timing: LinkTimingStore
    @ObservedObject private var receipts: ReceiptLedger
    @Environment(\.phoneOutbox) private var outbox
    @State private var figures: [AccessLogEntry]
    @State private var showingUnsent = false
    private let seeded: Bool

    /// `figures` hands a picture the Mac's own lines; nothing is read then.
    init(client: PhoneClient, facts: ConnectionFacts?, figures: [AccessLogEntry]? = nil) {
        self.client = client
        self.facts = facts
        self.timing = client.linkTiming
        self.receipts = client.receipts
        self.seeded = figures != nil
        _figures = State(initialValue: figures ?? [])
    }

    /// `client.status` spelled as a word a person can read.
    private var statusWord: String {
        switch client.status {
        case .idle: return "idle"
        case .connecting: return "connecting"
        case .live: return "live"
        case .unpaired: return "no longer paired"
        case .unreachable: return "unreachable"
        }
    }

    private var unsent: Int {
        PillRule.unsentCount(
            PhoneTopBar.unsent(receipts: receipts.pillRows, entries: outbox?.entries ?? []),
            now: Date().timeIntervalSince1970)
    }

    var body: some View {
        SettingsScroll {
            MacHeading(words: "This phone")
            FactCard { row(label: "name", value: UIDevice.current.name) }
            // `promote` rewrites the record's host to whichever address
            // answered, so showing it is showing the live polling address.
            if let facts {
                MacHeading(words: "Paired Mac")
                FactCard {
                    row(label: "address", value: facts.address)
                    ForEach(facts.fallbacks, id: \.self) { spare in
                        row(label: "fallback", value: spare)
                    }
                    if !facts.deviceId.isEmpty {
                        row(label: "device id", value: facts.deviceId)
                    }
                    if facts.oldKey {
                        row(label: "home key",
                            value: "crossed the Wi-Fi in the clear when an older "
                                + "version of this app paired — pair again, by "
                                + "scanning or by typing, to replace it",
                            warning: true)
                    }
                }
            }
            awayFacts
            MacHeading(words: "Connection")
            FactCard {
                row(label: "status", value: statusWord)
                if !client.lastError.isEmpty {
                    row(label: "last error", value: client.lastError)
                }
                ClockReader(clock: client.clock) {
                    if let heard = client.lastHeard {
                        lastHeardRow(heard)
                    }
                }
            }
            // Older refused messages and presses still landing are on the list
            // too, though they do not count as unsent.
            if let outbox, !receipts.queueRows.isEmpty || !outbox.entries.isEmpty {
                LookCard {
                    LookRow(symbol: "tray.and.arrow.up",
                            title: SettingsRules.pressesLine(unsent: unsent),
                            detail: "See them, send again or throw away",
                            opens: { showingUnsent = true },
                            tone: unsent > 0 ? .warning : .plain)
                }
            }
            linkTiming
        }
        .settingsPage("Connection details")
        .sheet(isPresented: $showingUnsent) {
            if let outbox {
                UnsentSheet(client: client, outbox: outbox)
            }
        }
        .task {
            timing.loadIfNeeded()
            guard !seeded, client.snapshot.board.accessLogSupported,
                  let report = await client.accessLogReport() else { return }
            figures = report.entries.filter { $0.kind == "timing" }
        }
    }

    /// The away window, where there is one, and the relay pass as a word. A
    /// zero or absent expiry is never "expired".
    @ViewBuilder
    private var awayFacts: some View {
        let line = away.leaseExpiresAt > 0 ? AwaySpan.line(
            leaseExpiresAt: away.leaseExpiresAt, via: away.via,
            now: Date().timeIntervalSince1970) : nil
        let relay = facts?.hasRelay ?? false
        if line != nil || relay {
            MacHeading(words: "Away")
            FactCard {
                if let line {
                    row(label: "window",
                        value: line.text.replacingOccurrences(of: "// ", with: ""))
                    if !away.socket.isEmpty {
                        row(label: "socket", value: away.socket)
                    }
                }
                if relay {
                    row(label: "relay pass",
                        value: away.passHeld ? "held" : "none yet — collected on home Wi-Fi")
                }
            }
        }
    }

    /// "last heard Ns ago", ticking on the phone's own clock.
    private func lastHeardRow(_ heard: Date) -> some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            row(label: "last heard",
                value: "\(max(0, Int(context.date.timeIntervalSince(heard))))s ago")
        }
    }

    @ViewBuilder
    private var linkTiming: some View {
        MacHeading(words: "Link timing")
        FactCard {
            if timing.samples.isEmpty {
                line("No trips recorded yet.", faint: true)
            }
            ForEach(LinkTimingSummary.lines(timing.samples), id: \.self) { text in
                line(text)
            }
            ForEach(Array(timing.samples.suffix(LinkTimingView.shownSamples).reversed()
                .enumerated()), id: \.offset) { _, sample in
                line(LinkTimingSummary.format(sample), faint: true)
            }
        }
        if !figures.isEmpty {
            MacHeading(words: "Mac's own figures")
            FactCard {
                ForEach(figures) { entry in
                    row(label: SettingsRules.dayTitle(entry.ts,
                                                      now: Date().timeIntervalSince1970)
                            + " " + AccessLogView.timeText(entry.ts),
                        value: entry.text)
                }
            }
        }
    }

    private func line(_ text: String, faint: Bool = false) -> some View {
        Text(text)
            .lookFont(.detail)
            .foregroundStyle(faint ? Look.muted : Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.vertical, 4)
            .frame(maxWidth: .infinity, alignment: .leading)
    }
}

// MARK: - Look

struct LookPage: View {
    @AppStorage("look.classic") private var classicLook = false
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    init() {}

    var body: some View {
        SettingsScroll {
            LookCard {
                AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize,
                              spacing: Look.Size.gap) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Solid bars")
                            .lookFont(.strong)
                            .foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                        Text("No glass, as on older iPhones")
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityHidden(true)
                    Toggle("Solid bars", isOn: $classicLook)
                        .labelsHidden()
                        .tint(Look.accent)
                        .accessibilityLabel("Solid bars")
                        .accessibilityHint("Switches off Liquid Glass")
                }
            }
            Text("Text size, contrast and motion follow the settings of your iPhone.")
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 6)
        }
        .settingsPage("Look")
    }
}

// MARK: - Access for a bot

/// The Mac's bot, its Reading and its Writing, each off, on for 1, 6 or 24
/// hours, or on with no timer: the same switches as the bot's entry under
/// Devices on the Mac. The Mac re-checks every request against its own copy.
struct BotAccessPage: View {
    @ObservedObject var client: PhoneClient
    /// Refusals a picture starts with, by side.
    var seedRefusal: [String: String] = [:]
    @Environment(\.decryptFeedback) private var decryptFeedback
    /// The bot's two positions as the menus hold them, seeded from the Mac's
    /// published grant and re-seeded whenever it moves, so a change made at
    /// the desk wins. A differing choice is what posts.
    @State private var botReadMode = ""
    @State private var botWriteMode = ""
    /// The side (`read` / `write`) whose press is out, or empty.
    @State private var botSending = ""
    /// Sides whose menu this screen is moving itself (a re-seed from the
    /// Mac's picture, or putting it back after a refusal). The next change
    /// on such a side is ours, never the person's, and never posts.
    @State private var botReseeding: Set<String> = []
    /// The Mac's own words for the last refused press, per side.
    @State private var botRefusal: [String: String] = [:]

    init(client: PhoneClient, seedRefusal: [String: String] = [:]) {
        self.client = client
        self.seedRefusal = seedRefusal
    }

    private var bot: PhoneDeviceRow? { client.snapshot.devices.bot }

    private var onSides: [String] {
        guard let access = bot?.botAccess else { return [] }
        return SettingsRules.sidesToTurnOff(
            read: .init(mode: access.read.mode, until: access.read.until),
            write: .init(mode: access.write.mode, until: access.write.until))
    }

    var body: some View {
        SettingsScroll {
            if let bot, let access = bot.botAccess {
                FactCard {
                    row(label: "bot", value: bot.name.isEmpty ? bot.id : bot.name)
                }
                TimelineView(.periodic(from: .now, by: 60)) { context in
                    VStack(alignment: .leading, spacing: Look.Size.gap) {
                        side("read", heading: "Reading",
                             sentence: "It can see your board and your agents. "
                                + "Reading alone lets it press nothing.",
                             botId: bot.id, grant: access.read,
                             now: context.date.timeIntervalSince1970,
                             selection: $botReadMode)
                        side("write", heading: "Writing",
                             sentence: "It can move cards and talk to your agents. It "
                                + "cannot accept a result or open a new terminal.",
                             botId: bot.id, grant: access.write,
                             now: context.date.timeIntervalSince1970,
                             selection: $botWriteMode)
                    }
                }
            } else {
                LookEmptyPage(symbol: "key", title: "No bot",
                              detail: "Your Mac has no bot to give access to.")
            }
        }
        .settingsPage("Access for a bot") {
            if !onSides.isEmpty {
                LookBarShell {
                    DecryptButton(botSending.isEmpty ? "Turn off now" : "Sending…") {
                        turnOff()
                    }
                    .buttonStyle(.look(.main, wide: true))
                    .disabled(!botSending.isEmpty)
                    .accessibilityHint("Ends the bot's writing and reading now")
                }
            }
        }
        .onAppear { botRefusal.merge(seedRefusal) { current, _ in current } }
    }

    private func side(_ side: String, heading: String, sentence: String, botId: String,
                      grant: PhoneBotGrant, now: Double,
                      selection: Binding<String>) -> some View {
        LookCard {
            VStack(alignment: .leading, spacing: 8) {
                Text(heading)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                standing(grant, now: now)
                Text(sentence)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                LookChoiceRow("\(heading) access",
                              value: BotAccessRules.modes.contains(grant.mode)
                                ? BotAccessRules.title(grant.mode) : "Off") {
                    Picker("\(heading) access", selection: selection.decrypting(decryptFeedback)) {
                        ForEach(BotAccessRules.modes, id: \.self) { mode in
                            Text(BotAccessRules.title(mode)).tag(mode)
                        }
                    }
                    .pickerStyle(.inline)
                }
                .disabled(!botSending.isEmpty)
                .onAppear { reseedBot(side, selection, to: grant.mode) }
                .onChange(of: grant.mode) { _, published in
                    reseedBot(side, selection, to: published)
                }
                .onChange(of: selection.wrappedValue) { _, chosen in
                    // A change this screen made itself never posts: a re-seed
                    // from the Mac, or the menu put back after a refusal.
                    if botReseeding.remove(side) != nil { return }
                    let published = publishedBotMode(side)
                    guard BotAccessRules.shouldPost(chosen: chosen,
                                                    published: published) else { return }
                    sendBotAccess(botId: botId, side: side, mode: chosen,
                                  selection: selection)
                }
                if let refusal = botRefusal[side], !refusal.isEmpty {
                    Text(refusal)
                        .lookFont(.detail)
                        .foregroundStyle(Look.warning)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityLabel("Refused: \(refusal)")
                }
                if BotAccessRules.showsRestart(grant.mode), grant.until > now {
                    DecryptButton(botSending == side ? "Sending…" : "Restart the timer") {
                        sendBotAccess(botId: botId, side: side, mode: grant.mode,
                                      selection: selection)
                    }
                    .buttonStyle(.look(.plain, wide: true))
                    .disabled(!botSending.isEmpty)
                    .accessibilityLabel("Restart the \(heading.lowercased()) timer")
                    .accessibilityHint("Starts the timer again from now")
                }
            }
        }
    }

    /// Time left and its share, "On, no end time", "Ending" or "Off", off the
    /// Mac's own grant alone.
    @ViewBuilder
    private func standing(_ grant: PhoneBotGrant, now: Double) -> some View {
        if let left = BotAccessRules.timeLeft(mode: grant.mode, until: grant.until, now: now) {
            VStack(alignment: .leading, spacing: 4) {
                Text("On for another")
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                Text(left)
                    .lookFont(.headline)
                    .foregroundStyle(Look.text)
                    .monospacedDigit()
                    .fixedSize(horizontal: false, vertical: true)
                let said = "\(left) left"
                LookProgressBar(value: BotAccessRules.share(mode: grant.mode, until: grant.until,
                                                           now: now) ?? 0,
                                spoken: said)
            }
        } else {
            Text(grant.mode == "forever" ? "On, no end time"
                 : BotAccessRules.timed.contains(grant.mode) ? "Ending" : "Off")
                .lookFont(.headline)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// The position the Mac publishes for one side right now, read at the
    /// moment of use — never a value captured before an await.
    private func publishedBotMode(_ side: String) -> String {
        guard let access = client.snapshot.devices.bot?.botAccess else { return "" }
        return side == "write" ? access.write.mode : access.read.mode
    }

    /// Move one side's menu without it counting as a press. Marked only when
    /// the value actually changes, since an unchanged value fires no
    /// `onChange` and a mark left behind would swallow the next real press.
    private func reseedBot(_ side: String, _ selection: Binding<String>,
                           to mode: String) {
        guard selection.wrappedValue != mode else { return }
        botReseeding.insert(side)
        selection.wrappedValue = mode
    }

    /// Post one position. A failed press is never re-sent later behind the
    /// person's back (`ReceiptEffect.botAccess`, which the sweep drops before
    /// any resend), a refusal is shown in the Mac's own words, and the menu
    /// goes back to whatever the Mac publishes *now*.
    private func sendBotAccess(botId: String, side: String, mode: String,
                               selection: Binding<String>) {
        guard botSending.isEmpty else { return }
        botSending = side
        botRefusal[side] = nil
        Task {
            let result = await client.post(
                action: PhoneActions.setBotAccess,
                fields: ["device_id": botId, "side": side, "mode": mode])
            botSending = ""
            if !result.ok {
                botRefusal[side] = BotAccessRules.refusalWords(result.detail)
                reseedBot(side, selection, to: publishedBotMode(side))
            }
        }
    }

    /// Writing off first, then reading, each its own press, awaited. A side
    /// shows off only once the Mac's own grant says so.
    private func turnOff() {
        guard botSending.isEmpty, let bot else { return }
        let sides = onSides
        guard let first = sides.first else { return }
        botSending = first
        let id = bot.id
        Task {
            for side in sides {
                botSending = side
                botRefusal[side] = nil
                let result = await client.post(
                    action: PhoneActions.setBotAccess,
                    fields: ["device_id": id, "side": side, "mode": "off"])
                if !result.ok {
                    botRefusal[side] = BotAccessRules.refusalWords(result.detail)
                }
            }
            botSending = ""
        }
    }
}

// MARK: - Advanced

struct SettingsAdvancedPage: View {
    @ObservedObject var client: PhoneClient
    @State private var page: Page?
    @State private var suffix = ""

    private enum Page: String, Identifiable {
        case key, widget
        var id: String { rawValue }
    }

    init(client: PhoneClient) { self.client = client }

    var body: some View {
        SettingsScroll {
            LookCard {
                VStack(alignment: .leading, spacing: 0) {
                    LookRow(symbol: "key", title: "Key on this phone",
                            detail: suffix.isEmpty ? "No key saved" : "Saved, ends …\(suffix)",
                            opens: { page = .key })
                    MacDivider()
                    LookRow(symbol: "square.text.square", title: "Widget",
                            detail: "Earliest refresh \(BackgroundRefresh.minutes) min",
                            opens: { page = .widget })
                }
            }
        }
        .settingsPage("Advanced")
        .navigationDestination(item: $page) { page in
            switch page {
            case .key: KeyPage()
            case .widget: WidgetPage(client: client)
            }
        }
        .onAppear { suffix = AnthropicKeyStore.suffix }
    }
}

// MARK: - Key on this phone

/// What the key page reads and writes, so a test can stand in.
struct KeyStoreOps {
    var suffix: () -> String
    var save: (String) -> Bool
    var remove: () -> Void

    static var live: KeyStoreOps {
        KeyStoreOps(suffix: { AnthropicKeyStore.suffix },
                    save: { AnthropicKeyStore.save($0) },
                    remove: { AnthropicKeyStore.remove() })
    }
}

/// The person's own Anthropic key. It is never shown back, only its last four
/// characters; nothing here tests it, so a save says saved, never that it
/// works.
struct KeyPage: View {
    var store: KeyStoreOps = .live
    var seed: SettingsRules.KeyOutcome = .none
    var seedDraft = ""
    /// The key being typed, cleared the moment it is saved. Never read back
    /// from the store into this field.
    @State private var keyDraft = ""
    @State private var keySuffix = ""
    @State private var replacing = false
    @State private var outcome = SettingsRules.KeyOutcome.none
    @State private var ask: LookAsk?

    init(store: KeyStoreOps = .live, seed: SettingsRules.KeyOutcome = .none,
         seedDraft: String = "") {
        self.store = store
        self.seed = seed
        self.seedDraft = seedDraft
    }

    private var blank: Bool {
        keyDraft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    var body: some View {
        SettingsScroll {
            Text("With your own key, the phone can write up an idea while the Mac is off.")
                .lookFont(.body)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 6)
            if !keySuffix.isEmpty && !replacing {
                saved
            } else {
                entry
            }
            Text("Used only when the Mac is out of reach, sent only to Anthropic.")
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 6)
        }
        .settingsPage("Key on this phone", detail: "Advanced")
        .lookAsk($ask)
        .onAppear {
            keySuffix = store.suffix()
            outcome = seed
            if !seedDraft.isEmpty { keyDraft = seedDraft }
        }
    }

    @ViewBuilder
    private var saved: some View {
        LookCard {
            SettingsFact(label: "Anthropic key", value: "•••• •••• •••• \(keySuffix)")
        }
        if outcome == .saved {
            LookCard {
                LookRow(symbol: "checkmark.circle.fill", title: SettingsRules.keySavedTitle,
                        detail: SettingsRules.keySavedDetail)
            }
        }
        DecryptButton("Replace the key") {
            replacing = true
            outcome = .none
        }
        .buttonStyle(.look(.plain, wide: true))
        DecryptButton("Remove the key…") {
            ask = LookAsk(id: "remove-key", title: "Remove the key from this phone?",
                          detail: "Prepare will then need the Mac again.",
                          act: "Remove key", keep: "Keep it") {
                store.remove()
                keySuffix = store.suffix()
                outcome = .none
            }
        }
        .buttonStyle(.look(.destructive, wide: true))
        .accessibilityHint("Asks first")
    }

    @ViewBuilder
    private var entry: some View {
        LookCard {
            VStack(alignment: .leading, spacing: 8) {
                Text("Anthropic key")
                    .lookFont(.detail, .semibold)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityHidden(true)
                SecureField("", text: $keyDraft,
                            prompt: Text("Paste an Anthropic API key").foregroundStyle(Look.muted))
                    .lookFont(.body)
                    .foregroundStyle(Look.text)
                    .autocorrectionDisabled()
                    .textInputAutocapitalization(.never)
                    .hidesKeyboard()
                    .frame(minHeight: Look.Size.target)
                    .accessibilityLabel("Anthropic key")
            }
        }
        if outcome == .failed {
            Text(SettingsRules.keyFailedLine)
                .lookFont(.detail)
                .foregroundStyle(Look.warning)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 6)
        }
        DecryptButton("Save the key") {
            let left = SettingsRules.afterSave(ok: store.save(keyDraft), typed: keyDraft)
            keyDraft = left.draft
            outcome = left.outcome
            if left.outcome == .saved {
                keySuffix = store.suffix()
                replacing = false
            }
        }
        .buttonStyle(.look(.main, wide: true))
        .disabled(blank)
        if replacing {
            DecryptButton("Cancel") {
                keyDraft = ""
                replacing = false
                outcome = .none
            }
            .buttonStyle(.look(.plain, wide: true))
        }
    }
}

// MARK: - Widget

struct WidgetPage: View {
    let client: PhoneClient
    @Environment(\.decryptFeedback) private var decryptFeedback
    @State private var widgetMinutes = BackgroundRefresh.minutes

    init(client: PhoneClient) { self.client = client }

    var body: some View {
        SettingsScroll {
            // The tile's own clock: how often the app checks in for it with
            // nobody watching. A floor iOS may stretch, and the row says so.
            LookChoiceRow("Earliest refresh", value: "\(widgetMinutes) min") {
                Picker("Earliest refresh", selection: $widgetMinutes.decrypting(decryptFeedback)) {
                    ForEach(BackgroundRefresh.intervals, id: \.self) { minutes in
                        Text("\(minutes) min").tag(minutes)
                    }
                }
                .pickerStyle(.inline)
            }
            .onChange(of: widgetMinutes) { _, minutes in
                BackgroundRefresh.minutes = minutes
            }
            Text("The chosen interval is the earliest requested background refresh. iOS decides when updates arrive; timing is not guaranteed.")
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 6)
            // What the tile is actually fed, read off the phone itself.
            FactCard {
                ClockReader(clock: client.clock) {
                    ForEach(WidgetDiagnostics.rows(client: client), id: \.0) { label, value in
                        row(label: label, value: value)
                    }
                }
            }
        }
        .settingsPage("Widget", detail: "Advanced")
    }
}

// MARK: - About

struct AboutPage: View {
    @ObservedObject var client: PhoneClient
    @State private var showingDesign = false
    @State private var showingNewLook = false

    init(client: PhoneClient) { self.client = client }

    private var version: String {
        let info = Bundle.main.infoDictionary
        let short = info?["CFBundleShortVersionString"] as? String ?? "—"
        let build = info?["CFBundleVersion"] as? String ?? ""
        return build.isEmpty ? short : "\(short) (\(build))"
    }

    var body: some View {
        SettingsScroll {
            FactCard { row(label: "version", value: version) }
            LookCard {
                VStack(alignment: .leading, spacing: 0) {
                    LookRow(symbol: "square.grid.2x2", title: "Design system",
                            detail: "Colours, type and controls",
                            opens: { showingDesign = true })
                    MacDivider()
                    // The redesign's shared parts, working on made-up data.
                    LookRow(symbol: "sparkles", title: "New look",
                            detail: "Glass, colours and controls",
                            opens: { showingNewLook = true })
                }
            }
        }
        .settingsPage("About")
        .navigationDestination(isPresented: $showingDesign) {
            MenuSectionScreen(section: .designSystem, client: client,
                              selected: true)
        }
        .fullScreenCover(isPresented: $showingNewLook) { NewLookView() }
    }
}
