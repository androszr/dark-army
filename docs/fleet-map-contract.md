# Fleet activity map contract

The panel's dashboard draws the factory, as its centre panel, as an org chart,
top to bottom (it was the rail's **Map** tab until 21 Dec 2026):
**You**, the **Chief Agent**, **Lead and Support Agents**, the **board strip**
(Prep, Backlog, In progress, Done, counted), **card agents** grouped under their
card titles, and the **six stations** along the bottom. Scope on the Mac: the
live agents of the projects chosen on the rail (`DashboardRules.mapRows`;
nothing chosen is every project), goal pilots included, plus Lead Agents' own
sessions; the board strip counts the same projects. The phone draws every one.
The panel's dashboard (`DashboardView.mapPanel`, with an **expand** that fills
the wide pane) and the phone's Menu > Map draw it. Inspired by lot-map (MIT); no code or art copied.

## The road

The Dashboard's Map has three views. It opens on the **road** (**Work**); the org
chart below is the second (**Team**), and stays the phone's Menu > Map; the third
(**Flow**, at the foot of this page) is one lane per moving card. The road is where
work waits: Prep, Queue, Building, Tests, Review & merge, Ready for deploy.

**The Mac decides, the clients draw.** `work_road.py` is pure and composes one
road a project; `daemon_work_road.py` gathers its facts every 15 seconds on the
executor (board cards, the queue's own reasons, the test line's records, main's
first-parent log kept a minute). `slow` names the one slowest stage, `title` and
`line` say it: a pile at Review & merge of three or more that holds the queue,
needs 8 hours to clear or saw nothing land; then the queue's own pause; then a
slow test line; then every place full with three ready; else work is flowing.
The section is `work_road`, omittable, on both sealed doors: card ids, titles,
counts, times and Dark Army's own sentences, never a path, a command or a key.
Twenty cards a stage at most, a hundred at Ready for deploy.

