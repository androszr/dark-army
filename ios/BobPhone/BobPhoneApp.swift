import CryptoKit
import LocalAuthentication
import SwiftUI
import UIKit

/// The process entry point. Outside tests it starts `BobPhoneApp` and does
/// nothing else, so the shipped launch path is unchanged. Under XCTest (both
/// test bundles are hosted by this app) it starts `PhoneTestHostApp`
/// instead: no unlock, no client, no poller, no push or background-task
/// registration running on the main actor beside the tests.
@main
enum BobPhoneLaunch {
    static func main() {
        if PhoneTestHost.isTesting {
            PhoneTestHostApp.main()
        } else {
            BobPhoneApp.main()
        }
    }
}

/// True while this process is a test host. The same four probes as the
/// panel's `PanelStateDirectory.isTesting`
/// (`panel/Sources/BobPanel/StateDirectory.swift`); the shipped app never
/// loads XCTest, so it always answers false.
enum PhoneTestHost {
    static let isTesting: Bool = {
        if NSClassFromString("XCTestCase") != nil { return true }
        let env = ProcessInfo.processInfo.environment
        return env["XCTestConfigurationFilePath"] != nil
            || env["XCTestSessionIdentifier"] != nil
            || env["XCTestBundlePath"] != nil
    }()
}

/// The app a test run hosts in: one window scene (`DecryptFeedbackTests`
/// and `CollaborationTests` need a connected `UIWindowScene`) and nothing
/// else — no state objects, no delegate adaptor, no launch work.
struct PhoneTestHostApp: App {
    var body: some Scene {
        WindowGroup { Color.clear }
    }
}

struct BobPhoneApp: App {
    /// The APNs delegate. SwiftUI has no other seat for
    /// `didRegisterForRemoteNotificationsWithDeviceToken`.
    @UIApplicationDelegateAdaptor(PushDelegate.self) private var pushDelegate
    @StateObject private var lock = LockGate()
    // Reference lifetime without a root subscription: only chrome observes ticks.
    @State private var decryptFeedback = DecryptFeedback()
    @StateObject private var pairing = PairingStore()
    @StateObject private var client = PhoneClient()
    @StateObject private var outbox = OutboxStore()
    /// Where the person was — tab, section, sheet trail, typed text. A
    /// shared instance (`PhoneRouter.shared`'s pattern), so observed.
    @ObservedObject private var place = PhonePlaceStore.shared
    /// Whether iOS has been asked about notifications yet.
    @ObservedObject private var registrar = PushRegistrar.shared
    @Environment(\.scenePhase) private var scenePhase
    /// *Solid bars* (Settings, Look): on, no glass anywhere.
    @AppStorage("look.classic") private var classicLook = false

    init() {
        // The pull-to-refresh indicator is a `UIRefreshControl`, and it
        // reads its colour from UIKit's appearance proxy, not from SwiftUI's
        // `.tint` — the `TabView` below already carries `Theme.phosphor`
        // and the control stayed grey under it. This line is what actually
        // colours it; the per-screen `.tint(Theme.phosphor)` on each
        // refreshable container is the plan's pin, kept for the grep.
        UIRefreshControl.appearance().tintColor = UIColor(Theme.phosphor)
    }

