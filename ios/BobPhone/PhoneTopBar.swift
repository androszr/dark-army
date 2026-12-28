import SwiftUI

/// What a picture asks a top bar to open by itself (`TabsPicturesTests`); the
/// app never sets it.
enum PhoneBarOpens: Equatable { case link, unsent, needsYou }

private struct PhoneBarOpensKey: EnvironmentKey {
    static let defaultValue: PhoneBarOpens? = nil
}

extension EnvironmentValues {
    var phoneBarOpens: PhoneBarOpens? {
        get { self[PhoneBarOpensKey.self] }
        set { self[PhoneBarOpensKey.self] = newValue }
    }
}

extension View {
    /// A sheet's content, known to the router while it is on screen so that
    /// another screen can be asked for after it. Its `onDismiss` reports it gone.
    func onScreen(as name: String, close: @escaping () -> Void) -> some View {
        onAppear { PhoneRouter.shared.sheetUp(name, close: close) }
    }
}

/// The shared top bar (`LookTopBar`) wired to the client: the mask, one label
/// and a plus — a refresh button while the Mac does not answer. It stands on
/// the four tab roots and on the Menu page, and holds that page's composer
/// sheet, the word left after it and the Needs you push. The label's state is `PillRule`'s; its height never
/// follows the link, so the page under it never moves.
struct PhoneTopBar: ViewModifier {
    /// The tab the composer is stamped with.
    let tab: PhoneTab
    /// The page pushes belong to where it is not `tab` (the Menu).
    var pushes: PhoneTab? = nil
    /// True on a tab root: it reopens a banked draft and answers the
    /// compose link. The Menu page does neither.
    var answersSignals = false
    @ObservedObject var client: PhoneClient
    @ObservedObject var outbox: OutboxStore
    @ObservedObject var pairing: PairingStore
    let onForget: () -> Void
    /// Opens the Menu, or closes it.
    let onMask: () -> Void
    @ObservedObject var away: AwayState = .shared
    @ObservedObject private var router = PhoneRouter.shared
    @ObservedObject private var chrome = ChatChrome.shared
    @Environment(\.phoneBarOpens) private var opens

    @State private var composing = false
    /// The word left above the tab bar after the sheet, five seconds.
    @State private var ideaNote: IdeaNote?
    /// The draft whose Plan it now was held as the sheet closed.
    @State private var heldIdea = ""
    @ObservedObject private var presses = CardPress.presses
    @State private var showingNeedsYou = false
    @State private var showingLink = false
    /// The question before Connect again on an unproven refusal.
    @State private var confirmingReconnect = false
    @State private var showingUnsent = false
    /// The Chief Agent's questions, pushed from his label or the queue link.
    @State private var showingQuestions = false

    /// The Chief Agent's own tab: his face, his count and no plus.
    private var chiefTab: Bool { tab == .chief && answersSignals }

