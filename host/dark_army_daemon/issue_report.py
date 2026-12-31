"""The agent bug report, in a fixed format (`docs/agent-issues.md`).

Pure and stdlib-only: no I/O, no clock, no subprocess. This module is the
template (`compose_body`), the redaction (`redact`), the label table, the
title rule and every `gh` argv the daemon may run, plus the parsers for what
`gh` answers. The daemon (`daemon_issues.py`) does the running; nothing here
touches a socket, a file or the board.

**What reaches `gh`'s argv is a closed set**: fixed words, a label from
`LABELS`, a title that starts with `TITLE_PREFIX` and carries no control
character, search words of `[a-z0-9 ]` only, and a body path inside
`ISSUE_DRAFTS_DIR`. The body never rides argv. Anything else raises
`ValueError`.
"""
from __future__ import annotations

import base64
import json
import os
import re
from typing import Optional

from .paths import ISSUE_DRAFTS_DIR

#: Two reports a run, and a deduplicated report is not one of them.
MAX_ISSUES_PER_RUN = 2
TITLE_PREFIX = "Bug: "
MAX_TITLE_CHARS = 110
GH_TIMEOUT_SECONDS = 20
MAX_EVIDENCE_LINES = 40
MAX_BODY_CHARS = 7000
MAX_BLOCK_CHARS = 500
MAX_NOTE_CHARS = 200

#: Where a `gh` binary lives on a Mac whose LaunchAgent has no PATH. One list
#: in `host/`: whichever card lands a second `gh` caller reuses this one.
GH_CANDIDATES = (
    "/opt/homebrew/bin/gh",
    "/usr/local/bin/gh",
    "/usr/bin/gh",
)

ISSUE_CAP_REFUSAL = (
    "this run has already filed two bug reports — list the rest under "
    "Follow-ups not filed")

FIELD_LIMITS = {
    "title": 100,
    "what_happened": 1500,
    "what_you_wanted": 800,
    "how_to_reproduce": 1500,
    "evidence": 2000,
    "cost": 300,
}
_REQUIRED = ("title", "what_happened", "what_you_wanted", "how_to_reproduce")
SEVERITIES = ("P1", "P2", "P3")
DEFAULT_SEVERITY = "P2"
FOUND_BY = ("coordinator", "bc-implementer", "bc-verifier", "bc-bug-auditor",
            "bc-integration-reviewer", "bc-security-reviewer")
DEFAULT_FOUND_BY = "coordinator"

#: `(name, colour, description)`: the only strings that ever reach `gh` as a
#: label. A missing one is created on first use; an existing one is never
#: edited.
LABELS = (
    ("P1: next", "B60205", "Fix next"),
    ("P2: soon", "D93F0B", "Fix soon"),
    ("P3: later", "FBCA04", "Fix when there is time"),
    ("agent-found", "5319E7", "Found by an agent run"),
    ("agent-ready", "0E8A16", "Concrete steps to reproduce; an agent can pick it up"),
)
_SEVERITY_LABEL = {"P1": "P1: next", "P2": "P2: soon", "P3": "P3: later"}

HEADINGS = ("## What happened", "## What you wanted", "## How to reproduce",
            "## Evidence", "## Cost", "## Found by")

#: What `redact` leaves where it took something out.
SECRET_MARK = "[secret removed]"
ENV_MARK = "[environment line removed]"
PROJECT_MARK = "<project>"
OUTSIDE_MARK = "<path outside the project>"


def gh_env(base) -> dict:
    """`base` (the caller passes `clean_env()`) with the four settings that keep
    `gh` from prompting, paging, colouring or checking for updates. Never a
    token: `gh` finds its own sign-in in the keyring."""
    out = dict(base or {})
    out.update({"GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1",
                "NO_COLOR": "1", "GH_PAGER": "cat"})
    return out


# --- the fields ------------------------------------------------------------

def _clip(value, limit: int) -> str:
    text = str(value if value is not None else "").replace("\r\n", "\n")
    text = text.replace("\x00", "")
    return text.strip()[:limit]


