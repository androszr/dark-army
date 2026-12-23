"""The dashboard's processes box (`process_census.py`, `GET /api/processes`):
the parsers, the grouping inside and outside Dark Army, and the deltas."""

from dark_army_daemon import process_census as pc


PS_1 = """\
    1     0  15520  98:55.05 /sbin/launchd
  100     1  40960   0:10.00 /Applications/Dark Army.app/Contents/MacOS/Dark Army
  101   100  20480   0:05.00 /Applications/Dark Army.app/Contents/MacOS/BobPanel
  200     1  10240   0:01.00 /usr/local/bin/claude
  201   200 102400   0:02.00 /opt/homebrew/bin/node
  300     1 512000 1-01:00:00 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome
  301   300 204800   0:30.00 /Applications/Google Chrome.app/Contents/Frameworks/G.framework/Helpers/Google Chrome Helper (Renderer).app/Contents/MacOS/Google Chrome Helper (Renderer)
  400     1   2048   0:00.50 /usr/libexec/logd
"""

PS_2 = """\
    1     0  15520  98:55.05 /sbin/launchd
  100     1  40960   0:10.50 /Applications/Dark Army.app/Contents/MacOS/Dark Army
  101   100  20480   0:05.00 /Applications/Dark Army.app/Contents/MacOS/BobPanel
  200     1  10240   0:01.00 /usr/local/bin/claude
  201   200 102400   0:04.00 /opt/homebrew/bin/node
  202   201   4096   0:01.00 /usr/bin/python3
  300     1 512000 1-01:00:01 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome
  301   300 204800   0:31.00 /Applications/Google Chrome.app/Contents/Frameworks/G.framework/Helpers/Google Chrome Helper (Renderer).app/Contents/MacOS/Google Chrome Helper (Renderer)
  400     1   2048   0:00.50 /usr/libexec/logd
  500     1   1024   0:00.20 /Applications/Dark Army.app/Contents/MacOS/dark-army-pty
"""

IOREG_1 = """\
+-o AGXDeviceUserClient  <class AGXDeviceUserClient>
    {
      "AppUsage" = ({"API"="Metal","accumulatedGPUTime"=1000000000})
      "IOUserClientCreator" = "pid 300, Google Chrome"
    }
+-o AGXDeviceUserClient  <class AGXDeviceUserClient>
    {
      "AppUsage" = ()
      "IOUserClientCreator" = "pid 300, Google Chrome"
    }
"""

IOREG_2 = IOREG_1.replace("=1000000000", "=1500000000")


def test_cpu_time_formats():
    assert pc.parse_cpu_time("0:01.50") == 1.5
    assert pc.parse_cpu_time("98:55.05") == 98 * 60 + 55.05
    assert pc.parse_cpu_time("1:02:03") == 3723
    assert pc.parse_cpu_time("1-00:00:00") == 86400
    assert pc.parse_cpu_time("") is None
    assert pc.parse_cpu_time("x:y") is None


def test_ps_keeps_paths_with_spaces_and_drops_ragged_lines():
    procs = pc.parse_ps(PS_1 + "garbage\n  9 x 1 0:00 /a\n")
    assert procs[100][3] == "/Applications/Dark Army.app/Contents/MacOS/Dark Army"
    assert procs[300][2] == 86400 + 3600
    assert 9 not in procs


def test_gpu_sums_every_client_of_a_pid():
    assert pc.parse_gpu(IOREG_1) == {300: 1000000000}
    assert pc.parse_gpu("") == {}


def test_a_helper_folds_under_its_outermost_app():
    assert pc.app_of(pc.parse_ps(PS_1)[301][3]) == (
        "Google Chrome", "/Applications/Google Chrome.app")
    assert pc.app_of("/usr/libexec/logd") == ("logd", "")


def test_owners_take_the_nearest_root():
    procs = pc.parse_ps(PS_2)
    got = pc.owners(procs, {"s1": 200}, [100])
    assert got[201] == "s1" and got[202] == "s1" and got[200] == "s1"
    assert got[101] == pc.OWN_KEY
    assert 300 not in got and 1 not in got


def _reply():
    return pc.compose(pc.parse_ps(PS_2), pc.parse_ps(PS_1), 1.0,
                      pc.parse_gpu(IOREG_2), pc.parse_gpu(IOREG_1), True,
                      {"s1": 200}, [100], 4, 16384, 8192, 10.0)


