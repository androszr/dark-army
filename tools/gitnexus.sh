#!/bin/bash
# gitnexus.sh — GitNexus's entry point for any checkout of this repository,
# a card's folder included. A card's folder has no .gitnexus/ of its own, and
# the runner accepts `--repo .` only in the main checkout, so this finds the
# main checkout from the cwd's repository, runs its runner and turns
# `--repo .` into `--repo <main>`. `analyze` stays a main-checkout job.
#
#   bash tools/gitnexus.sh impact <symbol> --direction upstream --repo .
set -u

common="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" || common=""
if [ -z "$common" ] || [ "$(basename "$common")" != ".git" ]; then
    echo "gitnexus.sh: not inside a checkout of this repository" >&2
    exit 2
fi
main="$(dirname "$common")"
runner="$main/.gitnexus/run.cjs"
if [ ! -f "$runner" ]; then
    echo "GitNexus is not set up in $main: run node .gitnexus/run.cjs analyze there (first time: bunx gitnexus@latest analyze)" >&2
    exit 2
fi

args=()
prev=""
for word in "$@"; do
    if [ "$prev" = "--repo" ] && [ "$word" = "." ]; then
        args+=("$main")
    elif [ "$word" = "--repo=." ]; then
        args+=("--repo=$main")
    else
        args+=("$word")
    fi
    prev="$word"
done

if [ "${1:-}" = "analyze" ]; then
    gdir="$(git rev-parse --path-format=absolute --git-dir 2>/dev/null)" || gdir=""
    if [ "$gdir" != "$common" ]; then
        echo "run analyze in the main checkout: $main" >&2
        exit 2
    fi
fi

exec node "$runner" ${args[@]+"${args[@]}"}
