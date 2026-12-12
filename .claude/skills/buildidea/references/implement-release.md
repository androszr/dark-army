# ship — implement mode, on demand: install and release

Read completely when `references/implement.md` sends a run here; the rules around it are there.

## Phase 8: install and release (only when the user explicitly asks)

There is **no CI runner for macOS**; everything is built locally.

- **Try it live** — `cd host && ./build.sh --install` builds the panel, freezes
  the bundle with py2app, and installs to `/Applications`. Without `--install`
  the build lands in `host/dist` and the running app is untouched.
- Hooks are read at Claude Code **session start**. After changing the hook
  handler, existing sessions keep the old one — say so rather than debugging a
  change that is not loaded.
- **Cutting a version is a different skill.** Tagging and the GitHub release go
  through `.claude/skills/releasing/SKILL.md`. Do not improvise a release here.

Prefer several small conventional commits with real reasoning in the message over
one blob — the history is bisectable and the *why* is what a future reader needs.
