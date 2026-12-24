import Combine
import Foundation
import SwiftUI

/// The one project choice every phone tab reads (1 Dec 2026): Fleet, Board,
/// Worktrees, Terminals and Review used to keep five of their own, so a
/// project picked on one was never the project on the next. The names are the
/// board's open projects (`Board.projects`, the Mac rail's own list) on every
/// tab; a stored name the Mac no longer lists resolves to ALL on **read**, and
/// `sync(board:)` only forgets it.
///
/// The choice is kept across a relaunch under one `UserDefaults` key. It is
/// not part of the saved place. The second press on the chosen chip sets
/// `open`, which the tab in front turns into a push of the project screen
/// (`ProjectScreen`) — keyed `(tab, name)` so only that tab's stack pushes.
@MainActor
final class PhoneProjectChoice: ObservableObject {
    static let storeKey = "project.shared"

    /// The stored choice; `""` is ALL.
    @Published var name: String {
        didSet { defaults.set(name, forKey: Self.storeKey) }
    }
    /// Memory only: the project screen waiting to be pushed, **one slot per
    /// tab** (tab to project), so opening one on a second tab never pops the
    /// first tab's.
    @Published var open: [PhoneTab: String] = [:]
    /// Roots pressed on the + or Hide and not yet reported by the board,
    /// each with the state the press asked for (`true` is shown). Held the
    /// way `PipelineView` holds a pressed preference.
    @Published var settlingProjects: [String: Bool] = [:]
    /// The Mac's refusal of the last show or hide, in its own words, drawn
    /// under the strip and under Hide from the list. Cleared on the next press.
    @Published private(set) var refusalText = ""
    /// The surface whose press raised it (`PhoneTab.rawValue` for a strip's +,
    /// `project:<name>` for the screen's Hide): drawn only there.
    @Published private(set) var refusalSurface = ""

    /// The refusal to draw on `surface`, `""` anywhere else.
    func refusal(on surface: String) -> String {
        refusalSurface == surface ? refusalText : ""
    }

    /// A tab change retires the last refusal.
    func clearRefusal() {
        refusalText = ""
        refusalSurface = ""
    }

    private let defaults: UserDefaults
    /// The roots the board listed (shown and addable) at the last `sync`: a
    /// change in them retires the last refusal.
    private var lastListed: Set<String>?

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        self.name = defaults.string(forKey: Self.storeKey) ?? ""
    }

    /// The strip's names: the board's open projects, on every tab.
    func names(board: Board) -> [String] {
        BoardProjects.names(open: board.projects.map(\.name))
    }

    /// What is actually shown. Resolved on every read, so the first body
    /// pass after a relaunch already agrees with the Mac's list.
    func active(board: Board) -> String {
        guard !name.isEmpty else { return name }
        return Rules.resolve(selected: name, names: names(board: board),
                             heard: board.available)
    }

    /// The one write-back: forget a name the board no longer lists, and drop
    /// every settling root the board now reports as the press asked.
    func sync(board: Board) {
        let next = active(board: board)
        if next != name { name = next }
        let everyRoot = Set(board.projects.map(\.root) + board.addableProjects.map(\.root))
        if let before = lastListed, before != everyRoot { clearRefusal() }
        lastListed = everyRoot
        guard !settlingProjects.isEmpty else { return }
        let listed = Set(board.projects.map(\.root))
        var kept: [String: Bool] = [:]
        for (root, wantShown) in settlingProjects
        where !Rules.settled(wantShown: wantShown, listed: listed.contains(root)) {
            kept[root] = wantShown
        }
        if kept != settlingProjects { settlingProjects = kept }
    }

    /// A chip press: a new name is the choice on every tab; the chosen one
    /// pressed again asks `tab` to push its screen.
    func handle(_ press: ProjectChipFacts.Press, on tab: PhoneTab) {
        switch press {
        case .choose(let chosen):
            if name != chosen { name = chosen }
        case .open(let chosen):
            open[tab] = chosen
        }
    }

    /// Push a named project's screen on `tab`'s stack — the second press on a
    /// chosen chip, made from elsewhere (a Needs you entry about a paused
    /// project). The same `open` slot `binding(for:)` reads, so the tab's
    /// own destination does the push; the shared choice is left as it was.
    func push(project name: String, on tab: PhoneTab) {
        guard !name.isEmpty else { return }
        open[tab] = name
    }

    /// The push's binding for one tab: it reads a project name only when the
    /// press was made on that tab.
    func binding(for tab: PhoneTab) -> Binding<String?> {
        Binding(
            get: { [weak self] in self?.open[tab] },
            set: { [weak self] value in
                if value == nil { self?.open[tab] = nil }
            })
    }

    /// A pressed show or hide, held until the board reports it.
    func settle(root: String, wantShown: Bool) {
        settlingProjects[root] = wantShown
    }

    /// A refusal: nothing is pending any more.
    func unsettle(root: String) {
        settlingProjects[root] = nil
    }

    /// The pairing's end takes the choice with it.
    func forget() {
        name = ""
        open = [:]
        settlingProjects = [:]
        clearRefusal()
    }

    /// Send a show or a hide through `post`, hold it until the board reports
    /// it, and keep the Mac's refusal in words. Never banked: it is a press
    /// made at the screen or not at all.
    func send(root: String, show: Bool, client: PhoneClient, surface: String) {
        guard !root.isEmpty, settlingProjects[root] == nil else { return }
        clearRefusal()
        settle(root: root, wantShown: show)
        Task { @MainActor in
            let result = await client.post(
                action: show ? PhoneActions.boardProjectShow
                    : PhoneActions.boardProjectHide,
                fields: ["root": root])
            if !result.ok {
                unsettle(root: root)
                refusalText = result.detail
                refusalSurface = surface
            }
        }
    }

    /// The held Hide of the project's own page: the same verb, sent through
    /// `enqueueHeld` once its five seconds are over, settled and refused the
    /// same way.
    func sendHeldHide(root: String, client: PhoneClient, surface: String) {
        guard !root.isEmpty, settlingProjects[root] == nil else { return }
        clearRefusal()
        settle(root: root, wantShown: false)
        let result = client.enqueueHeld(action: PhoneActions.boardProjectHide,
                                        fields: ["root": root], scope: surface)
        if !result.ok { refused(root: root, surface: surface, detail: result.detail) }
    }

    /// The Mac did not take a show or a hide.
    func refused(root: String, surface: String, detail: String) {
        unsettle(root: root)
        refusalText = detail
        refusalSurface = surface
    }

    /// The pure core, Foundation only, so a `swiftc` probe can compile it
    /// beside `FleetProjects` alone.
    enum Rules {
        /// `FleetProjects.resolve`, the one resolution step: ALL always,
        /// a listed name kept, a name gone forgotten, and offline kept.
        static func resolve(selected: String, names: [String], heard: Bool) -> String {
            FleetProjects.resolve(selected: selected, in: names, heard: heard)
        }

        /// A pressed show or hide is settled once the board lists the root
        /// the way the press asked.
        static func settled(wantShown: Bool, listed: Bool) -> Bool {
            wantShown == listed
        }

        /// The root a strip chip's long-press Hide acts on: the first listed
        /// project of that name, as the strip itself keeps the first. Nil
        /// for ALL (`""`) or a name the board no longer lists.
        static func hideRoot(name: String, listed: [(name: String, root: String)]) -> String? {
            guard !name.isEmpty else { return nil }
            return listed.first(where: { $0.name == name && !$0.root.isEmpty })?.root
        }
    }
}

