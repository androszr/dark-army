"""Lead Agents — the one standing lead session.

It answers questions about the picture **and acts on them like any other
session Dark Army opens**: it files cards on the board through the `bob`
channel tools every session carries, spawns helpers with the `Agent` tool,
edits files and runs commands — each write raising the same permission
prompt a card session's would, answered from the panel or the phone. What
stays special is only the *shape*: one standing terminal, one fixed brief,
a constant opening prompt, and a plain reply that never lands on the Needs
you list (`daemon._mission_reply`). A permission prompt or an
`AskUserQuestion` from it is an ordinary `permission` / waiting event and
does land there, which is what makes acting from the Comm tab possible.

Pure module: stdlib plus `paths`. It knows the constants that name the
session, reads the brief off the checkout, and keeps the daemon's record of
which terminal Lead Agents lives in. It spawns nothing, reads no pty
and holds no loop state; `daemon_board.BoardVerbsMixin.open_mission` is the
verb and `ptyhost` the host.

**The identity is the terminal, never a session id.** A quiet Lead
Agents is evicted on wall-clock staleness like any other row and comes back
under the same id (or, after `/clear`, a new one in the same process). The
pty broker keeps the process across a Dark Army restart and re-adopts it by
its `handle`, so the handle is the one durable fact; `session_id` on the
record is the *last* id seen bound to that terminal, kept so a quiet row can
still be typed at and attached by the id the phone last drew.

**The record is forward-compatible both ways.** `load_record` keeps an
unknown key and defaults a missing one; an older daemon never reads the file
(it does not know it exists), and a corrupt file reads as `{}` — the cost of
a lost record is one duplicate Lead Agents at most, which `open_mission`
also guards against by looking for a live terminal wearing `PTY_NAME`
whose bound session, when it has one, carries the `mission` origin stamp.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Optional

from . import channel_server, identity, paths

logger = logging.getLogger("dark-army.mission")

#: The person-facing label: the snapshot's `name` and every word a person
#: reads. **Never the pty's name** — see `PTY_NAME`.
NAME = "Lead Agents"
#: The `--name` a Lead Agents terminal started before the 20 Dec 2026 rename
#: still wears: it keeps running across the upgrade, so `_origin_raw` still
#: knows it as Dark Army's own.
LEGACY_NAME = "Mission Control"

#: The pty's `name`, what `spawn_local` hands the host and what the adopt
#: rung and End's identity guard look for. **Longer than 40 characters on
#: purpose**: a card's terminal is named `card["title"][:40]` (and a refine's
#: `"refine: " + title`, an ask's `"ask: " + title`, the same slice), so a
#: name a card could wear — "Lead Agents" among them — would let a card
#: titled so be adopted as Lead Agents and closed by End. A 44-character
#: name is one no slice of a title can produce. The host keeps 80.
PTY_NAME = "Mission Control — Dark Army's chief of staff"
assert len(PTY_NAME) > 40, "a card's terminal name is title[:40]; this must be longer"

#: The `claude --agent` name. An identifier, so it stays lowercase-hyphenated.
AGENT_NAME = "mission-control"

#: The agent's one-line description, what `--agents` carries beside the brief.
AGENT_DESCRIPTION = (
    "Dark Army's lead agent: answers questions about what the agents "
    "are doing, where a card is, timelines and pitfalls, and acts when "
    "asked — files cards on the board, spawns helpers, edits files and "
    "runs commands like any other session, starts cards itself and "
    "coordinates the Chief Agent's hand-offs through a card, asking "
    "before each write."
)

#: Where the brief lives, relative to Dark Army's own checkout.
BRIEF_RELPATH = "docs/mission-control-brief.md"

#: A brief past this is a mistake, not a brief. 32 KiB is eight times the
#: shipped one and still well inside a single argv element.
MAX_BRIEF_BYTES = 32768

#: The loopback API door the brief reads the live picture from. This is
#: `api_server.API_PORT`'s default and is spelled as a literal here on
#: purpose: the child's environment carries `DARK_ARMY_HOOK_SOCKET` (the
#: **hook socket**, `paths.HOOK_SOCK_PATH`) or, from an older broker, the
#: bridge port `BOB_COMPANION_PORT` — neither answers HTTP at all — and
#: handing the API port down the same way would mean
#: widening `origin.ENV_KEY_RE` — the one key the pty broker's `start` op
#: accepts, kept to one so the RPC is never a general environment injector.
#: `test_mission_control.py` pins this against `api_server.py`'s default.
API_PORT = 19874
API_URL = f"http://127.0.0.1:{API_PORT}"

#: The one file the session ever writes: `/api/state/pretty` is hundreds
#: of kilobytes, so the brief has it saved here and read in windows. Fixed and
#: named so the read grant below can name it and nothing else outside the
#: checkout. `/tmp` is a symlink to `/private/tmp` on macOS and the CLI
#: matches a `Read` rule against the path the model typed, so both
#: spellings are granted.
STATE_SCRATCH = "/tmp/darkarmy-state.json"
STATE_SCRATCH_RESOLVED = "/private/tmp/darkarmy-state.json"

#: The one Bash rule: `curl -s` against the loopback API and nothing else.
#: The wildcard form is the one `claude --help` (2.1.278) shows
#: (`Bash(git *)`); the older prefix form `Bash(curl -s http://…/:*)` was
#: measured on the same CLI on 20 Sep 2026 and does **not** match a URL
#: (the colons inside it). Measured on that CLI with `--permission-prompts
#: none`: this rule allows `curl -s http://127.0.0.1:19874/api/state/pretty
#: -o /tmp/darkarmy-state.json` and `… /api/board -G --data-urlencode
#: card=<id>`, and denies `curl -s http://example.com/`, a quoted URL
#: (`curl -s 'http://…?card=x'`) and a pipe into `python3` — the CLI splits
#: a compound command and judges every part, so the `*` swallows no tail;
#: a pipe into a command on the CLI's own built-in safe list (`wc`, `head`)
#: runs without a prompt, which is why the brief forbids piping at all
#: rather than trusting the rule to catch it. The brief curls
#: `/api/state/pretty`, never `/api/state`: the plain form is one line of
#: ~100 KB, which the CLI's `Read` refuses whole (a token ceiling, not a
#: permission) and whose `Grep` hit is "[Omitted long matching line]"; the
#: indented form is a path route because this rule can carry no `?`.
CURL_RULE = f"Bash(curl -s {API_URL}/*)"

#: The one board write Lead Agents may make without a prompt:
#: `dark_army_propose_card`, composed from `channel_server`'s own constants and
#: never typed by hand (a typo would silently bring the prompt back every
#: morning, and a broader pattern would pre-approve other verbs). It is safe
#: because the daemon enforces everything the grant cannot: the caller must be
#: this session, a daily analytics review must be open, the app must be one it
#: named, the card lands in Prep, at most three a day per project, and a
#: finding already on the board or filed in the last thirty days is refused
#: (`AnalyticsReviewMixin.propose_analytics_card`).
PROPOSE_RULE = "mcp__%s__%s" % (channel_server.CURRENT_NAME,
                                channel_server.tool_name("propose_card"))

#: The two more pre-approved writes, composed the same way and for the same
#: reason: `dark_army_propose_setting` and `dark_army_open_setting`. Each is
#: safe because the daemon enforces everything the grant cannot. A proposal
#: changes no preference: the caller must be Lead Agents, the setting must
#: be one of the six on `setting_asks.PROPOSABLE`, and the person's own press
#: on Apply, in the panel, makes the change. Opening a row only navigates, and
#: only when the person is reading Lead Agents on the Mac. Without the
#: rules each proposal would raise a permission prompt and then still need
#: Apply, which is two gates for one change.
PROPOSE_SETTING_RULE = "mcp__%s__%s" % (
    channel_server.CURRENT_NAME, channel_server.tool_name("propose_setting"))
OPEN_SETTING_RULE = "mcp__%s__%s" % (
    channel_server.CURRENT_NAME, channel_server.tool_name("open_setting"))

#: Dark Army's own logs, readable without a prompt so Lead Agents can
#: answer "why did that happen": the menu-bar app's log folder (the daemon
#: logs to stderr, captured there — `dark_army_menubar/logsetup.py`) and the
#: event log, **one exact file** inside the state folder, never the folder:
#: `~/.dark-army/` also holds the loopback door's token and the keys.
LOG_DIR = str(Path.home() / "Library" / "Logs" / "DarkArmy")
EVENT_LOG = str(paths.EVENT_LOG_PATH)


def project_read_rules(root, projects=()) -> tuple:
    """`Read` rules for every enrolled project but Dark Army's own checkout
    (`root`), sorted, so Lead Agents can answer about — and, through the
    ordinary prompt, change — the projects Dark Army runs. Never the home
    folder or the filesystem root (a project enrolled there would grant
    `~/.dark-army/api-token` and every other user file), never a relative
    path, never a duplicate of the checkout's own rule."""
    own = str(root or "").rstrip("/")
    refused = {"", str(Path.home()).rstrip("/")}
    out = set()
    for project in projects or ():
        path = str(project or "").rstrip("/")
        if not path.startswith("/") or path in refused or path == own:
            continue
        out.add(f"Read(//{path.lstrip('/')}/**)")
    return tuple(sorted(out))


