"""Deploy — the pure half (docs/deploy.md).

The board's **Deploy** group lists, per project, what is on the main line but
not yet on the remote: the cards whose merge commit is unpushed, the other
commits beside them, and the uncommitted files. One press — **Deploy** on a
project, or **Deploy all** — starts a review run in *deploy mode*
(`review_run` record `mode == "deploy"`): the assistant reviews everything not
on the remote, fixes the BLOCK and FIX findings itself (no picks pause), runs
the security checks, commits and pushes. The security check is a step of its
own and the push is authorised only after it passed.

Pure module: stdlib plus `paths`. It runs no git and holds no state; the
argv builders here are run by `daemon_deploy.DeployVerbsMixin` through the
one bounded git runner (`_git_blocking`).

**The remote** is the person's per-project setting
(`deploy_remote_by_root`, `{root: {"remote": <name or URL>, "public": bool}}`)
or, unset, the remote the branch tracks. It must name one of the project's
own git remotes — by name or by URL — so the unpushed list can be measured
against a tracking ref without touching the network. A URL with credentials
in it is never published (`redact_url`).

**Published elsewhere.** A project whose folder has no remote at all and
whose setting is a GitHub page (`page_name`) is sent there by hand from a
clean copy: it is named and refused (`SEPARATE_PAGE_REFUSAL`). And a setting
that only *matches* a remote by address pushes nothing unless the page's
branch is already part of this folder's work (`ADDRESS_ONLY_REFUSAL`).
"""

from __future__ import annotations

import re
from typing import Optional

from . import merges, work_record

#: The review run's mode for a deploy (`review_run.RECORD_DEFAULTS["mode"]`
#: is `""` for an ordinary review).
MODE = "deploy"

#: How many unpushed mainline commits one project lists; past it `more` says
#: how many were left out. 71 waited on 27 December 2026, so a smaller page
#: hides cards from the Deploy group and the Map.
MAX_COMMITS = 200
#: How many projects the group carries.
MAX_PROJECTS = 24
#: The longest remote setting kept, URL included.
MAX_REMOTE_CHARS = 512
#: How long a project's reading is reused before git is asked again.
REFRESH_SECONDS = 20.0
#: How long a timed refresh may reuse a reading whose repository has not
#: moved (`git_fingerprint`) and whose uncommitted count is unchanged; past
#: this, git is asked in full regardless — the reading also names board
#: cards, and those are not in the fingerprint.
REUSE_MAX_SECONDS = 300.0
#: How long a reused reading's uncommitted count, once confirmed by `git
#: status`, is trusted without asking again while `.git` has not moved. An
#: edit in the working tree shows within this, a commit at the next pass.
STATUS_RECHECK_SECONDS = 60.0
#: How long a finished deploy keeps its project in the group with nothing
#: left to push, so the person sees how it ended.
SHOW_FINISHED_SECONDS = 15 * 60.0
#: How long a failed check after a landed push stays on the row once the
#: run is over, unless a newer deploy replaces it (`KEEP_FINISHED_SECONDS`,
#: the record's own life).
SHOW_FAILED_CHECK_SECONDS = 7 * 24 * 3600.0
#: The same for a check still waiting for a GitHub machine: the day the
#: repository keeps trying it (`tools/ci_rerun_dropped.py`).
SHOW_WAITING_CHECK_SECONDS = 24 * 3600.0

VISIBILITIES = ("public", "private", "unset")

NO_BRANCH_REFUSAL = "the project's checkout is not on a branch"
NO_REMOTE_REFUSAL = ("the project has no remote to deploy to — press Make "
                     "a private GitHub repository on its page in Settings ▸ "
                     "Projects, or add one with git remote add; if it is "
                     "published from another copy, type that page's address "
                     "under Deploy there instead")
UNKNOWN_REMOTE_REFUSAL = ("the deploy remote {remote} is not one of this "
                          "project's git remotes — add it with git remote add, "
                          "or choose another in Settings ▸ Projects ▸ Deploy")
SEPARATE_PAGE_REFUSAL = ("this project is published separately, on {page}: "
                         "its folder has no remote on purpose, so Dark Army "
                         "pushes nothing from here")
ADDRESS_ONLY_REFUSAL = ("{remote} has work this folder does not have, or was "
                        "never read here, so a push there is not offered")
REMOTES_UNREAD_REFUSAL = ("this folder's remotes could not be read, so a "
                          "push is not offered")
NOTHING_REFUSAL = "nothing to deploy — the remote already has everything"
BUSY_REFUSAL = "a deploy or review of this project is already running"
NOT_TRUNK_REFUSAL = ("the project's checkout is on {branch}, not {trunk} — "
                     "deploy pushes the branch the checkout is on")
TRUNK_UNKNOWN_REFUSAL = ("Dark Army cannot tell this project's main branch — "
                         "the checkout is on {branch}, and deploy pushes "
                         "only main or master")
