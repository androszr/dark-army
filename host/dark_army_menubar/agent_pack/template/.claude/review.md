# Review profile — {{PROJECT}}

Read by the `/review` skill. Names this project's reviewer and what "risky"
means here, so a review is about *this* codebase rather than generic.

```yaml
reviewer_agent: {{REVIEWER_AGENT}}
gitnexus_repo: {{GITNEXUS_REPO}}
```{{ALSO_REVIEWERS}}

**`gitnexus_repo` is the name GitNexus indexed this project under** — the git
remote's name, which is often not the folder name. A GitNexus call made
against the wrong name finds nothing and looks exactly like a clean review.
`npx gitnexus analyze` prints the name it used; `list_repos` confirms it.

## Risk domains

These are the project's own conventions (`docs/context.md`). A change that
weakens one is a finding even when the tests pass.

{{RISK_DOMAINS}}

## Notes for the reviewer

- **An ask row that also stops reading.** When `.claude/settings.json` changed,
  run `git show <the commit compared with>:.claude/settings.json | python3
  .claude/skills/buildidea/ask_rows.py check --before -`. Its BLOCK is a BLOCK, and a rule about a device, a secret,
  deleting, publishing or spending is never narrowed on this check alone.
- `never_ship_without`: a test that fails before the fix, for anything in the
  hermetic half; a stated manual check, written as steps, for the rest.
- The house style is **fail closed**: ambiguity refuses rather than guesses. A
  change that makes an ambiguous case resolve to "first match" is a finding.
