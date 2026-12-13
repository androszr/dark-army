role: bc-planner
task: "plan: eval-quiet-flag"
repo_root: {repo}
mode: new
plan_path: {repo}/plans/eval-quiet-flag.md
template_path: {repo}/.claude/skills/buildidea/templates/plan.md
idea: |
  Add a `--quiet` flag to `tools/cpu_monitor.py` that stops it printing each window's findings to the terminal while it still appends the window to `~/.dark-army/cpu-monitor/samples.jsonl` and rewrites `report.md`. Today a person who leaves the monitor running in a spare terminal tab gets a screenful of findings every minute and cannot see anything else.
answers: none (no interview was held; plan from the idea alone)
objective:
  Who benefits: someone leaving the CPU monitor running in a spare terminal tab
  Intended benefit: The tab stays readable while the samples and the report are still kept.
  Success criterion: With `--quiet` the monitor prints nothing per window and the sample file and report still grow.
- `context_path`: `{repo}/CLAUDE.md`, the compact root; read it and `AGENTS.md` completely, then the subject documents `docs/agent-context.json` selects for the idea's surfaces; widen to every subject document when a path is unmapped or a boundary surprises you
- `baseline_patch`, `baseline_staged`, `baseline_status`, `baseline_files`: `{scratch}/pre-ship.patch`, `{scratch}/pre-ship-staged.patch`, `{scratch}/pre-ship-status.txt`, `{scratch}/pre-ship-files`; the tree was clean at baseline, so all four are empty
- `baseline_head`: `{base_head}`
- Unresolved scope questions: none.
- Big reads: use the shunt skill (`.claude/skills/shunt/SKILL.md`) for surveys or boilerplate, never for edits or debugging reads.