NO_UPSTREAM_REFUSAL = ("{branch} tracks no remote branch — choose the remote "
                       "in Settings ▸ Projects ▸ Deploy")
UNSAFE_NAME_REFUSAL = ("the remote or branch name is not one Dark Army will "
                       "put in a git command")
TERMINAL_OPEN_REFUSAL = ("the last deploy or review of this project still "
                         "has its terminal open — End that run to start again")
# What the group says beside End that run (`held_note`), by what holds it.
HELD_NOTES = {
    # An idle holder: `stale` on a row that offers Deploy (the press closes
    # it), `stale_closed` on a row that offers none.
    "stale": ("The last review/deploy finished and its terminal is still "
              "open. Deploy closes it first, then starts a new one."),
    "stale_closed": ("The last review/deploy finished and its terminal is "
                     "still open. End that run closes it."),
    "running": ("The last review/deploy finished but its session is still "
                "working \u2014 End it to deploy again."),
    "waiting": ("The last review/deploy finished but its session is still "
                "waiting on you \u2014 End it to deploy again."),
}
NO_PUSH_STEP_REFUSAL = ("this project's review steps leave the push out, so "
                        "Dark Army will not push it")

_REMOTE_NAME_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._/-]{0,63}\Z")
_SCP_RE = re.compile(r"\A[A-Za-z0-9._-]+@[A-Za-z0-9.-]+:[^\s]+\Z")
_URL_RE = re.compile(r"\A(?:https?|ssh|git|file)://[^\s]+\Z", re.IGNORECASE)
_SCHEME_RE = re.compile(r"\A([a-z][a-z0-9+.-]*://)(.*)\Z", re.IGNORECASE | re.DOTALL)
_GIT_USER = "g" "it"   # the one scp user that is not a credential
#: The only two shapes a page name is taken from: no user, password, port,
#: query or further path part fits either, so only `owner/repo` comes out.
_PAGE_RE = re.compile(
    r"(?:https://github\.com/|git@github\.com:)([A-Za-z0-9-]{1,39})/"
    r"([A-Za-z0-9._-]{1,100}?)(?:\.git|/)?")
_BRANCH_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._/-]{0,199}\Z")
_MERGE_CARD_RE = re.compile(r"\AMerge card/([a-z0-9]{1,8})[a-z0-9-]*[:\s]")
_MERGE_BRANCH_RE = re.compile(r"\AMerge branch 'card/([a-z0-9]{1,8})")
#: Several finished cards joined by hand and landed in one commit.
_JOINT_RE = re.compile(r"\ALand [\w ]{1,40}cards together: "
                       r"([0-9a-f]{8}(?:, ?[0-9a-f]{8})*)")


# --- the setting ---------------------------------------------------------------

def clean_remote(value) -> str:
    """A usable remote setting — a git remote name or a URL — or `""`.

    Never an argv option (`-…`), never whitespace or a control character,
    never longer than `MAX_REMOTE_CHARS`: the value reaches `git` as an
    argument and the assistant's prompt as text."""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if not text or len(text) > MAX_REMOTE_CHARS or text.startswith("-"):
        return ""
    if any(ord(c) < 33 or ord(c) == 127 for c in text):
        return ""
    if _REMOTE_NAME_RE.match(text) and ".." not in text:
        return text
    if _URL_RE.match(text) or _SCP_RE.match(text):
        return text
    if text.startswith("/") and ".." not in text.split("/"):
        return text
    return ""


def holds_secret(value) -> bool:
    """A web address with a name, a password or a token before its host, or
    any other address with a password there (`ssh://git@host` has none). The
    address is drawn in Settings and sent with the settings list, so a new one
    is refused; `clean_remote` still takes one stored before this rule."""
    m = _SCHEME_RE.match(str(value or "").strip())
    if not m:
        return False
    user, at, _host = re.split(
        r"[/?#]", m.group(2), maxsplit=1)[0].rpartition("@")
    return bool(at) and (
        m.group(1).lower() in ("http://", "https://") or ":" in user)


def clean_entry(raw) -> Optional[dict]:
    """One project's `{remote, public}`; `public` absent means unset. None
    when nothing usable is left."""
    if not isinstance(raw, dict):
        return None
    out: dict = {}
    remote = clean_remote(raw.get("remote"))
    if remote:
        out["remote"] = remote
    if isinstance(raw.get("public"), bool):
        out["public"] = raw["public"]
    return out or None


def clean_settings(mapping) -> dict:
    """The whole stored map, `{root: entry}`; unusable entries dropped."""
    out: dict = {}
    if not isinstance(mapping, dict):
        return out
    for root, raw in mapping.items():
        if not isinstance(root, str) or not root.strip():
            continue
        entry = clean_entry(raw)
        if entry:
            out[root] = entry
    return out


def visibility(entry) -> str:
    """`public`, `private` or `unset` — what the security check is told."""
    value = (entry or {}).get("public") if isinstance(entry, dict) else None
    if value is True:
        return "public"
    if value is False:
        return "private"
    return "unset"


