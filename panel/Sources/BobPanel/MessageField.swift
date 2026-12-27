import AppKit
import Combine
import SwiftUI
import UniformTypeIdentifiers

/// What the window's keys, the chat's drop and what stands around the field
/// reach in it, and what they read of it. The pane holds it unobserved, the
/// field fills it in; only the line and the bar round the field watch it.
@MainActor
final class FieldHandle: ObservableObject {
    @Published var empty = true
    @Published var focused = false
    /// Words stand after the caret: ⌘↓ goes to their end first.
    @Published var wordsAfterCaret = false
    /// One line under the field about the words now in it: why they were not
    /// sent, or what the microphone ran into. It goes with the next change.
    struct Note: Equatable {
        var words: String
        /// The microphone is off: the way to its settings stands beside it.
        var settings = false
        /// The draft it is about.
        var over: String
    }
    @Published var note: Note?
    /// The draft as it is now, for a note said right after a write.
    var draft = ""
    func say(_ words: String, settings: Bool = false, over: String? = nil) {
        note = words.isEmpty ? nil : Note(words: words, settings: settings, over: over ?? draft)
    }
    var expand: () -> Void = {}
    var attach: () -> Void = {}
    /// Give the field the caret: an answer in the person's own words.
    var focus: () -> Void = {}
    /// Send a phrase by its key; a draft in the field stays.
    var phrase: (String) -> Void = { _ in }
    /// Put quoted words after what is typed, never over it.
    var quote: (String) -> Void = { _ in }
    /// Nil where nothing can be written.
    var drop: (([NSItemProvider]) -> Void)?

    /// The field left the screen: what it gave holds its view, and the view
    /// holds this. It gives them again when it is back.
    func release() {
        expand = {}
        attach = {}
        focus = {}
        phrase = { _ in }
        quote = { _ in }
        drop = nil
    }
}

/// The field with the caret, for ⌥⌘E and ⇧⌘A (`WindowCommands`).
@MainActor
final class MessageFieldFocus {
    static let shared = MessageFieldFocus()
    private weak var held: FieldHandle?
    /// The caret came or went: the menus give their two keys back.
    let changed = PassthroughSubject<Void, Never>()

    var active: Bool { held != nil }
    func take(_ handle: FieldHandle) {
        held = handle
        changed.send()
    }
    func release(_ handle: FieldHandle) {
        guard held === handle else { return }
        held = nil
        changed.send()
    }
    func expand() { held?.expand() }
    func attach() { held?.attach() }
}

/// What the briefcase asks of the window about messages in other chats.
struct FieldDrafts {
    /// Who a session is, nil for one that is gone.
    var who: (String) -> String? = { _ in nil }
    var open: (String) -> Void = { _ in }
}

/// The one message field of every chat (`docs/comm-composer.md`, *One message
/// field*). Its own view so the draft is its own state: a keystroke redraws
/// this field and nothing above it.
struct MessageField: View, Equatable {
    /// Whose draft this is, kept per session in `CommDrafts`.
    let session: String
    let name: String
    let chat: MessageFieldDesk.Chat
    let route: MessageRoute
    /// The session's working folder: a dropped file inside it is named
    /// relative (`CommDrop`).
    var folder = ""
    let working: Bool
    /// A question or permission stands above the field.
    var asking = false
    let placeholder: String
    /// The Chief Agent's own column: fewer lines before the words scroll.
    var column = false
    /// The chat's height, for the number of lines and the large field.
    var pane: Double = 0
    let handle: FieldHandle
    let onInputFocus: (Bool) -> Void
    let press: (String) -> Void
    let send: (String) -> Bool
    /// The `/` and `@` list's read (kind, typed text).
    var complete: (String, String) async -> [CommCompletionItem] = { _, _ in [] }
    /// What a spoken line does; nil sends or keeps it by the route alone.
    var decide: ((String) -> ChiefTalkDecision)?
    /// Presses the open question's option a spoken line named.
    var pick: (Int) async -> ActionResult = { _ in ActionResult(ok: false, detail: "") }
    var drafts = FieldDrafts()

    /// Skipped (`.equatable()`) when none of its values moved. The closures
    /// are not compared: what they read is in the key or a reference fixed for
    /// the pane's life.
    static func == (a: MessageField, b: MessageField) -> Bool {
        a.session == b.session && a.name == b.name && a.chat == b.chat && a.route == b.route
            && a.folder == b.folder && a.working == b.working && a.asking == b.asking
            && a.placeholder == b.placeholder && a.column == b.column && a.pane == b.pane
            && a.handle === b.handle
    }

