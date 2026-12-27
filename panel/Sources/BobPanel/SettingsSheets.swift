import AppKit
import Combine
import SwiftUI

// Where Settings takes typed words: a card over the dimmed page, inside the
// window's own view, so nothing can hold up a quit. One at a time
// (`SettingsWindowState.sheet`).

enum SettingsSheet: Identifiable, Equatable {
    case account
    case deployRemote(root: String, current: String)
    case routerModels(current: String)
    case routerKey
    /// `RelaySheet.swift`'s, with its own form.
    case relay(openLive: Bool)

    var id: String {
        switch self {
        case .account: return "account"
        case .deployRemote(let root, _): return "deploy:" + root
        case .routerModels: return "models"
        case .routerKey: return "key"
        case .relay: return "relay"
        }
    }
}

/// What the menu bar will take for the router (`router_models.valid_name`,
/// `valid_key`): it drops the rest without a word, so the sheet says it first.
enum RouterWords {
    static func keyProblem(_ key: String) -> String? {
        let fits = (8...256).contains(key.unicodeScalars.count)
            && key.unicodeScalars.allSatisfy { (0x21...0x7e).contains($0.value) }
        return fits ? nil
            : "A key is 8 to 256 plain letters, digits and signs, with no spaces."
    }

    private static let name = #"^(?=.{1,120}$)(?!.*\.\.)[A-Za-z0-9][A-Za-z0-9._:@+-]*"#
        + #"(?:/[A-Za-z0-9][A-Za-z0-9._:@+-]*){0,4}$"#

    static func modelsProblem(_ typed: String) -> String? {
        let names = typed.split { $0 == "," || $0.isNewline }
            .map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
        if names.count > 50 { return "That is more than 50 names." }
        guard let bad = names.first(where: {
            $0.range(of: name, options: .regularExpression) == nil
        }) else { return nil }
        return "\"\(bad.prefix(60))\" is not a model name. Write each one exactly as the "
            + "router shows it."
    }
}

/// What is typed in the open sheet, what is wrong with it, and what is sent.
/// The words live here and nowhere else, and go when the sheet closes.
@MainActor
final class SettingsSheetForm: ObservableObject {
    static let noAnswer = "Dark Army did not answer."
    static let projectGone = "This project is no longer enrolled. Nothing was sent."

    let sheet: SettingsSheet
    @Published var text = "" {
        didSet { if text != oldValue { problem = "" } }
    }
    /// An account's own folder; nil makes a new one.
    @Published var folder: String? {
        didSet { if folder != oldValue { problem = "" } }
    }
    @Published private(set) var problem = ""
    /// An account being set up: the sheet waits for the answer.
    @Published private(set) var busy = false

    /// How long it waits for one.
    var limit: Double = 60
    private let actions: SettingsActions
    private var known: Set<String> = []
    private var answer: AnyCancellable?
    private var clock: Task<Void, Never>?

    init(_ sheet: SettingsSheet, actions: SettingsActions) {
        self.sheet = sheet
        self.actions = actions
        // The key is never given back to its field.
        switch sheet {
        case .deployRemote(_, let current):
            // A kept address that cannot work says so as the sheet opens, and a
            // password in one is not drawn.
            text = DeployRemoteSetting.shown(current)
            problem = DeployRemoteSetting.problem(current) ?? ""
        case .routerModels(let current): text = current
        case .account, .routerKey, .relay: break
        }
    }

