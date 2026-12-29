# host/dark_army_daemon/launch_accounts.py
"""Which Claude account a session Dark Army opens runs on.

A person with more than one Claude subscription keeps each extra one in its
own Claude Code config folder (`CLAUDE_CONFIG_DIR`), signed in once there —
Claude Code keeps one login per folder. **Main** is whatever `~/.claude` is
signed in to; every other account is a folder Dark Army was told about in
Settings. This module decides, and does nothing else: it imports nothing from
`dark_army_menubar`, spawns nothing and reads no credential. The long-form
contract is `docs/launch-accounts.md`.

Three choices, under "Sessions start on":

* **Main** — every launch on `~/.claude`.
* **A named account** — pinned: every launch there while it is ready,
  **whatever its reading** (the log says `pinned, near its limit`); a pinned
  account that is not ready falls back to Main, visibly.
* **Automatic** — Main, then the first ready account whose five-hour and
  seven-day windows are both under `SWAP_AT_PERCENT`, in the person's order.
  An unknown reading counts as room for an ordinary launch and as holding for
  autopilot (`goals.budget_hold`'s fail-closed rule).

An account is **ready** when its folder is set up (`account_setup.status`
reads `current`, decided on the menu bar's worker) **and** a session from that
folder has reported to Dark Army at least once (`seen_at` in the ledger) —
the credential-free sign that the person signed in.

The readings are live statusline payloads attributed to an account by the
folder their transcript sits under (`attribute`), remembered per account in
`account-readings.json` (`paths.ACCOUNT_READINGS_PATH`) so a restart still
knows an account is nearly full. There is no cached leg: Claude Code 2.1.337
no longer writes `limits-cache.json`, and another account's usage endpoint
would need its credential.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
import time
from pathlib import Path
from typing import Iterable, Mapping, Optional

from . import limits

logger = logging.getLogger("dark-army.launch_accounts")

MAIN_ID = "main"
MAIN_LABEL = "Main"
#: The attribution of a session under a folder nobody registered: it leaves
#: Main's bars and belongs to no account the choice can name.
OTHER_ID = "other"
OTHER_LABEL = "Other"
CHOICE_AUTO = "auto"
CHOICE_MAIN = MAIN_ID
#: Automatic moves on from an account at or above this share of a window.
#: Equal to `menu_format.USAGE_CRIT_PERCENT` (the strip's red), pinned by a
#: test rather than imported: this module never reaches into the menu bar.
SWAP_AT_PERCENT = 90.0
#: The seven-day window's own default ceiling (the five-hour one is
#: `SWAP_AT_PERCENT`). Both are the person's to change in Settings.
SEVEN_DAY_SWAP_AT_PERCENT = 97.0
FIVE_HOUR_CHOICES = (80, 85, 90, 95)
SEVEN_DAY_CHOICES = (90, 93, 95, 97, 99)
MAX_ACCOUNTS = 4
MAX_LABEL_CHARS = 24

#: An id is minted by the menu bar as `secrets.token_hex(4)` and never renamed.
_ID_RE = re.compile(r"^[0-9a-f]{4,32}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_RESERVED_LABELS = {MAIN_LABEL.lower(), OTHER_LABEL.lower(), "auto",
                    "automatic"}
_SLUG_RE = re.compile(r"[^a-z0-9]+")

#: The two windows a statusline payload reports, with the reset that goes
#: with each percentage. A percentage is never judged under another's clock.
_WINDOWS = (("five_hour_pct", "five_hour_resets_at"),
            ("seven_day_pct", "seven_day_resets_at"))
#: Each window's `limits` kind and its length in seconds.
_WINDOW_KINDS = {"five_hour_pct": ("session", 5 * 3600.0),
                 "seven_day_pct": ("weekly_all", 7 * 86400.0)}


def main_account() -> dict:
    """The synthetic entry for `~/.claude`: always ready, never stored."""
    return {"id": MAIN_ID, "label": MAIN_LABEL, "config_dir": "",
            "managed": False, "ready": True}


# ── labels and folders ──────────────────────────────────────────────────


def label_refusal(label) -> str:
    """`""` for a usable account name, else why not, in words."""
    if not isinstance(label, str):
        return "an account needs a name"
    text = label.strip()
    if not text:
        return "an account needs a name"
    if len(text) > MAX_LABEL_CHARS:
        return f"an account name is at most {MAX_LABEL_CHARS} characters"
    if _CONTROL_RE.search(text):
        return "an account name cannot hold control characters"
    if text.lower() in _RESERVED_LABELS:
        return f"\"{text}\" is a name Dark Army already uses"
    return ""


def slug(label) -> str:
    """`[a-z0-9-]`, at most `MAX_LABEL_CHARS`, never empty."""
    text = _SLUG_RE.sub("-", str(label or "").lower()).strip("-")
    text = text[:MAX_LABEL_CHARS].strip("-")
    return text or "account"


def new_folder_for(label, home) -> Path:
    """Where a new account's folder goes: `<home>/.claude-<slug>`."""
    return Path(home) / f".claude-{slug(label)}"


