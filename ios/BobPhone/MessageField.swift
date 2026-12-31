import AVFoundation
import PhotosUI
import SwiftUI
import UIKit

/// The camera's first permission sheet leaves the app inactive, and it must
/// not lock: `BobPhoneApp` reads this beside the other consent flags.
@MainActor
final class CameraAsk {
    static let shared = CameraAsk()
    private(set) var requestingConsent = false

    func allowed() async -> Bool {
        guard UIImagePickerController.isSourceTypeAvailable(.camera) else { return false }
        if AVCaptureDevice.authorizationStatus(for: .video) == .authorized { return true }
        requestingConsent = true
        defer { requestingConsent = false }
        return await AVCaptureDevice.requestAccess(for: .video)
    }
}

/// Whether a chat finds a keyboard's room kept with nobody typing.
enum KeyboardRoomRule {
    /// Points of bottom safe area that only a keyboard's room reaches: the
    /// bar and the home strip stay under 100, a keyboard is near 300.
    static let kept: CGFloat = 200

    /// `responder`: a text view anywhere in the app has the caret. `covered`:
    /// something is presented over the window's root (a picture picker's
    /// search keyboard has no responder in this app).
    static func stuck(inset: CGFloat, typing: Bool, responder: Bool, covered: Bool) -> Bool {
        inset > kept && !typing && !responder && !covered
    }
}

/// A chat keeps room for the keyboard only while its own field is typed in.
/// Any other keyboard, or one iOS forgot to take back, leaves the page at
/// full height.
struct ChatKeyboardRoom: ViewModifier {
    /// Something in this page has the caret. A page with a second field adds it with `||`.
    let typing: Bool
    /// The room was found kept with nobody typing: once per appearance, with
    /// whether the field had the caret on this visit.
    var stuck: ((_ typed: Bool) -> Void)?
    @State private var holds = false
    @State private var inset: CGFloat = 0
    @State private var typed = false
    @State private var told = false
    #if DEBUG
    /// The last room read, so a test notices an iOS that reads it otherwise.
    @MainActor static var lastInset: CGFloat = 0
    #endif

    private var suspect: Bool { stuck != nil && !typing && inset > KeyboardRoomRule.kept }

    func body(content: Content) -> some View {
        content
            .ignoresSafeArea(.keyboard, edges: typing || holds ? [] : .bottom)
            // Outside the line above, so it still reads the room iOS keeps.
            .background(GeometryReader { proxy in
                Color.clear
                    .onAppear { take(proxy.safeAreaInsets.bottom) }
                    .onChange(of: proxy.safeAreaInsets.bottom) { _, bottom in take(bottom) }
            })
            .onAppear {
                told = false
                typed = typing
            }
            .task(id: typing) {
                if typing {
                    holds = true
                    typed = true
                    return
                }
                guard holds else { return }
                // Let go at once, the page jumps instead of gliding down with the keyboard.
                try? await Task.sleep(for: .milliseconds(500))
                if !Task.isCancelled { holds = false }
            }
            .task(id: suspect) {
                guard suspect, !told else { return }
                try? await Task.sleep(for: .seconds(2))
                guard !Task.isCancelled,
                      KeyboardRoomRule.stuck(inset: inset, typing: typing,
                                             responder: Self.responder, covered: Self.covered)
                else { return }
                told = true
                stuck?(typed)
            }
    }

    private func take(_ bottom: CGFloat) {
        inset = bottom
        #if DEBUG
        Self.lastInset = bottom
        #endif
    }

    private static var windows: [UIWindow] {
        UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.flatMap(\.windows)
    }

    private static var responder: Bool {
        func holds(_ view: UIView) -> Bool {
            (view.isFirstResponder && view is UITextInput) || view.subviews.contains(where: holds)
        }
        return windows.contains(where: holds)
    }

    private static var covered: Bool {
        windows.contains { $0.rootViewController?.presentedViewController != nil }
    }
}

extension View {
    func chatKeyboardRoom(typing: Bool, stuck: ((_ typed: Bool) -> Void)? = nil) -> some View {
        modifier(ChatKeyboardRoom(typing: typing, stuck: stuck))
    }
}

