import SwiftUI

/// The approval strip: what the session wants to run, and the two answers.
///
/// Drawn in the stdout pane. No arm-then-confirm, unlike
/// Stop and Retire. Those are irreversible acts Dark Army initiates; this is a
/// question already on screen in the session's own terminal where one
/// keypress answers it. The command itself is shown instead, because that
/// is what makes one press safe. `inputPreview` is capped at three lines
/// so the reserved 110pt strip can still fit the buttons.
struct PermissionBar: View {
    let agent: Agent
    let prompt: PermissionPrompt
    @ObservedObject var actions: RowActions
    let client: DaemonClient

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack(spacing: 5) {
                Image(systemName: "hand.raised.fill")
                    .font(.system(size: 9))
                Text(prompt.summary)
                    .font(.system(size: 11.5, weight: .medium))
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .foregroundStyle(Theme.attention)

            // Buttons above the command so nickname + summary + Allow/Deny
            // stay above the 110pt fold; only the preview may scroll.
            if prompt.answerable {
            HStack(spacing: 8) {
                Button { answer(allow: true) } label: {
                    Label("Allow", systemImage: "checkmark")
                }
                .clickable()
                Button { answer(allow: false) } label: {
                    Label("Deny", systemImage: "xmark")
                }
                .clickable()
                Spacer(minLength: 0)
                Text("or answer in the terminal")
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.subtle)
            }
            .buttonStyle(.bordered)
            .controlSize(.small)
            } else {
                Text(prompt.answerNote)
                    .font(.system(size: 10.5))
                    .foregroundStyle(Theme.muted)
            }

            if !prompt.inputPreview.isEmpty {
                ScrollView {
                    Text(prompt.inputPreview)
                        .font(.system(size: 10.5, design: .monospaced))
                        .foregroundStyle(Theme.muted)
                        .lineLimit(3)
                        .fixedSize(horizontal: false, vertical: true)
                        .selectable(false)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxHeight: 42)
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .background(Theme.attention.opacity(0.10))
    }

    private func answer(allow: Bool) {
        actions.answerPermission(prompt, allow: allow, agent: agent, client: client)
    }
}

/// Answering an idle session without leaving the panel.
///
/// Shared by the old row and the attention strip. Drawn only when the
/// snapshot says Dark Army can reach this session. A button only where the
/// agent named a choice; Send stays disabled on an empty field. Hidden
/// by the caller when a prompt is up or the row is not stopped.
struct ReplyBar: View {
    let agent: Agent
    @ObservedObject var actions: RowActions
    let client: DaemonClient
    /// Dictation, the one client fact this bar draws.
    @ObservedObject var bar: AnswerBarBox
    var onFocusChange: (Bool) -> Void = { _ in }

    @State private var replyText = ""
    @FocusState private var fieldFocused: Bool

    /// The route the daemon says the next reply takes, in the placeholder
    /// and the Send button's help — so nobody guesses whether the channel
    /// was needed. The daemon names the route; the panel describes it.
    static func placeholder(replyVia: String) -> String {
        replyVia == "typed" ? "Reply — typed into its terminal…" : "Reply…"
    }

    static func sendHelp(replyVia: String) -> String {
        if replyVia == "codex" { return "Sent directly to this Codex session" }
        return replyVia == "typed"
            ? "Typed onto this session's own input line"
            : "Sent through Dark Army's channel"
    }

    #if DEBUG
    /// How many times a reply bar's `body` ran (`AnswerBarRedrawTests`).
    @MainActor static var bodyEvaluations = 0
    #endif

