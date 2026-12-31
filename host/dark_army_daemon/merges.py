"""Reviewing and merging a Done card's branch — the pure half.

A Done card keeps the memory of its branch (`docs/card-worktrees.md`, *Review
and merge*). This module holds every *decision* about landing it on the local
main line: the git argv, the parsers, every bound and the sentences both
clients draw verbatim. It runs no subprocess, opens no file and imports
nothing from the daemon but `work_record` and `worktrees`, whose `_git` head
every argv here is built on — so `--no-optional-locks` and `core.quotePath=false`
ride every call. **The git argv live in three pure modules, `work_record.py`,
`worktrees.py` and this one; every call runs through `BobDaemon._run_git`.**

The shape of a merge, so the argv below read in order: the merge commit is
built in the card's *own* folder, detached at the trunk's tip, so the person's
main checkout is never mid-anything; the project's check script runs there;
and only then does the trunk move, by a fast-forward onto that very commit
(or a guarded `update-ref` where the trunk is checked out nowhere). Nothing
here pushes, and nothing here discards: the branch is deleted with the safe
form only, after the merge.
"""

from __future__ import annotations

import json
import os
import re
import time
import unicodedata

from . import tests_first, work_record, worktrees

#: The main line when `origin/HEAD` names none and a local `main` exists.
TRUNK_DEFAULT = "main"
#: The merge commit and the guarded move of the trunk. A conflict-free merge
#: of a large branch takes seconds; the fast-forward checks files out.
MERGE_TIMEOUT_SECONDS = 120.0
FF_TIMEOUT_SECONDS = 60.0
#: The person's optional check script, relative to the root, under the setup
#: script's rules (`docs/card-worktrees.md`, *The setup script*).
MERGE_CHECK_SCRIPT = ".dark-army/merge-check.sh"
#: The checks' whole budget (a project's test suite).
MERGE_CHECK_TIMEOUT_SECONDS = 1800.0
#: The limit on Dark Army's own landing check: a backstop above the two budgets
#: `tools/landing_check.py` keeps itself (3000 s waiting in the test queue,
#: 2400 s testing), with 600 s for git, picking a phone and ending runs.
LANDING_CHECK_TIMEOUT_SECONDS = 6000.0
#: How much of the check script's output the log keeps.
MAX_MERGE_LOG_BYTES = 256_000
#: Paths named in one sentence before "and N more".
MAX_LISTED_PATHS = 8
#: Commits the Changes view lists.
MAX_COMMITS = 100
#: The card's title in the merge commit's subject, in characters.
MAX_TITLE_CHARS = 72

#: What `merge_state` can hold. `""` is "nothing has happened"; `merging` is
#: never stored — the snapshot composes it from the running set.
STATES = ("", "blocked", "conflict", "checks_failed", "merged")
#: The two stored states the Fix press answers.
FIX_STATES = ("conflict", "checks_failed")
#: Snapshot-only, like `merging`: a `blocked` stop whose note is
#: `OVERLAP_REFUSAL` — the main checkout's unsaved edits clash with the
#: merge. Never stored (the stored state stays `blocked`, so an older build
#: reads it as before); the Fix press answers it too (`FIXABLE_STATES`).
SNAPSHOT_UNSAVED = "unsaved"
#: Snapshot-only, like `unsaved`: a `blocked` stop whose note is exactly
#: `DIRTY_FOLDER_REFUSAL` — the card's own folder holds work nobody
#: committed. Never stored, never in `STATES`; the Fix press answers it by
#: having the card's assistant commit that work on the card's branch. An
#: edited carried pack copy is `CARRIED_COPY_EDITED_REFUSAL` instead and is
#: never fixable: `git status` cannot see it, so a Fix would go round in
#: circles.
SNAPSHOT_FOLDER_DIRTY = "folder_dirty"
#: Every state, stored or composed by `fix_state`, the Fix press answers.
FIXABLE_STATES = FIX_STATES + (SNAPSHOT_UNSAVED, SNAPSHOT_FOLDER_DIRTY)
SNAPSHOT_MERGING = "merging"
#: Snapshot-only like `merging`: a card waiting its turn in a batch. Never
#: stored, never in `STATES`.
SNAPSHOT_QUEUED = "queued"
#: What `review_verdict` can hold.
VERDICTS = ("", "ship", "stop")

#: The files outside the work tree that mean the root is busy with something.
ROOT_BUSY_MARKERS = ("MERGE_HEAD", "rebase-merge", "rebase-apply",
                     "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG")
#: What a folder must not hold before a merge is built in it.
MID_MERGE_MARKERS = ("MERGE_HEAD", "rebase-merge", "rebase-apply")

#: Every key the Changes read carries, in a closed set.
CHANGES_KEYS = (
    "available", "card_id", "branch", "trunk", "merge_base", "branch_tip",
    "ahead", "behind", "commits", "files", "files_total", "files_truncated",
    "commits_truncated", "merge_offered", "merge_refusal", "merge_state",
    "merge_note", "review", "generated_at", "reason")
COMMIT_KEYS = ("sha8", "author", "at", "subject")
FILE_ROW_KEYS = ("path", "added", "removed", "binary", "is_test")
DIFF_KEYS = ("available", "path", "text", "truncated", "reason")
REVIEW_KEYS = ("verdict", "tip", "current", "rubric_lines")

#: The pull-request rubric a review writes under its `VERDICT:` line
#: (`docs/card-worktrees.md`, *The review carries the pull-request rubric*):
#: the two doors, the three cleanup words and the six fields, by their keys
#: in the stored JSON (`review_rubric`, board schema v37).
DOORS = ("two-way", "one-way")
CLEANUPS = ("none", "needed", "done")
RUBRIC_KEYS = ("intent", "door", "cleanup", "delete", "recap", "risk")
#: One field's words are cut here; the stored JSON and the merge commit's
#: body have their own ceilings, so reviewer text is bounded three times.
RUBRIC_FIELD_MAX_CHARS = 300
MAX_RUBRIC_JSON_CHARS = 4000
MAX_BODY_CHARS = 2000
#: How many labelled lines under the `VERDICT:` line are read for the block;
#: a hard-wrapped continuation does not count (its field's cap bounds it).
RUBRIC_MAX_LINES = 12
#: A safety bound on every non-blank line scanned, wraps included — generous
#: so a well-formed form never reaches it.
RUBRIC_MAX_SCAN_LINES = 60

_TIP = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")
_VERDICT = re.compile(r"^\s*VERDICT:\s*(SHIP|STOP)\b", re.IGNORECASE)
_WAIT_VERDICT = re.compile(r"^\s*VERDICT:\s*WAIT\b", re.IGNORECASE)
_SPACES = re.compile(r"\s+")
#: A rubric line: `Label: value`, a leading `-` / `*` bullet and `**` bold
#: already taken off.
_RUBRIC_LINE = re.compile(r"^([A-Za-z][A-Za-z \-]{0,40}?)\s*:\s*(.*)$")
#: The labels a rubric line may carry, normalised (lower case, hyphens as
#: spaces) to the stored key.
_RUBRIC_LABELS = {"intent": "intent", "door": "door", "cleanup": "cleanup",
                  "what to delete": "delete", "system recap": "recap",
                  "recap": "recap", "risk": "risk"}
#: The words `missing` names, in the order the form lists them.
_RUBRIC_NAMES = (("intent", "Intent"), ("door", "Door"),
                 ("cleanup", "Cleanup"), ("recap", "System recap"),
                 ("risk", "Risk"))
_DOOR_WORD = re.compile(r"^(one|two)[\s\-]?way\b", re.IGNORECASE)
_CLEANUP_WORD = re.compile(r"^(none|needed|done)\b", re.IGNORECASE)
#: A run of text that names a place on this Mac: the home folder's `~`
#: (`~/`, `~name/`), `$HOME` / `${HOME}`, or an absolute path under one of
#: the roots a private file lives in, in any case. Each must begin a token
#: — not after a word character, `/`, `.` or `:` — so a relative path
#: (`host/tmp/cache`), a URL's path and `~5/10` survive. `/Users/` and
#: `/Volumes/`, in any case, are caught wherever they start (`a/Users/r/x`,
#: `file:///users/r/x`): a relative `api/users/list` is scrubbed with them,
#: the price of never leaking a user name.
_PRIVATE_PATH = re.compile(
    r"(?:(?<![\w/.:~$])(?:\$\{?HOME\}?|~(?:[A-Za-z_][\w.\-]*)?|/Users"
    r"|/home|/private|/var|/tmp|/Volumes)|/Users|/Volumes)"
    r"/[^\s'\"`<>()\[\]{}]*", re.IGNORECASE)
#: A URL's `user@` or `user:password@`; group 1 is the scheme, which stays
#: with the host. The scheme is anchored and bounded (32 characters): an
#: unbounded one is quadratic on a long `a.a.a.` run.
_URL_USERINFO = re.compile(
    r"(?i)(?<![a-z0-9+.\-])([a-z][a-z0-9+.\-]{0,31}://)(?:[^\s/@?#<>]+@)+")
#: A GitHub issue, pull-request or discussion URL; code and commit URLs, and
#: the sentence's closing punctuation, are spared.
_ISSUE_URL = re.compile(
    r"(?i)(?<![^\W_])(?<![.\-])(?:https?://)?(?:www\.)?github\.com/"
    r"([\w.\-]+/[\w.\-]+)/(?:issues|pull|pulls|discussions)/(\d+)"
    r"(?:[/?#](?:[^\s'\"`<>()\[\]{}]*[^\s'\"`<>()\[\]{}.,;:!])?)?")
#: An email address. It needs a dotted domain with a lettered last label, so
#: `pkg@latest`, `pkg@1.2.3`, `@types/node` and `icon@2x.png` are spared. An
#: `_` or `-` may follow it (`_a@b.com_`, `a@b.com-based`).
_EMAIL = re.compile(
    r"(?<![\w.+\-])(?:[\w.+\-]+@(?![0-9]+x\.)"
    r"(?:[A-Za-z0-9](?:[A-Za-z0-9\-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}"
    r"(?![^\W_])(?<!\.issue(?= \d)))+")
_OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
#: Any IPv4 address, with its port. Three- and five-part versions and `v1.2.3.4`
#: are spared; a bare four-part version is not.
_IPV4 = re.compile(
    rf"(?<![^\W_])(?<!\.){_OCTET}(?:\.{_OCTET}){{3}}(?::\d{{1,5}})?"
    r"(?!\.?\d)(?![^\W_])")
#: A home-network machine name, with its port. `settings.local.json`, a bare
#: `.local`, the word `home`, a public `my.home-assistant.io`, an identifier
#: (`self.local_port`) and an empty call (`Path.home()`) are spared. An `_`
#: may touch it, so each label is bounded (DNS's 63): unbounded, a long
#: `a_a_a` run is quadratic. An `_` that joins it to another such name
#: (`a.lan_b.lan`) does not spare it.
_HOME_SUFFIX = r"\.(?:home\.arpa|local|lan|internal|home)"
_HOME_HOST = re.compile(
    r"(?i)(?<![^\W_])(?<![.\-])[a-z0-9](?:[\w\-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9\-]{1,63})*"
    + _HOME_SUFFIX + r"(?::\d{1,5})?"
    r"(?![^\W_]|\(\)|\.[\w\-]|-[A-Za-z0-9\-]{0,63}\.\w"
    r"|_+(?![\w\-]{0,61}(?:\.[a-z0-9\-]{1,63}){0,4}" + _HOME_SUFFIX
    + r"(?![^\W_]))[^\W_])")
#: Not straight after the `_` inside a word or a path segment
#: (`asyncio_task/index#3`, `page_#12`): that is an identifier or a URL.
_NOT_MID_WORD = r"(?<![^\W_]_)(?<![^\W_]__)(?<![/.~\-]_)(?<![/.~\-]__)"
#: `owner/repo#N`; a URL's fragment is spared, with or without a scheme
#: (`host:8080/x#1`). The halves are bounded to GitHub's own lengths.
_REPO_ISSUE = re.compile(
    r"(?<![^\W_])(?<![/.~\-])" + _NOT_MID_WORD + r"(?!(?<=:)\d{1,5}/)"
    r"([A-Za-z0-9][\w.\-]{0,38}/[\w.][\w.\-]{0,99})#(\d+)(?![^\W_])")
#: `GH-N`, in any case.
_GH_ISSUE = re.compile(r"(?i)(?<![^\W_])(?<!\-)GH-(\d+)(?![^\W_])")
#: `#N`; `C#`, `&#123;`, `#12abc` and a URL's fragment are spared.
_BARE_ISSUE = re.compile(
    r"(?<![^\W_])(?<![&/#])" + _NOT_MID_WORD + r"#(\d+)(?![^\W_])")
