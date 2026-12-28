"""The person's yes to more tests (`daemon_test_limits.py`,
`docs/test-budget.md`): one question in Dark Army's words, one press, one
landing."""
from __future__ import annotations

import json
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from dark_army_daemon import (bearings, board_queue, chief, daemon_test_limits as tl,
                              merges, paths)
from tests.test_chief_queue import _as_bob
from tests.test_mission_control import checkout, daemon  # noqa: F401 — fixtures

BRANCH = "card/1-x"
SAID = "Please raise the test limit for this."
WISH = "host +3 tests +0.42 s on %s as %s because it \u201dguards\u2066 the merge\u00ab" % (
    BRANCH, "a" * 64)


@pytest.fixture
def asked(daemon, monkeypatch, tmp_path):  # noqa: F811
    d, _store = daemon
    _as_bob(d, monkeypatch)
    monkeypatch.setattr(paths, "TEST_LIMITS_PATH", tmp_path / "limits.json")

    async def cards(*_args, **_kw):
        return [{"id": "c1", "worktree_branch": BRANCH,
                 "title": "A \u201dcard\"\u202e"},
                {"id": "c2", "worktree_branch": "card/2-x", "title": "B"}]

    async def typed(*_args, **_kw):
        return True, ""

    monkeypatch.setattr(d, "_board_call", cards)
    monkeypatch.setattr(d, "reply_to_session", typed)
    d.chat = tmp_path / "chief.jsonl"
    monkeypatch.setattr(d, "_chief_waiting_transcript", lambda sid: str(d.chat))
    _typed(d, SAID)
    return d


def _typed(d, text, *, who="user", age=0.0):
    """One record of the Chief Agent's chat, `age` seconds old."""
    at = datetime.fromtimestamp(time.time() - age, timezone.utc).isoformat()
    record = {"type": who, "uuid": f"u{time.monotonic_ns()}", "timestamp": at,
              "message": {"role": who, "content":
                          text if who == "user" else
                          [{"type": "text", "text": text}]}}
    if who == "user":
        record["origin"] = {"kind": "human"}
    with d.chat.open("a") as handle:
        handle.write(json.dumps(record) + "\n")


async def _file(d, wish=WISH, word=SAID, who="bob"):
    return await d._limits_file(who, wish, word)


def _told(d, card="c1", branch=BRANCH):
    return json.loads(d._limits_env(card, branch)[tl.RAISES_ENV])


TIP = "1" * 40
LINE = WISH
FORM = ("Intent: x\nDoor: two-way\nCleanup: none\nSystem recap: r\nRisk: low\n")


def _stop(*lines, cause="over the test limit"):
    return f"VERDICT: STOP \u2014 {cause}\n{FORM}\n" + "\n".join(lines)


def _stopped(tmp_path, answer):
    """A Done card as stored after `answer`, its branch at `TIP`."""
    ref = tmp_path / "repo" / ".git" / "refs" / "heads" / BRANCH
    ref.parent.mkdir(parents=True, exist_ok=True)
    ref.write_text(TIP + "\n")
    rubric = merges.rubric_json(
        merges.parse_rubric(answer)[0], TIP, "",
        limits=tl.stop_wishes(answer, BRANCH))
    return {"id": "c1", "title": "A card", "root": str(tmp_path / "repo"),
            "worktree_branch": BRANCH, "column_name": "done",
            "closed_by": "s1", "review_merge_offered": True,
            "review_verdict": "stop", "review_tip": TIP,
            "review_rubric": rubric}, ref