def redact_url(url) -> str:
    """The URL with every credential shape taken off: a scheme URL loses
    everything up to the last `@` before its path (an unencoded `@` in a
    password included) and its query and fragment; an scp-style
    `user@host:path` keeps its user only when it is `git`."""
    text = str(url or "").strip()
    m = _SCHEME_RE.match(text)
    if m:
        rest = m.group(2).split("#", 1)[0].split("?", 1)[0]
        authority, slash, path = rest.partition("/")
        if "@" in authority:
            authority = authority.rsplit("@", 1)[1]
        return m.group(1) + authority + slash + path
    if _SCP_RE.match(text):
        user, _at, rest = text.partition("@")
        return text if user == _GIT_USER else rest
    return text


def safe_name(value) -> bool:
    """A remote name a git command and a prompt can carry: never an option,
    never whitespace, a shell character or `..`."""
    text = str(value or "")
    return bool(_REMOTE_NAME_RE.match(text)) and ".." not in text


def safe_branch(value) -> bool:
    text = str(value or "")
    return (bool(_BRANCH_RE.match(text)) and ".." not in text
            and not text.endswith((".lock", "/")) and "//" not in text)


def _same_url(a: str, b: str) -> bool:
    def norm(u: str) -> str:
        u = redact_url(u).rstrip("/")
        return u[:-4] if u.endswith(".git") else u
    return bool(a) and bool(b) and norm(a) == norm(b)


def page_name(setting) -> str:
    """`owner/repo` of a setting that is a GitHub page's address, else `""`."""
    m = _PAGE_RE.fullmatch(str(setting or ""))
    if not m or m.group(2) in (".", ".."):
        return ""
    return f"{m.group(1)}/{m.group(2)}"


def separate_page(setting, remotes: dict) -> str:
    """The page a project is published on from another copy: its setting is a
    GitHub page and its folder has no remote at all. Else `""`."""
    return "" if remotes else page_name(setting)


def upstream_remote(upstream, remotes: dict) -> str:
    """Which of `remotes` the upstream (`<remote>/<branch>`) is on, or `""`;
    the longest name wins, a remote's name may hold a slash."""
    return next((n for n in sorted(remotes, key=len, reverse=True)
                 if str(upstream or "").startswith(n + "/")), "")


# --- the git readings ----------------------------------------------------------

def argv_remotes(root: str) -> list:
    """`git remote -v`: `<name>\\t<url> (fetch|push)` per line."""
    return work_record._git_read(root) + ["remote", "-v"]


def argv_head_branch(root: str) -> list:
    return work_record._git_read(root) + ["symbolic-ref", "-q", "--short", "HEAD"]


def argv_merged_card(root: str) -> list:
    """One commit that merged a card, or nothing."""
    return work_record._git_read(root) + [
        "log", "-1", "--format=%H", "--grep=^Merge card/", "HEAD"]


def argv_tracking(root: str, remote: str, branch: str) -> list:
    """Whether `refs/remotes/<remote>/<branch>` exists (exit 0 and its hash)."""
    return work_record._git_read(root) + [
        "rev-parse", "--verify", "--quiet",
        f"refs/remotes/{remote}/{branch}^{{commit}}"]


def argv_holds_remote(root: str, remote: str, branch: str) -> list:
    """Exit 0 only when `refs/remotes/<remote>/<branch>` is part of HEAD."""
    return work_record._git_read(root) + [
        "merge-base", "--is-ancestor",
        f"refs/remotes/{remote}/{branch}", "HEAD"]


def argv_unpushed(root: str, remote: str, branch: str, tracked: bool) -> list:
    """The mainline commits on HEAD the remote has not got, newest first,
    one more than the page holds. `--first-parent` keeps a card's own branch
    commits out: a card is its merge commit. Without a tracking ref for the
    branch, everything no ref of that remote has."""
    base = work_record._git_read(root) + [
        "log", "--no-color", "--first-parent",
        "--format=%H%x1f%s%x1f%ct%x1e", "-n", str(MAX_COMMITS + 1), "HEAD"]
    if tracked:
        return base + [f"^refs/remotes/{remote}/{branch}", "--"]
    return base + ["--not", f"--remotes={remote}", "--"]


def argv_unpushed_count(root: str, remote: str, branch: str,
                        tracked: bool) -> list:
    base = work_record._git_read(root) + ["rev-list", "--count", "--first-parent",
                                     "HEAD"]
    if tracked:
        return base + [f"^refs/remotes/{remote}/{branch}", "--"]
    return base + ["--not", f"--remotes={remote}", "--"]


def parse_remotes(text) -> dict:
    """`{name: url}` off `git remote -v`, the push URL preferred."""
    out: dict = {}
    for line in str(text or "").splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        name, url = parts[0], parts[1]
        kind = parts[2] if len(parts) > 2 else ""
        if kind == "(push)" or name not in out:
            out[name] = url
    return out