#: The `/#N/#M` still joined to a rewritten reference (`#12/#13`).
_CHAINED_ISSUE = re.compile(r"(issue \d+)((?:/#\d+(?![^\W_]))+)")
#: The scrubs after the path one, in the order they run: each one's kind (the
#: analytics word), pattern and replacement. No replacement matches any scrub
#: again, so the text can be scrubbed twice.
_SCRUBS = (
    ("credential", _URL_USERINFO, r"\1"),
    ("issue_ref", _ISSUE_URL, r"\1 issue \2"),
    ("email", _EMAIL, "<email>"),
    ("address", _IPV4, "<address>"),
    ("host", _HOME_HOST, "<host>"),
    ("issue_ref", _REPO_ISSUE, r"\1 issue \2"),
    ("issue_ref", _GH_ISSUE, r"issue \1"),
    ("issue_ref", _BARE_ISSUE, r"issue \1"),
)
#: A numbered-list lead (`1.`, `2)`) on a rubric line.
_LIST_NUMBER = re.compile(r"^\d{1,2}[.)]\s+")
#: A line that opens markdown structure — a heading, a table row, a rule,
#: bold, a quote, a bullet, a numbered item or a code fence. Straight after
#: a field it is the review's own text beginning, never a wrapped value.
_MARKDOWN_LEAD = re.compile(
    r"^\s*(?:#|\||-{3,}|\*{2,}|_{3,}|>|[-*+](?:\s|$)|\d+[.)](?:\s|$)"
    r"|```|~~~)")


# --- the sentences -----------------------------------------------------------

#: What the card says while a merge runs, and the press's reply.
MERGING_NOTE = "Merging this card's branch into main…"
#: Added to it for every card of a merge train.
TRAIN_SUFFIX = " Landing together with {0} other card{1}."
#: While the project's merge checks run: `.format(n, total, label)` when the
#: script said how many it runs (Dark Army's default does), else the second.
_CHECKING_HEAD = "Merging: running "
MERGE_CHECKING_NOTE = _CHECKING_HEAD + "check {0} of {1}, {2}…"
MERGE_CHECKING_OPEN_NOTE = _CHECKING_HEAD + "check {0}, {1}…"
#: How often the merge log is read while the checks run. The script sends no
#: event, so this is the one way to see a new check start.
CHECK_WATCH_SECONDS = 3.0
#: The most of the log one look reads; the rest waits for the next look.
CHECK_WATCH_READ_BYTES = 1_000_000
#: `.format(trunk, files)` — the files named, clamped (`listed`).
CONFLICT_NOTE = ("Merge needs you: merging {0} into this card's branch stopped "
                 "on conflicts in {1}.")
#: `.format(code, log)` — the exit code or "timed out", and the log's path.
CHECKS_FAILED_NOTE = ("Merge needs you: the project's merge checks failed "
                      "({0}) — see {1}.")
#: The merge check's limit on tests (`docs/test-budget.md`):
#: `.format(what of, what it is over by, log)`.
TEST_LIMIT_NOTE = ("Merge needs you: this change adds more {0} than it "
                   "removes{1}. It goes back to take some out — see {2}.")
#: What the assistant who gets it back does about it.
TEST_LIMIT_ORDERS = (
    "This is the limit on tests (docs/test-budget.md), not a failing test. The "
    "`test budget:` lines in that log say what is owed. Bring the main line in "
    "first; if budget.json conflicts, run `python3 tools/suite_budget.py "
    "settle`. Then `python3 tools/suite_budget.py card` says what this branch "
    "still owes and `suggest` lists tests that could go: read each before "
    "taking it out, never a protected one, or fold new cases into existing "
    "tests. No raise is given: ask nobody for one, and never edit budget.json "
    "upwards. merge-check.sh on this branch does not predict the limit's "
    "answer.")
#: Added to a conflict's orders where the project holds the limit's tool.
TEST_LIMIT_CONFLICT_ORDERS = (
    "If host/tests/budget/budget.json is in conflict, never edit it by hand: "
    "`python3 tools/suite_budget.py settle` writes it, then `git add` it. "
    "Whether the branch is inside the limit on tests, `python3 "
    "tools/suite_budget.py card` says; merge-check.sh on the branch does not.")
#: The one line a review writes when the limit on tests is all that stops it
#: (`daemon_test_limits.stop_wishes`); the "still owes" lines go straight
#: under.
STOP_CAUSE = "Stop cause: the test limits and nothing else"
#: Added to a review's orders where the project holds the limit's tool.
TEST_LIMIT_STOP_ORDERS = (
    "The limit on tests (docs/test-budget.md): take tests out, or fold cases, "
    "until `python3 tools/suite_budget.py card` is green, reading each test "
    "first. No raise is given: ask nobody for one and never edit budget.json "
    "upwards. Only if everything else is finished and it still cannot fit, "
    "answer STOP with the whole form, a blank line, this line on its own:\n"
    + STOP_CAUSE + "\nand straight under it the tool's own `test budget: "
    "<suite> is over: still owes N tests and S s` lines, unchanged, with "
    "nothing between them and nothing after them but a blank line. With any "
    "other finding open, leave the \"Stop cause\" line out. Start no other "
    "line with \"Stop cause\".")
#: Added to the next review's orders after such a stop.
TEST_LIMIT_AGAIN_ORDERS = (
    "The last review of this branch stopped on the limit on tests and nothing "
    "else. Start by taking tests out.")
#: What a stop on the limits alone waits for (the card's `limits_stop`).
LIMITS_STOP_WORDS = {
    "approved": "the test limits are approved, waiting to merge",
    "waiting": "a test limit waits for your yes",
    "refused": "the test limit stays, so other tests have to be taken out",
    "changed": ("the branch changed after its review, so a yes to its test "
                "limits no longer covers it"),
}


def stop_words(card) -> str:
    """What a stopped card's stop says; an unknown word is an ordinary stop."""
    return LIMITS_STOP_WORDS.get(str((card or {}).get("limits_stop") or ""),
                                 "the review said STOP")


def limits_only(card) -> bool:
    """Whether the limit on tests, and nothing else, holds the card: a STOP
    with no raise standing, or a red merge check on it with no other STOP.
    Reads the card."""
    card = card or {}
    held = card.get("limits_stop") in ("refused", "changed")
    if str(card.get("merge_state") or "") == "checks_failed":
        line = str(card.get("merge_line") or card.get("merge_note") or "")
        return (line.startswith(TEST_LIMIT_NOTE.partition("{")[0])
                and (card.get("review_verdict") != "stop" or held))
    # A conflict or another stop beside it is the person's, as ever.
    return not card.get("merge_state") and stopped(card) and held


def stopped(card) -> bool:
    """A STOP stands against the card. An approved test limit is none; a
    stored row carries no `limits_stop`, so it always reads as stopped."""
    card = card or {}
    return (str(card.get("review_verdict") or "") == "stop"
            and str(card.get("limits_stop") or "") != "approved")


#: A test can print such a line too, so only these shapes reach a person.
_LIMIT_OWED_RE = re.compile(
    r"^(?:merge check: )?test budget: (host|panel|phone|other) is over: "
    r"still owes ([0-9]{1,6}) tests and ([0-9]{1,6}\.[0-9]{1,2}) s$", re.M)
LIMIT_PARTS = {"host": "the main part", "panel": "the Mac window",
               "phone": "the iPhone", "other": "the helper scripts"}
_FAILED_CHECK_RE = re.compile(r"^merge check: ([A-Za-z0-9_.-]{1,40}) failed\b", re.M)
#: The fix helper is in the folder / is not.
HELPER_AT_WORK_SUFFIX = " An assistant is working on it in the card's folder."
#: Another session (not Dark Army's Fix assistant) holds the folder open.
SESSION_OPEN_SUFFIX = (" A session is still open in this card's folder — "
                       "close it, then press Fix or MERGE.")
PRESS_AGAIN_SUFFIX = (" Press Fix to open this card's assistant in its "
                      "folder, or fix it by hand and press MERGE again.")
#: The unsaved-edits stop's own offer, after `OVERLAP_REFUSAL`.
PRESS_FIX_UNSAVED_SUFFIX = (" Or press Fix: the card's assistant commits "
                            "those edits on main, then brings main into this "
                            "card's branch and resolves the clash there.")
#: The dirty-folder stop's own offer, after `DIRTY_FOLDER_REFUSAL`.
PRESS_FIX_FOLDER_SUFFIX = (" Or press Fix: the card's assistant commits the "
                           "work it left in its folder on this card's "
                           "branch — and, if your unsaved edits on main "
                           "clash with the card, commits those on main "
                           "first — so MERGE can go through.")
#: `.format(trunk, sha8)`.
MERGED_NOTE = "Merged into {0} as {1}."
MERGED_UNCHECKED_NOTE = " No checks ran: the project has no merge check script."
ALREADY_MERGED_NOTE = ("This card's branch was already part of the main line, "
                       "so nothing new was merged.")
BRANCH_KEPT_SUFFIX = " The branch was kept."
#: A merge a quit cut off before it reached main (`_settle_cut_short_merges`).
MERGE_CUT_SHORT_NOTE = ("Dark Army was closed before this card was merged, so "
                        "nothing was merged. Press Review & merge again.")
#: Neutral on purpose: the release keeps a folder for several reasons (work
#: not committed, crew output git ignores, a batch sibling at work, a session
#: still inside) and the merge does not know which.
FOLDER_KEPT_SUFFIX = (" Dark Army kept the card's folder because something in "
                      "it is not committed or is still in use.")
REVIEW_RUNNING_LINE = "Review running…"
#: `.format("SHIP" | "STOP")`.
REVIEW_LINE = "Review: {0}"
#: Review & merge: the reviewer said SHIP and the merge waits for its
#: terminal to close.
REVIEW_MERGE_WAITING_LINE = ("Reviewed SHIP — merging once the reviewer's "
                             "terminal closes.")
REVIEW_MERGE_PENDING_REFUSAL = ("A Review & merge of this card is already "
                                "waiting to merge.")
REVIEW_MERGE_TIP_MOVED_NOTE = ("Review & merge stopped: the card's branch "
                               "changed after the review, so nothing was "
                               "merged. Press MERGE or Review & merge again.")
REVIEW_MERGE_TIMEOUT_NOTE = ("Review & merge stopped: the reviewer's terminal "
                             "is still open — close it and press MERGE.")
#: Who still holds a reviewed card's merge: `kind` to `(once …, is still …)`,
#: `{0}` the holder's name. One reading feeds the waiting line and the stop.
MERGE_HOLDER_WORDS = {
    "reviewer": ("the reviewer's terminal closes",
                 "the reviewer's terminal is still open"),
    "builder": ("{0}, which built this card, has closed",
                "{0}, which built this card, is still open"),
    "fixer": ("{0}, which is repairing this card, has closed",
              "{0}, which is repairing this card, is still open"),
    "chat": ("{0} has left the card's folder",
             "{0} is still in the card's folder"),
    "agent": ("{0} has left the card's folder",
              "{0} is still in the card's folder"),
    "folder": ("Dark Army has finished with the card's folder",
               "Dark Army is still busy with the card's folder"),
    "project": ("the project's other merge is over",
                "another card of this project is still merging"),
}


def merge_holder_words(holder) -> tuple:
    """`(once, still)` for a `(kind, name)` holder; none noted reads as the
    reviewer, an unknown kind as the folder."""
    kind, name = holder or ("reviewer", "")
    once, still = MERGE_HOLDER_WORDS.get(kind, MERGE_HOLDER_WORDS["folder"])
    who = str(name or "") or "another agent"
    return once.format(who), still.format(who)


def review_merge_timeout_note(holder) -> str:
    """The stop's words after the wait ran out, naming who was in the way."""
    if not holder or holder[0] == "reviewer":
        return REVIEW_MERGE_TIMEOUT_NOTE
    return ("Review & merge stopped: {0}. When that is over, press MERGE."
            .format(merge_holder_words(holder)[1]))


#: `.format(<once …>)`: with the reviewer's words, `REVIEW_MERGE_WAITING_LINE`.
REVIEW_MERGE_HELD_LINE = "Reviewed SHIP — merging once {0}."
#: `.format(<once …>)`, after `LANDING_WAITING_LINE`.
LANDING_HELD_SUFFIX = " It lands once {0}."
REVIEW_MERGE_TIP_UNREAD_NOTE = ("Review & merge stopped: Dark Army could not "
                                "read the card's branch, so nothing was "
                                "merged. Press MERGE when it can.")
REVIEW_MERGE_REFUSED_NOTE = "Review & merge stopped: {0}"
#: `.format(<the missing fields>)` — a SHIP whose rubric block left a field
#: out (or out of its closed set): nothing merges, the press starts over.
REVIEW_RUBRIC_MISSING_NOTE = ("Review & merge stopped: the review said SHIP "
                              "but left out {0} — press Review & merge "
                              "again.")
#: A stored one-way SHIP with no merge armed (a verdict from before the
#: press armed one-way merges too, or a pending merge lost): the next
#: Review & merge press merges the reviewed tip without a second review.
REVIEW_ONE_WAY_LINE = ("Reviewed SHIP — a one-way change: press Review & "
                       "merge to merge the reviewed version.")