def clean_fields(raw) -> dict:
    """Clamp every field; `refusal` is a sentence when a required field is
    missing, else `''`. An unknown `severity` / `found_by` takes its default."""
    raw = raw if isinstance(raw, dict) else {}
    out: dict = {}
    for key, limit in FIELD_LIMITS.items():
        out[key] = _clip(raw.get(key), limit)
    out["title"] = " ".join(out["title"].split())
    if out["title"].lower().startswith(TITLE_PREFIX.strip().lower()):
        out["title"] = out["title"][len(TITLE_PREFIX.strip()):].lstrip(": ").strip()
    lines = out["evidence"].split("\n")
    out["evidence"] = "\n".join(lines[:MAX_EVIDENCE_LINES])
    severity = str(raw.get("severity") or "").strip().upper()
    out["severity"] = severity if severity in SEVERITIES else DEFAULT_SEVERITY
    found = str(raw.get("found_by") or "").strip()
    out["found_by"] = found if found in FOUND_BY else DEFAULT_FOUND_BY
    out["reproducible"] = raw.get("reproducible") is True
    missing = [k.replace("_", " ") for k in _REQUIRED if not out[k]]
    out["refusal"] = (
        "a bug report needs its " + ", ".join(missing) if missing else "")
    return out


def labels_for(severity, reproducible) -> list:
    """Label names from `LABELS` only."""
    sev = str(severity or "").strip().upper()
    names = [_SEVERITY_LABEL.get(sev, _SEVERITY_LABEL[DEFAULT_SEVERITY]),
             "agent-found"]
    if reproducible is True:
        names.append("agent-ready")
    return names


# --- redaction -------------------------------------------------------------

_PEM = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
    re.S)
_TOKEN_SHAPES = tuple(re.compile(p) for p in (
    r"\bgh[pousr]_[A-Za-z0-9]{16,}",
    r"\bgithub_pat_[A-Za-z0-9_]{20,}",
    r"\bsk-ant-[A-Za-z0-9_-]{10,}",
    r"\bsk-[A-Za-z0-9]{20,}",
    r"\bphx_[A-Za-z0-9]{20,}",
    r"\bxox[abpr]-[A-Za-z0-9-]{10,}",
    r"\bAKIA[0-9A-Z]{16}\b",
    r"\bAIza[0-9A-Za-z_-]{35}",
    r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+",
    r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}",
))
# A keyword inside `client_secret` or `AUTH_TOKEN` starts after the `_` / `-`,
# which the lookbehind allows. A joined-up name (`clientSecret`, `clientSECRET`,
# `awsSecretAccessKey`, `AWSSecretKey`) is one to six words, then a keyword in
# any capitals: each word takes its lower-case run whole (possessive), so what
# follows it starts with a capital and `mytoken` is left alone. The words and the
# `_suffix` parts are capped, or a long `token_token_…` is read again from every
# keyword in it, which is quadratic. A bare `key` is never a keyword, only the
# compound forms, and neither is `pass` (`pass: 12`).
_KEY_OF = r"(?:private|secret|access|auth|signing|encryption)"
_NAME = (
    r"(?:(?i:" + _KEY_OF + r"[_-]key|password|passwd|pwd|secret|token|api[_-]?key)"
    r"|" + _KEY_OF + r"(?:Key|KEY)"
    r"|(?:[A-Z]?[a-z0-9]++|[A-Z]+(?=APIKey|[A-Z][a-z])){1,6}?"
    r"(?i:secret|token|password|passwd|pwd|api[_-]?key|" + _KEY_OF + r"key))"
    r"[sS]?(?:[_-][A-Za-z0-9]+){0,8}+")
# A quote as JSON inside a string writes it: `"`, `\"` or `\\\"`.
_QUOTE = r"\\{0,3}[\"']"
# The start of another `name:` that has a value of its own, on the same line. A
# quote in front counts only with one behind it: `"token: a b"` is a quoted value.
# An `=` counts with a value straight after it or a space on both sides, or the
# padding of `Hunter2Pwd=` would read as a name and leave the secret.
_WHOLE_NAME = r"(?:[A-Za-z0-9]++[_-]){0,8}" + _NAME
_NEXT_NAME = (r"(?:" + _QUOTE + _WHOLE_NAME + _QUOTE + r"|" + _WHOLE_NAME
              + r"(?:" + _QUOTE + r")?)(?:[ \t]*:[ \t]*|[ \t]+=[ \t]*|=)"
              r"(?!\\{0,3}[\"'](?:[\s,;&)}\]>]|$))(?!\\(?!\\{0,2}[\"']))"
              r"(?=[^\w\s]{0,4}\w)"
              r"[^\s=,;&|)}\]>]")
