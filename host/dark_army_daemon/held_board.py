"""One board's prepared pieces, kept per card.

The daemon replaces the board section whole on every change, and nearly every
change moves one to three cards of about a thousand. So a card's
clock-stripped form and its two serialisations are kept under the card's own
content, and only a card that differs is prepared again. The joined texts are
the ones `json.dumps` gives for the whole board. Nothing for the phone is held
here. Daemon loop only, so there is no lock; the published board must never be
edited in place.
"""

from __future__ import annotations

import json
import marshal
from typing import Callable, Optional


class CardPart:
    """One card's prepared pieces, each made when first asked for."""

    __slots__ = ("card", "_strip", "_stripped", "_news", "_wire")

    def __init__(self, card: dict, strip: Callable):
        self.card = card
        self._strip = strip
        self._stripped = self._news = self._wire = None

    @property
    def stripped(self) -> dict:
        if self._stripped is None:
            self._stripped = self._strip(self.card)
        return self._stripped

    @property
    def news(self) -> str:
        if self._news is None:
            self._news = json.dumps(self.stripped, sort_keys=True)
        return self._news

    @property
    def wire(self) -> str:
        if self._wire is None:
            self._wire = json.dumps(self.card)
        return self._wire


class HeldBoard:
    """The pieces of the last board asked about, one set per `ApiServer`."""

    def __init__(self, strip: Callable):
        self._strip = strip
        self._board = None
        self._parts: Optional[list[CardPart]] = None
        self._held: dict[str, tuple[bytes, CardPart]] = {}

    def parts(self, board) -> Optional[list[CardPart]]:
        """One part per card, in board order; `None` when the board cannot be
        taken apart (no card list, a card without a string id, a repeated id,
        a value that cannot be keyed), and the caller then prepares it whole.
        The same board object is answered without looking at its cards."""
        if board is not self._board or board is None:
            self._parts = self._take_apart(board)
            self._board = board
        return self._parts

    def _take_apart(self, board) -> Optional[list[CardPart]]:
        held, self._held = self._held, {}
        cards = board.get("cards") if isinstance(board, dict) else None
        if not isinstance(cards, list) \
                or not all(isinstance(k, str) for k in board):
            return None
        kept: dict[str, tuple[bytes, CardPart]] = {}
        for card in cards:
            card_id = card.get("id") if isinstance(card, dict) else None
            if not isinstance(card_id, str) or not card_id or card_id in kept:
                return None
            try:
                # Not `==`: True, 1 and 1.0 are equal here and three
                # different texts in JSON. Version 2 writes no back
                # references, so equal content gives equal bytes.
                key = marshal.dumps(card, 2)
            except ValueError:
                return None
            before = held.get(card_id)
            kept[card_id] = before if before is not None and before[0] == key \
                else (key, CardPart(card, self._strip))
        self._held = kept
        return [part for _key, part in kept.values()]


def _list_text(texts) -> str:
    return "[" + ", ".join(texts) + "]"


def news_text(stripped_board: dict, parts: list[CardPart]) -> str:
    """`json.dumps(stripped_board, sort_keys=True)` with `cards` from `parts`."""
    return "{" + ", ".join(
        json.dumps(key) + ": " + (
            _list_text(part.news for part in parts) if key == "cards"
            else json.dumps(stripped_board[key], sort_keys=True))
        for key in sorted(stripped_board)) + "}"


def wire_text(board: dict, parts: list[CardPart]) -> str:
    """`json.dumps(board)` with `cards` from `parts`."""
    return "{" + ", ".join(
        json.dumps(key) + ": " + (
            _list_text(part.wire for part in parts) if key == "cards"
            else json.dumps(value))
        for key, value in board.items()) + "}"
