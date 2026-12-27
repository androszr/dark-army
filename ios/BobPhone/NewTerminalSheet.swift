import SwiftUI

/// The half sheet behind Agents' "New terminal…": an assistant, a project,
/// optionally a first message, and Start. The press is held five seconds with
/// Undo, then written once. On success the sheet waits for the new agent to
/// appear and opens its terminal.
struct NewTerminalSheet: View {
    @ObservedObject var client: PhoneClient
    let sheets: PhoneSheetRouter
    /// The shared project choice's name (`""` is ALL).
    let activeProject: String
    /// Opens the new agent once this sheet has gone; a sheet asked for while
    /// this one is leaving is dropped.
    let open: (String) -> Void
    @Environment(\.dismiss) private var dismiss
    @ObservedObject private var presses = LookPresses.shared

    @State private var root = ""
    @State private var tool = ""
    /// The local choice picked in "Run on", `""` for Claude's own servers.
    @State private var localModel = ""
    @State private var prompt = ""
    @State private var refusal = ""
    @State private var working = false
    /// The press's own work, kept so leaving the screen cancels it.
    @State private var startTask: Task<Void, Never>?
    /// The new agent, when its prompt could not be typed: Open stays here.
    @State private var openedSession = ""
    /// Why the last try's first message is still here (`ChatDrafts`).
    @State private var kept = ""
    /// The scope the written press queues under.
    @State private var scope = ""

    static let pressId = "terminal:new"

    private var board: Board { client.snapshot.board }
    private var enrolled: [EnrolledProject] { client.snapshot.enrollment.enrolled }
    private var localChoices: [String] {
        PhoneAdhocTerminal.localChoices(
            tool: tool, models: board.localModels + board.routerModels,
            terminalSupported: client.snapshot.localModel.terminalSupported)
    }
    private var drafts: ChatDrafts { client.chatDrafts }
    private var hasWords: Bool {
        !prompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }
    static let mayBeUntyped = "The last terminal you started may not have this first message yet. Look at it before you start another."
    private var held: LookPresses.Press? {
        presses.current?.id == Self.pressId ? presses.current : nil
    }

