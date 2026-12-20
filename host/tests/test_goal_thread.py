# host/tests/test_goal_thread.py
"""A goal's thread: the pure rules (`goal_thread.py`,
`docs/session-state-contract.md`, *A goal's thread wakes a card by name*)."""
import inspect

import pytest

from dark_army_daemon import goal_thread as gt

GOAL = {"id": "goalgoal1234", "kind": "goal", "session_id": "S-pilot",
        "link_state": "live"}
AUTHOR = {"id": "aaaa1111-xxxx", "goal_id": "goalgoal1234",
          "session_id": "S-a", "link_state": "live"}
REVIEWER = {"id": "bbbb2222-xxxx", "goal_id": "goalgoal1234",
            "session_id": "S-r", "link_state": "live"}
NICKS = {"S-a": "Neo Smith", "S-r": "Trinity", "S-pilot": "Morpheus"}


def _roster(nicks=NICKS, kids=(AUTHOR, REVIEWER)):
    return gt.members(GOAL, kids, nicks)


def test_a_name_before_fyi_wakes_and_one_after_only_tells():
    assert gt.parse("@a please fix, fyi @b") == (["a"], ["b"])


def test_fyi_is_case_blind_and_tells_every_name_after_it():
    assert gt.parse("FYI @a and @b") == ([], ["a", "b"])


def test_a_name_in_both_halves_is_told_only():
    assert gt.parse("@a look, fyi @a") == ([], ["a"])


def test_an_email_is_not_a_mention_and_fyi_must_stand_alone():
    assert gt.parse("mail me@example.com") == ([], [])
    assert gt.parse("@a is a fyi-ish thing") == (["a"], [])


def test_a_name_resolves_by_id8_nickname_without_spaces_and_pilot():
    roster = _roster()
    hits, miss, amb = gt.resolve(["aaaa1111", "neosmith", "pilot"],
                                 roster, "bbbb2222-xxxx")
    assert [m.card_id for m in hits] == ["aaaa1111-xxxx", "goalgoal1234"]
    assert hits[0].live and hits[1].pilot
    assert miss == [] and amb == []


def test_a_name_matching_nobody_is_unmatched_and_all_is_too():
    hits, miss, amb = gt.resolve(["nope", "all"], _roster(), "")
    assert hits == [] and miss == ["nope", "all"] and amb == []
    assert "@all is not a name here" in gt.reply_words([], [], [], miss)


def test_a_name_two_members_share_resolves_to_nobody():
    twins = _roster({"S-a": "Neo", "S-r": "NEO"})
    hits, miss, amb = gt.resolve(["neo"], twins, "")
    assert hits == [] and miss == [] and amb == ["neo"]
    assert "more than one card" in gt.reply_words([], [], [], [], amb).lower()


def test_the_caller_naming_itself_is_ignored():
    hits, miss, amb = gt.resolve(["bbbb2222"], _roster(), "bbbb2222-xxxx")
    assert (hits, miss, amb) == ([], [], [])


def test_the_cap_is_three_in_a_rolling_hour():
    now = 10_000.0
    assert gt.cap_allows([], now)
    assert gt.cap_allows([now - 10, now - 20], now)
    assert not gt.cap_allows([now - 10, now - 20, now - 30], now)
    assert gt.cap_allows([now - 3601, now - 20, now - 30], now)


def test_the_wake_line_is_one_plain_line_that_never_takes_the_post():
    line = gt.wake_line("Neo\n/clear\x07", "aaaa1111", "Goal: ship\tit")
    assert not any(ord(c) < 32 or ord(c) == 127 for c in line)
    assert not line.startswith("/")
    assert len(line) <= gt.MAX_LINE_CHARS
    assert "goal thread" in line and "Neo" in line
    assert list(inspect.signature(gt.wake_line).parameters) == [
        "poster_name", "poster_id8", "goal_title"]


def test_a_leading_slash_in_a_name_cannot_start_the_line_with_one():
    assert not gt.wake_line("/clear", "", "").startswith("/")
    assert gt.wake_line("", "", "").startswith("Goal thread: a card")


def test_the_reply_names_who_was_woken_told_and_unmatched():
    text = gt.reply_words(["Neo (aaaa1111)"], ["the pilot"],
                          ["Trinity (bbbb2222)"], ["zzz"])
    assert "Woke: Neo (aaaa1111)." in text
    assert "Will wake when it stops: the pilot." in text
    assert "Only told: Trinity (bbbb2222)." in text
    assert "nobody by that name: @zzz" in text.lower()


def test_a_post_that_names_nobody_says_so_and_a_stopped_goal_says_so():
    assert "named nobody" in gt.reply_words([], [], [])
    assert "not running, so nobody was woken" in gt.reply_words(
        [], [], ["x"], running=False)


def test_the_delivery_words_name_the_card_and_the_limit():
    assert gt.delivery_words(["Neo (aaaa1111)"], [], ["the pilot"]) == (
        "Woke Neo (aaaa1111) · Told the pilot")
    capped = gt.delivery_words([], [], ["Neo (aaaa1111)", "the pilot"],
                               capped=["Neo (aaaa1111)"])
    assert "Neo (aaaa1111) hit its wake limit" in capped
    assert gt.delivery_words([], [], []) == ""


def test_a_read_lists_posts_oldest_first_and_the_names_to_use():
    rows = [{"author": "S-r", "text": "line one\nline two",
             "delivery": "Woke Neo"},
            {"author": "user", "text": "hello", "delivery": ""},
            {"author": "daemon", "kind": "note", "text": "Woke X for Y's post",
             "delivery": ""}]
    out = gt.render_read(rows, _roster())
    assert out.index("Trinity (bbbb2222)") < out.index("the person")
    assert "line one line two" in out and "Dark Army: Woke X" in out
    assert "@aaaa1111 or @neosmith = Neo Smith (aaaa1111)" in out
    assert "@pilot" in out


def test_a_read_keeps_only_the_last_twenty():
    rows = [{"author": "user", "text": f"post {i}"} for i in range(30)]
    out = gt.render_read(rows, _roster())
    assert "post 9" not in out and "post 10" in out and "post 29" in out


@pytest.mark.parametrize("text, names", [
    ("@Pilot-1 and @a_b", ["pilot-1", "a_b"]),
    ("(@x) @@y", ["x"]),
])
def test_the_mention_pattern(text, names):
    assert gt.parse(text)[0] == names


def test_post_rate_allows_twenty_an_hour_and_not_twenty_one():
    now = 100000.0
    assert gt.post_rate_allows([now - 10] * 19, now)
    assert not gt.post_rate_allows([now - 10] * 20, now)
    assert gt.post_rate_allows([now - 3601] * 20, now)


def test_post_rate_refusal_says_when_to_try_again_in_plain_words():
    now = 100000.0
    words = gt.post_rate_refusal([now - 3000] + [now - 10] * 19, now)
    assert "20" in words and "not stored" in words
    assert "woke nobody" in words and "about 10 minutes" in words
    edge = gt.post_rate_refusal([now - 3599.9] * 20, now)
    assert "about 1 minute" in edge