    var body: some View {
        #if DEBUG
        let _ = Self.bodyEvaluations += 1
        #endif
        let typed = replyText.trimmingCharacters(in: .whitespacesAndNewlines)
        let sending = actions.isSending(agent)
        return HStack(spacing: 6) {
            TextField(Self.placeholder(replyVia: agent.replyVia),
                      text: $replyText, axis: .vertical)
                .wrappingBox(lines: 1...4)
                .font(.system(size: 11.5))
                .focused($fieldFocused)
                .onSubmit(send)
                .disabled(sending)
            if bar.facts.dictation {
                DictateButton(focus: { fieldFocused = true })
                    .controlSize(.small)
            }
            if sending {
                // `.caret`, not `.line`: a sentence here would squeeze the
                // field a person is typing into.
                AgentChatterView(.caret, wait: .sending, seed: agent.id,
                                 spoken: "Sending your reply")
                    .id(agent.id)
            } else if typed.isEmpty, !agent.replyOptions.isEmpty {
                ForEach(agent.replyOptions, id: \.self) { option in
                    Button(option) { send(option) }
                        .clickable()
                }
            } else {
                Button("Send", action: send)
                    .clickable()
                    .disabled(typed.isEmpty)
                    .help(Self.sendHelp(replyVia: agent.replyVia))
            }
        }
        .controlSize(.small)
        .padding(.horizontal, 14)
        .padding(.bottom, 8)
        .onChange(of: fieldFocused) { _, focused in
            onFocusChange(focused)
        }
    }

    private func send() {
        actions.reply(agent, text: replyText, client: client)
        replyText = ""
    }

    private func send(_ option: String) {
        actions.reply(agent, text: option, client: client)
        replyText = ""
    }
}

/// One option of an `AskUserQuestion`, shared by the old row and the attention
/// strip for `ReplyBar`'s reason: two copies of one control drift.
///
/// A button only where `canType` says the daemon can type the answer into the
/// session's terminal; elsewhere the same words as plain secondary text,
/// because the label is worth reading even where it cannot be pressed. The
/// number is the same digit the terminal's dialog binds, so a reader can check
/// the two surfaces against each other. No arm-then-confirm — see
/// `RowActions.answerQuestion`. The label wraps to two lines rather than
/// truncating: it is a choice now, and a choice that ends in an ellipsis is
/// one nobody can make.
/// Whether answer rows draw at reading size (the Comm chat) rather than the
/// rail's compact 10.5pt, two lines at most.
private struct AnswerProseKey: EnvironmentKey { static let defaultValue = false }
extension EnvironmentValues {
    var answerProse: Bool {
        get { self[AnswerProseKey.self] }
        set { self[AnswerProseKey.self] = newValue }
    }
}

