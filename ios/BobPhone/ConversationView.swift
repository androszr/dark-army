import ImageIO
import SwiftUI
import UIKit

/// The agent sheet's Chat page: the Comm tab's chat (`CommChatView`) for
/// this agent, under a slim bar (the phase pill, Close terminal, the raw
/// terminal) and over the message composer. A thin container: the chat
/// owns the one watch, catch-up and follow loop, and the person's echoes
/// are mapped onto its bubbles (`ConversationLive.Echo.chatEcho`).
struct ConversationScreen: View {
    let agent: Agent
    let stopped: Bool
    @ObservedObject var client: PhoneClient
    var retainedReply: PhoneReplyDraft? = nil
    /// The keyboard is up over this screen: the chat scrolls to its foot.
    var typing: Bool = false
    /// The agent is working right now (the live `running` bucket).
    var running: Bool = false
    /// The agent's session has ended (finished or abandoned).
    var ended: Bool = false
    /// A permission or a question waits on the person.
    var waiting: Bool = false
    /// Opens the raw emulator full screen; nil where Dark Army hosts no
    /// terminal for this session, and then no press is drawn.
    var onRaw: (() -> Void)? = nil
    /// Close terminal, beside the raw press, so ending the agent needs no
    /// trip back to Main; nil where the row cannot be closed. The press
    /// arms first and fires on the second (`AgentDetailView.press`).
    var close: ConversationClose? = nil

    private var nickname: String {
        agent.nickname.isEmpty ? String(agent.sessionId.prefix(8)) : agent.nickname
    }

    /// Who speaks in the chat: the agent's name and its provider.
    private var speaker: String {
        "\(nickname) · \(PhoneProviderMark.label(for: agent.provider))"
    }

    private var phase: CommChat.Phase {
        CommChat.phase(status: ended ? "ended" : "ready", running: running, waiting: waiting)
    }

    /// Messages the person sent that the journal has not recorded yet, as
    /// the Comm chat's echoes.
    private var echoes: [CommChat.Echo] {
        ConversationLive.echoes(receipts: client.receipts.receipts,
                                sessionId: agent.sessionId,
                                turns: client.conversationCache.turns(agent.sessionId),
                                now: Date().timeIntervalSince1970)
            .map(\.chatEcho)
    }

