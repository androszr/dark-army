"""The menu-bar app: the status item, the panel it opens, and the thread
the daemon runs on inside this same process."""

import asyncio
import collections
import json
import logging
import math
import os
import secrets
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple, Optional

import rumps
import objc
from Foundation import (NSObject, NSRunLoop, NSRunLoopCommonModes, NSThread,
                        NSTimer)
from PyObjCTools.AppHelper import callAfter

from dark_army_daemon import agent_models
from dark_army_daemon import agents_poll
from dark_army_daemon import deploys
from dark_army_daemon import dispatch
from dark_army_daemon import maintenance
# Module level on purpose: `_rebuild_finished` runs after `build.sh` has
# replaced the bundle we execute from, and a cold import there dies.
from dark_army_daemon import rebuild_state
from dark_army_daemon import buzz_ledger
from dark_army_daemon import chief_rebuild
from dark_army_daemon import broker_stop, paths, ptyhost
from dark_army_daemon.daemon import BobDaemon, DaemonObserver
from dark_army_daemon.daemon_board import BOARD_SORTS
from dark_army_daemon.subprocess_env import clean_env
from . import (
    banner_answers, channel_install, hooks, kill_switch, launchd, dev_build, first_run, logsetup,
    launch_report, menu_format, notifier, pack_install,
    pack_ledger, pack_render, self_restart, settings_restore, signal_quit,
    statusline,
)
from .logsetup import log_file_path
from . import setup_checks
from . import preferences
from .preferences import load_preferences, save_preferences
from .version import get_version

from .panel_process import PanelProcess
from . import strip_art

logger = logging.getLogger("dark-army.menubar")


def _tilde(path) -> str:
    """`path` as a person would type it: the home folder as `~`. Every path
    a sentence quotes is derived from its constant through this, so a sentence
    cannot go on naming a folder that has moved."""
    text = str(path)
    home = str(Path.home())
    if text == home or text.startswith(home + os.sep):
        return "~" + text[len(home):]
    return text

def _launcher_value(value) -> str:
    """A stored `board_launcher` as the rest of the app reads it: `"editor"`
    (the VS Code launcher, removed) is `"own"`; anything else passes through."""
    text = str(value or "")
    return "own" if text == "editor" else text


def _reconciled_launcher(prefs: dict) -> dict:
    """`prefs` with a stored `board_launcher` of `"editor"` read as `"own"`.

    Nothing is cleared or saved any more: the launcher and the legacy
    `board_own_terminal` tick are both written together by
    `_set_board_launcher` (the tick always true), and an older build's `False`
    tick was the editor, which is the own terminal now — so the two can no
    longer disagree. Nothing is written back; the stored key stays for a
    downgrade to read."""
    launcher = str(prefs.get("board_launcher", "") or "")
    if launcher == "editor":
        prefs = dict(prefs)
        prefs["board_launcher"] = "own"
    return prefs


#: What this launch did to hooks and the login item —
#: one per process, because there is one launch per process. Written by
#: `main()` (hooks, first run) and the stale-plist repair in `__init__`; shipped down the panel context
#: as `settings["launch"]`. Ephemeral: never persisted, never a ledger.
LAUNCH_REPORT = launch_report.LaunchReport()

#: The running app, once `main()` has built it, so a worker that finishes
#: after construction can ask for a context push. `None` before that and
#: under tests; a result landing then is simply held in `LAUNCH_REPORT`
#: until the first push ships it.
_RUNNING_APP = None

#: How long a Quit or Restart waits for the daemon's `_shutdown`.
DAEMON_SHUTDOWN_TIMEOUT_SECONDS = 8


def _record_hook_outcome(before_current: bool, after_current: bool,
                         error: bool = False) -> None:
    """Hooks, judged by comparing the managed script and configuration
    before and after the ordinary conditional install — never by re-running
    an installer to measure it. `changed` needs the after-state to actually
    read as current; an install that ran and still does not is `failed`."""
    if error:
        LAUNCH_REPORT.set(launch_report.HOOKS, launch_report.FAILED,
                          hooks.claude_settings_problem()
                          or "hook install raised; see the log")
    elif before_current and after_current:
        LAUNCH_REPORT.set(launch_report.HOOKS, launch_report.UNCHANGED,
                          "hooks current")
    elif after_current:
        LAUNCH_REPORT.set(launch_report.HOOKS, launch_report.CHANGED,
                          "hooks installed")
    else:
        LAUNCH_REPORT.set(launch_report.HOOKS, launch_report.FAILED,
                          hooks.claude_settings_problem()
                          or "hooks still not installed")


def _repair_login_item_if_stale() -> None:
    """Rewrite a login item that names another interpreter or module, and
    record what happened on the launch line. Called from the app's
    `__init__` on the AppKit thread, as the repair always was.

    The repair's outcome replaces first run's report of the login item.
    Written, deliberately not loaded — a `RunAtLoad` job bootstrapped now
    would start a second copy mid-launch — so it is a change effective at
    the next login, the carry's rule. **A failure never stops the launch**:
    every upgraded Mac takes this path once, and a refused `launchctl` or a
    full disk is a `failed` login item and a log line, not an app that does
    not start (`main()` treats the carry the same way)."""
    try:
        if launchd.is_enabled():
            if not launchd.is_stale():
                return
            logger.info("The login item would start something else; rewriting it")
            result = launchd.repair_stale_login_item()
        elif launchd.is_pending():
            # Wanted at first run, from a place that could not be recorded.
            result = launchd.enable()
        else:
            return
    except Exception as exc:
        logger.warning("could not repair the login item", exc_info=True)
        status, detail = launch_report.login_outcome(None, error=exc)
        LAUNCH_REPORT.set(launch_report.LOGIN_ITEM, status, detail)
        return
    LAUNCH_REPORT.set(launch_report.LOGIN_ITEM,
                      *launch_report.login_outcome(result))


def _write_hook_scripts() -> None:
    """The scripts the hook settings name, each rewritten only when its
    content differs: the notify handler, the `/buildidea` close-out helper, the
    shunt guard and — not a hook — the Terminal launch helper
    (`hooks.LAUNCH_SCRIPT`). Always before `hooks.install_hooks()`: a settings group
    naming a script that is not there yet refuses every Read and Bash call in
    every Claude session on the machine (the 20 Sep 2026 lock-out)."""
    hooks.install_notify_script()
    hooks.install_close_out_script()
    hooks.install_shunt_script()
    hooks.install_launch_script()


def _hooks_current() -> bool:
    """Claude Code's hooks as installed right now: the handler script
    byte-current *and* the groups in its settings. Grok's and Codex's files
    have no say: a person may use neither."""
    return (hooks.script_current(hooks.NOTIFY_SCRIPT_PATH, hooks.NOTIFY_SCRIPT)
            and hooks.are_claude_hooks_installed())


def _install_hooks_at_launch() -> None:
    """The scripts, the statusline and the hook groups, on the way up.

    **Never raises**: a settings file nobody can read or write, or a
    `~/.claude` that is a file, costs the hooks and says so on the launch
    line, not the app. The launch line is judged by a before/after read, so it
    never says "installed" about an attempt."""
    before = _hooks_current()
    error = False
    try:
        _write_hook_scripts()
        # Refreshed by *content*, like the notify script above: a
        # version-marker gate cannot repair a file whose marker is right and
        # whose body is wrong.
        statusline.install_statusline_script()
    except Exception:
        logger.warning("Could not write Dark Army's scripts", exc_info=True)
        error = True
    try:
        if not statusline.is_statusline_installed():
            statusline.install_statusline()
    except Exception:
        logger.warning("Could not install the status line", exc_info=True)
    try:
        # Writes the scripts its groups name before the settings, itself.
        if not hooks.are_hooks_installed():
            logger.info("Hook settings are out of date; rewriting them")
            hooks.install_hooks()
    except Exception:
        logger.warning("Could not install the hooks", exc_info=True)
        error = True
    _record_hook_outcome(before, _hooks_current(), error=error)

# NSEvent.ModifierFlags device-independent bits, the same values CGEventFlags
# uses, so a recorded mask can be handed straight to CGEventSetFlags.
_DICTATION_SHIFT = 1 << 17
_DICTATION_CONTROL = 1 << 18
_DICTATION_OPTION = 1 << 19
_DICTATION_COMMAND = 1 << 20
_DICTATION_MODIFIER_MASK = (
    _DICTATION_SHIFT | _DICTATION_CONTROL | _DICTATION_OPTION | _DICTATION_COMMAND
)
# Carbon virtual key codes for the modifier keys a push-to-talk shortcut
# may be. Caps Lock (57) and Fn (63) stay out — Caps Lock latches.
_DICTATION_MODIFIER_KEY_FLAGS = {
    54: _DICTATION_COMMAND,  # right Command
    55: _DICTATION_COMMAND,  # Command
    56: _DICTATION_SHIFT,    # Shift
    60: _DICTATION_SHIFT,    # right Shift
    58: _DICTATION_OPTION,   # Option
    61: _DICTATION_OPTION,   # right Option
    59: _DICTATION_CONTROL,  # Control
    62: _DICTATION_CONTROL,  # right Control
}


# The talk shortcut (`docs/comm-composer.md`, *Hold to talk from any app*):
# Control-Option-Space until a person records another.
_TALK_SHORTCUT_DEFAULT = {
    "key_code": 49,
    "modifiers": _DICTATION_CONTROL | _DICTATION_OPTION,
    "label": "⌃⌥Space",
}


def _talk_shortcut_valid(value):
    """A stored `{key_code, modifiers, label}` triple cleaned, or None.

    A modifier key cannot be the talk key and at least one modifier is
    required — a bare key would fire while somebody is typing."""
    if not isinstance(value, dict):
        return None
    try:
        key_code = int(value["key_code"])
        modifiers = int(value["modifiers"])
        label = str(value.get("label") or "")
    except (KeyError, TypeError, ValueError):
        return None
    if isinstance(value["key_code"], bool) or not 0 <= key_code <= 127:
        return None
    if key_code in _DICTATION_MODIFIER_KEY_FLAGS:
        return None
    flags = modifiers & _DICTATION_MODIFIER_MASK
    if flags == 0 or len(label) > 12:
        return None
    return {"key_code": key_code, "modifiers": flags, "label": label}


def _talk_shortcut_or_default(value):
    return _talk_shortcut_valid(value) or dict(_TALK_SHORTCUT_DEFAULT)
# IOLLEvent.h device-dependent bits. A real right-Command flagsChanged
# carries NX_DEVICERCMDKEYMASK (0x10) on top of the independent Command
# bit; CGEventSetFlags with only the independent mask strips it, and
# MacWhisper's dictationKeyboardButton is "rightCmd".
_DICTATION_DEVICE_BITS = {
    54: 0x0010,  # NX_DEVICERCMDKEYMASK
    55: 0x0008,  # NX_DEVICELCMDKEYMASK
    56: 0x0002,  # NX_DEVICELSHIFTKEYMASK
    60: 0x0004,  # NX_DEVICERSHIFTKEYMASK
    58: 0x0020,  # NX_DEVICELALTKEYMASK
    61: 0x0040,  # NX_DEVICERALTKEYMASK
    59: 0x0001,  # NX_DEVICELCTLKEYMASK
    62: 0x2000,  # NX_DEVICERCTLKEYMASK
}
# Long enough for any real dictation; short enough to bound a stuck ⌘.
DICTATION_HOLD_MAX_SECONDS = 120
_MACWHISPER_APP = "/Applications/MacWhisper.app"


def ax_is_process_trusted() -> bool:
    """Whether this process may post synthetic key events.

    Read live, never latched: a grant can be given while the app runs.
    Failure is false — the Dictate button is absent when this is false.
    """
    try:
        import ctypes
        import ctypes.util
        name = ctypes.util.find_library("ApplicationServices")
        if not name:
            return False
        lib = ctypes.CDLL(name)
        lib.AXIsProcessTrusted.restype = ctypes.c_bool
        return bool(lib.AXIsProcessTrusted())
    except Exception:
        logger.debug("AXIsProcessTrusted failed", exc_info=True)
        return False


def macwhisper_installed() -> bool:
    return os.path.isdir(_MACWHISPER_APP)


def _dictation_event_flags(key_code: int, modifiers: int, down: bool) -> int:
    """Flags for a synthesized dictation event.

    A modifier key's own mask bit is set on down and cleared on up, so a
    listener watching flagsChanged sees the same gain/loss as a real press.
    Ordinary keys keep the recorded mask both ways. Sided modifiers also
    carry their device-dependent bit (NX_DEVICERCMDKEYMASK etc.).
    """
    flags = modifiers & _DICTATION_MODIFIER_MASK
    own = _DICTATION_MODIFIER_KEY_FLAGS.get(key_code)
    if own is None:
        return flags
    device = _DICTATION_DEVICE_BITS.get(key_code, 0)
    if down:
        return flags | own | device
    return (flags & ~own) & ~device


def post_dictation_key(key_code: int, modifiers: int, down: bool) -> None:
    """Post one key-down or key-up at the HID tap. Raises; callers log."""
    import Quartz
    flags = _dictation_event_flags(key_code, modifiers, down)
    event = Quartz.CGEventCreateKeyboardEvent(None, key_code, down)
    if event is None:
        raise RuntimeError("CGEventCreateKeyboardEvent returned None")
    Quartz.CGEventSetFlags(event, flags)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
    logger.info(
        "Dictate post %s key=%s flags=0x%x type=%s",
        "down" if down else "up", key_code, flags, Quartz.CGEventGetType(event),
    )


# --- Menu-bar status strip (one clickable item, up to 3 animated Bobs) ---
# The menu bar shows a compact "command center": one animated face per active
# category, each with a count. Empty categories are hidden.
# work = agents working, subagents included in the count, idle =
# idle sessions, attn = sessions with a pending notification. Numbers are drawn
# with an adaptive label color so they never invert to white on click.
#
# There is no separator glyph between groups. There used to be a "   |   " set at
# the counts' own size and colour — a divider drawn at data weight is a fourth
# number shape the eye has to discard, and it cost ~24pt a gap for something the
# next face already does: every group opens with a sprite, so the sprite *is* the
# delimiter. What separates groups now is measured whitespace (kerning), which is
# the idiom Apple's own status items use.
# One face per live category (working, needs-you), never a roster. A face each
# was tried and it pushed the backlog count off the bar. The named portrait is
# used only when a category holds a single agent; otherwise the aggregate glyph
# plus the count. Sleeping sessions are not drawn.
def _icon_exists(name: str) -> bool:
    """Whether an icon file is on disk.

    Memoised: it is asked once per group on every render, four times a second,
    and the answer cannot change while the app is running. Resolved through
    `importlib.resources` like `_icon_path`, so it is right inside the py2app
    bundle as well as in a checkout.
    """
    hit = _ICON_EXISTS.get(name)
    if hit is None:
        import importlib.resources
        try:
            path = importlib.resources.files("dark_army_menubar") / "icons" \
                / f"{name}.png"
            hit = path.is_file()
        except Exception:
            hit = False
        _ICON_EXISTS[name] = hit
    return hit


def _held(category: str, frames: list) -> list:
    """One frame for a still category, the whole cycle for an animated one.

    Module level rather than a method so both of `_frames_for`'s branches —
    the aggregate glyphs and the named cast faces — go through the one rule,
    and so a test can reach it without an instance.
    """
    index = STILL_FRAMES.get(category)
    return frames if index is None else [frames[index]]


_ICON_EXISTS: dict[str, bool] = {}

# One face per live category, never a roster. A face each was tried and it
# pushed the backlog count off the bar: four working plus idle plus waiting
# is a crowd, and the ladder's first concession was the to-do stack. Working
# and needs-you get at most one portrait (their own, when the category holds
# a single named agent) and always the count beside it. Idle is capped at
# zero because sleeping sessions are not drawn at all.
MAX_FACES = {"work": 1, "idle": 0, "attn": 1}
GAP_FACE = 5.0           # between faces of one category — closer than GAP_GROUP,
                         # because they are one group rather than two.
# The faces are the Crisp Cipher figure, drawn as vector by `strip_art` — no
# PNG frames. A frame is a name (`strip_art.frame_name`), so `sig` still names
# exactly what is on screen and a still face still skips its repaint. Every
# name carries the bar's appearance: the figure is drawn in the bar's own ink,
# and attachments are never tinted.
#
# Working types three terminal lines over a 24-frame cycle (three 1.6s typing
# loops, a blink in the third); waiting and idle are one pose each.
ICON_STRIP_FRAMES = {
    "work": list(range(strip_art.WORK_FRAMES)),
    "attn": [0],
    "idle": [0],
}
# Which single frame a still category holds. Motion on the strip means one
# thing — somebody is working — so a resting face and a waiting face are
# states, not activity, and hold one picture. A category absent from this
# table animates.
STILL_FRAMES = {"idle": 0, "attn": 0}
# Offline glyph: the hood's faint outline, struck through. Rendered through the
# strip like every other category — never as the button's *image*. The button
# can carry an image and an attributed title at the same time, so mixing the
# two mechanisms left the stale strip visible underneath the offline icon. One
# path only.
ICON_DISCONNECTED = "off"
# Animation tick, in seconds. This is the most expensive number in the app, and
# worth knowing the price of before touching it: a per-thread reading of the
# running process put 91% of its CPU (2.07% of a core, continuously) on the UI
# thread, against 0.19% for the daemon and all its asyncio work put together.
# Most of that is not this file's Python — composing a strip measures ~0.2ms —
# but the AppKit repaint that setAttributedTitle_ schedules afterwards, which is
# why profiling the render function alone makes the strip look nearly free.
#
# 0.4 was tried and reverted. It does halve the cost (measured 2.53% -> 1.00%
# for the whole process), but 2.5fps reads as a stutter rather than a slower
# animation, and the strip is the app's face. So the quiet categories were
# frozen instead (STILL_FRAMES): idle and attn hold a single frame each, which
# composes with the repaint-skip in _render_strip — a Mac with nothing working
# now builds an identical strip every tick and repaints none of them. The
# animating tick stayed at 0.2s for a long time, because the working figure is
# the one thing whose motion carries meaning.
#
# 0.25s since 7 Dec 2026, asked for by the person: the CPU ledger
# (`cpu_watch.py`) put `_animate_icon` / `_render_strip` at ~12% of the main
# thread's busy samples while any agent worked, and every working tick is a new
# face, so a repaint the WindowServer pays for too (11-15% of a core, the top
# program on the Mac). Four frames a second is a 20% cut that keeps the typing
# stepped rather than stuttering; 0.4s (2.5fps) is still the known bad side.
#
# The clock rests when nothing moves. While no category on the bar animates
# (`_strip_animating`, read off STILL_FRAMES) the strip's own timer runs at
# ICON_TICK_REST instead, so a quiet Mac stops waking the processor five times a
# second to build a strip it will not repaint. A slow tick rather than a stopped
# one, deliberately: five inputs land on the instance without any wake — the
# counts, the faces, the usage limits, the menu bar's
# appearance and a dead daemon thread (the offline glyph) — and one second at
# rest keeps each of them within a second. The one that means motion does not
# wait: `on_activity_change` pokes the strip (`_strip_wake`) on a count change,
# so a session starting work draws its first frame at once and puts the clock
# back on ICON_TICK.
ICON_TICK = 0.25
ICON_TICK_REST = 1.0
STRIP_ICON_PT = 20.0     # displayed height of each face in the menu bar (points)
                         # The status bar is 22pt (NSStatusBar.thickness). The
                         # figure is vector (`strip_art`), so 20pt is sharp at
                         # every backing scale — the pixel art it replaced was
                         # resampled to ~1.1 device px per art px and smeared.

# Counts are set a point smaller than the menu-bar default and a weight heavier:
# 12pt Medium sits denser and more deliberate against a 17pt sprite than 13pt
# Regular, which reads thin and incidental next to it. Monospaced *digits* above
# all — with proportional figures a count ticking 9→10→9 changes the run's width
# and shuffles the whole strip, chip included, several times a minute.
COUNT_PT = 12.0
# The subagent count is a footnote on the working count, not a second count, so
# it is set smaller, dimmer, and raised — the typographic form for exactly that
# relationship. It also drops the parentheses "3 (+2)" spent two glyphs on.
SUFFIX_PT = 9.5
SUFFIX_RISE = 2.5        # baseline offset, points

# Gaps, in points of kerning rather than spaces: a space is one font-defined
# width and we need three different ones.
GAP_FROG = 5.0           # face → its own count. 3pt is the textbook figure and
                         # was a point too tight here: the working face's laptop
                         # reaches the sprite's right edge and touched the digit.
GAP_GROUP = 12.0          # a count → the next category's face
GAP_USAGE = 14.0         # the last count → the usage ring. The largest gap on
                         # the strip: the ring is not a session number, and
                         # says so by standing apart.
GAP_RING_FIGURE = 4.0    # a ring → its own figure, laid by the spacer
                         # character, since kerning after an attachment is
                         # discarded.
GAP_ACCOUNT_RING = 10.0  # Main's figure → the second Claude account's ring:
                         # closer than a group, far enough that the figure
                         # belongs to the ring before it.

# The usage ring at the right-hand end (`strip_art.ring_image`): the tightest
# limit (`menu_format.strip_reading`) and its figure. Every other reading is on
# the tooltip and the accessibility label.
USAGE_RING_CACHE_MAX = 16   # drawn rings kept; the cache is cleared past this
STRIP_TITLE_CACHE_MAX = 64  # assembled strip titles kept, one per `sig`; cleared past this

# macOS gives a status item no signal that its neighbours are crowding it, so the
# strip measures itself against a fixed budget and steps down this ladder until
# it fits. Each rung drops the least actionable thing still on screen: the
# subagent footnote, the second account's ring, the ring, then the working
# number. The floor is the faces and the red number.
#
# The board's to-do count is no longer on the strip at all: the panel's board
# shows it, and on the bar it was a number nobody could read without the
# tooltip. The full reading (two faces, two counts, the ring) is ~105pt, so the
# budget is a safety net that fires only on a genuinely crowded bar.
STRIP_BUDGET_PT = 310.0


class StripRung(NamedTuple):
    """One rung of the collapse ladder: what is still on the strip.

    Named fields, not bare positional booleans. The index discipline was already
    load-bearing enough to need its own comment and its own test, and a column
    added or removed shifts every flag after it — exactly the silent swap that
    comment warned about. Every field here is something the ladder can actually
    give up: a placeholder column kept only so positional tests stay numbered is
    how the retired idle flag survived its own deletion, and the replacement is
    a named-field pin, not another bool."""

    suffix: bool          # the subagent footnote
    usage: bool           # the usage ring and its figure
    account_ring: bool    # the second Claude account's own ring and figure
    work_count: bool      # the number beside the working face


STRIP_LADDER = (
    # Every column is monotonically non-increasing: no rung re-enables anything,
    # or the width search would oscillate rather than settle. A ring and its
    # figure go together: a ring alone would not say how much.
    # The second account's ring goes before Main's: Main is the account Dark
    # Army launches on by default (`docs/menubar-strip-contract.md`).
    StripRung(True,  True,  True,  True),     # everything
    StripRung(False, True,  True,  True),     # - subagent suffix
    StripRung(False, True,  False, True),     # - the second account's ring
    StripRung(False, False, False, True),     # - the usage ring
    StripRung(False, False, False, False),    # - the working number (the floor)
)

#: Why the window cannot open and what to do, for the native rows
#: (`_menu_reason`). The two sentences are the first two rows.
MENU_REASONS = {
    "not_built": ("The window is not built yet",
                  "Run ./build.sh in host, then Restart."),
    "would_not_start": ("The window could not start",
                        "Open the log to see why."),
    "gave_up": ("Dark Army could not stay running",
                f"It restarted itself {self_restart.MAX_AUTO_RESTARTS} times this hour."),
    "no_daemon": ("Dark Army is not answering",
                  "It restarts itself within a minute."),
}
# What the emergency menu's Restart row says once it has been clicked. The
# teardown takes as long as the daemon does (up to 8s) and the app disappears at
# the end of it, so the row's job in between is to say that this is expected — a
# greyed row alone reads as "the click didn't register".
RESTART_PENDING_TITLE = "Restarting… going down, please hold"
# The emergency menu's kill-switch row, before and after the click that arms it.
# Arm-then-confirm, the panel's rule for every destructive press: the row is a
# menu item, so the arming is the title changing rather than a second dialog.
KILL_SWITCH_TITLE = "Kill switch — stop everything"
KILL_SWITCH_ARMED_TITLE = "Click again to kill everything"
#: How long the emergency menu's kill-switch row stays armed before it goes
#: back to its plain title. Long enough to reopen the menu and click again,
#: short enough that an armed row is never waiting days later.
KILL_SWITCH_ARM_SECONDS = 10.0
#: How many run-loop passes the self-restart notice waits for the notification
#: authorization to be answered before saying it anyway. rumps fires a Timer on
#: the pass it is started, so pass 1 is immediate and the rest are `interval`
#: apart — ten passes at 3.0s is about half a minute, after which an unanswered
#: prompt is treated as "post and let macOS queue it" rather than "never say it".
ANNOUNCE_WAIT_PASSES = 10


#: How long **Pause for an hour** holds this Mac's agent notifications.
PAUSE_SECONDS = 3600.0

SETTINGS_SHRINK_IDENT = "dark-army.settings-shrink"
SETTINGS_SHRINK_TITLE = "Dark Army's settings look much smaller than before"
_SETTINGS_SHRINK_RESTORE = (
    f"To put it back, open {settings_restore.ROW_WORDS} and press it twice.")


def settings_shrink_body(finding) -> str:
    """The launch notice's words, numbers only. The one place that names how
    to put the copy back: the Settings row that restores it in one press."""
    if finding.reason == "unreadable":
        return ("Dark Army could not read its settings file and started with "
                f"the defaults. Its last good copy holds {finding.prev_keys} "
                f"settings. {_SETTINGS_SHRINK_RESTORE}")
    return (f"Dark Army started with {finding.live_keys} settings; its last "
            f"good copy holds {finding.prev_keys}. {_SETTINGS_SHRINK_RESTORE}")


def announce_should_wait(available: bool, authorized, waited: int) -> bool:
    """Whether the launch notice should hold for the authorization answer.

    Pure, and named apart from `main()`'s closure so it can be tested without a
    run loop. Waits only while there is an answer still coming: no bundle means
    no banner is ever possible, and a `False` means the user has said no — in
    both of those the notice is spent rather than held for ever.
    """
    return bool(available) and authorized is None and waited < ANNOUNCE_WAIT_PASSES


def _appearance_is_dark(view) -> bool:
    """True when the given view (the status-bar button) renders in the dark
    appearance. We query the BUTTON, not NSApp — the button's effectiveAppearance
    tracks the actual menu-bar appearance (the same context macOS uses to resolve
    labelColor), whereas NSApp.effectiveAppearance can disagree. Best-effort;
    defaults to light so the black-Zzz variant is chosen if detection fails.

    Memoised on the appearance object itself: the strip asks four times a second
    for an answer that changes when the user switches theme. Comparing the
    NSAppearance we were handed is what makes that safe — a theme switch hands us
    a different one, so the cache misses exactly when it should."""
    try:
        from AppKit import NSAppearanceNameAqua, NSAppearanceNameDarkAqua
        appearance = view.effectiveAppearance()
        cached = _APPEARANCE_CACHE.get(appearance)
        if cached is not None:
            return cached
        best = appearance.bestMatchFromAppearancesWithNames_(
            [NSAppearanceNameAqua, NSAppearanceNameDarkAqua]
        )
        result = bool(best == NSAppearanceNameDarkAqua)
        _APPEARANCE_CACHE.clear()          # only ever one live appearance
        _APPEARANCE_CACHE[appearance] = result
        return result
    except Exception:
        return False


_APPEARANCE_CACHE: dict = {}


class _StatusClickHandler(NSObject):
    """Intercepts clicks on the status item: the left button shows or hides
    the panel, the right one opens the strip's menu.

    rumps hands the status item its `NSMenu`, and a status item with a menu never
    sends an action — the menu simply drops down. Taking the menu off the item is
    the only way to make a click *do* something, which is what "open the panel,
    not a menu" requires. The right button routes through `_popup_menu`, which
    asks the panel for the strip's menu
    (`docs/decisions/0009-right-click-on-the-strip-answers.md`). While the
    window cannot open, either button pops the native rows (`_menu_reason`).

    It also fixes the panel's behaviour rather than working around it. The panel
    misbehaved in three ways — it opened *behind* the menu, a second click
    re-showed it instead of hiding, and clicking away did not dismiss it — and
    all three were the same cause: the NSMenu opening took key from the panel, so
    `windowDidResignKey` fired before the second click could ever land. With no
    menu opening on the left button, none of that happens.
    """

    def initWithApp_(self, app):
        self = objc.super(_StatusClickHandler, self).init()
        if self is None:
            return None
        self._app = app
        return self

    def statusItemClicked_(self, sender):
        from AppKit import NSApp, NSEventTypeRightMouseUp, NSEventTypeRightMouseDown
        event = NSApp.currentEvent()
        right = False
        try:
            right = (event.type() in (NSEventTypeRightMouseUp,
                                      NSEventTypeRightMouseDown)
                     or (event.modifierFlags() & (1 << 18)))   # NSEventModifierFlagControl
        except Exception:
            pass
        if right:
            self._app._popup_menu()
        else:
            self._app._on_open_panel(None)

    @objc.typedSelector(b"Z@:@")
    def showWhatNeedsYou_(self, _action):
        """VoiceOver's press is a left click, so the right button's menu is a
        custom action beside it."""
        self._app._popup_menu()
        return True


#: VoiceOver's name for the right click on the strip.
STRIP_MENU_ACTION = "Show what needs you"
#: The Undo notification of an answer the panel holds, before its own id.
PANEL_HELD_PREFIX = f"{notifier.CATEGORY_UNDO}:panel:"

#: The distributed notification a panel posts when a pinned Dock icon was
#: clicked with no panel running (`DockLaunch.showRequest` in Lifecycle.swift).
DOCK_OPEN_NOTIFICATION = "com.bob-companion.panel.dock-open"
#: The launch argument the same panel passes when no menu bar is running.
SHOW_PANEL_ARGUMENT = "--show-panel"


class _DockOpenObserver(NSObject):
    """Opens the panel when a Dock-launched panel hands its click over.

    The Dock icon is the panel's; clicked while the panel is not running,
    LaunchServices starts a lone panel that cannot live without us, so it
    posts `DOCK_OPEN_NOTIFICATION` and exits. Any process may post it; the
    only thing it can do is open the window, as a strip click would."""

    def initWithApp_(self, app):
        self = objc.super(_DockOpenObserver, self).init()
        if self is None:
            return None
        self._app = app
        return self

    def dockOpen_(self, _note):
        try:
            self._app._open_panel_on("")
        except Exception:
            logger.exception("dock open failed")


def _helper_line_for_main(helpers) -> str:
    """Main's "Helpers today" line: the hand-offs that ran where the lead
    runs, fallbacks counted (`launch_accounts.helper_line`)."""
    from dark_army_daemon import launch_accounts
    entry = (helpers or {}).get("main") if isinstance(helpers, (dict, MappingProxyType)) else None
    return launch_accounts.helper_line(entry)


def _account_threshold(value, which: str) -> int:
    """A stored limit read through its closed list; an unknown value reads
    its default (90 for the five-hour window, 97 for the seven-day one)."""
    from dark_army_daemon import launch_accounts
    if which == "five":
        return launch_accounts.normalise_threshold(
            value, launch_accounts.FIVE_HOUR_CHOICES, 90)
    return launch_accounts.normalise_threshold(
        value, launch_accounts.SEVEN_DAY_CHOICES, 97)


def _battery_level(value) -> int:
    """A stored or chosen low-battery level as an int in 0..100; anything
    unparseable (a hand-written "twenty", a list) is 0, which is off."""
    try:
        return max(0, min(100, int(value or 0)))
    except (TypeError, ValueError, OverflowError):
        return 0


def _ci_reruns(value) -> int:
    """A stored or chosen deploy re-run count as an int in 0..3; anything
    unparseable is the default, 2."""
    if isinstance(value, bool):
        return 2
    try:
        return max(0, min(3, int(value)))
    except (TypeError, ValueError, OverflowError):
        return 2


def _suite_parallel(value) -> int:
    """How many big test runs may go side by side: exactly the number 1 or 2.
    Anything else is 1, the same reading `tools/suite_lock.py` makes."""
    return value if type(value) is int and value in (1, 2) else 1


def _router_names(value) -> list:
    """The typed model router names out of a string (comma or newline
    separated) or a list: only well-formed, deduplicated, at most 50. Any
    other type reads as none."""
    from dark_army_daemon import router_models
    if isinstance(value, str):
        value = [part.strip() for part in value.replace("\n", ",").split(",")]
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for name in value:
        if router_models.valid_name(name) and name not in out:
            out.append(name)
        if len(out) >= router_models.MAX_MODELS:
            break
    return out


def _split_mode(value) -> str:
    """Split traffic's mode: one of the three words, anything else `off`."""
    from dark_army_daemon import split_proxy
    return split_proxy.valid_mode(value)


def _split_model(value) -> str:
    """Split traffic's model pick: a well-formed Ollama tag or `""`."""
    from dark_army_daemon import local_models
    text = value if isinstance(value, str) else ""
    return text if local_models.LOCAL_TAG_RE.fullmatch(text) else ""


def _router_key_present() -> bool:
    """Whether the model router's client key file exists (a stat)."""
    from dark_army_daemon import paths
    return os.path.isfile(paths.ROUTER_SETTINGS_PATH)


def _load_ceiling(value) -> int:
    """A stored or chosen load ceiling as an int percent; 0 is off and
    anything unparseable is the default, 50. The daemon's setter is the one
    bound (`fleet_load.clamp_ceiling`)."""
    if isinstance(value, bool):
        return 50
    try:
        return max(0, min(100, int(value)))
    except (TypeError, ValueError, OverflowError):
        return 50


def _note_broker_kill(victims) -> None:
    """Write down that the kill switch is about to end the terminal keeper, so
    its stop is not read as something that happened to the person. On the kill
    worker thread, never through the daemon loop (which may be wedged), and
    never able to delay or stop the press."""
    try:
        pid = int(paths.PTY_PID_PATH.read_text().strip())
        if pid not in {proc.pid for proc in victims}:
            return
        count = None
        try:
            host = ptyhost.current()
            if host is not None:
                count = sum(1 for t in host.terminals() if not t.exited)
        except Exception:
            logger.debug("kill switch: terminals not counted", exc_info=True)
        broker_stop.record(broker_stop.beside(paths.PTY_PID_PATH), {
            "pid": pid, "at": time.time(), "via": "kill_switch",
            "cause": "kill_switch", "terminals": count, "noted": False})
    except Exception:
        logger.debug("kill switch: the terminal host's stop was not noted",
                     exc_info=True)


class _AnswerFlight:
    """One answer handed to the daemon's loop."""

    def __init__(self, answer, deadline: float) -> None:
        self.answer = answer
        self.deadline = deadline
        self.future = None
        self.ended = False


def _answer_result(future, timeout: float) -> tuple:
    """`(ok, outcome, sentence)` of a send's future. A cancelled or raising
    future is a lost answer, never an exception here."""
    try:
        ok, detail = future.result(timeout)
    except BaseException as exc:          # CancelledError is not an Exception
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        if not future.done():
            return False, "failed", banner_answers.TIMED_OUT
        logger.warning("An answer did not go through: %s", type(exc).__name__)
        return False, "failed", banner_answers.SEND_BROKE
    outcome, sentence = banner_answers.ending(ok, detail)
    return bool(ok), outcome, sentence