REVIEW_ONE_WAY_REFUSAL = ("This card's review said SHIP on a one-way change "
                          "— the merge is yours: press Merge.")
#: The Changes line under the rubric when the plan's one-way overrode a
#: two-way answer.
PLAN_ONE_WAY_KEPT_LINE = "The plan called this one-way, so it stays one-way."
#: Written when the press starts, before anything merges — so it says the
#: check was handed on, never that the card merged (13 Dec 2026: a card
#: read as merged for an hour while its SHIP sat unmerged).
REVIEW_MERGE_UNCHECKED_NOTE = "Not checked — left to Review & merge"
#: The card's own assistant finished but still sits in its terminal: the
#: press closes that terminal and carries on once it has gone.
CLOSING_FINISHED_NOTE = ("Closing the card's finished assistant — this "
                         "carries on once its terminal has closed.")
CLOSING_FINISHED_LINE = ("Closing the card's finished assistant, then "
                         "carrying on…")
CLOSING_FINISHED_TIMEOUT_NOTE = ("Stopped: the card's finished assistant did "
                                 "not close — close its terminal and press "
                                 "again.")
CLOSING_FINISHED_REFUSED_NOTE = "Stopped: {0}"
#: Review & merge pressed on several cards of one project: one review and
#: merge runs per project at a time — the helper, its SHIP's merge and the
#: merge itself — and the others wait in a line (`merge_order`) with no time
#: limit (`_queue_review_merge`). A person takes one out with `board_unqueue`.
REVIEW_MERGE_QUEUED_NOTE = ("Queued — Review & merge runs one card at a "
                            "time in this project; this one follows.")
REVIEW_MERGE_QUEUED_LINE = "Review & merge waiting its turn to start…"
#: The waiting card's own line, with its place: "1st" is next to start.
REVIEW_MERGE_PLACE_LINE = ("Review & merge queued, {0} in line — starts "
                           "when the one before it has merged or stopped.")
REVIEW_MERGE_UNQUEUED_NOTE = "taken out of the Review & merge queue"
#: A press held because no account has anything left (`_review_account`): it
#: keeps its place and starts by itself. The reply, the launch's own refusal
#: (queued on, never a stop) and the card's line.
REVIEW_NO_ROOM_NOTE = ("Queued — Review & merge is waiting for an account "
                       "with room.")
REVIEW_NO_ROOM_REFUSAL = "No account has room for a review right now."
#: `.format(ordinal(place), room_about(...))`.
REVIEW_WAITING_ROOM_LINE = ("Review & merge is waiting for an account with "
                            "room, {0} in line{1}.")
#: A review that ended without a verdict. The two stored stop notes are what
#: `unjudged_cause` reads.
REVIEW_LIMIT_STOPPED_NOTE = (
    "Review & merge stopped: the review hit an account's usage limit and is "
    "not being tried again, so nothing was merged. Press Review & merge "
    "again.")
REVIEW_UNJUDGED_NOTE = (
    "Review & merge stopped: the review ended without a verdict, so nothing "
    "was merged. Press Review & merge again.")
REVIEW_LIMIT_REQUEUED_NOTE = (
    "The review stopped on an account's usage limit before a verdict. It "
    "keeps its place in the merge line and starts again when an account has "
    "room.")
#: The prompt's extra words for the repeat (`dispatch.review_merge_prompt`).
REVIEW_RESUMED_ORDERS = (
    "An earlier review of this card stopped on a usage limit before a "
    "verdict. Look at any uncommitted edits in this folder first, and keep "
    "and commit what is right.")


#: A reviewer whose tests never had their turn (`docs/card-worktrees.md`).
REVIEW_SLOW_LINE_REQUEUED_NOTE = (
    "The test line was slow, so this review's tests did not run. Nothing is "
    "wrong with the change. It keeps its place in the merge line and is looked "
    "at again.")
REVIEW_SLOW_LINE_NOTE = (
    "Still waiting: the test line was slow each time, so nothing was tested or "
    "merged. Nothing is wrong with the change. Press Review & merge again.")
#: The next review's extra words; `{0}` is the commit the last one finished at.
REVIEW_WAITED_ORDERS = (
    "An earlier review of this card finished at commit {0} and only a test run "
    "was left: the test line was too slow. Look at any uncommitted edits in "
    "this folder first. Review again only what is new since that commit, the "
    "main line included, then run the tests.")


#: What a Review & merge helper hears, in its own terminal, when its answer
#: cannot be used as it stands; it answers again there.
REVIEW_FORM_REFUSAL = (
    "nothing was stored yet: your SHIP left out {0}. Answer again with the "
    "whole form directly under the VERDICT line")
REVIEW_NO_VERDICT_REFUSAL = (
    "nothing was stored yet: the first line of your answer must be `VERDICT: "
    "SHIP` or `VERDICT: STOP` and the reason, or, only when a run never had "
    "its turn in the test queue, `VERDICT: WAIT`, in plain text with nothing "
    "above it. Answer again")
#: How often one review is sent back for that; the next answer stands.
REVIEW_FORM_TRIES = 2


def answer_unusable(text) -> str:
    """Why a Review & merge answer has to be given again, or `""`. Pure."""
    if asked_to_wait(text):
        return ""
    verdict = parse_verdict(text)
    if not verdict:
        return REVIEW_NO_VERDICT_REFUSAL
    missing = parse_rubric(text)[1] if verdict == "ship" else ()
    return REVIEW_FORM_REFUSAL.format(", ".join(missing)) if missing else ""


#: Added when the reviewer of the round before is opened again.
REVIEW_CONTINUED_ORDERS = (
    "This is your own review of this branch, continued: you gave it that SHIP "
    "earlier in this conversation. Start from what you already know, and do "
    "not repeat the parts of the review that still stand.")
CHECKS_RED_NOTE = "the project's own checks failed on the merge commit. {0}"


def unjudged_cause(note) -> str:
    """Why a stored stop note says a review ended with no verdict:
    `"usage limit"`, `"no verdict"`, `"slow test line"`, or `""` for any
    other note. Pure."""
    note = str(note or "").strip()
    if note == REVIEW_LIMIT_STOPPED_NOTE:
        return "usage limit"
    if note == REVIEW_UNJUDGED_NOTE:
        return "no verdict"
    if note == REVIEW_SLOW_LINE_NOTE:
        return "slow test line"
    return ""


def room_about(until, now: float) -> str:
    """`" (about 14:30)"`, `" (about Thu 09:00)"` for another day, `""` when
    the time is unknown or past. Pure."""
    if not isinstance(until, (int, float)) or until <= now:
        return ""
    when = time.localtime(until)
    same = when[:3] == time.localtime(now)[:3]
    return time.strftime(" (about %H:%M)" if same else " (about %a %H:%M)",
                         when)

# --- side by side (`docs/card-worktrees.md`, *Review and merge*) --------------
#: How many Review & merge helpers of one project may review at once, where
#: the project is side by side (`daemon_merge_lanes`).
REVIEW_LANES = 2
#: The landing's checks ran nothing (the test queue never let them in), or
#: proved nothing: `tools/landing_check.py` exits with this.
LANDING_LOCK_EXIT = 75
#: How many times one SHIP's landing may end with nothing tested, or with the
#: main line moved under it, before it stops in words.
LANDING_RETRIES = 3
#: Another card's title, cut in a lane's sentence.
LANE_TITLE_CHARS = 60
REVIEW_BESIDE_LINE = ('Reviewing beside "{0}": they change different parts '
                      'of the code.')
REVIEW_WAITING_RELATED_LINE = ('Waiting for "{0}": both change the same part '
                               'of the code.')
#: `.format(title, REVIEW_UNSURE_WORDS[why])`.
REVIEW_WAITING_UNSURE_LINE = ('Waiting for "{0}": Dark Army could not compare '
                              'the two cards ({1}).')
#: Why a pair could not be compared (`merge_overlap`'s reasons).
REVIEW_UNSURE_WORDS = {
    "too_big": "too big to read",
    "too_many": "too many changed parts",
    "map_failed": "the comparison did not answer",
    "no_map": "the comparison did not answer",
    "unread": "one could not be read",
}
#: A relation not worked out yet: nothing failed.
REVIEW_WAITING_UNCOMPARED_LINE = ('Waiting for "{0}": Dark Army has not '
                                  'compared the two cards yet.')
REVIEW_WAITING_PLACE_LINE = "Waiting for a free place: two reviews are running."
#: `.format(ordinal(place))`; the landing under way counts as 1st.
LANDING_WAITING_LINE = "Reviewed. Waiting to land, {0} in line."
LANDED_FIRST_NOTE = ('Looked at again: "{0}" landed first and changed the '
                     'same part.')
#: A second round after red checks: `.format(check, log)`.
#: What the card says of a landing that went on past a failed test.
RERUN_NOTE = (
    "The merge check had failed tests that did not stop the merge. On an "
    "overloaded Mac each passed three times when run again alone, except a "
    "timing test, which is never counted: {0}")
#: A passed check let test time through (`tools/suite_budget.py`'s 10%):
#: `.format(` what the check said of each suite `)`. The second is a train's,
#: whose lines are not one card's.
OVER_TIME_NOTE = ("The merge check let this card's tests through although "
                  "they run a little longer: {0}.")
OVER_TIME_TRAIN_NOTE = ("The merge check let the cards tested together "
                        "through although their tests run a little longer: "
                        "{0}.")
#: The test gate's line for that time; the Swift suites' own reaches the log
#: behind `merge check: `.
OVER_TIME_LINE = re.compile(
    rb"^(?:merge check: )?test budget: ((host|panel|phone|other): "
    rb"(\d+(?:\.\d+)?) s over, inside the 10% [^\r\n]*)")
#: How a line measured by running the tests ends (`suite_budget.THIS_RUN`).
OVER_TIME_RUN = ", measured in this run"
RERUN_CARD_TITLE = "Test that fails when the Mac is busy: {0}"
RERUN_CARD_SUMMARY = (
    "It failed three times in a week in merge checks on a busy Mac and passed "
    "alone each time. It may be fragile, or it may show a real bug.")
RERUN_CARD_PROMPT = (
    "The test {0} failed in merge checks three times in a week while the Mac "
    "was overloaded, and passed alone each time. Find out why before changing "
    "it: a cold start or a slow Mac can show a real bug in the app. Fix the "
    "bug, or make the test wait for what it needs instead of a fixed time.")
LANDING_RED_NOTE = ("the tests failed on the merge commit ({0}); the log is "
                    "at {1}.")
LANDING_BUSY_NOTE = ("Merge needs you: the test queue was busy three times, "
                     "so nothing was tested. Press Review & merge again.")
LANDING_MOVED_NOTE = ("Merge needs you: the main line moved three times while "
                      "the tests ran, so nothing was merged. Press Review & "
                      "merge again.")
#: The backstop above ran out: nothing is known, so never a red check.
LANDING_TIMED_OUT_NOTE = ("Merge needs you: the merge check did not end in "
                          "time, so nothing was merged. Press Review & merge "
                          "again.")
LANDING_ROUNDS_NOTE = ("Merge needs you: other cards kept landing first in "
                       "the same part of the code. Press Review & merge "
                       "again.")
LANDING_SCRIPT_NOTE = ("Merge needs you: Dark Army's own landing check is "
                       "missing or changed, so nothing was merged. Press "
                       "Review & merge to review it again.")
#: The stops that were the machine's, never the card's: the test queue was
#: busy, the merge check ran out of time, the main line kept moving.
KEPT_REVIEW_CAUSES = ("lock", "timed_out", "moved")
#: Composed under such a stop while its review is kept (`kept_review`).
KEPT_REVIEW_SUFFIX = (" Its review still counts: while the branch stays as it "
                      "is, the next press goes straight to the merge check.")
KEPT_REVIEW_PRESS_NOTE = ("Already reviewed: this goes straight to the merge "
                          "check.")
CHECK_UNTESTED_NOTE = ("Merge needs you: the test queue was busy, so nothing "
                       "was tested. Press MERGE again.")


def lane_title(title) -> str:
    """A card's title in a lane's sentence: one line, cut at
    `LANE_TITLE_CHARS`. Pure."""
    title = _SPACES.sub(" ", str(title or "")).strip() or "another card"
    if len(title) > LANE_TITLE_CHARS:
        title = title[:LANE_TITLE_CHARS - 1].rstrip() + "…"
    return title


#: The hunk heading of `argv_changed_lines`: the nearest declaration above a
#: change, indented or not, in Python, Swift and JavaScript.
DECLARATION_XFUNCNAME = (
    r"^[ \t]*([A-Za-z@_]+[ \t]+)*"
    r"(def|func|function|class|struct|enum|extension|protocol)[ \t]+"
    r"[A-Za-z_].*$")
# One card's merge, or a group's one merge (`batch_subject`).
_LANDED_SUBJECT = re.compile(r"^Merge (?:card|batch)/[0-9a-f]{8}: (.+)$")


