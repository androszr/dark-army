import Combine
import SwiftUI

/// The few `BoardState` fields the window's top views read — the caret's
/// whereabouts, the project choice, density, whether epics are shown, the order inside a column and the refusal words — as their
/// own small observable object. `PanelView`, the inbox, the project rail and
/// the brand bar observe this instead of the whole `BoardState` (some forty
/// `@Published` fields), so a board search keystroke or a drag hover redraws
/// the board and not the window (`plans/2026-12-05-panel-redraw-speed.md`,
/// item 4). Owned by `BoardState` (`panelMirror`). Each field is deduped, and
/// every subscriber takes the published value, never the property: `@Published`
/// fires on willSet.
@MainActor
final class BoardPanelMirror: ObservableObject {
    @Published private(set) var searchFocused: Bool
    @Published private(set) var switcherFocused: String?
    @Published private(set) var projectFilter: Set<String>
    @Published private(set) var compactCards: Bool
    @Published private(set) var showsEpics: Bool
    @Published private(set) var sort: BoardSort
    @Published private(set) var sortTurned: Bool
    @Published private(set) var refusals: [String: String]
    private var bag: Set<AnyCancellable> = []

    init(board: BoardState) {
        searchFocused = board.searchFocused
        switcherFocused = board.switcherFocused
        projectFilter = board.projectFilter
        compactCards = board.compactCards
        showsEpics = board.showsEpics
        sort = board.sort
        sortTurned = board.sortTurned
        refusals = board.refusals
        board.$searchFocused.removeDuplicates().dropFirst()
            .sink { [weak self] in self?.searchFocused = $0 }.store(in: &bag)
        board.$switcherFocused.removeDuplicates().dropFirst()
            .sink { [weak self] in self?.switcherFocused = $0 }.store(in: &bag)
        board.$projectFilter.removeDuplicates().dropFirst()
            .sink { [weak self] in self?.projectFilter = $0 }.store(in: &bag)
        board.$compactCards.removeDuplicates().dropFirst()
            .sink { [weak self] in self?.compactCards = $0 }.store(in: &bag)
        board.$showsEpics.removeDuplicates().dropFirst()
            .sink { [weak self] in self?.showsEpics = $0 }.store(in: &bag)
        board.$sort.removeDuplicates().dropFirst()
            .sink { [weak self] in self?.sort = $0 }.store(in: &bag)
        board.$sortTurned.removeDuplicates().dropFirst()
            .sink { [weak self] in self?.sortTurned = $0 }.store(in: &bag)
        board.$refusals.removeDuplicates().dropFirst()
            .sink { [weak self] in self?.refusals = $0 }.store(in: &bag)
    }
}
