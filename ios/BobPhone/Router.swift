import Foundation
import CryptoKit
import SwiftUI

/// One pending-tab slot, written by a notification tap or a widget deep
/// link (`onOpenURL`) and consumed by `ContentView` **after** the Face-ID
/// gate — the router never draws anything, so nothing it holds can leak
/// past the lock screen. A slot rather than a call, because both writers
/// routinely fire while the lock view (or nothing at all) is on screen:
/// the tab to show has to wait for the hierarchy that can show it.
@MainActor
final class PhoneRouter: ObservableObject {
    static let shared = PhoneRouter()
    @Published private(set) var destination = DestinationState()
    private var restored = false
    private var discardSavedDestination = false
    private let savedURL: URL
    private let readSaved: (URL) throws -> Data
    private(set) var unlocked = false
    private(set) var requestGeneration = 0
    init(storageURL: URL? = nil, reader: ((URL) throws -> Data)? = nil) {
        savedURL = storageURL ?? FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("pending-notification.json")
        readSaved = reader ?? { try Data(contentsOf: $0) }
    }
    var pendingReceipt: PendingReceipt? { destination.pending }
    var generation: String { destination.generation }
    func accepts(_ route: PendingReceipt) -> Bool { unlocked && destination.accepts(route) }
    func lock() { unlocked = false; requestGeneration += 1 }
    func pair(token: String) {
        let newTap = restored ? nil : destination.pending
        restore()
        let identity = SHA256.hash(data: Data(token.utf8)).map { String(format: "%02x", $0) }.joined()
        destination.pair(identity)
        if discardSavedDestination { destination.pending = nil; discardSavedDestination = false }
        if let newTap { destination.tap(newTap.receiptId) }
        unlocked = true
        persist()
        signal += 1
    }
    private func restore() {
        guard !restored else { return }
        do {
            let data = try readSaved(savedURL)
            destination = try JSONDecoder().decode(DestinationState.self, from: data)
            restored = true
        } catch let error as CocoaError where error.code == .fileReadNoSuchFile {
            restored = true
        } catch { /* Protected data may be unavailable until the next unlock. */ }
    }
    func tap(receipt: String) {
        guard UUID(uuidString: receipt) != nil else { go(.dashboard); return }
        restore()
        discardSavedDestination = false
        destination.tap(receipt.lowercased())
        if !unlocked { destination.pending?.generation = "" }
        persist()
        signal += 1
    }
    func consume(_ route: PendingReceipt) { destination.consume(route); persist() }
    func forget() {
        lock()
        destination = DestinationState()
        try? FileManager.default.removeItem(at: savedURL)
        restored = true
        forgetSheets()
    }
    private func persist() {
        guard restored, let data = try? JSONEncoder().encode(destination) else { return }
        do {
            try FileManager.default.createDirectory(at: savedURL.deletingLastPathComponent(), withIntermediateDirectories: true)
            try data.write(to: savedURL, options: [.atomic, .completeFileProtection])
        } catch { /* A locked protected file is retried after unlock. */ }
    }

    /// The tab a tap asked for. Consumed on read (`take()`), so a tab the
    /// user has since navigated away from is never re-forced by a stale
    /// signal.
    @Published private(set) var pendingTab: PhoneTab?
    /// Bumped on every `go`, so two taps on the same destination still
    /// re-apply — equality on `pendingTab` alone would swallow the second.
    @Published private(set) var signal = 0 {
        didSet { arrivalIsCompose = false }
    }

    func go(_ tab: PhoneTab) {
        restore()
        pendingTab = tab
        // A later destination retires a section an earlier link named.
        pendingSection = nil
        pendingWord = nil
        boardStage = nil
        pendingSession = nil
        pendingCard = nil
        discardSavedDestination = !restored
        destination.pending = nil
        persist()
        signal += 1
    }