    @State private var draft: String
    /// Where the caret last was. A reference, so a caret move redraws nothing.
    private final class CaretBox { var at: Int? }
    @State private var caret = CaretBox()
    /// Whether the person typed or clicked in the field during this mount:
    /// Escape stops a running turn only then (`CommFocusRules`).
    @State private var engagement = CommEngagement()
    /// The mount followed a person's gesture but could not send yet.
    @State private var awaiting = false
    @State private var focused = false
    @StateObject private var completion = CommCompletionModel()
    /// 60 % of the pane. The view's alone: never saved.
    @State private var large = false
    @State private var width: CGFloat = 0
    @State private var meter = CyberFieldMeter()
    @State private var menu = BriefcaseMenu()
    @StateObject private var mic = MessageMicModel()
    @Environment(\.dynamicTypeSize) private var typeSize
    @Environment(\.colorScheme) private var scheme
    @Environment(\.colorSchemeContrast) private var contrast

    static let font = NSFont.systemFont(ofSize: LookType.body.size)

    init(session: String, name: String, chat: MessageFieldDesk.Chat, route: MessageRoute,
         folder: String = "", working: Bool, asking: Bool = false, placeholder: String,
         column: Bool = false, pane: Double = 0, handle: FieldHandle,
         onInputFocus: @escaping (Bool) -> Void,
         press: @escaping (String) -> Void, send: @escaping (String) -> Bool,
         complete: @escaping (String, String) async -> [CommCompletionItem] = { _, _ in [] },
         decide: ((String) -> ChiefTalkDecision)? = nil,
         pick: @escaping (Int) async -> ActionResult = { _ in ActionResult(ok: false, detail: "") },
         drafts: FieldDrafts = FieldDrafts()) {
        self.session = session
        self.name = name
        self.chat = chat
        self.route = route
        self.folder = folder
        self.working = working
        self.asking = asking
        self.placeholder = placeholder
        self.column = column
        self.pane = pane
        self.handle = handle
        self.onInputFocus = onInputFocus
        self.press = press
        self.send = send
        self.complete = complete
        self.decide = decide
        self.pick = pick
        self.drafts = drafts
        _draft = State(initialValue: CommDrafts.text(session))
    }

    // MARK: what it shows

    /// The text view's own colours: it reads no SwiftUI style.
    private func ink(_ color: LookColor) -> NSColor {
        NSColor(color.color(scheme, moreContrast: contrast == .increased))
    }

    /// Why a written message waits: the placeholder said it while empty.
    private var waits: String {
        if over { return MessageFieldDesk.overLine(length: length) }
        return hasWords && !route.sends ? route.help : ""
    }

    private var length: Int { CommRules.length(of: draft) }
    private var over: Bool { CommRules.isOverCap(draft) }
    private var hasWords: Bool { !CommRules.message(from: draft).isEmpty }
    private var button: MessageFieldDesk.Button {
        MessageFieldDesk.button(words: hasWords, over: over, working: working, route: route)
    }

    private var images: [Int] {
        CommThumbs.numbers(in: draft).filter { CommImageRefs.path($0, scope: session) != nil }
    }

    private static let lineHeight = Double(NSLayoutManager().defaultLineHeight(for: font))

    private var limit: Int {
        MessageFieldDesk.lines(column: column, pane: pane, line: Self.lineHeight, asking: asking)
    }

    /// The width the words have beside the buttons, a little under the real
    /// one so a line never wraps before the shape turns.
    private var oneRow: CGFloat {
        width - 2 * MessageShape.side - 28 - 34 - 38 - 34
    }

    private func rows(_ width: CGFloat) -> Int {
        width > 60 ? meter.rows(draft, font: Self.font, width: width).count : 1
    }