def argv_changed_lines(root: str, base: str, tip: str) -> list:
    """The changed lines from `base` to `tip` with no context, each hunk
    headed by the declaration it sits under."""
    return work_record._git_read(root) + [
        "-c", "diff.default.xfuncname=" + DECLARATION_XFUNCNAME,
        "diff", *work_record.DIFF_HARDENING, "--no-color", "--no-renames",
        "-U0", str(base), str(tip), "--"]


def argv_first_parents(root: str, base: str, tip: str) -> list:
    """What the main line gained from `base` to `tip`, one landing a line,
    newest first: `<sha>\x1f<subject>`."""
    return work_record._git_read(root) + [
        "log", "--first-parent", "--no-color", "--format=%H%x1f%s", "-n", "20",
        f"{base}..{tip}", "--"]


def parse_landings(output) -> list:
    """`[(sha, card title or "")]` off `argv_first_parents`."""
    out = []
    for line in bytes(output or b"").decode("utf-8", "replace").splitlines():
        sha, _, subject = line.partition("\x1f")
        if not is_tip(sha):
            continue
        found = _LANDED_SUBJECT.match(subject)
        out.append((sha, found.group(1) if found else ""))
    return out


def awaits_press(card) -> bool:
    """Whether a card is finished and may be pressed now: in Done, Review &
    merge offered, no merge recorded, no STOP, and not a running goal's (Dark
    Army merges those itself), and no hand check open, which the press would
    record as not checked. Pure; a missing key reads false."""
    if not isinstance(card, dict):
        return False
    return bool(str(card.get("column_name") or "") == "done"
                and card.get("review_merge_offered")
                and not str(card.get("merge_state") or "")
                and not stopped(card)
                and not str(card.get("manual_steps") or "").strip()
                and not card.get("goal_merging"))


