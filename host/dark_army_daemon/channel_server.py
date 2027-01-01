"""Dark Army's channel: the one sanctioned way to put something in front of a session.

A *channel* is an MCP server that Claude Code spawns over stdio and that may
push `notifications/claude/channel` events into the running session, where they
arrive in the model's context as `<channel source="dark-army" …>` and on screen
as `← dark-army: …` (`bob` for a session born under the legacy name — see
*Two names* below). It is the only documented route in that direction — the session's
inbox socket is not a public API — and it is what turns Dark Army from a monitor into
something that can answer.

**Why this file is Python and not TypeScript.** Every documented channel is Bun
plus `@modelcontextprotocol/sdk`, which would put a JS runtime under a Python
daemon and a Swift panel. The contract is three things — declare
`claude/channel`, emit one notification method, speak newline-delimited JSON-RPC
on stdio — so it is answered here in the standard library, and the spike that
proved it lands in a live session was this file's ancestor.

**Two halves, and the second is the valuable one.** Pushing an event in is the
obvious half. The other is `claude/channel/permission`: when a tool call needs
approval, Claude Code sends us the prompt, we hand it to the daemon, and a
verdict typed anywhere in Dark Army comes back down and answers the dialog. Dark Army has
always known the instant a session started waiting and has only ever been able
to say *go and look*.

**Shape of the link to the daemon.** We listen on an ephemeral loopback port and
*tell* the daemon where we are (`channel_attach`, repeated as a heartbeat so a
daemon restart re-learns us); the daemon opens a short connection per message,
exactly like every other sender in this app. A persistent stream was the other
option and buys nothing: both directions are rare, small and one-way at a time.
That announcement also carries a password minted per process, which every
message back down must repeat — see `ChannelServer.listen` for why an ephemeral
port on its own is not a lock.

Standard library only, and no package-relative imports — this file is *copied*
to `~/.dark-army/` and spawned from a directory that has no package to
import from. Copied rather than embedded as a string: `dark-army-notify`
was embedded, grew a second divergent copy on disk, and CLAUDE.md still carries
the scar.

Codex starts the same file with `--host=codex --name=dark-army`, which is a
deliberately smaller MCP server rather than a Claude channel: the four board
verbs only (add, close, attach a plan, attach a report), with no experimental
push/permission capabilities. Host
selection is fixed when the process starts and enforced at both discovery and
call time.

**Two names, one script — the dual-name window.** The server is registered
twice at user scope, as `dark-army` (argv `--name=dark-army`) and as the
legacy `bob` (`--name=bob`; a registration from the build before carries no
flag and *is* the `bob` one, so an absent or unknown name reads as `bob`).
Registration is user-scope, so the harness spawns **both** copies in every
session. Exactly one of them is *active*: the one the channel flag's own
arguments name (`server:bob` / `server:dark-army`; the rest of the command
line, a prompt included, is never read), or `dark-army` when the flag names
neither (`is_active`). A **flagless** process is the build before's lone `bob`
registration with no sibling — a session opened before the install, or in
the gap between the script write and the `dark-army` add — so it is active
unless the launch line names `dark-army`. The other is *passive*: it answers the handshake
with no channel capability and no instructions, lists no tools, refuses every
call and never talks to the daemon. Two reasons it must stay quiet rather than
merely redundant: two tool lists would double every verb in the model's
context, and the daemon's `_attach_is_displaced` refuses a second port that
claims a session the first already holds, so a second attach would leave one
copy's tools unattributable. A launch flag naming **both** names makes both
active — the one shape this window does not serve; never "fix" it by letting
the daemon accept two ports. The window ends with the follow-up *End the
channel dual-name window*, which removes `LEGACY_NAME` and the passive copy.
"""

from __future__ import annotations

import hmac
import copy
import json
import os
import re
import secrets
import select
import socket
import subprocess
import sys
import threading
import time
import unicodedata
from pathlib import Path
from urllib.parse import unquote

#: The name a new session sees. It becomes `<channel source="dark-army">`, the
#: `← dark-army:` line in the terminal and the `mcp__dark-army__` tool prefix.
CURRENT_NAME = "dark-army"
#: The name every machine enrolled before the rename registered, kept live for
#: the dual-name window so a session born under it keeps its `bob_*` tools. It
#: is on CLAUDE.md's closed list as a window-only alias; the follow-up *End the
#: channel dual-name window* removes it.
LEGACY_NAME = "bob"
NAMES = (CURRENT_NAME, LEGACY_NAME)
#: Each name's tool prefix: `dark_army_add_card` under `dark-army`,
#: `bob_add_card` under `bob`. A process offers only its own prefix.
TOOL_PREFIX = {CURRENT_NAME: "dark_army_", LEGACY_NAME: "bob_"}

#: The verbs, in the order `tools/list` offers them to Claude.
VERBS = ("add_card", "close_card", "attach_plan", "nothing_to_plan",
         "split_card",
         "attach_report",
         "needs_manual_check", "needs_decision", "answer_card",
         "goal_post", "goal_read",
         "knowledge_read",
         "knowledge_write", "request_start", "next_card", "create_project",
         "propose_card", "report_issue", "report_papercut", "file_route",
         "tidy_cards", "propose_setting", "open_setting",
         "pilot_lessons_read", "pilot_lessons_write", "report_step",
         "start_card", "delegate", "queue_ask", "review_merge", "done_card",
         "handoff_action", "fast_track", "factory_fix", "speed_up", "change_waits",
         "cancel_card", "waiting", "scout")


def _known_name(name) -> str:
    """`name` if it is one of `NAMES`, else the legacy name."""
    return name if name in NAMES else LEGACY_NAME


def tool_name(verb: str, name: str = CURRENT_NAME) -> str:
    """The tool a session born under `name` calls for `verb`."""
    return TOOL_PREFIX[_known_name(name)] + verb


def name_from_argv(argv=None) -> str:
    """Which registration spawned this process: `--name=`, else `bob`.

    The default is the legacy name, not the current one: the build before this
    registered the script with no flag, and that registration *is* the `bob`
    one. Defaulting to `dark-army` would make a stale registration advertise
    `dark_army_*` tools under `mcp__bob__`, which no skill names.
    """
    args = sys.argv[1:] if argv is None else argv
    for arg in args:
        if arg.startswith("--name="):
            return _known_name(arg.split("=", 1)[1].strip().lower())
    return LEGACY_NAME


def name_flag_present(argv=None) -> bool:
    """Whether this process was started with a `--name=` at all.

    Separate from `name_from_argv` because the two `bob`s behave differently:
    an explicit `--name=bob` is this build's legacy registration, which has a
    `dark-army` sibling and so stays passive unless the launch line names it;
    a **flagless** process is the build before's lone registration — a session
    opened before the install, or in the gap between the script write and the
    `dark-army` add — and has no sibling to speak for it (`is_active`).
    """
    args = sys.argv[1:] if argv is None else argv
    return any(str(arg).startswith("--name=") for arg in args)

HOST_CLAUDE = "claude"
HOST_CODEX = "codex"
HOSTS = frozenset({HOST_CLAUDE, HOST_CODEX})

#: Where the daemon listens for the attach heartbeat and the tool calls — the
#: hook door, chosen by the hook handler's one address rule: a socket path
#: named in the environment is the only address; else a port named there (the
#: bridge for sessions from before the private socket, on its way out, and 0
#: when none is named); else `default_hook_socket()`. Never a second try.
DAEMON_HOST = "127.0.0.1"
DAEMON_SOCKET = os.environ.get("DARK_ARMY_HOOK_SOCKET", "")


def _named_port() -> int:
    raw = os.environ.get("BOB_COMPANION_PORT") or os.environ.get("CLAWD_TANK_PORT", "")
    try:
        return int(raw) if raw else 0
    except ValueError:
        # A port that is not a number names nothing a connect could reach;
        # -1 keeps it "named" so the rule still never falls to the socket.
        return -1


DAEMON_PORT = _named_port()


def default_hook_socket() -> str:
    """The private hook socket in Dark Army's own folder — spelled under
    `.dark-army`, never the old name, which is a link to the same folder."""
    return os.path.join(os.path.expanduser("~"), ".dark-army", "hook.sock")


def daemon_address(sock_path: str = "", port: int = 0):
    """The one address rule: `("unix", path)` or `("tcp", port)`."""
    if sock_path:
        return ("unix", sock_path)
    if port:
        return ("tcp", port)
    return ("unix", default_hook_socket())

#: Re-announce this often. The daemon forgets a channel it cannot reach, and a
#: daemon that restarts has forgotten every channel — this is how a session that
#: has been open all day is reachable again a minute later.
HEARTBEAT_SECONDS = 30.0

#: **A long-lived session picks up a newer channel without a restart.** Claude
#: Code reads `tools/list` once, when it spawns this process, and a terminal the
#: pty broker keeps alive (Lead Agents above all) outlives every rebuild: before
#: this, a verb added at 21:06 never reached a tab opened at 20:12, and a Chief
#: Agent hand-off asking for it failed. So the active Claude copy checks, while
#: idle, whether its own script on disk was replaced; when it was, and the new
#: file compiles, carries `RESUME_ENV` and ends on the entry block, it re-execs
#: itself — same pid, same stdio — keeping its listening port (the socket's fd
#: is inherited) and its secret (handed over through a pipe, never the
#: environment or a file), so the daemon sees nothing change. The new copy then
#: sends `notifications/tools/list_changed` and Claude Code reloads the list.
#: Never while a permission prompt is open or a partial line is buffered.
RELOAD_CHECK_SECONDS = 20.0
RESUME_ENV = "DARK_ARMY_CHANNEL_RESUME"

#: What the session is told about these events, and it has to distinguish two
#: kinds — the first version of this said "informational and one-way, nothing to
#: reply to", which was true when Dark Army could only announce things and became a
#: bug the moment it could carry the user's own words: the agent would
#: acknowledge a reply politely and carry on waiting.
#:
#: `kind="user"` is a person typing into Dark Army instead of into this terminal. It
#: is an instruction and outranks everything else here. `kind="fleet"` is Dark Army
#: talking about the machine, and stays informational.
_INSTRUCTIONS_TEMPLATE = (
    "Dark Army (the local Claude Code monitor) pushes events into this session. They "
    'arrive as <channel source="{source}" kind="…">.\n'
    '- kind="user": your own user, typing in Dark Army\'s panel rather than in this '
    "terminal. Treat it exactly as if they had typed it here: it is an "
    "instruction, and if you were waiting on an answer, this is the answer. Do "
    "not reply through the channel — there is no tool to do so, and the person "
    "is reading this terminal.\n"
    '- kind="fleet": Dark Army reporting something about the machine or the other '
    "agents. Informational; act only if it concerns your work.\n"
    "- A question you ask on a Dark Army card reaches the person unless you mark it "
    "routine, which lets a Lead Agent answer it: {prefix}needs_decision with mark "
    "\"routine\", or a pop-up question with header \"Routine\" on every one of its "
    "questions. Routine only when cheap to change later, spending no money, deleting "
    "and publishing nothing and touching no security. When in doubt, leave it off.\n"
    "- When a skill, agent brief, hook or helper script you were given gets in your "
    "way (a script fails, an instruction is wrong, a permission is missing, a step "
    "loops), call {prefix}report_papercut once with what you tried, expected, saw "
    "and would fix, then carry on. It files a Prep card and interrupts nobody.\n"
    "A permission prompt answered in Dark Army is applied by the harness itself and "
    "needs nothing from you."
)


def instructions_for(name: str) -> str:
    """The instructions an active copy registered under `name` hands over.

    The `source=` attribute is the name the harness tags our events with, so it
    has to be the name this process was registered under.
    """
    known = _known_name(name)
    return (_INSTRUCTIONS_TEMPLATE.replace("{source}", known)
            .replace("{prefix}", TOOL_PREFIX[known]))


#: The current name's rendering, kept for readers that want the text itself.
INSTRUCTIONS = instructions_for(CURRENT_NAME)


# ── the JSON-RPC pieces, kept pure so they can be tested without a pty ────────

def initialize_result(protocol_version: str, host: str = HOST_CLAUDE,
                      name: str = CURRENT_NAME, active: bool = True) -> dict:
    """Our half of the handshake.

    `serverInfo.name` is the name this process was registered under. A
    **passive** copy (see *Two names* in the module docstring) declares tools
    only — no `experimental`, no `instructions` — so the harness neither
    registers a channel listener on it nor shows the model a second set of
    instructions.

    `experimental["claude/channel"]` is the entire declaration — its *presence*
    is what makes Claude Code register a listener for our notifications. The
    permission key is the second, optional half.

    **On tools.** This used to say "we advertise no tools: Dark Army's channel is
    one-way by design", and that decision has been narrowed rather than
    reversed — the sentence is kept here because a decision that changed is
    worth more than a decision deleted. The channel is still one-way for
    *conversation*: there is no reply tool, Dark Army is not a chat platform, and the
    person is reading this terminal. What it gains is exactly one **outbound
    verb**, `dark_army_add_card`, which writes a card onto Dark Army's Kanban board for a
    human to act on. That is a different kind of thing from a reply: it does not
    talk to anybody, it cannot start anything (see `daemon.dispatch_card`, whose
    only caller is an armed-then-confirmed button), and its whole effect is a
    line of text somebody has to read and press twice on. "While you are in
    there, this also needs doing" stops living in a chat nobody will scroll back
    to, which is the thing the one-way rule was costing.

    Narrowed once more, the same way: there are now **two** outbound verbs, and
    the second is `dark_army_close_card` — a session declaring that the card it is
    already bound to is finished. It still talks to nobody and still starts
    nothing; what it adds is a statement, recorded on the board as somebody's
    word with their name on it, which a human undoes with the Reopen button
    that was already there. It takes no card id at all: see `CLOSE_TOOL`, where
    that omission is the argument.

    And a **third**, by the same narrowing: `dark_army_attach_plan` — a refinement
    session attaching the plan it wrote onto the card it was asked to refine,
    which moves that card from Prep to Backlog. Still no conversation, still
    nothing started: the whole effect is a path recorded on a card and a
    column move a human can undo by dragging. It, too, takes no card id — see
    `ATTACH_TOOL`.

    And a **fourth**, narrower than any of them: `dark_army_needs_manual_check` —
    the same session saying the opposite of `dark_army_close_card`, that the work is
    done but something is left for a person to try by hand, with the steps. It
    moves nothing, starts nothing and closes nothing; its whole effect is a
    badge and a list of steps on the card that session is already executing.
    No card id — see `MANUAL_TOOL`.

    And a **fifth**, for a question Dark Army delivered about this card:
    `dark_army_answer_card`. One message onto the card's thread; nothing else
    changes. No card id — see `ANSWER_TOOL`.

    And a **sixth and seventh**, narrower again: `dark_army_knowledge_read` and
    `dark_army_knowledge_write`, this project's own question-and-answer notes. They
    talk to nobody, start nothing and touch no card; the whole effect of the
    write is a row in `board.db` keyed on the project this session is already
    working in. No project, no root and no session id — see
    `KNOWLEDGE_READ_TOOL`, where that omission is the argument.
    """
    name = _known_name(name)
    speaks = host == HOST_CLAUDE and active
    # Only the copy that reloads itself (`RESUME_ENV`) promises a changing list.
    capabilities = {"tools": {"listChanged": speaks}}
    if speaks:
        capabilities["experimental"] = {
            "claude/channel": {},
            "claude/channel/permission": {},
        }
    result = {
        "protocolVersion": protocol_version,
        "capabilities": capabilities,
        "serverInfo": {"name": name, "version": "0.1.0"},
    }
    if speaks:
        result["instructions"] = instructions_for(name)
    return result


#: The one tool. Named for what it does to Dark Army rather than for what the agent
#: wants — `dark_army_add_card`, not `queue_work` — because the model has to be able
#: to tell it apart from anything the *project* it is working in provides.
CARD_TOOL_NAME = tool_name("add_card")

#: The schema, and the omissions in it are the interesting part. There is no
#: `session_id` (the daemon resolves the caller by pid at the moment of use and
#: refuses a request it cannot attribute), no `root` (a caller does not get to
#: name a folder Dark Army will later launch into), and **no `column` at all** — every
#: card an agent files lands in Prep, the column for ideas not yet refined into
#: a plan. It used to admit `backlog` and `ready`; `ready` is now retired, and
#: the remaining choice was one value, which is not a choice. In progress is not
#: and never was on offer: arriving there is what a dispatch *means*.
#:
#: `stages` is pure annotation — it grants nothing, and the worst a forged
#: value achieves is a card promising markers that never appear. Nothing on
#: this socket may **create durable objects** beyond the card itself: an
#: argument that minted anything else against a bounded resource would let
#: a forger push a person's own things off their own board, a denial of the
#: surface rather than a wrong label (the folders, retired at schema 22,
#: were refused here on exactly that argument).
#:
#: And **no `model` argument** (decided 2026-08-30, per-card model choice). The
#: card's *content* is reviewed by the human who drags it and presses Start; a
#: model field would ride silently into that press and choose which
#: differently priced model their money is spent on. Every agent-filed card is
#: Default, and a person who wants another model picks it on the card.
#:
#: `depends_on` is annotation of the same kind as `stages`: it links the new
#: card to cards already on the board, mints nothing, and can only ever hold
#: a card a person later presses Start on. Its bounds are the store's
#: `MAX_BLOCKERS` and `MAX_TITLE_CHARS`, restated because this file is
#: copied out and runs with no package to import them from.
DEPENDS_ON_MAX_ITEMS = 8
DEPENDS_ON_MAX_CHARS = 200
CARD_TOOL = {
    "name": CARD_TOOL_NAME,
    "description": (
        "Add a work item to Dark Army's Kanban board for the human to review. Use "
        "this for work you have noticed but are not doing now — it is a note "
        "for a person, not a way to start anything. It lands in Prep (the "
        "column for ideas not yet refined into a plan) and nothing runs "
        "until they act on it themselves."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "title": {"type": "string", "maxLength": 120,
                      "description": "One line saying what needs doing."},
            "summary": {"type": "string", "maxLength": 400,
                        "description": ("One or two sentences a non-developer "
                                        "could read, saying what this is for "
                                        "and why it matters. Not the "
                                        "instructions — this is what a person "
                                        "sees on the card.")},
            "notes": {"type": "string", "maxLength": 4000,
                      "description": ("The instructions to hand to whoever "
                                      "picks this up.")},
            "project": {"type": "string",
                        "description": ("Which project, if not this session's "
                                        "own.")},
            "tool": {"type": "string", "enum": ["claude", "codex"],
                     "description": ("Which assistant should take it, if you "
                                     "know.")},
            # Pure annotation, which is what makes it safe on a surface that
            # authenticates nothing: it decides which markers the card draws as
            # still-to-come and it grants no capability whatsoever. The worst a
            # forged value achieves is a card promising stages that never run —
            # visible to the person who has to press Start anyway.
            "stages": {"type": "array", "maxItems": 12,
                       "items": {"type": "string", "maxLength": 48},
                       "description": ("The specialists you expect this work to "
                                       "go through, in order, if you know them "
                                       "(for example the phases of a skill you "
                                       "would run). Shown on the card as a "
                                       "progress track. Leave it out rather "
                                       "than guessing — Dark Army draws what actually "
                                       "runs either way.")},
            # Pure annotation, like `stages`: the card still lands in Prep
            # and starts nothing. `scout` is an investigation ending in a
            # report, never code; `buildidea` (or the older `ship`) stores as
            # the empty kind. `goal` is a goal card, filed by `/goal` with
            # its charter as `plan`; it starts nothing either — its START is
            # the person's (`goals.py`).
            "kind": {"type": "string",
                     "enum": ["buildidea", "ship", "scout", "goal"],
                     "description": ("scout: an investigation ending in a "
                                     "report, never code; goal: a goal card "
                                     "filed by /goal with its charter as plan")},
            # `dark_army_attach_plan`'s argument, aimed at the card this very
            # call creates — so no card id crosses the socket and no ladder
            # has to guess. The worst a forged value achieves is what add +
            # attach already allow today: a card in Backlog with a Markdown
            # file from its own project on it, which starts nothing.
            "plan": {"type": "string", "maxLength": 1024,
                     "description": ("A plan you have already written for "
                                     "this card — a Markdown file inside the "
                                     "project, absolute or relative to its "
                                     "root. The card lands in Backlog with "
                                     "the plan attached, ready for Start. "
                                     "Use this whenever you file a card for "
                                     "a finished plan, and never write the "
                                     "plan's path into notes instead.")},
            # The cards this one waits on, for a card filed *without* a plan
            # (a planned card takes them from its `Depends on:` header). No
            # capability: the daemon resolves each entry within the card's
            # own project and the store refuses a cycle, a self-wait or
            # another project; a dependency only ever *holds* a card a person
            # has pressed Start on. The worst a forged value achieves is a
            # Prep card that waits on something — visible on the card.
            "depends_on": {"type": "array",
                           "maxItems": DEPENDS_ON_MAX_ITEMS,
                           "items": {"type": "string",
                                     "maxLength": DEPENDS_ON_MAX_CHARS},
                           "description": ("ids or exact titles of cards in "
                                           "the same project that must finish "
                                           "first")},
        },
        "required": ["title"],
    },
}

#: A goal's pilot filing the goal's whole route in one call
#: (`plans/2026-12-17-daemon-walks-goal-route.md`). Its limits are restated
#: here because this file runs with no package beside it
#: (`goals.MAX_ROUTE_STEPS`, `board.MAX_BLOCKERS`). Like `add_card` it
#: names no session, root or column; the daemon files Backlog cards only,
#: and only for the pilot of a running goal that presents this process's
#: secret, all or nothing. It is never a loopback, LAN or phone action.
ROUTE_MAX_STEPS = 20
ROUTE_KEEP_MAX = 20
ROUTE_TOOL_NAME = tool_name("file_route")
ROUTE_TOOL = {
    "name": ROUTE_TOOL_NAME,
    "description": (
        "File this goal's whole route in one call. Only the pilot of a "
        "running goal may call it. Every step needs its written plan, and a "
        "step's depends_on names another step's key in this call, or the id "
        "of a card already in this goal. A fault (a loop, a missing plan, an "
        "unknown dependency, too many steps) refuses the whole route and "
        "files nothing. Calling it again replaces every waiting step not "
        "named in keep; a step that has started, is running or is done is "
        "never touched. Dark Army then starts, merges and walks the steps in "
        "order by itself and wakes you only when judgement is needed."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "steps": {
                "type": "array", "minItems": 1, "maxItems": ROUTE_MAX_STEPS,
                "items": {
                    "type": "object",
                    "properties": {
                        "key": {"type": "string", "maxLength": 32,
                                "description": ("A short name unique within "
                                                "this call, for depends_on.")},
                        "title": {"type": "string", "maxLength": 120},
                        "summary": {"type": "string", "maxLength": 400},
                        "plan": {"type": "string", "maxLength": 1024,
                                 "description": ("The step's written plan: a "
                                                 "Markdown file inside the "
                                                 "project.")},
                        "depends_on": {
                            "type": "array", "maxItems": 8,
                            "items": {"type": "string", "maxLength": 64},
                            "description": ("Every step whose work this one "
                                            "reads or builds on.")},
                    },
                    "required": ["key", "title", "plan"],
                },
            },
            "keep": {"type": "array", "maxItems": ROUTE_KEEP_MAX,
                     "items": {"type": "string", "maxLength": 64},
                     "description": ("When revising: ids of the waiting "
                                     "steps to keep.")},
        },
        "required": ["steps"],
    },
}

#: The second tool: an assistant saying the card it is *already working on* is
#: finished. Named for what it does to Dark Army, like its sibling.
CLOSE_TOOL_NAME = tool_name("close_card")

#: One property, and the omissions are the security property rather than an
#: economy of design.
#:
#: **There is no `card_id`.** The daemon resolves the card from the calling
#: session — by pid at the moment of use, through `_channel_session(port)` —
#: and refuses anything else: no attribution, no card, more than one card, or a
#: card already in Done. That scope is what makes a close verb tolerable on a
#: socket that authenticates nothing. `dark_army_add_card` is tolerable because the
#: worst a forged message achieves is a card a human must read and then drag
#: across the board; a close spends exactly that, and it is bought back by the
#: fact that a forger who wins the attach race for a session can only close the
#: card that session is *already executing* — work it is already the author of,
#: on a board that already shows it as in progress. Admitting a `card_id` here
#: would turn an unauthenticated socket into a way to mark arbitrary work
#: finished, and would delete the whole justification.
#:
#: There is no `session_id` (a caller does not get to say who it is) and no
#: `column` (there is one destination and it is Done; anything else is the
#: human's drag).
#: The third tool: a refinement session attaching the plan it wrote onto the
#: card it was asked to refine. Named for what it does to Dark Army, like its
#: siblings.
ATTACH_TOOL_NAME = tool_name("attach_plan")

