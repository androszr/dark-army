import Foundation

/// Whether the Chief Agent's column is open, for each place. The default is
/// "is this the Dashboard"; `chief_column_flips` holds the places a person
/// reversed. Foundation only.
struct ChiefColumnState: Equatable {
    static let key = "chief_column_flips"

    private(set) var flips: Set<WindowPlace>
    /// The floating column's own switch. Never saved, closed until pressed.
    var overlayOpen = false

    init(flips: Set<WindowPlace> = []) {
        self.flips = flips
    }

    /// From what was saved. `saved` is the raw value under `key` (nil when
    /// absent); `oldHidden` is the retired `fleet_rail_hidden`. Absent means
    /// "ask the old key": a hidden rail counts as a flip on the Dashboard. A
    /// value of the wrong shape is read as absent, and an unknown place is
    /// dropped.
    static func stored(saved: Any?, oldHidden: Bool) -> ChiefColumnState {
        guard let list = saved as? [String] else {
            return ChiefColumnState(flips: oldHidden ? [.dashboard] : [])
        }
        return ChiefColumnState(flips: Set(list.compactMap(WindowPlace.init(rawValue:))))
    }

    /// What is written: every flip, in the places' order. An empty list is
    /// written, because absence means "ask the old key".
    var written: [String] {
        WindowPlace.allCases.filter(flips.contains).map(\.rawValue)
    }

    static func defaultOpen(_ place: WindowPlace) -> Bool { place == .dashboard }

    /// Whether the docked column is drawn on `place`.
    func isOpen(_ place: WindowPlace) -> Bool {
        Self.defaultOpen(place) != flips.contains(place)
    }

    /// Whether any column is on screen, docked or floating.
    func shown(_ place: WindowPlace, overlay: Bool) -> Bool {
        overlay ? overlayOpen : isOpen(place)
    }

    /// The toolbar's button and ⌥⌘0. As an overlay only the floating switch
    /// moves; docked, the place's own choice is reversed.
    mutating func toggle(_ place: WindowPlace, overlay: Bool) {
        if overlay {
            overlayOpen.toggle()
        } else if flips.contains(place) {
            flips.remove(place)
        } else {
            flips.insert(place)
        }
    }
}
