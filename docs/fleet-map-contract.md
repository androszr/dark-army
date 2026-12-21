# Fleet activity map contract

The panel's dashboard draws the factory, as its centre panel, as an org chart,
top to bottom (it was the rail's **Map** tab until 21 Dec 2026):
**You**, the **Chief Agent**, **Lead and Support Agents**, the **board strip**
(Prep, Backlog, In progress, Done, counted), **card agents** grouped under their
card titles, and the **six stations** along the bottom. Scope: the selected
project tab's live agents (all with no tab) plus Lead Agents' own sessions.
The panel's dashboard (`DashboardView.mapPanel`, with an **expand** that fills
the wide pane) and the phone's Dashboard and Menu > Map draw it. Inspired by lot-map (MIT); no code or art copied.

**Tiers.** `FleetMap.role` sorts rows in `ProjectRailRules.split`'s order
(chief, support, `CommRules.isMissionRow`, else card agent), pinned by a test.
`FleetMap.groups`: the board's card (`card(forSession:)`), else `originCard`;
rows with none form the last group, `no card`. A closed Chief or Lead tier shows
a dashed placeholder.

**One portrait per session, one Lead per tab.** Both maps pass their rows
through `FleetMap.mapRows` first: a row stamped `mission` that is no longer
the main tab's or a tab's current session (a `/clear`, a hand-off clearing
the tab or a restart leaves the predecessor's row behind) draws nothing, and a
session listed twice (a Lead Agents tab with live helpers is a Fleet row too)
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
**not** in `_LOOPBACK_ONLY_SECTIONS` (those four are `spend`, `setting_asks`,
`model_router`, `local_split`), so both sealed `state` reads carry it and name
it in `section_digests` / `sections_unchanged`. It holds station ids and labels,
tool names, call `seq` and `end`, counts and hand-off words: no clock, path,
command or key. Size: at most `MAX_CALLS_PER_SESSION` (8) calls a live session,
a few KB for twenty, far inside `PHONE_PICTURE_MAX_BYTES`.

**The phone's Map** (`ios/BobPhone/FleetMapScreen.swift`, rules in
`FleetMap.swift`, wire at the end of `Models.swift`): Menu tile `Map`, read-only.
The same chart at the screen's width (`FleetMap.layout`, its column counts and
portrait sizes the panel's), one `Canvas` in a `TimelineView` paused when the
screen is not in front, under Reduce Motion or with nothing in flight. A
portrait press opens that agent's sheet. Counted as `phone_screen_viewed`
with `screen: menu_map`.

**Faces and spacing.** You is Androll's portrait (`FleetMap.youSlug`); every face is
centred on its layout point (`portraitDrop`), the Chief's name ends above the
hand-off bus (`leadBus`), the Chief-to-Lead lines are an org-chart elbow, and
with no card agent running the strip and stations close up around one hint line.
The feed sits under a RECENT rule in aligned columns, an MCP tool shown without
its `mcp__<server>__` prefix (`shortTool`).

**Layout.** `FleetMap.layout` computes positions from `fleetRailWidth` and the
counts, wraps groups, and shrinks portraits (48, 40, 32, 26pt at 13+): no
`GeometryReader`.

**Presses.** A project agent's face opens its row in the wide pane
(`PanelView.show`, a way back to the dashboard); Lead Agents' main portrait
opens Terminals, the Chief, a Support Agent or an extra tab its own tab
(`pressSupport(tab.id)`). Counted as `fleet_map_portrait_pressed` (`tier`; on
the Mac `where`: `dashboard` / `map_full`). The dashboard sets `fleetRailWidth`
to its width + 24 (640pt at most, 900 expanded).

**Motion.** One `TimelineView` on `AnimationTimelineSchedule(paused:)`, `paused`
naming `visible`, `reduceMotion` and nothing in flight (calls, rings, glides,
pulses); flight is a pure function of the arrival stamp. Reduce Motion draws
still marks. No `ProgressView`.