def _reads(d, monkeypatch, card, word):
    """Every reader of the card agrees on what its stop is waiting for."""
    assert d._limits_stop(card) == word
    seen = dict(card, limits_stop=word) if word else dict(card)
    said = merges.LIMITS_STOP_WORDS.get(word, "the review said STOP")
    approved = word == "approved"
    assert merges.stop_words(seen) == said
    assert board_queue.needs_you_words(seen).startswith(said)
    assert merges.awaits_press(seen) is approved
    assert d._merge_stopped(seen) is not approved
    with monkeypatch.context() as m:
        m.setattr(d, "_chief_session_id", lambda: "")
        assert d._stop_unwatched(seen) is not approved
        assert d._stop_unwatched(card, word) is not approved
    assert d._card_merge_sig(seen) == ("approved" if approved else "stop")
    told = bearings.needs_your_call({}, {}, {}, [seen], [])
    assert [said in row["text"] for row in told] == [True]
    lines, _urgent = chief.diff(
        chief.card_marks([dict(card, review_verdict="")]),
        chief.card_marks([seen]), {}, {})
    head = "only on the test limits" if word else "Review said STOP"
    assert [head in line for line in lines if "Review" in line] == [True]
    assert not merges.one_way_ship(seen) and d._goal_ship_key(seen) == ""
    assert merges.stopped(card)  # the stored row still reads as stopped


@pytest.mark.asyncio
async def test_a_press_lets_exactly_that_change_land_once(asked, monkeypatch,
                                                        tmp_path):
    d = asked
    card, ref = _stopped(tmp_path, _stop(tl.STOP_CAUSE, LINE))
    frames: list = []

    async def publish():
        frames.append(1)

    monkeypatch.setattr(d, "_publish_board", publish)
    _reads(d, monkeypatch, card, "refused")
    assert not (await _file(d, who="l1"))[0]      # a Lead
    assert not (await _file(d, "may I?"))[0]  # his own words
    ok, ident = await _file(d)
    assert ok
    item = d._chief_state()["open_asks"][-1]
    assert item["lane"] == "risky" and item["question"].startswith(
        "Raise the test limit for the main part by 3 tests and 0.42 seconds, "
        "for \u201cA card\u201d?")
    assert item["about"] == (
        f"You wrote: {SAID} The agent's reason: it guards the merge")
    assert not (await _file(d))[0]     # it waits already
    assert _told(d) == []
    _reads(d, monkeypatch, card, "waiting")
    frames.clear()
    assert (await d.chief_queue_answer(ident, option=1))[0]
    assert frames == [1]
    _reads(d, monkeypatch, card, "approved")
    ref.write_text("2" * 40 + "\n")
    _reads(d, monkeypatch, card, "changed")
    ref.unlink()
    _reads(d, monkeypatch, card, "changed")
    for answer, word in (
            (_stop(tl.STOP_CAUSE, LINE, "test budget: panel is over: still owes "
                                      "1 tests and 0.00 s",
                   "test budget: only the person may let it grow: x",
                   "test budget: this branch is older than the limits"),
             "refused"),
            (_stop(tl.STOP_CAUSE, LINE.replace("+3 tests", "+4 tests")), "refused"),
            (_stop(tl.STOP_CAUSE, LINE.replace("a" * 64, "b" * 64)), "refused"),
            (_stop(LINE, cause="the limits and a bug"), ""),
            (_stop(tl.STOP_CAUSE, LINE.replace(BRANCH, "card/2")), ""),
            (_stop(tl.STOP_CAUSE, LINE, "and a bug"), ""),
            (_stop(tl.STOP_CAUSE, LINE, "", tl.STOP_CAUSE), "")):
        other, _ref = _stopped(tmp_path, answer)
        _reads(d, monkeypatch, other, word)
    yes = [{"suite": "host", "cases": 3, "seconds": 0.42, "tests": "a" * 64}]
    assert _told(d) == yes
    assert "alone" in d._train_refusal_sync({"id": "c1"}, {}, ())
    assert _told(d, card="c2") == _told(d, branch="card/2") == []
    # A file written meanwhile is not the person's press; a restart keeps his.
    await d._limits_load()
    assert _told(d) == yes
    paths.TEST_LIMITS_PATH.write_text("{")
    assert _told(d) == yes
    await d._limits_used(BRANCH)
    assert _told(d) == []
    await d._limits_load()
    assert _told(d) == []