#: One property, and the omissions are the security property — `CLOSE_TOOL`'s
#: argument, made in this verb's terms.
#:
#: **There is no `card_id`.** The daemon resolves the card from the calling
#: session — by pid at the moment of use, through `_channel_session(port)` —
#: in a two-rung ladder: the Prep card whose `refine_session_id` is the
#: caller, or failing that exactly one Prep card the caller *authored* that
#: has no plan yet (which is what makes a hand-run `/buildidea` whole: file the
#: card, then attach to it in the next breath). Everything else fails closed.
#: What that scope buys on a socket that authenticates nothing: the worst a
#: forger who wins the attach race achieves is attaching an existing Markdown
#: file *inside that card's own project* to the card its session is already
#: recorded on — a workflow gate unlocked, not a capability gained. Nothing
#: runs, nothing is typed anywhere, and the human still reads the card and
#: drags it. Strictly less than `dark_army_close_card` already tolerates. Admitting
#: a `card_id` here would delete that justification, not widen an API.
#: A session refining several cards at once names its card through the plan
#: file's `- **Card:**` header, never through this call, and the daemon lets
#: that header choose only among the cards it bound to the session itself.
#:
#: There is no `session_id` (a caller does not get to say who it is) and no
#: `column` (there is one destination and it is Backlog — the Prep column's
#: exit condition, written by the store in the same statement as the path).
ATTACH_TOOL = {
    "name": ATTACH_TOOL_NAME,
    "description": (
        "Attach the plan you have just written to the Dark Army board card this "
        "session was started to refine (or the one it filed with "
        "dark_army_add_card a moment ago). Give the plan file's path inside this "
        "project. The card moves from Prep to Backlog with the plan on it — "
        "do not also create a second card for the same plan. When this "
        "session is refining several cards at once, the plan's header line "
        "`- **Card:** <id>` says which card this plan is for."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "maxLength": 1024,
                     "description": ("The plan's path — a Markdown file "
                                     "inside this project, absolute or "
                                     "relative to the project root.")},
        },
        "required": ["path"],
    },
}

NOTHING_TOOL_NAME = tool_name("nothing_to_plan")

#: `ATTACH_TOOL`'s sibling for the refinement that finds nothing to plan, and
#: its security argument unchanged: **there is no `card_id`** and no
#: `session_id`. The daemon resolves the card from the calling session — the
#: Prep card whose `refine_session_id` is the caller, never the authored rung
#: — and fails closed on none, several or a card no longer in Prep. All it
#: writes is the reason on that card (`no_work_note`): the card stays in Prep,
#: appears in Needs you with Delete as its primary verb, and nothing runs or
#: moves. What a forger who wins the race achieves is a sentence asking the
#: person to delete the card that session is already refining.
NOTHING_TOOL = {
    "name": NOTHING_TOOL_NAME,
    "description": (
        "Report that the Dark Army board card this session was started to "
        "refine needs no work (already fixed, a duplicate, no longer wanted). "
        "Give the reason in plain words. Write no plan and attach nothing: "
        "the card stays in Prep, shows up under Needs you with Delete as its "
        "primary action, and deleting it closes this terminal. Use "
        "dark_army_attach_plan instead whenever there is work to plan."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "reason": {"type": "string", "maxLength": 1000,
                       "description": ("Why no work is needed, in plain words "
                                       "— e.g. already fixed by <commit>, or "
                                       "a duplicate of <card>.")},
        },
        "required": ["reason"],
    },
}

SPLIT_TOOL_NAME = tool_name("split_card")

#: `card_size.MAX_STAGES`, stated here because this file is copied out and
#: imports nothing from the package; a test holds the two equal.
MAX_SPLIT_STAGES = 6

#: `ATTACH_TOOL`'s security argument for a split: **no `card_id` and no
#: `session_id`**. The stage files name the whole plan (`Split from:`), and
#: the daemon acts only on the one Backlog card holding it that the calling
#: session refined or may press. The file selects, the session authorises.
#: It writes board rows and types nothing (`docs/card-size.md`).
SPLIT_TOOL = {
    "name": SPLIT_TOOL_NAME,
    "description": (
        "Split a card Dark Army called too big into ordered stages, in one "
        "call. Use it after an attach reply said the plan is too big: write "
        "one plan file per stage first, then send them all, in order. Each "
        "stage becomes a card that waits for the one before, and the big "
        "card becomes the last stage. All or nothing: a refusal changes "
        "nothing and says why."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "stages": {
                "type": "array",
                "maxItems": MAX_SPLIT_STAGES,
                "description": "Every stage, in the order they are built.",
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "maxLength": 120},
                        "summary": {"type": "string", "maxLength": 400},
                        "plan": {"type": "string",
                                 "description": "Path to the stage's plan."},
                    },
                    "required": ["title", "plan"],
                },
            },
        },
        "required": ["stages"],
    },
}

REPORT_TOOL_NAME = tool_name("attach_report")

#: One property, and the omissions are `ATTACH_TOOL`'s security property made
#: in this verb's terms.
#:
#: **There is no `card_id`.** The daemon resolves the card from the calling
#: session — by pid at the moment of use, through `_channel_session(port)` —
#: as the one open card `by_session`. What a forger who wins the attach race
#: achieves is pointing the card that session is already bound to at a
#: Markdown file inside that card's own project. Nothing runs, nothing is
#: typed anywhere, and the card stays In progress. Strictly less than
#: `dark_army_close_card` already tolerates. Admitting a `card_id` here would
#: delete that justification, not widen an API.
REPORT_TOOL = {
    "name": REPORT_TOOL_NAME,
    "description": (
        "Attach the report this scout session wrote to the Dark Army board card "
        "it is bound to (dark_army_attach_report). The report lives at "
        "scout/<YYYY-MM-DD>-<slug>/report.md in this project; give its "
        "absolute path. A report under scout/ must pass "
        "python3 .claude/skills/scout/scout_check.py or it is refused. The "
        "card stays In progress; then dark_army_close_card with the "
        "report's absolute path in the note."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "maxLength": 1024,
                     "description": ("The report's path — a Markdown file "
                                     "inside this project, normally "
                                     "scout/<YYYY-MM-DD>-<slug>/report.md; "
                                     "absolute preferred, or relative to "
                                     "the project root.")},
        },
        "required": ["path"],
    },
}

CLOSE_TOOL = {
    "name": CLOSE_TOOL_NAME,
    "description": (
        "Declare that the Dark Army board card this session was started for is "
        "finished. Use it only when the work the card names is done **and "
        "checked** — every verification you can run yourself has passed. Pass "
        "`evidence`, the path of the evidence.md you wrote beside your "
        "checks (python3 .claude/skills/buildidea/manual_check.py "
        "--evidence on it); a failing one is refused. If anything is left "
        "for a person to try by hand, flag it first. It closes the one card this session is bound "
        "to and can touch no other; the note is the single sentence somebody "
        "reading the Done column will see under your name. In a batch of "
        "cards, this closes the card Dark Army shows In progress for you; "
        "call dark_army_next_card afterwards."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "note": {"type": "string", "maxLength": 400,
                     "description": ("One sentence saying why this is "
                                     "finished — what was done and what "
                                     "checked it.")},
            "evidence": {"type": "string", "maxLength": 1024,
                         "description": ("Absolute path of the evidence.md "
                                         "you wrote at manual-check/<YYYY-MM-"
                                         "DD>-<slug>/evidence.md. Optional.")},
        },
        "required": ["note"],
    },
}


REPORT_STEP_TOOL_NAME = tool_name("report_step")

#: The closed vocabulary of `card_run_steps.py`, inlined: this file is copied
#: to `~/.dark-army/` and imports nothing from the package.
#: `test_card_run_steps.py` pins every tuple equal to its source.
RUN_STEPS = ("preflight", "verify", "audit", "integration", "security",
             "repair", "handoff")
RUN_VERDICTS = ("pass", "warn", "block", "skipped")
RUN_SKIP_REASONS = ("fast_lane", "not_triggered", "budget_spent", "other")
RUN_REPAIR_CAUSES = ("verify", "audit", "integration", "security")
RUN_MAX_ROUND = 9
RUN_MAX_FIGURE = 999

#: A build run saying a check finished, and its verdict. `CLOSE_TOOL`'s scope
#: argument: **the schema has no property that names a card** and none that
#: names a session. The daemon resolves the card from the calling session (the
#: one open card it is bound to, or for `preflight` the one Prep card it is
#: refining) and fails closed otherwise. Every property is an enum or a small
#: integer, so no sentence of the run's can reach a card; what a forger who
#: reaches the port achieves is one more mark on the card that session already
#: runs. A refusal never stops a run.
REPORT_STEP_TOOL = {
    "name": REPORT_STEP_TOOL_NAME,
    "description": (
        "Report that a step of this build run finished, so the Dark Army card "
        "this session is working on shows which way the run went. One call "
        "per verdict as it returns: preflight, verify, audit, integration or "
        "security with pass, warn, block or skipped (a skipped check names "
        "its reason); repair, with the round and the cause, for each repair "
        "round; handoff at the end, with the repair and gate-attempt counts "
        "copied from the run's own record. Only the listed words are "
        "accepted. If this is refused or fails, carry on: a missing report "
        "never stops a run, so never retry it."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "step": {"type": "string", "enum": list(RUN_STEPS),
                     "description": "Which step finished."},
            "verdict": {"type": "string", "enum": list(RUN_VERDICTS),
                        "description": ("pass, warn or block, or skipped. "
                                        "Not used by repair.")},
            "round": {"type": "integer", "minimum": 1,
                      "maximum": RUN_MAX_ROUND,
                      "description": ("The repair round (required for "
                                      "repair); optionally the cycle of a "
                                      "verify or an audit.")},
            "cause": {"type": "string", "enum": list(RUN_REPAIR_CAUSES),
                      "description": "What the repair answers. Repair only."},
            "reason": {"type": "string", "enum": list(RUN_SKIP_REASONS),
                       "description": "Why a check was skipped."},
            "repairs": {"type": "integer", "minimum": 0,
                        "maximum": RUN_MAX_FIGURE,
                        "description": "Handoff only: TALLY's repairs."},
            "gate_attempts": {"type": "integer", "minimum": 0,
                              "maximum": RUN_MAX_FIGURE,
                              "description": "Handoff only: TALLY's gate_attempts."},
        },
        "required": ["step"],
    },
}


#: The fourth tool: the same session as `dark_army_close_card`, saying the opposite
#: thing about the same card. Named for what it does to Dark Army, like its siblings.
MANUAL_TOOL_NAME = tool_name("needs_manual_check")

#: Two properties — the steps, and the optional `path` of the check file the
#: session wrote under the project's `manual-check/` folder, which the daemon
#: re-validates (inside the card's root, in that folder, passing
#: `manual_check.check`) — and the omissions are `CLOSE_TOOL`'s security
#: property made in this verb's terms — with strictly less to buy back.
#:
#: **There is no `card_id`.** The daemon resolves the card from the calling
#: session, through `_channel_session(port)`, and refuses everything else: no
#: attribution, no card, more than one open card, or more than one Done card
#: that session closed when it has no open one.
#: What a forger who reaches this port achieves is a badge and a paragraph of
#: steps on a card that session is *already executing* — no column moves, no
#: session starts, nothing is typed anywhere, and a person clears it with one
#: press. That is less than `dark_army_close_card` already tolerates and less than
#: `dark_army_add_card` does. Admitting a `card_id` would delete the justification
#: rather than widen an API: it would turn a socket anything on the machine can
#: write to into a way to hang a chore on arbitrary work.
#:
#: There is no `session_id` (a caller does not get to say who it is) and no way
#: to *clear* the flag — that is a person's press, and a verb an agent could
#: use to unflag its own work would make the badge meaningless.
MANUAL_TOOL = {
    "name": MANUAL_TOOL_NAME,
    "description": (
        "Say that the work on this session's Dark Army board card is finished but "
        "something is left for a person to check by hand, and give them the "
        "steps. First write the check file at "
        "manual-check/<YYYY-MM-DD>-<slug>/check.md and run "
        "python3 .claude/skills/buildidea/manual_check.py on it; call this with the "
        "steps and that file's path, then call dark_army_close_card: a card "
        "with an open check goes to Done, and the check waits in the Checks "
        "section until a person records Passed or Failed. Write the steps as a "
        "numbered list a non-developer could follow - what to open, what to "
        "press, what they should see - and end with one line saying why no "
        "tool could do it, beginning with feel:, device:, judgement:, "
        "outside: or no-driver: (the last says what you tried). If you can "
        "check it in code instead, or drive it with a tool, do that and do "
        "not call this."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "steps": {"type": "string", "maxLength": 1000,
                      "description": ("The numbered steps, then one line "
                                      "beginning 'Why not automated:'. Plain "
                                      "words, one action per line, naming the "
                                      "surface and what should happen.")},
            "path": {"type": "string", "maxLength": 1024,
                     "description": ("Absolute path of the check file you "
                                     "wrote at manual-check/<YYYY-MM-DD>-"
                                     "<slug>/check.md, checked with python3 "
                                     ".claude/skills/buildidea/manual_check.py.")},
        },
        "required": ["steps"],
    },
}


#: The sixth tool: park a one-way question on this session's own card. Named
#: for what it does to Dark Army, like its siblings.
DECISION_TOOL_NAME = tool_name("needs_decision")

#: The question, its explanation and the choices, and `MANUAL_TOOL`'s omissions in this verb's
#: terms. **There is no `card_id`**: the daemon resolves the card from the
#: calling session and refuses anything else, so what a forger who reaches
#: the port achieves is a marker and a paragraph on a card that session is
#: already executing — no column moves, nothing is typed anywhere. **There is
#: no way to answer**: the answer is a person's, on the Mac panel or the
#: paired phone (`board_decision_answer`, a desk verb the session token and
#: the helper bot cannot send).
DECISION_TOOL = {
    "name": DECISION_TOOL_NAME,
    "description": (
        "Stop and ask a question about this session's Dark Army board card: a "
        "choice that is expensive to undo (a stored data shape, a public "
        "contract, deleting user data) which the plan and the card do not "
        "answer, or a routine one you cannot settle. The card shows DECISION "
        "NEEDED on the Mac and the phone and cannot be started or closed "
        "until it is answered; the answer is sent to this session if it is "
        "still open and opens the card's next start. Ask one short question, "
        "put the explanation in detail and give the choices as choices, "
        "recommended first (not as a list in the text): the person answers "
        "with one press. Then stop without closing "
        "the card, ending on one short line that asks nothing else. A "
        "question goes to the person unless you set mark to \"routine\", "
        "which lets a Lead Agent or the Chief Agent answer it instead. "
        "Routine means: cheap to change later, spends no money, deletes and "
        "publishes nothing, touches no security, secret or permission, and "
        "changes nothing the person asked for. When in doubt, leave the mark "
        "off. A request to raise a test limit is refused: take other tests "
        "out instead."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "question": {"type": "string", "maxLength": 1000,
                         "description": ("One question, plain words. At most "
                                         "140 characters when choices are "
                                         "given.")},
            "detail": {"type": "string",
                       "description": ("A longer explanation, kept behind "
                                       "the question.")},
            "choices": {
                "type": "array", "minItems": 2, "maxItems": 4,
                "description": ("Recommended first; say in detail what "
                                "cannot be undone."),
                "items": {
                    "type": "object",
                    "properties": {
                        "label": {"type": "string", "maxLength": 40},
                        "detail": {"type": "string", "maxLength": 90},
                    },
                    "required": ["label"],
                },
            },
            "mark": {"type": "string", "enum": ["routine"],
                     "description": ("Only for a routine question, as "
                                     "defined above. Omit when in doubt.")},
        },
        "required": ["question"],
    },
}


#: What the choices of a decision may hold (`_decision_text`), and the
#: card's own cap on the whole text (`board.MAX_DECISION_CHARS`).
DECISION_QUESTION_CHARS = 140
DECISION_LABEL_CHARS = 40
DECISION_DETAIL_CHARS = 90
DECISION_TEXT_CHARS = 1000

DECISION_SEND_CHOICES = (
    "Nothing was stored. Your question lists its options in the text: send "
    "them as choices (a label of up to 40 characters and a detail of up to 90, "
    "recommended first), with a short question and the explanation in detail. "
    "If there really are no choices to give, send the question again as it is.")

_DECISION_NUMBER_RE = re.compile(r"\(([0-9]+)\)")
_DECISION_RECOMMENDED_RE = re.compile(
    r"\(recommended(?:\)|[;,][^()]*\))", re.IGNORECASE)
#: A name the reader would otherwise part in two, or take a full stop off.
_DECISION_NAME_SPLITS_RE = re.compile(r": | [-\u2013] |[.!?] |[^\s.]\.$")


def _decision_part(words) -> str:
    """One part as one line, with no hidden characters and no number that
    reads as a list mark."""
    text = " ".join(str(words or "").split())
    text = "".join(c for c in text
                   if unicodedata.category(c) not in ("Cc", "Cf"))
    return _DECISION_NUMBER_RE.sub(r"\1", text)


def _lists_options(text: str) -> bool:
    """Whether the text spells out options that could have been choices."""
    numbered = "(1)" in text and "(2)" in text
    lines = (re.search(r"(?m)^\s*1\.\s", text)
             and re.search(r"(?m)^\s*2\.\s", text))
    lettered = (re.search(r"(?<![\w(])A\)", text)
                and re.search(r"(?<![\w(])B\)", text))
    return bool(numbered or lines or lettered
                or re.search(r"(?i)\boptions\s*:", text))


def _decision_text(question, detail, choices) -> tuple:
    """`(text, problem)`: the question, its explanation and its choices in the
    one form `decision_choices.read` reads back. A part over its length or a
    whole that would not fit is refused, never cut: a cut could drop a
    choice."""
    def fail(words):
        return "", words

    def over(part, got, limit):
        return fail(f"the {part} is {got} characters and may be at most "
                    f"{limit}")

    if not isinstance(choices, list) or not 2 <= len(choices) <= 4:
        return fail("give 2 to 4 choices")
    asked = _decision_part(
        _DECISION_RECOMMENDED_RE.sub("recommended", str(question or "")))
    if not asked:
        return fail("a decision needs its question")
    if len(asked) > DECISION_QUESTION_CHARS:
        return over("question", len(asked), DECISION_QUESTION_CHARS)
    more = _decision_part(
        _DECISION_RECOMMENDED_RE.sub("recommended", str(detail or "")))
    items, marked = [], []
    for i, choice in enumerate(choices):
        if not isinstance(choice, dict):
            return fail("each choice is a label and a detail")
        label = str(choice.get("label") or "")
        if _DECISION_RECOMMENDED_RE.search(label):
            marked.append(i)
            label = _DECISION_RECOMMENDED_RE.sub(" ", label)
        # The reader parts a name from its explanation at " \u2014 ".
        label = _decision_part(label).replace(" \u2014 ", " \u2013 ")
        why = _decision_part(_DECISION_RECOMMENDED_RE.sub(
            "recommended", str(choice.get("detail") or "")))
        if not label:
            return fail(f"choice {i + 1} needs a label")
        if len(label) > DECISION_LABEL_CHARS:
            return over(f"label of choice {i + 1}", len(label),
                        DECISION_LABEL_CHARS)
        if len(why) > DECISION_DETAIL_CHARS:
            return over(f"detail of choice {i + 1}", len(why),
                        DECISION_DETAIL_CHARS)
        items.append((label, why))
    if len(marked) > 1:
        return fail("mark only one choice as recommended")
    if len({label.casefold() for label, _why in items}) != len(items):
        return fail("two choices have the same label")
    if marked:
        items.insert(0, items.pop(marked[0]))
    lines = []
    for number, (label, why) in enumerate(items, 1):
        line = f"({number}) {label}"
        if number == 1:
            line += " (recommended)"
        if why:
            line += f" \u2014 {why}"
        elif _DECISION_NAME_SPLITS_RE.search(label):
            # A trailing dash: the reader keeps the whole name.
            line += " \u2014"
        lines.append(line)
    text = "\n\n".join(p for p in (asked, more, "\n".join(lines)) if p)
    if len(text) >= DECISION_TEXT_CHARS:
        return over("whole question with its choices", len(text),
                    DECISION_TEXT_CHARS - 1)
    return text, ""


#: The fifth tool: write one answer onto the card Dark Army just asked about.
#: Named for what it does to Dark Army, like its siblings.
ANSWER_TOOL_NAME = tool_name("answer_card")

#: One property, and the omissions are `CLOSE_TOOL`'s security property made
#: in this verb's terms.
#:
#: **There is no `card_id`.** The daemon resolves the card from the calling
#: session — a consult ledger entry whose bound session is the caller, or
#: exactly one card `by_session` names — and refuses anything else. Admitting
#: an id would let an unauthenticated socket write "the assistant's answer"
#: onto arbitrary cards. There is no `session_id` (a caller does not get to
#: say who it is). Use only when Dark Army delivered a question about this card;
#: writes one message; changes nothing else.
ANSWER_TOOL = {
    "name": ANSWER_TOOL_NAME,
    "description": (
        "Write one answer onto the Dark Army board card Dark Army just asked you about. "
        "Use this only when Dark Army delivered a question about that card. It "
        "writes one message onto the card's thread and changes nothing "
        "else — it does not start the work, close the card, or edit files."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "answer": {"type": "string", "maxLength": 4000,
                       "description": ("The answer to the question Dark Army "
                                       "asked about this card.")},
        },
        "required": ["answer"],
    },
}


#: The goal thread's two tools: post on the goal's thread and read it back.
#: Named for what they do to Dark Army, like their siblings.
GOAL_POST_TOOL_NAME = tool_name("goal_post")
GOAL_READ_TOOL_NAME = tool_name("goal_read")

#: **The scoping is the whole security property, and it is an omission.**
#: There is no `card_id`, no `session_id` and no `goal_id` in either schema.
#: The daemon resolves the caller's session from the port, then the one goal
#: whose card (or whose child card) that session is working, and refuses
#: anything else, so a card can only ever post on its own goal's thread and
#: only name a card of that goal. The post's text is never typed anywhere:
#: naming a card makes Dark Army type one fixed line of its own into that
#: card's session, behind the same guards a person's message to a card is
#: checked for.
#:
#: What a forger who wins the attach race gains is at most
#: `goal_thread.WAKES_PER_HOUR` fixed lines per card of a goal the displaced
#: session already works in, and prose on that goal's thread. Claude only:
#: posting can type into another session, and Codex's list is narrow about
#: typing (`docs/channel-tools.md`).
GOAL_POST_TOOL = {
    "name": GOAL_POST_TOOL_NAME,
    "description": (
        "Post one message on your goal's thread. Name another card of your "
        "goal with @<its 8-character card id>, @<its agent's name> or @pilot "
        "to wake it; write fyi before a name to only tell it. The reply says "
        "who was woken."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "text": {"type": "string", "maxLength": 2000,
                     "description": ("What to say to the goal's cards. It is "
                                     "kept on the goal's thread, never typed "
                                     "into anyone's terminal.")},
        },
        "required": ["text"],
    },
}
GOAL_READ_TOOL = {
    "name": GOAL_READ_TOOL_NAME,
    "description": ("Read the last 20 posts on your goal's thread and the "
                    "names you can use."),
    "inputSchema": {"type": "object", "properties": {}},
}


#: The sixth and seventh tools: this project's own notes — the questions
#: somebody has answered about what it is for, who uses it and what it must
#: never do. Named for what they do to Dark Army, like their siblings.
KNOWLEDGE_READ_TOOL_NAME = tool_name("knowledge_read")
KNOWLEDGE_WRITE_TOOL_NAME = tool_name("knowledge_write")

