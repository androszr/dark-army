#!/bin/bash
# close-out-contract: leaves-open
# close-out-mode: plan
# close-out-mode: done
# The end of a /buildidea run. It frees the run's baseline worktree and, run bare,
# prints one line saying the terminal was left open: an implementation or
# scout run never closes, clears or wraps up its terminal unasked, for Claude,
# Codex or Grok alike. Three flags close, each with one close request and its
# identity checks; a refusal is reported, never retried and never turned into
# `/clear`:
#   --plan   the last act of a *planning* run. Its whole output is the plan
#            on the card, so the tab closes by itself — but only when Dark
#            Army's own board lists this session as a card's plan writer
#            (`refine_session_id`); anything else is left open.
#   --done   the last act of an *implement* run whose card closed to Done.
#            The work is on the card (its note, evidence and commit), so the
#            tab closes by itself — but only when Dark Army's own board links
#            this session to at least one card and every card it links is in
#            Done; anything else is left open.
#   --close  the person asked the agent to close the tab, in words.
# The three lines above are contract markers: a project's copy hands off only
# to an installed copy carrying all three, so an older helper that still
# closes unasked, or does not know `--plan` or `--done`, is never handed the
# job.
#
# Why a script rather than a line in SKILL.md: Claude's session id is not in
# the environment. Claude Code exports CLAUDE_CODE_BRIDGE_SESSION_ID, which is
# a *different* id from the one Dark Army's hooks record, so the real one has to be
# discovered — by walking up this process's own ancestry until a pid matches a
# row Dark Army is publishing on /api/state. Grok is the other way round: it exports
# GROK_SESSION_ID as the real id, and the walk cannot find it (tools run under
# a detached `grok agent leader`). That split is exactly the sort of thing
# that gets retyped wrong once per project. Codex exports CODEX_THREAD_ID and/or
# CODEX_SESSION_ID: match the exact conversation, never a folder or ancestor.
#
# It prints one line saying what happened and **never fails the caller**. No
# daemon (after waiting out a restart), no token, no VS Code window and "could not work out which session this
# is" are all normal outcomes on some machine somewhere; the plan is on disk and
# the card is on the board either way, so none of them is worth an error.
set -u

# Arguments first: none is the default (close nothing), exactly `--close` is
# the person's request, exactly `--plan` is a planning run's own close,
# exactly `--done` is a finished implement run's own close, and anything else
# closes nothing.
mode=default
if [ "$#" -eq 1 ] && [ "$1" = "--close" ]; then
  mode=close
elif [ "$#" -eq 1 ] && [ "$1" = "--plan" ]; then
  mode=plan
elif [ "$#" -eq 1 ] && [ "$1" = "--done" ]; then
  mode=done
elif [ "$#" -gt 0 ]; then
  echo "close-out: unknown option $*; terminal left open."
  exit 0
fi

# A buildidea run's baseline worktree (`gate.sh baseline`, cut under the run's
# scratch directory) is removed here: a worktree left behind survives the
# scratch directory and clutters `git worktree list` for ever. Run whenever
# SCRATCH is set, not only while the folder exists: a Claude session's
# scratchpad goes with the session, and the registration outlives it —
# `gate.sh baseline --remove` then forgets the dead entry. Done before the
# hand-off, so the project's copy acts on its own run.
if [ -z "${BOB_CLOSE_OUT_SHIM:-}" ] && [ -n "${SCRATCH:-}" ]; then
  gate="$(dirname "$0")/gate.sh"
  [ -f "$gate" ] || gate=".claude/skills/buildidea/gate.sh"
  [ -f "$gate" ] && SCRATCH="$SCRATCH" bash "$gate" baseline --remove
  # And the run's build folder ($SCRATCH/build: DerivedData, --scratch-path,
  # project copies) is emptied, but only when the scratch folder resolves
  # strictly inside this user's claude-<uid> temp folder — under /private/tmp,
  # or under CLAUDE_CODE_TMPDIR when the person moved it — and build is a real
  # folder, not a link. Silent, and it never changes the exit status: the
  # one line below is still the whole of the output.
  python3 - "$SCRATCH" >/dev/null 2>&1 <<'PY' || true
import os, shutil, sys
bases = ["/private/tmp"]
moved = os.environ.get("CLAUDE_CODE_TMPDIR", "")
if moved and os.path.isabs(moved):
    bases.append(moved)
roots = [os.path.realpath(os.path.join(b, "claude-%d" % os.getuid()))
         for b in bases]
