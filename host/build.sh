#!/bin/bash
# Build the Dark Army menu bar .app bundle, with the native panel bundled.
# Usage: cd host && ./build.sh [--install] [--dev] [--check-only]
#                              [--allow-untagged] [--hold-install] [--notarize]
#        cd host && ./build.sh --install-built <commit>
#
# Strict by default: the build REFUSES to produce an app unless the panel and
# panel was built successfully in this run and is at least as new as its
# sources, and unless this is a clean checkout on an exact vX.Y.Z tag
# (dark_army_menubar/build_check.py decides both).
#   --install     copy the result to /Applications afterwards
#   --dev         bring back the old warn-and-continue fallbacks (no Swift
#                 toolchain, a stale panel), and
#                 build an unnumbered app. Never for a release.
#   --check-only  run the gates, then stop before py2app
#   --allow-untagged
#                 build an unnumbered app from an untagged or dirty tree, and
#                 nothing else: the panel gate stays strict. This
#                 is what the in-app Rebuild verb passes, because a checkout
#                 mid-development is untagged every ordinary day and --dev
#                 would silently reinstate the fallbacks that let a stale panel
#                 ship.
#   --hold-install
#                 with --install: build as for an install but leave
#                 /Applications alone, for a later --install-built.
#   --install-built <commit>
#                 build nothing: copy dist/ to /Applications, only when its
#                 seal verifies and its release manifest names <commit>.
#                 The two halves of the Chief Agent's Rebuild & restart.
#   --notarize    a release only (a clean tag, no other flag but
#                 --check-only): sign with the Developer ID certificate under
#                 the hardened runtime, have Apple notarise, staple, and write
#                 dist/dark-army-macos-arm64.zip (notarize.sh,
#                 the releasing skill). No other build takes this path.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# The bundle's name: `dist/$APP_NAME.app` and `/Applications/$APP_NAME.app`.
# `setup.py`'s `name=` and `CFBundleName` say the same; the bundle identifier
# (`com.bob-companion.menubar`) does not change with it.
APP_NAME="Dark Army"
APP="dist/$APP_NAME.app"
PANEL_DIR="$SCRIPT_DIR/../panel"
PANEL_BINARY="$PANEL_DIR/.build/release/BobPanel"
BUILD_CHECK=(-m dark_army_menubar.build_check)

INSTALL=0
DEV=0
CHECK_ONLY=0
ALLOW_UNTAGGED=0
HOLD_INSTALL=0
INSTALL_BUILT=""
NOTARIZE=0
usage() {
    echo "usage: ./build.sh [--install] [--dev] [--check-only] [--allow-untagged] [--hold-install] [--notarize]" >&2
    echo "       ./build.sh --install-built <commit>" >&2
    exit 2
}
while [ $# -gt 0 ]; do
    case "$1" in
        --install) INSTALL=1 ;;
        --dev) DEV=1 ;;
        --check-only) CHECK_ONLY=1 ;;
        --allow-untagged) ALLOW_UNTAGGED=1 ;;
        --hold-install) HOLD_INSTALL=1 ;;
        --notarize) NOTARIZE=1 ;;
        --install-built)
            [ $# -ge 2 ] && [ -n "$2" ] || usage
            INSTALL_BUILT="$2"
            shift ;;
        *) usage ;;
    esac
    shift
done

LSREGISTER="/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"

# A refusal names what is stale and how to build anyway; the footer is the
# one place the escape hatch is spelled out, and it says what it is for.
# There are two escapes and they are not interchangeable: --allow-untagged
# answers the version refusal alone and keeps every staleness gate strict,
# while --dev reinstates the warn-and-continue fallbacks and is never for a
# release. The version refusal is the one a developer meets on an ordinary
# day, so it must not be footed with the more dangerous of the two.
# DIE_HINT=none prints no footer at all, for a refusal no flag can answer.
die() {
    echo "==> REFUSED: $*" >&2
    if [ "${DIE_HINT:-}" != "none" ]; then
        echo "    (pass ${DIE_HINT:---dev} to build anyway — never for a release)" >&2
    fi
    exit 1
}

if [ "$NOTARIZE" = 1 ] \
        && [ "$INSTALL$DEV$ALLOW_UNTAGGED$HOLD_INSTALL${INSTALL_BUILT:+1}" != 0000 ]; then
    DIE_HINT="none" die "--notarize is for a release only: a clean tag, and no other flag but --check-only"
fi

# Copy the built app to /Applications.
install_app() {
    echo "==> Installing to /Applications..."
    # Synced in place, not deleted and copied: the two .app folders keep
    # their identity, so a Dock icon pinned from any build stays the one icon
    # the next build lights up. rsync writes each file beside the old one and
    # renames it over, so a running copy keeps the bytes it mapped. A synced
    # copy that does not verify is replaced the old way.
    if [ -d "/Applications/$APP_NAME.app" ] \
            && rsync -a --delete "$APP/" "/Applications/$APP_NAME.app/" \
            && codesign --verify --strict "/Applications/$APP_NAME.app" 2>/dev/null; then
        :
    else
        rm -rf "/Applications/$APP_NAME.app"
        cp -R "$APP" "/Applications/$APP_NAME.app"
    fi
    if [ -x "$LSREGISTER" ]; then
        # Register the installed copy explicitly and unregister the build output
        # again — the copy above can put dist back in the database.
        "$LSREGISTER" -f "/Applications/$APP_NAME.app" >/dev/null 2>&1 || true
        "$LSREGISTER" -u "$PWD/$APP" >/dev/null 2>&1 || true
    fi
    echo "==> Installed to /Applications/$APP_NAME.app"
    # The copy on disk changed; the process did not. A daemon started from
    # the previous bundle keeps running the previous code until it is
    # relaunched, and nothing else says so — the menu bar's Rebuild & Deploy
    # restarts itself, a manual --install does not. (Found the hard way: a
    # rung added to daemon.py sat installed for hours while the old process
    # kept raising the card it was written to withhold.)
    if pgrep -f "/Applications/$APP_NAME.app/Contents/MacOS/$APP_NAME" >/dev/null 2>&1; then
        echo "==> $APP_NAME is still running the previous build — restart it" >&2
        echo "    (menu bar → Restart) for the install to take effect" >&2
    fi
}