    func body(content: Content) -> some View {
        content
            // Hung over the page, under the bar: opening it moves nothing.
            .overlay(alignment: .top) { if showingLink { linkPanel } }
            .doorRefusalConfirmation(isPresented: $confirmingReconnect,
                                     connectAgain: onForget)
            // The Mac answered while the question was up: it goes away.
            .onChange(of: client.doorRefuses) {
                if !client.doorRefuses { confirmingReconnect = false }
            }
            .lookBars(top: { bar }, bottom: { EmptyView() })
            .overlay(alignment: .bottom) { afterIdea }
            .sheet(isPresented: composingBinding,
                   onDismiss: { router.sheetGone(PhoneRouter.ideaSheet) }) {
                composerSheet
            }
            .navigationDestination(isPresented: $showingQuestions) {
                ChiefQuestionsPage(client: client, page: pushes ?? tab)
            }
            .navigationDestination(isPresented: $showingNeedsYou) {
                NeedsYouView(client: client, page: pushes ?? tab)
            }
            .sheet(isPresented: $showingUnsent,
                   onDismiss: { router.sheetGone(PhoneRouter.unsentSheet) }) {
                UnsentSheet(client: client, outbox: outbox)
                    .onScreen(as: PhoneRouter.unsentSheet) { showingUnsent = false }
            }
            // A root selected *by* a resume does not exist to hear the
            // signal, so `.onAppear` asks too.
            .onAppear {
                applyResume()
                applyQueue()
                Task { @MainActor in applyConnection() }
                if opens == .link { showingLink = true }
                if opens == .unsent { showingUnsent = true }
                if opens == .needsYou { showingNeedsYou = true }
            }
            .onChange(of: outbox.resumeSignal) { applyResume() }
            // A turn later: a link closes the Menu first, never two pushes
            // in one update.
            .onChange(of: router.composeSignal) {
                Task { @MainActor in applyResume() }
            }
            // A talk link leaves Questions: his chat has the stop button.
            .onChange(of: router.talkSignal) {
                guard chiefTab else { return }
                showingQuestions = false
                showingNeedsYou = false
            }
            .onChange(of: router.queueSignal) {
                Task { @MainActor in applyQueue() }
            }
            // A turn later: the same arrival closes the panel first.
            .onChange(of: router.connectionSignal) {
                Task { @MainActor in applyConnection() }
            }
            // A tap or link arriving puts its own screen up.
            .onChange(of: router.signal) {
                showingLink = false
                showingUnsent = false
            }
            .onDisappear {
                showingLink = false
                ideaNote = nil
            }
    }

    private func applyConnection() {
        guard answersSignals, router.takeConnection(for: tab) else { return }
        showingLink = true
    }

    private func applyResume() {
        guard answersSignals else { return }
        let resumed = outbox.takeResume(for: tab)
        let asked = router.takeCompose(for: tab)
        guard resumed || asked else { return }
        // A tap or link waiting to show its own screen outranks a draft
        // coming back by itself; the draft is kept.
        if !asked && !router.arrivalIsCompose
            && (router.pendingTab != nil || router.pendingReceipt != nil) {
            outbox.closeDraft()
            return
        }
        router.whenSheetGone(keeping: PhoneRouter.ideaSheet) { open() }
    }

    private func open() {
        ideaNote = nil
        composing = true
    }

    // MARK: - the new idea's sheet

    /// The close button and a swipe down both come through this setter.
    private var composingBinding: Binding<Bool> {
        Binding(get: { composing }, set: { up in
            if !up && composing { closed() }
            composing = up
        })
    }

    private var composerSheet: some View {
        NavigationStack {
            ComposerView(client: client, outbox: outbox, tab: tab)
        }
        .presentationDetents([.large])
        .presentationDragIndicator(.visible)
        .presentationCornerRadius(Look.Radius.sheet)
        .presentationBackground(Look.canvas)
        .onAppear { PhoneAnalytics.shared.pushOverlay("composer") }
        .onScreen(as: PhoneRouter.ideaSheet) { composingBinding.wrappedValue = false }
        .onDisappear { PhoneAnalytics.shared.popOverlay("composer") }
    }

    /// The sheet is going. A lock takes it down too, and changes nothing.
    private func closed() {
        let (closedItself, word) = outbox.takeClosing()
        if closedItself {
            ideaNote = word
            return
        }
        guard !outbox.locking else { return }
        let id = outbox.draft?.id ?? ""
        let kept = outbox.closeDraft()
        if CardPress.held(card: id) != nil {
            heldIdea = id
            return
        }
        let landing = OutboxStore.landing(of: id, receipts: client.receipts.receipts,
                                          cards: client.snapshot.board.cards,
                                          held: false)
        // A press on its way is reported when it is settled.
        if landing.locksThePage { return }
        PhoneAnalytics.shared.composerClosed(kept ? "kept_draft" : "left",
                                             prepared: outbox.composerFacts.prepared,
                                             step: outbox.composerFacts.step)
        ideaNote = kept ? .kept : nil
    }