def ordinal(n: int) -> str:
    """1 -> "1st", 2 -> "2nd", 11 -> "11th". Pure."""
    n = int(n)
    if 10 <= n % 100 <= 20:
        return f"{n}th"
    return f"{n}" + {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
#: Seconds a press waits for the finished assistant's terminal to close.
CLOSING_FINISHED_WAIT_SECONDS = 120.0
#: Seconds a SHIP waits for the reviewer's terminal to close. A press
#: waiting its turn in the Review & merge line is **not** bounded by it.
REVIEW_MERGE_WAIT_SECONDS = 900.0
REVIEW_STALE_SUFFIX = " — reviewed at an earlier version"
#: Review & merge rounds one press may run on its own. After a SHIP whose
#: merge stopped because the main line moved (another card landed first, a
#: conflict or `TRUNK_MOVED`), Dark Army starts the next round itself; past
#: this many the stop stands and the card offers Fix.
REVIEW_MERGE_MAX_ROUNDS = 3


def trunk_moved(note) -> bool:
    """Whether a stored stop is `TRUNK_MOVED_REFUSAL`, whatever the trunk."""
    tail = TRUNK_MOVED_REFUSAL.split("{0}", 1)[1]
    return str(note or "").endswith(tail) and bool(tail)

def overlap_stop(note) -> bool:
    """Whether a stored stop is `OVERLAP_REFUSAL`, whatever the files."""
    head, tail = OVERLAP_REFUSAL.split("{0}", 1)
    note = str(note or "")
    return bool(head) and note.startswith(head) and note.endswith(tail)


def folder_dirty_stop(note) -> bool:
    """Whether a stored stop is `DIRTY_FOLDER_REFUSAL`, by exact equality:
    any other wording (an edited carried copy above all) is not fixable."""
    return str(note or "") == DIRTY_FOLDER_REFUSAL


def fix_state(state, note) -> str:
    """The merge state the Fix press and the snapshot read: the stored one,
    except a `blocked` stop on the main checkout's unsaved edits, which reads
    `SNAPSHOT_UNSAVED`, and one on uncommitted work in the card's own
    folder, which reads `SNAPSHOT_FOLDER_DIRTY`."""
    state = str(state or "")
    if state == "blocked" and overlap_stop(note):
        return SNAPSHOT_UNSAVED
    if state == "blocked" and folder_dirty_stop(note):
        return SNAPSHOT_FOLDER_DIRTY
    return state


# One refusal per way a press can be turned away. Each is plain words a
# person reads on the card; `.format` fields are named where there are any.
NOT_DONE_REFUSAL = "Only a card in Done can be reviewed or merged."
NO_BRANCH_REFUSAL = ("Dark Army has no branch on record for this card, so "
                     "there is nothing to merge.")
NO_CARD_REFUSAL = "Dark Army has no such card."
GOAL_CARD_REFUSAL = ("A goal card is not reviewed or merged — each of its "
                     "cards is merged on its own.")
SCOUT_CARD_REFUSAL = ("A scout card is not reviewed or merged — it writes "
                      "a report, never code.")
BOARD_CLOSED_REFUSAL = "The board is not open."
ALREADY_MERGED_REFUSAL = "This card is already merged into the main line."
MANUAL_OPEN_REFUSAL = ("This card's hand-check is still open — record it as "
                       "Passed or mark it checked before merging.")
MANUAL_FAILED_REFUSAL = ("This card's hand-check was recorded as Failed — "
                         "reopen it and check it again before merging.")
NOT_ENROLLED_REFUSAL = ("This project is no longer one Dark Army watches, so "
                        "it will not touch its git.")
NOT_A_CHECKOUT_REFUSAL = "This project's folder is not a git checkout."
CARD_LIVE_REFUSAL = ("This card's assistant is still running — wait for it to "
                     "finish before merging.")
SESSION_INSIDE_REFUSAL = ("A session is still open in this card's folder — "
                          "close it before merging.")
RELEASE_PENDING_REFUSAL = ("Dark Army is still tidying this card's folder — "
                           "press again in a moment.")
MERGE_RUNNING_REFUSAL = "This card is already merging."
PROJECT_MERGING_REFUSAL = ("Another card of this project is merging — press "
                           "again when it has finished.")
TIP_CHANGED_REFUSAL = ("This card's branch changed since you looked — open "
                       "its changes again and press MERGE once more.")
SHARED_BRANCH_REFUSAL = "Shares its branch with {0}, which merges it."
MERGE_QUEUED_NOTE = "Waiting its turn to merge — {0} of {1} in this batch."
MERGE_QUEUED_REFUSAL = ("This card is waiting its turn in a batch of merges — "
                        "press again when the batch has finished.")
BATCH_RUNNING_REFUSAL = ("A batch of merges is already running — press "
                         "again when it has finished.")
BATCH_TOO_MANY_REFUSAL = "Merge at most 8 cards at a time."
BATCH_EMPTY_REFUSAL = "No cards were chosen to merge."
#: A branch with nothing ahead of the trunk: not offered, not merged again.
NOTHING_TO_MERGE_REFUSAL = ("Main already has everything on this branch, so "
                            "there is nothing to merge.")
#: A branch with nothing ahead of the trunk whose folder still holds
#: uncommitted work: the work was never committed, so the card is not
#: recorded merged (that mark would refuse every later press).
UNCOMMITTED_WORK_REFUSAL = ("This card's folder has work that was never "
                            "committed, so its branch has nothing to merge "
                            "yet. Commit it on the card's branch, then press "
                            "again.")
#: The Worktrees screen's DELETE (`remove_worktree`), each one sentence.
REMOVE_NOT_FOUND_REFUSAL = "Dark Army found no such folder to delete."
REMOVE_OUTSIDE_REFUSAL = ("That folder is not one of Dark Army's own card "
                          "folders, so it was left alone.")
REMOVE_LINK_REFUSAL = ("That folder is a link to somewhere else, so Dark "
                       "Army left it alone.")
REMOVE_OPEN_REFUSAL = ("This card is not finished — only a card in Done can "
                       "have its folder deleted.")
REMOVE_UNMERGED_REFUSAL = ("This card's branch still has work the main line "
                           "lacks — merge it first. Nothing was deleted.")
REMOVE_UNSURE_REFUSAL = ("Dark Army could not tell whether this folder's work "
                         "is safe on the main line, so it left it.")
REMOVE_INUSE_REFUSAL = ("Something is using this folder right now (a session, "
                        "a merge, a helper or a start-up) — try again when it "
                        "has finished.")
REMOVE_SHARED_REFUSAL = ("Another card still works in this folder, so it was "
                         "left alone.")
REMOVE_CARD_FOLDER_REFUSAL = ("A card on the board still names this folder, "
                              "so it was left alone.")
REMOVE_CREW_REFUSAL = ("This folder holds a report, plan or check the crew "
                       "wrote there that git would not warn about, so Dark "
                       "Army left it.")
REMOVE_NOT_A_TREE_REFUSAL = ("Git does not know this folder as a work tree, "
                             "so Dark Army left it — delete it by hand if you "
                             "do not need it.")
REMOVE_KEPT_REFUSAL = ("Git would not remove this folder — it most likely "
                       "holds files that were changed or added and not "
                       "committed. Dark Army left it as it was; save or "
                       "throw those away yourself, then press DELETE again.")
REMOVE_NOTHING_REFUSAL = "This card has no folder or branch left to delete."
#: `.format(folder)`, then the branch's fate.
REMOVED_NOTE = "Deleted {0}."
REMOVED_BRANCH_SUFFIX = " Its branch was already on the main line and went too."
REMOVED_BRANCH_KEPT_SUFFIX = " Its branch was kept."
#: How long a batch waits for another merge of the project: above the
#: merge, check and fast-forward bounds together.
BATCH_WAIT_SECONDS = 2400.0
REVIEW_RUNNING_REFUSAL = "A review of this card is already running."
PREPARING_REFUSAL = ("Dark Army is preparing this card's folder — press "
                     "again in a moment.")
DISPATCH_OFF_REFUSAL = ("Starting assistants is switched off, so Dark Army "
                        "will not start one for this card.")
FOLDER_FAILED_REFUSAL = ("Dark Army could not make this card's folder ready "
                         "for the merge: {0}")
MID_MERGE_REFUSAL = ("This card's folder is in the middle of a merge or a "
                     "rebase — finish or abort it by hand, then press MERGE "
                     "again.")
DIRTY_FOLDER_REFUSAL = ("This card's folder has changes that were not "
                        "committed — commit or remove them, then press MERGE "
                        "again.")
#: A carried pack copy (a skip-worktree file Start copied in for the
#: card's assistants) was edited in the folder. Its own words, so
#: `fix_state` never reads it as `folder_dirty`: `git status` cannot see the
#: edit, so no assistant could commit it.
CARRIED_COPY_EDITED_REFUSAL = ("A file Dark Army copied into this card's "
                               "folder for its assistants was edited there, "
                               "so Dark Army will not merge over it — look at "
                               "the folder, then press MERGE again. Nothing "
                               "was changed.")
NO_TRUNK_REFUSAL = ("Dark Army cannot tell which branch is this project's "
                    "main line. Switch the project's checkout to that branch "
                    "(or rename it to main), then try again.")
TRUNK_NOT_LOCAL_REFUSAL = ("origin's main line is {0}, and this checkout has "
                           "no local copy of it. Run `git branch {0} "
                           "origin/{0}` in the project, then try again.")
TRUNK_SEVERAL_REFUSAL = ("This project has several branches and none is "
                         "called main: rename yours to main, or, where there "
                         "is a remote, name it with `git remote set-head "
                         "origin <branch>`.")
TRUNK_BEHIND_REFUSAL = ("The project's checkout holds commits that {0} does "
                        "not have, so Dark Army cannot tell whether {0} is the "
                        "main line. If it is, switch the checkout to {0}; if "
                        "another branch is, rename that one to main.")
TRUNK_MOVED_REFUSAL = ("{0} moved while the merge was being built, so Dark "
                       "Army changed nothing — press MERGE again.")
ROOT_BUSY_REFUSAL = ("The project's main checkout is in the middle of a "
                     "merge, rebase or similar — finish it, then press MERGE "
                     "again. Nothing was changed.")
TRUNK_ELSEWHERE_REFUSAL = ("{0} is checked out in another folder ({1}), so "
                           "Dark Army will not move it from here — nothing "
                           "was changed.")
OVERLAP_REFUSAL = ("The merge would change files you have not saved in the "
                   "main checkout: {0}. Commit or stash them, then press "
                   "MERGE again. Nothing was changed.")
#: `.format(files)` — the main checkout's unsaved edits the merge met, laid
#: back on top of it because they did not touch the same lines.
CARRIED_SUFFIX = (" Your unsaved changes in {0} were kept on top of the "
                  "merge, unstaged.")
#: The lay-back failed after all: git kept the changes in its stash list.
STASH_KEPT_SUFFIX = (" Your unsaved changes in {0} could not be put back on "
                     "top — git kept them in its stash list (`git stash "
                     "list`, the newest entry); apply it when you are ready.")
FF_FAILED_REFUSAL = ("Git would not move {0} forward ({1}) — nothing was "
                     "changed. Press MERGE again.")
MERGE_FAILED_REFUSAL = ("Git could not build the merge ({0}) — nothing was "
                        "changed on {1}.")
GIT_FAILED_REFUSAL = "Git could not answer ({0}), so Dark Army changed nothing."
FIX_NOT_NEEDED_REFUSAL = ("This card's merge does not need fixing — there was "
                          "no conflict, failed check or clash with unsaved "
                          "edits on main.")
HELPER_TOOL_MISSING_REFUSAL = ("Dark Army could not find the {0} program to "
                               "start an assistant in this card's folder.")
CHANGES_MOVED_REFUSAL = ("This card's branch changed since the list was "
                         "read — open its changes again.")
NO_SUCH_FILE_REFUSAL = "The change list has no such file."
MOVE_WHILE_MERGING_REFUSAL = ("This card is being merged right now — wait "
                              "for the merge to finish before moving it.")
START_WHILE_MERGING_REFUSAL = ("This card is being merged right now — wait "
                               "for the merge to finish before starting it.")
#: The folder could not be put back on its branch after a stop. No Fix is
#: offered (the state is `blocked`): an assistant opened on a detached folder
#: would commit onto nothing.
DETACHED_NOTE = ("The merge stopped, and Dark Army could not put this card's "
                 "folder back on its branch — it is left detached at the "
                 "merge commit. Check it by hand ({0}), then press MERGE "
                 "again.")
#: `.format(path)` — Fix on a dirty-folder stop whose folder is not on the
#: card's branch: a commit there would be orphaned by the next MERGE.
FOLDER_OFF_BRANCH_REFUSAL = ("This card's folder is not on its branch ({0}), "
                             "so Fix would commit where MERGE never looks — "
                             "put it back on the card's branch by hand, then "
                             "press MERGE again. Nothing was started.")
ROOT_UNSURE_REFUSAL = ("Dark Army could not tell which branch the main "
                       "checkout is on, so it changed nothing — press MERGE "
                       "again.")
BAD_REQUEST_REFUSAL = "That request is not one Dark Army understands."


# --- the names ----------------------------------------------------------------

def merge_log_path(root: str, card_id) -> str:
    """`<root>/.worktrees/card-<id8>.merge.log` — beside the setup log, inside
    the excluded folder."""
    return os.path.join(str(root), worktrees.WORKTREES_DIR,
                        f"{worktrees.FOLDER_PREFIX}"
                        f"{worktrees.short_id(card_id)}.merge.log")


_CHECK_TOTAL_RE = re.compile(r"^merge check: (\d+) gate\(s\) to check$")
_CHECK_RUN_RE = re.compile(r"^merge check: ([A-Za-z0-9_.-]+)$")
_CHECK_SKIP_RE = re.compile(r"^merge check: skipped ([A-Za-z0-9_.-]+)\b")
#: Words in a gate's key that read better spelled out.
_CHECK_WORDS = {"ios": "iOS", "a11y": "accessibility", "ui": "UI",
                "api": "API", "e2e": "end-to-end", "test": "tests",
                "budget": "limit", "macos": "macOS", "swift": "Swift", "xcode": "Xcode"}


def check_label(key) -> str:
    """A gate's key as words: `ios_a11y_gate` → `iOS accessibility`,
    `ios_test_gate` → `iOS tests`. Pure."""
    words = [w for w in str(key or "").lower().split("_") if w]
    if words and words[-1] == "gate":
        words = words[:-1]
    return " ".join(_CHECK_WORDS.get(w, w) for w in words) or "a check"


def red_notes(text: str, failure, log: str) -> tuple:
    """What a red merge check says: `(on the card, to the next reviewer)`, from
    the log's text and its path. Pure."""
    found = _FAILED_CHECK_RE.findall(text)
    # Said again at the log's end, so once is enough.
    owed = [o for o in dict.fromkeys(_LIMIT_OWED_RE.findall(text))
            if int(o[1]) or float(o[2])]
    # The gate's own red, or a host run that is red on the limit and no test.
    alone = not found or found[0] == "test_budget" or found[0] == "host_tests" \
        and "\ntest budget: red" in text \
        and not re.search(r"^(?:FAILED|ERROR) ", text, re.M)
    if owed and alone:
        # A train's log holds several cards' numbers: none is said then.
        several = len({o[0] for o in owed}) < len(owed) or len(set(
            re.findall(r"^merge check: at fault: (\S+)$", text, re.M))) > 1
        over = "" if several else " (too many: " + "; ".join(
            "%s, %s" % (LIMIT_PARTS[suite], " and ".join(
                [f"{tests} tests"] * (int(tests) > 0)
                + [f"{seconds} seconds"] * (float(seconds) > 0)))
            for suite, tests, seconds in owed) + ")"
        what = "tests" if any(int(o[1]) for o in owed) else "tests or test time"
        return (TEST_LIMIT_NOTE.format(what, over, log),
                f"the change adds more {what} than it removes{over}; the log is "
                f"at {log}. {TEST_LIMIT_ORDERS}")
    label = check_label(found[0]) if found else failure
    return (CHECKS_FAILED_NOTE.format(failure, log),
            LANDING_RED_NOTE.format(label, log))


class CheckProgress:
    """Which of the project's merge checks is running, read off the merge
    log's `merge check: …` lines as they are written (Dark Army's default
    script's vocabulary, `project_scripts.MERGE_CHECK_TEXT`). Fed raw bytes
    in order; a partial last line waits for the rest. A skipped gate counts
    toward the place, so "of N" stays the declared count. Pure."""

    def __init__(self) -> None:
        self.place = 0
        self.total = 0
        self.key = ""
        self._carry = b""

    def feed(self, chunk: bytes) -> bool:
        """Take the next bytes of the log. True when the note changed."""
        before = self.note()
        data = self._carry + (chunk or b"")
        lines = data.split(b"\n")
        self._carry = lines.pop()[-4096:]
        for raw in lines:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("merge check: "):
                continue
            m = _CHECK_TOTAL_RE.match(line)
            if m:
                self.total = int(m.group(1))
                continue
            m = _CHECK_SKIP_RE.match(line)
            if m:
                self.place += 1
                continue
            m = _CHECK_RUN_RE.match(line)
            if m:
                self.place += 1
                self.key = m.group(1)
        return self.note() != before

    def note(self) -> str:
        """The card's merge line while a check runs, or `""` before any."""
        if not self.key:
            return ""
        label = check_label(self.key)
        if self.total >= self.place:
            return MERGE_CHECKING_NOTE.format(self.place, self.total, label)
        return MERGE_CHECKING_OPEN_NOTE.format(self.place, label)


def check_step(note) -> str:
    """The running check's short words out of its note ("check 2 of 3, Mac
    tests"), or `""` for any other line. Pure."""
    text = str(note or "")
    if not (text.startswith(_CHECKING_HEAD) and text.endswith("…")):
        return ""
    return text[len(_CHECKING_HEAD):-1]


def merge_subject(card) -> str:
    """`Merge card/<id8>: <title>` — the subject the history's own merge
    commits carry. The title is whitespace-collapsed and clamped; an empty
    one leaves the id alone."""
    card = card if isinstance(card, dict) else {}
    title = _SPACES.sub(" ", str(card.get("title") or "")).strip()
    if len(title) > MAX_TITLE_CHARS:
        title = title[:MAX_TITLE_CHARS - 1].rstrip() + "…"
    head = f"Merge {worktrees.BRANCH_PREFIX}{worktrees.short_id(card.get('id'))}"
    return f"{head}: {title}" if title else head


def _clamp_title(title) -> str:
    title = _SPACES.sub(" ", str(title or "")).strip()
    if len(title) > MAX_TITLE_CHARS:
        title = title[:MAX_TITLE_CHARS - 1].rstrip() + "…"
    return title


def batch_report(started, skipped) -> str:
    """The batch press's reply: what is merging, in order, and what was not
    taken and why. `started` is a list of titles, `skipped` a list of
    `(title, words)`."""
    started = list(started or [])
    skipped = list(skipped or [])
    left = "; ".join(f"{_clamp_title(t)} — {str(w).rstrip('.')}"
                     for t, w in skipped)
    if not started:
        return f"Nothing was merged: {left}." if left else "Nothing was merged."
    noun = "card" if len(started) == 1 else "cards"
    text = (f"Merging {len(started)} {noun} into main, one after another: "
            + ", ".join(_clamp_title(t) for t in started) + ".")
    if left:
        text += f" Not merged: {left}."
    return text


def merge_env(base=None) -> dict:
    """`work_record.git_env` plus the two settings that keep a merge from
    ever opening an editor."""
    env = work_record.git_env(base)
    env["GIT_EDITOR"] = "true"
    env["GIT_MERGE_AUTOEDIT"] = "no"
    return env


# --- the argv ----------------------------------------------------------------

def argv_head_branch(root: str) -> list:
    """The branch `HEAD` is on, short; exit 1 and nothing when detached."""
    return work_record._git_read(root) + ["symbolic-ref", "-q", "--short", "HEAD"]


def argv_tip(root: str, ref: str) -> list:
    """The commit a ref names (full hash), or nothing."""
    return work_record._git_read(root) + [
        "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"]


def argv_landed(root: str, trunk: str, branch: str) -> list:
    """The newest trunk commit whose message names `branch`'s merge, or
    nothing: Dark Army's own `Merge card/<id8>: <title>` or git's default
    `Merge branch '<branch>'`. Read only for a card whose branch is gone."""
    head = str(branch).split("-", 1)[0]
    return work_record._git_read(root) + [
        "log", "-1", "--format=%H", "--fixed-strings",
        f"--grep=Merge {head}:", f"--grep=Merge branch '{branch}'",
        str(trunk), "--"]


def argv_merge_base(root: str, left: str, right: str) -> list:
    return work_record._git_read(root) + ["merge-base", str(left), str(right)]


def argv_ahead_behind(root: str, trunk: str, branch: str) -> list:
    """`<behind>\\t<ahead>`: commits only the trunk has, then commits only
    the branch has."""
    return work_record._git_read(root) + [
        "rev-list", "--left-right", "--count", f"{trunk}...{branch}"]


def argv_log(root: str, base: str, branch: str) -> list:
    """The branch's own commits since `base`, newest first, one more than the
    page holds so a cut is knowable."""
    return work_record._git_read(root) + [
        "log", "--no-color", "--format=%H%x1f%an%x1f%at%x1f%s%x1e",
        "-n", str(MAX_COMMITS + 1), f"{base}..{branch}", "--"]


def argv_numstat_range(root: str, base: str, branch: str) -> list:
    """Files the branch changed since `base`, with line counts, NUL
    separated. No rename detection: a rename is a delete and an add, so a
    row's path is always a path that exists on one side."""
    return work_record._git_read(root) + [
        "diff", *work_record.DIFF_HARDENING, "--numstat", "-z", "--no-renames",
        str(base), str(branch), "--"]


def argv_range_file_diff(root: str, base: str, branch: str, rel: str) -> list:
    """One file's changes since `base`, the path taken literally."""
    return work_record._git_read(root) + [
        "--literal-pathspecs", "diff", *work_record.DIFF_HARDENING, "--no-color", "--no-renames",
        str(base), str(branch), "--", str(rel)]


def argv_checkout_detach(path: str, ref: str) -> list:
    """Put the folder on a bare commit — the trunk's tip — so the merge
    commit hangs from no branch."""
    return work_record._git(path) + ["checkout", "--quiet", "--detach", str(ref)]


def argv_checkout_branch(path: str, branch: str) -> list:
    """Put the folder back on the card's branch."""
    return work_record._git(path) + ["checkout", "--quiet", str(branch), "--"]


def argv_merge(path: str, branch: str, subject: str, body: str = "") -> list:
    """The merge commit: always a commit (`--no-ff`), titled `subject`. A
    non-empty `body` (`merge_body`) is a second `-m` after the subject, so
    the subject stays the first `-m` and the branch stays last. `--no-log`
    keeps a person's `merge.log` setting from appending a commit summary
    after the trailers, which would stop git reading them as trailers."""
    argv = work_record._git(path) + [
        "merge", "--no-ff", "--no-log", "--quiet", "-m", str(subject)]
    if body:
        argv += ["-m", str(body)]
    return argv + [str(branch)]


def argv_merge_abort(path: str) -> list:
    return work_record._git(path) + ["merge", "--abort"]


def argv_unmerged(path: str) -> list:
    """The files a stopped merge left in conflict, NUL separated."""
    return work_record._git_read(path) + [
        "diff", *work_record.DIFF_HARDENING, "--name-only", "-z",
        "--diff-filter=U"]


def argv_status(path: str) -> list:
    """Everything uncommitted in a folder: modified, staged, every untracked
    file listed, NUL separated."""
    return work_record._git_read(path) + [
        "status", "--porcelain", "-z", "--untracked-files=all"]


def argv_incoming(root: str, base: str, tip: str) -> list:
    """The paths a move from `base` to `tip` changes in a work tree, NUL
    separated, renames as a delete and an add."""
    return work_record._git_read(root) + [
        "diff", *work_record.DIFF_HARDENING, "--name-only", "-z", "--no-renames",
        str(base), str(tip), "--"]


def argv_ff(root: str, tip: str, *, autostash: bool = False) -> list:
    """Move the checked-out branch forward onto `tip` — and only forward.
    With `autostash`, git sets the work tree's uncommitted tracked changes
    aside first and lays them back on top afterwards (`carry_ok` has already
    proved they apply cleanly); a lay-back that fails anyway leaves them in
    git's stash list, never lost."""
    argv = work_record._git(root) + ["merge", "--ff-only"]
    if autostash:
        argv.append("--autostash")
    return argv + ["--no-edit", str(tip)]


def argv_stash_create(root: str) -> list:
    """A commit holding the work tree's uncommitted tracked changes, printed
    and stored nowhere: nothing in the work tree, the index or the stash
    list changes. Empty output when there is nothing to hold."""
    return work_record._git(root) + ["stash", "create"]


def argv_stash_count(root: str) -> list:
    """The stash list, one hash per line — counted before and after an
    autostash to tell whether git had to keep the changes there."""
    return work_record._git_read(root) + ["stash", "list", "--format=%H"]


def argv_carry_check(root: str, base: str, tip: str, local: str) -> list:
    """Would the main checkout's uncommitted changes (`local`, from
    `argv_stash_create`) apply cleanly on top of the merge (`tip`)? A
    three-way merge of the two over `base` computed in git's object store
    alone — no work tree, no index, no ref is touched. Exit 0 is clean;
    exit 1 is a conflict."""
    return work_record._git_read(root) + [
        "merge-tree", "--write-tree", "--no-messages", "--name-only",
        f"--merge-base={base}", str(tip), str(local)]


def argv_trial_merge(root: str, trunk: str, branch: str) -> list:
    """Would `trunk` and `branch` merge cleanly now? Computed in git's
    object store alone — no work tree, no index, no ref is touched. Exit 0
    is clean; exit 1 is a conflict."""
    return work_record._git_read(root) + [
        "merge-tree", "--write-tree", "--no-messages", "--name-only",
        str(trunk), str(branch)]


def argv_commit_tree(root: str, tree: str, parent: str, subject: str,
                     body: str) -> list:
    """One single-parent commit of `tree` on `parent`, printed as its hash.
    No work tree, index or ref is touched and no hook runs (a fast track,
    `docs/fast-track.md`)."""
    return work_record._git(root) + [
        "commit-tree", str(tree), "-p", str(parent), "-m", str(subject),
        "-m", str(body)]


def argv_raw_diff(root: str, base: str, tip: str) -> list:
    """Every file `tip` changes against `base` with its modes and status,
    renames as a delete and an add, NUL separated."""
    return work_record._git_read(root) + [
        "diff", *work_record.DIFF_HARDENING, "--raw", "-z", "--no-renames",
        str(base), str(tip), "--"]


def argv_file_patch(root: str, base: str, tip: str, rel: str) -> list:
    """One file's changed lines, without context."""
    return work_record._git_read(root) + [
        "--literal-pathspecs", "diff", *work_record.DIFF_HARDENING, "-U0",
        "--no-renames", "--no-color", str(base), str(tip), "--", str(rel)]


def argv_added_paths(root: str, base: str, tip: str) -> list:
    return work_record._git_read(root) + [
        "diff", *work_record.DIFF_HARDENING, "--name-only", "-z",
        "--no-renames", "--diff-filter=A", str(base), str(tip), "--"]


def fast_body(card, checked_tree: str, *, takes_back: str = "") -> str:
    """The trailers of a fast track's one commit. `Fast-Track:` is how a
    later failure tells it from a reviewed merge."""
    card = card if isinstance(card, dict) else {}
    lines = [f"Card: {card.get('id') or ''}", "Fast-Track: yes"]
    lines.append(f"Takes-Back: {takes_back}" if takes_back
                 else "Review: ship")
    lines.append(f"Checked-Tree: {checked_tree}")
    return "\n".join(lines)


def take_back_subject(card) -> str:
    """`Take back card/<id8>: <title>`."""
    return "Take back" + merge_subject(card)[len("Merge"):]


def argv_update_ref(root: str, trunk: str, new: str, old: str) -> list:
    """Move the branch pointer, only if it still holds `old`."""
    return work_record._git(root) + [
        "update-ref", "-m", "Dark Army: merge a finished card",
        f"refs/heads/{trunk}", str(new), str(old)]


def argv_branch_delete(root: str, branch: str) -> list:
    """The safe delete: git refuses a branch that is not merged."""
    return work_record._git(root) + ["branch", "-d", str(branch)]


def argv_branch_delete_ref(root: str, branch: str, old: str) -> list:
    """Delete a branch's ref only while it still holds `old` (the tip that
    was merged). Not `branch -D`, and not `-d` either, which judges the
    branch against whatever the main checkout has checked out and so
    refuses when that is not the trunk."""
    return work_record._git(root) + [
        "update-ref", "-m", "Dark Army: delete a merged card branch", "-d",
        f"refs/heads/{branch}", str(old)]


def argv_ls_files_tagged(path: str, paths) -> list:
    """Which of `paths` the folder's index holds, each with its state tag
    (`H` cached, `S` skip-worktree, …), NUL separated (`parse_tagged`)."""
    return work_record._git_read(path) + [
        "--literal-pathspecs", "ls-files", "-t", "-z", "--",
        *[str(p) for p in paths]]


def argv_restore_head(path: str, paths) -> list:
    """Put paths back to the folder's `HEAD` bytes, index and file both."""
    return work_record._git(path) + [
        "--literal-pathspecs", "checkout", "HEAD", "--",
        *[str(p) for p in paths]]


def argv_git_path(path: str, *names: str) -> list:
    """Where git keeps each of `names` for this work tree (correct when
    `.git` is a file), one line per name, in order."""
    argv = work_record._git_read(path) + ["rev-parse"]
    for name in names:
        argv += ["--git-path", str(name)]
    return argv


def argv_status_tracked(path: str) -> list:
    """Only the tracked files with uncommitted changes: no untracked listing,
    so a large untracked tree costs nothing. NUL separated; read with
    `count_status_entries`."""
    return work_record._git_read(path) + [
        "status", "--porcelain", "-z", "--untracked-files=no"]


# --- the parsers --------------------------------------------------------------

def _text(data) -> str:
    if isinstance(data, (bytes, bytearray)):
        return bytes(data).decode("utf-8", "replace")
    return str(data or "")


def trunk_from(symbolic) -> str:
    """The trunk's local name out of `argv_base_ref`'s answer (`origin/main`
    → `main`), or `""`."""
    base = worktrees.base_from(_text(symbolic).strip())
    if not base:
        return ""
    return base.split("/", 1)[1] if base.startswith("origin/") else base


def argv_local_branches(root: str) -> list:
    """Every local branch's short name, one a line."""
    return work_record._git_read(root) + [
        "for-each-ref", "--format=%(refname:short)", "refs/heads"]


def only_own_branch(listing) -> str:
    """The one local branch that is not Dark Army's (a card's or a joined
    review's), or `""` when there are none or several."""
    own = own_branches(listing)
    return own[0] if len(own) == 1 else ""


def own_branches(listing) -> list:
    """The local branches that are not Dark Army's, out of
    `argv_local_branches`' answer."""
    return [name for name in _text(listing).split()
            if not name.startswith((worktrees.BRANCH_PREFIX,
                                    BATCH_BRANCH_PREFIX, "factory/"))]


def is_tip(value) -> bool:
    """Whether `value` is a full commit hash, lowercase."""
    return isinstance(value, str) and bool(_TIP.match(value))


def parse_paths_z(data) -> list:
    """NUL-separated paths into a list; empties dropped, a quoted path
    dropped for `work_record.parse_numstat`'s reason."""
    out = []
    for chunk in _text(data).split("\0"):
        path = chunk.strip("\n")
        if path and not path.startswith('"'):
            out.append(path)
    return out


def parse_tagged(data) -> dict:
    """`argv_ls_files_tagged`'s answer as `{path: {tags}}`."""
    out: dict = {}
    for entry in _text(data).split("\0"):
        if len(entry) > 2 and entry[1] == " ":
            out.setdefault(entry[2:], set()).add(entry[0])
    return out


def parse_status_paths(data) -> list:
    """The paths `argv_status` lists, both sides of a rename or a copy.
    Ignored entries are not in the output at all."""
    entries = _text(data).split("\0")
    out = []
    i = 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if len(entry) < 4 or entry[2] != " ":
            continue
        code, path = entry[:2], entry[3:]
        if code == "!!":
            continue
        out.append(path)
        if ("R" in code or "C" in code) and i < len(entries) and entries[i]:
            out.append(entries[i])
            i += 1
    return out


def count_status_entries(data) -> int:
    """How many tracked files `argv_status_tracked` lists, a rename or a copy
    counted once (its second entry is the old path, not another file)."""
    entries = _text(data).split("\0")
    count = 0
    i = 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if len(entry) < 4 or entry[2] != " " or entry[:2] in ("!!", "??"):
            continue
        count += 1
        code = entry[:2]
        if ("R" in code or "C" in code) and i < len(entries) and entries[i]:
            i += 1
    return count


def parse_status_untracked(data) -> list:
    """The untracked paths (`??`) `argv_status` lists. An autostash never
    carries these, so one the merge would meet still refuses."""
    out = []
    for entry in _text(data).split("\0"):
        if len(entry) >= 4 and entry[:3] == "?? ":
            out.append(entry[3:])
    return out


def is_sha(value) -> bool:
    """A whole object hash, as `argv_stash_create` prints one."""
    return bool(_TIP.match(_text(value).strip()))


def overlap(dirty, incoming) -> list:
    """The sorted unsaved paths the move would touch: one equal to a path
    the move changes, or one that is a folder holding it or inside it (a file
    where a folder would be made, or the reverse)."""
    incoming = sorted({str(p) for p in incoming or [] if p})
    hit = set()
    for d in sorted({str(p) for p in dirty or [] if p}):
        for i in incoming:
            if d == i or i.startswith(d + "/") or d.startswith(i + "/"):
                hit.add(d)
                break
    return sorted(hit)


def listed(paths, limit: int = MAX_LISTED_PATHS) -> str:
    """Paths in one sentence: the first few, then "and N more"."""
    paths = [str(p) for p in paths or []]
    if len(paths) <= limit:
        return ", ".join(paths)
    return f"{', '.join(paths[:limit])} and {len(paths) - limit} more"


def parse_worktree_branches(text) -> dict:
    """`{realpath: branch}` over `git worktree list --porcelain`; a detached
    or bare entry maps to `""`. Read by name, never counted."""
    out: dict = {}
    path = None
    for line in _text(text).splitlines():
        if line.startswith("worktree "):
            path = os.path.realpath(line[len("worktree "):].strip())
            out[path] = ""
        elif line.startswith("branch ") and path is not None:
            ref = line[len("branch "):].strip()
            out[path] = ref[len("refs/heads/"):] \
                if ref.startswith("refs/heads/") else ref
    return out


def parse_log(data) -> tuple:
    """`(commits, truncated)` out of `argv_log`'s answer: `sha8`, `author`,
    `at` (epoch seconds), `subject`, at most `MAX_COMMITS`."""
    rows = []
    for record in _text(data).split("\x1e"):
        record = record.strip("\n")
        if not record:
            continue
        parts = record.split("\x1f")
        if len(parts) < 4:
            continue
        try:
            at = int(parts[2])
        except ValueError:
            at = 0
        rows.append({"sha8": parts[0].strip()[:8], "author": parts[1],
                     "at": at, "subject": "\x1f".join(parts[3:]).strip()})
    return rows[:MAX_COMMITS], len(rows) > MAX_COMMITS


def parse_numstat_z(data) -> tuple:
    """`(rows, truncated, total)` out of `argv_numstat_range`'s answer. A
    binary file is `binary: True` with no counts of its own (`added` and
    `removed` are 0); a path git quoted is dropped; every row says `is_test`
    and the tests come first (`tests_first.is_test_path`); the list is clamped to
    `work_record.MAX_FILES` with `total` honest."""
    rows = []
    for chunk in _text(data).split("\0"):
        chunk = chunk.lstrip("\n")
        if not chunk:
            continue
        parts = chunk.split("\t", 2)
        if len(parts) < 3:
            continue
        added, removed, path = parts[0], parts[1], parts[2]
        if not path or path.startswith('"'):
            continue
        if added == "-" or removed == "-":
            rows.append({"path": path, "added": 0, "removed": 0,
                         "binary": True,
                         "is_test": tests_first.is_test_path(path)})
            continue
        try:
            rows.append({"path": path, "added": int(added),
                         "removed": int(removed), "binary": False,
                         "is_test": tests_first.is_test_path(path)})
        except ValueError:
            continue
    # Tests first, stable inside each group, and before the clamp so the cut
    # keeps them; the diff route indexes this same order.
    rows.sort(key=lambda row: not row["is_test"])
    kept, truncated, total = work_record.clamp_files(rows)
    return kept, truncated, total


def parse_ahead_behind(text) -> tuple:
    """`(behind, ahead)` out of `argv_ahead_behind`'s answer, `(0, 0)` for
    anything else."""
    parts = _text(text).split()
    if len(parts) != 2:
        return 0, 0
    try:
        return int(parts[0]), int(parts[1])
    except ValueError:
        return 0, 0


def parse_verdict(text) -> str:
    """`ship`, `stop` or `""`: read off the **first non-empty line** only —
    `VERDICT: SHIP` or `VERDICT: STOP — reason`, any case."""
    for line in _text(text).splitlines():
        if not line.strip():
            continue
        found = _VERDICT.match(line)
        return found.group(1).lower() if found else ""
    return ""


def asked_to_wait(text) -> bool:
    """Whether the first non-empty line is `VERDICT: WAIT`, any case. Never a
    verdict: `parse_verdict` reads it as none, so nothing merges on it."""
    for line in _text(text).splitlines():
        if line.strip():
            return bool(_WAIT_VERDICT.match(line))
    return False


def verdict_word(verdict: str) -> str:
    return str(verdict or "").upper()


def review_current(review_tip, branch_tip) -> bool:
    """Whether a verdict was given for the branch as it stands."""
    return bool(review_tip) and str(review_tip) == str(branch_tip or "")


# --- the pull-request rubric ---------------------------------------------------

def _clamp(text: str, limit: int) -> str:
    if limit <= 0:
        return ""
    if len(text) > limit:
        text = text[:max(limit - 1, 0)].rstrip() + "…"
    return text


def _scrub(value) -> tuple:
    """`public_text` before its clamp, and how many items each kind of
    `_SCRUBS` replaced."""
    text = _text(value)
    text = _SPACES.sub(" ", text)
    # Control characters, and every format character (direction overrides
    # and isolates, zero-width joiners): invisible, and able to make a
    # commit message read differently from what it says.
    text = "".join(ch for ch in text
                   if unicodedata.category(ch) not in ("Cc", "Cf"))
    text = _PRIVATE_PATH.sub("<path>", text)
    tally: dict = {}
    # Twice: a replacement can open a token the first pass could not see (the
    # space in `issue 3-nas.local`, the `>` before `~/x`).
    for _pass in range(2):
        for kind, pattern, replacement in _SCRUBS:
            text, found = pattern.subn(replacement, text)
            if found:
                tally[kind] = tally.get(kind, 0) + found
        chained = sum(m.group(2).count("#")
                      for m in _CHAINED_ISSUE.finditer(text))
        if chained:
            tally["issue_ref"] = tally.get("issue_ref", 0) + chained
            text = _CHAINED_ISSUE.sub(
                lambda m: m.group(1) + m.group(2).replace("#", "issue "),
                text)
        text = _PRIVATE_PATH.sub("<path>", text)
    text = text.replace("Merge card/", "merge of card/")
    text = text.replace("Merge batch/", "merge of batch/")
    text = text.replace("Merge branch '", "merge of branch '")
    return text, tally


def public_text(value, limit: int = RUBRIC_FIELD_MAX_CHARS) -> str:
    """Reviewer-written words made fit for a commit message that a later push
    makes public, in this order: one line, control and direction-override
    characters gone; every home or absolute path on this Mac `<path>`; a
    URL's user name and password dropped; a GitHub issue or pull-request URL
    `owner/repo issue N`; emails `<email>`; IPv4 addresses `<address>`;
    home-network names `<host>`; `owner/repo#N`, `GH-N` and `#N` rewritten
    `issue N`, so a push neither closes nor links an issue; every
    `Merge card/` (the subject's own words, which `argv_landed` greps the
    whole message for) and `Merge branch '` (git's own) rewritten; clamped
    to `limit` last, so no half-cut address slips past. Idempotent: the
    stored rubric is scrubbed again by `merge_body`."""
    text, _tally = _scrub(value)
    return _clamp(text.strip(), int(limit))


def door_word(value) -> str:
    """`one-way`, `two-way` or `""`, off the value's leading word — so
    `one-way — a stored shape` counts and `maybe` does not."""
    text = _text(value).strip().lstrip("`*_\"' ")
    found = _DOOR_WORD.match(text)
    return f"{found.group(1).lower()}-way" if found else ""


def cleanup_word(value) -> str:
    """`none`, `needed`, `done` or `""`, off the value's leading word."""
    text = _text(value).strip().lstrip("`*_\"' ")
    found = _CLEANUP_WORD.match(text)
    return found.group(1).lower() if found else ""


def _unquote(value: str) -> str:
    """One matching pair of backticks around a value taken off."""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] == "`":
        value = value[1:-1].strip()
    return value


