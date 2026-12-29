# The local model

Dark Army can run Claude Code on a model served by **Ollama on this Mac**, from
the Mac and from the phone, and measures it. A local session is *Claude Code
pointed at Ollama's Anthropic-compatible `/v1/messages`*: every tool, hook,
permission prompt and Dark Army monitor is unchanged, the thinking is done on
this Mac, it costs no Claude tokens and spends none of any Claude window. It is
much weaker than Claude on long, many-step work, and slower; every place that
offers it says so (`local_models.CAVEAT`).

Modules: `host/dark_army_daemon/local_models.py` (constants, pure parsers, the
words), `local_usage.py` (the ledger and the figures), `daemon_local.py`
(`LocalModelMixin` on `BobDaemon`). Tests: `test_local_models.py`,
`test_local_usage.py`, `test_local_launch.py`,
`panel/Tests/BobPanelTests/LocalModelRulesTests.swift`.

## Design decision: a Claude model choice, not a fourth provider

The card's `tool` stays `claude`; its `model` column holds `local:<ollama tag>`
(`local:qwen3.6:27b`). A fourth `board.TOOLS` value would never bind (the
session reports provider `claude`), would move the byte-pinned `ProviderChoice`,
and would launch silently on Claude from an older build. As a model choice, an
older build refuses Start in `dispatch.guard`'s existing words. The board
snapshot's `models["claude"]` carries the live choices and `local_models`
names them apart; `local_note` is the caveat.

**On a card it reads as a fourth assistant.** The assistant row (the Mac card
window's lead and composer, the Mac tile, the phone's card screen, composer and
opened board row) draws a **Local** tile right after Claude whenever the Mac
lists a local model or the card already names one, and lights it for Claude on
a `local:<tag>` model. The rule is `ProviderChoice` (`offered`, `shown`,
`write`, `models`), byte-equal on both clients: a press on Local writes
`tool=claude` and the first listed local model in one `board_update`; Claude
from Local writes Claude's Default; any other assistant writes the tool alone.
Under Local a **Local model** chooser (no Default) sits right under the row,
and the ordinary Model chooser lists every model but the local ones. The wire,
the store and `guard` are unchanged.

## The launch

`dispatch.local_argv` leads a Claude launch with
`/usr/bin/env ANTHROPIC_BASE_URL=http://127.0.0.1:11434 ANTHROPIC_AUTH_TOKEN=ollama ANTHROPIC_API_KEY= ANTHROPIC_MODEL=<tag> ANTHROPIC_DEFAULT_{OPUS,SONNET,HAIKU}_MODEL=<tag> CLAUDE_CODE_SUBAGENT_MODEL=<tag>`
(`local_models.env_pairs`; the variables read off claude 2.1.352's own names;
a router launch carries the same five with the router's address and name).
Argv, not environment, for `account_argv`'s reasons (`docs/launch-accounts.md`):
the broker, the launch script and the login shell each drop or override an
inherited variable. The five model variables are required: the pack writes
`model:` into every brief and any Claude model name sent to Ollama is a 404;
without `ANTHROPIC_MODEL` the main model rides the default Opus alias and
Claude Code reports it as `<tag>[1m]`, a one-million-token window no local
model has, which skews compaction. Claude Code's own
`[claude-code:unrecognized_model]` line in headless (`-p`) runs is a
diagnostic for any non-Claude name, harmless and not switchable.
`env` execs the program, so the pid the spawners report is the agent's own.

`_account_wrap(local=<tag>)` returns the lead **last** and skips the account
choice: no account is billed, the session uses Main's `~/.claude`, Remote
Control is not added and no `run_account` is recorded. The address is a
constant in `local_models.py`, never a preference or a payload.

**The allowlist.** A local choice is accepted by the store on shape alone
(`LOCAL_TAG_RE`: segments start with a letter or digit, one optional `/`, one
optional `:tag`, at most 100 characters) and by `guard(local_tags=)` only when
the tag is in the list Ollama itself reported on this Mac; the refusal is
`LOCAL_MODEL_UNAVAILABLE_REFUSAL`, not transient. `open_adhoc_terminal(
local_model=)` re-checks both under `_dispatch_lock`.

## What stays on Claude

Planning (Refine), consults, reviews, Review & merge, Lead Agents' main
terminal and the daily review line typed into it, a goal's
pilot and the **stuck-turn judge** (its answer decides whether Dark Army types
into a session). A local session is never handed to another account
(`_decide_account_handoffs`, `_decide_limit_resumes` skip a row carrying
`local_model`), and the shunt helpers of a local card run locally too (the
`ANTHROPIC_DEFAULT_HAIKU_MODEL` pair maps `--model haiku` to the tag).

## Where it is chosen

A card (Mac card window, phone card screen and composer), a new terminal (Mac
sheet and phone `NewTerminalSheet`, a `model` on `spawn_terminal`), an
autopilot goal's steps (`step_model`, v44; copied daemon-side onto step cards
filed with no model by `_handle_board_card_request` and
`_handle_board_route_request`), and Dark Army's own helpers (preference
`helpers_local_model`: session titles, card priority, epics, Prepare's Claude
route). A helper uses the local model only while Ollama's last reading is up and
lists the tag; otherwise it quietly uses Claude. The default argv of every
helper is byte-identical. Comm's **+** (a Lead Agents conversation, behind
`mission_local_enabled`, retired 2026-12-20; *Lead Agents on the local model* below)
now opens Claude only; the rail's Support Agents tile is the local door.