def _real(path: str) -> str:
    return os.path.realpath(os.path.expanduser(path))


def _inside(folder: str, path: str) -> bool:
    """Component-aware containment, `workspace._contains`' rule: `/a/acct`
    does not contain `/a/acct2`."""
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def folder_refusal(config_dir, home) -> str:
    """`""` for a folder an account may live in, else why not. Pure but for
    `realpath`: a link is followed before any check, so it cannot lead out of
    the chosen folder into one of the refused ones."""
    if not isinstance(config_dir, str) or not config_dir:
        return "choose a folder for the account"
    if _CONTROL_RE.search(config_dir):
        return "that folder name holds control characters"
    if not os.path.isabs(config_dir):
        return "that folder is not a full path"
    real = _real(config_dir)
    home_real = _real(str(home))
    if real == os.sep or _inside(real, home_real):
        return "that is your home folder, not a folder of its own"
    if _inside(_real(os.path.join(home_real, ".claude")), real):
        return "that is your main account's folder"
    # Dark Army's state folder, and its pre-rename name kept as a link.
    for state in (".dark-army", ".bob" + "-companion"):
        if _inside(_real(os.path.join(home_real, state)), real):
            return "that folder is Dark Army's own"
    return ""


def normalise(raw, home) -> list:
    """The stored account list, cleaned: `[{id, label, config_dir, managed}]`.

    Drops an entry that is not a dict, has a bad id or label, a relative
    folder or one holding control characters, the main folder, the home
    folder (or anything above it), anything under `~/.dark-army`, a duplicate
    folder (by realpath), a duplicate id or label; keeps the person's order;
    caps at `MAX_ACCOUNTS`. Unknown keys are tolerated and not carried. The
    folder is stored as its realpath, the very string the argv lead names."""
    out: list = []
    if not isinstance(raw, list):
        return out
    seen_dirs: set = set()
    seen_ids: set = set()
    seen_labels: set = set()
    for entry in raw:
        if len(out) >= MAX_ACCOUNTS:
            break
        if not isinstance(entry, Mapping):
            continue
        acc_id = entry.get("id")
        label = entry.get("label")
        config_dir = entry.get("config_dir")
        if not isinstance(acc_id, str) or not _ID_RE.match(acc_id):
            continue
        if label_refusal(label):
            continue
        if folder_refusal(config_dir, home):
            continue
        label = label.strip()
        real = _real(config_dir)
        if (real in seen_dirs or acc_id in seen_ids
                or label.lower() in seen_labels):
            continue
        seen_dirs.add(real)
        seen_ids.add(acc_id)
        seen_labels.add(label.lower())
        cleaned = {"id": acc_id, "label": label, "config_dir": real,
                   "managed": bool(entry.get("managed") is True)}
        # `remote_control` is carried only when it was stored as a bool: an
        # absent key means the default (`remote_control_for`: on), so a
        # list written before the key existed gets the default.
        if isinstance(entry.get("remote_control"), bool):
            cleaned["remote_control"] = entry["remote_control"]
        out.append(cleaned)
    return out


def normalise_choice(choice, accounts: Iterable[Mapping]) -> str:
    """`"auto"`, `"main"` or a present account's id. Anything that is not a
    choice reads `"auto"`; an id whose account has gone reads `"main"` — a
    pinned account that vanished must not quietly become Automatic."""
    if not isinstance(choice, str) or not choice:
        return CHOICE_AUTO
    if choice in (CHOICE_AUTO, CHOICE_MAIN):
        return choice
    ids = {str(a.get("id") or "") for a in accounts if isinstance(a, Mapping)}
    if choice in ids:
        return choice
    if _ID_RE.match(choice):
        return CHOICE_MAIN
    return CHOICE_AUTO