struct QuestionOptionRow: View {
    let agent: Agent
    let index: Int
    let label: String
    var detail: String = ""
    @ObservedObject var actions: RowActions
    let client: DaemonClient
    @Environment(\.answerProse) private var prose
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        if agent.canType {
            // While an answer is in flight every option is disabled and
            // dimmed, and the pressed one keeps full strength with a spinner
            // and "Sending…", so a press always shows it landed.
            let sending = actions.isSending(agent)
            let chosen = actions.pickedOption(agent) == index
            Button {
                actions.answerQuestion(agent, index: index, client: client)
            } label: {
                HStack(alignment: .center, spacing: 8) {
                    content(numberStyle: Theme.muted, labelStyle: Theme.text)
                    if sending && chosen {
                        LoadingLine(text: "Sending…", font: Theme.mono(10),
                                    color: Theme.muted)
                    }
                }
            }
            .buttonStyle(.bordered)
            .controlSize(.small)
            .clickable(!sending)
            .disabled(sending)
            .opacity(sending && !chosen ? 0.4 : 1)
            .accessibilityValue(sending && chosen ? "Sending your answer" : "")
            .animation(Motion.animation(.easeOut(duration: 0.15), reduced: reduceMotion),
                       value: sending)
        } else {
            content(numberStyle: Theme.subtle, labelStyle: Theme.muted)
        }
    }

    private func content(numberStyle: some ShapeStyle,
                         labelStyle: some ShapeStyle) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            HStack(alignment: .firstTextBaseline, spacing: 5) {
                Text("\(index + 1).")
                    .font(.system(size: 10.5).monospacedDigit())
                    .foregroundStyle(numberStyle)
                Text(label)
                    .font(prose ? Theme.prose(12.5) : .system(size: 10.5))
                    .foregroundStyle(labelStyle)
                    .lineLimit(prose ? nil : 2)
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !detail.isEmpty {
                Text(detail)
                    .font(prose ? Theme.prose(11) : .system(size: 10))
                    .foregroundStyle(Theme.faint)
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.leading, 18)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// The wrap-up slot under a stopped session. When the session is the
/// planning run of a Prep card it flagged as needing no work
/// (`BoardCard.noWorkDue`), the slot's one verb is **Delete card & close
/// terminal**: a single board Delete, which the daemon turns into closing
/// that planning terminal first (`_close_no_work_terminal`) and then
/// deleting the card. Every other session gets `WrapUpBar` under its usual
/// `canClose` gate. Observes the board's own feed, so the swap follows the
/// board without re-rendering on every agents-only frame.
struct NoWorkWrapUpSlot: View {
    let agent: Agent
    @ObservedObject var actions: RowActions
    let client: DaemonClient
    @ObservedObject private var feed: BoardFeed

    init(agent: Agent, actions: RowActions, client: DaemonClient) {
        self.agent = agent
        self.actions = actions
        self.client = client
        self.feed = client.boardFeed
    }

    var body: some View {
        if let card = Self.noWorkCard(board: feed.board, sessionId: agent.sessionId) {
            NoWorkWrapUpBar(card: card, client: client)
        } else if agent.canClose {
            WrapUpBar(agent: agent, actions: actions, client: client)
        }
    }

    /// The Prep card this session planned and flagged as needing no work,
    /// or nil. The board's own session rung (`card(forSession:)`), gated on
    /// the daemon-derived `noWorkDue`.
    static func noWorkCard(board: Board, sessionId: String) -> BoardCard? {
        guard let card = board.card(forSession: sessionId), card.noWorkDue else { return nil }
        return card
    }
}

/// Delete card & close terminal: the one primary under a planning run that
/// found nothing to plan. Arms first, the inline pair confirms — the
/// `WrapUpBar` rule — because both halves are irreversible.
struct NoWorkWrapUpBar: View {
    static let prompt = "Nothing to plan. Delete this card and close its terminal."
    static let button = "Delete card & close terminal"
    static let armedPrompt = "The card and the terminal both go; this cannot be undone."

    let card: BoardCard
    let client: DaemonClient
    @State private var armed = false
    @State private var busy = false
    @State private var refusal = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Divider().opacity(0.6)
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(armed ? Self.armedPrompt : Self.prompt)
                    .font(.system(size: 10.5))
                    .foregroundStyle(armed ? Theme.danger : Theme.muted)
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 8)
                if busy {
                    AgentChatterView(.caret, wait: .closing, seed: card.id,
                                     spoken: "Deleting the card")
                        .id(card.id)
                }
                Button { press() } label: {
                    Label(Self.button,
                          systemImage: armed ? "exclamationmark.triangle" : "trash")
                }
                .buttonStyle(AlarmOutline(variant: armed ? .danger : .primary, size: 11))
                .clickable()
                .disabled(busy)
                .reportsKeyboardFocus()
                .help("Deletes this card from the board and closes the planning terminal with it. Asks once more first.")
                .accessibilityLabel(armed ? "Confirm: delete card and close terminal"
                                          : Self.button)
                if armed {
                    Button("Cancel") { armed = false }
                        .buttonStyle(AlarmOutline(variant: .quiet, size: 11))
                        .clickable()
                        .reportsKeyboardFocus()
                }
            }
            .padding(.top, 8)
            if !refusal.isEmpty {
                Text(refusal)
                    .font(.system(size: 10.5))
                    .foregroundStyle(Theme.danger)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 4)
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
    }

    private func press() {
        guard armed else { armed = true; refusal = ""; return }
        armed = false
        busy = true
        PanelUsage.shared.cardVerb(.delete, via: .row, column: card.column, source: card.source)
        let id = card.id
        Task { @MainActor in
            let result = await client.boardDelete(id)
            busy = false
            if !result.ok { refusal = result.detail }
        }
    }
}

