"""Fixtures every host test runs under, most of them autouse."""

import os
import sys
import tempfile

# --- the run's own temporary folder (docs/machine-load.md) -------------------
# Before any `dark_army_*` import: a pytest run outside the queue gets a small
# temporary folder of its own, removed at the end; one inside reuses the outer
# run's. `test_run_tmp.py` copies this block into a throwaway project.
import atexit
import importlib.util
import subprocess
import types


def _load_run_tmp():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        os.pardir, os.pardir, "tools", "run_tmp.py")
    spec = importlib.util.spec_from_file_location("dark_army_run_tmp", path)
    module = importlib.util.module_from_spec(spec)
    wrote = sys.dont_write_bytecode
    sys.dont_write_bytecode = True  # the redirect below is not set yet
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = wrote
    return module


_run_tmp = _load_run_tmp()


def _start_prune(store):
    """Once a day, beside the run: drop the bytecode of folders that are gone
    (`tools/pycache_prune.py`). Never the reason a run fails."""
    try:
        subprocess.Popen(
            ["/usr/bin/nice", "-n", "15", sys.executable, "-I", os.path.join(
                os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir,
                "tools", "pycache_prune.py"), store],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


# Bytecode for anything a test imports goes to a temp folder, never beside the
# source. Tests load the agent pack's shunt wrappers straight from the vendored
# template (`test_work_record._wrapper_module`), and a `__pycache__` left there
# carries this checkout's absolute path — which `test_agent_pack_contract`
# then finds in the vendored tree. Set before the imports below, and from the
# shared folder: from the run's own, every run would compile from cold.
if not sys.pycache_prefix:
    sys.pycache_prefix = os.path.join(_run_tmp.shared(),
                                      "dark-army-tests-pycache")
    if not os.environ.get("PYTEST_XDIST_WORKER"):
        _start_prune(sys.pycache_prefix)

_run_folder = None if _run_tmp.inherited() else _run_tmp.make()
if _run_folder is not None:
    os.environ.update(_run_folder.env())
    tempfile.tempdir = _run_folder.path  # pytest's capture cached the old one
    atexit.register(_run_folder.remove)
# --- end of the run's own folder ---------------------------------------------

# A suite started inside a terminal Dark Army hosts inherits the live hook
# door's address, and every client reads it as its one address — at import
# (`socket_server.HOOK_SOCK_PATH`, `channel_server.DAEMON_SOCKET`) and in
# every script a test runs. Dropped before any `dark_army_*` module is
# imported, so no test payload can reach the running daemon; the autouse
# fixture below keeps a test that sets it from leaking into the next.
os.environ.pop("DARK_ARMY_HOOK_SOCKET", None)
# The CPU ledger patches `subprocess.Popen` and starts a thread; a daemon a
# test runs never measures (`cpu_watch.py`, test_cpu_watch.py drives it).
os.environ["DARK_ARMY_CPU_WATCH"] = "0"

import pytest  # noqa: E402 — after the bytecode redirect above, on purpose

# Before the first `dark_army_*` import: stop a run whose daemon was imported
# early (its state folder is the real one), fence this process and its
# children against writing that folder.
from tests import state_fence  # noqa: E402

state_fence.check_start()
os.environ[state_fence.FENCE_ENV] = "1"
state_fence.install()

import dark_army_daemon.plain_prompts as plain_prompts  # noqa: E402
import dark_army_daemon.session_store as session_store
import dark_army_daemon.subprocess_env as subprocess_env  # noqa: E402

# The suite finds `node`, `swiftc` and friends from any shell, a terminal
# Dark Army opened with the bare launchd PATH included.
subprocess_env.adopt_login_path()
import dark_army_daemon.grok_roster as grok_roster
import dark_army_daemon.grok_billing as grok_billing
import dark_army_daemon.claude_usage as claude_usage
import dark_army_daemon.identity as identity
import dark_army_daemon.codex_rollouts as codex_rollouts
import dark_army_daemon.machine_vitals as machine_vitals
import dark_army_daemon.power_source as power_source
import dark_army_daemon.usage_hold as usage_hold
import dark_army_daemon.enrollment as enrollment
import dark_army_daemon.paths as paths
import dark_army_daemon.subprocess_env as subprocess_env
import dark_army_daemon.terminal_app as terminal_app  # noqa: E402

#: The real `terminal_app.end_tty_processes`, kept for its own unit tests.
REAL_END_TTY_PROCESSES = terminal_app.end_tty_processes
REAL_PROJECT_TTYS = terminal_app.project_ttys
import dark_army_daemon.daemon as _daemon_mod  # noqa: E402
import dark_army_daemon.devices as devices  # noqa: E402
import dark_army_daemon.relay as relay  # noqa: E402
REAL_PID_IS_SESSION_NOW = _daemon_mod._pid_is_session_now


@pytest.fixture(autouse=True)
def _real_state_untouched():
    """A refused write is red even when the code swallowed it or it happened
    on a background thread. Counted from the last one reported, so one between
    two tests fails the next."""
    yield
    fresh = state_fence.REFUSED[state_fence.accounted:]
    state_fence.accounted = len(state_fence.REFUSED)
    if fresh:
        pytest.fail(f"wrote at the real state folder (refused): {fresh}",
                    pytrace=False)


def pytest_sessionfinish(session, exitstatus):
    """A refusal after the last test still fails the run."""
    fresh = state_fence.REFUSED[state_fence.accounted:]
    if not fresh:
        return
    output = getattr(session.config, "workeroutput", None)
    if output is not None:  # an xdist worker: the controller fails the run
        output["state_fence"] = [list(row) for row in fresh]
    print(f"\nwrote at the real state folder (refused): {fresh}")
    session.exitstatus = 1


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node, error):
    rows = (getattr(node, "workeroutput", None) or {}).get("state_fence")
    state_fence.REFUSED.extend(tuple(row) for row in rows or [])


