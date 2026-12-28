#!/usr/bin/env python3
"""A harmless window for the one check only a person can make.

Run it inside a Dark Army terminal with `host/.venv/bin/python
tools/force_quit_test_app.py`. It reads which macOS app group (coalition) it,
Dark Army, the terminal keeper and the other hosted agents are in, and says on
its window whether a Force Quit of it is safe, and whether one of Dark Army
itself would leave the agents running. `--print` writes the same answer with
no window. It only reads: it signals nothing, and it closes itself
after ten minutes.
"""
from __future__ import annotations

import ctypes
import os
import sys

import psutil

KEEPER = "dark_army_daemon.pty_broker"
CARRIER = "dark_army_daemon.terminal_carrier"
SAFE = "Safe to force-quit"
SHARED = "Do not force-quit: this app shares a group with Dark Army"
CLOSE_AFTER_SECONDS = 600.0
ITSELF = "force-quitting Dark Army itself: "
_PROC_PIDCOALITIONINFO = 20


class _Coalitions(ctypes.Structure):
    _fields_ = [("ids", ctypes.c_uint64 * 2), ("reserved", ctypes.c_uint64 * 3)]


def coalition(pid: int):
    """(resource, jetsam) ids of `pid`, or None when macOS will not say."""
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    info = _Coalitions()
    got = lib.proc_pidinfo(int(pid), _PROC_PIDCOALITIONINFO,
                           ctypes.c_uint64(0), ctypes.byref(info),
                           ctypes.sizeof(info))
    return (info.ids[0], info.ids[1]) if got > 0 else None


def _runs(argv: list, module: str) -> bool:
    return any(argv[i] == "-m" and argv[i + 1] == module
               for i in range(len(argv) - 1))


def _ours(argv: list) -> bool:
    """A keeper or carrier of the installed state folder, not a test's."""
    if "--sock" not in argv[:-1]:
        return False
    folder = os.path.dirname(os.path.realpath(argv[argv.index("--sock") + 1]))
    return folder == os.path.realpath(os.path.expanduser("~/.dark-army"))


def _is_app(argv: list, exe: str) -> bool:
    if "--hidden" in argv:      # the panel
        return False
    return (exe.endswith("/Dark Army.app/Contents/MacOS/Dark Army")
            or _runs(argv, "dark_army_menubar"))


def read_processes() -> tuple:
    """`(app pids, keeper pids, carrier pids, {pid: ppid})` of this user."""
    apps, keepers, carriers, parents = [], [], [], {}
    for proc in psutil.process_iter(["pid", "ppid", "uids"]):
        info = proc.info
        parents[info["pid"]] = info["ppid"] or 0
        if getattr(info.get("uids"), "real", None) != os.getuid():
            continue
        try:
            argv = proc.cmdline()
        except psutil.Error:
            continue
        try:
            exe = proc.exe()
        except psutil.Error:
            exe = argv[0] if argv else ""
        if _runs(argv, KEEPER) and _ours(argv):
            keepers.append(info["pid"])
        elif _runs(argv, CARRIER) and _ours(argv):
            carriers.append(info["pid"])
        elif _is_app(argv, exe):
            apps.append(info["pid"])
    return apps, keepers, carriers, parents


def judge(me: int, apps: list, keepers: list, carriers: list,
          parents: dict, group=coalition) -> tuple:
    """`(headline, lines)`. Safe only when every reading answered and this
    process shares neither id with any of the others."""
    above, cur = set(), me
    while cur > 1 and cur not in above:
        above.add(cur)
        cur = parents.get(cur, 0)
    starters = set(keepers) | set(carriers)
    agents = [pid for pid, ppid in sorted(parents.items())
              if ppid in starters and pid not in starters and pid not in above]
    mine = group(me)
    lines = [f"this app (pid {me}): {mine}"]
    safe = mine is not None
    for name, pids in (("Dark Army", apps), ("terminal keeper", keepers),
                       ("another agent", agents)):
        for pid in pids:
            theirs = group(pid)
            shared = (mine is None or theirs is None
                      or mine[0] == theirs[0] or mine[1] == theirs[1])
            safe = safe and not shared
            lines.append(f"{name} (pid {pid}): {theirs}"
                         + (" SHARED" if shared else ""))
    missing = []
    if not apps:
        missing.append("Dark Army was not found")
    if not keepers:
        missing.append("the terminal keeper was not found")
    if not above & starters:
        missing.append("this was not run inside a Dark Army terminal")
    if missing:
        return ("Do not force-quit: " + ", and ".join(missing), lines)
    if not agents:
        lines.append("no other agent terminal is open")
    return (SAFE if safe else SHARED, lines)


def itself(apps: list, keepers: list, carriers: list, parents: dict,
           group=coalition) -> str:
    """What a Force Quit of Dark Army would end. "Keep running" only when
    Dark Army and the keeper were both found, every id answered and none is
    shared, agents included."""
    starters = set(keepers) | set(carriers)
    others = starters | {pid for pid, ppid in parents.items()
                         if ppid in starters}
    mine = [group(pid) for pid in apps]
    theirs = [group(pid) for pid in sorted(others)]
    if any(a and b and (a[0] == b[0] or a[1] == b[1])
           for a in mine for b in theirs):
        return ITSELF + "would end the terminal keeper and the agents"
    if not apps or not keepers or None in mine + theirs:
        return ITSELF + "not known"
    return ITSELF + "the agents keep running"


def show(headline: str, lines: list) -> None:
    from AppKit import (NSApplication, NSApplicationActivationPolicyRegular,
                        NSBackingStoreBuffered, NSFont, NSMakeRect,
                        NSTextField, NSWindow, NSWindowStyleMaskClosable,
                        NSWindowStyleMaskTitled)
    from Foundation import NSObject, NSTimer

    class Delegate(NSObject):
        def applicationShouldTerminateAfterLastWindowClosed_(self, _app):
            return True

        def close_(self, _timer):
            NSApplication.sharedApplication().terminate_(None)

    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyRegular)
    delegate = Delegate.alloc().init()
    app.setDelegate_(delegate)
    window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        NSMakeRect(0, 0, 620, 320),
        NSWindowStyleMaskTitled | NSWindowStyleMaskClosable,
        NSBackingStoreBuffered, False)
    window.setTitle_("Force Quit test app")
    for text, frame, font in (
            (headline, NSMakeRect(20, 230, 580, 70),
             NSFont.boldSystemFontOfSize_(20)),
            ("\n".join(lines), NSMakeRect(20, 20, 580, 200),
             NSFont.userFixedPitchFontOfSize_(11))):
        label = NSTextField.wrappingLabelWithString_(text)
        label.setFrame_(frame)
        label.setFont_(font)
        window.contentView().addSubview_(label)
    window.center()
    window.makeKeyAndOrderFront_(None)
    NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
        CLOSE_AFTER_SECONDS, delegate, "close:", None, False)
    app.activateIgnoringOtherApps_(True)
    app.run()


def main(argv: list | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    found = read_processes()
    headline, lines = judge(os.getpid(), *found)
    lines.append(itself(*found))
    print(headline)
    print("\n".join(lines), flush=True)
    if "--print" not in args:
        show(headline, lines)
    return 0


if __name__ == "__main__":
    sys.exit(main())
