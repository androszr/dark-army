import Combine
import Foundation

/// Decides when Mission Control's open request opens Settings. The rule is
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