    var body: some Scene {
        WindowGroup {
            Group {
                if !lock.unlocked {
                    LockedView(busy: lock.busy, error: lock.error) {
                        Task { await lock.unlock() }
                    }
                } else if pairing.record == nil {
                    PairingView(store: pairing)
                } else if registrar.asksFirst(deviceId: pairing.record?.deviceId ?? "") {
                    NotifyAskView(turnOn: registrar.turnOn) {
                        registrar.notNow(deviceId: pairing.record?.deviceId ?? "")
                    }
                } else {
                    ContentView(client: client, pairing: pairing, outbox: outbox)
                }
            }
            // Dark-only, twice over. This covers SwiftUI; `UIUserInterfaceStyle`
            // in Info.plist covers UIKit-hosted chrome (alerts, the scanner).
            // A view designed against these tokens does not survive being
            // handed a light palette — the panel's `.darkAqua` lesson.
            .environment(\.decryptFeedback, decryptFeedback)
            .environment(\.signalGlassAllowed, !classicLook)
            .environment(\.phoneOutbox, outbox)
            .preferredColorScheme(.dark)
            .background(Theme.bg)
            // A widget tap or any `bobphone://<tab>` link parks the tab in
            // the router's slot; `ContentView` applies it post-unlock, so
            // the Face-ID gate stays in front of everything a link can aim.
            .onOpenURL { url in
                // How the app was opened: the link's quiet `from` label.
                PhoneAnalytics.shared.noteEntry(FleetLinks.entry(of: url))
                PhoneRouter.shared.open(url)
            }
            .onChange(of: scenePhase) { _, phase in
                if phase != .active { decryptFeedback.cancel() }
                switch phase {
                case .active:
                    // Adopt a Lock Screen card the last run left up before
                    // the first poll can request a second one.
                    LiveActivityController.shared.adoptExisting()
                    // The line comes up while Face ID runs; nothing is
                    // sent on it until the unlock's `wake()`.
                    client.prewarm()
                    Task {
                        await lock.unlock()
                        if !lock.unlocked { client.abandonPrewarm() }
                        if lock.unlocked {
                            // In front and unlocked: the open screen's clock
                            // starts, and a return from the background is
                            // one opening.
                            PhoneAnalytics.shared.setForeground(true)
                            PhoneAnalytics.shared.appOpened()
                        }
                    }
                    // Opening the app supersedes the badge — the screen is
                    // now the truth — and is also the re-registration
                    // nudge: iOS rotates push tokens whenever it likes, and
                    // a >24h-old send is retried here.
                    PushRegistrar.shared.clearBadge()
                    PushRegistrar.shared.ensure(record: pairing.record)
                case .inactive:
                    // Above the carve-outs on purpose: the flush is
                    // idempotent, and a consent alert that later turns into
                    // a real backgrounding must not be the one path where
                    // the half-typed card was never written.
                    outbox.flushDraftNow()
                    // And where the person was, for the same reason.
                    place.flushNow()
                    client.chatDrafts.flushNow()
                    client.flushMagpieRecent()
                    // The open screen closes and the usage notes are written,
                    // for the same reason.
                    PhoneAnalytics.shared.setForeground(false)
                    // The app-switcher snapshot is taken at `.inactive`, so
                    // leaving the fleet on screen there is a Face ID bypass.
                    // Skip only while the app's own unlock sheet is up
                    // (`busy`) or the pairing camera is showing — neither is
                    // fleet/board data. A system consent alert (microphone,
                    // speech — and the first notification-permission ask,
                    // which PushRegistrar flags) also makes the scene
                    // inactive; locking there would unmount the composer and
                    // destroy a half-typed card, or demand a second Face ID
                    // right after Allow. The fourth is the Face ID / passcode
                    // sheet in front of a write from away
                    // (`RemoteAuth.prompting`): it covers the screen for its
                    // own lifetime, and locking under it unmounted the card
                    // or agent the press was made on and then asked a second
                    // time on `.active`. It also means the lock — and so
                    // `RemoteAuth.reset()` — does not run during the prompt,
                    // so the 300-second grace that prompt just granted
                    // survives it. Intended. The residual is the same one the
                    // consent alerts already carry: the snapshot taken at
                    // `.inactive` can hold fleet or board content behind the
                    // system sheet. It is bounded because `.background` below
                    // locks unconditionally, with no carve-outs at all.
                    // The screen locks; the poller does **not** stop. A
                    // Control Centre pull, a banner tap or the Face ID sheet
                    // itself all pass through `.inactive`, and stopping here
                    // made every glance cost a re-prompt *and* a reconnect
                    // (4 s at home, up to 30 s through the mailbox). What
                    // the snapshot bypass needs is the lock screen in front
                    // of the fleet, which the lock alone provides; the radio
                    // stays on until `.background` below.
                    let scannerUp = lock.unlocked && pairing.record == nil
                    let consenting = DictationEngine.shared.requestingConsent
                        || PushRegistrar.shared.requestingConsent
                        || RemoteAuth.shared.prompting
                        || CameraAsk.shared.requestingConsent
                    if !lock.busy && !scannerUp && !consenting {
                        // Held presses that go through `enqueue` or
                        // `enqueueHeld` are written down on the unlock still
                        // in force, then the lock and its reset follow.
                        // Where nothing locks, nothing is flushed here.
                        RemoteAuth.whileLeaving {
                            VerdictHold.shared.flush()
                            VerdictHold.answers.flush()
                            ChatAnswerHold.shared.flush()
                            LookPresses.shared.flush()
                        }
                        client.chatDrafts.flushNow()
                        outbox.locking = true
                        PhoneRouter.shared.forgetSheets()
                        lock.lock()
                    }
                case .background:
                    // A held press goes now: the hold's timer would pause
                    // here and leave the agent blocked until next open.
                    RemoteAuth.whileLeaving {
                        VerdictHold.shared.flush()
                        VerdictHold.answers.flush()
                        ChatAnswerHold.shared.flush()
                        LookPresses.shared.flush()
                    }
                    // Strictly before the lock below, which tears the whole
                    // hierarchy down and takes the composer's `@State` with
                    // it. This ordering is the fix; the debounce is comfort.
                    outbox.flushDraftNow()
                    place.flushNow()
                    client.chatDrafts.flushNow()
                    client.flushMagpieRecent()
                    PhoneAnalytics.shared.setForeground(false)
                    PhoneAnalytics.shared.backgrounded()
                    DictationEngine.shared.stop(.system)
                    outbox.locking = true
                    PhoneRouter.shared.forgetSheets()
                    lock.lock()
                    // The lock is unconditional, as before. The poller is
                    // paused, not stopped: `suspend()` stamps the departure
                    // and lands the counters, the loop polls nothing while
                    // departed and stops itself past `BackgroundGrace.window`
                    // (five minutes), and the unlock gate below decides
                    // whether the return keeps it or starts fresh.
                    client.suspend()
                    // After the final summary publish: restart the widget's
                    // timeline so its dim clock counts from this departure,
                    // not from the last throttled reload.
                    client.flushWidgetReload()
                    // And book the tile's next check-in without us.
                    if pairing.record != nil { BackgroundRefresh.schedule() }
                @unknown default:
                    break
                }
            }
            .onAppear { [client, pairing, outbox] in
                // The registrar borrows the client's transport (the quiet
                // LAN-then-relay route) for every send; wired once, here.
                PushRegistrar.shared.client = client
                // The one trigger the queue rides. Remember what the board
                // offers so a card can be written out of reach, then take
                // whatever is waiting — silently, pressing nothing.
                client.onLive = {
                    outbox.remember(board: client.snapshot.board)
                    // The cache stamps what the board just listed and drops
                    // what it no longer carries; the delta sweep then asks
                    // only for the cards whose change number moved. An
                    // unchanged board sends nothing at all.
                    client.cardCache.remember(board: client.snapshot.board)
                    // A planned idea the Mac now has leaves its draft.
                    outbox.settleDraft(receipts: client.receipts.receipts,
                                       cards: client.snapshot.board.cards)
                    Task { await outbox.sync(using: client) }
                    // The cache's own sweep and the receipt flush ride the
                    // same trigger in their own task, so neither can hold
                    // the outbox's send behind it.
                    Task {
                        await client.cardCache.sync(using: client)
                        // Presses still in `sent` when the app came back,
                        // replayed once each under their original token.
                        await client.flushReceipts()
                    }
                }
                // A poll answered on one of the spare addresses is kept, so
                // the phone heals across a Wi-Fi or VPN change without being
                // paired again. `promote` publishes `record`, which the
                // `onChange` below restarts the client on; its own
                // same-address guard is what stops that becoming a loop.
                client.onPromote = { host in pairing.promote(host: host) }
                // And where home moved to: the Mac's live addresses ride the
                // snapshot, which the relay carries too — so a phone that can
                // only hear the relay learns its way back onto the LAN. Additive,
                // and silent when it has nothing new, so this is no loop either.
                client.onHosts = { hosts in pairing.learnHosts(hosts) }
                // The sealed-frame counters land in the Keychain through
                // this pair: the client throttles (once a minute, plus a
                // flush on stop), the store writes without publishing, and
                // the channel is rebuilt from the Keychain's own numbers so
                // a relaunch never rewinds a counter it already spent. The
                // token rides along so the store can refuse counters from a
                // pairing that is no longer the record's own.
                client.onCounters = { token, send, recv in
                    pairing.persistCounters(token: token, send: send, recv: recv)
                }
                client.storedCounters = { pairing.storedCounters() }
                // The home channel's own pair, same discipline.
                client.onHomeCounters = { token, send, recv in
                    pairing.persistHomeCounters(token: token, send: send,
                                                recv: recv)
                }
                client.storedHomeCounters = { pairing.storedHomeCounters() }
                // The relay's pass, delivered on a home check-in: the same
                // token-guarded, never-publishing discipline as the counters.
                client.onRelayPass = { token, pass in
                    pairing.persistRelayPass(token: token, pass: pass)
                }
                client.storedRelayPass = { pairing.storedRelayPass() }
                // The live line's address, collected the same way.
                client.onSocketAddress = { token, address in
                    pairing.persistSocketAddress(token: token, address: address)
                }
                client.storedSocketAddress = { pairing.storedSocketAddress() }
            }
            .onChange(of: lock.unlocked) { _, unlocked in
                decryptFeedback.cancel()
                if unlocked {
                    // Keychain read happens only after the gate succeeds, and
                    // so is the outbox's own read: it is a protected file
                    // holding the person's own words.
                    pairing.load()
                    outbox.load()
                    // The two new stores are protected files too — the
                    // person's own words, and a record of their presses —
                    // so they are read behind the same gate, beside the
                    // outbox and never before it.
                    client.cardCache.load()
                    client.conversationCache.load()
                    client.receipts.load()
                    client.heldPicture.load()
                    client.magpieStore.load()
                    client.notificationLog.load()
                    place.load()
                    // The draft is on disk again; if it was on screen when
                    // the app went away, ask for it back.
                    outbox.armResumeIfNeeded()
                    if let record = pairing.record {
                        PhoneRouter.shared.pair(token: record.token)
                        // The saved place is stamped like the router's slot;
                        // adopted before it is armed, so another Mac's
                        // place is never applied, even once.
                        place.adopt(identity: pairingIdentity(token: record.token))
                        place.arm()
                        // After `pair`, so the token the buzzes are filed
                        // under is the current pairing's; after `load`, so
                        // what was banked before the gate joins the file
                        // rather than replacing it.
                        client.absorbBankedNotifications(token: record.token)
                        // Back from `.inactive` (no departure stamped) or
                        // from a short `.background`: keep the running
                        // poller — `start` would cancel the check-in in
                        // flight, drop the digest and begin again at attempt
                        // zero. Back later, or with nothing running: a fresh
                        // session, as before.
                        switch BackgroundGrace.verdict(departedAt: client.departedAt,
                                                       now: Date(), alive: client.isPolling) {
                        case .keep: client.wake()
                        case .restart: client.start(record: record)
                        }
                        // The unlock is also a registration nudge, kept for
                        // the cold launch: there `.active` fired before the
                        // face check with no record on the client, so its
                        // `ensure` had no transport — this one does. After a
                        // short background the record survives and the
                        // `.active` `ensure` may already have a transport,
                        // which is harmless: `ensure` is throttled by its
                        // own >24h stamp, so neither is a send per unlock.
                        PushRegistrar.shared.ensure(record: record)
                    } else {
                        // Provably unpaired, behind the gate: whatever the
                        // delegate or a tray read banked since the un-pair
                        // (an old Mac keeps pushing until its own un-pair;
                        // the goodbye path unregisters nothing) is dropped
                        // here, or the next pairing's first drain would
                        // file it under the new token. Not a guard inside
                        // `bank`: the cold launch's `.active` runs before
                        // `pairing.load()`, so the registrar has no record
                        // yet when the tray is read, and a refusal there
                        // would lose the tray itself.
                        PushRegistrar.shared.forgetBanked()
                        place.forget()
                    }
                }
                // Locking stops nothing here: `.background` pauses the
                // poller and the poller stops itself past the grace.
            }
            .onChange(of: pairing.record) { old, record in
                if record == nil { decryptFeedback.cancel() }
                if let record, lock.unlocked {
                    PhoneRouter.shared.pair(token: record.token)
                    // A pairing made or changed while unlocked: places are
                    // stamped with it from now on, another Mac's dropped.
                    place.adopt(identity: pairingIdentity(token: record.token))
                    // The unlock gate's `load()` re-publishes the Keychain's
                    // copy, whose counters `suspend()` moved at
                    // `.background`; a record that differs from the last
                    // one in its counters alone is the same pairing, and a
                    // `start` on it would undo the gate's `wake()`. A
                    // changed address or key still restarts, as before.
                    if !BackgroundGrace.keepsPoller(old: old?.identity,
                                                    new: record.identity,
                                                    polling: client.isPolling) {
                        client.start(record: record)
                    }
                } else {
                    client.stop()
                }
                // The moment pairing lands is the first moment a permission
                // dialog makes sense — there is now somebody to buzz.
                PushRegistrar.shared.ensure(record: record)
            }
        }
    }
}