    private var typed: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }

    var canAct: Bool {
        switch sheet {
        case .account: return !busy && !typed.isEmpty
        case .routerKey: return !typed.isEmpty
        case .deployRemote, .routerModels: return true
        case .relay: return false
        }
    }

    func act() {
        guard canAct, actions.state.sheet == sheet else { return }
        switch sheet {
        case .account:
            sendAccount()
        case .deployRemote(let root, _):
            guard actions.client.snapshot.enrollment.enrolled.contains(where: { $0.root == root })
            else { return problem = Self.projectGone }
            if let why = DeployRemoteSetting.problem(typed) { return problem = why }
            Panel.send(action: "set_deploy_remote_root", value: ["root": root, "remote": typed])
            close()
        case .routerModels:
            if let why = RouterWords.modelsProblem(text) { return problem = why }
            Panel.send(action: "set_model_router_models", value: text)
            close()
        case .routerKey:
            if let why = RouterWords.keyProblem(typed) { return problem = why }
            // It rides the stdout pipe only; nothing logs or tracks it.
            Panel.send(action: "set_model_router_key", value: typed)
            close()
        case .relay:
            break
        }
    }

    func close() {
        forget()
        if actions.state.sheet == sheet { actions.state.sheet = nil }
    }

    /// The sheet went, whichever way.
    func forget() {
        text = ""
        folder = nil
        busy = false
        answer = nil
        clock?.cancel()
        clock = nil
    }

    // MARK: an account's answer

    private func sendAccount() {
        var request = ["label": typed]
        if let folder { request["folder"] = folder }
        problem = ""
        busy = true
        known = Set(actions.client.context.settings.launchAccounts.map(\.id))
        answer = actions.client.$context.dropFirst().sink { [weak self] context in
            let settings = context.settings
            DispatchQueue.main.async { self?.heard(settings) }
        }
        let wait = limit
        clock = Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(max(wait, 0) * 1_000_000_000))
            guard !Task.isCancelled, let self, self.busy else { return }
            self.stopWaiting(Self.noAnswer)
        }
        Panel.send(action: "add_launch_account", value: request)
    }

    /// The menu bar's next picture: still at it, refused, or the account is
    /// there.
    private func heard(_ settings: DaemonClient.Settings) {
        guard busy, !settings.accountBusy.contains("new") else { return }
        if settings.launchAccounts.contains(where: { !known.contains($0.id) }) {
            close()
        } else if !settings.accountError.isEmpty {
            stopWaiting(settings.accountError.prefix(1).uppercased()
                + settings.accountError.dropFirst())
        }
    }

    private func stopWaiting(_ words: String) {
        busy = false
        answer = nil
        clock?.cancel()
        problem = words
    }
}

/// One card over the dimmed page. A press outside it does nothing: typed
/// words would be lost.
struct SettingsSheetLayer<Content: View>: View {
    let title: String
    let detail: String
    let act: String
    let canAct: Bool
    let busy: Bool
    var busyWords = "Setting it up"
    let onAct: () -> Void
    let onCancel: () -> Void
    @ViewBuilder let content: () -> Content

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        ZStack {
            Rectangle().fill(.black).opacity(0.5)
                .contentShape(Rectangle())
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 14) {
                VStack(alignment: .leading, spacing: 6) {
                    Text(title)
                        .lookFont(.lead)
                        .foregroundStyle(Look.text)
                        .accessibilityAddTraits(.isHeader)
                    Text(detail)
                        .lookFont(.body)
                        .foregroundStyle(Look.muted)
                }
                .fixedSize(horizontal: false, vertical: true)
                content()
                HStack(spacing: Look.Size.gap) {
                    if busy { LookLoading(busyWords).fixedSize() }
                    Spacer(minLength: 0)
                    LookVerbButton(verb: LookVerb(id: "cancel", title: "Cancel", role: .quiet,
                                                  key: "esc", action: onCancel))
                    LookVerbButton(verb: LookVerb(id: "act", title: act, role: .main,
                                                  key: "↩", action: onAct))
                        .keyboardShortcut(.defaultAction)
                        .disabled(!canAct)
                }
            }
            .padding(20)
            .frame(maxWidth: 560)
            .background(shape.fill(Look.card))
            .lookContrastEdge(shape)
            .background(SettingsSheetCaret())
            .padding(Look.Size.edge)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .accessibilityElement(children: .contain)
        .accessibilityAddTraits(.isModal)
    }
}

/// Puts the caret in the card's first field as it opens.
private struct SettingsSheetCaret: NSViewRepresentable {
    func makeNSView(context: Context) -> Probe { Probe() }
    func updateNSView(_ view: Probe, context: Context) {}

    final class Probe: NSView {
        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            guard window != nil else { return }
            DispatchQueue.main.async { [weak self] in self?.takeCaret() }
        }

        private func takeCaret() {
            guard let window, let page = window.contentView else { return }
            let card = convert(bounds, to: nil)
            func fields(_ view: NSView) -> [NSTextField] {
                ((view as? NSTextField).map { [$0] } ?? []) + view.subviews.flatMap(fields)
            }
            let first = fields(page)
                .filter { $0.isEditable && $0.isEnabled }
                .map { (field: $0, frame: $0.convert($0.bounds, to: nil)) }
                .filter { card.contains(NSPoint(x: $0.frame.midX, y: $0.frame.midY)) }
                .max { $0.frame.midY < $1.frame.midY }
            if let first { window.makeFirstResponder(first.field) }
        }
    }
}

