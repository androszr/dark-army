import SwiftUI

/// One message of the Mac's chat, drawn again only when something it shows
/// changed (`plans/2026-12-31-chief-chat-stays-quick.md`, the phone's
/// `ChatRow` on the Mac). The chat's column is eager, so before this every
/// new step or message drew every message on screen again.

/// Everything a row draws. A row is drawn again only when one of these
/// changed, so **a new thing a row draws goes in here**. The equality is
/// the synthesized one: never write it by hand.
struct ChatRowFacts: Equatable {
    var bubble: CommChat.Bubble
    var opens: Bool
    var edged: Bool
    /// The fade-in's start, only for a reply that arrived with the chat open.
    var arrived: Date?
    /// A fold or a card's row opened, and the words asked for as received.
    var open: Bool
    var received: Bool
    var session: String
    var name: String
    var speaker: String
    var folder: String
    /// The titles of the cards the words name.
    var titles: [String: String]
    /// The last bubble of the agent's run this row is in, and the run's
    /// markdown on that last row alone.
    var runEnd: Int?
    var runMarkdown: String?
    /// The one line this turn keeps while its question stands in the dock.
    var stub: String?
    /// The live helpers' kinds, only for the current turn's rows.
    var helpers: [String]
    var quotes: Bool
    /// What a card reads besides; nil for every other row.
    var card: ChatRowCard?
}

struct ChatRowCard: Equatable {
    var entries: [CommChat.QueueEntry]
    var held: [CommChat.QueueEntry]
    /// The person's queue itself: a card's question view reads it.
    var asks: [ChiefAsk]
    var columns: [String: String]
    var work: WorkInHandReading?
    var newestWork: Int?
    var linkDown: Bool
    var visible: Bool
}

/// What a row's presses do. One per chat, filled again on every pass of the
/// chat; it publishes nothing.
@MainActor
final class ChatRowDoors {
    var choose: (ChatMenuRow, Int) -> Void = { _, _ in }
    var toggleFold: (CommChat.Bubble) -> Void = { _ in }
    /// A press on a card's name inside the words: its id and the shape's kind.
    var openName: (String, String) -> Void = { _, _ in }
    var openCard: (String) -> Void = { _ in }
    var ask: @MainActor (String) -> Ask? = { _ in nil }
}

/// It holds its facts, the chat's doors and a few things held by reference,
/// and nothing of the pane, so a forgotten input does not compile instead of
/// going stale.
struct ChatRow: View, Equatable {
    let facts: ChatRowFacts
    let doors: ChatRowDoors
    let client: DaemonClient
    let hover: CommHover
    let copied: ChatCopied
    let selection: CommTranscriptSelection

    static func == (a: ChatRow, b: ChatRow) -> Bool {
        a.facts == b.facts && a.doors === b.doors && a.client === b.client
            && a.hover === b.hover && a.copied === b.copied && a.selection === b.selection
    }

    private var bubble: CommChat.Bubble { facts.bubble }

    static let personShape = UnevenRoundedRectangle(
        topLeadingRadius: 16, bottomLeadingRadius: 16,
        bottomTrailingRadius: 5, topTrailingRadius: 16, style: .continuous)

