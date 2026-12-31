"""The trial of the cheaper model for builders sent from the person's own
terminals (`docs/agents.md`, *Own-terminal builders: the trial*)."""

import asyncio
import json
import os
import subprocess
import time

import pytest

from dark_army_daemon import builder_trial as bt
from dark_army_daemon import chief, enrollment, origin, paths, session_stats
from dark_army_daemon.agents_poll import AgentRecord
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon
from dark_army_daemon.history import HistoryStore

NOW = 2_000_000_000.0
DAY = 86400.0


def _turns(count, state=None):
    state = bt.align(bt.clean(state), NOW, "three")
    answers = []
    for i in range(count):
        state, model = bt.assign(state, NOW + i, "s1", "toolu_%d" % i, [])
        answers.append(model)
    return state, answers


def test_six_spawns_take_turns_and_the_seventh_is_dearer_and_uncounted():
    state, answers = _turns(7)
    assert answers == ["", "opus", "", "opus", "", "opus", "opus"]
    assert len(state["builds"]) == 6


def test_a_helper_sharing_a_folder_joins_that_build_and_keeps_its_model():
    state = bt.align(bt.clean({}), NOW, "three")
    state, _ = bt.assign(state, NOW, "s1", "toolu_a", ["card-a"])
    state, second = bt.assign(state, NOW, "s1", "toolu_b", ["card-b"])
    state, repair = bt.assign(state, NOW, "s2", "toolu_c", ["card-b"])
    assert (second, repair) == ("opus", "opus")
    assert len(state["builds"]) == 2
    assert state["builds"][1]["spawns"] == ["toolu_b", "toolu_c"]
    for i in range(bt.MAX_SPAWNS):
        state, model = bt.assign(state, NOW, "s1", "more_%d" % i, ["card-b"])
    assert (len(state["builds"][1]["spawns"]), model) == (bt.MAX_SPAWNS, "opus")


def test_a_void_build_gives_its_turn_back():
    state, _ = _turns(2)
    state["builds"][1]["void"] = True
    # A damaged figure never stops the file being read.
    state["builds"][0]["stops"] = float("inf")
    state = bt.clean(state)
    assert state["builds"][0]["stops"] == 0
    state, model = bt.assign(state, NOW, "s1", "toolu_next", [])
    assert model == "opus"


def test_new_review_rules_start_the_six_again_but_keep_a_settled_answer():
    state, _ = _turns(3)
    again = bt.align(state, NOW + DAY, "one")
    assert (again["builds"], again["rules"], again["started_at"]) == (
        [], "one", NOW + DAY)
    settled = dict(state, state="cheaper", card_filed=True)
    assert bt.align(settled, NOW + DAY, "one") == settled


def _build(arm, cost, landed=True, reviews=1, stops=0, closed=True):
    return {"arm": arm, "cost": cost, "landed": landed, "reviews": reviews,
            "stops": stops, "session_id": "s1", "spawns": [arm + str(cost)],
            "at": NOW, "closed_at": NOW if closed else 0}


def _trial(cheap, dear, **kw):
    builds = [_build("cheaper", c, **k) for c, k in cheap]
    builds += [_build("dearer", c, **k) for c, k in dear]
    return bt.clean(dict({"started_at": NOW, "rules": "three",
                          "builds": builds}, **kw))


_OK = [(5, {}), (6, {}), (7, {})]
_DEAR = [(10, {}), (11, {}), (12, {})]


@pytest.mark.parametrize("state, late, verdict, proven_words", [
    (_trial(_OK, _DEAR), 0, ("cheaper", "passed"), True),
    # Passes on the totals, but one cheaper build cost more than a dearer one.
    (_trial([(2, {}), (3, {}), (11, {})], _DEAR), 0,
     ("cheaper", "passed"), False),
    (_trial([(5, {"stops": 1}), (6, {}), (7, {})], _DEAR), 0,
     ("dearer", "more_stops"), True),
    # 29 percent cheaper.
    (_trial([(71, {}), (71, {}), (71, {})],
            [(100, {}), (100, {}), (100, {})]), 0,
     ("dearer", "not_cheaper"), True),
    (_trial([(5, {}), (6, {"landed": False}), (7, {"landed": False})], _DEAR),
     0, ("dearer", "not_landed"), False),
    (_trial([(5, {}), (6, {"reviews": 0}), (7, {"reviews": 0})], _DEAR), 0,
     ("dearer", "no_reviews"), True),
    # Five came in; one was still going at the end date.
    (_trial(_OK[:2] + [(7, {"closed": False})], _DEAR[:2]), 21,
     ("dearer", "too_few"), False),
])
def test_the_verdict_and_the_words_on_its_card(state, late, verdict,
                                               proven_words):
    assert bt.verdict(state, NOW + late * DAY) == verdict
    title, summary, notes = bt.words(
        dict(state, state=verdict[0], reason=verdict[1]))
    first = summary.split(". ")[0]
    assert ("not proven" not in first) == proven_words
    every = (title + summary + notes).replace("not proven", "")
    assert "proven" not in every
    assert notes.startswith("Nothing to build.") and "1 builds" not in notes
    if verdict[1] == "too_few":
        assert "5 of 6 builds came in and 4 of them finished" in summary