/// The pairing a saved place belongs to: SHA-256 hex of the token, the same
/// identity `PhoneRouter.pair(token:)` stamps its slot with. Never the token.
private func pairingIdentity(token: String) -> String {
    SHA256.hash(data: Data(token.utf8)).map { String(format: "%02x", $0) }.joined()
}

extension PairingRecord {
    /// Everything but the four counters — what `.onChange(of: pairing.record)`
    /// compares through `BackgroundGrace.keepsPoller`. The one bridge from
    /// the record to the Foundation-only rule.
    var identity: BackgroundGrace.PairingIdentity {
        BackgroundGrace.PairingIdentity(
            token: token, host: host, hosts: hosts, port: port,
            deviceId: deviceId, relayKey: relayKey, relayURL: relayURL,
            homeKey: homeKey, homeKeyCrossedInClear: homeKeyCrossedInClear)
    }
}

/// Ends an open search before the whole app is swapped off the screen (a
/// lock, an un-pair). `test_phone_glance.py` pins the order at both callers.
@MainActor
enum SearchTeardown {
    static func end() {
        let open = UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }
            .flatMap(\.windows)
            .compactMap(\.rootViewController)
            .flatMap { activeSearches(under: $0) }
        UIView.performWithoutAnimation {
            for search in open { search.isActive = false }
        }
    }

    /// Every entry of a navigation stack, not only the top one: a pushed
    /// reader sits above Search. Only those entries are asked for a
    /// `navigationItem`, which is created on first read.
    private static func activeSearches(under controller: UIViewController) -> [UISearchController] {
        var found: [UISearchController] = []
        if let stack = controller as? UINavigationController {
            found = stack.viewControllers
                .compactMap { $0.navigationItem.searchController }
                .filter(\.isActive)
        }
        return found + controller.children.flatMap { activeSearches(under: $0) }
    }
}

@MainActor
final class LockGate: ObservableObject {
    @Published var unlocked = false
    @Published var busy = false
    @Published var error = ""
    /// Stepped by every `lock()`. An unlock captures it before its sheet
    /// and commits only if no lock came in between: a Face ID that resolves
    /// after the app went to the background must not unlock it, nor grant
    /// the away writes (security review, 25 Sep 2026).
    private var epoch = 0

