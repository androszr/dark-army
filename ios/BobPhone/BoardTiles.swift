import SwiftUI

// The Board's cards, one stage at a time, built from the card screen's own
// pieces (`CardStateRule`, `CardStateChip`, `LookProgressBar`, `LookFace`).
// Contract: `docs/phone-contract.md`, *The Board shows one stage at a time*.

extension PhoneClient {
    /// What `CardStateRule` needs to know about one card, read off this
    /// phone's picture: the Board's lists and the card screen share it.
    func cardStateFacts(for card: BoardCard) -> CardStateFacts {
        let board = snapshot.board
        var facts = CardStateFacts()
        let session = !card.sessionId.isEmpty ? card.sessionId
            : (card.isRefining ? card.refineSessionId : "")
        if let (agent, bucket) = fleetRow(session: session) {
            facts.bucket = bucket == "waiting" || bucket == "running" ? bucket : ""
            facts.agent = agent.nickname
            let now = snapshot.generatedAt
            if agent.quietSince > 0 {
                facts.waitingSince = agent.quietSince
            } else if now > 0 && agent.idleSeconds > 0 {
                facts.waitingSince = now - agent.idleSeconds
            }
            let labels = Set(agent.subagentRows.map(\.label))
            facts.checking = labels.contains("bc-verifier")
                || labels.contains("bc-bug-auditor")
        }
        // One lookup: the lists read this for every card, on every redraw.
        facts.place = boardCard(id: card.id)?.queuePlace
        facts.isLive = CardStateRule.isLive(card, in: board.live)
        return facts
    }

    func boardReading(_ card: BoardCard) -> CardStateReading {
        CardStateRule.read(card, facts: cardStateFacts(for: card),
                           now: snapshot.generatedAt)
    }

    /// The person on a card: the bound agent, else, where `lead` asks, the
    /// area's usual lead.
    func boardFace(_ card: BoardCard, lead: Bool) -> (slug: String, state: LookFace.State)? {
        let session = !card.sessionId.isEmpty ? card.sessionId
            : (card.isRefining ? card.refineSessionId : "")
        if let (agent, bucket) = fleetRow(session: session) {
            let state: LookFace.State = bucket == "waiting" ? .needsYou
                : (bucket == "running" ? .working : .quiet)
            return (Cast.character(for: agent), state)
        }
        guard lead else { return nil }
        let slug = card.leadFace.isEmpty ? Areas.anchor(card.area) : card.leadFace
        return slug.isEmpty ? nil : (slug, .quiet)
    }
}

extension BoardCard {
    /// The score as the Mac's board writes it. "" is a card nobody scored;
    /// "0" is a score.
    var scoreWords: String { priority.isEmpty ? "" : "P\u{00A0}\(priority)" }
    var scoreSpoken: String { priority.isEmpty ? "" : "priority \(priority)" }

    /// A row's small words with the score after them, always quiet.
    func scored(_ words: String, ink: LookColor) -> Text {
        let score = Text(scoreWords).foregroundStyle(Look.muted)
        if words.isEmpty { return score }
        let said = Text(words).foregroundStyle(ink)
        if scoreWords.isEmpty { return said }
        return Text("\(said)\(Text(" \u{00B7} ").foregroundStyle(Look.muted))\(score)")
    }
}

/// What one card of a stage says.
struct BoardTileFacts {
    var card: BoardCard
    var title: String { card.title }
    var project: String { card.project }
    var reading: CardStateReading
    var face: (slug: String, state: LookFace.State)? = nil
    var stage: BoardStage = .active
    var merged = false
    /// The card's place in the merge line, drawn where the portrait stands.
    var place: Int? = nil
    /// A press held on this phone, a queue mark, or a card on its way out.
    var mark = ""
    /// The Mac's or this phone's refusal, in its own words.
    var note = ""
    var leaving = false
    var tick: PhoneRowSelection.Tick? = nil
    /// Done's next step, worded on the tile; the row draws the button.
    var verb: LookVerb? = nil
    /// A press held on this card: the verb's word, and since when.
    var heldWords = ""
    var heldSince: Date? = nil
    /// A goal card's own two sentences, the Mac's words.
    var goalLine = ""
    var goalMark = ""
    var goalWarns = false
    /// The Mac's line for the preparation step, or where it stopped.
    var prepare: WorktreePrepare? = nil

