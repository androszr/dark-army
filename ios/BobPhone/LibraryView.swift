import SwiftUI

/// The Library: plans, scout reports and project notes in one place, plans
/// first, the ones waiting for the person on top
/// (`docs/phone-contract.md`, *The Library*). Each part reads itself when it
/// appears, on a pull and while it shows; never on the poll or the
/// background refresh.
struct LibraryView: View {
    enum Part: String, CaseIterable { case plans, reports, notes }

    @ObservedObject var client: PhoneClient
    /// Only this project's, named under the title.
    let project: String
    /// That project's folder, "" with no project.
    let root: String
    @Environment(\.dismiss) private var dismiss
    @ObservedObject private var router = PhoneRouter.shared
    @State private var part: String
    /// Handed for a picture.
    private let plans: Fetched<PlanIndex>?
    private let reports: Fetched<ScoutReportIndex>?

    init(client: PhoneClient, part: Part = .plans, project: String = "",
         root: String = "", plans: Fetched<PlanIndex>? = nil, reports: Fetched<ScoutReportIndex>? = nil) {
        self.client = client
        self.project = project
        self.root = root
        self.plans = plans
        self.reports = reports
        _part = State(initialValue: part.rawValue)
    }

    private var served: [Part] {
        let board = client.snapshot.board
        return Part.allCases.filter {
            switch $0 {
            case .plans: return board.plansSupported
            case .reports: return board.scoutReportsSupported
            case .notes: return board.knowledgeSupported
            }
        }
    }

    private var shown: Part {
        let wanted = Part(rawValue: part) ?? .plans
        return served.contains(wanted) ? wanted : (served.first ?? .plans)
    }

    private var overlayWord: String? {
        switch shown {
        case .plans: return nil
        case .reports: return "library_reports"
        case .notes: return "library_notes"
        }
    }

    var body: some View {
        VStack(spacing: 0) {
            if served.count > 1 {
                LookSegments(items: served.map { ($0.rawValue, Self.title($0)) },
                             choice: Binding(get: { shown.rawValue }, set: { part = $0 }))
                    .padding(.horizontal, Look.Size.edge)
            }
            switch shown {
            case .plans:
                PlansView(client: client, project: project, root: root, fetched: plans)
            case .reports: ScoutReportsView(client: client, project: project, fetched: reports)
            case .notes: LibraryNotesView(client: client, project: project, root: root)
            }
        }
        .accessibilityElement(children: .contain)
        .background(Look.canvas)
        .lookBars(top: {
            LookTopBar(lead: .back { dismiss() }, title: "Library",
                       detail: project.isEmpty ? nil : project,
                       buttons: [LookBarButton(id: "search", symbol: "magnifyingglass",
                                               label: "Search") {
                           PhoneRouter.shared.go(.search)
                       }])
        }, bottom: { EmptyView() })
        .toolbar(.hidden, for: .navigationBar)
        .decryptSurface("LibraryView")
        .onAppear { takeAsked(); count(overlayWord) }
        .onDisappear { drop(overlayWord) }
        .onChange(of: overlayWord) { old, new in drop(old); count(new) }
        // A turn later: a link to a page under Your Mac names its part in the
        // same slot, and `takeLanding` has to read it first.
        .onChange(of: router.libraryAsk) { _, _ in Task { @MainActor in takeAsked() } }
    }

    /// A link that named a part. It means the Menu's Library, never one
    /// opened from a project's page.
    private func takeAsked() {
        guard project.isEmpty else { return }
        if let asked = router.takeLibraryPart() { part = asked }
    }

    private func count(_ word: String?) {
        if let word { PhoneAnalytics.shared.pushOverlay(word) }
    }

    private func drop(_ word: String?) {
        if let word { PhoneAnalytics.shared.popOverlay(word) }
    }

    static func title(_ part: Part) -> String {
        switch part {
        case .plans: return "Plans"
        case .reports: return "Reports"
        case .notes: return "Notes"
        }
    }
}

/// The Library's Notes part: the enrolled projects, the chosen one first. A
/// row opens what agents should know about it.
struct LibraryNotesView: View {
    @ObservedObject var client: PhoneClient
    let project: String
    let root: String
    @EnvironmentObject private var choice: PhoneProjectChoice
    @State private var opened: String?

    private var rows: [EnrolledProject] {
        let chosen = choice.active(board: client.snapshot.board)
        // One project's notes are matched by folder: the two lists may word
        // a name differently.
        let all = client.snapshot.enrollment.enrolled.filter {
            project.isEmpty || (root.isEmpty ? Self.name($0) == project : $0.root == root)
        }
        return all.filter { Self.name($0) == chosen } + all.filter { Self.name($0) != chosen }
    }

    static func name(_ item: EnrolledProject) -> String {
        item.label.isEmpty ? (item.root as NSString).lastPathComponent : item.label
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                if rows.isEmpty {
                    LookEmptyPage(symbol: "note.text", title: "No notes yet",
                                  detail: "No project is enrolled on your Mac.")
                        .frame(minHeight: 280)
                } else {
                    LookCard {
                        VStack(spacing: 0) {
                            ForEach(rows) { item in
                                LookRow(symbol: "note.text", title: Self.name(item),
                                        detail: "What agents should know") {
                                    opened = item.root
                                }
                            }
                        }
                    }
                }
            }
            .padding(Look.Size.edge)
        }
        .navigationDestination(item: $opened) { root in
            KnowledgeView(client: client, root: root,
                          name: rows.first { $0.root == root }.map(Self.name) ?? "")
        }
    }
}