    func lock() {
        epoch += 1
        PhoneRouter.shared.lock()
        // Removing the app's tree with a search still open crashes UIKit
        // ("Tried to invalidate an assertion that is already invalid"), so
        // the search ends first, in this same turn: the lock must not wait.
        SearchTeardown.end()
        unlocked = false
        error = ""
        // A locked phone's next opening asks again, and the writes' grant
        // must not outlive the person putting the phone down.
        RemoteAuth.shared.reset()
    }

    func unlock() async {
        if unlocked { return }
        busy = true
        error = ""
        defer { busy = false }
        let context = LAContext()
        var reasonError: NSError?
        guard context.canEvaluatePolicy(.deviceOwnerAuthentication, error: &reasonError) else {
            error = reasonError?.localizedDescription ?? "No passcode is set."
            unlocked = false
            return
        }
        let started = epoch
        do {
            let answered = try await context.evaluatePolicy(
                .deviceOwnerAuthentication,
                localizedReason: "Unlock Dark Army to see your Mac.")
            // Locked meanwhile, or already behind the lock screen: the
            // answer is stale, and the next opening asks again.
            let ok = answered && epoch == started
                && UIApplication.shared.applicationState != .background
            unlocked = ok
            // The opening's face covers the away writes too: one Face ID
            // per opening, until `lock()` resets it.
            if ok { RemoteAuth.shared.grantForSession() }
            if !ok { error = "Unlock cancelled." }
        } catch {
            unlocked = false
            self.error = "Unlock cancelled."
        }
    }
}

struct LockedView: View {
    let busy: Bool
    let error: String
    let retry: () -> Void

    var body: some View {
        LookScrollPage {
            VStack(spacing: Look.Size.gap) {
                BrandMark(size: 92)
                Text("Dark Army")
                    .lookFont(.headline)
                    .foregroundStyle(Look.text)
                    .accessibilityAddTraits(.isHeader)
                Text("Locked")
                    .lookFont(.body)
                    .foregroundStyle(Look.muted)
                if !error.isEmpty {
                    Text(error)
                        .lookFont(.detail)
                        .foregroundStyle(Look.danger)
                        .multilineTextAlignment(.center)
                        .fixedSize(horizontal: false, vertical: true)
                }
                LookVerbButton(verb: LookVerb(id: "unlock", title: busy ? "Unlocking" : "Unlock",
                                              symbol: Self.symbol, role: .main,
                                              // Mid-press the words say only that it is asking.
                                              spoken: busy ? "Waiting for Face ID" : "Unlock",
                                              action: retry), wide: true)
                    .disabled(busy)
                    .padding(.top, Look.Size.gap)
            }
            .padding(Look.Size.edge * 1.5)
            .lookGlass(in: RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous))
            .padding(Look.Size.edge * 1.5)
        }
        .decryptSurface("locked")
    }

    /// The symbol of the phone's own way of unlocking.
    static var symbol: String {
        let context = LAContext()
        _ = context.canEvaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, error: nil)
        switch context.biometryType {
        case .faceID: return "faceid"
        case .touchID: return "touchid"
        default: return "lock.open"
        }
    }
}

/// The tabs, named so a banked draft can say which one it was written
/// on. Raw values are persisted in `draft.json`; a value an older build does
/// not know reads back as its first tab. The bar holds Dashboard, Chief,
/// Board, Agents (`fleet`) and Search; where each word lands is
/// `PhoneLanding`'s table. The Needs you list is one press inside the
/// Dashboard, and `needs` — a stored draft's tab, the widget's link, a buzz —
/// lands on it.
enum PhoneTab: String, CaseIterable, Hashable {
    case dashboard, fleet, board, chief, menu
    /// The leads' chat is pushed over Agents; the value stays so a draft, a
    /// link or a jump naming `comm` still lands. Like `menu`, never a tab item.
    case comm
    case search

    /// The tab a fresh launch opens, and where a saved place naming no tab
    /// this build knows lands: the first one on the bar.
    static let launch: PhoneTab = .dashboard

    /// A tab as a draft or a deep link spells it. `PhoneTab(rawValue:)` is
    /// tried first, so `comm` is matched before the Menu's sections. Usage
    /// was a tab of its own until the Menu gathered it, so the widget's
    /// `bobphone://usage` still lands — on the Menu — and any other menu
    /// section's name does too, and a retired section's name lands on the
    /// tab that now holds what it named (`retired`). Anything else is `nil`.
    init?(stored raw: String) {
        if let tab = PhoneTab(rawValue: raw) {
            self = tab
        } else if let home = Self.retired[raw] {
            self = home
        } else if MenuSection(rawValue: raw) != nil {
            self = .menu
        } else {
            return nil
        }
    }

    /// Menu sections that are gone but whose words a Mac still sends: the
    /// Lock Screen card's `bobphone://review?run=` link (a run waiting on
    /// picks, listed under Needs you) and the `worktrees` buzz (a card's
    /// merge stopped on a conflict, drawn on its Done card).
    static let retired: [String: PhoneTab] = ["needs": .dashboard, "review": .dashboard,
                                              "worktrees": .board]
}

struct ContentView: View {
    @ObservedObject var client: PhoneClient
    @ObservedObject var pairing: PairingStore
    @ObservedObject var outbox: OutboxStore
    /// A notification tap or widget link's pending tab. This view only
    /// exists behind the Face-ID gate, so consuming the slot here is what
    /// keeps the gate in front of every deep link.
    @ObservedObject private var router = PhoneRouter.shared
    /// Where the person was; applied once per unlock, behind the gate.
    @ObservedObject private var place = PhonePlaceStore.shared

    /// Bound so a resumed draft can bring its own tab to the front.
    @State private var selectedTab: PhoneTab = .launch
    /// The tab whose stack shows the Menu, `nil` while it is closed: one
    /// Menu at a time.
    @State private var menuHost: PhoneTab?
    /// The section open on the Menu, `nil` for the Menu itself.
    @State private var menuOpen: MenuSection?
    /// Settings, pushed from the Menu.
    @State private var menuSettings = false
    /// The leads' chat, pushed over Agents.
    @State private var leadsOpen = false
    /// The Scout Agent's or the Delivery Agent's page, pushed over Agents.
    @State private var standingOpen: StandingAgent?
    /// Whether Catch up is pushed on Agents.
    @State private var catchUpOpen = false
    /// The lead whose chat is pushed, `""` for the main one. Not saved.
    @State private var leadTab = ""
    /// Agents shows only the agents with a terminal. Not saved.
    @State private var terminalsOnly = false
    /// The section a landing is about to open, one turn after the Menu.
    @State private var menuPending: MenuSection?
    /// The page under Your Mac a landing asked for, taken by that page.
    @State private var macPart: String?
    @Environment(\.phoneClassicTabs) private var forcedOldBar
    @StateObject private var sheets = PhoneSheetRouter()
    /// The lost pairing's sheet (`UnpairedSheet`).
    @StateObject private var unpaired = UnpairedPresenter()
    /// The one project choice every tab reads (`ProjectChoice.swift`).
    @StateObject private var projectChoice = PhoneProjectChoice()
    /// A restored sheet trail waiting for a picture to match it against —
    /// the held one or the first live one. Resolving against an empty
    /// snapshot would call every subject gone.
    @State private var pendingTrail: [PhonePlace.Entry]?
    /// The tab and section the saved place put on screen, while its trail
    /// still waits: the person moving off them first drops the trail.
    @State private var placeLanding: PlaceLanding?

