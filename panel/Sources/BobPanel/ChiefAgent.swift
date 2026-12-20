import AppKit
import SwiftUI

/// **Bob, the Chief Agent** (`plans/2026-12-20-chief-agent.md`): the
/// one conversation the person delegates through. He is a Lead Agents
/// tab of his own kind (`MissionTab.chief`), opened by the rail's top tile
/// (`ProjectRail.chiefTile`, `DaemonClient.chiefOpen`). Every word a person
/// reads about him lives here: the persona's name may stand only in the
/// closed list of files `test_product_name.py` keeps.
enum ChiefAgent {
    static let persona = "Bob"
    static let role = "Chief Agent"
    static let title = "Bob \u{2014} Chief Agent"
    /// The rail tile's icon, in the idiom of Lead Agents' and Support
    /// Agents' doors; his portrait is for his rows, never the rail.
    static let railSymbol = "crown"
    /// The rail tile's two-line caption.
    static let caption = "chief\nagent"
    static let help = "Bob, your Chief Agent \u{2014} delegate everything through him"
    static let openHint = "Opens your conversation with Bob, the Chief Agent"
    static let closeHint = "Closes Bob's conversation and shows the board"
    static let refusedTitle = "Could not open Bob"
    static let refusedNote = "Dark Army refused to open the Chief Agent."

    static func accessibilityLabel(needsYou: Int) -> String {
        needsYou > 0
            ? "Bob, Chief Agent, \(needsYou) need\(needsYou == 1 ? "s" : "") you"
            : "Bob, Chief Agent"
    }

    /// His portrait, the brand folder's `chief-agent.png`
    /// (`tools/chief_portrait_bake.py`), through the cast's own cache.
    static var portrait: NSImage? { Cast.portrait("chief") }
}