    var body: some View {
        let pictures = images
        let under = large || FieldLines.controlsUnder(
            linesAtOneRowWidth: rows(oneRow), accessibility: typeSize.isAccessibilitySize)
        let scrolls = under && rows(width - 2 * MessageShape.side) > limit
        VStack(alignment: .leading, spacing: 2) {
            MessageShape(under: under) {
                if !pictures.isEmpty {
                    CommImageStrip(session: session, numbers: pictures) { number in
                        mic.leave()
                        draft = CommThumbs.removing(number, from: draft)
                    }
                    .layoutValue(key: FieldPartKey.self, value: .pictures)
                }
                CyberTextFieldMac(text: $draft, placeholder: placeholder, focused: $focused,
                                  font: Self.font,
                                  textColor: ink(Look.text),
                                  placeholderColor: ink(Look.muted),
                                  caretColor: ink(Look.accent),
                                  maxLines: limit,
                                  fixedHeight: large ? largeHeight(pictures: !pictures.isEmpty) : nil,
                                  // A hold writes the words itself; none typed meanwhile
                                  // would be kept.
                                  editable: route.writes && !mic.holding,
                                  accessibilityLabel: "Message for \(MessageFieldDesk.short(name))",
                                  dropFolder: folder, dropScope: session,
                                  onSubmit: { submit() },
                                  onKey: { handle($0) },
                                  onEngage: { [engagement] in engagement.engaged = true },
                                  onCaret: { [caret] at in
                                      caret.at = at
                                      refreshCompletion()
                                      tellCaret()
                                  },
                                  onAttach: { Self.attached($0) })
                    .layoutValue(key: FieldPartKey.self, value: .words)
                    .accessibilitySortPriority(6)
                briefcase
                    .layoutValue(key: FieldPartKey.self, value: .briefcase)
                    .accessibilitySortPriority(4)
                microphone
                    .layoutValue(key: FieldPartKey.self, value: .microphone)
                    .accessibilitySortPriority(3)
                let count = MessageFieldDesk.count(length: length, scrolls: scrolls)
                if !count.isEmpty {
                    Text(count)
                        .lookFont(.detail)
                        .monospacedDigit()
                        .foregroundStyle(over ? Look.warning : Look.muted)
                        .fixedSize()
                        .layoutValue(key: FieldPartKey.self, value: .count)
                        .accessibilityLabel("\(length) of \(CommRules.maxChars) characters")
                }
                if under, !mic.holding {
                    sizeButton
                        .layoutValue(key: FieldPartKey.self, value: .size)
                        .accessibilitySortPriority(2)
                }
                if mic.listening {
                    TalkLevelBars()
                        .frame(height: MessageShape.controls)
                        .accessibilityHidden(true)
                        .layoutValue(key: FieldPartKey.self, value: .send)
                } else if button != .none {
                    roundButton
                        .layoutValue(key: FieldPartKey.self, value: .send)
                        .accessibilitySortPriority(5)
                }
            }
            .contentShape(Rectangle())
            .onTapGesture {
                guard route.writes else { return }
                engagement.engaged = true
                focused = true
            }
            .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
            .background(OutsidePress(on: large) { large = false })
            .overlay(alignment: .topLeading) { list }
            .accessibilityElement(children: .contain)
            if !waits.isEmpty {
                Text(waits)
                    .lookFont(.detail)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 12)
                    .padding(.bottom, 10)
            }
            if mic.holding {
                Text(mic.line)
                    .lookFont(.detail)
                    .foregroundStyle(mic.away ? Look.warning : Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 12)
                    .padding(.bottom, 10)
            } else {
                FieldNote(handle: self.handle)
            }
        }
        .onChange(of: focused) { _, now in
            self.handle.focused = now
            if now { MessageFieldFocus.shared.take(self.handle) }
            else { MessageFieldFocus.shared.release(self.handle) }
            onInputFocus(now)
        }
        // The caret is asked for, not assumed (`CommFocusRules`): it comes
        // when a person's gesture opened this chat, with the panel key and no
        // other field holding a caret.
        .onAppear {
            wire()
            DispatchQueue.main.async {
                if route.sends {
                    if CommFocusGesture.mayAutoFocus() { focused = true }
                } else {
                    awaiting = CommFocusRules.gestureIsFresh(
                        armedAt: CommFocusGesture.armedAt, now: Date(),
                        window: CommFocusRules.retryWindow)
                }
            }
        }
        .onChange(of: route) { _, now in
            wire()
            // A "/" typed before it could be sent gains its phrases now.
            if now.sends, focused { refreshCompletion() }
            guard now.sends, awaiting else { return }
            awaiting = false
            if !focused, CommFocusGesture.mayAutoFocus(window: CommFocusRules.retryWindow) {
                focused = true
            }
        }
        .onChange(of: asking) { _, now in
            if now { large = false }
            wire()
        }
        .onChange(of: folder) { _, _ in wire() }
        .onChange(of: draft) { _, text in
            refreshCompletion()
            tellCaret()
            self.handle.empty = text.isEmpty
            self.handle.draft = text
            if let note = self.handle.note, note.over != text { self.handle.note = nil }
            CommDrafts.set(session, text)
            // Emptied by hand: the next picture is `[image-1]` again.
            if text.isEmpty { CommImageRefs.forget(session) }
        }
        .onDisappear {
            CommDrafts.flush()
            MessageFieldFocus.shared.release(self.handle)
            self.handle.focused = false
            self.handle.release()
            menu.release()
            onInputFocus(false)
        }
        .onReceive(NotificationCenter.default.publisher(for: CommDrafts.restored)) { note in
            guard note.object as? String == session else { return }
            // A hold would write its own words over these.
            mic.leave()
            draft = CommDrafts.text(session)
        }
    }

    // MARK: its parts

    private var briefcase: some View {
        Button { openBriefcase() } label: {
            Image(systemName: "briefcase.fill")
                .foregroundStyle(route.writes ? Look.text : Look.muted)
                .frame(width: Look.Size.control, height: Look.Size.control)
        }
        .buttonStyle(LookBareStyle(shape: Circle()))
        .background(BriefcaseAnchor(menu: menu))
        .disabled(!route.writes)
        .accessibilityLabel("Attach to the message")
    }

    /// Dark Army's own microphone, the same in every chat.
    private var microphone: some View {
        MessageMic(model: mic, who: MessageFieldDesk.short(name), field: { micField })
            .disabled(!route.writes)
            .opacity(route.writes ? 1 : 0.55)
            .allowsHitTesting(route.writes)
    }

    private var micField: MicField {
        let ready = route.sends
        return MicField(
            who: MessageFieldDesk.spoken(chat: chat, name: name),
            target: chat.rawValue, canAsk: ready,
            draft: { [handle] in handle.draft },
            write: { [handle] words in
                handle.draft = words
                draft = words
            },
            say: { [handle] words, settings in handle.say(words, settings: settings) },
            decide: decide ?? { ChiefTalkDecision.after(words: $0, canAsk: ready, questions: []) },
            pick: pick,
            submit: { submit() },
            keep: { [session] words, before, written in
                CommDrafts.keepSpoken(words, before: before, written: written,
                                      chat: ChatUnsent.shared.whereNow(session))
            })
    }

    private var sizeButton: some View {
        Button { setLarge(!large) } label: {
            Image(systemName: large ? "arrow.down.right.and.arrow.up.left"
                                    : "arrow.up.left.and.arrow.down.right")
                .foregroundStyle(Look.muted)
                .frame(width: Look.Size.control, height: Look.Size.control)
        }
        .buttonStyle(LookBareStyle(shape: Circle()))
        .disabled(asking)
        .accessibilityLabel(large ? "Make the field smaller" : "Expand message field")
    }

    @ViewBuilder
    private var roundButton: some View {
        let who = MessageFieldDesk.short(name)
        if button == .stop {
            Button { press(CommRules.stopKey) } label: {
                Image(systemName: "stop.fill")
                    .foregroundStyle(Look.text)
                    .frame(width: 32, height: 32)
                    .background(Circle().fill(Look.raised))
            }
            .buttonStyle(LookBareStyle(shape: Circle()))
            .accessibilityLabel("Stop \(who)")
        } else {
            Button { submit() } label: {
                Image(systemName: "arrow.up")
                    .fontWeight(.bold)
                    .foregroundStyle(Look.accentInk)
                    .frame(width: 32, height: 32)
                    .background(Circle().fill(Look.accent))
            }
            .buttonStyle(LookBareStyle(shape: Circle()))
            .disabled(button == .waits || mic.holding)
            .keyboardShortcut(.return, modifiers: .command)
            .accessibilityLabel("Send to \(who)")
            .accessibilityHint(route.help)
        }
    }

    /// The list over the field, its foot on the field's top edge.
    @ViewBuilder
    private var list: some View {
        Group {
            if completion.isOpen {
                CommCompletionPopover(items: completion.items, selected: completion.selected,
                                      kind: completion.trigger?.kind ?? .slash) { index in
                    completion.select(index)
                    insertCompletion()
                }
            } else if completion.isEmptyHanded, let trigger = completion.trigger {
                CommCompletionNone(words: CommComplete.noMatch(trigger))
            }
        }
        .padding(.bottom, 6)
        .alignmentGuide(.top) { $0[.bottom] }
    }

    // MARK: large and small

    private func largeHeight(pictures: Bool) -> CGFloat {
        let bar = pane * MessageFieldDesk.largeShare
        return max(CGFloat(MessageFieldDesk.fewestLines) * CGFloat(Self.lineHeight),
                   CGFloat(bar) - MessageShape.edges - (pictures ? 58 : 0))
    }

    private func setLarge(_ on: Bool) {
        guard large != on, !on || !asking else { return }
        large = on
        if on { PanelAnalytics.track("comm_field_expanded", ["surface": chat.rawValue]) }
    }

    // MARK: attaching

    private static func attached(_ how: String) {
        PanelAnalytics.track("comm_attach_used", ["how": how])
    }

    private func wire() {
        handle.expand = { setLarge(!large) }
        handle.attach = { pickFiles(pictures: false) }
        handle.empty = draft.isEmpty
        handle.draft = draft
        handle.focus = {
            guard route.writes else { return }
            engagement.engaged = true
            focused = true
        }
        handle.phrase = { key in
            guard route.sends, !mic.holding,
                  let phrase = MessageFieldDesk.phrases(chat: chat).first(where: { $0.key == key })
            else { return }
            sendPhrase(phrase)
        }
        handle.quote = { words in
            guard route.writes else { return }
            mic.leave()
            draft = MessageFieldDesk.quoting(words, after: draft)
            caret.at = (draft as NSString).length
            engagement.engaged = true
            focused = true
        }
        handle.drop = route.writes ? { providers in
            Task { @MainActor in
                let text = await CommDrop.text(from: providers, folder: folder, scope: session)
                insert(text, how: "drop")
            }
        } : nil
    }

    /// Whether words stand after the caret. Never inside a view update: the
    /// caret reports from AppKit, which may be mid-update.
    private func tellCaret() {
        let text = draft as NSString
        let at = min(caret.at ?? text.length, text.length)
        let after = !text.substring(from: at)
            .trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        DispatchQueue.main.async { [handle] in
            if handle.wordsAfterCaret != after { handle.wordsAfterCaret = after }
        }
    }

    /// Paths or a picture's token at the caret the field last had.
    private func insert(_ text: String, how: String) {
        guard !text.isEmpty else { return }
        mic.leave()
        draft = CommDrop.inserting(text, into: draft, at: caret.at)
        engagement.engaged = true
        focused = true
        Self.attached(how)
    }

    private func openBriefcase() {
        let session = self.session
        let others = CommDrafts.others(than: session).prefix(MessageFieldDesk.mostDrafts).map {
            MessageFieldDesk.Draft(session: $0.session, text: $0.text,
                                   who: drafts.who($0.session) ?? "")
        }
        let unsent = ChatUnsent.shared.ofGone(than: session, who: drafts.who)
            .prefix(MessageFieldDesk.mostDrafts)
            .map { MessageFieldDesk.Draft(session: "", text: $0.text, who: "", unsent: $0.id) }
        menu.show(MessageFieldDesk.briefcase(canPaste: CommDrop.holdsAttachment(.general),
                                             drafts: Array(others), unsent: unsent)) { row in
            switch row {
            case .file: pickFiles(pictures: false)
            case .picture: pickFiles(pictures: true)
            case .paste:
                Task { @MainActor in
                    insert(await CommDrop.text(from: .general, folder: folder, scope: session),
                           how: "paste")
                }
            case .draft(let picked): take(picked)
            case .divider, .heading: break
            }
        }
    }

    private func pickFiles(pictures: Bool) {
        guard route.writes, let window = NSApp.keyWindow ?? menu.anchor?.window,
              window.attachedSheet == nil else { return }
        let picker = NSOpenPanel()
        picker.allowsMultipleSelection = true
        picker.canChooseDirectories = !pictures
        picker.prompt = "Attach"
        if pictures { picker.allowedContentTypes = [.image] }
        picker.beginSheetModal(for: window) { answer in
            guard answer == .OK, !picker.urls.isEmpty else { return }
            let urls = picker.urls
            Task { @MainActor in
                insert(await CommDrop.paths(for: urls, folder: folder, scope: session),
                       how: pictures ? "picture" : "file")
            }
        }
    }

    /// A message written elsewhere: its own chat opens, or, where that agent
    /// is gone, the words move here and only then leave the old place.
    private func take(_ picked: MessageFieldDesk.Draft) {
        Self.attached("draft")
        if !picked.unsent.isEmpty { return takeUnsent(picked.unsent) }
        guard picked.who.isEmpty else {
            drafts.open(picked.session)
            return
        }
        let words = CommImageRefs.expand(CommDrafts.text(picked.session), scope: picked.session)
        guard !words.isEmpty else { return }
        mic.leave()
        draft = draft.isEmpty ? words : draft + "\n" + words
        CommDrafts.set(session, draft)
        CommDrafts.set(picked.session, "")
        CommImageRefs.forget(picked.session)
        CommDrafts.flush()
        focused = true
    }

    /// A message an agent that is gone never got: in this field after what is
    /// typed, and only then gone from where it was kept. A press sends it.
    private func takeUnsent(_ id: String) {
        guard let record = ChatUnsent.shared.find(id)?.record, record.state == .unsent else { return }
        ChatUnsent.track(.edit, record)
        CommDrafts.append(session, CommImageRefs.attached(record.text, paths: record.pictures,
                                                          scope: session))
        ChatUnsent.shared.remove(id)
        focused = true
    }

    // MARK: the list

    private func refreshCompletion() {
        // Never inside a view update: the caret reports from AppKit, which
        // may be mid-update, and the model publishes.
        let text = draft, at = caret.at ?? (draft as NSString).length
        let read = complete
        let phrases = !route.sends ? [] : MessageFieldDesk.phrases(in: text, caret: at, chat: chat)
            .map { CommCompletionItem(name: $0.label, detail: $0.about, phrase: $0.key,
                                      fills: $0.fills) }
        DispatchQueue.main.async { [completion] in
            completion.update(text: text, caret: at, phrases: phrases, fetch: read)
        }
    }

    private func insertCompletion() {
        guard !mic.holding, let item = completion.chosen, let trigger = completion.trigger else { return }
        guard item.phrase.isEmpty else {
            completion.close()
            // The list can outlive the words it was drawn for, so the field
            // is read again as it fires.
            guard CommRules.phraseQuery(in: draft) != nil else { return }
            pressPhrase(item.phrase)
            return
        }
        let done = CommComplete.applying(item, trigger: trigger, to: draft)
        PanelAnalytics.track("comm_completion_used", ["kind": trigger.kind.rawValue])
        completion.close()
        draft = done.text
        caret.at = done.caret
        focused = true
    }

    /// A phrase goes at once; one to finish fills the field instead.
    private func pressPhrase(_ key: String) {
        guard route.sends,
              let phrase = MessageFieldDesk.phrases(chat: chat).first(where: { $0.key == key })
        else { return }
        focused = true
        if phrase.fills {
            draft = phrase.line
            caret.at = (phrase.line as NSString).length
            return
        }
        clear()
        sendPhrase(phrase)
    }

    private func sendPhrase(_ phrase: MessageFieldDesk.Phrase) {
        if chat == .chief {
            if phrase.key == "status" {
                PanelAnalytics.track("chief_status_pressed", ["surface": "mac"])
            } else {
                PanelAnalytics.track("chief_chip_pressed", ["surface": "mac", "chip": phrase.key])
            }
        }
        press(phrase.line)
    }

    // MARK: keys

    /// The field's keys, before it acts on them. True when taken.
    private func handle(_ key: CyberKey) -> Bool {
        // The words are the hold's until it is done.
        if mic.holding { return key != .escape }
        if completion.isOpen {
            switch key {
            case .up: completion.move(-1); return true
            case .down: completion.move(1); return true
            case .tab, .enter:
                // Tab on a phrase does nothing: it would send, not insert.
                if CommComplete.accepts(key, completion.chosen) { insertCompletion() }
                return true
            case .escape: completion.dismiss(); return true
            }
        }
        switch key {
        case .escape:
            // One press, one thing: the list, the large field, then the
            // field's own rule and the window's.
            if completion.isEmptyHanded { completion.dismiss(); return true }
            if large { large = false; return true }
            switch CommFocusRules.escape(stopShown: button == .stop,
                                         engaged: engagement.engaged) {
            case .stop:
                press(CommRules.stopKey)
                return true
            case .blur:
                focused = false
                onInputFocus(false)
                NSApp.keyWindow?.makeFirstResponder(nil)
                return false
            case .pass:
                return false
            }
        case .up, .down:
            guard let next = CommRecall.step(key, draft: draft, session: session) else { return false }
            draft = next
            return true
        case .tab, .enter:
            return false
        }
    }

    // MARK: sending

    private func submit() {
        guard !mic.holding else { return }
        // A phrase finished without a change is a pressed line, not an answer
        // in the person's own words.
        if route.sends, let phrase = MessageFieldDesk.phrases(chat: chat).first(where: {
            $0.fills && $0.line == CommRules.message(from: draft)
        }) {
            clear()
            sendPhrase(phrase)
            return
        }
        let sent = CommImageRefs.expand(draft, scope: session)
        guard send(draft) else { return }
        CommRecall.set(session, sent)
        clear()
    }

    private func clear() {
        completion.close()
        large = false
        draft = ""
        // Gone from disk at once: a sent message is never found waiting in
        // the field after a relaunch.
        CommDrafts.set(session, "")
        CommDrafts.flush()
    }
}