    /// A `bobphone://<tab>` deep link. An unknown host routes nowhere —
    /// never a guess. `?session=<id>` (the widget's face, `FleetLinks.agent`)
    /// asks for that agent's sheet once the tab is in front; it is held in
    /// memory only, behind the face check like everything else a link can aim,
    /// and until the Mac has answered after the link (`takeSession`).
    func open(_ url: URL) {
        // `bobphone://compose` (`FleetLinks.newCardURL`, the "New card"
        // control): the Board tab comes forward and its composer opens.
        if url.scheme == FleetLinks.scheme, url.host == "compose" {
            openComposer()
            return
        }
        guard url.scheme == FleetLinks.scheme,
              var tab = PhoneTab(stored: url.host ?? "") else { return }
        // A Menu section's name opens that section (`PhoneLanding`); `fleet`
        // is a tab of its own again, and Usage is the Dashboard's sheet.
        let spot = PhoneLanding.link(url.host ?? "",
                                     sections: Set(MenuSection.allCases.map(\.rawValue)))
        if spot?.usage == true {
            tab = .dashboard
            usageTab = .dashboard
            pendingUsage = true
            usageSignal += 1
        }
        let items = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems
        let session = items?.first { $0.name == "session" }?.value ?? ""
        // `bobphone://chief?talk=1` (the Control Center button, the Lock
        // Screen control and the widget): his chat opens listening.
        if url.host == "chief", items?.first(where: { $0.name == "talk" })?.value == "1" {
            pendingTalk = Date()
            pendingQueue = nil
            switch FleetLinks.entry(of: url) {
            case .control: talkEntry = "control"
            case .widget: talkEntry = "widget"
            default: talkEntry = "chat"
            }
            talkSignal += 1
        }
        // `bobphone://chief?pane=queue` (the Lock Screen card's line about
        // queued questions): his tab shows the Queue side.
        if url.host == "chief", items?.first(where: { $0.name == "pane" })?.value == "queue" {
            pendingQueue = Date()
            pendingTalk = nil
            queueSignal += 1
        }
        // The Terminals page is a filter on Agents now, not a Menu page.
        let terminals = spot?.agents == "terminals"
        if terminals { tab = .fleet }
        // `bobphone://board?stage=` and `?card=` (a widget's stage cell or
        // next card): the Board shows that stage, or that card's sheet. An
        // unknown word just opens the Board.
        let onBoard = url.host == "board"
        let stage = onBoard ? items?.first { $0.name == "stage" }?.value
            .flatMap(BoardStage.init(rawValue:)) : nil
        if let stage { openBoard(stage) } else { go(tab) }
        let card = onBoard ? items?.first { $0.name == "card" }?.value ?? "" : ""
        if !card.isEmpty { pendingCard = (card, tab, Date()) }
        // After `go`, which clears it.
        if terminals { pendingWord = url.host }
        if !session.isEmpty { pendingSession = (session, tab, Date()) }
        pendingSection = spot?.menu == true
            ? MenuSection(rawValue: spot?.section ?? "") : nil
        // `plans` names the Library's first part, so one already open on
        // another moves back to it.
        var named = spot?.part ?? ""
        if named.isEmpty, spot?.section == "plans" { named = "plans" }
        if !named.isEmpty {
            libraryPart = named
            libraryAsk += 1
        } else {
            libraryPart = ""
        }
    }

    /// Bumped by a link that names a Library part; an open Library listens.
    @Published private(set) var libraryAsk = 0
    private var libraryPart = ""

    /// The part a link named, consumed once.
    func takeLibraryPart() -> String? {
        defer { libraryPart = "" }
        return libraryPart.isEmpty ? nil : libraryPart
    }

    /// Bumped by a press that names a Board stage; the Board listens.
    @Published private(set) var boardAsk = 0
    private var boardStage: BoardStage?

    /// The Board tab with that stage chosen.
    func openBoard(_ stage: BoardStage) {
        go(.board)
        boardStage = stage
        boardAsk += 1
    }

    /// The stage a press named, consumed once.
    func takeBoardStage() -> BoardStage? {
        defer { boardStage = nil }
        return boardStage
    }

    /// Bumped by a talk link; the Chief Agent's chat listens for it.
    @Published private(set) var talkSignal = 0
    private var pendingTalk: Date?
    /// How the person arrived (`chat`, `control`, `widget`), for the event.
    private(set) var talkEntry = "chat"