/// The one message field of the Chief Agent's and the leads' chats: the words
/// over the whole width once they need it, the plus and the round button
/// (talk, send or stop) beside or under them, pictures above, and the voice
/// panel over it all. Every rule is `MessageFieldRules`' and `FieldLines`';
/// the words and pictures are `ChatDrafts`', so a lock or a tab loses none.
/// Only Send and the person's own keys change them.
struct MessageField: View {
    @ObservedObject var drafts: ChatDrafts
    let key: String
    let name: String
    let chief: Bool
    let status: String
    let questionOpen: Bool
    let macSilent: Bool
    /// The height left above the keyboard for the chat and this field.
    let room: CGFloat
    /// The microphone was started by a talk link: no finger is down.
    let armed: Bool
    @Binding var focused: Bool
    @Binding var full: Bool
    let send: () -> Void
    let press: (String) -> Void
    let stop: () -> Void
    /// A held Talk was released with these words; `nil` where Talk is a tap.
    var released: ((String) -> Void)?
    /// A talk link's "Press to send".
    let finishTalk: () -> Void
    let clearChat: () -> Void
    /// A talk was slid away from.
    let cancelled: () -> Void
    /// A picture was picked: upload it.
    /// Data, extension and the page it was picked on.
    let attach: (Data, String, String) -> Void
    let retry: (ChatDrafts.Picture) -> Void
    /// The caret left and nothing is written.
    var leftEmpty: () -> Void = {}
    /// False where no picture can go (an agent's chat): no plus is drawn.
    var pictures: Bool = true
    /// This field's own dictation slot.
    var dictationSlot: String = MessageField.dictationField

    @ObservedObject private var voice = DictationEngine.shared
    @State private var width: CGFloat = 0
    @State private var picking = false
    @State private var picked: [PhotosPickerItem] = []
    @State private var shooting = false
    /// The camera was asked for and iOS has not answered: the prompt takes
    /// the keyboard, and the field is still wanted.
    @State private var askingCamera = false
    @State private var cameraNote = ""
    @State private var holding = false
    @State private var cancelling = false
    @State private var pressedAt: Date?
    @State private var beforeTalk = ""
    @State private var talkStart: Task<Void, Never>?
    /// A finger is in a talk gesture; iOS may take it away with no end.
    @GestureState private var touching = false
    /// Whether the field is still on screen when a start finally lands.
    private final class Presence { var here = false }
    @State private var presence = Presence()
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    static let dictationField = "comm.ask"
    static let plusSide: CGFloat = 46
    static let roundSide: CGFloat = 46
    /// Both buttons at the largest text sizes.
    static let largeSide: CGFloat = 52
    /// A drawing inside a round target, as large as that target allows: it
    /// grows with the target, so none reaches past it onto its neighbour.
    private func glyph(_ symbol: String, in side: CGFloat) -> some View {
        Image(systemName: symbol)
            .resizable()
            .scaledToFit()
            .fontWeight(.semibold)
            .frame(width: side * 0.4, height: side * 0.4)
            .accessibilityHidden(true)
    }
    static let shellInset: CGFloat = 9
    static let shellOuter: CGFloat = 6
    /// How far down the pull reaches: the padding above the shell's contents.
    static let pullEdge: CGFloat = shellOuter + shellInset
    static let slideAway: CGFloat = 80

    private var draft: ChatDrafts.Draft { drafts.draft(key) }
    private var text: Binding<String> {
        Binding(get: { drafts.text(key) }, set: { drafts.setText($0, for: key) })
    }
    private var listening: Bool { voice.isListening(dictationSlot) }
    private var hasWords: Bool { !CommRules.line(from: draft.text).isEmpty }
    private var length: Int { CommRules.length(of: draft.text) }
    private var button: MessageFieldRules.Round {
        MessageFieldRules.button(hasWords: hasWords, hasPicture: !draft.paths.isEmpty,
                                 status: status, listening: listening && !holding)
    }
    private var sendable: Bool {
        MessageFieldRules.canSend(hasWords: hasWords, hasPicture: !draft.paths.isEmpty,
                                  status: status, length: length, uploading: draft.uploading)
    }