def normalise_helper_choice(choice, accounts: Iterable[Mapping]) -> str:
    """"Helpers use": `"main"` or a present account's id. Helpers have no
    Automatic, so `auto`, junk and an id whose account has gone all read
    `"main"`."""
    if not isinstance(choice, str) or not choice or choice == CHOICE_MAIN:
        return CHOICE_MAIN
    ids = {str(a.get("id") or "") for a in accounts if isinstance(a, Mapping)}
    return choice if choice in ids else CHOICE_MAIN


def label_for(account_id: str, accounts: Iterable[Mapping]) -> str:
    """The label to publish for an attribution: `""` for Main (absent means
    Main on every surface), the account's own label, or `OTHER_LABEL`."""
    if not account_id or account_id == MAIN_ID:
        return ""
    for acc in accounts:
        if isinstance(acc, Mapping) and acc.get("id") == account_id:
            return str(acc.get("label") or "")
    return OTHER_LABEL


# ── attribution ─────────────────────────────────────────────────────────


def attribute(transcript_path, accounts: Iterable[Mapping],
              main_dir: Optional[str] = None) -> str:
    """Which account a session belongs to, from the folder its transcript
    sits under (`<config_dir>/projects/…`).

    Empty — not yet known — is Main; under a registered folder is that
    account's id; under `~/.claude` is Main; anything else is `OTHER_ID`.
    Component-aware, so `/a/acct` never claims `/a/acct2`. The path is tried
    as written first (a launch Dark Army made names the realpath already) and
    then through `realpath`, for a folder reached by a link."""
    if not isinstance(transcript_path, str) or not transcript_path:
        return MAIN_ID
    accounts = [a for a in accounts if isinstance(a, Mapping)]
    main = main_dir or os.path.join(os.path.expanduser("~"), ".claude")
    candidates = [os.path.normpath(transcript_path)]
    real = _real(transcript_path)
    if real not in candidates:
        candidates.append(real)
    for path in candidates:
        for acc in accounts:
            folder = str(acc.get("config_dir") or "")
            if folder and _inside(os.path.normpath(folder), path):
                return str(acc.get("id") or "")
        for root in (os.path.normpath(main), _real(main)):
            if _inside(root, path):
                return MAIN_ID
    return OTHER_ID


# ── readings ────────────────────────────────────────────────────────────


def _num(value) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def reading(account_id: str, payloads, ledger: Optional[Mapping],
            now: float) -> Optional[dict]:
    """One account's reading: for each window the best figure among the live
    `payloads` (the statusline metrics already attributed to this account) and
    the ledger's remembered one, by `limits.pick_live`'s rule, live winning a
    tie; `None` with neither.

    A window whose reset has passed reads 0 — a new window starts empty — and
    so does one with no reset once it is older than the window is long.
    `source` says `ledger` when any figure came from the memory, else `live`."""
    live = limits.pick_live(list(payloads or []))
    entry = (ledger or {}).get(account_id) if isinstance(ledger, Mapping) else None
    remembered = entry.get("reading") if isinstance(entry, Mapping) else None
    windows = limits.pick_live([live, remembered])
    if not windows:
        return None
    source = "live"
    for pct_key, reset_key in _WINDOWS:
        if pct_key not in windows:
            continue
        kind, length = _WINDOW_KINDS[pct_key]
        got = limits.window_received(windows, kind)
        if (live.get(pct_key) != windows[pct_key]
                or live.get(reset_key) != windows.get(reset_key)
                or limits.window_received(live, kind) != got):
            source = "ledger"
        ends = _num(windows.get(reset_key))
        if ends is None and got is not None:
            ends = got + length
        if ends is not None and ends <= now:
            windows[pct_key] = 0.0
    windows["source"] = source
    return windows


def normalise_threshold(value, choices, default) -> int:
    """A threshold from a closed set: `value` when it is an int (never a bool
    or a string) in `choices`, else `default`."""
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return value if value in choices else default


def near_limit(reading_: Optional[Mapping], ceiling: Optional[float],
               now: float, *, seven_day_ceiling: Optional[float] = None
               ) -> Optional[bool]:
    """True when the five-hour **or** seven-day share is at or above
    `ceiling` with its reset still ahead (or unknown); `None` for no reading.

    With `seven_day_ceiling` given the five-hour window is judged at
    `ceiling` and the seven-day one at its own; without it one ceiling
    judges both, as it always did."""
    if not isinstance(reading_, Mapping):
        return None
    ceiling = SWAP_AT_PERCENT if ceiling is None else float(ceiling)
    limits_ = (ceiling, ceiling if seven_day_ceiling is None
               else float(seven_day_ceiling))
    known = False
    for (pct_key, reset_key), ceiling in zip(_WINDOWS, limits_):
        pct = _num(reading_.get(pct_key))
        if pct is None:
            continue
        known = True
        reset = _num(reading_.get(reset_key))
        if reset is not None and reset <= now:
            continue
        if pct >= ceiling:
            return True
    return False if known else None


