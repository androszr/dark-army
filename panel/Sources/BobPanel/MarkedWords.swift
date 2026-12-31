import AppKit

/// Whether Copy would take words from whoever has the keyboard: a chat
/// message's marks or range, or any selectable text's.
@MainActor
enum MarkedWords {
    /// The question AppKit's validation is asked.
    private final class CopyItem: NSObject, NSValidatedUserInterfaceItem {
        var action: Selector? { #selector(NSText.copy(_:)) }
        var tag: Int { 0 }
    }

    /// Asks the first responder alone, never its chain.
    static func held(in window: NSWindow?) -> Bool {
        guard let first = window?.firstResponder,
              first.responds(to: #selector(NSText.copy(_:))) else { return false }
        if let judge = first as? NSUserInterfaceValidations {
            return judge.validateUserInterfaceItem(CopyItem())
        }
        // SwiftUI's selectable text validates nothing: ask it to write its
        // words to a pasteboard of its own, never the person's.
        guard let requestor = (first.validRequestor(forSendType: .string, returnType: nil)
                               as? NSServicesMenuRequestor) else { return false }
        let scratch = NSPasteboard.withUniqueName()
        defer { scratch.releaseGlobally() }
        return requestor.writeSelection?(to: scratch, types: [.string]) ?? false
    }
}