    /// Done's second line: the reading's detail and time. A finished card's
    /// figures are not said here.
    var secondLine: String {
        guard stage == .done else { return "" }
        let figures = [.ready, .merged, .live, .done].contains(reading.kind)
        return [figures ? "" : reading.detail, reading.timeLeft]
            .filter { !$0.isEmpty }.joined(separator: " \u{00B7} ")
    }

    /// Prep, Backlog, Queue and Done: the project and the card's state.
    var stageLine: String {
        // A Lead's name keeps its capital ("Delta has it").
        let named = !card.leadLabel.isEmpty && reading.short.hasPrefix(card.leadLabel)
        let state = named ? reading.short[...]
            : (reading.short.prefix(1).lowercased() + reading.short.dropFirst())[...]
        return [project, String(state)].filter { !$0.isEmpty }
            .joined(separator: " \u{00B7} ")
    }

    var spoken: String {
        var parts = [title.isEmpty ? "untitled" : title]
        if !card.scoreSpoken.isEmpty { parts.append(card.scoreSpoken) }
        if !project.isEmpty { parts.append(project) }
        parts.append(reading.short)
        if !secondLine.isEmpty { parts.append(secondLine) }
        else if !reading.timeLeft.isEmpty { parts.append(reading.timeLeft) }
        if let line = prepare?.line, !line.isEmpty { parts.append(line) }
        if !goalLine.isEmpty { parts.append(goalLine) }
        if !goalMark.isEmpty { parts.append(goalMark) }
        if heldSince != nil { parts.append(heldWords) }
        if !mark.isEmpty { parts.append(mark) }
        if !note.isEmpty { parts.append(note) }
        return parts.joined(separator: ", ")
    }
}

/// The small button worded on a card, as a face.
struct TileVerbFace: View {
    let title: String
    let main: Bool

    var body: some View {
        Text(title)
            .lookFont(.detail, .semibold)
            .foregroundStyle(main ? Look.accentInk : Look.text)
            .multilineTextAlignment(.center)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 14)
            .frame(minHeight: Look.Size.target)
            .background(Capsule().fill(main ? Look.accent : Look.card))
            .lookContrastEdge(Capsule())
            .contentShape(Capsule())
    }
}

/// A button on a list row that already has one: borderless, so a tap on the
/// card never presses it too.
struct TileVerbButton: View {
    let verb: LookVerb
    var wide = false

    var body: some View {
        DecryptButton(action: verb.action) {
            TileVerbFace(title: verb.title, main: verb.role == .main)
                .frame(maxWidth: wide ? .infinity : nil)
        }
        .buttonStyle(.borderless)
        .accessibilityLabel(verb.spoken ?? verb.title)
    }
}

struct BoardTile: View {
    static let faceSize: CGFloat = 40

    let facts: BoardTileFacts
    /// The row lays the portrait over the card; only its place is kept here.
    var faceOutside = false
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    private var reading: CardStateReading { facts.reading }
    private var calling: Bool { reading.tone == .needsYou }