# Build nothing: put an earlier --hold-install build in place.
if [ -n "$INSTALL_BUILT" ]; then
    cd "$SCRIPT_DIR"
    [ -d "$APP" ] || DIE_HINT="none" die "install: there is no built app in dist"
    BUILT="$("$SCRIPT_DIR/.venv/bin/python" "${BUILD_CHECK[@]}" built-commit --app "$APP" 2>/dev/null || true)"
    case "$INSTALL_BUILT" in
        "${BUILT:-none}"*) ;;
        *) DIE_HINT="none" die "install: dist was built from ${BUILT:-an unknown commit}, not ${INSTALL_BUILT}" ;;
    esac
    codesign --verify --strict "$APP" \
        || DIE_HINT="none" die "install: the built app's signature does not verify"
    install_app
    exit 0
fi

# The Python every release has been built with, and the one CI runs.
MAKE_VENV="brew install python@3.12, then: cd host && rm -rf .venv && python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt"

# Fail fast with an actionable message rather than a bare "No such file".
if [ ! -x "$SCRIPT_DIR/.venv/bin/python" ]; then
    echo "error: host venv not found at host/.venv" >&2
    echo "Dark Army needs Python 3.11 or newer; the Mac's own python3 is 3.9 and cannot install pyobjc-core." >&2
    echo "Install one and create the venv: $MAKE_VENV" >&2
    exit 1
fi
# The venv's Python must be 3.11+: an older one spends minutes compiling a
# yanked pyobjc-core and fails at the end. stderr stays off the parsed value.
VENV_PY_VERSION="$("$SCRIPT_DIR/.venv/bin/python" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || true)"
VENV_PY_MAJOR="${VENV_PY_VERSION%%.*}"
VENV_PY_MINOR="${VENV_PY_VERSION#*.}"
case "$VENV_PY_MAJOR$VENV_PY_MINOR" in
    ""|*[!0-9]*)
        echo "error: host/.venv's Python does not answer; recreate the venv with Python 3.11 or newer" >&2
        echo "  $MAKE_VENV" >&2
        exit 1
        ;;
esac
if [ "$VENV_PY_MAJOR" -lt 3 ] || { [ "$VENV_PY_MAJOR" -eq 3 ] && [ "$VENV_PY_MINOR" -lt 11 ]; }; then
    echo "==> REFUSED: host/.venv runs Python $VENV_PY_VERSION; Dark Army needs Python 3.11 or newer." >&2
    echo "    The Mac's own python3 (3.9) cannot install pyobjc-core." >&2
    echo "    Fix: $MAKE_VENV" >&2
    exit 1
fi

# Whole seconds, compared >= below: a package finishing inside the same second
# the script started still counts as built by this run.
BUILD_START="$(date +%s)"

# The release version, decided ONCE and here — above everything that writes
# inside the checkout. The portrait rsync below dirties the work tree during a run, so a version judged any later would read
# its own build as uncommitted work and bake `vX.Y.Z-dirty` on a perfectly
# clean tagged release. Strict builds refuse an untagged or dirty tree; --dev
# passes --allow-untagged and marks itself unnumbered. --check-only reaches
# this too, which makes it the cheap pre-release rehearsal.
RELEASE_ARGS=(release --repo-root "$SCRIPT_DIR/..")
if [ "$DEV" = 1 ] || [ "$ALLOW_UNTAGGED" = 1 ]; then
    RELEASE_ARGS+=(--allow-untagged)
fi
# stderr is kept OFF the value `read` parses. Merged in, a stray interpreter
# warning becomes a garbage version string that is then baked into the app and
# handed to plutil as an argument — a build that lies rather than one that
# refuses.
# mktemp rather than a $$-predictable name: `2>` follows symlinks, and a
# predictable path in a shared /tmp is a file another local process can aim.
VERSION_ERR="$(mktemp "${TMPDIR:-/tmp}/dark-army-version.XXXXXX")"
# PYTHONPATH rather than a cwd: `-m` resolves from the working directory, and
# this gate is the one build_check call that runs above the `cd "$SCRIPT_DIR"`
# below — it has to, because it must judge the tree before anything writes in
# it. Without this, `bash host/build.sh` from the repo root cannot import it.
if VERSION_LINE="$(PYTHONPATH="$SCRIPT_DIR${PYTHONPATH:+:$PYTHONPATH}" \
        "$SCRIPT_DIR/.venv/bin/python" \
        "${BUILD_CHECK[@]}" "${RELEASE_ARGS[@]}" 2>"$VERSION_ERR")"; then
    rm -f "$VERSION_ERR"
else
    VERSION_WHY="$(cat "$VERSION_ERR" 2>/dev/null || true)"
    rm -f "$VERSION_ERR"
    # Only three of the five refusals are the ones --allow-untagged answers.
    # An inconsistent phone version is refused whatever the flags,
    # so footing those with a flag that changes nothing sends the reader in a
    # circle. `die` falls back to --dev when DIE_HINT is unset, which is right
    # for the staleness refusals and wrong for these two, so they get no hint.
    case "$VERSION_WHY" in
        *"tag"*|*"work tree"*|*"git checkout"*)
            # The option a source builder needs comes first; the warning
            # against using it for a release stays.
            echo "==> REFUSED: this checkout is not a tagged release." >&2
            echo "    Building from source? Run ./build.sh --allow-untagged (add --install to put it in Applications)." >&2
            echo "    Cutting a release? Tag it first — never pass --allow-untagged for a release." >&2
            echo "    (version: $VERSION_WHY)" >&2
            exit 1 ;;
        *)
            DIE_HINT="none" die "version: $VERSION_WHY" ;;
    esac