@pytest.fixture
def enforce_relay_address(monkeypatch):
    """The shipped address rule: the loopback test seam off."""
    monkeypatch.setattr(relay, "ALLOW_LOOPBACK", False)


@pytest.fixture(autouse=True)
def _no_real_system_log(monkeypatch):
    """No test reads this Mac's system log; the stop record's reader gets no
    tool to run (`broker_stop.LOG_TOOL`)."""
    from dark_army_daemon import broker_stop
    monkeypatch.setattr(broker_stop, "LOG_TOOL", "")


@pytest.fixture(autouse=True)
def _no_real_screen_or_names(monkeypatch):
    """Two questions a testing Mac can answer slowly or never: how long the
    person at the screen has been idle (Quartz waits for a signed-in screen;
    `test_buzz_ledger.py` puts the real one back) and this Mac's full network
    name (`http.server` asks at every bind, 35 s with no name service)."""
    import socket

    from dark_army_daemon import buzz_ledger
    monkeypatch.setattr(buzz_ledger, "mac_idle_seconds", lambda: None)
    monkeypatch.setattr(socket, "getfqdn", lambda name="": name or "localhost")


@pytest.fixture(autouse=True)
def _no_real_fleet_load(monkeypatch):
    """The load ceiling reads this machine's processes; a test's daemon
    never does, so the gate stays unknown (and open) unless a test hands
    `fleet_load` a stand-in psutil (test_load_ceiling.py)."""
    from dark_army_daemon import fleet_load
    monkeypatch.setattr(fleet_load, "psutil", None)


@pytest.fixture(autouse=True)
def _no_real_footprints(monkeypatch):
    """A test's made-up pid (7, 100) may be a real process on this Mac; no
    test reads its footprint. The reader's own tests hand it a fake library
    (`test_process_memory.py`)."""
    from dark_army_daemon import process_memory
    monkeypatch.setattr(process_memory, "read_footprint",
                        lambda pid, lib=None: None)


