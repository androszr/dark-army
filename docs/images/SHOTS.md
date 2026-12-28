# The front page's pictures

Every picture in this folder is drawn by Dark Army's own screens from one
made-up working day, and retaken with one command. None is a screenshot of
anybody's real work, and none is edited by hand: the fix for a wrong picture
is a change to the day or to the composing step and a re-run, never a change
to the PNG.

## The story

`panel/Tests/Fixtures/readme-day.json` is the day, at 9:41 in the morning.
Three invented projects, `pocket-weather` (a weather app), `trailhead-api` (a
hiking-trails service) and `inkwell` (a notes app), each at
`/Users/you/Code/<project>`. It is a calm day seen from above: nothing waits
for a person. Vex, Forge, Hex and Cipher build cards and Nyx reviews a finished
one; Ledger rests and Relay has finished. The Chief Agent, a Lead Agent, the
Delivery Agent and the Scout Agent are open and quiet, and the Chief Agent's chat says what
landed since yesterday and what is next. Fourteen cards stand across the four
rows, three of them merged. Limits, spend and load are in the middle of their
range. Three invented Macs are testing machines.

One picture, `agent-question.png`, is about answering. It lays the day's
`asking` frame over the calm one: Cipher waits on a question about temperature
units.

| Picture | Shows |
|---|---|
| `hero.png` | the menu bar with the strip, the Dashboard and the iPhone's Board beside it |
| `menubar-strip.png` | the strip alone |
| `agent-question.png` | the Agents page with Cipher's question open |
| `board.png` | the Board with its four rows open |
| `card.png` | a card's window on its Plan tab |
| `chief-agent.png` | the Chief Agent's page |
| `limits.png` | the Dashboard scrolled down to the limits and this Mac's last hour |
| `testing-machines.png` | the Testing Machines page |
| `phone.png` | the iPhone's Dashboard (scrolled to its end), Board and Chief Agent tabs |
| `first-run.png` | the Dashboard on a first launch |

## Retake them

```bash
host/.venv/bin/python tools/demo_shots.py all --phone <folder with the iPhone's screens>
```