/// The end of reading: acknowledge the turn by closing the terminal tab.
/// Shared by the old row and the attention tile.
///
/// **Its own strip, under everything else, behind a hairline.** It was tempting
/// to hang it off the end of the reply bar — one more button beside Send, no
/// extra height — and that is wrong twice. It is not a reply: nothing is said to
/// the agent, the tab and the process both go, and a control that destroys
/// something must not sit a few points from the one that sends "ok". And the two
/// have *different reach* — the reply bar needs Dark Army's channel, this needs a VS
/// Code window that can dispose the tab — so hanging one off the other
/// would hide it on exactly the sessions where it still works.
///
/// The label states the consequence before the press and the risk after it, so
/// the armed state is never colour-alone.
struct WrapUpBar: View {
    static let prompt = "Done reading? Close this terminal tab and end the session."
    static let armedPrompt = Verbs.closeTerminal.noUndo ?? ""
    static let button = Verbs.closeTerminal.label
    static let armedButton = Verbs.closeTerminal.armedLabel

    let agent: Agent
    @ObservedObject var actions: RowActions
    let client: DaemonClient
    /// Horizontal margin. 14 on the old row, matching `ReplyBar`; 0 on the
    /// attention tile, which already carries its own.
    var inset: CGFloat = 14

    var body: some View {
        let armed = actions.armedWrapUp == agent.id
        let busy = actions.isWrappingUp(agent)
        return VStack(spacing: 0) {
            Divider().opacity(0.6)
            // One confirmation rule (UI audit B2): the first press arms and
            // the inline pair confirms, on the same line and at the same
            // trailing edge, so nothing jumps across the pane. The verb moves
            // one place left and Cancel takes the spot that armed it, so a
            // double click lands on Cancel, never on the close.
            if armed {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    caption(armed: true)
                    Spacer(minLength: 8)
                    if busy { closing }
                    closeButton(armed: true, busy: busy)
                    Button("Cancel") { actions.disarm() }
                        .buttonStyle(AlarmOutline(variant: .quiet, size: 11))
                        .clickable()
                        .reportsKeyboardFocus()
                }
                .padding(.top, 8)
            } else {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    caption(armed: false)
                    Spacer(minLength: 8)
                    if busy { closing }
                    closeButton(armed: false, busy: busy)
                }
                .padding(.top, 8)
            }
        }
        .buttonStyle(.bordered)
        .padding(.horizontal, inset)
        .padding(.top, 8)
        .padding(.bottom, 8)
    }

    private func caption(armed: Bool) -> some View {
        Text(armed ? Self.armedButton + " " + Self.armedPrompt : Self.prompt)
            .font(.system(size: 10.5))
            .foregroundStyle(armed ? Theme.danger : Theme.muted)
            .lineLimit(2)
            .fixedSize(horizontal: false, vertical: true)
    }

    private var closing: some View {
        AgentChatterView(.caret, wait: .closing, seed: agent.id,
                         spoken: "Closing the terminal")
            .id(agent.id)
    }

    private func closeButton(armed: Bool, busy: Bool) -> some View {
        Button { actions.wrapUp(agent, client: client) } label: {
            Label(Self.button,
                  systemImage: armed ? "exclamationmark.triangle" : "xmark.circle")
        }
        .clickable()
        .controlSize(.small)
        .tint(armed ? Theme.danger : nil)
        .disabled(busy)
        .reportsKeyboardFocus()
        .help(armed ? Self.armedButton
              : "Closes this session's terminal tab — the agent ends with it — and dismisses its card. Asks once more first.")
        .accessibilityLabel(Verbs.closeTerminal.spoken(armed: armed))
    }
}

/// `WrapUpBar`'s twin for a rate-limited Claude session: types
/// `/low-priority` onto the session's input line so it carries on in Claude
/// Code's low-priority mode. Drawn only where `agent.canLowPriority` says the
/// daemon would accept the press. The command is a toggle, which is why the
/// armed copy says so and the button is armed-then-confirmed.
struct LowPriorityBar: View {
    static let prompt = "This session hit its usage limit. Carry on in low priority?"
    static let armedPrompt = "Types the low-priority command into this terminal. Running it twice switches it back off."
    static let button = Verbs.lowPriority.label
    static let armedButton = Verbs.lowPriority.armedLabel