def resolve_remote(setting: str, remotes: dict, upstream: str,
                   branch: str = "") -> tuple:
    """`(name, refusal)`. The setting — chosen on the Mac, never off the
    wire — names a remote by name or by URL; unset, only the remote the
    branch already tracks: a Deploy press never picks a push target the
    person has not named, so it reaches no further than a review's push."""
    setting = str(setting or "")
    if setting:
        name = setting if setting in remotes else next(
            (n for n, url in remotes.items() if _same_url(setting, url)), "")
        if not name:
            page = separate_page(setting, remotes)
            if page:
                return "", SEPARATE_PAGE_REFUSAL.format(page=page)
            return "", UNKNOWN_REMOTE_REFUSAL.format(remote=redact_url(setting))
    else:
        if not remotes:
            return "", NO_REMOTE_REFUSAL
        head = upstream_remote(upstream, remotes)
        if not head:
            return "", NO_UPSTREAM_REFUSAL.format(branch=branch or "the branch")
        name = head
    if not safe_name(name):
        return "", UNSAFE_NAME_REFUSAL
    return name, ""


def parse_log(raw) -> list:
    """`[{sha, subject, at}]` off `argv_unpushed`'s output; `at` is when the
    commit was made, 0 where the record carries no time."""
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw or "")
    out = []
    for record in text.split("\x1e"):
        record = record.strip("\n")
        if not record:
            continue
        sha, _sep, subject = record.partition("\x1f")
        sha = sha.strip()
        head, sep, stamp = subject.rpartition("\x1f")
        at = 0
        if sep and re.fullmatch(r"[0-9]{1,12}", stamp.strip()):
            subject, at = head, int(stamp)
        if re.fullmatch(r"[0-9a-f]{7,64}", sha):
            out.append({"sha": sha, "subject": subject.strip(), "at": at})
    return out


def batch_shas(commits: list) -> list:
    """The commits that are a group's one merge: only their bodies are read."""
    return [c["sha"] for c in commits
            if str(c.get("subject") or "").startswith("Merge batch/")]


def argv_bodies(root: str, shas) -> list:
    """The bodies of exactly these commits, NUL-separated: a commit message
    holds no NUL, so no body can forge another record."""
    return work_record._git_read(root) + [
        "log", "--no-walk=unsorted", "--no-color", "-z",
        "--format=%H%x00%b", *[str(s) for s in shas], "--"]


def add_batch_cards(commits: list, raw) -> None:
    """Put `cards`, the ids a group commit's body names
    (`merges.batch_cards_in`), on its row, off `argv_bodies`' output."""
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw or "")
    fields = text.split("\x00")
    bodies = {sha.strip(): body
              for sha, body in zip(fields[::2], fields[1::2])}
    for commit in commits:
        cards = merges.batch_cards_in(commit["subject"],
                                      bodies.get(commit["sha"], ""))
        if cards:
            commit["cards"] = cards


def card_short_id(subject) -> str:
    """The card id8 a merge commit's subject names, or `""`: Dark Army's own
    `Merge card/<id8>…: <title>` or git's `Merge branch 'card/<id8>…'`."""
    text = str(subject or "")
    m = _MERGE_CARD_RE.match(text) or _MERGE_BRANCH_RE.match(text)
    return m.group(1) if m else ""


# --- the entry -------------------------------------------------------------------

def commit_short_ids(commit: dict) -> list:
    """The short ids of every card a commit carries: a group's list, else the
    ones a joint landing's subject names, else the one its subject names."""
    listed = [str(c)[:8] for c in commit.get("cards") or ()]
    if listed:
        return listed
    joint = _JOINT_RE.match(str(commit.get("subject") or ""))
    if joint:
        return [part.strip() for part in joint.group(1).split(",")]
    short = card_short_id(commit.get("subject"))
    return [short] if short else []


def _clip(text, limit: int = 200) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def build_entry(*, root: str, project: str, branch: str, remote: str,
                remote_url: str, vis: str, commits: list, total: int,
                changed: int, cards_by_short: dict, refusal: str = "",
                tracked: bool = False, read_failed: bool = False) -> dict:
    """One project's row of the Deploy group. `cards_by_short` maps an id8 to
    the card dict the store returned. Commits naming a card become card rows
    (oldest first is the order they landed; drawn newest first, git's order),
    each card once, at its newest commit; the rest are `other`. `at` is when
    the card landed. `read_failed` says a list came back short because git or
    the board could not be read: an empty one is then no answer."""
    cards = []
    listed = set()
    other = []
    for commit in commits[:MAX_COMMITS]:
        found = [cards_by_short.get(short)
                 for short in commit_short_ids(commit)]
        found = [c for c in found if c is not None]
        if found:
            for card in found:
                card_id = str(card.get("id") or "")
                if card_id in listed:
                    continue
                listed.add(card_id)
                cards.append({"id": card_id,
                              "title": _clip(card.get("title")),
                              "sha": commit["sha"][:12],
                              "at": commit.get("at") or card.get("done_at") or 0})
        else:
            other.append({"sha": commit["sha"][:12],
                          "subject": _clip(commit["subject"])})
    total = max(int(total or 0), len(commits))
    more = max(0, total - min(len(commits), MAX_COMMITS))
    return {
        "root": root, "project": project, "branch": branch,
        "remote": remote, "remote_url": redact_url(remote_url),
        "visibility": vis if vis in VISIBILITIES else "unset",
        "ahead": total, "tracked": bool(tracked),
        "read_failed": bool(read_failed),
        "cards": cards, "other": other,
        "more": more, "changed": max(0, int(changed or 0)),
        "offered": not refusal and (total > 0 or changed > 0),
        "reason": refusal or ("" if (total > 0 or changed > 0)
                              else NOTHING_REFUSAL),
    }