    private var plusWidth: CGFloat {
        guard pictures else { return 0 }
        return dynamicTypeSize.isAccessibilitySize ? Self.largeSide : Self.plusSide
    }
    private var roundWidth: CGFloat {
        dynamicTypeSize.isAccessibilitySize ? Self.largeSide : Self.roundSide
    }

    private var font: UIFont { CyberTextField.scaledSystem(17) }
    /// The words' width with the plus and the round button beside them.
    private var oneRowWidth: CGFloat { max(40, width - plusWidth - roundWidth - 12 - 2) }
    private var oneRowLines: Int {
        CyberFieldView.lines(of: draft.text, font: font, width: oneRowWidth).count
    }
    private var under: Bool {
        full || FieldLines.controlsUnder(linesAtOneRowWidth: oneRowLines,
                                         accessibility: dynamicTypeSize.isAccessibilitySize)
    }
    private var allLines: Int {
        CyberFieldView.lines(of: draft.text, font: font, width: max(40, width - 2)).count
    }
    private var shownLines: Int {
        let extra: CGFloat = (draft.pictures.isEmpty ? 0 : 68) + (reason == nil ? 0 : 36)
        return MessageFieldRules.lines(
            focused: focused, hasDraft: draft.holdsAnything,
            accessibility: dynamicTypeSize.isAccessibilitySize, full: full,
            available: Double(room), lineHeight: Double(CyberFieldView.plainPitch),
            extra: Double(extra))
    }
    private var reason: String? {
        MessageFieldRules.blockedReason(length: length, uploading: draft.uploading)
            ?? (draft.reason.isEmpty ? nil : draft.reason)
    }
    private var placeholder: String {
        MessageFieldRules.placeholder(name: name, chief: chief, status: status,
                                      questionOpen: questionOpen, macSilent: macSilent)
    }

    var body: some View {
        VStack(spacing: 4) {
            slashList
            notice
            if holding || (armed && listening) {
                TalkPanel(words: draft.text, held: holding, cancelling: cancelling,
                          send: finishTalk, cancel: cancelArmed)
                    // The finger's button stays mounted under the panel.
                    .zIndex(1)
            }
            shell
        }
        .background(GeometryReader { proxy in
            Color.clear
                .onAppear { width = proxy.size.width - 28 - 18 }
                .onChange(of: proxy.size.width) { _, new in width = new - 28 - 18 }
        })
        // Ordered after a real end, which clears `pressedAt` first.
        .onChange(of: touching) { _, down in
            if !down { DispatchQueue.main.async { talkLost() } }
        }
        .onAppear { presence.here = true }
        // A question, a permission or another page takes the field: the
        // microphone stops with it, and the words stay.
        .onDisappear {
            presence.here = false
            talkStart?.cancel()
            pressedAt = nil
            holding = false
            cancelling = false
            if voice.isListening(dictationSlot) { voice.stop(.system) }
        }
        .onChange(of: draft.text) { _, _ in if voice.noteField == dictationSlot { voice.clearNote() } }
        .onChange(of: focused) { _, isFocused in
            guard !isFocused else { return }
            full = false
            // A picker or the microphone still has this field to come back to.
            if !picking, !shooting, !askingCamera, !drafts.draft(key).holdsAnything,
               !voice.isListening(dictationSlot) {
                leftEmpty()
            }
        }
        .onChange(of: picked) { _, items in
            guard !items.isEmpty else { return }
            picked = []
            // The page is the one showing now, not once the photo has loaded.
            let page = key
            Task { await load(items, on: page) }
        }
        .photosPicker(isPresented: $picking, selection: $picked,
                      maxSelectionCount: max(1, CommAttach.maxPhotos - draft.pictures.count),
                      matching: .images)
        .fullScreenCover(isPresented: $shooting) {
            CameraPicker { data in
                shooting = false
                if let data { take(data, ext: "jpg", on: key) }
            }
            .ignoresSafeArea()
        }
    }