scratch = os.path.realpath(sys.argv[1])
def inside(path):
    return any(path != root and path.startswith(root + os.sep)
               for root in roots)
if inside(scratch):
    build = os.path.join(scratch, "build")
    if (os.path.isdir(build) and not os.path.islink(build)
            and inside(os.path.realpath(build))):
        # A git worktree anywhere inside (a `.git` that is not a real folder)
        # is somebody's work: the whole build folder stays. An unreadable
        # folder raises, so nothing is removed.
        def fail(error):
            raise error
        for here, dirs, files in os.walk(build, onerror=fail):
            if ".git" in files or (
                    ".git" in dirs
                    and os.path.islink(os.path.join(here, ".git"))):
                break
        else:
            shutil.rmtree(build)
PY
fi

# Dark Army installs the current copy of this script machine-wide
# (~/.dark-army/dark-army-close-out, rewritten on every launch; on a Mac
# still on the old install, ~/.bob-companion/bob-companion-close-out).
# Hand off to it, arguments and all, only when it carries both contract
# markers: an installed copy from before these rules would close the tab
# unasked, or refuse `--plan` or `--done` as an unknown option. The
# guard stops the installed copy — byte-identical to this file — handing off
# to itself for ever. Without a current copy the body below runs.
installed="$HOME/.dark-army/dark-army-close-out"
[ -x "$installed" ] || installed="$HOME/.bob-companion/bob-companion-close-out"
if [ -z "${BOB_CLOSE_OUT_SHIM:-}" ] && [ -x "$installed" ] \
    && grep -q '^# close-out-contract: leaves-open$' "$installed" 2>/dev/null \
    && grep -q '^# close-out-mode: plan$' "$installed" 2>/dev/null \
    && grep -q '^# close-out-mode: done$' "$installed" 2>/dev/null; then
  BOB_CLOSE_OUT_SHIM=1 exec bash "$installed" "$@"
fi

if [ "$mode" = "default" ]; then
  echo "close-out: terminal left open; close it in Dark Army when you have read it."
  exit 0
fi

port="${BOB_COMPANION_API_PORT:-19874}"
token_file="$HOME/.dark-army/api-token"
[ -r "$token_file" ] || token_file="$HOME/.bob-companion/api-token"

if [ ! -r "$token_file" ]; then
  echo "close-out: no Dark Army token on this machine; nothing closed."
  exit 0
fi
token=$(cat "$token_file")

# Dark Army may be restarting at this very moment — a rebuild and restart
# from another session leaves the API door shut for several seconds, and a
# planning run that finishes inside that window used to strand its tab (19 Dec
# 2026: two magpie plans closed out at 21:08:51, the door reopened at 21:08:57).
# Its first answer afterwards can also not know this session yet: no agent
# rows, or a restored row with no pid (28 Dec 2026, a goal's step sat open for
# 35 minutes). So a miss — no answer, no parent pid published, or no row for
# this Codex session — is tried again every two seconds until the wait runs out
# (DARK_ARMY_CLOSE_OUT_WAIT seconds, 60 by default; the tests shorten it).
# Anything else ends at once, and one close request follows at the most.
wait_left="${DARK_ARMY_CLOSE_OUT_WAIT:-60}"
case "$wait_left" in ''|*[!0-9]*) wait_left=60 ;; esac

# Grok exports GROK_SESSION_ID as the same id Dark Army records. Its tools run
# under `grok agent leader`, whose parent is PID 1, so the TUI that owns
# the tab is never an ancestor of this process and the walk below cannot
# find it. Claude is unchanged: it has no such env var (the bridge id is
# a different one) and its tools parent up to the session pid. A person
# asked for this close, so a Grok build closes as well as a refinement.
# The id is read *after* the walk: it leaks into other sessions' environments
# (the pty broker, a Grok leader), and a Claude session that inherited it
# must close its own tab, not the Grok one. A real Grok never matches the walk.
sid=""
grok_sid="${GROK_SESSION_ID:-}"

