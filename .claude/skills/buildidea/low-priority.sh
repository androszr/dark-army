#!/bin/bash
# low-priority.sh — run a command at low CPU priority so the person's
# foreground keeps the Mac. The one place the priority policy is spelled:
# gate.sh runs every agent gate through it, and the verifier's suite rows name
# it. CI never runs it (`.github/workflows/` calls pytest and swift directly).
#
#   low-priority.sh <cmd…>             exec the command at niceness 10, or at
#                                      the caller's own when already lower
#   SHIP_PRIORITY=normal low-priority.sh <cmd…>
#                                      exec it unchanged — a person's switch
#                                      for a run they are waiting on; an agent
#                                      never sets it
#
# Chosen by measurement: docs/machine-load.md, *Agent suites at low priority*.
# A missing command exits 127 here, because gate.sh's OPERATOR rule keys on it.
set -u

if [ $# -eq 0 ]; then
    echo "usage: low-priority.sh <cmd…>   (SHIP_PRIORITY=low|normal)" >&2
    exit 2
fi
case "${SHIP_PRIORITY:-low}" in
    low | normal) ;;
    *)
        echo "low-priority.sh: SHIP_PRIORITY must be low or normal, not '${SHIP_PRIORITY}'" >&2
        exit 2
        ;;
esac
if ! command -v -- "$1" > /dev/null 2>&1; then
    echo "low-priority.sh: $1: command not found" >&2
    exit 127
fi
if [ "${SHIP_PRIORITY:-low}" = "normal" ]; then
    exec "$@"
fi
# Low priority is niceness 10, never deeper: a second `nice -n 10` reached
# 20, where every worker starves and os.nice(0) raises EPERM.
current="$(ps -o nice= -p $$ 2>/dev/null | tr -d ' ')"
case "$current" in ''|*[!0-9-]*) current=0 ;; esac
[ "$current" -ge 10 ] && exec "$@"
exec nice -n "$((10 - current))" "$@"