    private struct PlaceLanding: Equatable {
        var tab: PhoneTab
        var section: MenuSection?
    }

    /// What the Menu shows, watched as one.
    private struct MenuState: Equatable {
        var host: PhoneTab?
        var open: MenuSection?
        var settings: Bool
    }

    private var menuState: MenuState {
        MenuState(host: menuHost, open: menuOpen, settings: menuSettings)
    }

    /// Whether the Menu is what the person sees.
    private var menuInFront: Bool { menuHost == selectedTab }

    /// The screen in front, as the usage notes name it: the Menu counts only
    /// while its host tab is the one showing.
    private struct FrontScreen: Equatable {
        var tab: String
        var menu: String?
    }

    private var frontScreen: FrontScreen {
        FrontScreen(tab: menuInFront ? PhoneTab.menu.rawValue : selectedTab.rawValue,
                    menu: menuInFront ? menuOpen?.rawValue : nil)
    }

    // `body` is split into small stages on purpose: one long modifier chain
    // failed the release archive on CI with "unable to type-check this
    // expression in reasonable time" twice (12 and 13 Dec 2026) while it
    // passed on a fast Mac. Each stage below is its own expression; keep
    // every stage under about eight modifiers, add a new watcher to the
    // stage it belongs to or to a new one, and never fold them back
    // together. `host/tests/test_phone_main_screen_stages.py` holds each
    // stage to its budget, so the host suite fails before an archive does.
    var body: some View {
        placeWatchers
            .sheet(item: sheetBinding,
                   onDismiss: { PhoneRouter.shared.sheetGone(PhoneRouter.sharedSheet) }) { _ in
                PhoneSheetFrame(client: client, outbox: outbox)
                    .phoneSheets(sheets)
                    .environmentObject(projectChoice)
                    .onScreen(as: PhoneRouter.sharedSheet) { [sheets] in sheets.close() }
            }
            .phoneSheets(sheets)
            // The lost pairing, once, over whatever is in front.
            .onChange(of: client.status == .unpaired, initial: true) { sayUnpaired() }
            .onDisappear { unpaired.forget() }
    }

    private func sayUnpaired() {
        unpaired.update(unpaired: client.status == .unpaired, connectAgain: forget)
    }

    /// The sheet router's presentation as a binding, named so `body` does
    /// not type-check two closures inside its chain.
    private var sheetBinding: Binding<PhoneSheetRouter.Presentation?> {
        Binding(get: { sheets.presentation }, set: { if $0 == nil { sheets.close() } })
    }

    /// Stage one: the arrival.
    private var arrivalWatchers: some View {
        tabs
        // One arrival, in order: the saved place first (it steps aside when
        // anything below is waiting), then the draft's own tab — whose root
        // answers the same signal by pushing the composer — then the tab a
        // notification tap or widget link asked for. All post-unlock, never
        // by the tap itself.
        .onAppear {
            place.compose = { currentPlace() }
            PhoneAnalytics.shared.resetContext(tab: selectedTab.rawValue)
            projectChoice.sync(board: client.snapshot.board)
            applyPlace()
            applyResumeTab()
            applyPendingTab()
        }
        .onDisappear { place.compose = nil }
        // A verb that later went through, from any screen, ends its refusal.
        .onReceive(client.receipts.$receipts) { AgentPresses.shared.retire($0) }
        .onChange(of: place.armSignal) { applyPlace() }
    }

    /// Stage one, second half: the snapshot's and the router's watchers.
    private var snapshotWatchers: some View {
        arrivalWatchers
        // The one write-back of the shared project choice: a project the Mac
        // no longer lists is forgotten, and a pressed show or hide the board
        // now reports is no longer pending.
        .onChange(of: client.snapshot.board.projects) { projectChoice.sync(board: client.snapshot.board) }
        .onChange(of: client.snapshot.board.addableProjects) { projectChoice.sync(board: client.snapshot.board) }
        .onChange(of: client.snapshot.generatedAt) { applyPlaceTrailIfReady() }
        .onChange(of: client.snapshot.generatedAt) { pruneAgentPages() }
        .onChange(of: client.snapshot.generatedAt) { openPendingAgent(front: selectedTab) }
        // A card a later read brings (the Done archive, the left-out cards).
        .onChange(of: client.snapshot.board.cards.count) { openPendingAgent(front: selectedTab) }
        .onChange(of: outbox.resumeSignal) { applyResumeTab() }
        .onChange(of: router.signal) { applyPendingTab() }
    }

    /// Stage two: the place moves.
    private var placeWatchers: some View {
        snapshotWatchers
        // The place moves: kept in memory at once, on disk after a pause,
        // and flushed whole at the lock.
        .onChange(of: selectedTab) { dropWaitingTrailIfMoved(); stashPlace() }
        // A tab change retires the Mac's last refusal of a project show or hide.
        .onChange(of: selectedTab) { projectChoice.clearRefusal() }
        .onChange(of: menuState) { menuMoved() }
        .onChange(of: leadsOpen) { stashPlace() }
        .onChange(of: catchUpOpen) { stashPlace() }
        .onChange(of: frontScreen) {
            PhoneAnalytics.shared.setTab(frontScreen.tab)
            PhoneAnalytics.shared.setMenu(frontScreen.menu)
        }
        .onChange(of: sheets.stack) { stashPlace() }
    }