_CLOSER = r"[)\]}>.,;:!?|&`*]"


def _quoted(n: int) -> str:
    """A quoted value: up to the same quote with the same backslashes, or the
    end of the line. A quote behind one more backslash belongs to the value,
    unless another name follows before the next quote: a value ending in a
    backslash (`"C:\" token="x"`) must not take the next value's opening quote."""
    shut = r"(?P=slash%d)(?P=quote%d)" % (n, n)
    return (r"(?P<slash%d>\\{0,3})(?P<quote%d>[\"'])" % (n, n)
            + r"(?:(?!(?<!\\)" + shut + r")"
            r"(?!" + shut + r"[^\n\"']*?(?<![A-Za-z0-9])" + _NEXT_NAME + r")"
            r"[^\n])*+(?:" + shut + r")?")


# What is glued onto a mark an earlier rung left goes with it, quoted or not.
# Punctuation or a quote that closes something around the mark does not: a text
# is cleaned again at the press, and a mark on its own must survive that.
_GLUED = (
    r"(?:(?!(?:" + _CLOSER + r"|" + _QUOTE + r"){0,8}+(?:\s|$)"
    r"|" + _CLOSER + r"++" + _QUOTE + r"|" + _QUOTE + _CLOSER
    + r"|" + _NEXT_NAME + r")"
    r"(?:(?<![)}>,;])" + _quoted(1) + r"|[^\s\"']++))*+")
# Never the next name as the value: in `pwd: token: abc` the value is `abc`, and
# in `clientSECRET: (password: abc)` too, whatever opens in front of the name.
_KEYWORD = re.compile(
    r"(?<![A-Za-z0-9])(" + _NAME + r")((?:" + _QUOTE + r")?)(\s*[:=]\s*)"
    r"(?![^A-Za-z0-9\s\"'\\]{0,3}" + _NEXT_NAME + r")"
    r"(?P<value>(?i:\[secret removed\])" + _GLUED
    # `password= x` may be a name and its value or a padded secret and a word:
    # both go, unless the word opens another field.
    + r"|[^A-Za-z0-9\s\"'\\]{0,3}" + _WHOLE_NAME + r"=[ \t]+"
    r"(?!(?:" + _QUOTE + r")?" + _WHOLE_NAME + r"(?:" + _QUOTE + r")?[ \t]*[:=])"
    r"(?:" + _quoted(3) + r"|[^\s\"'=][^\s\"']*+)"
    + r"|" + _quoted(2) + r"|[^\s\"']+)")
# Closing punctuation after the mark is no secret: `{token: [secret removed]}`
# is already clean and keeps its bracket.
_PLACEHOLDER = re.compile(r"\[secret removed\][)\]}>.,;:!?|&*`]*|<[^<>\s]*>")
# The scheme starts only where a run of scheme characters starts, and is
# taken whole (possessive): `\b[a-z][a-z0-9+.-]*://` restarted at every `-`
# inside a long `a-a-a-…` run and re-read the rest of it, which is quadratic
# (a 16 000-character run took over half a second; CI failed on it).
_URL_USERINFO = re.compile(
    r"(?i)(?<![a-z0-9+.-])([a-z][a-z0-9+.-]*+://)[^/\s:@]+:[^/\s@]+@")
_ENV_LINE = re.compile(r"(?m)^[ \t]*(?:export[ \t]+)?[A-Z][A-Z0-9_]{2,}=.*$")
_OUTSIDE_TAIL = r"[^\s'\"`)\]>,;]*"