    var body: some View {
        LookCard(needsYou: calling) {
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: facts.verb == nil && !faceOutside ? .center : .top,
                       spacing: Look.Size.gap) {
                    if let face = facts.face {
                        if faceOutside {
                            Color.clear.frame(width: Self.faceSize, height: Self.faceSize)
                        } else {
                            LookFace(slug: face.slug, state: face.state, size: Self.faceSize)
                        }
                    } else if let place = facts.place {
                        Text("\(place)")
                            .lookFont(.detail, .semibold)
                            .monospacedDigit()
                            .foregroundStyle(Look.text)
                            .frame(minWidth: Self.faceSize, minHeight: Self.faceSize)
                            .background(Circle().fill(Look.raised))
                            .accessibilityHidden(true)
                    }
                    VStack(alignment: .leading, spacing: 2) {
                        Text(facts.title.isEmpty ? "untitled" : facts.title)
                            .lookFont(.body, .semibold)
                            .foregroundStyle(Look.text)
                            .multilineTextAlignment(.leading)
                            .fixedSize(horizontal: false, vertical: true)
                        line
                        if !facts.secondLine.isEmpty {
                            words(facts.secondLine, ink: Look.muted)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    trailing
                    // The button's place; the row lays the real one over it,
                    // since a button cannot stand inside the card's own.
                    if let verb = facts.verb, !dynamicTypeSize.isAccessibilitySize {
                        TileVerbFace(title: verb.title, main: false)
                            .hidden()
                            .accessibilityHidden(true)
                    }
                }
                if facts.stage == .active { running }
                preparing
                if !facts.goalLine.isEmpty {
                    words(facts.goalLine, ink: Look.muted)
                }
                if !facts.goalMark.isEmpty {
                    words(facts.goalMark,
                          ink: facts.goalWarns ? Look.warning : Look.muted)
                }
                held
                if !facts.mark.isEmpty {
                    words(facts.mark, ink: Look.muted)
                }
                if !facts.note.isEmpty {
                    words(facts.note, ink: Look.warning)
                }
            }
        }
        .lookQuiet(facts.leaving, dark: 0.45)
    }

    @ViewBuilder
    private var trailing: some View {
        if let tick = facts.tick {
            Image(systemName: tick == .ticked ? "checkmark.circle.fill"
                              : (tick == .open ? "circle" : "minus.circle"))
                .lookFont(.lead)
                .foregroundStyle(tick == .ticked ? Look.accent : Look.muted)
                .accessibilityHidden(true)
        } else if facts.stage == .done && facts.merged {
            Image(systemName: "checkmark")
                .lookFont(.detail, .semibold)
                .foregroundStyle(Look.accent)
                .accessibilityHidden(true)
        }
    }

    /// The stage's line and the score; Active says its state below, so only
    /// the score stands here.
    @ViewBuilder
    private var line: some View {
        let said = facts.stage == .active ? "" : facts.stageLine
        if !said.isEmpty || !facts.card.scoreWords.isEmpty {
            fine(facts.card.scored(said, ink: calling || reading.tone == .warning
                                   ? reading.tone.ink : Look.muted))
        }
    }

    /// Active: the chip for a card that waits, else how far it has come.
    @ViewBuilder
    private var running: some View {
        if let progress = reading.progress {
            LookProgressBar(value: progress, spoken: reading.timeLeft)
            HStack(alignment: .firstTextBaseline) {
                words(reading.headline, ink: Look.muted)
                Spacer(minLength: 8)
                words(reading.timeLeft, ink: Look.muted)
            }
        } else {
            HStack(alignment: .firstTextBaseline) {
                CardStateChip(reading)
                Spacer(minLength: 8)
                words(reading.timeLeft, ink: Look.muted)
            }
            if reading.waitsOnPerson && !reading.detail.isEmpty {
                words(reading.detail, ink: Look.muted)
            }
        }
    }

    /// The held press's word and the seconds left before it is sent.
    @ViewBuilder
    private var held: some View {
        if let since = facts.heldSince {
            TimelineView(.periodic(from: since, by: 1)) { context in
                words(BoardStageRule.heldLine(
                    facts.heldWords,
                    seconds: LookRules.undoLeft(since: since, now: context.date,
                                                seconds: PhoneUndo.seconds)),
                    ink: Look.text)
                    .monospacedDigit()
            }
        }
    }

    /// A running step counts its own seconds; a stopped one stands still.
    @ViewBuilder
    private var preparing: some View {
        if let prep = facts.prepare, !prep.line.isEmpty {
            if !prep.failed, prep.stepStartedAt > 0 {
                TimelineView(.periodic(from: .now, by: 1)) { context in
                    words(PrepareClock.line(
                        prep.line, running: true,
                        startedAt: prep.stepStartedAt,
                        now: context.date.timeIntervalSince1970), ink: Look.muted)
                        .monospacedDigit()
                }
            } else {
                words(prep.line, ink: Look.muted)
            }
        }
    }

    private func words(_ text: String, ink: LookColor) -> some View {
        fine(Text(text).foregroundStyle(ink))
    }

    private func fine(_ text: Text) -> some View {
        text
            .lookFont(.fine)
            .multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
    }
}