    /// The unarmed sentence, naming the automatic resume when one is
    /// scheduled so the person knows they need not do anything.
    static func prompt(resumeAt: Double?) -> String {
        guard let at = resumeAt else { return prompt }
        let clock = Date(timeIntervalSince1970: at)
            .formatted(date: .omitted, time: .shortened)
        return "This session hit its usage limit. Dark Army will continue it at \(clock), or carry on in low priority now?"
    }

    let agent: Agent
    @ObservedObject var actions: RowActions
    let client: DaemonClient
    var inset: CGFloat = 14

    var body: some View {
        let armed = actions.armedLowPriority == agent.id
        return VStack(spacing: 0) {
            Divider().opacity(0.6)
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(armed ? Self.armedPrompt : Self.prompt(resumeAt: agent.limitResumeAt))
                    .font(.system(size: 10.5))
                    .foregroundStyle(armed ? Theme.danger : Theme.muted)
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 8)
                Button { actions.lowPriority(agent, client: client) } label: {
                    Label(armed ? Self.armedButton : Self.button,
                          systemImage: armed ? "exclamationmark.triangle" : "tortoise")
                }
                .clickable()
                .controlSize(.small)
                .tint(armed ? Theme.danger : nil)
                .reportsKeyboardFocus()
                .help("Types /low-priority into this session's terminal and dismisses its card. The command is a toggle — running it twice switches low priority back off. Press twice to confirm.")
                .accessibilityLabel(Verbs.lowPriority.spoken(armed: armed))
            }
            .padding(.top, 8)
        }
        .buttonStyle(.bordered)
        .padding(.horizontal, inset)
        .padding(.top, 8)
        .padding(.bottom, 8)
    }
}

/// `LowPriorityBar`'s sibling: replaces a session stopped on its usage limit
/// by one on the local model that carries the same card on. Drawn only where
/// `agent.canSwitchLocal` says the daemon would accept the press; the offer
/// sentence is the daemon's (`agent.switchLocalOffer`).
struct SwitchLocalBar: View {
    static let button = Verbs.switchLocal.label
    static let armedButton = Verbs.switchLocal.armedLabel

    let agent: Agent
    @ObservedObject var actions: RowActions
    let client: DaemonClient
    var inset: CGFloat = 14

    var body: some View {
        let armed = actions.armedSwitchLocal == agent.id
        return VStack(spacing: 0) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(armed ? (Verbs.switchLocal.noUndo ?? "") : agent.switchLocalOffer)
                    .font(.system(size: 10.5))
                    .foregroundStyle(armed ? Theme.danger : Theme.muted)
                    .lineLimit(3)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 8)
                Button { actions.switchLocal(agent, client: client) } label: {
                    Label(armed ? Self.armedButton : Self.button,
                          systemImage: armed ? "exclamationmark.triangle" : "desktopcomputer")
                }
                .clickable()
                .controlSize(.small)
                .tint(armed ? Theme.danger : nil)
                .reportsKeyboardFocus()
                .help("Starts a fresh session on the local model with a brief of this work, moves the card to it and closes this terminal. Press twice to confirm.")
                .accessibilityLabel(Verbs.switchLocal.spoken(armed: armed))
            }
            .padding(.top, 8)
        }
        .buttonStyle(.bordered)
        .padding(.horizontal, inset)
        .padding(.bottom, 8)
    }
}

/// The agent's own next-step button: it finished work on Dark Army itself and
/// said, in its report's `dark-army-next` marker, that the app has to be
/// rebuilt and restarted to pick it up. Drawn only where `agent.rebuildOffered`
/// says so (the daemon checked the own checkout and clears it after a rebuild
/// that started later) and the Mac can rebuild at all. **No arm**: it sends the
/// same `Panel.send(action: "rebuild")` the top bar sends, and the menu bar's
/// one in-flight gate makes a second press a no-op.
struct RebuildBar: View {
    static let prompt = "This agent says Dark Army needs rebuilding and restarting to pick up its work."