@pytest.fixture(autouse=True)
def _no_typed_lines_carried_over():
    """`typed_line.RECORDS` and `session_io`'s watch are module-wide, as one
    daemon's are; no test inherits another's."""
    from dark_army_daemon import session_io, typed_line
    typed_line.RECORDS.clear()
    session_io.set_watch(None)
    yield
    typed_line.RECORDS.clear()
    session_io.set_watch(None)


@pytest.fixture(autouse=True)
def _projects_carry_the_pack(monkeypatch):
    """A test's project folder stands for one with the agent pack, so a run's
    orders name its skills. A test of the
    written-out orders puts the real look back."""
    monkeypatch.setattr(plain_prompts, "has_skill", lambda *_a: True)
    # `proof.py before` lays this file over older code, which may lack it.
    monkeypatch.setattr(plain_prompts, "has_good_tests", lambda *_a: True,
                        raising=False)


@pytest.fixture(autouse=True)
def _no_real_sensors(monkeypatch):
    """A test's daemon never opens this Mac's `AppleSMC`; the reader's own
    tests hand it a fake transport (`test_machine_sensors.py`)."""
    from dark_army_daemon import machine_sensors
    monkeypatch.setattr(machine_sensors._IOKitTransport, "call",
                        lambda self, request: None)


@pytest.fixture(autouse=True)
def _no_real_magpie(monkeypatch, tmp_path_factory):
    """The daemon looks for Magpie and reads its history; a test never sees
    this Mac's Magpie or its `~/Library` folder (`test_magpie_phone.py` puts
    a fake one in place)."""
    from dark_army_daemon import magpie_bridge, paths
    nowhere = tmp_path_factory.getbasetemp() / "no-magpie"
    # The saved sends: a fresh file per test, never `~/.dark-army`.
    monkeypatch.setattr(paths, "MAGPIE_SENDS_PATH",
                        tmp_path_factory.mktemp("magpie") / "magpie-sends.json")
    monkeypatch.setattr(magpie_bridge, "app_candidates",
                        lambda home=None: [])
    monkeypatch.setattr(magpie_bridge, "HISTORY_PATH",
                        nowhere / "app-history.json")
    monkeypatch.setattr(magpie_bridge, "INBOX_DIR", nowhere / "inbox")


@pytest.fixture(autouse=True)
def _no_card_grace(monkeypatch):
    """A Stop's card waits `CARD_GRACE_SECONDS` for the session to carry on
    (`daemon._defer_card`). The suite's tests read the card straight after
    the hook, so the wait is off; `test_card_grace.py` puts it back."""
    import dark_army_daemon.daemon as daemon_mod
    monkeypatch.setattr(daemon_mod, "CARD_GRACE_SECONDS", 0.0)


@pytest.fixture(autouse=True)
def _never_signal_a_real_terminal(monkeypatch):
    """Close ends every process on a tab's tty before closing it; a test tty
    such as `/dev/ttys007` may be a real tab on this Mac. No test signals a
    real process, and no test sees this machine's Terminal tabs as a project's."""
    monkeypatch.setattr(terminal_app, "end_tty_processes", lambda tty: 0)
    monkeypatch.setattr(terminal_app, "project_ttys", lambda root: [])


@pytest.fixture(autouse=True)
def _test_pids_are_sessions(monkeypatch):
    """A test's made-up session pid (4242) is not a live claude process on
    this Mac, so the close path's press-time identity check
    (`daemon._pid_is_session_now`) would refuse every close. Tests about that
    check put the real one back with `real_pid_is_session_now`."""
    import dark_army_daemon.daemon as daemon_mod
    monkeypatch.setattr(daemon_mod, "_pid_is_session_now",
                        lambda pid, provider=None: True)


@pytest.fixture
def real_pid_is_session_now(monkeypatch):
    """The real `daemon._pid_is_session_now`, for the tests about it."""
    import dark_army_daemon.daemon as daemon_mod
    monkeypatch.setattr(daemon_mod, "_pid_is_session_now", REAL_PID_IS_SESSION_NOW)
    return REAL_PID_IS_SESSION_NOW