def allowed_tools(root, projects=()) -> tuple:
    """What the session may do without asking, as `--allowed-tools` rules —
    one rule per argv element (`dispatch.mission_argv`), built per spawn
    from the resolved checkout. **A narrowing, never a widening**, and
    scoped to what the brief uses: `Read` inside Dark Army's own checkout
    (`card_prepare.argv`'s `Read(//<absolute path>)` idiom, the `//`
    prefix making the rule absolute rather than project-relative;
    `Read(//Users/…/**)` is the spelling the CLI itself writes into
    `settings.json`), `Read` of the one scratch file, `Read` of Dark Army's
    own logs (`LOG_DIR`, `EVENT_LOG` — one file, never the state folder),
    `Read` of the attachments folder (photos sent from the phone's Comm
    tab), and `curl -s` at the
    loopback API, and the daily review's one `dark_army_propose_card` rule
    (`PROPOSE_RULE`, the only pre-approved board write) plus the two settings
    rules (`PROPOSE_SETTING_RULE`, `OPEN_SETTING_RULE`: a proposal changes
    nothing and a row open only navigates). Never a bare `Read` — that would pre-approve
    `~/.dark-army/api-token` (the loopback door's session token) and every
    other user-readable file — and
    never `Bash(curl:*)`, which is egress to any host. `Grep` and `Glob`
    stay bare: the CLI's own rule is that a `Read` path rule governs them
    as well, and neither prompts on its own. Everything else — `Edit`,
    `Write`, `git`, `sqlite3`, `python` — raises the ordinary permission
    dialog — the same one a card session raises — which the brief tells
    the session to reach for whenever a person asks it to act.

    `projects` are the enrolled project roots (`enrollment.enrolled_roots`);
    each gets its own `Read` rule (`project_read_rules`), so a question about
    another project's code or plan is answered without a prompt."""
    root = str(root or "").rstrip("/")
    return (
        f"Read(//{root.lstrip('/')}/**)",
        *project_read_rules(root, projects),
        "Grep",
        "Glob",
        f"Read(//{STATE_SCRATCH.lstrip('/')})",
        f"Read(//{STATE_SCRATCH_RESOLVED.lstrip('/')})",
        f"Read(//{LOG_DIR.lstrip('/')}/**)",
        f"Read(//{EVENT_LOG.lstrip('/')})",
        # The photos a person attached from the phone's Comm tab — only
        # the attachments folder, never the state folder around it.
        f"Read(//{str(paths.ATTACHMENTS_DIR).lstrip('/')}/**)",
        CURL_RULE,
        PROPOSE_RULE,
        PROPOSE_SETTING_RULE,
        OPEN_SETTING_RULE,
    )