    private var shell: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        return VStack(alignment: .leading, spacing: 6) {
            pictureStrip
            if let reason {
                Text(reason)
                    .lookFont(.fine)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // One set of views in both shapes, so the text view is never
            // rebuilt and keeps its caret.
            FieldShape(under: under) {
                words
                if pictures { plus } else { Color.clear.frame(width: 0, height: 0) }
                trailing
            }
        }
        .padding(Self.shellInset)
        // The shell behind its contents: the words keep their own drag,
        // which scrolls them.
        .background(Color.clear.contentShape(Rectangle()).gesture(pull))
        .lookGlass(in: shape)
        .padding(.horizontal, 14)
        .padding(.vertical, Self.shellOuter)
        // The shell's top edge: the padding over the first target and no
        // more, so every button keeps its whole height.
        .overlay(alignment: .top) {
            Color.clear
                .frame(height: Self.pullEdge)
                .contentShape(Rectangle())
                .gesture(pull)
                .allowsHitTesting(focused)
                .accessibilityHidden(true)
        }
    }

    private var pull: some Gesture {
        DragGesture(minimumDistance: 24).onEnded { drag in
            guard focused, abs(drag.translation.height) > abs(drag.translation.width) else { return }
            if drag.translation.height < -40, !full { grow() }
            if drag.translation.height > 40, full { full = false }
        }
    }

    private var words: some View {
        CyberTextField(text: text, placeholder: placeholder, focused: $focused,
                       font: font,
                       textColor: Look.text.uiColor,
                       placeholderColor: Look.muted.uiColor,
                       maxLines: shownLines,
                       accessibilityLabel: "Message for \(name)",
                       fillHeight: full)
            // No hide button in here: nothing shares a row with the words,
            // and the strip's chevron puts the keyboard away.
            // 14 outside the shell, 9 inside it and 1 here: 24 from the edge.
            .padding(.horizontal, 1)
            .padding(.vertical, 12)
            .frame(minHeight: 46)
            .contentShape(Rectangle())
            .onTapGesture { focused = true }
            // While this mask is on, the views' own taps are off, so the tap
            // that focuses stands beside the hold.
            .gesture(LongPressGesture(minimumDuration: ChiefTalkRules.holdSeconds)
                // Global: heard words wrap and move this view's own origin,
                // which would read as the finger sliding away.
                .sequenced(before: DragGesture(minimumDistance: 0, coordinateSpace: .global))
                .updating($touching) { _, state, _ in state = true }
                .onChanged { value in
                    // The long press has already waited the hold out.
                    if case .second(true, let drag) = value {
                        talkChanged(drag?.translation ?? .zero, after: 0)
                    }
                }
                .onEnded { _ in talkEnded() }
                .exclusively(before: TapGesture().onEnded { focused = true }),
                     including: MessageFieldRules.holdsToTalk(
                        talks: released != nil, focused: focused,
                        empty: draft.text.isEmpty, pressing: pressedAt != nil || holding)
                        ? .gesture : .subviews)
            .accessibilityAction(named: "Talk") { toggleDictation() }
    }

    // MARK: the round button