# `Basic <credential>`, with or without its `Authorization:` label. Markdown and
# quotes may sit around the scheme or in front of the value, and stay. Group 3
# is a placeholder already there, group 4 the value, which a closing tag ends.
# Every run is taken whole (possessive), so the scan stays linear.
_BASIC = re.compile(
    r"(?i)(?<![A-Za-z0-9])(authorization[\"'`]?\s*[:=]\s*[\"'`]?)?"
    r"(basic[`*]*+[ \t]+[`*\"']*+)"
    r"(\[secret removed\]|<[^<>\s]*>)?+"
    r"((?:[^\s\"'`\\<]|<(?!/))*+)")
#: Punctuation and markdown that may follow a value without being part of it.
_BASIC_TAIL = ".,;:!?|)]}>*\u2026\u201d\u2019\u00bb"
_BASE64_RUN = re.compile(r"[A-Za-z0-9+/_-]*+=*+")


# curl's user option, only inside a curl command: `-u` means something else to
# docker, sort and git. The command runs to the end of its last continued line,
# past a pipe, because a quoted `;` or `|` would end it too early.
_CURL = re.compile(r"(?<![\w.-])curl(?![\w.-])(?:\\\r?\n|[^\n])*+")
# `--user v`, `--user=v`, `-u v`, `-uv`, `u` last in a bundle of curl's options
# that take no value (`-sSu v`), and a quoted option (`'-u' 'v'`, `"-u", "v"`,
# the same with escaped quotes). Every repeat is possessive but the short bundle,
# so the scan stays linear.
_CURL_GAP = r"(?:[ \t]|\\\r?\n)"
_CURL_SHUT = r"\\?[\"'](?:,[ \t]*+|" + _CURL_GAP + r"++)"
# The value is one shell word, any number of pieces: `"..."`, `'...'`, `$'...'`,
# `\"...\"`, the mark an earlier rung left, and bare characters. A quote in the
# middle of a word that looks like it closes something around the command
# (`sh -c "curl -u a:b" url`) ends the word, and so does the punctuation a
# printed list puts after a closing quote or the mark.
_CURL_STOP = r"(?:[\s\]})>,;|&]|$)"
_CURL_QUOTED = (r"(?:\"(?:[^\"\\\n]|\\(?:\r?\n|[^\n]))*+\"?"
                r"|\$'(?:[^'\\\n]|\\[^\n])*+'?|'[^'\n]*+'?)")
_CURL_ESCAPED = r"\\\"(?:[^\"\\\n]|\\(?!\")[^\n])*+"
_CURL_WORD = (
    r"(?:" + _CURL_ESCAPED + r"(?:\\\")?|" + _CURL_QUOTED + r")?+"
    r"(?:(?!(?:(?<=[\"'])|(?<=\[secret removed\]))[\]})>,;|&]++(?:\s|$|\\?[\"']))"
    r"(?:\[secret removed\]"
    r"|(?:(?<=:)|(?![\"']" + _CURL_STOP + r"))" + _CURL_QUOTED +
    r"|(?:(?<=:)|(?!\\\"" + _CURL_STOP + r"))" + _CURL_ESCAPED + r"\\\""
    r"|(?<=:)" + _CURL_ESCAPED +
    r"|\\(?![\"']" + _CURL_STOP + r")(?:\r?\n|[^\n])"
    r"|[^\s\"'`\\]))*+")
_CURL_USER = re.compile(
    r"(?<![\w-])((?:--user(?:" + _CURL_SHUT + r"|=|" + _CURL_GAP + r"++)"
    r"|-[0-9#aBGIJLNOpRSZfgijklnqsv]*?u(?:" + _CURL_SHUT + r"|" + _CURL_GAP + r"*+)))"
    r"(" + _CURL_WORD + r")")
# The mark keeps the punctuation left after it (`"[secret removed]"]` loses its
# quotes, not its bracket), so a second pass must read that as already clean.
_CURL_PLACEHOLDER = re.compile(
    r"(?:\[secret removed\][)\]}>.,;|&]*|<[^<>\s]*>"
    r"|\$\{?[A-Za-z_][A-Za-z0-9_]*\}?)?")


#: The shortest start of a known secret taken out at the end of a clipped text.
MIN_CUT_CHARS = 8


def _is_basic(run: str) -> bool:
    """Whether a bare word is base64 of readable `user:password` text."""
    word = run.rstrip("=").replace("-", "+").replace("_", "/")
    try:
        plain = base64.b64decode(word + "=" * (-len(word) % 4),
                                 validate=True).decode("utf-8")
    except ValueError:  # binascii.Error and UnicodeDecodeError are ValueErrors
        return False
    return ":" in plain and plain.isprintable()


