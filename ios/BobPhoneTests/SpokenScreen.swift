import Foundation

/// SwiftUI draws its accessibility tree only when something on the phone asks
/// for it, and on a new simulator (CI's, or `simulator-own`'s) nothing does,
/// so a test that reads labels finds none. This is the switch the UI test
/// runner itself throws; it is put back after each test.
enum SpokenScreen {
    private static func symbol(_ name: String) -> UnsafeMutableRawPointer? {
        dlopen("/usr/lib/libAccessibility.dylib", RTLD_NOW).flatMap { dlsym($0, name) }
    }

    /// Short turns of the run loop until `done` holds, ten seconds at most.
    /// It asserts nothing: the test's own assertion follows.
    @MainActor
    static func wait(until done: () -> Bool) {
        let deadline = Date().addingTimeInterval(10)
        while !done(), Date() < deadline {
            RunLoop.main.run(until: Date().addingTimeInterval(0.05))
        }
    }

    /// Sets the switch and answers what it was; nil when the phone has none.
    @discardableResult
    static func set(_ on: Bool) -> Bool? {
        typealias Get = @convention(c) () -> Int32
        typealias Set = @convention(c) (Int32) -> Void
        guard let get = symbol("_AXSAutomationEnabled"),
              let set = symbol("_AXSSetAutomationEnabled") else { return nil }
        let before = unsafeBitCast(get, to: Get.self)() != 0
        unsafeBitCast(set, to: Set.self)(on ? 1 : 0)
        return before
    }
}