@pytest.fixture
def real_end_tty_processes():
    """The real `terminal_app.end_tty_processes`, for its own unit tests."""
    return REAL_END_TTY_PROCESSES


@pytest.fixture
def real_project_ttys():
    """The real `terminal_app.project_ttys`, for its own unit tests."""
    return REAL_PROJECT_TTYS

#: The real gate, captured before any fixture replaces it. `enforce_enrolment`
#: puts these back for a test that is *about* the gate.
_REAL_RESOLVE = enrollment.resolve
_REAL_ROOT_ENROLLED = enrollment.root_enrolled


@pytest.fixture(autouse=True)
def _no_live_hook_socket(monkeypatch):
    """No test inherits an address for the live hook door."""
    monkeypatch.delenv("DARK_ARMY_HOOK_SOCKET", raising=False)


@pytest.fixture(autouse=True)
def _no_live_reattach(monkeypatch):
    """A channel re-announces itself before every tool call, and with no
    address it dials the default hook socket in the real home folder — the
    live daemon — carrying the session id this terminal's environment holds.
    On 21 Dec 2026 a suite run that way made a test's port claim the
    developer's own session. Off in every test; `test_channel_reattach.py`
    drives the real method against a socket of its own."""
    import dark_army_daemon.channel_server as channel_server
    monkeypatch.setattr(channel_server.ChannelServer, "reattach",
                        lambda self: False)


@pytest.fixture(autouse=True)
def _no_machine_login_path(monkeypatch, tmp_path_factory):
    """`clean_env` appends this Mac's `/etc/paths` entries to PATH. Tests see
    an empty login path unless they set one, so a comparison of a child's
    environment is the same on every machine and in CI."""
    nowhere = tmp_path_factory.getbasetemp() / "no-login-path"
    monkeypatch.setattr(subprocess_env, "PATHS_FILE", str(nowhere / "paths"))
    monkeypatch.setattr(subprocess_env, "PATHS_DIR", str(nowhere / "paths.d"))
    # Nor does a hosted terminal run this machine's `~/.zshrc`.
    monkeypatch.setattr(subprocess_env, "USER_SHELL_ENV", False)


