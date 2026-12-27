import AppKit
import CryptoKit
import SwiftUI

// The Plan page of a card window: the plan, its choices and its files.

extension CardWindowView {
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

    /// What was asked when the plan was written and what was chosen: one
    /// block per record, drawn verbatim from the daemon's copy. A record of
    /// choices, so no checkbox and no verb.
    @ViewBuilder
    var decisionsSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            ForEach(decisionRows) { row in
                VStack(alignment: .leading, spacing: 2) {
                    Text(row.question)
                        .font(Theme.mono(11, weight: .medium))
                        .foregroundStyle(Theme.phosphor)
                        .fixedSize(horizontal: false, vertical: true)
                    (Text("Chose ").foregroundColor(Theme.dim)
                        + Text(row.chosen.isEmpty ? "—" : row.chosen)
                            .fontWeight(.semibold).foregroundColor(Theme.phosphor)
                        + Text(row.others.isEmpty ? "" : "  ·  not " + row.others.joined(separator: ", "))
                            .foregroundColor(Theme.dim))
                        .font(Theme.mono(11))
                        .fixedSize(horizontal: false, vertical: true)
                    HStack(spacing: 8) {
                        Text(row.byLine + (row.reopened ? " · Reopened" : ""))
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.dim)
                        // A dim word, never the card's one outlined verb.
                        if canReopen, !row.reopened {
                            Button("Reopen") { reopenDecision(row) }
                                .buttonStyle(.plain)
                                .clickable()
                                .font(Theme.mono(10))
                                .foregroundStyle(Theme.muted)
                                .accessibilityHint("Sends the card back to Prep to ask this question again")
                        }
                    }
                    if !row.why.isEmpty {
                        Text(row.why)
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .accessibilityElement(children: .combine)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .textSelection(.enabled)
    }

    @ViewBuilder
    var existingAttachments: some View {
        let rels = live?.attachments ?? []
        if !rels.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Text("Attachments")
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                ForEach(rels, id: \.self) { rel in
                    if let path = CardAttachments.resolve(rel) {
                        HStack(spacing: 8) {
                            Text(CardAttachments.display(rel))
                                .font(.system(size: 11, design: .monospaced))
                                .lineLimit(1)
                            Button("Open") { revealInEditor(path) }
                                .buttonStyle(.borderless)
                                .controlSize(.small)
                                .font(.system(size: 10))
                                .clickable()
                            Spacer()
                        }
                        // Dragged onto a terminal or the chat, the row is
                        // the file, as from Finder.
                        .onDrag { PanelFileDrag.provider(for: path) }
                    } else {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("Dark Army could not find this file.")
                                .font(.system(size: 11))
                                .foregroundStyle(Theme.attention)
                            Text(rel)
                                .font(.system(size: 10, design: .monospaced))
                                .foregroundStyle(Theme.muted)
                                .textSelection(.enabled)
                        }
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    @ViewBuilder
    var planSection: some View {
        if let live, !live.planPath.isEmpty {
            VStack(alignment: .leading, spacing: 10) {
                CardSectionTitle("Plan")
                if let planText {
                    let split = PlanSplit.split(planText)
                    PlanDiagram(source: planText)
                    // The header lines only: a page cited deep in the plan
                    // adds no row.
                    PageCopyRow(text: PageCopyRules.headerLines(planText),
                                root: live.root, place: .plan, client: client)
                    // The plan flows in the tab's own scroll: no inner
                    // ScrollView, no fixed height, no box.
                    VStack(alignment: .leading, spacing: 10) {
                        DocumentProseView(source: split.summary, base: 13, reader: .plan)
                            .equatable()
                            .frame(maxWidth: .infinity, alignment: .leading)
                        if let detail = split.detail {
                            Button(action: { planDetailOpen.toggle() }) {
                                HStack(spacing: 6) {
                                    Image(systemName: "chevron.down")
                                        .font(.system(size: 8, weight: .semibold))
                                        .rotationEffect(.degrees(planDetailOpen ? 0 : -90))
                                        .foregroundStyle(Theme.faint)
                                    CardSectionTitle("TECHNICAL DETAIL", tint: Theme.phosphor)
                                    Spacer()
                                }
                            }
                            .buttonStyle(.plain)
                            .clickable()
                            .accessibilityLabel("Technical detail")
                            .accessibilityValue(planDetailOpen ? "shown" : "hidden")
                            if planDetailOpen {
                                DocumentProseView(source: detail, base: 13, reader: .plan)
                                    .equatable()
                                    .frame(maxWidth: .infinity, alignment: .leading)
                            }
                        }
                    }
                    HStack(spacing: 10) {
                        Button("Open in editor") { revealInEditor(live.planPath) }
                            .buttonStyle(.borderless)
                            .controlSize(.small)
                            .font(.system(size: 10))
                            .clickable()
                        approveControl(live)
                    }
                } else if planMissing {
                    Text("The plan file is not where the card says it is.")
                        .font(.system(size: 11))
                        .foregroundStyle(Theme.attention)
                    Text(live.planPath)
                        .font(.system(size: 10, design: .monospaced))
                        .foregroundStyle(Theme.muted)
                        .textSelection(.enabled)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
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

    /// The approval control: absent on a daemon that does not take one (a
    /// version marker, never an inert button), and drawn as a statement
    /// rather than a button once this exact wording is the approved one.
    ///
    /// Approval is of a *version*, so it reads against the digest of the text
    /// on screen rather than against a flag — a plan edited after approval
    /// goes back to offering the button, which is the same fact the daemon's
    /// gate is about to state on the next Start.
    @ViewBuilder
    func approveControl(_ live: BoardCard) -> some View {
        if !planDigest.isEmpty {
            if live.planApproved == planDigest {
                Text("approved")
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.phosphor)
            } else {
                // Approve the plan is the row's.
                Text("not approved")
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.muted)
            }
        }
    }

    /// SHA-256 of a plan's text as the daemon hashes it: the UTF-8 bytes,
    /// lowercase hex. `CryptoKit` rather than a hand-rolled digest — the two
    /// sides must agree exactly or every approval is refused.
    nonisolated static func digest(_ text: String) -> String {
        SHA256.hash(data: Data(text.utf8))
            .map { String(format: "%02x", $0) }.joined()
    }

    // MARK: - The documents a card points at

    /// **Following the plan the card names.** Nearly every card an agent writes
    /// says "implement the accepted plan at plans/…", and until now that string
    /// was a dead end: the path was on the card, the file was on the disk, and
    /// there was no way from one to the other short of retyping it into an
    /// editor. `BoardDocuments` finds the paths, checks they exist inside the
    /// card's own project, and this shows them.
    ///
    /// The panel reads the file **itself** rather than asking the daemon for it,
    /// and that is not a shortcut: the panel is an ordinary process running as
    /// the user, with exactly the user's own access to their own files. Adding
    /// an API route would mean a loopback endpoint that serves arbitrary file
    /// contents, which is a strictly larger thing than a window reading a file
    /// the person looking at it can already open in any editor.
    @ViewBuilder
    var documents: some View {
        let paths = BoardDocuments.references(in: (live?.prompt ?? "") + "\n"
                                              + (live?.summary ?? ""),
                                              root: (live?.root ?? ""))
        if !paths.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Text("Referenced files")
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                ForEach(paths, id: \.self) { path in
                    HStack(spacing: 8) {
                        Button {
                            openDocument(path)
                        } label: {
                            Text(BoardDocuments.display(path,
                                                        root: (live?.root ?? "")))
                                .font(.system(size: 11, design: .monospaced))
                        }
                        .buttonStyle(.link)
                        .clickable()
                        Button("Open in editor") { revealInEditor(path) }
                            .buttonStyle(.borderless)
                            .controlSize(.small)
                            .font(.system(size: 10))
                            .clickable()
                        Spacer()
                    }
                    // Dragged onto a terminal or the chat, the row is the
                    // file, as from Finder.
                    .onDrag { PanelFileDrag.provider(for: path) }
                }
                if let openedPath {
                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            Text(BoardDocuments.display(openedPath,
                                                        root: (live?.root ?? "")))
                                .font(.system(size: 10, weight: .medium))
                                .foregroundStyle(Theme.muted)
                            Spacer()
                            Button("Close") { self.openedPath = nil }
                                .buttonStyle(.borderless)
                                .controlSize(.small)
                                .font(.system(size: 10))
                                .clickable()
                        }
                        ScrollView {
                            // A plan is written to be read, and everything else
                            // a card points at is source. See `Markdown.swift`.
                            if BoardDocuments.isMarkdown(openedPath) {
                                DocumentProseView(source: openedText, base: 11, reader: .cardReference)
                                    .equatable()
                                    .padding(8)
                            } else {
                                Text(openedText)
                                    .font(.system(size: 11, design: .monospaced))
                                    .textSelection(.enabled)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                    .padding(8)
                            }
                        }
                        .frame(height: 240)
                        .overlay(Rectangle()
                            .strokeBorder(Theme.hair, lineWidth: 1))
                    }
                }
            }
        }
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

    // MARK: - The session doing this card
}