// MARK: the two shapes

private enum FieldPart { case pictures, words, briefcase, microphone, count, size, send }

private struct FieldPartKey: LayoutValueKey {
    static let defaultValue = FieldPart.words
}

/// The field's two shapes, as places for the same views: beside the words in
/// one row, or in a row under them once they need the full width. The text
/// view is never rebuilt between them, so the caret, the undo history and a
/// half-typed accent stay.
struct MessageShape: Layout {
    let under: Bool

    static let side: CGFloat = 10
    static let top: CGFloat = 8
    static let gap: CGFloat = 6
    static let controls: CGFloat = 32
    /// What the large field has around its words.
    static let edges: CGFloat = 2 * top + gap + controls

    private func part(_ part: FieldPart, _ subviews: Subviews) -> LayoutSubview? {
        subviews.first { $0[FieldPartKey.self] == part }
    }

    private func size(_ part: FieldPart, _ subviews: Subviews) -> CGSize {
        self.part(part, subviews)?.sizeThatFits(.unspecified) ?? .zero
    }

    /// The words' width in one row: what the buttons beside them leave.
    private func beside(_ width: CGFloat, _ subviews: Subviews) -> CGFloat {
        let taken = [FieldPart.briefcase, .microphone, .count, .send].reduce(CGFloat(0)) {
            let own = size($1, subviews).width
            return $0 + (own > 0 ? own + Self.gap : 0)
        }
        return max(40, width - 2 * Self.side - taken)
    }

