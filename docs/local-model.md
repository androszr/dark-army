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
`/usr/bin/env ANTHROPIC_BASE_URL=http://127.0.0.1:11434 ANTHROPIC_AUTH_TOKEN=ollama ANTHROPIC_API_KEY= ANTHROPIC_DEFAULT_{OPUS,SONNET,HAIKU}_MODEL=<tag> CLAUDE_CODE_SUBAGENT_MODEL=<tag>`
(`local_models.env_pairs`; the variables read off claude 2.1.352's own names).
Argv, not environment, for `account_argv`'s reasons (`docs/launch-accounts.md`):
the broker, the launch script and the login shell each drop or override an
inherited variable. The four model variables are required: the pack writes
`model:` into every brief and any Claude model name sent to Ollama is a 404.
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

Planning (Refine), consults, reviews, Review & merge, Mission Control, a goal's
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
helper is byte-identical.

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