    /// Whether the Chief Agent's chat should start listening now; consumed on
    /// read, and stale after a short while so a link never opens the
    /// microphone on a later, unrelated visit. Read only by views behind the
    /// face check (`CommView` exists only once the app is unlocked).
    func takeTalk() -> Bool {
        defer { pendingTalk = nil }
        guard let at = pendingTalk else { return false }
        return Date().timeIntervalSince(at) < 20
    }

    /// Bumped by a queue link; the Chief Agent's tab listens for it.
    @Published private(set) var queueSignal = 0
    private var pendingQueue: Date?

    /// The bar's label and the line under the Chief Agent's chat show his
    /// Queue side, the way a queue link does.
    func openQuestions() {
        pendingQueue = Date()
        queueSignal += 1
    }

    /// Whether the Chief Agent's tab should show its Queue side now; consumed
    /// on read, and stale after a minute so it never moves a later visit.
    func takeQueue() -> Bool {
        defer { pendingQueue = nil }
        guard let at = pendingQueue else { return false }
        return Date().timeIntervalSince(at) < 60
    }

    /// The agent a deep link named, its tab and when. Memory only.
    private var pendingSession: (id: String, tab: PhoneTab, at: Date)?
    /// The card a link named, held the same way. Memory only.
    private var pendingCard: (id: String, tab: PhoneTab, at: Date)?
    /// How long a link waits for its agent; past it, a sheet would open over
    /// something else the person is doing.
    static let sessionWait: TimeInterval = 60

    /// The Menu section a deep link named, `nil` for none. Memory only,
    /// consumed with the tab like the session.
    private var pendingSection: MenuSection?

    /// The tab whose composer a `bobphone://compose` link opens.
    static let composeTab = PhoneTab.board

    /// Bumped by `openComposer`; the tab root listens and opens its composer.
    @Published private(set) var composeSignal = 0
    private var pendingCompose = false

    static let sharedSheet = "shared"
    static let ideaSheet = "idea"
    static let usageSheet = "usage"
    static let unsentSheet = "unsent"

    /// The sheets on screen, each with its own closer: in from its content
    /// appearing until its `onDismiss`, so one still sliding away counts.
    private var sheetsUp: [String: () -> Void] = [:]
    private var waiting: [(keeping: String?, open: () -> Void)] = []

    func sheetUp(_ name: String, close: @escaping () -> Void) {
        sheetsUp[name] = close
    }

    /// A sheet's own `onDismiss`.
    func sheetGone(_ name: String) {
        sheetsUp[name] = nil
        let ready = waiting.filter { !covered($0.keeping) }
        waiting.removeAll { !covered($0.keeping) }
        ready.forEach { $0.open() }
    }

    private func covered(_ keeping: String?) -> Bool {
        sheetsUp.keys.contains { $0 != keeping }
    }

    func closeSheet(_ name: String) { sheetsUp[name]?() }

    /// The names on screen now.
    var heldSheets: Set<String> { Set(sheetsUp.keys) }

    /// Run `open` now, or close every sheet but `keeping` and run it once
    /// they have gone: SwiftUI drops a sheet asked for over another.
    func whenSheetGone(keeping: String? = nil, _ open: @escaping () -> Void) {
        guard covered(keeping) else { open(); return }
        waiting.append((keeping, open))
        for (name, close) in sheetsUp where name != keeping { close() }
    }

    /// The lock takes every screen down and no `onDismiss` follows.
    func forgetSheets() {
        sheetsUp = [:]
        waiting = []
    }

    /// Whether the newest `signal` is the compose link's own.
    private(set) var arrivalIsCompose = false

    /// The new-card composer, from a control: the Board tab comes forward
    /// and its root opens the composer once it is in front.
    func openComposer() {
        pendingCompose = true
        composeSignal += 1
        go(Self.composeTab)
        arrivalIsCompose = true
    }

    /// Whether `tab`'s root should open its composer now; consumed on read.
    func takeCompose(for tab: PhoneTab) -> Bool {
        guard pendingCompose, tab == Self.composeTab else { return false }
        pendingCompose = false
        return true
    }