def has_news(entry: dict) -> bool:
    """Whether the project belongs in the group at all: something unpushed
    or uncommitted."""
    if entry.get("news") is False:
        return False
    return int(entry.get("ahead") or 0) > 0 or int(entry.get("changed") or 0) > 0


# --- the run -----------------------------------------------------------------------

_SECURITY_BASE = (
    "before anything is pushed, read every outgoing commit one by one — "
    "{log} — plus everything you are about to commit (a secret added in one "
    "commit and deleted in a later one still reaches the remote), and "
    "refuse it if it adds any secret: API keys, tokens, passwords, private "
    "keys (BEGIN … PRIVATE KEY), .env files, credentials or keychain "
    "exports, session cookies, signing certificates or provisioning "
    "profiles, a URL with a user:password@ in it; Dark Army's own private "
    "files (anything under .dark-army/, review-runs, receipts, keys); or a "
    "large binary nobody meant to add. Remove what can be removed from the "
    "commit you are making; a secret already in a commit on this branch "
    "cannot be removed by a new commit, so it is a failure"
)
_SECURITY_PUBLIC = (
    "; the remote is PUBLIC, so also refuse personal data (names, e-mail "
    "addresses, phone numbers, home folders such as /Users/<name>/), internal "
    "hostnames, private IP addresses, private repository URLs and anything "
    "marked confidential"
)
_SECURITY_UNSET = (
    "; nobody has said whether the remote is public or private, so check it "
    "as if it were PUBLIC: also refuse personal data (names, e-mail "
    "addresses, phone numbers, home folders such as /Users/<name>/), internal "
    "hostnames, private IP addresses and private repository URLs"
)
_SECURITY_TAIL = (
    ". Write STEP security: done — <what you checked> when it is clean, or "
    "STEP security: failed — <what you found, never the secret itself> and "
    "then STEP commit: skipped and STEP push: skipped, and stop: nothing is "
    "pushed after a failed security check"
)


#: The watch after the push: a workflow GitHub never gave a runner (a
#: TestFlight build that "was not acquired by Runner") is infrastructure,
#: not the code, so it is re-run a bounded number of times; a workflow that
#: failed in its own steps is reported, never re-run. How many times is the
#: `deploy_ci_reruns` preference (Settings → Pipeline), 0 to `CI_RERUNS_MAX`.
CI_RERUNS = 2
CI_RERUNS_MAX = 3


def clamp_ci_reruns(value) -> int:
    """A stored or chosen re-run count as an int in 0..`CI_RERUNS_MAX`;
    anything unparseable is the default, `CI_RERUNS`."""
    if isinstance(value, bool):
        return CI_RERUNS
    try:
        return max(0, min(CI_RERUNS_MAX, int(value)))
    except (TypeError, ValueError, OverflowError):
        return CI_RERUNS


