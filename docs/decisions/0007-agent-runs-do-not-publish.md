# 0007. Agent runs do not publish

- **Status:** standing
- **Decided:** 2026-08-01
- **Source:** `CLAUDE.md` *Universal invariants*; `docs/card-worktrees.md`; `.claude/skills/releasing/SKILL.md`

## Decision

An agent run never commits, pushes, tags, installs or releases unless the
person asked for exactly that. The one exception: a card run whose card
closes to Done commits its work once, on its own card branch (by path on
`main`), and still never pushes, merges, tags, installs or releases. Releases
go through `.claude/skills/releasing/SKILL.md`.

Dark Army itself commits two things to local main: a fast track
(`docs/fast-track.md`) and a Delivery Agent's fix (`docs/delivery-lead.md`,
agreed by the person on 26 Dec 2026), each behind its own switch, after its
checks and a second reader. Neither agent commits, and nothing is pushed.

## Why

A commit, a push or a release changes what other people and machines see, and
cannot be taken back quietly. Keeping publication to the person's own press
keeps a mistaken run local to one worktree.

## Alternatives rejected

- Agents commit freely and the person reviews later: history fills with work
  nobody accepted.
- No commit even on Done: the card's work would sit uncommitted in a folder
  that is then cleaned up.

## Revisit if

Review and merge gain a gate that makes a push safe without the person
(for example a scoped, audited merge tool), or the card-run commit exception
proves to lose work.
