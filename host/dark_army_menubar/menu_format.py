"""Formatting helpers for the menu-bar strip's usage ring *and the strip's
spoken words*.

Pure string formatting kept out of the AppKit/rumps layer so it can be unit
tested: which limit the usage ring shows (`strip_reading`), the other readings
(`usage_text`, `grok_usage_text`, `codex_usage_text`) and `strip_words`, the
sentence the strip's tooltip and accessibility label carry.

It used to format the dropdown's agent rows too — model names, durations,
per-session detail lines, the Usage submenu. Those went with the dropdown: the
panel is the only surface now and it does its own formatting in Swift, so what
is left here is what the strip itself draws.
"""

from __future__ import annotations

import math
import time
from typing import NamedTuple

_LONG_CONTEXT_SUFFIX = "[1m]"

# The two account-wide rate-limit windows, in the order /usage draws them, with
# the short label the menu bar has room for. `weekly_scoped` (the per-model
# window) is deliberately absent: it only exists on installs whose Claude Code
# still writes the usage cache, and a row that is missing on most machines is
# worse in a menu than one that was never promised.
LIMIT_WINDOWS = (("session", "5h"), ("weekly_all", "7d"))

def _bar_for(snapshot: dict, kind: str) -> dict:
    """The bar `limits.snapshot` produced for one window kind, or {}."""
    for bar in (snapshot or {}).get("bars") or []:
        if bar.get("kind") == kind:
            return bar
    return {}


def limit_percent(snapshot: dict, kind: str = "session"):
    """The percentage of one limit window that is spent, or None.

    None for a bar that is missing *and* for one flagged `stale`: stale means the
    window this figure measured has already reset, so the true number restarted at
    zero and the one we hold is not old but wrong. Nothing is the honest reading —
    see `limits.mark_freshness`."""
    bar = _bar_for(snapshot, kind)
    percent = bar.get("percent")
    if bar.get("stale") or not isinstance(percent, (int, float)):
        return None
    return float(percent)


# Where the five-hour meter stops being neutral. Two steps rather than one: at
# three quarters of a window what you do next starts depending on what is left,
# and at nine tenths it stops being advice.
USAGE_WARN_PERCENT = 75.0
USAGE_CRIT_PERCENT = 90.0

# What the strip shows in place of a reading it does not have. An en dash, not a
# zero and not nothing: the slot stays where the eye expects it, and holding the
# slot is what distinguishes "no current reading" from "this feature broke".
USAGE_UNKNOWN = "–"


def usage_text(snapshot: dict) -> str:
    """The five-hour window as the strip sets it: ``25%``.

    Just the number. The old form was ``5H: 25%`` — an abbreviation, a colon and a
    space spent restating something the dropdown's Usage section says in full, on
    the one surface where width is contested by every other app on the bar.

    Three cases, and the difference between the last two matters:
      - a fresh reading  → ``"25%"``
      - a *stale* bar    → ``"–"``, because the window it measured has already
        reset and the figure we hold is not old but wrong (see `limit_percent`) —
        yet vanishing entirely reads as a broken feature, so the slot is held
      - nothing reported → ``""``, and the strip draws no cluster at all."""
    bar = _bar_for(snapshot, "session")
    percent = bar.get("percent")
    if not isinstance(percent, (int, float)):
        return ""
    if bar.get("stale"):
        return USAGE_UNKNOWN
    return f"{round(float(percent))}%"


def usage_tier(percent: float | None) -> str:
    """``ok`` / ``warn`` / ``crit`` for a five-hour reading, or ``stale`` for none.

    Healthy is the *neutral* tier, deliberately: a menu bar that is green whenever
    nothing is wrong has spent its colour before the moment it is needed."""
    if not isinstance(percent, (int, float)):
        return "stale"
    if percent >= USAGE_CRIT_PERCENT:
        return "crit"
    if percent >= USAGE_WARN_PERCENT:
        return "warn"
    return "ok"


def grok_usage_text(snapshot: dict) -> str:
    """The Grok weekly window as the strip sets it: ``36%``.

    Bare digits, like Claude's. It used to carry a leading ``G`` — two bare
    percentages side by side genuinely cannot be told apart — but the strip now
    opens each cluster with its provider's mark, which does that job in the same
    width without asking the reader to decode a letter first. Empty when nothing
    has been fetched; an en dash when the window we measured has reset.

    """
    if not isinstance(snapshot, dict):
        return ""
    percent = snapshot.get("percent")
    if not isinstance(percent, (int, float)):
        return ""
    if snapshot.get("stale"):
        return USAGE_UNKNOWN
    return f"{round(float(percent))}%"


def codex_limit_percent(snapshot: dict):
    """Worst fresh Codex account window, or None when none is trustworthy."""
    bars = (snapshot or {}).get("bars") if isinstance(snapshot, dict) else []
    values = [float(bar["percent"]) for bar in (bars or [])
              if isinstance(bar, dict) and not bar.get("stale")
              and isinstance(bar.get("percent"), (int, float))]
    return max(values) if values else None