def every_choice_near_limit(accounts: Iterable[Mapping], readings: Mapping, *,
                            choice: str, ceiling: Optional[float] = None,
                            seven_day_ceiling: Optional[float] = None,
                            now: Optional[float] = None) -> bool:
    """True when every account a launch could run on reads at or above its
    limit — the scouting lane's one hold (`docs/scouting.md`).

    `accounts` are the registered ones with `ready` set, empty while the
    switch is off (Main alone). A pinned account is judged alone (Main when
    it is not ready); Automatic walks Main and every ready account. An
    account with no reading never holds: no number is not a limit. Pure."""
    now = time.time() if now is None else now
    accounts = [a for a in accounts if isinstance(a, Mapping)]
    choice = normalise_choice(choice, accounts)
    if choice == CHOICE_MAIN:
        ids = [MAIN_ID]
    elif choice != CHOICE_AUTO:
        pinned = next((a for a in accounts if a.get("id") == choice), {})
        ids = [choice] if pinned.get("ready") else [MAIN_ID]
    else:
        ids = [MAIN_ID] + [str(a.get("id") or "") for a in accounts
                           if a.get("ready")]
    return all(near_limit(readings.get(i), ceiling, now,
                          seven_day_ceiling=seven_day_ceiling) is True
               for i in ids)


def reading_key(reading_: Optional[Mapping]) -> tuple:
    """What a remembered reading is compared on: whole percents and resets."""
    if not isinstance(reading_, Mapping):
        return ()
    out = []
    for pct_key, reset_key in _WINDOWS:
        pct = _num(reading_.get(pct_key))
        reset = _num(reading_.get(reset_key))
        out.append((int(pct) if pct is not None else None,
                    int(reset) if reset is not None else None))
    return tuple(out)


# ── the choice ──────────────────────────────────────────────────────────


def choose(accounts: Iterable[Mapping], readings: Mapping, *, enabled: bool,
           choice: str, ceiling: Optional[float] = None,
           unknown_holds: bool = False,
           now: Optional[float] = None,
           seven_day_ceiling: Optional[float] = None) -> tuple:
    """`(account, reason)` — the account the next launch runs on.

    `accounts` are the registered ones, each carrying `ready`; Main is
    implicit. `readings` is `{id: reading}`. Pure."""
    now = time.time() if now is None else now
    main = main_account()
    if not enabled:
        return main, "off"
    accounts = [a for a in accounts if isinstance(a, Mapping)]
    choice = normalise_choice(choice, accounts)
    if choice == CHOICE_MAIN:
        return main, "main chosen"
    if choice != CHOICE_AUTO:
        acc = next(a for a in accounts if a.get("id") == choice)
        if not acc.get("ready"):
            return main, f"{acc.get('label')} is not ready"
        if near_limit(readings.get(choice), ceiling, now,
                      seven_day_ceiling=seven_day_ceiling):
            return dict(acc), "pinned, near its limit"
        return dict(acc), "pinned"
    walk = [main] + [a for a in accounts if a.get("ready")]
    for acc in walk:
        near = near_limit(readings.get(acc.get("id")), ceiling, now,
                          seven_day_ceiling=seven_day_ceiling)
        if near is False or (near is None and not unknown_holds):
            if acc.get("id") == MAIN_ID:
                return main, "automatic"
            return dict(acc), ("automatic, no reading yet" if near is None
                               else "automatic, Main near its limit")
    return main, "every account is near its limit"


#: A full window whose reset is unknown counts as spent only while the
#: reading is this fresh, so a stale one never holds anything for ever.
UNKNOWN_FULL_SECONDS = 30 * 60.0


def _spent_ends(reading_: Optional[Mapping], now: float) -> list:
    """The end of each full window that still counts, `None` for one whose
    reset is unknown; empty when the reading is not at its limit."""
    if not isinstance(reading_, Mapping):
        return []
    ends: list = []
    for pct_key, reset_key in _WINDOWS:
        pct = _num(reading_.get(pct_key))
        if pct is None or pct < AT_LIMIT_PERCENT:
            continue
        reset = _num(reading_.get(reset_key))
        if reset is not None:
            if reset > now:
                ends.append(reset)
            continue
        got = limits.window_received(reading_, _WINDOW_KINDS[pct_key][0])
        if got is not None and now - got < UNKNOWN_FULL_SECONDS:
            ends.append(None)
    return ends


