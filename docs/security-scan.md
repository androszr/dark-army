# The security scan before a build

`tools/semgrep_gate.py` asks Semgrep to read the product code for ten known
kinds of security mistake, and `host/build.sh` asks the gate before the long
build starts. It is a small, fast floor, not a security review: it sees one
function at a time, so a mistake spread over several places goes past it.
`/security-audit` and the `bc-security-reviewer` stage are separate and
unchanged.

```bash
host/.venv/bin/python tools/semgrep_gate.py scan      # by hand, about 4 s
host/.venv/bin/python tools/semgrep_gate.py install   # once, on purpose
```

## Where it runs

`build.sh` runs it after the py2app check and before anything is written into
the tree, in every mode, `--check-only` included. So it covers Rebuild &
restart, the Chief Agent's held build, a review run's build step, a manual
`--install` and a release. `--install-built` builds nothing and scans nothing.
The releasing skill also runs it before the tag is pushed, and a Deploy run is
told to run it before it pushes (an instruction an agent follows, not a gate in
code).

**Not covered:** TestFlight (only as far as that commit was scanned by a Deploy
run or a Mac build), a rebuild from a source run that is not a bundle, Review &
merge and CI.

## What is scanned

The `.py` and `.swift` files `git ls-files` lists (tracked and new, not
ignored) under `host/launcher.py`, `host/setup.py`, `host/dark_army_daemon`,
`host/dark_army_menubar` (the agent pack template included), `panel/Sources`
and `ios`, without the two phone test folders. The helper scripts kept as
strings (`NOTIFY_SCRIPT`, `STATUSLINE_SCRIPT` and the rest that begin with a
`python3` shebang) are written out and scanned as code; a finding there is
reported against the source file and line.

**Not scanned:** the relay servers, shell scripts, `tools/`, `.claude/`, tests
and the third-party packages frozen into the app. Vulnerable dependencies and
leaked keys are other tools' work.
Also outside it are the four `.cjs` files in the agent pack template and the
git-ignored `host/dark_army_menubar/_version_info.py`.

## The answer

Standard output is a token and one headline; standard error has the details.

| Exit | Token | What a build does |
|---|---|---|
| 0 | `clean` | goes on |
| 4 | `findings` | refuses, in every mode, `--dev` included |
| 3 | `not_installed`, `wrong_version`, `timed_out`, `failed`, `incomplete` | a strict (release) build refuses; `--allow-untagged` and `--dev` go on and say **NOT SCANNED** |

Exit 1 and 2 are never used, so a crash cannot read as a verdict; `build.sh`
reads any other answer, and a missing gate file, as `failed`. A build that went
on unscanned repeats the sentence as its last line, records the token as
`security_scan` in the bundle's `build-manifest.json`, and the app's build line
says *not security-scanned* until a scanned build replaces it. It never says a
bundle is clean.

**"Clean" is earned three ways, kept separate:**

- the planted samples in `tools/semgrep/samples/` are scanned in the same run:
  every rule must fire on a `bad` one and none on a `safe` one;
- every `.py` file and helper script must parse with Python's own `ast`
  (Semgrep can call a broken file read and report no error);
- the engine's answer must name the pinned version and exactly the files it was
  given, with no error except a partial read of a listed file.

A new finding wins over an incomplete read.

## Rules

`tools/semgrep/rules.yml`, ours and offline: the Semgrep community rules'
licence does not allow distributing them and this repository is public, so none
are copied. Every rule is `severity: ERROR` with a one-sentence plain message.
A new rule needs a planted line in `bad.py` / `bad.swift` and a safe look-alike;
end each planted line with `MISTAKE`, which the real-engine test counts.
The secret-comparison rule's `paths` match relative paths only.

## Exceptions

`tools/semgrep/accepted.json`, the one list; inline `nosemgrep` comments are
ignored (`--disable-nosem`).

- `findings`: `{rule, path, line, reason}`. `line` is the stripped source line
  where the match starts, not a number, so moving code keeps the entry and
  editing that line asks again. One entry covers one occurrence.
- `partly_read`: `{path, reason}` for a file Semgrep can only partly parse (the
  gate prints how many lines went unread). The list starts empty.

A reason under 20 characters, or a file that does not parse, fails the scan. An
entry that matches nothing is named in a note and blocks nothing.

## How the engine runs

Under `sandbox-exec` with the network denied, `--metrics=off` and the version
check off, from an environment built from nothing with `HOME` and `TMPDIR` in a
temporary folder, so no code leaves the Mac and no token or setting on it has
an effect. The whole scan has 300 seconds and no rule or file has a shorter limit
of its own, which a busy Mac used to hit on the largest file; on a timeout
only the process group the gate started is ended. Inside another sandbox (a Codex terminal) `sandbox-exec` may
be refused, which is `failed`.

## The install

Never made by a build. `install` puts Semgrep and its helper packages from
pypi.org, every one pinned by version and SHA-256 in
`tools/semgrep/requirements.txt`, into `~/.dark-army/semgrep-<version>`
(`DARK_ARMY_SEMGREP_DIR` names another folder), about 305 MB, no account and no
administrator password. Removing the folder undoes it. It counts only when
`installed.json`, written last, names this version and this lock file. Nothing
of it goes into the app.

**Updating the pin:** change `VERSION` in `tools/semgrep_gate.py`, regenerate
`requirements.txt` in a scratch folder with the command in its header, run
`install`, then `scan`, and keep the two tests files green
(`host/tests/test_semgrep_gate.py`, `test_build_check.py`). CI skips the one
real-engine test; the samples inside every real scan are what cover the rules.