/// The keyboard back on the button that opened a sheet, ringed: Return or
/// Space presses it again. A Mac button takes no keyboard of its own unless
/// the person asked for that, so a stop is put behind it until focus moves on.
struct SettingsSheetReturn: ViewModifier {
    let rowId: String
    @ObservedObject var state: SettingsWindowState
    let press: () -> Void
    @State private var held = false
    @FocusState private var here: Bool
    @AccessibilityFocusState private var spoken: Bool

    func body(content: Content) -> some View {
        content
            .accessibilityFocused($spoken)
            .background {
                if held {
                    Color.clear
                        .focusable()
                        .focused($here)
                        .focusEffectDisabled()
                        .onKeyPress(keys: [.return, .space], phases: .down) { _ in
                            press()
                            return .handled
                        }
                        .accessibilityHidden(true)
                        .onAppear {
                            DispatchQueue.main.async {
                                here = true
                                spoken = true
                            }
                        }
                }
            }
            .lookFocusRing(RoundedRectangle(cornerRadius: Look.Size.control / 2,
                                            style: .continuous), on: held && here)
            .onChange(of: state.returnRow) { _, _ in
                if state.takeReturn(rowId) { held = true }
            }
            .onChange(of: here) { _, now in if !now { held = false } }
    }
}

/// The open sheet: its words, its field and its press.
struct SettingsSheetView: View {
    let actions: SettingsActions
    @StateObject private var form: SettingsSheetForm

    init(sheet: SettingsSheet, actions: SettingsActions) {
        self.actions = actions
        _form = StateObject(wrappedValue: SettingsSheetForm(sheet, actions: actions))
    }

    var body: some View {
        SettingsSheetLayer(title: words.title, detail: words.detail, act: words.act,
                           canAct: form.canAct, busy: form.busy,
                           onAct: form.act, onCancel: form.close) {
            content.onSubmit(form.act)
        }
        .onDisappear(perform: form.forget)
    }

    private var words: (title: String, detail: String, act: String) {
        switch form.sheet {
        case .account:
            return ("Add a Claude account",
                    "Dark Army keeps a separate folder for each account; you sign in there "
                        + "yourself.", "Set up")
        case .deployRemote(let root, _):
            let name = actions.client.snapshot.enrollment.enrolled
                .first { $0.root == root }?.label
                ?? URL(fileURLWithPath: root).lastPathComponent
            return ("Where \(name) is deployed",
                    "A git remote name such as origin, or its URL. It must be one of this "
                        + "project's git remotes.", "Save")
        case .routerModels:
            return ("Model names",
                    "Model names to offer when the router lists none, separated by commas or "
                        + "new lines, exactly as the router shows them.", "Save")
        case .routerKey:
            return ("Model router client key",
                    "Only if the router asks for one. It is kept in a file only you can read "
                        + "and handed to agents through that file; it is never shown again.",
                    "Save")
        case .relay:
            return ("", "", "")
        }
    }

    @ViewBuilder
    private var content: some View {
        switch form.sheet {
        case .account:
            LookField("Name", text: $form.text, hint: "Such as Work.", problem: form.problem)
            LookChoiceRow("Folder", value: form.folder.map {
                ($0 as NSString).abbreviatingWithTildeInPath
            } ?? "Make a new folder for it") {
                Button("Make a new folder for it") { form.folder = nil }
                Button("Use a folder I already have…") {
                    if let picked = SettingsActions.accountFolderPicker() {
                        form.folder = picked.path
                    }
                }
            }
            .disabled(form.busy)
            Text(SettingsActions.accountConfirmation)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        case .deployRemote:
            LookField("Deploy address", text: $form.text,
                      hint: "Leave it empty to push to the branch's own upstream.",
                      mono: true, problem: form.problem)
        case .routerModels:
            LookField("Model names", text: $form.text, hint: "Such as provider/model.",
                      many: true, mono: true, problem: form.problem)
        case .routerKey:
            LookField("Client key", text: $form.text,
                      hint: actions.client.context.settings.modelRouterKeySet
                          ? "A key is stored. Saving replaces it." : "No key stored.",
                      secure: true, problem: form.problem)
        case .relay:
            EmptyView()
        }
    }
}
