# ship — implement mode, on demand: the check file

Read completely when `references/implement.md` sends a run here; the rules around it are there.

**What you ran is evidence; a leftover check is a file.** What you drove
yourself is written, before any board call, as
`manual-check/<YYYY-MM-DD>-<slug>/evidence.md` at the project root with its
screenshots and logs beside it (`manual_check.py --evidence-template` prints the
shape), and `python3 .claude/skills/buildidea/manual_check.py --evidence <file>`
must print `ok`; pass its absolute path to `dark_army_close_card` as `evidence`.
`Result: failed` never closes a card, and you never write Passed into a person's
check. Every MANUAL item no tool could make is written as `check.md` in the same
folder (`manual_check.py --template` prints the shape), git-ignored, its first
line under `## Why not automated` beginning `feel:`, `device:`, `judgement:`,
`outside:` or `no-driver:` (what was tried); `manual_check.py <file>` and
`--reason <file>` must both print `ok`. The run's checks share one file unless
they are genuinely separate. Then, in this order:
`dark_army_needs_manual_check` with the same numbered steps and the `Why not
automated:` line as `steps` and the file's absolute path as `path`; **then**
`dark_army_close_card`. The card goes to Done wearing a manual-check badge; the
check waits in the Checks section of both apps, open, until a person records
**Passed** or **Failed**, which Dark Army writes into the file's `Status`,
`Outcome` and `Checked at` lines — Dark Army's to rewrite, never the agent's. The
`**Card:**` line reads `Moved to Done: <note> — check: <absolute path>`.

A MANUAL item that is only a sentence in the terminal does not qualify: what
nobody has verified must be somewhere a person will find it, which is the file,
the badge and the Checks section — not the last message of a terminal.