**Ready for deploy** (`road.main.deploy`; the wire's stage word stays `main`)
is what the next deploy would carry: `work_road.outgoing` reads the Deploy
group's own cached reading (`_deploy_cache`), so the Map and the board give one
number, and `_reconcile_deploy` works the road out again when a reading moved,
so one frame carries both. **A reading that cannot tell is never a 0**: `known`
is false and `note` says why (not read yet, not a git project, could not be
read, not on a branch, no remote set, not on its main branch), drawn as a dash.
A project published from a separate copy (no remote at all, and a GitHub page
in its Deploy setting, `docs/deploy.md`) reads **Public on <owner/repo>** when
it is marked Public and **On <owner/repo>** otherwise, in place of *no remote
set*; `known` stays false.
A project on its main branch whose push is held because its setting only
matches a remote by address (the reading's `address_only`) reads **The page
may have work this folder lacks**, also with `known` false.
Another branch's cards are never listed. A block's age is the time since the
card landed. While a deploy runs the cards stay. It is never the slowest stage:
when to deploy is the person's choice. `landed` and `finished` still feed the
merge pace and stand in the pressed sentence.

A card under Building that is slowed while another card is tested for its merge
says so in its line (`docs/machine-load.md`, *A quiet Mac while a merge is
tested*); "Nobody is working on it now" goes first.

**One rule file, one drawing.** `WorkRoad.swift` and `WorkRoadView.swift` are
byte-equal on the Mac and the phone below their first type
(`test_work_road.py`). A block is a waiting card, brighter with age (under 4 h,
4 to 10 h, over 10 h); a dashed block is a free place; a broken line is a stage
work does not leave. `WorkRoad.joined` adds the chosen projects and names the
stage furthest along. Side by side where six stages fit, else top to bottom;
the phone always stacks.

**A press explains, then acts through what exists.** A stage opens its reason
and its cards: in the box on the Mac, in a sheet on the phone. The road writes
nothing: a row opens its card, a row's verb is the Dashboard's
(`DashboardDense.verb`), and **Review & merge all** opens the board on that
button's own question. A daemon without the section gets the older layout.

## The org chart

**Tiers.** `FleetMap.role` sorts rows in `ProjectRailRules.split`'s order
(chief, support, delivery, `CommRules.isMissionRow`, else card agent), pinned by a test.
`FleetMap.groups`: the board's card (`card(forSession:)`), else `originCard`;
rows with none form the last group, `no card`.

**Whoever is open is on the Map.** `FleetMap.openTabs(role, mission:)` is the
one reading of "open": the tier's tabs that are `alive`, and for the Lead tier
the main tab while `mission.alive` and not `mission.exited` (an exited main tab
keeps its session id). Any Map, on either client, **must** take its rows through
`FleetMap.mapRows(…, category:, mission:)` with every live bucket and
`finished`: a finished Chief, Lead, Support Agent or Delivery Agent stays while its tab is open,
a finished card agent, a finished Scout Agent (a plain agent here) and an abandoned
row never do. It must take the words of
an empty tier from `FleetMap.emptyTierWords`: the Chief reads `not open` only
with no open tab (`open` when his tab has no row yet), the Lead row `none open`
only with no open Lead, Support or Delivery Agent tab, else `N open`. The Chief's dashed circle stays wherever his
face is not drawn. Under a finished face the note reads `finished`
(`tierNote`) and the spoken word is `stateWord`'s. The four-argument `mapRows`
keeps every bucket it is given and is for `AgentOrder` alone. The "needs you"
set and the working count read live rows only.

**One portrait per session, one Lead per tab.** Both maps pass their rows
through `FleetMap.mapRows` (the `category:` form, which ends in this one): a row stamped `mission` that is no longer
the main tab's or a tab's current session (a `/clear`, a hand-off clearing
the tab or a restart leaves the predecessor's row behind) draws nothing, and a
session listed twice
draws once. With no mission section every row is drawn
(`FleetMapRulesTests`, `test_phone_fleet_map.py`).

**Stations.** `fleet_map.station_for` classifies a call; the panel never
re-derives it: `you` (ask tools), `files`, `shell`, `web`, `helpers`, `skills`,
else `tools`. Daemon order `you, tools, files, shell, skills, web, helpers`; `you`
is the top node, `rowStations` the bottom row, `anchor(forStation:in:)` sends
unknown ids to `tools` by id. Only card agents draw paths down; the other tiers
show their station as a label.

**Calls.** `advance`: `tool_use` closes the open call `done` and opens one;
`tool_done`, `add`, `dismiss` close it; `tool_failed` closes it `failed`;
`permission` parks it on `you`. One open call per session; `hooks.py` untouched.

**Wire.** `fleet_activity_snapshot()`: `{version, available, stations, sessions:
{sid: {calls, station_counts, errors, errors_by_station}}, handoffs: {sid:
"mission" | "support"}}`. No timestamp under any name, path, command or key.

**Hand-offs.** `handoffs` comes from the Chief's delegations on the loop; only
the target word crosses, never `at`, `before` or `label`. `handoffLit` lights
the Chief-to-delegate line only while the delegate runs or waits, and a pulse
runs down it when first seen. Absent key reads empty.

**Up.** A waiting row draws a steady amber line to You; `ChiefAsks.count` shows
as an amber `❓n` on the You-Chief edge.

**Board strip.** `columns`, `laneCounts`, `cardMoves` (ids in both snapshots
whose column changed; empty previous is a baseline). A move glides a tile over
`cardGlide` (1.0 s) and adds a `⇄ title From → To` feed line (`moveLines`, 4
newest first). Moves seen in the first second or while hidden are stamped 0.

**On the phone's doors too.** `fleet_activity` is in `_OMITTABLE_SECTIONS` and
**not** in `_LOOPBACK_ONLY_SECTIONS` (those four are `setting_asks`,
`model_router`, `local_split`, `test_machines`), so both sealed `state` reads carry it and name
it in `section_digests` / `sections_unchanged`. It holds station ids and labels,
tool names, call `seq` and `end`, counts and hand-off words: no clock, path,
command or key. Size: at most `MAX_CALLS_PER_SESSION` (8) calls a live session,
a few KB for twenty, far inside `PHONE_PICTURE_MAX_BYTES`.

**The phone's Map** (`ios/BobPhone/FleetMapScreen.swift`, rules in
`FleetMap.swift`, wire at the end of `Models.swift`): Menu tile `Map`, read-only.
The same chart at the screen's width (`FleetMap.layout`, its column counts and
portrait sizes the panel's), a still `Canvas`, one for what
flies in a `TimelineView` and one for the stations over it; the clock is paused when the
screen is not in front, under Reduce Motion or with nothing in flight. A
portrait press opens that agent's sheet. Counted as `phone_screen_viewed`
with `screen: menu_map`. The Menu's Map page is the phone's one way to it, with
its own scroll; the phone's Dashboard holds no map.

**Faces and spacing.** You is Androll's portrait (`FleetMap.youSlug`); every face is
centred on its layout point (`portraitDrop`), the Chief's name ends above the
hand-off bus (`leadBus`), the Chief-to-Lead lines are an org-chart elbow, and
with no card agent running the strip and stations close up around one hint line.
The feed sits under a RECENT rule in aligned columns, an MCP tool shown without
its `mcp__<server>__` prefix (`shortTool`).

**Layout.** `FleetMap.layout` computes positions from `fleetRailWidth` and the
counts, wraps groups, and shrinks portraits (48, 40, 32, 26pt at 13+): no
`GeometryReader`. The dashboard's Map has no scroll of its own: the pane draws
at its natural height inside the dashboard's one scroll, its box measures only
its width (`DashboardView.mapPanel`), never a fixed height.

**Rings.** Every face wears one `FleetRing` (`FleetRing.swift`, byte-equal on
the phone and registered in its project). `FleetMap.ringState(category:errors:)`
picks the state: waiting first (the person's turn), then a standing error
count (`fleet_activity`'s `errors`, cleared on the agent's next prompt), then
running, else asleep, the calm ring a finished face wears too (the legend
calls it `resting`; `stateWord` says `finished` or `asleep`). `ringFill` is context used, a full ring where none is
reported and always full while asleep. `FleetRing.colour` is the one place a
Map ring's colour is chosen (accent working, attention waiting, danger
failing with a ✕ badge, a dashed subtle ring
resting); the stroke is
`UsageDialRings.innerWidth`'s weight and has no time tick and no figure, so
it is never mistaken for a usage ring. `FleetRingLegend` above the map names
the four colours and `ring fill = context used`. The state mark stays beside
the name (`docs/panel-window-contract.md`, *One state mark*). No motion.

**Card tiles.** A card's group box is a tile, a Done card's (its session is
still open) after the others with `Done · ` before its title: the whole title on
up to two lines, `FleetMap.cardTag` (the short id), `RunFigures.line` and
`RunHealthLine.chip` drawn verbatim and only when the card has them, and a
border `FleetMap.tileTint` turns amber while a member waits and coral while
one fails. Each card agent's note line is `FleetMap.agentNote` (station, then
the running tool). Geometry: `tileHeader`, `tileMinWidth`.

**Board flow.** The four lanes are joined by arrows (`laneGap`).
`FleetMap.inProgressNote` reads `n/limit` and `parallel limit full` (`full`
in a narrow lane) and `backlogNote` the queued count, both from the client's
own `Board.running(in:)`, `queued(in:)` and `resolvedLimit` for one project;
several projects sum the counts and show no limit. Done is unchanged: the
Mac's frame is `done=review`, so neither client can count what landed today.

**Helpers.** An agent's helpers are up to eight small grey dots on the upper
arc (`FleetMap.satelliteAngles`), with `FleetMap.helperLabel` (`+n helpers`)
under the note.

**Presses.** A project agent's face opens its row in the wide pane
(`PanelView.show`, a way back to the dashboard). Every Lead Agents face (the
main tab's included), the Chief and a Support Agent open their own tab
through `FleetMapPress.target` and one non-toggling verb (`openMissionTab`,
`""` for main); a press never closes the view. Only the rail's Lead Agents
tile toggles (`pressMission()`). A finished face presses like a busy one:
`PanelView.isMission` asks `FleetMapPress.target`, never the live rows. A
Lead Agents row that no tab holds any more opens as itself, never as another
Lead's conversation. Every other press that names a session (a banner, a
link, a jump, a waiting entry, a using-this-Mac row, a tile) asks the same
rule, and one that names nothing on the snapshot leaves the window where it
is (`WindowFlowTests.testEveryPressOpensTheSessionItNames`). Counted as `fleet_map_portrait_pressed`
(`tier`, `ring`, `tab`: `main` / `extra` / `none`; on the Mac `where`:
`dashboard` / `map_full`), and logged once as `map press <tier> → <tab>`.
The dashboard sets `fleetRailWidth` to its width + 24 (the panel's whole
width, 900 expanded).

**The dashboard's compact Map** (`FleetMapPane(compact: true)`,
`FleetMap.layout(compact:)`): 70pt card tiles (32pt face, station and tool,
one-line title, no figures), no "+n helpers" line, tighter upper tiers, the
panel's full width at its natural height, one feed line, clipped to the panel.
That line is a running call, else a card move less than 8 s old, else the
newest call (`FleetFeed.capped`); a card agent's state mark sits on its ring.
**expand** draws the full Map.

