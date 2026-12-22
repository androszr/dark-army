"""Put the last-good copy of the settings back (Settings ▸ Advanced).

Pure file logic, no AppKit: ``facts()`` is what the row draws from and
``restore()`` is the whole-file replace behind its second press. The copy is
``preferences.json.prev`` (the wipe guard, ``preferences.py``). The file it
replaces is kept beside it as ``preferences.json.before-restore-<stamp>``;
``.prev`` and every ``.corrupt-*`` copy are never touched, and the replace
never goes through ``save_preferences`` (it merges, and refuses on a damaged
file: the very file this exists to replace). Contract: ``docs/backups.md``,
*Putting the last-good copy back from Settings*.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import NamedTuple

from dark_army_daemon import paths
from dark_army_daemon.backups import CONSENT_PREFERENCE_KEYS
from dark_army_daemon.paths import PREFS_PATH, PREFS_PREV_PATH

from .preferences import _write_private_copy

logger = logging.getLogger("dark-army")

# What the armed row names when a consent switch comes back from the copy.
CONSENT_WORDS = {
    "lan_access": "phone access on this network",
    "remote_access": "phone access away from home",
    "relay_ws": "the relay's live link",
    "phone_push": "phone notifications",
    "channel_enabled": "the session channel",
    "typed_reply": "typed replies",
    "board_dispatch": "starting sessions from the board",
}

# The row's place in words: the one string the launch notice quotes. Equal to
# the panel's `restoreTitle` after the last "▸ " (a test reads the Swift).
ROW_WORDS = "Settings ▸ Advanced ▸ Restore settings from the last-good copy"

OUTCOMES = ("restored", "refused_busy", "refused_missing",
            "refused_unreadable", "refused_empty", "refused_same",
            "refused_changed", "failed")


class Read(NamedTuple):
    state: str          # missing | unreadable | damaged | ok
    data: dict | None
    raw: bytes | None
    stamp: str


class Outcome(NamedTuple):
    outcome: str
    keys_restored: int
    consent_returned: int
    aside: str          # file name only
    words: str


def _stamp(st) -> str:
    return f"{st.st_mtime_ns}-{st.st_size}"


def _read(path) -> Read:
    path = Path(path)
    try:
        st = path.stat()
        raw = path.read_bytes()
    except FileNotFoundError:
        return Read("missing", None, None, "")
    except OSError:
        return Read("unreadable", None, None, "")
    stamp = _stamp(st)
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:  # JSONDecodeError and UnicodeDecodeError
        return Read("damaged", None, raw, stamp)
    if not isinstance(data, dict):
        return Read("damaged", None, raw, stamp)
    return Read("ok", data, raw, stamp)


def merged(prev: dict, live: dict | None) -> tuple[dict, list[str]]:
    """The copy, except a consent key the live file still states keeps its
    live value. A key the live file lost comes back from the copy (a wiped
    file states no answer). Returns the dict and the keys that come back from
    the copy and differ from live, in ``CONSENT_PREFERENCE_KEYS`` order."""
    out = dict(prev)
    back = []
    for key in CONSENT_PREFERENCE_KEYS:
        if live is not None and key in live:
            out[key] = live[key]
        elif key in prev and (live is None or live.get(key) != prev[key]):
            back.append(key)
    return out, back


def facts(path=None, prev=None) -> dict:
    """What the row draws from. Never raises. The defaults are read at call
    time, so a test can point the module at a temp folder."""
    try:
        path = PREFS_PATH if path is None else path
        prev = PREFS_PREV_PATH if prev is None else prev
        p = _read(prev)
        if p.state == "missing":
            return {"available": False}
        live = _read(path)
        readable = p.state == "ok" and bool(p.data)
        _, back = merged(p.data or {}, live.data if live.state == "ok" else None)
        return {
            "available": True,
            "readable": readable,
            "same": p.state == "ok" and live.state == "ok" and p.raw == live.raw,
            "prev_keys": len(p.data) if p.data else 0,
            "current_keys": len(live.data) if live.state == "ok" else -1,
            "stamp": p.stamp,
            "consent_back": [CONSENT_WORDS[k] for k in back],
        }
    except Exception:
        logger.debug("settings_restore: could not read the facts", exc_info=True)
        return {"available": False}


def _refuse(outcome: str, words: str) -> Outcome:
    logger.warning("preferences: restore refused (%s)", outcome)
    return Outcome(outcome, 0, 0, "", words)


def restore(path=None, prev=None, *, stamp: str, now=None) -> Outcome:
    """Replace ``path`` with the last-good copy, keeping the old file aside.

    Re-checks everything at the moment it fires. Never replaces without the
    aside copy; a failure at any point leaves the current file as it was."""
    path = Path(PREFS_PATH if path is None else path)
    prev = Path(PREFS_PREV_PATH if prev is None else prev)
    if paths.running_under_pytest():
        resolved = path.resolve()
        for real in paths.real_state_dirs():
            if resolved == real or real in resolved.parents:
                raise RuntimeError(
                    "save_preferences refused a write into the real state "
                    "folder under pytest")
    p = _read(prev)
    if p.state == "missing":
        return _refuse("refused_missing", "There is no last-good copy to put back.")
    if p.state != "ok":
        return _refuse("refused_unreadable",
                       "The last-good copy cannot be read, so nothing was changed.")
    if not p.data:
        return _refuse("refused_empty",
                       "The last-good copy holds no settings, so nothing was changed.")
    if p.stamp != stamp:
        return _refuse("refused_changed",
                       "The last-good copy changed since the row was drawn. "
                       "Look again and press again.")
    live = _read(path)
    if live.state == "ok" and live.raw == p.raw:
        return _refuse("refused_same",
                       "The last-good copy already matches your settings.")
    aside = ""
    if live.state != "missing":
        if live.raw is None:
            return _refuse_failed("the current file could not be read")
        label = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
        dest = path.with_name(f"{path.name}.before-restore-{label}")
        n = 2
        while dest.exists():
            dest = path.with_name(f"{path.name}.before-restore-{label}-{n}")
            n += 1
        try:
            _write_private_copy(dest, live.raw)
        except OSError:
            logger.warning("preferences: could not keep %s aside", path.name,
                           exc_info=True)
            return _refuse_failed("the current file could not be kept aside")
        aside = dest.name
    data, back = merged(p.data, live.data if live.state == "ok" else None)
    try:
        paths.atomic_write_json(path, data, mode=0o600)
    except OSError:
        logger.warning("preferences: could not write the restored file",
                       exc_info=True)
        return Outcome("failed", 0, 0, aside,
                       "Nothing was changed: the restored file could not be written.")
    logger.info("preferences: restored %d keys from the last-good copy; the "
                "replaced file is %s", len(data), aside or "(none)")
    return Outcome("restored", len(data), len(back), aside,
                   f"Put back {len(data)} settings; restarting.")


def _refuse_failed(why: str) -> Outcome:
    logger.warning("preferences: restore failed (%s)", why)
    return Outcome("failed", 0, 0, "", f"Nothing was changed: {why}.")