    private var trailing: some View {
        HStack(spacing: 8) {
            let count = MessageFieldRules.count(length: length, lines: allLines, shown: shownLines)
            if under {
                if !count.isEmpty {
                    Text(count)
                        .lookFont(.fine)
                        .fixedSize(horizontal: false, vertical: true)
                        .foregroundStyle(length >= CommRules.maxChars ? Look.warning : Look.muted)
                        .accessibilityLabel("\(length) of \(CommRules.maxChars) characters")
                }
                DecryptButton(action: { full ? (full = false) : grow() }) {
                    glyph(full ? "arrow.down.right.and.arrow.up.left"
                               : "arrow.up.left.and.arrow.down.right",
                          in: Look.Size.target)
                        .foregroundStyle(Look.muted)
                        .frame(width: Look.Size.target, height: Look.Size.target)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(full ? "Smaller field" : "Full height")
            }
            round
        }
    }

    private func face(_ symbol: String, lit: Bool) -> some View {
        glyph(symbol, in: roundWidth)
            .foregroundStyle(lit ? Look.accentInk : Look.muted)
            .frame(width: roundWidth, height: roundWidth)
            .background(Circle().fill(lit ? Look.accent : Look.raised))
            .contentShape(Circle())
    }

    @ViewBuilder
    private var round: some View {
        if released != nil, holding || button == .talk {
            face("mic.fill", lit: true)
                .gesture(DragGesture(minimumDistance: 0, coordinateSpace: .global)
                    .updating($touching) { _, state, _ in state = true }
                    .onChanged { talkChanged($0.translation, after: ChiefTalkRules.holdSeconds) }
                    .onEnded { _ in talkEnded() })
                .accessibilityElement()
                .accessibilityLabel("Talk to \(name)")
                .accessibilityAddTraits(.isButton)
                .accessibilityAction { toggleDictation() }
        } else {
            switch button {
            case .talk:
                DecryptButton(action: toggleDictation) { face("mic.fill", lit: true) }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Talk to \(name)")
            case .stopDictating:
                DecryptButton(action: { voice.stop() }) { face("stop.fill", lit: true) }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Stop dictating")
            case .stop:
                DecryptButton(action: stop) { face("stop.fill", lit: false) }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Stop \(name)")
            case .send:
                DecryptButton(action: send) { face("arrow.up", lit: sendable) }
                    .buttonStyle(.plain)
                    .disabled(!sendable)
                    .accessibilityLabel("Send to \(name)")
            }
        }
    }

    private func toggleDictation() {
        let presence = presence
        Task {
            await voice.toggle(field: dictationSlot, text: text)
            if !presence.here, voice.isListening(dictationSlot) { voice.stop(.system) }
        }
    }

    /// The system took the touch: nothing is sent and the words stay.
    private func talkLost() {
        guard pressedAt != nil else { return }
        pressedAt = nil
        talkStart?.cancel()
        talkStart = nil
        holding = false
        cancelling = false
        if voice.isListening(dictationSlot) { voice.stop(.system) }
    }

    private func talkChanged(_ move: CGSize, after wait: TimeInterval) {
        if pressedAt == nil {
            pressedAt = Date()
            beforeTalk = draft.text
            cancelling = false
            let presence = presence
            if wait == 0 { holding = true }
            talkStart = Task { @MainActor in
                if wait > 0 { try? await Task.sleep(nanoseconds: UInt64(wait * 1e9)) }
                guard !Task.isCancelled, pressedAt != nil else { return }
                holding = true
                Haptics.light()
                await voice.start(field: dictationSlot, text: text)
                // The touch or the field went while the start was still coming.
                if !presence.here || Task.isCancelled,
                   voice.isListening(dictationSlot) { voice.stop(.system) }
            }
        }
        cancelling = hypot(move.width, move.height) > Self.slideAway
    }

    private func talkEnded() {
        guard pressedAt != nil else { return }
        pressedAt = nil
        let started = talkStart
        talkStart = nil
        guard holding else {
            // A tap: listen until pressed again, as the button always did.
            started?.cancel()
            toggleDictation()
            return
        }
        let away = cancelling
        Task { @MainActor in
            await started?.value
            // A cap or a recogniser's end mid-hold already reported itself.
            let stillListening = voice.isListening(dictationSlot)
            if away {
                cancelled()
                voice.stop(.cancelled)
                drafts.setText(beforeTalk, for: key)
            } else {
                voice.stop()
                if stillListening { released?(drafts.text(key)) }
            }
            holding = false
            cancelling = false
        }
    }

    private func cancelArmed() {
        voice.stop(.cancelled)
        cancelled()
    }

    /// Which chat the field stands in, as the usage notes name it.
    static func surface(chief: Bool, key: String) -> String {
        if chief { return "chief" }
        return key.hasPrefix(ChatDrafts.agentKey("")) ? "agent" : "lead"
    }

    private func grow() {
        full = true
        focused = true
        PhoneAnalytics.shared.fieldFullHeight(
            surface: MessageField.surface(chief: chief, key: key))
    }

    // MARK: the plus

    private var plus: some View {
        Menu {
            ForEach(Array(MessageFieldRules.menu(chief: chief, draftEmpty: draft.text.isEmpty)
                            .enumerated()), id: \.offset) { _, row in
                menuRow(row)
            }
        } label: {
            glyph("plus", in: plusWidth)
                .foregroundStyle(Look.text)
                .frame(width: plusWidth, height: plusWidth)
                .background(Circle().fill(Look.raised))
                .contentShape(Circle())
        }
        .accessibilityLabel("More for \(name)")
    }

    @ViewBuilder
    private func menuRow(_ row: MessageFieldRules.Row) -> some View {
        switch row {
        case .phrase(let label, let line, let fills):
            DecryptButton(label) {
                if fills {
                    drafts.setText(line, for: key)
                    focused = true
                } else {
                    press(line)
                }
            }
            .disabled(!CommRules.canAsk(status: status))
        case .divider:
            Divider()
        case .addPhoto:
            DecryptButton("Add a photo") { picking = true }
                .disabled(draft.pictures.count >= CommAttach.maxPhotos)
        case .takePicture:
            DecryptButton("Take a picture") { openCamera() }
                .disabled(draft.pictures.count >= CommAttach.maxPhotos)
        case .newCard:
            DecryptButton("New card") { PhoneRouter.shared.openComposer() }
        case .clearChat:
            DecryptButton("Clear chat\u{2026}", role: .destructive, action: clearChat)
                .disabled(!CommRules.canAsk(status: status))
        }
    }

    /// The list "/" opens above the field, the Chief Agent's phrases only.
    @ViewBuilder
    private var slashList: some View {
        if chief, CommRules.canAsk(status: status),
           let query = CommRules.phraseQuery(in: draft.text) {
            let phrases = CommRules.chiefPhrases(matching: query)
            if !phrases.isEmpty {
                VStack(spacing: 0) {
                    ForEach(phrases, id: \.key) { chip in
                        DecryptButton(action: {
                            drafts.setText("", for: key)
                            press(chip.question)
                        }) {
                            Text(chip.label)
                                .lookFont(.body)
                                .foregroundStyle(Look.accent)
                                .fixedSize(horizontal: false, vertical: true)
                                .padding(.horizontal, 12)
                                .frame(maxWidth: .infinity, minHeight: Look.Size.target,
                                       alignment: .leading)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityHint(CommRules.phraseAbout(chip.question))
                    }
                }
                .background(RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
                    .fill(Look.card))
                .padding(.horizontal, 14)
            }
        }
    }

    // MARK: the microphone's and camera's notices

    @ViewBuilder
    private var notice: some View {
        if !cameraNote.isEmpty {
            // Only the camera's refusal is answered in Settings.
            MicNotice(kind: cameraNote == MicNotice.cameraLine ? .consent : nil,
                      sentence: cameraNote) { cameraNote = "" }
        } else if voice.noteField == dictationSlot, !voice.note.isEmpty {
            MicNotice(kind: voice.noteKind, sentence: voice.note) { voice.clearNote() }
        }
    }

    // MARK: pictures

    @ViewBuilder
    private var pictureStrip: some View {
        if !draft.pictures.isEmpty {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach(draft.pictures) { picture in
                        thumbnail(picture)
                    }
                }
            }
        }
    }