def _cut_secret(text: str, secret: str) -> int:
    """How many characters of `secret`'s start end `text`, or 0. Fields are
    clipped before they are redacted, and a clip through a known secret leaves
    a start that no longer matches it whole."""
    for size in range(min(len(secret) - 1, len(text)), MIN_CUT_CHARS - 1, -1):
        if text.endswith(secret[:size]):
            return size
    return 0


def _sub(pattern, repl, text):
    new, n = pattern.subn(repl, text)
    return new, n


def redact(text, *, root: str = "", home: str = "", known_secrets=()) -> tuple:
    """`(text, count)`: what is left after the nine rungs, and how many
    replacements it took. Never raises; if a rung somehow fails the whole text
    is withheld, because a half-redacted report is the one thing to avoid."""
    original = str(text if text is not None else "")
    try:
        out = original
        count = 0
        for secret in known_secrets or ():
            secret = str(secret or "")
            if len(secret) >= 16 and secret in out:
                count += out.count(secret)
                out = out.replace(secret, SECRET_MARK)
            if len(secret) >= 16:
                cut = _cut_secret(out, secret)
                if cut:
                    count += 1
                    out = out[:-cut] + SECRET_MARK
        out, n = _sub(_PEM, SECRET_MARK, out)
        count += n
        for shape in _TOKEN_SHAPES:
            out, n = _sub(shape, SECRET_MARK, out)
            count += n

        def basic(m):
            label, scheme, mark, value = m.groups("")
            if label:
                # Loose: whatever follows goes, bar the closing punctuation.
                taken = value.rstrip(_BASIC_TAIL)
            else:
                # With no label, "Basic" is an ordinary English word, so the
                # base64 run must decode to readable `user:password` text.
                taken = _BASE64_RUN.match(value).group(0)
                if not _is_basic(taken):
                    taken = ""
            if not taken:
                return m.group(0)
            basic.n += 1
            return label + scheme + SECRET_MARK + value[len(taken):]
        basic.n = 0
        out = _BASIC.sub(basic, out)
        count += basic.n

        def curl_user(m):
            option, value = m.groups()
            # `$'...'` is a quoted string, not a variable named after its text.
            parts = re.sub(r"(?<![^:])\$(?=[\"'])|\\\r?\n|[\"'\\]", "",
                           value).split(":")
            if all(_CURL_PLACEHOLDER.fullmatch(part) for part in parts):
                return m.group(0)
            curl_user.n += 1
            return option + SECRET_MARK
        curl_user.n = 0
        out = _CURL.sub(lambda m: _CURL_USER.sub(curl_user, m.group(0)), out)
        count += curl_user.n
        # Whole assignment lines first, so one line is one replacement and
        # the keyword rung only meets what is left mid-line.
        out, n = _sub(_ENV_LINE, ENV_MARK, out)
        count += n

        def keyword(m):
            if _PLACEHOLDER.fullmatch(m.group("value").strip("\\\"'")):
                return m.group(0)
            keyword.n += 1
            return "".join(m.group(1, 2, 3)) + SECRET_MARK
        keyword.n = 0
        out = _KEYWORD.sub(keyword, out)
        count += keyword.n
        out, n = _sub(_URL_USERINFO, r"\1", out)
        count += n
        root = str(root or "").rstrip("/")
        if len(root) > 1 and root in out:
            count += out.count(root)
            out = out.replace(root, PROJECT_MARK)
        alts = [re.escape(p) for p in (
            "/Users/", "/private/", "/var/folders/", "/Volumes/", "/opt/",
            "/home/", "/tmp/")]
        home = str(home or "").rstrip("/")
        if len(home) > 1:
            alts.append(re.escape(home) + "(?=/|$|\\s)")
        alts.append("~/")
        pattern = re.compile(r"(?<![\w.<>/-])(?:file://)?(?:" + "|".join(alts) + ")"
                             + _OUTSIDE_TAIL)
        out, n = _sub(pattern, OUTSIDE_MARK, out)
        count += n
        return out, count
    except Exception:  # noqa: BLE001 - never leak: withhold the text instead
        return "[text withheld: it could not be checked for secrets]", 1