    var body: some View {
        VStack(spacing: 0) {
            chatBar
            CommPhoneSweep(phase: phase)
            olderMacLine
            CommChatView(client: client, session: agent.sessionId, selected: true,
                         status: ended ? "ended" : "ready", echoes: echoes,
                         name: speaker, takenMark: ConversationLive.takenMark,
                         typing: typing)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            Rectangle().fill(Theme.hair).frame(height: 1)
            AnswerBox(agent: agent, stopped: stopped, client: client,
                      retainedReply: retainedReply, part: .composer)
                .padding(.horizontal, 14)
                .padding(.vertical, 8)
                .background(Theme.bg)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    @ViewBuilder private var olderMacLine: some View {
        if !client.snapshot.board.conversationSupported {
            Text("Older Mac — update Dark Army to read conversations here.")
                .font(Theme.Text.meta.prose())
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 14)
                .padding(.vertical, 6)
        }
    }

    /// Close terminal on the left, the raw emulator on the right, one
    /// press away above the chat. An armed Close takes the bar's place with
    /// its question, the no-undo line and the `[Cancel] [Close terminal]` pair.
    private var chatBar: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let close, close.armed {
                // One confirmation rule (UI audit B2): the question, then
                // Cancel and the verb side by side — never the arming
                // button pressed a second time.
                VStack(alignment: .leading, spacing: 6) {
                    Text(Verbs.closeTerminal.armedLabel + " "
                         + (Verbs.closeTerminal.noUndo ?? ""))
                        .font(Theme.Text.meta.prose(.medium))
                        .foregroundStyle(Theme.attention)
                        .fixedSize(horizontal: false, vertical: true)
                    HStack(spacing: 12) {
                        DecryptButton("Cancel", action: close.cancel)
                            .buttonStyle(AlarmOutline(variant: .quiet, size: 12))
                            .frame(maxWidth: .infinity)
                        DecryptButton(Verbs.closeTerminal.label, action: close.press)
                            .buttonStyle(AlarmOutline(variant: .danger, size: 12))
                            .frame(maxWidth: .infinity)
                            .disabled(close.busy)
                            .accessibilityLabel(Verbs.closeTerminal.spoken(armed: true))
                    }
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 6)
            } else {
            HStack {
                CommPhonePhasePill(phase: phase)
                    .padding(.leading, 4)
                if let close {
                    DecryptButton(action: close.press) {
                        Text(close.label)
                            .font(Theme.mono(12))
                            .foregroundStyle(Theme.dim)
                            .padding(.horizontal, 12)
                            .frame(minHeight: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .disabled(close.busy)
                    .accessibilityLabel(Verbs.closeTerminal.spoken(armed: false))
                    .accessibilityHint("Closes the terminal tab and ends the session")
                }
                Spacer()
                if let onRaw {
                    DecryptButton(action: onRaw) {
                        Text("⌨ raw terminal")
                            .font(Theme.mono(12))
                            .foregroundStyle(Theme.dim)
                            .padding(.horizontal, 12)
                            .frame(minHeight: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Open the raw terminal")
                }
            }
            }
        }
        .padding(.horizontal, 8)
        .overlay(alignment: .bottom) { Rectangle().fill(Theme.hair).frame(height: 1) }
    }
}

/// Close terminal as the chat draws it: the label the detail screen chose
/// (plain, armed or in flight), whether it is armed, whether a press is
/// already out, and the press itself — the detail's own `press(.close…)`,
/// so the arm, the `by_person` field and the settling are Main's exactly.
struct ConversationClose {
    let label: String
    let armed: Bool
    let busy: Bool
    let press: () -> Void
    /// Armed, the bar draws the inline pair (UI audit B2): Cancel runs this,
    /// and the verb beside it runs `press`, which then confirms.
    var cancel: () -> Void = {}
}

/// A run of consecutive tool calls folded into one dim line —
/// `⚙ 5 tool calls · Bash ×3, Read, Grep`. A tap opens the calls, each
/// still its own `ConversationTurnRow` whose tap shows its brief and result.
struct ConversationRunRow: View {
    let tools: [ConversationTurn]
    /// The speaker's name above the run when it opens one; empty mid-run.
    var header: String = ""
    let open: Bool
    let nickname: String
    let expanded: Set<Int>
    let result: (ConversationTurn) -> ConversationTurn?
    let onToggleRun: () -> Void
    let onToggleTool: (Int) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if !header.isEmpty { ChatAgentHeader(name: header).padding(.top, 6) }
            DecryptButton(action: onToggleRun) {
                ChatStepsPill(line: ConversationFold.summary(tools), open: open)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(ConversationFold.spoken(tools))
            .accessibilityHint(open ? "Hides the calls" : "Shows the calls")
            if open {
                VStack(alignment: .leading, spacing: 10) {
                    ForEach(tools) { tool in
                        ConversationTurnRow(
                            turn: tool,
                            nickname: nickname,
                            expanded: expanded.contains(tool.seq),
                            result: result(tool),
                            onToggle: { onToggleTool(tool.seq) }
                        )
                    }
                }
                .padding(.leading, 12)
            }
        }
        .fixedSize(horizontal: false, vertical: true)
    }
}

struct ConversationTurnRow: View {
    let turn: ConversationTurn
    let nickname: String
    /// The speaker's name above a run of the agent's turns; empty mid-run.
    var header: String = ""
    /// When a reply that arrived while the chat was open came in: it types
    /// itself in, in the cyber green, then settles into markdown.
    var typingSince: Date? = nil
    let expanded: Bool
    let result: ConversationTurn?
    let onToggle: () -> Void
    /// Opens the picture sheet on one picture; nil where no sheet can
    /// open, and then no chips are drawn.
    var onImage: ((String) -> Void)? = nil
    /// Where the pictures are asked for: with both, the pictures a message
    /// names (the agent's, and the photos the person sent) show as
    /// thumbnails under it (`ChatThumbnails`); without, as name chips.
    var client: PhoneClient? = nil
    var sessionId = ""

    var body: some View {
        let drawn = (turn.kind == "agent" || turn.kind == "user") && onImage != nil
        // The pictures the person sent sit above their words; any other
        // picture a message names stays under it.
        let sent = drawn && turn.kind == "user" ? SentPictures.split(turn.text).pictures : []
        let named = drawn ? ImageLinks.paths(in: turn.kind == "user"
            ? ImageLinks.withoutAttachedTail(turn.text) : turn.text) : []
        VStack(alignment: .leading, spacing: 6) {
            pictures(sent, sent: true)
            if turn.kind != "user" || sent.isEmpty
                || !ImageLinks.withoutAttachedTail(turn.text).isEmpty {
                message
            }
            pictures(named, sent: false)
        }
        .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder private func pictures(_ paths: [String], sent: Bool) -> some View {
        if !paths.isEmpty, let onImage {
            if let client, !sessionId.isEmpty {
                ChatThumbnails(client: client, sessionId: sessionId, paths: paths,
                               trailing: turn.kind == "user", sent: sent, onOpen: onImage)
            } else {
                ConversationImageChips(paths: paths, sent: sent, onOpen: { onImage(paths[$0]) })
            }
        }
    }

    private var message: some View {
        let clock = ConversationRows.clock(turn.ts)
        // The chat's words carry no clock, as in the Claude app; a tool line
        // and a note keep theirs.
        let clocked = turn.kind != "user" && turn.kind != "agent"
        return VStack(alignment: .leading, spacing: 4) {
            if turn.kind == "tool", !header.isEmpty {
                ChatAgentHeader(name: header).padding(.top, 6)
            }
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                rowBody
                Spacer(minLength: clocked ? 8 : 0)
                if clocked, !clock.isEmpty {
                    Text(clock)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                }
            }
            if expanded, let result {
                Text(ConversationRows.resultLine(result))
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }
        }
        .fixedSize(horizontal: false, vertical: true)
        .accessibilityElement(children: .combine)
        .accessibilityLabel(spokenRow)
    }

    /// A message with pictures says so and reads the words alone.
    private var spokenRow: String {
        if turn.kind == "user" {
            let split = SentPictures.split(turn.text)
            if !split.pictures.isEmpty {
                return SentPictures.spoken(pictures: split.pictures.count, words: split.words)
            }
        }
        return ConversationRows.spoken(turn, nickname: nickname)
    }

    @ViewBuilder private var rowBody: some View {
        switch turn.kind {
        case "user":
            // The person's words in a soft bubble on the right (the Claude
            // app's shape), rendered like the agent's turns: a prompt is
            // often a pasted plan or handoff, and verbatim it reads as
            // asterisks and fences.
            HStack {
                Spacer(minLength: 44)
                MarkdownText(source: ImageLinks.withoutAttachedTail(turn.text), base: 13, mono: true)
                    .equatable()
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 10)
                    .background(RoundedRectangle(cornerRadius: 18, style: .continuous)
                        .fill(CommPhoneLook.personFill))
            }
        case "agent":
            VStack(alignment: .leading, spacing: 6) {
                if !header.isEmpty { ChatAgentHeader(name: header).padding(.top, 6) }
                // A reply that arrived while open fades in whole
                // (`CommPhoneArrival`); history is simply there.
                MarkdownText(source: turn.text, base: 13, mono: true)
                    .equatable()
                    .foregroundStyle(Theme.text)
                    .modifier(CommPhoneArrival(arrived: typingSince, edged: false))
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        case "tool":
            DecryptButton(action: onToggle) {
                Text(ConversationRows.toolLine(turn))
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .buttonStyle(.plain)
            if expanded {
                Text(turn.brief)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }
        case "result":
            EmptyView()
        case "note":
            Text(turn.text)
                .font(Theme.mono(12))
                .italic()
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
        default:
            Text(turn.text)
                .font(Theme.mono(12))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

/// The pictures an agent's message names, as a row of chips under it
/// (`ImageLinks`). A tap opens the picture sheet on that one picture, and
/// only a tapped picture is ever asked of the Mac. Drawn outside the message's own
/// combined accessibility element, so each chip is its own button.
struct ConversationImageChips: View {
    let paths: [String]
    var sent = false
    let onOpen: (Int) -> Void

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(Array(paths.enumerated()), id: \.offset) { pair in
                    DecryptButton(action: {
                        // Put the reply keyboard away first: UIKit would
                        // hand focus back when the picture closes, and the
                        // rising keyboard scrolls the page to the bottom.
                        UIApplication.shared.sendAction(
                            #selector(UIResponder.resignFirstResponder),
                            to: nil, from: nil, for: nil)
                        onOpen(pair.offset)
                    }) {
                        HStack(spacing: 6) {
                            Image(systemName: "photo")
                                .font(Theme.mono(11))
                                .accessibilityHidden(true)
                            Text(sent ? "Picture" : ImageLinks.name(pair.element))
                                .font(Theme.mono(11))
                        }
                        .foregroundStyle(Theme.phosphor)
                        .padding(.horizontal, 10)
                        .frame(minHeight: 44)
                        .overlay(RoundedRectangle(cornerRadius: 6)
                            .stroke(Theme.hair, lineWidth: 1))
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(ChatThumbnail.label(path: pair.element, sent: sent))
                    .accessibilityHint(sent ? "" : pair.element)
                }
            }
        }
    }
}

/// A picture from the Mac as a `UIImage`: an animated GIF becomes an
/// animated image (at most 300 frames), everything else decodes as it is.
enum PreviewPicture: Sendable {
    /// All frames of an animation together, decoded — the Mac's own
    /// `GIF_MAX_TOTAL_PIXELS`, held here too so an older Mac cannot exceed it.
    nonisolated static let maxAnimatedPixels = 40_000_000

    nonisolated static func image(_ preview: ImagePreview) -> UIImage? {
        guard let data = preview.pictureData else { return nil }
        if preview.format == "gif",
           let source = CGImageSourceCreateWithData(data as CFData, nil),
           CGImageSourceGetCount(source) > 1 {
            var frames: [UIImage] = []
            var total = 0.0
            var pixels = 0
            // Each frame is decoded at most 1024 pixels long, whatever the
            // file says: a phone screen needs no more.
            let options = [kCGImageSourceCreateThumbnailFromImageAlways: true,
                           kCGImageSourceThumbnailMaxPixelSize: 1024] as CFDictionary
            for i in 0..<min(CGImageSourceGetCount(source), 300) {
                guard let frame = CGImageSourceCreateThumbnailAtIndex(source, i, options) else { continue }
                // Every frame stays decoded while it plays: past the budget
                // the phone shows the first frame instead of running out.
                pixels += frame.width * frame.height
                if pixels > maxAnimatedPixels { frames = []; break }
                let props = CGImageSourceCopyPropertiesAtIndex(source, i, nil) as? [CFString: Any]
                let gif = props?[kCGImagePropertyGIFDictionary] as? [CFString: Any]
                let delay = (gif?[kCGImagePropertyGIFUnclampedDelayTime] as? Double)
                    ?? (gif?[kCGImagePropertyGIFDelayTime] as? Double) ?? 0.1
                total += max(delay, 0.02)
                frames.append(UIImage(cgImage: frame))
            }
            if frames.count > 1 { return UIImage.animatedImage(with: frames, duration: total) }
        }
        return UIImage(data: data)
    }
}

/// Pinch to zoom, double-tap to zoom in or back to fit, and an animated
/// GIF still moves: a `UIScrollView` around a `UIImageView`, which SwiftUI's
/// own `Image` cannot do.
struct ZoomablePicture: UIViewRepresentable {
    let image: UIImage
    let spoken: String

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeUIView(context: Context) -> UIScrollView {
        let scroll = UIScrollView()
        scroll.minimumZoomScale = 1
        scroll.maximumZoomScale = 6
        scroll.showsHorizontalScrollIndicator = false
        scroll.showsVerticalScrollIndicator = false
        scroll.delegate = context.coordinator
        scroll.backgroundColor = .clear
        let view = UIImageView(image: image)
        view.contentMode = .scaleAspectFit
        view.frame = scroll.bounds
        view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        view.accessibilityIgnoresInvertColors = true
        scroll.addSubview(view)
        context.coordinator.imageView = view
        let tap = UITapGestureRecognizer(target: context.coordinator,
                                         action: #selector(Coordinator.doubleTap(_:)))
        tap.numberOfTapsRequired = 2
        scroll.addGestureRecognizer(tap)
        scroll.isAccessibilityElement = true
        scroll.accessibilityTraits = .image
        scroll.accessibilityLabel = spoken
        return scroll
    }

    func updateUIView(_ scroll: UIScrollView, context: Context) {
        scroll.accessibilityLabel = spoken
        guard context.coordinator.imageView?.image !== image else { return }
        scroll.setZoomScale(1, animated: false)
        context.coordinator.imageView?.image = image
    }

    final class Coordinator: NSObject, UIScrollViewDelegate {
        weak var imageView: UIImageView?

        func viewForZooming(in scrollView: UIScrollView) -> UIView? { imageView }

        @objc func doubleTap(_ tap: UITapGestureRecognizer) {
            guard let scroll = tap.view as? UIScrollView else { return }
            if scroll.zoomScale > 1.01 {
                scroll.setZoomScale(1, animated: true)
            } else {
                let point = tap.location(in: imageView)
                let size = CGSize(width: scroll.bounds.width / 2.5,
                                  height: scroll.bounds.height / 2.5)
                scroll.zoom(to: CGRect(x: point.x - size.width / 2,
                                       y: point.y - size.height / 2,
                                       width: size.width, height: size.height),
                            animated: true)
            }
        }
    }
}

/// One picture a chip opened: which session's project, which path.
struct PicturePick: Identifiable, Equatable {
    let sessionId: String
    let path: String
    /// One the person sent: shown with no path and no file name.
    var sent = false
    var id: String { sessionId + "/" + path }
}

/// The picture full screen, presented by the conversation that opened it
/// rather than pushed onto the phone's one sheet trail: a rung on that
/// trail replaces the agent screen, which comes back rebuilt on Main at
/// the top. The X returns to the conversation untouched; pinch to zoom.
struct PicturePopup: View {
    @ObservedObject var client: PhoneClient
    let pick: PicturePick
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        ZStack(alignment: .topTrailing) {
            Color.black.ignoresSafeArea()
            PhoneImageSheetView(client: client, sessionId: pick.sessionId, path: pick.path,
                                sent: pick.sent)
                .padding(.top, 52)
            DecryptButton(action: { dismiss() }) {
                Image(systemName: "xmark")
                    .font(Theme.mono(17, weight: .semibold))
                    .foregroundStyle(Color.white)
                    .frame(width: 44, height: 44)
                    .background(Circle().fill(Color.white.opacity(0.16)))
                    .contentShape(Circle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Close picture")
            .padding(.trailing, 14)
            .padding(.top, 6)
        }
        .onAppear {
            PhoneAnalytics.shared.chatPictureOpened(from: pick.sent ? "person" : "agent")
        }
        // A full-size picture stays dark on a light phone.
        .environment(\.colorScheme, .dark)
    }
}

extension View {
    /// Presents a picture full screen over this view, leaving this view mounted.
    func picturePopup(_ pick: Binding<PicturePick?>, client: PhoneClient) -> some View {
        fullScreenCover(item: pick) { PicturePopup(client: client, pick: $0) }
    }
}

/// The pictures a message names, small, in a row under it: each asks the
/// Mac for its picture once it shows (`PhoneClient.imagePreview`, held a
/// day in memory on this phone and never saved), and a tap opens it full
/// screen. A picture the Mac will not show keeps its name on a plain tile,
/// and the tap says why. The person's own sit on the right, under their
/// bubble.
struct ChatThumbnails: View {
    @ObservedObject var client: PhoneClient
    let sessionId: String
    let paths: [String]
    var trailing = false
    var sent = false
    let onOpen: (String) -> Void

    var body: some View {
        ViewThatFits(in: .horizontal) {
            row
            ScrollView(.horizontal, showsIndicators: false) { row }
        }
        .frame(maxWidth: .infinity, alignment: trailing ? .trailing : .leading)
    }

    private var row: some View {
        HStack(spacing: 8) {
            ForEach(paths, id: \.self) { path in
                ChatThumbnail(client: client, sessionId: sessionId, path: path, sent: sent,
                              onOpen: onOpen)
            }
        }
    }
}

struct ChatThumbnail: View {
    @ObservedObject var client: PhoneClient
    let sessionId: String
    let path: String
    var sent = false
    let onOpen: (String) -> Void
    @State private var picture: UIImage?
    @State private var refusal: String?

    static let side: CGFloat = 104
    static let goneWords = "This picture is no longer on the Mac"

    /// What a tile is called: a picture the person sent carries no name.
    static func label(path: String, sent: Bool) -> String {
        sent ? "Open the picture you sent" : "Open picture \(ImageLinks.name(path))"
    }

    /// The words on a refused tile of a sent picture, `""` for a plain mark;
    /// nil for any other tile, which keeps its name.
    static func refusedWords(_ reason: String, sent: Bool) -> String? {
        guard sent else { return nil }
        // `image_preview.MISSING`.
        return reason.hasPrefix("Not there any more") ? goneWords : ""
    }

    var body: some View {
        DecryptButton(action: {
            // Put the reply keyboard away first, as the chips do.
            UIApplication.shared.sendAction(
                #selector(UIResponder.resignFirstResponder),
                to: nil, from: nil, for: nil)
            onOpen(path)
        }) {
            ZStack {
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill(Theme.well)
                if let picture {
                    Image(uiImage: picture)
                        .resizable()
                        .scaledToFill()
                        .frame(width: Self.side, height: Self.side)
                        .accessibilityHidden(true)
                } else {
                    let words = refusal.flatMap { Self.refusedWords($0, sent: sent) }
                        ?? (sent ? "" : ImageLinks.name(path))
                    VStack(spacing: 6) {
                        Image(systemName: refusal != nil ? "photo.badge.exclamationmark" : "photo")
                            .font(Theme.mono(18))
                            .accessibilityHidden(true)
                        if !words.isEmpty {
                            Text(words)
                                .font(Theme.mono(9))
                                .minimumScaleFactor(0.7)
                                .multilineTextAlignment(.center)
                        }
                    }
                    .foregroundStyle(Theme.dim)
                    .padding(6)
                }
            }
            .frame(width: Self.side, height: Self.side)
            .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous)
                .stroke(Theme.hair, lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(refusal.flatMap { Self.refusedWords($0, sent: sent) }
            .flatMap { $0.isEmpty ? nil : $0 } ?? Self.label(path: path, sent: sent))
        .task(id: sessionId + "|" + path) { await load() }
    }

    private func load() async {
        let preview: ImagePreview?
        if let held = client.cachedImage(session: sessionId, path: path) {
            preview = held
        } else {
            preview = await client.imagePreview(session: sessionId, path: path)
        }
        guard let preview, !Task.isCancelled else { return }
        guard preview.available else { refusal = preview.reason; return }
        // A person is waiting for it, and the phone's saves fill the utility lane.
        picture = await Task.detached(priority: .userInitiated) {
            ChatThumbnail.small(preview)
        }.value
    }

    /// The first frame, at most 312 pixels long: a tile needs no more.
    nonisolated static func small(_ preview: ImagePreview) -> UIImage? {
        guard let data = preview.pictureData,
              let source = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
        let options = [kCGImageSourceCreateThumbnailFromImageAlways: true,
                       kCGImageSourceCreateThumbnailWithTransform: true,
                       kCGImageSourceThumbnailMaxPixelSize: 312] as CFDictionary
        guard let frame = CGImageSourceCreateThumbnailAtIndex(source, 0, options) else { return nil }
        return UIImage(cgImage: frame)
    }
}

/// The picture sheet: the one picture that was tapped, the Mac's facts
/// about the file and what was shrunk. It is asked of the Mac when the sheet
/// opens and at no other time; the phone keeps it in memory only, for a day
/// at most (`PhoneClient.cachedImage`), and offers no way to save it.
struct PhoneImageSheetView: View {
    @ObservedObject var client: PhoneClient
    let sessionId: String
    let path: String
    var sent = false
    @State private var preview: ImagePreview?
    @State private var picture: UIImage?
    @State private var failed = false

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if !sent {
                Text(path)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            content
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            facts
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .task(id: path) { await load() }
    }

    @ViewBuilder private var content: some View {
        if let picture, let preview {
            ZoomablePicture(image: picture, spoken: ImagePreviewWords.spoken(preview, sent: sent))
        } else if let preview, !preview.available {
            let gone = ChatThumbnail.refusedWords(preview.reason, sent: sent) ?? ""
            message(!gone.isEmpty ? gone
                    : preview.reason.isEmpty ? "The Mac could not show this picture" : preview.reason,
                    retry: false)
        } else if preview != nil {
            message("The phone could not draw this picture", retry: false)
        } else if failed {
            message("No answer from the Mac", retry: true)
        } else {
            Text("// asking the Mac…")
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
        }
    }

    private func message(_ words: String, retry: Bool) -> some View {
        VStack(spacing: 12) {
            Text(words)
                .font(Theme.mono(12))
                .foregroundStyle(Theme.dim)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
            if retry {
                DecryptButton(action: { Task { await load() } }) {
                    Text("Try again")
                        .font(Theme.mono(12))
                        .frame(minHeight: 44)
                }
                .buttonStyle(.plain)
                .foregroundStyle(Theme.phosphor)
            }
        }
        .padding(20)
    }

    @ViewBuilder private var facts: some View {
        if let preview, preview.available {
            VStack(alignment: .leading, spacing: 4) {
                Text(ImagePreviewWords.meta(preview))
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
                let reduced = ImagePreviewWords.reducedLine(preview)
                if !reduced.isEmpty {
                    Text(reduced)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    private func load() async {
        failed = false
        if preview == nil, let held = client.cachedImage(session: sessionId, path: path) {
            await accept(held)
            return
        }
        guard let fresh = await client.imagePreview(session: sessionId, path: path) else {
            if !Task.isCancelled, preview == nil { failed = true }
            return
        }
        await accept(fresh)
    }

    /// Decoding (an animation's every frame) happens off the main actor.
    private func accept(_ fresh: ImagePreview) async {
        let drawn = await Task.detached(priority: .userInitiated) {
            PreviewPicture.image(fresh)
        }.value
        preview = fresh
        picture = drawn
    }
}
