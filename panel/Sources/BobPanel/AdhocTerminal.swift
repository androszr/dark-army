import SwiftUI

/// Starting an assistant with **no card behind it** — the "+" ("+ Terminal")
/// beside the top bar's usage rings, and the small sheet it opens.
///
/// The rules live here as pure functions and the two views below read them
/// and re-derive nothing, which is the same split `PipelineBand` and
/// `RailLayout` keep: what is offered, and to whom, is a decision that can be
/// tabled in a test, and a `body` that decides it cannot be.
///
/// Nothing here talks to the board. The daemon's `spawn_terminal` writes no
/// card, moves no column and touches `board.db` not at all — the session it
/// produces is an ordinary one that turns up in the fleet like any other.
enum AdhocSpawn {

    /// Whether the button is drawn at all.
    ///
    /// **Absent, never inert**, and every one of the five terms is a
    /// different reason for that: `supported` is the version marker (an older
    /// daemon publishes no key, which decodes false), `dispatchEnabled` is
    /// the one switch that removes Dark Army-as-launcher, `enrollmentAvailable` is
    /// the daemon *stating* it has an enrolment ledger rather than the panel
    /// inferring one from an empty list, `enrolled` is the offer set — with
    /// nothing enrolled there is no folder to start in — and `tools` is what
    /// this Mac can actually launch. A button present with any of them false
    /// is a promise the app cannot keep.
    static func shouldOffer(dispatchEnabled: Bool,
                            enrollmentAvailable: Bool,
                            enrolled: [EnrolledProject],
                            tools: [String]) -> Bool {
        dispatchEnabled && enrollmentAvailable
            && !enrolled.isEmpty && !tools.isEmpty
    }

    /// The folders on offer: the ledger's own list, in the ledger's own
    /// order, with nothing re-sorted and nothing filtered. The daemon
    /// re-reads the same ledger under its dispatch lock at the press, so a
    /// folder un-enrolled between the offer and the press is refused there,
    /// in words — this list is a convenience, never the gate.
    static func candidates(_ enrolled: [EnrolledProject]) -> [EnrolledProject] {
        enrolled
    }

    /// Whether Start may be pressed: a folder and an assistant, both chosen.
    /// Everything else the daemon decides, and its refusal is drawn verbatim.
    static func canStart(root: String, tool: String) -> Bool {
        !root.isEmpty && !tool.isEmpty
    }

    /// The "Run on" choices: the daemon's local choices (`local:<tag>`), for
    /// Claude only and only where the daemon says it takes a model on
    /// `spawn_terminal` — an older daemon would ignore the field and start on
    /// Claude's servers, so the row is **absent, never inert** there.
    static func localChoices(tool: String, models: [String],
                             terminalSupported: Bool) -> [String] {
        tool == "claude" && terminalSupported ? models : []
    }

    /// What the press sends as `model`: the Ollama tag of the picked local
    /// choice, the whole `router:<name>` of a model router pick, `""`
    /// otherwise (Claude's own servers). Byte-equal with the phone's
    /// `AdhocSpawn.model`.
    static func model(tool: String, picked: String, models: [String]) -> String {
        guard tool == "claude", models.contains(picked) else { return "" }
        if picked.hasPrefix("local:") { return String(picked.dropFirst(6)) }
        if picked.hasPrefix("router:") { return picked }
        return ""
    }

    /// The caveat drawn under the "Run on" row for a pick: the model
    /// router's for a `router:` pick, the local model's for a `local:` one,
    /// nothing for Claude's own servers. Byte-equal with the phone's.
    static func note(picked: String, localNote: String,
                     routerNote: String) -> String {
        if picked.hasPrefix("router:") { return routerNote }
        if picked.hasPrefix("local:") { return localNote }
        return ""
    }
}

/// A terminal asked for whose row has not come: `spawn_terminal` answers with
/// no session id, so it is the first new row of that project.
struct AdhocArrival: Equatable {
    /// The project's name, as its rows carry it.
    let project: String
    /// Every terminal listed when Start was pressed.
    let known: Set<String>

    /// The new terminal, once it is listed.
    func arrived(in entries: [TerminalTabs.Entry]) -> String? {
        entries.first { $0.project == project && !known.contains($0.sessionId) }?.sessionId
    }

    /// The name a folder's rows carry: the open project's, else the ledger's.
    static func project(root: String, roots: [String: String],
                        enrolled: [EnrolledProject]) -> String {
        roots.first { $0.value == root }?.key
            ?? enrolled.first { $0.root == root }?.label ?? ""
    }
}

