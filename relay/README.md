# Dark Army's relay — a sealed mailbox on Vercel

This folder is the whole relay: one serverless function (`api/box.js`, no
dependencies) that carries **sealed envelopes** between your Mac and your
phone when the phone is away from home. The relay can never read, alter or
forge anything it carries — every envelope is ChaCha20-Poly1305, keyed with a
secret only your two devices hold. The security boundary is that seal, not
this service; the relay is deliberately dumb.

**The relay asks for a pass before it touches storage.** Every request to
`api/box.js` must carry `X-Dark-Army-Pass: <t>.<tag>`, a short-lived proof
made from `PUSH_SECRET` (see below) that only your Mac and the phones it
paired can make; a request without one is refused before the function runs a
single Redis command. With `PUSH_SECRET` unset the mailbox answers 503
"unconfigured" to everything — off, never open.

Messages live at most **120 seconds**, a flooded channel keeps only its
newest 32 envelopes, and each channel is capped at 240 requests a minute.
Nothing carried is ever logged — there is no logging call in the function at
all.

## Deploy, in five commands

```sh
cd relay
npm i -g vercel            # once, if you don't have the CLI
vercel deploy --prod       # creates the project, prints its URL
vercel kv create bob-relay # or create an Upstash Redis store in the dashboard
vercel env pull            # confirm KV_REST_API_URL / KV_REST_API_TOKEN are set
```

If you create the KV store in the Vercel dashboard instead, link it to the
project so the two environment variables `KV_REST_API_URL` and
`KV_REST_API_TOKEN` exist in production, then redeploy.

Set `PUSH_SECRET` **before** you rely on the mailbox (it is required for
the mailbox itself now, not only for buzzes): `vercel env add PUSH_SECRET
production`, then redeploy. Paste the value with **no leading or trailing
space or newline**: the Mac stores the password trimmed, so a stray space on
the Vercel side makes every pass mismatch (the Devices page and the phone say
"does not match").

**Make it random, not memorable**: `openssl rand -hex 32`. Every phone holds
a pass derived from it and every request carries a tag made from that pass,
so one stolen phone or one captured request is enough to test guesses
offline; a human-chosen password falls to that, 64 random hex characters do
not. Plain ASCII also keeps the Mac and Vercel holding the same bytes.

Finally, put the deployment's `https://…` address and the same push password
into Dark Army's panel: **⋯ → Devices → Relay address…**, and turn on
**Away access**.

### Rolling it out without stopping anything

The relay refuses old devices from the moment it is updated, so away access
stops for any device that has not caught up. New devices send the pass header
to an old relay harmlessly. The smooth order is:

1. update the Mac (Dark Army), with the push password stored in **Relay
   address…**;
2. open the phone once on home Wi-Fi: it collects its pass from the Mac, no
   pairing again (Profile → AWAY → **relay pass** reads **held**);
3. redeploy this folder to Vercel (`vercel deploy --prod`);
4. set the same password on the socket relay (`relay-ws/`, `fly secrets set
   PUSH_SECRET=…`) and redeploy it.

In any other order the phone and the Mac say plainly what they are waiting
for, and coming home once fixes it. Changing `PUSH_SECRET` later revokes
every pass at once; each phone collects its new one at its next home
check-in.

## Push (`api/push.js`) — environment variables

The push route forwards one tiny nudge to Apple so a sleeping phone can show
a banner. It needs five environment variables in production:

- `APNS_KEY_P8` — the `.p8` provider key's contents;
- `APNS_KEY_ID` — that key's id;
- `APNS_TEAM_ID` — your Apple developer team id;
- `APNS_TOPIC` — the app's bundle id;
- `PUSH_SECRET` — a random value you generate (`openssl rand -hex 32`;
  see above for why not a memorable password). The route refuses any request
  whose `Authorization: Bearer …` header does not match it (compared in
  constant time), so only your Mac — which stores the same secret in the
  panel's **Relay address…** sheet — can send a buzz. The same password is
  the root of the mailbox's passes (above) and, set on the socket relay, of
  its passes too.

All five are required: with **any** of them unset the route answers 503
"unconfigured" and sends nothing — off, never open. (`APNS_TOPIC` included;
without it Apple would refuse every push with MissingTopic, which used to
surface as a generic 502 that looked like an outage.)

Rate caps: 30 pushes a minute per channel and 120 a minute across all
channels, so a rotated channel id cannot dodge the window.

Behaviour details, so an odd answer can be read: the APNs request itself is
bounded at 8 seconds (a hung Apple connection is this route's own 503, never
Vercel's 504); a 403 from Apple — usually a rotated provider key invalidating
the cached JWT — mints a fresh token and retries once; and every buzz carries
a collapse id and a short (10-minute) expiration, so a phone that was offline
wakes to **one** collapsed banner rather than a backlog of everything it
slept through.

**Push titles travel in plaintext.** Unlike everything else the mailbox
carries, a banner cannot be sealed — iOS renders it from the plaintext `aps`
dict, so what the banner says transits Vercel and Apple readable. The route
builds that dict itself from a closed set of short caller fields and nothing
else: `title` (a nickname plus a fixed phrase, `aps.alert.title`), `work`
(one line naming the card or session, clamped to 80 characters, the
subtitle), `need` (one line saying what is needed — the agent's own summary
or question, or a tool's bare name — clamped to 120 characters, the body),
`badge` (a count), `kind` (`security`, `permission`, `question`,
`attention`, `finished` — mapped to a bundled sound name here; an absent or
unknown kind is the default sound), and, for a phone whose lock-screen
switch is on, an `act` word (`permission` / `acknowledge`) plus opaque
`session_id` / `request_id` identifiers that only pick the notification
category. The command being approved, a file path, a project name and a
branch never ride. The same route carries the phone's Live Activity under
`event` (`update` / `end`), its content-state built here from the same
closed set. `face` is a cast slug: when it names one agent the banner may
be adjusted before it is shown, and no image rides the wire.

## Deployment Protection must be OFF for production

The phone talks to this function directly, and it cannot pass a Vercel SSO
wall — so Standard Protection has to be disabled for the production
deployment (Project → Settings → Deployment Protection). That is acceptable
here because the function turns away every request without a valid pass
before it spends a storage command, and what is behind the pass is
ciphertext with a 120-second TTL behind a rate cap: 240/min per channel,
480/min per sending address and 2,400/min across the whole relay, each per
method (the caps now bound a pass holder, not a stranger; only a sender
within its own caps counts toward the relay-wide one). A stranger who learns
the relay's address buys a refused function invocation — no Redis command,
no mailbox, no way to push real messages out of a phone's box — and the AEAD
on both ends stays the boundary for content.

**What code cannot stop:** a refused invocation is still a function start,
which no code inside the function can prevent. Only a rule at the platform's
front door can drop those (for example a Vercel Firewall custom rule denying
`/api/box` requests that carry no `X-Dark-Army-Pass` header); that setup
step is not enforced by anything in this repository.

## What the operator of this deployment can see

You operate this relay, so be honest with yourself about what that position
sees, even though it can decrypt nothing:

- **channel ids** — opaque 32-hex strings, one per paired phone;
- **IP addresses** of your Mac and your phone, whenever they poll;
- **timing and volume** — when envelopes flow, and how big they are.

That is the residual metadata cost of any relay. It is shrunk by the short
TTL, the absence of body logging, and the fact that you are the only tenant —
but it cannot be removed by design, so it is written down here instead.
