---
name: releasing
description: Cuts a new versioned release of the Dark Army macOS menu bar app on GitHub. Use when the user asks to release, cut a release, publish a release, ship a version, or bump the version. There is no release-building CI, so the .app is built locally with host/build.sh and uploaded to a GitHub release.
---

# Releasing Dark Army

The remote is **GitHub** (`origin` → `github.com/androszr/dark-army`), and
the default branch is **`main`**. GitLab is not used and its remote has been
removed. There is **no release-building CI**, so the release artifact is
**built locally** with `host/build.sh` and attached to a GitHub release.

**The manual steps are: merge to `main`, tag `vX.Y.Z`, build the app, upload it to
a GitHub release.**

> If release-building CI is added later, revise this skill to push the tag and let
> CI build and upload.

## How versioning works

**The git tag is the only source of truth, and the build now checks it.** There
is still no version string to hand-edit anywhere; `host/build.sh` asks
`build_check release` for the number *before* it does anything else, and:

- HEAD on a clean `vX.Y.Z` tag → the version is `vX.Y.Z`.
- Anything else → **the strict build REFUSES** and names which of the three it
  is: not a git checkout, HEAD is not on an exact `vX.Y.Z` tag, or the work tree
  has uncommitted changes (it lists the first few paths).
- One more refusal applies to *every* build, `--dev` included, because it is
  about internal consistency rather than about having a number: the phone
  project must declare a single `MARKETING_VERSION`.
- `--dev` downgrades the first three to a note and builds an **unnumbered**
  app. `--dev` is **never** a release.
- `--allow-untagged` does *only* that downgrade, leaving the panel gate
  strict. It exists for the in-app Rebuild verb, which runs on
  a checkout that is untagged and dirty every ordinary day. It is also never a
  release, but it is the safer of the two for everyday use.

So **"bump the version" = create the git tag**, and you must **tag before
building**.

**What the number lands in.** The descriptive string (`vX.Y.Z`, or
`<branch>+<N>@<sha>[-dirty]` under `--dev`) is baked into `_version_info.py`
and is what the app's own `⋯` menu shows. The operating system's fields —
`CFBundleVersion` and `CFBundleShortVersionString`, on the app **and** on the
nested `BobPanel.app` — take the plain `X.Y.Z` derived from it. Those fields are
dot-separated digits, so an unnumbered build says **`0.0.0`** rather than
borrowing a number it does not have. Both keys take the same string: there is no
App Store submission and no Sparkle feed behind this app, so a separate
monotonic build counter would be provenance we do not have.

**Residuals, written down rather than hidden.**

- The `Info.plist` welded into the panel executable's `__TEXT,__info_plist` by
  `panel/Package.swift` still says `1.0`/`1`. Rewriting that source file before
  `swift build` would dirty the very tree the gate just judged, and nothing in
  `panel/Sources` reads either key — so the divergence is invisible in-process
  and visible only to a tool that dumps the section. It is recorded as
  `panel_embedded` in `release-manifest.json`.
- Both copies of `BobPanel` still carry the SwiftPM `Bundle.module` fallback
  path into this checkout's `.build` directory. `build.sh` defeats it by copying
  the resource bundle next to the executable so the *first* candidate answers.
  The only real fix moves `.build`, which is hardcoded in four places; not
  attempted.

Tags are semver `vX.Y.Z`. Decide patch vs minor by what landed since the last tag —
bugfixes only → patch; new user-facing features → minor. Confirm with the user if
unsure:

```bash
git log "$(git describe --tags --abbrev=0)"..main --oneline
```

## Prerequisites

- `gh` (GitHub CLI) authenticated: `brew install gh && gh auth login`.
  Without it, use the **web UI** fallback in step 6.
- A clean working tree **and a `vX.Y.Z` tag on HEAD** — the build refuses without both.
- **A checkout outside your home folder**, e.g. `/Users/Shared/dark-army-release`,
  with its own `host/.venv`. The release build refuses a checkout under `$HOME`:
  the panel binary names every Swift source by absolute path, and py2app writes
  the venv's python into `Info.plist`, so a home checkout puts your home folder
  in the zip. It also scans the finished bundle for it before signing.
- A **Swift toolchain** (Xcode), because `build.sh` builds the native panel.
  You do not have to eyeball the output: the build **refuses** a missing or
  stale panel. `--dev` reinstates the old warn-and-continue fallbacks and
  is **never** used for a release.

- **Apple's signature** (*Notarised releases*, below): the certificate and the
  stored sign-in, once per Mac.

## Notarised releases

A release is signed with Apple's **Developer ID**, checked by Apple
(notarised) and stapled, so a downloaded app opens with one press of **Open**.
`./build.sh --notarize` does all of it (`host/notarize.sh`). Nothing else
takes that path: `--install` and every development build keep the local
identity they had, so your own Mac's permissions stay as they are.
`./build.sh --notarize --check-only` rehearses the gates, the certificate and
the sign-in without building or sending the app.