fi
read -r RELEASE_VERSION PLIST_VERSION <<<"$VERSION_LINE"
# setup.py reads this rather than re-running git after the build dirtied things.
export BOB_BUILD_VERSION="$RELEASE_VERSION"
echo "==> Version: $RELEASE_VERSION (bundle $PLIST_VERSION)"

# An --install from a card's side folder (a linked git worktree) whose commit
# lacks commits the main checkout already holds would roll the installed app
# back: on 2026-12-20 a side folder at a951331 installed over main's eac73fe,
# and the daemon it put back did not know `dark_army_done_card`, which every
# open session still offered. Refused before the long build; set
# DARK_ARMY_INSTALL_BEHIND_MAIN=1 to install it anyway.
if [ "$INSTALL" = 1 ] && [ "${DARK_ARMY_INSTALL_BEHIND_MAIN:-0}" != 1 ]; then
    HERE_ROOT="$( cd "$SCRIPT_DIR/.." && pwd )"
    HERE_GIT="$(git -C "$HERE_ROOT" rev-parse --path-format=absolute --git-dir 2>/dev/null || true)"
    MAIN_GIT="$(git -C "$HERE_ROOT" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)"
    if [ -n "$HERE_GIT" ] && [ -n "$MAIN_GIT" ] && [ "$HERE_GIT" != "$MAIN_GIT" ] \
            && [ "${MAIN_GIT##*/}" = ".git" ]; then
        MAIN_HEAD="$(git -C "${MAIN_GIT%/.git}" rev-parse HEAD 2>/dev/null || true)"
        if [ -n "$MAIN_HEAD" ] \
                && ! git -C "$HERE_ROOT" merge-base --is-ancestor "$MAIN_HEAD" HEAD 2>/dev/null; then
            DIE_HINT="none" die "install: this side folder is behind the main checkout (${MAIN_HEAD:0:7}); installing it would roll back main's commits. Merge or rebase onto main first, or set DARK_ARMY_INSTALL_BEHIND_MAIN=1"
        fi
    fi
fi

# The build a release zips up — strict, not --install — must not carry the
# builder's home folder, and a checkout inside it guarantees that it will: the
# unstripped panel binary names every source file by absolute path, and
# py2app records the venv's python in Info.plist. Refused here, before the
# long build, rather than by the scan before signing below; --check-only
# reaches this too, so the rehearsal says it. --install and --allow-untagged
# builds are for this machine and never zipped.
RELEASE_ARTIFACT=0
if [ "$DEV" = 0 ] && [ "$ALLOW_UNTAGGED" = 0 ] && [ "$INSTALL" = 0 ]; then
    RELEASE_ARTIFACT=1
    REPO_ABS="$(cd "$SCRIPT_DIR/.." && pwd -P)"
    HOME_ABS="$(cd "${HOME:-/}" 2>/dev/null && pwd -P || true)"
    if [ -n "$HOME_ABS" ] && [ "$HOME_ABS" != / ] \
            && [ "${REPO_ABS#"$HOME_ABS"/}" != "$REPO_ABS" ]; then
        DIE_HINT="--allow-untagged" die "release artifact: this checkout ($REPO_ABS) is inside your home folder, and the bundle would name it. Build the release from a checkout outside it, e.g. /Users/Shared/dark-army-release with its own host/.venv (the releasing skill, step 6)"
    fi
fi

# Certificate and Apple sign-in are checked before the long build.
NOTARY_IDENTITY=""
if [ "$NOTARIZE" = 1 ]; then
    NOTARY_IDENTITY="$("$SCRIPT_DIR/notarize.sh" preflight)" || exit 1
fi

# An app started at login inherits launchd's PATH, which is /usr/bin:/bin:
# /usr/sbin:/sbin — no Homebrew. `dev_build.rebuild()` runs this script with that
# environment, so a strict gate that trusted PATH alone would refuse
# Rebuild & Deploy on every login-launched app with a Homebrew toolchain. Add the two
# standard prefixes when they are real, exactly as the daemon resolves its own
# PATH-installed tools. Above the panel step, so a toolchain reachable only
# through a prefix counts too. BOB_BUILD_PATH_DIRS overrides the list, which is
# how the probe is tested without a Homebrew on the test machine; an empty value
# means no probe.
for brew_bin in ${BOB_BUILD_PATH_DIRS-/opt/homebrew/bin /usr/local/bin}; do
    case ":$PATH:" in
        *":$brew_bin:"*) ;;
        *) [ -d "$brew_bin" ] && PATH="$PATH:$brew_bin" ;;
    esac
done
export PATH

# py2app is a dev dependency. Checked before the panel compile, so a venv whose
# pip install failed is reported at once rather than after the long build;
# --check-only never needs it, so it skips this on a venv without it.
if [ "$CHECK_ONLY" = 0 ] && ! "$SCRIPT_DIR/.venv/bin/python" -c "import py2app" 2>/dev/null; then
    echo "error: py2app is not installed in host/.venv" >&2
    echo "Install the dev dependencies:" >&2
    echo "  cd host && .venv/bin/pip install -r requirements-dev.txt" >&2
    exit 1
fi