    private var tabs: some View {
        Group {
            if #available(iOS 26, *), !forcedOldBar {
                liquidTabs
            } else {
                classicTabs
            }
        }
        .environmentObject(projectChoice)
        .tint(Theme.phosphor)
        .signalTabBarBackground()
    }

    /// iOS 26 and later: search is the system's own button beside the bar.
    /// The badge is on the Dashboard, where the count's list is.
    @available(iOS 26, *)
    private var liquidTabs: some View {
        TabView(selection: $selectedTab) {
            Tab("Dashboard", systemImage: "square.grid.2x2", value: PhoneTab.dashboard) {
                dashboardPage
            }
            .badge(client.needsYouCount)
            Tab(ChiefAgent.tabLabel, systemImage: ChiefAgent.tabSymbol, value: PhoneTab.chief) {
                chiefPage
            }
            Tab("Board", systemImage: "rectangle.split.3x1", value: PhoneTab.board) {
                boardPage
            }
            Tab("Agents", systemImage: "person.2", value: PhoneTab.fleet) {
                agentsPage
            }
            Tab("Search", systemImage: "magnifyingglass", value: PhoneTab.search, role: .search) {
                searchPage
            }
        }
        .tabViewSearchActivation(.searchTabSelection)
    }

    /// Before iOS 26: search is an ordinary fifth tab.
    private var classicTabs: some View {
        TabView(selection: $selectedTab) {
            dashboardPage
                .tabItem { Label("Dashboard", systemImage: "square.grid.2x2") }
                .badge(client.needsYouCount)
                .tag(PhoneTab.dashboard)
            chiefPage
                .tabItem { Label(ChiefAgent.tabLabel, systemImage: ChiefAgent.tabSymbol) }
                .tag(PhoneTab.chief)
            boardPage
                .tabItem { Label("Board", systemImage: "rectangle.split.3x1") }
                .tag(PhoneTab.board)
            agentsPage
                .tabItem { Label("Agents", systemImage: "person.2") }
                .tag(PhoneTab.fleet)
            searchPage
                .tabItem { Label("Search", systemImage: "magnifyingglass") }
                .tag(PhoneTab.search)
        }
    }

    /// First, and where a fresh launch opens: the headline, the tiles and the
    /// Map, the full Needs you list one press in (`DashboardView.swift`).
    private var dashboardPage: some View {
        page(.dashboard) { DashboardView(client: client) }
    }

    /// The Chief Agent's conversation drawn as a chat (`ChiefAgent.swift`).
    private var chiefPage: some View {
        page(.chief) { CommView(client: client, selected: selectedTab == .chief, chief: true) }
    }

    private var boardPage: some View {
        page(.board) { BoardView(client: client, outbox: outbox) }
    }

    /// The `fleet` tab, labelled Agents: every link and saved place says
    /// `fleet`.
    private var agentsPage: some View {
        page(.fleet) {
            FleetView(client: client, terminalsOnly: $terminalsOnly,
                      openLeads: { tab in
                          leadTab = tab
                          leadsOpen = true
                      },
                      openStanding: { standingOpen = $0 },
                      openBoard: { selectedTab = .board },
                      catchUpOpen: $catchUpOpen)
                .modifier(LeadsPush(open: $leadsOpen, tab: leadTab, client: client,
                                    front: selectedTab == .fleet))
                .modifier(StandingPush(open: $standingOpen, client: client,
                                       front: selectedTab == .fleet,
                                       askChief: { selectedTab = .chief }))
        }
    }

    private var searchPage: some View {
        NavigationStack {
            SearchView(client: client)
        }
        .signalTabBarGround()
        .environment(\.decryptActive, selectedTab == .search && sheets.top == nil)
    }

    private func page<Content: View>(_ tab: PhoneTab,
                                     @ViewBuilder content: @escaping () -> Content) -> some View {
        NavigationStack {
            PhoneTabRoot(tab: tab, client: client, pairing: pairing, outbox: outbox,
                         onForget: forget, menuShown: menuShown(on: tab),
                         onMask: { toggleMenu(on: tab) },
                         menu: { menuPage(on: tab) }, content: content)
        }
        .signalTabBarGround()
        .environment(\.decryptActive, selectedTab == tab && sheets.top == nil)
    }

    private func menuPage(on tab: PhoneTab) -> MenuView {
        MenuView(client: client, pairing: pairing, outbox: outbox, onForget: forget,
                 open: $menuOpen, settings: $menuSettings, front: $selectedTab,
                 host: tab, close: { closeMenu() }, part: $macPart)
    }

    // MARK: - the Menu

    private func menuShown(on tab: PhoneTab) -> Binding<Bool> {
        Binding(get: { menuHost == tab },
                set: { if !$0, menuHost == tab { closeMenu() } })
    }

    /// The mask: opens the Menu over this tab, pressed again closes it.
    private func toggleMenu(on tab: PhoneTab) {
        let open = menuHost != tab
        closeMenu()
        if open { menuHost = tab }
    }

    private func closeMenu() {
        menuHost = nil
        menuOpen = nil
        menuSettings = false
        menuPending = nil
        macPart = nil
        projectChoice.open[.menu] = nil
    }

    /// The Menu over `tab`, with a section or Settings open on it.
    private func openMenu(section: MenuSection?, part: String = "", settings: Bool,
                          over tab: PhoneTab) {
        let wanted = section == .yourMac ? part : nil
        let host = PhoneLanding.hosts.contains(tab.rawValue) ? tab : .dashboard
        selectedTab = host
        if menuHost == host {
            macPart = wanted
            menuOpen = section
            menuSettings = settings
            return
        }
        closeMenu()
        menuHost = host
        menuPending = section
        // A turn later: never two pushes in one update.
        Task { @MainActor in
            guard menuHost == host else { return }
            menuPending = nil
            macPart = wanted
            menuOpen = section
            menuSettings = settings
        }
    }

    /// Where `PhoneLanding` said to go. The Menu closes before a tab changes.
    private func apply(_ spot: PhoneLanding.Spot) {
        let tab = spot.tab.flatMap(PhoneTab.init(rawValue:))
        // A landing on the leads opens the main one.
        leadTab = ""
        leadsOpen = spot.agents == "comm"
        catchUpOpen = spot.agents == "catchup"
        if spot.agents == "terminals" { terminalsOnly = true }
        if spot.menu {
            openMenu(section: MenuSection(rawValue: spot.section), part: spot.part,
                     settings: spot.settings,
                     over: tab ?? selectedTab)
        } else {
            closeMenu()
            selectedTab = tab ?? .launch
            if spot.connection { router.showConnection() }
        }
    }

    private func menuMoved() {
        dropWaitingTrailIfMoved()
        place.noteProfile(menuSettings, on: PhoneTab.menu.rawValue)
        stashPlace()
    }

    /// The saved place, taken once: the tab and the Menu section at once,
    /// the sheet trail when there is a picture to match it against.
    private func applyPlace() {
        guard !PhonePlaceRules.wins(pendingTab: router.pendingTab != nil,
                                    pendingReceipt: router.pendingReceipt != nil,
                                    composerResume: outbox.resumeTab != nil) else {
            place.setAside()
            return
        }
        guard var saved = place.take() else { return }
        PhoneAnalytics.shared.arrive(.restore)
        // A build before this one saved Catch up as a sheet.
        if let first = saved.trail.first,
           PhoneLanding.isCatchUpSheet(kind: first.kind, key: first.key) {
            saved.trail.removeFirst()
            saved.tab = PhoneTab.fleet.rawValue
            saved.menuSection = "catchup"
        }
        apply(PhoneLanding.place(tab: saved.tab, section: saved.menuSection,
                                 push: saved.push, menuHost: saved.menuHost,
                                 sections: Set(MenuSection.allCases.map(\.rawValue))))
        pendingTrail = saved.trail.isEmpty ? nil : saved.trail
        placeLanding = PlaceLanding(tab: selectedTab, section: menuOpen ?? menuPending)
        applyPlaceTrailIfReady()
    }

    /// A trail still waiting for a picture never pops open over a tab or a
    /// section the person has moved to meanwhile; its typed text is kept.
    private func dropWaitingTrailIfMoved() {
        guard let trail = pendingTrail, let landing = placeLanding,
              landing != PlaceLanding(tab: selectedTab, section: menuOpen ?? menuPending)
        else { return }
        place.keepDrafts(of: trail)
        pendingTrail = nil
        placeLanding = nil
    }

    /// Forget remembered agent pages the Mac no longer lists. Never on the
    /// empty placeholder picture, which lists nobody.
    private func pruneAgentPages() {
        guard client.snapshot.generatedAt != 0 else { return }
        place.prunePages(keeping: Set(client.snapshot.agents.all.map(\.sessionId)))
    }

    /// Reopen the saved trail up to the first rung whose subject the picture
    /// no longer lists. A trail the person already replaced by opening a
    /// sheet keeps only its typed text.
    private func applyPlaceTrailIfReady() {
        guard let trail = pendingTrail, client.snapshot.generatedAt != 0 else { return }
        pendingTrail = nil
        placeLanding = nil
        guard sheets.stack.isEmpty else {
            place.keepDrafts(of: trail)
            return
        }
        let snapshot = client.snapshot
        let cut = PhonePlaceRules.cut(trail,
                                      agents: Set(snapshot.agents.all.map(\.sessionId)),
                                      cards: Set(snapshot.board.cards.map(\.id)))
        var rungs: [(PhoneSheet, PhonePlace.Entry)] = []
        var dropped = cut.dropped
        for (index, entry) in cut.kept.enumerated() {
            guard let sheet = PhoneSheet.fromPlace(entry, snapshot: snapshot) else {
                dropped = cut.kept[index...].map { ($0, "not resolved") } + dropped
                break
            }
            rungs.append((sheet, entry))
        }
        place.noteDropped(dropped)
        place.keepDrafts(of: dropped.map(\.0))
        if !rungs.isEmpty { sheets.restore(rungs) }
    }

    /// Where the person is now, for the store's `compose` and its stash.
    private func currentPlace() -> PhonePlace {
        // While the Menu is in front it is saved as the `menu` tab, so an
        // older build still restores it, with the tab it stands on.
        let menu = menuInFront
        let section = menu ? (menuOpen ?? menuPending)?.rawValue ?? "" : ""
        let settings = menu && place.profileShowing(on: PhoneTab.menu.rawValue)
        return PhonePlace(pairing: place.identity,
                          tab: menu ? PhoneTab.menu.rawValue : selectedTab.rawValue,
                          // The leads keep the section word they had, so an
                          // older build still opens a page.
                          menuSection: !menu && selectedTab == .fleet && leadsOpen
                              ? MenuSection.comm.rawValue
                              : !menu && selectedTab == .fleet && catchUpOpen
                                  ? "catchup" : section,
                          push: settings ? "profile" : "",
                          trail: pendingTrail ?? sheets.placeTrail(),
                          magpieLink: place.magpieLink,
                          menuHost: menu ? selectedTab.rawValue : "")
    }

    private func stashPlace() {
        place.stash(currentPlace())
    }

    private func applyResumeTab() {
        if let tab = outbox.resumeTab {
            // A banked draft that was on screen wins over the saved place.
            place.setAside()
            place.keepDrafts(of: pendingTrail ?? [])
            pendingTrail = nil
            selectedTab = tab
        }
    }

    private func applyPendingTab() {
        let asked = router.pendingTab
        if router.pendingTab != nil || router.pendingReceipt != nil {
            // A tap or a link wins over the saved place — even one already
            // restored, as `sheets.close()` / `sheets.route` below make it.
            place.setAside()
            place.keepDrafts(of: pendingTrail ?? [])
            pendingTrail = nil
            // The new idea's sheet would cover what was asked for; its
            // words are kept.
            if !router.arrivalIsCompose { router.closeSheet(PhoneRouter.ideaSheet) }
        }
        if let tab = router.take() {
            // A link or a notification asked for this tab; an in-app jump
            // has no label and reads as a tap.
            PhoneAnalytics.shared.arrive(PhoneAnalytics.shared.takeRouterArrival() ?? .tap)
            sheets.close()
            if let spot = router.takeLanding(for: tab) { apply(spot) }
        }
        if let route = router.pendingReceipt {
            PhoneAnalytics.shared.arrive(.notification)
            router.whenSheetGone(keeping: PhoneRouter.sharedSheet) { [sheets] in
                sheets.route(route)
            }
        }
        openPendingAgent(front: asked ?? selectedTab)
    }

    /// The widget's face: open that agent where the fleet lists it, asked
    /// again at each answer until one has come since the link. A session the
    /// fleet has forgotten opens nothing — the tab is already in front, which
    /// is the honest fallback.
    private func openPendingAgent(front: PhoneTab) {
        // A sheet the person opened meanwhile is not covered: the link ends.
        let clear = sheets.stack.isEmpty ? front : nil
        if let (agent, category) = router.takeSession(
            front: clear, heard: client.lastHeard, listed: {
                PhoneInbox.uniqueAgent(session: $0, agents: client.snapshot.agents)
            }) {
            router.whenSheetGone(keeping: PhoneRouter.sharedSheet) { [sheets] in
                sheets.show(.agent(agent, category))
            }
        }
        // A named card (the large widget's "Next up"), the same way.
        let heard = client.cardsStillLoading ? nil : client.lastHeard
        if let card = router.takeCard(front: clear, heard: heard, listed: { id in
            client.snapshot.board.cards.first { $0.id == id }
        }) {
            router.whenSheetGone(keeping: PhoneRouter.sharedSheet) { [sheets] in
                sheets.show(.card(card))
            }
        }
    }

    /// Stop the poller **before** clearing the record, so a pull-to-refresh
    /// on a screen being torn down cannot reach the Mac.
    private func forget() {
        // Capture the record and channel **before** `stop()` tears them
        // down: the record authenticates the unregister and the channel is
        // its away rung. The send runs behind the teardown, best-effort —
        // a forget pressed away from home is never held up, and the
        // Mac-side un-pair remains the authoritative kill for the buzzes.
        let teardown = client.pushTeardown()
        // The Lock Screen card goes with the pairing, and its token is
        // cleared on the same captured record, before `stop()` below.
        LiveActivityController.shared.endAll(unregistering: true)
        // Everything pairing-scoped goes with the pairing: the snapshot, the
        // bars, the card cache and the command receipts. Without this the
        // deliberate un-pair dropped less than an involuntary one did, and a
        // re-pair against another Mac read the old Mac's cards.
        client.forgetPairedState()
        client.stop()
        client.settleAfterForget()
        router.forget()
        projectChoice.forget()
        SearchTeardown.end()
        pairing.clear()
        // The write grace dies with the pairing it was granted under.
        RemoteAuth.shared.reset()
        if let teardown {
            Task { [client] in
                await PushRegistrar.shared.unregister(
                    record: teardown.record, channel: teardown.channel,
                    home: teardown.home, using: client)
            }
        }
    }
}