    let agent: Agent
    let client: DaemonClient
    /// Rebuild state and whether this Mac can rebuild at all.
    @ObservedObject var bar: AnswerBarBox
    var inset: CGFloat = 14

    private var title: String {
        RebuildControl.title(label: bar.facts.rebuildLabel,
                             rebuilding: bar.facts.rebuilding,
                             outcome: bar.facts.rebuildOutcome)
    }

    #if DEBUG
    /// How many times a rebuild bar's `body` ran (`AnswerBarRedrawTests`).
    @MainActor static var bodyEvaluations = 0
    #endif

    var body: some View {
        #if DEBUG
        let _ = Self.bodyEvaluations += 1
        #endif
        if bar.facts.canRebuild { strip }
    }

    /// The hairline and padding live inside the `if`, so a hidden bar
    /// leaves no gap.
    private var strip: some View {
        VStack(spacing: 0) {
            Divider().opacity(0.6)
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(Self.prompt)
                    .font(.system(size: 10.5))
                    .foregroundStyle(Theme.muted)
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 8)
                Button { Panel.send(action: "rebuild") } label: {
                    Label(title, systemImage: "arrow.triangle.2.circlepath")
                }
                .clickable()
                .controlSize(.small)
                .disabled(bar.facts.rebuilding)
                .reportsKeyboardFocus()
                .accessibilityLabel(title)
                .accessibilityHint("Rebuilds Dark Army from this checkout and restarts it. Hosted terminals stay open.")
            }
            .padding(.top, 8)
        }
        .buttonStyle(.bordered)
        .padding(.horizontal, inset)
        .padding(.top, 8)
        .padding(.bottom, 8)
    }
}

/// Stop, drawn where it can be pressed. Before this bar the verb was a
/// secret letter (S) and its arm was invisible: `RowActions.armedStop` was
/// read by no view, so neither a pointer nor VoiceOver could stop a session
/// from the Mac. The same `RowActions.stop` the key sends — one armed row,
/// one six-second arm, one refusal slot — so the letter and the button are
/// the same gate. Drawn only where `agent.canStop` says the daemon would
/// accept the press; the daemon still re-checks by identity.
struct StopBar: View {
    static let prompt = "Stop this session? The agent ends at once."
    /// Armed, the strip asks `Verbs.stop.armedLabel` and then says this;
    /// the inline `[Cancel] [Stop]` pair confirms (UI audit B2).
    static let armedPrompt = "Ends this agent's run now. There is no undo."

    let agent: Agent
    @ObservedObject var actions: RowActions
    let client: DaemonClient
    var inset: CGFloat = 14

    var body: some View {
        let armed = actions.armedStop == agent.id
        let busy = actions.isStopping(agent)
        return ArmedVerbStrip(prompt: armed ? Verbs.stop.armedLabel + " " + Self.armedPrompt
                                            : Self.prompt,
                              armed: armed, inset: inset,
                              cancel: armed ? { actions.disarm() } : nil) {
            Button(Verbs.stop.label) {
                actions.stop(agent, client: client)
            }
            .buttonStyle(armed ? AlarmOutline(variant: .danger, size: 10)
                               : AlarmOutline(color: Theme.alarm, size: 10))
            .disabled(busy)
            .clickable(!busy)
            .accessibilityLabel(Verbs.stop.spoken(armed: armed))
        }
    }
}

/// Delete, drawn on an abandoned agent — `StopBar`'s twin over
/// `RowActions.retire` (the R key), which the daemon refuses for anything
/// not in the `abandoned` bucket at the moment of the press. Deletes the
/// record of a run that is already over, never the transcript.
struct DeleteBar: View {
    static let prompt = "Delete this abandoned agent's record? The transcript is kept."
    static let armedPrompt = "Deletes the record for good; the transcript stays."

    let agent: Agent
    @ObservedObject var actions: RowActions
    let client: DaemonClient
    var inset: CGFloat = 14

