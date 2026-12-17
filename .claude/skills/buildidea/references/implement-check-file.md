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
they are genuinely separate. Dark Army takes no manual checks, so nothing is
flagged: the file's absolute path and its numbered steps with the `Why not
automated:` line go under **Unchecked:** in `## Work done`; then
`dark_army_close_card`. The
`**Card:**` line reads `Moved to Done: <note> — check: <absolute path>`.

A MANUAL item that is only a sentence in the terminal does not qualify: what
nobody has verified must be somewhere a person will find it, which is the file
and the report's **Unchecked:** steps — not the last message of a terminal.