def rerun_rule(reruns=CI_RERUNS, step: str = "ci") -> str:
    """The rule on a run no runner picked up, shared by the deploy's `ci`
    step and Dark Army's own TestFlight step (`step` names the line it
    writes). A repository with `rerun-dropped.yml` retries such a run
    itself, so the session never does; any other keeps the Settings count."""
    reruns = clamp_ci_reruns(reruns)
    first = ("A run that failed before any of its own steps ran — no runner "
             "picked it up (\"was not acquired by Runner\"), the runner was "
             "lost, or it was cancelled or timed out while queued — is a "
             "dropped run. When the repository has "
             ".github/workflows/rerun-dropped.yml (Dark Army's does), that "
             "workflow tries a dropped run again by itself for up to a day: "
             "never start, re-run or dispatch a dropped run there, whatever "
             "the re-run count in Settings says. When a run is dropped, or "
             "has sat queued for 15 minutes with no step run, read the status "
             "lines once (python3 tools/ci_rerun_dropped.py --status --commit "
             "<the full 40-character pushed sha>) and follow the other runs "
             "to their end. A line that reads RUNNING is followed to that "
             "run's end; one that reads PASSED or FAILED is a run that has "
             "ended. When a followed RUNNING run ends red, read the status "
             "lines again (only then) and apply these same rules to them. "
             f"Write STEP {step}: waiting only when a line says WAITING "
             f"FOR A GITHUB MACHINE: STEP {step}: waiting — waiting for a "
             "GitHub machine: <workflow>, tried again by itself until <time> "
             "<run URL>, with the time and URL from that line, and without "
             "\"tried again by itself until\" when the line names no time. "
             "A run that failed by itself still makes the step failed, and "
             "so does a GAVE UP line. In every other repository "
             "a dropped run ")
    if reruns:
        first += (f"is tried again, at most {reruns} times per run, and "
                  "followed again: when the workflow file has "
                  "workflow_dispatch, start a fresh run of that same "
                  "workflow on the pushed branch (gh workflow run <its file> "
                  "--ref <branch>), because a workflow may refuse a re-run "
                  "(a TestFlight build number refuses run_attempt above 1); "
                  "otherwise gh run rerun <id> --failed. When the repository "
                  "re-runs such a run by itself some other way, wait for "
                  "that second attempt and count it as one of those tries "
                  "before starting another, so nothing uploads twice. ")
    else:
        first += ("is not re-run (re-runs are off in Settings): report it. "
                  "The repository may still try it once on its own, so check "
                  "its attempt (gh run view <id> --json attempt,status,"
                  "conclusion) before reporting. ")
    return (first + "A run that failed in its own steps (a build, a test, an "
            "upload) is not re-run: name the workflow and the failing step. "
            "Never edit a workflow, never start any other workflow, never "
            "cancel a run.")


def ci_how(reruns=CI_RERUNS, repairs: bool = False) -> str:
    """The deploy's fourth step, `ci`: on a red run it asks, or with
    `repairs` it repairs once by itself."""
    return (
        "only after STEP push is done: when the project has "
        ".github/workflows and gh answers gh auth status, list the runs the "
        "pushed commit started (gh run list --commit <the pushed HEAD sha> "
        "--json databaseId,name,status,conclusion; ask again for up to two "
        "minutes until they appear). Runs of \"Re-run dropped runs\" "
        "(rerun-dropped.yml) are not checks: a skipped or failed one is never "
        "a red check, and it is not watched with --exit-status. Follow each "
        "of the others to its end (gh run watch "
        "<id> --exit-status, in a background shell or repeated short waits, "
        "since a build can take 20 minutes), except a dropped one the next "
        "rule leaves waiting. " + rerun_rule(reruns) + " "
        + (CI_REPAIR + " " + NO_CANCEL if repairs else CI_ASK) + " Write "
        "STEP ci: done — <each workflow and how it ended, with any re-runs "
        "and the repair> when every run passed, STEP ci: waiting — as above "
        "when nothing failed by itself and a dropped run is being tried "
        "again, STEP ci: failed — <the "
        "workflow, the step, the root cause and the run URL> otherwise, and "
        "STEP ci: skipped — <why> with no push, no workflows or no working gh"
    )


#: A repair may make a test less strict: that is always said.
TEST_RULE = (
    "A repair that changes how a test judges (a limit, a tolerance, what is "
    "measured, a skip, a removed check) is added to findings.md as its own "
    "NOTE finding whose line begins \"Changes how a test judges:\" with "
    "what it judged before and what it judges now, and the commit message "
    "says so."
)

#: A push to the branch cancels the run already in progress on it, so a repair
#: waits for runs somebody else started.
NO_CANCEL = (
    "Before pushing a repair, list the branch's runs (gh run list --branch "
    "<branch> --limit 20 --json databaseId,name,status,headSha,event). While "
    "any is queued or in progress, wait for it to end, up to 60 minutes. "
    "Never cancel one. Still running after that, or the list cannot be read: "
    "do not push, and write STEP ci: failed naming the run and the repair "
    "commit left unpushed."
)

#: The answer's two words, the question's buttons and the Lead's choice.
CI_YES = "Repair and push"
CI_NO = "Leave it red"

#: How a repair is made, after a yes or with the switch on.
_CI_FIX = (
    "make the smallest fix to the code or the test (a test that holds only "
    "on this Mac \u2014 it reads the screen with OCR, follows Reduce Motion "
    "or another accessibility setting, needs a key window or a real "
    "display, or times the wall clock \u2014 adapts to the runner or skips "
    "there with its reason, and still proves what it proved on a Mac where "
    "it can run), run the tests that cover it, commit exactly those files by "
    "name, push again the same way (never --force) and follow the runs the "
    "new commit starts. One repair round only; a second failure is reported. "
    "A failure you cannot reproduce or explain from the log is reported, "
    "not guessed at."
)

#: The deploy's one repair round after the push, with the switch on: a run
#: that failed in its own steps is read, its root cause named and fixed once,
#: and pushed again. Added 14 Dec 2026: three releases in a row went red on CI
#: with tests that held on the Mac and not on GitHub's runner, each left for a
#: person to fix.
CI_REPAIR = (
    "When a run failed in its own steps, read why (gh run view <id> "
    "--log-failed) and repair it once: write STEP ci: started \u2014 <the "
    "root cause in one line>, " + _CI_FIX + " " + TEST_RULE
)