    private func projectName(_ root: String) -> String {
        guard let project = enrolled.first(where: { $0.root == root })
        else { return "Choose a project…" }
        return project.label.isEmpty ? project.root : project.label
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HStack(alignment: .firstTextBaseline, spacing: Look.Size.gap) {
                    Text(PhoneAdhocTerminal.title)
                        .lookFont(.headline)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .accessibilityAddTraits(.isHeader)
                    // The way out where a swipe is refused; the words stay.
                    DecryptButton("Close") { dismiss() }
                        .buttonStyle(.look(.plain, .small))
                }

                LookSegments(items: board.tools.map { name in
                    (id: name, title: board.isInstalled(name)
                        ? PhoneProviderMark.label(for: name)
                        : "\(PhoneProviderMark.label(for: name)) (not installed)")
                }, choice: $tool)

                LookChoiceRow("Project", value: projectName(root)) {
                    ForEach(enrolled) { project in
                        DecryptButton(projectName(project.root)) { root = project.root }
                    }
                }

                // Claude on the local model (`docs/local-model.md`). Drawn
                // only when the Mac says it takes the choice.
                if !localChoices.isEmpty {
                    VStack(alignment: .leading, spacing: 4) {
                        LookChoiceRow("Run on", value: localModel.isEmpty
                                      ? "Claude's servers"
                                      : Board.modelLabel(localModel)) {
                            DecryptButton("Claude's servers") { localModel = "" }
                            ForEach(localChoices, id: \.self) { choice in
                                DecryptButton(Board.modelLabel(choice)) { localModel = choice }
                            }
                        }
                        let caveat = PhoneAdhocTerminal.note(
                            picked: localModel, localNote: board.localNote,
                            routerNote: board.routerNote)
                        if !caveat.isEmpty { line(caveat, Look.muted) }
                    }
                }

                LookField("First message, if you like", text: $prompt, many: true,
                          mic: "terminal.first")

                if !kept.isEmpty, !working, refusal.isEmpty { line(kept, Look.warning) }
                if !refusal.isEmpty {
                    line(refusal, Look.warning)
                        .accessibilityLabel("Dark Army says: \(refusal)")
                }
                if working, let mark = client.queueMark(for: scope) {
                    line(mark, Look.muted)
                        .accessibilityLabel(Receipt.spoken(mark: mark))
                }

                if !openedSession.isEmpty {
                    DecryptButton("Open its terminal") {
                        open(openedSession)
                        dismiss()
                    }
                    .buttonStyle(.look(.plain, wide: true))
                }

                if let held {
                    LookUndoBar(words: held.words, since: held.since) { undo() }
                } else {
                    DecryptButton(action: { press() }) {
                        Label(working ? "Starting…" : PhoneAdhocTerminal.startLabel,
                              systemImage: "play.fill")
                    }
                    .buttonStyle(.look(.main, wide: true))
                    .disabled(working || !PhoneAdhocTerminal.canStart(root: root, tool: tool))
                    .accessibilityLabel("Start a terminal")
                }
            }
            .padding(Look.Size.edge)
        }
        .scrollDismissesKeyboard(.interactively)
        // Closed by its button alone while it works or holds typed words.
        .interactiveDismissDisabled(working || hasWords)
        .onAppear {
            client.openChatDrafts()
            if prompt.isEmpty {
                prompt = drafts.text(ChatDrafts.newTerminalKey)
                kept = drafts.draft(ChatDrafts.newTerminalKey).reason
            }
            if root.isEmpty {
                root = PhoneAdhocTerminal.defaultRoot(active: activeProject, enrolled: enrolled)
            }
            if tool.isEmpty {
                tool = PhoneAdhocTerminal.defaultTool(tools: board.tools, installed: board.installed)
            }
            PhoneAnalytics.shared.pushOverlay("new_terminal")
        }
        // Anything the held press was made from changing drops it.
        .onChange(of: tool) { _, _ in
            localModel = ""
            drop()
        }
        .onChange(of: root) { _, _ in drop() }
        .onChange(of: localModel) { _, _ in drop() }
        .onChange(of: prompt) { _, words in
            drop()
            // The saved words coming back are no edit: their reason stays.
            if words != drafts.text(ChatDrafts.newTerminalKey) { kept = "" }
            drafts.setText(words, for: ChatDrafts.newTerminalKey)
        }
        .onDisappear {
            PhoneAnalytics.shared.popOverlay("new_terminal")
            // Closing the sheet during the five seconds drops the press.
            drop()
            startTask?.cancel()
        }
    }

    private func line(_ words: String, _ ink: LookColor) -> some View {
        Text(words)
            .lookFont(.detail)
            .foregroundStyle(ink)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func drop() {
        guard presses.current?.id == Self.pressId else { return }
        presses.undo()
    }

    private func undo() {
        drop()
        PhoneAnalytics.shared.undoPressed("new_terminal")
    }

    /// Face ID at the press, then five seconds with Undo. The held closure
    /// carries only its fields and the client; the write is one.
    private func press() {
        // A late partial result would change the message and drop the hold.
        DictationEngine.shared.stop()
        guard PhoneAdhocTerminal.canStart(root: root, tool: tool), !working else { return }
        refusal = ""
        kept = ""
        drafts.dismissReason(ChatDrafts.newTerminalKey)
        let chosenRoot = root
        let chosenTool = tool
        let chosenModel = PhoneAdhocTerminal.model(
            tool: tool, picked: localModel,
            models: board.localModels + board.routerModels)
        let first = PhoneAdhocTerminal.promptLine(prompt)
        let typedWords = prompt
        let fields = chosenModel.isEmpty
            ? ["root": chosenRoot, "tool": chosenTool]
            : ["root": chosenRoot, "tool": chosenTool, "model": chosenModel]
        let written = "spawn:" + chosenRoot
        let client = client
        startTask?.cancel()
        startTask = Task { @MainActor in
            if client.knowsItIsAway {
                guard await RemoteAuth.shared.authorize() else {
                    refusal = ReceiptLedger.faceNeededLine
                    return
                }
            }
            // The sheet may have been closed while Face ID was asking.
            guard !Task.isCancelled else { return }
            LookPresses.shared.press(id: Self.pressId, words: "Starting a terminal") {
                // Every bucket, so an agent that was finished or asleep before
                // the press is never taken for the new one.
                let before = Set(client.snapshot.agents.all.map(\.sessionId))
                let pressedAt = Date().timeIntervalSince1970
                let result = client.enqueueHeld(action: PhoneActions.spawnTerminal,
                                                fields: fields, scope: written)
                guard result.ok else {
                    refusal = result.detail
                    return
                }
                scope = written
                // On disk before the wait: the lock ends this sheet and its
                // wait, and the message is still to be typed.
                if !first.isEmpty {
                    client.chatDrafts.restore(text: "", paths: [], reason: Self.mayBeUntyped,
                                              to: ChatDrafts.newTerminalKey)
                    client.chatDrafts.flushNow()
                }
                follow(root: chosenRoot, first: first, words: typedWords,
                       before: before, pressedAt: pressedAt)
            }
        }
    }

    /// Waits for the Mac's answer, then for the new agent's row.
    private func follow(root chosenRoot: String, first: String, words: String,
                        before atPress: Set<String>, pressedAt atTime: Double) {
        working = true
        let label = enrolled.first(where: { $0.root == chosenRoot })?.label ?? ""
        let written = "spawn:" + chosenRoot
        startTask?.cancel()
        startTask = Task { @MainActor in
            let pause = UInt64(PhoneAdhocTerminal.findPauseSeconds * 1_000_000_000)
            let spawn = PhoneActions.spawnTerminal
            var before = atPress
            var pressedAt = atTime
            // The queue's own word stands until the Mac answers.
            while let state = client.queuedState(action: spawn,
                                                 for: written),
                  [.queued, .sending, .sent].contains(state) {
                // Still waiting to leave the phone: a terminal started at the
                // desk meanwhile is not the one asked for here.
                if state == .queued {
                    before = Set(client.snapshot.agents.all.map(\.sessionId))
                    pressedAt = Date().timeIntervalSince1970
                }
                try? await Task.sleep(nanoseconds: pause)
                guard !Task.isCancelled else { return }
            }
            let receipt = client.receipts.receipts
                .filter { $0.scope == written && $0.action == spawn }
                .max { $0.createdAt < $1.createdAt }
            if let halt = PhoneAdhocTerminal.halt(
                state: client.queuedState(action: spawn, for: written),
                lastError: receipt?.lastError ?? "",
                note: client.queueNote(for: written)?.text ?? "") {
                working = false
                refusal = halt
                // Not started, so nothing waits for the message.
                if client.queuedState(action: spawn, for: written) != .stuck {
                    drafts.dismissReason(ChatDrafts.newTerminalKey)
                }
                return
            }
            // The Mac says `started`; the agent's row arrives with its first
            // hook, so look for it a few times before giving up.
            var found: String?
            for _ in 0..<PhoneAdhocTerminal.findAttempts {
                await client.refreshNow()
                guard !Task.isCancelled else { return }
                found = PhoneAdhocTerminal.newSession(
                    before: before,
                    now: TerminalSwitcher.entries(client.snapshot).map {
                        (session: $0.sessionId, project: $0.project, startedAt: $0.startedAt)
                    },
                    projectLabel: label, pressedAt: pressedAt)
                if found != nil { break }
                try? await Task.sleep(nanoseconds: pause)
            }
            guard !Task.isCancelled else { return }
            working = false
            guard let session = found else {
                refusal = first.isEmpty
                    ? "Started. It will show in the list when its first hook lands."
                    : "Started, but the new agent did not show up in time, so your first prompt was not typed. It will show in the list when its first hook lands; type the prompt there."
                return
            }
            if !first.isEmpty {
                let refused = await typePrompt(first, into: session)
                // Typed on the Mac, and only now gone from here.
                if refused == nil {
                    client.chatDrafts.sent(ChatDrafts.newTerminalKey, text: words, paths: [])
                }
                guard !Task.isCancelled else { return }
                if let refused {
                    refusal = "Started, but your first prompt was not typed: \(refused)"
                    openedSession = session
                    return
                }
            }
            open(session)
            dismiss()
        }
    }

    /// The Mac's own prompt and control refusals apply to this line; nil when
    /// it was typed.
    private func typePrompt(_ line: String, into session: String) async -> String? {
        let typed = await client.post(
            action: PhoneActions.terminalInput,
            fields: ["session_id": session, "text": line])
        return typed.ok ? nil : typed.detail
    }
}
