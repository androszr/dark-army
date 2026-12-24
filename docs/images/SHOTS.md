# The front page's pictures

Every picture in this folder, except the four under `showcase/`, is drawn by
Dark Army's own screens from one made-up working day, and retaken with one command. None is a screenshot of
anybody's real work, and none is edited by hand: the fix for a wrong picture
is a change to the day and a re-run, never a change to the PNG.

## The story

`panel/Tests/Fixtures/demo-shots.json` is the day. Three invented projects —
`pocket-weather` (a weather app), `trailhead-api` (a hiking-trails service)
and `inkwell` (a notes app), each at `/Users/you/Code/<project>`. Seven agents
from the cast: Vex, Forge (Claude) and Hex (Codex) working, Cipher waiting on
a question about temperature units on the card he is building, Ledger and Nyx (Grok) resting, Relay
finished. Eleven cards across the four rows, one open card with a plan, running
cards with their cost and time, Forge's card carrying a one-way DECISION he
parked on it (whether `/trails` keeps answering `?page=` while cursors roll
out), one Prep card a Dark Army workflow filed (its FOLLOW-UP badge; every other
card is the person's own), a Done card waiting on a person's check, and usage
meters in the middle of their range. Cipher is the one waiting because
his is the one face the menu-bar strip has art for.

## Retake them

```bash
host/.venv/bin/python tools/demo_shots.py all
```

Needs Xcode (the panel's `swift test`) and the host venv (Pillow and PyObjC
come from `host/requirements-dev.txt`). It takes a few minutes, most of it the
panel build. Each step runs alone too: `check`, `strip`, `panel`, `compose`;
`--work <dir>` keeps the layers for a look.

The run ends with `live app untouched: <n> processes, same pids` — every
Dark Army process that was up before it started is up after, same pid.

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

Edit `panel/Tests/Fixtures/demo-shots.json`, then run `check` before
anything else:

```bash
host/.venv/bin/python tools/demo_shots.py check
```

It refuses a day that is not marked `synthetic`, names a home folder other
than `/Users/you`, contains this machine's account, host or computer name or
the git author's name or email (worked out at run time and never written
down, plus `tools/public-export.json`'s list where that file exists), names a
project outside `metadata.projects` or a nickname outside `identity.NAMES`,
gives any row a pid, a terminal or a capability beyond Cipher's typing, or
whose strip counts differ from the frame's own buckets. Every clock in the
day is written against `metadata.base_epoch`; each harness moves them all to
the moment of the run, so "waiting 1m" reads as a minute on any day.

## What guarantees what

| Guarantee | Held by |
|---|---|
| The day is made up and holds nothing of this machine's | `tools/demo_shots.py check`, `host/tests/test_demo_shots.py` |
| The strip is drawn by the real ladder walk at its top rung, inside its width budget | `strip`; `test_the_strip_draws_a_real_picture_at_the_top_rung` |
| The day decodes through the real models and tells the story | `DemoShotsTests.testDemoDayDecodes` (Mac), `DemoShotsTests.testDemoDayDecodesOnPhone` (phone) |
| The card window is opened the way a person opens it, and its Save is not held | `DemoShotsTests.testTheOpenCardWindowHoldsNothingBack` (the always-on hold check), `test_the_card_window_picture_holds_nothing_back` (the Mac's text recognition on `board.png`) |
| Nothing reached the daemon | the request log, checked by the Mac render and by `panel` |
| No hidden metadata, even sizes, 800 KiB at most | `compose`; `test_every_picture_*` |
| Four pictures, each with a description, drawn at 2x | `shots.json`; `test_the_manifest_names_exactly_the_four_pictures` |
| The running app was left alone | the pid comparison at the end of `all` |

**The strip test under load.** On 8 Dec 2026, with the full host suite
running at `-n 8` beside it (load average 6.9 to 7.3 on this Mac), the strip
test was run 20 times in a row alone: 20 of 20 passed, none timed out, none
hit an AppKit fault. The report that named it red could not be reproduced, so
nothing in `tools/demo_shots.py` or the test changed. If it goes red, read the
message before touching the 120 s timeout.

## Using them

`shots.json` holds each picture's `alt`, `display_width` (half its pixel
width, at most 880) and the day's digest. Embed a picture with exactly its
own fields:

```html
<img src="docs/images/<file>" alt="<alt>" width="<display_width>">
```

## The showcase slides

`showcase/` holds four slides in the Signal design system, redrawn from the
Reddit showcase deck (`user-data/reddit-showcase/slides/`, left as it was).
The new deck lives in the git-ignored `user-data/readme-showcase/slides/`:
its frame takes its colours, radii and type from a copy of
`design-system/workshop/tokens.css`, and every picture of the app in it is a
real render of this folder's made-up day — the Mac panel's layers from
`DemoShotsTests`, the iPhone screens from the phone's own views drawn in a
simulator. Only the macOS menu bar around the real strip, the generic
terminals on the problem slide and the iPhone bezel and status bar are drawn
by the deck. The phone screens (Fleet, Board and Cipher's sheet on Main,
with his card's journey) come from `DemoShotsTests.testRenderPhoneShots` on a
throwaway simulator that `gate.sh simulator-own` makes and deletes (a
`simctl create` by hand is refused); the folder must be absolute. It goes
through the test queue, like every phone test (`docs/machine-load.md`, *A phone
of your own*):

```bash
python3 tools/suite_lock.py --label phone -- bash .claude/skills/buildidea/gate.sh simulator-own --like 'iPhone 17 Pro' -- sh -c '
  TEST_RUNNER_BOB_DEMO_SHOTS_OUT=/abs/out xcodebuild test -project ios/BobPhone.xcodeproj \
    -scheme BobPhone -destination "platform=iOS Simulator,id=$DARK_ARMY_SIMULATOR_OWN" \
    -only-testing:BobPhoneTests/DemoShotsTests CODE_SIGNING_ALLOWED=NO \
    -skipPackagePluginValidation'
```

`-skipPackagePluginValidation` is required: SwiftTerm's build-tool plugin
must otherwise be enabled by hand first, and the run fails at the build.

Copy the three PNGs into the deck's `img/`; `phone-fleet-rows.png` is the
Fleet screen cut from y = 966 px to 1970 px (an iPhone 17 Pro render: the header
and the first four tiles). The README copies come from a second render:

```bash
host/.venv/bin/python tools/showcase_ingest.py           # needs Chrome and the deck
host/.venv/bin/python tools/showcase_ingest.py --check   # the committed four alone
```

It switches off the footer line `.foot .brand::after` in `base.css`, shrinks
to 1200 px and saves a palette PNG under 300 KB, choosing the palette by fast
octree so small colours — the window's traffic lights, a red `wait` — keep
their hue. `host/tests/test_showcase_images.py` pins the set, the size, the
footer (no flag red, no name read by the Mac's text recognition) and the
README embeds. Never edit these by hand either: re-run the tool.

When the deck is not on the machine, the phone screens alone can be
refreshed in the committed hero and phone slides: render the phone shots as
above, scale each to the old screen's rectangle (302 x 657 px at x = 88, 449,
810, y = 298 on `walk-away-from-the-desk.png`; 267 x 580 px at 852, 472 on
`hero-mission-control.png`), paste it under a rounded mask, keep the old
status bar strip (the top 7.4 % of the screen) and bake the result with
`showcase_ingest._bake`. The app pictures beside them can be refreshed the
same way, each scaled into the old picture's rectangle on the committed slide:

| Slide | Picture | Rectangle (px) | From |
|---|---|---|---|
| `hero-mission-control.png` | the Mac window, inside its 1 px outline, under a 15 px rounded mask | 975 x 620 at 82, 453 | `window-inbox.png` (the 1180 x 748 pt layer from `tools/demo_shots.py --work`) |
| `hero-mission-control.png` | the phone in front of it, bezel and all, put back from the old slide | rounded 52 px, 838, 458 to 1132, 1064 | the old slide |
| `hero-mission-control.png` | the menu-bar strip, right end at the old strip's right, 24 px high | old strip 737, 412 to 915, 435 on `#131B18` | `strip.png` (same work folder) |
| `five-terminals-one-of-you.png` | the menu-bar strip, 25 px high | old strip 646, 352 to 840, 376 on `#151B19` | `strip.png` |
| `five-terminals-one-of-you.png` | the Fleet rows: the phone's Fleet cut from y = 966 to 1970 px (the header and four tiles), scaled to 408 px high and centred, 9 px rounded mask | 498 x 408 at 629, 407 | `phone-fleet.png` |

The tiles are taller than the old one-line rows, so the box holds four agents
where it held five. `write-it-once.png` is not refreshed this way: its pictures
are expanded board cards the panel no longer draws (one click now opens the
card), so it waits for the deck. The frame and the type stay as they were, so
the deck still owns everything else.

## The look a person still takes

1. Open the `docs/images` folder in Finder.
2. Open `agent-question.png` in Preview and zoom to 200%.
3. Read every project name, row name, branch, card title, message and number.
4. Expect only the made-up projects (pocket-weather, trailhead-api, inkwell)
   and cast names, with no name, folder, email, computer name or project of
   your own.
5. Check that no text is half-scrambled, nothing is cut off at an edge, and
   the shadow and dark background look even.
6. Repeat steps 2 to 5 for the other three pictures.
7. If any picture fails, write down which one and what you saw; the fix is a
   change to the demo day and a re-run, never an edit to the picture.

Why not automated: the checks prove no known private string is in the day and
the request log proves nothing live was drawn, but whether made-up content
reads as believable and a frame looks polished is a person's judgement about
a real picture.
