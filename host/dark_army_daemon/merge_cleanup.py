"""The Prep card a landed merge files when its review said cleanup is needed.

Pure: dicts in, dicts out. It runs nothing and opens nothing. The daemon
(`daemon_board._schedule_cleanup_card`) calls `cleanup_fields` once a merge
has landed and hands the result to `create_card`. The contract is
`docs/card-worktrees.md`, *A merge that leaves something to delete files one
Prep card*.

The reviewed version is read exactly as `merges.merge_body` reads it for the
merge commit's trailers (a SHIP or STOP verdict, current against the branch
tip, a rubric stored for that same tip), so the card and the commit message
cannot disagree about whether cleanup was needed. The `create_token` is the
dedup: one card per (origin card, reviewed tip), across a retried press and a
restart, because `BoardStore.create` returns the first card for a repeated
token. A card the building run already filed itself (`already_waiting`) is
the second guard, the house `Cleanup:` shape every implement run is told to
file (`board_workflow.cleanup_ready_refusal`).
"""

from __future__ import annotations

from . import attachments, board, board_workflow, card_source, merges

CLEANUP_TOKEN_PREFIX = "cleanup-"

CLEANUP_STAGES = ("bc-planner",)

CLEANUP_TITLE = "Cleanup: {0}"

#: The first line of the card's instructions, the shape
#: `board_workflow.READY_WHEN_RE` accepts: a command in backticks and what it
#: should print. The daemon cannot know more than that the change is on the
#: main line.
READY_WHEN = ("Ready when: `git merge-base --is-ancestor {tip} {trunk}` "
              "exits 0 (the change that asked for this is on {trunk})")

CLEANUP_SUMMARY = ("The review of «{0}» said this is left to delete once it "
                   "merged: {1}")

CLEANUP_CLOSING = ("Plan the removal of exactly what is named above, and "
                   "nothing else. Dark Army filed this card after the merge; "
                   "it starts nothing by itself.")

DEFAULT_TRUNK = "main"


def cleanup_token(card_id, review_tip) -> str:
    """`cleanup-<id[:16]>-<tip[:12]>`, or `""` when that is not a legal token."""
    token = (f"{CLEANUP_TOKEN_PREFIX}{str(card_id or '')[:16]}-"
             f"{str(review_tip or '')[:12]}").lower()
    return token if attachments.folder_name_ok(token) else ""


def _rubric(card, branch_tip) -> dict:
    if not isinstance(card, dict):
        return {}
    verdict = str(card.get("review_verdict") or "")
    tip = str(card.get("review_tip") or "")
    if verdict not in ("ship", "stop") \
            or not merges.review_current(tip, branch_tip):
        return {}
    return merges.load_rubric(card.get("review_rubric"), tip)


def what_to_delete(card, branch_tip) -> str:
    """The reviewer's words on what is left to delete, or `""` when the
    review is absent, stale, or did not say `Cleanup: needed`."""
    rubric = _rubric(card, branch_tip)
    if not rubric or rubric.get("cleanup") != "needed":
        return ""
    return merges.public_text(rubric.get("delete"))


def door_of(card) -> str:
    """`two-way`, `one-way` or `""` from the stored rubric."""
    if not isinstance(card, dict):
        return ""
    tip = str(card.get("review_tip") or "")
    rubric = merges.load_rubric(card.get("review_rubric"), tip)
    door = str(rubric.get("door") or "") if rubric else ""
    return door if door in ("one-way", "two-way") else ""


def _clamp(text: str, limit: int) -> str:
    if len(text) > limit:
        return text[:max(limit - 1, 0)].rstrip() + "…"
    return text


def cleanup_fields(card, branch_tip, merge_tip: str = "",
                   trunk: str = "") -> dict:
    """The `create_card` fields for the cleanup card, or `{}` when none is due."""
    delete = what_to_delete(card, branch_tip)
    if not delete:
        return {}
    cid = str(card.get("id") or "")
    review_tip = str(card.get("review_tip") or "")
    token = cleanup_token(cid, review_tip)
    if not token:
        return {}
    name = " ".join(str(card.get("title") or "").split()) or cid[:8]
    trunk_name = merges.public_text(trunk, 80).replace("`", "'") \
        or DEFAULT_TRUNK
    title = _clamp(CLEANUP_TITLE.format(delete), board.MAX_TITLE_CHARS)
    summary = _clamp(CLEANUP_SUMMARY.format(name, delete),
                     board.MAX_SUMMARY_CHARS)
    if merge_tip:
        merge_line = f"Merge: {merges.public_text(merge_tip, 64)} on {trunk_name}"
    else:
        merge_line = (f"The branch was already part of {trunk_name} "
                      f"(reviewed tip {review_tip})")
    lead = READY_WHEN.format(tip=review_tip[:12], trunk=trunk_name)
    tail = "\n".join([
        "",
        f"What to delete: {delete}",
        f"Origin card: {cid} — {name}",
        merge_line,
        "",
        CLEANUP_CLOSING,
    ])
    # Clamped from the tail, so the first line is never cut.
    tail = _clamp(tail, max(board.MAX_PROMPT_CHARS - len(lead), 0))
    return {
        "title": title,
        "summary": summary,
        "prompt": lead + tail,
        "column_name": "prep",
        "project": str(card.get("project") or ""),
        "root": str(card.get("root") or ""),
        "area": str(card.get("area") or ""),
        "tool": str(card.get("tool") or ""),
        "kind": "",
        "workflow": list(CLEANUP_STAGES),
        "author": card_source.AUTHOR_DARK_ARMY,
        "create_token": token,
    }


def already_waiting(origin, cards, title) -> str:
    """`"run_filed"` when a `Cleanup:` card the origin's own run filed exists
    on its project (any column: a finished one still counts), `"same_title"`
    when a card not in Done already carries exactly `title`, else `""`. Pure."""
    origin = origin if isinstance(origin, dict) else {}
    oid = str(origin.get("id") or "")
    root = str(origin.get("root") or "")
    sessions = {str(origin.get(key) or "")
                for key in ("session_id", "manual_session_id")} - {""}
    same_title = False
    for card in cards or ():
        if not isinstance(card, dict) or str(card.get("root") or "") != root \
                or str(card.get("id") or "") == oid:
            continue
        ctitle = str(card.get("title") or "")
        author = str(card.get("author") or "")
        if board_workflow.CLEANUP_TITLE_RE.match(ctitle) \
                and author and author in sessions:
            return "run_filed"
        if ctitle == title and str(card.get("column_name") or "") != "done":
            same_title = True
    return "same_title" if same_title else ""
