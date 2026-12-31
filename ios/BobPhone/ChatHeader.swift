import SwiftUI

/// What the message field tells the bar above it. While it has the caret the
/// bar folds into `FocusStrip`; the strip's ⌄ and jump label talk back.
@MainActor
final class ChatChrome: ObservableObject {
    static let shared = ChatChrome()
    /// Whose field has the caret: `""` none, else `chief` or `lead`.
    @Published var fieldOwner = ""
    /// The jump's words while the reader is scrolled up and the keyboard is
    /// up, `""` otherwise.
    @Published var jumpLabel = ""
    @Published var closeSignal = 0
    @Published var jumpSignal = 0
    #if DEBUG
    /// A test's stand-in for a press it cannot make: `send`, `full`,
    /// `smaller` or `edit:<receipt id>`. Nothing in the app writes it.
    @Published var standIn = ""
    #endif

    func field(_ owner: String, focused: Bool) {
        if focused {
            fieldOwner = owner
        } else if fieldOwner == owner {
            fieldOwner = ""
            jumpLabel = ""
        }
    }
}

/// Who the Chief Agent is just now, read off the snapshot for both the bar
/// and his own screen.
@MainActor
struct ChiefNow {
    var status = "off"
    var sessionId = ""
    var waiting = false
    var questions = 0

    init(_ client: PhoneClient) {
        let mission = client.snapshot.mission
        questions = ChiefQueuePane.awakeCount(mission.chiefAsks)
        guard mission.available else { status = "older"; return }
        guard let tab = mission.tabs.first(where: { $0.chief && $0.alive }) else { return }
        let row = client.snapshot.agents.row(session: tab.sessionId)
        sessionId = tab.sessionId
        status = CommRules.status(available: true, alive: tab.alive, exited: false,
                                  sessionId: tab.sessionId, rowState: row?.1 ?? "")
        waiting = row?.1 == "waiting" || !(row?.0.questionList ?? []).isEmpty
    }

    var face: LookFace.State {
        if waiting { return .needsYou }
        return status == "thinking" || status == "ready" ? .working : .quiet
    }
}

extension PhoneClient {
    /// The Mac's silence in words (`Last heard 12 min ago`), `""` while it
    /// answers.
    func silentWords(at now: Date = Date()) -> String {
        let standing = LinkStanding.at(now, status: status, lastHeard: lastHeard,
                                       away: knowsItIsAway)
        guard standing != .fine, snapshot.generatedAt != 0 else { return "" }
        let asOf = (lastHeard ?? pictureAsOf)?.timeIntervalSince1970 ?? 0
        return ChatPageRules.lastHeard(
            PillRule.ageWords(asOf: asOf, now: now.timeIntervalSince1970))
    }

    /// The Mac is not answering (`LinkStanding`), whichever way it is
    /// reached: what "waits for your Mac" means.
    var macIsSilent: Bool {
        LinkStanding.at(Date(), status: status, lastHeard: lastHeard,
                        away: knowsItIsAway) != .fine
    }

    /// How long `session` has worked on the person's last line.
    func workingSeconds(_ session: String, now: Date = Date()) -> Double? {
        let turns = conversationCache.turns(session).map {
            CommChat.Turn(seq: $0.seq, kind: $0.kind, ts: $0.ts, text: $0.text)
        }
        let since = CommChat.liveStep(turns).since
        return since > 0 ? max(0, now.timeIntervalSince1970 - since) : nil
    }
}

/// The face, name and state in the bar, the second line kept up to date.
struct ChatHeader: View {
    let lead: LookTopLead?
    let name: String
    let face: LookTopFace
    let status: String
    let waiting: Bool
    let session: String
    var pill: LookPill?
    var buttons: [LookBarButton] = []
    @ObservedObject var client: PhoneClient

    var body: some View {
        // Working time passes on its own; nothing publishes it.
        TimelineView(.periodic(from: .now, by: 1)) { context in
            LookTopBar(lead: lead, title: name,
                       detail: ChatPageRules.stateWords(
                           status: status, waiting: waiting,
                           silent: client.silentWords(at: context.date),
                           working: client.workingSeconds(session, now: context.date)),
                       pill: pill, buttons: buttons, face: face)
        }
    }
}

