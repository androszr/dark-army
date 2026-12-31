# Agent bug reports and GitHub issues

When an agent run building or testing something else notices that the working
app is broken somewhere its own plan does not cover, it reports it with
`dark_army_report_issue`. Dark Army files **one "Bug:" card in Prep** in a
fixed format, and from that card one press of the person's opens it as an
issue on the project's GitHub repository. Plan:
`plans/2026-12-06-agent-github-issues.md`. This is the contract; the module
docstrings (`issue_report.py`, `board_issue_store.py`, `daemon_issues.py`)
carry the detail.

## The trigger

A **defect the app already had** and that this run does not fix: a
`PRE-EXISTING` red that is a real bug, an auditor `BASELINE:` line, broken
behaviour any role saw outside the plan. Never work to do (that is
`dark_army_add_card`, a follow-up) and never friction in the workflow itself
(the friction card, `docs/agents.md`). Subagents lack the `dark_army_*` tools,
so the `/buildidea` coordinator calls the tool for its roles' findings
(`references/implement.md`, Phase 6.7; the pack's generic copy says the same).
The tool is on both hosts (Claude and Codex): it writes one board row and
types nothing.

## The template

`issue_report.compose_body` is the template, once, in code, so it reaches every
enrolled project through the machine-wide tool. Six headings in this order:
`## What happened`, `## What you wanted`, `## How to reproduce`,
`## Evidence` (fenced; at most 40 lines), `## Cost`, `## Found by`, then one
footer line, `Filed by Dark Army from an agent run; N things were removed
before filing.` At most 7,000 characters. "Found by" (the project, the card,
the short commit, the role) and "Cost" (the card's own figures through
`run_figures.compose`, then the agent's words) are **composed by the daemon**;
the agent supplies neither. The schema names no project, card, label, URL or
repository.

## Redaction

Defence in depth, never a guarantee: `issue_report.redact`, nine rungs in
order — known secrets (the desk and session tokens and every channel's
`secret`; and, read fresh from disk for each report, every enrolled project's
key under both folder names, each phone's home key, and each relay channel's
key, password, push tokens and pass; and the analytics personal key; one under
16 characters is left, and a start of 8 or more that a length limit cut off at
the end of a field goes too; each one that spells 32 bytes is looked for in
every usual spelling: as stored, base64 with either alphabet, with JSON's `\/`,
and hex in either case), PEM private keys, token shapes (GitHub,
Anthropic, OpenAI-style, Slack, AWS, Google, JWT, PostHog's personal `phx_`,
`Bearer`), `Basic
<credential>` (the word `Basic` stays; any value after an `Authorization`
label goes, a bare one only when it decodes to readable `user:password`
text), the value of curl's `-u` / `--user` (only inside a curl command and its
continued lines; it goes whole, a bare username too, and placeholders stay),
a whole environment-assignment line
(before the keyword rung, so one line is one replacement), a keyword followed
by `:` or `=` and a value, the credentials in a URL, and finally paths. The
keyword rung takes `password`, `passwd`, `pwd`, `secret`, `token`, `api_key`
and the compound `private|secret|access|auth|signing|encryption` `_key` (never a bare
`key`), with a plural or a `_suffix` (`secret_key`, `AWS_SECRET_ACCESS_KEY`,
`tokens`), a quoted key, and a value that is quoted, unclosed or bare; the
quotes may be the escaped ones of JSON inside a string. A joined-up name is
caught when one to six words stand before a keyword that starts with a capital,
all capitals included (`clientSecret`, `clientSECRET`, `client2Secret`,
`awsSecretAccessKey`, `AWSSecretKey`), while `mytoken` is not; at most eight
`_suffix` parts are read, and `pass` is deliberately not a keyword. When the value is itself a name
with a value (`pwd: token: abc`), the last value goes. Only an exact
`[secret removed]` or `<…>` placeholder is left. Text glued onto the marker,
quoted or not, goes with it, but not punctuation or a quote that closes
something around it, so a mark on its own survives the second cleaning at the
press. **Not caught:** a quoted piece glued onto any other value (`ab"cd"`), the
words after a space in an unquoted value, a joined-up name with no capital to
mark the keyword (`clientsecret`, `CLIENTSECRET`) or with more than six words
before it, a key that is percent-encoded or escaped twice, and the first part of
a value that itself reads as a name (`hunterSecret:abc` keeps `hunterSecret`).
Two quoting cases also leave a secret. A value ending in a backslash, followed
by a field in the other quote style, hides the next secret
(`token="a\" user='bob' password="hunter2"` keeps `hunter2`). A value with an
escaped quote before another name closes at that quote
(`password: "a\"hunter2 token: c d9"` keeps `hunter2`).
Nor is a value on the line under a name that was itself read as the value of the
name before it (`pwd: token:`, then `abc` below). The second cleaning at the
press reads any quote straight after a mark as glued on, so ordinary code such
as `d.get("a", "b")` can lose more and be counted again; that is accepted,
because it cannot tell that quote from a password stuck onto the mark, and it
removes too much rather than too little. The path rung turns the
project root into `<project>`, then every other absolute path under the home
folder, `/Users/`, `/private/`, `/var/folders/`, `/Volumes/`, `/opt/`,
`/home/`, `/tmp/` (also as a `file://` address) or `~/` into
`<path outside the project>`; a relative path is untouched. A secret in a
shape none of these knows passes. **The real guard is that a public repository
always waits for a person**, and the card shows the exact body before the
press. The body is redacted again at the press, because the person may have
edited the card since.

## The cap and the dedupe

`MAX_ISSUES_PER_RUN = 2`. A run is the calling session's bound card and that
card's `dispatched_at` (a new dispatch is a new run), or the session id when it
has no card. The third report is refused in words telling the agent to list it
under `Follow-ups not filed`. A report whose title is `similar` (the friction
loop's rule: `loop.py dedup`, pinned by a parity test) to a `Bug:` card in the
same project adds a "Seen again" note to that card, files nothing and spends
none of the run's two.

## The gate (what may reach GitHub)

The card is always the first step. GitHub is a second:

* **The person's press** (`board_open_issue`, **loopback only**: on neither
  `LAN_ACTIONS` nor `REMOTE_ACTIONS`; the phone draws the link and has no
  press). Armed, then confirmed on the card. It works on any repository whose
  issues are on.
* **The agent route**: the project's switch `agent_issues_by_root` ("Agents may
  open GitHub issues", Settings, Projects; off by default) **and** the request
  carried the channel's own inbound `secret` **and** the repository's
  visibility is `PRIVATE` or `INTERNAL`, all re-checked when it fires. Any
  other case records `held` ("public repository — waiting for you to open
  it") and sends nothing.

`gh` is run only through `daemon_issues._run_gh`, one issue task at a time
machine-wide, with `cwd` the card's enrolled root, no `--repo`, `--hostname` or
token, and the body in a 0600 file under `~/.dark-army/issue-drafts/` (0700)
deleted in a `finally`. Only fixed words, labels from the table, a title
starting `Bug: `, `[a-z0-9 ]` search words and a drafts-folder path reach its
argv (`issue_report`'s builders raise `ValueError` for anything else).

Steps of a press: `auth status`; `repo view` (no repository or issues off is
`failed`); the agent's visibility rule; a search of open issues with a
`similar` title (a hit records `duplicate` with its link); `label list` and
`label create` for missing labels (never `--force`); `issue create`
`--body-file`; the URL must be `https://<the repository's host>/…/issues/N`.

## Labels

Fixed: `P1: next`, `P2: soon`, `P3: later`, `agent-found`, `agent-ready`
(added when `reproducible`). A missing label is created on first use with a
fixed colour and description; an existing one is never edited.

## States

`card_issues` (schema 40; `card_runs`' shape: no `cards` column, not in
`_WRITABLE` or `ApiServer._BOARD_FIELDS`, dropped with the card, swept for
orphans) holds `held`, `opening`, `opened`, `duplicate` or `failed`.
`claim_issue` is `held`/`failed` to `opening`; `record_issue` writes only while
`opening`; a restart turns `opening` into `failed` ("check GitHub before
pressing again", and a second press finds the issue through the search). The
snapshot's `issue` object (`state`, `url`, `number`, `labels`, `line`,
`from_card`) is **absent where the card has no row**; the Mac and the phone
draw `line` verbatim and a `Link` only for `https://` on `opened` or
`duplicate`. The run record (`ship-runs.jsonl`) lists the run's reports under
`issues`.

## What a forged call gains

Without the channel's `secret`: one Prep card, as with `dark_army_add_card`.
With it (a forger already holding a session's channel process): a publication
to that project's **private** repository where the person switched it on. That
is the accepted cost of the switch.

## Papercuts

`dark_army_report_papercut` is the any-time report of **friction in something
the agent was given**: a skill, an agent brief, a hook, a helper script or a
tool (a script that fails, an instruction that is wrong, a missing permission,
a step that loops). It is not a bug report (a defect in the app being built,
above) and not the improvement loop's handoff `Friction:` card (one per
`/buildidea` run, in Dark Army's own checkout, `docs/agents.md`).

- **Schema.** `subject_kind` (`skill`, `brief`, `hook`, `tool`, `doc`,
  `other`), `subject`, `tried`, `expected`, `happened`, optional `fix` and
  `excerpt`; no project, card, root, title or column. The channel restates
  `papercut.FIELD_LIMITS` and the daemon clamps again (`test_papercut.py`
  pins equality).
- **Template.** One Prep card titled `Papercut: <subject> — <first sentence of
  what happened>`, `filed_by = 'papercut'`, `finding_key =
  papercut:<kind>:<subject>`, author the session id (so it reads as
  `workflow`, `docs/card-sources.md`), in the project the session works in
  (a card folder resolves to its checkout). The prompt has four headings and
  an optional excerpt cut to twelve lines. `create_card` is called directly,
  as the analytics review does, with no goal, plan or stages.
- **Redaction.** Every field passes `issue_report.redact`, as defence in
  depth.
- **Caps.** Three writes a session (a note counts, so a looping agent runs
  out), five new cards a project a local day (read from the board, so it
  survives a restart) and ten notes a card a day (in memory, `papercut.Ledger`).
  Past a limit the agent is told in words to stop and carry on.
- **Dedupe.** By subject key, against an **open** card in the same project
  only: a repeat adds a `Papercut seen again` note; a Done card's regression
  files a new card.
- **Interrupts nobody.** A Prep card is no inbox kind, no banner, no phone
  buzz and starts nothing; the verb is no API action and on neither
  `LAN_ACTIONS` nor `REMOTE_ACTIONS`.
- **Maintenance runs** are denied the verb (`maintenance.mcp_deny_rules`
  covers every `VERBS` entry but `add_card`), and the daemon refuses a
  maintenance-stamped session too.
- **Who is told.** Claude sessions through one bullet in the channel's
  `instructions`; Codex through the tool's description.
- **Counted** as `papercut_reported` (`status`: filed, folded, capped,
  refused; `kind`; `mirror`: none, filed, folded, capped, failed), never the
  words.
- **What a forged call gains:** at most three Prep cards or notes per
  attributed session and five cards per project per day, strictly less than
  `dark_army_add_card` already allows, and at most one card or note per call
  on Dark Army's own board, only under a name the pack ships, within that
  board's five-a-day and ten-notes-a-card caps.

### Mirrored to Dark Army's own board

A papercut about something Dark Army ships also files, or folds into, a card
on Dark Army's own checkout, where the fix is made. The reporting project's
card is filed first and **exactly as above**.

- **What is mirrored.** A subject named in `pack_render.shipped_manifest()`
  (the vendored pack's skill folders, helper-script basenames inside them and
  brief roles, listed by name, never opened; `__pycache__` and `.test.` files
  excluded), and only when the reporting root has a `pack_ledger` row, so a
  project's own `review` skill is left alone. A brief counts as
  `<that project's prefix>-<role>`, `bc-<role>` or the bare role.
- **The key.** A brief is keyed `papercut:brief:bc-<role>`, the key a
  report from inside Dark Army's checkout already gets, so they fold into one
  card; a helper script is `papercut:tool:<basename>` whether reported as a
  `skill` or a `tool`; a skill keeps its folder name.
- **Never mirrored:** `hook`, `doc`, `other`, the board's channel tools and
  any name not in the manifest.
- **No mirror when** the reporter is Dark Army's own checkout, there is no
  own checkout (`_find_own_checkout()` is empty) or it is not a known root.
- **Caps.** Dark Army's root has the same five new cards a day and ten notes
  a card a day, shared with reports filed from inside the checkout. A capped
  or failed mirror never changes the reply: only a filed or folded copy adds
  words to its `detail`.
- **The copy is authored by Dark Army, not the reporting session**, so no
  session can attach a plan to it (`attach_plan_by_session` matches a
  session's own Prep cards).
- **The session spends once per call**, when the project leg filed, folded or
  hit its note cap, or the mirror leg filed or folded.
- **Redaction twice.** Every field is redacted against the reporting root,
  then again against Dark Army's root; the card says which project it came
  from by its board name. The card is a Prep card, so it starts nothing and
  raises no inbox entry, banner or buzz.

## Out of scope

Following an issue after it opens (closed by a pull request, comments), a
phone press, a `.github/ISSUE_TEMPLATE/` form, counting reports in the weekly
retrospective, hosts other than the one `gh repo view` reports.