@pytest.fixture(autouse=True)
def _isolate_sessions(tmp_path, monkeypatch, request):
    """Each test persists sessions into its own temp folder, never the
    machine's state folder, and the live rosters below read empty paths."""
    own_file = tmp_path.joinpath("sessions.json")
    monkeypatch.setattr(session_store, "SESSIONS_PATH", own_file)
    # The away path's two stores, read at call time: a test that forgets its
    # own redirect (the three that imported the relay fixtures without their
    # `store`) writes here.
    monkeypatch.setattr(paths, "RELAY_PATH", tmp_path / "relay.json")
    monkeypatch.setattr(paths, "DEVICES_PATH", tmp_path / "devices.json")
    monkeypatch.setattr(relay, "ALLOW_LOOPBACK", True)
    # The off-machine copy (offsite.py): no test may read this Mac's remote
    # database connection string, so no test can reach the server.
    monkeypatch.setattr(paths, "OFFSITE_ENV_PATH", tmp_path / "offsite.env")
    monkeypatch.setattr(paths, "OFFSITE_STATE_PATH",
                        tmp_path / "offsite-state.json")
    # The dashboard's last spend figure (`spend_today.remember`).
    monkeypatch.setattr(paths, "SPEND_LAST_PATH",
                        tmp_path / "spend-last.json", raising=False)
    relay.reset()
    devices.invalidate()
    request.addfinalizer(relay.reset)
    request.addfinalizer(devices.invalidate)
    # Review & merge in flight is saved on every agents push and at shutdown.
    monkeypatch.setattr(paths, "REVIEW_MERGE_STATE_PATH",
                        tmp_path / "review-merge.json")
    # Grok's live roster lives in the user's home; a test that calls
    # _reconciled_categories must not pick up the machine's real sessions.
    monkeypatch.setattr(grok_roster, "ACTIVE_SESSIONS_PATH", tmp_path / "grok-active.json")
    monkeypatch.setattr(grok_roster, "SESSIONS_DIR", tmp_path / "grok-sessions")
    # Codex's journals are also a live roster. Never let a developer's active
    # threads leak into snapshot assertions.
    monkeypatch.setattr(codex_rollouts, "SESSIONS_DIR", tmp_path / "codex-sessions")
    codex_rollouts._CACHE.clear()
    # The shared process reading is module memory: a test's stubbed
    # `_process_snapshot` must never serve another test from the memo.
    monkeypatch.setattr(codex_rollouts, "_PROCESS_SNAPSHOT", None)
    monkeypatch.setattr(codex_rollouts, "_LAST_ROOT_IDS", frozenset())
    monkeypatch.setattr(codex_rollouts, "_HELD_MEMO", None)
    monkeypatch.setattr(codex_rollouts, "_CLASSIFIED", None)
    # Billing hits grok.com with the user's session token. Tests never should.
    monkeypatch.setattr(grok_billing, "AUTH_PATH", tmp_path / "no-grok-auth.json")
    grok_billing.reset_cache()
    # Last-known usage chips. A test that fetches a Grok figure would otherwise
    # write the developer's real ~/.dark-army/usage-last.json.
    monkeypatch.setattr(usage_hold, "USAGE_HOLD_PATH", tmp_path / "usage-last.json")
    # Nicknames. `BobDaemon()` builds its own IdentityStore, and dozens of tests
    # build a daemon — so a plain `pytest` was rewriting the live
    # ~/.dark-army/identities.json with its fixtures. Watched on a running
    # fleet: the real map went to {} for six seconds, then {"s1": "Cipher"},
    # then {"a": "Hex", "b": "Vex"}. Nothing renames on screen (the
    # daemon holds its own copy in memory) — the damage lands at the next
    # restart, which adopts whatever the last test left behind.
    monkeypatch.setattr(identity, "IDENTITY_PATH", tmp_path / "identities.json")
    # Review runs' records and folders (review_run.py): a BobDaemon loads the
    # records in __init__ and a run writes its folder, so neither may reach
    # the machine's ~/.dark-army.
    monkeypatch.setattr(paths, "REVIEW_RUNS_PATH", tmp_path / "review-runs.json")
    monkeypatch.setattr(paths, "REVIEW_RUNS_DIR", tmp_path / "review-runs")
    # Versioned deploys (releases.py): a finished deploy run records here.
    monkeypatch.setattr(paths, "RELEASES_PATH", tmp_path / "releases.json")
    # The other Claude accounts' remembered readings and the per-folder
    # channel signatures (docs/launch-accounts.md).
    monkeypatch.setattr(paths, "ACCOUNT_READINGS_PATH",
                        tmp_path / "account-readings.json")
    monkeypatch.setattr(paths, "CHANNEL_ACCOUNTS_MARKER",
                        tmp_path / "channel-install-accounts.json")
    # The shunt helper's account decision and the ledgers its tally reads
    # (launch_accounts.save_helper_decision): never the machine's own.
    monkeypatch.setattr(paths, "HELPER_ACCOUNT_PATH",
                        tmp_path / "helper-account.json")
    monkeypatch.setattr(paths, "SHUNT_LEDGER_DIR", tmp_path / "shunt")
    # Learned command facts, their hook-script hint file and the per-project
    # tool usage (repo_facts.py, tool_usage.py): a daemon built in a test
    # must never write the machine's own.
    monkeypatch.setattr(paths, "REPO_FACTS_PATH", tmp_path / "repo-facts.json")
    monkeypatch.setattr(paths, "REPO_FACTS_HINT_PATH",
                        tmp_path / "repo-facts-hint.json")
    monkeypatch.setattr(paths, "TOOL_USAGE_PATH", tmp_path / "tool-usage.json")
    # A standing loop's daily readings (loops.py): the analytics review's
    # pass records them, and no test may write the machine's own.
    monkeypatch.setattr(paths, "LOOP_READINGS_PATH",
                        tmp_path / "loop-readings.json")
    monkeypatch.setattr(paths, "BUILDER_TRIAL_PATH",
                        tmp_path / "builder-trial.json", raising=False)
    # Crew check's grades ledger (`crew_check.py`): never the machine's own.
    monkeypatch.setattr(paths, "CREW_GRADES_PATH",
                        tmp_path / "crew-grades.json", raising=False)
    # The Chief Agent's waiting hand-offs and delivered questions
    # (`chief.py`'s `load_lines`): a test must never write the machine's own.
    # `raising=False`: the main line carried this redirect before `paths`
    # carried the name, and a missing name must not error every test.
    monkeypatch.setattr(paths, "CHIEF_LINES_PATH", tmp_path / "chief-lines.json",
                        raising=False)
    # The person's question queue (`chief.py`'s `load_queue`): the same rule.
    monkeypatch.setattr(paths, "CHIEF_QUEUE_PATH", tmp_path / "chief-queue.json",
                        raising=False)
    # The numbers /waiting gave (`waiting_numbers.py`): the same rule.
    monkeypatch.setattr(paths, "WAITING_NUMBERS_PATH",
                        tmp_path / "waiting-numbers.json", raising=False)
    # A typed line not yet taken (`typed_line.py`): the same rule.
    monkeypatch.setattr(paths, "TYPED_LINES_PATH", tmp_path / "typed-lines.json",
                        raising=False)