def choose_unspent(accounts: Iterable[Mapping], readings: Mapping, *,
                   enabled: bool, choice: str,
                   ceiling: Optional[float] = None,
                   seven_day_ceiling: Optional[float] = None,
                   spent: Optional[Mapping] = None,
                   now: Optional[float] = None) -> tuple:
    """`(account | None, reason, until | None)` — `choose` for a launch that
    must not land on an account with nothing left (a Review & merge).

    An account is *spent* when a window of its reading is at
    `AT_LIMIT_PERCENT` with its reset ahead (an unknown reset counts while
    the reading is under `UNKNOWN_FULL_SECONDS` old), or when `spent`
    (`{account_id: until}`, a remembered refusal) holds a time still ahead.
    No reading means room. A pinned account is waited for, never switched.
    With None, `until` is the earliest moment a candidate stops being spent,
    None when unknown. Pure."""
    now = time.time() if now is None else now
    spent = spent or {}
    main = main_account()

    def ends(acc) -> list:
        out = _spent_ends(readings.get(acc.get("id")), now)
        remembered = _num(spent.get(acc.get("id")))
        if remembered is not None and remembered > now:
            out.append(remembered)
        return out

    accounts = [a for a in accounts if isinstance(a, Mapping)]
    choice = normalise_choice(choice, accounts) if enabled else CHOICE_MAIN
    if choice == CHOICE_AUTO:
        first, reason = choose(
            accounts, readings, enabled=True, choice=choice, ceiling=ceiling,
            seven_day_ceiling=seven_day_ceiling, now=now)
        if not ends(first):
            return first, reason, None
        candidates = [main] + [dict(a) for a in accounts if a.get("ready")]
        open_ = [a for a in candidates if not ends(a)]
        if open_:
            best = min(open_, key=lambda a: usage_share(
                readings.get(a.get("id")), now) or 0.0)
            return best, "automatic, the one with room", None
    else:
        if choice == CHOICE_MAIN:
            acc, reason = main, ("main chosen" if enabled else "off")
        else:
            acc = dict(next(a for a in accounts if a.get("id") == choice))
            if not acc.get("ready"):
                acc, reason = main, f"{acc.get('label')} is not ready"
            elif near_limit(readings.get(choice), ceiling, now,
                            seven_day_ceiling=seven_day_ceiling):
                reason = "pinned, near its limit"
            else:
                reason = "pinned"
        if not ends(acc):
            return acc, reason, None
        candidates = [acc]
    # An account is free once the last of its causes has passed.
    free = [max(e) for e in (ends(a) for a in candidates)
            if e and None not in e]
    return None, "no account has room", min(free) if free else None


def choose_helper(accounts_ready: Iterable[Mapping], readings: Mapping, *,
                  enabled: bool, choice: str, ceiling: Optional[float] = None,
                  seven_day_ceiling: Optional[float] = None,
                  now: Optional[float] = None) -> tuple:
    """`(account, reason)` for the agents' shunt helper: Main (`off`,
    `main chosen`, `not_ready`, `near_limit`) or the chosen account
    (`ready`). Unlike `choose`, a pinned account near its limit is **not**
    used: a helper falls back rather than land on a full account. An unknown
    reading counts as room. Pure."""
    now = time.time() if now is None else now
    main = main_account()
    if not enabled:
        return main, "off"
    accounts = [a for a in accounts_ready if isinstance(a, Mapping)]
    choice = normalise_helper_choice(choice, accounts)
    if choice == CHOICE_MAIN:
        return main, "main chosen"
    acc = next(a for a in accounts if a.get("id") == choice)
    if not acc.get("ready"):
        return main, "not_ready"
    if near_limit(readings.get(choice), ceiling, now,
                  seven_day_ceiling=seven_day_ceiling):
        return main, "near_limit"
    return dict(acc), "ready"


CALLER_SCHEMA = 1