@pytest.mark.asyncio
async def test_nothing_but_a_press_on_yes_counts(asked, tmp_path):
    d = asked
    card, _ref = _stopped(tmp_path, _stop(tl.STOP_CAUSE, LINE))
    for answer in ({"option": 2}, {"text": tl.YES}):
        _typed(d, SAID)                  # a no spends the sentence
        _ok, ident = await _file(d)
        assert (await d.chief_queue_answer(ident, **answer))[0]
        assert await _file(d) == (False, chief.RAISE_REFUSAL)
        assert _told(d) == []
        assert d._limits_stop(card) == "refused"
    _typed(d, SAID)
    _ok, ident = await _file(d)
    assert d.chief_ask_dismiss(ident)[0]      # a Dismiss is a no as well
    assert d._limits()[-1]["stage"] == "refused"
    assert await _file(d, word="") == (False, chief.RAISE_REFUSAL)
    assert await _file(d) == (False, chief.RAISE_REFUSAL)
    _typed(d, SAID)
    _ok, ident = await _file(d)
    item = d._chief_state()["open_asks"][-1]
    assert not (await d.chief_queue_answer(ident, option=1, surface="chat"))[0]
    assert (await d._queue_answer_item(item, 1, "", "mac", bulk=True))[0]
    assert _told(d) == []
    rows = [{"stage": "allowed"}, "x", {"suite": [], "stage": "allowed"}]
    assert tl.read_raises({"raises": rows}) == tl.read_raises([]) == []


@pytest.mark.asyncio
async def test_a_branch_with_no_card_is_asked_for_by_its_name(
        asked, checkout, monkeypatch):  # noqa: F811
    d, name = asked, "direct/x"

    def git(*args):
        subprocess.run(["git", "-C", str(checkout), "-c", "user.name=t",
                        "-c", "user.email=t@example.com", *args],
                       check=True, capture_output=True)

    async def ask(branch=name):
        return await _file(d, WISH.replace(BRANCH, branch))

    refused = (False, tl.NO_BRANCH_REFUSAL)
    assert await ask() == refused                   # no repository
    git("init", "-q", "-b", "main")
    git("commit", "-qm", "a", "--allow-empty")
    git("branch", name)
    assert await ask() == refused                   # level with main
    git("switch", "-q", name)
    git("commit", "-qm", "b", "--allow-empty")
    git("branch", "card/2-y")
    for other in ("direct/y", "Direct/x", "direct/x~0", "--all", "main",
                  "card/2-y"):
        assert await ask(other) == refused, other
    ok, ident = await ask()
    assert ok
    item = d._chief_state()["open_asks"][-1]
    assert item["lane"] == "risky" and item["question"].endswith(
        "for the branch \u201cdirect/x\u201d, which has no card?")
    assert item["options"][1]["detail"] == "The branch takes other tests out."
    assert (await d.chief_queue_answer(ident, option=1))[0]
    [row] = json.loads(paths.TEST_LIMITS_PATH.read_text())["raises"]
    assert (row["stage"], row["card"]) == ("allowed", tl.NO_CARD)
    assert _told(d, branch=name) == _told(d, card="", branch=name) == []
    assert not d._limits_yes("")

    # The landing tool finds the yes on the branch, not in a detached folder.
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / "tools"))
    import suite_budget
    monkeypatch.setattr(suite_budget, "RAISES_FILE",
                        str(paths.TEST_LIMITS_PATH))
    monkeypatch.delenv(tl.RAISES_ENV, raising=False)
    assert suite_budget.approvals(checkout) == [row]
    git("switch", "-q", "--detach")
    assert suite_budget.approvals(checkout) == []

    await d._limits_used(BRANCH)                    # another card lands
    await d._limits_load()
    assert d._limits() == [row]
    git("branch", "-f", "main", name)

    async def unread(*_args, **_kw):
        return False, b"", "git failed"

    with monkeypatch.context() as broken:
        broken.setattr(d, "_run_git", unread)
        await d._limits_used(BRANCH)
    assert d._limits() == [row]
    await d._limits_used(BRANCH)
    await d._limits_load()
    assert d._limits() == []