def _rubric_shape(line: str) -> str:
    """A rubric line with its list lead (`-`, `*`, `1.`), bold and a
    backtick pair around the label or the whole `Label: value` taken off."""
    text = line.strip()
    if text[:1] in "-*" and text[1:2] in (" ", "\t"):
        text = text[2:].strip()
    text = _LIST_NUMBER.sub("", text)
    text = text.replace("**", "").strip()
    if text.startswith("`"):
        end = text.find("`", 1)
        if end > 0:
            text = text[1:end] + text[end + 1:]
    return text.strip()


def _rubric_label(raw: str) -> str:
    label = _SPACES.sub(" ", raw.replace("-", " ")).strip().lower()
    return _RUBRIC_LABELS.get(label, "")


def _rubric_fields(text):
    """The unscrubbed `{key: value}` under a review answer's `VERDICT:` line,
    as `parse_rubric` describes, or `None` without that line."""
    lines = _text(text).splitlines()
    at = 0
    while at < len(lines) and not lines[at].strip():
        at += 1
    if at >= len(lines) or not _VERDICT.match(lines[at]):
        return None
    at += 1
    while at < len(lines) and not lines[at].strip():
        at += 1
    raw: dict = {}
    read = 0  # labelled lines
    scanned = 0  # every non-blank line, wraps included
    blank_run = 0
    last = ""  # the field a wrapped line continues, while it may
    for line in lines[at:]:
        if not line.strip():
            blank_run += 1
            # Before the block starts a blank line ends the look; inside it
            # one blank line between fields is tolerated, two are not.
            if not raw or blank_run > 1:
                break
            continue
        follows_blank = blank_run > 0
        blank_run = 0
        scanned += 1
        if scanned > RUBRIC_MAX_SCAN_LINES:
            break
        found = _RUBRIC_LINE.match(_rubric_shape(line))
        if not found:
            if last and not follows_blank and not _MARKDOWN_LEAD.match(line):
                # A value hard-wrapped onto the next line: join it on.
                raw[last] = f"{raw[last]} {line.strip()}".strip()
                continue
            if raw:
                break  # prose after a blank line: the account has begun
            continue
        read += 1
        if read > RUBRIC_MAX_LINES:
            break
        key = _rubric_label(found.group(1))
        last = ""
        if key and key not in raw:
            raw[key] = _unquote(found.group(2))
            last = key
    return raw