    private func thumbnail(_ picture: ChatDrafts.Picture) -> some View {
        HStack(spacing: 4) {
            ZStack {
                RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous)
                    .fill(Look.raised)
                if let data = picture.data, let image = UIImage(data: data) {
                    Image(uiImage: image).resizable().scaledToFill()
                } else {
                    Image(systemName: "photo")
                        .foregroundStyle(Look.muted)
                        .accessibilityHidden(true)
                }
            }
            .frame(width: 52, height: 52)
            .clipShape(RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous))
            .opacity(picture.arrived ? 1 : 0.55)
            .accessibilityLabel(picture.failed ? "Picture not sent"
                                : picture.arrived ? "Picture attached" : "Picture going to the Mac")
            if picture.failed {
                VStack(alignment: .leading, spacing: 0) {
                    Text("Not sent")
                        .lookFont(.fine)
                        .foregroundStyle(Look.warning)
                    DecryptButton("Try again") { retry(picture) }
                        .lookFont(.fine, .semibold)
                        .frame(minHeight: Look.Size.target)
                }
            }
            DecryptButton(action: { drafts.remove(picture: picture.id, from: key) }) {
                Image(systemName: "xmark.circle.fill")
                    .accessibilityHidden(true)
                    .foregroundStyle(Look.muted)
                    .frame(width: Look.Size.target, height: Look.Size.target)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Remove the picture")
        }
    }

    private func load(_ items: [PhotosPickerItem], on page: String) async {
        for item in items {
            guard let data = try? await item.loadTransferable(type: Data.self), !data.isEmpty else {
                cameraNote = MessageFieldRules.unreadableLine
                continue
            }
            take(data, ext: item.supportedContentTypes.first?.preferredFilenameExtension ?? "jpg",
                 on: page)
        }
    }

    private func take(_ data: Data, ext: String, on page: String) {
        guard drafts.draft(page).pictures.count < CommAttach.maxPhotos else { return }
        attach(data, ext, page)
    }

    private func openCamera() {
        askingCamera = true
        Task { @MainActor in
            defer { askingCamera = false }
            if await CameraAsk.shared.allowed() {
                shooting = true
            } else {
                cameraNote = MicNotice.cameraLine
            }
        }
    }
}