def caller_accounts(accounts_ready: Iterable[Mapping], readings: Mapping, *,
                    enabled: bool, choice: str, ceiling: Optional[float] = None,
                    seven_day_ceiling: Optional[float] = None,
                    main_dir: str = "", now: Optional[float] = None) -> list:
    """The ordered candidates another app on this Mac may run `claude` on
    (`GET /api/claude-accounts`): `[{"id", "config_dir", "room"}]`, empty with
    the switch off. First the account `choose` picks for a launch now, then
    the other ready accounts (Main included) in Automatic's walk order, those
    with room ahead of full ones. `room` is False at or over a limit; no
    reading, or a passed reset, reads room. Folders and a bool only. Pure;
    reads no credential."""
    if not enabled:
        return []
    now = time.time() if now is None else now
    accounts = [a for a in accounts_ready if isinstance(a, Mapping)]
    first, _reason = choose(accounts, readings, enabled=True, choice=choice,
                            ceiling=ceiling, seven_day_ceiling=seven_day_ceiling,
                            unknown_holds=False, now=now)

    def room(acc: Mapping) -> bool:
        return near_limit(readings.get(acc.get("id")), ceiling, now,
                          seven_day_ceiling=seven_day_ceiling) is not True

    walk = [main_account()] + [a for a in accounts if a.get("ready")]
    rest = [a for a in walk if a.get("id") != first.get("id")]
    rest.sort(key=lambda a: not room(a))
    return [{"id": str(a["id"]),
             "config_dir": (main_dir if a["id"] == MAIN_ID
                            else str(a.get("config_dir") or "")),
             "room": room(a)}
            for a in [first] + rest]


def helper_decision(account: Mapping, reason: str, choice: str,
                    now: Optional[float] = None) -> dict:
    """What the helper wrappers read from `helper-account.json`: ids and an
    enum, never a folder, label or email."""
    now = time.time() if now is None else now
    return {"version": 1, "choice": str(choice or CHOICE_MAIN),
            "account": str(account.get("id") or MAIN_ID) if isinstance(
                account, Mapping) else MAIN_ID,
            "reason": str(reason), "decided_at": float(now)}