## Lead Agents on the local model

Comm's **+** (`open_mission_tab`) may open an extra Lead Agents conversation
on the local model. The **main** terminal never does: it is opened implicitly
(every phone visit to Comm, hold-to-talk), carries the daily analytics review
line, the channel verbs gated on its session id and the starting guard, so the
review stays on Claude by construction and a local tab can never receive it or
file its cards (`propose_analytics_card` refuses any session but main's).

- **The switch is retired (2026-12-20).** The rail's Support Agents tile
  (below) replaced it.
  - The Settings row "Lead Agents may run on the local model" is gone.
  - The menu-bar app no longer hands `mission_local_enabled` to the daemon,
    so Comm's **+** always opens Claude conversations, and a `model` on
    `mission_tab_open` is refused in words (`MISSION_LOCAL_OFF_REFUSAL`).
  - The preference key stays in the file, stored and ignored: a preference
    key is never dropped, and an older build still reads it.
  - The daemon's switch code below is kept, and its tests still run it.
- **One setting**, in Settings ▸ Models beside the helpers' row:
  **Support Agents' local model**, `mission_local_model` (`""` is the
  suggestion, else `local:<tag>` or `router:<name>` — every model router
  choice is listed after Ollama's tags). A router choice the router lists
  sets `local_offer.router` and the label `Router · <name>`; Support Agents
  then launches through the router (`_account_wrap`'s router branch, no
  account) and refuses — never falls back — while the router is not
  answering or no longer offers the name. It is listed to Lead Agents for
  reading and is not on `setting_asks.PROPOSABLE`: a model and cost choice is
  the person's own.
- **The suggestion** is `local_models.suggest_tag` over Ollama's own list:
  `RECOMMENDED_TAGS` (`qwen3.8:27b`, `muse-glimmer-1.5:latest`, `gemma4:31b`; benchmarked 2026-12-20), then the first
  listed tag (every listed tag reports the `tools` capability, since
  `parse_reading` drops the rest). The daemon composes it once into
  `mission.local_offer` (`offered`, `model`, `label`, `suggested`, `caveat`,
  `local_models.mission_offer`); neither client holds the order, the switch or
  Ollama's state, and the offer holds no path, URL or key. A chosen model that
  Ollama no longer lists falls back to the suggestion, so the + names the model
  it will use.
- **The + asks only when `offered`** (switch on and Ollama lists a model): the Mac
  draws an inline choice under the strip, the phone a confirmation dialog; both
  name the model and say it is weaker. Otherwise the + behaves exactly as before.
- **The door.** `mission_tab_open` reads one optional string `model`, a bare
  Ollama tag. `open_mission_tab(local_model=)` refuses in words while the switch
  is off (`MISSION_LOCAL_OFF_REFUSAL`), then re-checks the tag's shape and its
  membership in Ollama's list under `_dispatch_lock`; a refusal
  (`LOCAL_MODEL_UNAVAILABLE_REFUSAL`, diary `local_launch_refused` with
  `kind: mission`) opens nothing and **never falls back to Claude**. A paired
  bot's `model` is dropped in `_lan_run` by the verified sender: which model
  runs is a person's call.
- **The launch** is `_spawn_mission_terminal(local=)`: `--model <tag>` after the
  executable, `dispatch.local_argv` last, **no account choice** (no Claude account
  is billed), no Remote Control, no trust copy. Brief, `--agents`,
  `--allowed-tools`, name, stamp and opening prompt are a Claude tab's. The
  account hand-off re-spawn and `open_mission` never pass `local`.
- **Never moved to another account**: the extras entry records `local_model`, and
  `_handoff_kind_of` returns no kind for such a tab even before its first status
  line says so.
- **The mark** comes from that record: `mission.tabs[].local_model` draws `LOCAL`
  on the Mac's tab and the phone's page, with one caveat line (`CAVEAT`) under
  it. The fleet row's own mark still comes from the status line.
- **Measured**: diary `mission_tab_opened` (`kind` claude / local),
  `local_launch_refused` and `local_run_ended` with `kind: mission`
  (`local_usage.observe` for a row `_observe_local_usage` marks `mission`), and
  `local_model_chosen` with `surface: mission` (`backend: ollama`) from the Mac
  panel.
- **Ollama only.** The + choice offers the local model through Ollama, which
  serves the Messages API natively; it never offers a model router model. The
  model router (*The model router* below) is a separate, per-session backend
  for cards and terminals and stays off Lead Agents (*What stays off the
  router*).

## Support Agents

The Mac sidebar's **Support Agents** row, under Lead Agents'
(`WindowSidebar`), is Lead Agents on the local model with a
door of its own (`plans/2026-12-20-support-control.md`). It is an extra
Lead Agents tab, so it has the same brief, `--agents`, `--allowed-tools`,
opening prompt and board verbs. Everything above about local tabs applies to
it: no account, no hand-off, never the daily review.

- **The verb.** It is `open_mission_tab(support=True)`, behind the loopback
  action `support_open`. That action reads one payload field, `another`
  (only a real `true`), and is on neither `LAN_ACTIONS` nor `REMOTE_ACTIONS`.
- **Two tabs, its own budget.** The tile's press returns a live support
  tab's id and spawns nothing; the **+** on Support Agents' own strip
  (`another=True`) opens a second, named `Support Agents 2`. At most
  `MAX_SUPPORT_TABS` (2) live at once (`SUPPORT_TABS_FULL_REFUSAL`), and
  support tabs never count against Lead Agents' `MAX_MISSION_TABS` (4),
  nor its tabs against theirs.
- **Separate strips.** While a support tab is chosen, Comm's strip draws
  Support Agents' tabs alone; otherwise main and Lead Agents' extras
  alone (`ProjectRailRules.stripIds`). Closing a support tab stays on the
  other one while it lives.
- **The model.** The daemon picks it: `mission.local_offer.model` (the
  person's choice while Ollama lists it, otherwise the suggestion), checked
  against Ollama's list under `_dispatch_lock`.
- **The switch.** The press itself is the local choice, so
  `mission_local_enabled` does not gate it.
- **When Ollama lists nothing,** it refuses with `SUPPORT_NO_LOCAL_REFUSAL`
  and never falls back to Claude.
- **The record and the snapshot.** The extras entry carries `support: true`
  and the name `Support Agents`. `mission.tabs[].support` publishes it, and
  an older build draws it as a plain LOCAL tab.
- **The tile's counts.** `ProjectRailRules.split` counts its session on the
  Support Agents tile, not on Lead Agents'.
- **Presses.**
  - A press on Support Agents shows the Terminals view on Lead Agents
    with a support tab chosen.
  - A second press closes the view.
  - Lead Agents' tile, pressed while Support Agents shows, turns to the
    main conversation.
- **Measured.** It logs diary `mission_tab_opened` with `kind: support`.
- **A trimmed launch.** Every Lead Agents or Support Agents tab on a local or
  router model starts with `dispatch.LEAN_FLAGS` (`--tools
  Read,Grep,Glob,Bash`, `--disable-slash-commands`, `--strict-mcp-config`)
  and `dispatch.LEAN_ENV` (no CLAUDE.md, no thinking, no auto-memory).
  Measured on 2026-12-20: the full first request was ~70k tokens — past
  `qwen3.8:27b`'s 64k window — and this Mac reads ~280 tokens a second, so no
  first word came in five minutes. Trimmed, the first answer was 7,136
  tokens in 23 s (13,037 and 46 s with CLAUDE.md kept). Chat is typed into
  the terminal, never sent over MCP, so Comm loses nothing; the board tools
  (`dark_army_add_card` …) are not there, so it reads and answers.

## The figures, and their limits

Ollama's state: `GET /api/version`, `/api/tags`, `/api/ps`, probed every 15 s
on the snapshot executor (1.5 s timeout each), memoised on both clocks; a
raising probe keeps the last reading. `/api/ps`'s `context_length` (confirmed
on this Mac, 2026-12-19) warns when under 32,768 tokens. **Under pytest the
default fetch reads nothing.**

Per session: tokens in and out, API time and wall time come from the status
line, so **speed is output tokens over API seconds and includes the time the
model spent reading**. **Time to first word** is measured only by Test speed
(native `/api/generate`: `load_duration + prompt_eval_duration`). Helper calls
are counted by number, time and success, not tokens (a `claude -p
--no-session-persistence` call leaves no record). **Money saved** is
`pricing.cost_usd("claude-sonnet-5-5", ...)`: "about $X at Claude Sonnet's list
price", never summed into measured spend. Finished against errored is a
session's `stop_failures`.

The ledger `~/.dark-army/local-usage.json` (`paths.LOCAL_USAGE_PATH`, 0600, in
`_PRIVATE_FILES`): `{version, known_models, speed_test, entries}`; at most 500
entries within 90 days, newest first; a missing or corrupt file reads empty.
`known_models` keeps a choice listed while Ollama is quit. It is written only
when `observe` reports a change (a 1k-token quantum, an error, a start or an
end). The daemon composes every word (`compose_section`, the card's
`local_line`); neither client adds, averages or prices anything.

## The doors

`local_model` is in `_OMITTABLE_SECTIONS` and not `_LOOPBACK_ONLY_SECTIONS`, so
the phone's dashboard box draws it; it holds no path, URL, key or prompt.
`local_model_speed_test` is loopback-only (desk token). The phone never starts a
speed test.

**What the environment cannot promise.** The launch sets
`ANTHROPIC_API_KEY=` empty and an `ANTHROPIC_AUTH_TOKEN` of `ollama`, but a
user-level `apiKeyHelper` in `~/.claude/settings.json` would still hand its key
to the loopback Ollama URL. The address is the Mac's own, so the key leaves no
machine, but a person who keeps one should know a local session reads it.
A tag is checked with `fullmatch` (and `\A...\Z`): a trailing newline is not a
tag, in the store, `guard`, the helpers' preference, and the names Ollama
reports as listed or loaded.

## Switching a limited session to the local model

A session that stopped on its Claude usage limit (the `StopFailure` /
`rate_limit` card, `limit_resume.is_limit_card`) can carry on with the local
model: **Switch to local model**, beside Low priority on the Mac and the
phone (plan `plans/2026-12-19-limit-switch-to-local.md`).

- **Which sessions.** Claude, not background, not already local, the limit
  card current, no permission prompt or question open, in a terminal Dark Army
  hosts, of kind `card` or `adhoc`. Lead Agents (main and tabs) and a
  goal's pilot stay on Claude (*What stays on Claude*). One predicate,
  `HandoffMixin._switch_local_facts`, serves the row's flag and the verb, so
  they cannot disagree; the pure order of refusals is
  `account_handoff.local_switch_refusal`.
- **Which model.** `account_handoff.choose_local_tag`: the Settings helpers'
  tag while Ollama lists it, else the first tag listed. Ollama down or no
  model listed: no offer.
- **The row.** `can_switch_local` and `switch_local_offer` (the sentence, with
  `local_models.CAVEAT`) ride the agent row; absent keys mean no button. The
  verb is `switch_local` on the loopback intercept, `LAN_ACTIONS` and
  `REMOTE_ACTIONS`, and on `BOT_NEVER_ACTIONS` (it starts a terminal and closes
  another: a person's call). Panel writes send `X-Bob-Token`.
- **The press is the consent.** It needs `board_dispatch_enabled`, not the
  account switches. Armed then confirmed on both clients. The episode runs the
  account hand-off's steps (brief, spawn under `_dispatch_lock`, bind by
  `board.hand_over_run` with `run_account` empty, close by identity), the
  spawn led by `dispatch.local_argv` with no `CLAUDE_CONFIG_DIR` and no Remote
  Control. The tag is re-checked under the lock (`local_down`).
- **The card's `model` is untouched.** Only this run moves to the local model;
  starting the card again after the window resets uses Claude. The row wears
  the LOCAL mark through `local_model`.
- **No retry.** A person typing before the bind ends the switch as
  `person_typed`; the old terminal is left as it was.
- **Measured** by the diary kinds `session_switched_local` and
  `session_switch_local_failed` and the panel's `session_verb_pressed` verb
  `switch_local` (`analytics/events.md`).
- **The target** is `account_handoff.choose_switch_target`: the model router's
  first choice (`router:<name>`) when it is switched on and answering, else the
  Ollama tag by the rule above, else none (*The model router*).

## The model router

A second way to leave Claude's servers: Claude Code pointed at an
Anthropic-compatible gateway on this Mac's loopback (plan
`plans/2026-12-20-model-router.md`). Claude Code Router
(`@musistudio/claude-code-router`, `ccr start`) is the documented case; the
LiteLLM proxy or claude-code-proxy serve the same design when they listen
there. Dark Army never installs, starts, stops or configures the router, never
reads `~/.claude-code-router/service.json` or `config.sqlite`, and draws no
button that does. The person installs it and chooses its providers on its own
page, then switches **Settings → Models → Model router** on (off by default;
off means Dark Army never contacts it and no router model is listed).