def _line(obj):
    return json.dumps(obj) + "\n"


def _helper(folder, agent_id, kind, tool_use_id, prompt, blocks, ts):
    """One helper's two files; `blocks` None is one that never replied."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ("agent-%s.meta.json" % agent_id)).write_text(json.dumps(
        {"agentType": kind, "toolUseId": tool_use_id}))
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))
    path = folder / ("agent-%s.jsonl" % agent_id)
    text = _line({"type": "user", "timestamp": stamp,
                  "message": {"content": prompt}})
    if blocks is not None:
        text += _line({"type": "assistant", "timestamp": stamp,
                       "message": {"content": blocks}})
    path.write_text(text)
    os.utime(path, (ts, ts))


def _handback(message):
    return {"type": "tool_use", "name": "SubagentHandback",
            "input": {"message": message}}


def _commits(subject):
    return [{"type": "tool_use", "name": "Bash",
             "input": {"command": "git commit -qm '%s'" % subject}}]


def test_a_build_is_read_back_from_its_transcripts_and_main(tmp_path,
                                                            monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    at = time.time() - 9 * 3600
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    old = "Polish the gadget before the trial"
    subject = "Teach the gadget to count backwards"
    subprocess.run(["git", "-C", str(repo), "init", "-q", "-b", "main"],
                   check=True, env=env)
    for message, when in ((old, at + 20), (subject, at + 50)):
        subprocess.run(
            ["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m",
             message], check=True,
            env=dict(env, GIT_COMMITTER_DATE="@%d +0000" % when))
    subs = tmp_path / "projects" / "p" / "s1" / "subagents"
    built = "bc-implementer"
    _helper(subs, "aaa", built, "toolu_a", "go", _commits(subject), at + 60)
    _helper(subs, "ccc", built, "toolu_c", "go", _commits(subject), at + 60)
    # Only a commit older than its own spawn: not landed.
    _helper(subs, "ddd", built, "toolu_d", "go", _commits(old), at + 60)
    # Replied, but the ledger holds nothing yet.
    _helper(subs, "eee", built, "toolu_e", "go", _commits(subject), at + 60)
    # Cancelled before any reply.
    _helper(subs, "fff", built, "toolu_f", "go", None, at + 60)
    # A cheaper build that ran on another model.
    _helper(subs, "ggg", built, "toolu_g", "go", _commits(subject), at + 60)
    # One reply, two verdicts: a stop although the last word is a pass. The
    # direct run is named by its branch.
    _helper(subs, "rev", "bc-verifier", "toolu_r",
            "check branch direct/the-cut please",
            [_handback("VERDICT: ITERATE\n| Verdict |\nVERIFY VERDICT: PASS")],
            at + 90)
    store = HistoryStore(tmp_path / "history.db")
    store.connect()
    for agent, model in (("aaa", "claude-sonnet-5-6"),
                         ("ccc", "claude-sonnet-5-6"),
                         ("ddd", "claude-sonnet-5-6"),
                         ("ggg", "claude-opus-5-6")):
        store.add_turn("s1", at + 60, message_id=agent, agent_id=agent,
                       model=model, input_tokens=1_000_000)
    builds = bt.clean({"builds": [
        {"arm": "cheaper", "session_id": "s1", "spawns": ["toolu_" + key],
         "folders": [folder], "at": at + 40 if key == "d" else at}
        for key, folder in (("a", "direct-the-cut"), ("c", "card-c"),
                            ("d", "card-d"), ("e", "card-e"),
                            ("f", "card-f"), ("g", "card-g"))
    ] + [{"arm": "dearer", "session_id": "s9", "spawns": ["toolu_x"],
          "at": at}]})["builds"]
    seen = bt.follow(builds, time.time(), [tmp_path / "projects"],
                     ("-verifier",), str(repo), store.agent_costs, {})
    store.close()
    got = seen.pop("toolu_a")
    assert (got["landed"], got["reviews"], got["stops"]) == (True, 1, 1)
    assert got["cost"] == pytest.approx(2.00) and got["closed_at"] > 0
    # Another build's review is not this one's.
    assert seen.pop("toolu_c")["reviews"] == 0
    # Cancelled, wrong model, never appeared: void. The rest stay open.
    assert seen == {key: {"void": True}
                    for key in ("toolu_f", "toolu_g", "toolu_x")}


def _daemon(tmp_path, monkeypatch, state=None):
    root = tmp_path / "own"
    root.mkdir(exist_ok=True)
    home = enrollment.normalise(str(root))
    monkeypatch.setattr(enrollment, "self_root", lambda: home)
    monkeypatch.setattr(enrollment, "resolve", lambda key: {
        "mine": home, "theirs": "/elsewhere"}.get(key, ""))
    monkeypatch.setattr(session_stats, "CLAUDE_PROJECTS_DIR",
                        tmp_path / "projects")
    if state is not None:
        paths.BUILDER_TRIAL_PATH.write_text(json.dumps(state))
    daemon = BobDaemon()
    daemon._board = BoardStore(tmp_path / "board.db")
    daemon._board.connect()
    monkeypatch.setattr(daemon, "_known_project_roots",
                        lambda: {enrollment.normalise(str(root)), home})
    daemon._session_states["own"] = {}
    daemon._session_states["lead"] = {"origin": origin.stamp("mission")}
    daemon._session_states["card"] = {}
    # A Team tab that lost its stamp is known by its name and folder.
    daemon._session_states["bare"] = {}
    daemon._agent_records["bare"] = AgentRecord(
        session_id="bare", name=chief.DISPLAY_NAME, cwd=home)
    daemon._board_state = {"cards": [
        {"id": "c1", "session_id": "card", "link_state": "live"}]}
    return daemon


def _spawn(sid, key="mine", tool_use_id="toolu_1"):
    return {"event": "builder_spawn", "session_id": sid, "key": key,
            "tool_use_id": tool_use_id, "folders": []}


def test_only_the_persons_own_terminal_is_in_the_trial(tmp_path,
                                                       monkeypatch):
    asyncio.run(_own_terminal_only(_daemon(tmp_path, monkeypatch)))


async def _own_terminal_only(daemon):
    for msg in (_spawn("lead"), _spawn("card"), _spawn("nobody"),
                _spawn("bare"), _spawn("own", key="theirs")):
        assert await daemon._handle_message(msg) == {}
    # Not one of them took a turn (the first turn also answers `{}`).
    assert daemon._builder_trial_state()["builds"] == []
    assert await daemon._handle_message(_spawn("own")) == {}
    second = _spawn("own", tool_use_id="toolu_2")
    assert await daemon._handle_message(second) == {"model": "opus"}


@pytest.mark.parametrize("answer, model", [("cheaper", {}),
                                           ("dearer", {"model": "opus"})])
def test_a_settled_trial_is_followed_and_files_one_card(
        tmp_path, monkeypatch, answer, model):
    asyncio.run(_settled(tmp_path, monkeypatch, answer, model))


async def _settled(tmp_path, monkeypatch, answer, model):
    state = dict(_trial(_OK, _DEAR), state=answer, reason="passed")
    daemon = _daemon(tmp_path, monkeypatch, state)
    assert await daemon._handle_message(_spawn("own")) == model
    sent = []
    monkeypatch.setattr(daemon, "track_event",
                        lambda name, props=None: sent.append(name))
    assert await daemon._builder_trial_look()
    await daemon._builder_trial_look()
    held = json.loads(paths.BUILDER_TRIAL_PATH.read_text())
    assert held["card_filed"] is True
    # A crash between filing the card and noting it: still one card.
    paths.BUILDER_TRIAL_PATH.write_text(
        json.dumps(dict(held, card_filed=False)))
    again = _daemon(tmp_path, monkeypatch)
    monkeypatch.setattr(again, "track_event",
                        lambda name, props=None: sent.append(name))
    await again._builder_trial_look()
    cards = again._board.cards()
    assert [c["column_name"] for c in cards] == ["prep"]
    assert cards[0]["author"] == "dark-army"
    assert sent == ["builder_trial_ended"]