/// Pick a folder, pick an assistant, press Start.
///
/// A sheet on the panel window (`DraftsSheet`'s pattern) rather than a
/// popover: this app draws no popovers, and `PanelExit.requested` already
/// ends every attached sheet before terminating, which a popover would not
/// be covered by.
struct AdhocTerminalSheet: View {
    let projects: [EnrolledProject]
    let tools: [String]
    let installed: [String: Bool]
    @Binding var root: String
    @Binding var tool: String
    /// The local choices the "Run on" row offers (empty hides the row), the
    /// caveat sentence under it, and the pick (`""` is Claude's servers).
    var localChoices: [String] = []
    var localNote = ""
    var routerNote = ""
    @Binding var localModel: String
    /// The daemon's own words on a refusal, drawn verbatim — the board draws
    /// `dispatch_error` the same way, and a sentence Dark Army composed always
    /// beats one this view invents.
    let refusal: String
    let working: Bool
    let start: () -> Void
    @Environment(\.dismiss) private var dismiss

    private var canStart: Bool {
        !working && AdhocSpawn.canStart(root: root, tool: tool)
    }

    /// Why Start waits, said beside it.
    static func waits(root: String, tool: String, working: Bool) -> String {
        if working { return "Starting\u{2026}" }
        if root.isEmpty { return "Choose a project first." }
        return tool.isEmpty ? "Choose an assistant first." : ""
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            VStack(alignment: .leading, spacing: 4) {
                Text("New terminal")
                    .lookFont(.lead)
                    .foregroundStyle(Look.text)
                    .accessibilityAddTraits(.isHeader)
                Text("An assistant in a project, with no card behind it.")
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }

            field("Project") {
                Picker("Project", selection: $root) {
                    if root.isEmpty {
                        // A placeholder only while nothing is chosen, so the menu
                        // never offers "no project" as an answer.
                        Text("Choose a project…").tag("")
                    }
                    ForEach(AdhocSpawn.candidates(projects)) { project in
                        Text(project.label.isEmpty ? project.root : project.label)
                            .tag(project.root)
                    }
                }
                .labelsHidden()
                .clickable()
                .lookFont(.body)
            }

            field("Assistant") {
                if ProviderChoice.wordChipOnly(tools: tools, selected: tool) {
                    // Never a menu: nothing offered, or a chosen assistant
                    // no longer offered, is an inert word chip that says so.
                    Text(tool.isEmpty ? "—" : tool)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .accessibilityLabel(ProviderChoice.groupLabel)
                        .accessibilityValue(ProviderChoice.value(
                            selected: tool, name: ProviderMark.displayName))
                } else {
                    ProviderSwitch(tools: tools, installed: installed, selected: tool,
                                   interactive: true, showsNobody: false,
                                   pick: { tool = $0 })
                }
            }

            if !localChoices.isEmpty {
                field("Runs on") {
                    // A Menu, not a Picker: the sheet's one Picker is the
                    // project's (`test_the_adhoc_sheet_keeps_only_the_project_picker`).
                    Menu {
                        Button("Claude's servers") { localModel = "" }
                        ForEach(localChoices, id: \.self) { choice in
                            Button(Board.modelLabel(choice)) { localModel = choice }
                        }
                    } label: {
                        Text(localModel.isEmpty ? "Claude's servers"
                                                : Board.modelLabel(localModel))
                            .lookFont(.body)
                    }
                    .menuStyle(.borderlessButton)
                    .fixedSize()
                    .clickable()
                    .accessibilityLabel("Runs on")
                    if !AdhocSpawn.note(picked: localModel, localNote: localNote,
                                        routerNote: routerNote).isEmpty {
                        Text(AdhocSpawn.note(picked: localModel, localNote: localNote,
                                             routerNote: routerNote))
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }

            if !refusal.isEmpty {
                LookRefused(words: refusal, retry: canStart ? start : nil)
            }

            HStack(spacing: 8) {
                Text(Self.waits(root: root, tool: tool, working: working))
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 8)
                LookVerbButton(verb: LookVerb(id: "cancel", title: "Cancel", role: .quiet,
                                              key: "esc", action: { dismiss() }))
                    .keyboardShortcut(.cancelAction)
                LookVerbButton(verb: LookVerb(id: "start", title: "Start", role: .main,
                                              key: "\u{2318}\u{21A9}", action: start))
                    .keyboardShortcut(.return, modifiers: .command)
                    .disabled(!canStart)
            }
        }
        .padding(20)
        .frame(width: 400)
        .background(Look.canvas)
        .preferredColorScheme(.dark)
    }

    private func field<Control: View>(_ name: String,
                                      @ViewBuilder _ control: () -> Control) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(name)
                .lookFont(.detail, .semibold)
                .foregroundStyle(Look.muted)
                .accessibilityHidden(true)
            control()
        }
    }
}