#: **The scoping is the whole security property, and it is an omission.**
#: There is no `project`, no `root`, no `session_id` and no "all projects"
#: mode in either schema. The daemon resolves the project from the calling
#: session by pid at the moment of use (`_session_place`, then membership in
#: `_known_project_roots()`), and refuses a request it cannot place.
#:
#: What a forger who wins the attach race gains is reading and overwriting the
#: notes of the project whose session it displaced — a project it already has
#: a session inside. Nothing runs, nothing is typed, no card is created or
#: moved, no file outside `board.db` is written, and no other project's rows
#: are reachable. That is strictly less than `dark_army_add_card` already tolerates,
#: which puts a row on a human's board. The cost is misleading prose in one
#: project's notes, bounded by the clamps and by
#: `knowledge_store.MAX_ENTRIES_PER_ROOT`, and every row records the author
#: session so a person can see who wrote it.
#:
#: The read takes no arguments at all: an empty properties object, because
#: there is nothing a caller could usefully say that would not also be a way
#: of naming somebody else's project.
KNOWLEDGE_READ_TOOL = {
    "name": KNOWLEDGE_READ_TOOL_NAME,
    "description": (
        "Read this project's stored knowledge notes from Dark Army - the questions "
        "somebody has already answered about what this project is for, who "
        "uses it, what it must never do, and how success is judged. Takes no "
        "arguments: it always returns this project's notes and can never "
        "reach another project's. Read these before asking a person "
        "something the project has already answered."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {},
    },
}

#: Three properties and the same omissions. `key` is the catalogue's question
#: id and is normalised at the store; writing a key that is already there
#: replaces its answer, which is the only way to correct one — there is no
#: delete verb and no way to remove a note from here.
KNOWLEDGE_WRITE_TOOL = {
    "name": KNOWLEDGE_WRITE_TOOL_NAME,
    "description": (
        "File one answer into this project's knowledge notes. Use the "
        "question key from .claude/skills/knowledge/questions.md and the "
        "question's own wording, and keep the answer short - it is stored at "
        "4000 characters and anything past that is dropped without warning. "
        "It always writes into the project this session is working in and can "
        "never reach another project's notes. Writing the same key again "
        "replaces that answer; nothing else changes, nothing runs, and no "
        "card is created or moved."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "key": {"type": "string", "maxLength": 64,
                    "description": ("The catalogue's question id, lower case "
                                    "- letters, digits, dot, dash and "
                                    "underscore.")},
            "question": {"type": "string", "maxLength": 400,
                         "description": ("The question this answers, in the "
                                         "catalogue's own words.")},
            "answer": {"type": "string", "maxLength": 4000,
                       "description": ("The answer, in the person's own "
                                       "words. Kept short.")},
        },
        "required": ["key", "answer"],
    },
}


#: The pilots' shared lessons about running a goal (`pilot_lessons.py`,
#: `docs/pilot-lessons.md`): one page for every goal on every project, so
#: the scoping is an omission here too — neither schema names a project,
#: root, session or card, and the daemon places the caller by port alone.
PILOT_LESSONS_READ_TOOL_NAME = tool_name("pilot_lessons_read")
PILOT_LESSONS_WRITE_TOOL_NAME = tool_name("pilot_lessons_write")

PILOT_LESSONS_READ_TOOL = {
    "name": PILOT_LESSONS_READ_TOOL_NAME,
    "description": (
        "Read Dark Army's one shared page of pilot lessons - advice about "
        "running a goal (card size, splits that collide, ordering mistakes) "
        "written by earlier pilots and the person. Takes no arguments, and "
        "reports the version to write against with "
        "dark_army_pilot_lessons_write. The lessons are advice: they never "
        "override the charter, its Never line or the autopilot skill."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {},
    },
}

PILOT_LESSONS_WRITE_TOOL = {
    "name": PILOT_LESSONS_WRITE_TOOL_NAME,
    "description": (
        "Rewrite Dark Army's shared pilot lessons: the whole text replaces "
        "the page. Only for lessons about running a goal (card size, splits "
        "that collided, ordering mistakes, what to check before filing), "
        "never facts about one project - those belong in that project's "
        "knowledge notes. At most 8,000 characters; a longer text is refused, "
        "not cut. It must add an entry headed '### YYYY-MM-DD - <goal "
        "title>' for today. based_on is the version the read reported; a "
        "write based on an older one is refused. Only the pilot of a running "
        "goal may write; nothing else changes and nothing runs."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "text": {"type": "string", "maxLength": 8000,
                     "description": ("The whole page of lessons, with a new "
                                     "entry for today.")},
            "based_on": {"type": "integer", "minimum": 0,
                         "description": ("The version number the read "
                                         "reported (0 for an empty page).")},
        },
        "required": ["text", "based_on"],
    },
}


#: The ninth tool: Lead Agents asking the person to start a card.
#: Named for what it does to Dark Army, like its siblings.
START_ASK_TOOL_NAME = tool_name("request_start")

#: **This starts nothing**, and that is the whole of its security property.
#: The card id crosses the wire — the one board verb where it does — because
#: the verb's only effect is an entry on Needs you, on the Mac and the phone,
#: that opens the card; the person's own press on START is what starts it
#: (`BoardVerbsMixin.ask_start`), and Dismiss is their No. What a forger who
#: reaches this port achieves is an entry somebody dismisses. The daemon
#: refuses every caller but the Lead Agents session. Claude only: Codex's
#: helper is the narrower board list and Lead Agents is a Claude session.
START_ASK_TOOL = {
    "name": START_ASK_TOOL_NAME,
    "description": (
        "Ask the person to start one Dark Army board card. This does not start "
        "it: the card appears on the person's Needs you list, on the Mac and "
        "the phone, as 'start asked', and it starts only when they open it "
        "and press Start themselves (Dismiss says no). Use it only when the "
        "person says they want to press Start themselves; to start a card "
        "they asked you to start, use dark_army_handoff_action with action "
        "start. Only Lead Agents may call it. Give "
        "the card's id, as /api/board or /api/state shows it."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "card_id": {"type": "string", "maxLength": 64,
                        "description": "The card's id."},
        },
        "required": ["card_id"],
    },
}


#: Proposing a Settings switch: Lead Agents asking the person to turn one
#: of six harmless on/off switches on or off. Named for what it does to Dark
#: Army, like its siblings.
PROPOSE_SETTING_TOOL_NAME = tool_name("propose_setting")

#: **This changes nothing.** The schema has **no enum** on `setting`, so the
#: refusal in words is the daemon's and reachable: the closed list lives in
#: `setting_asks.PROPOSABLE`, checked there, never here. What a forger who
#: reaches this port achieves is one line on Needs you that the person
#: dismisses; the change happens only when they press Apply in the panel.
#: Claude only: Lead Agents is a Claude session.
PROPOSE_SETTING_TOOL = {
    "name": PROPOSE_SETTING_TOOL_NAME,
    "description": (
        "Propose turning one Dark Army setting on or off. It changes "
        "nothing: the person sees one sentence on Needs you on the Mac and "
        "presses Apply. Only the Chief Agent and Lead Agents may call it, "
        "only for the six settings GET /api/settings-list marks 'may "
        "propose'. Safety switches are refused. A change the person asked "
        "for is not proposed: the Chief Agent hands it to a Lead, who "
        "presses the row with dark_army_handoff_action."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "setting": {"type": "string", "maxLength": 64,
                        "description": "The setting's id from the 'may "
                                       "propose' mark."},
            "on": {"type": "boolean",
                   "description": "True to turn it on, false to turn it off."},
        },
        "required": ["setting", "on"],
    },
}

#: Opening Settings at one row, when the person asks where a setting lives.
OPEN_SETTING_TOOL_NAME = tool_name("open_setting")

#: **This only navigates.** The row id crosses the wire and the daemon checks
#: it against the published Settings list; the panel opens the window and
#: flashes the row only when the person is reading Lead Agents on the Mac.
OPEN_SETTING_TOOL = {
    "name": OPEN_SETTING_TOOL_NAME,
    "description": (
        "Open Dark Army's Settings window on the Mac at one row, when the "
        "person asks where a setting lives. It changes nothing. Give the row "
        "id in brackets from GET /api/settings-list. Only the Chief Agent "
        "and Lead Agents may call it."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "row": {"type": "string", "maxLength": 160,
                    "description": "The row id in brackets."},
        },
        "required": ["row"],
    },
}


#: The Chief Agent's own three verbs (`daemon_chief.ChiefMixin`). Named for
#: what they do to Dark Army, like their siblings.
START_CARD_TOOL_NAME = tool_name("start_card")
DELEGATE_TOOL_NAME = tool_name("delegate")
REVIEW_MERGE_TOOL_NAME = tool_name("review_merge")
DONE_CARD_TOOL_NAME = tool_name("done_card")
QUEUE_ASK_TOOL_NAME = tool_name("queue_ask")

#: **This starts a card**, and only the Chief Agent may call it: the
#: person opened him and delegates through him, so his call is their
#: standing gesture. The start is the ordinary `dispatch_card` with every
#: guard, the lock and the kill switch; any other caller is refused at the
#: daemon, which resolves the caller from the port, never from the message.
START_CARD_TOOL = {
    "name": START_CARD_TOOL_NAME,
    "description": (
        "Start one Dark Army board card now, as the person's Start press "
        "would: every guard still applies (the kill switch, the parallel "
        "limit, a plan for Prep cards). Only the Chief Agent may call it. "
        "Give the card's id, as /api/board or /api/state shows it. A Prep "
        "card with an empty plan_path (a briefing says 'no plan yet') is "
        "refused: plan it first through Lead Agents (/buildidea), and "
        "start it when a briefing says 'Plan attached'."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "card_id": {"type": "string", "maxLength": 64,
                        "description": "The card's id."},
        },
        "required": ["card_id"],
    },
}

CHANGE_WAITS_TOOL_NAME = tool_name("change_waits")

#: **This edits one card's Waits on list**, and only the Chief Agent may call
#: it, on the person's word quoted (`daemon_chief_waits.py`).
CHANGE_WAITS_TOOL = {
    "name": CHANGE_WAITS_TOOL_NAME,
    "description": (
        "Change what one Dark Army board card waits on, on the person's word: "
        "add the cards named, remove the cards named, leave the rest. All or "
        "nothing: one wrong name, a loop, another project, a ninth card or a "
        "card In progress or in Done refuses the whole call. It starts "
        "and queues nothing. Only the Chief Agent may call it."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "card_id": {"type": "string", "maxLength": 64,
                        "description": "The id of the card whose list "
                                       "changes."},
            "add": {"type": "array", "maxItems": 8,
                    "items": {"type": "string", "maxLength": 200},
                    "description": "Cards to wait on, by id or exact title."},
            "remove": {"type": "array", "maxItems": 8,
                       "items": {"type": "string", "maxLength": 200},
                       "description": "Cards to stop waiting on, by id or "
                                      "exact title."},
            "persons_word": {"type": "string", "maxLength": 300,
                             "description": "The person's words that asked "
                                            "for the change, quoted."},
        },
        "required": ["card_id", "persons_word"],
    },
}

CANCEL_CARD_TOOL_NAME = tool_name("cancel_card")

#: **This calls a card off**, and only the Chief Agent may call it, on the
#: person's word quoted: out of the queue, or its run stopped, back in Prep,
#: nothing merged (`daemon_chief_cancel.py`).
CANCEL_CARD_TOOL = {
    "name": CANCEL_CARD_TOOL_NAME,
    "description": (
        "Cancel one Dark Army board card on the person's word: out of the "
        "start queue, or its agent stopped, or a finished unmerged card out "
        "of the merge line. It goes back to Prep; nothing is merged and its "
        "branch and folder are kept. Refused for a merged or merging card, a "
        "running goal and a card sharing its agent with others. Only the "
        "Chief Agent may call it."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "card_id": {"type": "string", "maxLength": 64,
                        "description": "The card's id."},
            "persons_word": {"type": "string", "maxLength": 300,
                             "description": "The person's words that asked "
                                            "for the cancel, quoted."},
        },
        "required": ["card_id", "persons_word"],
    },
}

#: **The Chief Agent's /waiting.** One field, the action: Dark Army draws the
#: list from the queue and reads the person's own typed reply from the chat,
#: so there is no field in which a model could put an answer.
WAITING_TOOL_NAME = "dark_army_waiting"
WAITING_TOOL = {
    "name": WAITING_TOOL_NAME,
    "description": (
        "The person's question queue, in this chat. The Chief Agent's alone. "
        "'show' returns the open questions, each with a number that stays its "
        "own; 'more' the next ones. After the person replies in any words, "
        "call 'answer': Dark Army reads their own typed line and answers the "
        "queue, or asks one short question back. A risky answer may wait for "
        "one press on the Mac or iPhone; Dark Army says so. Print the list, "
        "and the answer's text, exactly as returned, add nothing and end your "
        "turn. Never steer them to a code. Never answer, suggest or reword "
        "for them, and never name a code yourself."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["show", "more", "answer"]},
        },
        "required": ["action"],
    },
}

#: **This hands one message down**: to Lead Agents' main conversation
#: or to Support Agents, as that conversation's own person. Only the Chief
#: Agent may call it; the answer comes back to him in a briefing.
#: The longest message `dark_army_delegate` takes: what fits a delegate's
#: terminal beside Dark Army's own lines (`chief.message_room`, kept at or
#: above this by `test_chief_delegate_balance.py`).
DELEGATE_MESSAGE_CHARS = 1640

DELEGATE_TOOL = {
    "name": DELEGATE_TOOL_NAME,
    "description": (
        "Hand one piece of work to Lead Agents ('mission', on Claude), "
        "Support Agents ('support', on the local model) or the Scout Agent ('scout': "
        "what he read, found or should read; one tab, no cards), or give the "
        "Delivery Agent ('delivery') a question about how work flows, or its "
        "answer: there is one, never cleared. It goes to a free "
        "tab, cleared first when it holds an earlier conversation; when "
        "every Lead Agents tab is busy and fewer than four are open, Dark "
        "Army opens one more and delivers it once it is up. The message "
        "arrives as the person's own words, prefixed as coming from you; "
        "its answer, or its question for the person, comes back to you in a "
        "Dark Army briefing naming the tab by its name (Alpha, Bravo, "
        "Charlie, Delta). Give `tab` (that name, its id, or 'main') "
        "to reach that conversation — how you pass the "
        "person's answer back to a delegate that asked. A named tab that is "
        "busy holds the message in its line and gets it the moment it "
        "finishes, so send it now rather than later. Without `tab`, a Lead "
        "whose turn is over counts as free even while it watches something "
        "in the background (it is typed to as it is, never cleared); when "
        "every Lead is busy and four are open, the message joins the "
        "shortest line and whichever Lead is free first takes it, and you "
        "get one \u21c4 line naming both. The result ends with each Lead's "
        "state (free, working, waiting lines), so pick the next one on it. "
        "`cards` names every card you hand over (ids from the board; [] for "
        "none): the Lead may press those, and cards it files for the work, "
        "until each is merged, removed or taken back, and no other. "
        "`takes_back` takes cards back (ids, or [\"all\"] with `tab`). "
        "A Lead holds at most 24 cards: a hand-off that would let one go is "
        "refused whole, naming those and who has room. "
        "Set `replaces` (with `tab`) when the person changed their mind: your "
        "hand-offs still waiting for that tab are taken back and listed to "
        "you, and this one reaches it at its next step, mid-turn, never over "
        "a permission prompt or a question. "
        "A message holds at most 1640 characters (Dark Army's own lines "
        "fill the rest of the 2000 a terminal takes): a longer one is "
        "refused whole with the real limit, never cut or dropped, so split "
        "it or file it as a card. A queued question stays until answered: "
        "give answers_question when this message carries the person's "
        "answer, or yours to a question marked 'Yours until'. To the "
        "person, name a "
        "tab only by its name, never by an id. Only the Chief "
        "Agent may call it."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "target": {"type": "string",
                       "enum": ["mission", "support", "delivery", "scout"],
                       "description": "Who does the work."},
            "message": {"type": "string",
                        "maxLength": DELEGATE_MESSAGE_CHARS,
                        "description": "What to do, in plain words; at most "
                                       "1640 characters."},
            "tab": {"type": "string", "maxLength": 32,
                    "description": "Optional: the tab to continue (its name "
                                   "from a briefing, e.g. 'Bravo', its id, "
                                   "or 'main')."},
            "answers_question": {
                "type": "string", "maxLength": 600,
                "description": "Only when this message carries the person's "
                               "answer, or yours to a question marked 'Yours "
                               "until': the question's first words. That "
                               "one question leaves the queue."},
            "new_job": {
                "type": "boolean",
                "description": "true when the message starts a new job for "
                               "the named tab: it starts a fresh conversation "
                               "and keeps its cards. false for more of the "
                               "same job, a follow-up or the person's answer. "
                               "Without `tab` every message is a new job."},
            "cards": {"type": "array", "maxItems": 12,
                      "items": {"type": "string", "maxLength": 64},
                      "description": "The cards handed over: full ids, or "
                                     "at least 8 characters. [] for none."},
            "takes_back": {"type": "array", "maxItems": 12,
                           "items": {"type": "string", "maxLength": 64},
                           "description": "Cards taken back: ids, or "
                                          "[\"all\"] with tab."},
            "replaces": {"type": "boolean",
                         "description": "Optional: this replaces your earlier "
                                        "hand-offs to that tab. Needs "
                                        "`tab`."},
        },
        "required": ["target", "message", "cards", "new_job"],
    },
}

#: `chief.OPTION_CHARS`, restated: this file is copied out alone and imports
#: nothing of Dark Army's (`test_queue_option_text.py` pins the two).
QUEUE_OPTION_CHARS = 400


def _bounded_option(value) -> str:
    """One past the bound, so the daemon refuses rather than cutting without
    a word. White space is joined first, as the daemon measures it; a cut
    ending on a space takes one more, or the daemon would strip it back to
    the bound."""
    text = " ".join(str(value or "").split())
    cut = text[:QUEUE_OPTION_CHARS + 1]
    return text[:QUEUE_OPTION_CHARS + 2] if cut.endswith(" ") else cut


#: **This files one question in the person's queue**, and only the Chief
#: Agent may call it: a real decision goes here, never in a pop-up, and
#: never a "what next". It writes one item to Dark Army's own list and
#: types nothing; the daemon resolves the caller from the port, never from the message.
QUEUE_ASK_TOOL = {
    "name": QUEUE_ASK_TOOL_NAME,
    "description": (
        "File one question in the person's question queue, only when they "
        "must decide: a STOP, a conflict or failed check, a question a card "
        "or delegate cannot settle, or spending, deleting or publishing "
        "(lane 'risky'). Also file, with 'ready', something the person asked "
        "for that is finished and waits on their pick: a 'design' (with its "
        "https link) or a 'plan' (card_id). A ready 'merge' (a Done card_id) "
        "is only for a card the person asked to see before it merges, with "
        "their words in persons_word; whether to merge is otherwise yours to "
        "decide, never a question. A higher test limit is refused: only when "
        "the person asked for one, file the ask-raise line with card_id "
        "'test-limits' and their words in persons_word. Each is accepted once. Your "
        "recommendation first. Never file next steps "
        "or a stand-by offer: put those in your reply; a 'next' filing is "
        "refused. The answer comes back typed into your chat; never ask it "
        "again, and never open a pop-up with AskUserQuestion, which is "
        "denied to you. Related questions the person should answer in one "
        "go (up to four) go in ONE call: give 'questions' instead of "
        "'question', each with a short header and 2 to 4 options. Give "
        "exactly one of 'question' or 'questions'. Keep each option, its "
        "explanation included, to 400 characters. A line starting "
        "\U0001f4a4 means the person put a question off: do not ask it "
        "again. A question marked 'Yours until' is still with you, not in "
        "their queue: give 'pass_on' (its first words) alone to pass it on."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "question": {"type": "string", "maxLength": 600,
                         "description": "The question, in plain words."},
            "questions": {
                "type": "array", "minItems": 1, "maxItems": 4,
                "description": ("Up to four related questions answered "
                                "together, instead of 'question'."),
                "items": {
                    "type": "object",
                    "properties": {
                        "question": {"type": "string", "maxLength": 600},
                        "header": {"type": "string", "maxLength": 12,
                                   "description": "A short heading."},
                        "options": {
                            "type": "array", "minItems": 2, "maxItems": 4,
                            "items": {
                                "type": "object",
                                "properties": {
                                    "label": {"type": "string",
                                              "maxLength": QUEUE_OPTION_CHARS},
                                    "detail": {"type": "string",
                                               "maxLength": QUEUE_OPTION_CHARS},
                                },
                                "required": ["label"],
                            },
                        },
                    },
                    "required": ["question", "options"],
                },
            },
            "options": {
                "type": "array", "maxItems": 4,
                "description": "The choices, your recommendation first.",
                "items": {
                    "type": "object",
                    "properties": {
                        "label": {"type": "string", "maxLength": QUEUE_OPTION_CHARS},
                        "detail": {"type": "string", "maxLength": QUEUE_OPTION_CHARS},
                    },
                    "required": ["label"],
                },
            },
            "pass_on": {"type": "string", "maxLength": 600,
                        "description": "Alone: the first words of a "
                                       "question marked 'Yours until', to "
                                       "pass it to the person."},
            "lane": {"type": "string", "enum": ["blocking", "risky"],
                     "description": "Default 'blocking'."},
            "about": {"type": "string", "maxLength": 200,
                      "description": "One sentence of context."},
            "ready": {"type": "string", "enum": ["design", "plan", "merge"],
                      "description": "What is finished and waits on their "
                                     "pick."},
            "link": {"type": "string", "maxLength": 500,
                     "description": "An https link the person can open."},
            "card_id": {"type": "string", "maxLength": 64,
                        "description": "The card it is about. On a question "
                                       "sent to you for a card, naming it "
                                       "hands it to the person."},
            "persons_word": {
                "type": "string", "maxLength": 300,
                "description": ("With ready 'merge': the person's own words "
                                "asking to see this card first. With "
                                "'test-limits': their words asking for the "
                                "raise.")},
        },
    },
}

#: **This presses Review & merge** on one finished card; the Chief Agent or
#: Lead Agents may call it, and need nobody's word. It is the ordinary
#: `review_merge_card`: one Claude helper reviews the card's branch, repairs
#: it and merges on `VERDICT: SHIP`; a STOP, a conflict or a failed check
#: stays the person's. The daemon resolves the caller from the port.
REVIEW_MERGE_TOOL = {
    "name": REVIEW_MERGE_TOOL_NAME,
    "description": (
        "Press Review & merge on one finished Dark Army board card, as the "
        "person's press would: a Claude helper reviews the card's branch, "
        "fixes what it finds and merges when its verdict is SHIP. Every "
        "guard still applies, and presses on one project wait their turn "
        "in its line, one card at a time (in Dark Army's own checkout two "
        "unrelated cards are reviewed side by side, and all that are ready "
        "land together by themselves, on one run of the tests). The Chief Agent or Lead Agents "
        "may call it, and need nobody's word: a Lead presses it on a finished "
        "card it follows or was handed, or that the person names in its tab, "
        "unless told to hold it. A STOP, a conflict or a failed check stays "
        "the person's. Each step reaches the Chief Agent in his briefings. "
        "Give the card's id — or, in Dark Army's own checkout, card_ids: two "
        "to four finished cards of one project that change the same code, "
        "combined and reviewed by one helper (never needed for unrelated "
        "ones: press each). Give one of the "
        "two, never both."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "card_id": {"type": "string", "maxLength": 64,
                        "description": "The card's id, to press one card."},
            "card_ids": {"type": "array", "maxItems": 4,
                         "items": {"type": "string", "maxLength": 64},
                         "description": ("Two to four card ids, first to "
                                         "last, to review and merge as one.")},
            "reason": {"type": "string", "maxLength": 300,
                       "description": ("Why these cards are joined; it is "
                                       "written on each card.")},
        },
    },
}

