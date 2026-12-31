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

/// The work a test counts: the process's retired instructions, and the main
/// thread's own time where a machine does not count them.
enum WorkCounted {
    /// The process's retired instructions (`ri_instructions` of
    /// `proc_pid_rusage`, flavor 4), or 0 where they are not counted.
    static func instructions() -> UInt64 {
        typealias Usage = @convention(c) (Int32, Int32, UnsafeMutableRawPointer) -> Int32
        // RTLD_DEFAULT: the simulator's SDK does not declare the call.
        guard let found = dlsym(UnsafeMutableRawPointer(bitPattern: -2),
                                "proc_pid_rusage") else { return 0 }
        let usage = unsafeBitCast(found, to: Usage.self)
        var words = [UInt64](repeating: 0, count: 64)
        let read = words.withUnsafeMutableBytes { usage(getpid(), 4, $0.baseAddress!) }
        // Two words of uuid, then `ri_instructions` is the thirtieth.
        return read == 0 ? words[31] : 0
    }

    /// Checked over a known loop: a counter that stays at 0 decides nothing.
    static let counts: Bool = {
        let before = instructions()
        var sum = 0
        for step in 0..<1_000_000 { sum &+= step }
        return withExtendedLifetime(sum) { instructions() > before }
    }()

    /// Milliseconds of this thread's own time.
    static func threadTime() -> Double {
        Double(clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID)) / 1_000_000
    }
}
