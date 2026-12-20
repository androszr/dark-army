import Combine
import Foundation

/// Decides when Lead Agents' open request opens Settings. The rule is
/// pure so a test can drive it: the **first** frame after launch records the
/// serial and acts on nothing (the attach frame replays the last request), and
/// a later serial that increases and was stamped within `freshSeconds` acts.
struct SettingsOpenWatcherRule: Equatable {
    static let freshSeconds: Double = 30

    private(set) var seenSerial: Int?

    /// The row id to open for this frame, or nil.
    mutating func rowToOpen(_ open: SettingOpenRequest, now: Double) -> String? {
        guard let seen = seenSerial else {
            seenSerial = open.serial
            return nil
        }
        guard open.serial > seen else { return nil }
        seenSerial = open.serial
        guard !open.rowId.isEmpty, now - open.at <= Self.freshSeconds else {
            return nil
        }
        return open.rowId
    }
}

/// Watches `snapshot.settingAsks.open` and posts `.panelOpenSettingsRow`. A
/// slim frame that carried the section forward repeats the serial it already
/// holds, which is never an increase.
@MainActor
final class SettingsOpenWatcher {
    private var rule = SettingsOpenWatcherRule()
    private var sink: AnyCancellable?

    init(client: DaemonClient) {
        sink = client.$snapshot.sink { [weak self] snapshot in
            MainActor.assumeIsolated {
                self?.apply(snapshot.settingAsks)
            }
        }
    }

    private func apply(_ asks: SettingAsksSection) {
        // Before the first real frame the section is the default one: the
        // first frame that states it is the one the rule records.
        guard asks.available else { return }
        guard let row = rule.rowToOpen(asks.open,
                                       now: Date().timeIntervalSince1970) else {
            return
        }
        NotificationCenter.default.post(name: .panelOpenSettingsRow, object: row)
    }
}

/// Decides when a row pressed on a Chief Agent hand-off is pressed here:
/// `SettingsOpenWatcherRule`'s rule exactly — the first frame records the
/// serial and acts on nothing, a later, increasing and fresh serial acts.
struct SettingsPressWatcherRule: Equatable {
    private(set) var seenSerial: Int?

    mutating func rowToPress(_ press: SettingPressRequest,
                             now: Double) -> SettingPressRequest? {
        guard let seen = seenSerial else {
            seenSerial = press.serial
            return nil
        }
        guard press.serial > seen else { return nil }
        seenSerial = press.serial
        guard !press.rowId.isEmpty,
              now - press.at <= SettingsOpenWatcherRule.freshSeconds else {
            return nil
        }
        return press
    }
}

/// Watches `snapshot.settingAsks.press` and presses the row through
/// `SettingsActions.pressRow`, the row's own code: the same verb the
/// person's click runs, arming included.
@MainActor
final class SettingsPressWatcher {
    private var rule = SettingsPressWatcherRule()
    private var sink: AnyCancellable?
    private let actions: SettingsActions

    init(client: DaemonClient, actions: SettingsActions) {
        self.actions = actions
        sink = client.$snapshot.sink { [weak self] snapshot in
            MainActor.assumeIsolated {
                self?.apply(snapshot.settingAsks)
            }
        }
    }

    private func apply(_ asks: SettingAsksSection) {
        guard asks.available else { return }
        guard let press = rule.rowToPress(asks.press,
                                          now: Date().timeIntervalSince1970) else {
            return
        }
        let wanted: Bool? = press.wanted == "on" ? true
            : press.wanted == "off" ? false : nil
        let pressed = actions.pressRow(id: press.rowId, wanted: wanted)
        Trace.log("handoff setting press \(pressed ? "ran" : "found no row")")
    }
}