def save_helper_decision(decision: Mapping, path=None) -> bool:
    """Atomic, 0600, never raises. True when the file was written."""
    try:
        if path is None:
            from . import paths
            path = paths.HELPER_ACCOUNT_PATH
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        # One temp name per thread: the limits worker and a Settings press
        # can both write at once, and a shared name lets one truncate or
        # move the other's half-written file.
        tmp = path.with_name(
            f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(dict(decision), fh, sort_keys=True)
        os.chmod(str(tmp), 0o600)
        os.replace(str(tmp), str(path))
        return True
    except (OSError, TypeError, ValueError):
        logger.debug("could not write the helper decision", exc_info=True)
        return False


def clear_helper_decision(path=None) -> None:
    """Remove the decision file; a missing one is fine. Never raises."""
    try:
        if path is None:
            from . import paths
            path = paths.HELPER_ACCOUNT_PATH
        Path(path).unlink()
    except FileNotFoundError:
        pass
    except OSError:
        logger.debug("could not clear the helper decision", exc_info=True)


def helper_line(entry: Optional[Mapping]) -> str:
    """"Helpers today: 3 hand-offs, 1 of them a fallback"; `""` for none."""
    if not isinstance(entry, Mapping):
        return ""
    try:
        n = int(entry.get("handoffs") or 0)
        fallbacks = int(entry.get("fallbacks") or 0)
    except (TypeError, ValueError):
        return ""
    if n <= 0:
        return ""
    line = f"Helpers today: {n} hand-off{'s' if n != 1 else ''}"
    if fallbacks > 0:
        line += f", {fallbacks} of them a fallback"
    return line


def usage_share(reading_: Optional[Mapping], now: float) -> Optional[float]:
    """How much of its usage an account has spent: the larger of its
    five-hour and seven-day shares, a window whose reset has passed reading
    0; `None` for no reading."""
    if not isinstance(reading_, Mapping):
        return None
    shares = []
    for pct_key, reset_key in _WINDOWS:
        pct = _num(reading_.get(pct_key))
        if pct is None:
            continue
        reset = _num(reading_.get(reset_key))
        shares.append(0.0 if reset is not None and reset <= now else pct)
    return max(shares) if shares else None


#: An account at or above this percent of either window, its reset still
#: ahead, can answer nothing: a Lead Agents terminal is never started on it.
AT_LIMIT_PERCENT = 100.0


def at_limit(reading_: Optional[Mapping], now: float) -> Optional[bool]:
    """True when the five-hour **or** seven-day share is at or above
    `AT_LIMIT_PERCENT` with its reset still ahead (or unknown); False when a
    window is known and none is at its limit (a passed reset reads not at
    its limit, as `usage_share` reads it 0); `None` for no reading."""
    return near_limit(reading_, AT_LIMIT_PERCENT, now)


def least_used(accounts: Iterable[Mapping], readings: Mapping, *,
               enabled: bool, now: Optional[float] = None) -> tuple:
    """`(account, reason)` for a new Lead Agents terminal: the ready
    account that has spent the least of its usage (`usage_share`, compared
    in whole percents, as the strip shows them), **never one at its limit**
    (`at_limit`, Main included). Main on a tie and while Main has no reading
    (and is not at its limit). An account with no reading is chosen only
    when Main is at its limit and no read account under its limit exists.
    `(None, reason)` when nothing is eligible: every account is at its
    limit, or, with the switch off, Main is. Pure."""
    now = time.time() if now is None else now
    main = main_account()
    main_reading = readings.get(MAIN_ID)
    main_full = at_limit(main_reading, now) is True
    if not enabled:
        if main_full:
            return None, "Main is at its limit"
        return main, "off"
    ready = [a for a in accounts
             if isinstance(a, Mapping) and a.get("ready")]
    main_share = usage_share(main_reading, now)
    best, best_share = None, 0
    if not main_full and main_share is None:
        return main, "least used, Main has no reading"
    if not main_full:
        best, best_share = main, int(main_share)
    for acc in ready:
        reading_ = readings.get(acc.get("id"))
        share = usage_share(reading_, now)
        if share is None or at_limit(reading_, now) is True:
            continue
        if best is not None and int(share) >= best_share:
            continue
        best, best_share = acc, int(share)
    if best is main:
        return main, "least used"
    if best is not None:
        if main_full:
            return dict(best), (f"least used, {best_share}%, Main is at "
                                "its limit")
        return dict(best), (f"least used, {best_share}% against Main's "
                            f"{int(main_share)}%")
    for acc in ready:
        if usage_share(readings.get(acc.get("id")), now) is None:
            return dict(acc), "least used, Main is at its limit"
    return None, "every account is at its limit"


def remote_control_for(account: Optional[Mapping]) -> bool:
    """Whether a Claude session launched on `account` starts with Remote
    Control on (`dispatch.remote_control_argv`). The account's own
    `remote_control` when stored; otherwise on, for Main and for every
    registered account. `other`, no id and anything that is not an account
    are off."""
    if not isinstance(account, Mapping):
        return False
    acc_id = str(account.get("id") or "")
    if not acc_id or acc_id == OTHER_ID:
        return False
    stored = account.get("remote_control")
    return stored if isinstance(stored, bool) else True


def card_line(label) -> str:
    """The card's sentence, drawn verbatim by both clients; `""` for none."""
    text = str(label or "").strip()
    return f"Ran on account {text}" if text else ""


# ── the ledger ──────────────────────────────────────────────────────────


def _ledger_path(path=None) -> Path:
    if path is not None:
        return Path(path)
    from . import paths
    return paths.ACCOUNT_READINGS_PATH


def load(path=None) -> dict:
    """`{account_id: {seen_at, reading, …}}`; a missing or corrupt file reads
    `{}`, an entry that is not an object is dropped, unknown keys are kept."""
    target = _ledger_path(path)
    try:
        with target.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, UnicodeDecodeError):
        logger.info("account readings unreadable; starting empty")
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): dict(v) for k, v in data.items() if isinstance(v, dict)}


def save(ledger: Mapping, path=None) -> bool:
    """Write the ledger 0600, atomically. False (and a log line) on failure."""
    from . import paths
    target = _ledger_path(path)
    try:
        if path is None:
            paths.ensure_state_dir()
        paths.atomic_write_json(target, dict(ledger))
        return True
    except OSError:
        logger.warning("could not save account readings", exc_info=True)
        return False


def observe(ledger: Mapping, account_id: str, live: Optional[Mapping],
            now: float) -> tuple:
    """`(ledger, changed)` after seeing a live Claude row from `account_id`:
    `seen_at` set the first time, the reading merged window by window
    (`limits.pick_live`), so a window missing from the new line is kept, and
    replaced when its whole-percent key moved. Never writes for Main-less ids
    (`OTHER_ID`) or no id."""
    if not account_id or account_id == OTHER_ID:
        return dict(ledger), False
    out = {k: dict(v) for k, v in ledger.items() if isinstance(v, Mapping)}
    entry = dict(out.get(account_id) or {})
    changed = False
    if not _num(entry.get("seen_at")):
        entry["seen_at"] = float(now)
        changed = True
    line = dict(live) if isinstance(live, Mapping) else {}
    line["received_at"] = _num(line.get("received_at")) or float(now)
    stored = entry.get("reading")
    merged = limits.pick_live([line, stored])
    if merged and reading_key(merged) != reading_key(stored):
        entry["reading"] = merged
        changed = True
    out[account_id] = entry
    return out, changed