#: The first user turn. A constant, so `dispatch.prompt_refusal` has nothing
#: to judge: no card, no person-typed text and no store field reaches the
#: command line.
OPENING_PROMPT = (
    "Introduce yourselves as Lead Agents in one line and wait — always "
    "plural: you are one of several Lead Agents conversations that may run "
    "in parallel on this Mac, beside Support Agents and the Chief Agent, "
    "so check the live picture before touching what another may be on. "
    "Answer a question by reading; act on an instruction the person types "
    "here like any other session would — file the card, spawn the helper, "
    "make the change, start the card yourself; build what the Chief Agent "
    "hands you only through a card you start and follow through — and let "
    "each write ask its permission."
)

#: The opening line before 21 Dec 2026. Kept only in `OPENING_PROMPTS`, so
#: a tab opened before the rebuild still skips it when its row is titled.
LEGACY_OPENING_PROMPT = (
    "Introduce yourselves as Lead Agents in one line and wait — always "
    "plural: you are one of several Lead Agents conversations that may run "
    "in parallel on this Mac, beside Support Agents and the Chief Agent, "
    "so check the live picture before touching what another may be on. "
    "Answer a question by reading; act on an instruction like any other "
    "session would — file the card, spawn the helper, make the change — "
    "and let each write ask its permission."
)