    /// The Claude app's shape: the person's words in a soft bubble on the
    /// right; the agent's as plain text across the column, a little apart
    /// where a run of its turns begins (`CommChat.opensRun`).
    var body: some View {
        #if DEBUG
        let _ = MissionChatPane.rowsDrawn += 1
        #endif
        switch bubble.role {
        case .person where bubble.shape != nil:
            cardView(shape: bubble.shape!)
        case .person where bubble.fold != nil:
            foldRow(fold: bubble.fold!)
        case .person:
            personView
        case .agent:
            if let stub = facts.stub {
                // The open question's words are in the dock; the transcript
                // keeps one line (21 Dec 2026: it was drawn in full twice).
                Label(stub, systemImage: "arrow.down")
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .labelStyle(.titleAndIcon)
                    .lineLimit(1)
                    .truncationMode(.tail)
                .padding(.top, facts.opens ? 8 : 0)
                .accessibilityElement(children: .combine)
                .accessibilityLabel("\(facts.name): \(stub)")
            } else {
                agentView
            }
        case .steps:
            // Left out of the chat (`CommChat.chatBubbles`).
            EmptyView()
        case .note:
            Text(bubble.text)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity)
        }
    }

    private var agentView: some View {
        VStack(alignment: .leading, spacing: 4) {
            VStack(alignment: .leading, spacing: 6) {
                if let shape = bubble.shape {
                    // The card keeps the reply's own wrapper; a report's
                    // words are drawn below it as any reply's are.
                    cardView(shape: shape, prose: shape.kind == .report
                        ? AnyView(agentProse) : nil)
                } else if facts.received {
                    receivedWords
                } else {
                    agentProse
                }
            }
            .modifier(CommSpoken(label: "\(facts.name): \(CommChat.named(bubble.text, names: bubble.names, titles: facts.titles, full: true))",
                                 combine: bubble.shape == nil))
            .modifier(messageActions)
            if !bubble.files.isEmpty {
                CommSentFiles(files: bubble.files)
            }
            // Outside `measuredOnce` and the combined element: the copy
            // is found after the words were measured.
            PageCopyRow(text: bubble.text, root: facts.folder,
                        place: .chat, client: client)
            if let end = facts.runEnd, let markdown = facts.runMarkdown {
                CommCopyRow(endId: end, ts: bubble.ts, markdown: markdown, hover: hover,
                            copied: copied)
            }
        }
        .padding(.top, facts.opens ? 8 : 0)
        .onHover { inside in
            if let end = facts.runEnd { hover.set(end, row: bubble.id, inside: inside) }
        }
    }

    private var messageActions: ChatMessageActions {
        let id = bubble.id, doors = doors
        return ChatMessageActions(rows: ChatMenuRow.rows(quotes: facts.quotes,
                                                         received: facts.received)) {
            doors.choose($0, id)
        }
    }

    /// A message exactly as Dark Army got it: no markdown, no names for codes.
    private var receivedWords: some View {
        ChatProseView(source: bubble.text, base: 12, plain: true,
                      messageId: bubble.id, selection: selection)
            .equatable()
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(10)
            .background(RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
                .fill(Look.raised))
    }

    /// A reply's own words, with everything a reply carries.
    private var agentProse: some View {
        let doors = doors
        return ChatProseView(source: bubble.text, base: 13, messageId: bubble.id,
                             selection: selection, onCopyCode: {
            PanelAnalytics.track("comm_copy_pressed", ["surface": "mac", "what": "code"])
        }, onOpenBanner: { live in
            PanelAnalytics.track("comm_banner_opened",
                                 ["surface": "mac", "state": "\(live)"])
        }, names: bubble.names, titles: facts.titles,
           onOpenCard: { doors.openName($0, "message") }).equatable()
            .environment(\.agentBannerHelpers, facts.helpers)
            .measuredOnce(ChatProse.measureKey(bubble.text, bubble.names, facts.titles))
            .modifier(CommArrival(arrived: facts.arrived, edged: facts.edged))
            .foregroundStyle(Look.text)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// A turn the page read as one of the card kinds (`ChatCardView.swift`).
    private func cardView(shape: CommChat.Shape, prose: AnyView? = nil) -> some View {
        let doors = doors, bubble = bubble, card = facts.card
        let id = bubble.id
        return ChatCardView(
            bubble: bubble, shape: shape,
            env: ChatCardEnv(
                session: facts.session,
                speaker: facts.speaker,
                entries: card?.entries ?? [],
                selection: selection,
                openCard: { doors.openCard($0) },
                ask: { doors.ask($0) },
                names: bubble.names,
                titles: facts.titles,
                columns: card?.columns ?? [:],
                work: card?.work,
                newestWork: card?.newestWork,
                linkDown: card?.linkDown ?? false,
                visible: card?.visible ?? false,
                openSession: { id in
                    NotificationCenter.default.post(name: .panelShowSession, object: id)
                },
                openBoard: {
                    NotificationCenter.default.post(name: .panelOpenBoard, object: nil)
                },
                held: card?.held ?? []),
            open: facts.open,
            toggleOpen: { doors.toggleFold(bubble) },
            prose: prose,
            raw: facts.received,
            toggleRaw: { doors.choose(.received, id) })
        .contextMenu {
            ForEach(selection.rows(id), id: \.self) { row in
                Button(row.title) { doors.choose(row, id) }
            }
        }
    }

    /// A line Dark Army typed itself, folded to one quiet row (21 Dec 2026).
    /// Pressing it shows the words verbatim beneath, pressing again folds it.
    @ViewBuilder
    private func foldRow(fold: CommChat.Fold) -> some View {
        let open = facts.open
        VStack(alignment: .leading, spacing: 4) {
            Button {
                doors.toggleFold(bubble)
            } label: {
                HStack(spacing: 5) {
                    Image(systemName: open ? "chevron.down" : "chevron.right")
                        .lookFont(.fine, .semibold)
                    Text(CommChat.foldLine(fold))
                        .lookFont(.detail)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 0)
                }
                .foregroundStyle(Look.muted)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .clickable()
            .accessibilityLabel("\(CommChat.foldLabel(fold.kind)), from Dark Army, "
                                + (open ? "open" : "folded"))
            if open {
                // Verbatim, never markdown: a briefing's marks are not bullets.
                // One selectable run, like every message (`ChatProse.swift`).
                ChatProseView(source: bubble.text, base: 12, plain: true,
                              messageId: bubble.id, selection: selection,
                              names: bubble.names, titles: facts.titles,
                              onOpenCard: { doors.openName($0, "message") })
                    .equatable()
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    /// The person's message: the pictures they sent above only the words
    /// they typed (`SentPictures`). Everything that compares or sends keeps
    /// the message as it was.
    @ViewBuilder
    private var personView: some View {
        let label = CommRules.chipLabel(for: bubble.text)
        let sent = label == nil ? CommSentMemo.split(bubble.text)
            : SentPictures.Split(words: bubble.text, pictures: [])
        // Pictures pasted into the message (`conversation.pasted_pictures`)
        // and the ones named in its words.
        let files = CommSentFiles.merged(bubble.files, sent.pictures)
        let spoken = CommChat.named(sent.words, names: bubble.names,
                                    titles: facts.titles, full: true)
        let doors = doors
        VStack(alignment: .trailing, spacing: 6) {
            if !files.isEmpty {
                CommSentFiles(files: files, alignment: .trailing,
                              guarded: Set(sent.pictures), from: "person")
                    .accessibilityElement(children: .contain)
                    .accessibilityLabel(sent.words.isEmpty
                        ? SentPictures.spoken(pictures: files.count, words: "") : "")
            }
            if facts.received {
                receivedWords.modifier(messageActions)
            } else if let label {
                // One of the Chief Agent's buttons: the chat shows its name,
                // the full words went to him (`CommRules.chipLabel`).
                ChatShare(most: CommChatLook.personShare) {
                    Text(label)
                        .lookFont(.body, .semibold)
                        .foregroundStyle(Look.accent)
                        .padding(.horizontal, 12)
                        .padding(.vertical, 7)
                        .background(Self.personShape.fill(Look.accentSoft))
                }
                .accessibilityElement(children: .combine)
                .accessibilityLabel("You pressed \(label)")
                .modifier(messageActions)
            } else if !sent.words.isEmpty {
                ChatShare(most: CommChatLook.personShare) {
                    ChatProseView(source: sent.words, base: 13, plain: true,
                                  messageId: bubble.id, selection: selection,
                                  names: bubble.names, titles: facts.titles,
                                  onOpenCard: { doors.openName($0, "message") }, hugs: true)
                        .equatable()
                        .measuredOnce("hugs|" + ChatProse.measureKey(sent.words, bubble.names,
                                                                     facts.titles))
                        .foregroundStyle(Look.text)
                        .padding(.horizontal, 14)
                        .padding(.vertical, 9)
                        .background(Self.personShape.fill(Look.accentSoft))
                }
                .accessibilityElement(children: .combine)
                .accessibilityLabel(files.isEmpty ? "You: \(spoken)"
                    : SentPictures.spoken(pictures: files.count, words: spoken))
                .modifier(messageActions)
            }
        }
        .frame(maxWidth: .infinity, alignment: .trailing)
        .overlay(alignment: .bottomLeading) {
            CommSentRow(id: bubble.id, ts: bubble.ts, words: spoken, hover: hover, copied: copied)
        }
        .onHover { hover.set(bubble.id, row: bubble.id, inside: $0) }
    }
}

/// A plain reply reads as one element; a card keeps each of its buttons.
private struct CommSpoken: ViewModifier {
    let label: String
    let combine: Bool

    func body(content: Content) -> some View {
        if combine {
            content.accessibilityElement(children: .combine).accessibilityLabel(label)
        } else {
            content
        }
    }
}