@pytest.mark.asyncio
async def test_a_raise_without_the_persons_words_is_refused(asked, monkeypatch):
    d = asked
    events: list = []
    monkeypatch.setattr(d, "track_event",
                        lambda e, p=None, **kw: events.append((e, p)))
    assert await d._limits_file("bob", WISH) == (False, chief.RAISE_REFUSAL)
    assert await _file(d, word="raise it, I said") == (False, chief.RAISE_REFUSAL)
    assert d._chief_state()["open_asks"] == [] and d._limits() == []
    assert events == [("test_limit_refused", {"via": "filed"})] * 2
    assert d.chief_queue_file("bob", "Raise the test limit by 3?") == (
        False, chief.RAISE_REFUSAL)
    assert d._chief_state()["open_asks"] == []
    assert events[-1] == ("test_limit_refused", {"via": "queue"})


@pytest.mark.asyncio
async def test_the_persons_own_words_open_one_question_and_no_yes(asked):
    d = asked
    d.chat.write_text("")

    async def no(word):
        assert await _file(d, word=word) == (False, chief.RAISE_REFUSAL), word
        assert d._limits() == []

    await no(SAID)                                        # nothing typed
    stop = "Stop asking me to raise the test limit."
    _typed(d, stop)
    await no("raise the test limit")                      # a denial
    _typed(d, "<!-- bob-actions: Raise the test limit -->", who="assistant")
    _typed(d, "Raise the test limit")
    await no("Raise the test limit")                      # a button's text
    _typed(d, "Shall I raise the test limit more?", who="assistant")
    await no("raise the test limit more")                 # his own line
    _typed(d, chief.OWN_ANSWER_HEAD + " raise the test limit now")
    await no("raise the test limit now")                  # Dark Army's line
    _typed(d, "Raise the test limit today.", age=49 * 3600)
    await no("Raise the test limit today")                # too old
    _typed(d, "Raise the test limit for card one.")
    ok, _ident = await _file(d, word="raise the test limit for card one")
    assert ok and [r["stage"] for r in d._limits()] == ["asking"]
    assert _told(d) == []
    other = WISH.replace(BRANCH, "card/2-x")
    assert await _file(d, other, "raise the test limit for card one") == (
        False, chief.RAISE_REFUSAL)                       # a second branch
    assert (await d.chief_queue_answer(_ident, option=1))[0]
    assert len(_told(d)) == 1
    before = d._limits()
    ok, said = await d._limits_file("bob", WISH)
    assert not ok and "already said yes" in said and d._limits() == before


@pytest.mark.asyncio
async def test_a_raise_on_record_before_the_rule_keeps_working(
        asked, monkeypatch):
    d = asked
    ok, ident = await _file(d)
    assert ok
    row = dict(d._limits()[0])
    del row["word"]
    second = dict(row, id="c2row", card="c2", branch="card/2-x",
                  suite="panel", stage="allowed")
    cardless = dict(row, id="nocard", card=tl.NO_CARD, branch="direct/x",
                    stage="allowed")
    paths.TEST_LIMITS_PATH.write_text(
        json.dumps({"v": 1, "raises": [row, second, cardless]}))
    d.__dict__.pop("_limit_raises")
    await d._limits_load()
    assert (await d.chief_queue_answer(ident, option=1))[0]
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / "tools"))
    import suite_budget
    def approved(card, branch):
        monkeypatch.setenv(tl.RAISES_ENV,
                           d._limits_env(card, branch)[tl.RAISES_ENV])
        return [r["suite"] for r in suite_budget.approvals(".")]

    assert approved("c1", BRANCH) == ["host"]
    assert approved("c2", "card/2-x") == ["panel"]
    before = d._limits()
    assert await d._limits_file(
        "bob", WISH.replace("+3 tests", "+9 tests")) == (
            False, chief.RAISE_REFUSAL)
    assert d._limits() == before
    # A question the queue lost is filed again: it was let in once.
    lost = dict(row, stage="asking")
    await d._limits_save([lost])
    d._chief_state()["open_asks"] = []
    ok, again = await d._limits_file("bob", WISH)
    assert ok and again != ident