#: The first user turn of a **Support Agents** tab (`open_mission_tab(
#: support=True)`): the same brief, but a weaker local model supporting the
#: Lead Agents, so it introduces itself as such. A constant, like
#: `OPENING_PROMPT`.
SUPPORT_OPENING_PROMPT = (
    "Introduce yourselves as Support Agents in one line and wait — always "
    "plural: you are one of several Support Agents conversations, on a "
    "smaller local model weaker than the Lead Agents, here to support "
    "their work with reads, lookups and small chores, while several Lead "
    "Agents may run in parallel on this Mac. Check the live picture before "
    "touching what another agent may be on, and hand long, many-step work "
    "back to the Lead Agents. Answer a question by reading; act on an "
    "instruction like any other session would, and let each write ask its "
    "permission."
)

#: Every spawn's opening line, skipped when a row's title is taken from the
#: first turn a person typed.
OPENING_PROMPTS = (OPENING_PROMPT, SUPPORT_OPENING_PROMPT,
                   LEGACY_OPENING_PROMPT)

#: Lead Agents' row name before anybody has asked it anything — at
#: spawn, and again after every `/clear` (a fresh session id whose
#: transcript holds no person-typed turn yet).
READY_NAME = "Lead Agents - Ready"

#: A Lead Agents row that is working on something wears this prefix and
#: at most `TITLE_WORDS` words of what it is working on, so it reads apart
#: from the fleet without growing long.
TITLE_PREFIX = "[Lead]: "
TITLE_WORDS = 5


#: A Lead Agents row that wears a face (`identity.LEAD_FACES`) is named for
#: it, so the tab strip, the session rows on the Mac and the phone, the Map
#: and the terminal title all start with who it is: `LA Alpha: <work>`, or
#: `LA Alpha` while it has nothing to work on (21 Dec 2026).
LEAD_TITLE_PREFIX = "LA "


def _lead_face(face) -> str:
    """`face` when it is one of the Lead Agents faces, else `""`."""
    face = str(face or "").strip()
    return face if face in identity.LEAD_FACES else ""


def row_name(request: str, generated: str = "", face: str = "") -> str:
    """The name a Lead Agents row wears. `request` is the first turn a
    person typed since spawn or the last `/clear` (`""` when none yet);
    `generated` is the short title minted from it, when one has landed.
    The words are clipped to `TITLE_WORDS` whichever of the two names it.

    With a Lead face the name is `LA <face>: <words>`, or `LA <face>` before
    anything was asked; with no face (or a face that is not a Lead one) it is
    the older `[Lead]: <words>` / `Lead Agents - Ready`."""
    request = " ".join(str(request or "").split())
    lead = _lead_face(face)
    if not request:
        return f"{LEAD_TITLE_PREFIX}{lead}" if lead else READY_NAME
    source = " ".join(str(generated or "").split()) or request
    words = " ".join(source.split()[:TITLE_WORDS]).rstrip(" .,:;…")
    if lead:
        return f"{LEAD_TITLE_PREFIX}{lead}: {words}"
    return TITLE_PREFIX + words