    var body: some View {
        let armed = actions.armedRetire == agent.id
        let busy = actions.isStopping(agent)
        return ArmedVerbStrip(prompt: armed ? Verbs.delete.armedLabel + " " + Self.armedPrompt
                                            : Self.prompt,
                              armed: armed, inset: inset,
                              cancel: armed ? { actions.disarm() } : nil) {
            Button(Verbs.delete.label) {
                actions.retire(agent, client: client)
            }
            .buttonStyle(armed ? AlarmOutline(variant: .danger, size: 10)
                               : AlarmOutline(color: Theme.alarm, size: 10))
            .disabled(busy)
            .clickable(!busy)
            .accessibilityLabel(Verbs.delete.spoken(armed: armed))
        }
    }
}

/// The strip `StopBar` and `DeleteBar` share: a hairline, the sentence that
/// says what the press does (alarm ink once armed, so the armed state is
/// words as well as colour), and the verb. Armed, the inline pair (UI audit
/// B2) stays on the question's line at the trailing edge — the verb, then
/// Cancel — so nothing jumps across the pane, and Cancel sits on the spot
/// that armed it, so a double click cannot stop or delete. Mission
/// Control's End and its extra-tab Close (`CommRail.swift`) confirm through
/// it too, drawn only while armed.
struct ArmedVerbStrip<Control: View>: View {
    let prompt: String
    let armed: Bool
    let inset: CGFloat
    var cancel: (() -> Void)? = nil
    @ViewBuilder let control: () -> Control

    var body: some View {
        VStack(spacing: 0) {
            Rectangle().fill(Theme.hair).frame(height: 1)
            if let cancel {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    question
                    Spacer(minLength: 8)
                    control()
                        .reportsKeyboardFocus()
                    Button("Cancel", action: cancel)
                        .buttonStyle(AlarmOutline(variant: .quiet, size: 10))
                        .clickable()
                        .reportsKeyboardFocus()
                }
                .padding(.top, 8)
            } else {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    question
                    Spacer(minLength: 8)
                    control()
                        .reportsKeyboardFocus()
                }
                .padding(.top, 8)
            }
        }
        .padding(.horizontal, inset)
        .padding(.top, 8)
        .padding(.bottom, 8)
    }

    private var question: some View {
        Text(prompt)
            .font(Theme.mono(10.5))
            .foregroundStyle(armed ? Theme.alarm : Theme.dim)
            .fixedSize(horizontal: false, vertical: true)
    }
}

enum Format {
    static func duration(_ seconds: Double) -> String {
        let s = Int(max(0, seconds))
        if s < 60 { return "\(s)s" }
        if s < 3600 { return "\(s / 60)m" }
        return "\(s / 3600)h \(String(format: "%02d", (s % 3600) / 60))m"
    }

    static func usd(_ value: Double) -> String {
        if value > 0 && value < 0.01 { return "<$0.01" }
        return String(format: "$%.2f", value)
    }

    static func count(_ value: Int) -> String {
        if value >= 1_000_000 { return String(format: "%.1fM", Double(value) / 1e6) }
        if value >= 1_000 { return String(format: "%.1fk", Double(value) / 1e3) }
        return "\(value)"
    }

    /// Parse the model id rather than look it up, so a newly-shipped model reads
    /// correctly without a code change — the same rule the menu bar follows.
    static func model(_ id: String?) -> String {
        guard var text = id, !text.isEmpty else { return "—" }
        if text.lowercased().hasPrefix("grok") {
            // grok-4.6 / grok-4.6-build → "Grok 4.6". Same parse-not-lookup
            // rule as the Claude families: a newly shipped id still reads.
            let rest = text.split(separator: "-").dropFirst()
            let version = rest.first.map(String.init) ?? ""
            return version.isEmpty ? "Grok" : "Grok \(version)"
        }
        let million = text.contains("[1m]")
        text = text.replacingOccurrences(of: "[1m]", with: "")
        let parts = text.split(separator: "-")
        var family = ""
        var version = ""
        for (i, part) in parts.enumerated() {
            if ["opus", "sonnet", "haiku", "fable"].contains(part.lowercased()) {
                family = part.capitalized
                if i + 1 < parts.count, Int(parts[i + 1]) != nil {
                    version = String(parts[i + 1])
                }
            }
        }
        if family.isEmpty { return text }
        return "\(family) \(version)\(million ? " (1M)" : "")"
            .trimmingCharacters(in: .whitespaces)
    }
}