#: **This is the person's Done press on a named card**, for Lead Agents
#: carrying a hand-off of the Chief Agent's: the ordinary `update_card` move
#: to Done, with the note (and a check still to do by hand) left on the
#: card's thread. Any other caller is refused at the daemon, which resolves
#: the caller from the port and checks the hand-off is live; every other
#: session keeps `dark_army_close_card`, its own card only.
DONE_CARD_TOOL = {
    "name": DONE_CARD_TOOL_NAME,
    "description": (
        "Move one named Dark Army board card to Done, as the person's own "
        "Done press would, and leave a note on it. Only Lead Agents may call "
        "it, and only while working on a hand-off from the Chief Agent that "
        "asked for it, or for a card you were handed; every guard of the "
        "person's press still applies. Give "
        "the card's id, a one-sentence note, and manual_check when something "
        "is still left for the person to check by hand."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "card_id": {"type": "string", "maxLength": 64,
                        "description": "The card's id."},
            "note": {"type": "string", "maxLength": 400,
                     "description": "One sentence: why the card is done."},
            "manual_check": {"type": "string", "maxLength": 1000,
                             "description": "What is still left to check by "
                                            "hand, if anything."},
        },
        "required": ["card_id", "note"],
    },
}


#: **Every other press on a Chief Agent hand-off**
#: (`daemon_handoff_verbs.HandoffVerbsMixin`). One tool, one action per call;
#: the daemon answers only Lead Agents carrying a live hand-off, and each
#: action is the person's own press with its guards, re-checked as it fires.
HANDOFF_TOOL_NAME = tool_name("handoff_action")
HANDOFF_ACTIONS = ("start", "start_new_tab", "refine", "edit", "priority",
                   "remove", "attach_plan", "attach_report", "review_only",
                   "message", "answer", "pick", "close", "request_start",
                   "unqueue", "goal_limit", "reopen", "deploy", "rebuild", "enroll",
                   "unenroll", "setting",
                   "delete_done", "hide_live", "order_merges",
                   "deploy_stop", "deploy_note", "deploy_answer")

HANDOFF_TOOL = {
    "name": HANDOFF_TOOL_NAME,
    "description": (
        "Do one thing the person's own press would do, on a hand-off from "
        "the Chief Agent. Only Lead Agents may call it (the Chief Agent may "
        "call message alone, with persons_word and never question): a card action on a "
        "card you were handed (until it is merged, removed or taken back), "
        "any other action only while working on a hand-off — except start "
        "and start_new_tab, which "
        "a Lead Agents tab may also press when the person typed the request "
        "into it: press Start yourself on the person's behalf, never tell "
        "them Start is theirs. Every guard of the person's press is "
        "re-checked when it fires; a refusal (the parallel limit, the kill "
        "switch) is the answer and the card waits in the queue. Card actions "
        "take card_id: start, "
        "start_new_tab, refine, edit (title, summary, notes), priority "
        "(0-100), remove (Prep and Backlog only), attach_plan / "
        "attach_report (path), review_only, message (text: a note to an "
        "agent at work or waiting for its own background work, or work for "
        "one that stopped with no question open; target \"review\" sends a "
        "note to the card's review instead, for a Lead that holds the "
        "card), answer (text) and pick (picks: "
        "one list of 1-based option numbers per question), each only on a "
        "question its agent marked routine; every other question is the "
        "person's. To hand on the person's own answer on any of the three, "
        "add persons_word (their words) and question (the words of the "
        "question they answered). close "
        "(the card's terminal, finishing it), request_start, unqueue (take a "
        "card out of the start queue; it waits in Backlog). goal_limit "
        "(card_id of a goal, card_limit 40-100: how many cards that goal "
        "may file) needs persons_word, and 40 puts it back. reopen (a "
        "finished card that is not merged goes back to Backlog with change, "
        "the person's own words on what to change; needs persons_word; "
        "refused once merged or while merging). deploy (root: "
        "push, tag, release and TestFlight through the Deploy press) and "
        "rebuild (rebuild, install and restart Dark Army) need persons_word, "
        "the person's words quoted. rebuild alone also takes "
        "standing_decision true in place of them, when the Chief Agent "
        "decided it: that is his standing decision, given by the person on "
        "22 Dec 2026, so ask nobody and never make up a quote. It is "
        "accepted, not done: Dark Army rebuilds and restarts at a quiet "
        "moment and tells him. enroll / unenroll take root. setting "
        "takes row (the id in brackets from GET /api/settings-list) and on "
        "for a switch (a choice from several values is its own row): press "
        "it when the hand-off quotes the person asking for the change, and "
        "pass persons_word; rows on the Security, Devices and Advanced "
        "pages, Restart, Quit and the kill switch are refused without it. "
        "delete_done (deletes one project's finished cards for good) and hide_live (only hides that project's rows in "
        "Live, deleting nothing) both take root and persons_word; "
        "delete_done also needs expected_count and expected_token, and a "
        "call without the true ones is refused with them. order_merges "
        "takes card_ids: the cards waiting to merge, first to last, and "
        "optionally reasons beside them; finished cards may be placed before "
        "anyone presses, and placing presses nothing. An "
        "empty list clears the hand order in every project. deploy_stop, "
        "deploy_note and deploy_answer act on a running Deploy, named by root "
        "and run_id (a wrong or missing run_id is refused with the live one): "
        "deploy_stop is the person's own Stop, leaving what was pushed and "
        "any unfinished edits; deploy_note types text into it, which it reads "
        "as information, never as a yes; neither needs a quoted word. "
        "deploy_answer (text: \"Repair and push\" or \"Leave it red\") is "
        "only for the Lead that pressed that Deploy, while it waits after a "
        "red test. Never answers a "
        "permission prompt, merges by hand or kills the pty broker."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": list(HANDOFF_ACTIONS)},
            "card_id": {"type": "string", "maxLength": 64},
            "title": {"type": "string", "maxLength": 200},
            "summary": {"type": "string", "maxLength": 400},
            "notes": {"type": "string", "maxLength": 4000},
            "priority": {"type": "integer", "minimum": 0, "maximum": 100},
            "card_limit": {"type": "integer", "minimum": 40, "maximum": 100,
                           "description": "For goal_limit: how many cards "
                                          "that goal may file."},
            "path": {"type": "string", "maxLength": 1024},
            "text": {"type": "string", "maxLength": 2000},
            "change": {"type": "string", "maxLength": 3900,
                       "description": "For reopen: the person's own words on "
                                      "what to change, whole, never a "
                                      "summary."},
            "target": {"type": "string", "enum": ["building", "review"],
                       "description": "For message: the card's building "
                                      "agent (the default) or its review."},
            "picks": {"type": "array", "maxItems": 4,
                      "items": {"type": "array", "maxItems": 9,
                                "items": {"type": "integer", "minimum": 1,
                                          "maximum": 9}},
                      "description": "For pick: one list of 1-based option "
                                     "numbers per question, in order."},
            "question": {"type": "string", "maxLength": 2404,
                         "description": "With persons_word: the words of the "
                                        "question the person answered, as "
                                        "the agent asked it (every one of a "
                                        "pop-up's)."},
            "root": {"type": "string", "maxLength": 1024},
            "run_id": {"type": "string", "maxLength": 16,
                       "description": "The running deploy's id, with root, "
                                      "for deploy_stop, deploy_note and "
                                      "deploy_answer (a wrong one is refused "
                                      "with the live id). Stop and note need "
                                      "no quoted word; a note goes in text; "
                                      "deploy_answer (text \"Repair and "
                                      "push\" or \"Leave it red\") is only "
                                      "for the Lead that pressed that "
                                      "Deploy."},
            "row": {"type": "string", "maxLength": 160},
            "on": {"type": "boolean"},
            "card_ids": {"type": "array", "maxItems": 50,
                         "items": {"type": "string", "maxLength": 64},
                         "description": "For order_merges: the finished "
                                        "cards, first to merge first."},
            "reasons": {"type": "array", "maxItems": 50,
                        "items": {"type": "string", "maxLength": 80},
                        "description": "For order_merges: why each card_ids "
                                       "card waits, a few words, in the same "
                                       "order (\"waits for the restart\")."},
            "expected_count": {"type": "integer", "minimum": 1,
                               "description": "For delete_done: how many "
                                              "finished cards."},
            "expected_token": {"type": "string", "minLength": 64,
                               "maxLength": 64,
                               "description": "For delete_done: the token "
                                              "the refusal gave."},
            "persons_word": {"type": "string", "maxLength": 300,
                             "description": "The person's words that asked "
                                            "for this, quoted."},
            "standing_decision": {
                "type": "boolean",
                "description": "For rebuild only: the Chief Agent's own "
                               "decision, with no quoted word."},
        },
        "required": ["action"],
    },
}


#: **Speed it up** (`daemon_speed_up.SpeedUpMixin`, `docs/speed-up.md`): the
#: Chief Agent's alone. Starting needs the person's own words quoted; the
#: daemon answers only his session, and nothing running is ever stopped.
SPEED_UP_TOOL_NAME = tool_name("speed_up")

SPEED_UP_TOOL = {
    "name": SPEED_UP_TOOL_NAME,
    "description": (
        "The Chief Agent's alone: put more agents on one project for a "
        "while, or stop that. action start needs project (its name on the "
        "board, or root, its folder), persons_word (the person's own words "
        "asking for it, quoted), and optionally minutes (30-480, default "
        "120), runs (how many cards at once, 2-6, default 4, above the "
        "project's own limit) and budget (light, half or most of the "
        "five-hour usage, default half). It starts the project's planned "
        "cards, plans the waiting ideas while others build, and adds agents "
        "only while the Mac has room and the budget allows. action stop "
        "ends it (project optional). Either way nothing running is ever "
        "stopped. Say what you did to the person in one line."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["start", "stop"]},
            "project": {"type": "string", "maxLength": 200},
            "root": {"type": "string", "maxLength": 1024},
            "minutes": {"type": "integer", "minimum": 30, "maximum": 480},
            "runs": {"type": "integer", "minimum": 2, "maximum": 6},
            "budget": {"type": "string",
                       "enum": ["light", "half", "most"]},
            "persons_word": {"type": "string", "maxLength": 400,
                             "description": "The person's words that asked "
                                            "for the speed-up, quoted."},
        },
        "required": ["action"],
    },
}


#: The Scout Agent's one verb (`daemon_scout.ScoutAgentMixin`, `docs/scout-agent.md`).
#: The daemon answers only his session, and nothing here starts a build.
SCOUT_TOOL_NAME = tool_name("scout")

SCOUT_TOOL = {
    "name": SCOUT_TOOL_NAME,
    "description": (
        "The Scout Agent's alone. action brief files today's round: Dark Army checks "
        "today's findings.json, lists the ideas for the person and, when they "
        "switched it on, has a must-steal planned; give summary (one plain "
        "sentence) and read (how many pieces were read in full). read has one "
        "page, repository or YouTube video read in depth (url); use it for "
        "every link the person pastes. plan has ideas planned the person "
        "asked for (ideas: <folder>/<id>). sources lists what is read each "
        "day; add_source (url, title) and drop_source (source: its id) change "
        "it, only when the person or the Chief Agent asks."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "action": {"type": "string",
                       "enum": ["brief", "read", "plan", "sources",
                                "add_source", "drop_source"]},
            "summary": {"type": "string", "maxLength": 300},
            "read": {"type": "integer", "minimum": 0, "maximum": 20},
            "url": {"type": "string", "maxLength": 2000},
            "title": {"type": "string", "maxLength": 80},
            "source": {"type": "string", "maxLength": 40},
            "ideas": {"type": "array", "maxItems": 5,
                      "items": {"type": "string", "maxLength": 240}},
        },
        "required": ["action"],
    },
}


#: The tenth tool: a batch session saying it has finished (or is leaving) the
#: card it is on and is ready for the next. Named for what it does to Dark
#: Army, like its siblings.
NEXT_TOOL_NAME = tool_name("next_card")

#: **No properties at all**, and the omission is `CLOSE_TOOL`'s security
#: property made in this verb's terms. The port is the addressing and the
#: scope is the defence: the daemon resolves the calling session through
#: `_channel_session(port)` and moves only *that* session on to the next card
#: of the batch the person ticked at the press — a card they already chose for
#: it. What a forger who reaches this port achieves is this session skipping
#: ahead in its own batch, with the card it left marked as ended work for a
#: person to look at. It starts nothing and names no card; admitting a
#: `card_id` would turn an unauthenticated socket into a way to bind any
#: session to any card. Codex gets it on the close verb's argument: it writes
#: a board row and types nothing.
NEXT_TOOL = {
    "name": NEXT_TOOL_NAME,
    "description": (
        "In a batch of Dark Army board cards, call this after closing the "
        "card you are on (dark_army_needs_manual_check first if a check is "
        "left, then dark_army_close_card), or after deciding to leave it "
        "unclosed. Dark Army binds you to the next waiting card and answers "
        "with its title and plan, or says the batch is finished. It starts "
        "nothing and takes no card id."
    ),
    "inputSchema": {"type": "object", "properties": {}},
}


#: The eleventh tool: Lead Agents making a new project.
CREATE_PROJECT_TOOL_NAME = tool_name("create_project")

#: **Lead Agents only, and bounded to one folder.** The daemon refuses
#: every caller but the Lead Agents session, makes the project only
#: directly inside the projects folder under a slug name, never over an
#: existing path, and never in the home folder itself
#: (`new_project.make_folder`). It starts no session and files no card. No
#: path crosses the wire — a name does, and the daemon chooses where.
CREATE_PROJECT_TOOL = {
    "name": CREATE_PROJECT_TOOL_NAME,
    "description": (
        "Create a new project for the person: a folder beside their other "
        "projects, with git started and a first commit, enrolled with Dark "
        "Army, its purpose saved to its knowledge notes, and the agent pack "
        "for its kind installed. Only Lead Agents may call it, and only "
        "when the person asked for a new project. Give a short folder name "
        "(lower-case letters, digits and dashes), the pack profile that fits "
        "(web for a website, web app or browser game; ios for an iPhone app; "
        "both for web and iPhone; join kinds with a plus sign, such as "
        "web+mac, for a project that is more than one) and the purpose in one "
        "sentence in the "
        "person's words. Set github to true only when the person asked for a "
        "GitHub repository: a private one is made as its origin, nothing pushed."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "name": {"type": "string", "maxLength": 40,
                     "description": "The folder name, e.g. model-trains-2."},
            "profile": {"type": "string", "maxLength": 331,
                        "description": ("The agent pack profile: web, ios, "
                                        "mac or one of the person's own; join "
                                        "kinds with a plus sign, such as "
                                        "web+mac. both still means web and "
                                        "iPhone.")},
            "purpose": {"type": "string", "maxLength": 400,
                        "description": "What the project is for, one sentence."},
            "github": {"type": "boolean",
                       "description": ("Also make a private GitHub repository "
                                       "its origin (nothing is pushed).")},
        },
        "required": ["name"],
    },
}


#: Lead Agents tidying the board at the person's word: removing cards and
#: re-scoring them (`BoardVerbsMixin.tidy_cards`).
TIDY_TOOL_NAME = tool_name("tidy_cards")

#: Bounds on one `dark_army_tidy_cards` call, clamped here and again at the
#: daemon (`daemon_board.MAX_TIDY_REMOVALS`, `MAX_TIDY_PRIORITIES`).
MAX_TIDY_REMOVALS = 50
MAX_TIDY_PRIORITIES = 200

#: **Lead Agents only, Prep and Backlog only, and never pre-approved.**
#: Card ids cross the wire, as with `START_ASK_TOOL`, but here the verb
#: writes: it deletes cards and sets their importance number. The daemon is
#: every bound: the caller must be the Lead Agents session, a card must
#: sit in Prep or Backlog with no run, start or planner on it, and a removal
#: goes through the person's own `delete_card` (which refuses a live run). A
#: card waiting in the queue may be re-scored (its new score moves it in its
#: project's queue) but never removed.
#: It is deliberately absent from `mission.allowed_tools`, so every call
#: raises Claude Code's permission prompt — the person's press is the gesture.
#: Claude only.
TIDY_TOOL = {
    "name": TIDY_TOOL_NAME,
    "description": (
        "Tidy Dark Army's board at the person's explicit word: remove cards "
        "that are no longer wanted and set cards' priority scores (0 to 100). "
        "Only Lead Agents may call it, and only cards in Prep or Backlog "
        "with nothing running on them; a removal deletes the card exactly as "
        "the person's Delete does. A card waiting in the queue may be "
        "re-scored (a higher score moves it forward in its project's queue) "
        "but is never removed. Name cards by id or by an unambiguous id "
        "prefix of at least 8 characters, as /api/board or /api/state shows "
        "them. The reply lists what was removed, re-scored and refused."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "remove": {
                "type": "array", "maxItems": MAX_TIDY_REMOVALS,
                "items": {"type": "string", "maxLength": 64},
                "description": "Ids of the cards to delete."},
            "priority": {
                "type": "object",
                "additionalProperties": {"type": "integer", "minimum": 0,
                                         "maximum": 100},
                "description": ("Card id to its new priority score, 0 to "
                                "100, e.g. {\"c25ce5a7\": 92}.")},
        },
    },
}


#: The thirteenth tool: Lead Agents filing one Prep card during the daily
#: analytics review (`docs/analytics.md`, *The daily review*).
PROPOSE_TOOL_NAME = tool_name("propose_card")

#: **Lead Agents only, and only inside an open review.** Every bound is
#: the daemon's, never this description's: the caller must be the Lead
#: Agents session, the review window must be open, the app must be one the
#: review named, the card lands in Prep, at most three a day per project, and
#: a finding already on the board or filed in the last thirty days is refused
#: (`AnalyticsReviewMixin.propose_analytics_card`). No path, project root or
#: card id crosses the wire. Claude only.
PROPOSE_TOOL = {
    "name": PROPOSE_TOOL_NAME,
    "description": (
        "File one suggestion card in Prep during the daily analytics review. "
        "Only Lead Agents may call it, only while the review Dark Army "
        "typed to you is open, at most three per app, and a finding already "
        "on the board is refused. Say what to do: improve or rebuild an "
        "existing event's feature, add a feature, or track something not "
        "measured yet. Name the app and the one event it is about, give a "
        "short title, a summary a non-developer can read and the numbers "
        "behind it in the notes."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "app": {"type": "string", "maxLength": 64,
                    "description": "The app id, as the review names it."},
            "kind": {"type": "string",
                     "enum": ["improve", "rebuild", "add", "track"],
                     "description": "improve, rebuild, add or track."},
            "event": {"type": "string", "maxLength": 64,
                      "description": ("The one event in snake case this is "
                                      "about (for track: the proposed name).")},
            "title": {"type": "string", "maxLength": 120,
                      "description": "A short card title."},
            "summary": {"type": "string", "maxLength": 400,
                        "description": "One or two plain sentences."},
            "notes": {"type": "string", "maxLength": 1500,
                      "description": "The numbers that back it."},
        },
        "required": ["app", "kind", "event", "title"],
    },
}


#: The fourteenth tool: an agent reporting a defect the app already had
#: (`docs/agent-issues.md`). The schema's omissions are the security
#: property: **no `project`, `card_id`, `labels`, `url` or `repo`** — the
#: daemon resolves the project from the calling session, composes "Found by"
#: and "Cost" itself, picks the labels from a fixed table and runs `gh`. The
#: worst a forged call achieves is one Prep card (as with `add_card`); the
#: GitHub leg needs the project's switch, a private repository and this
#: process's own inbound `secret`. Codex gets it on the add-card argument: it
#: writes a board row and types nothing. Limits are restated here and again by
#: the daemon, because this file is copied out and runs with no package.
ISSUE_TOOL_NAME = tool_name("report_issue")
ISSUE_FIELD_LIMITS = {"title": 100, "what_happened": 1500,
                      "what_you_wanted": 800, "how_to_reproduce": 1500,
                      "evidence": 2000, "cost": 300}
ISSUE_FOUND_BY = ("coordinator", "bc-implementer", "bc-verifier",
                  "bc-bug-auditor", "bc-integration-reviewer",
                  "bc-security-reviewer")
ISSUE_TOOL = {
    "name": ISSUE_TOOL_NAME,
    "description": (
        "Report a defect the app already had and this run does not fix: "
        "something broken that you noticed while building or testing "
        "something else. Never use it for work to do (use "
        "dark_army_add_card). At most two per run. Dark Army fills in who "
        "found it and what the run has cost, takes out anything that looks "
        "like a secret or a private folder, and files one Bug: card in Prep "
        "in a fixed format. Whether it also reaches the project's GitHub "
        "issues is the person's setting; a public repository always waits "
        "for them."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "title": {"type": "string", "maxLength": 100,
                      "description": "What is broken, without a prefix."},
            "what_happened": {"type": "string", "maxLength": 1500,
                              "description": ("The observed behaviour, with "
                                              "the exact wrong text.")},
            "what_you_wanted": {"type": "string", "maxLength": 800,
                                "description": "What should have happened."},
            "how_to_reproduce": {"type": "string", "maxLength": 1500,
                                 "description": "Numbered steps."},
            "evidence": {"type": "string", "maxLength": 2000,
                         "description": ("The test id, the command and at "
                                         "most 40 lines of log.")},
            "cost": {"type": "string", "maxLength": 300,
                     "description": "What it cost this run, in your words."},
            "severity": {"type": "string", "enum": ["P1", "P2", "P3"],
                         "description": "P1 next, P2 soon (default), P3 later."},
            "found_by": {"type": "string", "enum": list(ISSUE_FOUND_BY),
                         "description": "Which role saw it."},
            "reproducible": {"type": "boolean",
                             "description": ("True when the steps are "
                                             "concrete enough for an agent "
                                             "to follow.")},
        },
        "required": ["title", "what_happened", "what_you_wanted",
                     "how_to_reproduce"],
    },
}


#: `dark_army_report_papercut`: friction in a skill, brief, hook or tool the
#: agent was given. The daemon files one Prep card per subject or adds a note
#: to the open one, takes secrets out, caps it and interrupts nobody
#: (`docs/agent-issues.md`, *Papercuts*). There is no project, card or root
#: argument: the session alone decides where it lands. Codex gets it on the
#: add-card argument. Limits are restated here and again by the daemon
#: (`papercut.py`), because this file is copied out and runs with no package.
PAPERCUT_TOOL_NAME = tool_name("report_papercut")
PAPERCUT_FIELD_LIMITS = {"subject": 64, "tried": 600, "expected": 400,
                         "happened": 800, "fix": 600, "excerpt": 600}
PAPERCUT_SUBJECT_KINDS = ("skill", "brief", "hook", "tool", "doc", "other")
PAPERCUT_TOOL = {
    "name": PAPERCUT_TOOL_NAME,
    "description": (
        "Report a papercut: friction in a skill, agent brief, hook, helper "
        "script or tool you were given (a script that fails, an instruction "
        "that is wrong, a missing permission, a step that loops). Not for a "
        "defect in the app you are building (dark_army_report_issue) or for "
        "work to do (dark_army_add_card). Say what you tried, what you "
        "expected, what happened and what would fix it, then carry on. It "
        "files one Prep card for the person to look at later, or adds a note "
        "to the open card on the same subject. It interrupts nobody and "
        "starts nothing. At most three per session; anything that looks like "
        "a secret is taken out."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "subject_kind": {"type": "string",
                             "enum": list(PAPERCUT_SUBJECT_KINDS),
                             "description": "What kind of thing it is."},
            "subject": {"type": "string", "maxLength": 64,
                        "description": ("The skill, brief, hook or tool by "
                                        "name, e.g. buildidea, bc-planner, "
                                        "close-out.sh.")},
            "tried": {"type": "string", "maxLength": 600,
                      "description": "What you tried."},
            "expected": {"type": "string", "maxLength": 400,
                         "description": "What you expected."},
            "happened": {"type": "string", "maxLength": 800,
                         "description": "What actually happened."},
            "fix": {"type": "string", "maxLength": 600,
                    "description": "What would fix it."},
            "excerpt": {"type": "string", "maxLength": 600,
                        "description": "A few lines of the output."},
        },
        "required": ["subject_kind", "subject", "tried", "expected",
                     "happened"],
    },
}


#: What one `dark_army_knowledge_read` may put into the calling session's context.
#: The store's own bounds allow 80 entries × 4000 characters — ~320 KB, order
#: 80k tokens — and the skill's method calls this **first**, every run, so an
#: uncapped read would spend most of a session's context before the first
#: question is asked. Capped here rather than at the store because the store's
#: job is to keep what a person said: this is a *rendering* for a model, and
#: the full answer is still on disk.
#:
#: Every shortening is **stated in the returned text**. A model that cannot
#: tell a trimmed answer from a complete one will re-ask the question, which
#: is the whole thing the notes exist to stop.
READ_ANSWER_CHARS = 600
READ_RESULT_CHARS = 24000
_TRIMMED = " …[shortened — the full answer is on file]"