#: The default: the same failure is read and put to whoever pressed Deploy.
CI_ASK = (
    "When a run failed in its own steps, follow every run of the pushed "
    "commit to its end, read why the failed one failed (gh run view <id> "
    "--log-failed), and change, commit and push nothing. Write STEP ci: "
    "started \u2014 waiting for an answer: <the failed test and why>, and "
    "never STEP ci: waiting or DONE while the question is open. Then end your "
    "turn on a question that names the failed job and test, the cause, the "
    "files and the change you would make, whether that changes how a test "
    "judges, any other run in progress on the branch, and how many commits "
    "landed since the push would travel with it. End that message with the "
    "two marker lines, a <!-- bob-tldr: ... --> summary and "
    f"<!-- bob-actions: {CI_YES} | {CI_NO} -->. Do not use a pop-up question. "
    "Only the person's own clear yes, or the line from Dark Army that begins "
    "\"From Dark Army, the answer from\", allows the repair. Silence, a "
    "timeout, a note from Dark Army or anything unclear is not a yes: read "
    "it, then ask again. On yes: write a new STEP ci: started \u2014 "
    "repairing: <cause> first, then " + _CI_FIX + " Before that push, run "
    "the security step again over everything outgoing, and add to findings.md "
    "rather than replace the first pass's findings. When that pass finds a "
    "BLOCK or fails, do not push the repair: write STEP ci: failed \u2014 "
    "<the BLOCK>, repair not pushed, and DONE. This overrides the STEP push: "
    "skipped rule: never rewrite the first push's security, commit or push "
    "lines. A second failure is "
    "reported, never repaired and never asked about. On no: write STEP ci: "
    "failed \u2014 <cause>, left red on <who>'s answer and DONE. This one "
    "question wins over any skill that says to ask nothing. " + TEST_RULE
    + " " + NO_CANCEL
)


#: The whole suite before anything leaves the Mac. The covering tests a
#: fix selects never reach the repository-wide guards — a role's context
#: budget, the tooltip allowlist, a document's byte cap — so a change that
#: passed its own tests went red on CI twice on 16 Dec 2026. A deploy now
#: runs every suite its CI runs, on the outgoing tree, before the security
#: step reads it; a red suite is a BLOCK, and a BLOCK means no push.
#: Dark Army's lint, host and panel suites are one command,
#: ``tools/deploy_suites.py``: eight workers in the shared queue, or the guard
#: set alone where exactly the same code already passed (``docs/deploy.md``).
FULL_SUITE = (
    "Then, before the first step, run every test suite the project's CI "
    "runs, whole and on this working tree — read .github/workflows for the "
    "exact commands (in Dark Army: python3 tools/deploy_suites.py, the "
    "linter and the host and panel suites in one command — a REUSED line "
    "counts as run, a WAITED OUT line means run it again, a STUCK line means "
    "run it once more and a second STUCK is a BLOCK, after any "
    "change to a file run it again, and it can outlast a tool call, so run it "
    "in the background or one --suite lint|host|panel at a time — and "
    "python3 tools/suite_lock.py --timeout 1800 --label phone-archive -- "
    "python3 tools/phone_archive_check.py --since <remote>/<branch>, the "
    "phone app's release build, where exit 1 or 2 is a BLOCK like any red "
    "suite and a GAP: line it prints is repeated word for word in the STEP "
    "push line, and host/.venv/bin/python tools/semgrep_gate.py scan, the "
    "security scan, run outside the suite queue, where exit 4 is a BLOCK like "
    "any red suite, and exit 3 does not stop the push but its NOT SCANNED "
    "line is repeated word for word in the STEP push line) — never only the "
    "tests that cover what changed, because repository-wide "
    "guards (a context or byte budget, an allowlist, a name list) fail on "
    "files nobody touched. Every failure is a BLOCK finding: fix it, then "
    "run that suite whole again. A suite still red, or one you could not "
    "run, means STEP push: skipped — <the suite and the failing test>, "
    "and no push."
)


