# Transport contract

This is the phone-to-Mac wire contract in full: both sealed doors (home over the LAN, away through the relay), the reads, the actions, the push route and the connector's health. `CLAUDE.md` restates the invariants and points here; this document is the text they were lifted from, and the tests it names are the ones that pin them. The loopback door the panel reads (`_handle_client`, `_loopback_host`, `_broadcast`, `?sections=changed`) stays described in `docs/context-host.md` (*api_server.py*): it is the panel's contract, not the phone's; which of its two tokens (desk and session) opens what is the section on the loopback door's tokens, below. The away door's socket lane — one live sealed line per paired phone beside the mailbox, a trial — is `docs/relay-socket-contract.md`. The hook door the Mac's own sessions report through, `~/.dark-army/hook.sock`, is `docs/hook-door-contract.md`, *The hook door is a private socket*. The reads a phone may make — the diary, the work record, the timings, the week, the notes, the checks, the card changes, the review offer, the worktrees, the scout reports, the plans, the pictures, a conversation, the finished cards, the bearings and the card refresh — are `docs/sealed-reads-contract.md`.

## The LAN door is sealed

**The LAN door is sealed, and it is a chosen list, not the loopback
table.** `_handle_lan_client` (bound `0.0.0.0:19875`, preference
`lan_access`, default off) takes **sealed frames** under a per-device
**home key**: `POST /api/home` (a `relay.seal_frame` in the `relay.HOME`
namespace whose `kind` is one of the read kinds `_lan_home` routes (about
thirty, from `state` and `usage` to `project_git`), `analytics` (*The phone's
usage rides a sealed kind*) or `action` for a name in `LAN_ACTIONS` — a
named tuple, not a prefix), `POST /api/upload` (a header
frame in `X-Bob-Frame`, kind `upload`, plus `relay.seal_blob`'s raw bytes
bound to that frame's id as the body), and `POST /api/pair` (sealed under
the QR's key, or **SRP-6a over the code** from a typed address — *The
typed-address pair is a PAKE*, below — **only** for a pairing the Pair
window armed with `allow_typed` (`devices.begin(allow_plain=True)`, one-shot,
dying with the code) — refused otherwise in `PAIR_PLAIN_REFUSAL`'s words as
access-log reason `pair_plain`, before the body is parsed and without touching
the fail counter), and `POST /api/terminal/stream` (one sealed `terminal_stream`
frame as the body, then the framed terminal stream held open under
`SealedCodec` — the section below). Pairing carries write; Origin is still refused. Five failed codes against the
live pairing window call `reset_pairing()`, with one WARNING; the fail
counter is memory-only on `_pairing`. Device identity is `X-Bob-Channel`
(the home channel id, derived from the key, not a credential) through
`devices.device_for_home_channel`; the seal is the proof, and
`_home_open` is the **one verifier** — Origin refused, a stale counter
answered as a sealed `err` with `ctr_expected`, everything else 403 in
`REFUSAL_WORDS`. The home key is minted by `devices.begin()`
unconditionally (a different key from the relay's, with a different
reason to exist), rides `begin_pairing`'s reply to the panel for the QR,
is stored in `devices.json` with two home counters of its own
(`note_home_recv_ctr` durable for `action` / `upload` / `dictate`,
`next_home_send_ctr` reserved), and dies with `unpair`. The three old
plaintext routes — `GET /api/state`, `GET /api/usage`, `POST /api/action`
— answer **426** in `HOME_UPDATE_REFUSAL`'s words and run nothing; no
route on this socket reads a device token, and `devices.resolve` survives
unread by any door (the phone keeps the token as its pairing-generation
guard). The loopback `X-Bob-Token` is ignored here. Unchosen actions 404
inside the sealed reply. Execution helpers only — `_sealed_run`, hoisted
out of `_remote_run`, behind `LAN_ACTIONS` with no lease check and no
remote record; never the `_foo_request` intercepts, which check the
loopback token. No SSE on LAN (`GET /api/events` stays 404); the phone
stays poll-only because iOS suspends background sockets. `wrap_up` joined
the list on 3 Dec 2026 (below); `prepare_card` is, routed to the `_prepare` **helper**, whose
"already writing" refusal is a **202** the receipt ledger does not record
(every other refusal a 409). A phone replaying a lost reply under the same
`command_token` while the draft is being written waits for that run and is
handed its draft (*A press carries a one-time mark*); the busy sentence is
what a **different** press meets.
`hide_session`, `board_unqueue`, `board_queue_move`,
`board_start_project`, `set_board_autostart`,
`set_board_parallel_root` and `inbox_ack` are each explicitly
chosen on both independent home and away lists; `inbox_ack` is its own
decision on each tuple, not a copy, and its payload is a current-state
fingerprint echo. Snapshot section `inbox` carries `available` as the
version marker and the ack records. `board_manual_clear` and `board_review`
are chosen the same way — each its own line on `LAN_ACTIONS` and again on
`REMOTE_ACTIONS`, in `_LAN_BOARD`, beside `board_approve_plan` — and carry
`board_approve_plan`'s shape of echo: `expected_manual_steps`, or
`expected_closed_by` + `expected_close_note` (half a pair is refused before
any UPDATE), envelope keys the store ANDs into its own one-shot WHERE.
`board_decision_answer` (6 Dec 2026) is chosen the same way on `BOARD_ACTIONS`, both phone tuples and `_LAN_BOARD`, and is in `BOT_NEVER_ACTIONS` beside the outcome verbs, an answer to a one-way question being a person's decision. It is not on `SESSION_ACTIONS` (the session token cannot post it) and reads `answer` and the required echo `expected_decision_question` in its own `_board_action` branch, never through `_BOARD_FIELDS`; the store ANDs the echo into its own WHERE. The optional `resend: "1"` is **Send again** for an answer that did not arrive (`docs/steering-queue.md`, *Never sent twice by itself*). `decision_answer_writable` is its version marker on `_pipeline_writable()`; an older Mac sends none and the phone draws no Answer. A question's choices ride the card as `decision_choices`; a press is this same verb with the same echo, the answer being that choice's words.
`board_promote` (21 Sep 2026) is chosen the same way and carries `card_id`
alone: every field of the new card comes off the scout's own row, it
dispatches nothing, and a second press is refused. Where that report opens with an answer block, the title, summary and notes come instead from the report the scout itself attached (`report_path`, never the phone's words), read bounded and containment-checked again at the press; the press still dispatches nothing.
Absent means no guard (`expected_revision`'s rule), so loopback posts of `{action, card_id}` are unchanged; the echo is a confirmation of what was on screen, never a capability, and no new secret rides the snapshot. The board states `manual_clear_writable` and `review_writable` as two independent version markers; `board_accept_outcome` and `board_request_revision` joined both phone tuples on 3 Dec 2026 as their own lines, for a person's phone only: `_lan_run` refuses them to the paired bot (below).
`board_manual_outcome` (25 Sep 2026) is chosen the same way, its own line on both tuples and in `_LAN_BOARD`, and is keyed on the check file's `path`, never a card: `_board_action` handles it **before** the `card_id` check (`status` must be `passed` or `failed`, else 400; the note clamped at `MAX_MANUAL_OUTCOME_CHARS`). The guard is current state re-checked at the write: the path must realpath to `<enrolled root>/manual-check/<folder>/check.md` (spelled as the disk spells it only where `lstat` says the two spellings are one entry, never by substitution on a case-sensitive volume), be a regular file in a folder that is not a link, pass the checker, and still say `Status: open`, the whole check-and-write under one lock so two presses cannot both write; a second press is `MANUAL_OUTCOME_RECORDED_REFUSAL`, writes nothing, and still clears the cards flagged with that file. Dark Army is the file's single writer — the `Status`, `Outcome` and `Checked at` lines and nothing else — and every card flagged with that file has its steps cleared through `clear_manual`, one publish for the lot. `manual_checks_supported` and `manual_outcome_writable` are its two version markers. `set(REMOTE_ACTIONS) <= set(LAN_ACTIONS)` remains the rule.
`board_merge`, `board_merge_fix` and `board_review_run` (3 Oct 2026) are chosen the same way — each its own line, with its own comment and no parenthesis in the block, on `BOARD_ACTIONS`, `LAN_ACTIONS`, `REMOTE_ACTIONS` and in `_LAN_BOARD`, three decisions rather than one — and carry `card_id` alone, except that `board_merge` echoes the phone's `expected_tip` (the branch tip its Changes page was read at; absent means no guard, `expected_revision`'s rule, so the Mac's plain press is unchanged; a key that is **present** must be a whole lowercase commit hash, and an empty or short one is `TIP_CHANGED`, never read as absent; the task checks it again against the fresh tip before touching the branch). `merge_card` answers at once and merges in a detached task; `fix_merge_card` and `run_card_review` start one assistant each behind `board_dispatch` and `dispatch.helper_guard` under `_dispatch_lock`. Each re-runs `_merge_gate_sync` at the press (Done, a recorded branch, not merged, the hand-check settled in the check file, the project enrolled, nothing running in the folder) and the merge re-checks the card, the folder, the main checkout and the trunk's tip at the moment each is touched; it pushes nothing, and it moves the local main line only by a fast-forward onto the merge commit it built in the card's own folder (`docs/card-worktrees.md`, *Review and merge*). Away they ride the lease, Face ID and the receipt token like every write; the phone arms MERGE and Fix and sends Run review in one press, through the queue. `card_changes_supported`, `merge_writable` and `review_run_writable` are the three version markers on `_pipeline_writable()`, bare bools; an older Mac sends none and the phone draws none of the controls. `set(REMOTE_ACTIONS) <= set(LAN_ACTIONS)` still holds. `board_review_merge` (15 Nov 2026): likewise, `card_id` alone. `board_merge_batch` (3 Oct 2026) is `board_merge` repeated one card at a time under the same gate, on both tuples and `_LAN_BOARD`, keyed on `card_ids` and `expected_tips` (positional, comma-joined, no duplicate), armed then confirmed and sent by `post`, never banked; it pushes nothing (`docs/card-worktrees.md`, *Several finished cards merge one after another*).
`board_project_show` and `board_project_hide` (1 Dec 2026) are chosen the same way — each its own line, with its own comment and no parenthesis in the block, on `LAN_ACTIONS`, on `REMOTE_ACTIONS` and in `_LAN_BOARD`, three decisions rather than one (they stay on `BOARD_ACTIONS` for the Mac's loopback) — and are keyed on `root`, handled **above** the `card_id` check as for `board_start_project`. `set_board_project_shown` re-checks the enrolment at the write for a show and refuses an unenrolled folder in the daemon's words (409); either verb refuses, in the daemon's words (409), a root the board does not publish — checked before any path resolution on the event loop (a symlinked spelling is resolved in the executor) — and a show re-checks enrolment at the write. They start, close and move nothing, push nothing, and carry no secret beyond the `root` the board already publishes. Away they ride the lease, Face ID and the receipt token like every write. `project_show_writable` is the version marker on `_pipeline_writable()`, a bare bool; an older Mac sends none and the phone draws neither the **+** nor **Hide from the list** (`docs/phone-contract.md`, *One project choice across every tab*). `set(REMOTE_ACTIONS) <= set(LAN_ACTIONS)` still holds.
`board_merge_trip_resume` (16 Dec 2026, **Resume** on a project whose merges kept stopping and whose automatic starts paused, `docs/card-worktrees.md`, *Merges that keep stopping pause a project's automatic starts*) is chosen the same way — its own line and comment, no parenthesis in the block, on `BOARD_ACTIONS`, `LAN_ACTIONS`, `REMOTE_ACTIONS` and in `_LAN_BOARD` — and is keyed on `root`, handled **above** the `card_id` check as for `board_start_project`. It starts nothing itself and a person could have started every card it releases; away it rides the lease like every write. It is also in `BOT_NEVER_ACTIONS`: Resume is pressed by a person, never by an agent holding a Write grant. One field, `root`; the reply is `{ok, detail}`, 409 with the refusal in words for a project that is not paused and 400 without a root. `merge_trip_resume_writable` is its version marker on `_pipeline_writable()` (absent on an older Mac, so the phone draws no Resume); the paused list rides `/api/state["board"]["merge_trips"]` and the sealed state, a closed set of fields with no key, digest or claim. `set(REMOTE_ACTIONS) <= set(LAN_ACTIONS)` still holds.
`board_speed_up_stop` (21 Dec 2026, **Stop** on a speed-up, `docs/speed-up.md`) is chosen the same way (its own line and comment on `BOARD_ACTIONS`, both phone tuples and `_LAN_BOARD`), keyed on `root`, handled above the `card_id` check, and is also in `BOT_NEVER_ACTIONS`: clear-never-set, the phone cannot start one. `{ok, detail}`, 409 when none is on, 400 without a root. `speed_up_stop_writable` is its version marker; `board["speed_up"]` carries a closed set of fields, never the person's words.
`board_worktree_remove` (15 Nov 2026) is chosen the same way — its own line on `BOARD_ACTIONS`, both phone tuples and in `_LAN_BOARD`, no parenthesis in the block — keyed on `card_id` or on `folder` + `project`, handled **before** the `card_id` check; every refusal is the daemon's, decided again as it fires, `git worktree remove` without `--force` (`docs/card-worktrees.md`, *Several finished cards merge one after another*).
`board_start_epic` (6 Dec 2026) is chosen the same way — its own line and comment, no parenthesis in the block, on both phone tuples and in `_LAN_BOARD` — and is keyed on `epic_id`, handled **before** the `card_id` check; synchronous on the phone behind `start_epic_supported`; its four sibling verbs stay on loopback (`docs/epics.md`).
`board_refine_batch` (25 Sep 2026) is chosen the same way — its own line on both tuples, each its own decision, and in `_LAN_BOARD` — and is keyed on `card_ids`, never `card_id`: one comma-joined string (at most 4096 characters, split, trimmed, deduped; nothing usable is 400 `no card_ids`), handled **before** the `card_id` check. It is `board_refine` repeated under the same guards: `refine_cards` runs under `_dispatch_lock`, refuses fewer than two or more than `MAX_BATCH_CARDS` (8) in the daemon's words, runs the enrolment refusal and `dispatch.refine_guard` per card and reads each card's root and tool off the store at the press, refuses the whole press on the first card that fails before any write, and opens exactly one planning session; `board_dispatch` off refuses it and it carries no `skip_plan_gate`. Away it rides the lease, Face ID and the receipt token like every write. `refine_batch_supported` is its version marker, a bare bool; `set(REMOTE_ACTIONS) <= set(LAN_ACTIONS)` still holds. `board_start_batch` (25 Sep 2026) is chosen on both tuples and in `_LAN_BOARD` the same way, each line its own decision, and is keyed on `card_ids` exactly as `board_refine_batch` is. It is `board_dispatch` repeated under the same guards: `start_cards` runs under `_dispatch_lock`, re-runs the plan gate, the enrolment refusal, `dispatch.guard` and the dependency gate per card, skips and names a card that fails, refuses a full project, and spawns exactly one session; `board_dispatch` off refuses it and it carries no `skip_plan_gate`. `start_batch_supported` is its version marker, a bare bool. The phone sends it **synchronously** through `post` and never banks it in the receipt queue or the outbox: a batch Start opens a terminal, so it happens at the person's press or not at all (`docs/phone-contract.md`, *Several planned cards are started from the phone at once*). The board snapshot
states `queue_writable` (a version marker), `start_project_writable`
(another, for the whole-project press) and `preferences_writable`
(whether anyone implements `on_preference_request`) so the phone's
PIPELINE screen draws only controls this Mac will honour — absent, never
inert. It invokes the same revision-only Codex Hide as loopback: no signal,
deletion or persistent change. The phone decodes `can_hide` false when
absent and offers **Hide until this thread changes** only when true. Its
existing scoped request/settling flow holds the accepted press, leaves the
detail when a later snapshot removes the row, and releases with a note if
the settling timeout expires while a changed thread remains listed.
`_handle_client` and `_loopback_host` stay the loopback contract. The
phone's half is `HomeChannel` (`ios/BobPhone/HomeTransport.swift`, the
only phone file that builds a home URL) over `RelayTransport`'s
`SealNamespace.home`; `devices_snapshot` states `home_sealed: True` and
`home` per device, so the Devices menu can say "paired before sealed home
access — pair it again" of a keyless phone, and the phone's own
`.unpaired` sheet offers **Connect again**.

**Only the Mac's sealed goodbye un-pairs a phone by itself.** A plain 403 can
come from anything on the network, so the phone needs proof. When a person
removes a phone, `devices.unpair(…, goodbye=True)` first seals
`{"v": 1, "kind": "goodbye"}` with `relay.seal_blob` under that pairing's home
key, direction Mac to phone, bound to the fixed name `pairing-ended|v1`, then
drops the entry and keeps the blob in **one save**: `devices.json`'s top-level
`goodbyes`, rows of `{chan, wire, at}`. The key, the token digest and the
counters go as before; the row holds no name, device id or key. It is an
ordinary blob and not a frame because a frame more than five minutes old is
refused (`ts`) and a kept one must still open; it needs no counter or time,
since it says "this key is over", the key is destroyed in the same write and
hearing it again changes nothing. `GOODBYE_DAYS` (90) and `MAX_GOODBYES` (16)
bound the list; an older build carries it through and serves none. A seal that
fails or a save that fails leaves no goodbye and never holds up the removal
otherwise, and the bot and `pair_bot`'s rollbacks leave none.

`ApiServer._unpaired_answer` hands it over: the same 403, `application/json`
and `{"error": "that phone is not paired"}`, plus `goodbye` when
`devices.goodbye_for(chan)` has one (never while a live entry has that
channel). It answers `_home_open`'s unknown channel and
`_home_accept_preverified`'s re-read of the key, so state, action, upload and
terminal stream all carry it. It is **absent** from the Origin refusal, from a
bad seal on a live pairing and from the pairing door, and the access-log line
stays `unpaired` with no id. The phone forgets only after
`PairingGoodbye.open` succeeds with the current pairing's key
(`PhoneClient.forgetOnProof`); any other 403 is a stranger's and the walk goes
on to the next address and then the relay. A removed phone that never comes
home, comes after 90 days or finds the ledger gone keeps the copy it had, as
an offline phone does, and offers **Connect again** as the person's own press
(`docs/phone-contract.md`, *A lost pairing*). Phones shipped before this
ignore the field and still un-pair on the status alone. The relay carries no
goodbye. Pinned by `test_pairing_goodbye.py`, `test_home_seal.py`,
`test_lan_upload.py`, `test_terminal_stream.py` and `PairingGoodbyeTests`.

**Three bounds on the door, each answered before the request is read.** The
listener stays `0.0.0.0` and `_handle_lan_client` judges the address the
knock *landed on* (`sockname`) with `lan_hosts.arrived_on_tunnel` over a
`live_addrs()` reading memoised for `TUNNEL_ADDRS_TTL` (5s): an address in
the tunnel bucket and not the LAN one is **closed without a response**,
recorded as `tunnel` (`LAN_TUNNEL_REFUSAL` is the words the log and this
page use; the door writes nothing). No status at all, because the shipped
phone from before the sealed goodbye stops its walk on *any* HTTP answer and
promotes that host — a 403 even un-pairs it — while a dropped connection is
"nothing there, walk on" to every phone build; the current phone walks past an
unproven 403 and additionally skips a 421 host
without promoting it (`Answer.misdirected`), belt and braces for a daemon
that one day answers. Loopback and every non-tunnel address are admitted,
and there is no subnet check. Because the door refuses them, `lan_hosts.candidates()` no longer
offers a tunnel address as a last rung: the pairing reply, the QR and the
phone's fallback list carry LAN addresses and the Bonjour name only
(`refusal()` still words the tunnel-only Mac). A phone paired before that
may still hold one, which is why the door sends nothing. An unreadable interface list **fails open** on purpose —
the seal is the boundary, this is defence in depth, and a psutil hiccup must
never lock the phone out. `LAN_MAX_OPEN` (32) in all and
`LAN_MAX_OPEN_PER_PEER` (6 — a keyholder phone holds a poll, a terminal
stream and an upload at once) are counted on the accept and released in the
handler's `finally`, before the writer is closed; over either the knock is
503 `LAN_BUSY_REFUSAL` (`busy`, weight 0 like `rate`: it fires before any
seal is opened) with nothing read, so a stranger cannot hold the door open
by never sending a byte. The typed-address pair is the third bound, above.
The Pair window's tick ("This phone can't scan") arms it through the
loopback `begin_pairing` with `allow_typed: true` — a bare `true`, never a
truthy string, on neither `LAN_ACTIONS` nor `REMOTE_ACTIONS` — and the reply
echoes `allow_typed` so the window draws the daemon's answer and derives
nothing; `devices.snapshot()` gains no key. What remains: a shared Wi-Fi
(hotel, café, tethering) sees the door while `lan_access` is on and the seal
is the boundary there, which the settings window says under the switch
(`info:lan-exposure`, drawn only while the listener is bound). Typed
pairing itself sends nothing secret — the paragraph below. Pinned by
`test_lan_door.py`, `test_lan_access.py`, `test_lan_upload.py`,
`test_event_log.py`, `test_card_sync_read.py`, `test_work_record_api.py`,
`test_phone_buzz_kinds.py` and `test_phone_reconnect_display.py`.

**The typed-address pair is a PAKE.** A phone that cannot scan the square
types the address and the eight-letter code, and the branch behind the
`allow_typed` gate is **SRP-6a** (`host/dark_army_daemon/srp.py`; the
phone's half `ios/BobPhone/SRP.swift` over `BigUInt.swift`, a Foundation-only
big integer used for nothing else) over RFC 5054's 2048-bit group, `g = 2`,
SHA-256, the code as the password, the pairing's `pairing_id` as the identity.
Two plain-JSON requests on `POST /api/pair`, no channel header: `{"pake":
"start", "A"}` → `{"pake": "start", "pairing", "salt", "B"}`
(`devices.pairing_srp_start`, one modpow on the loop); `{"pake": "finish",
"A", "M1", "name"}` → `devices.pairing_srp_finish` (two modpows,
`hmac.compare_digest` on `M1`), `devices.redeem_proven` (`redeem`'s tail
through the shared `_spend`, the same refusal order and words) and the QR
route's exact answer: one sealed `reply` under the **derived** home key at
Mac-to-phone counter 1 carrying `{token, device_id, relay_key, relay_url,
M2}`, `re` empty, never `home_key`. Every group element is padded to the
group's byte length before it is hashed (`pad`, both sides, `S` included): `k
= H(N ‖ pad(g))`, `x = H(s ‖ H(I ‖ ":" ‖ P))`, `v = g^x`, `A = g^a`,
`B = k·v + g^b`, `u = H(pad(A) ‖ pad(B))`, `K = H(pad(S))`, `M1 = H((H(N) ⊕
H(g)) ‖ H(I) ‖ s ‖ pad(A) ‖ pad(B) ‖ K)`, `M2 = H(pad(A) ‖ M1 ‖ K)`; the home key is
HKDF-SHA256 over `K`, empty salt, info `INFO_PAKE_HOME` (`bob-home v1 pake`) —
`relay._hkdf` / `RelayTransport.derive`. The verifier and salt live on
`_pairing` alone, never persisted, never on a snapshot, and die with the code.
Two bounds per code: `SRP_MAX_INFLIGHT` (4) started exchanges held, oldest
evicted; `SRP_MAX_STARTS` (32) starts in all, then `PAKE_BUSY_REFUSAL` until a
new code. **A proof that does not check out is a wrong code**: one
`_note_fail` under the unchanged `PAIRING_FAIL_LIMIT`, the wrong-code
sentence, reason `pair_code`; at the finish, used, expired and a ninth device
are the redeem's own words as `pair_code`, and at the start step the same two
sentences are reason `pake`. Everything else is reason **`pake`**, weight 1,
no fail: the old plain `{code, name}` body (a phone app from before the
exchange) is refused in `PAIR_UPDATE_REFUSAL`'s words and never handed a key;
a malformed value (`A` / `B` not the group's length in lowercase hex, `M1` not
64 hex), an `A` the pairing does not hold (a finish before its start, after a
new code, or twice — **every finish consumes its entry**), an `A` already in
flight (`A` is public, so a neighbour's replay of the phone's own start is
refused and never evicts the phone's entry; a phone draws a fresh `a` per
press) and a spent budget are `PAKE_SHAPE_REFUSAL` / `PAKE_BUSY_REFUSAL`. `A
mod N == 0` is refused on the Mac, `B mod N == 0` and `u == 0` on the phone
(`SRPError`); the phone writes a record only when the reply's `M2` verifies in
constant time, else `PhoneActions.pakeOutOfStep`; the floor is `first_ctr = 0`
(the first sealed request is counter 1, as before) and the record carries
`homeKeyCrossedInClear: false` on every route — the flag survives only for a
record an older app made. An observer sees the transcript alone, and guessing
the code from it offline is a 2048-bit discrete-log problem, not a hash to
crack. Pinned by `test_pake_pairing.py` (the shared
`fixtures/pake/cross-vector.json`, RFC 5054's Appendix B, the Swift files
under `swiftc` against Python) and `SRPTests.swift`; the QR route is
untouched.

**`mission_open` and `mission_end` are chosen on both tuples**, each its
own line on `LAN_ACTIONS` and again on `REMOTE_ACTIONS`, and neither reads
a payload field. *Open* starts one fixed executable (`claude`) in one fixed
enrolled folder (Dark Army's own checkout) with one fixed brief, a
constant opening prompt and a tool grant scoped to that folder, one scratch
file, its own logs and `curl` at the loopback API alone
(`mission.allowed_tools`), at
most one alive, idempotent while alive, behind
`board_dispatch`, the cooldown and the launch bounds — strictly less than
`board_dispatch` / `board_start_project`, which are on both tuples and
start arbitrary card work; away it rides the lease, Face ID and the
receipt token like every write, and what it buys a person away from the
desk — asking what the agents are doing — is exactly what the relay exists
for. *End* is `close_terminal`'s reach on one named terminal, guarded by
identity at the moment it fires; away, a mistaken End costs one reopen. On
either sealed door a fresh open answers `started` — the terminal handle is
**loopback reply-only**, to the panel, and never crosses a phone door; the
`mission` snapshot section carries no handle either. Pinned by
`test_mission_control.py`.

**`rebuild_app` is chosen on both tuples**, each its own decision: no payload, `post` never the queue, never replayed (`ReceiptLedger.neverReplayed`); it builds the working tree as it stands and replaces the installed app. Away it rides the lease, the app's Face ID unlock and the receipt token like every write, the bot's Write grant decides for the bot, and `rebuild_away_supported` on `_pipeline_writable()` tells the phone to offer it (an older Mac sends no key, so the tile stays dim away). An away `review_start` ticking Rebuild or Restart (ids `rebuild`, `restart`, `rebuild-…`, `restart-…`) is still refused: the person chose the press, not a review run.
The Chief Agent's own press (`request_standing_rebuild`, a Lead's `standing_decision`) is on no door (`docs/chief-agent.md`).
`request_rebuild` hands the press to the menu-bar app, whose one in-flight flag is the gate (200 means *asked*), and refuses while restarting or a press token the stamp says already ran, so a replay after the restart never builds twice; loopback twin `APP_ACTIONS`. The `rebuild` section holds no path (`last_error` is home-redacted), seeded from `rebuild-stamp.json` (`test_rebuild_verb.py`).

## The sealed `state` read is conditional

**The sealed `state` read is conditional, on both doors at once.**
`ApiServer._state_answer` is `_sealed_run`'s whole `state` branch, so
home and away gained this once rather than twice, and `state` is still a
*read* on neither action tuple. Every full answer carries
`state_digest`; a phone may quote it back as `digest`, and when the
Mac's own picture still fingerprints the same the reply is
`{"unchanged": true, ...}` — under 200 bytes against the picture (~780 KB with a large board, the board alone a measured median of ~776 KB; the budget below caps it). The digest
is a **cache validator, never a credential**: the frame is already
authenticated by the seal, so a plain `==` is right and
`hmac.compare_digest` would be cargo cult, and a digest of the wrong
shape is *ignored* (full payload, 200) rather than refused — the shape
check is `expected_done_token`'s without its refusal. `unchanged` is a
**present key set to true**, deliberately the opposite convention from
the panel's `?sections=changed`: the phone's `Snapshot` decodes every key
tolerantly, so an omission-marked body would decode into a valid *empty*
snapshot — a blank fleet, a blank board, a needs-you count of zero — and
`Client.swift`'s `applyState` is the one place a state body becomes the
screen, reading the marker before any `Snapshot` decode.
**`_POLL_ECHO_FIELDS` sits beside `_CLOCK_FIELDS` and is applied at the
digest alone**: `last_frame_at`, `last_ok_at` and `failing_for` move
because *this poll happened*, so without them away would never match and
the feature would silently do nothing; `_broadcast` strips none of them,
so the panel's frames stay byte-identical, and `/api/state` and
`/api/events` carry no `state_digest` at all. A stream frame whose only
movement is one of the three is deferred `BROADCAST_ECHO_INTERVAL` (15s),
never dropped and never stripped, so the panel's Devices rows stay honest
at most that stale. Unlike `_broadcast`, an
unchanged answer is not deferred — it **is** the answer — so a field
wrongly in that set costs a permanently stale screen, which is what the
phone's 60s full-resync floor (`PhoneClient.fullStateFloor`) bounds to
one minute. A picture whose `generated_at` is older than the one the phone
applied applies nothing and drops no digest (`PictureOrder`,
`docs/phone-contract.md`, *The phone keeps the last picture*). The held digest
is memory-only and dies with the pairing;
the 4s/8s check-in cadence is untouched. An older phone quotes nothing
and an older Mac ignores the quote: both get today's full payload.

**The answer is partitioned by section (23 Sep 2026).** Every full
answer carries `section_digests` — one SHA-256 per `_OMITTABLE_SECTIONS`
key present, over the same clock- and echo-stripped canonical JSON
`_flush` compares (six sections wait for the figures beat, below; the whole
digest is made from the section digests and what lies outside them,
`ApiServer.phone_state`) —
and a phone may quote them back as `sections` beside `digest`. A section
whose quote still matches is **left out and named in
`sections_unchanged`**, a present top-level list: the marker, never
absence, because on this door an absent key still decodes to the
section's default. The omission and the list come from one variable, so
they cannot disagree. The phone keeps a section only when it is on the
named list **and** the answer's digest for it matches the one it quoted,
carrying it from the last answer as it came off the wire (never the
screen, whose board holds the spliced Done archive) into the fresh
decode before `snapshot = decoded`; on any
mismatch it applies nothing, drops both held digests and asks for the
whole picture next time. The Mac keeps no per-phone memory — the phone
quotes what it holds every time — and a malformed or unknown quote is
ignored (`_valid_section_quotes`), never refused. The short
`unchanged: true` line is byte-identical, `_CLOCK_FIELDS` and
`_POLL_ECHO_FIELDS` are unchanged, `fleet_figures` rides every full answer,
and the loopback `/api/state` and SSE carry none of it. The relay
socket push is always a whole picture: it quotes no `sections`, so it
never carries `sections_unchanged`, but it does carry `section_digests`,
which the phone holds as from any full answer. The phone quotes `sections` only
beside `digest`, so `fullStateFloor` still forces a whole picture once a
minute — the resync bound the section digests inherit — and only a whole
answer resets that floor or is remembered as the held picture. An older
phone gets the whole picture plus one key it ignores; a newer phone
talking to an older Mac receives no `section_digests` and so quotes
nothing. Pinned by `test_unchanged_state.py` and
`test_phone_section_delta.py`.
**The figures beat (30 Dec 2026).** Cost, context, running time, the tool in
use and a working agent's latest words move at every reading; counted as
news they sent the whole agent list, or the whole board, for one cent. So for
`agents`, `board`, `collaboration`, `mesh`, `work_road` and `vitals` the Mac
holds `(news hash, full hash, since)` per section and per variant (finished
cards in or out, phone or paired bot), and the section's digest is a hash of
the held pair (`ApiServer._beat`). The pair is replaced when the news hash
moved, or once `PHONE_FIGURES_SECONDS` (30) have passed and the full hash
moved. **Only the digest is held, never the content**: a section that is sent
carries its freshest values. News for `agents` leaves out `metrics`, `trend`,
`current_tool` and the order inside a bucket, and for a running row also
`last_text`, `last_summary`, `subagents` and `subagent_rows`
(`phone_agents.news`); a row that stops running changes bucket, which is news,
as is every field not named here. News for `board` leaves out a card's
`run_figures`, `run_estimate`, `review_merge_estimate` and `goal_line`, and a
`speed_up` row's `line`, `running`, `limit` and `planning`: which projects are
sped up, and until when, is news, so the phone's Stop goes at once. The other four have no news of their own and follow the beat, and
`fleet_figures` is on it inside the whole digest. One beat serves every phone
and the socket push: it is a function of the Mac's picture, never of a phone.
After a restart nothing is held, so a quoted digest usually matches nothing
and the picture comes whole (byte-identical content still gives the same digest,
and an `unchanged` answer, which is then true); the phone's 60 s floor bounds a mistake to a minute.
`fleet_activity` (the phone's Map) does not wait. Pinned by
`test_phone_board_delta.py`.
**The phone's agent row is lean (30 Dec 2026).** `phone_agents.lean` sends
only what `ios/BobPhone/Models.swift` reads, an allow list held to the Swift
decoders both ways by `test_phone_big_board.py`, so a new agent field does not
reach the phone by itself. A field at the decoder's own default stays on the
Mac (except where the phone reads it with `maybe` and zero means something),
and `cost_usd`, `ctx_used_pct`, `ctx_pct_per_min` (kept on its side of
`Trend.steadyBand`) and `ctx_runway_seconds` are rounded to what is drawn. The
paired bot keeps the whole rows. **A waiting card carries no `lead_face`** on
any phone picture (it follows who is on screen, and moved on hundreds of cards
at once); the phone draws the area's usual lead. Cards in the queue, at work or
waiting on a person keep theirs (`phone_board.stays_whole`), and epic rows
carry no `made_by`. **Cards are prepared once** (`phone_board.Prepared`, one
board per variant): the same board object is answered without touching a card,
and on a new board a card whose `marshal` key is unchanged reuses its rows,
sizes and digests.
**The board rides as a per-card delta (14 Nov 2026).** The board is the
largest section (a measured median of ~776 KB embedded,
`tools/phone_board_measure.py`). A phone that can merge a partial board
adds `"cards": "delta"` beside `sections` (never alone). When the board
changed, the quoted `sections.board` is a version the Mac still remembers
and the cards can be keyed, the board comes back with `cards` holding only
the cards whose clock-stripped news moved, `card_order` naming every id in
the Mac's order and `cards_delta: true` - the panel's `?cards=delta` shape
(`CARDS_DELTA_KEY`, `CARD_ORDER_KEY`), the other board keys whole. The
memory is a Mac-wide, memory-only ring of the last `PHONE_BOARD_VERSIONS`
(8) boards, keyed on the board digest the phone already quotes
(`ApiServer._phone_boards`, per-card SHA-256s of the *first* board seen
under each digest; the answer compares this board's fresh ones, so a card
whose figures moved inside a beat rides the next delta): no per-phone state, no
upstream bytes, and a function of the digest, so a forged quote yields
at worst a whole board. Every full board fingerprinted in `_state_answer`
feeds it; the relay socket push stays whole and sends no `cards`. The whole
board comes when `cards` is absent (older phones quote `sections` and
cannot merge), the quote is not in the ring, after a restart, or when a card
id is missing or repeated; an older Mac ignores the key. The short line,
`sections_unchanged`, the digests, `_POLL_ECHO_FIELDS` and
`_CLOCK_FIELDS` are as before, `phone_board.fit` runs first, and
nothing new rides the picture but ids and a bool. Pinned by
`test_phone_board_delta.py` (sixty cards, one moves: under a tenth of the
bytes), `test_unchanged_state.py` and `test_phone_section_delta.py`.
**The phone's picture is budgeted, because a frame the phone cannot open is
a check-in that fails without a word.** (*A board too big for one check-in*.) The phone refuses a frame that
inflates to `RELAY_FRAME_MAX_BYTES` or more, and the reply embeds the picture
as a JSON string with its escapes doubled. The board gives way in steps
(`phone_board.fit`), each only as far as `PHONE_PICTURE_MAX_BYTES` asks:
every field at the phone's own decode default leaves (`DEFAULTS`, checked
against `Models.swift` by test); a waiting Prep or Backlog card becomes a
**short row** (`SHORT_DROPS`: no prompt, summary or run figures,
`prompt_truncated` true with no prompt is the mark; `dependencies` stay,
because the phone writes them back); then Done leaves, oldest first; then
Prep and Backlog, oldest first, `LEAVE_STEP` at a time so the set does not
churn. A card somebody waits on, works, queues or was refused stays whole
(`stays_whole`), whatever its column. The board then carries
`cards_withheld` (how many are missing in all) and, where open cards are,
`cards_left_out`: `{token, counts: {project: {column: n}}, places: [n]}`, present keys taken before either digest
(`places`: for each left-out card, in `open_cards` order, how many sent cards
stand before it, which is where the phone puts it back). A short row that waits
on an unmet card keeps its `dependency_line`. The paired bot has the same frame
limit and no second read, so its short rows say `shortened: true` and its board
`shortened_note` (`phone_board.say_shortened`). The
phone fetches those rows with the sealed `open_cards` read, counts what is
still missing in every number and says it in words; it never draws a zero
for cards the Mac holds. The full card (`card` kind) carries `listed`, the
board's own row, which completes a short one. An older phone ignores the new
keys and draws the short rows; an older Mac sends neither, and a project's number is
then said as "N+". Finished cards past the Mac's limit
(`done_archive_cards`) never come: once Done is read to its end the phone says
"Older finished cards are on your Mac." A Done of more than one page is read
again at most every 20 s. `phone_board_fitted` counts how often each step is
reached. `relay.seal_frame` refuses a frame
whose plain size reaches the cap, not only its deflated wire, so anything
still too large becomes the sealed `err` the phone words. Pinned by
`test_phone_picture_budget.py` and `test_phone_big_board.py`.
An agent row may carry `message_queue`, the daemon's composed list of that session's waiting and undelivered messages, with at most an 80-character excerpt of the person's own message for three kinds and no row id, digest, phone mark or source token (`docs/steering-queue.md`, *What the agent detail shows*). Each item also carries `message_id` (a random mark, `""` where neither act is offered), `can_cancel` and `can_resend`; they ride the sealed doors as part of the row and open nothing there. Their two verbs, `waiting_message_cancel` and `waiting_message_resend`, are **desk only**: `POST /api/action` with `session_id` and `message_id` behind the desk token and Origin, on neither `LAN_ACTIONS`, `REMOTE_ACTIONS` nor `SESSION_ACTIONS` (*Taking a message back, and sending it again*, there).

**A board card's `lead_label` rides both sealed doors** (the name of the Lead
Agents tab following the card, `docs/chief-agent.md`), as an ordinary card
field: it survives `phone_picture` and a changed name moves that card's digest
alone. Nothing else of the coordinating record goes with it: no terminal
handle, brief, session id or milestone mark, and nothing of what the Lead may
press.

## `POST /api/upload` has its own body rule

**`POST /api/upload` is LAN-only and is the one route with its own body
rule.** `_read_request(reader, body_rule=None)` decides `(cap, timeout)`
*after* the request line **and headers** are parsed; `None` keeps
`MAX_BODY_BYTES` / `READ_TIMEOUT` for both callers, and `_lan_body_rule`
widens this route **only for a header frame that verifies** (`X-Bob-Frame`
opened under the channel's home key, kind `upload` or `dictate` (below), **without noting the
counter** — the handler opens it again through `_home_open` and would
otherwise refuse its own request as a replay) — the body is read before
any handler runs, so a rule that did not open the frame would let a
stranger on the same Wi-Fi make the daemon buffer 20 MB per connection
before its 403. It is not a second authorisation gate: `_home_open` still
runs per request. Widened to `attachments.MAX_ATTACHMENT_BYTES + 1024`
and `UPLOAD_READ_TIMEOUT` (60s) — the headroom so an oversize file is
refused *in words* rather than by a dropped connection (and it covers the
blob's 28-byte nonce and tag), and the timeout because a 20 MB body over
Wi-Fi outlives 10s. The blob is opened and stored in **one**
`run_in_executor` call (`_open_blob_and_store`) so the loop never holds a
20 MB AEAD; a blob that fails to open is an inner 403 in words. **The
frame the body rule opened is the frame the handler accepts**
(`_Request.preverified`, `_home_accept_preverified`, consumed once per
connection): the phone's 4s poll is not held during an upload, so a
`state` frame with the next counter routinely lands mid-body, and
re-running the replay test at the end of the body refused every photo
over a few seconds. The cost, stated: a captured upload header replayed
*during* the real upload's flight verifies too and buys that one
connection the widened cap; its blob cannot open without the key, so
nothing is written, and the window closes when the real upload lands.
`/api/action`'s cap is a security
boundary and is pinned unchanged. The write itself is
`attachments.store_upload` on the executor, which re-checks every bound and
returns the **stored** path post-dedupe; the caller records that, never the
name it asked for. There is deliberately **no LAN verb for reading or
deleting a staged file** — an abandoned staging folder is the 24 h orphan
sweep's job. A folder holding only pictures is kept 30 days
(`attachments.CHAT_PICTURE_KEEP_SECONDS`): a picture sent in a chat is named
by no card and stays on screen.

### A voice clip becomes words

A paired device sends one sealed voice clip to `POST /api/upload` and gets
its words back, turned into text on this Mac only (`dictation.py`,
`ClipWords.swift`). The same door and lock as a picture: `X-Bob-Channel`,
`X-Bob-Frame` and a `relay.seal_blob` body bound to the frame's id.

**Request.** Frame kind `dictate`, header body `{"v": 1, "format":
"pcm_s16le", "rate": 16000, "channels": 1, "bytes": N, "lang": "en-US"}`.
`lang` is optional, a language tag of at most 16 characters. The blob is the
raw little-endian samples; `N` is their length before sealing, even, 9,600
(0.3 s) to 1,920,000 (60 s).

**Reply.** A sealed `reply` in the upload's envelope. Success is `{"ok":
true, "v": 1, "text": …, "lang": …, "on_device": true}`: one line of 1 to
2,000 characters with no control characters, `lang` the one that was used.
Otherwise `{"ok": false, "reason": …, "detail": <one sentence>}`:

| Reason | Inner status | When |
|---|---|---|
| `bad_sound` | 400 | a header this Mac does not take, or a wrong length |
| `not_opened` | 403 | the blob does not open under this frame |
| `not_allowed` | 403 | the helper bot, whatever its Write grant |
| `nothing_heard` | 409 | no words in the sound |
| `not_on_device` | 409 | this Mac cannot do that language by itself |
| `mic_consent` | 409 | speech recognition is not allowed for Dark Army |
| `not_ready` | 409 | no panel to listen, it went away, or listening broke off midway |
| `too_long` | 413 | the header says over 60 s, or over 2,000 characters |
| `busy` | 429 | one clip is already in hand, or the person is talking at the Mac |
| `timed_out` | 504 | no words within 40 s |

**Limits, as plain facts.**

- The larger body (1,920,000 + 1,024 bytes) is for a verified `dictate` frame
  alone. A stranger and the bot keep 256 KB.
- The bot gets `not_allowed` up to 256 KB; above that the connection closes
  with no answer.
- Over 60 s is `too_long` only when the header's `bytes` says so and the body
  fits the cap. A larger body closes the connection unread, so the client
  stops at 60 s itself.
- The whole body must arrive within 20 s (a picture keeps 60 s).
- Unlike a picture's captured header, a captured whole clip does open, so a
  replay during its own flight may be heard again, its answer sealed, at worst
  costing the real clip one `busy`.
- The 40 s start when the body is in; the client counts its 45 s from the
  last byte it sent.
- With no `lang` the Mac uses its own language, never English instead. A
  named language may be met by another region of it.
- Only speech recognition is needed: no microphone is opened, and the Mac
  never asks for a permission because of a remote request.
- One listener at a time: another clip, or the person talking to Dark Army at
  the Mac, is `busy`.
- Words over 2,000 characters are refused, never cut.
- A wrong format, an unknown `v`, a clip under 9,600 bytes and a malformed
  `lang` are all `bad_sound`.
- `board.dictation_supported` is in every sealed state, the one read away
  from home and the bot's included. It says only that this Mac knows the
  request; away from home the client must not offer it.

**The private line.** The daemon hands the samples to the panel over the
panel's stdin (`clip_words`, `clip_drop`), which no third process can read,
and the words return on its stdout (`clip_words_done`). No route serves a
voice and no file is made. Sound and words are held in memory and released on
every way out; no log, event, access-log line or diary row holds them. They
are released, not overwritten, and macOS may page memory to its encrypted
swap: the promise is "not kept", not "wiped".

**What it is not.** Not an action (on neither phone tuple), not on the relay,
not a plain route. The counter is noted durably and the preverified-frame
rule above applies.

## The parity verbs are on both phone tuples

`spawn_terminal`, `wrap_up`, `board_reorder`, `board_accept_outcome`,
`board_request_revision` and `mission_tab_rename` (3 Dec 2026) are each their
own line on `LAN_ACTIONS` and on `REMOTE_ACTIONS`, each home and away its own
decision. The three board verbs also sit in `_LAN_BOARD`; the other three are
routed by `_lan_run` to the helpers the panel's intercepts call, never the
`_foo_request` intercepts, which check the loopback token.
`parity_verbs_writable` on `_pipeline_writable()` is their version marker. **The paired bot is refused three of them**, `board_accept_outcome`, `board_request_revision` and `spawn_terminal` (`ApiServer.BOT_NEVER_ACTIONS`, `BOT_NEVER_REFUSAL`): the bot inherits both tuples and `_sealed_run` asks only its Write grant, so `_lan_run` judges it by the verified sender, the way `set_bot_access` refuses the bot itself, at home and away, Write on or not. A Write grant lets the bot move the board and talk to sessions; deciding an outcome is a person's call, and an agent never starts card-less work. On the Chief Agent's, the Delivery Agent's and the Scout Agent's sessions (`BobDaemon.chief_owns`) the bot is also refused what types into them or answers their dialog (`BOT_NEVER_INTO_CHIEF`, the stream's `I` frames; `BOT_CHIEF_REFUSAL`), because what is typed there counts as the person's own words (`docs/chief-agent.md`, *Typing /waiting*). Nor may it close one of those three tabs (`mission_tab_close`, `BobDaemon.standing_tab`, `BOT_STANDING_CLOSE_REFUSAL`); any other tab it may. It is also refused, 403 and never dropped, any payload naming `change_request`: the next run is told those are the person's words and that they outrank the plan.
`scouting_add`, `scouting_plan` and `scouting_delete` (16 Dec 2026) join both tuples and `BOT_NEVER_ACTIONS` on their own lines, take one string each, re-check every idea at the press, and the phone never replays the first two (`docs/scouting.md`). `autopilot_fix` (13 Dec 2026, **Fix with an agent** on an Autopilot goal's Trouble) joins both tuples and `BOT_NEVER_ACTIONS` and is never replayed by the phone: one field, `goal`, bounded to 80 characters; the Mac composes the prompt and picks the goal's own folder, and the reply is `started` or a refusal in words. `spawn_terminal` runs `open_adhoc_terminal` with every guard it has under
`_dispatch_lock` (the launcher switch, the cooldown, the launch bounds, the
enrolment ledger) and answers `started`, never the launcher's detail, which
may carry a terminal handle. The phone's `wrap_up` is `close_terminal` with `by_person`
(`close_session_terminal`: the stopped gate at the press, a running session refused in words, an open permission prompt refused, no `/clear` ever typed). `wrap_up_or_close_session` and its `/clear` fallback stay for the loopback close-out script alone. Away every one rides the lease, the
app's Face ID unlock and the receipt token; `spawn_terminal` is never replayed by the phone after a restart (`ReceiptLedger.neverReplayed`). The away terminal is **not** a
held-open route: the relay's mailbox and socket lanes carry sealed request and
answer pairs, so streaming it would need a new relay frame kind; the phone asks
the existing sealed `terminal` read on a 4 s loop, with the check-in's own terminal leg skipped while it runs so both stay inside `RELAY_MAX_FRAMES_PER_MINUTE` while a terminal is on screen
instead (`docs/phone-contract.md`, *Live when away*). Pinned by
`test_phone_parity_verbs.py`.

**`chief_queue_answer`** (21 Dec 2026, the person's question queue,
`docs/chief-agent.md`, *The question queue*) is chosen on its own line on both
tuples: answer-only (one `id` with an `option` or a `text`, or a `group`, each
a string the door bounds at 64, 4 digits and 1000 characters), judged by the
verified sender and on `BOT_NEVER_ACTIONS` because an answer is a person's
decision, and `chief_ask_dismiss` stays loopback only. An `id` beginning
`confirm-` names the confirming entry, so one press may settle up to 8 listed
questions, risky ones included; it is not the bot's. One press may carry
several typed entries (a `group`), each with its own mark
(`docs/steering-queue.md`, *The phone's mark*). The queue on the wire,
`mission.chief_asks`, carries no session id; question words already cross the
sealed door inside `mission` and must never reach a push body or the Live
Activity, which stay closed sets. Pinned by `test_chief_queue.py`.
`mission.chief_held` rides the same way (no session id), and **Show it to me
now** is `chief_queue_snooze` with `choice: wake` on a held id, so no door list
changes.

**`chief_queue_snooze`** (21 Dec 2026, `docs/chief-agent.md`, *The question
queue*, *Snooze*) is chosen on its own line on both tuples, on
`MISSION_ACTIONS` (the Mac's desk token) and on `BOT_NEVER_ACTIONS`: putting a
person's blocking question out of sight is the person's call. It reads one `id`
(at most 64) and a `choice` (`hour`, `morning` or `wake`), names no session and
is pinned by `test_chief_queue_snooze.py` and `test_phone_parity_verbs.py`. A
several-part answer is the same `chief_queue_answer` with numbered string
fields, `option_1`…`option_4` (a digit) and `text_1`…`text_4` (at most 1000),
because the phone's `post` carries strings only.

## The terminal stream is a sealed held-open route

**The phone reads and types into a Dark Army-hosted terminal on the
same stream the panel does, sealed.** `POST /api/terminal/stream` on the
phone door (`_serve_lan_terminal_stream`) is the one route held open
after its answer. The body is one `relay.seal_frame` in the `relay.HOME`
namespace whose `kind` is `terminal_stream` and whose `body.session`
names the session; `_home_open(..., expect_kind="terminal_stream")` is
the verifier, and **nothing is sent before it verifies**: an unpaired
channel or an Origin is a plain 403 with no head; a frame of another
kind, a missing session and a session Dark Army does not host
(`TERMINAL_NOT_OWNED_REFUSAL`) are sealed `err`s — `200 text/plain`, the
status inside — that only the keyholder can read. The head
(`SEALED_CONTENT_TYPE`, `application/x-bob-terminal-sealed`) is written
only after `terminal_attach` succeeded. `terminal_stream` is a **kind on
the verifier, not an action on `LAN_ACTIONS`**: typing through it needs
no lease because a verified home frame *is* the proof of proximity that
arms the lease (`_home_admit`, durable for this kind as for `action` and
`upload`), and the away door has no such route — `REMOTE_ACTIONS` is
unchanged.

**The codec.** `terminal_stream.serve` takes a `codec`; the loopback pane's
is `PlainCodec` (identity — the panel's contract is byte-for-byte what it
was) and this route's is `SealedCodec(key, stream_id)`, `stream_id` being
the opening frame's `id`. Every down frame (`D` bytes, `X` exited, `E` a
refusal) is `kind + payload` sealed by `relay.seal_blob` under the home
key and carried as one outer `Z` frame; every up frame (`I` keys, `S`
size, `P` ping) is unwrapped the same way. There is no counter inside a
blob: the position is the AAD — `relay.open_blob`'s
`<stream_id>|m2p|<n>` down and `<stream_id>|p2m|<n>` up, `n` counting
from 0 in each direction — so a captured frame opens only in its own
position on its own stream, and a replay, a reorder or a tampered byte
fails to open and **closes the socket** (TCP does not drop, so a gap is
tampering). The outer kind byte is always `Z`: not even the exit event
leaks. The phone half is `SealedTerminalStream`
(`ios/BobPhone/TerminalStream.swift`, whose codec and head parser are
byte-pinned to the panel's by `test_phone_terminal_stream_drift.py`),
opened through `HomeChannel.openTerminalStream`, which spends the
channel's own `sendCtr` — a poll landing between seal and send can make
the opening frame stale, answered as a sealed `err` with `ctr_expected`,
which the channel fast-forwards on and the coordinator reopens once.

**The opening paint is one or more `D` frames, in order.** The first
thing down every stream is `Screen.paint()` — the emulator's own drawing,
scrollback included — and a wide screen that drew a truecolor picture
paints past `MAX_FRAME_BYTES` (4 MiB, the outer frame cap both clients
pin). `serve` slices it at `PAINT_CHUNK_BYTES` (half the cap) or the
codec's `max_plain`, whichever is smaller, and writes the slices from the
one sender coroutine before the live queue is read, so a boundary inside
an escape sequence is safe: one socket, one writer, an incremental parser
on the other end. **The sealed budget is the wrapped frame, not the
slice**: `relay.seal_blob` adds exactly `relay.BLOB_OVERHEAD_BYTES` (a
12-byte nonce and a 16-byte tag, no deflate and no base64 on this route)
and `SealedCodec.wrap` folds the one kind byte into the plaintext, so
`SealedCodec.max_plain = MAX_FRAME_BYTES - 28 - 1` and a slice of exactly
that many bytes is a `Z` frame of exactly `MAX_FRAME_BYTES`; each slice is
one more sealed position, in order, and the phone's codec needs no change.
A send that fails for any reason other than the peer hanging up
(`CancelledError`, `ConnectionError`, `OSError` stay silent — a line there
would fire on every pane close) is one `logger.exception` naming the
handle and one best-effort `E` frame in `STREAM_SEND_FAILED_REFUSAL`'s
words; `encode` composes the whole frame before `writer.write`, so the
failed frame wrote nothing and the `E` lands in sync. The panel holds
that sentence across its own reconnect (`TerminalNoteHold`: `refused`
records, `opened` repeats what is held, `received` clears it once on the
first `D`), so it no longer blinks away once a second.

**Bounds at home.** `MAX_QUEUED_BYTES` (8 MiB queued for a client that is
not reading, then dropped — now a logged line and an `E` frame rather than
silence), the coalescer's `PAINT_CHUNK_BYTES` bound (one further
`ptyhost.DATA_FRAME_BYTES` item may overshoot it),
`STREAM_MAX_UP_FRAMES_PER_MINUTE` (600, a sliding count on this route
only; over it the socket closes), and **one stream per device**
(`MAX_LAN_STREAMS_PER_DEVICE`, `_lan_streams`, oldest first): a second
opening from the same device hangs up on the first, and the eviction reads
the constant rather than assuming the one. The phone restates its last `S` every
`STREAM_HEARTBEAT_SECONDS` (5) as the keepalive on a socket nothing else
times out; the server enforces nothing on it. Keys go to
`terminal_stream_input` under the desk's rules (no drain wait, no prompt
refusal, `TERMINAL_MAX_RAW_BYTES`). Sizes go to
`terminal_phone_resize`, which honours them only while
`_panel_focused_sessions()` does not name the session — **the width has
one owner at a time**, stated under `docs/phone-contract.md`'s terminal
section; the reverse hand-back is `_panel_pane_size`, re-applied by
`note_panel_terminal` when the pane comes back. That set is the pane's
`panel_terminal` heartbeat **alone**: the pane states its session id only
while the panel can be seen and clears it on hide, so anding in
`panel_visibility` — a verb nothing has sent `True` since the panel's
visibility heartbeat was removed — made the rule permanently inert.

**Removing a device cuts what it has open.** A stream's `SealedCodec` holds the key for the life of the socket, so forgetting the key in the ledger does not reach it. `BobDaemon.unpair_device` therefore, only after the ledger write succeeded and with nothing awaited in between, calls `ApiServer.hang_up_device`, which **aborts** the transport of that device's open streams (`_lan_streams`), of a stream its newer one replaced that has not ended yet (`_lan_replaced`; the replacement closes politely, and a stalled one would go on receiving output) and of its uploads whose header verified and whose body is still arriving (`_lan_uploads`). `writer.close()` is not enough: it first waits for the write buffer, so a phone that stopped reading (a frozen screen) stays subscribed for as long as it likes. The second lock is per frame: every `I` and `S` frame is checked against `devices.is_paired`, so one already buffered when the removal ran types and resizes nothing, and an unreadable ledger refuses. A line or raw key from that device still waiting in a steering lane is refused at its turn (`docs/steering-queue.md`). Other devices' streams, the Mac's pane, the session and its terminal are untouched, and the pty broker is never involved. The removed phone sees a plain close; its next request meets the 403. A removal that cannot be saved cuts nothing, leaves the device paired and can be pressed again. Pinned by `test_terminal_socket.py`, `test_lan_upload.py`, `test_steering_daemon.py`, `test_steering_recovery.py`, `test_relay_ws.py` and `test_lan_access.py`.

**That set owns the width and nothing else.** `_alert_suppressed()` reads
the same predicate and keeps the `_panel_on_screen()` conjunct at *its* call
site, so alert behaviour is unchanged (and, in production, still inert).
Suppressing an alert is a far stronger claim than owning a width: the list
`_deliver_alerts` drains feeds the Mac's banner **and** the phone's push, and
`client.visible` is true of a panel left open on a monitor the person has
walked away from — so a live pane-focused suppression would mute an agent's
buzz on a phone in that person's pocket, indefinitely. Widening it wants a
frontmost-grade signal of its own, not this one.

**Away, the same emulator is fed by the poll.** iOS suspends background
sockets, so the stream is a foreground, at-home thing; away the phone
asks the sealed `terminal` read (a *read*: no lease, neither action
tuple) with `grid=0` and a `since_bytes` cursor, **one hop per 8 s poll
and never a `more` loop**. `BobDaemon.terminal_frame` answers `-1` — or a
cursor that fell off the ring (`ring_overflowed`), or one from another
life of the pty — with `Screen.paint()` and `painted: true`, never the
raw ring, which begins mid-sequence; otherwise the bytes since the
cursor, at most `TERMINAL_POLL_RAW_BYTES` (192 000 raw, 256 000 as
base64, inside one sealed reply under `RELAY_FRAME_MAX_BYTES`), with
`data_more` when the rest is waiting and `bytes_read` the cursor to quote
back. **The paint is bounded the same way**: a `Screen.paint()` over
`TERMINAL_POLL_RAW_BYTES` — a picture with its history — would not inflate
on the phone, so the painted leg carries the first slice with
`painted: true` and `data_more: true`, `bytes_read` the terminal's cursor
at that moment, and keeps the remainder in `BobDaemon._terminal_paint_tail`
(`(handle, viewer)` → anchor cursor, stamp, bytes; memory only, **one
entry per hosted terminal per viewer**, replaced by that viewer's next
paint). The viewer is the device id the seal already proved (`""` on
loopback), passed server-side and never a field on the wire: every paired
phone polls the same handle, and a second phone opening the terminal
mid-drain must neither replace the first's remainder nor take its next
slice. A forgotten handle drops every viewer's entry. The phone quotes that cursor back
on its next check-in — nothing new on its side, the cursor is the only
state it carries — and is answered from the tail **above** the ring test
(so a busy terminal cannot restart a drain under way): the next slice,
`painted: false`, `ring_overflowed: false`, the same `bytes_read`, and
`data_more` telling the truth until the last, after which the ring leg
resumes from the anchor. A poll quoting any other cursor drops the tail;
a handle the pty has forgotten or a tail older than
`TERMINAL_PAINT_TAIL_SECONDS` (120 s) is pruned on the next pass. A
multi-megabyte paint therefore fills in over several 8 s check-ins.
`grid=0` skips the row walk and `history` (`rows_changed: []`,
`unchanged` still stated). That reply is one of the at most five frames a
poll spends (state, usage, log, terminal, conversation, while the
conversation screen is up); no relay frame kind is added. Keys away
ride `terminal_input` with **`bytes`** (base64, raw, the desk's rules —
`BobDaemon.terminal_input` no longer refuses raw input from the phone;
the gates are pairing, the lease, Face ID, the receipt token and
`RELAY_MAX_KEY_WRITES_PER_MINUTE`), counted on the device's own key
bucket beside the writes bucket (`relay.write_bucket_kind`, both relay
doors), so keystrokes never spend an answer's allowance; the `text` line
route stays a write; a string that is
not base64 is 400 in words. The `text` route keeps every refusal for an
older phone app. `terminal_stream_supported` on `_pipeline_writable()` is
the version marker: absent decodes false and the phone draws the
terminal as one sentence, never a blank emulator. Pinned by
`test_terminal_socket.py` and `test_terminal_stream.py`.

## The loopback door has two tokens
**A local process is the loopback door's second attacker**, beside the browser page `api_server.py`'s docstring answers: every program running as this user — every agent Dark Army starts among them — reads any file the daemon writes, so the door holds two tokens, both in `X-Bob-Token`. **The desk token** (`ApiServer.token`) is minted with `secrets.token_urlsafe(32)` at every `start()`, lives in memory only and opens every loopback write and token-gated read (`_authorised`: `hmac.compare_digest`, then `_origin_ok`); it reaches the panel over the menu-bar app's private stdin pipe alone (`BobDaemon.desk_token()` → `_push_panel_context` → the `context` line's `desk_token` → `PanelContext.deskToken`), never a file, the environment, an argv, a snapshot or a log line, and a panel refused 403 sends `context_refresh` (at most once a second) for the context again. **The session token** (`ApiServer.session_token`) is the file that already existed, `~/.dark-army/api-token` (0600, `load_or_create_token`, never re-minted — so an older build after a downgrade reads the same file and works as it did), and opens `SESSION_ACTIONS` and `SESSION_READS` alone (`_session_authorised`: two `compare_digest` calls, an empty token matching nothing, the same Origin rule): `close_terminal` **without** `by_person` (with it, the board's third door into Done, the request falls through to `_route`), `close_refinement_terminal`, `reveal_panel`, and the conversation, knowledge, scout-report, plan and manual-check reads; `/api/terminal/stream`, the resizing `/api/terminal`, `/api/access-log` and `/api/scratch-space` (how much room the agents' temporary folders take) and `/api/pilot-lessons` stay desk-only, `scratch_free`, `pilot_lessons_save` and `pilot_lessons_restore` are desk verbs on neither phone tuple, and every other verb answers `403 {"error": "forbidden", "detail": DESK_TOKEN_REFUSAL}` to the session token and plain `forbidden` to a guessed one. **Why a pipe**: `ps -E` shows another same-user process's environment and argv, so those are the file again; a pipe's contents reach no third process; the Keychain's ACL follows the code signature, which ad-hoc builds change on every `build.sh`, and the close-out helper (never `by_person`) keeps the file and the session tier. **The person's own tools** read `DARK_ARMY_DESK_TOKEN` (`relay_bot.post_loopback`, `tools/permission_hold_livefire.py`, `tools/board_link_dependencies.py`), copied from Settings → Advanced → Copy desk key (armed, then confirmed), and say where to get it when it is unset. **What this is not — a sandbox**: a session-token holder can still close any session's terminal (loopback carries no peer identity, and a same-user process can `kill` any pid anyway), pop the panel and read the session-tier reads; a process that can attach a debugger to the panel or the app, the clipboard while the desk key sits on it, and a shell that exported `DARK_ARMY_DESK_TOKEN` (visible to `ps -E`) still reach the desk token. `request_id` stays on `/api/state` for the phone's lock-screen Allow; it is harmless because the verdict is a desk verb. An older panel fed by a newer app ignores `desk_token` and is refused as session tier; `build.sh`'s freshness gate keeps that pairing off an installed build. Pinned by `test_api_server.py`, `test_menubar.py`, `DeskTokenTests.swift` and `test_ship_close_out.py`.
## The relay is the second door

**The relay is the second door, and it is sealed** (`relay.py` /
`relay_client.py`; the mailbox itself lives in `relay/`, deployed on
Vercel outside this repo's build): the Mac reaches *out* and long-polls
for ChaCha20-Poly1305 envelopes keyed at pairing time, opens each with
`relay.open_frame` and answers through `ApiServer._remote_run` — the
same `state()` / `_usage_report_for` / `_lan_run`, but behind
**`REMOTE_ACTIONS`, its own tuple and never `LAN_ACTIONS`**: at home and
from anywhere are two decisions, and one shared list made them one —
`answer_questions` reached the internet that way, added for the phone at
home by a plan with no reason to think about the relay. It starts as a
copy and may never exceed `LAN_ACTIONS` (pinned). Plus one extra check:
an away window armed **only** by `relay.note_lan_proof` inside
`_home_open`, after a home frame verifies — a refused frame arms
nothing. **How long one check-in buys is a per-device grant**,
`lease_days` on the `relay.json` channel entry, chosen at this Mac from
`relay.LEASE_DAY_CHOICES` (1/3/7/14 days, `LEASE_DEFAULT_DAYS` = 1) and
dying with `forget`; an entry written before grants existed reads as the
default, never as off. `note_lan_proof` reads it and is still the **one**
site that may move an expiry forward — `set_lease_days` writes
`min(existing, now + days)` and so may only clamp down, which is why
shortening bites at once and lengthening waits for home, and why nothing
the phone does from away can extend its own window. `0` days ends away
access and coming home does not reopen it. The verb is `set_away_days` on
`_devices_request`'s loopback allow-list — behind the token, the `Host`
check and the Origin allowlist, and on **neither** `LAN_ACTIONS` nor
`REMOTE_ACTIONS` — and "End away access now" is that same verb at zero.
`lease_days` rides `devices_snapshot` beside `lease_expires_at`; the
panel decodes an absent key as `-1` (say nothing) rather than `0` (ended).
A `pair_bot` bot has such a row (`docs/relay-socket-contract.md`), but its reads and writes are the two grants below, not this window. Lapsed
means writes refuse in `relay.LEASE_REFUSAL`'s words and reads continue; un-pair
calls `relay.forget`; the connector re-reads keys, so revocation bites at once. At home a connection already open keeps its key in memory, so **a removal also cuts it** (*Removing a device cuts what it has open*, above).
**The key is minted at pairing and only while `remote_access` is on** —
the switch is a consent gate, so it gates the minting; a phone paired
while it was off has no away path and re-pairs at home to get one, which
the Devices menu says. That one arming site is also the whole renewal
path, so away access with `lan_access` **off** is a window that runs
down and cannot be renewed: the two switches stay independent and the
menu states the dependency. Preference `remote_access`, its own key,
default off; `/api/upload` is deliberately not carried. **The push route needs its own credential beside the pass** (every relay endpoint now asks for one — next paragraph): `push.js` carries plaintext titles to Apple, so it demands `Authorization: Bearer $PUSH_SECRET` (a Vercel env var, constant-time compared, 401 on mismatch, 503 `unconfigured` when unset) and a global `rate:push` cap beside the per-channel one. The Mac keeps the same value as `push_secret` in `relay.json`, set only through `relay.set_url` from the panel's Relay address… SecureField, never shown back and never in `/api/state`; a 401 is one `_Health` log line, not a retry storm.

**The relay asks for a pass before it touches storage** (7 Dec 2026). The channel id is an **address, not a credential**: `box.js` used to accept any request whose `ch` was 32 hex, so a stranger who learned the relay's address could bill the owner's Upstash (the rate pipeline's `INCR` / `EXPIRE` ran first, even for a refused request) and flood a phone's mailbox (`LPUSH` + `LTRIM 0 31` evicts real envelopes; `RPOP` drains them). Now every request carries `X-Dark-Army-Pass: <t>.<tag>`: `pass = HMAC-SHA256(PUSH_SECRET, "dark-army relay pass v1|" + ch)` (32 bytes, 64 hex, per channel, stateless at the relay — one leaked phone cannot touch another's mailbox), `tag = hex(HMAC-SHA256(pass, "dark-army relay tag v1|" + lane + "|" + verb + "|" + ch + "|" + target + "|" + t))` with `lane` `box` or `ws`, `verb` GET/POST (`GET` for the socket), `target` the mailbox `dir` or the socket `side`, `t` Unix seconds accepted within `RELAY_SKEW_SECONDS` (300, the seal's own window, so no new failure mode and no clock-correction retry). The standing pass never crosses the wire: a captured request is good for five minutes, one channel, one method and one direction, and the tag does **not** bind the body (content is the AEAD's job; a replayed envelope is refused by the counters). **The order in `box.js`**: method (405) → shape (400) → `PUSH_SECRET` set (else `503 unconfigured`, off never open, `push.js`'s word) → time window (`401 clock`) → `crypto.timingSafeEqual` on two 32-byte buffers after the regex fixed the length (`401 unauthorized`) → **only then** the rate pipeline, so a refused request spends no storage command (`box-pass.test.mjs` counts `fetch` on every refusal; `test_relay_box.py` pins the order in the source) and the caps now bound a pass holder, not a stranger. **The socket relay asks too** (`relay-ws/server.js`, the same code in `relay-ws/pass.js`, byte-equal to `relay/lib/pass.js` and pinned by `test_relay_pass.py`): in the `upgrade` handler, after the shape and `Origin` checks and **before** `MAX_CONNECTIONS` / per-address counting and `attach()`, so a refused stranger neither displaces a held side, says `peer:1` (which would arm up to `PEER_ARM_SECONDS` of billed mailbox polls) nor spends a slot; it reads exactly one variable, `PUSH_SECRET` (`fly secrets set PUSH_SECRET=…`, the **same** password — the Fly machine now holds a value that also authorises `push.js`, which still needs a device's push token only the Mac sends), and `503 Unconfigured` without it. **Who makes it**: the Mac from the `push_secret` it already keeps (`relay.pass_for_channel` / `pass_header`, computed on the loop in `RelayConnector._serve` / `_answer` and `RelaySocketConnector._serve`; no stored password means nothing is sent and the standing is `no-pass`, one WARNING per spell; a `503 unconfigured` is `unconfigured`; a 401 is a failing record whose one WARNING names the mismatch or the clock; `health_snapshot` orders failing, `unconfigured`, `no-pass`, ok). **The phone gets its pass from the Mac, never from the relay**: a fresh pair reply (PAKE finish, sealed, and `pair_bot`) carries `relay_pass` beside `relay_url`; a phone paired before collects it from the envelope of the next home `state` reply, `relay_pass` beside `timing`, sealed under the home key — never in the state body (the state digest untouched), never on the relay door's envelopes, never on a snapshot, an access-log row (`FORBIDDEN_KEYS` gains `relay_pass`) or a log line; `devices_snapshot` publishes only `push_secret_set`, a bare bool. A rotated `PUSH_SECRET` revokes every pass at once and heals at each phone's next home check-in; **unpairing does not revoke a pass at the relay** (it is derived, not stored: `forget` ends delivery and the seal key, but the relay keeps admitting that dead channel's tags until `PUSH_SECRET` rotates). Because a pass and every tag are derived from `PUSH_SECRET`, one stolen pass or captured tag lets the secret be guessed offline: the READMEs ask for a random value (`openssl rand -hex 32`), never a memorable password. **Rollout is strict**: update the Mac, open the phone once at home, update the relay, then set the socket relay's secret; any other order and the Mac and the phone say what they are waiting for. **What code cannot stop**: a refused invocation is still a function start (and a TCP connection to the Fly machine), which only a rule at the platform's front door can drop — a follow-up card, not code. Pinned by `test_relay_pass.py`, `test_relay_box.py`, `test_relay_ws_server.py`, `relay/tests/box-pass.test.mjs` and `relay-ws/tests/pass.test.mjs`.

**The bot's access is two grants, not the day lease** (26 Sep 2026). The bot (`devices.is_bot`: the ledger's `headless` key **or** any `bot_*` key on its relay channel, `relay.has_bot_grants`, so an unreadable `devices.json` fails closed) reads while its **Read** grant is on and acts while its **Write** grant is on; the phone's day window decides nothing for it. Each grant is two keys on the bot's channel entry (`bot_read_mode` / `bot_read_until`, `bot_write_mode` / `bot_write_until`), dying with `forget`; the mode is one of `relay.BOT_ACCESS_MODES` (`off`, `1h`, `6h`, `24h`, `forever`) and `relay.set_bot_access` stamps a timed mode's `until` **from now**, so the same timer again is a refresh. `pair_bot` seeds Read `forever`, Write `24h`.
`relay.bot_grant` is the one reader, and **absent and unknown mean opposite things**: a side with neither key predates the grants and reads as today's behaviour (Read `forever`; Write `24h` until `lease_expires_at` while `lease_valid`, else off); a present mode outside the tuple is a newer build's word and reads **off**; a timed grant past its `until`, or with a non-finite one, is off. **The bot is off the day lease for good**: `relay.materialise_bot_grants` — run on the bot's first frame, its first snapshot and every `set_bot_access` — writes explicit keys (a legacy Write becomes `24h` capped at the old lease, so the tick is honest and nothing widens) and clamps `lease_days` to 0, and `_home_admit` skips `note_lan_proof` for the bot, so its own home frames re-arm nothing. A store write copies the memoised store and drops it on a failed save.
**Every door the bot can reach asks one function**, `ApiServer._bot_refusal`, which picks `relay.BOT_READ_REFUSAL` or `BOT_WRITE_REFUSAL`: in `_sealed_run` (both doors) above every read kind, and in the `action` branch where the lease line was (below the `action not in actions` 404, **above** the receipt lookup, so a token minted while Write was on never replays after); on the home terminal stream, where opening is a read (a sealed `err` 403 before anything attaches) and each `I` frame a write (an `E` frame refusal, re-read per keystroke); and on the home upload, a write (inner 403, the blob never opened). A phone is judged by its lease exactly as before. Switching either grant off hangs up the bot's open home streams, and one timer at the earliest running `until` redraws the lapse and closes them then. The socket push (`relay_ws._push_all`) skips a Read-off bot on its existing non-200 check.
**One verb moves a grant**, `set_bot_access` (`device_id`, `side`, `mode`): on `_devices_request`'s loopback allow-list for the desk, and on `LAN_ACTIONS` and `REMOTE_ACTIONS`, each its own decision, for a paired phone (away it rides the phone's lease, Face ID and the receipt token; the phone never re-sends a failed one, `ReceiptEffect.botAccess`). `BobDaemon.set_bot_access` refuses the bot by its **verified** identity (`_lan_run` passes the sealed frame's `device_id` as `requester`, never a payload name; `BOT_ACCESS_SELF_REFUSAL`) and any target that is not the bot (`BOT_ACCESS_TARGET_REFUSAL`). The desk's press is filed under "Done remotely" as `desk`, an away press by the away door's recorder, a home press not at all. `devices_snapshot` carries `bot_access: {read: {mode, until}, write: {mode, until}}` on the bot's row alone (no key, digest or channel id; not a per-frame clock), and its presence is the phone's version marker. `relay_bot renew` is a home state read now: it renews nothing and prints the Mac's inner refusal.
**Downgrade, stated honestly:** the clamped lease means an older build reads the bot's writes as ended and re-arms nothing; it ignores the four keys, so its reads become ungated again, that build's own behaviour. `note_lan_proof` is still the one arming site for phones. Pinned by `host/tests/test_bot_access.py`.

## The buzz says which kind it is

**The buzz says which kind it is.** The push body is nickname-phrase-count **plus one kind word** from `alerts.KINDS` — `security`, `battery`, `permission`, `question`, `picks`, `attention`, `finished`, most urgent first (`picks`: a review run waiting on the person's picks, raised once per entry into `picks` (never again for a growing findings file or after a restart) by `AlertPolicy._review_picks_alert` from the published `review` runs, `rule == "review_picks"`, title "<who> is waiting on your picks" where *who* is the bound row's nickname else the project (the one place the project name rides the plaintext title: the person relaxed the rule for `picks` only, 3 Oct 2026), `need` "Pick the fixes: N findings" and no finding's words; it neither waits on nor stamps the per-session cooldown, is never held for the card grace, is exempt from the unlisted rung by kind — its listing is the run's own `picks` state, the phone's `r:<run id>` entry — and plays the question cue, no new sound file; the session bound to the run speaks through it: its card and report rules are skipped, its prompt is not, `docs/review-runs.md`; `security` is the one kind about the machine rather than an agent: a burst of refused knocks at the phone doors, raised by `BobDaemon._raise_access_alert` with an empty `session_id` and delivered on its own, exempt from the unlisted rung (*A buzz names only what the phone lists*); its title is "Somebody is knocking at Dark Army's door", it names no address, and `push.js` plays the permission cue for it — **no new sound file**). The kind is decided once in `AlertPolicy.evaluate` (`alerts._kind`: the entry's question slot wins over the card's hook, because the card that carries a question to the gate *is* the generic idle reminder; so does a `bob-actions` offer whose marker is current — `alerts.offered_reply`: a non-empty `reply_options` and the transcript's `marker_at` ≥ `prompt_at`, both `0.0` and so current on a Grok or Codex row; a `bob-tldr` summary alone is **`finished`** since 22 Sep 2026 (S1, the false-buzz investigation of 20 Sep 2026), and `finished` is a generic card with **none** of the three — no question slot, no current offer; a relayed `AskUserQuestion` prompt is a question too) and carried on `Alert.kind`, never re-derived — `_compose_push_title` reads `nickname` + `kind` for the four phrases and `_compose_push_kind` takes the most urgent kind present when several alerts collapse into one buzz. `relay_client.PUSH_KINDS` restates the set and sends `kind` only for a member. `push.js` maps it to a bundled sound (`SOUNDS`, a null-prototype table) — the sound is **chosen relay-side**, never named by a caller — and an absent or unknown kind is `"default"`, so an undeployed mailbox or an older phone build keeps today's buzz. The three files are generated by `tools/phone_buzz_sounds.py` (`--check` refuses byte drift) into `ios/BobPhone/Resources/sounds/`; `test_phone_buzz_kinds.py` pins the set at all four ends. The Mac banner keeps its own titles and ignores the key.

**And one kind is about the Mac's battery.** `battery` sits second in `KINDS`. `alerts.battery_buzz` judges the `power` reading against `battery_buzz_percent`: one buzz per discharge, re-armed on `ac` or a 5-point rise. It reads Mac presence **before** spending the buzz and stays armed meanwhile, so a withheld one is retried — the one exception to *A withheld buzz is not retried*. `_deliver_battery_buzz` hands the row to `_start_phone_leg` alone (no Mac banner); it is exempt from the unlisted rung with `security` (`MACHINE_KINDS`), names no face or subject, and plays the permission cue.

**And it says what the agent is working on.** Beside `title`, `badge` and
`kind` the push carries **`work`**, one short line composed by
`BobDaemon._compose_push_work` at push time from the bound board card's
title (`_card_titles_by_session()`, the last published board — `session_id`
and `refine_session_id` both count), else the session's own title from the
agents snapshot row's `name`, skipping `UNNAMED_SESSION`. It is **absent**,
never empty, for a collapsed buzz (`len(pending) > 1`), for a session with
no card and no name of its own, and for an alert with no session id — so a
buzz with nothing to say is byte-identical to the one this route sent before
`work` existed. Whitespace-collapsed and clamped to
`relay_client.PUSH_WORK_CHARS` (80, with a trailing `…`) on the Mac, joined
to the wire in `push_alert`'s allow-list and nowhere else, and clamped again
by `push.js`'s `MAX_WORK_CHARS` (pinned equal by
`test_phone_buzz_kinds.py`), which renders it as `aps.alert.subtitle` — the
key set only when non-empty. This **deliberately relaxes the old
wake-and-count rule**, at the user's explicit instruction on 2026-09-06:
a card or session title now transits Vercel and Apple in plaintext and shows
on a locked screen, and there is **no preference key** to switch it off. The
mailbox deploys out of band, so until `push.js` is redeployed the field is
ignored and the banner is today's; no version marker is warranted for a
field that degrades to silence.

**And one line saying what is needed.** The push's third field is **`need`**,
one sentence composed by `BobDaemon._compose_push_need` from `Alert.need`
(the question's text, else the `bob-tldr` summary — `alerts._need`) and
`Alert.tool` (the bare name). A tool approval reads "Approve running Bash"
(or "Approve a tool call"); a question is its own text, else "Answer the
question it asked", tested **before** the permission branch so a relayed
`AskUserQuestion` never reads "Approve running AskUserQuestion"; attention
is the summary where one was left. **Absent**, never empty, for a collapsed
buzz, a security alert and a bare finish — byte-identical to before `need`.
Clamped to `PUSH_NEED_CHARS` (120, trailing `…`) on the Mac and again by
`push.js`'s `MAX_NEED_CHARS` (pinned equal), joined only in `push_alert`'s
allow-list, and rendered as `aps.alert.body` only when non-empty, on the
alert leg; the live card carries no `need`. The agent's own summary now
transits Apple in plaintext (2026-09-20). A card code in those words is sent as
the card's title, so `need` may hold the title of a card the text named; a tool
approval's words are left as they were. What still never rides is the
command preview, the tool's `description`, a path, the project and the
branch (one exception, the person's decision of 3 Oct 2026: a `picks` buzz and card with no nickname known — e.g. an unbound review run — name the project in the plaintext title and card nickname) — those stay on `body` / `subtitle`, which `_compose_push_need`
never reads (`test_alert_delivery.py` bans the keys). The phone reads none
of the three lines off `userInfo`. Pinned by `test_alerts.py`,
`test_alert_delivery.py`, `test_relay_client.py`, `test_relay_push_box.py`
and `relay/tests/push-destination.test.mjs`.

**The buzz is written down.** Every alert `_deliver_alerts` hands to the phone leg leaves one line in `~/.dark-army/buzz-ledger.jsonl` (`buzz_ledger.BuzzLedger`, `paths._PRIVATE_FILES`, 0600, ≤ 2000 lines, 30 days, `event_log`'s deque-and-rewrite shape) — the daemon's private diary of what it decided to send, never served on any door; `tail` and `jq` are the reader. The line is exactly `LINE_KEYS`: the alert's own `alert_id` / `session_id` / `rule` / `kind` / `severity` / `created_at`, a `drain` id grouping a collapsed buzz with its `collapsed` count and the `push_kind` it carried, the `badge` it carried, whether a `banner` observer existed, `evidence` (counts and booleans off the row the policy read, composed on the snapshot executor beside the decision — `questions`, `question`, `reply_options`, `summary_chars`, `text_chars`, `report`, `card_hook` by name, `cooldown_gap` since the previous alert about that session), `mac` (`frontmost_fresh` / `frontmost_hit`, always `false` since the editor extension's focus poll went and kept for an older reader, `panel_on_screen`, and a `Quartz` idle reading taken inside the executor callable that writes the line, `None` where the probe fails, or the phone leg's own reading when it took one) and `phone` (`outcome` — `sent:<n>`, `no_devices`, `push_off`, `remote_off`, `no_connector`, `no_loop`, `raised`, and since `SCHEMA_VERSION` 2 the phone leg's `withheld:finished`, `withheld:mac_active`, `withheld:decision`, `dropped:card_gone` and `dropped:muted` — then `devices` and `held_seconds`, how long the leg held the alert, `0.0` for one sent at once). A schema-1 line on disk has no `held_seconds` and is loaded as data all the same; `jq` reads the missing key as null. **No words**: the fence is the access log's `FORBIDDEN_KEYS` widened with `title`, `body`, `subtitle`, `message`, `text`, `work`, `last_summary`, `last_text`, `last_report`, `work_report`, `question`, `questions`, `reply_options`, `options`, `input_preview`, `description`, `cwd`, `transcript_path`, `project` and `branch`, refused at any depth outside the shape-checked `evidence` dict, whose three same-named fields are counts and a bool. The summary rung above is what the ledger now measures: the false-buzz investigation of 20 Sep 2026 ranked the fixes and gives the `jq` lines. Pinned by `test_buzz_ledger.py`.

## The phone leg is filtered, gated and held

`_deliver_alerts` drains `_undelivered` once and hands the **whole batch** to the Mac banner leg (`on_alerts`) at once, exactly as before; the phone's share goes to `_start_phone_leg`, which runs it as one loop task (`_phone_leg`, kept in `_phone_leg_tasks`, cancelled and awaited by `_shutdown` before the ledger closes; a drain after shutdown began starts none) or, with no running loop, at once through `_phone_leg_now`. Three rules, applied in this order since 22 Sep 2026 (S3, S6 and S7 in the false-buzz investigation of 20 Sep 2026), each **always on with no preference key**:

- **A finished turn never buzzes the phone (S3).** A `finished`-kind alert never reaches `_push_phone_alerts`; its line reads `withheld:finished`. The phone's Needs you list, its badge and the Live Activity are untouched, and so is the banner leg.
- **A finished work report is one quiet Mac banner and no buzz.** The `report` rule's banner (`alerts.REPORT_RULE`, `docs/session-state-contract.md`) is a `finished` kind, so it takes the same `withheld:finished` line and never reaches `_push_phone_alerts`; the push's closed field set, `PUSH_KINDS` and the Live Activity are unchanged.
- **No buzz while the Mac is in use (S6).** Right before each POST batch the leg reads `buzz_ledger.mac_idle_seconds()` **on the executor** (`run_in_executor`, never a `Quartz` call on the loop); under `MAC_PRESENT_SECONDS` (60 s) every alert of the batch is recorded `withheld:mac_active` and nothing is sent. It applies to **every** kind, `permission` and `security` included — the person is at the Mac, where the panel and the strip say the same — and it **fails open**: a `None` reading sends. The line carries the same reading the gate used.
- **A card buzz waits half a minute (S7).** An alert with `rule == "card"` (the Stop / Notification / StopFailure card branch) is held `PUSH_GRACE_SECONDS` (30 s) on the loop; at the end of the grace it is dropped when its session no longer holds a card — `sid in _active_notifications`, a membership test, never a copy of the card, which carries the enrolment key — as `dropped:card_gone` (answered, dismissed, superseded by a quiet finish, or the session forgotten), or when its session was muted, as `dropped:muted`; a card *replaced* inside the grace still sends. The rest meet the presence gate and go with `held_seconds` 30. Permission asks, `security` rows and signal alerts (`stall`, `ctx-full`, `waiting`) are not held: they are sent **before** the grace, in their own `_push_phone_alerts` call, so a drain holding both makes at most two POST batches and a permission ask never waits on a card. A grace of zero holds nothing; a cancelled leg writes nothing.

**A buzz waits behind its card's decision (28 Dec 2026).** A card that parks a one-way question buzzes by its own route, so the asking session's own buzzes are quieted while it waits. The order is `finished` → `decision` → `unlisted` → hold → (card gone, muted, `decision`) → presence, on both `_phone_leg` and `_phone_leg_now` (`_withhold_decision`): a `question` or `attention` alert whose session holds a published board card with `decision_due` (bound by the card's `session_id` alone; read verbatim, never re-derived) is recorded `withheld:decision` and counted (`phone_buzz_quieted`). That covers the closing question, the 30-minute `waiting` reminder and the card-rule nudges. Exempt: every `rule == "permission"` alert (a relayed `AskUserQuestion` is a live dialog; a plain terminal's dialog arrives under the card rule and is quieted), `picks`, the machine kinds, a blocking question in the person's queue (`QUEUE_BLOCKING_RULE`), and the climbed question: a `card`-rule alert whose session's card in `_active_notifications` is marked `climbed` is the only buzz that decision gets, once a Lead or the Chief Agent passes it up (`decision_due` is false while they hold it). So is the error card (`StopFailure`) of a session whose routed question reached the person (`_lead_route_persons`): it is never marked climbed and no decision buzz went out. After a restart the tick sends the decision buzz (`route_push`, `needs`) for a session still working that was with a Lead and whose card waits on a decision. One gap stands: a question already passed up to the person while its session worked, then a restart before that turn ended, leaves no saved trace, so its closing card is quieted and no buzz goes out. A held card alert is asked again after the grace, so a decision parked during it still quiets the card. An unreadable board gates nothing. The Mac banner leg receives the whole batch, and the decision's own buzz (`route_push`) never passes through this leg.

**A buzz names only what the phone lists (23 Sep 2026).** A further rung, the last before the grace, reads the phone's list, so the order is `finished` → `decision` → `unlisted` → hold → presence, on both `_phone_leg` and `_phone_leg_now`: an alert whose session the phone's Needs you list does not show — any kind but `security` and `battery` (`alerts.MACHINE_KINDS`) — is recorded `withheld:unlisted` and never reaches the hold, the presence reading or `_push_phone_alerts`. The list is **one rule**, `live_activity.listed_sessions` — the phone's *One decision list* (`docs/phone-contract.md`): a live row (running, waiting, sleeping) in the `waiting` bucket, with an open prompt in `_prompts_by_session()` or with a *published* notification card (`_notification_snapshot()`, which withholds a card inside the hysteresis window), or a prompt with no row at all; a finished or abandoned row never — read once per leg, before any await, by `BobDaemon._phone_listed_sessions` from the same three inputs `_activity_subject` hands `live_activity.subject`. Since the follow-up of 23 Sep 2026 the gate reads `live_activity.shown_sessions` — that set **less every entry the person dismissed**, judged by the phone's own fingerprint rule through the same `inbox_ack.session_kind_and_fp` / `card_kind_and_fp` the Dismiss verb and Bearings use (`waiting=True` for any admitted row, the question off `inbox_ack.question_list`), against `InboxAckStore.records()`, the rows section `inbox` publishes, plus the published board's cards; a session a surviving `needs_you` / `manual_check_due` card names stays shown, because the phone's one-entry rule drops the session's entry, never the card's, and a card never admits a session `listed_sessions` did not. The word stays `withheld:unlisted`; `evidence.category == "waiting"` marks the dismissed case. `waiters` applies the same acks; it also skips a staff row that asked nothing, which the buzz gate does not. Why: the phone's `PushRegistrar.clearDeliveredIfQuiet` (`ios/BobPhone/Push.swift`) removes **every** delivered notification on each applied foreground snapshot whose `needsYouCount` is 0, so a buzz about a session the list does not show is an appear-then-vanish by construction — a `stall` or `ctx-full` warning on a busy agent was 96 of 247 ledger lines on 23 Sep 2026 (74 of them with a badge of 0). A `permission` alert is listed by the prompt that raised it and a `card`-rule alert by `category == "waiting"`, so both still buzz; the `security` row is never on Needs you yet is exempt (the person's decision, 23 Sep 2026): the sweep runs only on a foreground snapshot, so its buzz stays until the app is opened, and with Mac banners off it is the only interrupt for a door burst. A blocking question in the person's queue (`rule == alerts.QUEUE_BLOCKING_RULE`) is exempt too: its listing is the queue's item, and a Lead's session is not on Needs you, so the rung would drop every one; the sweep may take it once the person has opened the app. The Mac banner leg (`on_alerts`) still receives the whole batch, the badge is the one need-you number, and Needs you membership on every surface is unchanged. `_raise_access_alert` delivers its own row alone (`_deliver_batch`, the queue untouched), so agent alerts decided on a snapshot not yet published are judged after it lands. When an input cannot be read the rung gates nothing (S6's rule: a fault never silences the phone). Pinned by `test_live_activity.py`, `test_alert_delivery.py` and `test_buzz_ledger.py`.

**A withheld buzz is not retried — an accepted gap.** Alerts fire once, on a transition, so an alert recorded `withheld:mac_active` never reaches the phone later, even if the person leaves the desk while its card still stands; a card buzz reaches the phone only when the Mac has been idle `MAC_PRESENT_SECONDS` by the end of its grace. The choice is to interrupt less; the Mac banner, the strip and the phone's own Needs you list still show the ask. Re-trying a withheld card while it stands would be a new guarantee and needs its own plan. The `battery` kind is the one exception (*And one kind is about the Mac's battery*).

`_push_phone_alerts` itself, the push body and the wire are unchanged. The research report's re-run block (*Re-running the measure after 2026-09-22*) counts each outcome word. Pinned by `test_alert_delivery.py` and `test_buzz_ledger.py`.

## A buzz may carry what to press

**The lock-screen leg of the push.** `BobDaemon._compose_push_act` reads the
drain: exactly one pending alert, or `{}`. A queue question (`rule == alerts.QUEUE_BLOCKING_RULE`) carries `{}`: a lock-screen reply would type into the asking agent past the queue (the subject still rides, so a tap opens that agent). A `permission` rule with a session
gives `{"act": "permission", "request_id", "session_id"}`; a `question` or
`attention` kind with one gives `{"act": "acknowledge", "session_id"}`; a
finish, a machine alert and a collapsed buzz give nothing. Those fields join
a device's push **only where its `lock_screen_actions` is on**
(`relay.lock_screen_actions`, a bool on the `relay.json` channel entry,
default off, set by the loopback verb `set_lock_screen_actions` — a bare
bool, on neither `LAN_ACTIONS` nor `REMOTE_ACTIONS`; `devices_snapshot`
publishes it). **A third act, `review`:** a `picks` kind with a non-empty
`Alert.run_id` gives `{"act": "review", "run_id"}` on **every** paired device
(a foreground button, no write, so not behind the switch). `push_alert` joins
fields only in `PUSH_ACTS` / `PUSH_ID_SHAPE`'s shapes (`run_id` only with
`review`) and `push.js` re-checks (`ACTS`, `ID_SHAPE`, pinned equal), setting
`aps.category` (`bob.review`; a bad `run_id` is `400 "bad act"`). Identifiers
only, never the ask's words; `request_id` is stamped by `_permission`.
**A fourth act, `question`:** a `question` kind whose published row sits in a
stopped bucket, has a `channel` and no blocked dialog (`_row_takes_typed_reply`,
the answer box's gate) gives `{"act": "question", "session_id"}` instead of
`acknowledge`, plus `choices` (an integer 1..3, the count of a current
`reply_options` offer, `alerts.offered_reply`; never the words) with `offer`,
an opaque 12-hex stamp of that offer (`alerts.offer_stamp`: option words and
marker clocks), the two always together. `push.js` names `bob.question` /
`bob.question.c1`..`c3` and refuses a `choices` or `offer` out of shape,
alone or beside another act with `400 "bad act"`; the fallback drops both.
A phone built before `question` with a relay that knows it draws no buttons
on a question buzz (deploy the relay after the TestFlight build). **A relay deployed before
`question` answers that 400:** `push_alert` resends the same buzz once as
`acknowledge`, and remembers the refusal for `PUSH_QUESTION_REFUSED_SECONDS`
(an hour) so the next buzz posts once. Pinned by `test_lock_screen_actions.py`.

**A buzz names its subject.** Beside the receipt, a single-alert buzz carries
`session_id` and, where the last published board binds that session to a
card (`_card_ids_by_session`, the same two-pass walk `_card_titles_by_session`
names the title by, factored as `_card_field_by_session`), `card_id` —
composed by `BobDaemon._compose_push_subject` and joined to the body
**before** the per-device loop, so every phone gets it whatever its
lock-screen switch says; a collapsed buzz and a machine alert (`security`,
empty session) carry neither, and those bodies stay byte-identical.
`relay_client.push_alert` joins each only under `PUSH_ID_SHAPE` (a value out
of shape is dropped silently, `work`'s rule, never a refusal), and the act
leg now rides on the shaped `session_id` already in the fields rather than
re-assigning it, so the act fields are byte-identical to before. `push.js`
re-checks both against `ID_SHAPE` in the alert leg alone — a present but
malformed value, or both empty, is `400 "bad subject"` and nothing reaches
Apple — and sets **no** `aps.category` for them: the category stays the act
block's. What rides is identifiers, never words: the same opaque session id
the act leg already carried and a card id, no key, no digest, no claim. The
phone reads them into its notification log (`docs/phone-contract.md`, *the
phone keeps a log of the buzzes it saw*) and opens the card or agent from
the picture it already holds when the Mac is out of reach; an older phone
ignores both keys and an undeployed mailbox ignores them too (its alert leg
has no subject block), so the field degrades to silence like `work`. Pinned
by `test_push_subject.py`, `test_lock_screen_actions.py` and
`relay/tests/push-destination.test.mjs`.

**And it may name one agent's face.** A single alert of kind `question`,
`permission` or `finished` (`alerts.FACE_KINDS`) may carry `face`, the
slug already on `Alert.character`, only when it is in
`relay_client.PUSH_FACE_SLUGS` (`identity.NAMES` lowercased, then the four
Lead Agents and `chief`, `STAFF_FACE_SLUGS`; every one
ASCII; the live card checks its `slug` against the same list). **A mailbox
deployed before the staff faces** drops one from a buzz but answers 400 to a
live-card body naming it, so `push_activity_outcome` sends that body **once**
more with `slug` empty and leaves staff faces empty for that mailbox address
until the app restarts; the pair is one send to the bucket and to the health
record, and a 400 with no staff face is not resent (`test_live_activity.py`). **Absent**, never empty, for
a collapsed buzz, attention and security. `push_alert` copies a member
and drops anything else — a miss is not a failed buzz. The alert leg of
`push.js` copies a member onto the payload and sets `aps["mutable-content"]`
to `1`; anything else sets neither and is not a 400. No image rides. The
mailbox deploys out of band, so until it is redeployed the banner is today's
icon. Pinned by `test_alert_delivery.py`, `test_relay_client.py`, `test_phone_buzz_kinds.py` and `relay/tests/push-destination.test.mjs`.

## The buzz has a live-card leg

**The same push route carries the phone's Live Activity, under the same
secret and caps.** `BobDaemon._push_live_activity` runs on the agents-push
path right after `_deliver_alerts()`, in its own `try`/`except`: the buzz
is a *transition*, this is the *standing* reading — `live_activity.subject`
over the published buckets (`running` / `waiting` / `sleeping`, admitted
**by the phone's own rule**: membership of `waiting`, an open prompt in
`_prompts_by_session()` or a *published* notification card naming the
session (`_notification_snapshot()`, the phone's `notifyIds` — never
`_active_notifications`' raw keys, which still hold a "Waiting for input"
card the `WAITING_HYSTERESIS_SECONDS` window withholds from every
surface; read raw, a stop-and-resume flicker inside the window cost an
update and an end for a card the phone never started) — a non-empty
`questions` list decides the kind and admits nothing, so a stale list on a
row nobody lists pushes no card; kind prompt → question → attention; then
the phone's one-entry rule, `live_activity.carded_sessions`: a `needs_you`, `manual_check_due` or `decision_due` card whose `session_id` names an *attention* row
takes that row's entry, so it is no subject, while a prompt or a question
outranks the card (a `decision_due` card on a live row is itself a subject of kind `question`, ranked after a prompt, a question and a review run's picks and ahead of a merely stopped agent: `live_activity.SUBJECT_RANK`); ranked **exactly as the phone sorts its list** — kind,
then the row's title
(nickname, else name, else session id) as `localizedStandardCompare`
orders it (`live_activity.title_key`: case-folded, digit runs by value),
then `session_id`, never by wait, so the card the phone starts and the
Mac's first update name one agent) and `live_activity.content_state` —
**exactly** `nickname`, `slug` (`cast.character_for`), `kind`, `work`
(`_compose_push_work`'s rule), `since` and `session_id`. **`since` is the
row's own `quiet_since`** — stamped by `_collect_agent_stubs` from each
source's own clock (`_quiet_stamp`: the hook stream's `last_event`, the
roster's `started_at`, Grok's `opened_at`, Codex's `last_event`, a
tombstone's `finished_at`), whole seconds, **0.0 where the source has
none** — never `now - idle_seconds`, which stamped `now` on a stampless row
every frame and kept SSE coalescing and the phone's conditional read from
ever settling
(`test_unchanged_state.py::test_a_stampless_row_carries_no_quiet_since_and_makes_no_news_across_frames`).
**The key is a clock field** (`_CLOCK_FIELDS`, beside `last_event`, which
it is a rounding of): a hook row's stamp moves on every event, so as news
it made two same-tool events on a working row differ on this key alone —
an SSE frame per tool call and a phone digest that never settled. A
row's move to waiting is news through `state`, and every full read
carries the stamp
(`test_a_hook_rows_quiet_since_is_a_clock_field_so_a_same_tool_event_is_no_news`).
A new row key with a default on read, which the phone reads verbatim
(`Agent.quietSince`, 0 undated), so the two ends agree to the second; `now
- idle_seconds` stands in only for a row with no stamp. Per phone holding
an activity token: an unchanged
state sends nothing (`live_activity.same` ignores a `since` drift under
2 s, so a clock tick alone never costs a push); a changed one sends one
`update`; an empty list sends one `end` carrying the last state, remembered
as `"ended"` in `_live_activity_last` once it lands — memory only, keyed
on device, popped by `forget_live_activity` when the phone registers a
fresh token, because **the token is per activity, not per phone** and an
`end` kills it. **`"ended"` means no live token**: nothing more is sent to
that device, a new subject included, until the phone registers again.
**A send's answer is remembered only against the generation it was sent
in**: `_live_activity_generation` steps per device on every send's creation
and in `forget_live_activity`; `_send_live_activity` captures it before its
await and discards its answer if it moved — so an `end` in flight to the
old token, landing after the phone has ended locally, unregistered, started
a new activity and registered its token, never marks the new activity
`"ended"`, and an older update landing after a newer one was sent never
becomes the remembered state.

**A refusal is remembered, never retried per pass.** `push_activity_outcome`
answers one of `ACTIVITY_OUTCOMES`: `landed` (the state is remembered),
`refused` (a 4xx, an undeployed route — 404 / `503 unconfigured`),
`dead` (`502 apple refused`, a token iOS ended at eight hours: the
device is marked `"ended"` until it registers again), `unreachable` (no answer, any other 5xx —
including `503 unavailable`, which `push.js` answers on the activity leg
for Apple's own 5xx and 429, so a transient answer from Apple is retried
on the clock rather than remembered for the body's life; Apple's 4xx —
BadDeviceToken, an ended activity's token, an expired JWT — stays `502
apple refused`; **the alert leg keeps `502 apple refused` for every Apple
non-200**, its wire and log lines byte-identical) or
`skipped` (no token, a shape the connector would not send, the shared
bucket empty — nothing left the Mac). The last body sent and its verdict
sit in `_live_activity_attempt`: the same body (`_same_activity_body`,
event plus `live_activity.same`) **refused is not sent again until the
picture changes**; the same body **unreachable waits
`LIVE_ACTIVITY_RETRY_SECONDS`** (30 s). An `end` follows the same rule —
it is retried across passes only while the mailbox cannot be reached, and
a refusal of it (the mailbox too old) stands until the next registration. A body already in flight for a device
(`_live_activity_inflight`, one detached task per body, cleared in the
send's `finally`) is not sent twice however slowly the mailbox answers. So
an old mailbox or a dead token costs the `_push_bucket` the live card
shares with the buzz **one token per distinct state**, never one per pass,
and the buzz is never starved behind a card.

**The token.** `register_activity_token` — `register_push_token`'s twin on
**both** `LAN_ACTIONS` and `REMOTE_ACTIONS` (a token rotates per activity,
and the activity that matters is the one started away) — records the
verified caller's token on its own `relay.json` channel entry through
`relay.note_activity_token` (`activity_token` / `activity_env` /
`activity_updated_at`; empty deletes all three; `forget` deletes the
entry), same hex 32–200 shape, `prod` / `dev`, 403 / 400 / 409 in the same
words. `devices_snapshot` publishes `live_activity` as a bool beside `push`;
the token, its env and its age ride no snapshot. `live_activity_supported`
on `_pipeline_writable()` is the version marker.

**The wire.** `relay_client.push_activity` is `push_alert`'s twin: the
token and env re-read at the moment of use, the **same `_push_bucket`**
(`PUSH_MAX_PER_MINUTE` across both legs), and a body joined **only** in
shape — `tok`, `env`, `event` ∈ `ACTIVITY_EVENTS` (`update` / `end`),
`nickname`, `slug` by `PUSH_FACE_SLUGS`, `kind` ∈ `ACTIVITY_KINDS`
(`permission` / `question` / `picks` / `attention` = `alerts.KINDS` minus
`security` and `finished`; an update with any other word sends nothing, an
end may carry none), `work` clamped to `PUSH_WORK_CHARS`, `since` a finite
number ≥ 0, `session_id` by `PUSH_ID_SHAPE` (a bad id is dropped, the end
still sent), and `run_id` (a review run's id, the eighth face key, by the same shape and **only when non-empty**: an unbound run has no `session_id` and an empty `slug`, so no stranger's face; `push.js` answers a malformed one 400). **Never `title`**: a mailbox deployed before the leg existed
answers 400 `bad request`, which `push_activity_outcome` records on **the
live card's own health record** (`_activity_health`, subject `phone live
card`, consequence "the phone's live card will not be updated until this
clears" — the buzz's `_push_health` and its lines stay byte-identical, so
an old mailbox that takes the buzz and refuses the card does not flap one
record per buzz; never `_health`, never `_push_route_missing`, which stays
404 / `503 unconfigured` said once), and it is never re-shaped into an
alert — an ActivityKit token pushed as an `alert` is Apple's
BadDeviceToken. `relay/api/push.js` keys the leg on
`body.event`, validates the same closed sets (`ACTIVITY_EVENTS`,
`ACTIVITY_KINDS`, `SLUG_SHAPE`, `ID_SHAPE`, a finite `since`) and builds
`{aps: {timestamp, event, "stale-date": timestamp + ACTIVITY_STALE_SECONDS
(1800), "content-state": {nickname, slug, kind, work, since, session_id,
[run_id,] updated_at}}}` (`end` adds `"dismissal-date": timestamp`) in the file, so
nothing a caller sends beyond those six (seven with `run_id`, eight with a `permission` card's `request_id`, each only when present and in `ID_SHAPE`; an out-of-shape or unknown-to-an-old-relay `request_id` is dropped, never a refusal — `docs/phone-contract.md`, *Buttons without opening the app*; nine with a `permission` card's `tool_class`, below) reaches Apple — `updated_at` is the
relay's own `timestamp`, never a caller field, and is what the card's
"N min ago" counts from (the app stamps its own local refreshes the same
way; an unstamped state draws a dash); `apnsSend` wears
`apns-push-type: liveactivity` on the topic
`${APNS_TOPIC}.push-type.liveactivity`, priority 10 and **no
`apns-collapse-id`** (an update and an end must both land, in order). The
alert leg is byte-identical to before. The card's title on a locked screen stands on the buzz subtitle's footing (`work`, 2026-09-06, no preference key), confirmed by `bc-security-reviewer` on 20 Sep 2026 (the *live activity needs you* plan): the same field at the same clamp as the buzz subtitle, bounded by the 1800 s stale date, the dismissal date on end and iOS's own "Allow Access When Locked → Live Activities" switch; `work` stays on the wire. The verdict was graded WARN: the `work` line still lacks `.privacySensitive()` (a Prep card is filed).
Pinned by `test_live_activity.py`, `test_relay_push_box.py`, `test_phone_buzz_kinds.py` and `relay/tests/push-destination.test.mjs`.

**The Lock Screen card says how many questions wait (the question queue, 22 Dec 2026).** Three more optional fields, `live_activity.QUEUE_KEYS` (`queue_count`, `queue_top_source`, `queue_top_since`), ride a shape-2 card: the count of `chief_asks_snapshot()` items (0 to 99, sent even at 0 so an emptied queue is a change), and for the first `blocking` item in the daemon's order its `source` word (`delegate` / `card` / `chief`, `QUEUE_SOURCES`, `ACTIVITY_QUEUE_SOURCES`, `push.js`'s `QUEUE_SOURCES`) and its stamp in whole seconds. `queue_fields` reads `lane`, `source` and `at` alone: the question's words, the asker's name, the options and every id never leave the Mac. The connector and `push.js` join each field only in its shape and drop anything else, never a 400, and `live_activity.same` compares them, so a queue change sends at once. A relay deployed before them drops them and an older phone ignores them; the board's `live_activity_queue` flag tells a new phone that this Mac sends them. A queue change makes no agents push by itself, so `_queue_live_nudge` (called from `_queue_save` and `_queue_cards_sweep`) calls `_push_live_activity` once when the summary differs from the last one it saw: push on a change, no timer. A card item's `at` is the first pass that saw it (`card_seen_at`), so a Chief tick never moves the stamp. `live_card_queue_landed` counts a landed update whose triple changed. Pinned by `test_live_activity_queue.py` and `relay/tests/push-destination.test.mjs`.

**A permission card says what kind of thing is asked (UI audit B3, 6 Dec 2026).** One more optional key, `tool_class` (`live_activity.ASK_KEYS`, `relay_client.ACTIVITY_ASK_KEYS`): one word of the closed set `bash` / `edit` / `write` / `web` / `mcp` / `other` (`TOOL_CLASSES`, `ACTIVITY_TOOL_CLASSES`, `push.js`'s `TOOL_CLASSES`), classed on the Mac by `live_activity.tool_class` from the prompt's **tool name alone** — never `input_preview`, `description` or a path; an unknown or empty name is `other`, and whatever the name held, only the word leaves. It rides only on a `permission` card (`waiters` sets it from the session's oldest open prompt; `content_state` and `fleet_state` carry it only from the set), the connector and `push.js` join it only from the set and only on `permission` (off the set it is dropped, never a 400), and `live_activity.same` compares it. An older relay drops it and an older phone ignores it; an older Mac omits it and the phone reads "wants permission". The wire stays short fields of closed shape. Pinned by `test_live_activity_tool_class.py` and `relay/tests/push-destination.test.mjs`.

**A route buzz opens a page** (`route_push.py`, 2026-12-05): a scout report
attaching to a card sends `route: "scouting"`, a merge that stops on a conflict
`route: "worktrees"`, a card parking a one-way question (`dark_army_needs_decision`) `route: "needs"` (13 Dec 2026; the phone lands on Needs you's Dashboard, fired at the flag and never on a snapshot, once per question: `_decision_buzzed`, memory only, dropped on answer). The body is `{title, badge, kind, route}` — fixed title
words (`Scout report ready`, `A merge needs you`, `A decision is waiting on you`), the need-you badge, a kind
word for the sound and one word from `relay_client.PUSH_ROUTES`, which
`push.js` re-checks (`ROUTES`; off the list is omitted, never a 400). No report
text, path, card id or title rides; the leg is gated like every buzz
(`phone_push`, `remote_access`, a built connector) and adds nothing to
`LAN_ACTIONS` / `REMOTE_ACTIONS`. Pinned by `test_route_push.py`.

**A queued answer refused later buzzes the one phone that sent it**
(`route_push.session_answer_not_arrived`): the same title and gates, and only
`{title, badge, kind, session_id, need, work}` with one fixed `need`, never
the question, the answer or the reason.

**An answer that did not arrive buzzes too** (`route_push.answer_not_arrived`,
28 Dec 2026), outside the three routes: `{title, badge, kind, card_id, work,
need}` with a fixed title, `need` one of three fixed sentences (Send now, or
Send again for an unconfirmed one) and `work` the
card's own title, plus `destination_version` and `receipt_id` where the
decision diary can write a receipt, so the tap opens the card. Same gates as
every buzz; once per question; no question or answer text. It also fires when
an answer is still unsent after two minutes.

**The fleet card is the same leg with seven more short fields**, a closed
set: `working`, `needs_you`, `standing_by`, `cost_usd` / `tokens_k` when
measured and the last hour's burn `cost_usd_hour` / `tokens_k_hour`
(`fleet_figures.BurnMeter`: per-row growth since last seen, a first sighting a
baseline, scaled to an hour, absent until it has watched ten minutes) —
fourteen keys at most; a missing figure is absent, never zero.
`push_activity_outcome` clamps the ints to 0..999999 and rounds the costs to
the cent, and `push.js` checks them again (`FLEET_INT_KEYS` / `FLEET_USD_KEYS`) before they reach Apple. The phone's shape rides its own channel entry as
`activity_shape` (`relay.note_activity_token`'s optional `shape`, default
1; `register_activity_token` accepts 1 or 2, an int or a decimal string,
and stores nothing on any other) and is never on a snapshot. A shape-2
picture that differs only in the figures (`FIGURE_KEYS`, the two rates
included) or in helpers (`working` is sessions plus helpers) waits
`LIVE_ACTIVITY_FIGURES_INTERVAL_SECONDS` (60), measured against the last
landed card, one in flight or one refused, so neither a figures tick nor a
helper can spend the bucket the buzz shares; it leaves on the first agents
pass after that. A session, another count, the face or the event is sent at
once. The sessions without helpers are noted beside each state as
`SESSIONS_KEY`, which is memory and never on the wire. A mailbox that learned the fields answers
the activity leg `ok shape=2` (the alert leg still answers `ok`); a landed
fleet update whose reply lacks that marker is logged once per run — the
mailbox drops the fleet figures, redeploy the relay folder — and the phone
then draws dashes rather than zeros.

## Decision history and notification destinations

**Decision history and notification destinations.** `decision_capture.py`
serializes private `decisions.db` writes off the daemon loop. Retention is
90 days / 20,000 events; question text totals 8,000 characters, outcomes
2,000, with visible truncation and coverage gaps. Exact source IDs bind
observed question results; delivery, permission staging and agent Done
remain distinct from confirmed execution or human acceptance. No historical
transcript bootstrap. `GET /api/catch-up` and sealed `catch_up` reads filter
current enrollment; device-owned receipt UUIDs are locators, not credentials.
Reads need no away-write lease. Latest episode revisions page unresolved
first under a fixed upper cursor. The phone advances its pairing-scoped
checkpoint only for a fully loaded global Since last caught up view.
APNs carries version/receipt metadata and opaque subject identifiers, never words, with receipt-scoped collapse.
`PhoneRouter` protects opaque pending routes on disk, retains them through
unlock/offline, and clears on unpair. Live controls require the exact current
episode on every snapshot; stale targets show saved records. History stays
memory-only on phone. Older peers keep generic Needs you notifications and
explicitly unavailable history. Rollout requires daemon, relay and phone
updates; this source change neither installs nor deploys them.

## Connector health and polling

**Connector health and polling.** Per-channel `_Health` logs transitions
and at most one reminder per 600 seconds. Push failures use separate
`_push_health`, logged but not published; undeployed push routes log once.
`health_snapshot()` copies scalars — `devices_snapshot()` runs
off the loop — and rides `/api/state` as `relay_health`: **statuses and
clock readings only**, never the key, its digest, or the channel id, which
is derived from the key. The speeds are decided from the later of two
moments: the last verified frame (`relay.last_frame_at(device_id)`,
persisted through `note_recv_ctr` with a `_frame_mem` overlay, stamped
at pairing) and the last buzz the mailbox accepted
(`_push_health[...].last_ok_at`, memory only — a restart or a
`remote_access` toggle forgets it, because a buzz is stale in seconds
and the phone's first frame re-arms the window).
`_next_gap(now, last_frame_at, last_push_at, idle_gap)` is the one
decision and `_serve` its one caller. Inside `ACTIVE_WINDOW_SECONDS`
(600s) the channel long-polls as it always has; outside it the poll
drops `wait=1` (built in one place, hence one occurrence in the file)
and sleeps `IDLE_GAP_START` 5s doubling to `IDLE_GAP_MAX` 30s. Nothing
periodic re-arms the window. Idle stays ≈ 6 Upstash commands a minute
(`box.js`'s `POLL_MS` 400 → 2000); each arming spends at most one
active window, ≈ 52 commands per 20-s held poll ≈ 156/min × 10 min ≈
1,560 commands, once, only while a phone is genuinely in play. A first
away request after a quiet spell can still wait one `IDLE_GAP_MAX`,
which is why the phone's `RelayChannel.request` default timeout is 45s. The socket lane (`docs/relay-socket-contract.md`) leaves this pacing untouched: a socket frame never stamps `last_frame_at`, so the mailbox idles down while the socket carries the phone. **One exception, the wake (25 Sep 2026):** the socket relay's `peer:1` — the phone opened its line, which it does the moment it comes to the front, during Face ID, when its last poll was away (`PhoneClient.prewarm`), and after a missed one-second home probe otherwise — is handed to `relay.note_phone_arrived`, a memory-only stamp that `_next_gap` reads as a fifth argument and holds for `PEER_ARM_SECONDS` (90s, a buzz's length), and whose `asyncio.Event` cuts an idle sleep short. A wake the socket cannot carry therefore finds a held mailbox, not a 30-second gap; a wake the socket does carry costs at most 90s of held polling (≈ 234 commands). `peer:1` is the relay's word, not a proof — anyone holding the channel id can connect as the phone and make the relay say it — so it arms at most once per `relay.PEER_REARM_SECONDS` (30 min) unless the phone proved itself away since the last arm: a verified mailbox frame (`last_frame_at`) or a verified socket frame (`relay.note_phone_proof`, from `relay_ws._handle_wire`, memory only). A verified home request is deliberately not a proof: a phone open at home proves itself every few seconds, so a stranger bouncing its line would re-arm on each one. The relay's `peer:0` — the phone left its line — ends the arm at once (`relay.note_phone_left`), so a phone that opened its line at home and closed it on the home answer costs seconds of held polling. A stranger reconnecting in a loop therefore buys the held rate ≈ 5% of the time, not for ever. The Mac arms only on the exact, unstripped `peer:1`: the relay drops a client frame that *starts* with `peer:`, so a padded one is the phone's own text and may disarm, never arm. Pinned by `test_relay_client.py`, `test_relay_ws.py` and `test_phone_wake_fast.py`.
**The phone's side of the same clock** (`AwayRules.swift`, `MailboxLine.swift`): a check-in waits 40 s when the Mac has not answered for `awakeWindow` (540 s, inside the Mac's ten active minutes) and 15 s otherwise, a press keeps its own deadline, and one POST at a time and one reading GET per mailbox hand each reply to the question its `re` names. A GET whose asker gave up is left to finish, because cancelling it at the relay can still pop and lose the reply; only a network change or a background run out of budget cancels it, and after that the next counters are reserved ahead (`ctrReserve` 64) so a cut request cannot make the Mac refuse the following one. A refused counter stamps no `last_frame_at`, so it does not keep the Mac awake (`test_relay_client.py`).
**Blocking pops do not exist over Upstash's REST API** — cadence is the only lever, so do not
propose BRPOP. The phone's four failure sentences live in
`RelayChannel.Trouble`; the Mac's own sealed refusals, `LEASE_REFUSAL`
included, are shown verbatim and never reworded there.

**The address rule and the last good address.** `relay.address_ok(url,
scheme)` is the one rule for both lanes: the scheme exactly (`https`, `wss`),
a host, and a host that is not this computer (`localhost`, `*.localhost`,
loopback or unspecified in any spelling). `relay.ALLOW_LOOPBACK` additionally
lets plain `http` / `ws` to this computer through; only tests and the latency
bench set it, in memory. `load` and `save` both settle the stored addresses:
a valid one is used and `save` remembers it as `url_good` / `ws_url_good`; an
empty one stays empty (`set_url("")` clears the remembered one too); a bad one
is replaced by the remembered one, else by nothing, and `address_refused(lane)`
makes the connector's standing `bad-address`; `url_refused` /
`ws_url_refused` keep that across a save and a restart, until a valid address
or a set (clearing included). `load` never writes. One warning
per process and lane, never holding the address.
`_start_relay_connector` also drops channels that belong to no paired phone,
and nothing at all when the paired list is empty.

**The outage is shown on the Mac.** `away_outage.judge` calls a mailbox
standing that has not been `ok` for `AWAY_OUTAGE_SECONDS` (300) an outage;
`BobDaemon._on_relay_tick`, run by the connector's supervisor, latches `since`
and publishes `devices.away_outage` (`reason`, `line`, `since`) on a change
only. It leaves when the link answers or Away access goes off. While the
socket lane is `ok` the line says only that notifications are not reaching the
phone. One Mac notice per outage (`on_alerts`, `kind` `notice`), held while
the vitals say offline and for `NOTICE_SETTLE_SECONDS` (60) after, and never sent down the phone leg.

How the phone chooses its route once it knows it is away — relay-first for writes, the direct walk's probe length, the cold-launch seed — is the phone's own rule and lives in `docs/phone-contract.md`. While the socket lane is open the phone sends every request down the socket first and falls the same request through to this mailbox; the rule is `docs/phone-contract.md`'s too.

## Account dials are on both phone tuples

Three verbs, each on `LAN_ACTIONS` **and** `REMOTE_ACTIONS` (away stays inside
home) and in `BOT_NEVER_ACTIONS` (which account bills is a person's call):
`set_launch_account_choice` (`choice`: `auto`, `main` or
`^[0-9a-f]{4,32}$`), `set_account_thresholds` (`five_hour` and/or `seven_day`,
digit strings in `launch_accounts.FIVE_HOUR_CHOICES` /
`SEVEN_DAY_CHOICES`) and `set_account_handoff` (`enabled`: `on` / `off`).
Every value on the wire is a string; each is parsed beside the `set_board_*`
branch, anything else is a 400 (never clamped to a near value), and a good one
goes to `BobDaemon.request_preference` under the preference names
`launch_account_choice`, `account_thresholds` and `account_handoff_enabled`
(`PHONE_PREFERENCES`), which the menu-bar app's `PREFERENCE_REQUESTS` hands to
the same setters the panel's presses reach. A 200 means accepted, not
applied. `accounts_writable` rides `_pipeline_writable()` as the version
marker: an older Mac sends none and the phone draws no Accounts page. The six
folder verbs and the master switch stay off both tuples.

**Why `set_account_handoff` is on `REMOTE_ACTIONS` too** (its own argument,
not a copy of the dials above). Of the three it alone licenses an act: with
it on, Dark Army may replace a running session on a limit-struck account with
a fresh one on another account the person already signed in and enabled.
Away stays acceptable because the reach is bounded: `board_dispatch` and the
master accounts switch must both be on and neither has a phone verb (a change
asked of the Chief Agent from a phone is still pressed for the person,
`docs/chief-agent.md`, *A setting the person asked for*), the paired bot is refused (`BOT_NEVER_ACTIONS`), each session gets
one try, a lineage is not moved again for 30 minutes, nothing moves while a
permission or question waits or once the person types, and it never starts a
card, moves a column or pushes, so a stolen lease only shuffles work between
the person's own accounts in the same folder. Thresholds parse `[0-9]{2}`. The state frame's
`accounts` section (an omittable section, carried by the phone's picture)
names accounts by id and label only. **`dismiss_finished`** (`session_id`, else 400) is on both tuples, as `hide_session`: it drops the record of an ended run, re-checked at the press (refused if it runs again, was `evicted` or has a prompt open), 200 or 409 `{ok, detail}`; the bot may send it, no agent. Never `dismiss`.

## Usage bars name their account, never its email

**Usage bars name their account, never its email.** With launch accounts
switched on (`docs/launch-accounts.md`) and another Claude account's reading
in hand, `/api/usage` (loopback, the sealed `usage` read on both doors and
the state fold's `with_usage`) carries that account's `session` and
`weekly_all` bars too, from `limits.other_account_bars` over
`launch_account_readings()`. Two keys name the account: `account` (its id,
`main` for Main) and `account_label` (the name the person typed). **Absent
means Main**, and Main's bars are labelled only while another account's are
present, so a single account's body is byte-identical to before. Other
accounts' bars are appended **last**, after Codex and Grok, with the label
in the title (`Current session · Work`), so every first-match reader keeps
finding Main's and an older client's `provider:kind:title` id never
collides; `snapshot`, which `_window_start` reads, stays Main's. **No email
and no folder rides any door** (and the `accounts` section names ids and
labels only, *Account dials are on both phone tuples*): the email each account signed in with is
read on the menu bar (`limits.account_email_for`) for the strip's tooltip
and the panel's stdin `account_emails`, nothing else. The panel's
`account_emails` also feeds its **Copy my accounts' emails** button, which
writes this Mac's clipboard only (`docs/launch-accounts.md`, *A page opens for
every account*): still no door. Pinned by `test_account_rings.py` and
`test_page_copy_rule.py`.

## Phone Spenders are grouped by provider

**Phone Spenders are grouped by provider.** `/api/usage` retains legacy
`attribution.models` and adds `attribution.providers`. Stored Claude/Grok
turns use their recorded provider and each provider's priced local work as
its estimated-cost denominator. `codex_spenders.py` reads timestamped local
journal usage independently of the live roster and history database, keeping
the model at each event. Codex percentages mean **share of locally recorded
tokens**, input plus output; cached input and reasoning output are subsets.
They are neither dollars nor account-wide allowance shares. The Codex period
uses its own current matching account window, otherwise a named rolling
5h/7d window (day is rolling 24h). Parsing runs on the existing usage executor,
with a locked incremental byte cache, bounded progressive discovery, replay
deduplication and explicit partial/unavailable coverage. No persistent files
or Codex internal database are read or written. The phone decodes an absent
providers key as neutral legacy Spenders, honors an explicit empty list,
and replaces attribution on both successful transport legs; pairing reset
clears it. The desktop panel keeps its existing legacy response.

The sealed reads — `log`, `work_record`, `lifecycle`, `history_week`, `history_insights`, `costs`, `knowledge`, `manual_checks`, `card_changes`, `review_offer`, `worktrees`, `scout_reports` / `scout_report`, `plans` / `plan`, `image`, `conversation`, `done`, `open_cards`, `bearings`, `card_sync` — are `docs/sealed-reads-contract.md`; `log`'s rule (a read above the `action` branch, on `_lan_home`'s allowlist and in `_sealed_run`, no lease, no `remote_activity`) is stated there once.

## The phone doors keep an access log

**Every refused knock on either phone door is written down, after the door has answered.** `access_log.py` is `event_log.py`'s shape on its own file (`~/.dark-army/access-log.jsonl`, `paths._PRIVATE_FILES`, ≤ 2000 lines, 30 days — **the cap evicts `refusal` lines only**, so a flood from one peer cannot push the `burst` line that keeps its own alert open off the end; only the TTL or an ack closes an alert, and `MAX_ALERT_ENTRIES` (200) is the belt on the lines the cap spares, which takes **closed alerts first** — an acknowledged or TTL-expired burst with its ack, oldest first — and falls back to the oldest open one only when the belt is still exceeded, so two hundred closed alerts can never evict an unacknowledged, in-date one): one `refusal` line per turned-away request — `door` in `access_log.DOORS` (`lan`, `pairing`, `upload`, `relay`), `peer` (the LAN address, or for the relay the paired **device id**, since the internet gives no sender), `reason` in the closed `REASONS`, `device_id` where the door knew one, and the sentence composed once in `access_log.sentence()`. The recorder, `ApiServer._record_access`, is **fire-and-forget and sits on the line before each existing refusal `return`** — in `_handle_lan_client` (the five 426 routes, the 404, and the body rule's oversize refusal through `_read_request(on_oversize=)`), `_home_open`, `_home_accept_preverified`, `_lan_pair` (its `pair_plain` gate and the typed exchange's `pake` refusals included), `_lan_pair_sealed`, `_lan_upload`, the two accept-time refusals — `tunnel` for a knock that landed on a VPN address and `busy` for one over a connection cap, both recorded with nothing read — and `relay_client._drop` — and **never changes a verdict**: `test_access_log_doors.py` compares each refusal with the recorder spied out. What is never logged: the raw `X-Bob-Channel` (derived from the home key), a channel id, a mailbox URL, a pairing code, a key, a `goodbye` or the `goodbyes` list — `access_log.FORBIDDEN_KEYS` widens the diary's fence with those names as the second fence.

**A burst is an alert.** `BurstDetector` (pure, in memory, LRU-bounded to
`MAX_TRACKED_PEERS`) counts `WEIGHTS`-weighted refusals per peer:
`BURST_THRESHOLD` (5) inside `BURST_WINDOW_SECONDS` (600) raises one alert,
then none for `ALERT_COOLDOWN_SECONDS` (3600) about that peer. `ctr`, `ts`
and `kind` — refusals of a frame whose seal **verified**, the person's own
phone — weigh zero and can never alert. So does the relay's `rate`: its
bucket fires before the seal is opened, a quantity signal and not an
authenticity one (a stranger flooding the mailbox still produces counted
`seal` / `shape` refusals), so it is logged and never a hit. And an
`oversize` refusal **carrying a device id** — the body rule opened the
upload frame before refusing the body, so `_read_request` hands
`on_oversize` the id beside the path — is a keyholder's too-large photo and
weighs nothing at `BurstDetector.note(device_id=)`; the same reason with no
id, a stranger's body, still counts. The raise **awaits** the `burst`
append before its delivery and the wake, so no frame carries the banner
beside an empty `security.alerts`. The raise writes a `burst` line
(`id` = the alert id), one `access_burst` diary line, and one
`kind == "security"` row delivered at once through `_deliver_batch` — the
Mac banner and the phone buzz, the path `_deliver_alerts` drains through —
without draining the queued agent alerts, which wait for the snapshot's
own drain.

**One raise per `ALERT_FLOOR_SECONDS` (600), whatever the peer.** Source
addresses are free (IPv6 temporaries), so the per-peer cooldown alone let
one LAN machine raise two hundred alerts. `BurstDetector` keeps a
machine-wide `_raised_at` beside the per-peer `_alerted_at`: a burst that
clears its own peer's cooldown but lands inside the floor spends that
cooldown as usual and answers `{"fold": True, ...}` instead of the alert
dict (the raise answer carries no `fold` key). The floor is on **raising**
— the detector knows nothing of acknowledgements, so an ack never resets
it, and a burst right after an ack folds into the acked alert (on the log,
off the list) — and it is **memory only**: a restart lets the next burst
raise. `BobDaemon._fold_access_alert` writes one **`burst_more`** line —
`alert_id` naming the open alert, the folding knock's `door` and `peer`,
the running `count` and distinct-source `peers` (bounded by
`MAX_FOLDED_PEERS`, 1024 — at or past it the daemon counts no further and
both sentences render the figure as "at least N"; below it the wording is
exact and byte-identical) off the loop-only `_access_fold` record
`_raise_access_alert` sets — and **nothing else**: no diary line, no
`security` row, no banner, no wake (a wake per fold is a per-knock cost the
attacker controls; the count rides the next frame). A fold with no open
alert to fold into is dropped, never promoted to a raise. **The decision
and its journal write are serialised on the loop**: `_record_access` fires
one task per knock, so `note_access_refusal` takes `BobDaemon.
_access_alert_lock` around `BurstDetector.note` and the raise or fold it
leads to — the raise sets `_access_fold` only after its own executor hop,
and a sibling burst resuming inside that hop would otherwise find no open
alert and drop its fold; the refusal append stays outside the lock, so
every knock is still logged without waiting. The `burst` line is never rewritten: `AccessLog.open_alerts` is the
**one merge point**, giving each row the newest fold's `count` / `peers`,
its `ts` as `last_seen` (a `_CLOCK_FIELDS` name on purpose) and a recomposed
`text` — `N refused attempts from P and M other sources at the Wi-Fi door`,
no window clause — while a row with no fold reads `peers = 1`,
`last_seen = ts` and the byte-identical original sentence. The belt keeps
**the newest fold per alert**, drops one naming no `burst` on the file,
never counts a fold against `MAX_ALERT_ENTRIES`, and evicts a fold with its
alert in the same pass, so a flood of folds can neither grow the file nor
push an older open alert off the end.

The open alerts ride the
snapshot as the **`security`** section (`security_snapshot()`: `available`
stated, `alerts` from `AccessLog.open_alerts` **capped at the newest
`MAX_PUBLISHED_ALERTS` (8), oldest first, plus `hidden` for the rest** —
`ack_access_alert` checks the uncapped list, so a hidden alert still acks,
and the unavailable shape stays the two-key one — each carrying `door_word`
— the person's word for the door, `access_log.door_label` — beside the
`door` token, so neither Inbox draws `lan`, plus `peers` and `last_seen`;
omittable under `?sections=changed`), both Inboxes consume it and re-derive
nothing (the Mac banner for a `security` row is `notifier.post_notice`, no
buttons and no thread), and `access_alert_ack` `{id}` — on `LAN_ACTIONS`
and `REMOTE_ACTIONS`, a loopback `/api/action`, clear-never-set — writes
the `burst_ack` line. The log is read by token-gated loopback `GET
/api/access-log` (`since`, `limit`) and the sealed kind **`access_log`** on
both doors, `log`'s rule: a read above the `action` branch, no lease, no
record; **both stay uncapped** (`open_alerts` whole, merged). `access_log_supported` on
`_pipeline_writable()` is the version marker. Pinned by `test_access_log.py`
and `test_access_log_doors.py`.

## Every phone request is timed

**Every sealed request on either phone door is timed on the Mac, its
legs are echoed to the phone, and ten minutes of them land on the access
log as one line.** `link_timing.py` is pure and stdlib-only (`now` is
handed in): `LinkTimer.add` per request, a closed rollup every
`ROLLUP_SECONDS` (600) per `(door, device)` over a `MAX_SAMPLES` (512)
ring, nearest-rank `percentile`. The relay's hops are `dwell` (Mac wall
clock at pickup minus the phone's `ts` inside the opened frame — two
clocks, **approximate**, clamped at zero, never corrected;
`RELAY_SKEW_SECONDS` bounds it), `hold` (the held GET's wait, monotonic),
`open`, `run` and `answer` (seal + POST); the LAN door's are `open`
(`_home_open`), `run` and `seal` (`_home_answer`); both record `size`.
`_serve` stamps pickup and hold, `_handle_wire` times the opening and
hands `_execute` a `_Hops` record; `_lan_home` stamps inline. **The echo
rides the reply envelope, never the state body**: `"timing"` beside
`body` (`{dwell, hold, open, run}` away, `{open, run}` at home), so
the state digest and `_POLL_ECHO_FIELDS` are untouched and an `unchanged`
poll stays short; every shipped phone ignores the sibling key. The record
is fire-and-forget: `ApiServer.note_link_timing` is `_record_access`'s
shape (never raising into a door; `_execute` wraps it as `_drop` does, a
failed reply POST filed under status 0), and `BobDaemon.note_link_timing`
runs `LinkTimer.add` on the loop and appends one **`timing`** line on the
executor only when a window closed.

**A timing line never weighs and never alerts** — no `reason`, no
`WEIGHTS` entry, `BurstDetector.note` never called (a spy asserts it).
Its `hops` is the closed `HOP_KEYS` set (`n`, then `p50` / `p90` / `max`
per hop), stated literally in `access_log.py` and pinned equal to what
`LinkTimer.rollup` emits; `append` coerces values to `float` and refuses
a stray key; `PUBLISHED_KEYS` gains `hops` (`{}` on every other kind).
`sentence()` names each door's own hops (`relay: 74 requests in 10
minutes — picked up in 1.9 s typical, 3.8 s slow; handled in 0.04 s;
answered in 0.3 s`). The lines sit on **their own belt**,
`MAX_TIMING_ENTRIES` (600), oldest first as the first rung of
`_prune_locked`, counted against neither `MAX_ENTRIES` nor
`MAX_ALERT_ENTRIES`, and the file compacts once it runs `PRUNE_SLACK`
lines past what is held, never per append. `recent(include_timing=False)`
hides them unless asked: the loopback `GET /api/access-log` and the sealed
`access_log` kind take a fourth query key **`timing`** (`0` / `1`, default
`0`, 400 otherwise) — the rollups ride **beside** `limit`, at most
`TIMING_READ_LIMIT` (100) newest, so days of them never crowd a refusal
out of the phone's read — so an older phone and the panel's window never
see a line; `link_timing_supported` on `_pipeline_writable()` is the marker.
A line carries floats, a count and the `device_id` the log already
publishes — **no key, digest, claim, channel id or mailbox URL**.

**The phone keeps its own side.** `RelayChannel` and `HomeChannel` stamp
`sentAt`, `postSeconds` and `totalSeconds`, read `payload["timing"] as?
[String: Double] ?? [:]` tolerantly and fire `onTiming` beside
`onCounters` on every completed request (the `ctr_expected` retry reports
once, timed from the first POST; a cancelled or unanswered request reports
nothing); `PhoneClient` records into `LinkTimingStore`
(`docs/phone-contract.md`) and asks for `&timing=1` only where
`board.linkTimingSupported`; `backgroundRefresh` wires none of it.
Measured by `tools/relay_latency_bench.py`; the audit is
`docs/2026-09-20-relay-latency-audit.md`. Pinned by `test_link_timing.py`,
`test_access_log.py`, `test_access_log_doors.py`, `test_relay_client.py`,
`test_lan_access.py`, `test_unchanged_state.py`, `test_phone_remote.py`
and `test_relay_latency_bench.py`.

## A press carries a one-time mark

**A press carries a one-time mark.** `command_receipts.CommandReceipts` is a
bounded (256), TTL'd (900s), **memory-only** `(device, token) -> (status,
ctype, body)` map on `ApiServer`, consulted inside `_sealed_run`'s `action`
branch **below** the allow-list and **below** the lease check — a lookup above
either would let a token minted at home replay from a lapsed away window. 200
and 409 are both recorded (both are final answers about that press; a RETRY
mints a fresh token), the 409 stamped with its `refusal_code`; an absent or
malformed token is no dedupe and today's behaviour exactly. A restart forgets
every receipt, and what covers that window is the phone's own effect test,
`OutboxStore.alreadyLanded`'s argument one rung on: never resend what you can
check. Steering verbs: `docs/steering-queue.md`.

**A press still running is not run twice.** The phone resends the same mark by
itself while a verb is slow (another address, the relay, the mailbox,
PREPARE's replays), so the ledger also holds the runs in progress, under the
same `(device, token)` key; home and away hand `_sealed_run` the same device
id and share it. The join sits where the receipt lookup does, **below** the
allow-list and **below** the lease and bot-grant checks: every copy is
admitted on its own, and a copy sent after away access ended is refused. A
copy that finds its press running waits for that run and gets the same
answer; it is logged, counted as `phone_press_joined`, and is neither a
second `phone_action_sent` nor a second remote record (the run carries the
flags of the copy that started it). A marked run is its own task, awaited
through `shield` by every copy, the first included, so it does not end with
the connection that carried it: a relay connector being stopped (Away access
or the Socket link switched off) lets an admitted press finish and be filed.
An answer the ledger does not keep (202, 5xx, an exception) is shared by the
copies already waiting and then forgotten, so a later resend runs afresh;
the entry is removed however the run ends. There is **no time limit** on the
mark, because one that expired would let the double run back in: the phone
stops listening on its own clock, and a person's RETRY mints a new mark that
a hung verb does not block. At shutdown, after the steering lanes and before
any store closes, `ApiServer.finish_presses` gives running presses
`PRESS_SHUTDOWN_GRACE_SECONDS` (1s) and then cancels them. A press with no
mark runs inside its caller, as before. A restart forgets running presses as
it forgets receipts.

**The helper bot carries one too.** `relay_bot._marked` mints a
`secrets.token_hex(8)` mark per action, keeps a well-formed caller mark and
replaces a malformed one. It is applied once, before `_Line.request`'s retry
and `BotSession.request`'s stale-counter refire, so both resend the same
mark and the ledger (and, after a restart, the rebuild stamp) answers the
second copy. The bot is its own device, so its receipts never meet a phone's; the rebuild stamp is keyed on the mark alone.
Reads carry none.

## The phone's usage rides a sealed kind

(13 Dec 2026, `plans/2026-12-13-phone-app-usage-analytics.md`.) The phone
keeps anonymous notes about its own use (`docs/phone-contract.md`, *The phone
counts its own use, and the Mac decides*) and hands them to the Mac in one
bundle, sealed kind **`analytics`**, body `{"batch": <uuid>, "events":
[{"event", "props", "age_ms"}…]}`. It is a read-shaped kind: it sits in
`_lan_home`'s kind tuple and above the `action` branch in `_sealed_run`, on
**neither** `LAN_ACTIONS` nor `REMOTE_ACTIONS`, because it changes nothing on
the Mac. So no lease check (a phone whose away window lapsed can still report
what it saw; the lease bounds what it may *do*), no `remote_activity`
record, no receipt slot and no `phone_action_sent` count of itself. The away
door passes it behind `relay_client`'s per-device frame bucket. `track_event`
stays desk-token-only and on no phone list.

`phone_analytics.Intake.accept` is the boundary, not `clean_props`: each
event name must be a key of `PHONE_EVENTS`, so a Mac-only or desk-window name
(`daemon_started`, `card_merged`, `settings_opened`, `phone_action_sent`) is
dropped and counted in `dropped`; each property must be listed for that event
and be an enum word in its set, a real bool or an integer clamped into its
range, so a valid-looking `rm_rf` is still dropped. `age_ms` becomes the
row's millisecond timestamp (`Analytics.track(..., at=)`), older than seven
days or negative reads as dropped / zero. Bounds: 50 events and 16 KB a
bundle (413), 60 bundles an hour and 3000 events a day per device (429), the
last 32 batch ids per device remembered so a retry counts once (`duplicate`);
all in memory, so a Mac restart forgets them, and a crash-replayed frame
(`_home_open` notes it non-durably, like a read) may be counted twice, an
accepted gap. The source is `phone_home` (`LAN_ACTIONS` door) or
`phone_away`, which makes the platform `ios`; the Mac's one `distinct_id`
applies, so phone and Mac events join. The reply carries counts and the
Mac's `collecting` bool, never a value the phone sent. A paired bot gets the
plain 404.

**Consent is the Mac's.** `BobDaemon.phone_analytics_collecting()` is
`Analytics.active()` (the Settings switch, `DARK_ARMY_ANALYTICS`, the key).
`devices_snapshot()["phone_analytics"]` publishes it as a bare bool (never the
key; `devices` is on the ungated loopback `/api/state`) and doubles as the
version marker: an older Mac sends none, which decodes false, and the phone
sends nothing. A bundle that arrives while off is answered 200 with
`collecting: false` and tracked nowhere. Tests: `test_phone_analytics.py`.

## The day's spend rides the phone's picture

`spend` (`spend_today.py`) is in `_OMITTABLE_SECTIONS` and not loopback-only,
so both sealed `state` reads carry the Mac's own figure for today, composed at
most once a minute; where it went is the `costs` read
(`docs/sealed-reads-contract.md`).

## Lead Agents' settings asks are loopback-only

Lead Agents reads the Settings list at `GET /api/settings-list`, an
ungated loopback read like `/api/analytics-review`: plain text, one line per
row (`<crumb> › <title> — on|off [<row id>]`, `[may propose: <id>]` on the
six), 404 before the panel has published a list. The panel posts the list and
"this proposal was applied" on `/api/action` as `settings_inventory` and
`setting_proposal_apply` (`ApiServer.SETTING_ACTIONS`, desk token and Origin,
`_scratch_request`'s shape). The `setting_asks` state section is in
`_LOOPBACK_ONLY_SECTIONS`, so `phone_picture` strips it from both sealed
`state` reads; none of the verbs is on `LAN_ACTIONS`, `REMOTE_ACTIONS` or
`SESSION_ACTIONS`. The phone gets nothing.

## Other apps' account read is loopback-only

`GET /api/claude-accounts` is an ungated loopback read like
`/api/settings-list`, with no CORS header, on no sealed read kind, relay route,
phone tuple, action list or state section: it names a folder to nothing but a
process on this Mac (`docs/launch-accounts.md`, *Other apps on this Mac ask
which account*).

**The `fleet_activity` section rides both sealed doors** (the phone's Menu > Map,
`docs/fleet-map-contract.md`): in `_OMITTABLE_SECTIONS`, no longer in
`_LOOPBACK_ONLY_SECTIONS`. Words, ids, counts and call `seq` only; at most eight
calls a session; no timestamp, path, command or key.

**The `work_road` section rides both sealed doors** (the phone's Dashboard,
`docs/fleet-map-contract.md`, *The road*): in `_OMITTABLE_SECTIONS`. Card ids,
titles, counts, times and Dark Army's own sentences; no path, command or key.

**The `needs_you` section rides both sealed doors**
(`docs/session-state-contract.md`, *The need-you number*): in
`_OMITTABLE_SECTIONS`. Counts and project names; no title, question, id, path
or key. A buzz's `badge`, the ledger's `badge` and the live card's `needs_you`
are its `count`; the relay's keys are unchanged.

**The local model rides the sealed doors in two places** (`docs/local-model.md`).
`spawn_terminal` takes an **optional string `model`**, an Ollama tag (a non-string
is a 400, as `root` and `tool` are): the daemon re-checks its shape
(`dispatch.local_tag`) and that Ollama itself listed it, on Claude only, and
answers `started` or a refusal in words; nothing else of the argv is the
caller's. The `local_model` section is in `_OMITTABLE_SECTIONS` and **not** in
`_LOOPBACK_ONLY_SECTIONS`, so both sealed `state` reads carry it; it holds words,
counts and model tags and **no path, URL, key or prompt**. `local_model_speed_test`
is the Mac panel's own loopback verb (desk token and Origin through
`_authorised`) and is on neither `LAN_ACTIONS` nor `REMOTE_ACTIONS`.

`mission_tab_open` takes one **optional string `model`**, a bare Ollama tag (a non-string or one over 100 characters is a 400): Comm's + sends it for Local. It is honoured only while the Mac's own `mission_local_enabled` switch is on (retired 2026-12-20: the app no longer turns it on, so today it is always refused and the rail's Support Agents, the loopback-only `support_open`, is the local door), re-checked against the list Ollama itself reports under `_dispatch_lock`, and refused in words otherwise, never silently dropped; a paired bot's `model` is **dropped** in `_lan_run` by the verified sender and its tab opens on Claude. The `mission` section carries `local_offer` (`offered`, `model`, `label`, `suggested`, `caveat`) and each tab a `local_model`; they hold words and a tag, **no path, URL or key**.

`delivery_open` opens the Delivery Agent's one conversation or finds it alive.
It reads no field, is on `LAN_ACTIONS` and `REMOTE_ACTIONS`, and is refused to
the paired bot. `scout_open` does the same for the Scout Agent, on both tuples
and in `BOT_NEVER_ACTIONS`; a phone's never moves his settings, one that
fails answers a fixed sentence (`SCOUT_NOT_OPENED`; why is in the Mac's log), and
`scout_set` is on neither tuple. The `factory` section is in `_OMITTABLE_SECTIONS` and rides
both sealed `state` reads: words, counts and fix ids, **no path, commit or
session id**.

`model = local:<tag>` is accepted on the existing `board_update` / `board_create` `model` field of both sealed doors (shape-checked in the store; Start re-checks the tag against Ollama's live list). `step_model` is **loopback-only**: `_door_payload` drops it from **every** sealed action (not a named list: `board_reset`, `board_reorder` and any verb added later that reads `_board_fields` are covered) on both doors and for the paired bot, dropped rather than refused so the rest of the write lands.

## An answer may be the person's own words (21 Dec 2026)

`answer_question` takes an optional string **`other_text`** on both doors
(loopback, and the sealed one on `LAN_ACTIONS` and `REMOTE_ACTIONS`; no tuple
changes). A pick carries `option_index`; an answer in the person's own words
carries `other_text` and **no** `option_index`: both together, or a
non-string `other_text`, is a 400. The daemon (`answer_question`,
`_answer_question_now`, `_own_words_checked`) refuses in words, before any keystroke: a blank
answer, any C0 control character or DEL (refused, never stripped, like
`message_card`), more than `OWN_WORDS_MAX_CHARS` (500), a Grok or Codex
session, a multi-select, preview-layout or option-less question, and the
existing several-questions, stale-id, permission-prompt and waiting guards.
`_type_answer_burst` then steps Down (`OWN_WORDS_STEP_KEY`) until
`prompt_dialogs.claude_own_words_row` reads the free-text row focused on the
hosted screen, types the words only when it reads focused and empty, and
presses Enter only once `claude_own_words_typed` sees them in that row. **Never
a digit, never Escape.** The words reach no journal intent, decision capture,
diary line, log line or event (the steering queue's row holds them only while
the answer waits, `docs/steering-queue.md`); `question_answered_own_words` carries `door`,
`outcome` and `chars_bucket` only; `door` is the entry's `source`. The fixtures under
`host/tests/fixtures/ask_own_words/` were written by hand from the installed
client's label and pointer (2.1.352), not recorded.

## The panel's terminal pane is one socket

**The pane is one socket, not
requests** (`terminal_stream.py`, `TerminalStream.swift`): `GET
/api/terminal/stream?session=` with the write token is answered `200` and
held open as a framed stream both ways — `D` bytes / `X` exit / `E` refusal
down, `I` keys / `S` size up, `kind + u32 length + payload`. The opening
paint is `Screen.paint()` — the emulator's own drawing, scrollback and DEC
modes included — **never the raw ring**, which starts mid-sequence — as
**one or more `D` frames** under `PAINT_CHUNK_BYTES` / the codec's
`max_plain`, so a picture past `MAX_FRAME_BYTES` arrives whole; a send
failing for anything but a hang-up logs and sends
`STREAM_SEND_FAILED_REFUSAL`, held by `TerminalNoteHold`. Keys go up in
order with no drain wait and **no permission-prompt refusal** (the dialog
is on this screen; the phone's line route keeps every refusal). SwiftTerm
is fed straight from the socket, never through `@State` (hidden, it buffers
in `HiddenTerminalBuffer`), and owns the pty size (`sizeChanged`, debounced; a repeated size is not sent). The look is VS
Code's Dark Modern (`TerminalLook`; *The hosted terminal wears the cyber cursor*,
`docs/panel-window-contract.md`). The emulator parses on *read*
(`Screen.defer`, `LAG_SYNC_BYTES`) — the loop's pty reader parses nothing
— and the broker carries bytes as `b64`, so the two counters agree across a split. **The phone draws the same emulator** (SwiftTerm in
`ios/BobPhone/TerminalPane.swift`): at home on the same stream, sealed
per frame on the phone door (`POST /api/terminal/stream`, `SealedCodec`,
a kind on `_home_open` and never an action); away fed by the sealed
`terminal` read's `since_bytes` leg — bounded by `TERMINAL_POLL_RAW_BYTES`
with `data_more`, the paint on `-1` or a fallen-off cursor too
(`_terminal_paint_tail` holds the rest), `grid=0` skipping the rows — and
typing raw `bytes` on `terminal_input`
under the desk's rules. **The width has one owner at a time**: the Mac
while the pane is showing the session (`_panel_focused_sessions()`, whose
one input is the pane's own `panel_terminal` heartbeat — it states the
session id only while the panel can be seen, so nothing is anded onto
it), the
phone once it is not (`terminal_phone_resize`, the hand-back
`_panel_pane_size`).
`terminal_stream_supported` on `_pipeline_writable()` is the marker; long
form `docs/transport-contract.md`, `docs/phone-contract.md`. Pinned by
`test_terminal_socket.py`,
`test_terminal_stream.py` and `test_phone_terminal.py`.