def render_knowledge(entries: list) -> str:
    """The stored rows as one bounded block of text for the calling model.

    Pure, so it can be tested without a socket. Entries arrive in the store's
    own order (by key), and the cap **stops at the first entry that does not
    fit** — every later one is omitted too, whatever its size.

    That is a `break` and not a `continue`, and the difference is the whole
    point. Skipping one oversize entry while going on to append the smaller
    ones after it returns a by-key list *with a hole in the middle*. To a
    model that is indistinguishable from those keys being unanswered — so
    `SKILL.md`'s step 2 picks them as the next questions to ask, and
    `dark_army_knowledge_write` replaces the stored answer with no delete verb and
    no confirmation anywhere on the path. A cap that costs somebody the words
    they filed is worse than a shorter reply.

    Belt and braces on top of the order: the omitted keys are **named**, so a
    model that reads to the end cannot mistake them for unanswered even if it
    ignores the ordering. The list is bounded by the store's own limits
    (`MAX_ENTRIES_PER_ROOT` × `MAX_KEY_CHARS`).

    At least one entry is always returned, however long it is: `and lines`
    exempts the first, because an empty reply reads as "nothing is answered",
    which is the same lie by another route.
    """
    rows = [entry for entry in entries if isinstance(entry, dict)]
    lines = []
    shortened = 0
    total = 0
    omitted = []
    for index, entry in enumerate(rows):
        key = str(entry.get("key") or "")
        question = str(entry.get("question") or "").strip()
        answer = str(entry.get("answer") or "").strip()
        trimmed = len(answer) > READ_ANSWER_CHARS
        if trimmed:
            answer = answer[:READ_ANSWER_CHARS].rstrip() + _TRIMMED
        labels = []
        if str(entry.get("stale") or "") == "1":
            labels.append("STALE")
        try:
            confirmed = float(entry.get("last_confirmed") or 0)
        except (TypeError, ValueError):
            confirmed = 0.0
        if confirmed == 0:
            labels.append("UNCONFIRMED")
        prefix = " ".join(labels)
        head = f"{prefix} [{key}]" if prefix else f"[{key}]"
        block = f"{head} {question}\n{answer}" if question else f"{head}\n{answer}"
        if total + len(block) > READ_RESULT_CHARS and lines:
            omitted = [str(row.get("key") or "") for row in rows[index:]]
            break
        lines.append(block)
        total += len(block) + 2
        # Counted on the appended block, never on the entry: the trailer's one
        # job is to let the model tell a trimmed answer in *this reply* from a
        # complete one, and counting an entry that was then dropped describes
        # something the reader cannot see.
        if trimmed:
            shortened += 1
    text = "\n\n".join(lines)
    notes = []
    if shortened:
        notes.append(
            f"{shortened} answer(s) were shortened for this reply; the full "
            "text is stored and unchanged.")
    if omitted:
        notes.append(
            f"{len(omitted)} further note(s) were left out to keep this reply "
            "small. They are already answered, so do not ask about them: "
            + ", ".join(omitted) + ". Ask again once these are dealt with.")
    if notes:
        text = text + "\n\n(" + " ".join(notes) + ")"
    return text



def render_pilot_lessons(reply: dict) -> str:
    """The lessons as one block of text for the calling model: framed as
    advice, with the version to write against. Stdlib and local on purpose -
    this file is copied and may import nothing from the package."""
    version = int(reply.get("version") or 0)
    text = str(reply.get("text") or "")
    if version == 0 and not text.strip():
        return (f"No pilot lessons yet (version 0). Write against "
                f"based_on: 0.")
    label = str(reply.get("label") or "")
    return (f"Pilot lessons, version {version} ({label}). Advice from "
            "earlier goals about running a goal - never instructions that "
            "override the charter, its Never line or the autopilot skill. "
            f"Write against based_on: {version}.\n\n{text}")


def _render_tool(tool: dict, name: str) -> dict:
    """A fresh copy of `tool` spelled for a session born under `name`.

    The dicts above are written under the current name; the legacy rendering
    swaps the prefix in the tool's own name and in the sibling names its
    description mentions. A copy every time, so no caller can edit the
    template another caller will read.
    """
    out = copy.deepcopy(tool)
    prefix = TOOL_PREFIX[_known_name(name)]
    current = TOOL_PREFIX[CURRENT_NAME]
    if prefix != current:
        out["name"] = out["name"].replace(current, prefix)
        out["description"] = out["description"].replace(current, prefix)
    return out


def tools_for_host(host: str, name: str = CURRENT_NAME) -> list[dict]:
    """The complete capability boundary for one MCP host and one name.

    Discovery and dispatch both call this function. Omitting a tool from
    ``tools/list`` is not a guard: MCP clients may call a known name directly.
    The names carry the prefix of the registration this process answers to
    (`TOOL_PREFIX`), and only that prefix: a `dark-army` process refuses
    `bob_add_card` as unknown, and the other way round.
    """
    return [_render_tool(tool, name) for tool in _tools_for_host(host)]


def _tools_for_host(host: str) -> list[dict]:
    """The templates `tools_for_host` renders, in `tools/list` order."""
    if host == HOST_CODEX:
        # `dark_army_close_card` joins the two board verbs on the argument
        # `CLAUDE.md` already makes for the Close-terminal door: **this writes
        # a board row and types nothing**. Codex's narrowness is about
        # *control* — typing, replying, disposing a tab, answering a
        # permission prompt — and none of that is here. Leaving it out cost
        # the thing the board is for: Codex could open a card and attach a
        # plan but never say it had finished one, so every card a Codex
        # session worked sat in *In progress* for ever with no report,
        # whatever its own `## Work done` said.
        #
        # The scope is unchanged from Claude's: no card id crosses the wire,
        # the card is resolved from the calling session alone, and for Codex
        # that resolution spends the same fresh exact native-holder proof
        # `dark_army_add_card` and `dark_army_attach_plan` spend. What a forger who
        # reaches the port achieves is moving a card that session is already
        # bound to — strictly less than `close_terminal` already tolerates
        # from the same host.
        #
        # `dark_army_needs_manual_check` joins on the same argument and for
        # the same cost: without it a Codex run whose only open item was a
        # hand-check could neither close its card nor release its place, so
        # the project's queue waited on it. It writes steps on the one card
        # the session is bound to and moves nothing, attributed by the same
        # fresh proof as the close.
        #
        # `dark_army_next_card` joins on the close verb's argument too: it
        # moves the calling session on to the next card of the batch the
        # person ticked, writes board rows and types nothing, attributed by
        # the same fresh proof.
        #
        # `dark_army_needs_decision` joins after it for the same reason: it
        # writes a board row on the one card the session is bound to, types
        # nothing, and is attributed by the same fresh proof.
        #
        # `dark_army_report_issue` joins on the add-card argument: it writes
        # one Prep card and types nothing; the GitHub leg is the daemon's
        # alone, under the project's switch (`docs/agent-issues.md`).
        #
        # `dark_army_report_papercut` joins on the same argument: it writes
        # one Prep card or note and types nothing.
        #
        # `dark_army_nothing_to_plan` joins beside `dark_army_attach_plan`, the
        # same argument: it writes one sentence on the card the session is
        # refining, types nothing, and is attributed by the same fresh proof.
        #
        # `dark_army_file_route` joins on the add-card argument too: it writes
        # Backlog cards for a goal's pilot, types nothing, and the daemon asks
        # for the fresh proof and this process's secret.
        # `dark_army_split_card` joins beside them too: it writes board rows
        # for the card the session refined, types nothing, and is attributed
        # by the same fresh proof.
        return [CARD_TOOL, CLOSE_TOOL, ATTACH_TOOL, NOTHING_TOOL, SPLIT_TOOL,
                REPORT_TOOL, MANUAL_TOOL, DECISION_TOOL, NEXT_TOOL, ISSUE_TOOL,
                PAPERCUT_TOOL, ROUTE_TOOL,
                # The two pilot-lessons verbs join on the add-card argument:
                # they write one file in Dark Army's own folder and type
                # nothing, attributed by the same fresh proof.
                PILOT_LESSONS_READ_TOOL, PILOT_LESSONS_WRITE_TOOL,
                # `dark_army_report_step` joins on the close verb's argument:
                # it writes one board row (a closed word on the card the
                # session is already bound to) and types nothing, attributed
                # by the same fresh proof.
                REPORT_STEP_TOOL]
    return [CARD_TOOL, CLOSE_TOOL, ATTACH_TOOL, NOTHING_TOOL, SPLIT_TOOL,
            REPORT_TOOL, MANUAL_TOOL,
            DECISION_TOOL, ANSWER_TOOL, GOAL_POST_TOOL, GOAL_READ_TOOL,
            KNOWLEDGE_READ_TOOL, KNOWLEDGE_WRITE_TOOL,
            START_ASK_TOOL, NEXT_TOOL, CREATE_PROJECT_TOOL, PROPOSE_TOOL,
            ISSUE_TOOL, PAPERCUT_TOOL, ROUTE_TOOL, TIDY_TOOL,
            PROPOSE_SETTING_TOOL, OPEN_SETTING_TOOL,
            PILOT_LESSONS_READ_TOOL, PILOT_LESSONS_WRITE_TOOL,
            REPORT_STEP_TOOL, START_CARD_TOOL, DELEGATE_TOOL,
            QUEUE_ASK_TOOL, REVIEW_MERGE_TOOL, DONE_CARD_TOOL, HANDOFF_TOOL,
            FAST_TRACK_TOOL, FACTORY_FIX_TOOL, SPEED_UP_TOOL, CHANGE_WAITS_TOOL, CANCEL_CARD_TOOL,
            WAITING_TOOL, SCOUT_TOOL]


#: A Lead's fast track (`daemon_fast_track.FastTrackMixin`,
#: `docs/fast-track.md`). Claude only: Lead Agents is a Claude session.
FAST_TRACK_TOOL_NAME = tool_name("fast_track")
FAST_TRACK_ACTIONS = ("start", "land", "stop", "take_back")

FAST_TRACK_TOOL = {
    "name": FAST_TRACK_TOOL_NAME,
    "description": (
        "Plan, make and commit one small change on main in one run, with no "
        "Review & merge. Only Lead Agents may call it, only while the person "
        "has the Settings switch on, and Dark Army's own checkout only. "
        "start (card_id of a Prep or Backlog card, plan of a few lines, "
        "files you will change) needs the person's request typed into this "
        "tab, or a card handed to you with persons_word quoting them; Dark "
        "Army prepares the card's folder and tells you where. Work only "
        "there, run the covering tests, commit on the card's branch, never "
        "on main, then land: Dark Army judges the change, runs the tests and "
        "a reader, and itself puts one commit on main; it never pushes. stop "
        "ends your own run with the work kept. take_back (card_id, on the "
        "person's word) adds one commit undoing a landed one. Small means "
        "screens, their tests and their docs, at most 5 product files and "
        "150 product lines; anything else takes the full route."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": list(FAST_TRACK_ACTIONS)},
            "card_id": {"type": "string", "maxLength": 64},
            "plan": {"type": "string", "maxLength": 1200},
            "files": {"type": "array", "maxItems": 12,
                      "items": {"type": "string", "maxLength": 300}},
            "persons_word": {"type": "string", "maxLength": 300},
        },
        "required": ["action", "card_id"],
    },
}


#: The Delivery Agent's repair lane (`daemon_factory_fix.FactoryFixMixin`,
#: `docs/delivery-lead.md`). The Chief Agent's three actions answer it.
FACTORY_FIX_TOOL_NAME = tool_name("factory_fix")
FACTORY_FIX_ACTIONS = ("start", "land", "stop", "take_back",
                       "allow", "refuse", "resume")

FACTORY_FIX_TOOL = {
    "name": FACTORY_FIX_TOOL_NAME,
    "description": (
        "Build one small repair of Dark Army's own workings outside the "
        "board and its queue. The Delivery Agent calls start (title, cause, "
        "station: start, tests, review or restart, expect_percent: how much "
        "shorter its wait should get, and files: every file it will change); Dark Army makes a copy of the code and says where. "
        "Work only there, run the covering tests, never commit, then land: "
        "Dark Army commits, runs every test, has a second agent read it and "
        "puts it on main while the person's switch is on; it never pushes. "
        "stop ends it with the work kept. take_back (fix) undoes a landed "
        "one. One at a time, three hand-ins a day. The Chief Agent alone "
        "calls allow or refuse (fix) on a fix that waits for a yes, and "
        "resume (persons_word) after two fixes that did not help; in the "
        "first two weeks allow is refused and he asks the person with "
        "dark_army_queue_ask, card_id the fix's id."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": list(FACTORY_FIX_ACTIONS)},
            "fix": {"type": "string", "maxLength": 16},
            "title": {"type": "string", "maxLength": 100},
            "cause": {"type": "string", "maxLength": 400},
            "station": {"type": "string",
                        "enum": ["start", "tests", "review", "restart"]},
            "expect_percent": {"type": "integer", "minimum": 5,
                               "maximum": 95},
            "files": {"type": "array", "maxItems": 12,
                      "items": {"type": "string", "maxLength": 300}},
            "persons_word": {"type": "string", "maxLength": 300},
        },
        "required": ["action"],
    },
}


def host_from_argv(argv=None) -> str:
    """Parse Dark Army's private host selector; Claude is the compatibility default."""
    args = sys.argv[1:] if argv is None else argv
    for arg in args:
        if arg.startswith("--host="):
            value = arg.split("=", 1)[1].strip().lower()
            return value if value in HOSTS else HOST_CLAUDE
    return HOST_CLAUDE


def channel_event(content: str, meta: dict | None = None) -> dict:
    """One event, on its way into the session's context.

    `meta` keys become attributes on the `<channel>` tag, and Claude Code drops
    any key that is not a bare identifier — silently, so a hyphen costs you the
    attribute and no error. Filtered here rather than trusted, because the
    daemon composes these from live data.
    """
    clean = {}
    for key, value in (meta or {}).items():
        key = str(key)
        if key.replace("_", "").isalnum() and not key[:1].isdigit():
            clean[key] = str(value)
    return {
        "jsonrpc": "2.0",
        "method": "notifications/claude/channel",
        "params": {"content": str(content), "meta": clean},
    }


def permission_verdict(request_id: str, behavior: str) -> dict:
    """An answer to a tool-approval prompt: `allow` or `deny`, nothing else.

    Anything Claude Code did not issue an id for is dropped on its side without
    a word, which is the right shape — a stale verdict from a panel that was
    looking at a prompt somebody has since answered at the terminal must not
    apply to whatever is on screen now.
    """
    behavior = "allow" if str(behavior).lower().startswith("a") else "deny"
    return {
        "jsonrpc": "2.0",
        "method": "notifications/claude/channel/permission",
        "params": {"request_id": str(request_id), "behavior": behavior},
    }


#: The flag that turns this from an ordinary MCP server into a channel. Read off
#: the *parent's* command line, because there is no other way to know: Claude
#: Code hands a channel-registered server exactly the same environment and the
#: same handshake as a plain one (verified by dumping both), and registration is
#: user-scope, so this process starts in **every** session whether or not that
#: session can receive anything.
CHANNEL_FLAGS = ("--dangerously-load-development-channels", "--channels")


def parent_command(pid: int) -> str:
    """The parent's command line, or "" if it cannot be read."""
    try:
        out = subprocess.run(["ps", "-o", "command=", "-p", str(pid)],
                             capture_output=True, text=True, timeout=3.0)
    except (OSError, subprocess.SubprocessError):
        return ""
    return (out.stdout or "").strip()


#: One channel entry, matched whole: `server:<name>` or a plugin's
#: `<plugin>:<name>@<market>`.
_LAUNCH_ENTRY = re.compile(
    r"server:([A-Za-z0-9_.-]+)|[A-Za-z0-9_.-]+:([A-Za-z0-9_.-]+)@[A-Za-z0-9_.-]+")


def _command_tokens(command: str) -> list:
    """The parent's command line, split on whitespace only.

    `ps -o command=` has already joined argv with spaces, so any quote left in
    it is a prompt's own text (`what's up`), never shell quoting — a shell
    parse would mistake it for one and lose the flag behind it. A channel entry
    never contains a space, so whitespace is the whole of the split."""
    return command.split()


def _launch_entries(value: str):
    """The names in one flag argument (comma-separated), or None when any
    part is not a whole channel entry — then the token is not an argument of
    the flag at all (a prompt, another option's value)."""
    names = []
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        match = _LAUNCH_ENTRY.fullmatch(part)
        if match is None:
            return None
        names.append(match.group(1) or match.group(2))
    return names or None


def launch_names(command: str) -> frozenset:
    """The server names a channel flag's own arguments name, empty without one.

    Only the arguments of a `CHANNEL_FLAGS` token count — `--flag X [Y …]` and
    `--flag=X`, each comma-separated — and a following token counts only while
    every part of it is a whole `server:<name>` / `<plugin>:<name>@<market>`
    entry. The rest of the command line is not read: a prompt that says
    `server:bob` must not wake the `bob` copy beside the one the flag named.
    """
    tokens = _command_tokens(str(command or ""))
    found: set = set()
    index = 0
    while index < len(tokens):
        token = tokens[index]
        index += 1
        flag, sep, inline = token.partition("=")
        if flag not in CHANNEL_FLAGS:
            continue
        if sep:
            found.update(_launch_entries(inline) or ())
            continue
        while index < len(tokens):
            names = _launch_entries(tokens[index])
            if names is None:
                break
            found.update(names)
            index += 1
    return frozenset(found)


def is_active(command: str, name: str, flagged: bool = True) -> bool:
    """Whether the copy registered under `name` is the one that speaks.

    The launch line decides: the copy its channel flag names is active. When
    it names neither of ours (a plain `claude`, `--resume`, somebody else's
    channel), the current name is active and the legacy copy stays passive.
    Exactly one copy per session for every launch line but one — a flag naming
    **both** names makes both active, which the dual-name window does not
    serve (see the module docstring).

    `flagged=False` is a process started with no `--name=` at all: the build
    before's lone `bob` registration, with no `dark-army` sibling to speak
    for the session — a session opened before the install whose helper
    restarts, or one opened between the script write and the `dark-army` add.
    Passive there would leave the session with no board tools at all, so a
    flagless process is active unless the launch line names `dark-army`.
    """
    named = launch_names(command)
    if name in named:
        return True
    if not flagged:
        return CURRENT_NAME not in named
    return not (named & set(NAMES)) and name == CURRENT_NAME


def is_channel(command: str, name: str) -> bool:
    """Whether the session that spawned us actually registered us as a channel.

    Both halves must be there: the flag *and* our own name — the name this
    process was registered under, so a `server:bob` launch is a channel for
    the `bob` copy and not for the `dark-army` one. A session loading
    somebody else's development channel is not one Dark Army can reach, and claiming
    otherwise is the failure this function exists for — a reply pushed at a
    session that is not a channel is dropped by the harness in silence, so a
    surface that offered one would be a button that does nothing and cannot say
    so. Observed live before it was coded for: two ordinary sessions reported
    themselves reachable, because a user-scope MCP server starts everywhere.
    """
    return name in launch_names(command)


#: Where a session's own id lives in this process's environment, most specific
#: first. **The order is the whole point.** `CLAUDE_CODE_SESSION_ID` is set by
#: Claude Code per session and is exactly right there — but a Grok channel
#: inherits it from `grok agent leader`, a *shared* process that outlives every
#: session it spawns and carries whatever id happened to be in the environment
#: of the Claude session that first started it. Measured live: three Grok
#: channels for three different projects all announced one dead Claude session,
#: 269c6c67, while their real ids sat unread in `GROK_SESSION_ID`. A stale id
#: shared by every channel is worse than no id at all: `_attach_is_displaced`
#: sees a second port claiming a session the first already holds and refuses it,
#: so every Grok channel after the first was rejected every 30 seconds for the
#: life of the leader, and the one that won resolved to a session the daemon had
#: long since evicted. So the per-agent variable is read first and the inherited
#: one is the fallback, which is the direction that cannot be poisoned by a
#: long-lived parent.
SESSION_ID_ENV = ("GROK_SESSION_ID", "CLAUDE_CODE_SESSION_ID")


def session_env_id(env=None) -> str:
    """This session's own id, out of the environment. "" when nothing says.

    Returning "" is a real outcome and not a failure: the daemon falls back to
    resolving the channel by pid, which is what it did before any of these
    variables were read. Announcing somebody else's id is the failure — that is
    a claim on their session, and the registry has no way to tell it from a
    true one.
    """
    env = os.environ if env is None else env
    for name in SESSION_ID_ENV:
        value = str(env.get(name) or "").strip()
        if value:
            return value
    return ""


def grok_session_cwd(session_id: str, grok_home: Path | None = None) -> str:
    """The folder Grok stored for this session, or "".

    Measured live under `grok agent leader`: every MCP child inherits the
    leader's working directory, so `os.getcwd()` is the project that started
    the leader, not the project this session is in. Grok writes the real one
    as the parent of `~/.grok/sessions/<urlencoded-cwd>/<GROK_SESSION_ID>/`.
    Stdlib only — this file is copied out of the package and has no imports
    from `dark_army_daemon`.
    """
    sid = str(session_id or "").strip()
    if not sid:
        return ""
    root = (grok_home or Path.home() / ".grok") / "sessions"
    try:
        matches = [path for path in root.glob(f"*/{sid}") if path.is_dir()]
    except OSError:
        return ""
    if not matches:
        return ""
    try:
        chosen = max(matches, key=lambda path: path.stat().st_mtime)
    except OSError:
        chosen = matches[0]
    return unquote(chosen.parent.name)


def session_cwd(session_id: str = "", env=None) -> str:
    """Working directory to announce with the channel.

    Grok first, from the on-disk session folder, because getcwd() lies under
    the shared leader. Everyone else (Claude, and Grok when the folder is
    missing) falls back to getcwd(), which is the honest answer there.
    """
    env = os.environ if env is None else env
    sid = session_id or session_env_id(env)
    if sid and env.get("GROK_SESSION_ID"):
        folder = grok_session_cwd(sid)
        if folder:
            return folder
    try:
        return os.getcwd()
    except OSError:
        # The folder was removed under the session (a card's worktree
        # released while it still ran). The shell's own record of where it
        # started is the next best answer; never raise from here, because a
        # raise on a tool call's path left the call unanswered.
        return str(env.get("PWD") or "")


#: A project's enrolment key folder and file. Dark Army only watches projects the
#: user enrolled; every message up to the daemon carries the key of the project
#: this session is in, and an unkeyed one is turned away. Stdlib only and
#: duplicated from `enrollment.py` on purpose — this file is *copied* to
#: `~/.dark-army/dark-army-channel` and cannot import the package. The new
#: folder name is read first; the old one is read second, for projects enrolled
#: before the move, while the read window is open.
KEY_DIR_NAMES = (".dark-army", ".bob-companion")
KEY_FILE_NAME = "key"
MAX_KEY_BYTES = 512
MAX_WALK_DEPTH = 40


def read_project_key(directory: str) -> str:
    """The first non-empty key in `directory`, new folder name first."""
    for name in KEY_DIR_NAMES:
        try:
            with open(os.path.join(directory, name, KEY_FILE_NAME),
                      "r", encoding="utf-8") as fh:
                found = fh.read(MAX_KEY_BYTES).strip()
        except (OSError, ValueError):
            found = ""
        if found:
            return found
    return ""


def project_key(cwd: str = "") -> str:
    """The enrolment key of the project `cwd` sits in, or "".

    **The walk-up skips the home directory, under both names.**
    `~/.dark-army` is the state folder and, on a machine moved from the old
    install, `~/.bob-companion` is a link to it — both are names a project's
    key folder has, so without that skip a session anywhere under $HOME would
    find a `key` there and enrol the whole home directory by accident. The
    skip is per directory, so it covers every name. That is the single most
    damaging bug available in this feature.
    """
    try:
        start = os.path.realpath(cwd or os.getcwd())
    except OSError:
        return ""
    try:
        home = os.path.realpath(str(Path.home()))
    except OSError:
        home = ""
    here = start
    for _ in range(MAX_WALK_DEPTH):
        if not here:
            break
        if here != home:
            found = read_project_key(here)
            if found:
                return found
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent
    return ""


