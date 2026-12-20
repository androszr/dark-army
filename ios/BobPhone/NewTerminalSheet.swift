import SwiftUI

/// + Terminal on the Terminals screen: pick a project, pick an assistant,
/// optionally write a first prompt, press Start. The Mac's
/// `AdhocTerminalSheet`, with the phone's arm-then-confirm in front of the
/// press (it opens a terminal on the Mac). On success it waits for the new
/// agent to appear and opens its terminal.
struct NewTerminalSheet: View {
    @ObservedObject var client: PhoneClient
    let sheets: PhoneSheetRouter
    /// The shared project choice's name (`""` is ALL).
    let activeProject: String
    @Environment(\.dismiss) private var dismiss
    @StateObject private var arm = Arm()

    @State private var root = ""
    @State private var tool = ""
    /// The local choice picked in "Run on", `""` for Claude's own servers.
    @State private var localModel = ""
    @State private var prompt = ""
    @State private var refusal = ""
    @State private var working = false
    @FocusState private var promptFocused: Bool
    /// The press's own work, kept so leaving the screen cancels it.
    @State private var startTask: Task<Void, Never>?
    /// The new agent, when its prompt could not be typed: Open stays here.
    @State private var openedSession = ""

    private var board: Board { client.snapshot.board }
    private var enrolled: [EnrolledProject] { client.snapshot.enrollment.enrolled }
    private var key: String { "\(root)|\(tool)|\(localModel)" }
    private var localChoices: [String] {
        PhoneAdhocTerminal.localChoices(
            tool: tool, models: board.localModels + board.routerModels,
            terminalSupported: client.snapshot.localModel.terminalSupported)
    }
    private var armed: Bool { arm.spawnTerminal == key }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text(PhoneAdhocTerminal.title)
                    .font(Theme.mono(15, weight: .medium))
                    .foregroundStyle(Theme.phosphorBright)
                    .accessibilityAddTraits(.isHeader)
                Text(PhoneAdhocTerminal.blurb)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)

                Picker("Project", selection: $root) {
                    if root.isEmpty { Text("Choose a project…").tag("") }
                    ForEach(enrolled) { project in
                        Text(project.label.isEmpty ? project.root : project.label)
                            .tag(project.root)
                    }
                }
                .pickerStyle(.menu)
                .font(Theme.mono(13))
                .frame(minHeight: 44)
                .accessibilityLabel("Project")

                Picker("Assistant", selection: $tool) {
                    ForEach(board.tools, id: \.self) { name in
                        Text(board.isInstalled(name) ? name : "\(name) (not installed)")
                            .tag(name)
                    }
                }
                .pickerStyle(.segmented)
                .accessibilityLabel("Assistant")

                // Claude on the local model, from the phone (`docs/local-model.md`).
                // Drawn only when the Mac says it takes the choice.
                if !localChoices.isEmpty {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Run on")
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.faint)
                        Picker("Run on", selection: $localModel) {
                            Text("Claude's servers").tag("")
                            ForEach(localChoices, id: \.self) { choice in
                                Text(Board.modelLabel(choice)).tag(choice)
                            }
                        }
                        .pickerStyle(.menu)
                        .font(Theme.mono(13))
                        .frame(minHeight: 44)
                        .accessibilityLabel("Run on")
                        if !PhoneAdhocTerminal.note(
                            picked: localModel, localNote: board.localNote,
                            routerNote: board.routerNote).isEmpty {
                            Text(PhoneAdhocTerminal.note(
                                picked: localModel, localNote: board.localNote,
                                routerNote: board.routerNote))
                                .font(Theme.mono(11))
                                .foregroundStyle(Theme.dim)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }

                VStack(alignment: .leading, spacing: 4) {
                    Text("First prompt, optional")
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                    TextField("", text: $prompt,
                              prompt: Text("Typed once it is up").foregroundStyle(Theme.faint),
                              axis: .vertical)
                        .font(Theme.mono(13))
                        .foregroundStyle(Theme.phosphor)
                        .focused($promptFocused)
                        .fieldWell(focused: promptFocused, multiline: true,
                                   onTap: { promptFocused = true })
                        .hidesKeyboard(when: promptFocused)
                        .accessibilityLabel("First prompt, optional")
                }

                if !refusal.isEmpty {
                    Text(refusal)
                        .font(Theme.mono(12))
                        .foregroundStyle(Theme.attention)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityLabel("Dark Army says: \(refusal)")
                }

                if !openedSession.isEmpty {
                    DecryptButton("Open its terminal") {
                        dismiss()
                        TerminalSwitcher.open(openedSession, client: client, sheets: sheets)
                    }
                    .buttonStyle(AlarmOutline(size: 12))
                }

                HStack(spacing: 8) {
                    DecryptButton("Cancel") { dismiss() }
                        .buttonStyle(AlarmOutline(color: Theme.dim, size: 12))
                        .disabled(working)
                    Spacer(minLength: 0)
                    DecryptButton(working ? "STARTING…"
                                  : armed ? PhoneAdhocTerminal.armedLabel
                                  : PhoneAdhocTerminal.startLabel) { press() }
                        .buttonStyle(AlarmOutline(color: armed ? Theme.alarm : Theme.phosphor, size: 12))
                        .disabled(working || !PhoneAdhocTerminal.canStart(root: root, tool: tool))
                        .accessibilityLabel(armed ? "Confirm starting a terminal, step two of two"
                                            : "Start a terminal, step one of two")
                }
            }
            .padding(14)
        }
        .background(Theme.bg)
        .onAppear {
            if root.isEmpty {
                root = PhoneAdhocTerminal.defaultRoot(active: activeProject, enrolled: enrolled)
            }
            if tool.isEmpty {
                tool = PhoneAdhocTerminal.defaultTool(tools: board.tools, installed: board.installed)
            }
        }
        .onChange(of: root) { _, _ in arm.disarm() }
        .onChange(of: tool) { _, _ in
            arm.disarm()
            localModel = ""
        }
        .onChange(of: localModel) { _, _ in arm.disarm() }
        .onDisappear {
            arm.disarm()
            startTask?.cancel()
        }
    }

    private func press() {
        guard PhoneAdhocTerminal.canStart(root: root, tool: tool), !working else { return }
        if arm.confirm(.spawnTerminal, id: key) {
            start()
        } else {
            refusal = ""
            arm.arm(.spawnTerminal, id: key)
        }
    }

    private func start() {
        working = true
        refusal = ""
        let chosenRoot = root
        let chosenTool = tool
        let chosenModel = PhoneAdhocTerminal.model(
            tool: tool, picked: localModel,
            models: board.localModels + board.routerModels)
        let line = PhoneAdhocTerminal.promptLine(prompt)
        let label = enrolled.first(where: { $0.root == chosenRoot })?.label ?? ""
        let pressedAt = Date().timeIntervalSince1970
        // Every bucket, so an agent that was finished or asleep before the
        // press is never taken for the new one.
        let before = Set(client.snapshot.agents.all.map(\.sessionId))
        startTask?.cancel()
        startTask = Task { @MainActor in
            let result = await client.post(
                action: PhoneActions.spawnTerminal,
                fields: chosenModel.isEmpty
                    ? ["root": chosenRoot, "tool": chosenTool]
                    : ["root": chosenRoot, "tool": chosenTool,
                       "model": chosenModel])
            guard !Task.isCancelled else { return }
            guard result.ok else {
                working = false
                refusal = result.detail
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
                try? await Task.sleep(nanoseconds: UInt64(PhoneAdhocTerminal.findPauseSeconds * 1_000_000_000))
            }
            guard !Task.isCancelled else { return }
            working = false
            guard let session = found else {
                refusal = line.isEmpty
                    ? "Started. It will show in the list when its first hook lands."
                    : "Started, but the new agent did not show up in time, so your first prompt was not typed. It will show in the list when its first hook lands; type the prompt there."
                return
            }
            if !line.isEmpty {
                // The Mac's own prompt and control refusals apply to this
                // line. A refusal is drawn here, in the Mac's words, and the
                // terminal stays on this screen's Open button rather than
                // hiding it.
                let typed = await client.post(
                    action: PhoneActions.terminalInput,
                    fields: ["session_id": session, "text": line])
                guard !Task.isCancelled else { return }
                if !typed.ok {
                    refusal = "Started, but your first prompt was not typed: \(typed.detail)"
                    openedSession = session
                    return
                }
            }
            dismiss()
            TerminalSwitcher.open(session, client: client, sheets: sheets)
        }
    }
}
