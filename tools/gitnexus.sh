#!/bin/bash
# gitnexus.sh — run GitNexus's CLI from a card folder (a linked worktree) as
# well as from the main checkout.
#
# `.gitnexus/run.cjs` is git-ignored and written by `gitnexus analyze`, so a
# card folder has none, and GitNexus refuses `--repo .` there ("Repository "."
# not found"): its registry holds the main checkout's path. This wrapper picks
# the runner — this checkout's own, else the main checkout's — and, when it
# borrows, turns `--repo .` into the main checkout's absolute path. It never
# changes directory: `detect-changes` diffs the launch folder, so the card's
# own changes are what it sees. Docs: docs/card-worktrees.md, *What a card
# folder borrows from the main checkout*.
#
#   bash tools/gitnexus.sh impact <symbol> --direction upstream --repo .
#   bash tools/gitnexus.sh detect-changes --scope all --repo .
#
# `analyze` and `clean` are refused when borrowing: run from a card folder they
# would index the card's branch, register a second repository and rewrite the
# GitNexus block in CLAUDE.md on the card's branch.
set -u

repo="$(git rev-parse --show-toplevel 2>/dev/null)" || {
    echo "gitnexus.sh: not inside a git checkout" >&2
    exit 2
}
main=""
common="$(git -C "$repo" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)"
case "$common" in
    */.git)
        candidate="${common%/.git}"
        if [ "$(cd -P "$candidate" 2>/dev/null && pwd)" != "$(cd -P "$repo" 2>/dev/null && pwd)" ]; then
            main="$candidate"
        fi
        ;;
esac

if [ -f "$repo/.gitnexus/run.cjs" ]; then
    exec node "$repo/.gitnexus/run.cjs" "$@"
fi
if [ -z "$main" ] || [ ! -f "$main/.gitnexus/run.cjs" ]; then
    echo "gitnexus.sh: no GitNexus runner in this checkout or the main checkout — run \`node .gitnexus/run.cjs analyze\` (or bootstrap with npx/bunx/pnpm dlx) from the main checkout" >&2
    exit 127
fi

# Borrowed mode.
for word in "$@"; do
    case "$word" in
        -*) continue ;;
        analyze|clean)
            echo "gitnexus.sh: rebuild the code map from the main checkout ($main), not a card folder" >&2
            exit 2
            ;;
        *) break ;;
    esac
done

fixed=()
want_value=""
for word in "$@"; do
    if [ -n "$want_value" ]; then
        want_value=""
        case "$word" in .|./) fixed+=("$main"); continue ;; esac
        fixed+=("$word")
        continue
    fi
    case "$word" in
        --repo) want_value=1; fixed+=("$word") ;;
        --repo=.|--repo=./) fixed+=("--repo=$main") ;;
        *) fixed+=("$word") ;;
    esac
done
if [ "${#fixed[@]}" -eq 0 ]; then
    exec node "$main/.gitnexus/run.cjs"
fi
exec node "$main/.gitnexus/run.cjs" "${fixed[@]}"
