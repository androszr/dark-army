"""The one order of the Review & merge line, pure
(`docs/card-worktrees.md`, *Review and merge*).

Dark Army's own next round first; then the order a Lead set by hand; then a
card that has waited a whole day; then the card most unfinished cards wait
for, the higher priority and the longer wait. Last, no card stands ahead of
one it depends on, whatever put it there. The line, the landing order and the
numbers on the cards all read this.
"""

from __future__ import annotations

from dataclasses import dataclass

#: A card in the line this long goes ahead of count and priority.
DAY_SECONDS = 86_400


@dataclass(frozen=True)
class Row:
    """One card in the line: when it joined, whether it is Dark Army's own
    next round, its place in a hand order, how many unfinished cards wait for
    it, its priority and the cards it depends on."""

    id: str
    since: float = 0.0
    again: bool = False
    hand: "int | None" = None
    waiting: int = 0
    priority: int = 0
    behind: tuple = ()


def _rank(row: Row, now: float) -> tuple:
    if row.again:
        return (0, 0, 0, row.since, row.id)
    if row.hand is not None:
        return (1, row.hand, 0, row.since, row.id)
    if now - row.since >= DAY_SECONDS:
        return (2, 0, 0, row.since, row.id)
    return (3, -row.waiting, -row.priority, row.since, row.id)


def order(rows, now: float) -> list:
    """The ids of `rows`, first to land first. A card named in another row's
    `behind` stands ahead of it; in a circle the ranked order is left as it
    was. An id in `behind` that is not in the line holds nothing back."""
    left = sorted(rows, key=lambda row: _rank(row, now))
    ids = {row.id for row in left}
    placed: set = set()
    found: list = []
    while left:
        for n, row in enumerate(left):
            if all(other not in ids or other in placed or other == row.id
                   for other in row.behind):
                break
        else:
            n = 0  # a circle
        row = left.pop(n)
        placed.add(row.id)
        found.append(row.id)
    return found