@pytest.fixture(autouse=True)
def _isolate_login_items(tmp_path, monkeypatch):
    """Point the LaunchAgent plist `launchd` knows at a temp folder.

    The path is the real `~/Library/LaunchAgents`: a test that redirected
    only one of the plists `launchd` then knew deleted the machine's real
    login item on 22 Sep 2026 while `launchctl` itself was stubbed. The
    default is what covers the test that forgets."""
    from dark_army_menubar import launchd
    agents = tmp_path / "LaunchAgents"
    monkeypatch.setattr(launchd, "PLIST_PATH",
                        agents / f"{launchd.PLIST_LABEL}.plist")


class _RealMachineRefused(AssertionError):
    """A test reached something that acts on the real machine without
    stubbing it. An AssertionError on purpose: no `except OSError` in the
    code under test can swallow it."""


def _refuse(what):
    def refuse(*_args, **_kwargs):
        raise _RealMachineRefused(f"{what} from a test: stub it explicitly")
    return refuse


@pytest.fixture(autouse=True)
def _refuse_real_machine_writers(tmp_path, monkeypatch):
    """Every writer that reaches past the state folder, refused or redirected
    by default. A test that is about one of them overrides it explicitly.

    - `launchctl` (launchd's `subprocess.run`) fails;
    - the log file lives under the test's own folder.
    """
    import subprocess as _subprocess
    import types as _types
    from dark_army_menubar import launchd, logsetup
    monkeypatch.setattr(launchd, "subprocess", _types.SimpleNamespace(
        run=_refuse("launchctl"),
        SubprocessError=_subprocess.SubprocessError,
        TimeoutExpired=_subprocess.TimeoutExpired))
    log = tmp_path / "Logs" / logsetup.LOG_DIR_NAME / logsetup.LOG_NAME
    monkeypatch.setattr(logsetup, "log_file_path", lambda: log)


@pytest.fixture(autouse=True)
def _open_the_enrolment_door(tmp_path, monkeypatch):
    """Admit every message, so a test can be about what happens past the door.

    `BobDaemon._handle_message` turns away anything whose project is not
    enrolled, and the three hookless rosters are filtered by the same ledger.
    Almost every test here builds its messages and its records by hand and is
    about the state machine behind the gate, not about the gate — so minting a
    key per fixture would be noise in a hundred places and would say nothing.

    The gate itself is tested against the **real** module: ask for the
    `enforce_enrolment` fixture to put it back, and `test_enrollment.py` covers
    `enrollment.py` end to end with no patching at all. The real
    `ENROLLMENT_PATH` is redirected either way, so no test can read or write the
    machine's own ledger.
    """
    monkeypatch.setattr(paths, "ENROLLMENT_PATH", tmp_path / "enrollment.json")
    enrollment.invalidate()
    monkeypatch.setattr(enrollment, "resolve", lambda key: "/enrolled-in-tests")
    monkeypatch.setattr(enrollment, "root_enrolled",
                        lambda cwd: str(cwd or ""))
    yield
    enrollment.invalidate()


