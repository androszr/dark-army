# 0005. GitHub is the only host

- **Status:** standing
- **Decided:** 2026-08-15
- **Source:** a private note on GitLab being dropped, 2026-08-15; `git remote -v`

## Decision

GitHub is the only remote host. The checkout has two remotes, `origin` and
`private`, and both are on github.com; the rule is about the host, not the
number of remotes. Nothing in the tools, the CI or the docs assumes another
host.

## Why

GitLab was dropped on 2026-08-15. Pull requests, the CI workflow and the
release flow are written against one host, and a second would need a second
copy of each.

## Alternatives rejected

- Mirroring to GitLab: a second CI file and a second review surface for no
  reader.
- Self-hosting: a server to keep alive for a one-person project.

## Revisit if

The repository must move off GitHub, or a collaborator who cannot use it
needs a second home for the same code.
