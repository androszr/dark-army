import AppKit

/// The number on Dark Army's Dock icon: how many things need you, the
/// menu-bar strip's own figure (the daemon's `needs_you_snapshot()`). The menu bar pushes it over stdin (`badge`, and the context
/// push's `dock_badge`), so it stays current while the window is hidden and
/// the SSE client is stopped; it is never read off `snapshot`. Pure apart from
/// `apply`, the **only** writer of the Dock tile's badge in the panel.
enum DockBadge {
    /// The words on the tile: none at zero or below, the number up to 99,
    /// `99+` above.
    static func label(_ count: Int) -> String? {
        guard count > 0 else { return nil }
        return count > 99 ? "99+" : "\(count)"
    }

    /// A stdin value as a count. `JSONSerialization` boxes numbers as
    /// `NSNumber`; anything that is not a number is no count at all.
    static func count(from value: Any?) -> Int? {
        if let number = value as? NSNumber {
            // A JSON `true` is an NSNumber too; a bool is not a count.
            if CFGetTypeID(number) == CFBooleanGetTypeID() { return nil }
            let double = number.doubleValue
            guard double.isFinite else { return nil }
            return Int(max(min(double, Double(Int32.max)), Double(Int32.min)))
        }
        if let int = value as? Int { return int }
        if let double = value as? Double, double.isFinite {
            return Int(max(min(double, Double(Int32.max)), Double(Int32.min)))
        }
        return nil
    }

    /// Put the count on the Dock tile, clearing it at zero. True when it moved.
    @MainActor @discardableResult
    static func apply(_ count: Int) -> Bool {
        let label = label(count)
        guard NSApp.dockTile.badgeLabel != label else { return false }
        NSApp.dockTile.badgeLabel = label
        return true
    }
}
