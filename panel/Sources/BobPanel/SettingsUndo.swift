import SwiftUI

/// The five seconds after a changed setting. The setting is **already sent**:
/// nothing is held here, and Undo is a second send of the old value. Its own
/// `LookPresses`, never `shared`, whose held send does nothing — so letting the
/// time run out, a second change and a closed window all keep the new value.
@MainActor
final class SettingsUndo: ObservableObject {
    let presses: LookPresses
    private var revert: (@MainActor () -> Void)?

    init(presses: LookPresses? = nil) {
        self.presses = presses ?? LookPresses()
    }

    /// `id` names the row and what was done to it.
    func offer(id: String, words: String, revert: @escaping @MainActor () -> Void) {
        self.revert = revert
        presses.press(id: id, words: words, counts: .other, send: {})
    }

    var isOffered: Bool { presses.current != nil }

    /// Takes the change back, if it is still offered.
    func undo() {
        guard presses.current != nil, let revert else { return }
        self.revert = nil
        presses.undo()
        revert()
    }

    /// The offer goes and the change stays.
    func keep() {
        revert = nil
        presses.flush()
    }
}

/// The toast in the Settings window: a changed setting's offer, or the press
/// being held (an alert's **That was me**), whichever is newer.
struct SettingsUndoToast: View {
    @ObservedObject var undo: SettingsUndo
    @ObservedObject var presses: LookPresses
    @ObservedObject var held: LookPresses

    init(undo: SettingsUndo, held: LookPresses) {
        self.undo = undo
        self.presses = undo.presses
        self.held = held
    }

    private var heldHere: LookPresses.Press? {
        guard held.toastHost == LookPresses.settingsHost, let press = held.current,
              presses.current.map({ $0.since <= press.since }) ?? true else { return nil }
        return press
    }

    var body: some View {
        if let press = heldHere {
            LookUndoToast(press: press, seconds: held.seconds,
                          emptyFieldUndoes: true) { held.undo() }
                .padding(.bottom, 14)
        } else if let press = presses.current {
            LookUndoToast(press: press, seconds: presses.seconds,
                          emptyFieldUndoes: true) { undo.undo() }
                .padding(.bottom, 14)
        }
    }
}