**Motion.** One `TimelineView` on `AnimationTimelineSchedule(paused:)`, `paused`
naming `visible`, `reduceMotion` and nothing in flight (calls, rings, glides,
pulses); flight is a pure function of the arrival stamp. Reduce Motion draws
still marks. No `ProgressView`.

## Flow

The Map's third view, on the Mac: one lane for every moving card, its step, how
long it has been there, what is usual in its project, and whether it is slow or
stopped. Work stays the first view.

**What has a lane.** A card that is queued, being planned, in progress, finished
and not in main (`work_road.unmerged`), or merged in the last 12 minutes. Goal
and scout cards have none. At most 3 queued lanes, by place in the line; the
rest are one line with a count. At most 60 lanes.

**The daemon decides, the clients draw.** `card_flow.py` is pure;
`daemon_card_flow.py` gathers. Nothing is composed until somebody asks, and
nothing rides `/api/state` or SSE.

| Column (`column`) | Steps it holds (`step`) |
|---|---|
| Start | `plan` (being planned), `queue` |
| Build | `build`, and `build_check` (no checker was seen: Check is drawn skipped) |
| Check | `check` |
| Repair | `repair`; once repairing, the lane stays until the run ends |
| Wait to merge | `wait` |
| Review & merge | `merge` |
| In main | `main` |