class BobCompanionApp(rumps.App, DaemonObserver):
    # Immutable fallbacks for the account state `__init__` sets: every
    # writer replaces these whole, so a class-level default is never
    # mutated, and an app built without `__init__` (the tests) reads empty.
    _account_busy: frozenset = frozenset()
    _account_error: str = ""
    _account_note: str = ""
    _account_statuses: dict = MappingProxyType({})
    _account_readings: dict = MappingProxyType({})
    # Today's helper hand-offs per account (`work_record.helper_tally_since`),
    # replaced whole by `_apply_account_facts`.
    _account_helpers: dict = MappingProxyType({})
    # The second Claude account's ring and the emails each account signed in
    # with (`_account_ring_facts`), replaced whole by `_apply_limits`. The
    # emails stay on this Mac: the strip's tooltip and the panel's stdin.
    _account_ring = None
    _account_emails: dict = MappingProxyType({})
    _account_spoken: tuple = ()

    def __init__(self):
        super().__init__("Dark Army", quit_button=None)

        # The daemon and the loop it runs on live on their own thread, both
        # filled in by `_start_daemon_thread`; `_loop_ready` is set once the
        # loop exists (or the thread has given up).
        self._daemon: "Optional[BobDaemon]" = None
        self._loop: "Optional[asyncio.AbstractEventLoop]" = None
        self._loop_ready: threading.Event = threading.Event()
        # Set once the process is on its way out, so a second Restart click (or
        # the panel's button) does not start a second teardown.
        self._restarting = False
        # The emergency menu's kill-switch row, armed by one click and fired
        # by the next. The panel arms on its own surface and never reads this.
        self._kill_armed = False
        # The self-restart trio (self_restart.py). `_health_seen_tick` arms the
        # detector: the first health tick after launch never restarts, so the
        # window between __init__ and _start_daemon_thread cannot be read as a
        # death. `_restart_gave_up` latches once the hourly allowance is spent.
        # `_auto_restart_pending` is the *only* thing that tells `_restart_now`
        # this teardown was Dark Army's own idea — a person's press leaves it False,
        # writes no stamp and is never counted or refused.
        self._health_seen_tick = False
        self._restart_gave_up = False
        self._auto_restart_pending = False
        # Snapshotted key currently held down for MacWhisper, or None.
        # A re-recorded shortcut mid-hold must not strand the old key.
        self._dictation_hold = None
        self._dictation_timer = None
        self._dictation_deadline = None
        # The two long jobs a panel row can start. They used to be debounced by
        # taking the callback off a menu item; with no menu they are flags, and
        # they ride down in the settings block so the row can grey itself.
        self._rebuilding = False
        # What the last rebuild did, for the panel's context push and the
        # daemon's `rebuild` section (`_rebuild_facts`). Seeded from the stamp
        # a successful rebuild left, so a fresh process does not forget it
        # landed. Replaced whole, never mutated in place.
        self._rebuild: dict = self._seed_rebuild()
        # Roots whose pack install is in flight. A set, not a bool: two
        # projects can be installing at once, and the panel greys per row.
        self._pack_installing = set()
        # The other Claude accounts (`docs/launch-accounts.md`): ids whose
        # Add / Remove / Repair is running on its `account-setup` worker (and
        # `"new"` for an add with no id yet), the last refusal in words for
        # the Settings row, and what the limits worker last read off each
        # folder and the daemon — `{id: status}` and `{id: reading}`. All
        # main-thread state, replaced whole.
        self._account_busy: set = set()
        self._account_error: str = ""
        self._account_note: str = ""
        self._account_statuses: dict = {}
        self._account_readings: dict = {}
        self._account_helpers: dict = {}
        # Asked once: `_push_panel_context` runs on every panel action.
        self._pack_root = pack_install.pack_root()
        # Per-root `host/build.sh` stats. Filled on the limits worker (and
        # when enrolment.json actually changes), never on every context push.
        self._pack_self_roots: list[str] = []
        self._pack_self_roots_mtime = None
        # Per-category counts driving the menu-bar strip (see _render_strip). All
        # four come from the daemon's single bucketing (BobDaemon._activity_counts),
        # so the strip, the menu sections and the simulator HUD always agree.
        self._working_count = 0
        self._idle_count = 0
        self._attention_count = 0
        self._subagent_count = 0
        # Menu-bar strip animation state (see _animate_icon)
        self._anim_i = 0
        # The strip's own clock, owned by the instance so `_animate_icon` can
        # re-arm it between ICON_TICK and ICON_TICK_REST (`_strip_clock_set`).
        # Constructing a rumps.Timer allocates no NSTimer; `main()` starts it.
        self._strip_timer = rumps.Timer(self._animate_icon, ICON_TICK)
        self._frame_cache: dict = {}                 # name -> NSImage
        self._usage_cache: dict = {}                 # usage ring lanes -> (NSImage, baseline)
        # Which rung of STRIP_LADDER the strip settled on, and the reading it was
        # measured against. Remembered so the width search runs when the numbers
        # change rather than four times a second.
        self._strip_key = None
        self._strip_level = 0
        # Notifications held off until this wall-clock time, 0 for not at all
        # (`_on_pause_notifications`). In memory on purpose: a restart forgets
        # it, which is the safe direction.
        self._banners_paused_until = 0.0
        # What the button currently shows, and its measured width (None when the
        # strip was rendered without measuring). See _render_strip.
        self._strip_sig = None
        self._strip_width = None
        self._strip_title_cache: dict = {}   # sig -> NSMutableAttributedString
        self._fonts = None
        self._notifications: list[dict] = []
        self._agents_snapshot: dict = {}       # latest detailed_snapshot from the daemon
        # The account's rate-limit windows (`limits.snapshot`), refreshed off the
        # main thread by _refresh_limits. Feeds the 5H chip on the strip and the
        # panel's usage chips, so the two can never disagree.
        self._limits: dict = {}
        # Grok's weekly window, from a live billing fetch. Separate from
        # `_limits` on purpose: different account, different source, own chip.
        self._grok_limits: dict = {}
        self._codex_limits: dict = {}

        prefs = _reconciled_launcher(load_preferences())

        # Build-staleness safeguard — surfaced only when the repo source is
        # locatable (dev checkout, or a .app that lives inside the repo). See
        # dev_build.py. It reaches the user through the panel's context now, not
        # through a menu row.
        self._repo_root = dev_build.find_repo_root()
        # Read once, now: a rebuild replaces the bundle under this process.
        dev_build.security_scan()
        self._pack_self_root = ""
        if self._repo_root is not None:
            try:
                from dark_army_daemon import enrollment as _enrollment
                self._pack_self_root = _enrollment.normalise(
                    str(dev_build.main_checkout(self._repo_root)))
            except Exception:
                self._pack_self_root = str(self._repo_root)

        # Every preference, as plain state.
        #
        # These used to *be* their menu items — `sender.state` was the model, and
        # the toggle read and wrote it in place. With the dropdown gone there is
        # no sender and no row to hold a checkmark, so the values live here and
        # are pushed to the panel with the rest of the context. That is the right
        # way round anyway: a preference is a fact about the app, not about a
        # widget that happens to be on screen.
        self._settings: dict = {
            # Persisted here rather than only in the daemon's config: with the
            # daemon not yet connected there was nothing to read the choice back
            # from, so a picked timeout silently reverted to 5 minutes on relaunch.
            "session_timeout": int(prefs.get("session_timeout", 300)),
            # Where the board is kept (offsite.py); the daemon reads the
            # file itself, this keeps the value in the panel's context.
            "board_source": str(prefs.get("board_source", "local")),
            # The ⋯ row is gone; still loaded so a stored false wins.
            "session_title": bool(prefs.get("session_title", True)),
            "notification_sound": bool(prefs.get("notification_sound", True)),
            # A separate choice from the chime, because the two fail in opposite
            # directions: the chime is easy to miss and the banner is hard to
            # ignore, and someone who wants one rarely wants both.
            "notification_banners": bool(prefs.get("notification_banners", True)),
            # Dark Army's channel — the only route that reaches *into* a session. Off
            # by default and never opted in for new installs, because unlike
            # every other row here it cannot take effect on a session that is
            # already open: it is a launch flag, so switching it on hands over a
            # command rather than changing anything on screen.
            "channel_enabled": bool(prefs.get("channel_enabled", False)),
            # What Dark Army does with a session that has run out of context: type
            # `/compact` into its own terminal or a Terminal window, or wake you
            # up to type it. Only ever reaches a session whose terminal can take
            # the keystroke, so any other session is never touched.
            "auto_compact": bool(prefs.get("auto_compact", True)),
            # Carry a session on by typing `continue` once its usage limit
            # has reset (limit_resume.py), instead of leaving it for you.
            "limit_resume": bool(prefs.get("limit_resume", True)),
            # The Chief Agent's Rebuild & restart (daemon_rebuild.py).
            "chief_rebuilds": bool(prefs.get("chief_rebuilds", True)),
            # A Lead's fast track (daemon_fast_track.py). Off until pressed.
            "fast_track": bool(prefs.get("fast_track", False)),
            # The Delivery Agent's own repairs (daemon_factory_fix.py). Off
            # until pressed.
            "factory_fixes": bool(prefs.get("factory_fixes", False)),
            # A deploy's own repair of a red test. Off until pressed.
            "deploy_repairs": bool(prefs.get("deploy_repairs", False)),
            # The repo-economy switches: learned command facts, the stuck-turn
            # watch, unused-tool-server suggestions (all on) and the nudge
            # (off until the person turns it on).
            "repo_facts_enabled": bool(prefs.get("repo_facts_enabled", True)),
            "stuck_turn_enabled": bool(prefs.get("stuck_turn_enabled", True)),
            "tool_suggestions_enabled": bool(
                prefs.get("tool_suggestions_enabled", True)),
            "stuck_nudge_enabled": bool(prefs.get("stuck_nudge_enabled", False)),
            # Scheduled maintenance (docs/maintenance-runs.md): off until
            # the person turns it on; one switch per chore and the night
            # window's start hour.
            "maintenance_enabled": bool(prefs.get("maintenance_enabled", False)),
            "maintenance_hour": maintenance.clean_hour(
                prefs.get("maintenance_hour", maintenance.DEFAULT_HOUR)),
            "maintenance_docs": bool(prefs.get("maintenance_docs", True)),
            "maintenance_sweep": bool(prefs.get("maintenance_sweep", True)),
            "maintenance_crew": bool(prefs.get("maintenance_crew", False)),
            "maintenance_full_tests": bool(
                prefs.get("maintenance_full_tests", False)),
            # Reply by typing onto the session's own input line in its terminal,
            # so a session need not be started with the channel command to
            # be answered. Off for the MVP; see preferences.DEFAULTS.
            "typed_reply": bool(prefs.get("typed_reply", False)),
            # Whether Dark Army may start a session from a board card at all — the one
            # switch here that removes a *capability* rather than changing what
            # an existing one does. See preferences.DEFAULTS for why it is on.
            "board_dispatch": bool(prefs.get("board_dispatch", True)),
            # Legacy tick, kept so a downgraded build reads a consistent
            # answer: written true, and a stored false reads as the own
            # terminal. See preferences.DEFAULTS.
            "board_own_terminal": bool(prefs.get("board_own_terminal", False)),
            # Where a started card's terminal opens: "own" or "terminal"
            # (a stored "editor" reads as "own"), or "" for "read
            # board_own_terminal" (see preferences.DEFAULTS).
            "board_launcher": _launcher_value(prefs.get("board_launcher", "")),
            # Whether Dark Army starts the head of a project's queue by itself.
            # Beside `board_dispatch` because it is the narrower half of the
            # same capability: that switch removes launching entirely, this
            # one leaves the gate and the order and removes only the press.
            "board_autostart": bool(prefs.get("board_autostart", True)),
            # Group new cards into epics automatically (`docs/epics.md`); the
            # "Regroup now" press works whatever this says.
            "board_epics": bool(prefs.get("board_epics", True)),
            # Where Lead Agents makes a new project; "" = inferred.
            "projects_folder": (prefs.get("projects_folder")
                                if isinstance(prefs.get("projects_folder"), str)
                                else ""),
            # How many agents may work at once in one project — the waiting
            # rule itself. Read as an int and left unclamped here: the daemon's
            # own setter is where an out-of-range value is refused, so there is
            # one bound rather than two that can drift.
            "board_parallel": int(prefs.get("board_parallel", 1) or 1),
            # The load ceiling, stored raw; the daemon's setter clamps.
            "board_load_ceiling": _load_ceiling(
                prefs.get("board_load_ceiling", 50)),
            # The Default assistant; the daemon's setter normalises.
            "default_tool": str(prefs.get("default_tool") or "claude"),
            # Dark Army's helpers on the local model; `""` is Claude.
            "helpers_local_model": str(prefs.get("helpers_local_model") or ""),
            # Comm's + may offer Lead Agents on the local model.
            "mission_local_enabled": prefs.get("mission_local_enabled") is True,
            "mission_local_model": str(prefs.get("mission_local_model") or ""),
            # The model router: the switch and the typed names, tolerant of
            # any other type (`docs/local-model.md`).
            "model_router_enabled": prefs.get("model_router_enabled") is True,
            "model_router_models": _router_names(
                prefs.get("model_router_models")),
            # Split traffic: the mode (`off` unless one of the three words)
            # and the Ollama tag it runs on (`""` is the default).
            "local_split_mode": _split_mode(prefs.get("local_split_mode")),
            "local_split_model": _split_model(prefs.get("local_split_model")),
            # Re-runs of a GitHub run no runner picked up; the daemon clamps.
            "deploy_ci_reruns": _ci_reruns(prefs.get("deploy_ci_reruns", 2)),
            # Big test runs at once; the tool reads the file itself.
            "suite_parallel": _suite_parallel(prefs.get("suite_parallel", 2)),
            # And the projects that say otherwise. Unclamped here for
            # `board_parallel`'s reason: one bound, at the daemon.
            "board_parallel_by_root": (
                dict(prefs.get("board_parallel_by_root") or {})
                if isinstance(prefs.get("board_parallel_by_root"), dict)
                else {}),
            # And the projects whose card isolation is switched off. Held
            # raw; the daemon's setter keeps only real `False` entries.
            "board_isolation_by_root": (
                dict(prefs.get("board_isolation_by_root") or {})
                if isinstance(prefs.get("board_isolation_by_root"), dict)
                else {}),
            # And the quiet projects: no chime, banner or phone buzz. Held
            # raw; the daemon's setter keeps only real `True` entries.
            "alerts_quiet_by_root": (
                dict(prefs.get("alerts_quiet_by_root") or {})
                if isinstance(prefs.get("alerts_quiet_by_root"), dict)
                else {}),
            # And the projects whose agents may open GitHub issues
            # (`docs/agent-issues.md`). Held raw; only `True` counts.
            "agent_issues_by_root": (
                dict(prefs.get("agent_issues_by_root") or {})
                if isinstance(prefs.get("agent_issues_by_root"), dict)
                else {}),
            # And where each project deploys to (`docs/deploy.md`). Held
            # raw; the daemon's setter cleans every entry.
            "deploy_remote_by_root": (
                dict(prefs.get("deploy_remote_by_root") or {})
                if isinstance(prefs.get("deploy_remote_by_root"), dict)
                else {}),
            # Which model each agent and helper runs on, as stored: the
            # machine-wide table and the per-project override map. Held raw
            # here — the push resolves the global table and the daemon's
            # setters validate — so a stored entry Dark Army does not know
            # is neither launched nor silently rewritten.
            "agent_models": (
                dict(prefs.get("agent_models") or {})
                if isinstance(prefs.get("agent_models"), dict) else {}),
            "agent_models_by_root": (
                dict(prefs.get("agent_models_by_root") or {})
                if isinstance(prefs.get("agent_models_by_root"), dict)
                else {}),
            # And the same two tables for the reasoning effort, held raw for
            # the same reason (`agent_efforts`, `agent_efforts_by_root`).
            "agent_efforts": (
                dict(prefs.get("agent_efforts") or {})
                if isinstance(prefs.get("agent_efforts"), dict) else {}),
            "agent_efforts_by_root": (
                dict(prefs.get("agent_efforts_by_root") or {})
                if isinstance(prefs.get("agent_efforts_by_root"), dict)
                else {}),
            # The version of the model-per-role table the one-time reset ran
            # for (`_reset_role_table`).
            "agent_models_role_table": int(
                prefs.get("agent_models_role_table", 0) or 0),
            # The panel's size as a percent of the design. 100 is the default
            # because an upgrade must change nothing on screen; the offered
            # steps live in the panel's PanelScale; the key is never renamed;
            # an out-of-range stored value is drawn at 100 rather than refused.
            "panel_scale": int(prefs.get("panel_scale", 100) or 100),
            # The cyber cursor in the hosted terminal. On by default; the
            # daemon never reads it.
            "cyber_cursor": bool(prefs.get("cyber_cursor", True)),
            # The opaque look from before Liquid Glass. Off by default; a
            # panel-only look, the daemon never reads it.
            "classic_look": bool(prefs.get("classic_look", False)),
            # *Always dark* for the new look. Off by default; a panel-only
            # look, the daemon never reads it.
            "always_dark": bool(prefs.get("always_dark", False)),
            # Hosted terminals draw as a chat. On by default; the
            # daemon never reads it.
            "comm_chat": bool(prefs.get("comm_chat", True)),
            # One line per card on the panel's board. Off by default; the
            # daemon never reads it.
            "board_compact": bool(prefs.get("board_compact", False)),
            # Prep and Backlog in epic boxes. On by default.
            "board_show_epics": bool(prefs.get("board_show_epics", True)),
            # The order inside each column, and whether it is turned round.
            "board_sort": str(prefs.get("board_sort", "score")),
            "board_sort_turned": bool(prefs.get("board_sort_turned", False)),
            # The phone's Magpie tile switch. The daemon reads it; the row's
            # words read what the daemon found (`magpie_installed`, added to the context push).
            "magpie_enabled": bool(prefs.get("magpie_enabled", True)),
            # Whether the phone listener is up. Off by default — see
            # preferences.DEFAULTS: this is the first time Dark Army's data leaves
            # loopback.
            "lan_access": bool(prefs.get("lan_access", False)),
            # Whether the phone keeps working away from home, through the
            # sealed relay. Its own consent key beside `lan_access` — new
            # reach, new switch. Off by default; see preferences.DEFAULTS.
            "remote_access": bool(prefs.get("remote_access", False)),
            # Whether the Mac also holds a live socket per paired phone to
            # the socket relay — the away link's fast lane, a trial. Its
            # own key; inert without `remote_access`. Off by default; see
            # preferences.DEFAULTS.
            "relay_ws": bool(prefs.get("relay_ws", False)),
            # Whether a raised alert also buzzes the paired phone through
            # the relay's push route. A mute on the buzzes alone — the away
            # path itself stays `remote_access`'s decision.
            "phone_push": bool(prefs.get("phone_push", True)),
            "analytics_enabled": bool(prefs.get("analytics_enabled", True)),
            "analytics_review_enabled": bool(
                prefs.get("analytics_review_enabled", True)),
            # The level the phone is buzzed at on a low battery; 0 is off.
            "battery_buzz_percent": _battery_level(prefs.get("battery_buzz_percent", 0)),
            # The other Claude accounts (docs/launch-accounts.md), already
            # cleaned by `load_preferences`: the switch, the list and
            # "Sessions start on".
            "launch_accounts_enabled": prefs.get("launch_accounts_enabled") is True,
            "launch_accounts": list(prefs.get("launch_accounts") or []),
            "launch_account_choice": str(prefs.get("launch_account_choice") or "auto"),
            # "Helpers use": `main` or an account id; desk-only.
            "helper_account_choice": str(prefs.get("helper_account_choice") or "main"),
            # The two limits and the hand-off switch, read through the same
            # closed lists the setters use: an unknown value reads its default.
            "launch_account_five_hour_percent": _account_threshold(
                prefs.get("launch_account_five_hour_percent"), "five"),
            "launch_account_seven_day_percent": _account_threshold(
                prefs.get("launch_account_seven_day_percent"), "seven"),
            "account_handoff_enabled": prefs.get("account_handoff_enabled") is True,
            "account_early_move_enabled":
                prefs.get("account_early_move_enabled") is not False,
            # Empty dict means no shortcut recorded. A recorded triple is
            # {key_code, modifiers, label}; anything else is treated as none.
            "dictation_shortcut": (
                prefs.get("dictation_shortcut")
                if isinstance(prefs.get("dictation_shortcut"), dict)
                else {}
            ),
            # Hold to talk to Lead Agents from any app. Off by default;
            # the key reads the default when the stored value is malformed.
            "talk_enabled": prefs.get("talk_enabled") is True,
            "talk_to_chief": prefs.get("talk_to_chief") is not False,
            "talk_shortcut": _talk_shortcut_or_default(
                prefs.get("talk_shortcut")),
            # Whether a card arriving in Done disposes the terminal tab.
            # On by default since 30 Aug 2026 — see preferences.DEFAULTS:
            # a cleared-but-open tab opens a fresh empty session that shows
            # up as a ghost row. The literal here matches DEFAULTS so the
            # two can never silently disagree.
            "board_close_terminal": bool(
                prefs.get("board_close_terminal", True)),
            "channel_command": channel_install.launch_command(),
            "hooks_installed": hooks.are_claude_hooks_installed(),
            "version": get_version(),
        }
        # Idempotent, and cheap enough to do on every launch: it is the only way
        # a settings.json restored from another machine, or edited by hand,
        # still has Dark Army holding the tab pen.
        hooks.set_title_env()
        # The channel script is a *copy* living outside the bundle, so an app
        # update leaves the old one behind — and it fails invisibly: the stale
        # copy still speaks the handshake, so sessions look reachable while
        # every new field the daemon expects is missing. Caught exactly that
        # way, by a reply that the daemon refused for a session that plainly
        # had a channel. Idempotent, and the same argument as the hook
        # auto-update above. On a worker, exactly as `_set_channel` runs it:
        # both halves shell out to `claude mcp` / `codex mcp` with 20s
        # timeouts each, and this used to run on the main thread *before the
        # status item existed* — a slow CLI froze the launch for the duration.
        # The install itself skips the CLI entirely when the recorded install
        # is still current, so the ordinary launch costs one file read.
        if self._settings["channel_enabled"]:
            threading.Thread(target=self._install_channel_quietly,
                             name="channel-install-launch", daemon=True).start()

        _repair_login_item_if_stale()

        # The panel. It is now the *only* surface: the dropdown that used to
        # repeat these rows — sessions, notifications, usage, settings — is gone,
        # because everything it said the panel says better and none of it was
        # said in two places on purpose.
        self._panel = PanelProcess(on_action=self._on_panel_action)
        # The context push's cached probes (build staleness, accessibility,
        # MacWhisper), refreshed by the limits worker every 30s. None until
        # the first reading; `_push_panel_context` computes inline once if a
        # gesture beats the worker.
        self._panel_probes: dict | None = None
        # Banner delivery. Constructed here and authorised from the first run
        # loop tick (see main()): the prompt needs a run loop to answer into, and
        # there is none until rumps starts one.
        self._notifier = notifier.Notifier(on_action=self._on_notification_action,
                                           on_status=self._on_notification_status)
        #: The last explicit notification authorization status, in
        #: `notifier.STATUSES`' words. `unknown` until the first read lands;
        #: shipped down the context so the panel can offer Notification
        #: Settings on an explicit denial and nothing else.
        self._notification_status = notifier.STATUS_UNKNOWN

        # No menu at all, in the normal case — the panel draws both clicks' windows.
        # The native rows come back only while the window cannot open, so
        # Restart and Quit can never become unreachable.
        self.menu = []
        self._install_emergency_menu_if_needed()
        self._check_notification_buttons()

        # No seed icon: _animate_icon paints the strip on its first tick, offline
        # glyph included. Seeding self.icon here would put an image on the button
        # that nothing ever clears — the bug this whole path was rewritten to
        # avoid — so the button starts empty and stays title-only.
        self.title = ""
        self._refresh_build_status()
        # rumps timers wait out their first interval; don't leave the Grok chip
        # blank for 30s after launch when one request would fill it.
        self._refresh_limits(None)

    @property
    def _daemon_alive(self) -> bool:
        """Whether the strip has anything truthful to say — i.e. the daemon
        thread is up. A dead thread must paint the disconnected glyph rather
        than stale counts, and an empty title is worse than either: macOS fills
        one in with the application's name, which is what "the menu bar shows
        the app's name" was."""
        thread = getattr(self, "_daemon_thread", None)
        return thread is not None and thread.is_alive()

    # --- Lifecycle ---

    def _start_daemon_thread(self):
        """Build the daemon from the stored settings and start the thread that
        runs it, waiting at most five seconds for that thread's loop to exist.
        Called once, on the AppKit thread, from `main()`."""
        self._daemon = BobDaemon(
            observer=self, headless=False,
            session_timeout=int(self._settings["session_timeout"]))
        # Count (anonymously) each time a settings-file guard trips; track()
        # takes its own lock, never blocks and never raises.
        preferences.set_guard_reporter(
            lambda guard, dropped: self._daemon.analytics().track(
                "preferences_guard_tripped",
                {"guard": guard, "keys_dropped": dropped}))
        # How many changed kit files a project keeps that have a newer
        # version; called on the pack worker.
        pack_install.set_kept_reporter(
            lambda count: self._daemon.analytics().track(
                "agent_pack_files_kept", {"count": count}))
        # An install press or a Lead's new project finished; kinds are
        # counted, never named.
        def installed(profile, outcome):
            ids = pack_render.profile_ids(profile)
            shipped = ("web", "ios", "mac")
            props = {"outcome": outcome, "kinds": len(ids),
                     "own": sum(1 for kind in ids if kind not in shipped)}
            props.update({kind: kind in ids for kind in shipped})
            self._daemon.analytics().track("agent_pack_installed", props)

        pack_install.set_install_reporter(installed)
        # Restore the persisted mute state — the daemon defaults to on.
        self._daemon.notification_sound_enabled = bool(
            self._settings["notification_sound"]
        )
        self._daemon.auto_compact_enabled = bool(self._settings["auto_compact"])
        self._daemon.limit_resume_enabled = bool(
            self._settings.get("limit_resume", True))
        self._daemon.chief_rebuilds_enabled = bool(
            self._settings.get("chief_rebuilds", True))
        self._daemon.fast_track_enabled = bool(
            self._settings.get("fast_track", False))
        self._daemon.factory_fixes_enabled = bool(
            self._settings.get("factory_fixes", False))
        self._daemon.deploy_repairs_enabled = bool(
            self._settings.get("deploy_repairs", False))
        self._feed_maintenance()
        self._daemon.typed_reply_enabled = bool(
            self._settings.get("typed_reply", False))
        # Tell the daemon whether this Mac can rebuild and what the button
        # says, before its loop exists (nothing else touches it yet).
        self._tell_daemon_rebuild()
        # The ⋯ row is gone; a stored false still wins so an upgrade does
        # not start sending opening-prompt text off the machine.
        self._daemon.session_title_enabled = bool(
            self._settings.get("session_title", True))
        self._daemon.board_dispatch_enabled = bool(
            self._settings.get("board_dispatch", True))
        self._daemon.board_own_terminal_enabled = bool(
            self._settings.get("board_own_terminal", False))
        self._daemon.board_launcher = str(
            self._settings.get("board_launcher", "") or "")
        self._daemon.board_autostart_enabled = bool(
            self._settings.get("board_autostart", True))
        self._daemon.magpie_enabled = bool(
            self._settings.get("magpie_enabled", True))
        self._daemon.board_epics_enabled = bool(
            self._settings.get("board_epics", True))
        self._daemon.board_show_epics = bool(
            self._settings.get("board_show_epics", True))
        sort = self._settings.get("board_sort", "score")
        self._daemon.board_sort = sort if sort in BOARD_SORTS else "score"
        self._daemon.board_sort_turned = bool(
            self._settings.get("board_sort_turned", False))
        # Where a new project goes; a non-string is read as "not set".
        folder = self._settings.get("projects_folder", "")
        self._daemon.projects_folder_override = (
            folder.strip() if isinstance(folder, str) else "")
        # Through the clamping setter, not a plain attribute write: a
        # hand-edited preferences.json is exactly the case the clamp exists
        # for, and startup is where such a file first arrives.
        self._daemon.set_board_parallel(
            self._settings.get("board_parallel", 1))
        # And the load ceiling, through its clamping setter.
        self._daemon.set_board_load_ceiling(
            self._settings.get("board_load_ceiling", 50))
        # And the Default assistant, through its normalising setter.
        self._daemon.set_default_tool(
            self._settings.get("default_tool", "claude"))
        # And the helpers' model, through its shape-checking setter.
        self._daemon.set_helpers_local_model(
            self._settings.get("helpers_local_model", ""))
        # And Lead Agents' local conversations, switch and model.
        # `mission_local_enabled` is no longer handed over (2026-12-20): its
        # Settings row is gone and Support Agents is the one local door, so
        # Comm's + stays on Claude whatever an old file says.
        self._daemon.set_mission_local_model(
            self._settings.get("mission_local_model", ""))
        # And the model router's switch and names (a whole-attribute swap).
        self._daemon.set_model_router(
            self._settings.get("model_router_enabled", False),
            self._settings.get("model_router_models", []),
            _router_key_present())
        # And split traffic's mode and model (the daemon starts the proxy).
        self._daemon.set_local_split(
            self._settings.get("local_split_mode", "off"),
            self._settings.get("local_split_model", ""))
        # And the deploy watch's re-run count, through its clamping setter.
        self._daemon.set_deploy_ci_reruns(
            self._settings.get("deploy_ci_reruns", 2))
        # And the per-project dials, through the same clamp for the same
        # reason. An unusable entry is dropped by the setter rather than
        # failing the lot.
        self._daemon.set_board_parallel_overrides(
            self._settings.get("board_parallel_by_root", {}))
        # And the projects with card isolation switched off, through the
        # daemon's own setter, so a switch survives a restart.
        self._daemon.set_board_isolation_overrides(
            self._settings.get("board_isolation_by_root", {}))
        # And the quiet projects, so a quiet switch survives a restart.
        self._daemon.set_alerts_quiet_roots(
            self._settings.get("alerts_quiet_by_root", {}))
        self._daemon.set_agent_issue_roots(
            self._settings.get("agent_issues_by_root", {}))
        # And where each project deploys to, through the daemon's cleaning
        # setter so a hand-edited remote that could reach git as an option
        # is dropped here.
        self._daemon.set_deploy_remotes(
            self._settings.get("deploy_remote_by_root", {}))
        # Which model each agent runs on: the stored tables, through the
        # daemon's own cleaning setters so a hand-edited name is dropped
        # here and never reaches an argv.
        self._reset_role_table()
        self._daemon.set_agent_models(
            self._settings.get("agent_models", {}))
        self._daemon.set_agent_model_overrides(
            self._settings.get("agent_models_by_root", {}))
        self._daemon.set_agent_efforts(
            self._settings.get("agent_efforts", {}))
        self._daemon.set_agent_effort_overrides(
            self._settings.get("agent_efforts_by_root", {}))
        # Which Claude account each launch runs on: the switch, the accounts
        # and "Sessions start on", cleaned by `load_preferences` and again by
        # the daemon's setters. Readiness arrives with the first limits tick.
        self._daemon.set_launch_accounts_enabled(
            self._settings.get("launch_accounts_enabled", False))
        self._daemon.set_launch_accounts(
            self._settings.get("launch_accounts", []))
        self._daemon.set_launch_account_choice(
            self._settings.get("launch_account_choice", "auto"))
        self._daemon.set_helper_account_choice(
            self._settings.get("helper_account_choice", "main"))
        self._daemon.set_account_thresholds(
            self._settings.get("launch_account_five_hour_percent", 90),
            self._settings.get("launch_account_seven_day_percent", 97))
        self._daemon.set_account_handoff_enabled(
            self._settings.get("account_handoff_enabled", False))
        self._daemon.set_account_early_move_enabled(
            self._settings.get("account_early_move_enabled", True))
        self._daemon.board_close_terminal_enabled = bool(
            self._settings.get("board_close_terminal", True))
        # The stored timeout is the one value the daemon reads, handed over
        # once before the loop exists — the same shape as the chime write
        # above. A stored press from an older picker still wins; 0 (Never)
        # is no longer a setting and becomes the five-minute default.
        self._daemon.set_session_timeout(int(self._settings["session_timeout"]))
        # Stash only: the loop does not exist yet. `run()` starts the LAN
        # listener after the loopback API binds, so a collision on 19875
        # cannot take the panel down with it.
        self._daemon.set_lan_access(bool(self._settings.get("lan_access", False)))
        # Same stash-then-apply as the LAN flag: `run()` starts the relay
        # connector after the loopback API binds.
        self._daemon.set_remote_access(
            bool(self._settings.get("remote_access", False)))
        # The socket lane's flag, stashed the same way; `run()` starts it
        # after the connector, and only while away access is on.
        self._daemon.set_relay_ws(
            bool(self._settings.get("relay_ws", False)))
        # A plain bool the alert drain reads at the moment of use — nothing
        # to schedule, so this one is applied, not stashed.
        self._daemon.set_phone_push(
            bool(self._settings.get("phone_push", True)))
        self._daemon.set_analytics_enabled(
            bool(self._settings.get("analytics_enabled", True)))
        self._daemon.set_analytics_review_enabled(
            bool(self._settings.get("analytics_review_enabled", True)))
        self._daemon.set_repo_facts_enabled(
            bool(self._settings.get("repo_facts_enabled", True)))
        self._daemon.set_stuck_turn_enabled(
            bool(self._settings.get("stuck_turn_enabled", True)))
        self._daemon.set_tool_suggestions_enabled(
            bool(self._settings.get("tool_suggestions_enabled", True)))
        self._daemon.set_stuck_nudge_enabled(
            bool(self._settings.get("stuck_nudge_enabled", False)))
        self._daemon.set_battery_buzz_percent(
            self._settings.get("battery_buzz_percent", 0))

        thread = threading.Thread(target=self._serve_daemon, daemon=True)
        self._daemon_thread = thread
        thread.start()
        # Bounded: the AppKit thread never waits longer than this on the daemon.
        self._loop_ready.wait(5)

    def _serve_daemon(self) -> None:
        """The daemon thread's whole life: make a loop, publish it, run the
        daemon on it until `run()` returns. `_loop_ready` is set the moment
        the loop exists and again on the way out, so a failure before that
        point cannot leave `_start_daemon_thread` waiting out its timeout."""
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            self._loop_ready.set()
            loop.run_until_complete(self._daemon.run())
        except Exception:
            logger.exception("The daemon's loop stopped on an error")
        else:
            logger.info("The daemon's loop finished")
        finally:
            self._loop_ready.set()

    # --- What the daemon reports (these run on the daemon's own thread) ---

    def on_notification_change(self, notifications: list[dict]) -> None:
        """Cards the daemon is holding. Nothing here draws them any more — the
        panel reads them from `/api/state` and the banners come through
        `on_alerts` — but the strip's alert dot is fed from the counts, and a
        surface that wants the list can still have it."""
        self._notifications = notifications

    def on_activity_change(
        self, working_count: int, idle_count: int, _attention_count: int,
        subagent_count: int,
    ) -> None:
        """The session buckets. The waiting one is not read: the red number
        is what needs the person (`on_needs_you_change`)."""
        changed = (working_count, idle_count, subagent_count) != (
            getattr(self, "_working_count", 0), getattr(self, "_idle_count", 0),
            getattr(self, "_subagent_count", 0))
        self._working_count = working_count
        self._idle_count = idle_count
        self._subagent_count = subagent_count
        # A count change pokes the strip on the main thread: it is redrawn at
        # once and its clock put back on ICON_TICK if somebody started working,
        # rather than waiting out the resting tick. No timer is touched here.
        if changed:
            callAfter(self._strip_wake)

    def on_needs_you_change(self, count: int) -> None:
        """The one need-you number (`BobDaemon.needs_you_snapshot`), on the
        strip and on the panel's Dock icon. `_badge_wake` only queues a line,
        never blocks and never spawns."""
        self._attention_count = count
        callAfter(self._strip_wake)
        callAfter(self._badge_wake)

    def on_agents_change(self, snapshot: dict) -> None:
        """Latest rich agent snapshot from the daemon (called off the main
        thread). Just cache it — the panel reads the same snapshot from the
        daemon's API directly, so nothing here has to redraw on a push."""
        self._agents_snapshot = snapshot or {}
        # Enrol/un-enrol rewrites enrollment.json. One stat here; the
        # per-root walk runs on a worker only when that file actually moved.
        try:
            mtime = self._enrollment_mtime()
        except Exception:
            return
        if mtime == getattr(self, "_pack_self_roots_mtime", None):
            return
        self._pack_self_roots_mtime = mtime

        def work():
            try:
                roots = pack_install.self_roots()
            except Exception:
                roots = []
            callAfter(self._apply_pack_self_roots, roots, mtime)

        threading.Thread(target=work, name="pack-self-roots", daemon=True).start()

    def on_alerts(self, alerts: list[dict]) -> None:
        """Interruptions the daemon has decided on, for us to actually post.

        Arrives on the daemon's loop thread and ends in AppKit, so it hops. The
        daemon drains its queue when it hands these over: what we do not post
        here is gone, which is the right trade — an alert is about right now, and
        replaying an afternoon's worth on the next tick is how an app gets muted.
        """
        if not alerts:
            return
        callAfter(self._post_alerts, alerts)

    def on_answer_lost(self, session_id: str, why: str) -> None:
        """An answer that waited was refused. Arrives on the daemon's loop."""
        callAfter(self._post_answer_lost, session_id, why)

    def on_dictation_clip(self, ident: str, pcm: bytes, lang: str) -> bool:
        """A paired device's clip for the panel. Arrives on an executor
        thread and only queues a line: no AppKit, so no `callAfter`."""
        return self._panel.clip_words(ident, pcm, lang)

    def on_dictation_drop(self, ident: str) -> None:
        self._panel.drop_clip(ident)

    def _post_answer_lost(self, session_id: str, why: str) -> None:
        if self._settings["notification_banners"]:
            self._notifier.post_failed(
                session_id, banner_answers.ending(False, why)[1])

    def _post_settings_shrink_notice(self, finding) -> bool:
        """Main thread. One banner for a launch that found the settings cut
        down, then the memory so the next launch in that state stays quiet.
        Not gated by `notification_banners`: that switch may be what was lost."""
        posted = False
        try:
            posted = bool(self._notifier.post_notice(
                SETTINGS_SHRINK_IDENT, SETTINGS_SHRINK_TITLE,
                settings_shrink_body(finding)))
        except Exception:
            logger.warning("Could not post the settings notice", exc_info=True)
        # Remembered whether or not a banner could be drawn: the log line was
        # written, and a Mac with no bundle would otherwise retry for ever.
        preferences.remember_shrink_warned(finding)
        if self._daemon is None:
            logger.debug("settings shrink event skipped: no daemon yet")
        else:
            try:
                self._daemon.analytics().track(
                    "preferences_shrink_warned",
                    {"reason": finding.reason,
                     "keys_dropped": preferences.keys_dropped_bucket(
                         finding.dropped),
                     "posted": bool(posted)})
            except Exception:
                logger.debug("settings shrink event failed", exc_info=True)
        return posted

    def _row_for(self, session_id: str) -> tuple:
        """`(row, bucket)` of a live session in the last snapshot, else
        `(None, "")`. Finished rows are gone as far as an answer is concerned."""
        snapshot = getattr(self, "_agents_snapshot", None) or {}
        for bucket, rows in snapshot.items():
            if bucket == "finished" or not isinstance(rows, list):
                continue
            for row in rows:
                if (isinstance(row, dict)
                        and str(row.get("session_id") or "") == session_id):
                    return row, bucket
        return None, ""

    def _compose_alert(self, alert: dict) -> dict:
        """What this alert's notification says and offers. Reads the last
        snapshot and one open prompt; calls nothing on the daemon. A read that
        fails costs the buttons, never the notification."""
        try:
            sid = str(alert.get("session_id") or "")
            row, bucket = self._row_for(sid)
            prompt = None
            rid = str(alert.get("request_id") or "")
            if rid and self._daemon is not None:
                prompt = self._daemon._permission_requests.get(rid)
                if not isinstance(prompt, dict):
                    prompt = None
            takes_reply = bool(
                row and bucket in BobDaemon._REPLY_BUCKETS
                and BobDaemon._row_takes_typed_reply(row))
            return banner_answers.compose(alert, row, prompt, takes_reply)
        except Exception:
            logger.warning("Could not compose a notification", exc_info=True)
            return {}

    def _post_alerts(self, alerts: list[dict]) -> None:
        """Main thread. Checked here rather than in `on_alerts` so the preference
        is read at the moment of posting, the same discipline as the chime. A
        pause reads the clock here too, so an open menu that stops a timer
        cannot stretch it; what it drops still waits in Needs you."""
        if not self._settings["notification_banners"]:
            return
        paused = self._banners_paused()
        for alert in alerts:
            if alert.get("kind") in ("security", "notice"):
                # A security alert, or a notice from Dark Army about
                # itself, is about nobody's session: `post` would
                # stamp a category and hang Open / Mute on it, both
                # inert against an empty session id. A notice
                # carries no buttons and no thread.
                self._notifier.post_notice(
                    str(alert.get("id") or "access"),
                    str(alert.get("title") or ""),
                    str(alert.get("body") or ""))
                continue
            if paused:
                continue
            self._notifier.post({**alert, **self._compose_alert(alert)})

    def _on_notification_action(self, action: str, info: dict,
                                text: str = "") -> None:
        """A press on a banner. Main thread; the daemon's work hops to its loop.

        Open, Undo and Mute act at once. Answer, Allow and Deny are held for
        `banner_answers.HOLD_SECONDS` first. Nothing here ends a card, and an
        action nobody knows does nothing. `text` is never logged.
        """
        info = info or {}
        session_id = str(info.get("session_id") or "")
        if action in (notifier.ACTION_OPEN, notifier.ACTION_REVEAL):
            # Before the daemon guard: showing a row is this process's own work,
            # and a panel that can open is worth opening even if the daemon
            # thread has gone (the row it draws is the last state we held).
            self._open_panel_on(session_id)
        elif action == notifier.ACTION_UNDO:
            held = str(info.get("held") or "")
            if held.startswith(PANEL_HELD_PREFIX):
                self._undo_panel_held(held, session_id)
            else:
                self._undo_answer(held)
        elif action == notifier.ACTION_MUTE:
            # Plain call, no loop hop: muting only writes to the policy's own
            # set, and it should take effect before the next snapshot rather
            # than behind it.
            if self._daemon:
                self._daemon.mute_session_alerts(session_id)
        elif action in (notifier.ACTION_ANSWER, notifier.ACTION_ALLOW,
                        notifier.ACTION_DENY):
            self._take_answer(action, info, text)

    # --- Answers from a notification ---------------------------------------
    #
    # Main thread, but for `_send_leaving_answers`. A press is held, then
    # compared with the newest row and handed to the daemon's loop; nothing on
    # AppKit ever waits for the future. One NSTimer runs while something is
    # held or unheard, in the common modes, so an open menu does not stop it.

    #: the clock the holds and the thirty seconds are measured on
    _answer_clock = staticmethod(time.monotonic)

    def _answers(self) -> "banner_answers.HeldAnswers":
        held = getattr(self, "_held", None)
        if held is None:
            held = self._held = banner_answers.HeldAnswers(
                lambda: self._answer_clock())
        return held

    def _flights(self) -> list:
        """Answers handed to the loop and not yet heard from."""
        flights = getattr(self, "_answer_flights", None)
        if flights is None:
            flights = self._answer_flights = []
        return flights

    def _can_send(self) -> bool:
        return bool(self._daemon and self._loop and self._daemon_alive)

    def _take_answer(self, action: str, info: dict, text: str) -> None:
        session_id = str(info.get("session_id") or "")
        reply = None
        if action == notifier.ACTION_ANSWER:
            reply = banner_answers.read_reply(text, info)
            if reply is None:
                return
            if reply.refusal:
                # The question stays open and its notification stays up.
                self._notifier.post_failed(session_id, reply.refusal)
                self._track_answer(str(info.get("kind") or "question"),
                                   "refused", False)
                return
        answer = banner_answers.answer_from(action, info, reply)
        if answer is None:
            return
        asked = str(info.get("ident") or "")
        if self._restarting or not self._can_send():
            self._answer_ended(answer, "failed",
                               banner_answers.LEAVING if self._restarting
                               else banner_answers.NOT_RUNNING)
            return
        self._answers().hold(answer.ident, answer)
        self._notifier.remove(asked)
        self._notifier.post_undo(answer.ident, answer.undo_title,
                                 answer.session_id)
        self._held_timer_sync()

    def _undo_answer(self, ident: str) -> None:
        answer = self._answers().undo(ident)
        if answer is None:
            return
        self._notifier.remove(ident)
        self._answer_ended(answer, "undone", "")
        self._held_timer_sync()

    # An answer given in the strip's menu is held by the panel, which sends it
    # and compares it first. Here is only its notification: which ids have one,
    # and whose they are. Main thread only.

    def _on_held_press(self, value) -> None:
        """The menu closed on an answer still held: offer its Undo."""
        press = banner_answers.panel_held(value)
        if press is None:
            return
        held = getattr(self, "_panel_held", None)
        if held is None:
            held = self._panel_held = {}
        while len(held) >= banner_answers.PANEL_HELD_MAX:
            self._notifier.remove(PANEL_HELD_PREFIX + next(iter(held)))
            held.pop(next(iter(held)))
        held[press.ident] = {"session_id": press.session_id, "undo": False,
                             "sending": press.sending}
        # Already on its way: nothing to take back, but its refusal is said.
        # A notification macOS would not show leaves the press held, and the
        # window's Needs you has its Undo.
        if not press.sending:
            self._notifier.post_undo(PANEL_HELD_PREFIX + press.ident,
                                     press.words, press.session_id)

    def _on_held_press_ended(self, value) -> None:
        """How that answer ended. An id nobody announced does nothing."""
        ended = banner_answers.panel_held_ended(value)
        held = getattr(self, "_panel_held", None) or {}
        entry = held.pop(ended.ident, None) if ended else None
        if entry is None:
            return
        self._notifier.remove(PANEL_HELD_PREFIX + ended.ident)
        session_id = entry["session_id"]
        if ended.outcome == "sent":
            known = getattr(self, "_panel_sent", None)
            if known is None:
                known = self._panel_sent = collections.deque(
                    maxlen=banner_answers.PANEL_HELD_MAX)
            known.append(ended.ident)
        if ended.outcome == "refused":
            if ended.sentence == banner_answers.ALREADY_ANSWERED:
                self._notifier.post_failed(session_id, "", title=ended.sentence)
            else:
                self._notifier.post_failed(
                    session_id, ended.sentence or banner_answers.SEND_BROKE)
        elif ended.outcome == "sent":
            self._notifier.remove(notifier.failed_ident(session_id))
            if entry["undo"]:
                self._notifier.post_failed(session_id, "",
                                           title=banner_answers.ALREADY_SENT)

    def _undo_panel_held(self, ident: str, session_id: str) -> None:
        self._notifier.remove(ident)
        key = ident[len(PANEL_HELD_PREFIX):]
        entry = (getattr(self, "_panel_held", None) or {}).get(key)
        if entry is not None and self._panel.undo_press(key):
            entry["undo"] = True
            return
        # "Already sent" only where the panel said so; with no panel to ask,
        # nobody here knows.
        sent = key in (getattr(self, "_panel_sent", None) or ())
        self._notifier.post_failed(
            session_id, "", title=(banner_answers.ALREADY_SENT if sent
                                   else banner_answers.MAYBE_SENT))

    def _panel_held_lost(self) -> None:
        """The panel went before it said how these ended. One that quits in
        order sends what it holds, so nothing here knows whether they went."""
        held = getattr(self, "_panel_held", None) or {}
        self._panel_held = {}
        for ident, entry in held.items():
            self._notifier.remove(PANEL_HELD_PREFIX + ident)
            self._notifier.post_failed(
                entry["session_id"],
                banner_answers.PANEL_WENT_SENDING if entry["sending"]
                else banner_answers.PANEL_WENT,
                title=banner_answers.MAYBE_SENT)

    def _drop_panel_held(self) -> None:
        for ident in getattr(self, "_panel_held", None) or {}:
            self._notifier.remove(PANEL_HELD_PREFIX + ident)
        self._panel_held = {}

    def _held_tick(self) -> None:
        for ident, answer in self._answers().due():
            self._notifier.remove(ident)
            self._send_held(answer)
        now = self._answer_clock()
        for flight in list(self._flights()):
            if now >= flight.deadline:
                flight.ended = True
                self._flights().remove(flight)
                self._answer_ended(flight.answer, "failed",
                                   banner_answers.TIMED_OUT)
        self._held_timer_sync()

    def _answer_coroutine(self, answer):
        """The coroutine that delivers `answer`, or None once its ending has
        been said here: no daemon, or the ask is no longer the one answered."""
        if not self._can_send():
            self._answer_ended(answer, "failed", banner_answers.NOT_RUNNING)
            return None
        row, _ = self._row_for(answer.session_id)
        if not banner_answers.still_current(answer, row):
            self._answer_ended(answer, "stale",
                               banner_answers.ALREADY_ANSWERED)
            return None
        return banner_answers.send(self._daemon, answer)

    def _send_held(self, answer) -> None:
        coro = self._answer_coroutine(answer)
        if coro is None:
            return
        flight = _AnswerFlight(answer, self._answer_clock()
                               + banner_answers.SEND_TIMEOUT_SECONDS)
        try:
            flight.future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        except Exception:
            coro.close()
            self._answer_ended(answer, "failed", banner_answers.SEND_BROKE)
            return
        self._flights().append(flight)
        flight.future.add_done_callback(
            lambda future: callAfter(self._answer_done, flight, future))

    def _answer_done(self, flight, future) -> None:
        ok, outcome, sentence = _answer_result(future, 0)
        if flight.ended:
            # Already called lost; a late arrival takes that back.
            if ok:
                self._notifier.remove(
                    notifier.failed_ident(flight.answer.session_id))
            return
        flight.ended = True
        if flight in self._flights():
            self._flights().remove(flight)
        self._answer_ended(flight.answer, outcome, sentence)
        self._held_timer_sync()

    def _answer_ended(self, answer, outcome: str, sentence: str) -> None:
        """The one place an answer is over. Every ending but "sent", "undone"
        and "queued" (not typed yet: `on_answer_lost` speaks if it is refused)
        posts one notification. Safe off the main thread: the notification
        centre and analytics both are."""
        self._track_answer(answer.kind, outcome, answer.own_words)
        if outcome == "queued":
            return
        if outcome == "sent":
            self._notifier.remove(notifier.failed_ident(answer.session_id))
        elif outcome != "undone":
            self._notifier.post_failed(answer.session_id, sentence)

    def _track_answer(self, kind: str, outcome: str, own_words: bool) -> None:
        if self._daemon is None:
            return
        try:
            self._daemon.analytics().track("outside_answer_ended", {
                "kind": kind, "outcome": outcome,
                "own_words": bool(own_words)})
        except Exception:
            logger.debug("outside answer event failed", exc_info=True)

    def _take_leaving_answers(self) -> None:
        """Quit and Restart, on the main thread, before their worker starts:
        every held answer is taken and made ready for `_send_leaving_answers`."""
        pending, flying = [], []
        for ident, answer in self._answers().take_all():
            self._notifier.remove(ident)
            coro = self._answer_coroutine(answer)
            if coro is not None:
                pending.append((answer, coro))
        for flight in self._flights():
            flight.ended = True
            flying.append((flight.answer, flight.future))
        self._flights().clear()
        self._leaving_answers = (pending, flying)
        self._held_timer_sync()

    def _send_leaving_answers(self) -> None:
        """The teardown worker alone: hand them to the loop and wait, at most
        `LEAVING_WAIT_SECONDS` for all of them together. No AppKit here."""
        pending, flying = getattr(self, "_leaving_answers", ([], []))
        self._leaving_answers = ([], [])
        sent = list(flying)
        for answer, coro in pending:
            try:
                sent.append((answer, asyncio.run_coroutine_threadsafe(
                    coro, self._loop)))
            except Exception:
                coro.close()
                self._answer_ended(answer, "failed", banner_answers.SEND_BROKE)
        deadline = time.monotonic() + banner_answers.LEAVING_WAIT_SECONDS
        for answer, future in sent:
            _, outcome, sentence = _answer_result(
                future, max(0.0, deadline - time.monotonic()))
            self._answer_ended(answer, outcome, sentence)

    def _drop_held_answers(self) -> None:
        """Stop everything: that press means stop, so nothing is sent."""
        for ident in self._answers().drop_all():
            self._notifier.remove(ident)
        self._drop_panel_held()
        for flight in self._flights():
            flight.ended = True
        self._flights().clear()
        self._held_timer_sync()

    def _held_timer_sync(self) -> None:
        """One timer, only while something is held or unheard."""
        busy = bool(len(self._answers()) or self._flights())
        timer = getattr(self, "_held_timer", None)
        if busy and timer is None:
            def tick(_timer):
                try:
                    self._held_tick()
                except Exception:
                    logger.warning("Held answers tick failed", exc_info=True)

            timer = NSTimer.timerWithTimeInterval_repeats_block_(0.25, True,
                                                                 tick)
            NSRunLoop.mainRunLoop().addTimer_forMode_(timer,
                                                      NSRunLoopCommonModes)
            self._held_timer = timer
        elif not busy and timer is not None:
            timer.invalidate()
            self._held_timer = None

    @rumps.timer(30)
    def _health_check(self, _):
        """Notice the daemon thread dying, and put the app back on its feet.

        The strip already paints the disconnected glyph off `_daemon_alive` on
        its own tick; this decides what to *do* about it. The detector is
        `_daemon_alive` and nothing else — deliberately. A thread that is alive
        but wedged (a loop blocked on a socket, a deadlocked executor, a daemon
        that has stopped producing snapshots) reads as healthy here, and it
        stays that way: "no snapshot for N seconds" would fire on a quiet
        machine, and a restart nobody asked for on an idle Mac is worse than
        the offline mark.

        Runs on the AppKit main thread (`@rumps.timer`), and everything it
        touches — the ledger, `self.menu`, the notifier — belongs there. The
        teardown does not: that is `_on_restart`'s worker thread, unchanged.
        """
        self._end_pause_if_over()
        if self._daemon_alive:
            return
        logger.warning("Daemon thread is not alive")
        # No thread at all is not a death: `main()` creates the app object and
        # only then calls `_start_daemon_thread`, so this is either that window
        # or a start that never happened — and relaunching would reproduce it.
        if not hasattr(self, "_daemon_thread"):
            return
        # Arm on the first tick. `_start_daemon_thread` runs after the app
        # object exists and blocks up to 5s on `_loop_ready`; a tick landing in
        # that window sees no `_daemon_thread` at all. One extra 30s before
        # recovery buys the whole class of startup races.
        if not getattr(self, "_health_seen_tick", False):
            self._health_seen_tick = True
            return
        # A restart already in flight — or a quit, which claims the same flag.
        if getattr(self, "_restarting", False):
            return
        if getattr(self, "_restart_gave_up", False):
            return
        now = time.time()
        if not self_restart.may_auto_restart(
                self_restart.load().get("auto_restarts", []), now):
            logger.warning(
                "Daemon thread died again after %d self-restarts in the last "
                "hour; staying down", self_restart.MAX_AUTO_RESTARTS)
            self._give_up_on_self_restart()
            return
        # Stamp *before* the teardown, and give up if the stamp will not
        # write. The ledger is the only bound on the flapping, so a write that
        # fails silently is a relaunch every seventy seconds for ever on a
        # state directory nobody can write — a failure indistinguishable from
        # health. An allowance that cannot be counted is treated as spent.
        try:
            self_restart.record_auto_restart(now)
        except Exception:
            logger.error("Could not record the self-restart; staying down "
                         "rather than relaunching unbounded", exc_info=True)
            self._give_up_on_self_restart()
            return
        self._auto_restart_pending = True
        logger.warning("Daemon thread is not alive; restarting Dark Army itself")
        self._on_restart(None)

    def _give_up_on_self_restart(self) -> None:
        """Stop trying, keep the offline mark, and say so once.

        Reached two ways — the hourly allowance spent, or a stamp that could
        not be written — and both mean the same thing to the person at the
        machine. Main thread only: it touches `self.menu` and the notifier.

        It deliberately does **not** call `_on_restart`, so the greying of the
        emergency menu's Restart row never happens and a person's own press
        keeps working, however many self-restarts came before it.
        """
        self._restart_gave_up = True
        # The offline mark is not actionable on its own, so the native rows are
        # put within reach of either button.
        self._install_emergency_menu_if_needed()
        self._notifier.post_notice(self_restart.GAVE_UP_IDENT,
                                   self_restart.GAVE_UP_TITLE,
                                   self_restart.GAVE_UP_BODY)

    # --- Rate-limit windows ---

    @rumps.timer(30)
    def _refresh_limits(self, _):
        """Re-read the account's limit windows, off the main thread.

        The percentages come from the statusline payloads the tracked sessions
        already report (`limits.pick_live` picks per window), so this costs no
        network and no credential — but `limits.snapshot` also parses
        ``~/.claude.json``, which is a six-figure JSON file, and that must not
        happen on the thread drawing the menu bar twenty times a second.

        Polled rather than pushed because the daemon does not notify on a
        statusline tick alone: the agents snapshot is thrown at us on *structural*
        changes, and a session quietly burning through its budget makes none. 30s
        is well under the resolution of a five-hour window."""
        snapshot = self._agents_snapshot
        accounts = list(self._settings.get("launch_accounts") or [])

        def work():
            claude, grok, codex = {}, {}, {}
            try:
                from dark_army_daemon import limits
                # Straight from the daemon's own store rather than from the
                # snapshot it pushes us: that push only fires on *structural*
                # changes, so after a restart with nothing starting or stopping
                # it never came, and the Claude cluster sat on a dash for a
                # window that had already reset. The snapshot stays as a fallback
                # for a daemon that is not in this process.
                payloads = None
                if self._daemon is not None:
                    getter = getattr(self._daemon, "live_statusline_metrics", None)
                    if callable(getter):
                        # Main's alone: the strip's ring never mixes another
                        # account's figures in (`docs/launch-accounts.md`).
                        payloads = getter(account="main")
                if not payloads:
                    # Claude rows only — a Grok row files its weekly percentage
                    # under `five_hour_pct` and would otherwise draw the
                    # five-hour bar. The primary path above cannot hit this:
                    # `_session_metrics` is fed by Claude Code's statusline hook
                    # and nothing else. See `limits.claude_payloads`.
                    payloads = limits.claude_payloads(
                        (entry
                         for group in snapshot.values() if isinstance(group, list)
                         for entry in group),
                        account="",
                    )
                metrics = limits.pick_live(payloads)
                claude = limits.snapshot(metrics)
            except Exception:
                logger.warning("could not read rate limits", exc_info=True)
            try:
                from dark_army_daemon import grok_billing
                grok = grok_billing.get_snapshot()
            except Exception:
                logger.warning("could not read Grok usage", exc_info=True)
            try:
                if self._daemon is not None:
                    getter = getattr(self._daemon, "codex_usage_snapshot", None)
                    if callable(getter):
                        codex = getter()
            except Exception:
                logger.warning("could not read Codex usage", exc_info=True)
            # The panel-context probes, computed here so `_push_panel_context`
            # never has to: `check_staleness` is a glob+stat file-tree walk,
            # and it used to run on the AppKit thread on this same 30s cadence.
            probes = self._compute_panel_probes()
            # Each extra account's folder, read here off the main thread,
            # and the daemon's per-account readings (in-memory dicts).
            statuses, readings = self._read_account_facts(accounts)
            # The second account's ring and every account's email, from the
            # same readings, read here: `.claude.json` is a file per account.
            ring_facts = self._account_ring_facts(readings)
            # The helper decision file and today's hand-off tally: files, so
            # here and never on the AppKit thread.
            helpers = self._refresh_helper_decision(tally=True)
            callAfter(self._apply_limits, claude, grok, codex, probes,
                      ring_facts)
            if accounts:
                callAfter(self._apply_account_facts, statuses, readings,
                          helpers)

        threading.Thread(target=work, daemon=True).start()
        self._start_setup_check()

    @staticmethod
    def _enrollment_mtime() -> int:
        try:
            from dark_army_daemon.paths import ENROLLMENT_PATH
            return ENROLLMENT_PATH.stat().st_mtime_ns
        except OSError:
            return 0

    def _apply_pack_self_roots(self, roots, mtime=None) -> None:
        try:
            self._pack_self_roots = list(roots or [])
            if mtime is not None:
                self._pack_self_roots_mtime = mtime
            self._push_panel_context(respawn=False)
        except Exception:
            logger.debug("Could not apply pack self_roots", exc_info=True)

    def _compute_panel_probes(self) -> dict:
        """The facts `_push_panel_context` ships that cost real work to read:
        build staleness (a file-tree walk), the accessibility grant and the
        MacWhisper install. Safe off the main thread; every failure is a None
        or a False, never an exception out of the limits worker."""
        info = None
        try:
            info = dev_build.check_staleness(
                self._repo_root, self._panel.executable_path)
        except Exception:
            logger.debug("Could not read build staleness for the panel",
                         exc_info=True)
        try:
            ax_trusted = ax_is_process_trusted()
        except Exception:
            ax_trusted = False
        try:
            whisper = macwhisper_installed()
        except Exception:
            whisper = False
        try:
            pack_self_roots = pack_install.self_roots()
            pack_self_roots_mtime = self._enrollment_mtime()
        except Exception:
            pack_self_roots = list(getattr(self, "_pack_self_roots", []) or [])
            pack_self_roots_mtime = getattr(self, "_pack_self_roots_mtime", None)
        try:
            restore_facts = settings_restore.facts()
        except Exception:
            restore_facts = {"available": False}
        return {
            "settings_restore": restore_facts,
            "build_info": info,
            "accessibility_trusted": ax_trusted,
            "macwhisper_installed": whisper,
            "pack_self_roots": pack_self_roots,
            "pack_self_roots_mtime": pack_self_roots_mtime,
        }

    def _apply_limits(self, snapshot: dict, grok: dict | None = None,
                      codex: dict | None = None, probes: dict | None = None,
                      accounts: dict | None = None):
        """Adopt a freshly-read limits snapshot. Main thread. The strip picks it
        up on its next animation tick and the panel reads its chips from the
        API, so neither needs poking here — except Grok's window, which is ours
        alone and rides down with the panel context, and the accounts' emails
        (`accounts`, `_account_ring_facts`), which ride it too."""
        self._limits = snapshot or {}
        if accounts is not None:
            ring = accounts.get("ring")
            self._account_ring = dict(ring) if isinstance(ring, dict) else None
            self._account_spoken = tuple(accounts.get("spoken") or ())
            self._account_emails = MappingProxyType(
                {str(k): str(v) for k, v in (accounts.get("emails") or {}).items()
                 if k and isinstance(v, str) and v})
        if grok is not None:
            self._grok_limits = grok or {}
        if codex is not None:
            self._codex_limits = codex or {}
        if probes is not None:
            self._panel_probes = probes
            if "pack_self_roots" in probes:
                self._pack_self_roots = list(probes.get("pack_self_roots") or [])
            if "pack_self_roots_mtime" in probes:
                self._pack_self_roots_mtime = probes.get("pack_self_roots_mtime")
        # Grok's window used to ride only on the next panel open. A fetch that
        # landed after the first context push left the chip blank until
        # something else poked the panel. The strip already has this reading;
        # the chips should too. `respawn=False`: this fires every 30s for the
        # life of the process, and `_send` spawns a dead panel — which turned
        # a panel that crashed into one silently relaunched twice a minute,
        # forever. Only a user gesture respawns.
        self._push_panel_context(respawn=False)

    # --- Menu-bar status strip ---

    @staticmethod
    def _compose_strip(working: int, idle: int, attention: int, subagents: int,
                       level: int = 0, faces: dict | None = None):
        """Pure layout logic: the ordered list of (category, count, suffix) groups
        the strip should show.

        Two live categories, never more than one face each: working and
        attention (needs you), each with its count beside it. Sleeping sessions
        (`idle`) are accepted and ignored — they are the number nothing is
        waiting on, and they were the faces that pushed the backlog off the
        bar. When nothing is working and nobody needs anyone, a single resting
        idle face (no number) holds the slot so an empty item does not look
        like a crash.

        `faces` may name the one agent in a category (`{"work": [name],
        "attn": [name]}`). They must agree with the count and stay inside
        `MAX_FACES` (1); otherwise the category draws the aggregate glyph.
        The count sits beside either face — one portrait is not a number you
        can add up at a glance. Subagents are added into the working count
        (no separate footnote), so the face matches on `working` alone.

        `level` indexes STRIP_LADDER, whose rungs are `StripRung`s with named
        fields. Only `work_count` is read here. Nothing reads `suffix` any
        more: the subagent count is in the working number, so there is no
        footnote to drop, and the first rung is a no-op step kept for the
        ladder's shape."""
        faces = faces or {}
        groups = []

        def named(category: str, count: int):
            """The one named face for a category, or None to draw it in
            aggregate. They must agree with the count: if they disagree, the
            count came from the source of truth and the faces did not."""
            people = faces.get(category) or []
            if people and len(people) == count and len(people) <= MAX_FACES[category]:
                return people[0]
            return None

        # Subagents count towards the working number itself: a dim "+M"
        # footnote beside it was hardly visible, and a helper at work is an
        # agent at work. The face still names the one lead agent when there
        # is exactly one; the number beside it is everybody working.
        busy = max(0, working) + max(0, subagents)
        if busy > 0:
            character = named("work", working) if working > 0 else None
            key = f"cast:{character}:work" if character else "work"
            number = str(busy) if STRIP_LADDER[level].work_count else ""
            groups.append((key, number, ""))
        if attention > 0:
            character = named("attn", attention)
            key = f"cast:{character}:attn" if character else "attn"
            groups.append((key, str(attention), ""))
        if not groups:
            groups.append(("idle", "", ""))   # resting state: lone sleeping face
        return groups

    def _strip_faces(self) -> dict:
        """Which character the one agent in a live category wears.

        Read from the same nicknames the panel draws, so the bar and the panel
        can never disagree about who is who — which is the entire value of the
        faces being here rather than being decoration. A nickname with no
        portrait (one assigned before the cast existed, or past the seventh)
        empties that category, dropping it back to its aggregate face rather
        than guessing at a likeness. Only working and waiting are collected:
        sleeping sessions are not drawn, and `MAX_FACES` is 1, so a category
        with two named agents still falls back in `_compose_strip`.

        getattr, like `_grok_limits` beside it: this runs on a timer that can
        fire before __init__ has finished, the same reason `_status_button`
        answers None rather than raising.
        """
        snapshot = getattr(self, "_agents_snapshot", None) or {}
        # Sleeping sessions are not drawn, so they are not collected. A
        # nickname change among idle agents must not re-search the ladder.
        buckets = {"work": ("running",), "attn": ("waiting",)}
        out: dict[str, list] = {}
        for category, names in buckets.items():
            people = []
            for name in names:
                for entry in snapshot.get(name) or []:
                    nickname = (entry.get("nickname") or "").strip().lower()
                    if not nickname or not _icon_exists(
                            f"cast-{nickname}-{category}-light-0"):
                        people = []
                        break
                    people.append(nickname)
                else:
                    continue
                break
            out[category] = people
        return out

    def _animate_icon(self, _):
        """Render the menu-bar strip and advance the animation. Runs on the main
        thread. When offline, falls back to the monochrome disconnected glyph.

        The collapse ladder is walked here, where the counts are: render a rung,
        measure what it came to, and step down if it overran the budget. The
        search only runs when the numbers actually change — `_strip_key` remembers
        what was measured, so a steady strip re-renders once a tick at the rung it
        settled on. Setting the title more than once inside a single tick costs
        nothing on screen: AppKit paints the run loop's last state, not each.

        Measuring is the expensive half and it is only asked for while the ladder
        is actually searching. `strip.size()` lays out the whole run — text,
        kerning, attachment metrics — and the answer is consulted by nothing on a
        tick where the numbers held still, which is nearly every tick.

        Every exit re-arms the strip's own clock (`_strip_clock_set`), after
        the render: ICON_TICK while something on the bar animates, ICON_TICK_REST
        otherwise. On the tick where the last working session finishes the new
        counts are drawn first and only then does the clock slow down."""
        try:
            if not self._daemon_alive:
                self._render_strip([("off", "", "")], measure=False)
                return
            self._anim_i += 1

            faces = self._strip_faces()
            key = (self._working_count, self._attention_count,
                   self._subagent_count, menu_format.usage_text(self._limits),
                   menu_format.grok_usage_text(getattr(self, "_grok_limits", {}) or {}),
                   menu_format.codex_usage_text(getattr(self, "_codex_limits", {}) or {}),
                   tuple(faces.get("work", ())), tuple(faces.get("attn", ())),
                   # The second account's ring: a new reading, or a ring
                   # appearing, must re-run the width search.
                   self._account_ring_key(),
                   # The ring's own limit, figure, colour and dot.
                   self._strip_reading())
            searching = key != self._strip_key
            if searching:
                self._strip_key = key
                self._strip_level = 0     # re-search from the top: it may fit again

            if not searching:
                level = self._strip_level
                self._render_strip(
                    self._compose_strip(
                        self._working_count, self._idle_count,
                        self._attention_count, self._subagent_count, level, faces,
                    ),
                    show_usage=STRIP_LADDER[level].usage,
                    show_account_ring=STRIP_LADDER[level].account_ring,
                    measure=False,
                )
                return

            level = self._strip_level
            while True:
                groups = self._compose_strip(
                    self._working_count, self._idle_count,
                    self._attention_count, self._subagent_count, level, faces,
                )
                width = self._render_strip(
                    groups,
                    show_usage=STRIP_LADDER[level].usage,
                    show_account_ring=STRIP_LADDER[level].account_ring)
                if (width is None or width <= STRIP_BUDGET_PT
                        or level + 1 >= len(STRIP_LADDER)):
                    break
                level += 1
            self._strip_level = level
        finally:
            self._strip_clock_set(
                ICON_TICK if self._strip_animating() else ICON_TICK_REST)

    def _strip_animating(self) -> bool:
        """Whether anything on the strip moves. Main thread, pure.

        Derived from the freeze table rather than naming `work`: a category
        with a live count animates exactly when it is absent from STILL_FRAMES,
        so un-freezing one later keeps the clock honest without a second
        edit. The offline glyph is a single frame, so a dead daemon rests."""
        if not self._daemon_alive:
            return False
        for category, count in (
                ("work", getattr(self, "_working_count", 0)),
                ("attn", getattr(self, "_attention_count", 0))):
            if count > 0 and category not in STILL_FRAMES:
                return True
        return False

    def _strip_clock_set(self, interval: float) -> None:
        """Put the strip's clock on `interval`. Main thread only: rumps'
        `stop()`/`start()` invalidate and add an NSTimer on the *current*
        run loop, so a call from any other thread would arm it there.

        Always re-armed stopped, never adjusted in flight: `Timer.interval` set
        on a live timer is silently dropped inside its first interval
        (rumps.py, the `interval` setter). `start()` fires on the next run-loop
        pass — the interval is the repeat, not a delay — which is what makes a
        wake draw its first frame at once. A bare instance with no clock (the
        tests' `object.__new__`) is left alone."""
        timer = getattr(self, "_strip_timer", None)
        if timer is None:
            return
        if timer.is_alive() and timer.interval == interval:
            return
        if timer.is_alive():
            timer.stop()
        timer.interval = interval
        timer.start()

    def _badge_wake(self) -> None:
        """Put the strip's Needs you count on the panel's Dock icon. Main
        thread, reached from `on_needs_you_change` through `callAfter`.
        `PanelProcess.set_badge` skips a dead panel rather than spawning one
        and only queues the line, so this never waits on the panel."""
        panel = getattr(self, "_panel", None)
        if panel is None:
            return
        try:
            panel.set_badge(int(getattr(self, "_attention_count", 0) or 0))
        except Exception:
            logger.exception("Could not update the Dock badge")

    def _strip_wake(self) -> None:
        """Draw the new counts now and put the clock on the right cadence.
        Main thread, reached from `on_activity_change` through `callAfter`, so
        a session starting work never waits out the resting tick."""
        self._animate_icon(None)

    def _status_button(self):
        """The NSStatusItem's button, or None if the status item isn't up yet."""
        try:
            return self._nsapp.nsstatusitem.button()
        except Exception:
            return None

    @staticmethod
    def _frames_for(key: str, dark: bool = False):
        """Frame names for a strip group (`strip_art.frame_name`).

        Three shapes of key. `work`/`idle`/`attn` draw the Cipher figure in
        that pose; `off` is the single-frame offline glyph; and
        `cast:<character>:<category>` — one named agent — draws its
        category's pose, since the figure *is* the cast's one character.

        Every name carries the bar's appearance: the figure is drawn in the
        bar's own ink and attachments are never tinted.

        Every return goes through `_held`, so `STILL_FRAMES` freezes the quiet
        categories: only the working category comes back as a whole cycle.
        """
        if key.startswith("cast:"):
            key = key.rsplit(":", 1)[-1]
        if key == "off":
            return [strip_art.frame_name(ICON_DISCONNECTED, 0, dark)]
        if key not in ICON_STRIP_FRAMES:
            key = "idle"
        return [strip_art.frame_name(key, i, dark)
                for i in _held(key, ICON_STRIP_FRAMES[key])]

    def _strip_fonts(self):
        """The strip's three fonts, built once. They take constant arguments, and
        the strip used to construct all three five times a second.

        Monospaced digits are the point: with proportional figures a count ticking
        9 → 10 → 9 changes the run's width and shuffles the whole strip."""
        if self._fonts is None:
            from AppKit import NSFont, NSFontWeightMedium, NSFontWeightSemibold
            self._fonts = (
                NSFont.monospacedDigitSystemFontOfSize_weight_(
                    COUNT_PT, NSFontWeightMedium),
                NSFont.monospacedDigitSystemFontOfSize_weight_(
                    COUNT_PT, NSFontWeightSemibold),
                NSFont.monospacedDigitSystemFontOfSize_weight_(
                    SUFFIX_PT, NSFontWeightMedium),
            )
        return self._fonts

    def _frame_image(self, name: str):
        """The drawn face a frame name stands for, built once per name. The
        image is vector (a drawing handler), so AppKit redraws it at the
        screen's own scale; the cache only saves rebuilding the paths."""
        img = self._frame_cache.get(name)
        if img is None:
            pose, frame, dark = strip_art.parse_frame_name(name) or ("idle", 0, False)
            img = strip_art.cipher_image(
                pose, frame, dark, STRIP_ICON_PT, self._strip_inks(dark))
            self._frame_cache[name] = img
        return img

    def _strip_reading(self):
        """The one limit Main's ring draws (`menu_format.strip_reading`), or
        None. Its clock moves in twelfths, so two ticks compare equal."""
        return menu_format.strip_reading(
            getattr(self, "_limits", None), getattr(self, "_codex_limits", None),
            getattr(self, "_grok_limits", None), time.time())

    def _account_ring_key(self):
        """What the second account's ring draws from — its name, its label,
        its percent and its clock — or None with no ring. Part of `_strip_key` and of
        `sig`, or a new reading would never draw (`_render_strip` skips an
        unchanged `sig`) and a ring that appeared would never re-measure."""
        ring = getattr(self, "_account_ring", None)
        if not isinstance(ring, dict) or not ring.get("usage"):
            return None
        return (ring.get("label") or "", ring.get("usage") or "",
                ring.get("percent"),
                menu_format.reading_of("claude", {
                    "kind": "session", "percent": ring.get("percent"),
                    "resets_at": ring.get("resets_at"),
                    "stale": ring.get("percent") is None}, time.time()))

    def _render_strip(self, groups, show_usage: bool = True,
                      measure: bool = True, show_account_ring: bool = True):
        """Compose the animated multi-face strip as the status button's attributed
        title: an image attachment (current animation frame) + count per category,
        then the usage ring. Returns the composed width in
        points (or None if there is no button yet) so the caller can walk the
        collapse ladder.

        The same readings are also spelled out in words
        (`menu_format.strip_words`) on the button's tooltip and accessibility
        label, set only when the sentence changes. The ring shows one limit,
        so the words are where the others are read; and an accessibility
        label *replaces* the title for VoiceOver, so the words carry the counts
        too, not only the percentages.

        Counts stay real text in `labelColor` rather than pixels in an image, and
        that is worth more than it looks: AppKit tracks the appearance for us and
        inverts them for free when the item is clicked. Everything drawn into an
        offscreen NSImage has to resolve its own ink, which is the trap this file
        has already been caught by twice (see ICON_DISCONNECTED).

        The one number set in colour is the attention count. It is the place the
        eye should land, and it used to be the only one *without* colour while a
        permanently green budget bar sat beside it — the hierarchy exactly
        inverted. Red here is never colour alone: it is on a count that is only
        drawn when it is non-zero, beside a face with a red alert dot."""
        button = self._status_button()
        if button is None:
            return None
        count_font, attn_font, suffix_font = self._strip_fonts()
        dark = _appearance_is_dark(button)

        # What the words say of each provider: its *label* being non-empty and
        # nothing else, so a machine with no Grok account never hears of Grok.
        # The ladder drops the ring on the strip only: the words
        # (`_speak_strip`) are not width-bound and keep every reading.
        grok_limits = getattr(self, "_grok_limits", {}) or {}
        codex_limits = getattr(self, "_codex_limits", {}) or {}
        spoken = (("claude", menu_format.usage_text(self._limits)),
                  ("grok", menu_format.grok_usage_text(grok_limits)),
                  ("codex", menu_format.codex_usage_text(codex_limits)))
        reading = self._strip_reading()

        # Resolve this tick's frames up front so the signature below names the
        # actual pixels rather than the animation counter — the offline glyph has
        # a single frame, so `_anim_i` moving does not change what is on screen.
        frame_names = []
        for key, _count, _suffix in groups:
            frames = self._frames_for(key, dark)
            frame_names.append(frames[self._anim_i % len(frames)])

        # The rings, Main's first. The second Claude account's is drawn only
        # while the rung keeps both and Main's Claude has a reading too:
        # without one it would read as Main's.
        rings = []
        if show_usage and reading is not None:
            rings.append(reading)
            ring_key = self._account_ring_key()
            if ring_key is not None and show_account_ring and spoken[0][1]:
                rings.append(ring_key[3])
        counts = self._spoken_counts()
        sig = (tuple(groups), tuple(frame_names), dark, tuple(rings), reading,
               spoken, counts,
               # The words name every account even on a rung that hides the
               # ring, so what they are built from is part of the signature.
               tuple(getattr(self, "_account_spoken", ()) or ()),
               # Main's email is spoken too: a new sign-in must reach the words.
               (getattr(self, "_account_emails", None) or {}).get("main", ""),
               # So is a pause, and its end.
               self._pause_shown())
        if sig == self._strip_sig and (self._strip_width is not None or not measure):
            # Byte-identical to what the button already shows. Rebuilding the
            # attributed string would allocate a dozen ObjC objects and dirty the
            # status item for a repaint that changes nothing.
            return self._strip_width

        # `getattr` for the reason `_grok_limits` above uses it: hand-built
        # instances in the tests never ran `__init__`.
        title_cache = getattr(self, "_strip_title_cache", None)
        if title_cache is None:
            title_cache = self._strip_title_cache = {}
        strip = title_cache.get(sig)
        if strip is None:
            runs = self._strip_runs(
                groups, frame_names, dark, rings,
                count_font, attn_font, suffix_font)
            strip = self._assemble_strip(runs, count_font)
            if len(title_cache) >= STRIP_TITLE_CACHE_MAX:
                title_cache.clear()
            title_cache[sig] = strip

        # Clearing the image is a one-time job — the strip has been an attributed
        # title since it stopped being a single icon — but writing nil onto it
        # four times a second still marks the button dirty every time.
        if button.image() is not None:
            button.setImage_(None)
        button.setAttributedTitle_(strip)
        self._strip_sig = sig
        self._speak_strip(button, groups, spoken, reading, counts)
        # Only the ladder consults the width, and only while it is searching.
        self._strip_width = strip.size().width if measure else None
        return self._strip_width

    def _pause_shown(self) -> float:
        return self._banners_paused_until if self._banners_paused() else 0.0

    def _spoken_counts(self) -> tuple:
        """`(working, waiting)` for the words: the counts themselves, since a
        crowded strip draws no working number. `(None, None)` before the first
        count, when the words read what is drawn."""
        working = getattr(self, "_working_count", None)
        attention = getattr(self, "_attention_count", None)
        if working is None or attention is None:
            return None, None
        return (max(0, working) + max(0, getattr(self, "_subagent_count", 0)),
                attention)

    def _strip_runs(self, groups, frame_names, dark, rings,
                    count_font, attn_font, suffix_font) -> list:
        """The strip's runs (payload, attributes, trailing gap) for one `sig`.
        Moved out of `_render_strip` whole so a title already built for the same
        `sig` skips it; main thread only, called by `_render_strip` alone."""
        from AppKit import (
            NSTextAttachment, NSColor, NSMakeRect,
            NSFontAttributeName, NSForegroundColorAttributeName,
            NSBaselineOffsetAttributeName,
        )
        from Foundation import NSMakeSize

        # Runs are collected before they are assembled, because every gap on the
        # strip is kerning applied to the run *before* it — and whether a run is
        # the last one isn't known until the usage stack has had its say.
        runs: list[list] = []

        def push(payload, attrs):
            runs.append([payload, attrs, 0.0])

        def gap(points: float):
            if runs:
                runs[-1][2] = points

        for i, (key, count, suffix) in enumerate(groups):
            img = self._frame_image(frame_names[i])
            sz = img.size()
            h = STRIP_ICON_PT
            w = h * (sz.width / sz.height) if sz.height else h
            # These NSImages are cached and shared, and setSize_ is a mutation:
            # it can drop an image's cached representations and make AppKit
            # re-rasterise it on the next draw. Writing the size it already has,
            # four times a second, is the kind of no-op that is not free.
            if abs(sz.width - w) > 0.01 or abs(sz.height - h) > 0.01:
                img.setSize_(NSMakeSize(w, h))
            att = NSTextAttachment.alloc().init()
            att.setImage_(img)
            # Vertically center the face on the count font's cap height.
            att.setBounds_(NSMakeRect(0, (count_font.capHeight() - h) / 2.0, w, h))
            push(att, {})

            if count:
                gap(GAP_FROG)
                push(count, {
                    NSFontAttributeName: attn_font if key.endswith("attn")
                    else count_font,
                    NSForegroundColorAttributeName: (
                        NSColor.systemRedColor() if key.endswith("attn")
                        else NSColor.labelColor()),
                })
            if suffix:
                # Outside the `if count`, deliberately. A per-agent face carries
                # no count, and nesting the footnote under one silently swallowed
                # it the first time the faces landed — along with the attention
                # count, which is the strip's only coloured number. A footnote
                # annotates the group, not the digit.
                gap(1.0 if count else GAP_FROG)
                push(suffix, {
                    NSFontAttributeName: suffix_font,
                    NSForegroundColorAttributeName: NSColor.secondaryLabelColor(),
                    NSBaselineOffsetAttributeName: SUFFIX_RISE,
                })
            if i + 1 < len(groups):
                # Faces of one category are one group and sit closer than two
                # categories do; without this every agent reads as its own
                # section and the strip loses its three-part shape.
                nxt = groups[i + 1][0]
                same = (key.startswith("cast:") and nxt.startswith("cast:")
                        and key.rsplit(":", 1)[-1] == nxt.rsplit(":", 1)[-1])
                gap(GAP_FACE if same else GAP_GROUP)

        # The rings. Pushed through `push`/`gap` like everything else, so the
        # attachment-spacer fix in the assembly loop below applies without
        # being restated here. The figure is real text, in the counts' own ink:
        # the ring's colour never says the number alone.
        online = bool(groups) and groups[0][0] != "off"
        for i, reading in enumerate(rings if online else ()):
            img, baseline = self._usage_ring_image(reading, dark)
            sz = img.size()
            att = NSTextAttachment.alloc().init()
            att.setImage_(img)
            att.setBounds_(NSMakeRect(0, -baseline, sz.width, sz.height))
            gap(GAP_ACCOUNT_RING if i else GAP_USAGE)
            push(att, {})
            gap(GAP_RING_FIGURE)
            push(reading.text, {
                NSFontAttributeName: count_font,
                NSForegroundColorAttributeName: NSColor.labelColor(),
            })

        return runs

    def _assemble_strip(self, runs, count_font):
        """Assemble the runs into the strip's attributed title, spacer rule and
        all. Moved out of `_render_strip` whole; main thread only."""
        from AppKit import (
            NSMutableAttributedString, NSAttributedString,
            NSFontAttributeName, NSKernAttributeName,
        )
        from Foundation import NSMakeRange

        strip = NSMutableAttributedString.alloc().init()
        # Measured on first use only: most renders never need it, and asking for
        # it up front costs a layout on every tick.
        space_w = None
        for payload, attrs, trailing in runs:
            is_text = isinstance(payload, str)
            if is_text:
                strip.appendAttributedString_(
                    NSAttributedString.alloc().initWithString_attributes_(payload, attrs)
                )
            else:
                piece = NSMutableAttributedString.alloc().initWithAttributedString_(
                    NSAttributedString.attributedStringWithAttachment_(payload)
                )
                if attrs:
                    piece.addAttributes_range_(attrs, NSMakeRange(0, piece.length()))
                strip.appendAttributedString_(piece)
            if not trailing:
                continue
            if is_text:
                # Kerning is added after *every* character in the range it is set
                # on, so a gap set across a whole run spaces out its own digits —
                # "+2" came out as "+  2". It belongs on the last character only.
                strip.addAttribute_value_range_(
                    NSKernAttributeName, trailing,
                    NSMakeRange(strip.length() - 1, 1))
            else:
                # **Kerning after an attachment does nothing at all.** Measured:
                # moving a gap from 4pt to 40pt changed the composed width by
                # exactly 0.0pt. It never showed while every icon was followed by
                # a count, because the kern landed on that text — but a strip of
                # faces carries no numbers, so attachments end every run and all
                # of their gaps were being discarded in silence. The spacer is a
                # real character, with the kern making up the rest of the gap.
                if space_w is None:
                    space_w = NSAttributedString.alloc().initWithString_attributes_(
                        " ", {NSFontAttributeName: count_font}).size().width
                strip.appendAttributedString_(
                    NSAttributedString.alloc().initWithString_attributes_(" ", {
                        NSFontAttributeName: count_font,
                        NSKernAttributeName: max(0.0, trailing - space_w),
                    }))

        return strip

    def _speak_strip(self, button, groups, readings, ring=None,
                     counts=(None, None)) -> None:
        """Put the strip's readings in words on the button's tooltip and its
        accessibility label. Main thread, called by `_render_strip` only.

        Set only when the sentence changes (`_strip_words`): writing either on
        every tick would dirty the button four times a second while work
        animates. `getattr` on the setters because a missing or stand-in button
        must not make a repaint a crash."""
        accounts = None
        spoken = tuple(getattr(self, "_account_spoken", ()) or ())
        if spoken:
            emails = getattr(self, "_account_emails", None) or {}
            main_usage = next((label for brand, label in readings
                               if brand == "claude"), "")
            accounts = [("Main", emails.get("main", ""), main_usage), *spoken]
        words = menu_format.strip_words(
            groups, [(brand, label) for brand, label in readings if label],
            accounts, ring=ring, working=counts[0], attention=counts[1],
            paused_until=self._pause_shown())
        if words == getattr(self, "_strip_words", None):
            return
        set_tip = getattr(button, "setToolTip_", None)
        set_label = getattr(button, "setAccessibilityLabel_", None)
        if set_tip is not None:
            set_tip(words or None)
        if set_label is not None:
            set_label(words or None)
        self._strip_words = words

    @staticmethod
    def _strip_inks(dark: bool) -> dict:
        """Every ink the strip's two drawn objects use, resolved by hand from
        `dark`. A dynamic colour resolves against the *drawing* context, and an
        offscreen NSImage has no menu-bar appearance to resolve against — so
        `labelColor` would come out black on black exactly when the bar is dark.
        This file has been caught by that four times (`ICON_DISCONNECTED`, the
        usage cluster, the brand marks, the to-do stack)."""
        from AppKit import NSColor

        base = NSColor.whiteColor() if dark else NSColor.blackColor()
        # systemOrange / systemRed, pinned to their sRGB values per appearance
        # rather than taken from the dynamic colours, for the reason above.
        if dark:
            warn = NSColor.colorWithSRGBRed_green_blue_alpha_(1.0, 0.624, 0.039, 1.0)
            crit = NSColor.colorWithSRGBRed_green_blue_alpha_(1.0, 0.271, 0.227, 1.0)
        else:
            warn = NSColor.colorWithSRGBRed_green_blue_alpha_(1.0, 0.584, 0.0, 1.0)
            crit = NSColor.colorWithSRGBRed_green_blue_alpha_(1.0, 0.231, 0.188, 1.0)
        return {
            "base": base,
            # ink-2 one rank below labelColor's own ~85% weight.
            "ink2": base.colorWithAlphaComponent_(0.55),
            "ink3": base.colorWithAlphaComponent_(0.30 if dark else 0.28),
            "track": base.colorWithAlphaComponent_(0.14 if dark else 0.12),
            "fill": base.colorWithAlphaComponent_(0.40 if dark else 0.35),
            "warn": warn,
            "crit": crit,
        }

    def _usage_ring_image(self, reading, dark: bool):
        """One limit's ring (`strip_art.ring_image`) for a
        `menu_format.StripReading`. Returns `(NSImage, baseline)`.

        Green to `USAGE_WARN_PERCENT`, amber to `USAGE_CRIT_PERCENT`, red
        above; the figure beside it says the number. Every ink is resolved by
        hand from `dark` (`_strip_inks`).

        Cached per (percent, tier, twelfth, appearance): the strip repaints
        four times a second and the readings change at most twice a minute."""
        percent = reading.percent
        key = (None if percent is None else round(percent), reading.tier,
               reading.elapsed, bool(dark))
        hit = self._usage_cache.get(key)
        if hit is not None:
            return hit

        elapsed = (None if reading.elapsed is None
                   else reading.elapsed / menu_format.ELAPSED_STEPS)
        img = strip_art.ring_image(percent, elapsed, reading.tier, dark,
                                   self._strip_inks(dark))
        # Centred on the counts' cap height, as the faces are.
        count_font = self._strip_fonts()[0]
        h = strip_art.RING_PT
        result = (img, (h - count_font.capHeight()) / 2.0)
        # Over a long life the distinct keys never stop coming; only the
        # current one is ever drawn again.
        if len(self._usage_cache) >= USAGE_RING_CACHE_MAX:
            self._usage_cache.clear()
        self._usage_cache[key] = result
        return result

    # --- Settings, driven from the panel ---
    #
    # Each of these used to be a rumps callback flipping `sender.state`, with the
    # menu item as the model. They take a value now: the panel sends the state it
    # wants, the app applies it, stores it and pushes the whole settings block
    # back. Nothing reads a widget to find out what the app is set to.

    def _set_notification_sound(self, enabled: bool) -> None:
        """Mute/unmute the chime played when a notification card surfaces."""
        self._settings["notification_sound"] = enabled
        save_preferences(updates={"notification_sound": enabled})

        self._apply_sound()

    def _apply_sound(self) -> None:
        """The chime follows its switch, and is silent through a pause. Plain
        attribute write — the daemon reads it when its debounce timer fires, so
        this needs no loop hop and takes effect immediately, even on a chime
        that is already armed."""
        if self._daemon:
            self._daemon.notification_sound_enabled = (
                bool(self._settings.get("notification_sound", True))
                and not self._banners_paused())

    def _banners_paused(self) -> bool:
        """Never longer than one pause: a clock set back must not stretch it."""
        left = getattr(self, "_banners_paused_until", 0.0) - time.time()
        return 0 < left <= PAUSE_SECONDS

    def _on_pause_notifications(self, on: bool) -> None:
        """Hold this Mac's agent notifications and their sound off for an hour,
        or let them back. Security, Dark Army's own notices, Undo and a lost
        answer still show. The switch reads "until" off the context push that
        follows, never off its own press."""
        until = time.time() + PAUSE_SECONDS if on else 0.0
        self._banners_paused_until = until
        self._apply_sound()
        if on:
            timer = threading.Timer(
                PAUSE_SECONDS, lambda: callAfter(self._end_pause_if_over))
            timer.daemon = True
            timer.start()
        if self._daemon:
            self._daemon.analytics().track("notifications_paused", {"on": bool(on)})

    def _end_pause_if_over(self) -> None:
        """The hour's end, from its timer and from the 30s tick: a Mac asleep
        stops the timer's clock, not the wall's."""
        if not getattr(self, "_banners_paused_until", 0.0) or self._banners_paused():
            return
        self._banners_paused_until = 0.0
        self._apply_sound()
        self._push_panel_context(respawn=False)
        # What it held back is said once, as a count.
        waiting = max(0, getattr(self, "_attention_count", 0) or 0)
        if waiting and self._settings["notification_banners"]:
            self._notifier.post_notice("pause-over", menu_format.need_you(waiting),
                                       "Notifications are on again.")

    def _set_auto_compact(self, enabled: bool) -> None:
        """Let Dark Army run `/compact` for a full session, or go back to asking.

        Plain attribute write, same as the chime: the policy reads the flag when
        it decides, so switching this off stops the next decision rather than
        having to unwind one. A compact already pushed is somebody else's
        history now — there is nothing here that could take it back.
        """
        self._settings["auto_compact"] = enabled
        save_preferences(updates={"auto_compact": enabled})
        if self._daemon:
            self._daemon.auto_compact_enabled = enabled

    def _set_limit_resume(self, enabled: bool) -> None:
        """Let Dark Army carry a rate-limited session on after the reset, or
        leave it waiting for you. `_set_auto_compact`'s shape: the policy
        reads the flag when it decides, and turning it off drops every
        scheduled resume on the next snapshot."""
        self._settings["limit_resume"] = enabled
        save_preferences(updates={"limit_resume": enabled})
        if self._daemon:
            self._daemon.limit_resume_enabled = enabled

    def _set_chief_rebuilds(self, enabled: bool) -> None:
        """Whether the Chief Agent may rebuild and restart Dark Army. The
        daemon reads the flag at every step, so turning it off ends a press
        before anything is installed."""
        self._settings["chief_rebuilds"] = enabled
        save_preferences(updates={"chief_rebuilds": enabled})
        if self._daemon:
            self._daemon.chief_rebuilds_enabled = enabled

    def _set_fast_track(self, enabled: bool) -> None:
        """Whether a Lead may run a fast track. The daemon reads the flag at
        every step, so turning it off stops a landing that has not moved
        main."""
        self._settings["fast_track"] = enabled
        save_preferences(updates={"fast_track": enabled})
        if self._daemon:
            self._daemon.fast_track_enabled = enabled

    def _set_factory_fixes(self, enabled: bool) -> None:
        """Whether the Delivery Agent may put its own repairs on main. The
        daemon reads the flag at every step, so turning it off stops a
        landing that has not moved main."""
        self._settings["factory_fixes"] = enabled
        save_preferences(updates={"factory_fixes": enabled})
        if self._daemon:
            self._daemon.factory_fixes_enabled = enabled

    def _set_deploy_repairs(self, enabled: bool) -> None:
        """Whether a deploy may repair a red test and push by itself. Read
        when a deploy starts."""
        self._settings["deploy_repairs"] = enabled
        save_preferences(updates={"deploy_repairs": enabled})
        if self._daemon:
            self._daemon.deploy_repairs_enabled = enabled

    def _feed_maintenance(self) -> None:
        """Hand the daemon the maintenance schedule's three facts from
        `_settings`. Plain attribute assignments, the chore dict **replaced
        whole**: the daemon's loop reads them at its next tick and nothing
        here waits on it. Safe before the daemon's loop exists."""
        if not self._daemon:
            return
        self._daemon.maintenance_enabled = bool(
            self._settings.get("maintenance_enabled", False))
        self._daemon.maintenance_hour = maintenance.clean_hour(
            self._settings.get("maintenance_hour", maintenance.DEFAULT_HOUR))
        self._daemon.maintenance_chores = {
            c.id: bool(self._settings.get(c.pref_key, c.default_on))
            for c in maintenance.CHORES}
        # The section's lines and switches ride the board snapshot, so the
        # surfaces are told now rather than at the daemon's next tick: a hop
        # to the loop (this runs on the AppKit thread; `_notify_board` is
        # loop-only), dropped with no loop as every other cross-thread call
        # here is.
        if self._loop:
            self._loop.call_soon_threadsafe(self._daemon._maintenance_notify)

    def _set_maintenance(self, enabled: bool) -> None:
        """The master switch of scheduled maintenance (AppKit main thread).
        Off by default: a schedule the person switched on is the standing
        gesture for its chores (docs/maintenance-runs.md)."""
        self._settings["maintenance_enabled"] = enabled
        save_preferences(updates={"maintenance_enabled": enabled})
        self._feed_maintenance()

    def _set_maintenance_chore(self, chore_id, enabled: bool) -> None:
        """One chore's switch. An id outside `maintenance.CHORES` is
        ignored, never stored."""
        chore = maintenance.chore_by_id(chore_id)
        if chore is None:
            logger.info("ignoring a maintenance switch for %r", chore_id)
            return
        self._settings[chore.pref_key] = enabled
        save_preferences(updates={chore.pref_key: enabled})
        self._feed_maintenance()

    def _set_maintenance_hour(self, hour) -> None:
        """The night window's start hour, 00 to 06; anything else reads as
        the default. Desk only: the phone cannot set it."""
        value = maintenance.clean_hour(hour)
        self._settings["maintenance_hour"] = value
        save_preferences(updates={"maintenance_hour": value})
        self._feed_maintenance()

    def _on_maintenance_request(self, value) -> None:
        """A phone's `maintenance_chore` request: `{chore, enabled}`."""
        if not isinstance(value, dict):
            return
        self._set_maintenance_chore(value.get("chore"),
                                    bool(value.get("enabled")))

    def _set_typed_reply(self, enabled: bool) -> None:
        """Deliver replies by typing into the session's own terminal, or
        go back to the channel alone.

        `_set_board_dispatch`'s shape: save the preference, set the daemon's
        plain attribute (read on the loop at the moment of the reply and on
        the snapshot executor when it publishes `reply_via`), then republish.
        The republish is the point: `channel` and `reply_via` ride every row,
        and the reply box appears or vanishes on the *next frame* rather than
        on whatever hook event happens next. Over the loop, because this runs
        on the AppKit thread; silently dropped with no loop, the same posture
        every other cross-thread call here takes.
        """
        self._settings["typed_reply"] = bool(enabled)
        save_preferences(updates={"typed_reply": bool(enabled)})
        if self._daemon:
            self._daemon.typed_reply_enabled = bool(enabled)
            if self._loop:
                asyncio.run_coroutine_threadsafe(
                    self._daemon._wake_surfaces(), self._loop)

    def _set_lan_access(self, enabled: bool) -> None:
        """Open or shut the phone listener.

        `_set_board_dispatch`'s shape: save the preference, tell the daemon.
        The daemon method is thread-safe and schedules `start_lan`/`stop_lan`
        onto its own loop when that loop is running; a failed LAN bind leaves
        the loopback listener alone.
        """
        self._settings["lan_access"] = bool(enabled)
        save_preferences(updates={"lan_access": bool(enabled)})
        if self._daemon:
            self._daemon.set_lan_access(bool(enabled))

    def _set_remote_access(self, enabled: bool) -> None:
        """Open or shut the away path — the relay connector.

        `_set_lan_access`'s shape exactly: save the preference, tell the
        daemon. `BobDaemon.set_remote_access` is thread-safe and schedules
        the connector's start/stop onto its own loop; nothing here blocks
        the AppKit thread.
        """
        self._settings["remote_access"] = bool(enabled)
        save_preferences(updates={"remote_access": bool(enabled)})
        if self._daemon:
            self._daemon.set_remote_access(bool(enabled))

    def _set_relay_ws(self, enabled: bool) -> None:
        """Open or shut the away link's socket lane.

        `_set_remote_access`'s shape exactly: save the preference, tell the
        daemon. `BobDaemon.set_relay_ws` is thread-safe and schedules the
        socket connector's start/stop onto its own loop — started only
        while away access is on too; nothing here blocks the AppKit thread.
        """
        self._settings["relay_ws"] = bool(enabled)
        save_preferences(updates={"relay_ws": bool(enabled)})
        if self._daemon:
            self._daemon.set_relay_ws(bool(enabled))

    def _set_phone_push(self, enabled: bool) -> None:
        """Buzz the paired phone about alerts, or stop.

        `_set_lan_access`'s shape: save the preference, tell the daemon. The
        daemon setter is a plain thread-safe bool write read at the moment an
        alert drains, so the flip silences (or arms) the very next buzz.
        """
        self._settings["phone_push"] = bool(enabled)
        save_preferences(updates={"phone_push": bool(enabled)})
        if self._daemon:
            self._daemon.set_phone_push(bool(enabled))

    def _set_analytics_enabled(self, enabled: bool) -> None:
        """*Share anonymous usage analytics* (docs/analytics.md).

        `_set_phone_push`'s shape: save the preference, tell the daemon,
        whose sender reads the bool per event and drops its queue when off.
        """
        self._settings["analytics_enabled"] = bool(enabled)
        save_preferences(updates={"analytics_enabled": bool(enabled)})
        if self._daemon:
            self._daemon.set_analytics_enabled(bool(enabled))

    def _set_analytics_review_enabled(self, enabled: bool) -> None:
        """*Review the numbers daily and suggest cards* (docs/analytics.md,
        *The daily review*). `_set_analytics_enabled`'s shape: save the
        preference, tell the daemon, whose keeper reads the bool per pass."""
        self._settings["analytics_review_enabled"] = bool(enabled)
        save_preferences(updates={"analytics_review_enabled": bool(enabled)})
        if self._daemon:
            self._daemon.set_analytics_review_enabled(bool(enabled))

    def _set_repo_economy_switch(self, key: str, enabled: bool) -> None:
        """The four repo-economy switches (learned command facts, the
        stuck-turn watch, unused-tool suggestions, the stuck-turn nudge):
        `_set_analytics_review_enabled`'s shape. Save the preference, tell the
        daemon, whose setter writes a plain bool and never blocks."""
        self._settings[key] = bool(enabled)
        save_preferences(updates={key: bool(enabled)})
        if self._daemon:
            getattr(self._daemon, "set_" + key)(bool(enabled))

    def _set_repo_facts_enabled(self, enabled: bool) -> None:
        self._set_repo_economy_switch("repo_facts_enabled", enabled)

    def _set_stuck_turn_enabled(self, enabled: bool) -> None:
        self._set_repo_economy_switch("stuck_turn_enabled", enabled)

    def _set_tool_suggestions_enabled(self, enabled: bool) -> None:
        self._set_repo_economy_switch("tool_suggestions_enabled", enabled)

    def _set_stuck_nudge_enabled(self, enabled: bool) -> None:
        self._set_repo_economy_switch("stuck_nudge_enabled", enabled)

    def _set_battery_buzz_percent(self, percent: int) -> None:
        """Buzz the phone once per discharge at this battery level, 0 for off.

        `_set_phone_push`'s shape: save the preference, tell the daemon. The
        daemon setter is a plain thread-safe int write read at decision time.
        """
        percent = _battery_level(percent)
        self._settings["battery_buzz_percent"] = percent
        save_preferences(updates={"battery_buzz_percent": percent})
        if self._daemon:
            self._daemon.set_battery_buzz_percent(percent)

    def _set_board_dispatch(self, enabled: bool) -> None:
        """Let Dark Army start a session from a board card, or stop it entirely.

        Plain attribute write, like the chime and auto-compact above, and read at
        the moment of the press rather than held anywhere: `dispatch_card`
        checks it before anything else, so switching this off refuses the *next*
        press. A session already launched belongs to whoever is using it — there
        is nothing here that could take one back, and nothing that tries.
        """
        self._settings["board_dispatch"] = enabled
        save_preferences(updates={"board_dispatch": enabled})
        if self._daemon:
            self._daemon.board_dispatch_enabled = enabled
            # Off also ends every Lead's permission
            # (`board_dispatch_changed`). And the flag rides in the board
            # snapshot, and the Start button is
            # *absent* when it is false — so the panel has to be told now rather
            # than at whatever the next card edit happens to be. Over the loop
            # (this runs on the AppKit thread and the republish reads SQLite),
            # and silently dropped with no loop, which is the same posture every
            # other cross-thread call here takes.
            if self._loop:
                asyncio.run_coroutine_threadsafe(
                    self._daemon.board_dispatch_changed(), self._loop)

    def _set_board_own_terminal(self, enabled: bool) -> None:
        """Legacy toggle: `True` is the own terminal, `False` reads the same
        (the VS Code launcher it once meant is gone).

        `_set_board_dispatch`'s shape: save the preference, tell the daemon.
        Plain attribute write, read by `_dispatch_card_locked` at the moment
        of the press, so switching it changes the *next* Start and nothing
        already running. Republished for `_set_board_dispatch`'s reason: the
        flag rides the board snapshot (`own_terminal_enabled`) so the panel
        can say where the next terminal will open.
        """
        # Either value is the own terminal now; the tick is written true so an
        # older build reads a consistent answer, and the launcher says so.
        self._settings["board_own_terminal"] = True
        self._settings["board_launcher"] = "own"
        save_preferences(updates={"board_own_terminal": True,
                                  "board_launcher": "own"})
        if self._daemon:
            self._daemon.board_own_terminal_enabled = True
            self._daemon.board_launcher = "own"
            if self._loop:
                asyncio.run_coroutine_threadsafe(
                    self._daemon._publish_board(), self._loop)

    def _set_board_launcher(self, value: str) -> None:
        """Choose where a started card's terminal opens: `"own"` (Dark Army's
        panel) or `"terminal"` (a plain Terminal window). A stale `"editor"`
        is taken as `"own"`.

        `_set_board_own_terminal`'s shape: save, tell the daemon, republish.
        Both preferences are written — `board_own_terminal` as `value ==
        "own"` — so a downgraded build reads a consistent answer from the
        old key. Read at the moment of a press, so it changes the next Start
        and nothing already running.
        """
        if value == "editor":
            value = "own"
        if value not in dispatch.LAUNCHERS:
            logger.warning("set_board_launcher: %r is not a launcher", value)
            return
        self._settings["board_launcher"] = value
        self._settings["board_own_terminal"] = True
        save_preferences(updates={"board_launcher": value,
                                  "board_own_terminal": True})
        if self._daemon:
            self._daemon.board_launcher = value
            self._daemon.board_own_terminal_enabled = True
            if self._loop:
                asyncio.run_coroutine_threadsafe(
                    self._daemon._publish_board(), self._loop)

    def _set_board_autostart(self, enabled: bool) -> None:
        """Let Dark Army start the head of a project's queue by itself.

        `_set_board_dispatch`'s shape exactly, republish included, and the
        republish is the point: `autostart_enabled` rides the board snapshot
        because a *queued card's wording* depends on it — "Dark Army will start it
        when the files are free" against "press Start when the files are
        free". Left unpublished, every queued card on screen would go on
        promising an action Dark Army had just been told not to take, until the next
        unrelated card edit happened to refresh the board.

        Checked at the moment the drain fires (`_flush_queue_dispatches`), so
        switching it off stops the *next* auto-start; a session already
        launched belongs to whoever is using it.
        """
        self._settings["board_autostart"] = enabled
        save_preferences(updates={"board_autostart": enabled})
        if self._daemon:
            self._daemon.board_autostart_enabled = enabled
            if self._loop:
                asyncio.run_coroutine_threadsafe(
                    self._daemon._publish_board(), self._loop)

    def _set_magpie_enabled(self, enabled: bool) -> None:
        """Switch the phone's Magpie tile on or off.

        `_set_board_autostart`'s shape: save, tell the daemon, republish so
        the phone's tile says it is switched off on the next state rather than
        when something unrelated wakes it. The daemon reads the flag on its
        loop and refuses a stale screen's send with `magpie_off`.
        """
        self._settings["magpie_enabled"] = bool(enabled)
        save_preferences(updates={"magpie_enabled": bool(enabled)})
        if self._daemon:
            self._daemon.magpie_enabled = bool(enabled)
            if self._loop:
                asyncio.run_coroutine_threadsafe(
                    self._daemon._publish_board(), self._loop)

    def _set_board_epics(self, enabled: bool) -> None:
        """Group cards into epics by themselves (`docs/epics.md`).

        `_set_board_autostart`'s shape: save, tell the daemon, republish so
        the Settings line reads the new state. Switching it off stops the
        after-filing and twice-a-day runs; "Regroup now" still works."""
        self._settings["board_epics"] = enabled
        save_preferences(updates={"board_epics": enabled})
        if self._daemon:
            self._daemon.board_epics_enabled = enabled
            if self._loop:
                asyncio.run_coroutine_threadsafe(
                    self._daemon._publish_board(), self._loop)

    def _set_board_show_epics(self, enabled: bool) -> None:
        """Show Prep and Backlog in epic boxes, or as one plain list.

        `_set_board_epics`' shape: save, tell the daemon, republish so the
        phone hears it. A view only: no card or epic is read or written, and
        the grouping switch (`board_epics`) is left alone."""
        self._settings["board_show_epics"] = enabled
        save_preferences(updates={"board_show_epics": enabled})
        if self._daemon:
            self._daemon.board_show_epics = enabled
            if self._loop:
                asyncio.run_coroutine_threadsafe(
                    self._daemon._publish_board(), self._loop)

    def _set_board_sort(self, name: str) -> None:
        """The order the cards stand in inside each column. A view only: a
        name Dark Army does not know is kept as Score."""
        self._save_board_view("board_sort",
                              name if name in BOARD_SORTS else "score")

    def _set_board_sort_turned(self, turned: bool) -> None:
        """Turn the order inside each column round, or back."""
        self._save_board_view("board_sort_turned", turned)

    def _save_board_view(self, key: str, value) -> None:
        """Save one of the board's view choices, tell the daemon under the
        same name and republish so the phone hears it."""
        self._settings[key] = value
        save_preferences(updates={key: value})
        if self._daemon:
            setattr(self._daemon, key, value)
            if self._loop:
                asyncio.run_coroutine_threadsafe(
                    self._daemon._publish_board(), self._loop)

    def _request_epic_regroup(self) -> None:
        """Settings' "Regroup now": hand the daemon the request and return.
        Never waits on the daemon (this runs on the AppKit thread), so the
        coroutine is scheduled and its result is not read."""
        if self._daemon and self._loop:
            asyncio.run_coroutine_threadsafe(
                self._daemon.request_epic_regroup(), self._loop)

    def _set_deploy_ci_reruns(self, count: int) -> None:
        """How many times a deploy re-runs a GitHub run no runner picked up
        (Settings → Pipeline); 0 is off. Stored and applied clamped, and
        read by the next deploy or review run that starts."""
        count = _ci_reruns(count)
        self._settings["deploy_ci_reruns"] = count
        save_preferences(updates={"deploy_ci_reruns": count})
        if self._daemon:
            self._daemon.set_deploy_ci_reruns(count)

    def _set_suite_parallel(self, count: int) -> None:
        """Settings → Board → Big test runs at once. Only stored: the test
        line reads the file at every look, so nothing reaches the daemon."""
        count = _suite_parallel(count)
        self._settings["suite_parallel"] = count
        save_preferences(updates={"suite_parallel": count})

    def _set_default_tool(self, tool: str) -> None:
        """Settings → Board → Default assistant: the assistant a card that
        names none is given, and the composer's starting pick. Stored as the
        daemon normalised it, republished so the composer follows."""
        from dark_army_daemon import dispatch
        tool = dispatch.normalise_default_tool(tool)
        self._settings["default_tool"] = tool
        save_preferences(updates={"default_tool": tool})
        if self._daemon:
            self._daemon.set_default_tool(tool)
            if self._loop:
                asyncio.run_coroutine_threadsafe(
                    self._daemon._publish_board(), self._loop)

    def _set_helpers_local_model(self, value: str) -> None:
        """Settings → Pipeline → Dark Army's helpers run on: Claude (`""`) or
        a local choice (`docs/local-model.md`). On the AppKit thread; the shape
        is checked with the pure `dispatch.local_tag`, stored, handed to the
        daemon as a whole attribute swap (no wait) and the board republished
        through `run_coroutine_threadsafe`, never `.result()`."""
        from dark_army_daemon import dispatch
        value = str(value or "")
        if value and not dispatch.local_tag(value):
            value = ""
        self._settings["helpers_local_model"] = value
        save_preferences(updates={"helpers_local_model": value})
        if self._daemon:
            self._daemon.set_helpers_local_model(value)
            if self._loop:
                asyncio.run_coroutine_threadsafe(
                    self._daemon._publish_board(), self._loop)

    def _set_mission_local_enabled(self, on: bool) -> None:
        """The retired "Lead Agents may run on the local model" switch
        (2026-12-20). An older panel may still send it: the value is stored
        (the key is never renamed or dropped) but no longer handed to the
        daemon, so Comm's + stays on Claude; Support Agents on the rail is
        the one door to Lead Agents on the local model."""
        on = on is True
        self._settings["mission_local_enabled"] = on
        save_preferences(updates={"mission_local_enabled": on})

    def _set_mission_local_model(self, value: str) -> None:
        """Settings → Pipeline → Support Agents' local model: `""` (the
        suggestion), `local:<tag>` or `router:<name>` (the model router).
        `_set_helpers_local_model`'s shape."""
        from dark_army_daemon import dispatch
        value = str(value or "")
        if value and not (dispatch.local_tag(value)
                          or dispatch.router_name(value)):
            value = ""
        self._settings["mission_local_model"] = value
        save_preferences(updates={"mission_local_model": value})
        if self._daemon:
            self._daemon.set_mission_local_model(value)
            if self._loop:
                asyncio.run_coroutine_threadsafe(
                    self._daemon._publish_board(), self._loop)

    def _republish_board(self) -> None:
        if self._daemon and self._loop:
            asyncio.run_coroutine_threadsafe(
                self._daemon._publish_board(), self._loop)

    def _set_model_router(self, value) -> None:
        """Settings → Board → Model router: the switch. On the AppKit thread;
        stored, handed to the daemon as a whole-attribute swap (no wait) and
        the board republished through `run_coroutine_threadsafe`."""
        enabled = value is True
        self._settings["model_router_enabled"] = enabled
        save_preferences(updates={"model_router_enabled": enabled})
        if self._daemon:
            self._daemon.set_model_router(
                enabled, self._settings.get("model_router_models", []),
                _router_key_present())
        self._republish_board()

    def _set_local_split_mode(self, value) -> None:
        """Settings → Board → Local model → Send some work to the local model:
        `off`, `background` or `helpers`. On the AppKit thread; stored, handed
        to the daemon as a whole-attribute swap (the daemon starts or stops
        the proxy on its own loop, and logs the change for analytics) and the
        board republished through `run_coroutine_threadsafe`."""
        mode = _split_mode(value)
        self._settings["local_split_mode"] = mode
        save_preferences(updates={"local_split_mode": mode})
        if self._daemon:
            self._daemon.set_local_split(
                mode, self._settings.get("local_split_model", ""))
        self._republish_board()

    def _set_local_split_model(self, value) -> None:
        """The Ollama tag split traffic runs on; `""` is the default."""
        model = _split_model(value)
        self._settings["local_split_model"] = model
        save_preferences(updates={"local_split_model": model})
        if self._daemon:
            self._daemon.set_local_split(
                self._settings.get("local_split_mode", "off"), model)
        self._republish_board()

    def _set_model_router_models(self, value) -> None:
        """The model names typed when the router lists none: a string
        (comma or newline separated) or a list; only well-formed names are
        kept."""
        names = _router_names(value)
        self._settings["model_router_models"] = names
        save_preferences(updates={"model_router_models": names})
        if self._daemon:
            self._daemon.set_model_router(
                self._settings.get("model_router_enabled", False), names,
                _router_key_present())
        self._republish_board()

    def _set_model_router_key(self, value) -> None:
        """The router's client key: validated, written atomically at 0600 to
        the private settings file (`paths.ROUTER_SETTINGS_PATH`), and never
        logged, stored as a preference or sent anywhere else. `""` deletes
        the file. A key that fails validation is refused with a log line that
        names no value."""
        from dark_army_daemon import paths, router_models
        key = value if isinstance(value, str) else ""
        key = key.strip()
        if key and not router_models.valid_key(key):
            logger.warning("model router client key refused: not a "
                           "well-formed key")
            return
        path = paths.ROUTER_SETTINGS_PATH
        try:
            if not key:
                try:
                    os.unlink(path)
                except FileNotFoundError:
                    pass
            else:
                paths.ensure_state_dir()
                tmp = f"{path}.{secrets.token_hex(8)}.tmp"
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                             | getattr(os, "O_NOFOLLOW", 0), 0o600)
                try:
                    os.fchmod(fd, 0o600)
                    with os.fdopen(fd, "w", encoding="utf-8") as fh:
                        fd = -1
                        fh.write(json.dumps(router_models.settings_body(key)))
                    os.replace(tmp, path)
                except BaseException:
                    if fd >= 0:
                        os.close(fd)
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass
                    raise
        except OSError:
            logger.warning("could not write the model router key file",
                           exc_info=False)
            return
        if self._daemon:
            self._daemon.set_model_router(
                self._settings.get("model_router_enabled", False),
                self._settings.get("model_router_models", []), bool(key))
        self._republish_board()

    def _set_board_load_ceiling(self, percent: int) -> None:
        """The share of this Mac Dark Army's processes may use before no
        further card starts (`fleet_load.py`); 0 is off. Stored as sent,
        applied clamped, republished so a queued card's sentence follows."""
        percent = _load_ceiling(percent)
        self._settings["board_load_ceiling"] = percent
        save_preferences(updates={"board_load_ceiling": percent})
        if self._daemon:
            self._daemon.set_board_load_ceiling(percent)
            if self._loop:
                asyncio.run_coroutine_threadsafe(
                    self._daemon._publish_board(), self._loop)

    def _set_board_parallel(self, n: int) -> None:
        """How many agents may work at once in any one project.

        `_set_board_autostart`'s shape, republish included and for its reason:
        `parallel_limit` rides the board snapshot — the Pipeline readout draws
        "RUN 2/3" from it and a queued card's own sentence is composed against
        the count it bounds — so leaving it unpublished would show yesterday's
        number until some unrelated card edit refreshed the board.

        Stored unclamped and applied clamped. The daemon's setter is the one
        bound, so the number Dark Army obeys and the number it publishes are the
        same by construction even when the file on disk says something else.
        """
        self._settings["board_parallel"] = int(n)
        save_preferences(updates={"board_parallel": int(n)})
        if self._daemon:
            self._daemon.set_board_parallel(int(n))
            if self._loop:
                asyncio.run_coroutine_threadsafe(
                    self._daemon._publish_board(), self._loop)

    def _set_panel_scale(self, n: int) -> None:
        """The panel's size as a percent of the design.

        `_set_board_parallel`'s shape minus the daemon half: there is no
        daemon-side consumer and no snapshot to republish. Stored unclamped;
        the panel's `PanelScale.resolved` is the one bound, so a hand-edited
        300 draws at 100% and ticks 100%.
        """
        self._settings["panel_scale"] = int(n)
        save_preferences(updates={"panel_scale": int(n)})

    def _set_cyber_cursor(self, enabled: bool) -> None:
        """The hosted terminal's cyber cursor.

        `_set_panel_scale`'s shape: a panel-only look with no daemon attribute
        and no snapshot to republish; the dispatcher's context push redraws
        the pane and the settings window.
        """
        self._settings["cyber_cursor"] = bool(enabled)
        save_preferences(updates={"cyber_cursor": bool(enabled)})

    def _set_classic_look(self, enabled: bool) -> None:
        """The opaque look from before Liquid Glass.

        `_set_cyber_cursor`'s shape: a panel-only look with no daemon
        attribute and no snapshot to republish; the dispatcher's context
        push redraws the panel and the settings window.
        """
        self._settings["classic_look"] = bool(enabled)
        save_preferences(updates={"classic_look": bool(enabled)})

    def _set_always_dark(self, enabled: bool) -> None:
        """*Always dark* for the new look: `_set_classic_look`'s shape."""
        self._settings["always_dark"] = bool(enabled)
        save_preferences(updates={"always_dark": bool(enabled)})

    def _set_comm_chat(self, enabled: bool) -> None:
        """Hosted terminals draw as a chat, or as the raw terminal.

        `_set_cyber_cursor`'s shape: a panel-only look with no daemon
        attribute and no snapshot to republish; the dispatcher's context
        push redraws Comm and the settings window.
        """
        self._settings["comm_chat"] = bool(enabled)
        save_preferences(updates={"comm_chat": bool(enabled)})

    def _set_board_compact(self, enabled: bool) -> None:
        """One line per card on the panel's board, or every card in full.

        `_set_cyber_cursor`'s shape: a panel-only look with no daemon
        attribute and no snapshot to republish; the dispatcher's context
        push redraws the board and the settings window.
        """
        self._settings["board_compact"] = bool(enabled)
        save_preferences(updates={"board_compact": bool(enabled)})

    def _set_board_parallel_root(self, value) -> None:
        """One project's own dial, set from the pipeline heading.

        `_set_board_parallel`'s shape exactly — store, apply, republish — with
        the map as the stored thing. A limit of 0 (or anything below 1) is the
        wire's "back to the shared default" and removes the entry at both ends,
        so the file never grows a row meaning "the same as the default".

        Stored as sent and clamped at the daemon, for `_set_board_parallel`'s
        reason. This verb rides the panel's stdin/stdout channel alone:
        `preferences.json` is written by this process, so the write has to
        land here — it is not on the loopback or LAN action tables.
        """
        if not isinstance(value, dict):
            logger.info("ignoring a per-project parallel dial that is not a "
                        "root/limit pair")
            return
        root = str(value.get("root") or "").strip()
        if not root:
            logger.info("ignoring a per-project parallel dial with no project")
            return
        try:
            limit = int(value.get("limit") or 0)
        except (TypeError, ValueError):
            limit = 0
        current = dict(self._settings.get("board_parallel_by_root") or {})
        if limit < 1:
            current.pop(root, None)
        else:
            current[root] = limit
        self._settings["board_parallel_by_root"] = current
        save_preferences(updates={"board_parallel_by_root": current})
        if self._daemon:
            self._daemon.set_board_parallel_override(root, limit or None)
            if self._loop:
                asyncio.run_coroutine_threadsafe(
                    self._daemon._publish_board(), self._loop)

    def _set_deploy_remote_root(self, value) -> None:
        """One project's deploy remote and visibility, set from Settings ▸
        Projects ▸ Deploy: `{root, remote?, public?}` (docs/deploy.md).

        `_set_board_isolation_root`'s shape — store, save, daemon setter,
        republish. A key the payload carries replaces that key; `remote`
        empty clears it (back to the branch's upstream) and `public` null
        clears the flag. The value is cleaned by `deploys.clean_entry`
        before it is stored, so the file never holds a remote git would
        read as an option. Touches no AppKit.
        """
        if not isinstance(value, dict):
            logger.info("ignoring a deploy remote that is not a dict")
            return
        root = str(value.get("root") or "").strip()
        if not root:
            logger.info("ignoring a deploy remote with no project")
            return
        current = dict(self._settings.get("deploy_remote_by_root") or {})
        entry = dict(current.get(root) or {}) \
            if isinstance(current.get(root), dict) else {}
        if "remote" in value:
            remote = deploys.clean_remote(value.get("remote"))
            if str(value.get("remote") or "").strip() and not remote:
                logger.info("ignoring a deploy remote git could not use")
                return
            if deploys.holds_secret(remote):
                logger.info("ignoring a deploy remote with a password in it")
                return
            if remote:
                entry["remote"] = remote
            else:
                entry.pop("remote", None)
        if "public" in value:
            # A bool, or the settings chips' strings: "true", "false", and
            # "" for "not said".
            flag = value.get("public")
            if isinstance(flag, str):
                flag = {"true": True, "false": False}.get(flag.strip().lower())
            if isinstance(flag, bool):
                entry["public"] = flag
            else:
                entry.pop("public", None)
        cleaned = deploys.clean_entry(entry)
        if cleaned:
            current[root] = cleaned
        else:
            current.pop(root, None)
        self._settings["deploy_remote_by_root"] = current
        save_preferences(updates={"deploy_remote_by_root": current})
        if self._daemon:
            self._daemon.set_deploy_remote(root, cleaned)
            if self._loop:
                asyncio.run_coroutine_threadsafe(
                    self._daemon._publish_board(), self._loop)

    def _set_alerts_quiet_root(self, value) -> None:
        """One project's quiet switch, set from Settings ▸ Projects:
        `{root, quiet}`.

        `_set_board_isolation_root`'s shape — store, save, daemon setter.
        Only *quiet* is stored (`{root: True}`); `quiet` false removes the
        row. The settings picks send `quiet` as the string "true" / "false";
        a real bool is accepted too. Nothing is republished: the quiet set
        changes no bucket, card or count, only whether a chime, banner or
        phone buzz is delivered. Touches no AppKit.
        """
        if not isinstance(value, dict):
            logger.info("ignoring a quiet switch that is not a root/quiet pair")
            return
        root = str(value.get("root") or "").strip()
        if not root:
            logger.info("ignoring a quiet switch with no project")
            return
        flag = value.get("quiet")
        if isinstance(flag, str):
            flag = flag.strip().lower() == "true"
        quiet = flag is True
        current = dict(self._settings.get("alerts_quiet_by_root") or {})
        if quiet:
            current[root] = True
        else:
            current.pop(root, None)
        self._settings["alerts_quiet_by_root"] = current
        save_preferences(updates={"alerts_quiet_by_root": current})
        if self._daemon:
            self._daemon.set_alerts_quiet_root(root, quiet)

    def _set_agent_issues_root(self, value) -> None:
        """One project's "agents may open GitHub issues" switch, set from
        Settings ▸ Projects: `{root, on}`. `_set_alerts_quiet_root`'s shape;
        only `True` is stored. The board is republished because a card's
        issue line can change with it. Touches no AppKit
        (`docs/agent-issues.md`)."""
        if not isinstance(value, dict):
            logger.info("ignoring an issue switch that is not a root/on pair")
            return
        root = str(value.get("root") or "").strip()
        if not root:
            logger.info("ignoring an issue switch with no project")
            return
        flag = value.get("on")
        if isinstance(flag, str):
            flag = flag.strip().lower() == "true"
        on = flag is True
        current = dict(self._settings.get("agent_issues_by_root") or {})
        if on:
            current[root] = True
        else:
            current.pop(root, None)
        self._settings["agent_issues_by_root"] = current
        save_preferences(updates={"agent_issues_by_root": current})
        if self._daemon:
            self._daemon.set_agent_issue_root(root, on)
            if self._loop:
                asyncio.run_coroutine_threadsafe(
                    self._daemon._publish_board(), self._loop)

    def _set_board_isolation_root(self, value) -> None:
        """One project's card-isolation switch, set from the board's In
        progress heading: `{root, enabled}`.

        `_set_board_parallel_root`'s shape exactly — store, save, daemon
        setter, republish. Only *off* is stored (`{root: False}`); `enabled`
        true removes the row, so the file never grows an entry meaning "the
        same as the default". Rides the panel's stdin/stdout channel alone:
        `preferences.json` is this process's to write. Touches no AppKit.
        """
        if not isinstance(value, dict):
            logger.info("ignoring a card-isolation switch that is not a "
                        "root/enabled pair")
            return
        root = str(value.get("root") or "").strip()
        if not root:
            logger.info("ignoring a card-isolation switch with no project")
            return
        enabled = value.get("enabled") is not False
        current = dict(self._settings.get("board_isolation_by_root") or {})
        if enabled:
            current.pop(root, None)
        else:
            current[root] = False
        self._settings["board_isolation_by_root"] = current
        save_preferences(updates={"board_isolation_by_root": current})
        if self._daemon:
            self._daemon.set_board_isolation_override(root, enabled)
            if self._loop:
                asyncio.run_coroutine_threadsafe(
                    self._daemon._publish_board(), self._loop)

    def _reset_role_table(self) -> None:
        """The once-ever reset of the machine-wide Claude row
        (`agent_models.reset_claude_row`): the person approved the
        model-per-role table, and their stored Claude cells (planner Default,
        implementer `sonnet`, ...) would otherwise hide it. Per-project
        overrides, Codex and Grok are untouched, a later Settings press wins
        as before, and one log line names every dropped cell. Runs on the
        AppKit thread before the daemon's setters are fed."""
        migrated, dropped = agent_models.reset_claude_row(self._settings)
        if migrated.get("agent_models_role_table") == self._settings.get(
                "agent_models_role_table"):
            return
        updates = {key: migrated.get(key, {}) for key in
                   ("agent_models", "agent_efforts")}
        updates["agent_models_role_table"] = migrated[
            "agent_models_role_table"]
        self._settings.update(updates)
        save_preferences(updates=updates)
        logger.info("model-per-role table v%d applied; dropped the "
                    "machine-wide Claude cells: %s",
                    agent_models.ROLE_TABLE_VERSION,
                    ", ".join(dropped) or "none")

    def _set_agent_model(self, value) -> None:
        """One chip on the Agent models page: `{provider, slot, model, root?}`.

        `_set_board_parallel_root`'s shape — store, save, daemon setter — with
        two tables as the stored thing. An empty `root` writes the machine-wide
        table; a root writes that project's override, where a `model` of
        `agent_models.INHERIT` removes the entry (the file never grows a row
        meaning "the same as the default"). A name `agent_models.validate`
        refuses is one log line and **no write**: never trimmed to the
        nearest, never stored for the daemon to refuse later.

        No republish: nothing in a snapshot changes. The handler's own
        `_push_panel_context()` redraws the settings window. This verb rides
        the panel's stdin/stdout channel alone — `preferences.json` is this
        process's file — and is deliberately not in `PREFERENCE_REQUESTS`.
        """
        if not isinstance(value, dict):
            logger.info("ignoring an agent model press that is not a "
                        "provider/slot/model triple")
            return
        provider = str(value.get("provider") or "").strip()
        slot = str(value.get("slot") or "").strip()
        model = value.get("model")
        model = str(model if model is not None else "").strip()
        root = str(value.get("root") or "").strip()
        if not agent_models.validate(provider, slot, model, override=bool(root)):
            logger.info("refusing an agent model Dark Army does not know: "
                        "%s/%s = %r", provider, slot, model)
            return
        if not root:
            current = {k: dict(v) for k, v in
                       (self._settings.get("agent_models") or {}).items()
                       if isinstance(v, dict)}
            row = dict(current.get(provider) or {})
            row[slot] = model
            current[provider] = row
            self._settings["agent_models"] = current
            save_preferences(updates={"agent_models": current})
            if self._daemon:
                self._daemon.set_agent_models(current)
            logger.info("Agent model for %s/%s set to %s", provider, slot,
                        model or "Default")
            # The briefs carry the choice, so write it now, not next launch.
            self._resync_agent_packs()
            return
        by_root = {k: v for k, v in
                   (self._settings.get("agent_models_by_root") or {}).items()}
        table = {k: dict(v) for k, v in (by_root.get(root) or {}).items()
                 if isinstance(v, dict)}
        row = dict(table.get(provider) or {})
        if model == agent_models.INHERIT:
            row.pop(slot, None)
        else:
            row[slot] = model
        if row:
            table[provider] = row
        else:
            table.pop(provider, None)
        if table:
            by_root[root] = table
        else:
            by_root.pop(root, None)
        self._settings["agent_models_by_root"] = by_root
        save_preferences(updates={"agent_models_by_root": by_root})
        if self._daemon:
            self._daemon.set_agent_model_override(root, by_root.get(root))
        logger.info("Agent model for %s/%s in %s set to %s", provider, slot,
                    root, model)
        self._resync_agent_packs()

    def _set_agent_effort(self, value) -> None:
        """Choose the reasoning effort of one agent slot, machine-wide or for
        one project — `_set_agent_model`'s shape over the two effort tables.

        An empty `root` writes `agent_efforts`; a root writes that project's
        override, where `agent_models.INHERIT` removes the entry. The level is
        judged by `agent_models.validate_effort` against the slot's **resolved
        model** (a level that model does not offer is one log line and **no
        write**, never trimmed to the nearest). Same threading as the model
        press: a stdin action on the AppKit thread, the daemon setter a plain
        assignment, the brief rewrite on `_resync_agent_packs`' worker thread.
        Not in `PREFERENCE_REQUESTS`.
        """
        if not isinstance(value, dict):
            logger.info("ignoring an agent effort press that is not a "
                        "provider/slot/effort triple")
            return
        provider = str(value.get("provider") or "").strip()
        slot = str(value.get("slot") or "").strip()
        effort = value.get("effort")
        effort = str(effort if effort is not None else "").strip()
        root = str(value.get("root") or "").strip()
        resolved = agent_models.resolve(self._settings, root)
        model = (resolved.get(provider) or {}).get(slot, "")
        if not agent_models.validate_effort(
                provider, slot, effort, override=bool(root), model=model):
            logger.info("refusing an agent effort Dark Army does not offer: "
                        "%s/%s = %r", provider, slot, effort)
            return
        if not root:
            current = {k: dict(v) for k, v in
                       (self._settings.get("agent_efforts") or {}).items()
                       if isinstance(v, dict)}
            row = dict(current.get(provider) or {})
            row[slot] = effort
            current[provider] = row
            self._settings["agent_efforts"] = current
            save_preferences(updates={"agent_efforts": current})
            if self._daemon:
                self._daemon.set_agent_efforts(current)
            logger.info("Agent effort for %s/%s set to %s", provider, slot,
                        effort or "Default")
            self._resync_agent_packs()
            return
        by_root = {k: v for k, v in
                   (self._settings.get("agent_efforts_by_root") or {}).items()}
        table = {k: dict(v) for k, v in (by_root.get(root) or {}).items()
                 if isinstance(v, dict)}
        row = dict(table.get(provider) or {})
        if effort == agent_models.INHERIT:
            row.pop(slot, None)
        else:
            row[slot] = effort
        if row:
            table[provider] = row
        else:
            table.pop(provider, None)
        if table:
            by_root[root] = table
        else:
            by_root.pop(root, None)
        self._settings["agent_efforts_by_root"] = by_root
        save_preferences(updates={"agent_efforts_by_root": by_root})
        if self._daemon:
            self._daemon.set_agent_effort_override(root, by_root.get(root))
        logger.info("Agent effort for %s/%s in %s set to %s", provider, slot,
                    root, effort)
        self._resync_agent_packs()

    def _set_board_close_terminal(self, enabled: bool) -> None:
        """Let a card arriving in Done dispose the terminal tab outright.

        Plain attribute write, checked by `_wrap_up_for_done` at the moment
        of the move, so switching it off refuses the *next* drag — a tab
        already disposed is gone, and nothing here pretends otherwise.

        **No republish**: the flag rides in no snapshot — the drag is
        offered either way. A refused close leaves the terminal alone with
        one log line and no orange note on the card.
        """
        self._settings["board_close_terminal"] = enabled
        save_preferences(updates={"board_close_terminal": enabled})
        if self._daemon:
            self._daemon.board_close_terminal_enabled = enabled

    def _set_dictation_shortcut(self, value) -> None:
        """Remember the hotkey MacWhisper is bound to, or decline it.

        Validates and declines rather than saving something unusable: a
        modifier-less key would fire while somebody is typing, and a key
        code outside 0…127 is not a virtual key. The follow-up context
        push corrects the row.
        """
        if not isinstance(value, dict):
            logger.warning("Rejected dictation_shortcut %r", value)
            return
        try:
            key_code = int(value["key_code"])
            modifiers = int(value["modifiers"])
            label = str(value.get("label") or "")
        except (KeyError, TypeError, ValueError):
            logger.warning("Rejected dictation_shortcut %r", value)
            return
        if not 0 <= key_code <= 127:
            logger.warning("Rejected dictation_shortcut key_code %r", key_code)
            return
        flags = modifiers & _DICTATION_MODIFIER_MASK
        if flags == 0 and key_code not in _DICTATION_MODIFIER_KEY_FLAGS:
            logger.warning("Rejected dictation_shortcut with no modifiers")
            return
        if len(label) > 8:
            logger.warning("Rejected dictation_shortcut label %r", label)
            return
        stored = {"key_code": key_code, "modifiers": flags, "label": label}
        self._settings["dictation_shortcut"] = stored
        save_preferences(updates={"dictation_shortcut": stored})

    def _warm_panel_for_talk(self, timer=None) -> None:
        """One-shot: spawn the hidden panel at launch so the talk key exists.

        AppKit main thread (a `rumps.Timer` callback). Never repeats."""
        if timer is not None:
            timer.stop()
        try:
            if (self._settings.get("talk_enabled") is True
                    and self._panel.available
                    and not self._panel.alive()):
                self._push_panel_context(respawn=True)
        except Exception:
            logger.exception("talk warm-up failed")

    def _warm_panel_for_dock(self, timer=None, show: bool = False) -> None:
        """One-shot at launch: start the hidden panel so Dark Army has its Dock
        icon (and badge) from the first moment, and a pinned icon lights up and
        toggles instead of a second one appearing on the first strip click.
        `show` is a launch from that Dock icon (`--show-panel`): open it.

        AppKit main thread (a `rumps.Timer` callback). Never repeats."""
        if timer is not None:
            timer.stop()
        try:
            if not self._panel.available:
                return
            if show:
                self._open_panel_on("")
            elif not self._panel.alive():
                self._push_panel_context(respawn=True)
        except Exception:
            logger.exception("dock warm-up failed")

    def _observe_dock_open(self) -> None:
        """Answer a Dock-launched panel's hand-off (`_DockOpenObserver`)."""
        try:
            from Foundation import NSDistributedNotificationCenter
            observer = _DockOpenObserver.alloc().initWithApp_(self)
            NSDistributedNotificationCenter.defaultCenter() \
                .addObserver_selector_name_object_(
                    observer, "dockOpen:", DOCK_OPEN_NOTIFICATION, None)
            self._dock_open_observer = observer   # the center holds it weakly
        except Exception:
            logger.warning("could not observe Dock opens", exc_info=True)

    def _set_talk_enabled(self, enabled) -> None:
        """Hold-to-talk on or off. A preference only: the panel registers (or
        drops) the global key from the follow-up context push, so the daemon
        is never involved."""
        self._settings["talk_enabled"] = bool(enabled)
        save_preferences(updates={"talk_enabled": bool(enabled)})

    def _set_talk_to_chief(self, enabled) -> None:
        """The talk key goes to the Chief Agent (on) or to Lead Agents (off).
        A preference only, like `_set_talk_enabled`: the panel reads it off
        the next context push."""
        self._settings["talk_to_chief"] = bool(enabled)
        save_preferences(updates={"talk_to_chief": bool(enabled)})

    def _set_talk_shortcut(self, value) -> None:
        """Remember the talk key, or decline it with one log line.

        Not a modifier key, at least one modifier, a label of at most twelve
        characters — `_set_dictation_shortcut`'s validation, stricter."""
        stored = _talk_shortcut_valid(value)
        if stored is None:
            logger.warning("Rejected talk_shortcut %r", value)
            return
        self._settings["talk_shortcut"] = stored
        save_preferences(updates={"talk_shortcut": stored})

    def _dictation_target(self):
        """The recorded shortcut as (key_code, modifiers), or None if unusable."""
        shortcut = self._settings.get("dictation_shortcut") or {}
        if not isinstance(shortcut, dict) or "key_code" not in shortcut:
            logger.info("Dictate ignored: no shortcut recorded")
            return None
        try:
            key_code = int(shortcut["key_code"])
            modifiers = int(shortcut.get("modifiers") or 0)
        except (TypeError, ValueError):
            logger.info("Dictate ignored: shortcut is unusable")
            return None
        if not ax_is_process_trusted():
            logger.info("Dictate ignored: Accessibility is not granted")
            return None
        return key_code, modifiers

    def _on_dictate(self) -> None:
        """Legacy tap: down then up. An older panel against this menu bar."""
        target = self._dictation_target()
        if target is None:
            return
        key_code, modifiers = target
        try:
            post_dictation_key(key_code, modifiers, True)
            post_dictation_key(key_code, modifiers, False)
        except Exception:
            logger.warning("Dictate failed to post the shortcut", exc_info=True)

    def _on_dictate_down(self) -> None:
        """Hold the recorded shortcut down until the matching up."""
        if getattr(self, "_dictation_hold", None):
            logger.info("Dictate down ignored: already holding")
            return
        target = self._dictation_target()
        if target is None:
            return
        key_code, modifiers = target
        try:
            post_dictation_key(key_code, modifiers, True)
        except Exception:
            logger.warning("Dictate failed to post the shortcut", exc_info=True)
            return
        logger.info(
            "Dictate down key=%s modifiers=%s flags=0x%x",
            key_code, modifiers, _dictation_event_flags(key_code, modifiers, True),
        )
        self._dictation_hold = {"key_code": key_code, "modifiers": modifiers}
        # rumps.Timer's first fire is now; interval is the repeat. One-shot.
        self._dictation_deadline = time.monotonic() + DICTATION_HOLD_MAX_SECONDS
        try:
            timer = threading.Timer(
                DICTATION_HOLD_MAX_SECONDS, self._on_dictation_hold_expired)
            timer.daemon = True
            timer.start()
            self._dictation_timer = timer
        except Exception:
            logger.warning("Dictate hold timer failed to start", exc_info=True)

    def _on_dictate_up(self) -> None:
        self._release_dictation_if_down("up")

    def _on_dictation_hold_expired(self) -> None:
        deadline = getattr(self, "_dictation_deadline", None)
        # 1s slack: a 120s timer a few ms early must still release. An
        # immediate fire (the rumps.Timer trap) is well inside this bound.
        if deadline is not None and time.monotonic() < deadline - 1:
            logger.info("Dictate hold timer ignored: fired before deadline")
            return
        self._release_dictation_if_down("timeout")

    def _release_dictation_if_down(self, reason: str) -> None:
        """Idempotent release of a held dictation key. No AppKit.

        Posts the snapshotted HID up first, while the hold is still set, so
        a failed post can be retried. Bookkeeping and the delay cancel happen
        only after the up lands. A second call with nothing held posts nothing.
        """
        hold = getattr(self, "_dictation_hold", None)
        if not hold:
            logger.info("Dictate release skipped (%s): nothing held", reason)
            return
        key_code = hold["key_code"]
        modifiers = hold["modifiers"]
        try:
            post_dictation_key(key_code, modifiers, False)
        except Exception:
            logger.warning("Dictate failed to release the shortcut (%s)",
                           reason, exc_info=True)
            return
        logger.info("Dictate up key=%s (%s)", key_code, reason)
        self._dictation_hold = None
        self._dictation_deadline = None
        timer = getattr(self, "_dictation_timer", None)
        self._dictation_timer = None
        if timer is not None:
            try:
                timer.cancel()
            except Exception:
                logger.debug("Dictate timer cancel failed", exc_info=True)

    def _on_open_accessibility_settings(self) -> None:
        """Open System Settings on the Accessibility pane."""
        subprocess.Popen([
            "open",
            "x-apple.systempreferences:com.apple.preference.security"
            "?Privacy_Accessibility",
        ], env=clean_env())

    def _set_banners(self, enabled: bool) -> None:
        """Turn the macOS banners on or off.

        Ours alone — it does not touch what macOS was told, because the two
        answer different questions: System Settings decides whether this app may
        interrupt at all, this switch decides whether it wants to. Switching it
        back on cannot un-refuse a system-level no, so we say so rather than
        letting the switch pretend it did something.
        """
        self._settings["notification_banners"] = enabled
        save_preferences(updates={"notification_banners": enabled})
        if enabled and self._notifier.authorized is False:
            rumps.alert(
                "Notifications are turned off for Dark Army",
                "macOS is blocking them. Turn them on in System Settings › "
                "Notifications › Dark Army.",
            )

    def _install_channel_quietly(self) -> None:
        """The launch-time half of the channel install: worker thread, no
        alert, no settings echo. A failure is a log line — the toggle in the
        panel is the surface that reports one loudly."""
        try:
            # Off the main thread, so the login shell may be asked first.
            agents_poll.ask_login_shell_for_claude()
            channel_install.install()
        except Exception:
            logger.exception("Launch-time channel install failed")

    def _set_channel(self, enabled: bool) -> None:
        """Install or remove Dark Army's channel, and say what it does *not* do.

        Every other toggle in Settings changes something you can see. This one
        cannot: `--channels` is a flag a session is *started* with, so the six
        sessions already open are unaffected no matter what this says. The alert
        hands over the command rather than claiming success, which is also why
        the command is copied to the clipboard — a line nobody can paste is a
        feature nobody uses.

        Off the AppKit thread, like every other install here. Both halves shell
        out to `claude mcp` — two subprocesses, each with a CLI timeout — and on
        the main thread that froze the status item and the panel for as long as
        they took, on a toggle whose whole job is to feel like a checkbox.
        """
        def worker():
            ok = True
            try:
                if enabled:
                    # force: the toggle is a deliberate press, and it is also
                    # the repair path for a registration removed behind the
                    # skip-marker's back — it must re-run the CLI even when
                    # the recorded install still looks current.
                    ok = channel_install.install(force=True)
                else:
                    channel_install.uninstall()
            except Exception as e:
                logger.exception("Channel %s failed to run",
                                 "install" if enabled else "uninstall")
                ok = False
            callAfter(self._channel_change_finished, enabled, ok)

        threading.Thread(target=worker, name="channel-install", daemon=True).start()

    def _channel_change_finished(self, enabled: bool, ok: bool) -> None:
        # A PyObjC selector: an escaping exception is swallowed by the bridge,
        # so the whole body is guarded. Same shape as _rebuild_finished.
        try:
            self._finish_channel_change(enabled, ok)
        except Exception:
            logger.exception("Could not finish the channel change")

    def _finish_channel_change(self, enabled: bool, ok: bool) -> None:
        if enabled and not ok:
            rumps.alert(
                "Could not install the channel",
                "The channel server could not be written to "
                f"{_tilde(channel_install.CHANNEL_SCRIPT.parent)}. "
                "The log has the path it tried.",
            )
            return
        self._settings["channel_enabled"] = enabled
        save_preferences(updates={"channel_enabled": enabled})
        if enabled:
            command = channel_install.launch_command()
            try:
                from AppKit import NSPasteboard, NSPasteboardTypeString
                pb = NSPasteboard.generalPasteboard()
                pb.clearContents()
                pb.setString_forType_(command, NSPasteboardTypeString)
            except Exception:
                logger.warning("Could not copy the channel command", exc_info=True)
            rumps.alert(
                "Channel installed — start a session with it",
                "Sessions already running cannot join: the channel is a launch "
                "flag. This command is on your clipboard:\n\n" + command,
            )

    def _on_notification_status(self, status: str) -> None:
        """`Notifier`'s explicit-status callback. Framework thread: hop the
        immutable answer to the main thread; nothing here touches AppKit."""
        callAfter(self._apply_notification_status, status)

    def _apply_notification_status(self, status: str) -> None:
        """Main thread. Adopt the read and ship it — `respawn=False`, because
        this also fires from the startup authorization callback and from a
        return to the panel, neither of which may open a window."""
        try:
            self._notification_status = (
                status if status in notifier.STATUSES else notifier.STATUS_UNKNOWN)
            self._push_panel_context(respawn=False)
        except Exception:
            logger.debug("Could not apply the notification status", exc_info=True)

    def _check_notification_buttons(self) -> None:
        """Whether macOS will draw buttons on this build's notifications: it
        leaves them out for an ad-hoc signature. Read once, on a worker, since
        `codesign` is a process and the strip must not wait for it."""
        def work():
            can = notifier.bundle_draws_buttons()
            callAfter(self._apply_notification_buttons, can)

        threading.Thread(target=work, name="signature-check", daemon=True).start()

    def _apply_notification_buttons(self, can: bool) -> None:
        self._notification_buttons = bool(can)
        if not can:
            self._push_panel_context(respawn=False)

    def _refresh_notification_status(self) -> None:
        """Ask for the current authorization status again. A deliberate
        return to the panel — a status-item press, a banner tap, the panel
        coming to the front after System Settings — is when a person who
        just allowed notifications expects the warning to go. Coalesced in
        the notifier; the answer arrives through `_on_notification_status`.
        Never a second authorization request."""
        setup_checks.look_again()
        n = getattr(self, "_notifier", None)
        if n is None:
            return
        try:
            n.refresh_status()
        except Exception:
            logger.debug("Could not refresh the notification status", exc_info=True)

    def _on_open_notification_settings(self) -> None:
        """Open System Settings on our own notification row.

        The `id=` query is what pins it to this app rather than the top of the
        list; without a bundle identity (a source checkout) there is nothing to
        pin it to, so it opens the section instead of pretending.
        """
        pane = "x-apple.systempreferences:com.apple.Notifications-Settings.extension"
        bundle_id = notifier.bundle_identity()
        url = f"{pane}?id={bundle_id}" if bundle_id else pane
        subprocess.Popen(["open", url], env=clean_env())


    def _on_install_hooks(self) -> None:
        """The panel's install button: write the scripts, then the settings
        that name them, and say which of the two it was."""
        refreshing = hooks.are_claude_hooks_installed()
        before = _hooks_current()
        try:
            _write_hook_scripts()
            written = hooks.install_hooks()
        except Exception:
            logger.warning("Could not install the hooks", exc_info=True)
            written = False
        current = bool(written) and _hooks_current()
        _record_hook_outcome(before, current, error=not current)
        self._settings["hooks_installed"] = current
        if not current:
            rumps.alert(title="Hooks not installed",
                        message=hooks.claude_settings_problem()
                        or "The log says what stopped it.")
            return
        if refreshing:
            rumps.alert(
                title="Hooks Updated",
                message="Hooks have been updated for Claude Code and Grok. "
                        "Restart those sessions for the changes to take effect.",
            )
        else:
            rumps.alert(
                title="Hooks Installed",
                message="Hooks have been added to ~/.claude/settings.json and "
                        f"{_tilde(hooks.GROK_HOOKS_PATH)}. "
                        "Restart your Claude Code and Grok sessions for the hooks to take effect.",
            )

    def _pack_profile_rows(self) -> list:
        """Rows for the panel's Install agent pack submenu. Never raises:
        a bad folder of the person's own leaves the three built-ins."""
        source = getattr(self, "_pack_root", None)
        if source is None:
            return []
        try:
            return pack_render.available_profiles(
                source, pack_install.user_profiles_dir())
        except Exception:
            logger.debug("could not list agent pack profiles", exc_info=True)
            return []

    def _install_agent_pack(self, value, respawn: bool = True) -> None:
        """Install the shared agent pack into one enrolled project.

        Cheap on this thread: mark the root in-flight, push so the row greys,
        hand the render and writes to a worker. The ledger is this process's
        file, so the verb rides the panel channel and is not on loopback.
        `respawn=False` is Lead Agents' request (`on_pack_request`): it
        may come from the phone, so it opens no window — no panel respawn and
        no alert, a failure is a log line.
        """
        if not isinstance(value, dict):
            logger.info("ignoring an agent pack install that is not a "
                        "root/profile pair")
            return
        root = str(value.get("root") or "").strip()
        profile = str(value.get("profile") or "").strip()
        if not root or not pack_render.valid_profile_id(profile):
            logger.info("ignoring an agent pack install with no project or "
                        "an unknown profile")
            return
        profile = pack_render.profile_id(pack_render.profile_ids(profile))
        if root in self._pack_installing:
            return
        self._pack_installing.add(root)
        self._push_panel_context(respawn)

        existing = pack_ledger.entry(root) or {}
        project = str(existing.get("project") or Path(root).name or "project")
        prefix = str(existing.get("prefix") or pack_render.default_prefix(project))
        app_name = str(existing.get("app") or "")
        gitnexus_repo = str(existing.get("gitnexus_repo") or "")
        # The per-role model table this project renders with, read from the
        # settings here on the AppKit thread and handed to the worker: the
        # renderer stays pure and the worker never reads `_settings`.
        models = agent_models.resolve(self._settings, root)
        efforts = agent_models.resolve_efforts(self._settings, root)

        def worker():
            try:
                ok, detail, owned = pack_install.install_pack(
                    root, profile, prefix, project,
                    app=app_name, gitnexus_repo=gitnexus_repo,
                    models=models, efforts=efforts)
            except Exception as exc:
                logger.exception("agent pack install failed to run")
                ok, detail, owned = False, str(exc), []
            callAfter(self._pack_install_finished, {
                "root": root,
                "profile": profile,
                "prefix": prefix,
                "project": project,
                "app": app_name,
                "gitnexus_repo": gitnexus_repo,
                "ok": ok,
                "detail": detail,
                "owned": owned,
                "respawn": respawn,
            })

        threading.Thread(target=worker, name="agent-pack-install",
                         daemon=True).start()

    def _pack_install_finished(self, payload) -> None:
        try:
            root = str((payload or {}).get("root") or "")
            self._pack_installing.discard(root)
            ok = bool(payload and payload.get("ok"))
            detail = str((payload or {}).get("detail") or "")
            respawn = (payload or {}).get("respawn", True) is not False
            if not ok:
                logger.info("agent pack install into %s: %s", root, detail)
                if respawn:
                    rumps.alert(
                        title="Could not install the agent pack",
                        message=detail or "the install did not finish",
                    )
            self._push_panel_context(respawn)
        except Exception:
            logger.exception("Could not finish the agent pack install")
            try:
                self._pack_installing.discard(
                    str((payload or {}).get("root") or ""))
            except Exception:
                pass

    def _stop_agent_pack_sync(self, value) -> None:
        root = str(value or "").strip()
        if not root:
            logger.info("ignoring stop pack sync with no project")
            return
        pack_ledger.forget(root)

    def _agent_models_for_root(self, root: str) -> dict:
        """`resync_all`'s `models_for`: the resolved per-role table for one
        project, read from the stored settings at the moment of the render."""
        return agent_models.resolve(self._settings, root)

    def _agent_efforts_for_root(self, root: str) -> dict:
        """`resync_all`'s `efforts_for`: the resolved per-role effort table for
        one project, read from the stored settings at the moment of the render."""
        return agent_models.resolve_efforts(self._settings, root)

    def _resync_agent_packs(self) -> None:
        def worker():
            try:
                pack_install.resync_all(
                    models_for=self._agent_models_for_root,
                    efforts_for=self._agent_efforts_for_root)
            except Exception:
                logger.exception("agent pack resync failed")
            callAfter(self._push_panel_context)

        threading.Thread(target=worker, name="agent-pack-sync-click",
                         daemon=True).start()


    def _status_anchor(self):
        """The status item's frame in screen coordinates, `(x, y, w, h)`.

        AppKit gives the button's window frame in screen coordinates already, so
        no conversion is needed — but the item genuinely may not be on screen (a
        crowded menu bar hides items rather than shrinking them), and then there
        is no honest anchor and the panel places itself.

        The whole rect rather than a corner: the panel hangs from the right edge,
        and it also needs to recognise a click *on the item* so it does not
        fight the toggle that same click produces.
        """
        try:
            window = self._status_button().window()
            if window is None:
                return None
            frame = window.frame()
            return (float(frame.origin.x), float(frame.origin.y),
                    float(frame.size.width), float(frame.size.height))
        except Exception:
            logger.debug("Could not read the status item frame", exc_info=True)
            return None

    def _install_click_handler(self) -> bool:
        """Give the left button the panel and the right button the menu.

        Called after rumps has built the status item. Returns whether it is done,
        so the one-shot timer waiting for the button knows to stop. Failure is
        not fatal — the menu is still reachable, it just stays on the left button
        too — so it logs and carries on rather than taking the app down for a UI
        nicety.
        """
        if getattr(self, "_click_handler", None) is not None:
            return True
        try:
            from AppKit import NSEventMaskLeftMouseDown, NSEventMaskRightMouseDown

            item = self._nsapp.nsstatusitem
            button = item.button()
            if button is None:
                return False
            self._click_handler = _StatusClickHandler.alloc().initWithApp_(self)
            # The menu has to come *off* the item: an item that owns a menu never
            # sends its action at all.
            item.setMenu_(None)
            button.setTarget_(self._click_handler)
            button.setAction_("statusItemClicked:")
            button.sendActionOn_(NSEventMaskLeftMouseDown | NSEventMaskRightMouseDown)
            self._add_strip_menu_action(button)
            logger.info("Status-item click handler installed")
            return True
        except Exception:
            logger.warning("Could not install the status-item click handler; "
                           "clicking the strip will do nothing unless the "
                           "emergency menu is up", exc_info=True)
            return True    # do not retry forever on a broken AppKit

    def _add_strip_menu_action(self, button) -> None:
        """The right click by name, for VoiceOver. Cosmetic: a failure costs
        the action, never the clicks."""
        try:
            from AppKit import NSAccessibilityCustomAction
            action = NSAccessibilityCustomAction.alloc() \
                .initWithName_target_selector_(
                    STRIP_MENU_ACTION, self._click_handler, "showWhatNeedsYou:")
            button.setAccessibilityCustomActions_([action])
        except Exception:
            logger.debug("No accessibility action on the strip", exc_info=True)

    # The verbs the panel may ask for. A value-taking handler gets the payload;
    # the rest ignore it. Kept as one table so the set of things the panel can do
    # to the app is readable in one place — this is a pipe from another process,
    # and anything not named here is ignored rather than guessed at.
    # --- Which Claude account new sessions use (docs/launch-accounts.md) ---
    #
    # Six `PANEL_ACTIONS`, stdin/stdout only — `preferences.json` is this
    # process's file, and no door, payload or LAN verb can name a folder, a
    # choice or a ceiling. The two settings validate in memory and save; Add,
    # Remove and Repair write into a folder, so they run on an
    # `account-setup` worker and hop back with `callAfter`. Sign in hops to
    # the daemon loop with `run_coroutine_threadsafe` and never waits.

    def _read_account_facts(self, accounts) -> tuple:
        """`({id: status}, {id: reading})` — blocking, limits worker only."""
        from . import account_setup
        statuses = {}
        for acc in accounts or []:
            if isinstance(acc, dict) and acc.get("id"):
                try:
                    statuses[str(acc["id"])] = account_setup.status(
                        acc.get("config_dir"))
                except Exception:
                    logger.debug("could not read an account folder",
                                 exc_info=True)
                    statuses[str(acc["id"])] = "unreadable"
        readings = {}
        if self._daemon is not None:
            getter = getattr(self._daemon, "launch_account_readings", None)
            if callable(getter):
                try:
                    readings = getter() or {}
                except Exception:
                    logger.debug("could not read account readings",
                                 exc_info=True)
        return statuses, readings

    def _account_ring_facts(self, readings, now=None) -> dict:
        """The second Claude account's ring, the words for every account
        with a reading, and the email each account signed in with —
        blocking, limits worker only (`docs/menubar-strip-contract.md`, *Two
        Claude accounts, two rings*).

        `{"ring": {id, label, email, usage, percent, resets_at} | None,
        "spoken": ((label, email, usage), …), "emails": {id: email}}`. The ring is the
        **first** registered account with a five-hour reading; a third is
        spoken only. Off, or with no account registered, everything is
        empty and no `.claude.json` is opened. Emails are read off each
        account's own `.claude.json` (`limits.account_email_for`, cached on
        the file's mtime) and go nowhere but this process's tooltip and the
        panel's stdin; never a log line."""
        empty = {"ring": None, "spoken": (), "emails": {}}
        daemon = self._daemon
        enabled = getattr(daemon, "launch_accounts_enabled", None)
        if enabled is None:
            enabled = self._settings.get("launch_accounts_enabled")
        accounts = getattr(daemon, "launch_accounts", None)
        if accounts is None:
            accounts = self._settings.get("launch_accounts")
        accounts = [a for a in (accounts or []) if isinstance(a, dict)]
        if not enabled or not accounts:
            return empty
        try:
            from dark_army_daemon import limits
            bars = limits.other_account_bars(
                accounts, readings if isinstance(readings, dict) else {},
                True, now)
            emails = {}
            main_email = limits.account_email_for(limits.CLAUDE_CONFIG_PATH)
            if main_email:
                emails[limits.MAIN_ACCOUNT_ID] = main_email
            for account in accounts:
                acc_id = str(account.get("id") or "")
                folder = str(account.get("config_dir") or "")
                if not acc_id or not folder:
                    continue
                email = limits.account_email_for(Path(folder) / ".claude.json")
                if email:
                    emails[acc_id] = email
            ring = None
            spoken = []
            for account in accounts:
                acc_id = str(account.get("id") or "")
                own = [b for b in bars if b.get("account") == acc_id]
                usage = menu_format.usage_text({"bars": own})
                if not usage:
                    continue
                label = str(account.get("label") or "")
                spoken.append((label, emails.get(acc_id, ""), usage))
                if ring is None:
                    ring = {"id": acc_id, "label": label,
                            "email": emails.get(acc_id, ""), "usage": usage,
                            "percent": menu_format.limit_percent({"bars": own}),
                            "resets_at": next(
                                (b.get("resets_at") for b in own
                                 if b.get("kind") == "session"), None)}
            return {"ring": ring, "spoken": tuple(spoken), "emails": emails}
        except Exception:
            # No `exc_info`: a traceback's locals could carry an email.
            logger.warning("could not read the other Claude accounts' rings")
            return empty

    def _refresh_helper_decision(self, tally: bool = False) -> dict:
        """Worker or helper-account thread, never AppKit: write the decision
        file the shunt wrappers read (`launch_accounts.save_helper_decision`),
        or remove it with the switch off or Helpers use on Main; and, with
        `tally`, read today's hand-offs per account off the shunt ledgers
        (only while the switch is on; otherwise `{}` and no directory read).
        Never raises."""
        try:
            from dark_army_daemon import launch_accounts, paths, work_record
            on = self._settings.get("launch_accounts_enabled") is True
            choice = self._settings.get("helper_account_choice") or "main"
            decider = getattr(self._daemon, "helper_account_decision", None)
            if on and choice != "main" and callable(decider):
                launch_accounts.save_helper_decision(decider())
            else:
                launch_accounts.clear_helper_decision()
            if not (tally and on):
                return {}
            now = time.localtime()
            midnight = time.mktime(now[:3] + (0, 0, 0, 0, 0, -1))
            return work_record.helper_tally_since(
                paths.SHUNT_LEDGER_DIR, midnight)
        except Exception:
            logger.warning("could not refresh the helper decision",
                           exc_info=True)
            return {}

    def _refresh_helper_decision_async(self) -> None:
        """AppKit thread: refresh the decision file on a short daemon thread,
        so the press never waits on a file."""
        threading.Thread(target=self._refresh_helper_decision,
                         name="helper-account", daemon=True).start()

    @staticmethod
    def _account_facts_key(statuses: dict, readings: dict,
                           helpers: Optional[dict] = None) -> tuple:
        """What a change of is worth a context push: each status, and each
        reading's whole percents and whether it has reported, and today's
        helper hand-off counts."""
        def pct(value):
            return int(value) if isinstance(value, (int, float)) else None
        return (tuple(sorted(statuses.items())),
                tuple(sorted(
                    (k, pct(v.get("five_hour_pct")), pct(v.get("seven_day_pct")),
                     bool(v.get("seen_at")))
                    for k, v in readings.items() if isinstance(v, dict))),
                tuple(sorted(
                    (str(k), int(v.get("handoffs") or 0),
                     int(v.get("fallbacks") or 0))
                    for k, v in (helpers or {}).items()
                    if isinstance(v, dict))))

    def _apply_account_facts(self, statuses: dict, readings: dict,
                             helpers: Optional[dict] = None) -> None:
        """Main thread: hand each account's folder status to the daemon (its
        readiness) and push the panel only when something it draws moved."""
        before = self._account_facts_key(self._account_statuses,
                                         self._account_readings,
                                         self._account_helpers)
        self._account_statuses = dict(statuses or {})
        self._account_readings = dict(readings or {})
        self._account_helpers = dict(helpers or {})
        self._feed_launch_accounts()
        if self._daemon:
            self._daemon.set_helper_tally(self._account_helpers)
        if self._account_facts_key(self._account_statuses,
                                   self._account_readings,
                                   self._account_helpers) != before:
            self._push_panel_context(respawn=False)

    def _feed_launch_accounts(self) -> None:
        """The stored accounts, each with the status last read, to the daemon."""
        if not self._daemon:
            return
        rows = [dict(acc, status=self._account_statuses.get(
                    str(acc.get("id") or ""), ""))
                for acc in self._settings.get("launch_accounts") or []
                if isinstance(acc, dict)]
        self._daemon.set_launch_accounts(rows)

    def _account_refuse(self, words: str) -> None:
        """One log line and the words on the next context push; no write."""
        logger.info("account setting refused: %s", words)
        self._account_error = str(words or "")
        self._account_note = ""

    def _set_launch_accounts_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        self._account_error = ""
        self._account_note = ""
        self._settings["launch_accounts_enabled"] = enabled
        save_preferences(updates={"launch_accounts_enabled": enabled})
        if self._daemon:
            self._daemon.set_launch_accounts_enabled(enabled)
        self._refresh_helper_decision_async()
        logger.info("More than one Claude account: %s",
                    "on" if enabled else "off")

    def _set_helper_account_choice(self, value) -> None:
        """"Helpers use": `main` or a present account's id (desk-only; never
        on a door). Anything else is refused with no write. The decision
        file is refreshed on a thread, never here."""
        from dark_army_daemon import launch_accounts
        choice = value if isinstance(value, str) else ""
        accounts = self._settings.get("launch_accounts") or []
        if not choice or launch_accounts.normalise_helper_choice(
                choice, accounts) != choice:
            self._account_refuse("that is not an account Dark Army knows")
            return
        self._account_error = ""
        self._account_note = ""
        self._settings["helper_account_choice"] = choice
        save_preferences(updates={"helper_account_choice": choice})
        if self._daemon:
            self._daemon.set_helper_account_choice(choice)
        self._refresh_helper_decision_async()
        logger.info("Helpers use: %s", choice)

    def _set_launch_account_choice(self, value) -> None:
        """"Sessions start on": `auto`, `main` or a present account's id. Any
        other value is refused with no write — never coerced to a choice
        the person did not make."""
        from dark_army_daemon import launch_accounts
        choice = value if isinstance(value, str) else ""
        accounts = self._settings.get("launch_accounts") or []
        if launch_accounts.normalise_choice(choice, accounts) != choice:
            self._account_refuse("that is not an account Dark Army knows")
            return
        self._account_error = ""
        self._account_note = ""
        self._settings["launch_account_choice"] = choice
        save_preferences(updates={"launch_account_choice": choice})
        if self._daemon:
            self._daemon.set_launch_account_choice(choice)
        logger.info("Sessions start on: %s", choice)

    def _set_account_thresholds(self, value) -> None:
        """The two limits: `{five_hour, seven_day}`, each from its closed list
        (a phone may send one). Anything else is refused with no write — never
        clamped to a near value the person did not pick."""
        from dark_army_daemon import launch_accounts
        raw = value if isinstance(value, dict) else {}

        def whole(item):
            # A phone sends ints, the panel's pick sends digit strings; a
            # bool, a float or any other string is not a limit.
            if isinstance(item, bool):
                return None
            if isinstance(item, int):
                return item
            if isinstance(item, str) and item.isdigit():
                return int(item)
            return None

        five = self._settings.get("launch_account_five_hour_percent", 90)
        seven = self._settings.get("launch_account_seven_day_percent", 97)
        if "five_hour" in raw:
            five = whole(raw["five_hour"])
        if "seven_day" in raw:
            seven = whole(raw["seven_day"])
        if (not ("five_hour" in raw or "seven_day" in raw)
                or launch_accounts.normalise_threshold(
                    five, launch_accounts.FIVE_HOUR_CHOICES, None) is None
                or launch_accounts.normalise_threshold(
                    seven, launch_accounts.SEVEN_DAY_CHOICES, None) is None):
            self._account_refuse("that is not a limit Dark Army offers")
            return
        self._account_error = ""
        self._account_note = ""
        self._settings["launch_account_five_hour_percent"] = five
        self._settings["launch_account_seven_day_percent"] = seven
        save_preferences(updates={"launch_account_five_hour_percent": five,
                                  "launch_account_seven_day_percent": seven})
        if self._daemon:
            self._daemon.set_account_thresholds(five, seven)
        logger.info("Switch accounts at: 5h %s%%, 7d %s%%", five, seven)

    def _set_account_handoff_enabled(self, on) -> None:
        """The hand-off switch. Off by default; a non-bool is refused."""
        if not isinstance(on, bool):
            self._account_refuse("that is not on or off")
            return
        self._account_error = ""
        self._account_note = ""
        self._settings["account_handoff_enabled"] = on
        save_preferences(updates={"account_handoff_enabled": on})
        if self._daemon:
            self._daemon.set_account_handoff_enabled(on)
        logger.info("Hand off running sessions: %s", "on" if on else "off")

    def _set_account_early_move_enabled(self, on) -> None:
        """Move the Chief Agent and Lead Agents before their account's limit:
        stored and fed to the daemon. AppKit thread."""
        if not isinstance(on, bool):
            self._account_refuse("That is not a switch setting")
            return
        self._account_error = ""
        self._settings["account_early_move_enabled"] = on
        save_preferences(updates={"account_early_move_enabled": on})
        if self._daemon:
            self._daemon.set_account_early_move_enabled(on)
        logger.info("Move the Chief Agent and Lead Agents early: %s",
                    "on" if on else "off")

    def _account_handoff_now(self) -> None:
        """"Hand off running sessions now". Crosses to the daemon's loop with
        `run_coroutine_threadsafe` and a done-callback that hops back with
        `callAfter`: nothing here waits on the daemon, so the AppKit thread
        never blocks."""
        if not self._daemon or not getattr(self, "_loop", None):
            self._account_refuse("Dark Army is not ready yet")
            return
        self._account_error = ""
        self._account_note = ""
        future = asyncio.run_coroutine_threadsafe(
            self._daemon.account_handoff_now(), self._loop)

        def done(fut):
            try:
                ok, words = fut.result()
            except Exception:
                logger.warning("hand off now failed", exc_info=True)
                ok, words = False, "Dark Army could not hand off"

            def note():
                if ok:
                    self._account_error = ""
                    self._account_note = str(words or "")
                else:
                    self._account_refuse(words)
                self._push_panel_context(respawn=False)
            callAfter(note)

        future.add_done_callback(done)

    def _start_account_worker(self, busy_id: str, work) -> None:
        """Mark `busy_id`, run `work()` on an `account-setup` thread and hand
        its result to `_account_setup_finished` on the main thread."""
        self._account_busy = set(self._account_busy) | {busy_id}

        def worker():
            try:
                result = work()
            except Exception as exc:
                logger.exception("account setup failed to run")
                result = {"ok": False, "words": str(exc)}
            result = dict(result or {})
            result["busy_id"] = busy_id
            callAfter(self._account_setup_finished, result)

        threading.Thread(target=worker, name="account-setup",
                         daemon=True).start()

    def _add_launch_account(self, value) -> None:
        """Add an account: `{label, folder?}`. Without `folder` a new one is
        made at `~/.claude-<slug>`; with one, that folder (which must exist)
        is used. Shape checked here; the folder work runs on the worker."""
        from dark_army_daemon import launch_accounts
        if not isinstance(value, dict):
            self._account_refuse("an account needs a name")
            return
        label = value.get("label")
        why = launch_accounts.label_refusal(label)
        if why:
            self._account_refuse(why)
            return
        label = label.strip()
        folder = value.get("folder")
        if folder is not None and (not isinstance(folder, str) or not folder):
            self._account_refuse("choose a folder for the account")
            return
        accounts = list(self._settings.get("launch_accounts") or [])
        if len(accounts) >= launch_accounts.MAX_ACCOUNTS:
            self._account_refuse(f"Dark Army keeps at most "
                                 f"{launch_accounts.MAX_ACCOUNTS} accounts")
            return
        if any(str(a.get("label") or "").lower() == label.lower()
               for a in accounts):
            self._account_refuse(f"there is already an account called {label}")
            return
        if "new" in self._account_busy:
            return
        self._account_error = ""
        self._account_note = ""
        import secrets
        acc_id = secrets.token_hex(4)
        home = Path.home()

        def work():
            from . import account_setup
            path = folder
            if path is None:
                path = str(launch_accounts.new_folder_for(label, home))
                ok, words = account_setup.create_folder(path)
                if not ok:
                    return {"op": "add", "ok": False, "words": words}
            else:
                why = account_setup.refusal(path)
                if why:
                    return {"op": "add", "ok": False, "words": why}
                if not os.path.isdir(path):
                    return {"op": "add", "ok": False,
                            "words": "that is not a folder"}
            entry = {"id": acc_id, "label": label, "config_dir": path,
                     "managed": True}
            cleaned = launch_accounts.normalise(accounts + [entry], home)
            if not any(a["id"] == acc_id for a in cleaned):
                return {"op": "add", "ok": False,
                        "words": "that folder is already an account"}
            entry = next(a for a in cleaned if a["id"] == acc_id)
            ok, words = account_setup.set_up(entry["config_dir"], entry)
            return {"op": "add", "ok": ok, "words": words, "entry": entry,
                    "status": account_setup.status(entry["config_dir"])}

        self._start_account_worker("new", work)

    def _remove_launch_account(self, value) -> None:
        """Remove an account: take Dark Army's pieces back out of its folder
        (after a copy), then forget it. The folder and its sign-in stay."""
        acc_id = value if isinstance(value, str) else ""
        entry = next((a for a in self._settings.get("launch_accounts") or []
                      if a.get("id") == acc_id), None)
        if entry is None:
            self._account_refuse("Dark Army does not know that account")
            return
        if acc_id in self._account_busy:
            return
        self._account_error = ""
        self._account_note = ""
        folder = str(entry.get("config_dir") or "")

        def work():
            from . import account_setup
            ok, words = account_setup.take_down(folder)
            return {"op": "remove", "ok": True, "id": acc_id,
                    "words": words if not ok else ""}

        self._start_account_worker(acc_id, work)

    def _repair_launch_account(self, value) -> None:
        """Set an account's folder up again (`account_setup.set_up`)."""
        acc_id = value if isinstance(value, str) else ""
        entry = next((a for a in self._settings.get("launch_accounts") or []
                      if a.get("id") == acc_id), None)
        if entry is None:
            self._account_refuse("Dark Army does not know that account")
            return
        if acc_id in self._account_busy:
            return
        self._account_error = ""
        self._account_note = ""
        folder = str(entry.get("config_dir") or "")

        def work():
            from . import account_setup
            ok, words = account_setup.set_up(folder, dict(entry))
            return {"op": "repair", "ok": ok, "id": acc_id, "words": words,
                    "status": account_setup.status(folder)}

        self._start_account_worker(acc_id, work)

    def _account_setup_finished(self, result) -> None:
        """Main thread, after an Add / Remove / Repair worker: save the list,
        feed the daemon, clear busy and push. A successful add then opens
        the sign-in terminal."""
        result = dict(result or {})
        self._account_busy = set(self._account_busy) - {
            str(result.get("busy_id") or "")}
        op = result.get("op")
        words = str(result.get("words") or "")
        login_id = ""
        try:
            accounts = [dict(a) for a in
                        self._settings.get("launch_accounts") or []]
            if op == "add" and result.get("ok") and isinstance(
                    result.get("entry"), dict):
                entry = result["entry"]
                accounts.append(entry)
                self._account_statuses = dict(
                    self._account_statuses,
                    **{entry["id"]: str(result.get("status") or "")})
                login_id = entry["id"]
                self._save_launch_accounts(accounts)
            elif op == "remove" and result.get("id"):
                gone = str(result["id"])
                accounts = [a for a in accounts if a.get("id") != gone]
                self._account_statuses = {
                    k: v for k, v in self._account_statuses.items() if k != gone}
                self._save_launch_accounts(accounts)
                if self._settings.get("launch_account_choice") == gone:
                    self._settings["launch_account_choice"] = "main"
                    save_preferences(updates={"launch_account_choice": "main"})
                    if self._daemon:
                        self._daemon.set_launch_account_choice("main")
                if self._settings.get("helper_account_choice") == gone:
                    self._settings["helper_account_choice"] = "main"
                    save_preferences(updates={"helper_account_choice": "main"})
                    if self._daemon:
                        self._daemon.set_helper_account_choice("main")
                    self._refresh_helper_decision_async()
            elif op == "repair" and result.get("id"):
                self._account_statuses = dict(
                    self._account_statuses,
                    **{str(result["id"]): str(result.get("status") or "")})
                self._feed_launch_accounts()
            # A refusal is an error; a set-up that worked with a note (a
            # status line of the person's own, a channel not registered yet)
            # is a note — drawn plainly, never as "Not done".
            if result.get("ok"):
                self._account_error = ""
                self._account_note = words
            else:
                self._account_error = words
                self._account_note = ""
        except Exception:
            logger.exception("Could not finish the account setup")
        self._push_panel_context()
        if login_id:
            self._open_account_login(login_id)

    def _save_launch_accounts(self, accounts: list) -> None:
        stored = [{"id": a.get("id"), "label": a.get("label"),
                   "config_dir": a.get("config_dir"),
                   "managed": bool(a.get("managed"))} for a in accounts]
        self._settings["launch_accounts"] = stored
        save_preferences(updates={"launch_accounts": stored})
        self._feed_launch_accounts()

    def _open_account_login(self, value) -> None:
        """Sign in: the daemon opens a Terminal window in an enrolled
        project (Dark Army's own checkout first); the account rides the argv
        lead. Crosses to the loop and never waits — the AppKit thread is
        never blocked on the daemon; the outcome is a log line."""
        acc_id = value if isinstance(value, str) else ""
        if not acc_id or not self._daemon or not self._loop:
            return
        future = asyncio.run_coroutine_threadsafe(
            self._daemon.open_account_login(acc_id), self._loop)

        def done(fut):
            try:
                ok, detail = fut.result()
            except Exception:
                logger.warning("sign-in terminal failed to open", exc_info=True)
                return
            if not ok:
                logger.info("sign-in terminal not opened: %s", detail)
                callAfter(self._account_login_refused, str(detail or ""))

        future.add_done_callback(done)

    def _account_login_refused(self, words: str) -> None:
        """Main thread: a Sign in the daemon refused, said on the row."""
        self._account_error = words
        self._account_note = ""
        self._push_panel_context()

    def _launch_account_rows(self) -> list:
        """The accounts for the panel's settings window: each stored entry
        with its folder status (and the words for it), whether it is ready
        and its last reading. Folder paths ride the panel's stdin alone."""
        from . import account_setup
        from dark_army_daemon import launch_accounts
        rows = []
        for acc in self._settings.get("launch_accounts") or []:
            if not isinstance(acc, dict):
                continue
            acc_id = str(acc.get("id") or "")
            state = self._account_statuses.get(acc_id, "")
            reading = self._account_readings.get(acc_id) or {}
            rows.append({
                "id": acc_id,
                "helper_line": launch_accounts.helper_line(
                    self._account_helpers.get(acc_id)),
                "label": str(acc.get("label") or ""),
                "config_dir": str(acc.get("config_dir") or ""),
                "status": state,
                "status_words": account_setup.STATUS_WORDS.get(state, ""),
                "seen": bool(reading.get("seen_at")),
                "ready": bool(state == "current" and reading.get("seen_at")),
                "five_hour_pct": reading.get("five_hour_pct"),
                "seven_day_pct": reading.get("seven_day_pct"),
            })
        return rows

    PANEL_ACTIONS = {
        "rebuild":                    lambda app, _v: app._on_rebuild(None),
        "restart":                    lambda app, _v: app._on_restart(None),
        "quit_app":                   lambda app, _v: app._on_quit(None),
        "kill_all":                   lambda app, _v: app._on_kill_switch(None),
        # An answer the strip's menu still held when it closed, and how it
        # ended: an id, words already on the screen, a session id.
        "held_press":                 lambda app, v: app._on_held_press(v),
        "held_press_ended":           lambda app, v: app._on_held_press_ended(v),
        "set_notification_sound":     lambda app, v: app._set_notification_sound(bool(v)),
        "set_notification_banners":   lambda app, v: app._set_banners(bool(v)),
        "pause_notifications":        lambda app, v: app._on_pause_notifications(v is True),
        "set_channel":                lambda app, v: app._set_channel(bool(v)),
        "set_auto_compact":           lambda app, v: app._set_auto_compact(bool(v)),
        "set_limit_resume":           lambda app, v: app._set_limit_resume(bool(v)),
        "set_chief_rebuilds":         lambda app, v: app._set_chief_rebuilds(bool(v)),
        "set_fast_track":             lambda app, v: app._set_fast_track(bool(v)),
        "set_factory_fixes":          lambda app, v: app._set_factory_fixes(bool(v)),
        "set_deploy_repairs":         lambda app, v: app._set_deploy_repairs(bool(v)),
        "set_maintenance":            lambda app, v: app._set_maintenance(bool(v)),
        "set_maintenance_chore":      lambda app, v: app._on_maintenance_request(v),
        "set_maintenance_docs":       lambda app, v: app._set_maintenance_chore("docs", bool(v)),
        "set_maintenance_sweep":      lambda app, v: app._set_maintenance_chore("sweep", bool(v)),
        "set_maintenance_crew":       lambda app, v: app._set_maintenance_chore("crew", bool(v)),
        "set_maintenance_full_tests": lambda app, v: app._set_maintenance_chore("full_tests", bool(v)),
        "set_maintenance_hour":       lambda app, v: app._set_maintenance_hour(v),
        "set_typed_reply":            lambda app, v: app._set_typed_reply(bool(v)),
        "set_board_dispatch":         lambda app, v: app._set_board_dispatch(bool(v)),
        "set_board_own_terminal":     lambda app, v: app._set_board_own_terminal(bool(v)),
        "set_board_launcher":         lambda app, v: app._set_board_launcher(str(v or "")),
        "set_board_autostart":        lambda app, v: app._set_board_autostart(bool(v)),
        "set_magpie_enabled":         lambda app, v: app._set_magpie_enabled(bool(v)),
        "set_board_epics":            lambda app, v: app._set_board_epics(bool(v)),
        "set_board_show_epics":       lambda app, v: app._set_board_show_epics(bool(v)),
        "regroup_epics":              lambda app, _v: app._request_epic_regroup(),
        "set_board_sort":             lambda app, v: app._set_board_sort(str(v)),
        "set_board_sort_turned":      lambda app, v: app._set_board_sort_turned(bool(v)),
        "set_board_parallel":         lambda app, v: app._set_board_parallel(int(v)),
        "set_board_load_ceiling":     lambda app, v: app._set_board_load_ceiling(int(v)),
        "set_default_tool":           lambda app, v: app._set_default_tool(str(v)),
        "set_helpers_local_model":    lambda app, v: app._set_helpers_local_model(str(v)),
        "set_mission_local_enabled":  lambda app, v: app._set_mission_local_enabled(v),
        "set_mission_local_model":    lambda app, v: app._set_mission_local_model(str(v)),
        "set_model_router":           lambda app, v: app._set_model_router(v),
        "set_model_router_models":    lambda app, v: app._set_model_router_models(v),
        "set_local_split_mode":       lambda app, v: app._set_local_split_mode(v),
        "set_local_split_model":      lambda app, v: app._set_local_split_model(v),
        "set_model_router_key":       lambda app, v: app._set_model_router_key(v),
        "set_deploy_ci_reruns":       lambda app, v: app._set_deploy_ci_reruns(int(v)),
        "set_suite_parallel":         lambda app, v: app._set_suite_parallel(int(v)),
        "set_board_parallel_root":    lambda app, v: app._set_board_parallel_root(v),
        "set_board_isolation_root":   lambda app, v: app._set_board_isolation_root(v),
        "set_alerts_quiet_root":      lambda app, v: app._set_alerts_quiet_root(v),
        "set_agent_issues_root":      lambda app, v: app._set_agent_issues_root(v),
        "set_deploy_remote_root":     lambda app, v: app._set_deploy_remote_root(v),
        "set_agent_model":            lambda app, v: app._set_agent_model(v),
        "set_agent_effort":           lambda app, v: app._set_agent_effort(v),
        "set_panel_scale":            lambda app, v: app._set_panel_scale(int(v)),
        "set_cyber_cursor":           lambda app, v: app._set_cyber_cursor(bool(v)),
        "set_classic_look":           lambda app, v: app._set_classic_look(bool(v)),
        "set_always_dark":            lambda app, v: app._set_always_dark(bool(v)),
        "set_comm_chat":              lambda app, v: app._set_comm_chat(bool(v)),
        "set_board_compact":          lambda app, v: app._set_board_compact(bool(v)),
        "set_board_close_terminal":   lambda app, v: app._set_board_close_terminal(bool(v)),
        "set_lan_access":             lambda app, v: app._set_lan_access(bool(v)),
        "set_remote_access":          lambda app, v: app._set_remote_access(bool(v)),
        "set_relay_ws":               lambda app, v: app._set_relay_ws(bool(v)),
        "set_phone_push":             lambda app, v: app._set_phone_push(bool(v)),
        "set_analytics_enabled":      lambda app, v: app._set_analytics_enabled(bool(v)),
        "set_analytics_review_enabled": lambda app, v: app._set_analytics_review_enabled(bool(v)),
        "set_repo_facts_enabled":     lambda app, v: app._set_repo_facts_enabled(bool(v)),
        "set_stuck_turn_enabled":     lambda app, v: app._set_stuck_turn_enabled(bool(v)),
        "set_tool_suggestions_enabled": lambda app, v: app._set_tool_suggestions_enabled(bool(v)),
        "set_stuck_nudge_enabled":    lambda app, v: app._set_stuck_nudge_enabled(bool(v)),
        "set_battery_buzz_percent":   lambda app, v: app._set_battery_buzz_percent(int(v)),
        "set_dictation_shortcut":     lambda app, v: app._set_dictation_shortcut(v),
        "set_talk_enabled":           lambda app, v: app._set_talk_enabled(bool(v)),
        "set_talk_to_chief":          lambda app, v: app._set_talk_to_chief(bool(v)),
        "set_talk_shortcut":          lambda app, v: app._set_talk_shortcut(v),
        "dictate":                    lambda app, _v: app._on_dictate(),
        "dictate_down":               lambda app, _v: app._on_dictate_down(),
        "dictate_up":                 lambda app, _v: app._on_dictate_up(),
        "open_accessibility_settings": lambda app, _v: app._on_open_accessibility_settings(),
        "install_hooks":              lambda app, _v: app._on_install_hooks(),
        "install_agent_pack":         lambda app, v: app._install_agent_pack(v),
        "stop_agent_pack_sync":       lambda app, v: app._stop_agent_pack_sync(v),
        "resync_agent_packs":         lambda app, _v: app._resync_agent_packs(),
        "open_notification_settings": lambda app, _v: app._on_open_notification_settings(),
        # The panel came to the front (after System Settings, say). A read,
        # not a request: it never raises the authorization dialog.
        "refresh_notification_status": lambda app, _v: app._refresh_notification_status(),
        "open_log":                   lambda app, _v: app._on_open_log(None),
        # Which Claude account new sessions use (docs/launch-accounts.md).
        "set_launch_accounts_enabled": lambda app, v: app._set_launch_accounts_enabled(bool(v)),
        "set_launch_account_choice":  lambda app, v: app._set_launch_account_choice(v),
        "set_helper_account_choice":  lambda app, v: app._set_helper_account_choice(v),
        "add_launch_account":         lambda app, v: app._add_launch_account(v),
        "remove_launch_account":      lambda app, v: app._remove_launch_account(v),
        "repair_launch_account":      lambda app, v: app._repair_launch_account(v),
        "open_account_login":         lambda app, v: app._open_account_login(v),
        "set_account_thresholds":     lambda app, v: app._set_account_thresholds(v),
        "set_account_handoff_enabled": lambda app, v: app._set_account_handoff_enabled(v),
        "set_account_early_move_enabled":
            lambda app, v: app._set_account_early_move_enabled(v),
        "account_handoff_now":        lambda app, _v: app._account_handoff_now(),
        # Settings ▸ Advanced ▸ the last-good copy, put back. Local-only by
        # construction: the panel's stdout pipe, on no ApiServer action list.
        "restore_preferences":        lambda app, v: app._restore_preferences(v),
    }

    def _on_panel_action(self, name: str, value=None) -> None:
        """A control in the panel asking the app to do something.

        Arrives on the panel's stdout reader thread, so everything here hops to
        the main thread: these all end in AppKit, and two of them end the
        process.

        One exception, handled before the table: `panel_visibility` is kept
        for an older panel binary and for the EOF clear, and it must not ride
        the generic path — that hops to the AppKit main thread and follows
        every action with `_push_panel_context`, which runs
        `dev_build.check_staleness`, a file-tree walk. The verb costs two
        scalar attribute writes on this reader thread and nothing else (the
        same cross-thread pattern as `notification_sound_enabled`: read at
        the moment of use).

        `dictate_down` / `dictate_up` stay in the table so they still hop via
        `callAfter` (a last-line down already queued on the main-thread FIFO
        must run before the matching up) but skip the context push: they
        change no settings, and EOF fires `dictate_up` after the panel is
        already dead — a push would `_send` → `_spawn` a hidden panel.
        """
        if name == "clip_words_done":
            # A voice clip's words: straight to the daemon's loop. Never the
            # table, whose path runs on the AppKit thread and pushes the
            # context, which can start a panel.
            daemon, loop = self._daemon, self._loop
            if daemon and loop:
                loop.call_soon_threadsafe(daemon.dictation.answered, value)
            return
        if name == "panel_visibility":
            if self._daemon:
                self._daemon.note_panel_visible(bool(value))
            loop = getattr(self, "_loop", None)
            if not value and self._daemon and loop:
                # A clip the panel held is lost with it.
                loop.call_soon_threadsafe(self._daemon.dictation.lost)
            # False is the pipe's last word: the panel is gone, and with it
            # any answer it still held.
            if not value and getattr(self, "_panel_held", None):
                callAfter(self._panel_held_lost)
            return
        if name == "panel_terminal":
            # Which session's Dark Army-owned terminal the panel is drawing right
            # now — `panel_visibility`'s path exactly, for its reason: two
            # scalar writes on this reader thread, no `callAfter`, no
            # context push. Read through `_panel_focused_sessions()`, trusted for
            # `FRONTMOST_TRUST_SECONDS`.
            if self._daemon:
                self._daemon.note_panel_terminal(
                    value if isinstance(value, str) else "")
            return
        if name == "context_refresh":
            # The panel was refused (403) and asks for the context again —
            # which carries the desk token (`docs/transport-contract.md`,
            # *The loopback door has two tokens*). Just the push, on the
            # AppKit thread; `_push_panel_context` itself changes nothing.
            callAfter(self._push_panel_context)
            return
        handler = self.PANEL_ACTIONS.get(name)
        if handler is None:
            logger.warning("Ignoring unknown panel action %r", name)
            return

        def run():
            try:
                handler(self, value)
            except Exception:
                logger.exception("Panel action %r failed", name)
                return
            # Settings verbs change what the panel is drawing; it redraws from
            # the push rather than assuming its own click succeeded. Hold
            # down/up change no settings, and EOF fires `dictate_up` after
            # the panel is already dead — a push would `_send` → `_spawn`.
            # The held-press pair changes none too, and arrives as a panel quits.
            # `refresh_notification_status` changes nothing either: the
            # answer arrives through `_apply_notification_status`, which
            # pushes with `respawn=False` — a second push here would race a
            # panel that quit between sending the line and its delivery.
            if name not in ("dictate_down", "dictate_up", "quit_app", "restart",
                            "kill_all", "refresh_notification_status",
                            "held_press", "held_press_ended",
                            "restore_preferences"):
                self._push_panel_context()

        callAfter(run)

    def _restore_preferences(self, value) -> None:
        """Put the last-good copy of the settings back, then restart. Main
        thread, the one writer of the settings file. `value` is
        `{"stamp": …}`, the copy's stamp the row was drawn from; the restore
        re-checks it at the moment it fires."""
        stamp = value.get("stamp") if isinstance(value, dict) else ""
        if self.__dict__.get("_restarting", False):
            outcome = settings_restore.Outcome(
                "refused_busy", 0, 0, "", "Dark Army is already restarting.")
        else:
            try:
                outcome = settings_restore.restore(stamp=str(stamp or ""))
            except RuntimeError:
                raise
            except Exception:
                logger.exception("Settings restore failed")
                outcome = settings_restore.Outcome(
                    "failed", 0, 0, "",
                    "Nothing was changed: the restore failed.")
        daemon = self.__dict__.get("_daemon")
        if daemon is not None:
            try:
                daemon.analytics().track("settings_restore_pressed", {
                    "outcome": outcome.outcome,
                    "keys_restored": outcome.keys_restored,
                    "consent_returned": outcome.consent_returned,
                })
            except Exception:
                logger.debug("Could not track the settings restore",
                             exc_info=True)
        if outcome.outcome == "restored":
            self._settings_restore_note = ""
            self._on_restart(None)
            return
        self._settings_restore_note = outcome.words
        if self.__dict__.get("_panel_probes") is not None:
            probes = dict(self._panel_probes)
            probes["settings_restore"] = settings_restore.facts()
            self._panel_probes = probes
        self._push_panel_context(respawn=False)

    def _desk_token(self) -> str:
        """The daemon's desk token for the context push, or `""` before the
        daemon exists. Never logged, never written anywhere but the pipe."""
        daemon = getattr(self, "_daemon", None)
        return daemon.desk_token() if daemon is not None else ""

    def _push_panel_context(self, respawn: bool = True) -> None:
        """Hand the panel the facts it cannot fetch from the API: build
        staleness, Grok's window (a different account than `/api/usage` reports
        on), and every preference — the panel owns the settings UI now, so this
        is the only way it knows what the switches are set to. Cheap and
        idempotent, so it rides along with every open and every change.

        Cheap because the expensive probes (`check_staleness`'s glob+stat
        walk, the accessibility and MacWhisper reads) are computed on the
        limits worker every 30s and cached in `_panel_probes`; this method
        only ships them. The inline fallback covers a gesture that lands
        before the first worker tick.

        ``respawn=False`` is the periodic caller's flag: `_send` spawns a dead
        panel, so a push riding a timer must skip when the panel is not
        running — otherwise a crashed panel is silently relaunched every 30s,
        which is a crash *loop* wearing a heartbeat. A user gesture keeps the
        default and may respawn."""
        if not self._panel.available:
            return
        if not respawn and not self._panel.alive():
            return
        probes = getattr(self, "_panel_probes", None)
        if probes is None:
            probes = self._compute_panel_probes()
            self._panel_probes = probes
        info = probes.get("build_info")
        rebuild = self._rebuild_facts()
        _by_root_efforts = agent_models.published_efforts_by_root(self._settings)
        grok = getattr(self, "_grok_limits", {}) or {}
        percent = grok.get("percent") if not grok.get("stale") else None
        resets = grok.get("resets_at")
        # The status item's frame, for the talk pill and bubble. An AppKit
        # window read, so only on the main thread; omitted elsewhere (the
        # panel keeps the last one it was given).
        extra = {}
        if NSThread.isMainThread():
            anchor = self._status_anchor()
            if anchor is not None:
                extra["status_anchor"] = [float(v) for v in anchor]
        blocked = self._api_blocked()
        self._panel.set_context(
            **extra,
            # Non-empty: the panel must not connect (another account's daemon
            # would answer its ungated reads).
            api_blocked=blocked,
            # The strip's Needs you count, for the Dock icon: a freshly
            # spawned panel shows it at once, before the next change.
            dock_badge=int(getattr(self, "_attention_count", 0) or 0),
            # The loopback door's desk token, memory only: this pipe is the one
            # road it takes out of the process — never a file, the
            # environment, an argv, a snapshot or a log line. A cross-thread
            # read of a `str` the daemon set once before the panel existed.
            desk_token=self._desk_token(),
            # Three-way, not two. `info is None` covers two different things:
            # a genuine release with no source anywhere (say so — the menu then
            # reads "Build: release (no source)"), and a checkout whose panel
            # binary is simply missing, where claiming "release" would be a
            # lie. `self._repo_root` is what tells them apart.
            build=(dev_build.artifact_label(info) if info is not None
                   else dev_build.artifact_label(None) if self._repo_root is None
                   else ""),
            build_stale=bool(info and info.get("stale")),
            can_rebuild=self._repo_root is not None,
            rebuild_label=dev_build.rebuild_title(self._repo_root),
            # The last rebuild's outcome and failure text, and when the
            # running one began: the window's button turns red on a failure
            # and names it in its help.
            rebuild_outcome=rebuild["last_outcome"],
            rebuild_error=rebuild["last_error"],
            rebuild_started_at=rebuild["started_at"],
            grok_percent=float(percent) if isinstance(percent, (int, float)) else None,
            grok_resets_at=float(resets) if isinstance(resets, (int, float)) else None,
            settings={
                **self._settings,
                "settings_restore": {
                    **(probes.get("settings_restore") or {"available": False}),
                    "note": str(self.__dict__.get(
                        "_settings_restore_note", "") or ""),
                },
                # Whether a client key file exists; never the key itself.
                "model_router_key_set": _router_key_present(),
                # Two in-flight jobs, not preferences: the panel greys and
                # relabels their rows on these, so a click that starts minutes
                # of work is not indistinguishable from a click that missed.
                # `_rebuilding` used to stay a local flag, and `Rebuild &
                # Deploy` therefore never became `Rebuilding…` — the button
                # stayed live and silent for the whole of `build.sh --install`.
                "rebuilding": self._rebuilding,
                # Whether the daemon last found Magpie on this Mac; null
                # before its first look (a dict read, no I/O).
                "magpie_installed": (
                    getattr(getattr(self, "_daemon", None),
                            "magpie_installed_hint", lambda: None)()),
                # Hold to talk: the switch, and the key read through the same
                # validation the setter uses, so a malformed stored value
                # reaches the panel as the default and never as garbage.
                "talk_enabled": self._settings.get("talk_enabled") is True,
                "talk_to_chief": self._settings.get("talk_to_chief") is not False,
                "talk_shortcut": _talk_shortcut_or_default(
                    self._settings.get("talk_shortcut")),
                # Which model each agent runs on, for the settings window:
                # the machine-wide table *resolved* (stored over shipped,
                # every slot present), the override map as stored, the
                # allowlist per provider and slot (`agent_models.allowed`,
                # so the panel offers only names Dark Army knows), and the
                # drawable slots — `main` plus every role the shipped pack
                # can write a brief for. A slot with no brief anywhere gets
                # no row: a control that changes no file is inert.
                "agent_models": agent_models.resolve_global(self._settings),
                "agent_models_by_root": (
                    self._settings.get("agent_models_by_root")
                    if isinstance(self._settings.get("agent_models_by_root"),
                                  dict) else {}),
                "agent_model_options": {
                    provider: {
                        slot: list(agent_models.allowed(provider, slot))
                        for slot in agent_models.SLOTS
                    }
                    for provider in agent_models.PROVIDERS
                },
                "agent_model_slots": agent_models.slots_for(
                    pack_render.shipped_roles(),
                    worker=pack_render.ships_shunt()),
                # And the effort beside each model: the machine-wide table
                # resolved, the override map as stored, the levels per slot
                # for that slot's *resolved* model (so a model press
                # re-narrows the menu on the next push), and the drawable
                # slots, the card preparer and (where the pack ships the skill) the worker.
                "agent_efforts": agent_models.resolve_efforts_global(
                    self._settings),
                "agent_efforts_by_root": _by_root_efforts["efforts"],
                "agent_effort_options": agent_models.effort_options(
                    self._settings),
                # Per project: the levels *that project's* models offer, keyed
                # like the override map. A root absent here falls back to the
                # machine-wide options on the panel.
                "agent_effort_options_by_root": _by_root_efforts["options"],
                "agent_effort_slots": agent_models.effort_slots_for(
                    pack_render.shipped_roles(),
                    worker=pack_render.ships_shunt()),
                "agent_pack": {
                    "available": getattr(self, "_pack_root", None) is not None,
                    "projects": [
                        {**row, "kinds": pack_render.profile_ids(row["profile"])}
                        for row in pack_ledger.published()],
                    "installing": sorted(getattr(self, "_pack_installing", ())),
                    "self_root": getattr(self, "_pack_self_root", "") or "",
                    "self_roots": list(
                        getattr(self, "_pack_self_roots", []) or []),
                    # The kinds to tick: the built-ins plus every
                    # profile folder, the person's own included. Cached in
                    # the renderer until a profile.json changes.
                    "profiles": self._pack_profile_rows(),
                },
                "accessibility_trusted": bool(
                    probes.get("accessibility_trusted")),
                "macwhisper_installed": bool(
                    probes.get("macwhisper_installed")),
                # What this launch did to hooks and the login item,
                # and what macOS says about banners. Both are
                # facts only this process has; the panel draws them on the
                # first-run checklist and under Troubleshooting.
                "launch": LAUNCH_REPORT.to_dict(),
                "setup_rows": [*self.__dict__.get("_setup_rows", ()),
                               setup_checks.port_row(blocked)],
                "notification_status": getattr(
                    self, "_notification_status", notifier.STATUS_UNKNOWN),
                # When a pause ends, 0 for no pause, and whether this build's
                # notifications can carry buttons (`_check_notification_buttons`).
                "notifications_paused_until": (
                    float(self._banners_paused_until)
                    if self._banners_paused() else 0.0),
                "notification_buttons": bool(
                    getattr(self, "_notification_buttons", True)),
                # The other Claude accounts, for Settings ▸ Board ▸ Accounts:
                # each with its folder (this pipe only — never a snapshot),
                # status, readiness and reading; Main's reading; which
                # presses are running; and the last refusal in words.
                "launch_accounts": self._launch_account_rows(),
                "launch_account_main": dict({
                    k: (getattr(self, "_account_readings", {}).get("main")
                        or {}).get(k)
                    for k in ("five_hour_pct", "seven_day_pct")},
                    helper_line=_helper_line_for_main(
                        getattr(self, "_account_helpers", None))),
                "account_busy": sorted(getattr(self, "_account_busy", ())),
                "account_error": getattr(self, "_account_error", ""),
                "account_note": getattr(self, "_account_note", ""),
            },
            # The email each Claude account signed in with, Main as "main"
            # (`_account_ring_facts`), for the Dashboard's hover. This pipe
            # only — never a snapshot, a door or a log line; empty with one
            # account or the switch off.
            account_emails=dict(getattr(self, "_account_emails", None) or {}),
        )

    # --- When the window cannot open ---------------------------------------
    #
    # The panel is the whole interface, so every verb this app has, Quit
    # included, would be behind a window that never appears. Either button then
    # opens these native rows instead: why, in two lines, and the way on. No
    # verb here is new and none needs the daemon. Main thread only.

    def _menu_reason(self) -> "str | None":
        """Why the window is no use right now, or None. `would_not_start` is
        never answered here: only a try can say so, and each click tries."""
        if getattr(self, "_restart_gave_up", False):
            return "gave_up"
        if not self._panel.available:
            return "not_built"
        # A daemon that never ran is a launch, not a death.
        if hasattr(self, "_daemon_thread") and not self._daemon_alive:
            return "no_daemon"
        return None

    def _install_emergency_menu_if_needed(self) -> None:
        """The rows for the reason there is, or none."""
        self._set_reason_rows(self._reason_now())

    def _reason_now(self) -> "str | None":
        """`_menu_reason`, except that a window that would not start keeps its
        rows, and an armed kill switch, until a try succeeds."""
        reason = self._menu_reason()
        if reason is None and self._would_not_start():
            return "would_not_start"
        return reason

    def _would_not_start(self) -> bool:
        return getattr(self, "_menu_row_reason", None) == "would_not_start"

    def _window_started(self) -> None:
        if self._would_not_start():
            self._set_reason_rows(self._menu_reason())

    def _set_reason_rows(self, reason: "str | None") -> None:
        """Idempotent, and never under an open menu: an armed kill switch or a
        greyed Restart keeps its words while the reason holds."""
        if (reason == getattr(self, "_menu_row_reason", None)
                or getattr(self, "_menu_open", False)):
            return
        if getattr(self, "_menu_row_reason", None) is not None:
            self.menu.clear()
        self._menu_row_reason = reason
        self._kill_armed = False
        if reason is None:
            return
        logger.warning("The status item shows its native rows: %s", reason)
        what, then = MENU_REASONS[reason]
        # No callback: macOS draws the two sentences as disabled rows, which
        # VoiceOver still reads. The kill switch is last, after a line, and is
        # the only row that arms before it fires (`_on_kill_switch`).
        self.menu = [
            rumps.MenuItem(what),
            rumps.MenuItem(then),
            None,
            rumps.MenuItem("Open the Log", callback=self._on_open_log, key="l"),
            rumps.MenuItem("Restart Dark Army", callback=self._on_restart, key="r"),
            rumps.MenuItem("Quit Dark Army", callback=self._on_quit, key="q"),
            None,
            rumps.MenuItem(KILL_SWITCH_TITLE, callback=self._on_kill_switch),
        ]

    def _rows_instead(self) -> bool:
        """Answer a click with the native rows, where there is a reason to."""
        # On the way down the rows stay as they are, "please hold" included.
        if not (getattr(self, "_restarting", False)
                and getattr(self, "_menu_row_reason", None)):
            self._set_reason_rows(self._reason_now())
        # A window that would not start is tried again at every click.
        if getattr(self, "_menu_row_reason", None) is None or (
                self._would_not_start() and not getattr(self, "_restarting", False)):
            return False
        self._show_reason_rows()
        return True

    def _show_reason_rows(self) -> None:
        """Pop the rows by hand, since the item does not own them."""
        self._menu_open = True
        try:
            item = self._nsapp.nsstatusitem
            # rumps keeps the NSMenu on its own Menu wrapper, not on the status
            # item, once the item has been detached from it.
            item.setMenu_(self.menu._menu)
            item.button().performClick_(None)
            item.setMenu_(None)
        except Exception:
            logger.warning("Could not show the menu", exc_info=True)
        finally:
            self._menu_open = False

    def _popup_menu(self) -> None:
        """The right click: the strip's menu, drawn by the panel, or the native
        rows where the window cannot open."""
        if self._rows_instead():
            return
        self._refresh_notification_status()
        self._push_panel_context()
        if self._panel.strip_menu(self._status_anchor()):
            self._window_started()
        else:
            self._on_open_panel(None)

    def _on_open_panel(self, _sender):
        """The left click: show or hide the window, hung under the status
        item, or the native rows where it cannot open."""
        if self._rows_instead():
            return
        self._refresh_notification_status()
        self._push_panel_context()
        if not self._panel.toggle(self._status_anchor()):
            self._set_reason_rows("would_not_start")
            self._show_reason_rows()
        else:
            self._window_started()

    def _open_panel_on(self, session_id: str, card: bool = False) -> None:
        """Open the panel with one agent selected, opened and unfolded.

        The tap on a banner, and — with `card` — a press that also asks the board
        to scroll that session's card into view. `show` rather than `toggle`: the caller named
        a session, and closing the panel is never the answer to that — a press
        landing while the panel happens to be open would otherwise hide it.

        An empty `session_id` is the reverse jump's honest miss (Dark Army could not
        place that terminal): the panel still opens, plainly, because the press
        must never look like nothing happened.

        No rows on failure, unlike `_on_open_panel`: this path is entered from
        a banner that is already sliding away. It logs.
        """
        if not self._panel.available:
            logger.info("Panel request for %s: the panel is not built",
                        session_id or "(no session)")
            return
        self._refresh_notification_status()
        self._push_panel_context()
        if not session_id:
            if not self._panel.show(self._status_anchor()):
                logger.warning("Could not open the panel")
            return
        # The card half is passed only when asked for, so the banner tap's call
        # — and its payload — are exactly what they were.
        opened = (self._panel.show(self._status_anchor(), focus=session_id,
                                   card=True) if card
                  else self._panel.show(self._status_anchor(), focus=session_id))
        if not opened:
            logger.warning("Could not open the panel on %s", session_id)

    # The preferences a *phone* may ask this app to change, and the whole set
    # of them. `PANEL_ACTIONS`' shape and for its reason: this is a request
    # arriving from another process, so anything not named here is ignored
    # rather than guessed at. Deliberately a second, smaller table than
    # `PANEL_ACTIONS` — the panel sits at the desk and may set anything; the
    # phone may set the two pipeline dials and nothing else. The daemon keeps
    # the matching list (`daemon.PHONE_PREFERENCES`) because it is the one
    # that answers the wire; this one is what `on_preference_request` below
    # actually writes through.
    PREFERENCE_REQUESTS = {
        "board_autostart":     lambda app, v: app._set_board_autostart(bool(v)),
        "board_parallel_root": lambda app, v: app._set_board_parallel_root(v),
        # The account dials (`docs/transport-contract.md`): the same setters
        # the panel's presses reach, validated again there.
        "launch_account_choice": lambda app, v: app._set_launch_account_choice(v),
        "account_thresholds":  lambda app, v: app._set_account_thresholds(v),
        "account_handoff_enabled": lambda app, v: app._set_account_handoff_enabled(v),
        # Scheduled maintenance's master switch and one chore's; the start
        # hour is deliberately absent — it stays at the desk.
        "maintenance":         lambda app, v: app._set_maintenance(bool(v)),
        "maintenance_chore":   lambda app, v: app._on_maintenance_request(v),
    }

    def on_preference_request(self, key, value) -> None:
        """A phone asked for one preference to change. Store it here.

        Arrives on the daemon's loop thread and ends in `preferences.json`
        plus AppKit-adjacent state, so it hops — `on_alerts`' pattern exactly,
        and nothing here does anything else. `run()` lands on the main thread,
        which is where `_set_board_autostart` / `_set_board_parallel_root`
        already live: the same thread the panel's own presses arrive on, so
        the settings file keeps one writer and `_settings` one mutator.

        `respawn=False` on the push is load-bearing: a press from the phone
        must never *open a window* on the Mac, and `_push_panel_context`'s
        default spawns the panel if it is not running.
        """
        handler = self.PREFERENCE_REQUESTS.get(str(key or ""))
        if handler is None:
            logger.info("ignoring a preference request for %r", key)
            return

        def run():
            try:
                handler(self, value)
            except Exception:
                logger.warning("preference request %r failed", key,
                               exc_info=True)
                return
            self._push_panel_context(respawn=False)

        callAfter(run)

    def on_pack_request(self, root, profile) -> None:
        """Lead Agents made a project and asked for its agent pack.

        Loop thread → main thread (`on_preference_request`'s hop), then the
        ordinary install verb, which re-checks the profile against the ones
        this Mac has and the root against the enrolment ledger.
        """
        value = {"root": str(root or ""), "profile": str(profile or "")}
        callAfter(self._install_agent_pack, value, False)

    def on_api_blocked_changed(self) -> None:
        """The loopback port was taken, or has come free: tell the panel at
        once. Loop thread: hop, and never respawn."""
        callAfter(self._push_panel_context, False)

    def _api_blocked(self) -> str:
        read = getattr(getattr(self, "_daemon", None), "api_blocked", None)
        value = read() if callable(read) else ""
        return value if isinstance(value, str) else ""

    def _start_setup_check(self) -> None:
        """`_check_setup` on a thread of its own, one at a time: it may wait on
        a login shell, and the limit bars must not."""
        if self.__dict__.get("_setup_checking"):
            return
        self._setup_checking = True

        def work():
            try:
                self._check_setup()
            except Exception:
                logger.warning("could not check the setup", exc_info=True)
            finally:
                self._setup_checking = False

        threading.Thread(target=work, name="setup-check", daemon=True).start()

    def _check_setup(self) -> None:
        """What this Mac still lacks (`setup_checks`), for the panel's rows,
        and the board server registered once Claude Code turns up.

        Never the AppKit thread's: it asks a login shell and `xcode-select`."""
        rows = setup_checks.rows()
        changed = rows != self.__dict__.get("_setup_rows")
        self._setup_rows = rows
        if changed:
            callAfter(self._push_panel_context, False)
        if not setup_checks.found(rows, setup_checks.CLAUDE_CODE):
            self._claude_was_missing = True
        elif self.__dict__.pop("_claude_was_missing", False):
            if (self._settings.get("channel_enabled")
                    and not channel_install._marker_path().exists()):
                threading.Thread(target=self._install_channel_quietly,
                                 name="channel-install-found",
                                 daemon=True).start()

    def on_desk_token_ready(self) -> None:
        """The daemon's desk token now exists. The panel's launch push
        usually ran before it, leaving the panel with no token, so every write
        until the next 30 s push or a 403 refresh was refused — Review & merge
        all lost three presses that way. Loop thread: hop, and never respawn
        (a background event must not open a panel)."""
        callAfter(self._push_panel_context, False)

    def _refresh_build_status(self):
        """Warn once in the log when the build is stale.

        The user-facing half of this is the panel's `⋯` glyph, which turns amber
        and carries the build string — `_push_panel_context` sends it. There is
        no menu row to update any more."""
        if self._repo_root is None:
            return
        try:
            panel_bin = self._panel.executable_path
            info = dev_build.check_staleness(self._repo_root, panel_bin)
            if info and info["stale"]:
                logger.warning(
                    "Build is STALE: source is newer than the built artifact (%s). "
                    "Use '%s' in the panel.",
                    panel_bin,
                    dev_build.rebuild_title(self._repo_root),
                )
        except Exception:
            logger.exception("Build-staleness check failed")

    @staticmethod
    def _seed_rebuild() -> dict:
        facts = rebuild_state.seed_facts(rebuild_state.read_stamp())
        return {"started_at": None,
                "last_outcome": facts["last_outcome"],
                "last_finished_at": facts["last_finished_at"],
                "last_error": ""}

    def _rebuild_record(self) -> dict:
        record = self.__dict__.get("_rebuild")
        if not isinstance(record, dict):
            record = self._seed_rebuild()
            self._rebuild = record
        return record

    def _rebuild_facts(self) -> dict:
        """The one dict the panel's context and the daemon's `rebuild` section
        both read, so neither client derives it. `available` is whether this
        run has a source checkout to build; no path rides in it."""
        record = self._rebuild_record()
        repo_root = self.__dict__.get("_repo_root")
        facts = {
            "available": repo_root is not None,
            "label": dev_build.rebuild_title(repo_root) if repo_root is not None
            else "",
            "rebuilding": bool(self.__dict__.get("_rebuilding", False)),
            "restarting": bool(self.__dict__.get("_restarting", False)),
            "started_at": record.get("started_at"),
            "last_outcome": record.get("last_outcome") or "",
            "last_finished_at": record.get("last_finished_at"),
            "last_error": record.get("last_error") or "",
        }
        # Only while the Chief Agent's own build or install runs, so the
        # daemon never takes it for the person's press.
        if self.__dict__.get("_standing_building"):
            facts["standing"] = True
        return facts

    def _tell_daemon_rebuild(self) -> None:
        """Publish `_rebuild_facts()` to the daemon, fire and forget: the loop
        thread runs `set_rebuild_state`, and nothing here waits on it (never
        block the AppKit thread on the daemon). Before the loop exists —
        startup, the daemon not yet running — it is a direct call."""
        daemon = self.__dict__.get("_daemon")
        if daemon is None:
            return
        loop = self.__dict__.get("_loop")
        try:
            # Inside the try: this runs in `_on_restart` and just before it,
            # and an exception here must never stop a Quit or a restart.
            facts = self._rebuild_facts()
            if loop is not None:
                loop.call_soon_threadsafe(daemon.set_rebuild_state, facts)
            else:
                daemon.set_rebuild_state(facts)
        except Exception:
            logger.warning("could not tell the daemon about the rebuild",
                           exc_info=True)

    def on_rebuild_request(self) -> None:
        """A phone or an agent's button asked for a rebuild. Arrives on the
        daemon's loop thread, so it hops to the main thread and does nothing
        else — `on_preference_request`'s shape. `_on_rebuild` is the one gate."""
        callAfter(self._on_rebuild, None)

    def _on_rebuild(self, _):
        """Rebuild the artifact this run mode uses, then reload so it takes effect.
        Runs the (slow) build off the main thread; UI updates hop back via
        callAfter. On success we reuse the normal restart path to relaunch.

        This is the one gate for all three entry points (the window's button,
        the phone's tile, an agent's button): a press while a rebuild runs, or
        while a restart is already under way, does nothing.

        Everything this path touches after the build must already be imported:
        in a frozen app `build.sh` does `rm -rf dist`, i.e. it deletes and
        recreates the very bundle we are executing from, so any *cold* import
        afterwards reads a replaced `python314.zip` and dies with a
        ZipImportError. That is why `shlex`/`subprocess`/`callAfter` and
        `rebuild_state` are module-level imports and not function-local ones."""
        if (self._repo_root is None or self._rebuilding
                or self.__dict__.get("_restarting", False)):
            return
        self._rebuilding = True   # debounce: the panel greys its own row on this
        self._rebuild = {**self._rebuild_record(), "started_at": time.time(),
                         "last_outcome": "", "last_error": ""}
        self._push_panel_context()
        self._tell_daemon_rebuild()

        def worker():
            try:
                result = dev_build.rebuild(self._repo_root)
                ok = result.returncode == 0
                msg = (result.stderr or result.stdout or "")[-400:]
            except Exception as e:  # timeout / launch failure
                logger.exception("Rebuild failed to run")
                ok, msg = False, str(e)
            callAfter(self._rebuild_finished, ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _rebuild_finished(self, ok, msg):
        # We run as a PyObjC selector (callAfter): an exception escaping here is
        # swallowed by the ObjC bridge, which would leave the panel stuck on
        # "Rebuilding…" forever with nothing in the log. Catch it ourselves.
        self._rebuilding = False
        try:
            if ok:
                logger.info("Rebuild succeeded; reloading.")
                # The stamp first: the restart that follows takes this
                # process, and the fresh daemon seeds its `rebuild` section
                # from it. Wrapped on its own so a failed write never stops
                # the restart — a rebuild that succeeded and did not restart
                # is the old silent no-op.
                try:
                    started = self._rebuild_record().get("started_at")
                    now = time.time()
                    rebuild_state.write_stamp(
                        started if started is not None else now, now, True)
                except Exception:
                    logger.warning("could not write the rebuild stamp",
                                   exc_info=True)
                self._refresh_build_status()
                # Told before `_on_restart`, which returns early when a
                # restart is already under way and would tell nobody.
                self._rebuild = {
                    **self._rebuild_record(), "started_at": None,
                    "last_outcome": "ok", "last_finished_at": time.time(),
                    "last_error": ""}
                self._tell_daemon_rebuild()
                # Reuse the tested relaunch path: in a bundle this reloads the
                # rebuilt .app; in dev it relaunches the menu bar, which respawns
                # the freshly built sim. (_on_restart exits this process.)
                self._on_restart(None)
                return
            logger.error("Rebuild failed:\n%s", msg)
            self._rebuild = {
                **self._rebuild_record(), "started_at": None,
                "last_outcome": "failed", "last_finished_at": time.time(),
                # Redacted before it is cut, here as in the daemon: a hand cut
                # could leave a fragment of the user name. The panel's own
                # context push reads this same, already-redacted text.
                "last_error": rebuild_state.redact_error(msg)}
        except Exception:
            logger.exception("Reload after a successful rebuild failed")
        self._push_panel_context()
        self._tell_daemon_rebuild()
        try:
            rumps.notification("Dark Army", "Rebuild failed",
                               "See the log for details.")
        except Exception:
            pass

    # -- the Chief Agent's Rebuild & restart (daemon_rebuild.py) ----------

    def on_standing_build(self) -> None:
        """Daemon loop thread: hop and nothing else."""
        callAfter(self._on_standing_build)

    def on_standing_restart(self, commit: str) -> None:
        callAfter(self._on_standing_restart, commit)

    def _standing_tell(self, method: str, *args) -> None:
        """Answer the daemon on its own loop; nothing waits on it."""
        daemon = self.__dict__.get("_daemon")
        loop = self.__dict__.get("_loop")
        if daemon is None:
            return
        try:
            fn = getattr(daemon, method)
            if loop is not None:
                loop.call_soon_threadsafe(fn, *args)
            else:
                fn(*args)
        except Exception:
            logger.warning("could not answer the daemon (%s)", method,
                           exc_info=True)

    def _standing_busy(self) -> bool:
        return (self._repo_root is None or self._rebuilding
                or bool(self.__dict__.get("_restarting", False)))

    def _on_standing_build(self) -> None:
        """Build beside the running app; install nothing. Main thread."""
        if self._standing_busy():
            self._standing_tell("standing_build_done", False, "busy")
            return
        self._rebuilding = True
        self._standing_building = True
        self._standing_started = time.time()
        self._rebuild = {**self._rebuild_record(),
                         "started_at": self._standing_started,
                         "last_outcome": "", "last_error": ""}
        self._push_panel_context()
        self._tell_daemon_rebuild()

        def worker():
            try:
                result = dev_build.build_held(self._repo_root)
                ok = result.returncode == 0
                msg = (result.stderr or result.stdout or "")[-400:]
            except Exception as e:  # timeout / launch failure
                ok, msg = False, str(e)
            callAfter(self._standing_build_finished, ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _standing_build_finished(self, ok, msg) -> None:
        self._rebuilding = False
        try:
            if ok:
                self._rebuild = {**self._rebuild_record(), "started_at": None}
            else:
                self._standing_failed(msg)
            self._push_panel_context()
            self._tell_daemon_rebuild()
        except Exception:
            logger.exception("Could not finish a held build")
        self._standing_building = False
        self._standing_tell("standing_build_done", bool(ok),
                            "" if ok else str(msg))

    def _standing_failed(self, msg) -> None:
        """Today's record and notification for a build that failed."""
        logger.error("Rebuild failed:\n%s", msg)
        self._rebuild = {
            **self._rebuild_record(), "started_at": None,
            "last_outcome": "failed", "last_finished_at": time.time(),
            "last_error": rebuild_state.redact_error(msg)}
        try:
            rumps.notification("Dark Army", "Rebuild failed",
                               "See the log for details.")
        except Exception:
            pass

    def _panel_is_front(self) -> bool:
        panel = self.__dict__.get("_panel")
        try:
            pid = panel.pid() if panel is not None else None
            if not pid:
                return False
            from AppKit import NSWorkspace
            front = NSWorkspace.sharedWorkspace().frontmostApplication()
            return front is not None and int(front.processIdentifier()) == pid
        except Exception:
            logger.debug("could not read the front app", exc_info=True)
            return False

    def _standing_person_is_typing(self) -> bool:
        """The last look before a restart. An unknown idle time while Dark
        Army is in front counts as typing. Main thread."""
        if self.__dict__.get("_dictation_hold"):
            return True
        if not self._panel_is_front():
            return False
        idle = buzz_ledger.mac_idle_seconds()
        return idle is None or idle < chief_rebuild.TYPING_IDLE_SECONDS

    def _on_standing_restart(self, commit: str) -> None:
        """Install the held build and restart, unless somebody is in the
        way. Main thread."""
        if self._standing_busy():
            self._standing_tell("standing_restart_answer", "busy")
            return
        settings = self.__dict__.get("_settings") or {}
        if not settings.get("chief_rebuilds", True):
            self._standing_tell("standing_restart_answer", "switched_off")
            return
        if self._standing_person_is_typing():
            self._standing_tell("standing_restart_answer", "typing")
            return
        self._rebuilding = True
        self._standing_building = True
        self._push_panel_context()
        self._tell_daemon_rebuild()

        def worker():
            try:
                result = dev_build.install_built(self._repo_root, commit)
                ok = result.returncode == 0
                msg = (result.stderr or result.stdout or "")[-400:]
            except Exception as e:
                ok, msg = False, str(e)
            callAfter(self._standing_install_finished, ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _standing_install_finished(self, ok, msg) -> None:
        # The bundle on disk has been replaced: everything here is already
        # imported (`_on_rebuild`'s reason).
        self._rebuilding = False
        try:
            if ok:
                logger.info("Installed the new build; restarting.")
                try:
                    now = time.time()
                    rebuild_state.write_stamp(
                        self.__dict__.get("_standing_started") or now, now,
                        True)
                except Exception:
                    logger.warning("could not write the rebuild stamp",
                                   exc_info=True)
                self._rebuild = {
                    **self._rebuild_record(), "started_at": None,
                    "last_outcome": "ok", "last_finished_at": time.time(),
                    "last_error": ""}
                self._tell_daemon_rebuild()
                self._standing_building = False
                self._standing_tell("standing_restart_answer", "restarting")
                self._on_restart(None)
                return
            self._standing_failed(msg)
        except Exception:
            logger.exception("Restart after an install failed")
        self._push_panel_context()
        self._tell_daemon_rebuild()
        self._standing_building = False
        self._standing_tell("standing_restart_answer", "install_failed")

    def _shutdown_daemon(self):
        """Shut the daemon down cleanly. Blocks until done (or
        `DAEMON_SHUTDOWN_TIMEOUT_SECONDS`).
        Shared by quit and restart. Hosted terminals stay up — the broker
        holds them — so a relaunch reconnects instead of SIGHUPing."""
        daemon, loop = self._daemon, self._loop
        if not (daemon and loop):
            return
        stopping = asyncio.run_coroutine_threadsafe(
            daemon._shutdown(keep_terminals=True), loop)
        stopping.result(timeout=DAEMON_SHUTDOWN_TIMEOUT_SECONDS)

    def _on_terminate_signal(self):
        """A SIGTERM is Quit. AppKit main thread (`signal_quit` gets here by
        `callAfter`); `_on_quit`'s `_restarting` claim makes this a no-op
        during a Quit, a Restart or the kill switch."""
        logger.info("Termination signal received; Dark Army is quitting cleanly")
        self._on_quit(None)

    def _on_quit(self, _):
        """Claim the teardown once; neither panel nor daemon waits run on AppKit."""
        if self._restarting:
            return
        self._restarting = True
        self._take_leaving_answers()
        threading.Thread(target=self._quit_now, name="quit", daemon=True).start()

    def _quit_now(self):
        """Stop the panel and daemon on a worker, then hand AppKit its quit."""
        try:
            self._release_dictation_if_down("quit")
            self._send_leaving_answers()
            # Before the daemon: the panel is holding an SSE connection to it,
            # and a reader watching its socket die logs a reconnect storm on the
            # way out for no reason.
            self._panel.quit()
            self._shutdown_daemon()
            callAfter(self._finish_quit)
        except Exception:
            logger.exception("Quit failed part-way; ending the process now")
            logging.shutdown()
            os._exit(1)

    def _finish_quit(self):
        """The sole AppKit part of Quit, called on its main run loop."""
        try:
            rumps.quit_application()
        except Exception:
            logger.exception("Error finishing quit, force-killing")
            logging.shutdown()
            os._exit(1)

    # --- The kill switch ---------------------------------------------------
    #
    # Quit is polite: it stops the daemon cleanly and deliberately leaves the
    # hosted terminals up so a relaunch can reconnect to them. This is the
    # other verb, for the moment when that is exactly the wrong answer — one
    # press and nothing of Dark Army's is left running on the machine.
    #
    # What may be signalled is `kill_switch`'s proof and nothing looser: a
    # process running Dark Army's own code, plus the tree below it (which is
    # how the agents inside Dark Army's own hosted terminals are reached —
    # they are started in their own session, so killing the broker alone
    # would orphan them). An assistant in a VS Code terminal is the editor's
    # child and the person's work; it loses Dark Army and carries on.

    def _kill_plan(self):
        """What one press would signal. Whole-machine process walk — worker
        thread only."""
        # `is_frozen()` first, and it is load-bearing. Outside a bundle
        # `bundle_path()` falls back to `NSBundle.mainBundle()`, which for a
        # plain interpreter answers the *Python framework's* own
        # `Python.app` — a real bundle, just not ours. Taken at face value
        # that makes every process running under that interpreter a target,
        # which on a development machine is most of them. Both functions read
        # this module's own `__file__`, so the gate is exact: a bundle root
        # here is only ever the bundle this code is executing from.
        bundle = dev_build.bundle_path() if dev_build.is_frozen() else None
        executables = []
        try:
            # In a checkout there is no bundle, and the panel binary sits
            # outside one. The app chose that path at startup, so it can name
            # it outright rather than guessing at it from an argv.
            exe = self._panel.executable_path
            if exe:
                executables.append(exe)
        except Exception:
            logger.debug("kill switch: no panel path to name", exc_info=True)
        from dark_army_daemon.paths import STATE_DIR

        return kill_switch.plan(
            kill_switch.snapshot(),
            bundle_root=str(bundle) if bundle else "",
            state_dir=str(STATE_DIR),
            executables=executables,
            own_pid=os.getpid())

    def _on_kill_switch(self, sender):
        """Armed, then confirmed, then done — the panel's rule for every
        destructive press.

        `sender` is the emergency menu item when the click came from the menu
        bar and None when the panel sent `kill_all`. The panel does its own
        arming, so its press fires; the menu item has no second surface to
        arm on, so the first click retitles the row and the second one goes.
        """
        if self._restarting:
            return
        if sender is not None and not getattr(self, "_kill_armed", False):
            self._kill_armed = True
            self._retitle_kill_row(KILL_SWITCH_ARMED_TITLE)
            # An armed row left armed for ever is a trap. Disarm it after a
            # few seconds, back on the main thread — this is AppKit.
            timer = threading.Timer(KILL_SWITCH_ARM_SECONDS,
                                    lambda: callAfter(self._disarm_kill_switch))
            timer.daemon = True
            timer.start()
            return
        self._kill_armed = False
        self._restarting = True
        self._drop_held_answers()
        logger.warning("Kill switch pressed; stopping everything Dark Army owns")
        threading.Thread(target=self._kill_now, name="kill-switch",
                         daemon=True).start()

    def _retitle_kill_row(self, title: str) -> None:
        """rumps keys a menu item by the title it was built with, so the row
        is found by that key and only its displayed title changes."""
        try:
            for key in list(self.menu.keys()):
                if key.startswith(KILL_SWITCH_TITLE):
                    self.menu[key].title = title
        except Exception:
            logger.debug("kill switch: could not retitle the row", exc_info=True)

    def _disarm_kill_switch(self) -> None:
        if not getattr(self, "_kill_armed", False):
            return
        self._kill_armed = False
        self._retitle_kill_row(KILL_SWITCH_TITLE)

    def _kill_now(self):
        """Signal everything on the plan, then end this process.

        Worker thread (see `_on_kill_switch`): the process walk is a
        whole-machine scan and the pause between SIGTERM and SIGKILL is real
        time. Nothing here is AppKit, and `os._exit` needs no run loop.

        The daemon is *not* shut down cleanly first. That is the difference
        between this and Quit: a clean stop is what you press when the app is
        answering, and this is what you press when it is not. The stores are
        SQLite in WAL mode and survive the process ending under them.
        """
        try:
            self._release_dictation_if_down("kill switch")
        except Exception:
            logger.debug("kill switch: dictation release failed", exc_info=True)
        # Before the plan: the dropped link would otherwise start a fresh
        # keeper inside the grace window, and it would outlive the press.
        host = None
        try:
            host = ptyhost.current()
            if host is not None:
                host.stand_down()
        except Exception:
            logger.debug("kill switch: the terminal host did not stand down",
                         exc_info=True)
        try:
            plan = self._kill_plan()
            if plan.overflowed:
                # The rules named more than a machine could plausibly be
                # running. Signal nothing: an over-wide sweep is the one
                # failure this button must never have.
                logger.error(
                    "Kill switch refused: the rules named more than %d "
                    "processes, so nothing was signalled",
                    kill_switch.MAX_VICTIMS)
                self._restarting = False
                # Unconditionally, not through `_disarm_kill_switch`: the
                # press already spent the arming, so that would find nothing
                # to do and leave the row reading "click again" for ever.
                callAfter(lambda: self._retitle_kill_row(KILL_SWITCH_TITLE))
                # The app lives on, so terminals have to open again.
                if host is not None:
                    host.stand_down(False)
                return
            if plan.victims:
                logger.warning(
                    "Kill switch: signalling %d process(es): %s",
                    len(plan.victims),
                    ", ".join("%d (%s)" % (proc.pid, plan.reasons.get(proc.pid, "?"))
                              for proc in plan.victims))
                _note_broker_kill(plan.victims)
                kill_switch.terminate(plan.victims)
            else:
                logger.warning("Kill switch: nothing else of Dark Army's was running")
        except Exception:
            logger.exception("Kill switch: the sweep failed; ending this "
                             "process anyway")
        logger.warning("Kill switch: Dark Army stopped")
        logging.shutdown()
        os._exit(0)

    def _on_open_log(self, _):
        """Open the app log in whatever handles .log files."""
        path = log_file_path()
        if not path.exists():
            rumps.alert("No log yet", str(path))
            return
        subprocess.Popen(["open", str(path)], env=clean_env())

    def _on_restart(self, _):
        """Mark the app as going down, then do the teardown off the main thread.

        The teardown blocks for as long as the daemon takes to stop (up to 8s),
        and it used to run right here — on the AppKit thread. For those seconds
        the status item was dead: the menu would not open, so clicking Restart
        looked like clicking nothing, and the only feedback was the app finally
        vanishing. The work moves to a worker thread, and the row that ends the
        process — the emergency menu's, when there is one — goes grey with a
        "please hold" title, so reopening it during the wait says what is
        happening."""
        if self._restarting:
            return
        self._restarting = True
        # Tell the daemon, so a press from the phone is refused in words
        # instead of accepted and dropped by the gate in `_on_rebuild`.
        self._tell_daemon_rebuild()
        logger.info("Restarting Dark Army...")
        for key in list(self.menu.keys()):
            if key.startswith("Restart"):
                item = self.menu[key]
                item.title = RESTART_PENDING_TITLE
                item.set_callback(None)   # greys the row out
        self._take_leaving_answers()
        threading.Thread(
            target=self._restart_now, name="restart", daemon=True
        ).start()

    def _restart_now(self):
        """Tear down cleanly, then relaunch the app as a brand-new process.

        We deliberately do NOT use os.execv: replacing the process image in place
        keeps the same PID, and macOS does not re-register the status item
        (NSStatusItem) for a re-exec'd process — the app comes back running but
        with no menu bar icon. Instead we spawn a fully-detached helper that waits
        for this process to fully exit, then launches a fresh one. The new process
        gets a new NSApplication + NSStatusItem, so the icon reliably reappears,
        and waiting for our death avoids racing on the daemon/sim TCP ports.

        Runs on a worker thread (see _on_restart), which is safe because nothing
        here is AppKit: the panel is killed over its pipe, the daemon is stopped
        on its own loop, and os._exit needs no run loop."""
        # Was this Dark Army's own idea? `_health_check` has already stamped the
        # ledger by now — on the main thread, and only after checking that the
        # stamp actually landed, because the count is the only bound on the
        # flapping. A person's press leaves the flag False, writes no stamp,
        # and is never counted against the cap or refused; the log says which
        # route this teardown took.
        if getattr(self, "_auto_restart_pending", False):
            logger.info("Relaunching after an automatic restart")
        try:
            self._send_leaving_answers()
        except Exception:
            logger.exception("Error sending held answers during restart")
        try:
            self._release_dictation_if_down("restart")
            # Same order as quit: the panel holds an SSE connection to the
            # daemon, and a reader watching its socket die logs a reconnect
            # storm on the way out for no reason.
            self._panel.quit()
        except Exception:
            logger.exception("Error stopping the panel during restart")
        try:
            self._shutdown_daemon()
        except Exception:
            logger.exception("Error during restart shutdown; relaunching anyway")
        # Detached relauncher: block until our PID is gone, then start a fresh app.
        relaunch = _relaunch_command()
        subprocess.Popen(
            ["/bin/sh", "-c",
             "while kill -0 {pid} 2>/dev/null; do sleep 0.2; done; exec {cmd}".format(
                 pid=os.getpid(), cmd=relaunch)],
            start_new_session=True,
        )
        logging.shutdown()
        os._exit(0)


def _app_bundle_path() -> Optional[str]:
    """The `.app` we are running out of, or None in a source checkout."""
    for parent in Path(os.path.realpath(__file__)).parents:
        if parent.suffix == ".app":
            return str(parent)
    return None


def _relaunch_command() -> str:
    """The shell command that starts the replacement app.

    `open -n -a <bundle>` rather than exec'ing our own interpreter, and the
    difference is not cosmetic. A bare exec inherits the lineage of whatever
    started the app — which, on the restart path, is a terminal inside a VS Code
    window. Processes spawned by *that* app went on to deadlock: every `code` the
    daemon ran hung forever in module init and was still hanging hours later,
    while the identical command from any other parent returned in a second. Going through LaunchServices gives the new
    process the same clean lineage a Finder launch does, and the hang disappears.

    In a source checkout there is no bundle to open, so the exec is kept — that
    build is already being launched from a terminal and has the same lineage
    either way.
    """
    bundle = _app_bundle_path()
    if bundle:
        return "/usr/bin/open -n -a {app}".format(app=shlex.quote(bundle))
    return "{py} -m dark_army_menubar".format(py=shlex.quote(sys.executable))


#: The one line format the log file has always had; its first ten characters
#: are what `logsetup` reads back to decide which day a file belongs to.
_LOG_FORMAT = "%(asctime)s [%(name)s] %(levelname)s: %(message)s"


def _log_level() -> int:
    """INFO unless asked otherwise: the per-frame `SSE push:` line and the
    panel's matching trace pair live at DEBUG now (they were 86% of a day's
    log). To get the pair back: quit Dark Army, run
    `launchctl setenv BOB_COMPANION_LOG_LEVEL DEBUG` and
    `launchctl setenv BOB_PANEL_TRACE 1`, then relaunch — the panel inherits
    this process's environment. Unset both and relaunch to quiet it again.
    Anything that is not a level name falls back to INFO rather than raising
    into startup."""
    level = getattr(logging, os.environ.get("BOB_COMPANION_LOG_LEVEL", "INFO").upper(),
                    logging.INFO)
    return level if isinstance(level, int) else logging.INFO


class _EarlyLog:
    """Holds what the first steps of `main()` log — `adopt_login_path` among
    them — until there is a file to write it to. A `MemoryHandler` on the
    root logger with no target."""

    def __init__(self, level: int):
        import logging.handlers
        self.root = logging.getLogger()
        self.handler = logging.handlers.MemoryHandler(
            capacity=100_000, flushLevel=logging.CRITICAL + 10, target=None)
        self.saved_level = self.root.level
        self.root.setLevel(level)
        self.root.addHandler(self.handler)

    def take(self) -> list:
        """Stop holding; hand back what was held, oldest first."""
        self.root.removeHandler(self.handler)
        self.root.setLevel(self.saved_level)
        records = list(self.handler.buffer)
        self.handler.buffer.clear()
        self.handler.close()
        return records


def _configure_logging(level: int, early: "_EarlyLog") -> None:
    """The console and today's file, then everything held since launch
    replayed into both. Handlers added outright rather than through
    `logging.basicConfig`, which does nothing when the root logger already
    has a handler — so a held record could never be flushed through it."""
    records = early.take()
    formatter = logging.Formatter(_LOG_FORMAT)
    root = logging.getLogger()
    root.setLevel(level)
    # Today's file, with the days before it gzipped alongside.
    for handler in (logging.StreamHandler(), logsetup.build_handler()):
        handler.setFormatter(formatter)
        root.addHandler(handler)
    for record in records:
        root.handle(record)


def _migrate_enrolment_keys() -> None:
    """Copy every enrolled project's old-name key to `.dark-army/key`.

    The body of the `enrolment-key-move` thread `main()` starts: a handful of
    stats and small writes per enrolled root, off the AppKit thread because a
    slow network volume must not delay the strip. It touches no AppKit, waits
    on no daemon and reports through the log alone; a failure is a log line.
    """
    try:
        from dark_army_daemon import enrollment
        for line in enrollment.migrate_key_folders():
            logger.info("enrolment key move: %s", line)
    except Exception:
        logger.warning("could not move the enrolment keys", exc_info=True)
    # Every enrolled project gets Dark Army's default setup script and merge
    # check where it has none (`project_scripts.py`); the same thread, the
    # same register: small writes per root, a failure is a log line.
    try:
        from dark_army_daemon import enrollment, project_scripts
        for line in project_scripts.ensure_all(
                enrollment.enrolled_roots(), skip=(enrollment.self_root(),)):
            logger.info("default scripts: %s", line)
        # Dark Army's own checkout gets the landing check instead: the whole
        # suite on the merge commit.
        for line in project_scripts.ensure_landing(enrollment.self_root()):
            logger.info("default scripts: %s", line)
    except Exception:
        logger.warning("could not write the default project scripts",
                       exc_info=True)


def main():
    """The entry point. A bundle's stderr goes nowhere, so an error that ends
    the launch is written to the log before it is raised on."""
    try:
        _launch()
    except Exception:
        logging.getLogger("dark-army.menubar").critical(
            "Dark Army stopped on an error", exc_info=True)
        raise


def _launch():
    from dark_army_daemon import paths, subprocess_env
    # A launchd start has the bare PATH; everything this app runs inherits
    # a login shell's instead (`subprocess_env.adopt_login_path`).
    subprocess_env.adopt_login_path()
    # What these first steps log is held (`_EarlyLog`) and written once the
    # log file is configured.
    level = _log_level()
    early = _EarlyLog(level)
    _configure_logging(level, early)
    from .version import get_version
    logger = logging.getLogger("dark-army.menubar")
    logger.info("Dark Army %s starting", get_version())
    logsetup.report_startup(logger)
    paths.ensure_state_dir()

    # Dark Army's own checkout enrols itself, and nothing else does — so upgrading to
    # the enrolment gate does not leave the machine silent with no obvious way
    # back in. One small file write and one stat on the AppKit thread, before
    # the status item exists; it waits on nothing (that is `_restart_now`'s
    # trap) and a failure is a log line, never a startup that does not finish.
    try:
        from dark_army_daemon import enrollment
        enrolled, enrol_detail = enrollment.enroll_self()
        logger.info("enrolment: %s", enrol_detail)
    except Exception:
        logger.warning("could not enrol Dark Army's own project", exc_info=True)
    # The folders an agent may search (`search_scope.py`), rewritten once per
    # launch after the self-enrolment and before the hooks install the script
    # that reads it. The same register: one atomic file write on the AppKit
    # thread before the status item exists, waiting on nothing.
    try:
        from dark_army_daemon import search_scope
        search_scope.refresh()
        logger.info("search scope: %d folders", len(search_scope.roots()))
    except Exception:
        logger.warning("could not write the search scope", exc_info=True)
    # Every enrolled project gains `.dark-army/key`, a copy of the key it
    # already holds under the old folder name; the ledger, the project's own
    # `.gitignore` and the old file are untouched. Joined by nothing.
    threading.Thread(
        target=_migrate_enrolment_keys, name="enrolment-key-move", daemon=True
    ).start()

    # Before the hooks and before the app: on a machine that has never run
    # Dark Army, the marker is written, launch at login is enabled and the
    # channel switch is opted in (`first_run.FIRST_RUN_PREFERENCES`: the board
    # server every session's board tools come from). What the login item
    # actually came to is recorded for the launch line, never re-run for it.
    first = first_run.apply_first_run()
    LAUNCH_REPORT.set(launch_report.LOGIN_ITEM, first.login_status,
                      first.login_detail)
    # Settings far smaller than their last-good copy (a wipe), found before
    # the app reads them. Never fatal: a failed check is a log line.
    try:
        shrink = preferences.check_shrink_at_launch()
    except Exception:
        logger.warning("Settings launch check failed", exc_info=True)
        shrink = None
    if shrink is not None and not shrink.already_warned:
        logger.warning(
            "preferences: launch found %s holding %d keys where its "
            "last-good copy holds %d (%s); restore by hand from %s",
            paths.PREFS_PATH, shrink.live_keys, shrink.prev_keys,
            shrink.reason, paths.PREFS_PREV_PATH)
    elif shrink is not None:
        logger.info("preferences: still %d keys short of the last-good copy "
                    "(already reported)", shrink.dropped)
    _install_hooks_at_launch()

    # Hide the Dock icon so only the menu-bar strip shows. The built .app sets
    # LSUIElement in its plist, but when launched via the Python interpreter
    # (dev / no-admin install) there is no plist, so macOS would otherwise show
    # the interpreter's rocket in the Dock. Set the accessory activation policy
    # at runtime — no admin, no bundle required.
    try:
        from AppKit import NSApplication
        NSApplication.sharedApplication().setActivationPolicy_(1)  # NSApplicationActivationPolicyAccessory
    except Exception as e:  # pragma: no cover - platform/AppKit quirks
        logger.warning("Could not set accessory activation policy: %s", e)

    app = BobCompanionApp()
    global _RUNNING_APP
    _RUNNING_APP = app
    app._start_daemon_thread()
    # Bring pressed projects' agent packs back into step off the AppKit
    # thread: a render plus tens of file compares must not delay the status
    # item. Bounded inside resync_all; a failure is a log line.
    def _resync_packs():
        try:
            pack_install.resync_all(
                models_for=app._agent_models_for_root,
                efforts_for=app._agent_efforts_for_root)
        except Exception:
            logger.exception("agent pack resync failed")

    threading.Thread(
        target=_resync_packs, name="agent-pack-sync", daemon=True
    ).start()

    # And every managed second-account folder, the same way and for the same
    # reason (`docs/launch-accounts.md`): kept prepared at launch, as the
    # main folder's hooks are, never on the AppKit thread.
    def _resync_accounts():
        try:
            from . import account_setup
            account_setup.resync(
                list(app._settings.get("launch_accounts") or []))
        except Exception:
            logger.exception("account folder resync failed")

    threading.Thread(
        target=_resync_accounts, name="account-resync", daemon=True
    ).start()
    # The status item does not exist until rumps has built it, which happens
    # inside run(), so the handler cannot be attached before then. A one-shot
    # timer is the first moment on the main loop when the button is real.
    def _attach(timer):
        if app._install_click_handler():
            timer.stop()

    rumps.Timer(_attach, 0.1).start()

    # Hold to talk needs a running panel to own the global key, and the panel
    # is otherwise spawned by a person's first gesture. Once, at launch, when
    # the switch is on: a panel that crashes later is respawned by the next
    # gesture as today, never by the 30 s push (the crash-loop rule in
    # `_push_panel_context`).
    rumps.Timer(app._warm_panel_for_talk, 1.0).start()

    # One Dock icon, whichever build: the panel is the Dock app, so it starts
    # with us (hidden) and a pinned icon lights up instead of a second tile
    # appearing later; a launch from that icon opens the window
    # (`DockLaunch` in the panel's Lifecycle.swift).
    show_from_dock = SHOW_PANEL_ARGUMENT in sys.argv
    app._observe_dock_open()
    rumps.Timer(lambda t: app._warm_panel_for_dock(t, show=show_from_dock),
                1.2).start()

    # The strip's clock is instance-owned so `_animate_icon` can re-arm it, and
    # rumps' run() starts only decorated timers.
    app._strip_timer.start()

    # Ask macOS for the right to interrupt. On the first run loop tick rather
    # than in __init__: the authorization callback is delivered on the run loop,
    # and there is not one until run() below. Asking is idempotent — macOS
    # remembers the answer per bundle id and never re-prompts — and it is a no-op
    # from a source checkout, which has no bundle identity to ask with.
    def _authorize(timer):
        timer.stop()
        if app._notifier.available:
            app._notifier.start()
        else:
            logger.info("No banners: %s", "not running from the .app bundle"
                        if not notifier.bundle_identity()
                        else "UserNotifications unavailable")

    rumps.Timer(_authorize, 0.2).start()

    # Say, once, that the last copy went down by itself. The marker is read
    # once and cleared, so an ordinary launch — and a restart somebody pressed
    # — says nothing at all.
    #
    # The interval is **not** a delay: rumps' `Timer.start` builds the NSTimer
    # with `fireDate = NSDate.date()`, so the first fire is the next run-loop
    # pass and 3.0 is only the repeat. `_authorize` above answers on the run
    # loop too, so waiting is something this has to do for itself — it re-arms
    # while `authorized` is still None rather than posting into an
    # authorization that has not been answered. **The notice is not taken out
    # of the ledger until there is going to be a post**: the read clears it, so
    # consuming it on a pass that drops the banner loses it silently.
    waited = [0]

    def _announce(timer):
        n = app._notifier
        if announce_should_wait(n.available, n.authorized, waited[0]):
            # Still asking. Come back in `interval` seconds, notice intact.
            waited[0] += 1
            return
        timer.stop()
        # Past here the notice is spent whatever happens: with no bundle to
        # post from, or a user who said no, a banner can never be drawn and is
        # not worth saying an hour later.
        try:
            notice = self_restart.take_pending_notice()
        except Exception:
            logger.warning("Could not read the restart notice", exc_info=True)
            return
        if notice == self_restart.NOTICE_RESTARTED:
            app._notifier.post_notice(self_restart.RESTARTED_IDENT,
                                      self_restart.RESTARTED_TITLE,
                                      self_restart.RESTARTED_BODY)

    rumps.Timer(_announce, 3.0).start()

    if shrink is not None and not shrink.already_warned:
        shrink_waited = [0]

        def _announce_shrink(timer):
            n = app._notifier
            if announce_should_wait(n.available, n.authorized,
                                    shrink_waited[0]):
                shrink_waited[0] += 1
                return
            timer.stop()
            try:
                app._post_settings_shrink_notice(shrink)
            except Exception:
                logger.warning("Could not post the settings notice",
                               exc_info=True)

        rumps.Timer(_announce_shrink, 3.0).start()

    try:
        signal_quit.install(lambda: callAfter(app._on_terminate_signal))
    except Exception:
        logger.warning("termination signal not routed to Quit", exc_info=True)

    app.run()


if __name__ == "__main__":
    main()
