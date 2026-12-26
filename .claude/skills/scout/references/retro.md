# The weekly retrospective

Entered when the scout card's brief names this file. The card is started by a
person; nothing here starts a card.

1. Work in `scout/<YYYY-MM-DD>-weekly-retrospective/` at the project root.
   Run `python3 tools/retro.py --out scout/<YYYY-MM-DD>-weekly-retrospective/figures.json --markdown scout/<YYYY-MM-DD>-weekly-retrospective/figures.md`.
   It reads a window of `~/.dark-army/ship-runs.jsonl`, the daemon's own
   `/api/outcomes` cost and rework figures, the frozen run-health readings
   and the last day of the event log,
   and compares them with the previous retrospective's `figures.json`. A
   figure it could not read says `unavailable` with a reason: report it so,
   never as zero. The API-error figure is the last day, machine-wide.
2. Write `report.md` beside it in the scout shape (`scout.md` Phase S2). The
   Verdict is the top ranked trend in one line, or that nothing worsened; the
   figures table from `figures.md` goes under `## Evidence`. Until both sides
   of `python3 tools/suite_cost.py report` hold 20 cards, add its table there
   too. Check it with `scout_check.py` until it prints `ok`.
3. File cards for the top three ranked trends, at most three. For each, run
   `python3 .claude/skills/buildidea/loop.py dedup --title "<imperative fix title>"`.
   On `NEW`, call `dark_army_add_card` with that title, a one-line `summary`,
   `notes` beginning `From retrospective: <abs report path>, trend #<rank>`
   and `stages: ["bc-planner"]`. On `DUPLICATE` or `UNKNOWN`, name the trend in
   the report instead and file nothing. A filed trend is not also a
   `Follow-up:` line, so Promote cannot duplicate it.
4. Last, run `loop.py dedup --columns prep,backlog --title "Scout: Weekly retrospective"`
   (the running card and finished ones must not match). On `NEW`,
   call `dark_army_add_card` with `kind: "scout"`, that title and the summary
   "Run the weekly retrospective per .claude/skills/scout/references/retro.md:
   read the crew's figures since the last retrospective, write the report,
   file Prep cards for the worst three trends and file next week's
   retrospective card."
5. Then follow `scout.md` Phase S3 and S4. Never start a card, and never file
   more than three trend cards plus the next retrospective.
