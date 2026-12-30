# Command-line assistants and permission asks

Dark Army requires Claude Code. Codex and Grok are optional. The board and
phone publish which of `claude`, `codex` and `grok` Dark Army found on PATH or
at their usual install sites. A missing assistant stays visible with **not
installed on this Mac** and cannot be selected for a new run. Start rechecks
the executable and gives the same refusal if it disappears after a snapshot.

| Assistant | Default asking mode | Ask in Needs you | Answer from Dark Army |
|---|---|---|---|
| Claude Code | Its own configured mode | A trusted `PermissionRequest` hook shows the tool and command | Allow or Deny once through the hook, on panel or phone |
| Codex 0.155.1+ | Its own configured approval preset | A trusted `PermissionRequest` hook shows the tool and command | Pending a recorded concurrent-dialog check; until then the row says to answer in its Codex terminal |
| Grok 1.0.116 and 1.0.122 | Auto-review: Grok approves routine work itself and asks for the rest | A `permission_prompt` notification plus an open `permission_requested` event raises the ask; the command shown is Grok's own record of the call | A hosted terminal can be answered with the once-only digit, only when the command in the dialog on the screen is exactly the command shown |

Dark Army never grants an always-allow rule, edits a permission policy, or
answers an ask raised inside a helper agent. A helper ask says **Raised inside
a helper agent — answer it in the terminal.** An ask in a terminal Dark Army
did not open says **Answer this in its terminal — Dark Army did not open that
terminal.** A missing or changed Grok dialog is refused with a reason and
left for the person at the terminal.

## What Allow and Deny check in a Grok terminal

**A digit is written only when the command in the dialog is, letter for
letter, the one on the row.** The row's command comes from Grok's permission
line, else from the one call of that tool still open in the newest turn of the
session's `updates.jsonl`; words from a hook message are shown where Grok
recorded none, and never answer. The screen side is
`prompt_dialogs.grok_command`: only the block of `┃` rows that ends at the
allow row is read.

No key is pressed, and the row or the press says why, when:

- Dark Army cannot tell which command it is (none recorded, or two open calls);
- the request is not a shell command (a file edit, a connected tool);
- the command is longer than the 300 characters Dark Army shows, or holds a
  line break or another character that does not print, or ends in a blank;
- the dialog hides part of it (`… Ctrl+F to expand`);
- the dialog takes more than one row. Grok marks a wrapped row `┆` and a new
  line `│`, but Dark Army does not yet rebuild either;
- the one row reaches the last usable column (the screen's width less 11) or
  ends in a backslash;
- the dialog shows another command, or is not the 1.0.116 layout.

The request stays open. A new Grok version needs a new recording.

## Codex's one-time trust step

After a build installs the new `PermissionRequest` group in
`~/.codex/hooks.json`, open any Codex terminal and enter `/hooks`. Trust Dark
Army's **PermissionRequest** command. Codex records the choice as a
`permission_request` entry under `[hooks.state]` in `~/.codex/config.toml`.
Until that group is installed and trusted, Codex does not deliver permission
asks to Dark Army; the ordinary terminal dialog remains the way to answer.

Codex's answer route is deliberately held off until
`tools/permission_hold_livefire.py --tool codex` produces a genuine
`VERDICT: CONCURRENT` or `VERDICT: SERIAL` on a hosted terminal. The route
must be checked again after a Codex CLI version bump, because the dialog's
ordering belongs to Codex. See
`docs/2026-09-23-codex-permission-hold-verification.md` when that record is
available.

## The narrow project allow rows

The shared project pack pre-approves only `.venv/bin/pytest`, `swift build`,
`swift test`, `npm run build`, `ruff check`, and the board MCP servers
`mcp__dark-army` and `mcp__bob`. This checkout adds its `cd … &&` forms and
the inventory check. None of these rows permits editing, committing,
pushing, deletion or a default mode change. Claude Code and Grok read the
project's `.claude/settings.json` rows; Codex keeps its own approval policy.

The same pack also owns `deny` rows that keep Claude Code's file reader off
Dark Army's key files — the enrolment key, the session-token file, the phone,
relay and bot keys, the offsite copy's connection string, the model router's
key and the analytics key. Its `cat` rows cover fewer: the relay, device and
bot key files under `~/.dark-army` and the `.dark-army/key` enrolment key.
This checkout carries the same rows (`docs/agent-pack.md`). They are a second
layer, not the fix: the file key is the session token and opens no desk verb.

## Recording a live ask

The exact Grok dialog and Codex hook payload must be recorded from a live
default-mode dialog before treating fixture-based tests as evidence of key
delivery. `tools/permission_dialog_record.py --tool grok` records Grok's, in
an empty folder, with harmless commands it never allows to run; it starts short
sessions on the person's own account. The Codex hold test is
`tools/permission_hold_livefire.py --tool codex`. Recorded screens belong
under `host/tests/fixtures/permission_dialogs/`, the Codex record on the
verification page above. A synthetic test can check the parser's refusal
rules, but cannot prove that the installed CLI currently draws those labels.