def steps_for(*, remote: str, branch: str, vis: str, tracked: bool = True,
              card_titles=None, ci_reruns=CI_RERUNS,
              repairs: bool = False) -> list:
    """The deploy run's four steps, in order: security, commit, push and
    the watch of the checks the push started (`ci`).
    `remote` and `branch` have passed `safe_name` / `safe_branch`; no card
    title or other board text is put in a step (`card_titles` is accepted
    and ignored, for older callers)."""
    log = (f"git log -p {remote}/{branch}..HEAD" if tracked
           else f"git log -p HEAD --not --remotes={remote}")
    security = _SECURITY_BASE.format(log=log)
    if vis == "public":
        security += _SECURITY_PUBLIC
    elif vis != "private":
        security += _SECURITY_UNSET
    security += _SECURITY_TAIL
    return [
        {"id": "security", "label": "Security check", "how": security},
        {"id": "commit", "label": "Commit",
         "how": "make one commit, in the repository's whole-sentence style, "
                "of exactly the files the security step read: stage them by "
                "name, never git add -A, git add . or git commit -a, and read "
                "git diff --cached before committing — a file that changed "
                "after the check is left out; the message names the cards "
                "whose Merge card/… commits are going out, and every card a "
                "Merge batch/… commit's Card: lines name; with nothing to "
                "commit write STEP commit: skipped — nothing to commit"},
        {"id": "push", "label": f"Push to {remote}",
         "how": f"git push {remote} refs/heads/{branch}:refs/heads/{branch} "
                f"— never --force; when the remote has moved on, write STEP "
                f"push: failed with git's words and stop"},
        {"id": "ci", "label": "Watch the remote's checks",
         "how": ci_how(ci_reruns, repairs)},
    ]


def prompt(run: dict) -> str:
    """The deploy run's first user turn. Leads with `/review remote` (so
    `dispatch.prompt_refusal` reads it as a slash command), then the
    `Dark Army deploy run:` block. No picks pause: the assistant fixes the
    BLOCK and FIX findings itself."""
    from . import review_run
    folder = f"~/.dark-army/review-runs/{run['id']}/"
    steps = list(run.get("steps") or [])
    remote = str(run.get("remote") or "")
    vis = str(run.get("visibility") or "unset")
    asks = not any(CI_REPAIR in str(s.get("how") or "") for s in steps)
    lines = [
        "/review remote",
        "",
        "Dark Army deploy run:",
        f"- Run folder: {folder}",
        f"- Scope: {run.get('scope_line') or ''}",
        f"- Remote: {remote} ({vis})",
        f"- Write `{review_run.FINDINGS_NAME}` in that folder in the "
        "report's own format (VERDICT line first, then the graded findings). "
        "Do not wait for anything and do not ask anything"
        + (" except the one question the `ci` step describes." if asks
           else "."),
        "- Then fix every BLOCK and FIX finding yourself, keeping each fix "
        "as small as the finding. Leave WARN and NOTE findings alone. A "
        "FIX finding you judge wrong is not fixed: say why in one line of "
        "`steps.md` as `STEP fix: skipped — <why>`. Run the tests that cover "
        "what you touched. " + TEST_RULE,
        "- " + FULL_SUITE,
        "- Then perform exactly these authorised steps, in order:",
        review_run.authorised_block(steps),
        "- The security step comes first and the push is authorised only "
        "when it is `done`. Any BLOCK left unfixed, for any reason — your "
        "own judgement included — is a failed deploy: write `STEP push: "
        "skipped — <the BLOCK>` and do not push.",
        "- Any step not listed here is not authorised: do not install, "
        "restart, rebuild, tag, release, force-push or rewrite history.",
        "- After each step append "
        "`STEP <id>: done|failed|skipped|started|waiting — "
        f"<one line>` to `{review_run.STEPS_NAME}` in the run folder. When "
        f"everything is complete, always write `DONE` as the last line of "
        f"`{review_run.STEPS_NAME}`.",
        "- Never signal the pty broker.",
    ]
    return "\n".join(lines)


def note_line(label: str, text: str) -> str:
    """A Lead's note as it is typed: the fixed head comes first, so no words
    in it can read as an answer."""
    return (f"From Dark Army, a note from {label}, not an answer; it allows "
            f"no change, commit or push: {text}")


def answer_line(label: str, choice: str) -> str:
    """The pressing Lead's answer as it is typed."""
    return (f"From Dark Army, the answer from {label}, who pressed this "
            f"Deploy: {choice}")


def run_line(run: Optional[dict]) -> dict:
    """The few facts of a project's newest deploy run the group draws:
    `{id, state, verdict, error, finished_at, steps: [{id, label, status,
    words, url}]}`; `{}` with no run."""
    if not isinstance(run, dict) or not run.get("id"):
        return {}
    ledger = {ln.get("id"): ln for ln in run.get("ledger") or []
              if isinstance(ln, dict)}
    return {
        "id": str(run.get("id") or ""),
        "state": str(run.get("state") or ""),
        "verdict": str(run.get("verdict") or ""),
        "error": str(run.get("error") or ""),
        "started_at": float(run.get("started_at") or 0.0),
        "finished_at": float(run.get("finished_at") or 0.0),
        "findings": len(run.get("findings") or []),
        "steps": [
            {"id": str(s.get("id") or ""), "label": str(s.get("label") or ""),
             "status": str((ledger.get(s.get("id")) or {}).get("status") or ""),
             "words": str((ledger.get(s.get("id")) or {}).get("words") or ""),
             "url": str((ledger.get(s.get("id")) or {}).get("url") or "")}
            for s in run.get("steps") or [] if isinstance(s, dict)],
    }