# The window needs a working Xcode 27 (CI's own floor; Swift 6.2 cannot build
# it). `command -v swift` alone proves nothing: macOS ships a `/usr/bin/swift`
# stub, and Apple's command line tools answer `swift --version` without the
# parts of Xcode a SwiftUI app needs. --dev keeps its warn-and-continue below.
XCODE_WHY=""
if ! command -v swift >/dev/null 2>&1 || ! swift --version >/dev/null 2>&1; then
    XCODE_WHY="no working Swift compiler was found"
else
    XCODE_MAJOR="$(xcodebuild -version 2>/dev/null | sed -n 's/^Xcode \([0-9][0-9]*\).*/\1/p' || true)"
    if [ -z "$XCODE_MAJOR" ]; then
        XCODE_WHY="the selected developer tools are not a full Xcode"
    elif [ "$XCODE_MAJOR" -lt 27 ]; then
        XCODE_WHY="the selected Xcode is version $XCODE_MAJOR"
    fi
fi
if [ -n "$XCODE_WHY" ] && [ "$DEV" != 1 ]; then
    echo "==> REFUSED: building Dark Army needs Xcode 27 or newer, and $XCODE_WHY." >&2
    echo "    1. Install Xcode from the App Store (it needs macOS 26.6 or newer)." >&2
    echo "    2. Open it once and accept its licence." >&2
    echo "    3. sudo xcode-select -s /Applications/Xcode.app/Contents/Developer" >&2
    exit 1
fi

# The security scan (tools/semgrep_gate.py, docs/security-scan.md), before
# anything is written into the tree and before the long build. A serious new
# finding refuses in every mode, so no flag is offered. A scan that could not
# run refuses a release and is said aloud, never "clean", on any other build.
# stdout is a token and a headline. The gate's own stderr line is dropped: this
# script says the same once, and `semgrep_gate.py scan` shows the details.
SCAN_TOOL="$SCRIPT_DIR/../tools/semgrep_gate.py"
SCAN_RC=3
SCAN_OUTPUT=$'failed\nthe scan tool is missing'
if [ -f "$SCAN_TOOL" ]; then
    SCAN_RC=0
    SCAN_OUTPUT="$("$SCRIPT_DIR/.venv/bin/python" "$SCAN_TOOL" scan 2>/dev/null)" || SCAN_RC=$?
fi
SCAN_TOKEN=""
SCAN_HEADLINE=""
{ IFS= read -r SCAN_TOKEN || true; IFS= read -r SCAN_HEADLINE || true; } <<<"$SCAN_OUTPUT"
NOT_SCANNED=""
if [ "$SCAN_RC" = 0 ] && [ "$SCAN_TOKEN" = clean ]; then
    SCAN_STATE="clean"
    echo "==> Security scan: $SCAN_HEADLINE"
elif [ "$SCAN_RC" = 4 ]; then
    # Last line on stderr: the app keeps only the tail of a failed build.
    DIE_HINT="none" die "security scan: ${SCAN_HEADLINE:-a serious new finding (tools/semgrep_gate.py scan)}"
else
    case "$SCAN_TOKEN" in
        not_installed|wrong_version|timed_out|failed|incomplete) SCAN_STATE="$SCAN_TOKEN" ;;
        *) SCAN_STATE="failed" ;;
    esac
    SCAN_HEADLINE="${SCAN_HEADLINE:-the scan gave no answer}"
    # Installing only helps a missing or another engine.
    case "$SCAN_STATE" in
        not_installed|wrong_version)
            SCAN_ADVICE="Install: host/.venv/bin/python tools/semgrep_gate.py install" ;;
        *) SCAN_ADVICE="Details: host/.venv/bin/python tools/semgrep_gate.py scan" ;;
    esac
    if [ "$DEV" = 0 ] && [ "$ALLOW_UNTAGGED" = 0 ]; then
        echo "==> Security scan: $SCAN_HEADLINE" >&2
        DIE_HINT="none" die "security scan: not scanned ($SCAN_STATE). A release needs a full scan. $SCAN_ADVICE"
    fi
    NOT_SCANNED="NOT SCANNED for security: $SCAN_STATE ($SCAN_HEADLINE). Fine for your own build; a release would refuse. $SCAN_ADVICE"
fi
# Said once, as the build's last line, so it is not lost above a long log.
not_scanned_again() {
    if [ -n "$NOT_SCANNED" ]; then echo "==> $NOT_SCANNED"; fi
}

# The panel bundles its own copy of the photo portraits (SwiftPM resources must
# live inside the target), so re-sync it from the source of truth before
# building — two copies of an asset set drift, and the one nobody regenerates is
# the one that ships. `assets/portraits` is the source of truth, the panel's
# `Resources/portraits` is a copy made here (and by `tools/portrait_ingest.py`),
# and it must land before signing.
if [ -d "$SCRIPT_DIR/../assets/portraits" ]; then
    rsync -a --delete "$SCRIPT_DIR/../assets/portraits/" \
        "$PANEL_DIR/Sources/BobPanel/Resources/portraits/" 2>/dev/null \
        || cp -R "$SCRIPT_DIR/../assets/portraits/." \
                 "$PANEL_DIR/Sources/BobPanel/Resources/portraits/"
fi