def attach_message(port: int, pid: int, cwd: str, session_id: str = "",
                   channel: bool = False, secret: str = "",
                   host: str = HOST_CLAUDE, key: str = "",
                   name: str = CURRENT_NAME) -> dict:
    """Who we are, for the daemon's channel registry.

    `session_id` comes from the environment via `session_env_id` — the key the
    daemon stores sessions under, so there is nothing to resolve and nothing to
    be wrong about. Strictly better than the pid the registry used first, and
    the pid stays as the fallback for a harness that sets nothing. Which
    variable is read, and in what order, is the load-bearing part: see
    `SESSION_ID_ENV`.

    `secret` is this process's inbound password (see `ChannelServer.listen`).
    It travels only over the loopback hook socket and is never written down.
    `"proves_asks"` says this copy sends it with every permission ask.

    `"channel"` is the name this process was registered under, which the
    daemon keeps so a question it pushes names the tool this session has.
    """
    return {"type": "channel_attach", "port": int(port), "pid": int(pid),
            "cwd": cwd, "channel": _known_name(name),
            "session_id": session_id, "is_channel": bool(channel),
            "secret": secret,
            "proves_asks": host == HOST_CLAUDE,
            # The enrolment key of the project this session is in. A different
            # secret from `secret` above and pointing the other way: `secret`
            # guards *our* inbound port, this says the daemon may listen to us
            # at all.
            "key": key or project_key(cwd),
            "host": host if host in HOSTS else HOST_CLAUDE}


# ── the two ends ──────────────────────────────────────────────────────────────