    @ViewBuilder private var afterIdea: some View {
        if let press = heldIdea.isEmpty ? nil : CardPress.held(card: heldIdea) {
            // The Board draws this Undo itself (`BoardUndoBar`).
            if tab != .board || pushes != nil {
                LookBarShell {
                    LookUndoBar(words: press.words, since: press.since) {
                        PhoneAnalytics.shared.undoPressed(.refine)
                        CardPress.undo(card: heldIdea)
                        outbox.settleDraft(receipts: client.receipts.receipts,
                                           cards: client.snapshot.board.cards)
                    }
                }
            }
        } else if let note = ideaNote {
            IdeaNoteBar(note: note) {
                outbox.clearDraft(deletingPhotos: true)
                ideaNote = nil
            }
            .task(id: note) {
                try? await Task.sleep(for: .seconds(5))
                if !Task.isCancelled { ideaNote = nil }
            }
        }
    }

    /// `bobphone://chief?pane=queue` opens Questions, on his tab's root only.
    private func applyQueue() {
        guard chiefTab, router.takeQueue() else { return }
        showingQuestions = true
    }

    // MARK: - the bar

    @ViewBuilder
    private var bar: some View {
        if chiefTab { chiefBar } else { plainBar }
    }

    /// His face and state, then the label; the strip while his field has
    /// the caret.
    private var chiefBar: some View {
        ClockReader(clock: client.clock) {
            TimelineView(.periodic(from: .now, by: 1)) { context in
                let now = ChiefNow(client)
                let picked = PillRule.chief(state(at: context.date), questions: now.questions)
                let face = LookTopFace(slug: "chief", state: now.face)
                if chrome.fieldOwner == "chief" {
                    FocusStrip(face: face, name: ChiefAgent.role,
                               state: ChatPageRules.stateWords(
                                   status: now.status, waiting: now.waiting,
                                   silent: client.silentWords(at: context.date),
                                   working: client.workingSeconds(now.sessionId,
                                                                  now: context.date)),
                               count: count(picked.state),
                               openCount: { press(picked.state, questions: picked.questions) })
                } else {
                    ChatHeader(lead: .menu(onMask), name: ChiefAgent.role, face: face,
                               status: now.status, waiting: now.waiting,
                               session: now.sessionId,
                               pill: LookPill(kind: chiefKind(picked.state, at: context.date),
                                              spoken: picked.questions
                                                  ? spoken(questions: now.questions) : nil) {
                                   press(picked.state, questions: picked.questions)
                               },
                               buttons: buttons(picked.state).filter { $0.id != "new-card" },
                               client: client)
                }
            }
        }
    }

    /// His state line already says when the Mac was last heard, so the
    /// label says only that it is not answering.
    private func chiefKind(_ state: PillRule.State, at now: Date) -> LookPill.Kind {
        if case .notAnswering = state { return .notAnswering("Not answering") }
        return kind(state, at: now)
    }

    private func spoken(questions: Int) -> String {
        questions == 1 ? "1 question from the Chief Agent, open it"
            : "\(questions) questions from the Chief Agent, open them"
    }

    private func count(_ state: PillRule.State) -> Int {
        if case .needsYou(let count) = state { return count }
        return 0
    }

    private func press(_ state: PillRule.State, questions: Bool) {
        if questions { showingQuestions = true } else { press(state) }
    }

    private var plainBar: some View {
        ClockReader(clock: client.clock) {
            // Silence and the age of the picture are time passing, which
            // publishes nothing.
            TimelineView(.periodic(from: .now, by: 2)) { context in
                let state = state(at: context.date)
                LookTopBar(lead: pushes == .menu ? .menuOpen(onMask) : .menu(onMask),
                           pill: LookPill(kind: kind(state, at: context.date)) { press(state) },
                           buttons: buttons(state))
            }
        }
    }

    private var isAway: Bool { away.via == .relay }

    private func unsentCount(at now: Date) -> Int {
        PillRule.unsentCount(Self.unsent(receipts: client.receipts.pillRows,
                                         entries: outbox.entries),
                             now: now.timeIntervalSince1970)
    }