@pytest.fixture
def enforce_enrolment(monkeypatch):
    """Undo `_open_the_enrolment_door` for one test, restoring the real gate.

    `monkeypatch.undo()` is not usable here — it would also undo the session,
    roster and identity isolation above — so the two functions are put back by
    name from the originals captured at import, before any fixture ran.
    """
    monkeypatch.setattr(enrollment, "resolve", _REAL_RESOLVE)
    monkeypatch.setattr(enrollment, "root_enrolled", _REAL_ROOT_ENROLLED)
    enrollment.invalidate()
    return enrollment


@pytest.fixture(autouse=True)
def _no_live_claude_usage(monkeypatch):
    """Nothing in this suite reads the login keychain or reaches Anthropic.

    `ApiServer._usage_report_for` now freshens the scoped Claude bar through
    `claude_usage.get_snapshot()`, which shells out to `/usr/bin/security` and
    then opens an HTTPS connection. Left alone, every `/api/usage` test would do
    both — a consent prompt on somebody's machine, a network round trip in CI,
    and a figure that changes between runs.

    `{}` is the module's own "nothing to add" answer, so the default here is the
    behaviour the feature had before it existed: the local snapshot, untouched.
    A test that is *about* the merge patches `get_snapshot` itself, and
    `test_claude_usage.py` drives the real functions against injected seams.
    """
    monkeypatch.setattr(claude_usage, "get_snapshot", lambda **kw: {})
    claude_usage.reset_cache()
    yield
    claude_usage.reset_cache()


@pytest.fixture(autouse=True)
def _no_live_machine_readings(monkeypatch):
    """A test that pushes a snapshot runs no real `ping`, `ioreg` or `pmset`:
    about a tenth of a second each time, and longer on a busy Mac. A reader
    handed its own `run` (the tests about the readers) is untouched, and so is
    a test that puts its own `subprocess.run` on the module."""
    def refused(argv, *args, **kwargs):
        raise OSError("a test reads no live machine figures")

    for module in (machine_vitals, power_source):
        monkeypatch.setattr(module, "subprocess", types.SimpleNamespace(run=refused))


def pytest_configure(config):
    """Keep the test run out of the Dock.

    Homebrew's `python3.12` is a stub that re-execs the framework's
    `Python.app`, whose Info.plist declares no `LSUIElement`. The first test
    that draws through AppKit (`test_menubar.py`'s strip renderings) therefore
    promotes the whole pytest process to a *foreground* application and macOS
    hands it a Dock tile — a rocket per concurrent run, outliving nothing but
    the run itself. Asking for the prohibited activation policy before any
    test has touched AppKit makes the process `BackgroundOnly`; offscreen
    drawing into an `NSBitmapImageRep` is unaffected.

    `sharedApplication()` itself checks the process in as a foreground app,
    so the policy alone still flashed a tile per process — nine at once under
    `-n auto`. Marking the in-memory Info.plist `LSBackgroundOnly` first
    makes the check-in background from the start.

    Also registers `tests/guard_tier.py`, the `guard` marker's registry,
    and `tests/slow_tier.py`, the `slow` marker's registry and
    its spawn guard — a plugin module of its own, so its
    `pytest_collection_modifyitems` never shares a name with one here.
    `tests/budget_watch.py` judges a whole run against the test budget.
    `tests/line_record.py`, the opt-in line recorder, is imported and
    registered only when `DARK_ARMY_LINE_RECORD` names a folder.
    (`test_conftest_dock.py` calls this with no config: the Dock half only.)
    """
    from tests import budget_watch, guard_tier, slow_tier, tooling_tier
    plugins = getattr(config, "pluginmanager", None)
    if plugins is not None and not plugins.is_registered(slow_tier):
        plugins.register(slow_tier, "dark-army-slow-tier")
    if plugins is not None and not plugins.is_registered(guard_tier):
        plugins.register(guard_tier, "dark-army-guard-tier")
    if plugins is not None and not plugins.is_registered(tooling_tier):
        plugins.register(tooling_tier, "dark-army-tooling-tier")
    if plugins is not None and not plugins.is_registered(budget_watch):
        plugins.register(budget_watch, "dark-army-budget-plugin")
    if plugins is not None and os.environ.get("DARK_ARMY_LINE_RECORD"):
        from tests import line_record
        if not plugins.is_registered(line_record):
            plugins.register(line_record, "dark-army-line-record")
    try:
        from AppKit import NSApplication
        from Foundation import NSBundle
    except Exception:  # pragma: no cover - no PyObjC, no Dock tile either
        return
    try:
        NSBundle.mainBundle().infoDictionary()["LSBackgroundOnly"] = "1"
        NSApplication.sharedApplication().setActivationPolicy_(2)
    except Exception:  # pragma: no cover - never fail a run over an icon
        pass