Run it after any redesign of a screen above. It needs Xcode (the panel's `swift
test`) and the host venv (Pillow and PyObjC come from
`host/requirements-dev.txt`), and takes a few minutes, most of it the panel
build. Each step runs alone too: `check`, `strip`, `panel`, `compose`;
`--work <dir>` keeps the screens for a look.

The run ends with `live app untouched: <n> processes, same pids`: every Dark
Army process that was up before it started is up after, same pid.

No step holds a cut-out. Screens are opened by the window's own navigation, and
the whole window goes into the picture, except the agent's page, which runs off
the bottom at `AGENT_SHOWN_PT`. `limits.png` scrolls the Dashboard by a fixed
number of points. The window
sizes in `panel/Tests/BobPanelTests/DemoPictures.swift` are chosen so that
nothing is cut mid-card at the bottom, so look at the bottom edges after a
redesign.

### The iPhone's screens

They come from the phone's own views, `DemoShotsTests.testRenderPhoneShots`, on
a throwaway simulator that `gate.sh simulator-own` makes and deletes (a `simctl
create` by hand is refused). It goes through the test queue, like every phone
test (`docs/machine-load.md`, *A phone of your own*), and `/abs/out` must be an
absolute folder, the one then given to `--phone`:

```bash
python3 tools/suite_lock.py --label phone -- bash .claude/skills/buildidea/gate.sh simulator-own --like 'iPhone 17 Pro' -- sh -c '
  out=/abs/out; rm -f "$out/finished"
  (until [ -e "$out/finished" ]; do
     for want in "$out"/*.want; do
       [ -e "$want" ] && xcrun simctl io "$DARK_ARMY_SIMULATOR_OWN" screenshot "${want%.want}.png" && rm "$want"
     done; sleep 0.2
   done) &
  TEST_RUNNER_BOB_DEMO_SHOTS_OUT="$out" xcodebuild test -project ios/BobPhone.xcodeproj \
    -scheme BobPhone -destination "platform=iOS Simulator,id=$DARK_ARMY_SIMULATOR_OWN" \
    -only-testing:BobPhoneTests/DemoShotsTests CODE_SIGNING_ALLOWED=NO \
    -skipPackagePluginValidation
  status=$?; touch "$out/finished"; wait; exit $status'
```

The loop beside the test takes each picture with the throwaway simulator's own
screenshot when the test asks for one (a `.want` file). Only that picture has
the tab bar's real glass, which blurs what lies behind it.

`-skipPackagePluginValidation` is required: SwiftTerm's build-tool plugin
must otherwise be enabled by hand first, and the run fails at the build.

Without `--phone` the tool draws an iPhone marked *Stand-in*, writes
`stand_in` into `shots.json`, and both `check` and `host/tests/test_demo_shots.py`
stay red, so a stand-in cannot be merged. The status bar (over the
simulator's own) and the iPhone's frame are drawn by the tool; everything between
them is the app.

## How good they have to be

- Every screen is drawn at three pixels a point and scaled down once, never up;
  the tool refuses to enlarge.
- The hero is at least 2640 px wide, shown at 880; every other picture has at
  least two pixels for each one shown.
- Full colour, never a palette. At most 2.5 MB for the hero, 1.5 MB for the
  others. Too heavy means showing less, not fewer colours.
- Rounded pictures have clear corners and no outline of the page's colour, so
  they sit on GitHub's light and dark pages alike.

## What it never touches

- **The running app.** It never starts, signals or stops a Dark Army process,
  never opens the installed app and never runs the panel binary (a second
  panel would evict the person's own).
- **The daemon.** The panel layers are drawn inside the panel's own test
  harness (`panel/Tests/BobPanelTests/DemoShotsTests.swift`): `PanelView` and
  the card window are hosted in borderless off-screen windows, the client is
  never started, and a `URLProtocol` answers every request from the day and
  writes it down. `requests.txt` in the work folder is that log; the run
  fails on any `/api/events` request or any write.
- **Your state folder.** The strip is drawn in its own short-lived process
  whose `HOME` is a fresh temporary folder, checked before anything is drawn.
- **Glass is drawn by the window server.** `NSView.cacheDisplay` draws no
  Liquid Glass, so `DemoShotsTests` reads each off-screen window's image as
  the window server composites it (`CGWindowListCreateImage`, looked up by
  name; only the test process's own window, no screen-recording grant), on
  the Signal canvas a real desktop would stand behind. It falls back to
  `cacheDisplay` when that call is missing.

## Change the story

Edit `panel/Tests/Fixtures/readme-day.json`, then run `check` before
anything else. Its neighbour `demo-shots.json` is a different day, the one the
Mac's and the phone's behaviour tests stand on: no picture here is drawn from
it, and a picture never needs it changed. `check` guards both, since both are
public.

```bash
host/.venv/bin/python tools/demo_shots.py check
```

It refuses a day that is not marked `synthetic`, names a home folder other
than `/Users/you`, contains this machine's account, host or computer name or
the git author's name or email (worked out at run time and never written
down, plus `tools/public-export.json`'s list where that file exists), names a
project outside `metadata.projects` or a nickname outside `identity.NAMES`,
gives any row a pid, a terminal or a capability beyond Cipher's typing, seats
a staff member (`staff_names()`) anywhere but the day's own staff tabs, holds a
chat of a row the day does not have, gives a testing machine an address other
than `tests@<name>.local`, or whose strip counts differ from the frame's own buckets. Every clock in the
day is written against `metadata.base_epoch`; each harness moves them all to
the moment of the run, so "waiting 1m" reads as a minute on any day.

## What guarantees what

| Guarantee | Held by |
|---|---|
| The day is made up and holds nothing of this machine's | `tools/demo_shots.py check`, `host/tests/test_demo_shots.py` |
| No name of this Mac or its owner can be read in a picture | `test_no_name_in_the_pictures_and_the_card_holds_nothing_back` (the Mac's own text recognition) |
| The strip is drawn by the real ladder walk at its top rung, inside its width budget | `strip`; `test_the_strip_draws_a_real_picture_at_the_top_rung` |
| The day decodes through the real models and tells the story | `DemoShotsTests.testDemoDayDecodes` (Mac), `DemoShotsTests.testDemoDayDecodesOnPhone` (phone) |
| The card window is opened the way a person opens it, and its Save is not held | `DemoShotsTests.testTheOpenCardWindowHoldsNothingBack`, and the text recognition on `card.png` |
| Nothing reached the daemon | the request log, checked by the Mac render and by `panel` |
| Sharp enough, light enough, full colour | `test_every_picture_is_sharp_and_not_too_heavy` |
| No hidden metadata | `compose`; `test_every_picture_*` |
| The README shows exactly these pictures, with their own descriptions, and no stand-in | `test_the_manifest_and_the_readme_carry_exactly_these_pictures` |
| The running app was left alone | the pid comparison at the end of `all` |

**The strip test under load.** On 8 Dec 2026, with the full host suite
running at `-n 8` beside it (load average 6.9 to 7.3 on this Mac), the strip
test was run 20 times in a row alone: 20 of 20 passed, none timed out, none
hit an AppKit fault. The report that named it red could not be reproduced, so
nothing in `tools/demo_shots.py` or the test changed. If it goes red, read the
message before touching the 120 s timeout.

## Using them

`shots.json` holds each picture's `alt`, `display_width` (at most 880) and the
day's digest. Embed a picture with exactly its own fields:

```html
<img src="docs/images/<file>" alt="<alt>" width="<display_width>">
```

## The look a person still takes

1. Open the README on GitHub, once with the light look and once with the dark.
2. Look at the hero for five seconds. It should be clear what the app does.
3. Open each picture at full size.
4. Read every project name, card title, message and number. Expect only the
   made-up projects, cast names and invented computers.
5. Check that no word is cut, nothing is still loading, and corners and shadows
   are clean on both pages.
6. If a picture fails, write down which one and what you saw; the fix is a
   change to the day or the tool and a re-run.

Why not automated: the checks prove that no known private word is there and
that the pixels are sharp, but whether a picture looks great is a person's
judgement.