    /// The presses and cards still on the phone. An accepted press was sent.
    static func unsent(receipts: [Receipt], entries: [OutboxEntry]) -> [PillRule.Unsent] {
        receipts.filter { $0.state != .accepted && $0.state != .done }.map {
            PillRule.Unsent(refused: $0.state == .refused || $0.state == .stuck,
                            since: $0.createdAt)
        } + entries.map {
            PillRule.Unsent(waitingCard: true, since: $0.createdAt)
        }
    }

    private var asOf: Double {
        (client.lastHeard ?? client.pictureAsOf)?.timeIntervalSince1970 ?? 0
    }

    private func state(at now: Date) -> PillRule.State {
        let standing = LinkStanding.at(now, status: client.status,
                                       lastHeard: client.lastHeard, away: isAway)
        return PillRule.state(silent: standing != .fine,
                              pictured: client.snapshot.generatedAt != 0,
                              asOf: asOf, needsYou: client.needsYouCount,
                              unsent: unsentCount(at: now), away: isAway,
                              unpaired: client.status == .unpaired)
    }

    private func kind(_ state: PillRule.State, at now: Date) -> LookPill.Kind {
        switch state {
        case .unpaired: return .notAnswering("Not paired")
        case .connecting: return .notAnswering("Connecting…")
        case .notAnswering(let asOf):
            return .notAnswering(PillRule.ageWords(asOf: asOf,
                                                   now: now.timeIntervalSince1970))
        case .needsYou(let count): return .needsYou(count)
        case .notSent(let count): return .notSent(count)
        case .away: return .away
        case .clear: return .clear
        }
    }

    private func press(_ state: PillRule.State) {
        switch state {
        case .needsYou, .clear: showingNeedsYou = true
        case .notSent: showingUnsent = true
        case .away, .notAnswering, .connecting, .unpaired: showingLink.toggle()
        }
    }

    private func buttons(_ state: PillRule.State) -> [LookBarButton] {
        if case .notAnswering = state {
            return [LookBarButton(id: "again", symbol: "arrow.clockwise",
                                  label: "Check again", action: retry)]
        }
        // An acting button goes away when the away window has lapsed, and
        // with the pairing.
        guard state != .unpaired, away.canAct else { return [] }
        return [LookBarButton(id: "new-card", symbol: "plus", label: "New card") {
            open()
        }]
    }

    private func retry() {
        PhoneAnalytics.shared.retryPressed()
        Task { await client.refreshNow() }
    }

    // MARK: - the link panel

    private var linkPanel: some View {
        ZStack(alignment: .top) {
            Color.black.opacity(0.45)
                .ignoresSafeArea()
                .onTapGesture { showingLink = false }
                .accessibilityHidden(true)
            ClockReader(clock: client.clock) {
                TimelineView(.periodic(from: .now, by: 1)) { context in
                    panel(at: context.date)
                }
            }
            .padding(.horizontal, Look.Size.edge)
        }
        .accessibilityAddTraits(.isModal)
        .accessibilityAction(.escape) { showingLink = false }
    }