# The native panel. Swift's build is incremental, so this is cheap when nothing
# changed. Strict: a failed compile or a missing toolchain refuses the build;
# only --dev keeps the old warning, for a machine that wants a menu bar with no
# panel.
if command -v swift >/dev/null 2>&1 && [ -f "$PANEL_DIR/Package.swift" ]; then
    echo "==> Building the panel..."
    if [ ! -e "$PANEL_BINARY" ]; then
        echo "==> First build of the panel: a few minutes on a fast Mac, up to 20 minutes on a slower one, and it sits on one of the last steps for most of it. Later builds take a minute or less."
    fi
    # Codex/VS Code launches can deny writes to ~/.cache even though the repo is
    # writable. Swift treats an unwritable Clang module cache as a manifest
    # failure, after which an old BobPanel binary left in .build would be the
    # one bundled — which the freshness gate below now catches. Keep both
    # caches in the writable temp area anyway.
    BOB_CLANG_CACHE="${TMPDIR:-/tmp}/dark-army-clang-cache"
    BOB_SWIFT_CACHE="${TMPDIR:-/tmp}/dark-army-swift-cache"
    mkdir -p "$BOB_CLANG_CACHE" "$BOB_SWIFT_CACHE"
    if ! ( cd "$PANEL_DIR" \
        && CLANG_MODULE_CACHE_PATH="$BOB_CLANG_CACHE" \
           SWIFTPM_MODULECACHE_OVERRIDE="$BOB_SWIFT_CACHE" \
           swift build -c release --disable-sandbox ); then
        if [ "$DEV" = 1 ]; then
            echo "==> WARNING: panel build failed — the Agents view will be unavailable" >&2
        else
            die "panel build failed"
        fi
    fi
    # A manifest edit that changes nothing SwiftPM compiles (22 Sep 2026: a
    # rename inside Package.swift) leaves the old binary in place and the
    # gate below refuses it as stale. Set that binary aside and relink once;
    # if the relink writes nothing, the old one goes back and the gate judges
    # it exactly as before.
    if [ -f "$PANEL_BINARY" ] && ! ( cd "$SCRIPT_DIR" && .venv/bin/python "${BUILD_CHECK[@]}" \
            panel --repo-root "$SCRIPT_DIR/.." >/dev/null 2>&1 ); then
        echo "==> The panel binary is older than its sources; relinking it"
        mv -f "$PANEL_BINARY" "$PANEL_BINARY.stale"
        ( cd "$PANEL_DIR" \
            && CLANG_MODULE_CACHE_PATH="$BOB_CLANG_CACHE" \
               SWIFTPM_MODULECACHE_OVERRIDE="$BOB_SWIFT_CACHE" \
               swift build -c release --disable-sandbox ) || true
        if [ -f "$PANEL_BINARY" ]; then
            rm -f "$PANEL_BINARY.stale"
        else
            mv -f "$PANEL_BINARY.stale" "$PANEL_BINARY"
        fi
    fi
elif [ "$DEV" = 1 ]; then
    echo "==> WARNING: no Swift toolchain — skipping the panel" >&2
else
    die "no Swift toolchain (install Xcode)"
fi
cd "$SCRIPT_DIR"

# A compile that "succeeded" can still leave an old binary behind (a change
# SwiftPM does not track, a manifest failure it swallowed). Refuse a binary
# older than any linked source, or a resource bundle that does not carry every
# file under Sources/BobPanel/Resources.
if [ "$DEV" != 1 ] || [ -e "$PANEL_BINARY" ]; then
    if ! PANEL_CHECK="$("$SCRIPT_DIR/.venv/bin/python" "${BUILD_CHECK[@]}" panel \
            --repo-root "$SCRIPT_DIR/.." 2>&1 >/dev/null)"; then
        if [ "$DEV" = 1 ]; then
            echo "==> WARNING: panel is stale: $PANEL_CHECK" >&2
        else
            die "panel is stale: $PANEL_CHECK"
        fi
    fi
fi
# What the finished bundle's provenance note will say it was built in.
if [ "$DEV" = 1 ]; then BUILD_MODE="dev"; else BUILD_MODE="strict"; fi
cd "$SCRIPT_DIR"

if [ "$CHECK_ONLY" = 1 ]; then
    echo "==> Checks passed (panel fresh)${NOT_SCANNED:+ — $NOT_SCANNED}"
    exit 0
fi

# Build .app with py2app
echo "==> Building .app bundle..."
cd "$SCRIPT_DIR"
rm -rf build dist
# Full output on purpose — truncating this hid py2app failures behind three
# meaningless trailing lines. Exactly one line pattern is folded (py2app's
# strip step warning that it invalidates a code signature, expected because
# the bundle is re-signed below); everything else passes through untouched.
{ .venv/bin/python setup.py py2app 2>&1 1>&3 3>&- \
    | .venv/bin/python -m dark_army_menubar.build_check strip-notes >&2; } 3>&1

# Recompile the bundle's Python bytecode before anything is signed. py2app
# copies each package's source-tree `__pycache__` as it finds it, so
# `_version_info.py` (stamped by setup.py after its cache was made) shipped
# beside a cache naming an older version; and the `cp -R` install drops
# mtimes, so every timestamp cache is out of date in /Applications. CPython
# rewrites an out-of-date cache in place, and one written inside the signed
# bundle breaks its seal. An `unchecked-hash` cache (PEP 552) is loaded
# without comparing it to the source and is never rewritten; `-s` strips the
# builder's folder from each recorded file name. Runs in every mode.
echo "==> Recompiling the bundle's Python bytecode..."
PY_TAG="$("$SCRIPT_DIR/.venv/bin/python" -c 'import sys; print("python%d.%d" % sys.version_info[:2])')"
BUNDLE_LIB="$SCRIPT_DIR/$APP/Contents/Resources/lib/$PY_TAG"
[[ -d "$BUNDLE_LIB" ]] \
    || DIE_HINT="none" die "the bundle has no $PY_TAG library folder to recompile"
find "$BUNDLE_LIB" -type d -name __pycache__ -prune -exec rm -rf {} +
"$SCRIPT_DIR/.venv/bin/python" -m compileall -q -f \
    --invalidation-mode unchecked-hash -s "$SCRIPT_DIR/dist" "$BUNDLE_LIB" \
    || DIE_HINT="none" die "could not recompile the bundle's Python bytecode"