    private func pictures(_ width: CGFloat, _ subviews: Subviews) -> CGFloat {
        guard let strip = part(.pictures, subviews) else { return 0 }
        return strip.sizeThatFits(.init(width: width - 2 * Self.side, height: nil)).height + 4
    }

    private func words(_ width: CGFloat, _ subviews: Subviews) -> CGFloat {
        part(.words, subviews)?.sizeThatFits(.init(width: width, height: nil)).height ?? 0
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let offered = proposal.width ?? 480
        let width = offered.isFinite ? max(offered, 160) : 860
        let over = 2 * Self.top + pictures(width, subviews)
        let height = under
            ? over + words(width - 2 * Self.side, subviews) + Self.gap + Self.controls
            : over + max(Self.controls, words(beside(width, subviews), subviews))
        return CGSize(width: width, height: height)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews,
                       cache: inout ()) {
        let strip = pictures(bounds.width, subviews)
        part(.pictures, subviews)?.place(
            at: CGPoint(x: bounds.minX + Self.side, y: bounds.minY + Self.top), anchor: .topLeading,
            proposal: .init(width: bounds.width - 2 * Self.side, height: strip - 4))
        let foot = bounds.maxY - Self.top - Self.controls / 2
        var left = bounds.minX + Self.side
        var right = bounds.maxX - Self.side
        func fromLeft(_ which: FieldPart) {
            guard let view = part(which, subviews) else { return }
            let own = view.sizeThatFits(.unspecified)
            view.place(at: CGPoint(x: left, y: foot), anchor: .leading, proposal: .init(own))
            left += own.width + Self.gap
        }
        func fromRight(_ which: FieldPart) {
            guard let view = part(which, subviews) else { return }
            let own = view.sizeThatFits(.unspecified)
            view.place(at: CGPoint(x: right, y: foot), anchor: .trailing, proposal: .init(own))
            right -= own.width + Self.gap
        }
        fromLeft(.briefcase)
        fromRight(.send)
        guard let text = part(.words, subviews) else { return }
        if under {
            fromLeft(.microphone)
            fromRight(.size)
            fromRight(.count)
            let width = bounds.width - 2 * Self.side
            text.place(at: CGPoint(x: bounds.minX + Self.side, y: bounds.minY + Self.top + strip),
                       anchor: .topLeading,
                       proposal: .init(width: width, height: words(width, subviews)))
        } else {
            fromRight(.microphone)
            fromRight(.count)
            let width = max(40, right - left)
            text.place(at: CGPoint(x: left, y: foot), anchor: .leading,
                       proposal: .init(width: width, height: words(width, subviews)))
        }
    }
}

