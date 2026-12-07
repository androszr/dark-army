"""Formatting helpers for the menu-bar strip's usage ring *and the strip's
spoken words*.

Pure string formatting kept out of the AppKit/rumps layer so it can be unit
tested: the usage ring's lanes (`usage_text`, `grok_usage_text`,
`codex_usage_text`, their percents and tiers) and `strip_words`, the sentence
the strip's tooltip and accessibility label carry.

It used to format the dropdown's agent rows too — model names, durations,
per-session detail lines, the Usage submenu. Those went with the dropdown: the
panel is the only surface now and it does its own formatting in Swift, so what
is left here is what the strip itself draws.
"""

from __future__ import annotations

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


# The providers the usage ring draws, outside in, with the name a person
# reads in the strip's words.
PROVIDER_NAMES = (("claude", "Claude"), ("grok", "Grok"), ("codex", "Codex"))


def _reading_words(name: str, label: str) -> str:
    if label == USAGE_UNKNOWN:
        return f"{name}: window reset, no reading"
    return f"{name} {label}" if label else ""


def strip_words(groups, readings, accounts=None) -> str:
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

    The usage ring has no digits, so this is where its percentages are read.
    An accessibility label *replaces* the title VoiceOver would read, so the
    counts are here too — words carrying only the percentages would take the
    counts away from the one reader this exists for. Offline says only that.
    """
    groups = list(groups or [])
    if groups and groups[0][0] == "off":
        return "Dark Army is offline"
    names = dict(PROVIDER_NAMES)
    parts = []
    working = 0
    helpers = ""
    attention = 0
    live = False
    for key, count, suffix in groups:
        n = int(count) if str(count).isdigit() else 0
        if key.endswith("work"):
            live = True
            working += n if n else 1
            helpers = helpers or suffix
        elif key.endswith("attn"):
            live = True
            attention += n if n else 1
    if working:
        part = f"{working} working"
        extra = helpers.lstrip("+")
        if extra.isdigit():
            part += f" (+{extra} {'helper' if extra == '1' else 'helpers'})"
        parts.append(part)
    if attention:
        parts.append(f"{attention} {'needs' if attention == 1 else 'need'} you")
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
        words = _reading_words(names.get(brand, brand.capitalize()), label)
        if words:
            parts.append(words)
    return " · ".join(parts)