/// One tab's chrome: the shared top bar (`PhoneTopBar`), the page, scanlines
/// over the lot, and the Menu where this tab hosts it.
///
/// A struct instantiated once per tab rather than a method on `ContentView`,
/// because the navigation booleans must be **per-tab**: state held on
/// `ContentView` would be one switch shared by every stack, and setting it
/// would push the destination in every tab at once. A consequence, accepted:
/// `TabView` keeps inactive tabs' hierarchies alive, so two tabs can each
/// hold a mounted composer. The banked draft, by contrast, is **one slot for
/// the whole phone**: it records whichever composer stashed last, so
/// resuming into a second tab while the first is still mounted means two
/// views sharing one staging id. Accepted residual, last-writer-wins — and
/// strictly better than the old behaviour, where all four died at the first
/// lock.
struct PhoneTabRoot<Content: View>: View {
    /// Which tab this root is, so a banked draft can be reopened where it
    /// was written and so the composer can stamp its own tab on every stash.
    let tab: PhoneTab
    @ObservedObject var client: PhoneClient
    @ObservedObject var pairing: PairingStore
    @ObservedObject var outbox: OutboxStore
    let onForget: () -> Void
    /// Whether the Menu is pushed on this tab's stack (`ContentView`).
    let menuShown: Binding<Bool>
    /// The mask's press.
    let onMask: () -> Void
    let menu: () -> MenuView
    @ViewBuilder let content: () -> Content