/// The bar while the message field has the caret: one glass strip 40 pt high.
/// Its targets stay 44 pt by reaching past the strip's edge.
struct FocusStrip: View {
    let face: LookTopFace
    let name: String
    let state: String
    /// How many wait for the person; 0 draws no label.
    let count: Int
    var openCount: () -> Void = {}
    @ObservedObject var chrome = ChatChrome.shared
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    static let height: CGFloat = 40

    private var spoken: String {
        var parts = [name, state.lowercased()]
        if count > 0 { parts.append(count == 1 ? "1 needs you" : "\(count) need you") }
        return parts.joined(separator: ", ")
    }

    var body: some View {
        let shape = Capsule()
        HStack(spacing: 8) {
            LookFace(slug: face.slug, state: face.state, size: 22)
            Text(name)
                .lookFont(.detail, .semibold)
                .foregroundStyle(Look.text)
                .lineLimit(1)
            // At the largest sizes the state's word goes first.
            if !dynamicTypeSize.isAccessibilitySize {
                Text(state)
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                    .lineLimit(1)
            }
            Spacer(minLength: 0)
            if !chrome.jumpLabel.isEmpty {
                DecryptButton(action: { chrome.jumpSignal += 1 }) {
                    Text(dynamicTypeSize.isAccessibilitySize
                         ? ChatPageRules.shortJump(chrome.jumpLabel) : chrome.jumpLabel)
                        .lookFont(.fine, .semibold)
                        .foregroundStyle(Look.accent)
                        .frame(minWidth: Look.Size.target, minHeight: Look.Size.target)
                        .contentShape(Rectangle())
                        .background(ChatFrameMark(kind: "strip-jump"))
                }
                .buttonStyle(.plain)
                .accessibilityLabel(chrome.jumpLabel)
            }
            if count > 0 {
                DecryptButton(action: openCount) {
                    Text("\(count)")
                        .lookFont(.fine, .semibold)
                        .foregroundStyle(Look.needsFillInk)
                        .padding(.horizontal, 9)
                        .frame(minHeight: 24)
                        .background(Capsule().fill(Look.needsFill))
                        .frame(minWidth: Look.Size.target, minHeight: Look.Size.target)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
            DecryptButton(action: { chrome.closeSignal += 1 }) {
                Image(systemName: "chevron.down")
                    .accessibilityHidden(true)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .frame(width: Look.Size.target, height: Look.Size.target)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Close keyboard")
        }
        .padding(.leading, 9)
        .padding(.trailing, 4)
        .frame(height: Self.height)
        .lookGlass(in: shape)
        .padding(.horizontal, Look.Size.edge)
        .padding(.vertical, LookTopBar.verticalPadding)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken)
        .accessibilityAction(named: "Open the queue") { openCount() }
        .accessibilityAction(named: "Newest") { chrome.jumpSignal += 1 }
        .accessibilityAction(named: "Close keyboard") { chrome.closeSignal += 1 }
    }
}

/// Every lead, the waiting ones first, and *Open another lead*.
struct LeadPicker: View {
    struct Lead: Identifiable {
        /// The terminal's tab id, `""` for main.
        let id: String
        var name: String
        var slug: String
        var waiting: Bool
        var line: String
    }

    let leads: [Lead]
    let shown: String
    let choose: (String) -> Void
    let open: () -> Void
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 4) {
                ForEach(leads.filter(\.waiting) + leads.filter { !$0.waiting }) { lead in
                    DecryptButton(action: {
                        choose(lead.id)
                        dismiss()
                    }) {
                        HStack(spacing: 10) {
                            LookFace(slug: lead.slug, state: lead.waiting ? .needsYou : .working)
                            VStack(alignment: .leading, spacing: 1) {
                                Text(lead.name)
                                    .lookFont(.strong)
                                    .foregroundStyle(Look.text)
                                Text(lead.line)
                                    .lookFont(.detail)
                                    .foregroundStyle(lead.waiting ? Look.needsYou : Look.muted)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            Spacer(minLength: 0)
                        }
                        .frame(minHeight: Look.Size.row)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(lead.id == shown ? .isSelected : [])
                }
                Divider()
                DecryptButton(action: {
                    dismiss()
                    open()
                }) {
                    Label("Open another lead", systemImage: "plus")
                        .lookFont(.body)
                        .foregroundStyle(Look.text)
                        .frame(maxWidth: .infinity, minHeight: Look.Size.target, alignment: .leading)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
            .padding(Look.Size.edge)
        }
    }
}