- **The router is a per-session choice, never the default.** Claude Code
  Router's *global profile* rewrites `~/.claude/settings.json` (`env.
  ANTHROPIC_BASE_URL` → port 3456, an `apiKeyHelper`) and `~/.codex/config.toml`
  (`model_provider = "claude-code-router"`), keeping `.ccr-original` copies, so
  every ordinary session runs through the router and a failing provider stops
  them all ("API Error: 400 All target providers failed"). Dark Army never edits
  those files; `router_models.takeover` reads them every 15 s whatever the
  switch says, and a takeover replaces the section's headline (`takeover`
  lists the agents) and logs a warning. While it lasts, both spawners refuse every Claude or Codex start that is not itself a chosen router launch
  (`dispatch.takeover_refusal`, `ROUTER_TAKEOVER_REFUSAL`); a Claude start on
  another account's `CLAUDE_CONFIG_DIR` is untouched. The fix is the person's: switch
  the Claude Code and Codex profiles off under *Agent Profiles* in `ccr ui` (the
  router restores the files itself while its takeover record lists them), or
  restore the `.ccr-original` files. The profiles ship enabled with
  `scope: "global"`, and the router re-applies them on every config save — so
  saving providers or models with the profiles still on takes the files over
  again; the setup text (`HOW_TO`) says to leave them off.
- **The address is a constant**, `router_models.ROUTER_URL`
  (`http://127.0.0.1:3456`, the router's default), never a preference or a
  payload: a request can name a model, never a place to send the
  conversation. A person who moved the router's port moves it back.
