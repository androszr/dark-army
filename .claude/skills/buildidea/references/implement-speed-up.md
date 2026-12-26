# ship — implement mode, on demand: a sped-up card

Read completely when `references/implement.md` sends a run here; the rules around it are there.

### Splitting a sped-up card

Only under `Speed-up: on` (`docs/speed-up.md`), when the plan's `## Files to
change` splits its `## Steps` into groups with **disjoint** files. The split
is this session's (a sub-agent cannot spawn sub-agents).

1. Name up to `3` parts: step numbers and files.
2. Spawn that many `bc-implementer` agents **in one message**, each with
   `isolation: "worktree"`, the packet plus `parts:` and `base_commit:` (this
   folder's `git rev-parse HEAD`), each told that its copy may start far behind
   and that its **first** act is `git merge --ff-only <base_commit>`, checked
   with `git rev-parse HEAD`; a part that cannot reach it stops and says so
   before editing. Each builds
   only the steps its `parts:` names; they run no gate,
   verifier or reviewer and report the files they touched.
3. Bring the parts back **one at a time** (`git -C <agent worktree> diff
   <base> | git apply --3way`); a part that does not apply cleanly is re-done
   serially by one `bc-implementer`. Remove each agent worktree after.
4. The gates and Phase 6f onward then run exactly as today, once, serially.
   The Workflow tool is not used.
