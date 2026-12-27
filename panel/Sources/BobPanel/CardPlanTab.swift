import AppKit
import CryptoKit
import SwiftUI

// The Plan page of a card window: the plan as a page to read, and behind its
// folds the choices, the instructions and the files
// (`docs/panel-window-contract.md`, *A card's three pages*).

extension CardWindowView {
    // MARK: - The page

    var planPage: some View {
        VStack(alignment: .leading, spacing: 14) {
            planSection
            if hasContent(.decisions) {
                CardFold("Decisions", note: "\(decisionRows.count)", open: fold("decisions")) {
                    decisionsSection
                }
            }
            if hasContent(.instructions) {
                CardFold("Instructions", open: fold("instructions")) { instructions }
            }
            if hasContent(.crew) {
                CardFold("Crew", open: fold("crew")) { crewSection }
            }
            if hasContent(.documents) {
                CardFold("Documents", note: "\(documentPaths.count)", open: fold("documents")) {
                    documents
                }
            }
            if hasContent(.attachments) {
                CardFold("Attachments", note: "\(live?.attachments.count ?? 0)",
                         open: fold("attachments")) { existingAttachments }
            }
        }
        .frame(maxWidth: CardPlanBody.width, alignment: .leading)
        .frame(maxWidth: .infinity)
    }

    /// The plan, its approval and its steps. The approval is read against the
    /// digest of the text on screen, so a plan edited since says so.
    @ViewBuilder
    var planSection: some View {
        if let live, !live.planPath.isEmpty {
            if let planText {
                let status = PlanApprovalStatus.decide(
                    approved: live.planApproved, digest: planDigest,
                    approvedAt: live.planApprovedAt)
                HStack(spacing: 10) {
                    LookTag(words: status.sentence, tone: status.tone)
                    Spacer(minLength: 8)
                    openInEditor(live.planPath)
                }
                PlanDiagram(source: planText, part: .steps)
                CardPlanBody(source: planText, detailOpen: $planDetailOpen)
                // The header lines only: a page cited deep in the plan adds
                // no row.
                PageCopyRow(text: PageCopyRules.headerLines(planText),
                            root: live.root, place: .plan, client: client)
            } else if planReading {
                LookLoading("Reading the plan\u{2026}")
            } else if planMissing {
                LookFailed(title: "The plan did not load",
                           detail: "The plan file is not where the card says it is: \(live.planPath)",
                           retry: retryPlan)
                    .textSelection(.enabled)
            }
        } else {
            LookEmptyPage(symbol: "doc.text", title: "No plan yet",
                          detail: "Refine writes one, and it stands here once it is filed.")
        }
    }

    /// Loading shows at once, then the file is read again.
    func retryPlan() {
        planReading = true
        Task { @MainActor in
            await Task.yield()
            loadPlan()
            planReading = false
        }
    }

    /// The card's full instructions once its own read lands (the snapshot's
    /// are clipped).
    @ViewBuilder
    private var instructions: some View {
        if let live {
            let opened = model.openedDraft(for: live)
            CardLine(opened.prompt + (opened.promptTruncated ? "\u{2026}" : ""),
                     ink: Look.text, style: .body)
            PageCopyRow(text: opened.prompt, root: live.root,
                        place: .instructions, client: client)
        }
    }

    /// Who the card expects and who was seen working on it.
    @ViewBuilder
    private var crewSection: some View {
        if let live {
            CrewBand(workflow: live.workflow, trail: live.agentTrail, live: [],
                     crew: live.crew, lead: live.area, promised: live.leadFace,
                     style: .grid)
        }
    }

    // MARK: - The choices