def codex_usage_text(snapshot: dict) -> str:
    percent = codex_limit_percent(snapshot)
    return f"{round(percent)}%" if percent is not None else ""


# The providers the strip speaks for, with the name a person reads.
PROVIDER_NAMES = (("claude", "Claude"), ("grok", "Grok"), ("codex", "Codex"))
# The windows each provider's one-figure reading already speaks for: when the
# ring names the same one, the sentence says it once. Codex's is its fullest.
_SPOKEN_KINDS = {"claude": ("session",), "grok": ("grok_weekly",),
                 "codex": ("codex_primary", "codex_secondary")}


# --- The one limit the strip shows --------------------------------------------
#
# The window's own rule, `UsageDialRules.busiest(_:room: 1)` in
# `panel/Sources/BobPanel/UsageDialRules.swift`: of every provider's short and
# long window, the fullest live one. `host/tests/fixtures/strip_reading_cases.json`
# feeds the same readings to both.

_HOUR = 3600.0
_DAY = 86400.0
#: How finely the ring's time dot moves. A twelfth of five hours is 25 minutes,
#: so a quiet strip stays still.
ELAPSED_STEPS = 12


class StripReading(NamedTuple):
    """The limit the strip's ring draws."""

    brand: str                 # "claude" | "codex" | "grok"
    kind: str                  # the window's kind, as the daemon names it
    window: str                # "5 hours", "7 days"
    figure: "int | None"       # what stands beside the ring; None: no live figure
    percent: "float | None"
    tier: str                  # `usage_tier`
    elapsed: "int | None"      # twelfths of the window gone; None: not known

    @property
    def text(self) -> str:
        return USAGE_UNKNOWN if self.figure is None else str(self.figure)

    @property
    def words(self) -> str:
        name = f"{dict(PROVIDER_NAMES)[self.brand]} {self.window}".rstrip()
        return _reading_words(
            name, USAGE_UNKNOWN if self.figure is None else f"{self.figure}%")


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _codex_length(bar: dict):
    label = str(bar.get("label") or "")
    try:
        n = float(label[:-1])
    except ValueError:
        return None
    if n <= 0 or not math.isfinite(n):
        return None
    return {"h": n * _HOUR, "d": n * _DAY}.get(label[-1:])


def _window_length(bar: dict):
    """Seconds in a bar's window (`UsageDialRules.length`), or None."""
    kind = str(bar.get("kind") or "")
    if kind.startswith("codex_"):
        return _codex_length(bar)
    return {"session": 5 * _HOUR, "weekly_all": 7 * _DAY,
            "grok_weekly": 7 * _DAY, "weekly_scoped": 7 * _DAY}.get(kind)


def _slot(bar: dict) -> str:
    """`UsageDialRules.slot`: short, long or minor."""
    kind = str(bar.get("kind") or "")
    if kind == "session":
        return "short"
    if kind in ("weekly_all", "grok_weekly"):
        return "long"
    label = str(bar.get("label") or "")
    if kind.startswith("codex_") and label.endswith(("h", "d")):
        return "short" if label.endswith("h") else "long"
    return "minor"


def _drawn_windows(bars) -> list:
    """The outer and inner window of one account's dial: the short one, then
    the long one. An account with neither shows its first."""
    bars = [b for b in (bars or []) if isinstance(b, dict)]
    found = [next((b for b in bars if _slot(b) == slot), None)
             for slot in ("short", "long")]
    drawn = [b for b in found if b is not None]
    return drawn or bars[:1]


def _live(bar: dict):
    percent = _number(bar.get("percent"))
    if percent is None or bar.get("stale"):
        return None
    return min(max(percent, 0.0), 100.0)


def elapsed_twelfth(resets_at, length, stale: bool, now: float):
    """How much of a window's time has gone, in twelfths
    (`UsageDialRules.elapsed`), or None when it cannot be known."""
    resets_at = _number(resets_at)
    if stale or resets_at is None or not length or resets_at < now:
        return None
    gone = min(max(1.0 - (resets_at - now) / length, 0.0), 1.0)
    return int(gone * ELAPSED_STEPS)


def _window_words(bar: dict) -> str:
    seconds = _window_length(bar)
    if not seconds:
        return ""
    unit, size = ("day", _DAY) if seconds >= _DAY else ("hour", _HOUR)
    n = int(seconds / size)
    return f"{n} {unit}" if n == 1 else f"{n} {unit}s"


def reading_of(brand: str, bar: dict, now: float) -> StripReading:
    percent = _live(bar)
    return StripReading(
        brand, str(bar.get("kind") or ""), _window_words(bar),
        # Cut, not rounded, as the window's rings do: 89.6 is still amber.
        None if percent is None else int(percent), percent, usage_tier(percent),
        elapsed_twelfth(bar.get("resets_at"), _window_length(bar),
                        bool(bar.get("stale")), now))