/// Buttons side by side where they fit, else one under the other: a long name
/// is never cut.
struct AdaptiveRow<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 8) { content }.fixedSize()
            VStack(alignment: .leading, spacing: 6) { content }
        }
    }
}

// MARK: the briefcase

/// The briefcase's menu, the system's own: built when it opens, so what can be
/// pasted and the drafts are read then. The press runs one hop after the menu
/// has closed, so a file window never opens under it.
@MainActor
final class BriefcaseMenu: NSObject {
    fileprivate(set) weak var anchor: NSView?
    private var act: (MessageFieldDesk.Row) -> Void = { _ in }
    private var rows: [MessageFieldDesk.Row] = []

    func show(_ rows: [MessageFieldDesk.Row], act: @escaping (MessageFieldDesk.Row) -> Void) {
        guard let anchor, anchor.window != nil else { return }
        self.act = act
        let menu = build(rows)
        menu.popUp(positioning: nil, at: NSPoint(x: 0, y: anchor.bounds.maxY), in: anchor)
    }

    func build(_ rows: [MessageFieldDesk.Row]) -> NSMenu {
        self.rows = rows
        let menu = NSMenu()
        menu.autoenablesItems = false
        for (index, row) in rows.enumerated() {
            if row == .divider {
                menu.addItem(.separator())
                continue
            }
            let item = NSMenuItem(title: row.title, action: #selector(pick(_:)), keyEquivalent: "")
            item.target = self
            item.tag = index
            switch row {
            case .file:
                item.image = NSImage(systemSymbolName: "doc", accessibilityDescription: nil)
                item.keyEquivalent = "a"
                item.keyEquivalentModifierMask = [.command, .shift]
            case .picture:
                item.image = NSImage(systemSymbolName: "photo", accessibilityDescription: nil)
            case .paste(let on):
                item.image = NSImage(systemSymbolName: "camera", accessibilityDescription: nil)
                item.isEnabled = on
            case .draft:
                item.image = NSImage(systemSymbolName: "square.and.pencil",
                                     accessibilityDescription: nil)
            case .heading:
                item.isEnabled = false
            case .divider: break
            }
            menu.addItem(item)
        }
        return menu
    }

    /// What a row does holds the field's view: gone with the field.
    func release() { act = { _ in } }

    @objc private func pick(_ item: NSMenuItem) {
        guard rows.indices.contains(item.tag) else { return }
        let row = rows[item.tag], act = act
        DispatchQueue.main.async { act(row) }
    }
}

private struct BriefcaseAnchor: NSViewRepresentable {
    let menu: BriefcaseMenu

    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        menu.anchor = view
        return view
    }

