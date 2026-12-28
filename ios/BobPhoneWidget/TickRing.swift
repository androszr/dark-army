import Foundation

/// Pure arithmetic for the Lock Screen circular tile: the centre
/// number/caption and the spoken sentence. Foundation only so the Mac host
/// can compile and run it under `swiftc`.
enum TickRing {
    struct Centre {
        let text: String
        let caption: String
        let waiting: Bool
    }

    static func centre(needsYou: Int, working: Int, stale: Bool) -> Centre {
        let needs = max(0, needsYou)
        let work = max(0, working)
        let live = needs + work
        let text: String
        var caption: String
        let waiting: Bool
        if live == 0 {
            // Nothing to count: the view draws the mask instead.
            text = ""
            caption = "IDLE"
            waiting = false
        } else if needs > 0 {
            text = "\(needs)"
            caption = "NEEDS"
            waiting = true
        } else {
            text = "\(work)"
            caption = "WORK"
            waiting = false
        }
        if stale {
            caption.append("?")
        }
        return Centre(text: text, caption: caption, waiting: waiting)
    }

    static func spoken(needsYou: Int, working: Int, stale: Bool) -> String {
        let needs = max(0, needsYou)
        let work = max(0, working)
        let live = needs + work
        let sentence: String
        if live == 0 {
            sentence = "no agents running"
        } else if needs > 0 {
            sentence = "\(needs) need you, \(work) working"
        } else {
            sentence = "nobody needs you, \(work) working"
        }
        if stale {
            return sentence + ", last heard from the Mac a while ago"
        }
        return sentence
    }
}