# Presence matters: an explicitly empty Codex id must not rescue itself through
# the legacy ancestry walk. Grok retains precedence when its id is non-empty.
if [ -z "$grok_sid" ] && { [ "${CODEX_THREAD_ID+x}" ] || [ "${CODEX_SESSION_ID+x}" ]; }; then
  if ! sid=$(python3 -c '
import os, re
ids = []
for name in ("CODEX_THREAD_ID", "CODEX_SESSION_ID"):
    if name not in os.environ:
        continue
    value = os.environ[name]
    if value.startswith("codex:"):
        value = value[6:]
    if not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", value):
        print("close-out: invalid Codex session identity; left open.")
        raise SystemExit
    ids.append(value.lower())
if len(set(ids)) != 1:
    print("close-out: conflicting Codex session identities; left open.")
else:
    print("codex:" + ids[0])
' 2>/dev/null); then
    echo "close-out: could not validate Codex session identity; left open."
    exit 0
  fi
  case "$sid" in
    codex:*) ;;
    close-out:*) printf '%s\n' "$sid"; exit 0 ;;
    *) echo "close-out: could not validate Codex session identity; left open."; exit 0 ;;
  esac
fi

env_sid="$sid"
missing_codex="close-out: this Codex session is not in Dark Army's snapshot; left open."

while :; do
  sid="$env_sid"
  miss=""
  if ! state=$(curl -sf --max-time 5 "http://127.0.0.1:$port/api/state"); then
    miss="close-out: Dark Army's daemon is not answering; nothing closed."
  else
    # Walk up: this shell -> claude -> the terminal's shell -> VS Code. The
    # session is whichever ancestor Dark Army is publishing a pid for. Bounded,
    # because an unbounded parent walk on a machine with a weird process tree
    # is a hang. A Grok tool parents up to PID 1, so for Grok this finds
    # nothing. A snapshot the walk cannot read ends it: no second try.
    unread=""
    if [ -z "$sid" ]; then
      pid=$$
      for _ in 1 2 3 4 5 6 7 8; do
        pid=$(ps -o ppid= -p "$pid" 2>/dev/null | tr -d ' ')
        [ -n "$pid" ] && [ "$pid" != "1" ] || break
        sid=$(printf '%s' "$state" | PID="$pid" python3 -c '
import json, os, sys
pid = os.environ["PID"]
state = json.load(sys.stdin)
for rows in (state.get("agents") or {}).values():
    if not isinstance(rows, list):
        continue
    for row in rows:
        if isinstance(row, dict) and str(row.get("pid")) == pid:
            print(row.get("session_id") or "")
            raise SystemExit
') || { unread=yes; break; }
        [ -n "$sid" ] && break
      done
    fi
    [ -n "$sid" ] || sid="$grok_sid"

    # This also protects a Codex target found through legacy ancestry (or Grok's
    # env slot): identification is not permission, and duplicates are ambiguous.
    case "$sid" in
      codex:*)
        if ! codex_gate=$(printf '%s' "$state" | SID="$sid" python3 -c '
import json, os, sys
try:
    state = json.load(sys.stdin)
    agents = state.get("agents") if isinstance(state, dict) else None
    if not isinstance(agents, dict):
        raise ValueError("invalid agents")
except (ValueError, TypeError):
    print("close-out: unreadable Dark Army snapshot; Codex session left open.")
    raise SystemExit
matches = [row for rows in agents.values() if isinstance(rows, list)
           for row in rows if isinstance(row, dict)
           and row.get("session_id") == os.environ["SID"]]
if not matches:
    print("close-out: this Codex session is not in Dark Army\u0027s snapshot; left open.")
elif len(matches) != 1:
    print("close-out: multiple rows match this Codex session; left open.")
else:
    print("permit")
' 2>/dev/null); then
          echo "close-out: could not verify Codex close permission; left open."
          exit 0
        fi
        # Only successful parsing plus an explicit permit may reach the POST.
        # Empty output can mean a crashed parser, never permission to close.
        case "$codex_gate" in
          permit) ;;
          "$missing_codex")
            # Only the id from the environment can be missing for a moment.
            [ -n "$env_sid" ] || { printf '%s\n' "$codex_gate"; exit 0; }
            miss="$codex_gate" ;;
          close-out:*) printf '%s\n' "$codex_gate"; exit 0 ;;
          *) echo "close-out: could not verify Codex close permission; left open."; exit 0 ;;
        esac
        ;;
    esac

    if [ -z "$sid" ]; then
      miss="close-out: could not work out which session this is; nothing closed."
      [ -z "$unread" ] || { echo "$miss"; exit 0; }
    fi
  fi

  [ -n "$miss" ] || break
  if [ "$wait_left" -le 0 ]; then
    echo "$miss"
    exit 0
  fi
  pause=$((wait_left < 2 ? wait_left : 2))
  sleep "$pause"
  wait_left=$((wait_left - pause))
done

