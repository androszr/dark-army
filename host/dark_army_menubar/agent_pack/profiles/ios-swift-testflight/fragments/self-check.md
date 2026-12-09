**Drive a phone check yourself.** Use the simulator: `xcrun simctl boot
<device>`, `install`, `launch`, then `xcrun simctl io booted screenshot
manual-check/<date>-<slug>/<name>.png`, and the project's UI-test scheme through
`xcodebuild test`. List the screenshots in `evidence.md`. Haptics, push
delivery, the Lock Screen and anything that needs a real device stay `device:`.
Never `simctl erase` or `delete`, and never install a tool: with no simulator
or UI-test scheme, the reason is `no-driver:` naming what you tried.
