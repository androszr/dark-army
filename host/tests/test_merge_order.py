"""`merge_order`: the one order of the Review & merge line."""
from __future__ import annotations

from dark_army_daemon import merge_order
from dark_army_daemon.merge_order import DAY_SECONDS, Row

NOW = 1_000_000.0


def _order(*rows):
    return merge_order.order(rows, NOW)


def _row(cid, ago=100.0, **kw):
    return Row(cid, since=NOW - ago, **kw)


def test_dark_armys_next_round_goes_before_a_hand_order():
    assert _order(_row("hand", hand=0),
                  _row("again", again=True)) == ["again", "hand"]


def test_a_hand_order_goes_by_place_before_a_days_wait():
    assert _order(_row("old", ago=DAY_SECONDS + 1), _row("second", hand=1),
                  _row("first", hand=0)) == ["first", "second", "old"]


def test_a_days_wait_passes_a_waited_for_card():
    assert _order(_row("popular", waiting=5, priority=99),
                  _row("old", ago=DAY_SECONDS)) == ["old", "popular"]


def test_more_waiting_cards_go_first_then_priority():
    assert _order(_row("a", priority=99), _row("b", waiting=1),
                  _row("c", waiting=2)) == ["c", "b", "a"]
    assert _order(_row("low", priority=1),
                  _row("high", priority=2, ago=1)) == ["high", "low"]


def test_equal_rows_go_by_time_then_id():
    assert _order(_row("late", ago=1), _row("early", ago=50)) \
        == ["early", "late"]
    assert _order(_row("b"), _row("a")) == ["a", "b"]


def test_a_card_never_passes_the_one_it_waits_for():
    assert _order(_row("child", waiting=3, behind=("parent",)),
                  _row("parent"), _row("other", priority=5)) \
        == ["other", "parent", "child"]


def test_a_hand_order_never_puts_a_card_ahead_of_what_it_waits_for():
    assert _order(_row("child", hand=0, behind=("parent",)),
                  _row("parent", hand=1)) == ["parent", "child"]


def test_a_circle_leaves_the_order_as_it_was():
    assert _order(_row("a", priority=2, behind=("b",)),
                  _row("b", priority=1, behind=("a",))) == ["a", "b"]


def test_a_blocker_outside_the_line_holds_nothing_back():
    assert _order(_row("a", behind=("gone",))) == ["a"]


def test_rows_with_no_facts_stand_first_come_first_served():
    assert _order(_row("second", ago=1), _row("first", ago=2)) \
        == ["first", "second"]
