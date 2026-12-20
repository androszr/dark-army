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