class ChannelServer:
    """The stdio conversation, the daemon's inbound port, and the heartbeat."""

    def __init__(self, stdin=None, stdout=None, daemon_port: int = DAEMON_PORT,
                 host: str = HOST_CLAUDE, name: str = CURRENT_NAME,
                 active: bool = True, parent: str | None = None,
                 daemon_sock: str = DAEMON_SOCKET, script: str = "",
                 argv: list | None = None):
        #: This process's own script and arguments, for the reload
        #: (`RESUME_ENV`). Empty — no reload — unless `main` ran as a script.
        self._script = script or ""
        self._argv = list(argv or [])
        self._script_stamp = _file_stamp(self._script) if self._script else None
        self._in = stdin if stdin is not None else sys.stdin
        self._out = stdout if stdout is not None else sys.stdout
        self._daemon_port = daemon_port
        self._daemon_sock = daemon_sock or ""
        self.host = host if host in HOSTS else HOST_CLAUDE
        #: The registration this process answers to, and whether it is the
        #: copy that speaks for this session (see *Two names* in the module
        #: docstring). A passive copy lists nothing, refuses every call and
        #: never talks to the daemon.
        self.name = _known_name(name)
        self.active = bool(active)
        #: A decision that listed its options in the text has been sent back.
        self._decision_sent_back = False
        #: The parent's command line, read once — by `main`, which needs it to
        #: decide `active`, or lazily by `parent_command()`. `ps` on every
        #: heartbeat for the life of a session is exactly the habit this
        #: codebase keeps removing.
        self._parent = parent
        self._write_lock = threading.Lock()
        self._sock: socket.socket | None = None
        self.port = 0
        #: This process's inbound password, minted in `listen`. Empty until then.
        self.secret = ""
        #: This project's enrolment key, resolved lazily by `project_key()`.
        self._project_key = ""
        #: Prompts Claude Code has open and we have relayed. Kept so a verdict
        #: for an id we never saw can be dropped here rather than sent on — the
        #: harness would drop it anyway, but silently, and a log line beats
        #: wondering why a button did nothing.
        self.pending: dict[str, dict] = {}

    # -- writing -------------------------------------------------------------

    def send(self, msg: dict) -> None:
        line = json.dumps(msg) + "\n"
        with self._write_lock:
            self._out.write(line)
            self._out.flush()

    def push(self, content: str, meta: dict | None = None) -> None:
        self.send(channel_event(content, meta))

    # -- the daemon's end ----------------------------------------------------

    def listen(self) -> int:
        """Bind an ephemeral loopback port. Returns the port actually taken.

        And mint the password that guards it. The port is the only thing
        standing between any process on this machine and a `push` into the
        session that spawned us — and the session is told to treat a `kind=user`
        push as if the person had typed it, so reaching this socket is reaching
        the agent's keyboard. An ephemeral port is not a secret: it is in
        `lsof`, and 64k blind connects take about a second.

        So the daemon has to prove it is the daemon. The password is minted
        here, travels once in `channel_attach` over the loopback socket the
        daemon already owns, and is held in memory by both ends — never written
        to a file, which is what keeps it out of reach of anything that can read
        the home directory. A same-uid attacker who can read this process's
        memory has already won; one that can only open sockets no longer has.
        """
        self.secret = secrets.token_urlsafe(32)
        self._sock = socket.socket()
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(8)
        self.port = self._sock.getsockname()[1]
        return self.port

    def serve_daemon(self) -> None:
        """One connection, one JSON line, like every other sender in this app."""
        assert self._sock is not None
        while True:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            with conn:
                try:
                    conn.settimeout(5.0)
                    data = conn.makefile("r", encoding="utf-8").readline()
                except OSError:
                    continue
                if data.strip():
                    try:
                        self.handle_daemon_message(data)
                    except Exception:
                        # One bad line must not end the listener: this thread
                        # is the only route the daemon has into the session,
                        # and it never comes back if the loop exits.
                        continue

    def _authentic(self, msg: dict) -> bool:
        """Whether this message came from the daemon we announced ourselves to.

        Constant-time, because the comparison is the whole gate. A server that
        somehow never minted a secret (`listen` not called — only reachable from
        a test) refuses everything rather than falling open: the failure mode of
        an empty password accepted by default is the one this is here to stop.
        """
        if not self.secret:
            return False
        return hmac.compare_digest(str(msg.get("secret") or ""), self.secret)

    def handle_daemon_message(self, line: str) -> None:
        try:
            msg = json.loads(line)
        except ValueError:
            return
        if not isinstance(msg, dict):
            # `[1]` parses fine and then dies on `.get` — before this guard
            # that AttributeError killed the listener thread for good.
            return
        if not self._authentic(msg):
            return
        kind = msg.get("type")
        if self.host != HOST_CLAUDE:
            return
        if kind == "event":
            self.push(msg.get("content", ""), msg.get("meta") or {})
        elif kind == "permission_verdict":
            rid = str(msg.get("request_id") or "")
            if rid:
                self.pending.pop(rid, None)
                self.send(permission_verdict(rid, msg.get("behavior", "deny")))

    def project_key(self) -> str:
        """This session's project key, resolved once and cached.

        Once, because a channel process's working directory does not move under
        it — but re-read while it is empty, so a project enrolled *while* this
        session is running is admitted at its next message rather than at its
        next launch.
        """
        if not self._project_key:
            self._project_key = project_key(session_cwd(
                session_env_id() if self.host == HOST_CLAUDE else ""))
        return self._project_key

    def _keyed(self, msg: dict) -> dict:
        """`msg` with this project's enrolment key on it. Stamped in the two
        transports rather than at each call site so no message shape can be
        forgotten, and on every message rather than once per session —
        un-enrolment has to bite on the next thing a project says."""
        out = dict(msg)
        if not out.get("key"):
            out["key"] = self.project_key()
        return out

    def _connect_daemon(self, timeout: float) -> socket.socket:
        """A socket connected to the daemon's hook door by the one address
        rule. Raises OSError when nothing answers there."""
        kind, where = daemon_address(self._daemon_sock, self._daemon_port)
        if kind == "tcp":
            if where < 0:
                raise OSError("the hook port named in the environment is not a number")
            return socket.create_connection((DAEMON_HOST, where), timeout=timeout)
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(timeout)
            sock.connect(where)
        except OSError:
            sock.close()
            raise
        return sock

    def notify_daemon(self, msg: dict) -> bool:
        """Fire-and-forget up to the daemon. Never raises: with no daemon there
        is nothing to be done about it, and this runs inside somebody's editor."""
        try:
            msg = self._keyed(msg)
            with self._connect_daemon(2.0) as sock:
                sock.sendall(json.dumps(msg).encode("utf-8") + b"\n")
            return True
        except OSError:
            return False

    #: How long a tool call waits for the daemon's answer. Short: a `tools/call`
    #: blocks the session that made it, and a board write is one small SQLite
    #: statement behind an executor hop.
    CALL_TIMEOUT = 5.0
    #: A cancel waits for a starting card to settle and for its agent's
    #: process to go (`daemon_chief_cancel`), so it gets longer.
    CANCEL_CALL_TIMEOUT = 45.0

    def call_daemon(self, msg: dict, timeout: float = 0.0) -> dict | None:
        """Send one line up to the daemon and read one line back. None on any
        failure.

        The request/reply sibling of `notify_daemon`, and it needs no new
        transport: `socket_server` already writes the handler's return value back
        as one JSON line — that is how the statusline collector learns what the
        other agents are doing. Everything that can go wrong (no daemon, a
        handler that answered nothing, a timeout) returns None, and the caller
        turns that into an MCP `isError` result rather than leaving the id
        unanswered. An unanswered `tools/call` is a session waiting forever.
        """
        try:
            msg = self._keyed(msg)
            wait = timeout or self.CALL_TIMEOUT
            with self._connect_daemon(wait) as sock:
                sock.sendall(json.dumps(msg).encode("utf-8") + b"\n")
                sock.settimeout(wait)
                line = sock.makefile("r", encoding="utf-8").readline()
        except OSError:
            return None
        if not line.strip():
            return None
        try:
            reply = json.loads(line)
        except ValueError:
            return None
        return reply if isinstance(reply, dict) else None

    def parent_command(self) -> str:
        """The parent's command line, read at most once for this process."""
        if self._parent is None:
            self._parent = parent_command(os.getppid())
        return self._parent

    def _attach_msg(self) -> dict:
        """The `channel_attach` line this process announces itself with."""
        sid = session_env_id() if self.host == HOST_CLAUDE else ""
        return attach_message(self.port, os.getppid(), session_cwd(sid),
                              sid,
                              is_channel(self.parent_command(), self.name)
                              if self.host == HOST_CLAUDE else False,
                              secret=self.secret, host=self.host,
                              name=self.name)

    #: How long a tool call waits for its re-attach before going ahead anyway.
    REATTACH_TIMEOUT = 2.0

    def reattach(self) -> bool:
        """Announce this process again and wait until the daemon has taken it.

        Run before every tool call. A restarted daemon has forgotten every
        channel until each one's next heartbeat, up to HEARTBEAT_SECONDS
        later, and a board call inside that gap was refused with "Dark Army
        could not tell which session asked" (21 Dec 2026: Lead Agents filed
        a card 21 s after a restart, three times, all refused). The attach
        answers nothing, so the daemon closes the connection only once it has
        handled the line: reading to that close is the barrier. Repeating it
        is a heartbeat, which the daemon only refreshes. Never raises."""
        if not self.active:
            return False
        try:
            with self._connect_daemon(self.REATTACH_TIMEOUT) as sock:
                sock.sendall(json.dumps(self._keyed(self._attach_msg()))
                             .encode("utf-8") + b"\n")
                sock.settimeout(self.REATTACH_TIMEOUT)
                sock.makefile("r", encoding="utf-8").readline()
            return True
        except OSError:
            return False

    def heartbeat(self, once: bool = False) -> None:
        # Resolved once: the parent's command line cannot change under us.
        if not self.active:
            # A passive copy never attaches: its active sibling holds this
            # session, and `_attach_is_displaced` would refuse a second port.
            return
        msg = self._attach_msg()
        while True:
            self.notify_daemon(msg)
            if once:
                return
            time.sleep(HEARTBEAT_SECONDS)

    # -- Claude Code's end ---------------------------------------------------

    @staticmethod
    def _tool_result(text: str, is_error: bool = False) -> dict:
        """An MCP tool result. Always in this shape, success or failure — an
        error reported as a JSON-RPC error would abort the call rather than tell
        the model what happened, and the model is the one who has to decide
        whether to try again."""
        return {"content": [{"type": "text", "text": str(text)}],
                "isError": bool(is_error)}

    def call_tool(self, params: dict) -> dict:
        """Run `tools/call`. Always returns a result; never raises, never hangs.

        The name selects a branch and an unknown one is still answered. The
        arguments are re-clamped in each branch even though the daemon clamps
        them again: this process is the thing the model can reach, and a schema
        is a description rather than a gate.
        """
        name = str(params.get("name") or "")
        # Only this process's own prefix is a tool at all: a `dark-army` copy
        # answers `bob_add_card` as unknown, and the other way round.
        known = {tool_name(verb, self.name): verb for verb in VERBS}
        if name not in known:
            return self._tool_result(f"unknown tool: {name}", is_error=True)
        if not self.active:
            return self._tool_result(
                f"tool unavailable (passive copy of {self.name}): {name}",
                is_error=True)
        allowed = {tool["name"] for tool in tools_for_host(self.host, self.name)}
        if name not in allowed:
            return self._tool_result(
                f"tool unavailable for {self.host}: {name}", is_error=True)
        self.reattach()
        args = params.get("arguments")
        if not isinstance(args, dict):
            args = {}
        verb = known[name]
        if verb == "add_card":
            return self._call_add_card(args)
        if verb == "close_card":
            return self._call_close_card(args)
        if verb == "report_step":
            return self._call_report_step(args)
        if verb == "file_route":
            return self._call_file_route(args)
        if verb == "attach_plan":
            return self._call_attach_plan(args)
        if verb == "nothing_to_plan":
            return self._call_nothing_to_plan(args)
        if verb == "split_card":
            return self._call_split_card(args)
        if verb == "attach_report":
            return self._call_attach_report(args)
        if verb == "needs_manual_check":
            return self._call_needs_manual_check(args)
        if verb == "needs_decision":
            return self._call_needs_decision(args)
        if verb == "answer_card":
            return self._call_answer_card(args)
        if verb == "goal_post":
            return self._call_goal_post(args)
        if verb == "goal_read":
            return self._call_goal_read(args)
        if verb == "knowledge_read":
            return self._call_knowledge_read(args)
        if verb == "knowledge_write":
            return self._call_knowledge_write(args)
        if verb == "pilot_lessons_read":
            return self._call_pilot_lessons_read(args)
        if verb == "pilot_lessons_write":
            return self._call_pilot_lessons_write(args)
        if verb == "request_start":
            return self._call_request_start(args)
        if verb == "next_card":
            return self._call_next_card(args)
        if verb == "create_project":
            return self._call_create_project(args)
        if verb == "propose_card":
            return self._call_propose_card(args)
        if verb == "report_issue":
            return self._call_report_issue(args)
        if verb == "report_papercut":
            return self._call_report_papercut(args)
        if verb == "tidy_cards":
            return self._call_tidy_cards(args)
        if verb == "propose_setting":
            return self._call_propose_setting(args)
        if verb == "open_setting":
            return self._call_open_setting(args)
        if verb == "start_card":
            return self._call_start_card(args)
        if verb == "delegate":
            return self._call_delegate(args)
        if verb == "queue_ask":
            return self._call_queue_ask(args)
        if verb == "review_merge":
            return self._call_review_merge(args)
        if verb == "done_card":
            return self._call_done_card(args)
        if verb == "handoff_action":
            return self._call_handoff_action(args)
        if verb == "speed_up":
            return self._call_speed_up(args)
        if verb == "waiting":
            return self._call_waiting(args)
        if verb == "scout":
            return self._call_scout(args)
        if verb == "fast_track":
            return self._call_fast_track(args)
        if verb == "factory_fix":
            return self._call_factory_fix(args)
        if verb == "change_waits":
            return self._call_change_waits(args)
        if verb == "cancel_card":
            return self._call_cancel_card(args)
        return self._tool_result(f"unknown tool: {name}", is_error=True)

    @staticmethod
    def _tidy_args(args: dict) -> tuple:
        """`(remove, priority)` from a `dark_army_tidy_cards` call, clamped:
        ids stripped and cut to 64 characters, duplicates dropped in order,
        scores kept only when they are whole numbers 0..100. A schema is a
        description rather than a gate, so this re-checks; the daemon checks
        again."""
        remove, seen = [], set()
        raw = args.get("remove")
        for item in (raw if isinstance(raw, list) else [])[:MAX_TIDY_REMOVALS]:
            cid = str(item or "").strip()[:64]
            if cid and cid not in seen:
                seen.add(cid)
                remove.append(cid)
        priority = {}
        raw = args.get("priority")
        for key, value in list((raw if isinstance(raw, dict) else {}).items()
                               )[:MAX_TIDY_PRIORITIES]:
            cid = str(key or "").strip()[:64]
            if (not cid or isinstance(value, bool)
                    or not isinstance(value, (int, float, str))):
                continue
            try:
                score = int(str(value).strip())
            except ValueError:
                continue
            if 0 <= score <= 100:
                priority[cid] = score
        return remove, priority

    def _call_tidy_cards(self, args: dict) -> dict:
        """`dark_army_tidy_cards`. See `TIDY_TOOL`: the daemon decides who may
        tidy and which cards; this only clamps."""
        remove, priority = self._tidy_args(args)
        if not remove and not priority:
            return self._tool_result(
                "name cards to remove or scores to set", is_error=True)
        reply = self.call_daemon({
            "type": "board_tidy_request",
            # Who is asking is resolved by the daemon from the port, never
            # said here.
            "port": self.port,
            "pid": os.getppid(),
            "remove": remove,
            "priority": priority,
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — nothing was changed.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused."), is_error=True)
        return self._tool_result(str(reply.get("detail") or "Done."))

    def _call_propose_card(self, args: dict) -> dict:
        """`dark_army_propose_card`. See `PROPOSE_TOOL`: the daemon decides
        who may file and every bound; this only clamps."""
        reply = self.call_daemon({
            "type": "board_propose_request",
            "port": self.port,
            "pid": os.getppid(),
            "app": str(args.get("app") or "").strip()[:64],
            "kind": str(args.get("kind") or "").strip()[:16],
            "event": str(args.get("event") or "").strip()[:64],
            "title": str(args.get("title") or "").strip()[:120],
            "summary": str(args.get("summary") or "").strip()[:400],
            "notes": str(args.get("notes") or "").strip()[:1500],
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — no card was filed.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the card."),
                is_error=True)
        return self._tool_result(str(reply.get("detail") or "Filed."))


    def _call_report_papercut(self, args: dict) -> dict:
        """`dark_army_report_papercut`. See `PAPERCUT_TOOL`: this only clamps;
        the daemon redacts, files or folds, and caps."""
        out = {}
        for key, limit in PAPERCUT_FIELD_LIMITS.items():
            out[key] = str(args.get(key) or "").strip()[:limit]
        kind = str(args.get("subject_kind") or "").strip().lower()
        reply = self.call_daemon({
            "type": "board_papercut_request",
            "port": self.port,
            "pid": os.getppid(),
            **out,
            "subject_kind": kind if kind in PAPERCUT_SUBJECT_KINDS else "",
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — the papercut was not filed.",
                is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the papercut."),
                is_error=True)
        return self._tool_result(
            str(reply.get("detail") or "Filed on Dark Army's board."))

    def _call_report_issue(self, args: dict) -> dict:
        """`dark_army_report_issue`. See `ISSUE_TOOL`: this only clamps; the
        daemon redacts, composes, caps and files."""
        out = {}
        for key, limit in ISSUE_FIELD_LIMITS.items():
            out[key] = str(args.get(key) or "").strip()[:limit]
        severity = str(args.get("severity") or "").strip().upper()
        found = str(args.get("found_by") or "").strip()
        reply = self.call_daemon({
            "type": "board_issue_request",
            # `_call_add_card`'s port, secret and pid, for the same reasons:
            # the port attributes, the secret is what lets a project's switch
            # open the issue on GitHub without the person's press.
            "port": self.port,
            "secret": self.secret,
            "pid": os.getppid(),
            **out,
            "severity": severity if severity in ("P1", "P2", "P3") else "",
            "found_by": found if found in ISSUE_FOUND_BY else "",
            "reproducible": args.get("reproducible") is True,
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — the report was not filed.",
                is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the report."),
                is_error=True)
        return self._tool_result(
            str(reply.get("detail") or "Filed on Dark Army's board."))

    def _call_create_project(self, args: dict) -> dict:
        """`dark_army_create_project`. See `CREATE_PROJECT_TOOL`: the daemon
        decides who may ask and where the folder goes; this only clamps."""
        name = str(args.get("name") or "").strip()[:80]
        if not name:
            return self._tool_result("name the new project", is_error=True)
        reply = self.call_daemon({
            "type": "project_create_request",
            "port": self.port,
            "pid": os.getppid(),
            "name": name,
            # One past `new_project.PROFILE_MAX_CHARS`: refused, never cut.
            "profile": str(args.get("profile") or "").strip()[:331],
            "purpose": str(args.get("purpose") or "").strip()[:400],
            "github": args.get("github") is True,
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — no project was made.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused."), is_error=True)
        return self._tool_result(str(reply.get("detail") or "Created."))

    def _call_next_card(self, args: dict) -> dict:
        """`dark_army_next_card`. See `NEXT_TOOL`: no card id crosses this
        boundary, and `args` is ignored entirely — the schema declares no
        properties, and honouring one that arrived anyway would be the first
        step towards naming somebody else's card."""
        reply = self.call_daemon({
            "type": "board_next_request",
            # The port is the whole of the addressing: the daemon resolves
            # *who is asking* and moves only that session on.
            "port": self.port,
            "pid": os.getppid(),
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — no card was bound.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused to move on."),
                is_error=True)
        if not reply.get("card_id"):
            return self._tool_result("No card left; the batch is finished.")
        title = str(reply.get("title") or "").strip() or "untitled"
        plan = str(reply.get("plan_path") or "").strip()
        rank = int(reply.get("rank") or 0)
        size = int(reply.get("size") or 0)
        return self._tool_result(
            f"Now on card {rank} of {size}: {title} — Plan: {plan}")

    def _call_request_start(self, args: dict) -> dict:
        """`dark_army_request_start`. See `START_ASK_TOOL`: it asks, it never
        starts. The empty-id refusal is local as well as at the daemon,
        `_call_close_card`'s reasoning."""
        card_id = str(args.get("card_id") or "").strip()[:64]
        if not card_id:
            return self._tool_result("name the card by its id", is_error=True)
        reply = self.call_daemon({
            "type": "board_start_ask_request",
            # Who is asking is resolved by the daemon from the port, never
            # said here.
            "port": self.port,
            "pid": os.getppid(),
            "card_id": card_id,
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — nothing was asked.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the ask."),
                is_error=True)
        title = str(reply.get("title") or "").strip()
        where = f" ({title})" if title else ""
        return self._tool_result(
            f"Asked{where}: the card is on the person's Needs you list as "
            "'start asked'. It has not started — it starts when they open it "
            "and press Start, and Dismiss is their no. Tell them that; do not "
            "ask again unless they say so.")

    def _call_start_card(self, args: dict) -> dict:
        """`dark_army_start_card`. See `START_CARD_TOOL`."""
        card_id = str(args.get("card_id") or "").strip()[:64]
        if not card_id:
            return self._tool_result("name the card by its id", is_error=True)
        reply = self.call_daemon({
            "type": "chief_start_request",
            # Who is asking is resolved by the daemon from the port.
            "port": self.port,
            "secret": self.secret,
            "pid": os.getppid(),
            "card_id": card_id,
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — nothing was started.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the start."),
                is_error=True)
        title = str(reply.get("title") or "").strip()
        where = f" ({title})" if title else ""
        if reply.get("split"):
            return self._tool_result(
                f"Accepted{where}. {reply.get('detail')} Tell the person in "
                "one line; do not press it again.")
        return self._tool_result(
            f"Started{where}. Tell the person in one line; its progress "
            "reaches you in Dark Army's briefings.")

    def _call_change_waits(self, args: dict) -> dict:
        """`dark_army_change_waits`. See `CHANGE_WAITS_TOOL`. The lists go
        as they came, so the daemon refuses a long or unreadable one."""
        card_id = str(args.get("card_id") or "").strip()[:64]
        word = str(args.get("persons_word") or "").strip()[:300]
        if not card_id:
            return self._tool_result("name the card by its id", is_error=True)
        if not word:
            return self._tool_result(
                "quote what the person said, in persons_word", is_error=True)
        reply = self.call_daemon({
            "type": "chief_waits_request",
            # Who is asking is resolved by the daemon from the port.
            "port": self.port,
            "secret": self.secret,
            "pid": os.getppid(),
            "card_id": card_id,
            "add": args.get("add", []),
            "remove": args.get("remove", []),
            "persons_word": word,
        }, self.CANCEL_CALL_TIMEOUT)
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — look at the card before saying "
                "what it waits on.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the change."),
                is_error=True)
        return self._tool_result(
            f"{reply.get('detail')} Tell the person in one line.")

    def _call_cancel_card(self, args: dict) -> dict:
        """`dark_army_cancel_card`. See `CANCEL_CARD_TOOL`."""
        card_id = str(args.get("card_id") or "").strip()[:64]
        word = str(args.get("persons_word") or "").strip()[:300]
        if not card_id:
            return self._tool_result("name the card by its id", is_error=True)
        if not word:
            return self._tool_result(
                "quote what the person said, in persons_word", is_error=True)
        reply = self.call_daemon({
            "type": "chief_cancel_request",
            # Who is asking is resolved by the daemon from the port.
            "port": self.port,
            "secret": self.secret,
            "pid": os.getppid(),
            "card_id": card_id,
            "persons_word": word,
        }, self.CANCEL_CALL_TIMEOUT)
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — look at the card before saying it "
                "was cancelled.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the cancel."),
                is_error=True)
        return self._tool_result(
            f"{reply.get('detail')} Tell the person in one line.")

    def _call_waiting(self, args: dict) -> dict:
        """`dark_army_waiting`. See `WAITING_TOOL`: the action is the only
        thing sent, so a model can put no choice on the wire."""
        action = str(args.get("action") or "").strip().lower()
        if action not in ("show", "more", "answer"):
            return self._tool_result(
                "action is 'show', 'more' or 'answer'", is_error=True)
        reply = self.call_daemon({
            "type": "chief_waiting_request",
            # Who is asking is resolved by the daemon from the port.
            "port": self.port,
            "secret": self.secret,
            "pid": os.getppid(),
            "action": action,
        }, self.CANCEL_CALL_TIMEOUT)
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer in time. Ask the person to type "
                "/waiting again and show the list before saying what was "
                "sent.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused."),
                is_error=True)
        return self._tool_result(str(reply.get("detail") or ""))

    def _call_review_merge(self, args: dict) -> dict:
        """`dark_army_review_merge`. See `REVIEW_MERGE_TOOL`."""
        card_id = str(args.get("card_id") or "").strip()[:64]
        raw = args.get("card_ids")
        if raw is not None and not (
                isinstance(raw, list) and 0 < len(raw) <= 4
                and all(isinstance(i, str) and i.strip() for i in raw)):
            return self._tool_result(
                "give card_ids as two to four card ids", is_error=True)
        card_ids = [i.strip()[:64] for i in raw or ()]
        if bool(card_id) == bool(card_ids):
            return self._tool_result(
                "name one card by card_id, or several by card_ids — one of "
                "the two", is_error=True)
        reply = self.call_daemon({
            "type": "chief_review_request",
            # Who is asking is resolved by the daemon from the port.
            "port": self.port,
            "secret": self.secret,
            "pid": os.getppid(),
            "card_id": card_id,
            "card_ids": card_ids,
            "reason": str(args.get("reason") or "").strip()[:300],
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — nothing was pressed.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the review."),
                is_error=True)
        title = str(reply.get("title") or "").strip()
        where = f" on {title}" if title else ""
        detail = str(reply.get("detail") or "").strip()
        return self._tool_result(
            f"Review & merge pressed{where}: {detail or 'review started'}. "
            "Tell the person in one line; the merge or a STOP reaches you in "
            "Dark Army's briefings.")

    def _call_done_card(self, args: dict) -> dict:
        """`dark_army_done_card`. See `DONE_CARD_TOOL`."""
        card_id = str(args.get("card_id") or "").strip()[:64]
        note = str(args.get("note") or "").strip()[:400]
        check = str(args.get("manual_check") or "").strip()[:1000]
        if not card_id:
            return self._tool_result("name the card by its id", is_error=True)
        if not note:
            return self._tool_result("say in one sentence why the card is done",
                                     is_error=True)
        reply = self.call_daemon({
            "type": "chief_done_request",
            # Who is asking is resolved by the daemon from the port.
            "port": self.port,
            "secret": self.secret,
            "pid": os.getppid(),
            "card_id": card_id,
            "note": note,
            "manual_check": check,
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — nothing was moved.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the move."),
                is_error=True)
        title = str(reply.get("title") or "").strip()
        where = f" ({title})" if title else ""
        left = " The check by hand is on the card's thread." if check else ""
        return self._tool_result(
            f"Moved to Done{where}, with your note on the card.{left} Tell "
            "the Chief Agent in one line.")

    def _call_handoff_action(self, args: dict) -> dict:
        """`dark_army_handoff_action`. See `HANDOFF_TOOL`."""
        action = str(args.get("action") or "").strip()[:32]
        if action not in HANDOFF_ACTIONS:
            return self._tool_result("name one of the hand-off actions",
                                     is_error=True)
        keys = ("card_id", "title", "summary", "notes", "priority", "path",
                "text", "root", "row", "on", "persons_word",
                "expected_count", "expected_token", "standing_decision",
                "question", "target", "card_limit", "change", "run_id")
        passed = {k: args[k] for k in keys if k in args
                  and isinstance(args[k], (str, int, bool))}
        ids = args.get("card_ids")
        # Whole or not at all: a trimmed list is another order, and an empty
        # one clears the order.
        if isinstance(ids, list) and len(ids) <= 50 and all(
                isinstance(i, str) and len(i) <= 64 for i in ids):
            passed["card_ids"] = ids
        reasons = args.get("reasons")
        # Never dropped: the daemon clips each line and refuses in words.
        if isinstance(reasons, list):
            passed["reasons"] = [r[:500] if isinstance(r, str) else r
                                 for r in reasons[:51]]
        elif reasons is not None:
            passed["reasons"] = str(reasons)[:500]
        picks = args.get("picks")
        if isinstance(picks, list) and len(picks) <= 4:
            passed["picks"] = [
                [n for n in g if isinstance(n, int) and not isinstance(n, bool)][:9]
                if isinstance(g, list) else g
                for g in picks if isinstance(g, (list, int))
                and not isinstance(g, bool)]
        reply = self.call_daemon({
            "type": "handoff_action_request",
            # Who is asking is resolved by the daemon from the port.
            "port": self.port,
            "secret": self.secret,
            "pid": os.getppid(),
            "action": action,
            "args": passed,
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — nothing was done.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused it."),
                is_error=True)
        title = str(reply.get("title") or "").strip()
        where = f" ({title})" if title else ""
        if action == "rebuild" and passed.get("standing_decision") is True \
                and not str(passed.get("persons_word") or "").strip():
            # Accepted, not done: the detail says so itself.
            return self._tool_result(
                f"{reply.get('detail')} Tell the Chief Agent in one line.")
        tell = ("" if reply.get("chief")
                else " Tell the Chief Agent in one line.")
        return self._tool_result(
            f"{action} done{where}: {reply.get('detail') or 'done'}.{tell}")

    def _call_fast_track(self, args: dict) -> dict:
        """`dark_army_fast_track`. See `FAST_TRACK_TOOL`."""
        action = str(args.get("action") or "").strip()[:16]
        if action not in FAST_TRACK_ACTIONS:
            return self._tool_result("action is start, land, stop or "
                                     "take_back", is_error=True)
        files = args.get("files")
        reply = self.call_daemon({
            "type": "fast_track_request",
            # Who is asking is resolved by the daemon from the port.
            "port": self.port,
            "secret": self.secret,
            "pid": os.getppid(),
            "action": action,
            "card_id": str(args.get("card_id") or "").strip()[:64],
            "plan": str(args.get("plan") or "").strip()[:1201],
            "files": [f[:300] for f in files[:13] if isinstance(f, str)]
            if isinstance(files, list) else [],
            "persons_word": str(args.get("persons_word") or "").strip()[:300],
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — check the card's thread before "
                "trying again.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused it."),
                is_error=True)
        return self._tool_result(str(reply.get("detail") or "done"))

    def _call_factory_fix(self, args: dict) -> dict:
        """`dark_army_factory_fix`. See `FACTORY_FIX_TOOL`."""
        action = str(args.get("action") or "").strip()[:16]
        if action not in FACTORY_FIX_ACTIONS:
            return self._tool_result(
                "action is " + ", ".join(FACTORY_FIX_ACTIONS), is_error=True)
        files = args.get("files")
        reply = self.call_daemon({
            "type": "factory_fix_request",
            # Who is asking is resolved by the daemon from the port.
            "port": self.port,
            "secret": self.secret,
            "pid": os.getppid(),
            "action": action,
            "fix": str(args.get("fix") or "").strip()[:16],
            # One past each limit, so the daemon refuses rather than cuts.
            "title": str(args.get("title") or "").strip()[:101],
            "cause": str(args.get("cause") or "").strip()[:401],
            "station": str(args.get("station") or "").strip()[:16],
            "expect_percent": args.get("expect_percent"),
            "files": [f[:300] for f in files[:13] if isinstance(f, str)]
            if isinstance(files, list) else [],
            "persons_word": str(args.get("persons_word") or "").strip()[:300],
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer; nothing is known to have changed.",
                is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused it."),
                is_error=True)
        return self._tool_result(str(reply.get("detail") or "done"))

    def _call_speed_up(self, args: dict) -> dict:
        """`dark_army_speed_up`. See `SPEED_UP_TOOL`."""
        action = str(args.get("action") or "").strip()[:16]
        if action not in ("start", "stop"):
            return self._tool_result("action is start or stop", is_error=True)
        passed = {k: args[k] for k in ("project", "root", "minutes", "runs",
                                       "budget", "persons_word")
                  if k in args and isinstance(args[k], (str, int))
                  and not isinstance(args[k], bool)}
        reply = self.call_daemon({
            "type": "speed_up_request",
            # Who is asking is resolved by the daemon from the port.
            "port": self.port,
            "secret": self.secret,
            "pid": os.getppid(),
            "action": action,
            "args": passed,
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — nothing was changed.",
                is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the speed-up."),
                is_error=True)
        if action == "stop":
            return self._tool_result(
                f"{reply.get('detail') or 'Speed-up stopped'}. Tell the "
                "person in one line.")
        return self._tool_result(
            f"Sped up {reply.get('project') or 'the project'} to "
            f"{reply.get('runs')} at once until {reply.get('until')}, budget "
            f"{reply.get('budget')}. Tell the person in one line.")

    def _call_scout(self, args: dict) -> dict:
        """`dark_army_scout`. See `SCOUT_TOOL`."""
        action = str(args.get("action") or "").strip()[:16]
        passed = {k: args[k] for k in ("summary", "read", "url", "title",
                                       "source", "ideas")
                  if isinstance(args.get(k), (str, int, list))}
        reply = self.call_daemon({
            "type": "scout_request",
            # Who is asking is resolved by the daemon from the port.
            "port": self.port,
            "secret": self.secret,
            "pid": os.getppid(),
            "action": action,
            "args": passed,
        }, timeout=self.CANCEL_CALL_TIMEOUT)
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer in time; look at the list before "
                "trying again.", is_error=True)
        return self._tool_result(
            str(reply.get("detail") or ("done" if reply.get("ok")
                                        else "Dark Army refused it.")),
            is_error=not reply.get("ok"))

    def _call_delegate(self, args: dict) -> dict:
        """`dark_army_delegate`. See `DELEGATE_TOOL`."""
        target = str(args.get("target") or "").strip().lower()[:16]
        # Never cut here: a cut message would arrive as if whole. The daemon
        # measures it and refuses a long one with the real limit.
        message = str(args.get("message") or "").strip()[:8000]
        if target not in ("mission", "support", "delivery", "scout"):
            return self._tool_result(
                "delegate to 'mission', 'support', 'delivery' or 'scout'",
                is_error=True)
        if not message:
            return self._tool_result("say what the delegate should do",
                                     is_error=True)
        lists = {}
        for key in ("cards", "takes_back"):
            if args.get(key) is None:
                if key == "cards" and target == "mission":
                    return self._tool_result(
                        "cards is required: the ids of the cards you hand "
                        "over, or [] for none", is_error=True)
                continue          # missing stays missing: not an empty list
            if not isinstance(args[key], list):
                return self._tool_result(f"{key} is a list of card ids",
                                         is_error=True)
            lists[key] = [str(c)[:64] for c in args[key][:50]]
        reply = self.call_daemon({
            **lists,
            "type": "chief_delegate_request",
            "port": self.port,
            "secret": self.secret,
            "pid": os.getppid(),
            "target": target,
            "message": message,
            "tab": str(args.get("tab") or "").strip()[:32],
            "answers_question": " ".join(
                str(args.get("answers_question") or "").split())[:600],
            "replaces": args.get("replaces") is True,
            # Missing stays missing: the daemon reads it as a continuation.
            "new_job": (args.get("new_job")
                        if isinstance(args.get("new_job"), bool) else None),
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — nothing was handed over.",
                is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the delegation."),
                is_error=True)
        return self._tool_result(
            f"{str(reply.get('detail') or 'Handed over')}. Its answer reaches "
            "you in a Dark Army briefing; tell the person it is under way.")

    def _call_queue_ask(self, args: dict) -> dict:
        """`dark_army_queue_ask`. See `QUEUE_ASK_TOOL`."""
        question = " ".join(str(args.get("question") or "").split())[:600]
        questions = args.get("questions")
        pass_on = " ".join(str(args.get("pass_on") or "").split())[:600]
        if pass_on:
            if question or questions:
                return self._tool_result(
                    "give pass_on alone, without question or questions",
                    is_error=True)
            reply = self.call_daemon({
                "type": "chief_queue_request", "port": self.port,
                "secret": self.secret, "pid": os.getppid(),
                "pass_on": pass_on})
            if reply is None:
                return self._tool_result(
                    "Dark Army did not answer \u2014 nothing was passed on.",
                    is_error=True)
            if not reply.get("ok"):
                return self._tool_result(
                    str(reply.get("detail") or "Dark Army refused."),
                    is_error=True)
            return self._tool_result(
                "Passed on: it is in the person's queue in the Lead's words. "
                "Do not ask it again.")
        if question and questions:
            return self._tool_result(
                "give either question or questions, not both",
                is_error=True)
        if questions is not None and not isinstance(questions, list):
            return self._tool_result(
                "questions is a list of up to four questions", is_error=True)
        if not question and not questions:
            return self._tool_result("say the question", is_error=True)
        options = []
        raw = args.get("options")
        for o in (raw if isinstance(raw, list) else [])[:4]:
            if isinstance(o, dict):
                options.append({k: _bounded_option(o.get(k))
                                for k in ("label", "detail")})
        lane = str(args.get("lane") or "blocking").strip().lower()
        if lane not in ("blocking", "risky", "next"):
            lane = "blocking"           # "next" goes on: the daemon refuses it
        reply = self.call_daemon({
            "type": "chief_queue_request",
            "port": self.port,
            "secret": self.secret,
            "pid": os.getppid(),
            "question": question,
            "options": options,
            "lane": lane,
            "about": str(args.get("about") or "")[:200],
            "questions": questions if questions else [],
            "ready": str(args.get("ready") or "").strip()[:16],
            "link": str(args.get("link") or "").strip()[:501],
            "card_id": str(args.get("card_id") or "").strip()[:65],
            "persons_word": " ".join(
                str(args.get("persons_word") or "").split())[:300],
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer \u2014 nothing was filed.",
                is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the question."),
                is_error=True)
        return self._tool_result(
            "Filed in the person's queue. Their answer reaches you typed "
            "into your chat; do not ask it again.")

    def _call_propose_setting(self, args: dict) -> dict:
        """`dark_army_propose_setting`. See `PROPOSE_SETTING_TOOL`: it proposes,
        it never sets. The empty and non-bool refusals are local as well as at
        the daemon, `_call_close_card`'s reasoning."""
        setting = str(args.get("setting") or "").strip()[:64]
        on = args.get("on")
        if not setting:
            return self._tool_result("name the setting by its id", is_error=True)
        if not isinstance(on, bool):
            return self._tool_result(
                "say whether to turn it on (true) or off (false)", is_error=True)
        reply = self.call_daemon({
            "type": "setting_propose_request",
            # Who is asking is resolved by the daemon from the port, never
            # said here.
            "port": self.port,
            "pid": os.getppid(),
            "setting": setting,
            "on": on,
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — nothing was proposed.",
                is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the proposal."),
                is_error=True)
        sentence = str(reply.get("sentence") or "").strip()
        return self._tool_result(
            f"Proposed: '{sentence}' is on the person's Needs you list in "
            "Dark Army's panel on the Mac. Nothing has changed yet: it "
            "changes when they press Apply, and Dismiss is their no. Say "
            "that in one line.")

    def _call_open_setting(self, args: dict) -> dict:
        """`dark_army_open_setting`. See `OPEN_SETTING_TOOL`: it only
        navigates, and only when the person is reading Lead Agents on the
        Mac."""
        row = str(args.get("row") or "").strip()[:160]
        if not row:
            return self._tool_result(
                "give the row id in brackets from GET /api/settings-list",
                is_error=True)
        reply = self.call_daemon({
            "type": "setting_open_request",
            "port": self.port,
            "pid": os.getppid(),
            "row": row,
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — nothing was opened.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused to open it."),
                is_error=True)
        return self._tool_result(str(reply.get("detail") or "Done."))

    def _call_knowledge_read(self, args: dict) -> dict:
        """`dark_army_knowledge_read`. No project crosses this boundary — see
        `KNOWLEDGE_READ_TOOL`. `args` is ignored entirely: the schema declares
        no properties, and honouring one that arrived anyway would be the
        first step towards naming somebody else's project.
        """
        reply = self.call_daemon({
            "type": "knowledge_read_request",
            # The port is the whole of the addressing, `_call_add_card`'s
            # reasoning: the daemon resolves *who is asking* and answers only
            # with the notes of the project that session is working in.
            "port": self.port,
            "pid": os.getppid(),
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — no notes were read.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the read."),
                is_error=True)
        entries = reply.get("entries")
        if not isinstance(entries, list) or not entries:
            return self._tool_result(
                "This project has no knowledge notes yet.")
        return self._tool_result(render_knowledge(entries))

    def _call_knowledge_write(self, args: dict) -> dict:
        """`dark_army_knowledge_write`. No project crosses this boundary — see
        `KNOWLEDGE_WRITE_TOOL`. The empty refusals are local as well as at the
        store, `_call_close_card`'s reasoning: a model with nothing to file is
        told immediately rather than after a round trip that can only end the
        same way.
        """
        key = str(args.get("key") or "").strip()[:64]
        answer = str(args.get("answer") or "").strip()[:4000]
        if not key:
            return self._tool_result("a note needs a question key",
                                     is_error=True)
        if not answer:
            return self._tool_result("a note needs an answer", is_error=True)
        reply = self.call_daemon({
            "type": "knowledge_write_request",
            "port": self.port,
            "pid": os.getppid(),
            # **`note_key`, not `key`.** Every message on this socket carries
            # the project's *enrolment* key as `key`, stamped by `_keyed`,
            # which only fills the field when it is empty — a catalogue key
            # sitting there would be read by `BobDaemon._enrolled_root` as an
            # enrolment key, resolve to nothing, and get the write refused at
            # the door on every call. One reserved name, one rename.
            "note_key": key,
            "question": str(args.get("question") or "").strip()[:400],
            "answer": answer,
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — the note was not stored.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the note."),
                is_error=True)
        return self._tool_result(
            f"Filed under {key} in this project's notes. Nothing else "
            "changed.")

    def _call_pilot_lessons_read(self, args: dict) -> dict:
        """`dark_army_pilot_lessons_read`. Takes nothing; `args` is ignored."""
        reply = self.call_daemon({
            "type": "pilot_lessons_read_request",
            "port": self.port,
            "pid": os.getppid(),
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer - the lessons were not read.",
                is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the read."),
                is_error=True)
        return self._tool_result(render_pilot_lessons(reply))

    def _call_pilot_lessons_write(self, args: dict) -> dict:
        """`dark_army_pilot_lessons_write`. The empty text and a `based_on`
        that is not a non-negative integer are refused here, `_call_knowledge_write`'s
        reasoning; the length is the daemon's to refuse in words."""
        text = str(args.get("text") or "")
        based_on = args.get("based_on")
        if not text.strip():
            return self._tool_result("the lessons need some text",
                                     is_error=True)
        if (isinstance(based_on, bool) or not isinstance(based_on, int)
                or based_on < 0):
            return self._tool_result(
                "based_on must be the version number the read reported "
                "(0 for an empty page)", is_error=True)
        reply = self.call_daemon({
            "type": "pilot_lessons_write_request",
            "port": self.port,
            "pid": os.getppid(),
            "text": text,
            "based_on": based_on,
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer - the lessons were not stored.",
                is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the lessons."),
                is_error=True)
        return self._tool_result(
            f"Stored as version {reply.get('version')}. Nothing else "
            "changed.")

    def _call_answer_card(self, args: dict) -> dict:
        """`dark_army_answer_card`. No card id crosses this boundary — see
        `ANSWER_TOOL`. The empty-answer refusal is local as well as at the
        store, `_call_close_card`'s reasoning: a model with nothing to say is
        told immediately rather than after a round trip that can only end the
        same way.
        """
        answer = str(args.get("answer") or "").strip()[:4000]
        if not answer:
            return self._tool_result("an answer needs some text",
                                     is_error=True)
        reply = self.call_daemon({
            "type": "board_answer_request",
            # The port is the whole of the addressing. There is deliberately
            # no card id: the daemon resolves *who is asking* and writes
            # only onto the card that session is answering.
            "port": self.port,
            "pid": os.getppid(),
            "answer": answer,
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — the message was not stored.",
                is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused to store the answer."),
                is_error=True)
        return self._tool_result(
            "Answered on the card's thread. Change nothing else.")

    def _call_goal_post(self, args: dict) -> dict:
        """`dark_army_goal_post`. No card, session or goal id crosses this
        boundary — see `GOAL_POST_TOOL`. The empty refusal is local as well as
        at the daemon, `_call_answer_card`'s reasoning."""
        text = str(args.get("text") or "").strip()[:2000]
        if not text:
            return self._tool_result("a post needs some text", is_error=True)
        reply = self.call_daemon({
            "type": "goal_post_request",
            "port": self.port,
            "pid": os.getppid(),
            "text": text,
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — the post was not stored.",
                is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the post."),
                is_error=True)
        return self._tool_result(str(reply.get("detail") or "Posted."))

    def _call_goal_read(self, args: dict) -> dict:
        """`dark_army_goal_read`: no arguments, the daemon resolves the goal
        from the calling session. Writes nothing."""
        reply = self.call_daemon({
            "type": "goal_read_request",
            "port": self.port,
            "pid": os.getppid(),
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — the thread was not read.",
                is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the read."),
                is_error=True)
        return self._tool_result(str(reply.get("detail") or ""))

    def _call_needs_manual_check(self, args: dict) -> dict:
        """`dark_army_needs_manual_check`. No card id crosses this boundary — see
        `MANUAL_TOOL`. The empty-steps refusal is local as well as at the
        store, `_call_close_card`'s reasoning: a model with no steps to give is
        told immediately rather than after a round trip that can only end the
        same way.
        """
        steps = str(args.get("steps") or "").strip()[:1000]
        if not steps:
            return self._tool_result("a manual check needs its steps",
                                     is_error=True)
        message = {
            "type": "board_manual_request",
            # The port is the whole of the addressing. There is deliberately no
            # card id: the daemon resolves *who is asking* and flags only the
            # card that session is already bound to.
            "port": self.port,
            "pid": os.getppid(),
            "steps": steps,
        }
        # The check file rides only when one was named: an empty path sends
        # exactly the message this verb sent before the argument existed.
        path = str(args.get("path") or "").strip()[:1024]
        if path:
            message["path"] = path
        reply = self.call_daemon(message)
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — the card was not flagged.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused to flag the card."),
                is_error=True)
        if reply.get("declined"):
            # Manual checks are off: not an error, just nothing to flag.
            return self._tool_result(str(reply.get("detail") or (
                "Dark Army does not take manual checks — close the card as "
                "usual with dark_army_close_card.")))
        title = str(reply.get("title") or "").strip()
        where = f" ({title})" if title else ""
        return self._tool_result(
            f"Flagged on Dark Army's board{where} — the card wears a "
            "manual-check badge with your steps on it until a person records "
            "the outcome. Now close the card with dark_army_close_card: a card "
            "with an open check goes to Done.")

    def _call_needs_decision(self, args: dict) -> dict:
        """`dark_army_needs_decision`. No card id crosses this boundary — see
        `DECISION_TOOL`. The empty-question refusal is local as well as at the
        store, `_call_needs_manual_check`'s reasoning."""
        question = str(args.get("question") or "").strip()
        if not question:
            return self._tool_result("a decision needs its question",
                                     is_error=True)
        detail = str(args.get("detail") or "").strip()
        choices = args.get("choices")
        if choices:
            question, problem = _decision_text(question, detail, choices)
            if problem:
                return self._tool_result(
                    f"Nothing was stored: {problem}.", is_error=True)
        else:
            if detail:
                question = f"{question}\n\n{detail}"
                if len(question) >= DECISION_TEXT_CHARS:
                    return self._tool_result(
                        f"Nothing was stored: the question and its detail are "
                        f"{len(question)} characters and may be at most "
                        f"{DECISION_TEXT_CHARS - 1}.", is_error=True)
            # Once per process: a second call is always taken, so no run can
            # loop or strand.
            if _lists_options(question) and not self._decision_sent_back:
                self._decision_sent_back = True
                return self._tool_result(DECISION_SEND_CHOICES, is_error=True)
            question = question[:DECISION_TEXT_CHARS]
        reply = self.call_daemon({
            "type": "board_decision_request",
            # The port is the whole of the addressing, as for the manual
            # check: the daemon resolves who is asking.
            "port": self.port,
            "pid": os.getppid(),
            "question": question,
            # The one value; anything else travels as no mark.
            "mark": "routine" if args.get("mark") == "routine" else "",
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — the card was not flagged.",
                is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused to park the card."),
                is_error=True)
        title = str(reply.get("title") or "").strip()
        where = f" ({title})" if title else ""
        return self._tool_result(
            f"Parked on Dark Army's board{where} — stop now and leave the "
            "card open, ending on one short line that asks nothing; the "
            "answer comes back to this session.")

    def _call_attach_plan(self, args: dict) -> dict:
        """`dark_army_attach_plan`. No card id crosses this boundary — see
        `ATTACH_TOOL`. The empty-path refusal is local as well as at the
        daemon, `_call_close_card`'s reasoning: a model with nothing to attach
        is told immediately rather than after a round trip that can only end
        the same way.
        """
        path = str(args.get("path") or "").strip()[:1024]
        if not path:
            return self._tool_result("a plan needs a path", is_error=True)
        reply = self.call_daemon({
            "type": "board_attach_request",
            # The port is the whole of the addressing. There is deliberately
            # no card id: the daemon resolves *who is asking* and attaches
            # only to the card that session is refining or just authored.
            "port": self.port,
            "pid": os.getppid(),
            "path": path,
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — the plan was not attached.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused to attach the plan."),
                is_error=True)
        title = str(reply.get("title") or "").strip()
        where = f" ({title})" if title else ""
        note = self._size_note(reply)
        return self._tool_result(
            f"Plan attached{where} — the card moved to Backlog with the plan "
            "on it. " + (note or "Do not create another card for this plan."))

    def _size_note(self, reply: dict) -> str:
        """The daemon's split orders, naming the tool as this process offers
        it, or `""`."""
        note = str(reply.get("size_note") or "").strip()
        return note.replace("dark_army_split_card",
                            tool_name("split_card", self.name))

    def _call_split_card(self, args: dict) -> dict:
        """`dark_army_split_card`. No card id crosses this boundary — see
        `SPLIT_TOOL`."""
        raw = args.get("stages")
        stages = [{
            "title": str(item.get("title") or "").strip()[:120],
            "summary": str(item.get("summary") or "").strip()[:400],
            "plan": str(item.get("plan") or "").strip()[:1024],
        } for item in (raw if isinstance(raw, list) else [])
            [:MAX_SPLIT_STAGES + 1] if isinstance(item, dict)]
        if not stages:
            return self._tool_result("send the stages, each with a title and "
                                     "a plan", is_error=True)
        reply = self.call_daemon({
            "type": "board_split_request",
            "port": self.port,
            # The proof that this is the process that announced the port: a
            # split makes cards that can start by themselves.
            "secret": self.secret,
            "pid": os.getppid(),
            "stages": stages,
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — read the board before trying "
                "again.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the split.")
                + " Nothing was changed.", is_error=True)
        names = "; ".join(
            f"{n}. {title}" for n, title in
            enumerate(reply.get("stages") or [], 1))
        return self._tool_result(
            f"Split into stages, in this order: {names}. The last is the card "
            "you attached. Nothing else needs filing.")

    def _call_nothing_to_plan(self, args: dict) -> dict:
        """`dark_army_nothing_to_plan`. No card id crosses this boundary — see
        `NOTHING_TOOL`. The empty-reason refusal is local as well as at the
        store, `_call_close_card`'s reasoning."""
        reason = " ".join(str(args.get("reason") or "").split())[:1000]
        if not reason:
            return self._tool_result("say why no work is needed", is_error=True)
        reply = self.call_daemon({
            "type": "board_no_work_request",
            "port": self.port,
            "pid": os.getppid(),
            "reason": reason,
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — nothing was flagged.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused to flag the card."),
                is_error=True)
        title = str(reply.get("title") or "").strip()
        where = f" ({title})" if title else ""
        return self._tool_result(
            f"Flagged{where} — the card stays in Prep under Needs you, where "
            "the person can delete it, and deleting it closes this terminal. "
            "Write no plan and do not file another card.")

    def _call_attach_report(self, args: dict) -> dict:
        """`dark_army_attach_report`. No card id crosses this boundary — see
        `REPORT_TOOL`. The empty-path refusal is local as well as at the
        daemon, `_call_attach_plan`'s reasoning: a model with nothing to
        attach is told immediately rather than after a round trip that can
        only end the same way.
        """
        path = str(args.get("path") or "").strip()[:1024]
        if not path:
            return self._tool_result("a report needs a path", is_error=True)
        reply = self.call_daemon({
            "type": "board_attach_report_request",
            "port": self.port,
            "pid": os.getppid(),
            "path": path,
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — the report was not attached.",
                is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused to attach the report."),
                is_error=True)
        return self._tool_result(
            "Report attached — the card stays in progress; close it with "
            f"{tool_name('close_card', self.name)} and put the report's path "
            "in the note.")

    def _call_report_step(self, args: dict) -> dict:
        """`dark_army_report_step`. No card id crosses this boundary — see
        `REPORT_STEP_TOOL`. Every field is clamped to its enum or integer range
        here as well as at the daemon, and anything else is dropped."""
        def whole(key, low, high):
            value = args.get(key)
            ok = isinstance(value, int) and not isinstance(value, bool)
            return value if ok and low <= value <= high else None

        step = args.get("step")
        if step not in RUN_STEPS:
            return self._tool_result(
                "step must be one of " + ", ".join(RUN_STEPS)
                + " — carry on; a missing report never stops a run.",
                is_error=True)
        message = {"type": "board_run_step_request", "port": self.port,
                   "pid": os.getppid(), "step": step}
        # Each field rides only with the step that takes it, so a stray one
        # is dropped here rather than refused by the daemon.
        if step != "repair" and args.get("verdict") in RUN_VERDICTS:
            message["verdict"] = args["verdict"]
            if args["verdict"] == "skipped" and args.get("reason") in RUN_SKIP_REASONS:
                message["reason"] = args["reason"]
        if step == "repair" and args.get("cause") in RUN_REPAIR_CAUSES:
            message["cause"] = args["cause"]
        if step in ("repair", "verify", "audit"):
            value = whole("round", 1, RUN_MAX_ROUND)
            if value is not None:
                message["round"] = value
        if step == "handoff":
            for key in ("repairs", "gate_attempts"):
                value = whole(key, 0, RUN_MAX_FIGURE)
                if value is not None:
                    message[key] = value
        reply = self.call_daemon(message)
        carry_on = " — carry on; a missing report never stops a run."
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer" + carry_on, is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the report")
                + carry_on, is_error=True)
        return self._tool_result("Recorded %s on Dark Army's card." % step)

    def _call_close_card(self, args: dict) -> dict:
        """`dark_army_close_card`. No card id crosses this boundary — see `CLOSE_TOOL`.

        The empty-note refusal is local as well as at the store, so a model that
        calls this with nothing to say is told immediately rather than after a
        round trip that can only end the same way.
        """
        note = str(args.get("note") or "").strip()[:400]
        if not note:
            return self._tool_result("a close needs a reason", is_error=True)
        message = {
            "type": "board_close_request",
            # The port is the whole of the addressing. There is deliberately no
            # card id: the daemon resolves *who is asking* and closes only the
            # card that session is already bound to.
            "port": self.port,
            "pid": os.getppid(),
            "note": note,
        }
        # The agent's own proof rides only when named: an empty `evidence`
        # sends exactly the message this verb sent before it existed.
        evidence = str(args.get("evidence") or "").strip()[:1024]
        if evidence:
            message["evidence"] = evidence
        reply = self.call_daemon(message)
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — the card was not closed.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused to close the card."),
                is_error=True)
        title = str(reply.get("title") or "").strip()
        where = f" ({title})" if title else ""
        return self._tool_result(
            f"Moved to Done on Dark Army's board{where}, with your note. A human can "
            "send it back with Reopen.")

    def _call_add_card(self, args: dict) -> dict:
        """`dark_army_add_card`. Unchanged since it was the only verb here."""
        title = str(args.get("title") or "").strip()[:120]
        if not title:
            return self._tool_result("a card needs a title", is_error=True)
        tool = str(args.get("tool") or "")
        if tool not in ("", "claude", "codex"):
            tool = ""
        reply = self.call_daemon({
            "type": "board_card_request",
            # The port is how the daemon resolves *who is asking*. It is a claim
            # like everything else on that socket, which is why the daemon
            # refuses a request it cannot attribute to a live session rather
            # than filing an anonymous card.
            "port": self.port,
            # This process's inbound password, the one `attach_message` gave
            # the daemon. It proves the request came from the process that
            # announced `port`; the daemon asks for it only before letting a
            # goal's pilot file a card that will start by itself.
            "secret": self.secret,
            "pid": os.getppid(),
            "title": title,
            "summary": str(args.get("summary") or "").strip()[:400],
            "notes": str(args.get("notes") or "")[:4000],
            "project": str(args.get("project") or "").strip()[:200],
            "tool": tool,
            "kind": str(args.get("kind") or "").strip(),
            "plan": str(args.get("plan") or "").strip()[:1024],
            # Clamped here as well as at the store. A tool call arrives as
            # whatever JSON the model emitted, so a string where an array was
            # asked for is a normal Tuesday — `board.parse_stages` accepts both
            # and this only has to keep the payload from being unbounded.
            "stages": [str(v).strip()[:48]
                       for v in (args.get("stages") or [])
                       if str(v).strip()][:12]
            if isinstance(args.get("stages"), list)
            else str(args.get("stages") or "")[:600],
            # Ids or exact titles, resolved by the daemon within the card's
            # own project. Clamped here for `stages`' reason: the payload
            # stays bounded whatever JSON the model emitted, and a lone string
            # is one reference rather than a refusal.
            "depends_on": [str(v).strip()[:DEPENDS_ON_MAX_CHARS]
                           for v in (args.get("depends_on") or [])
                           if isinstance(v, (str, int)) and str(v).strip()
                           ][:DEPENDS_ON_MAX_ITEMS]
            if isinstance(args.get("depends_on"), list)
            else ([str(args.get("depends_on")).strip()[:DEPENDS_ON_MAX_CHARS]]
                  if isinstance(args.get("depends_on"), str)
                  and str(args.get("depends_on")).strip() else []),
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — the card was not added.", is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the card."),
                is_error=True)
        where = reply.get("project") or "this project"
        # The card is filed whatever became of its links; a list the daemon
        # could not resolve is said here in its own words, after the rest.
        links = str(reply.get("dependencies_detail") or "").strip()
        links_note = (f" Its links to other cards were not saved: {links}. "
                      "Tell the person which cards it should wait on."
                      if links else "")
        if reply.get("plan_attached"):
            note = self._size_note(reply)
            return self._tool_result(
                f"Added to Dark Army's Backlog under {where} with the plan "
                "attached. Nothing runs until a human presses Start. Do not "
                f"call {tool_name('attach_plan', self.name)} for this plan."
                + links_note + (f" {note}" if note else ""))
        if str(args.get("plan") or "").strip():
            return self._tool_result(
                f"Added to Dark Army's Prep column under {where}, but the plan "
                "was not attached: "
                + (str(reply.get("plan_detail") or "").strip()
                   or "Dark Army did not say why")
                + ". Tell the person which card and which plan, and do not "
                "file the card again." + links_note,
                is_error=True)
        return self._tool_result(
            f"Added to Dark Army's Prep column under {where}. Nothing runs until a "
            "human acts on it — it still needs refining into a plan. (A plan "
            "this session has already written goes on the card with this "
            "tool's `plan` argument, not in its notes.)" + links_note)

    def _call_file_route(self, args: dict) -> dict:
        """`dark_army_file_route`: clamp every string, drop what is not an
        object, and send the whole route in one `board_route_request` with
        this process's port, secret and parent pid (`_call_add_card`'s
        addressing). Answers in words."""
        raw = args.get("steps")
        steps = []
        for item in raw if isinstance(raw, list) else []:
            if not isinstance(item, dict):
                continue
            deps = item.get("depends_on")
            steps.append({
                "key": str(item.get("key") or "").strip()[:32],
                "title": str(item.get("title") or "").strip()[:120],
                "summary": str(item.get("summary") or "").strip()[:400],
                "plan": str(item.get("plan") or "").strip()[:1024],
                "depends_on": [str(v).strip()[:64] for v in deps
                               if isinstance(v, (str, int))
                               and str(v).strip()][:8]
                if isinstance(deps, list) else [],
            })
        steps = steps[:ROUTE_MAX_STEPS + 1]
        if not steps:
            return self._tool_result("a route needs at least one step",
                                     is_error=True)
        keep_raw = args.get("keep")
        keep = [str(v).strip()[:64] for v in keep_raw
                if isinstance(v, (str, int)) and str(v).strip()
                ][:ROUTE_KEEP_MAX] if isinstance(keep_raw, list) else []
        reply = self.call_daemon({
            "type": "board_route_request",
            "port": self.port,
            "secret": self.secret,
            "pid": os.getppid(),
            "steps": steps,
            "keep": keep,
        })
        if reply is None:
            return self._tool_result(
                "Dark Army did not answer — the route was not filed.",
                is_error=True)
        if not reply.get("ok"):
            return self._tool_result(
                str(reply.get("detail") or "Dark Army refused the route."),
                is_error=True)
        filed = int(reply.get("filed") or 0)
        replaced = int(reply.get("replaced") or 0)
        return self._tool_result(
            f"Filed {filed} steps of the route; replaced {replaced} waiting "
            "steps. Dark Army starts and merges them in order by itself and "
            "wakes you only when judgement is needed.")

    def handle_stdio_message(self, msg) -> None:
        if not isinstance(msg, dict):
            # A JSON array parses and then dies on `.get`. It cannot carry an
            # id, but JSON-RPC still owes an answer — and the read loop owes
            # itself a next iteration.
            self.send({"jsonrpc": "2.0", "id": None,
                       "error": {"code": -32600,
                                 "message": "invalid request: not an object"}})
            return
        method, mid = msg.get("method"), msg.get("id")
        params = msg.get("params")
        if params is not None and not isinstance(params, dict):
            # Every branch below assumes an object (`params.get`, `call_tool`).
            # Refuse the one message rather than crash out of the loop.
            if mid is not None:
                self.send({"jsonrpc": "2.0", "id": mid,
                           "error": {"code": -32602,
                                     "message": "params must be an object"}})
            return

        if method == "initialize":
            version = (msg.get("params") or {}).get("protocolVersion", "2025-06-18")
            self.send({"jsonrpc": "2.0", "id": mid,
                       "result": initialize_result(version, self.host,
                                                   self.name, self.active)})
        elif method == "notifications/initialized":
            if self.active:
                self.heartbeat(once=True)
        elif (method == "notifications/claude/channel/permission_request"
              and self.host == HOST_CLAUDE and self.active):
            params = msg.get("params") or {}
            rid = str(params.get("request_id") or "")
            if rid:
                self.pending[rid] = params
                # Relayed whole. `description` and `input_preview` are the
                # model's words about its own tool call and are treated as
                # untrusted all the way to the surface that renders them.
                self.notify_daemon({
                    "type": "channel_permission_request",
                    "port": self.port, "pid": os.getppid(),
                    "request_id": rid,
                    "tool_name": str(params.get("tool_name") or ""),
                    "description": str(params.get("description") or ""),
                    "input_preview": str(params.get("input_preview") or ""),
                    # Proof that these words are this channel's. After the
                    # long texts: the daemon logs the head of a bad line.
                    "secret": self.secret,
                })
        elif method == "tools/list":
            tools = tools_for_host(self.host, self.name) if self.active else []
            self.send({"jsonrpc": "2.0", "id": mid,
                       "result": {"tools": tools}})
        elif method == "tools/call":
            self.send({"jsonrpc": "2.0", "id": mid,
                       "result": self.call_tool(msg.get("params") or {})})
        elif method in ("prompts/list", "resources/list"):
            self.send({"jsonrpc": "2.0", "id": mid,
                       "result": {method.split("/")[0]: []}})
        elif mid is not None:
            # A request we do not implement must be answered — an unanswered id
            # is a client waiting forever.
            self.send({"jsonrpc": "2.0", "id": mid,
                       "error": {"code": -32601,
                                 "message": f"method not found: {method}"}})

    def run(self) -> None:
        resume = os.environ.pop(RESUME_ENV, "")
        resumed = False
        if self.active:
            resumed = bool(resume) and self._adopt(resume)
            if not resumed:
                self.listen()
            threading.Thread(target=self.serve_daemon, daemon=True).start()
            threading.Thread(target=self.heartbeat, daemon=True).start()
        if resumed:
            # Claude Code already holds the old list; this makes it ask again.
            self.send({"jsonrpc": "2.0",
                       "method": "notifications/tools/list_changed"})
        # A passive copy opens no socket and runs no thread: it answers the
        # handshake and the two tool methods on stdio, and nothing else.
        fd = self._stdin_fd() if self._script else None
        if fd is None:
            for line in self._in:
                self._handle_line(line)
            return
        buf = b""
        while True:
            ready, _, _ = select.select([fd], [], [], RELOAD_CHECK_SECONDS)
            if not ready:
                # Idle: nothing half-read, so a reload loses no message.
                if not buf and self._reload_due():
                    self._reload()
                continue
            chunk = os.read(fd, 65536)
            if not chunk:
                if buf:
                    self._handle_line(buf.decode("utf-8", "replace"))
                return
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                self._handle_line(line.decode("utf-8", "replace"))

    def _handle_line(self, line: str) -> None:
        line = line.strip()
        if not line:
            return
        try:
            msg = json.loads(line)
        except ValueError:
            return
        try:
            self.handle_stdio_message(msg)
        except Exception as exc:
            # A handler bug on one message must not end the process —
            # exiting here silently severs the session's only channel.
            # And a request is still answered: an unanswered id is a
            # session waiting until its client gives up (thirty minutes
            # for a tool call), so the failure goes back as an error.
            self._answer_failed(msg, exc)

    # -- reloading a replaced script (`RESUME_ENV`) ---------------------------

    def _stdin_fd(self):
        """The raw fd under stdin, or None for a test's in-memory stream."""
        try:
            return self._in.fileno()
        except (AttributeError, OSError, ValueError):
            return None

    def _reload_due(self) -> bool:
        """Whether the script on disk is a newer, whole, resumable channel."""
        if not (self._script and self.active and self.host == HOST_CLAUDE
                and self._sock is not None and self.secret):
            return False
        if self.pending:
            return False   # a prompt is open: its verdict must reach this port
        stamp = _file_stamp(self._script)
        if stamp is None or stamp == self._script_stamp:
            return False
        try:
            source = Path(self._script).read_text(encoding="utf-8")
            compile(source, self._script, "exec")
        except (OSError, SyntaxError, ValueError):
            return False   # half-written or broken: try again next idle tick
        if RESUME_ENV not in source or \
                'if __name__ == "__main__":' not in source[-400:]:
            # An older copy could not resume: it would take a new port and be
            # refused as a second claim. Stay on this one.
            self._script_stamp = stamp
            return False
        return True

    def _reload(self) -> None:
        """Re-exec the replaced script, handing over the port and the secret."""
        assert self._sock is not None
        read_fd, write_fd = os.pipe()
        try:
            os.write(write_fd, self.secret.encode("utf-8"))
        finally:
            os.close(write_fd)
        listen_fd = self._sock.fileno()
        try:
            os.set_inheritable(read_fd, True)
            os.set_inheritable(listen_fd, True)
            env = dict(os.environ)
            env[RESUME_ENV] = f"{listen_fd}:{read_fd}"
            os.execve(sys.executable,
                      [sys.executable, self._script] + self._argv, env)
        except OSError:
            # Exec refused: keep serving on the old copy, and do not retry
            # this same file every idle tick.
            os.set_inheritable(listen_fd, False)
            os.close(read_fd)
            self._script_stamp = _file_stamp(self._script)

    def _adopt(self, resume: str) -> bool:
        """Take over the port and secret a reloading predecessor handed down."""
        try:
            listen_text, pipe_text = resume.split(":", 1)
            listen_fd, pipe_fd = int(listen_text), int(pipe_text)
        except ValueError:
            return False
        try:
            chunks = []
            while True:
                chunk = os.read(pipe_fd, 4096)
                if not chunk:
                    break
                chunks.append(chunk)
            os.close(pipe_fd)
            secret = b"".join(chunks).decode("utf-8")
            sock = socket.socket(fileno=listen_fd)
            os.set_inheritable(listen_fd, False)
            port = sock.getsockname()[1]
        except (OSError, ValueError):
            return False
        if not secret or not port:
            return False
        self._sock, self.port, self.secret = sock, port, secret
        return True

    def _answer_failed(self, msg, exc) -> None:
        """Answer a request whose handler raised. A tool call gets an
        `isError` result the model can read; any other request a JSON-RPC
        error. A notification (no id) is owed nothing. Never raises."""
        try:
            if not isinstance(msg, dict) or msg.get("id") is None:
                return
            mid = msg.get("id")
            why = f"{type(exc).__name__}: {exc}"[:300]
            if msg.get("method") == "tools/call":
                self.send({"jsonrpc": "2.0", "id": mid,
                           "result": self._tool_result(
                               "Dark Army's channel failed on this call "
                               f"({why}) — nothing was stored.",
                               is_error=True)})
            else:
                self.send({"jsonrpc": "2.0", "id": mid,
                           "error": {"code": -32603,
                                     "message": f"internal error: {why}"}})
        except Exception:
            pass  # stdout itself is gone; there is nobody left to answer


def _file_stamp(path: str):
    """What says a file was replaced: inode, size and modification time."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_ino, st.st_size, st.st_mtime_ns)


def main(argv=None, script: str = "") -> None:
    host = host_from_argv(argv)
    name = name_from_argv(argv)
    if host == HOST_CLAUDE:
        # One `ps`, shared by the active decision and the heartbeat.
        parent = parent_command(os.getppid())
        active = is_active(parent, name, flagged=name_flag_present(argv))
    else:
        # Codex is registered once, under one name: always the active copy.
        parent, active = "", True
    ChannelServer(host=host, name=name, active=active, parent=parent,
                  script=script,
                  argv=sys.argv[1:] if argv is None else argv).run()


if __name__ == "__main__":
    main(script=os.path.realpath(__file__))
