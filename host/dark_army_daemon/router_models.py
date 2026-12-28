"""Everything Dark Army knows about the model router (`docs/local-model.md`,
*The model router*): an Anthropic-compatible gateway on this Mac's loopback
(Claude Code Router is the documented case) that serves models other than
Claude's.

A *router* session is Claude Code pointed at that gateway. The address below
is a **constant in code**, never a preference and never a payload: a request
can name a model, never a place to send the conversation. Dark Army never
installs, starts, stops or configures the router and never reads its files;
it does read Claude Code's and Codex's own settings to tell a router that has
taken over every session (`takeover`).

Pure where it can be. `probe` does the only I/O, with a short timeout, on an
executor, and **under pytest it reads nothing** unless a test injects `fetch`
(`local_models`' rule).
"""

import contextlib
import json
import logging
import os
import re
import secrets
import urllib.error
import urllib.request
from typing import Callable, Optional

from . import local_models

logger = logging.getLogger(__name__)

#: The router on this Mac. Loopback only, the one place this address is written.
ROUTER_URL = "http://127.0.0.1:3456"

PROBE_TIMEOUT_SECONDS = 1.5
PROBE_INTERVAL_SECONDS = 15.0
MAX_MODELS = 50

#: A placeholder bearer so interactive Claude Code never asks whether to use an
#: API key; a real client key travels in a private settings file, not argv.
AUTH_PLACEHOLDER = "dark-army-router"

ROUTER_CAVEAT = ("Runs through the model router on this Mac: the router "
                 "decides which provider answers, so cost and privacy are "
                 "the router's, and Dark Army does not measure the money.")

HOW_TO = ("Install Claude Code Router (npm install -g "
          "@musistudio/claude-code-router), run ccr start, add your "
          "providers and models on its page, leave its Agent Profiles off "
          "(Dark Army picks the router per session), then switch this on. "
          "Dark Army never installs or starts it.")

#: One to five segments joined by `/` or `,`; each starts with a letter or
#: digit, then `[A-Za-z0-9._:@+-]`; no `..`; at most 120 characters.
_SEG = r"[A-Za-z0-9][A-Za-z0-9._:@+-]*"
ROUTER_MODEL_RE = re.compile(
    r"\A(?=.{1,120}\Z)(?!.*\.\.)" + _SEG + r"(?:[/,]" + _SEG + r"){0,4}\Z")

#: Printable ASCII without spaces, 8 to 256 characters.
ROUTER_KEY_RE = re.compile(r"\A[\x21-\x7e]{8,256}\Z")


def valid_name(name) -> bool:
    return isinstance(name, str) and ROUTER_MODEL_RE.fullmatch(name) is not None


def valid_key(key) -> bool:
    return isinstance(key, str) and ROUTER_KEY_RE.fullmatch(key) is not None


def env_pairs(name: str) -> list:
    """The `KEY=value` words that lead a router launch
    (`dispatch.router_argv`); `local_models.env_pairs`' shape and reasons,
    `ANTHROPIC_MODEL` included (no `[1m]` window on a router model)."""
    name = str(name)
    return [
        f"ANTHROPIC_BASE_URL={ROUTER_URL}",
        f"ANTHROPIC_AUTH_TOKEN={AUTH_PLACEHOLDER}",
        "ANTHROPIC_API_KEY=",
        f"ANTHROPIC_MODEL={name}",
        f"ANTHROPIC_DEFAULT_OPUS_MODEL={name}",
        f"ANTHROPIC_DEFAULT_SONNET_MODEL={name}",
        f"ANTHROPIC_DEFAULT_HAIKU_MODEL={name}",
        f"CLAUDE_CODE_SUBAGENT_MODEL={name}",
    ]


#: Claude Code's `skillOverrides` entry that switches off both its auto-mode
#: setup command and the offer of it, which opens over an idle input box.
OFFER_OFF = {"auto-mode-setup": "off"}


def settings_body(key: str) -> dict:
    """The body of `router-settings.json`: the client key as the auth token
    in a settings file's `env` block, and `OFFER_OFF`. A router launch passes
    this file as its one `--settings` (two do not merge, the last wins)."""
    return {"env": {"ANTHROPIC_AUTH_TOKEN": str(key)},
            "skillOverrides": dict(OFFER_OFF)}


