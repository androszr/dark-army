"""`project_pace.py`: one line a day per project on how long a card takes."""
import time

from dark_army_daemon import project_pace as pace

ROOT = "/r/model-trains"
HOUR = 3600.0
#: Finish time (December 2026, local) and build hours of Model Trains' cards.
CARDS = """12 20:12 .20 | 12 20:40 .15 | 12 21:35 .81 | 12 21:57 .20 | 12 22:12 .16 | 12 22:38 .11
13 00:21 .10 | 13 01:05 .15 | 13 01:23 .22 | 13 07:08 .20 | 13 07:24 .18 | 13 08:03 .33
13 09:39 .28 | 13 10:00 .24 | 13 10:11 .10 | 13 11:20 .05 | 13 11:39 .14 | 13 20:59 .06
13 21:04 .08 | 13 21:11 .12 | 13 21:11 .27 | 19 00:35 .08 | 19 00:40 .08 | 19 09:27 8.95
21 09:07 .08 | 24 21:35 1.12 | 24 22:04 .33 | 24 22:48 .66 | 25 00:01 1.08 | 25 00:25 .31
25 02:20 .53 | 25 05:08 2.73 | 25 06:58 1.53 | 25 07:39 .39 | 25 11:09 3.42 | 25 15:20 3.24
25 18:25 1.82 | 25 22:34 3.78 | 26 02:38 3.65 | 26 04:27 1.53 | 26 11:11 6.47 | 26 13:00 1.77
26 16:26 3.43 | 26 17:16 .56 | 26 22:57 5.54 | 27 00:53 1.40 | 27 03:40 2.09 | 27 09:47 5.08
27 12:46 2.98 | 27 12:54 2.04 | 27 15:03 1.84 | 27 15:32 .36 | 28 05:26 3.14 | 28 07:59 16.54
28 10:30 4.47 | 28 10:53 2.03 | 28 17:15 5.67"""


def _at(day, hour, minute=0):
    return time.mktime((2026, 12, day, hour, minute, 0, 0, 0, -1))


def _replay():
    out = []
    for n, entry in enumerate(CARDS.replace("\n", "|").split("|")):
        day, clock, hours = entry.split()
        hh, mm = clock.split(":")
        end = _at(int(day), int(hh), int(mm))
        out.append((f"c{n}", end - float(hours) * HOUR, end))
    return out