def grok_bars(snapshot) -> list:
    """Grok's week as `/api/usage` puts it: a bar only with a figure."""
    if not isinstance(snapshot, dict) or _number(snapshot.get("percent")) is None:
        return []
    return [{"kind": "grok_weekly", "label": "7d",
             "percent": snapshot.get("percent"),
             "resets_at": snapshot.get("resets_at"),
             "stale": bool(snapshot.get("stale"))}]


def strip_reading(claude, codex, grok, now: float) -> "StripReading | None":
    """The fullest of Main's Claude, Codex and Grok windows, in the order the
    window lists them; ties keep it, and a window with no live figure comes
    last. None: nobody has reported a window."""
    def bars(snapshot):
        return snapshot.get("bars") if isinstance(snapshot, dict) else None

    drawn = [(brand, bar)
             for brand, own in (("claude", bars(claude)), ("codex", bars(codex)),
                                ("grok", grok_bars(grok)))
             for bar in _drawn_windows(own)]
    if not drawn:
        return None
    brand, bar = max(drawn, key=lambda pair: -1.0 if _live(pair[1]) is None
                     else _live(pair[1]))
    return reading_of(brand, bar, now)


def _reading_words(name: str, label: str) -> str:
    if label == USAGE_UNKNOWN:
        return f"{name}: window reset, no reading"
    return f"{name} {label}" if label else ""


def need_you(count: int) -> str:
    return f"{count} {'needs' if count == 1 else 'need'} you"


def strip_words(groups, readings, accounts=None, *, ring=None,
                working=None, attention=None, paused_until=0.0) -> str:
    """The whole strip in words, for its tooltip and accessibility label.

    ``groups`` are `_compose_strip`'s ``(key, count, suffix)`` tuples;
    ``readings`` is ``[(brand, label)]`` in strip order, only the providers
    with a label.

    ``accounts`` is ``[(label, email, usage_text)]`` for the Claude accounts
    that have a reading, Main first (`docs/menubar-strip-contract.md`, *Two
    Claude accounts, two rings*). With two or more, Claude is spoken once per
    account — ``Claude you@example.com 40%``, the email where one was read,
    else the account's name — Main's first and the rest after it; the strip's
    one tooltip is the only hover a status item has, so it is where the
    rings are told apart. ``None`` or one entry: the sentence is exactly the
    single-account one.

    ``ring`` is the `StripReading` the strip draws: it is named, window and
    all, right after who needs you, and its own reading is not said twice.
    ``working`` and ``attention`` are the full counts, for a strip too crowded
    to draw them; without them they are read off ``groups``. ``paused_until``
    is when held-off notifications come back, 0 for no pause.

    The strip shows one limit of several, so the others are read here.
    An accessibility label *replaces* the title VoiceOver would read, so the
    counts are here too — words carrying only the percentages would take the
    counts away from the one reader this exists for. Offline says only that.
    """
    groups = list(groups or [])
    if groups and groups[0][0] == "off":
        return "Dark Army is offline"
    names = dict(PROVIDER_NAMES)
    parts = []
    drawn_working = 0
    helpers = ""
    drawn_attention = 0
    live = False
    for key, count, suffix in groups:
        n = int(count) if str(count).isdigit() else 0
        if key.endswith("work"):
            live = True
            drawn_working += n if n else 1
            helpers = helpers or suffix
        elif key.endswith("attn"):
            live = True
            drawn_attention += n if n else 1
    working = drawn_working if working is None else working
    attention = drawn_attention if attention is None else attention
    if attention:
        parts.append(need_you(attention))
    if ring is not None:
        parts.append(ring.words)
    if working:
        part = f"{working} working"
        extra = helpers.lstrip("+")
        if extra.isdigit():
            part += f" (+{extra} {'helper' if extra == '1' else 'helpers'})"
        parts.append(part)
    if not live:
        parts.append("nothing working")
    several = [entry for entry in (accounts or [])
               if isinstance(entry, (tuple, list)) and len(entry) == 3]
    if len(several) < 2:
        several = []
    for account_label, email, usage in several:
        words = _reading_words(
            f"{names['claude']} {email or account_label}".rstrip(), usage or "")
        if words:
            parts.append(words)
    for brand, label in readings or []:
        if several and brand == "claude":
            continue
        if ring is not None and ring.brand == brand and ring.kind in _SPOKEN_KINDS[brand]:
            continue
        words = _reading_words(names.get(brand, brand.capitalize()), label)
        if words:
            parts.append(words)
    if paused_until:
        parts.append("notifications paused until "
                     + time.strftime("%H:%M", time.localtime(paused_until)))
    return " · ".join(parts)