/// What the strip draws for the show side, in one place so Fleet, Board and
/// Worktrees agree: the + only where the Mac says it honours the pair.
@MainActor
enum PhoneProjectShow {
    static func addable(board: Board, choice: PhoneProjectChoice) -> [BoardProject] {
        guard board.projectShowWritable else { return [] }
        return board.addableProjects.filter { choice.settlingProjects[$0.root] == nil }
    }

    static func onShow(board: Board, client: PhoneClient,
                       choice: PhoneProjectChoice, surface: String) -> ((BoardProject) -> Void)? {
        guard board.projectShowWritable else { return nil }
        return { [weak client, weak choice] project in
            guard let client, let choice else { return }
            choice.send(root: project.root, show: true, client: client, surface: surface)
        }
    }
}

extension PhoneProjectShow {
    /// The strip chip's long-press **Hide from the list** (6 Dec 2026): the
    /// same `board_project_hide` the project screen's armed Hide sends, so a
    /// hidden project leaves the strip here and the rail on the Mac, and
    /// comes back only from the + menu. Nil where the Mac does not honour
    /// the pair, so the chip grows no inert menu.
    static func onHide(board: Board, client: PhoneClient,
                       choice: PhoneProjectChoice, surface: String) -> ((String) -> Void)? {
        guard board.projectShowWritable else { return nil }
        let listed = board.projects.map { (name: $0.name, root: $0.root) }
        return { [weak client, weak choice] name in
            guard let client, let choice,
                  let root = PhoneProjectChoice.Rules.hideRoot(name: name, listed: listed)
            else { return }
            choice.send(root: root, show: false, client: client, surface: surface)
        }
    }
}

/// The + at the end of the project strip: a menu of the hidden projects,
/// drawn only where the Mac says it honours the show (`onShow` is nil
/// otherwise). Kept beside the shared choice rather than in the strip's file,
/// which draws no acting control of its own.
struct PhoneProjectPlus: View {
    let addable: [BoardProject]
    let onShow: ((BoardProject) -> Void)?

    var body: some View {
        if let onShow, !addable.isEmpty {
            Menu {
                ForEach(addable) { project in
                    DecryptButton(project.name) { onShow(project) }
                }
            } label: {
                Text("+")
                    .font(Theme.mono(14, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                    .padding(.horizontal, 12)
                    .frame(minWidth: 44, minHeight: 44)
                    .overlay(Rectangle().stroke(Theme.control))
                    .contentShape(Rectangle())
            }
            .accessibilityLabel("Show another project on the list")
        }
    }
}

/// The long-press menu on one named strip chip: **Hide from the list**,
/// applied only where there is a hide to offer, so ALL and an older Mac's
/// strip keep a plain press with no empty menu behind it. Here, not in
/// FleetView.swift, which draws no acting control (`QUIET_VIEWS`).
struct ProjectChipHideMenu: ViewModifier {
    let name: String
    let onHide: ((String) -> Void)?

    func body(content: Content) -> some View {
        if let onHide, !name.isEmpty {
            content.contextMenu {
                DecryptButton(role: .destructive, action: { onHide(name) }) {
                    Label("Hide \(name) from the list", systemImage: "eye.slash")
                }
                Text("Bring it back with + at the end of the strip")
            }
        } else {
            content
        }
    }
}