def ensure_offer_off(path) -> bool:
    """Whether the settings file is there, first adding `OFFER_OFF` to one an
    older build wrote. Every other key is kept; the file is replaced whole, at
    0600. One that cannot be read, parsed or written is left as it is.
    Blocking; executor only. The content is never logged."""
    path = str(path)
    if not os.path.isfile(path):
        return False
    tmp = f"{path}.{secrets.token_hex(8)}.tmp"
    try:
        with open(path, encoding="utf-8") as fh:
            read = os.fstat(fh.fileno())
            body = json.load(fh)
        overrides = dict(body.get("skillOverrides") or {})
        if all(overrides.get(k) == v for k, v in OFFER_OFF.items()):
            return True
        body["skillOverrides"] = {**overrides, **OFFER_OFF}
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                     | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            os.fchmod(fh.fileno(), 0o600)
            json.dump(body, fh)
        # A key cleared or changed meanwhile is never put back.
        now = os.stat(path)
        if (now.st_ino, now.st_mtime_ns) == (read.st_ino, read.st_mtime_ns):
            os.replace(tmp, path)
        else:
            os.unlink(tmp)
    except (OSError, ValueError, TypeError, AttributeError):
        logger.warning("could not add the offer switch to the router's "
                       "settings file")
        with contextlib.suppress(OSError):
            os.unlink(tmp)
    return os.path.isfile(path)


def parse_models(body) -> list:
    """The valid model names out of a `/v1/models` body (OpenAI and Anthropic
    list shapes alike: `data[].id`). Pure and tolerant: garbage is `[]`."""
    if not isinstance(body, dict):
        return []
    out = []
    for item in body.get("data") or []:
        if not isinstance(item, dict):
            continue
        name = item.get("id")
        if valid_name(name) and name not in out:
            out.append(name)
        if len(out) >= MAX_MODELS:
            break
    return out


def unavailable() -> dict:
    return {"up": False, "needs_key": False, "listed": False, "models": []}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is refused, never followed: the request carries the client
    key, and a 3xx must not carry it anywhere else."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _opener() -> urllib.request.OpenerDirector:
    """A private opener: no proxy (neither the environment's nor the system's;
    the router is on this Mac's loopback) and no redirect."""
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _NoRedirect())


def _http(path: str, headers: dict) -> tuple:
    """`(status, body)` of one GET to the router; raises `OSError` when it
    cannot be reached. Reads nothing under pytest."""
    if local_models._under_pytest():
        raise OSError("not under pytest")
    request = urllib.request.Request(ROUTER_URL + path, headers=headers)
    try:
        with _opener().open(request, timeout=PROBE_TIMEOUT_SECONDS) as reply:
            return reply.status, reply.read(262144).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, ""


def probe(fetch: Optional[Callable] = None, key: str = "") -> dict:
    """Ask the router whether it answers and what it lists. Blocking; executor
    only. `fetch(path, headers) -> (status, body)` is the test seam. Only a
    2xx is *answering*; a 401/403 is `needs_key`; any other status (a
    redirect, a 404, a 5xx), a refused connection or a timeout is down.
    Never raises."""
    get = fetch or _http
    headers = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        status, body = get("/v1/models", headers)
    except Exception:
        return unavailable()
    try:
        status = int(status)
    except (TypeError, ValueError):
        return unavailable()
    if status in (401, 403):
        return {"up": True, "needs_key": True, "listed": False, "models": []}
    if not 200 <= status < 300:
        return unavailable()
    try:
        parsed = json.loads(body) if isinstance(body, str) else body
    except ValueError:
        parsed = None
    models = parse_models(parsed)
    return {"up": True, "needs_key": False, "listed": bool(models),
            "models": models}


def choices(enabled: bool, reading: dict, typed) -> list:
    """The router model names the choosers list: the listed names, then the
    typed ones, deduplicated, each well-formed, at most `MAX_MODELS`. `[]`
    while the switch is off."""
    if not enabled:
        return []
    out = []
    listed = (reading or {}).get("models") if isinstance(reading, dict) else []
    for name in list(listed or []) + list(typed or []):
        if valid_name(name) and name not in out:
            out.append(name)
        if len(out) >= MAX_MODELS:
            break
    return out


def is_router_model_id(model_id, names) -> bool:
    """Whether a status line's `model.id` is one of the router's names."""
    return isinstance(model_id, str) and model_id in set(names or ())


