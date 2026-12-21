# Fleet activity map contract

The panel rail's **Map** tab draws the factory as an org chart, top to bottom:
**You**, the **Chief Agent**, **Lead and Support Agents**, the **board strip**
(Prep, Backlog, In progress, Done, counted), **card agents** grouped under their
card titles, and the **six stations** along the bottom. Scope: the selected
project tab's live agents (all with no tab) plus Lead Agents' own sessions.
Mac panel only. Inspired by lot-map (MIT); no code or art copied.

**Tiers.** `FleetMap.role` sorts rows in `ProjectRailRules.split`'s order
(chief, support, `CommRules.isMissionRow`, else card agent), pinned by a test.
`FleetMap.groups`: the board's card (`card(forSession:)`), else `originCard`;
rows with none form the last group, `no card`. A closed Chief or Lead tier shows
a dashed placeholder.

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

**Loopback-only.** `fleet_activity` is one of five `_LOOPBACK_ONLY_SECTIONS`
(with `spend`, `setting_asks`, `model_router`, `local_split`);
`phone_picture` drops it before both phone digest sites.

**Layout.** `FleetMap.layout` computes positions from `fleetRailWidth` and the
counts, wraps groups, and shrinks portraits (48, 40, 32, 26pt at 13+): no
`GeometryReader`.

**Presses.** `PanelView.tapRow`; Lead Agents' main portrait opens Terminals,
the Chief, a Support Agent or an extra tab opens its own tab
(`pressSupport(tab.id)`). Counted as `fleet_map_portrait_pressed` (tier only).

**Motion.** One `TimelineView` on `AnimationTimelineSchedule(paused:)`, `paused`
naming `visible`, `reduceMotion` and nothing in flight (calls, rings, glides,
pulses); flight is a pure function of the arrival stamp. Reduce Motion draws
still marks. No `ProgressView`.