# --- the template ----------------------------------------------------------

def _fence(text: str) -> str:
    return text.replace("```", "'''")


def compose_body(fields: dict, found_by_block: str, cost_block: str,
                 redacted_count: int) -> str:
    """The six headings in order, then one footer line. At most
    `MAX_BODY_CHARS`: the longest free text is shortened until it fits."""
    fields = fields if isinstance(fields, dict) else {}
    parts = {k: str(fields.get(k) or "").strip()[:lim]
             for k, lim in FIELD_LIMITS.items()}
    parts["evidence"] = "\n".join(
        parts["evidence"].split("\n")[:MAX_EVIDENCE_LINES])
    found = str(found_by_block or "").strip()[:MAX_BLOCK_CHARS]
    cost = str(cost_block or "").strip()[:MAX_BLOCK_CHARS]
    try:
        removed = max(0, int(redacted_count))
    except (TypeError, ValueError):
        removed = 0
    footer = ("Filed by Dark Army from an agent run; %d thing%s removed "
              "before filing." % (removed, " was" if removed == 1 else "s were"))

    def build() -> str:
        cost_all = "\n\n".join(x for x in (cost, parts["cost"]) if x) or "unknown"
        return "\n".join([
            HEADINGS[0], "", parts["what_happened"], "",
            HEADINGS[1], "", parts["what_you_wanted"], "",
            HEADINGS[2], "", parts["how_to_reproduce"], "",
            HEADINGS[3], "", "```", _fence(parts["evidence"]) or "none", "```", "",
            HEADINGS[4], "", cost_all, "",
            HEADINGS[5], "", found or "unknown", "",
            footer])

    body = build()
    shrinkable = ("evidence", "cost", "how_to_reproduce", "what_happened",
                  "what_you_wanted")
    while len(body) > MAX_BODY_CHARS:
        key = max(shrinkable, key=lambda k: len(parts[k]))
        if not parts[key]:
            body = body[:MAX_BODY_CHARS]
            break
        parts[key] = parts[key][:max(0, len(parts[key]) - max(
            20, len(body) - MAX_BODY_CHARS))]
        body = build()
    return body


# --- the title rule (loop.py dedup's, exactly) -------------------------------

def normalise_title(title) -> list:
    """Lower-cased tokens of three or more characters or holding a digit,
    without a leading `bug:`, `friction:` or `scout:`."""
    text = str(title or "").strip().lower()
    text = re.sub(r"^(bug|friction|scout):\s*", "", text)
    return [w for w in re.findall(r"[a-z0-9]+", text)
            if len(w) >= 3 or any(c.isdigit() for c in w)]


def similar(a, b) -> bool:
    wa, wb = normalise_title(a), normalise_title(b)
    if wa == wb:
        return bool(wa) or str(a or "").strip().lower() == str(b or "").strip().lower()
    sa, sb = set(wa), set(wb)
    if not sa or not sb:
        return False
    return len(sa & sb) / float(len(sa | sb)) >= 0.6


# --- argv ------------------------------------------------------------------

_WORDS = re.compile(r"[a-z0-9][a-z0-9 ]*")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _gh(gh) -> str:
    gh = str(gh or "")
    if not gh.startswith("/") or _CONTROL.search(gh):
        raise ValueError("gh must be an absolute path")
    return gh


def argv_repo_view(gh) -> list:
    return [_gh(gh), "repo", "view", "--json",
            "nameWithOwner,visibility,hasIssuesEnabled,url"]


def argv_auth_status(gh) -> list:
    return [_gh(gh), "auth", "status"]


def argv_issue_search(gh, words) -> list:
    words = " ".join(str(words or "").split())
    if not _WORDS.fullmatch(words):
        raise ValueError("search words must be [a-z0-9 ] and not start with -")
    return [_gh(gh), "issue", "list", "--state", "open", "--search",
            words + " in:title", "--json", "number,title,url", "--limit", "30"]


def argv_label_list(gh) -> list:
    return [_gh(gh), "label", "list", "--json", "name", "--limit", "200"]


