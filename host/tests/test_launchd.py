# host/tests/test_launchd.py
"""Launch-at-login through a launchd user agent.

The two things that matter: the command in the plist starts the app (an
installed bundle's own interpreter cannot import it), and writing it never
loads it (a `RunAtLoad` job loaded now would start a second copy).
"""

import os
import plistlib
import sys
import types
from pathlib import Path

import pytest

from dark_army_menubar import launchd


@pytest.fixture
def agent(tmp_path, monkeypatch):
    """launchd pointed at scratch plists, with launchctl recorded, not run."""
    plist = tmp_path / "com.dark-army.menubar.plist"
    monkeypatch.setattr(launchd, "PLIST_PATH", plist)
    calls = []
    returncodes = {}

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        rc = returncodes.get(argv[1], 0)  # keyed on the launchctl verb
        return types.SimpleNamespace(returncode=rc, stdout=b"", stderr=b"boom")

    monkeypatch.setattr(launchd.subprocess, "run", fake_run)
    return plist, calls, returncodes


def _launchctl(calls):
    return [c for c in calls if c[0] == "launchctl"]


def _bundle(monkeypatch, path):
    """Run as the installed app at `path`."""
    monkeypatch.setattr(launchd.dev_build, "is_frozen", lambda: True)
    monkeypatch.setattr(launchd.dev_build, "bundle_path", lambda: Path(path))


def test_enable_writes_the_source_run_and_loads_nothing(agent):
    plist, calls, _ = agent
    result = launchd.enable()
    data = plistlib.loads(plist.read_bytes())
    assert data["Label"] == launchd.PLIST_LABEL
    assert data["ProgramArguments"] == [sys.executable, "-m", "dark_army_menubar.app"]
    assert (Path(data["WorkingDirectory"]) / "dark_army_menubar" / "app.py").is_file()
    assert calls == []  # no bootstrap: that would start a second copy
    assert result.written and "starts at your next login" in result.detail
    assert launchd.is_enabled() is True and launchd.is_stale() is False


def test_an_installed_app_opens_its_bundle_and_repairs_the_old_item(agent, monkeypatch):
    plist, calls, _ = agent
    _bundle(monkeypatch, "/Applications/Dark Army.app")
    # What every installed Mac holds: the bundle's interpreter with `-m`.
    plist.write_bytes(plistlib.dumps({
        "Label": launchd.PLIST_LABEL,
        "ProgramArguments": [sys.executable, "-m", "dark_army_menubar.app"],
        "RunAtLoad": True, "KeepAlive": False}))
    assert launchd.is_stale() is True
    launchd.repair_stale_login_item()
    data = plistlib.loads(plist.read_bytes())
    assert data["ProgramArguments"] == [
        "/usr/bin/open", "-g", "-a", "/Applications/Dark Army.app"]
    assert "WorkingDirectory" not in data
    assert data["AssociatedBundleIdentifiers"] == [launchd.BUNDLE_ID]
    del data["AssociatedBundleIdentifiers"]
    plist.write_bytes(plistlib.dumps(data))
    assert launchd.is_stale() is True  # listed as `open` without it
    launchd.repair_stale_login_item()
    assert "bootstrap" not in [c[1] for c in _launchctl(calls)]
    assert launchd.is_stale() is False


def test_a_translocated_copy_records_nothing_until_it_is_moved(agent, monkeypatch):
    plist, calls, _ = agent
    _bundle(monkeypatch, "/private/var/x/AppTranslocation/1/d/Dark Army.app")
    result = launchd.enable()
    assert not result.written and result.deferred and "Applications" in result.detail
    assert not plist.exists() and launchd.is_pending()
    _bundle(monkeypatch, "/Applications/Dark Army.app")
    from dark_army_menubar import app
    app._repair_login_item_if_stale()
    assert plist.exists() and not launchd.is_pending()
    # An item that works is left alone by a copy that is not in Applications.
    kept = plist.read_bytes()
    _bundle(monkeypatch, "/Volumes/Dark Army/Dark Army.app")
    assert launchd.is_stale() is False
    assert launchd.repair_stale_login_item().deferred is True
    assert launchd.enable().deferred is True and plist.read_bytes() == kept
    assert calls == []


def test_an_item_naming_another_interpreter_module_or_bundle_is_stale(
        agent, monkeypatch):
    plist, _, _ = agent
    launchd.enable()
    good = plistlib.loads(plist.read_bytes())

    def stale_with(*argv):
        plist.write_bytes(plistlib.dumps({**good, "ProgramArguments": list(argv)}))
        return launchd.is_stale()

    assert stale_with("/elsewhere/python3", *launchd.SOURCE_ARGUMENTS_TAIL)
    assert stale_with(sys.executable, "-m", "other_package.app")
    assert stale_with(sys.executable)  # starts no app
    _bundle(monkeypatch, "/Applications/Dark Army.app")
    launchd.enable()
    assert launchd.is_stale() is False
    _bundle(monkeypatch, "/Applications/Tools/Dark Army.app")
    assert launchd.is_stale() is True


def test_disable_boots_out_and_removes_the_plist(agent):
    plist, calls, _ = agent
    launchd.enable()
    launchd.disable()
    assert not plist.exists()
    assert launchd.is_enabled() is False
    verbs = [c[1] for c in _launchctl(calls)]
    assert verbs == ["bootout"]


def test_without_a_plist_nothing_is_stale_or_touched(agent):
    _, calls, _ = agent
    assert launchd.is_stale() is False
    launchd.disable()
    assert calls == []


def test_the_stale_plist_repair_never_bootstraps(agent):
    """The repair runs inside the first launch of an upgraded app. A
    `RunAtLoad` job bootstrapped then would start a second copy mid-launch,
    so the repair writes the plist and boots the old job out — nothing
    loads it — and says it takes effect at the next login."""
    plist, calls, _ = agent
    plist.parent.mkdir(parents=True, exist_ok=True)
    plist.write_bytes(plistlib.dumps({
        "Label": launchd.PLIST_LABEL,
        "ProgramArguments": [sys.executable, "-m", "other_package.app"],
        "RunAtLoad": True, "KeepAlive": False}))
    assert launchd.is_stale() is True
    calls.clear()
    result = launchd.repair_stale_login_item()
    # `print` is the read-only pid lookup; only the verbs that change launchd count.
    verbs = [c[1] for c in _launchctl(calls) if c[1] != "print"]
    assert "bootstrap" not in verbs
    assert verbs == ["bootout"]
    assert result.written
    assert "next login" in result.detail
    data = plistlib.loads(plist.read_bytes())
    assert data["ProgramArguments"] == [sys.executable, "-m", "dark_army_menubar.app"]
    assert launchd.is_stale() is False


def test_the_repair_never_boots_out_its_own_job(agent, monkeypatch):
    """Where launchd says this very process runs the job, a bootout would
    end the launch: the plist is still rewritten, and nothing is signalled."""
    plist, calls, _ = agent
    plist.parent.mkdir(parents=True, exist_ok=True)
    plist.write_bytes(plistlib.dumps({
        "Label": launchd.PLIST_LABEL,
        "ProgramArguments": ["/elsewhere/python", "-m", "dark_army_menubar.app"]}))
    monkeypatch.setattr(launchd, "_job_pid",
                        lambda label: os.getpid() if label == launchd.PLIST_LABEL else None)
    calls.clear()
    result = launchd.repair_stale_login_item()
    assert _launchctl(calls) == []
    assert result.written
    assert launchd.is_stale() is False