### Once, by the person (never by an agent)

1. **The certificate.** Xcode → **Settings** → **Accounts** → your team →
   **Manage Certificates…** → **+** → **Developer ID Application**. Exactly one
   valid one may be on the Mac. Apple's paid developer account is needed, and
   only the Account Holder may create it.
2. **The sign-in Apple checks with.** In your own Terminal, one of:
   - an **app-specific password**: make one at
     [account.apple.com](https://account.apple.com) → *Sign-In and Security* →
     *App-Specific Passwords*, then run
     `xcrun notarytool store-credentials dark-army-notary` and answer its
     questions (Apple ID, team ID, that password);
   - or an **App Store Connect API key** (Users and Access → Integrations):
     `xcrun notarytool store-credentials dark-army-notary --key <the .p8 file> --key-id <id> --issuer <id>`.

The secret goes into your keychain and nowhere else. The build names the
profile only (`dark-army-notary`; `DARK_ARMY_NOTARY_PROFILE` names another).
An agent never asks for, reads or prints any of it.

### What the app asks for

The hardened runtime, with `host/entitlements.plist` on the app, its Python and
the window; libraries carry none.

| Entitlement | Why |
|---|---|
| `com.apple.security.automation.apple-events` | Terminal windows are opened, raised and closed through `osascript` (`terminal_app.py`), and agents in hosted terminals may script other apps. |
| `com.apple.security.device.audio-input` | Hold to talk records from the microphone. |

Left out on purpose: no JIT, no unsigned executable memory and no DYLD
variables (PyObjC and `ctypes` callbacks ran without them), and library
validation stays on, because every file in the bundle is signed by the same
team. Speech recognition and the local network need only their `Info.plist`
words (`host/setup.py`). A tool an agent runs in a hosted terminal that wants
the camera, contacts, calendar, photos or location would be refused: add that
entitlement and its usage words only when somebody needs it.

### The first notarised release

The signature changes, so for somebody updating from the zip of 0.13.0 or
earlier macOS may ask once again for what they had allowed (Terminal control,
microphone, folders, App Management). Cards, history and settings are
untouched. Say so in that release's Highlights.

The README describes the zip people can download **now**. After step 7 has
shown the notarised zip on the release, and not before, change it in one pull
request:

- *Quick start*, step 1: replace everything from *The first open needs your
  permission* to the end of the step with *Open **Dark Army** in Applications;
  macOS says it was downloaded from the internet, press **Open**.*
- *Updating*, the downloaded app: replace *Then allow it again, as on the first
  open.* with *Coming from 0.13.0 or earlier, macOS asks once more for what you
  had allowed.*
- `host/tests/test_fresh_clone_docs.py`,
  `test_readme_downloads_first_and_builds_second`: replace the *Move to Trash*
  line with one that asks for *press **Open***.

## Release workflow

1. Merge the feature branch to main
2. Sync local main
3. Confirm the version number (patch vs minor)
4. Verify the tree is clean
5. Tag vX.Y.Z on main HEAD and push the tag
6. Build the .app locally, zip it, write the release notes, create the GitHub release with the asset
7. Verify the release + asset

**1–2. Merge and sync** (via a pull request, or fast-forward if you own the branch):
```bash
# after the PR is merged on GitHub:
git checkout main && git pull --ff-only
```

**3. Confirm the version number.** Patch or minor, by the rule under *How versioning works* above; ask the person if unsure.

**4. Clean-tree check.** `_version_info.py`, `host/dist/`, `host/build/` and
`panel/.build/` are gitignored, so they don't dirty the tree:
```bash
git status --porcelain   # must print nothing
```

**Then the security scan, before anything is tagged** (`docs/security-scan.md`).
It must exit 0; `build.sh` scans the tag again in step 6, but by then the tag is
public:
```bash
host/.venv/bin/python tools/semgrep_gate.py scan   # first line: clean
```

**Then GitHub's checks, before the tag.** Read the status lines for the commit
to be tagged (read-only):
```bash
python3 tools/ci_rerun_dropped.py --status --commit "$(git rev-parse HEAD)"
```
All `PASSED` goes on, and `NOT RUN` is fine for TestFlight. On `WAITING FOR A
GITHUB MACHINE` (or `RUNNING`) report it, do not tag, do not re-run, and look
again later. `FAILED` or `GAVE UP` stops with that line. Exit 1 means GitHub
did not answer: stop and say so.

**And every test, before the tag** (`docs/maintenance-runs.md`, *The full
test run*). From the main checkout, on the commit to be tagged:
```bash
python3 tools/full_run.py green --commit "$(git rev-parse HEAD)"
```
Only exit 0 goes on. Each `no full green run for <suite>` line is a suite that
neither GitHub passed on this commit nor a full run here passed since its last
change. Run the printed `full_run.py run --why release --suites …` line (the
iPhone's takes about 17 minutes), then ask again. A red run stops the release:
say which tests failed. Never tag past a non-zero answer.

**5. Tag and push** — tag on `main` HEAD, then push it:
```bash
git tag -a vX.Y.Z -m "Dark Army vX.Y.Z — <one-line summary>"
git push origin vX.Y.Z
```

**6. Build locally and publish the release.** Tagging first means `build.sh`
bakes the clean `vX.Y.Z` version. Build in the neutral checkout, never in the
one under your home folder (the build refuses that):
```bash
# once: git clone <this repo> /Users/Shared/dark-army-release
#       cd /Users/Shared/dark-army-release/host && python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
cd /Users/Shared/dark-army-release && git fetch --tags && git checkout vX.Y.Z
cd host && ./build.sh --notarize   # strict build, signed, notarised, stapled
                                # -> dist/dark-army-macos-arm64.zip
                                # it prints "==> Version: vX.Y.Z (bundle X.Y.Z)" first
cd ..
```

**The release notes are written now, from the commits.** There is no running
list of changes to copy from: the notes are every commit since the previous
release tag, which in this repository are already whole sentences a person can
read. From the repository root:

```bash
# release-notes
tag=vX.Y.Z
prev=$(git describe --tags --abbrev=0 "$tag^" 2>/dev/null || true)
mkdir -p host/dist
{
  echo "## Highlights"; echo
  echo "<replace: three to six sentences a person cares about, picked from the list below>"; echo
  cat <<'INSTALL'
## Install

- A Mac with Apple silicon and macOS 26 or newer (used on macOS 27).
- Claude Code installed and signed in: https://code.claude.com/docs/en/setup
- Apple's command line tools: `xcode-select --install`.
- Download `dark-army-macos-arm64.zip` below, unzip it and drag **Dark Army** into Applications.
- First open: open it from Applications and press **Open**.

INSTALL
  echo "## Every change"; echo
  git log --no-merges --format='- %s' ${prev:+"$prev"..}"$tag"
  if [ -n "$prev" ]; then echo; echo "Compare: https://github.com/androszr/dark-army/compare/$prev...$tag"; fi
} > host/dist/release-notes.md
```

The *Install* block is fixed: change it only when what a person needs has
changed, together with the README's *Quick start*.

Then open `host/dist/release-notes.md` and replace the Highlights placeholder
by hand with the changes a person will notice, picked from the list under it.
The first release has no earlier tag, so its list is the whole history and it
carries no compare link; its Highlights say what Dark Army is and does rather
than what changed. Show the finished file to the person before publishing. It
is written **after** the build because `build.sh` empties `host/dist/` when it
starts, and it lives in `host/dist/` because that folder is git-ignored, so the
tagged tree stays clean.

```bash
gh release create vX.Y.Z host/dist/dark-army-macos-arm64.zip \
  --repo androszr/dark-army \
  --title "vX.Y.Z — <theme>" \
  --notes-file host/dist/release-notes.md
```

The finished bundle carries `Contents/Resources/release-manifest.json` — the
record of what shipped with what: the app's number and commit, the panel's and
the phone's declarations (`panel` is blank when no nested
`BobPanel.app` was produced, which only a `--dev` build does). Numbers only; it contains no
filesystem path, no hostname and no timestamp, because it ships in the zip.

The bundle you zip up carries **no `repo-root` stamp**: `build.sh` writes that
only under `--install`, so its `⋯` menu shows no Rebuild row (the build line
reads *release (no source)*). The stamp was never the only path in it: the
panel binary, `Info.plist` and py2app's `site.pyc` carry the checkout's
absolute path, which is why the release is built outside your home folder and
why the strict build scans the finished bundle (`build_check home`) and refuses
before signing if your home folder appears anywhere, inside `python312.zip`
included. Your own machine still gets the stamp, from `./build.sh --install`.

If the build refuses, its REFUSED line has a row in *When a step fails* below.

**Two manifests ship in `Contents/Resources`, and their rules differ on
purpose.** `release-manifest.json` is numbers only — no timestamps, no paths,
no hostname — because it is the record of *what shipped*. `build-manifest.json`
is the build's own provenance note and does carry `built_at` and the tool
versions. Neither carries a filesystem path. One is not a leak of the other.

**Web UI fallback (no `gh`):** GitHub → **Releases → Draft a new release** →
choose the existing `vX.Y.Z` tag → attach `dark-army-macos-arm64.zip` →
add the title, and paste `host/dist/release-notes.md` as the description →
**Publish release**.

**7. Verify:**
```bash
gh release view vX.Y.Z --repo androszr/dark-army   # expect the .zip asset listed
```

## When a step fails

A `REFUSED` line names the component and stops before anything is packaged,
which is the point — nothing stale ships.

| Step | What you see | What to do |
|---|---|---|
| 1–2 | `git pull --ff-only` stops because local `main` has diverged | Stop. Show the person `git log --oneline origin/main..main`. Those commits reach GitHub through a pull request first. Never reset `main` to get past it. |
| 4 | `git status --porcelain` prints lines | Commit what belongs in the release through a pull request (steps 1–2), or set it aside with `git stash -u`, then check again. Build output (`host/dist/`, `host/build/`, `panel/.build`) never shows here, so a line that does is real work. |
| 4 | The security scan prints `findings` (exit 4) | Fix it through a pull request (steps 1–2), or, where it is meant, add an entry with a reason to `tools/semgrep/accepted.json` the same way. Then scan again. |
| 4 | The security scan says not scanned (exit 3) | `not_installed` or `wrong_version`: `host/.venv/bin/python tools/semgrep_gate.py install`. Otherwise read its details and say what failed. Never pass a flag to release unscanned. |
| 4 | `full_run.py green` prints `no full green run` | Wait for GitHub's run on this commit, or run the line it prints and ask again. A red run is fixed through a pull request (steps 1–2). |
| 5 | `git tag` says the tag already exists | The number is taken. Pick the next one (step 3). Never move or delete a tag that was pushed. |
| 5 | `git push origin vX.Y.Z` is rejected | `git remote -v` must show `github.com/androszr/dark-army` as `origin`, and your Git credentials must be able to push there. Step 6 fetches the tag from GitHub, so nothing can be built until the push succeeds. |
| 6 | *notarisation: there is no valid "Developer ID Application" certificate*, or more than one | *Notarised releases*, step 1; `security find-identity -v -p codesigning` lists what is there. |
| 6 | *notarisation: Apple does not accept the stored sign-in* | The person runs `store-credentials` again in their own Terminal (*Notarised releases*, step 2). |
| 6 | *Apple did not accept the app* | Read Apple's log above the line: it names each file and why. Fix it through a pull request and release under the next number. |
| 6 | *panel build failed* or *no Swift toolchain* | Install or select Xcode (`xcode-select -p`) and rerun the build. |
| 6 | *panel is stale*: `swift build` left an older binary than its sources | `rm -rf panel/.build` and rerun the build. |
| 6 | *version*: HEAD is not on an exact tag, or the work tree has uncommitted changes | Tag it, or commit what is outstanding — see step 4. This is the one refusal `--check-only` will show you on any ordinary working day, which is the point: `./build.sh --check-only` is the pre-release rehearsal. To build a development copy without reaching for `--dev`, pass `--allow-untagged`: it gets past this refusal and nothing else. |
| 6 | The checkout is inside your home folder | Build from `/Users/Shared/dark-army-release` with its own `host/.venv`, using the two `# once:` lines at the top of step 6's block. |
| 6 | The bundle carries your home folder in N file(s), from the scan after packaging | The listed files name the folder the build ran from. Build again from the neutral checkout and its own venv, as the refusal says. |
| 6 | The phone project declares more than one MARKETING_VERSION | Make the values in `ios/BobPhone.xcodeproj/project.pbxproj` agree in a commit through a pull request. The tag is already pushed, so the release goes out under the next number: steps 1–5 again. |
| 6 | `host/dist/release-notes.md` is missing when publishing | `build.sh` empties `host/dist/` when it starts, so the notes were written before the build. Run the `# release-notes` block from the release checkout's root after the build has finished. |
| 6 | `gh release create` reports `gh` is missing or not logged in | `brew install gh && gh auth login` (see Prerequisites), or publish through the web UI fallback. |
| 6 | `gh release create` reports a release for the tag already exists | Do not create a second one. `gh release view vX.Y.Z --repo androszr/dark-army` shows it. Attach a missing zip with `gh release upload vX.Y.Z host/dist/dark-army-macos-arm64.zip --repo androszr/dark-army`. |
| 7 | `gh release view` lists no `.zip` asset | Run the `gh release upload` command in the row above, then check step 7 again. |

Never pass `--dev` to get past a refusal in a release; that is exactly the
silent-stale-ship this gate exists to prevent. `./build.sh --check-only` runs
the gates and stops before the slow steps if you just want to see them pass.

## Optional: update your own machine

To run the released build locally (not part of publishing):
```bash
cd host && ./build.sh --install   # rebuilds at the tag, bakes the clean version, copies to /Applications
```
Then quit and relaunch the app so it picks up the new bundle.