def is_ready_name(name: str) -> bool:
    """Whether `name` is a Lead Agents row's idle name: `READY_NAME`, or
    exactly `LA <face>` — nothing asked of it yet."""
    name = str(name or "").strip()
    if name == READY_NAME:
        return True
    return (name.startswith(LEAD_TITLE_PREFIX)
            and bool(_lead_face(name[len(LEAD_TITLE_PREFIX):])))


#: `open_mission`'s reply detail while a live one is already there, and
#: what every door but loopback says on a fresh spawn: the handle is
#: loopback reply-only (the panel aims its terminal column by it before the
#: row is on the snapshot) and never crosses a phone door.
ALREADY_RUNNING = "already running"
STARTED = "started"

#: The longest name a person may give a Comm terminal tab (`clean_tab_name`).
TAB_NAME_MAX = 24


def clean_tab_name(raw) -> str:
    """A person's name for a Comm terminal tab as it is kept: a string, one
    line, control characters dropped, trimmed, at most `TAB_NAME_MAX`
    characters. `""` means the numbered default (`main`, `#2`…)."""
    if not isinstance(raw, str):
        return ""
    text = "".join(" " if ch in "\r\n\t" else ch for ch in raw
                   if ch in "\r\n\t" or (ord(ch) >= 32 and ord(ch) != 127))
    return text.strip()[:TAB_NAME_MAX].strip()


#: The record's known keys and their defaults. `load_record` fills every one
#: of these in and keeps whatever else the file says.
RECORD_DEFAULTS = {
    "handle": "",
    "root": "",
    "session_id": "",
    "opened_at": 0.0,
    #: Set by a successful End and cleared by the next open: the broker
    #: forgets a closed terminal, so without this the snapshot could only
    #: say `off`, never `ended`. A file written before these keys existed
    #: reads them as False / 0.0.
    "ended": False,
    "ended_at": 0.0,
    #: `brief_digest(brief)` of the brief the live terminal was spawned
    #: with. The brief rides `--agents` at spawn and nothing re-reads it —
    #: not `/clear`, not a daemon restart (the broker keeps the process) —
    #: so a brief edited on disk is invisible to a running Lead Agents
    #: until it is spawned again. `open_mission` compares this against the
    #: file and replaces a terminal spawned on an older brief. A record
    #: written before the key existed reads `""`, which is *stale*: that
    #: daemon compared nothing, and this build's brief is by definition
    #: not the one it spawned.
    "brief_digest": "",
    #: `rules_digest(...)` of the rules the live terminal was spawned with
    #: (the brief and every flag fixed beside it). A clear on a terminal
    #: whose value differs from the files' replaces it (`daemon_rules`);
    #: each extras entry carries the same key. `""` reads as old.
    "rules_digest": "",
}


def brief_digest(text: str) -> str:
    """A short, stable fingerprint of a brief's text — what the record keeps
    beside the handle so `open_mission` can tell a terminal spawned on an
    older brief from one spawned on this one. Not a secret; sixteen hex
    characters of SHA-256 over the stripped text `read_brief` returns."""
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()[:16]


def rules_digest(brief_digest: str, name: str, description: str,
                 allow, deny) -> str:
    """One fingerprint of everything a launch fixes about a chat's rules: the
    brief's own digest, the agent's name and description, what it may do
    unasked and what it is denied. Sixteen hex of SHA-256 over a JSON list."""
    text = json.dumps([str(brief_digest), str(name), str(description),
                       [str(r) for r in allow], [str(r) for r in deny]])
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def brief_path(root) -> Path:
    """The brief's path inside `root`."""
    return Path(str(root)) / BRIEF_RELPATH