def test_groups_inside_and_outside():
    r = _reply()
    by = {(g["kind"], g["key"]): g for g in r["groups"]}
    session = by[("session", "s1")]
    # node 2s over 1s, python born since: 1s
    assert session["cpu"] == 300.0
    assert session["count"] == 3
    assert [p["name"] for p in session["processes"]][:2] == ["node", "python3"]
    own = by[("dark_army", pc.OWN_KEY)]
    assert own["name"] == "Dark Army"
    assert own["count"] == 3            # app, panel, and the pty broker by path
    chrome = by[("app", "Google Chrome")]
    assert chrome["count"] == 2 and chrome["cpu"] == 200.0
    assert chrome["gpu"] == 50.0
    assert chrome["bundle"] == "/Applications/Google Chrome.app"
    assert r["gpu_available"] is True
    assert r["dark_army"]["cpu"] == 370.0   # 300 + 50 + 20 (broker born since)
    assert r["machine_cpu_pct"] == 100.0    # capped at the whole machine


def test_a_reused_pid_never_reads_its_predecessors_time():
    before = pc.parse_ps(PS_1)
    now = dict(before)
    ppid, rss, _, _ = now[400]
    now[400] = (ppid, rss, 0.1, "/usr/bin/other")
    r = pc.compose(now, before, 1.0, {}, {}, False, {}, [], 4, None, None, 0)
    other = next(g for g in r["groups"] if g["key"] == "other")
    assert other["cpu"] == 0.0
    assert other["gpu"] is None and r["gpu_available"] is False


def test_census_takes_a_baseline_then_memoises():
    texts = iter([PS_1, IOREG_1, PS_2, IOREG_2])
    clock = iter([0.0, 0.0, 1.0, 1.5])
    slept = []
    census = pc.ProcessCensus(run=lambda argv: next(texts),
                              clock=lambda: next(clock), sleep=slept.append)
    r = census.read({"s1": 200}, [100])
    assert slept == [pc.BASELINE_WAIT]
    assert r["available"] and r["span_s"] == 1.0
    assert census.read({"s1": 200}, [100]) is r      # inside MIN_INTERVAL


def test_a_failed_ps_is_unavailable():
    census = pc.ProcessCensus(run=lambda argv: None, sleep=lambda s: None)
    assert census.read({}, []) == pc.unavailable()


MB = 1024 * 1024


def _memory_reply(used, mem_of=None, ps=PS_2):
    return pc.compose(pc.parse_ps(ps), {}, 1.0, {}, {}, False, {"s1": 200},
                      [100], 4, 16384, used, 10.0, mem_of=mem_of)


def test_the_two_memory_parts_equal_what_is_used():
    # The programs' resident sizes add up to far more than is used.
    r = _memory_reply(400)
    assert sum(g["ram_mb"] for g in r["groups"]) > 400
    assert r["dark_army"]["ram_mb"] + r["outside"]["ram_mb"] == 400
    assert 0 < r["dark_army"]["ram_mb"] < 400


def test_dark_army_above_what_is_used_is_held_at_it():
    r = _memory_reply(50)
    assert r["dark_army"]["ram_mb"] == 50
    assert r["outside"]["ram_mb"] == 0


def test_an_unknown_used_figure_leaves_the_other_part_unknown():
    r = _memory_reply(None)
    assert r["mem_used_mb"] is None
    assert r["outside"]["ram_mb"] is None
    assert r["dark_army"]["ram_mb"] == sum(
        g["ram_mb"] for g in r["groups"] if g["kind"] != "app")


def test_a_row_takes_the_measure_and_keeps_resident_size_without_one():
    r = _memory_reply(8192, mem_of={201: 30 * MB})
    session = next(g for g in r["groups"] if g["kind"] == "session")
    by_pid = {p["pid"]: p["ram_mb"] for p in session["processes"]}
    assert by_pid[201] == 30       # measured
    assert by_pid[200] == 10       # not measured: resident size


def test_dark_armys_rows_add_up_to_its_share():
    mem_of = {pid: int(1.4 * MB) for pid in pc.parse_ps(PS_2)}
    r = _memory_reply(8192, mem_of=mem_of)
    inside = [g for g in r["groups"] if g["kind"] != "app"]
    assert abs(sum(g["ram_mb"] for g in inside)
               - r["dark_army"]["ram_mb"]) <= len(inside)


def test_census_uses_its_footprint_reader_and_leaves_cpu_and_gpu_alone():
    def census(footprint):
        texts = iter([PS_1, IOREG_1, PS_2, IOREG_2])
        clock = iter([0.0, 0.0, 1.0])
        return pc.ProcessCensus(run=lambda argv: next(texts),
                                clock=lambda: next(clock),
                                sleep=lambda s: None,
                                footprint=footprint).read({"s1": 200}, [100])

    plain = census(lambda pid: None)
    small = census(lambda pid: MB if pid == 201 else None)

    def node(reply):
        return next(p for g in reply["groups"] for p in g["processes"]
                    if p["pid"] == 201)

    assert node(plain)["ram_mb"] == 100 and node(small)["ram_mb"] == 1
    for side in ("dark_army", "outside"):
        assert small[side]["cpu"] == plain[side]["cpu"]
        assert small[side]["gpu"] == plain[side]["gpu"]