    /// Bumped when a link names Usage; the Dashboard's root listens and
    /// opens the usage sheet.
    @Published private(set) var usageSignal = 0
    private var pendingUsage = false
    /// The tab whose root opens it: the Dashboard for a link, the tab in
    /// front for a press that asks for it there (the dashboard's limits box).
    private var usageTab: PhoneTab = .dashboard

    /// The usage sheet over `tab`'s own root, without moving tabs.
    func openUsage(on tab: PhoneTab) {
        pendingUsage = true
        usageTab = tab
        usageSignal += 1
    }

    /// Whether `tab`'s root should open the usage sheet now; consumed on
    /// read, and only by the tab the link brought forward.
    func takeUsage(for tab: PhoneTab) -> Bool {
        guard pendingUsage, tab == usageTab else { return false }
        pendingUsage = false
        return true
    }

    /// Bumped when the Dashboard's root should open its connection panel.
    @Published private(set) var connectionSignal = 0
    private var pendingConnection = false

    /// The away reminder's tap: `PhoneLanding`'s `connection` word, applied by
    /// `ContentView` behind the face check like every other landing.
    func openConnection() {
        go(.dashboard)
        pendingWord = "connection"
    }

    /// The `PhoneLanding` word that stands for more than its tab. Memory only,
    /// consumed with the tab.
    private var pendingWord: String?

    func takeWord() -> String? {
        defer { pendingWord = nil }
        return pendingWord
    }

    /// Asked by `ContentView` once the Dashboard is in front.
    func showConnection() {
        pendingConnection = true
        connectionSignal += 1
    }

    /// Whether `tab`'s root should open its connection panel now; consumed on
    /// read, and only by the Dashboard's.
    func takeConnection(for tab: PhoneTab) -> Bool {
        guard pendingConnection, tab == .dashboard else { return false }
        pendingConnection = false
        return true
    }

    /// Consume the section a link named, if any.
    func takeSection() -> MenuSection? {
        defer { pendingSection = nil }
        return pendingSection
    }

    /// Consume the slot. Called by `ContentView` once it exists and is in
    /// front of an unlocked screen.
    func take() -> PhoneTab? {
        defer { pendingTab = nil }
        return pendingTab
    }

    /// The agent a link named, consumed once `listed` finds it. On a cold
    /// start the picture on screen is an old one, or none: an agent it does
    /// not list is asked for again at the next answer. The link ends when an
    /// answer heard after it still does not list the agent, when the person
    /// has gone to another tab or opened a sheet (`front` nil), and after
    /// `sessionWait`.
    func takeSession<Found>(front: PhoneTab?, heard: Date?, now: Date = Date(),
                            listed: (String) -> Found?) -> Found? {
        take(\.pendingSession, front: front, heard: heard, now: now, listed: listed)
    }

    /// A card read the Mac still owes; a failed one is not waited for.
    static func cardsPending(doneWithheld: Bool, doneFailed: Bool,
                             leftOutOwed: Bool, leftOutFailed: Bool) -> Bool {
        (doneWithheld && !doneFailed) || (leftOutOwed && !leftOutFailed)
    }

    /// The card a link named, held and ended as the agent is, except that the
    /// caller passes no `heard` while cards are still being read.
    func takeCard<Found>(front: PhoneTab?, heard: Date?, now: Date = Date(),
                         listed: (String) -> Found?) -> Found? {
        take(\.pendingCard, front: front, heard: heard, now: now, listed: listed)
    }

    private func take<Found>(
        _ slot: ReferenceWritableKeyPath<PhoneRouter, (id: String, tab: PhoneTab, at: Date)?>,
        front: PhoneTab?, heard: Date?, now: Date, listed: (String) -> Found?) -> Found? {
        guard let asked = self[keyPath: slot] else { return nil }
        guard front == asked.tab, now.timeIntervalSince(asked.at) < Self.sessionWait else {
            self[keyPath: slot] = nil
            return nil
        }
        if let found = listed(asked.id) {
            self[keyPath: slot] = nil
            return found
        }
        if let heard, heard > asked.at { self[keyPath: slot] = nil }
        return nil
    }
}
