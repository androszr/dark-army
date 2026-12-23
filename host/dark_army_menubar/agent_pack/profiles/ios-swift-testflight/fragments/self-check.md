**Drive a phone check yourself.** Use the simulator: `xcrun simctl bootstatus
<device> -b` (boots it and waits until it is fully up), `install`, `launch`,
then `xcrun simctl io booted screenshot manual-check/<date>-<slug>/<name>.png`,
and the project's UI-test scheme through `xcodebuild test`. List the screenshots
in `evidence.md`. Run `xcodebuild test` through `bash
.claude/skills/buildidea/gate.sh simulator -- bash -c '<the whole xcodebuild
command>'`, with each `'` inside it written `'\''`, so a hand-driven check
waits its turn on the device. Haptics, push delivery, the Lock Screen and anything that
needs a real device stay `device:`. The helper starts a phone
that is off, waits until it has settled and leaves it on: a cold boot by
`xcodebuild` itself is what crashes the simulator's SpringBoard onto the
person's screen. Never `simctl shutdown`, `erase` or `delete`, and never install
a tool: with no simulator or UI-test scheme, the reason is `no-driver:` naming
what you tried.
A project with no `ios/` folder has no phone to drive: this paragraph does
not apply there, and no `no-driver:` reason or follow-up is written for it.