def _source(reading: dict, typed) -> str:
    if (reading or {}).get("models"):
        return "listed"
    return "typed" if typed else "none"


#: The two files a router's "global profile" rewrites so that *every* Claude
#: Code or Codex session goes through it (Claude Code Router's takeover).
CLAUDE_USER_SETTINGS = "~/.claude/settings.json"
CODEX_CONFIG = "~/.codex/config.toml"
_ROUTER_ADDR_RE = re.compile(r"(?:127\.0\.0\.1|localhost|\[::1\]):3456(?!\d)")
_BASE_URL_KEYS = ("ANTHROPIC_BASE_URL", "ANTHROPIC_API_BASE_URL")
_CODEX_PROVIDER_RE = re.compile(
    r'(?m)^\s*model_provider\s*=\s*["\']([^"\']+)["\']')


def _read_text(path: str) -> str:
    """A small config file's text, `""` when absent or unreadable. Reads
    nothing under pytest."""
    if local_models._under_pytest():
        return ""
    try:
        with open(os.path.expanduser(path), "r", encoding="utf-8") as fh:
            return fh.read(256 * 1024)
    except (OSError, UnicodeDecodeError):
        return ""


def takeover(read: Optional[Callable] = None) -> list:
    """Which agents a router has taken over globally: `["Claude Code"]`,
    `["Codex"]`, both or `[]`. A takeover sends every session (not only the
    ones a person switched) through the router, so a failing provider behind
    it stops ordinary work ("All target providers failed"). Dark Army only
    detects and says so; it never edits these files. `read(path) -> str` is
    the test seam. Never raises."""
    get = read or _read_text
    out = []
    try:
        body = json.loads(get(CLAUDE_USER_SETTINGS) or "{}")
        env = body.get("env") if isinstance(body, dict) else None
        if isinstance(env, dict) and any(
                _ROUTER_ADDR_RE.search(str(env.get(k) or ""))
                for k in _BASE_URL_KEYS):
            out.append("Claude Code")
    except (ValueError, TypeError):
        pass
    try:
        text = get(CODEX_CONFIG) or ""
        provider = _CODEX_PROVIDER_RE.search(text)
        if provider and provider.group(1) == "claude-code-router":
            out.append("Codex")
    except (TypeError, AttributeError):
        pass
    return out


def takeover_headline(agents) -> str:
    who = " and ".join(agents)
    return (f"The model router has taken over every {who} session on this "
            "Mac \u2014 switch off its Claude Code and Codex profiles under "
            "Agent Profiles in ccr ui, or restore the .ccr-original "
            "settings files")


def compose_section(enabled: bool, reading: dict, typed, key_set: bool,
                    taken_over=None) -> dict:
    """The `model_router` section of `/api/state`, every word included. Pure.
    No key, path or URL but the constant's port rides it. `taken_over` (from
    `takeover`) overrides the headline whatever the switch says: the router is
    meant to be a choice made per session, never the default."""
    reading = reading if isinstance(reading, dict) else unavailable()
    names = choices(enabled, reading, typed)
    taken_over = [a for a in (taken_over or []) if a in ("Claude Code", "Codex")]
    if not enabled:
        state, headline = "off", "Model router off"
    elif not reading.get("up"):
        state = "down"
        headline = "No model router is answering at this Mac's port 3456"
    elif reading.get("needs_key"):
        state = "needs_key"
        headline = "The model router answers but asks for a client key"
    elif not names:
        state = "no_model"
        headline = ("The model router answers but lists no model \u2014 type "
                    "the model names below")
    else:
        state = "up"
        headline = (f"Model router answering \u00b7 {len(names)} "
                    f"model{'s' if len(names) != 1 else ''}")
    if taken_over:
        headline = takeover_headline(taken_over)
    return {
        "takeover": taken_over,
        "enabled": bool(enabled),
        "state": state,
        "headline": headline,
        "how_to": HOW_TO,
        "models": names,
        "source": _source(reading, typed) if enabled else "none",
        "caveat": ROUTER_CAVEAT,
        "key_set": bool(key_set),
    }


def router_offer_line(name: str) -> str:
    """The sentence beside the usage-limit switch button for a router target."""
    return (f"Or carry on now with {name} through the model router. "
            + ROUTER_CAVEAT)