/// Which harness an agent is running under.
///
/// The same two marks the menu-bar strip puts beside its budget percentages — a
/// radiating burst for Claude, a slanted X for Grok — so a reader who learned
/// them up there gets this for free. Shape rather than colour, like everything
/// else here that has to mean something.
///
/// Drawn rather than typed because there is no font that has both, and because a
/// letter ("C", "G") makes the reader decode before they can read.
/// A provider's mark, from the real artwork.
///
/// These were hand-drawn silhouettes until the actual logos were supplied, on
/// the reasoning — still sound, and still written out in `app.py`'s
/// `_draw_brand_mark` — that a nine-point mark is a silhouette and its only job
/// is to say which of the two accounts a number belongs to. What that reasoning
/// could not fix was being *wrong*: Grok's mark is a ring cut by a diagonal
/// blade, and the drawn stand-in was a slanted X, which is not a simplification
/// of that shape but a different one. Claude's burst was closer — the real mark
/// has twelve rays of uneven length rather than eight even ones.
///
/// **Template images, not colour art.** The PNGs are reduced to their alpha
/// channel at bake time, so AppKit paints them in whatever ink is current. That
/// is not a stylistic preference: Grok's mark is black, and this panel is
/// routinely dark, so shipping the original colours would put a black mark on a
/// dark ground — the same trap `_draw_brand_mark`, `_usage_image` and
/// `ICON_DISCONNECTED` were each caught by, which is why everything drawn here
/// takes its ink from the context rather than carrying its own.
struct ProviderMark: View {
    let provider: String
    var size: CGFloat = 9
    /// Ink. Secondary everywhere the mark is furniture beside a number; the
    /// caller passes its own when the mark sits inside something already
    /// coloured, where grey would read as a different kind of thing.
    var tint: Color = Theme.muted

    var body: some View {
        Group {
            if let image = Self.image(for: provider) {
                Image(nsImage: image)
                    .resizable()
                    .renderingMode(.template)
                    .interpolation(.high)
                    .aspectRatio(contentMode: .fit)
            } else {
                // Artwork missing from the bundle is a build problem, not a
                // reason to shift the layout: hold the slot and draw nothing.
                Color.clear
            }
        }
        .frame(width: size, height: size)
        .foregroundStyle(tint)
        .accessibilityLabel(Self.displayName(provider))
    }

    /// Loaded once per provider. `NSImage(contentsOf:)` hits the disk, and these
    /// marks are drawn on every agent row and every usage chip, on every push.
    private static var cache: [String: NSImage] = [:]

    /// Spoken and on-screen name. Same default as `image(for:)` — empty and
    /// unknown wear Claude's mark, so they also read "Claude".
    static func displayName(_ provider: String) -> String {
        switch provider {
        case "grok": return "Grok"
        case "codex": return "Codex"
        default: return "Claude"
        }
    }

    private static func image(for provider: String) -> NSImage? {
        let name: String
        switch provider {
        case "grok": name = "grok"
        case "codex": name = "codex"
        default: name = "claude"
        }
        if let hit = cache[name] { return hit }
        let ext = provider == "codex" ? "svg" : "png"
        guard let url = PanelResources.url(folder: "brand", file: "\(name)-mark.\(ext)"),
              let image = NSImage(contentsOf: url)
        else { return nil }
        image.isTemplate = true
        cache[name] = image
        return image
    }
}

private extension View {
    /// Text selection, but only where the text is fully laid out.
    ///
    /// A selectable `Text` that is *truncated* misbehaves twice over: it eats
    /// the tap its row is listening for, and a click can lay the whole string
    /// out past its own `lineLimit` — into a height the enclosing `LazyVStack`
    /// measured before the click and does not measure again, so the overflow
    /// paints across the rows below. Both were measured by clicking, not
    /// reasoned about.
    @ViewBuilder func selectable(_ on: Bool) -> some View {
        if on { textSelection(.enabled) } else { textSelection(.disabled) }
    }
}