# py2app copies the agent pack resource as it finds it, and a cache left in a
# developer's checkout can carry a home path. The pack ships no bytecode.
PACK_RES="$SCRIPT_DIR/$APP/Contents/Resources/agent_pack"
[[ -d "$PACK_RES" ]] \
    || DIE_HINT="none" die "the bundle has no agent_pack resource to prune"
find "$PACK_RES" -type d -name __pycache__ -prune -exec rm -rf {} +
find "$PACK_RES" -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete

# Bundle the panel binary — and its resource bundle, which is not optional.
# (The WARNING branches below are reachable only under --dev; the strict gates
# above have already refused a missing panel.)
#
# SwiftPM generates `Bundle.module` with two candidates: a bundle beside the
# executable, and a **hardcoded absolute path into this checkout's .build
# directory**. Only the binary used to be copied, so the second candidate is the
# one that answered: every installed app has been loading the cast out of the
# developer's source tree, and would `fatalError` on the first avatar the moment
# that tree moved or was cleaned. It looked like it worked because the path
# happened to exist on the machine that built it.
#
# **The panel ships as a nested .app, not as a bare executable.** It used to sit
# at `Contents/Resources/BobPanel`, and CFBundle only walks up from
# `Contents/MacOS` — so the running panel had no bundle identity at all. Inside
# the process that was the documented reason notifications live in the menu bar
# (`Bundle.main.bundleIdentifier` was nil); outside it was worse, and measured:
# every other app on the machine saw `NSRunningApplication.bundleIdentifier ==
# nil` for the frontmost window on screen. A dictation tool that asks the system
# which app is in front, and keys anything on its identifier, gets nothing back
# and reports no active text field — which is exactly what MacWhisper logged
# against every text box in this panel while TextEdit worked in the same second.
# An Info.plist welded into the executable's __TEXT,__info_plist section fixes
# the *inside* half only; LaunchServices reads identity from the bundle
# directory, so the directory has to exist.
# The Dock labels this tile from the bundle's folder name, ignoring
# CFBundleDisplayName. The folder is therefore Dark Army.app. It stays nested,
# with its own bundle id, so it is not a second copy of the menu-bar app.
PANEL_APP="$APP/Contents/Resources/Dark Army.app"
# What the manifest may claim about the nested bundle's version keys. Empty
# unless the stamp below actually ran: a --dev build with no panel binary
# produces no BobPanel.app, and a manifest asserting a write that did not
# happen is the class of untruth this whole change exists to end.
PANEL_STAMPED=""
if [ -x "$PANEL_BINARY" ]; then
    echo "==> Bundling the panel..."
    rm -rf "$PANEL_APP"
    mkdir -p "$PANEL_APP/Contents/MacOS" "$PANEL_APP/Contents/Resources"
    cp "$PANEL_DIR/Sources/BobPanel/Info.plist" "$PANEL_APP/Contents/Info.plist"
    # The nested bundle carries the same number as the app around it. The copy
    # welded into the executable's __TEXT,__info_plist by Package.swift still
    # says 1.0/1: rewriting that source plist would dirty the very tree the
    # release gate just judged, and nothing in panel/Sources reads either key.
    # The divergence is recorded honestly as `panel_embedded` in the release
    # manifest written below rather than hidden.
    plutil -replace CFBundleShortVersionString -string "$PLIST_VERSION" \
        "$PANEL_APP/Contents/Info.plist"
    plutil -replace CFBundleVersion -string "$PLIST_VERSION" \
        "$PANEL_APP/Contents/Info.plist"
    PANEL_STAMPED="$PLIST_VERSION"
    # The Dock names a directly launched binary after the file. Dark Army is
    # that name; the Swift product stays BobPanel.
    cp "$PANEL_BINARY" "$PANEL_APP/Contents/MacOS/Dark Army"
    plutil -replace CFBundleExecutable -string "Dark Army" \
        "$PANEL_APP/Contents/Info.plist"
    # Same icns as the menu-bar bundle. The panel is the process that appears
    # in the Dock (the menu bar is LSUIElement); without this the tile is a
    # generic executable even though Finder already shows the right face.
    if [ -f "$SCRIPT_DIR/AppIcon.icns" ]; then
        cp "$SCRIPT_DIR/AppIcon.icns" "$PANEL_APP/Contents/Resources/AppIcon.icns"
    fi
    # Kept for one release: an installed copy is replaced wholesale, but a
    # menu bar left running from before this change still looks here.
    cp "$PANEL_BINARY" "$APP/Contents/Resources/BobPanel"
    PANEL_BUNDLE="$(dirname "$PANEL_BINARY")/BobPanel_BobPanel.bundle"
    if [ -d "$PANEL_BUNDLE" ]; then
        rm -rf "$APP/Contents/Resources/BobPanel_BobPanel.bundle"
        cp -R "$PANEL_BUNDLE" "$APP/Contents/Resources/"
        cp -R "$PANEL_BUNDLE" "$PANEL_APP/Contents/Resources/"
    else
        echo "==> WARNING: no panel resource bundle — the panel will fall back to" >&2
        echo "    this checkout's .build directory and break if it moves" >&2
    fi
else
    echo "==> WARNING: no panel binary to bundle" >&2
fi

# Bundle the /buildidea close-out script; the menu bar app installs it to
# ~/.dark-army/dark-army-close-out on every launch (hooks.py).
cp "$SCRIPT_DIR/../.claude/skills/buildidea/close-out.sh" \
   "$APP/Contents/Resources/dark-army-close-out.sh"

