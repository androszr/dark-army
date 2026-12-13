role: bc-implementer
task: "implement: eval-byte-table"
repo_root: {repo}
SCRATCH: {scratch}
plan_path: {plan_path}
plan_sha256: {plan_sha}
- `context_path`: `{repo}/CLAUDE.md`, the compact root; read it and `AGENTS.md` completely, then the subject documents `docs/agent-context.json` selects for the plan's surfaces and the delta's paths; widen to every subject document when a path is unmapped or a boundary surprises you
- `baseline_patch`, `baseline_staged`, `baseline_status`, `baseline_files`: `{scratch}/pre-ship.patch`, `{scratch}/pre-ship-staged.patch`, `{scratch}/pre-ship-status.txt`, `{scratch}/pre-ship-files`; the tree was clean at baseline, so all four are empty
- `baseline_head`: `{base_head}`
- Unresolved scope questions: none.
- Big reads: use the shunt skill (`.claude/skills/shunt/SKILL.md`) for surveys or boilerplate, never for edits or debugging reads.
- `ledger`: `{scratch}/ship-attempts.json`
- `dispatch`: 1