- **The encoding is `router:<name>`**, a Claude model choice like
  `local:<tag>`, not a reuse of it: the router may reach paid cloud providers,
  so the local ledger, the LOCAL mark, the Ollama-priced savings and `guard`'s
  Ollama allowlist must not apply. `ROUTER_MODEL_RE` allows one to five
  segments joined by `/` or `,`, at most 120 characters. An older build refuses
  such a card in its existing words ("this card names a model Dark Army does
  not offer for claude"), in `guard` and in the store (`model_allowed`).
- **The launch** is `dispatch.router_argv`: `/usr/bin/env ANTHROPIC_BASE_URL=…
  ANTHROPIC_AUTH_TOKEN=dark-army-router ANTHROPIC_API_KEY= ANTHROPIC_DEFAULT_{OPUS,
  SONNET,HAIKU}_MODEL=<name> CLAUDE_CODE_SUBAGENT_MODEL=<name>` in front of the
  agent, added **last** like `local_argv`, with no `CLAUDE_CONFIG_DIR` and no
  Remote Control (Main's `~/.claude`). Claude Code is launched directly, never
  through `ccr ... cli`: the pid the spawners report must be the agent's own
  and the wrapper's environment is not ours to know.
- **The probe.** While switched on, the snapshot executor asks `GET
  /v1/models` every 15 s (1.5 s timeout), `router_models.probe`, reading
  nothing under pytest. Any HTTP answer is *answering*; `401` / `403` is
  `needs_key`; a refused connection or timeout is `down`. The choices
  (`router_models.choices`) are the listed names then the names typed in
  Settings (*Model names…*), deduplicated, at most 50. `guard` accepts a
  router choice only while the switch is on, the last reading answered and the
  name is among the choices (`ROUTER_MODEL_UNAVAILABLE_REFUSAL`), and the new
  terminal and the hand-off re-check under `_dispatch_lock`.
- **The key.** If the router asks for a client key, *Client key…* takes it in
  a hidden field on a sheet, never filled in again, over the panel's stdout pipe; the menu bar validates it
  (`ROUTER_KEY_RE`) and writes `{"env": {"ANTHROPIC_AUTH_TOKEN": "<key>"}}` to
  `~/.dark-army/router-settings.json` (0600, in `paths._PRIVATE_FILES`),
  with `"skillOverrides": {"auto-mode-setup": "off"}` beside it
  (`docs/terminal-launchers.md`); a launch adds that key to a file an older
  build wrote. A
  router launch adds `--settings <that path>` straight after the executable;
  the path is in argv, the key never is. The probe sends it as
  `Authorization: Bearer`. The snapshot says `key_set` (a bool) only; the
  section is loopback-only (`_LOOPBACK_ONLY_SECTIONS`), while the phone gets the
  board's `router_models` and `router_note`, names only. Whatever is in the
  settings file's `env` is in the agent's own environment, so an agent can print
  it, as with any API key in an environment: its tools, and the provider
  behind the router, can read it. The probe uses a private opener (no proxy,
  no redirect: a 3xx is not followed, so the key never goes elsewhere), and
  only a 2xx counts as answering.

### Which token reaches the router

Measured on 2026-12-20 with claude 2.1.352 against a throwaway loopback listener
(no network, no real credentials): `env ANTHROPIC_BASE_URL=http://127.0.0.1:<port>
ANTHROPIC_AUTH_TOKEN=probe-argv ANTHROPIC_API_KEY= claude -p hi
--no-session-persistence --settings <file with {"env": {"ANTHROPIC_AUTH_TOKEN":
"probe-file"}}>`. Every request arrived with `Authorization: Bearer probe-file`
and no `x-api-key`: **a `--settings` file's `env` beats the token set in argv**.
So the placeholder stays in the lead (a launch without the file fails closed
with a `401` rather than sending anything else), and no Claude credential
reached the listener. A user-level `apiKeyHelper` is still a risk the
environment cannot rule out: as for Ollama, it would hand its key to the loopback
router, which, unlike Ollama, may forward to cloud providers.

### Rows, the mark and the money

The status line's `model.id` is the one seam, read with the **session id**: a
session is a router session only when Dark Army launched it through the router,
never on a name match alone (a Claude session may carry a name the router also
lists). A switch records its minted session id; a card or terminal start records
a ten-minute claim that the first status line carrying that name takes up
(`_router_session_for`). The session id then stays marked, whatever the router
lists afterwards (a router that goes down changes nothing), and is forgotten
with the session. It makes `metrics["router_model"]`, published as the row's
`router_model`, checked **before** `is_local_model_id` (a router name such as
`ollama/qwen3:8b` has an Ollama tag's shape); every other session classifies as
before. The four limit fields are cleared
and `cost_usd` is `None`: `fleet_figures` reads it as "not measured", never
`$0`. Both clients wear **ROUTER** where a local row wears LOCAL
(`LocalMark.word(_:)`, byte-equal). A router row is never handed to another
account and `limit_resume` skips it. The record is in memory only, so **after a
daemon restart a router session is unclassified** (it reads as a Claude or a
local row by its name) until it is launched again: the conservative choice, as
a wrong ROUTER mark on a genuine Claude session would hide its limits.

### The usage-limit switch

`choose_switch_target` prefers the router: `router:<first choice>` when it is
switched on, answering and has a choice, else `local:<tag>`, else no offer
(the words: "Neither the local model nor the model router has a model to run
right now."). The episode keeps mode `local` with `to_id` carrying the prefix;
the button keeps its words (*Switch to local model*) and the sentence beside it
(`router_offer_line`) names the model and the router. A chooser on the offer is
a follow-up.

### What stays off the router

A goal's `step_model`, Dark Army's helpers, Lead Agents and a goal's pilot
stay as they are; there is no usage ledger, figure, savings line or speed test
for router runs. Measured by the diary kinds `model_router_changed`,
`router_launch_started` and `router_launch_refused`, and `backend`
(`ollama` / `router`) on `session_switched_local`,
`session_switch_local_failed` and the panel's `local_model_chosen`
(`analytics/events.md`).

## Split traffic

A middle way between a wholly Anthropic session and a wholly local one (plan
`plans/2026-12-20-split-traffic-local.md`): **the main conversation stays on
Anthropic, on the person's own Claude login, while Claude Code's quick
background turns (and, if chosen, the helpers its agents spawn) run on the
local Ollama model.** Off by default. **Settings → Models → Local model** has
*Send some work to the local model* (Off — everything on Anthropic / Quick
background turns / Background turns and helpers) and *Local model for that
work* (Default or an installed tag); preferences `local_split_mode` (`off`,
`background`, `helpers`) and `local_split_model` (`""` is the default), both
defaulted on read.

- **Claude Code classifies its own traffic.** Background turns are sent under
  `ANTHROPIC_DEFAULT_HAIKU_MODEL`, Agent-tool helpers under
  `CLAUDE_CODE_SUBAGENT_MODEL`, the main loop under the chosen Claude model.
  With `ANTHROPIC_BASE_URL` at a loopback listener and no API key, Claude Code
  2.1.352 sends the person's OAuth bearer (`Authorization: Bearer sk-ant-…`,
  `anthropic-beta: …oauth-2025-04-20…`) to `/v1/messages?beta=true`.
- **The proxy** (`split_proxy.py`, an asyncio listener on the constant
  `127.0.0.1:19877`, started by `daemon_split.py` on the daemon's loop the
  first time the mode is not `off`, then kept until the daemon shuts down so
  sessions started earlier keep working) reads each request's JSON `model`. Exactly the split
  model (or another tag Ollama lists, which a session started before the
  model changed still names) goes to Ollama (`local_models.OLLAMA_URL`) with `Authorization`,
  `x-api-key` and `cookie` removed and `Authorization: Bearer ollama` set —
  the login never reaches Ollama. Anything else goes to
  `https://api.anthropic.com` (TLS-verified, no environment proxy, no redirect
  followed) with its headers untouched but `Host`, hop-by-hop headers and `cookie`. The response is piped back
  verbatim (SSE and chunked framing kept); one request per connection,
  `Connection: close` on both legs. A name the proxy does not recognise always
  goes to Anthropic. No fallback to Anthropic when Ollama fails: the proxy
  answers an Anthropic-shaped 502 naming Ollama.
- **Security.** Binds `127.0.0.1`; 403 for a `Host` other than
  `127.0.0.1:<port>` / `localhost:<port>` (DNS rebinding) and for any
  `Origin` or `Sec-Fetch-*` header (browsers); head at most 64 KiB, body at
  most 32 MiB (413), `Content-Length` required and no chunked request bodies
  (400); any control byte (CR, LF, NUL, …) in a header name or value is a 400,
  so no header can be smuggled past the credential filter. The `cookie` header
  is dropped on both legs, and on the local leg `Authorization` and
  `x-api-key` too. It holds no credential of its own, logs only route, status
  and duration, and its upstreams are code constants. At most 16 requests are
  served at once (the rest queue), every write waits at most the idle timeout,
  and a body over 1 MiB is parsed off the loop. Launches add `NO_PROXY` /
  `no_proxy` (`127.0.0.1,localhost,::1`, appended to what the environment
  already holds) so a configured HTTP proxy never sits between a session and
  this port.
- **What it does not protect.** The proxy relays the bearer of every running
  split session, so a local process that binds port 19877 while it is free
  could read those bearers. Once started the listener is kept until the daemon
  shuts down (switching the mode to Off stops new split starts but not the
  listener, so running sessions keep a bound port), but while Dark Army
  restarts or crashes the port is free. Closing that window needs a proxy that
  proves its identity to the session, which is out of scope. A running session
  keeps its model tag: after a model change the stale tag goes to Anthropic,
  which rejects it (fails closed, the login is never sent to Ollama).
- **Launch.** `dispatch.split_argv` leads a Claude start with
  `ANTHROPIC_BASE_URL=http://127.0.0.1:19877`,
  `ANTHROPIC_DEFAULT_HAIKU_MODEL=<model>` and, in `helpers`,
  `CLAUDE_CODE_SUBAGENT_MODEL=<model>`; applied at the end of
  `_account_wrap` / `_wrap_on_account` and on a plain Lead Agents start
  (`BobDaemon._split_wrap`), never on a local or router argv, Codex or Grok.
  If the proxy is not listening or Ollama does not list the model, the start
  goes out unchanged and one line is logged. Sessions started before a change
  keep their old environment; a Dark Army restart drops the proxy for a few
  seconds (Claude Code retries).
- **The model** is the pick when installed, else `qwen3.8:27b`
  (`DEFAULT_SPLIT_MODEL`), else the first installed tag. Measured on this
  MacBook (M5 Max, 36 GB), generation / prompt tokens per second: qwen3.8:27b
  59–69 / 477, qwen3.6:27b 30–43 / 347, gemma4:31b 19–34 / 242, inkling-2-mini
  2.5 / 31 (too slow for Claude Code's ~25K-token opening prompt; off the router's
  list). One model serves background and helpers: 36 GB holds one ~19 GB model
  with a 64K context (qwen3.8:27b at 65536 loads at 19 GB, 26% memory free).
  Measured end to end on 2026-12-20: a real session through the proxy ran its
  main turns on `claude-opus-5-5` (the person's OAuth login, status 200) and its
  Agent-tool helper on `qwen3.8:27b`.
- **Ollama tuning is machine configuration, not code**: `OLLAMA_CONTEXT_LENGTH=
  65536` (Claude Code fills ~25K before the first word; Ollama's 32768 default is
  too tight), `OLLAMA_KEEP_ALIVE=30m`, `OLLAMA_FLASH_ATTENTION=1`,
  `OLLAMA_KV_CACHE_TYPE=q8_0`. On this Mac Ollama is Homebrew's binary run by the
  person's own LaunchAgent `~/Library/LaunchAgents/local.ollama.plist`, not
  `brew services` (which regenerates its plist and drops the variables); `brew
  upgrade ollama` still updates the binary at the stable
  `/opt/homebrew/opt/ollama/bin/ollama`. Never also run `brew services start
  ollama` or the Ollama app: a second server fights for port 11434.
- **The section** `/api/state["local_split"]` (`mode`, `model`, `choice`,
  `proxy` `off`/`up`/`down`, `headline`) is loopback-only and omittable. The
  main conversation never goes local through this feature; that is what the
  local and router launches are for.
- **Measured** by the diary kind `local_split_changed` (`mode` enum) sent
  through the daemon's one sender (`analytics/events.md`).