/// Plus, words and button in one row, or the words over the full width with
/// the plus at the left and the button at the right beneath them.
struct FieldShape: Layout {
    var under: Bool
    var gap: CGFloat = 6

    /// Subviews in order: the words, the plus, the trailing controls.
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? 320
        let plus = subviews[1].sizeThatFits(.unspecified)
        let trail = subviews[2].sizeThatFits(.unspecified)
        let row = max(plus.height, trail.height)
        if under {
            let words = subviews[0].sizeThatFits(ProposedViewSize(width: width, height: nil))
            return CGSize(width: width, height: words.height + FieldLines.clearance + row)
        }
        let words = subviews[0].sizeThatFits(ProposedViewSize(
            width: max(0, width - plus.width - trail.width - 2 * gap), height: nil))
        return CGSize(width: width, height: max(words.height, row))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews,
                       cache: inout ()) {
        let plus = subviews[1].sizeThatFits(.unspecified)
        let trail = subviews[2].sizeThatFits(.unspecified)
        if under {
            subviews[0].place(at: bounds.origin, anchor: .topLeading,
                              proposal: ProposedViewSize(width: bounds.width, height: nil))
            subviews[1].place(at: CGPoint(x: bounds.minX, y: bounds.maxY), anchor: .bottomLeading,
                              proposal: .unspecified)
        } else {
            subviews[1].place(at: CGPoint(x: bounds.minX, y: bounds.maxY), anchor: .bottomLeading,
                              proposal: .unspecified)
            subviews[0].place(at: CGPoint(x: bounds.minX + plus.width + gap, y: bounds.maxY),
                              anchor: .bottomLeading,
                              proposal: ProposedViewSize(
                                width: max(0, bounds.width - plus.width - trail.width - 2 * gap),
                                height: nil))
        }
        subviews[2].place(at: CGPoint(x: bounds.maxX, y: bounds.maxY), anchor: .bottomTrailing,
                          proposal: .unspecified)
    }
}

/// The system's camera, for a picture of what is in front of the person.
struct CameraPicker: UIViewControllerRepresentable {
    let done: (Data?) -> Void

    func makeUIViewController(context: Context) -> UIImagePickerController {
        let picker = UIImagePickerController()
        picker.sourceType = .camera
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ picker: UIImagePickerController, context: Context) {}

    func makeCoordinator() -> Coordinator { Coordinator(done: done) }

    final class Coordinator: NSObject, UIImagePickerControllerDelegate,
                             UINavigationControllerDelegate {
        let done: (Data?) -> Void
        init(done: @escaping (Data?) -> Void) { self.done = done }

        func imagePickerController(
            _ picker: UIImagePickerController,
            didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]) {
            done((info[.originalImage] as? UIImage)?.jpegData(compressionQuality: 0.8))
        }

        func imagePickerControllerDidCancel(_ picker: UIImagePickerController) { done(nil) }
    }
}