# The credits and the licence travel with the app (THIRD_PARTY_NOTICES.md names
# every outside component the bundle carries). Copied before the manifests and
# the signing below — anything added to Resources afterwards breaks the seal.
cp "$SCRIPT_DIR/../THIRD_PARTY_NOTICES.md" "$APP/Contents/Resources/"
cp "$SCRIPT_DIR/../LICENSE" "$APP/Contents/Resources/"

# The short list of what went into this build: numbers only, no paths, no
# hostname, no timestamp — it ships in a public zip. --allow-untagged here is
# not a second chance at the gate; the gate above already decided, and
# --version carries its answer so a tree the build has since dirtied is never
# re-judged.
"$SCRIPT_DIR/.venv/bin/python" "${BUILD_CHECK[@]}" release \
    --repo-root "$SCRIPT_DIR/.." --allow-untagged \
    --version "$RELEASE_VERSION" --panel-version "$PANEL_STAMPED" \
    --manifest "$APP/Contents/Resources/release-manifest.json"

# Stamp the checkout this bundle came from, so the installed copy can find its
# own source again (host/dark_army_menubar/dev_build.py reads it back and
# verifies it still holds a host/build.sh). Without it the app in /Applications
# has no repo ancestor, so the build row and the Rebuild verb disappeared for the
# one install everybody actually runs. Written before signing — anything added
# to Resources afterwards breaks the seal.
# **Only under --install.** The stamp is a developer convenience for the copy
# in /Applications; a bundle zipped up and handed to somebody else must not
# carry the builder's home directory in readable text, and a rebuild button
# pointing at a folder that does not exist on their machine is worse than no
# button. Without the stamp `find_repo_root()` returns None away from the
# checkout, `can_rebuild` goes false and the Rebuild row disappears by itself.
# A plain `./build.sh` bundle still finds its source through the ancestor walk,
# because host/dist/ is inside the repo.
if [ "$INSTALL" = 1 ]; then
    # Built from a card's side folder (a linked git worktree), the stamp names
    # the main checkout: Done removes the side folder, and an app pointing at
    # it enrolled it at launch as a project of its own. `git-common-dir` is the
    # main checkout's `.git` for a worktree and this checkout's own otherwise.
    STAMP_ROOT="$( cd "$SCRIPT_DIR/.." && pwd )"
    COMMON_GIT="$(git -C "$STAMP_ROOT" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)"
    [ "${COMMON_GIT##*/}" = ".git" ] && [ -f "${COMMON_GIT%/.git}/host/build.sh" ] \
        && STAMP_ROOT="${COMMON_GIT%/.git}"
    printf '%s\n' "$STAMP_ROOT" > "$APP/Contents/Resources/repo-root"
fi

# The provenance note: what this app was actually built from — the tool
# versions this machine had. Non-fatal on purpose: a missing
# note has no correctness consequence and must not refuse an otherwise good
# build. Written here, before signing, for the same reason the stamp above is —
# anything added to Resources afterwards breaks the seal.
"$SCRIPT_DIR/.venv/bin/python" "${BUILD_CHECK[@]}" manifest \
    --repo-root "$SCRIPT_DIR/.." \
    --out "$APP/Contents/Resources/build-manifest.json" \
    --mode "$BUILD_MODE" \
    --scan "$SCAN_STATE" \
    >/dev/null || echo "==> WARNING: build manifest not written" >&2

# The scan behind the checkout test above: every file in the finished bundle,
# inside python312.zip included, searched for this machine's home folder.
# Only for the release artifact; a hit refuses before anything is signed.
if [ "$RELEASE_ARTIFACT" = 1 ]; then
    echo "==> Scanning the bundle for your home folder..."
    if ! HOME_WHY="$("$SCRIPT_DIR/.venv/bin/python" "${BUILD_CHECK[@]}" home \
            --app "$APP" 2>&1)"; then
        DIE_HINT="none" die "release artifact: ${HOME_WHY#build-check: }"
    fi
fi

# Re-sign, because the two copies above broke the seal py2app signed. A bundle
# whose sealed resources do not match its signature still launches — nothing
# anywhere says it is broken — but it is broken, and `codesign --verify` said so
# on every build we ever shipped.
#
# Ad-hoc (`-s -`) is enough for this and for the notification authorization
# prompt; no Developer ID is involved. It is not enough for macOS privacy
# answers (Documents, Photos, Music…): an ad-hoc app's designated requirement
# is its cdhash, which every build changes, so every build asks again.
# `DARK_ARMY_SIGN_ID` names a stable signing identity (an Apple Development
# certificate is enough) whose requirement survives rebuilds. The panel binary is signed first, since signing the app seals
# resources by hash but does not sign a nested Mach-O for you.
# Launchpad looks up `AppIcon.icns.icns` when the key includes the extension
# and then draws the generic tile. The panel's key is already `AppIcon`.
plutil -replace CFBundleIconFile -string AppIcon "$APP/Contents/Info.plist"

# A release signs differently, and only a release: `notarize.sh` uses the
# Developer ID certificate, the hardened runtime and `entitlements.plist`.
if [ "$NOTARIZE" = 1 ]; then
    echo "==> Signing for notarisation..."
    "$SCRIPT_DIR/notarize.sh" sign "$APP" "$NOTARY_IDENTITY"