    /// What was asked when the plan was written and what was chosen: one
    /// block per record, drawn verbatim from the daemon's copy.
    @ViewBuilder
    var decisionsSection: some View {
        VStack(alignment: .leading, spacing: 14) {
            ForEach(decisionRows) { row in
                VStack(alignment: .leading, spacing: 3) {
                    CardLine(row.question, ink: Look.text, style: .body)
                    CardLine("Chose " + (row.chosen.isEmpty ? "—" : row.chosen)
                             + (row.others.isEmpty ? ""
                                : "  ·  not " + row.others.joined(separator: ", ")),
                             ink: Look.text)
                    if !row.why.isEmpty { CardLine(row.why) }
                    HStack(spacing: 8) {
                        CardLine(row.byLine + (row.reopened ? " · Reopened" : ""), style: .fine)
                        // A quiet word, never the card's one outlined verb.
                        if canReopen, !row.reopened {
                            LookVerbButton(verb: LookVerb(
                                id: "reopen-\(row.id)", title: "Reopen", role: .quiet) {
                                    reopenDecision(row)
                                }, size: .small)
                                .accessibilityHint("Sends the card back to Prep to ask this question again")
                        }
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    // MARK: - The files

    @ViewBuilder
    var existingAttachments: some View {
        ForEach(live?.attachments ?? [], id: \.self) { rel in
            if let path = CardAttachments.resolve(rel) {
                HStack(spacing: 8) {
                    Text(CardAttachments.display(rel))
                        .lookFont(.detail)
                        .foregroundStyle(Look.text)
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Spacer(minLength: 8)
                    LookVerbButton(verb: LookVerb(id: "open-\(rel)", title: "Open",
                                                  role: .plain) { revealInEditor(path) },
                                   size: .small)
                }
                // Dragged onto a terminal or the chat, the row is the file,
                // as from Finder.
                .onDrag { PanelFileDrag.provider(for: path) }
            } else {
                CardLine("Dark Army could not find this file.", ink: Look.warning)
                CardLine(rel, style: .fine)
            }
        }
    }

    /// The files the card's words point at, found inside the card's own
    /// project and read by the panel itself: an ordinary process with the
    /// person's own access, so no loopback route serves file contents.
    @ViewBuilder
    var documents: some View {
        ForEach(documentPaths, id: \.self) { path in
            HStack(spacing: 8) {
                Text(BoardDocuments.display(path, root: live?.root ?? ""))
                    .lookFont(.detail)
                    .foregroundStyle(Look.text)
                    .lineLimit(1)
                    .truncationMode(.middle)
                Spacer(minLength: 8)
                LookVerbButton(verb: LookVerb(
                    id: "read-\(path)", title: openedPath == path ? "Close" : "Read",
                    role: .plain) {
                        if openedPath == path { openedPath = nil } else { openDocument(path) }
                    }, size: .small)
                LookVerbButton(verb: LookVerb(id: "editor-\(path)", title: "Open in editor",
                                              role: .quiet) { revealInEditor(path) },
                               size: .small)
            }
            // Dragged onto a terminal or the chat, the row is the file, as
            // from Finder.
            .onDrag { PanelFileDrag.provider(for: path) }
            if openedPath == path {
                ScrollView {
                    // A plan is written to be read, and everything else a
                    // card points at is source. See `Markdown.swift`.
                    if BoardDocuments.isMarkdown(path) {
                        LookProse(openedText, reader: .cardReference)
                    } else {
                        CardLine(openedText, ink: Look.text, style: .fine)
                            .monospaced()
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
                .frame(height: 300)
            }
        }
    }

    // MARK: - The reads

    /// The paths the prompt and summary point at, as `documents` resolves
    /// them — computed once here so the fold row's count and the section's
    /// presence read the same list.
    var documentPaths: [String] {
        BoardDocuments.references(in: (live?.prompt ?? "") + "\n" + (live?.summary ?? "")
                                    + "\n" + (live?.reportPath ?? ""),
                                  root: (live?.root ?? ""))
    }

    /// Reopen is offered on a card still waiting to be built: Prep or
    /// Backlog, and not queued. The daemon re-checks at the write.
    var canReopen: Bool {
        guard let live else { return false }
        return (live.column == "prep" || live.column == "backlog") && !live.isQueued
    }

    func reopenDecision(_ row: CardDecision) {
        guard let live else { return }
        let id = live.id
        Task { @MainActor in
            let result = await client.boardDecisionReopen(cardId: id, decisionId: row.id)
            // The daemon's words, inline, as the manual-check press does.
            if !result.ok { state.refuse(id, result.detail) }
            await client.refresh()
            await loadTimeline()
        }
    }

    /// The decisions read for the card on screen, `[]` for any other card.
    var decisionRows: [CardDecision] {
        guard let live, let read = decisionsRead, read.cardId == live.id else { return [] }
        return read.rows
    }

    func loadPlan() {
        planDetailOpen = false
        planText = nil
        planMissing = false
        guard let live, !live.planPath.isEmpty else { return }
        guard let resolved = BoardDocuments.resolve(live.planPath,
                                                    root: live.root),
              let text = BoardDocuments.read(resolved) else {
            planMissing = true
            return
        }
        planText = text
        planDigest = Self.digest(text)
    }

    /// SHA-256 of a plan's text as the daemon hashes it: the UTF-8 bytes,
    /// lowercase hex. `CryptoKit` rather than a hand-rolled digest — the two
    /// sides must agree exactly or every approval is refused.
    nonisolated static func digest(_ text: String) -> String {
        SHA256.hash(data: Data(text.utf8))
            .map { String(format: "%02x", $0) }.joined()
    }

    func openDocument(_ path: String) {
        openedPath = path
        openedText = BoardDocuments.read(path)
            ?? "Dark Army could not read this file."
    }

    /// Hand the file to VS Code if it is installed, and to whatever the system
    /// would use otherwise. Not routed through the daemon: this is a
    /// document with no session in it.
    ///
    /// It posts `.panelDidJump` on success, because this press *is* the user
    /// sending their attention to the editor, and a panel left standing in
    /// front of the file it just opened is covering the answer. Success-gated
    /// for the sheet's own Jump's reason: a yield with no editor coming
    /// forward leaves neither window, which reads as a dropped press.
    func revealInEditor(_ path: String) {
        let url = URL(fileURLWithPath: path)
        let code = URL(fileURLWithPath: "/Applications/Visual Studio Code.app")
        if FileManager.default.fileExists(atPath: code.path) {
            NSWorkspace.shared.open([url], withApplicationAt: code,
                                    configuration: NSWorkspace.OpenConfiguration()) { _, error in
                guard error == nil else { return }
                // The completion handler arrives on an arbitrary queue; cross
                // to the main thread explicitly rather than leaning on the
                // observer's own `queue: .main`.
                DispatchQueue.main.async {
                    NotificationCenter.default.post(name: .panelDidJump, object: nil)
                }
            }
        } else if NSWorkspace.shared.open(url) {
            NotificationCenter.default.post(name: .panelDidJump, object: nil)
        }
    }
}