def _middle(first, last):
    hours = sorted((e - s) / HOUR for _i, s, e in _replay()
                   if first <= e <= last)
    return len(hours), round(hours[len(hours) // 2], 1)


def _facts(cards, until, spans=None):
    done = [c for c in cards if c[2] <= until]
    return {
        "finished": [{"card_id": i, "root": ROOT, "title": i, "finished_at": e}
                     for i, _s, e in done],
        "attempts": {i: [{"started_at": s, "ended_at": e, "session_id": "s"}]
                     for i, s, e in done},
        "spans": spans or {}}


def _look(cards, now, told=None, rows=(), runs=(), skip=(), spans=None):
    return pace.look(pace.cards_of(_facts(cards, now, spans), set(skip)),
                     {ROOT: "model-trains"}, list(rows), list(runs),
                     told or {}, now)


def _spread(prefix, count, minutes, now, ago):
    """`count` cards of `minutes` each, finished an hour apart, the last one
    `ago` seconds before `now`."""
    ends = [now - ago - HOUR * n for n in range(count)]
    return [(f"{prefix}{n}", e - minutes * 60, e) for n, e in enumerate(ends)]


def test_model_trains_slowing_is_seen_on_27_december():
    told, states, lines = {}, [], []
    for day in (25, 26, 27, 28):
        got = _look(_replay(), _at(day, 17), told)
        told = got["told"]
        states.append(got["states"][ROOT])
        lines.append(got["lines"][0])
    assert states == ["found", "worse", "still", "still"]
    assert "2.0 h for the middle card" in lines[2]
    assert "Slower than usual since 25 December" in lines[2]
    assert "3.1 h for the middle card of 5, usually 1.5 h" in lines[3]
    assert "its coordinating Lead looks into it" in lines[3]
    assert _look(_replay(), _at(27, 17))["states"][ROOT] == "found"
    # The page's two stretches, before the change and after it.
    assert _middle(_at(19, 9), _at(26, 13)) == (19, 1.5)
    assert _middle(_at(26, 16), _at(28, 10, 30)) == (13, 3.0)


def test_when_nothing_can_be_said():
    now = _at(20, 17)
    before = _spread("b", 12, 8, now, 3 * 86400)
    few = _look(_spread("t", 4, 60, now, 60), now)
    assert "4 cards finished in three days: too few cards to say." in few["lines"][0]
    nine = _look(before[:9] + _spread("t", 5, 60, now, 60), now)
    assert "No usual yet." in nine["lines"][0]
    close = _look(before + _spread("t", 5, 12, now, 60), now)
    assert close["states"][ROOT] == "" and not close["say"]
    assert "Slower" not in close["lines"][0]
    assert _look(before, now)["lines"] == []
    told = {ROOT: {"at": now - 2 * 86400, "middle": 5400.0, "owner": "lead"}}
    over = _look(before + _spread("t", 5, 8, now, 60), now, told)
    assert over["say"][0].startswith(
        "\u2713 model-trains builds at its usual pace again: 8 min, usually 8 min.")
    assert over["told"] == {} and over["events"][0]["days"] == 2
    # Slow for so long that the usual rose with it: no recovery is claimed.
    lasting = _look(_spread("b", 12, 170, now, 3 * 86400)
                    + _spread("t", 5, 180, now, 60), now,
                    {ROOT: {**told[ROOT], "usual": 480.0}})
    assert "still slower than it was" in lasting["say"][0]
    assert "now: 3.0 h. Before the slowdown it was 8 min." in lasting["say"][0]
    assert lasting["told"] == {}
    # Not judged for longer than the usual spans: forgotten, so no stale end
    # and a new slowdown is told.
    old = {ROOT: {**told[ROOT], "at": now - 20 * 86400}}
    stale = _look(before + _spread("t", 5, 8, now, 60), now, old)
    assert stale["say"] == [] and stale["told"] == {}
    assert _look(before + _spread("t", 5, 60, now, 60), now,
                 old)["states"][ROOT] == "found"
    today = _spread("t", 5, 60, now, 60)
    assert "of 4" not in _look(today, now)["lines"][0]
    assert "4 cards" in _look(today, now, skip=["t0"])["lines"][0]
    assert "Its checks could not be read." in close["lines"][0]
    rows = [{"id": f"t{n}", "root": ROOT, "at": today[n][2], "check_s": 360.0,
             "runs": 2, "mid_s": 180.0, "merge_s": 0.0} for n in range(5)]
    assert "Its checks could not be read." in _look(
        today, now, rows=rows[:4])["lines"][0]
    read = _look(today, now, rows=rows)["lines"][0]
    assert "Checks took at least 6 min of it (10%)." in read
    assert "Checks: no usual yet." in read
    night = [(i, e - 6 * HOUR, e) for i, _s, e in today]
    spans = {"t0": [{"category": "execution", "utc_start": night[0][2] - 1440,
                     "utc_end": night[0][2]}]}
    stood = _look(night, now, spans=spans)["lines"][0]
    assert "One card stood still for 5.6 h." in stood


def test_what_is_a_check_and_whose_it_is():
    checks = {
        "pnpm play all 04-record 2>&1 | tail",
        "sh -c 'swift build --build-tests'",
        "python3 ../tools/suite_lock.py -- .venv/bin/pytest -q",
        "cd host && FOO=1 .venv/bin/ruff check .",
        "npm run build"}
    others = {"git diff -- scripts/play", "grep -n test x",
              'git commit -m "run pytest"', "cat tests/test_x.py",
              "node server.js", "ls build"}
    assert {c for c in checks | others if pace.is_check(c)} == checks
    now = _at(20, 17)
    cards = _spread("b", 12, 60, now, 3 * 86400) + _spread("t", 5, 180, now, 60)
    rows = [{"id": i, "root": ROOT, "at": e, "check_s": 1000.0, "runs": 1,
             "mid_s": 600.0 if i[0] == "t" else 300.0,
             "merge_s": 600.0 if i[0] == "t" else 0.0} for i, _s, e in cards]
    waited = [{"at": now - 600, "cwd": ROOT + "/.worktrees/a", "wait_s": 20000}]
    assert "the Delivery Agent looks into it" in _look(
        cards, now, runs=waited)["lines"][0]
    merged = _look(cards, now, rows=rows)
    assert "the Delivery Agent looks into it" in merged["lines"][0]
    assert "One check took 2.0 times its usual." in merged["lines"][0]
    assert "target delivery" in merged["say"][0]
    neither = _look(cards, now, rows=[{**r, "merge_s": 0.0} for r in rows],
                    runs=[{**waited[0], "cwd": "/r/other"}])
    assert "its coordinating Lead looks into it" in neither["lines"][0]
    assert "target mission" in neither["say"][0]