# ── the phone-safe section ──────────────────────────────────────────────


def _pct_word(value) -> str:
    num = _num(value)
    return "—" if num is None else f"{int(num)}%"


def _window_pct(reading_, pct_key: str, reset_key: str, now: float):
    """One window's share, a passed reset reading 0; `None` for unknown."""
    if not isinstance(reading_, Mapping):
        return None
    pct = _num(reading_.get(pct_key))
    if pct is None:
        return None
    reset = _num(reading_.get(reset_key))
    return 0.0 if reset is not None and reset <= now else pct


def accounts_section(accounts_ready: Iterable[Mapping], readings: Mapping, *,
                     enabled: bool, choice: str, five: int, seven: int,
                     handoff_enabled: bool,
                     sessions_by_account: Optional[Mapping] = None,
                     handing_off_by_account: Optional[Mapping] = None,
                     helpers_by_account: Optional[Mapping] = None,
                     now: Optional[float] = None) -> dict:
    """The `accounts` section of the state frame, safe for the phone.

    Each tile is built from an allow-list of keys, never by copying the
    account: no `config_dir`, `managed`, `status`, `remote_control`, email
    or reset clock is ever included. Main is first."""
    now = time.time() if now is None else now
    registered = [a for a in accounts_ready if isinstance(a, Mapping)]
    sessions_by_account = sessions_by_account or {}
    handing_off_by_account = handing_off_by_account or {}
    helpers_by_account = helpers_by_account or {}
    picked = ""
    if enabled:
        pick, _reason = choose(registered, readings, enabled=True,
                               choice=choice, ceiling=float(five),
                               seven_day_ceiling=float(seven), now=now)
        picked = str(pick.get("id") or "")
    tiles = []
    for acc in [main_account()] + registered:
        acc_id = str(acc.get("id") or "")
        ready = bool(acc.get("ready"))
        read = readings.get(acc_id)
        five_pct = _window_pct(read, "five_hour_pct", "five_hour_resets_at", now)
        seven_pct = _window_pct(read, "seven_day_pct", "seven_day_resets_at", now)
        near = bool(ready and near_limit(
            read, float(five), now, seven_day_ceiling=float(seven)))
        sessions = int(sessions_by_account.get(acc_id) or 0)
        handing = int(handing_off_by_account.get(acc_id) or 0)
        if not ready:
            badge, word = "waiting", "Waiting for you to sign in"
            if str(acc.get("status") or "") not in ("", "current"):
                badge, word = "not_ready", "Not ready"
        elif handing:
            badge, word = "handing_off", "Handing off"
        elif near:
            badge, word = "near", "Near its limit"
        else:
            badge, word = "ready", "Ready"
        if sessions == 0:
            sline = "no sessions"
        else:
            sline = f"{sessions} session{'s' if sessions != 1 else ''}"
        if handing:
            sline += f" · handing off {handing}"
        if acc_id == picked:
            sline += " · starts next"
        helper_entry = helpers_by_account.get(acc_id)
        helper_n = 0
        if isinstance(helper_entry, Mapping):
            try:
                helper_n = int(helper_entry.get("handoffs") or 0)
            except (TypeError, ValueError):
                helper_n = 0
        if helper_n > 0:
            sline += (f" · {helper_n} helper hand-off"
                      f"{'s' if helper_n != 1 else ''} today")
        tiles.append({
            "id": acc_id,
            "label": str(acc.get("label") or MAIN_LABEL),
            "main": acc_id == MAIN_ID,
            "ready": ready,
            "next": acc_id == picked,
            "five_hour_pct": five_pct,
            "seven_day_pct": seven_pct,
            "near_limit": near,
            "badge": badge,
            "state_word": word,
            "reading_line": f"5h {_pct_word(five_pct)} · 7d {_pct_word(seven_pct)}",
            "sessions": sessions,
            "handing_off": handing,
            "sessions_line": sline,
        })
    return {"available": True, "enabled": bool(enabled),
            "choice": normalise_choice(choice, registered),
            "five_hour_percent": int(five), "seven_day_percent": int(seven),
            "five_hour_choices": list(FIVE_HOUR_CHOICES),
            "seven_day_choices": list(SEVEN_DAY_CHOICES),
            "handoff_enabled": bool(handoff_enabled),
            "accounts": tiles}