    private func panel(at now: Date) -> some View {
        let state = state(at: now)
        let silent: Bool
        if case .notAnswering = state { silent = true } else { silent = false }
        // No answer is coming without a pairing either.
        let broken = silent || state == .unpaired
        let title: String
        let sentence: String
        switch state {
        case .unpaired:
            title = "This phone is not paired"
            sentence = client.lastError.isEmpty ? "no longer paired" : client.lastError
        case .connecting:
            title = "Connecting to your Mac"
            sentence = client.lastError.isEmpty ? "The first answer has not arrived yet."
                                                : client.lastError
        case _ where silent:
            // A failed try says why; a slow answer says only that.
            let silence = MacSilent.kind(client)
            title = AskRules.headline(count: 0, offline: true, slow: silence == .slow)
            sentence = silence.sentence
        default:
            title = isAway ? "Connected from away" : "Your Mac is answering"
            sentence = isAway ? "Your Mac answers through the private relay."
                              : "You are on the same network as your Mac."
        }
        let waiting = client.receipts.pillRows
            .filter { Receipt.unresolved.contains($0.state) }.count
            + outbox.entries.count
        let stopped = client.receipts.pillRows.filter { $0.state == .stuck }.count
        let window = AwaySpan.line(leaseExpiresAt: away.leaseExpiresAt, via: away.via,
                                   now: now.timeIntervalSince1970)
        return VStack(alignment: .leading, spacing: Look.Size.gap) {
            HStack(spacing: 10) {
                Image(systemName: broken ? "wifi.slash"
                                         : "antenna.radiowaves.left.and.right")
                    .foregroundStyle(broken ? Look.warning : Look.accent)
                    .lookFont(.lead)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(title)
                        .lookFont(.lead)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityAddTraits(.isHeader)
                    if let heard = client.lastHeard {
                        Text("Last heard \(max(0, Int(now.timeIntervalSince(heard))))s ago")
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .monospacedDigit()
                    } else if asOf > 0 {
                        // A held picture on a launch nothing has answered.
                        Text(PillRule.ageWords(asOf: asOf, now: now.timeIntervalSince1970))
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .monospacedDigit()
                    }
                }
            }
            line(sentence)
            // A refusal nobody can prove is the Mac's.
            if client.doorRefuses, silent || state == .connecting {
                if sentence != DoorRefusal.words { line(DoorRefusal.words) }
            }
            if let window {
                line(window.text.replacingOccurrences(of: "// ", with: ""))
            }
            // Unpaired, nothing will be sent, so no line promises it.
            if waiting > 0, state != .unpaired { line(PillRule.waitingLine(waiting)) }
            if stopped > 0 { line(PillRule.stoppedLine(stopped)) }
            if state != .unpaired {
                LookVerbButton(verb: LookVerb(id: "again", title: "Check again",
                                              symbol: "arrow.clockwise", role: .plain,
                                              action: retry), wide: true)
                if client.doorRefuses, silent || state == .connecting {
                    LookVerbButton(verb: LookVerb(id: "connect-again",
                                                  title: UnpairedWords.connectAgain,
                                                  symbol: "qrcode.viewfinder", role: .plain,
                                                  action: { confirmingReconnect = true }),
                                   wide: true)
                }
            } else {
                // The way back once the lost pairing's sheet was swiped away.
                LookVerbButton(verb: LookVerb(id: "connect-again",
                                              title: UnpairedWords.connectAgain,
                                              symbol: "qrcode.viewfinder", role: .main,
                                              action: onForget), wide: true)
            }
        }
        .padding(Look.Size.edge)
        .frame(maxWidth: .infinity, alignment: .leading)
        .lookGlass(in: RoundedRectangle(cornerRadius: Look.Radius.card,
                                        style: .continuous))
    }

    private func line(_ words: String) -> some View {
        Text(words)
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// The presses not sent yet, at half height: the Profile's own queue rows,
/// with their Retry and Discard, and the cards waiting for the Mac.
struct UnsentSheet: View {
    @ObservedObject var client: PhoneClient
    @ObservedObject var outbox: OutboxStore
    /// Why a Discard did nothing.
    @State private var kept = ""
    /// What the last Discard took, for its Undo.
    @State private var taken: [Receipt] = []
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        VStack(spacing: 0) {
            list
            discardBar
        }
        .lookSheet()
        .onDisappear { taken = [] }
    }

    /// Below the list, not over it: the sheet is glass at half height, and
    /// rows passing behind these words would show through.
    @ViewBuilder
    private var discardBar: some View {
        let stopped = client.stoppedPresses.count
        if stopped > 1 || !taken.isEmpty {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                if !taken.isEmpty {
                    AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize,
                                  spacing: Look.Size.gap) {
                        Text(taken.count == 1 ? "1 press discarded"
                             : "\(taken.count) presses discarded")
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, alignment: .leading)
                        DecryptButton("Undo") {
                            PhoneAnalytics.shared.pressesDiscarded("undo", count: taken.count)
                            client.undoDiscard(taken)
                            taken = []
                        }
                        .buttonStyle(.look(.plain))
                    }
                }
                if stopped > 1 {
                    DecryptButton("Discard all") {
                        taken = client.discardStopped()
                        kept = ""
                        PhoneAnalytics.shared.pressesDiscarded("all", count: taken.count)
                    }
                    .buttonStyle(.look(.plain, wide: true))
                    .accessibilityLabel("Discard all \(stopped) stopped presses")
                }
                if client.stoppedWordsStay, stopped > 1 || taken.count > 1 {
                    Text("Messages you typed stay.")
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(Look.Size.edge)
            .lookProbe("discard-bar")
        }
    }

    private var list: some View {
        // Counted off the rows drawn below, old refused messages included.
        let rows = PhoneTopBar.unsent(receipts: client.receipts.queueRows,
                                      entries: outbox.entries)
        let stopped = rows.filter(\.refused).count
        let waiting = rows.count - stopped
        let sentence = PillRule.unsentSentence(waiting: waiting, stopped: stopped)
        return List {
            VStack(alignment: .leading, spacing: 4) {
                Text(PillRule.unsentTitle(waiting: waiting, stopped: stopped))
                    .lookFont(.lead)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                if !sentence.isEmpty {
                    Text(sentence)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(.top, 24)
            .padding(.horizontal, Look.Size.edge)
            .listRowInsets(EdgeInsets())
            .listRowSeparator(.hidden)
            .listRowBackground(Color.clear)
            PressQueueRows(client: client, receipts: client.receipts, rowGround: .clear,
                           discarded: { taken = [$0] })
            if !kept.isEmpty {
                Text(kept)
                    .lookFont(.detail)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
                    .listRowSeparator(.hidden)
                    .listRowBackground(Color.clear)
            }
            ForEach(outbox.entries) { entry in
                UnsentIdeaRow(entry: entry, sending: outbox.syncing,
                              onRetry: {
                    outbox.retryNow(entry.id)
                    Task { await outbox.sync(using: client) }
                }, onDiscard: {
                    kept = outbox.discardUnlessSending(entry.id) ?? ""
                })
                .listRowInsets(EdgeInsets(top: 4, leading: Look.Size.edge, bottom: 4,
                                          trailing: Look.Size.edge))
                .listRowSeparator(.hidden)
                .listRowBackground(Color.clear)
            }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
    }
}

/// A new idea still on the phone, in the not-sent sheet: what was written,
/// why it waits, Retry where it stopped and Discard, which asks once. Both
/// are off while the outbox is sending, which may be carrying these words.
private struct UnsentIdeaRow: View {
    let entry: OutboxEntry
    let sending: Bool
    let onRetry: () -> Void
    let onDiscard: () -> Void
    @State private var ask: LookAsk?
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    private var title: String { entry.title.isEmpty ? "untitled" : entry.title }
    private var stopped: Bool { !entry.lastError.isEmpty }

    var body: some View {
        LookCard {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("New idea: \(title)")
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    if !entry.project.isEmpty {
                        Text(entry.project)
                            .lookFont(.fine)
                            .foregroundStyle(Look.muted)
                    }
                    // The Mac's own words when it refused, never a phone-built
                    // sentence.
                    Text(stopped ? entry.lastError : OutboxStore.waitingLine)
                        .lookFont(.detail)
                        .foregroundStyle(stopped ? Look.warning : Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .accessibilityElement(children: .combine)
                AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize,
                              spacing: Look.Size.gap) {
                    if stopped {
                        DecryptButton(sending ? "Sending…" : "Retry", action: onRetry)
                            .buttonStyle(.look(.main, wide: true))
                            .disabled(sending)
                            .accessibilityLabel("Send \(title) again")
                    }
                    DecryptButton("Discard") {
                        ask = LookAsk(
                            id: entry.id, title: "Discard this idea?",
                            detail: "\(title) will not be sent.",
                            act: "Discard", keep: "Keep it", perform: onDiscard)
                    }
                    .buttonStyle(.look(.plain, wide: true))
                    .disabled(sending)
                    .accessibilityLabel("Throw \(title) away")
                }
            }
        }
        .lookAsk($ask)
    }
}