Checking and repairing come from the session's timed helper starts, recorded as
they are seen (`docs/lifecycle-timing.md`). A tool with no timed helpers, or a
Claude run with no builder or checker after 15 minutes, keeps one stretch and
says "This run reports no steps". A helper that cannot be named yet is waited
for, never guessed.

**Usual** is per project folder and step, over stretches finished in the last
30 days (merges only where they landed): the half, and the 85 in 100
(`board_lifecycle.nearest_rank`).
The runs and waits of scout and goal cards are not counted. A Review & merge is timed from
its press's first start, through the wait to land, the merge and
any further round Dark Army starts by itself; the person's next press starts a
new clock. Under 10 stretches nothing is drawn, the lane
is never amber and it says "No usual time yet". `slow` is a time above the 85 in
100.

**State**: `moving`, `waiting` (Start, Wait, or nobody working the card), `slow`,
`stopped` (a STOP, a clash or a failed check, in `work_road`'s words),
`retrying` (the first 8 minutes of a review after a stop) and `merged`. Amber is
slow, red is stopped; coral stays for Needs you.

**The answer** (`GET /api/flow?projects=a,b`, or the sealed `card_flow` kind):
`available`, `reason`, `now`, `truncated`, `say` (`tone`, `line`, `lane`),
`columns` (`id`, `name`, `short`, `half`: filled only with one project in view),
`waiting` (`count`, `more`, `oldest`, `line`), `lanes` (`id`, `title`,
`project`, `column`, `step`, `state`, `since`, `known`, `half`, `slow_at`,
`doing`, `line`, `note`, `face`, `past`, `skipped`), `more`, `since_start`
(`since`, `merged`, `stopped`, `repairs`, `failed_tests`, `in_test_line`). Times
are epoch seconds, lengths seconds, an unknown number 0. No session id, folder or
path rides it.

**Asking.** The pane asks while it is on screen and at no other time: at once,
on a changed board at least 3 s apart, and once a minute (nothing is pushed when
a helper starts, a test run joins the line or time passes). A failed read keeps
the last answer and says "Not updated since".

**Drawing** (`CardFlow.swift`, whose `enum CardFlow` the phone copies, and
`CardFlowView.swift`). The face walks the track; a change of column slides it
once over 0.7 s and Reduce Motion moves it at once. No endless motion, one tick
a minute. A lane is one button and one VoiceOver sentence; a press opens the
card. Counted as `work_road_pressed` (`flow`, `lane`).

**Speed.** An answer is held 2 s (under the
pane's 3 s gap) for one set of projects, usual times 10 min.
30 cards over 11,000 records compose cold in 12 to 21 ms, and 30 lanes are laid
out in a new window in about 50 ms (31 Dec 2026). Before this view shipped,
`cpu_monitor.py --once` read the host at 24.3 % and the panel at 16.7 % on a busy
Mac. Still to read once the build is installed: the same with Flow closed, and
with Flow open.