# A planning run closes itself only when Dark Army's board says it is one: a
# card names this session as its plan writer. Decided off the daemon's own
# snapshot, never off this shell's guess, so an implementation run that ran
# `--plan` by mistake is left open.
if [ "$mode" = "plan" ]; then
  planning=$(printf '%s' "$state" | SID="$sid" python3 -c '
import json, os, sys
try:
    state = json.load(sys.stdin)
    cards = ((state.get("board") or {}).get("cards") or []) if isinstance(state, dict) else []
except (ValueError, TypeError, AttributeError):
    cards = []
sid = os.environ["SID"]
print("yes" if any(isinstance(c, dict) and c.get("refine_session_id") == sid
                   for c in cards) else "no")
' 2>/dev/null)
  if [ "$planning" != "yes" ]; then
    echo "close-out: terminal left open; this session is not a card's planning run."
    exit 0
  fi
fi

# A finished implement run closes itself only when Dark Army's board says its
# work is done: at least one card names this session as its run
# (`session_id`) and every such card is in Done. Decided off the daemon's own
# snapshot, so a run whose close was refused, or a batch with a card still
# open, is left open for the person.
if [ "$mode" = "done" ]; then
  finished=$(printf '%s' "$state" | SID="$sid" python3 -c '
import json, os, sys
try:
    state = json.load(sys.stdin)
    cards = ((state.get("board") or {}).get("cards") or []) if isinstance(state, dict) else []
except (ValueError, TypeError, AttributeError):
    cards = []
sid = os.environ["SID"]
mine = [c for c in cards if isinstance(c, dict) and c.get("session_id") == sid]
undone = [c for c in mine if c.get("column_name") != "done"]
parked = [c for c in undone
          if c.get("decision_question") and not c.get("decision_answer")]
if mine and not undone:
    print("yes")
elif any(c.get("work_active") is True for c in undone if c not in parked):
    print("holds")
elif parked:
    print("parked")
else:
    print("no")
' 2>/dev/null)
  # Every line keeps its opening words, which the hook handler and the daemon
  # match. It stops, closes and parks nothing itself.
  if [ "$finished" = "parked" ]; then
    echo "close-out: terminal left open; this card waits for an answer and holds no run place."
    exit 0
  fi
  if [ "$finished" = "holds" ]; then
    echo "close-out: terminal left open; this session's card is not in Done and keeps its run place. If something outside the card stopped this run, park the question with dark_army_needs_decision, then end the turn."
    exit 0
  fi
  if [ "$finished" != "yes" ]; then
    echo "close-out: terminal left open; this session's card is not in Done."
    exit 0
  fi
fi

# No -f here: a refusal is a 409 with the reason in the body, and -f throws the
# body away. "That session is waiting on a permission prompt" is the single most
# useful thing this script can say, so it must survive.
#
# One close request, and it is the act that ends this script: the daemon
# disposes the tab before it replies, so the reply routinely never arrives —
# this process dies with the terminal, which *is* success. Nothing follows it:
# a refusal or an unreadable reply is reported, never retried and never
# turned into a request to type or clear the conversation.
action="close_terminal"
case "$sid" in codex:*) action="close_refinement_terminal" ;; esac
close_reply=$(curl -s --max-time 10 -X POST "http://127.0.0.1:$port/api/action" \
  -H "X-Bob-Token: $token" -H "Content-Type: application/json" \
  -d "$(SID="$sid" ACTION="$action" python3 -c 'import json, os; print(json.dumps({"action": os.environ["ACTION"], "session_id": os.environ["SID"]}))')")

verdict=$(printf '%s' "$close_reply" | python3 -c '
import json, sys
try:
    reply = json.load(sys.stdin)
except Exception:
    print("unknown")
    raise SystemExit
if not isinstance(reply, dict) or type(reply.get("ok")) is not bool:
    print("unknown")
else:
    print("ok" if reply["ok"] else "refused")
')

if [ "$verdict" = "ok" ]; then
  echo "close-out: closed the terminal."
  exit 0
fi

if [ "$verdict" != "refused" ]; then
  echo "close-out: asked Dark Army to close this terminal; no valid reply came back. The terminal may have closed; no retry or clear was sent."
  exit 0
fi

# A parsed refusal, for every provider: the terminal stays as it is and the
# daemon's own reason is repeated.
printf '%s' "$close_reply" | python3 -c '
import json, sys
reply = json.load(sys.stdin)
detail = " ".join(str(reply.get("detail") or "").split())
print("close-out: terminal left open." + (" " + detail if detail else ""))
'