    func updateNSView(_ view: NSView, context: Context) { menu.anchor = view }
}

// MARK: around the field

/// Hears a press outside its own frame in the same window, and lets it go on.
private struct OutsidePress: NSViewRepresentable {
    let on: Bool
    let act: () -> Void

    final class Watch: NSView {
        var act: () -> Void = {}
        private var monitor: Any?

        func listen(_ on: Bool) {
            if on, monitor == nil {
                monitor = NSEvent.addLocalMonitorForEvents(matching: .leftMouseDown) { [weak self] event in
                    if let self, event.window === self.window,
                       !self.bounds.contains(self.convert(event.locationInWindow, from: nil)) {
                        DispatchQueue.main.async { self.act() }
                    }
                    return event
                }
            } else if !on, let held = monitor {
                NSEvent.removeMonitor(held)
                monitor = nil
            }
        }

        deinit { if let monitor { NSEvent.removeMonitor(monitor) } }
    }

    func makeNSView(context: Context) -> Watch { Watch() }

    func updateNSView(_ view: Watch, context: Context) {
        view.act = act
        view.listen(on)
    }

    static func dismantleNSView(_ view: Watch, coordinator: ()) { view.listen(false) }
}

/// The conversation's column: its words, and the bar under them.
enum ChatColumn {
    static let width: CGFloat = 640
    static let side: CGFloat = 16
    static let sideInColumn: CGFloat = 12
    /// The line above the bar, kept whether anything is on it or not.
    static let line: CGFloat = 28
    static let barRadius: CGFloat = 20
}

