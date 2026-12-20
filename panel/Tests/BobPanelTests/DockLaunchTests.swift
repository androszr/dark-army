import XCTest
@testable import BobPanel

/// `DockLaunch`: a pinned Dock icon clicked while Dark Army is off hands the
/// launch to the installed app around the panel, and only then.
final class DockLaunchTests: XCTestCase {

    func testTheInstalledLayoutNamesTheOuterApp() {
        let exe = "/Applications/Dark Army.app/Contents/Resources/Dark Army.app/Contents/MacOS/Dark Army"
        XCTAssertEqual(DockLaunch.outerApp(executable: exe)?.path,
                       "/Applications/Dark Army.app")
    }

    func testADevBuildOrBareBinaryHasNoOuterApp() {
        XCTAssertNil(DockLaunch.outerApp(executable: "/repo/panel/.build/release/BobPanel"))
        XCTAssertNil(DockLaunch.outerApp(
            executable: "/Applications/Dark Army.app/Contents/Resources/BobPanel"))
        XCTAssertNil(DockLaunch.outerApp(
            executable: "/tmp/Dark Army.app/Contents/MacOS/Dark Army"))
    }

    func testOnlyAnUndrivenLaunchdLaunchHandsOff() {
        XCTAssertTrue(DockLaunch.shouldHandOff(owned: false, driven: false, parent: 1))
        XCTAssertFalse(DockLaunch.shouldHandOff(owned: true, driven: true, parent: 1))
        XCTAssertFalse(DockLaunch.shouldHandOff(owned: false, driven: true, parent: 1))
        XCTAssertFalse(DockLaunch.shouldHandOff(owned: false, driven: false, parent: 4242))
    }
}