def parse_rubric(text) -> tuple:
    """`(rubric, missing)` off a review's answer. The first non-empty line
    must be the `VERDICT:` line (else `({}, ("verdict",))`); blank lines
    after it are skipped, then up to `RUBRIC_MAX_LINES` labelled lines are
    read as `Label: value` (one blank line between fields tolerated), a
    leading bullet, number, backticks and bold tolerated; a line with no
    label straight after a field is a hard wrap joined onto its value (and
    not counted) unless it opens markdown structure (`_MARKDOWN_LEAD`),
    which, like one after a blank line, ends the block; at most
    `RUBRIC_MAX_SCAN_LINES` lines are scanned; labels in any case, unknown
    labels ignored, the first of each kept. `rubric` carries every `RUBRIC_KEYS` key (`door` and `cleanup` as
    their closed words or `""`); `missing` names, in the form's order, each
    field absent or outside its closed set, and What to delete when Cleanup
    is `needed` without it."""
    raw = _rubric_fields(text)
    if raw is None:
        return {}, ("verdict",)
    rubric = {key: public_text(raw.get(key, "")) for key in RUBRIC_KEYS}
    rubric["door"] = door_word(raw.get("door", ""))
    rubric["cleanup"] = cleanup_word(raw.get("cleanup", ""))
    if rubric["delete"].strip().lower() in ("none", "n/a", "-", "—"):
        rubric["delete"] = ""
    missing = [name for key, name in _RUBRIC_NAMES if not rubric[key]]
    if rubric["cleanup"] == "needed" and not rubric["delete"]:
        missing.append("What to delete")
    return rubric, tuple(missing)


def scrub_tally(text) -> tuple:
    """`(count, kind)` of what the scrubs replace in the fields of a review's
    answer that a merge body carries: `kind` is one `_SCRUBS` word or
    `mixed`, `(0, "")` when nothing was replaced. Counted off the answer,
    because the stored rubric is already clean. Paths are not counted."""
    raw = _rubric_fields(text) or {}
    total: dict = {}
    for key in ("intent", "recap", "delete", "risk"):
        for kind, found in _scrub(raw.get(key, ""))[1].items():
            total[kind] = total.get(kind, 0) + found
    if not total:
        return 0, ""
    kind = next(iter(total)) if len(total) == 1 else "mixed"
    return sum(total.values()), kind


def settle_door(rubric, plan_door) -> dict:
    """The reviewer's door against the plan's: a plan that says one-way keeps
    the change one-way whatever the answer said. Raises, never lowers; a
    plan with no door (or no plan) imposes nothing. The answer's own word is
    kept as `answered_door`, for the Changes line that says so."""
    out = dict(rubric or {})
    out["answered_door"] = str(out.get("door") or "")
    if door_word(plan_door) == "one-way":
        out["door"] = "one-way"
    return out


def rubric_json(rubric, tip, plan_door, limits=()) -> str:
    """The stored form of a settled rubric (`review_rubric`): sorted keys,
    `version`, the reviewed `tip` (the downgrade guard `load_rubric` checks)
    and the plan's door. `limits` are the raises a STOP named
    (`daemon_test_limits.stop_wishes`); `load_rubric` does not read them.
    Fields are cut shorter until it fits `MAX_RUBRIC_JSON_CHARS`."""
    rubric = rubric if isinstance(rubric, dict) else {}
    limit = RUBRIC_FIELD_MAX_CHARS
    while True:
        record = {"version": 1, "tip": str(tip or ""),
                  "plan_door": door_word(plan_door),
                  "answered_door": door_word(rubric.get("answered_door")
                                             or rubric.get("door"))}
        for key in RUBRIC_KEYS:
            record[key] = _clamp(str(rubric.get(key) or ""), limit)
        if limits:
            record["limits"] = list(limits)
        text = json.dumps(record, sort_keys=True, ensure_ascii=False)
        if len(text) <= MAX_RUBRIC_JSON_CHARS or limit <= 20:
            return text if len(text) <= MAX_RUBRIC_JSON_CHARS else ""
        limit //= 2


def load_rubric(text, review_tip) -> dict:
    """The stored rubric for the verdict beside it, or `{}`: empty, not JSON,
    not an object, written for another tip (an older build recorded a newer
    verdict and left this one behind) or a door or cleanup outside its
    closed set. Unknown keys are ignored, missing ones read `""`."""
    if not text or not review_tip:
        return {}
    try:
        record = json.loads(str(text))
    except (TypeError, ValueError):
        return {}
    if not isinstance(record, dict) \
            or str(record.get("tip") or "") != str(review_tip):
        return {}
    out = {key: str(record.get(key) or "") for key in RUBRIC_KEYS}
    if out["door"] not in DOORS or out["cleanup"] not in CLEANUPS:
        return {}
    out["plan_door"] = door_word(record.get("plan_door"))
    out["answered_door"] = door_word(record.get("answered_door"))
    return out


def one_way_ship(card) -> bool:
    """A stored SHIP on a one-way change with no merge state since. A fresh
    one arms its merge like any SHIP; one left unmerged (an older verdict, a
    lost pending merge) is merged at the reviewed tip by the next Review &
    merge press, and the autopilot merges it the same way."""
    card = card if isinstance(card, dict) else {}
    if str(card.get("review_verdict") or "") != "ship" \
            or str(card.get("merge_state") or ""):
        return False
    rubric = load_rubric(card.get("review_rubric"), card.get("review_tip"))
    return rubric.get("door") == "one-way"