else
    #
    # Unset, the build looks for the local identity `tools/make_signing_identity.sh`
    # makes ("Dark Army Local Signing", self-signed, in its own keychain under
    # ~/.dark-army, unlocked here with its password file) and signs with it, so
    # App Management and the other privacy switches stay ticked across rebuilds;
    # only a Mac without it falls back to ad hoc, and says so.
    LOCAL_SIGN_NAME="Dark Army Local Signing"
    LOCAL_KEYCHAIN="$HOME/.dark-army/signing.keychain-db"
    LOCAL_KEYCHAIN_PASS="$HOME/.dark-army/signing.keychain-pass"
    SIGN_ARGS=()
    if [ -n "${DARK_ARMY_SIGN_ID:-}" ]; then
        SIGN_ID="$DARK_ARMY_SIGN_ID"
    elif [ -f "$LOCAL_KEYCHAIN" ] && [ -f "$LOCAL_KEYCHAIN_PASS" ] \
            && security unlock-keychain -p "$(cat "$LOCAL_KEYCHAIN_PASS")" "$LOCAL_KEYCHAIN"; then
        SIGN_ID="$LOCAL_SIGN_NAME"
        SIGN_ARGS=(--keychain "$LOCAL_KEYCHAIN")
    else
        SIGN_ID="-"
        echo "    note: signing ad hoc; macOS will forget App Management and other"
        echo "    privacy answers after this build. Run tools/make_signing_identity.sh"
        echo "    once to keep them."
    fi
    echo "==> Signing..."
    echo "    identity: ${SIGN_ID}"
    if [ -d "$PANEL_APP" ]; then
        codesign --force ${SIGN_ARGS[@]+"${SIGN_ARGS[@]}"} --sign "$SIGN_ID" "$PANEL_APP/Contents/MacOS/Dark Army"
        codesign --force ${SIGN_ARGS[@]+"${SIGN_ARGS[@]}"} --sign "$SIGN_ID" "$PANEL_APP"
    fi
    if [ -x "$APP/Contents/Resources/BobPanel" ]; then
        codesign --force ${SIGN_ARGS[@]+"${SIGN_ARGS[@]}"} --sign "$SIGN_ID" "$APP/Contents/Resources/BobPanel"
    fi
    # The bundled `python` runs the pty broker and each hosted terminal's carrier,
    # the parent of its agent — so it is the program macOS asks App Management about
    # when a terminal's `--install` replaces this bundle. Signing the app does not re-sign
    # it: left as py2app made it, it stays ad hoc (its requirement a cdhash, its
    # identifier a hash) and every check from it misses the stored answer and turns
    # the switch off. A fixed identifier plus the stable certificate keeps it.
    if [ -x "$APP/Contents/MacOS/python" ]; then
        codesign --force ${SIGN_ARGS[@]+"${SIGN_ARGS[@]}"} --sign "$SIGN_ID" \
            --identifier com.bob-companion.menubar.python "$APP/Contents/MacOS/python"
    fi
    codesign --force ${SIGN_ARGS[@]+"${SIGN_ARGS[@]}"} --sign "$SIGN_ID" "$APP"
fi
# Verification is fatal on purpose: shipping a broken seal is how the banners
# went quiet for a day without anyone suspecting the build.
codesign --verify --strict "$APP"

# Take the build output back out of LaunchServices.
#
# py2app leaves `dist/Dark Army.app` on disk and macOS registers it, so the
# machine ends up with *two* apps claiming `com.bob-companion.menubar`. The one
# that suffers is NotificationCenter: it resolves the bundle id to a copy that is
# not the process posting, and rather than fail it renders the app name over the
# localized word "Notification" — every banner arrived stripped of the title,
# subtitle and body we posted, with `notifier.py` logging the full text it had
# just handed over. Nothing else on the machine misbehaves, which is why this
# looked for a whole day like a bug in the notification code.
#
# Unregistered on every build, not only on `--install`: a checkout that builds
# without installing has the same duplicate. The install below re-registers
# /Applications, which is the copy that should own the identifier.
if [ -x "$LSREGISTER" ]; then
    "$LSREGISTER" -u "$PWD/$APP" >/dev/null 2>&1 || true
fi

# A build that exits 0 can still be an app that cannot start: py2app 0.28 on
# Python 3.15 left a standard module out, so `random`, `asyncio` and `secrets`
# failed at launch. The bundle's own interpreter imports what the app imports,
# reading the bundle's library alone, writing nothing into it (-B) and with a
# throwaway HOME. The app itself is never started.
echo "==> Checking that the built app can load its own code..."
SMOKE_HOME="$(mktemp -d "${TMPDIR:-/tmp}/dark-army-smoke.XXXXXX")"
SMOKE_IMPORTS="import dark_army_daemon.daemon, dark_army_menubar.app, dark_army_daemon.relay, dark_army_daemon.relay_ws, rumps, objc, Quartz, _cffi_backend, websockets"
if ! SMOKE_OUT="$(env -i HOME="$SMOKE_HOME" PATH=/usr/bin:/bin \
        PYTHONHOME="$SCRIPT_DIR/$APP/Contents/Resources" PYTHONNOUSERSITE=1 \
        "$SCRIPT_DIR/$APP/Contents/MacOS/python" -B -S -P -c "$SMOKE_IMPORTS" 2>&1)"; then
    rm -rf "$SMOKE_HOME"
    printf '%s\n' "$SMOKE_OUT" >&2
    DIE_HINT="none" die "the built app cannot load its own code, so it would not start (${SMOKE_OUT##*$'\n'}). It was built with Python $VENV_PY_VERSION; build with 3.12 instead: $MAKE_VENV"
fi
rm -rf "$SMOKE_HOME"

# After the check above, which ran the bundle's Python as it was signed.
if [ "$NOTARIZE" = 1 ]; then
    "$SCRIPT_DIR/notarize.sh" submit "$APP" "dist/dark-army-macos-arm64.zip"
fi

echo "==> Built: $APP"

# Install if requested
if [ "$INSTALL" = 1 ] && [ "$HOLD_INSTALL" = 0 ]; then
    install_app
fi

not_scanned_again