/// The line under the words about them (`FieldHandle.note`).
private struct FieldNote: View {
    @ObservedObject var handle: FieldHandle

    var body: some View {
        if let note = handle.note {
            HStack(spacing: 8) {
                LookRefused(words: note.words)
                if note.settings {
                    LookVerbButton(verb: LookVerb(id: "settings", title: "Open Settings", role: .plain,
                                                  action: SettingsActions.openMicrophonePrivacy),
                                   size: .small)
                }
            }
            .padding(.horizontal, 12)
            .padding(.bottom, 10)
        }
    }
}

/// What stands under a chat, in one block: the agent's buttons, one line for
/// *Status & next* and the way to the newest message, the messages not sent,
/// then the glass bar with the open question above the message field. Its height is told once, so a
/// reader at the end keeps the last message in view whatever in it grew.
struct ChatFoot<Above: View, Line: View, Unsent: View, Question: View, Field: View>: View {
    @ObservedObject var handle: FieldHandle
    /// The Chief Agent's own column.
    var column = false
    let onHeight: () -> Void
    @ViewBuilder let above: Above
    @ViewBuilder let line: Line
    /// Solid, outside the glass: messages not sent and those that wait.
    @ViewBuilder let unsent: Unsent
    @ViewBuilder let question: Question
    @ViewBuilder let field: Field

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: ChatColumn.barRadius, style: .continuous)
        let side = column ? ChatColumn.sideInColumn : ChatColumn.side
        VStack(spacing: 0) {
            above
            line
                .padding(.bottom, 6)
                .padding(.horizontal, side)
            unsent
                .padding(.horizontal, side)
            VStack(spacing: 0) {
                question
                field
            }
            .environment(\.signalOnGlass, true)
            // Behind the words, so the "/" list may stand out over the bar.
            .background { Color.clear.lookGlass(in: shape) }
            .overlay {
                if handle.focused {
                    shape.strokeBorder(Look.accent.opacity(0.7), lineWidth: 1)
                        .allowsHitTesting(false)
                }
            }
            .padding(.horizontal, side)
        }
        .padding(.top, 6)
        .padding(.bottom, 12)
        .frame(maxWidth: ChatColumn.width + 2 * side)
        .frame(maxWidth: .infinity)
        .onGeometryChange(for: CGFloat.self) { $0.size.height.rounded() } action: { _ in onHeight() }
    }
}

/// The line above the bar: the Chief Agent's one visible phrase at the left,
/// the way to the newest message at the right. Its height is always kept, so
/// neither moves the words above it.
struct ChatFootLine: View {
    @ObservedObject var handle: FieldHandle
    @ObservedObject var reader: CommReader
    /// *Status & next* may be offered (`MessageFieldDesk.showsStatus`).
    var status = false
    /// The agent's named answers (`Agent.replyOptions`).
    var options: [String] = []
    var send: (String) -> Void = { _ in }
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if handle.empty, !options.isEmpty {
                AdaptiveRow {
                    ForEach(options, id: \.self) { option in
                        LookVerbButton(verb: LookVerb(id: option, title: option, role: .outlined,
                                                      action: { send(option) }), size: .small)
                    }
                }
            }
            HStack(spacing: 8) {
                if status, handle.empty {
                    LookVerbButton(verb: LookVerb(id: "status", title: CommRules.chiefStatus.label,
                                                  symbol: "sparkles", role: .plain,
                                                  action: { handle.phrase("status") }), size: .small)
                    if reader.atBottom {
                        // Steps aside for the button, and where it has no room.
                        ViewThatFits(in: .horizontal) {
                            Text("or type / for every phrase")
                                .lookFont(.detail)
                                .foregroundStyle(Look.muted)
                                .fixedSize()
                            Color.clear.frame(width: 0, height: 0)
                        }
                    }
                }
                Spacer(minLength: 0)
                if !reader.atBottom {
                    ChatNewestButton(reader: reader).transition(.opacity)
                }
            }
            .frame(minHeight: ChatColumn.line)
        }
        .animation(Motion.animation(.easeOut(duration: 0.12), reduced: reduceMotion),
                   value: reader.atBottom)
    }
}

/// A file dropped anywhere on the chat goes to its field.
struct ChatDrop: ViewModifier {
    let handle: FieldHandle
    @State private var over = false

    func body(content: Content) -> some View {
        content
            .overlay {
                if over {
                    RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
                        .strokeBorder(Look.accent, lineWidth: 2)
                        .padding(4)
                        .allowsHitTesting(false)
                }
            }
            .onDrop(of: CommDrop.dropTypes, isTargeted: $over) { providers in
                guard let drop = handle.drop else { return false }
                drop(providers)
                return true
            }
    }
}
