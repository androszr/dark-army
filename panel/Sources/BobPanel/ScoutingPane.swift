import AppKit
import SwiftUI

/// The Scouting page (`docs/scouting.md`): an add-a-link line, a line for each
/// page still being read, then every scouted source newest first with its
/// ideas ranked — a tick, a priority badge, a title, a summary and steps that
/// unfold — and a bar to **Create plans** or **Delete** the ticked ones, each
/// armed and then confirmed. Every word that is not a label is the daemon's
/// (`ScoutingModels.swift`); the ticking rule is `ScoutingRules`, byte-pinned
/// with the phone.
struct ScoutingPane: View {
    let client: DaemonClient
    @ObservedObject var page: ScoutingPageState
    let loadKey: String
    var onRefresh: () -> Void = {}
    var onBoard: () -> Void = {}
    var boardTitle = "Board"
    var onOpenCard: (String) -> Void = { _ in }

    /// How often the page re-reads **while a page is being read**: the list
    /// is files on disk and nothing pushes when the agent writes one.
    static let pollSeconds: UInt64 = 15

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                PageColumnHeader(page: "scouting", readAt: page.readAt,
                                 loading: page.loading,
                                 onRefresh: onRefresh, onBoard: onBoard,
                                 boardTitle: boardTitle)
                if page.list.scout.supported {
                    ScoutDayStrip(day: page.list.scout, working: page.working,
                                  set: { setScout($0, $1) })
                }
                addLine
                if !page.list.available && page.listed {
                    Text(page.list.detail.isEmpty
                         ? "Dark Army could not read scouting just now."
                         : page.list.detail)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.amber)
                }
                ForEach(page.list.pending) { row in pendingRow(row) }
                if !page.selection.isEmpty { selectionBar }
                if page.listed && page.list.sources.isEmpty && page.list.pending.isEmpty
                    && page.list.available {
                    Blankslate(mark: .symbol("doc.text.magnifyingglass"),
                               heading: "No pages scouted yet",
                               line: "Paste a link above.")
                        .frame(maxWidth: .infinity)
                }
                ForEach(page.list.sources) { source in sourceView(source) }
            }
            .padding(.horizontal, 22)
            .padding(.top, 6)
            .padding(.bottom, 18)
            .frame(maxWidth: .infinity, alignment: .topLeading)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(Theme.bg)
        .task(id: loadKey) { await keepReading() }
        // Entering the page folds every scouted page again.
        .onAppear {
            page.openSources = []
            page.dayShown = false
            page.showNewestDay()
        }
    }

    // MARK: reading

    private func keepReading() async {
        while !Task.isCancelled {
            await read()
            // Only while a page is being read: otherwise the open, Refresh,
            // a write of ours or the board's page cards moving re-run this.
            guard !page.list.pending.isEmpty else { return }
            try? await Task.sleep(nanoseconds: Self.pollSeconds * 1_000_000_000)
        }
    }

    private func read() async {
        page.loading = true
        let fetched = await client.scoutingList()
        guard !Task.isCancelled else { return }
        page.loading = false
        guard let fetched else { return }
        page.readAt = Date()
        page.apply(list: fetched)
        page.showNewestDay()
    }

    private func setScout(_ field: String, _ value: Any) {
        guard !page.working else { return }
        page.working = true
        Task { @MainActor in
            let result = await client.scoutSet(field, value)
            page.working = false
            if !result.ok { page.words = result.detail }
            onRefresh()
        }
    }

    // MARK: the add line

    private var addLine: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                TextField("Paste a link: article, video or repository", text: $page.link)
                    .textFieldStyle(.plain)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.text)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 6)
                    .overlay(RoundedRectangle(cornerRadius: 3)
                        .stroke(Theme.control, lineWidth: 1))
                    .onSubmit { add() }
                    .accessibilityLabel("Article link")
                Button("Add") { add() }
                    .buttonStyle(AlarmOutline(color: Theme.accent))
                    .disabled(addDisabled)
                    .clickable()
                    .reportsKeyboardFocus()
            }
            if !page.words.isEmpty {
                Text(page.words)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private var addDisabled: Bool {
        page.link.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    /// The field empties as the link is sent, so a second link pasted while
    /// the first card is still being made is neither ignored nor wiped by the
    /// first reply. A refused link goes back into the field if it is empty.
    private func add() {
        guard !addDisabled else { return }
        let url = page.link.trimmingCharacters(in: .whitespacesAndNewlines)
        page.link = ""
        page.adding += 1
        page.words = page.adding > 1 ? "Adding \(page.adding) pages…" : "Adding that page…"
        Task { @MainActor in
            let reply = await client.scoutingAdd(url: url)
            page.adding = max(0, page.adding - 1)
            if !reply.ok, page.link.isEmpty { page.link = url }
            if reply.ok {
                page.words = reply.started
                    ? "Reading that page now."
                    : (reply.detail.isEmpty ? "Added; it is waiting to start." : reply.detail)
            } else {
                page.words = reply.detail
            }
            onRefresh()
        }
    }

    // MARK: pending pages

    private func pendingRow(_ row: ScoutingPending) -> some View {
        Button {
            if !row.cardId.isEmpty { onOpenCard(row.cardId) }
        } label: {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(row.title.isEmpty ? "Scouting" : row.title)
                    .font(Theme.Text.body.prose(.medium))
                    .foregroundStyle(Theme.text)
                Text("— " + row.line)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.amber)
                Spacer(minLength: 4)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityHint("Opens the card")
    }

    // MARK: the bar

    private var selectionBar: some View {
        let count = page.selection.count
        return HStack(spacing: 10) {
            Button(ScoutingRules.createTitle(count: count, armed: page.armed == .create)) {
                press(.create)
            }
            .buttonStyle(AlarmOutline(variant: .primary))
            .disabled(page.working || !ScoutingRules.createEnabled(count: count))
            .clickable()
            .reportsKeyboardFocus()
            Button(ScoutingRules.deleteTitle(count: count, armed: page.armed == .delete)) {
                press(.delete)
            }
            .buttonStyle(AlarmOutline(color: page.armed == .delete ? Theme.danger : Theme.accent))
            .disabled(page.working)
            .clickable()
            .reportsKeyboardFocus()
            Button("Clear selection") { page.clearSelection() }
                .buttonStyle(AlarmOutline(variant: .quiet))
                .clickable()
                .reportsKeyboardFocus()
            if count > ScoutingRules.maxPlan {
                Text("Plan at most \(ScoutingRules.maxPlan) at a time.")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.amber)
            }
            Spacer(minLength: 0)
        }
    }

    private func press(_ verb: ScoutingPageState.Armed) {
        guard !page.working else { return }
        page.armedSource = nil
        guard page.armed == verb else {
            page.armed = verb
            return
        }
        let keys = page.joinedSelection
        page.armed = nil
        page.working = true
        Task { @MainActor in
            let reply: ScoutingReply
            switch verb {
            case .create: reply = await client.scoutingPlan(keys: keys)
            case .delete: reply = await client.scoutingDelete(keys: keys)
            }
            page.working = false
            if reply.ok {
                switch verb {
                case .create:
                    page.words = reply.refineOk
                        ? "Planning \(reply.created) \(reply.created == 1 ? "idea" : "ideas")."
                        : (reply.detail.isEmpty ? "Filed in Prep." : reply.detail)
                case .delete:
                    page.words = "Deleted \(reply.deleted)."
                }
                page.selection = []
            } else {
                page.words = reply.detail
            }
            onRefresh()
        }
    }

    // MARK: sources and ideas

    /// One scouted page: a heading that folds and unfolds its ideas. Folded
    /// is the default each time the page is entered (`openSources`).
    private func sourceView(_ source: ScoutingSource) -> some View {
        let isOpen = page.openSources.contains(source.id)
        let armed = page.armedSource == source.id
        return VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Button {
                    if isOpen { page.openSources.remove(source.id) }
                    else { page.openSources.insert(source.id) }
                } label: {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Image(systemName: isOpen ? "chevron.down" : "chevron.right")
                            .font(.system(size: 10, weight: .semibold))
                            .foregroundStyle(Theme.faint)
                            .frame(width: 12)
                            .accessibilityHidden(true)
                        VStack(alignment: .leading, spacing: 3) {
                            Text(source.title.isEmpty ? source.host : source.title)
                                .font(Theme.Text.heading.prose(.semibold))
                                .foregroundStyle(Theme.text)
                                .multilineTextAlignment(.leading)
                                .fixedSize(horizontal: false, vertical: true)
                            Text("\(source.host) · \(source.fetched) · \(source.open) open · \(source.planned) planned")
                                .font(Theme.mono(11))
                                .foregroundStyle(Theme.faint)
                        }
                        Spacer(minLength: 0)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityLabel(source.title.isEmpty ? source.host : source.title)
                .accessibilityHint(isOpen ? "Folds this page's ideas" : "Shows this page's ideas")
                if let link = Self.sourceLink(source.url) {
                    Button("Source ↗") { NSWorkspace.shared.open(link) }
                        .buttonStyle(AlarmOutline(variant: .quiet))
                        .clickable()
                        .reportsKeyboardFocus()
                        .accessibilityHint("Opens the article in your browser")
                }
                Button(armed ? "Confirm delete page" : "Delete page") {
                    deletePage(source)
                }
                .buttonStyle(AlarmOutline(color: armed ? Theme.danger : Theme.accent))
                .disabled(page.working || source.ideas.allSatisfy { $0.state != "open" })
                .clickable()
                .reportsKeyboardFocus()
                .accessibilityHint("Deletes every open idea from this page, so the page leaves the list")
            }
            Rectangle().fill(Theme.rule).frame(height: 1)
            if isOpen {
                if !source.inspiration.isEmpty {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("THE BIG PICTURE")
                            .font(Theme.mono(10, weight: .semibold))
                            .foregroundStyle(Theme.faint)
                        Text(source.inspiration)
                            .font(Theme.Text.body.prose())
                            .foregroundStyle(Theme.text)
                            .fixedSize(horizontal: false, vertical: true)
                            .textSelection(.enabled)
                    }
                    .padding(.leading, 20)
                }
                ForEach(source.ideas) { idea in ideaRow(idea) }
            }
        }
    }

    /// The article's own link, only when it is a web address: a link the
    /// daemon recorded is opened in the browser, never anything else.
    static func sourceLink(_ raw: String) -> URL? {
        guard let url = URL(string: raw.trimmingCharacters(in: .whitespacesAndNewlines)),
              let scheme = url.scheme?.lowercased(),
              scheme == "https" || scheme == "http",
              url.host != nil else { return nil }
        return url
    }

    /// Deletes a whole scouted page: every open idea under it, armed and then
    /// confirmed like the bar's Delete. A page with nothing open left drops
    /// out of the list (`docs/scouting.md`, *The record*).
    private func deletePage(_ source: ScoutingSource) {
        guard !page.working else { return }
        guard page.armedSource == source.id else {
            page.armedSource = source.id
            page.armed = nil
            return
        }
        let keys = source.ideas.filter { $0.state == "open" }.map { $0.key }
        page.armedSource = nil
        guard !keys.isEmpty else { return }
        page.working = true
        Task { @MainActor in
            let reply = await client.scoutingDelete(keys: keys.joined(separator: ","))
            page.working = false
            if reply.ok {
                page.words = "Deleted the page and its \(reply.deleted) \(reply.deleted == 1 ? "idea" : "ideas")."
                page.selection.subtract(keys)
            } else {
                page.words = reply.detail
            }
            onRefresh()
        }
    }

    private func ideaRow(_ idea: ScoutingIdea) -> some View {
        let ticked = page.selection.contains(idea.key)
        return VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                if ScoutingRules.selectable(state: idea.state) {
                    Button { page.toggle(idea.key) } label: {
                        Image(systemName: ticked ? "checkmark.square.fill" : "square")
                            .foregroundStyle(ticked ? Theme.accent : Theme.dim)
                    }
                    .buttonStyle(.plain)
                    .clickable()
                    .reportsKeyboardFocus()
                    .accessibilityLabel(ticked ? "Untick \(idea.title)" : "Tick \(idea.title)")
                }
                Text(String(format: "%02d", idea.rank))
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.faint)
                if idea.bar == "must" {
                    Text("MUST-STEAL")
                        .font(Theme.mono(10, weight: .semibold))
                        .foregroundStyle(Theme.accent)
                }
                Text(ScoutingRules.priorityWord(idea.priority))
                    .font(Theme.mono(10, weight: .semibold))
                    .foregroundStyle(idea.priority == "high" ? Theme.amber : Theme.muted)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .overlay(RoundedRectangle(cornerRadius: 3)
                        .stroke(idea.priority == "high" ? Theme.amber : Theme.control,
                                lineWidth: 1))
                if !ScoutingRules.kindWord(idea.kind).isEmpty {
                    Text(ScoutingRules.kindWord(idea.kind))
                        .font(Theme.mono(10, weight: .semibold))
                        .foregroundStyle(idea.kind == "direction" ? Theme.accent : Theme.muted)
                }
                Text(idea.title)
                    .font(Theme.Text.body.prose(.medium))
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 6)
                if !idea.effort.isEmpty {
                    Text("effort " + idea.effort)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                }
            }
            Text(idea.summary)
                .font(Theme.Text.body.prose())
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
            if idea.state == "planned" {
                Button {
                    if !idea.cardId.isEmpty { onOpenCard(idea.cardId) }
                } label: {
                    Text("PLANNED ⌗ " + idea.cardLine)
                        .font(Theme.mono(10, weight: .semibold))
                        .foregroundStyle(Theme.phosphor)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .overlay(RoundedRectangle(cornerRadius: 3)
                            .stroke(Theme.control, lineWidth: 1))
                }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityHint("Opens the card")
            }
            if idea.state == "open" { ideaVerbs(idea) }
            disclosure(idea)
        }
    }

    /// One idea's own presses, without ticking it first.
    private func ideaVerbs(_ idea: ScoutingIdea) -> some View {
        HStack(spacing: 8) {
            Button("Write the plan") { decide(idea, plan: true) }
                .buttonStyle(AlarmOutline(color: Theme.accent))
                .disabled(page.working)
                .clickable()
                .reportsKeyboardFocus()
                .accessibilityLabel("Write the plan for \(idea.title)")
            Button("Not for us") { decide(idea, plan: false) }
                .buttonStyle(AlarmOutline(variant: .quiet))
                .disabled(page.working)
                .clickable()
                .reportsKeyboardFocus()
                .accessibilityLabel("Not for us: \(idea.title)")
            if let link = Self.sourceLink(idea.url) {
                Button("Source ↗") { NSWorkspace.shared.open(link) }
                    .buttonStyle(AlarmOutline(variant: .quiet))
                    .clickable()
                    .reportsKeyboardFocus()
                    .accessibilityLabel("Open the source: \(idea.sourceTitle)")
            }
        }
    }

    private func decide(_ idea: ScoutingIdea, plan: Bool) {
        guard !page.working else { return }
        page.armed = nil
        page.armedSource = nil
        page.working = true
        Task { @MainActor in
            let reply = plan ? await client.scoutingPlan(keys: idea.key)
                             : await client.scoutingDelete(keys: idea.key)
            page.working = false
            if !reply.ok {
                page.words = reply.detail
            } else if !plan {
                page.words = "Dropped: \(idea.title)"
            } else {
                page.words = reply.refineOk
                    ? "Writing the plan for \(idea.title). It lands in Backlog."
                    : (reply.detail.isEmpty ? "Filed in Prep." : reply.detail)
            }
            onRefresh()
        }
    }

    @ViewBuilder
    private func disclosure(_ idea: ScoutingIdea) -> some View {
        let open = page.expanded.contains(idea.key)
        Button { page.toggleExpanded(idea.key) } label: {
            Text(open ? "▾ Hide steps" : "▸ Steps")
                .font(Theme.mono(10))
                .foregroundStyle(Theme.dim)
        }
        .buttonStyle(.plain)
        .clickable()
        .reportsKeyboardFocus()
        if open {
            VStack(alignment: .leading, spacing: 4) {
                ForEach(Array(idea.insights.enumerated()), id: \.offset) { _, line in
                    Text("• " + line)
                        .font(Theme.Text.body.prose())
                        .foregroundStyle(Theme.text)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !idea.touches.isEmpty {
                    Text("Touches: " + idea.touches.joined(separator: ", "))
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !idea.evidence.isEmpty {
                    Text("Evidence: " + idea.evidence)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(.leading, 12)
        }
    }
}