def argv_label_create(gh, name) -> list:
    for label, colour, description in LABELS:
        if label == name:
            return [_gh(gh), "label", "create", label, "--color", colour,
                    "--description", description]
    raise ValueError("not a label in the table")


def _inside_drafts(body_path) -> bool:
    try:
        folder = os.path.realpath(str(ISSUE_DRAFTS_DIR))
        path = os.path.realpath(str(body_path))
        return os.path.commonpath([folder, path]) == folder and path != folder
    except (ValueError, OSError):
        return False


def argv_issue_create(gh, title, body_path, labels) -> list:
    title = str(title or "")
    if (not title.startswith(TITLE_PREFIX) or _CONTROL.search(title)
            or len(title) > MAX_TITLE_CHARS
            or not title[len(TITLE_PREFIX):].strip()):
        raise ValueError("a title needs the Bug: prefix, no control "
                         "characters and at most 110 characters")
    known = {name for name, _c, _d in LABELS}
    labels = list(labels or ())
    if any(label not in known for label in labels):
        raise ValueError("not a label in the table")
    if not _inside_drafts(body_path):
        raise ValueError("the body file must sit in the issue-drafts folder")
    argv = [_gh(gh), "issue", "create", "--title", title,
            "--body-file", str(body_path)]
    for label in labels:
        argv += ["--label", label]
    return argv


# --- what gh answers --------------------------------------------------------

def _load(data):
    try:
        text = data.decode("utf-8", "replace") if isinstance(
            data, (bytes, bytearray)) else str(data or "")
        return json.loads(text)
    except ValueError:
        return None


def parse_repo(data) -> Optional[dict]:
    """`{name, visibility, issues_enabled, url}`, or `None` when the answer is
    not a repository."""
    obj = _load(data)
    if not isinstance(obj, dict) or not obj.get("nameWithOwner"):
        return None
    return {"name": str(obj.get("nameWithOwner") or ""),
            "visibility": str(obj.get("visibility") or "").upper(),
            "issues_enabled": obj.get("hasIssuesEnabled") is True,
            "url": str(obj.get("url") or "")}


def parse_issue_list(data) -> list:
    obj = _load(data)
    out = []
    if isinstance(obj, list):
        for row in obj:
            if not isinstance(row, dict):
                continue
            url = str(row.get("url") or "")
            try:
                number = int(row.get("number"))
            except (TypeError, ValueError):
                continue
            out.append({"number": number, "title": str(row.get("title") or ""),
                        "url": url})
    return out


_CREATED = re.compile(
    r"https://([A-Za-z0-9.-]+)/[\w.-]+/[\w.-]+/issues/(\d+)")


def _host(url: str) -> str:
    m = re.match(r"https://([A-Za-z0-9.-]+)(?:/|$)", str(url or ""))
    return m.group(1).lower() if m else ""


def parse_created_url(data, repo_url: str = "") -> Optional[tuple]:
    """`(url, number)` from `gh issue create`'s stdout, or `None`. The text is
    the URL and nothing else, and its host is the repository's own."""
    try:
        text = data.decode("utf-8", "replace") if isinstance(
            data, (bytes, bytearray)) else str(data or "")
    except (AttributeError, UnicodeError):
        return None
    text = text.strip()
    m = _CREATED.fullmatch(text)
    if not m:
        return None
    if not _host(repo_url) or m.group(1).lower() != _host(repo_url):
        return None
    return text, int(m.group(2))


def line_for(state, number=0, note="") -> str:
    """The one sentence both clients draw verbatim."""
    note = " ".join(str(note or "").split())[:MAX_NOTE_CHARS]
    try:
        n = int(number)
    except (TypeError, ValueError):
        n = 0
    if state == "opened":
        return "Opened as GitHub issue #%d." % n if n else "Opened on GitHub."
    if state == "duplicate":
        return ("Already open on GitHub as issue #%d." % n if n
                else "Already open on GitHub.")
    if state == "opening":
        return "Opening on GitHub now."
    if state == "failed":
        return "Not opened on GitHub: %s" % (note or "something went wrong.")
    if state == "held":
        return note or ("Waits for you: press Open as GitHub issue to "
                        "publish this report.")
    return ""