#: `(path, class, test name)` -> whether the test reads the apps' Swift; one
#: answer per test per process (`-n 8` runs this once in each worker).
_SWIFT_READERS: dict = {}
_SWIFT_ANALYSER = None


def pytest_collection_modifyitems(config, items):
    """Mark each test that reads the apps' Swift as `swift_pin`.

    The mark is per test, from `tests/swift_pin_static.py`'s static rule: a
    test reads Swift when its body, decorators or fixtures reach a string or
    path naming a `.swift` / `.pbxproj` file or an app folder, or a helper
    that reads one (`tests.swift_source`, `tests.xcode_project`,
    `tests.swift_build`, `tests.ui_counts`). A `.swift` named only in a
    comment, or in a module whose other tests read Swift, marks nothing. Where
    the rule cannot tell (a class with bases, a generated test, a fixture
    fetched by name) the test is marked, never skipped. `-m swift_pin` then
    runs exactly the checks a Swift change can turn red — run them before
    pushing one (`docs/context-development.md`, *Tests*;
    `tools/swift_pin_audit.py check-marker` proves no reader is left out).
    The deliberate counts those checks hold are `tests/ui_counts.py`, never
    imported here.

    Only a run that asks by the mark pays for the reading: it was a fifth of
    collecting the suite, in every worker of every run.
    """
    if "swift_pin" not in (config.getoption("markexpr", "") or ""):
        return
    global _SWIFT_ANALYSER
    from pathlib import Path
    from tests import swift_pin_static
    if _SWIFT_ANALYSER is None:
        _SWIFT_ANALYSER = swift_pin_static.Analyser(Path(__file__).parent)
    marker = pytest.mark.swift_pin
    for item in items:
        path = getattr(item, "path", None)
        if path is None:
            continue
        klass = getattr(item, "cls", None)
        name = getattr(item, "originalname", None) or item.name
        key = (path, klass.__name__ if klass else None, name)
        reads = _SWIFT_READERS.get(key)
        if reads is None:
            reads = _SWIFT_ANALYSER.reads(path, name, key[1]) is not False
            _SWIFT_READERS[key] = reads
        if reads:
            item.add_marker(marker)


@pytest.fixture(autouse=True)
def _manual_checks_taken(monkeypatch):
    """Manual checks are off in the product (`BoardVerbsMixin.MANUAL_CHECKS_TAKEN`);
    the suite keeps testing the flag's machinery with them on.
    `test_manual_checks_off.py` turns them off again."""
    from dark_army_daemon.daemon_board import BoardVerbsMixin
    monkeypatch.setattr(BoardVerbsMixin, "MANUAL_CHECKS_TAKEN", True)