def read_brief(root, relpath: str = BRIEF_RELPATH,
               who: str = NAME) -> tuple[str, str]:
    """`(brief, refusal)`. The brief is `""` with the reason in words when
    the file is missing, empty or over `MAX_BRIEF_BYTES` — an oversize file
    is refused rather than truncated, because a truncated brief is a
    different brief. `relpath` and `who` name another brief of the same
    shape (the Chief Agent's, `chief.read_brief`)."""
    path = Path(str(root)) / relpath
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return "", f"{who}'s brief is missing ({relpath})"
    except OSError as exc:
        return "", f"{who}'s brief could not be read: {exc}"
    if len(raw) > MAX_BRIEF_BYTES:
        return "", (f"{who}'s brief is too long "
                    f"({len(raw)} bytes, at most {MAX_BRIEF_BYTES})")
    text = raw.decode("utf-8", "replace").strip()
    if not text:
        return "", f"{who}'s brief is empty ({relpath})"
    return text, ""


def load_record(path) -> dict:
    """The record at `path`, every known key defaulted, unknown keys kept.
    A missing file is `{}`; a corrupt one is logged and `{}` — never a raise,
    because this runs in `BobDaemon.__init__`."""
    try:
        raw = Path(str(path)).read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except OSError:
        logger.warning("could not read %s", path, exc_info=True)
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        logger.warning("ignoring corrupt %s", path)
        return {}
    if not isinstance(data, dict):
        logger.warning("ignoring %s: not a JSON object", path)
        return {}
    out = dict(data)
    for key, default in RECORD_DEFAULTS.items():
        value = out.get(key)
        if isinstance(default, bool):
            out[key] = bool(value) if isinstance(value, bool) else default
        elif isinstance(default, float):
            try:
                out[key] = float(value) if value is not None else default
            except (TypeError, ValueError):
                out[key] = default
        else:
            out[key] = str(value) if isinstance(value, str) else default
    return out


def save_record(path, record: dict) -> None:
    """Write `record` atomically at 0600. `OSError` is logged, never raised:
    a record that could not be written costs one duplicate Lead Agents
    at the next restart, not a verb that failed."""
    path = Path(str(path))
    try:
        paths.ensure_state_dir()
        os.makedirs(path.parent, exist_ok=True)
        paths.atomic_write_json(path, dict(record or {}), mode=0o600, indent=2)
    except OSError:
        logger.warning("could not write %s", path, exc_info=True)


#: The team agents whose first opening the panel asks about.
TEAM_KINDS = ("chief", "delivery", "support", "scout")


def opened_before(scout_path, fixes_path, queue_path) -> frozenset:
    """The team agents this Mac has opened, as their own records on disk show
    it: Scout's switch is set from his first opening, the Delivery Lead's
    record says when he first ran, the Chief Agent's queue holds what only he
    asked. **Blocking**: read once, at start."""
    def read(path) -> dict:
        try:
            data = json.loads(Path(str(path)).read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return {}
        return data if isinstance(data, dict) else {}

    found = set()
    if isinstance(read(scout_path).get("on"), bool):
        found.add("scout")
    if read(fixes_path).get("first_on"):
        found.add("delivery")
    items = read(queue_path).get("items")
    if any(isinstance(i, dict) and i.get("source") == "chief"
           for i in (items if isinstance(items, list) else [])):
        found.add("chief")
    return frozenset(found)


def opened_kinds(record: Optional[dict]) -> set:
    """The team agents the record says were opened."""
    held = (record or {}).get("opened")
    held = held if isinstance(held, list) else []
    return {k for k in held if k in TEAM_KINDS}


def record_alive(record: Optional[dict], term) -> bool:
    """Whether `term` — the terminal at the record's handle, or None — is
    Lead Agents alive: a terminal exists, has not exited and still wears
    `PTY_NAME`."""
    if term is None or not record:
        return False
    if not str(record.get("handle") or ""):
        return False
    if getattr(term, "exited", True):
        return False
    return getattr(term, "name", "") == PTY_NAME