    @ObservedObject private var router = PhoneRouter.shared
    /// The usage sheet, per tab like the composer.
    @State private var showingUsage = false
    /// The second press on the chosen project chip lands here as a push of
    /// the project screen, on the tab the press was made on only.
    @EnvironmentObject private var projectChoice: PhoneProjectChoice

    var body: some View {
        Group {
            if connecting {
                ClockReader(clock: client.clock) {
                    ConnectingView(
                        link: client.link,
                        sentence: client.lastError.isEmpty
                            ? "Could not reach the Mac." : client.lastError,
                        phase: client.phase,
                        onRetry: retryNow,
                        doorRefuses: client.doorRefuses,
                        onForget: onForget)
                }
            } else {
                content()
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Theme.bg)
        .overlay(ScanlineOverlay())
        .modifier(PhoneTopBar(tab: tab, answersSignals: true, client: client,
                              outbox: outbox, pairing: pairing, onForget: onForget,
                              onMask: onMask))
        // The shared bar replaces the system one on every tab root. The
        // pushed detail keeps its own, for the back button.
        .toolbar(.hidden, for: .navigationBar)
        // Programmatic navigation, registered on the tab's root content —
        // never inside a lazy container, which is the documented failure
        // mode of this API.
        .navigationDestination(isPresented: menuShown) { menu() }
        .navigationDestination(item: projectChoice.binding(for: tab)) { name in
            ProjectScreen(client: client, name: name)
        }
        .sheet(isPresented: $showingUsage,
               onDismiss: { router.sheetGone(PhoneRouter.usageSheet) }) {
            UsageSheet(client: client)
                .onScreen(as: PhoneRouter.usageSheet) { showingUsage = false }
        }
        // `TabView` mounts a never-visited tab lazily, so a root the link
        // brought forward first asks in `.onAppear`.
        .onAppear { applyUsage() }
        .onChange(of: router.usageSignal) { applyUsage() }
    }

    private func applyUsage() {
        if router.takeUsage(for: tab) {
            router.whenSheetGone(keeping: PhoneRouter.usageSheet) { showingUsage = true }
        }
    }

    /// A first connect, not a lost one: the status is still settling *and*
    /// no snapshot has ever landed.
    private var connecting: Bool {
        (client.status == .connecting || client.status == .idle)
            && client.snapshot.generatedAt == 0
    }

    /// `Retry now` on the connecting screen: one check-in at once. The poll
    /// loop keeps its own schedule; this only spends one extra poll.
    private func retryNow() {
        Task { await client.refreshNow() }
    }
}

private struct PhoneClassicTabsKey: EnvironmentKey {
    static let defaultValue = false
}

extension EnvironmentValues {
    /// Draws the tab bar iOS 17 and 18 get on any system, for the pictures
    /// (`TabsPicturesTests`); the app never sets it.
    var phoneClassicTabs: Bool {
        get { self[PhoneClassicTabsKey.self] }
        set { self[PhoneClassicTabsKey.self] = newValue }
    }
}

/// Redraws its content when the two clocks move, for a screen that reads one
/// of them but must not take the clock's ticks into the rest of its body.
struct ClockReader<Content: View>: View {
    @ObservedObject var clock: LinkClock
    @ViewBuilder let content: () -> Content

    var body: some View { content() }
}

extension PhoneRouter {
    /// Where the link just consumed lands. `open` keeps only the section a
    /// moved word names (Your Mac) and holds its page beside the Library's
    /// part, so that page is put back onto the spot here. An open Library
    /// takes its own part a turn later, so it never takes this one first.
    func takeLanding(for tab: PhoneTab) -> PhoneLanding.Spot? {
        let word = takeWord()
        let section = takeSection()
        var spot = PhoneLanding.link(word ?? section?.rawValue ?? tab.rawValue,
                                     sections: Set(MenuSection.allCases.map(\.rawValue)))
        if section == .yourMac, let part = takeLibraryPart() { spot?.part = part }
        return spot
    }
}
