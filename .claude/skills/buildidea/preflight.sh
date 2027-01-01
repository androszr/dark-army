#!/bin/bash
# Run the /buildidea plan check (Phase 4) against one plan file.
#
# Runs every fenced ```bash block of PREFLIGHT-CHECKLIST.md, then of every
# PREFLIGHT-*.md beside it, with $PLAN exported. The checks live only in those
# files. For each check that says something: its heading, the text it matched
# (indented), and its findings, each one line starting "BLOCK:" or "WARN:".
# Exit 1 on any BLOCK, 0 otherwise. No agent, no judgment: that is the point.
#
# It takes a plan path and nothing else, and reads only the lists in its own
# folder: this command is pre-approved, so it must never run checks from a
# folder its caller names. A test copies this script beside its own list.
#
# Usage: bash .claude/skills/buildidea/preflight.sh <plan path>
set -u
# An exported CDPATH would let `cd` below land in another folder's lists.
unset CDPATH

blocks=0 warns=0 checks=0

block() { printf 'BLOCK: %s\n' "$1"; blocks=$((blocks + 1)); }

finish() {
  if [ "$blocks" -gt 0 ]; then
    echo "PREFLIGHT: $blocks BLOCK, $warns WARN ($checks checks)"; exit 1
  elif [ "$warns" -gt 0 ]; then
    echo "PREFLIGHT: $warns WARN ($checks checks)"
  else
    echo "PREFLIGHT: clean ($checks checks)"
  fi
  exit 0
}

run_check() {  # $1 heading, $2 script
  local out line found=0
  checks=$((checks + 1))
  if ! out=$(bash -n -c "$2" 2>&1); then
    printf 'CHECK %s\n' "$1"
    printf '%s\n' "$out" | sed 's/^/    /'
    block "this check cannot run (error above), so the plan was not checked against it"
    return
  fi
  out=$(bash -c "$2" </dev/null 2>&1)
  [ -n "$out" ] || return 0
  printf 'CHECK %s\n' "$1"
  while IFS= read -r line; do
    case "$line" in
      BLOCK:*) blocks=$((blocks + 1)); found=1; printf '%s\n' "$line" ;;
      WARN:*) warns=$((warns + 1)); found=1; printf '%s\n' "$line" ;;
      *) printf '    %s\n' "$line" ;;
    esac
  # Not a here-string: bash 3.2 backs one with a temp file, and where writes
  # are refused every finding would be lost.
  done < <(printf '%s\n' "$out")
  if [ "$found" = 0 ]; then
    warns=$((warns + 1))
    echo "WARN: this check printed the lines above but no finding, so it may not have run properly"
  fi
}

run_list() {  # $1 checklist
  local line trimmed heading="" script="" inside=0
  if [ -L "$1" ] || [ ! -f "$1" ] || [ ! -r "$1" ]; then
    block "the checklist ${1##*/} is missing, unreadable or a link"
    return
  fi
  while IFS= read -r line || [ -n "$line" ]; do
    trimmed=${line%"${line##*[![:space:]]}"}
    if [ "$inside" = 1 ]; then
      if [ "$trimmed" = '```' ]; then
        inside=0; run_check "$heading" "$script"
      else
        script+="$line"$'\n'
      fi
    elif [ "$trimmed" = '```bash' ]; then
      inside=1; script=""
    else
      case "$line" in '## '*) heading=${line#'## '} ;; esac
    fi
  done <"$1"
  [ "$inside" = 0 ] || block "the checklist ${1##*/} has a check that never closes ($heading)"
}

if [ "$#" -ne 1 ]; then
  block "the plan check takes one plan path and nothing else (got $# arguments)"
  finish
fi
case "$1" in
  *.md) ;;
  *) block "the plan check reads only a .md plan file (got '$1')"; finish ;;
esac
if [ -L "$1" ] || [ ! -f "$1" ] || [ ! -r "$1" ]; then
  block "the plan check needs a readable plan file, not a link (got '$1')"
  finish
fi
# Absolute, so no check can read the name as an option or an assignment.
PLAN="$(cd "$(dirname -- "$1")" && pwd)/$(basename -- "$1")"
export PLAN

here="$(cd "$(dirname -- "$0")" && pwd)"
PREFLIGHT_DIR="$here"
export PREFLIGHT_DIR
run_list "$here/PREFLIGHT-CHECKLIST.md"
# The other lists cannot stand in for the main one.
[ $((checks + blocks)) -gt 0 ] || block "no check ran from PREFLIGHT-CHECKLIST.md"
for f in "$here"/PREFLIGHT-*.md; do
  [ "$f" = "$here/PREFLIGHT-CHECKLIST.md" ] && continue
  { [ -e "$f" ] || [ -L "$f" ]; } && run_list "$f"
done
finish