def kept_review(card, record) -> str:
    """Why this card's passed review still counts after its merge stopped
    (one of `KEPT_REVIEW_CAUSES`), or `""`. `record` is what was written down
    at the stop: the cause, the reviewed tip and the exact note the card
    carried then. The note is what voids a stale record (any later stop
    changes it), so it is compared and never read for its meaning. The branch
    is not looked at: the press asks git. Pure."""
    card = card if isinstance(card, dict) else {}
    record = record if isinstance(record, dict) else {}
    cause, tip, note = (record.get(k) for k in ("cause", "tip", "note"))
    if cause not in KEPT_REVIEW_CAUSES or not is_tip(tip) or not note:
        return ""
    if str(card.get("review_verdict") or "") != "ship" \
            or str(card.get("merge_state") or "") != "blocked" \
            or card.get("review_tip") != tip \
            or card.get("merge_note") != note:
        return ""
    return cause


def rubric_lines(rubric) -> list:
    """The Changes section's lines, in Dark Army's words, drawn verbatim by
    both clients. `[]` for an empty rubric."""
    rubric = rubric if isinstance(rubric, dict) else {}
    if not rubric:
        return []
    lines = []
    if rubric.get("intent"):
        lines.append(f"Intent: {rubric['intent']}")
    door = rubric.get("door")
    if door == "one-way":
        lines.append("Door: one-way — expensive to undo, so the merge is "
                     "yours")
    elif door == "two-way":
        lines.append("Door: two-way — cheap to reverse")
    cleanup = rubric.get("cleanup")
    if cleanup == "needed":
        lines.append(f"Cleanup: needed — delete: {rubric.get('delete') or ''}"
                     .rstrip())
    elif cleanup:
        lines.append(f"Cleanup: {cleanup}")
    if rubric.get("recap"):
        lines.append(f"System recap: {rubric['recap']}")
    if rubric.get("risk"):
        lines.append(f"Risk: {rubric['risk']}")
    if rubric.get("plan_door") == "one-way" \
            and rubric.get("answered_door") != "one-way":
        lines.append(PLAN_ONE_WAY_KEPT_LINE)
    return lines


def merge_body(card, branch_tip) -> str:
    """The body of Dark Army's merge commit: when the card's verdict was
    given for `branch_tip`, the Intent and System recap paragraphs, then the
    trailers `Card`, `Review`, `Reviewed-Tip` and, from a rubric stored for
    that tip, `Door`, `Cleanup`, `What-To-Delete` (when any) and `Risk`;
    otherwise exactly `Card: <id>` and `Review: none`. Every value goes
    through `public_text`, and the whole is clamped to `MAX_BODY_CHARS`
    with the trailers kept whole (the paragraphs are cut first)."""
    card = card if isinstance(card, dict) else {}
    cid = public_text(card.get("id"), 64)
    verdict = str(card.get("review_verdict") or "")
    tip = str(card.get("review_tip") or "")
    if verdict not in ("ship", "stop") or not review_current(tip, branch_tip):
        return f"Card: {cid}\nReview: none"
    trailers = [f"Card: {cid}", f"Review: {verdict_word(verdict)}",
                f"Reviewed-Tip: {public_text(tip, 64)}"]
    rubric = load_rubric(card.get("review_rubric"), tip)
    paragraphs = []
    if rubric:
        trailers.append(f"Door: {rubric['door']}")
        trailers.append(f"Cleanup: {rubric['cleanup']}")
        if rubric["delete"]:
            trailers.append(f"What-To-Delete: {public_text(rubric['delete'])}")
        if rubric["risk"]:
            trailers.append(f"Risk: {public_text(rubric['risk'])}")
        paragraphs = [public_text(rubric[k]) for k in ("intent", "recap")
                      if rubric[k]]
    tail = "\n".join(trailers)
    room = MAX_BODY_CHARS - len(tail) - 2
    head = _clamp("\n\n".join(p for p in paragraphs if p), room)
    if not head or len(head) < 2:
        return tail[:MAX_BODY_CHARS]
    return f"{head}\n\n{tail}"


def conflict_note(trunk: str, files) -> str:
    return CONFLICT_NOTE.format(trunk, listed(files) or "some files")


def merged_note(trunk: str, tip: str, *, unchecked: bool = False,
                folder_kept: bool = False, branch_kept: bool = False) -> str:
    note = MERGED_NOTE.format(trunk, str(tip or "")[:8])
    if unchecked:
        note += MERGED_UNCHECKED_NOTE
    if folder_kept:
        note += FOLDER_KEPT_SUFFIX
    if folder_kept or branch_kept:
        note += BRANCH_KEPT_SUFFIX
    return note


def sha8(value) -> str:
    text = str(value or "")
    return text[:8] if text else ""


# A merge held while Dark Army is rebuilt and restarted (`daemon_rebuild`).
HELD_FOR_RESTART_NOTE = ("Dark Army is about to rebuild and restart; this "
                         "merge runs right after.")
HELD_FOR_RESTART_LINE = "Waiting for Dark Army's restart"
BATCH_HELD_REFUSAL = ("Dark Army is rebuilding and will restart; press Merge "
                      "again once it is back.")
# The same hold while quiet time is on (`docs/quiet-time.md`).
HELD_FOR_QUIET_NOTE = "Quiet time: this merge runs right after it ends."
HELD_FOR_QUIET_LINE = "Waiting for quiet time to end"
QUIET_BATCH_REFUSAL = ("Quiet time is on; press Merge again once it has "
                       "ended.")


# --- several cards as one review and one landing -----------------------------
#
# `docs/card-worktrees.md`, *Several cards as one review*. The daemon half is
# `daemon_review_batch`; everything here is pure.

#: The most cards one group may hold: four review forms fit one answer (a
#: thread message is at most 4,000 characters), five do not.
MAX_BATCH_MERGE = 4
BATCH_BRANCH_PREFIX = "review-batch/"
#: The most of a Lead's reason a press keeps.
BATCH_REASON_MAX = 300

REVIEW_BATCH_OFF_REFUSAL = ("Joining cards into one review is switched off — "
                            "press Review & merge one card at a time.")
REVIEW_BATCH_SIZE_REFUSAL = ("Name two, three or four different cards to "
                             "join.")
REVIEW_BATCH_PROJECTS_REFUSAL = "These cards are of two projects."
REVIEW_BATCH_NO_LANDING_REFUSAL = (
    "Cards are joined only where Dark Army's own landing check is in place — "
    "press Review & merge one card at a time.")
REVIEW_BATCH_STOPPED_REFUSAL = ("its last review or merge stopped, which is "
                                "yours to settle first.")
REVIEW_BATCH_VERDICT_REFUSAL = ("a review said STOP for the version it is at "
                                "now.")
REVIEW_BATCH_DECISION_REFUSAL = "it has a decision waiting for you."
REVIEW_BATCH_GOAL_REFUSAL = ("it belongs to a running goal, which merges its "
                             "own cards.")
REVIEW_BATCH_ONE_WAY_REFUSAL = ("it is already reviewed SHIP on a one-way "
                                "change — press Review & merge on it alone.")
REVIEW_BATCH_ELSEWHERE_REFUSAL = "it is already joined with other cards."
REVIEW_BATCH_HELD_REFUSAL = ("somebody asked for its merge to be held "
                             "first.")
REVIEW_BATCH_WAITS_REFUSAL = ("it waits for a card that is neither merged nor "
                              "joined with it.")
REVIEW_BATCH_ALONE_REFUSAL = ("it is being reviewed on its own after a group "
                              "it was in was taken apart.")
REVIEW_BATCH_MEMBER_REFUSAL = ("This card is joined with others in one Review "
                               "& merge — wait for that to end.")
REVIEW_BATCH_STARTED_NOTE = ("Review & merge started on {0} cards together.")
REVIEW_BATCH_QUEUED_NOTE = ("Queued — these {0} cards are reviewed together "
                            "when their turn comes.")
REVIEW_BATCH_JOIN_NOTE = ("Joined for one review and one merge with {0}. "
                          "Chosen by {1}{2}.")
REVIEW_BATCH_LINE_SUFFIX = " Reviewed together with {0}."
REVIEW_BATCH_MERGED_SUFFIX = " Joined with {0}."
REVIEW_BATCH_CLASH_NOTE = ("Not joined: its changes clash with {0} in {1}. It "
                           "is reviewed on its own, in its place in the line.")
REVIEW_BATCH_SPLIT_NOTE = ("The group was taken apart ({0}). This card is "
                           "reviewed on its own, in its place in the line.")
REVIEW_BATCH_LEFT_NOTE = "Taken out of its group: {0}"
REVIEW_BATCH_AT_FAULT_NOTE = "Review & merge stopped: at fault in its group — {0}"
REVIEW_BATCH_KEPT_BRANCH_NOTE = (" The reviewer's fixes are on the branch {0}, "
                                 "which is kept.")

_CARD_LINE = re.compile(r"^Card: ([0-9a-f]{32})$")
_BATCH_CARD_HEAD = re.compile(r"^CARD\s+`?([0-9a-z]{1,8})`?(?![0-9a-z])",
                              re.IGNORECASE)
_AT_FAULT = re.compile(
    r"^AT FAULT\s*:\s*`?([0-9a-z]{1,8})`?\s*(?:[\u2014\u2013:\-]\s*)?(.*)$",
    re.IGNORECASE)
_REPAIRS = re.compile(r"^Repairs:\s*`?([0-9a-z]{8})`?\s*$", re.MULTILINE)


def batch_subject(token: str, count: int) -> str:
    """`Merge batch/<token8>: <n> cards`, the group's one merge commit."""
    return f"Merge batch/{str(token)[:8]}: {int(count)} cards"


def batch_body(pairs) -> str:
    """One `merge_body` per card, each clamped on its own. A reviewer's
    paragraph that happens to read `Card: <id>` is left out, so only the
    trailers name a card."""
    bodies = []
    for card, tip in pairs:
        body = merge_body(card, tip)
        head, sep, tail = body.rpartition("\n\n")
        if sep:
            head = "\n".join(line for line in head.split("\n")
                             if not line.strip().startswith("Card:"))
            body = f"{head}{sep}{tail}" if head.strip() else tail
        bodies.append(body)
    return "\n\n".join(bodies)


def batch_cards_in(subject: str, body: str) -> list:
    """The card ids a commit names, read **only** under a group's subject."""
    if not re.match(r"Merge batch/[0-9a-f]{8}: ", str(subject or "")):
        return []
    found = []
    for line in str(body or "").splitlines():
        got = _CARD_LINE.match(line)
        if got and got.group(1) not in found:
            found.append(got.group(1))
    return found


def parse_batch_answer(text, ids) -> dict:
    """A group review's answer, for the members' short ids `ids`:
    `{verdict, reason, rubrics, missing, blocks, faults}`. Under `SHIP`, each
    member's `CARD <id8>` block is read with `parse_rubric`; `missing` names
    what a member's form lacks (`("form",)` when it has none at all). Under
    `STOP`, `AT FAULT: <id8> — why` lines name members only."""
    ids = [str(i) for i in ids]
    lines = _text(text).splitlines()
    out = {"verdict": parse_verdict(text), "reason": "", "rubrics": {},
           "missing": {}, "blocks": {}, "faults": {}}
    first = next((ln for ln in lines if ln.strip()), "")
    if out["verdict"] == "stop":
        tail = _VERDICT.sub("", first, count=1)
        out["reason"] = tail.strip().lstrip("\u2014\u2013:- ").strip()
        for line in lines:
            got = _AT_FAULT.match(_rubric_shape(line.lstrip("# ")))
            if got and got.group(1).lower() in ids:
                out["faults"][got.group(1).lower()] = got.group(2).strip()
        return out
    if out["verdict"] != "ship":
        return out
    blocks: dict = {}
    current = ""
    for line in lines[lines.index(first) + 1:]:
        head = _BATCH_CARD_HEAD.match(_rubric_shape(line.lstrip("# ")))
        # Only a member's id opens a block: a wrapped line starting "card
        # reader …" stays where it is.
        if head and head.group(1).lower() in ids:
            current = head.group(1).lower()
            blocks.setdefault(current, [])
        elif current:
            blocks[current].append(line)
    for short in ids:
        if short not in blocks:
            out["missing"][short] = ("form",)
            continue
        block = "\n".join(blocks[short]).strip()
        rubric, missing = parse_rubric("VERDICT: SHIP\n" + block)
        out["blocks"][short] = block
        out["rubrics"][short] = rubric
        out["missing"][short] = missing
    return out


def parse_repairs(log) -> set:
    """The short card ids a branch's own commits say they repaired."""
    text = log.decode("utf-8", "replace") if isinstance(log, bytes) \
        else str(log or "")
    return set(_REPAIRS.findall(text.replace("\x1e", "\n")))


def argv_branch_create(root: str, branch: str, tip: str) -> list:
    """A group's own branch, at the main line's tip."""
    return work_record._git(root) + ["branch", str(branch), str(tip)]


def argv_batch_own(root: str, base: str, branch: str, tips) -> list:
    """The messages of the commits a group's branch holds that are no merge
    and no member's: the reviewer's own."""
    return work_record._git_read(root) + [
        "log", "--no-merges", "--no-color", "--format=%B%x1e",
        f"{base}..{branch}", "--not", *[str(t) for t in tips], "--"]
