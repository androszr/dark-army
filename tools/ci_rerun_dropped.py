#!/usr/bin/env python3
"""ci_rerun_dropped.py: keep trying a run GitHub never gave a machine.

    python3 tools/ci_rerun_dropped.py --sweep [--dry-run]
    python3 tools/ci_rerun_dropped.py --run ID [--dry-run]
    python3 tools/ci_rerun_dropped.py --status --commit SHA

A hosted job no machine takes is dropped after about 15 minutes with "was not
acquired by Runner", and the run goes red with nothing built. `--sweep` starts
such runs again: the first three tries at once, then about every half hour,
until a day has passed since the run's first start or 48 restarts were sent.
A job that ran and failed is never started again.
`.github/workflows/rerun-dropped.yml` runs the sweep when Tests or TestFlight
ends and every half hour. `--status` says where one commit's two runs stand
and never restarts anything.

`--run` and `--sweep` print one line per run they decide on. Exit 0 when
GitHub answered, 1 when it could not be asked. It reads and writes through
`gh api` alone. Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from typing import Dict, List, NamedTuple, Optional, Tuple
from urllib.parse import quote

NOT_ACQUIRED = "was not acquired by Runner"
TESTS = "tests.yml"
TESTFLIGHT = "testflight.yml"
NAMES = {TESTS: "Tests", TESTFLIGHT: "TestFlight"}
#: TestFlight's verdict job: it fails because nothing shipped, which is what
#: a dropped upload looks like, so it is not a failure of its own.
VERDICT_JOB = "A build reached TestFlight"
UPLOAD_JOB = "Archive and upload to TestFlight"
#: The hard end. A run is restarted for a day from its first start and at most
#: 48 times (GitHub refuses a 51st re-run, and two are left for a person).
MAX_AGE_SECONDS = 86400
MAX_RESTARTS = 48
#: Attempts 1 to 3 restart at once; later ones this long after they started.
QUICK_TRIES = 3
#: How many of a workflow's runs are read to find this repository's newest: a
#: fork's run on a branch of the same name is listed among them.
_NEWEST_READ = 20
SPACING_SECONDS = 1680
#: How far ahead of this clock a run's first start may be and still be read.
_CLOCK_SKEW_SECONDS = 300
_PAGES = 5
_FAILED = ("failure", "cancelled", "timed_out", "startup_failure",
           "action_required")
_NOT_RED = ("success", "skipped", "neutral")
_QUEUED = ("queued", "waiting", "pending", "requested")


class Decision(NamedTuple):
    rerun: bool
    reason: str
    endpoint: str = ""
    #: `restart`, `wait` (restart later) or `stop`.
    state: str = "stop"


class ApiError(Exception):
    pass


#: What a GitHub answer that cannot be read raises.
_ERRORS = (ApiError, KeyError, TypeError, AttributeError, ValueError,
           IndexError)


def clock() -> float:
    return time.time()


def _stamp(value) -> Optional[float]:
    """GitHub's `2026-12-24T10:00:00Z` as epoch seconds, else None."""
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when.timestamp() if when.tzinfo else None


def _when(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).strftime(
        "%Y-%m-%d %H:%M UTC")


def _workflow(run: dict) -> str:
    return str(run.get("path") or "").split("@")[0].rsplit("/", 1)[-1]


def hard_end(run: dict, now: float) -> str:
    """Why this run is never restarted again, or "". A figure that cannot be
    read ends it too."""
    attempt = run.get("run_attempt")
    if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 1:
        return "its attempt number cannot be read"
    if attempt - 1 >= MAX_RESTARTS:
        return f"it was already restarted {MAX_RESTARTS} times"
    created = _stamp(run.get("created_at"))
    if created is None:
        return "the time of its first start cannot be read"
    if now - created >= MAX_AGE_SECONDS:
        return "a day has passed since its first start"
    if created - now > _CLOCK_SKEW_SECONDS:
        return "its first start is ahead of the clock"
    return ""


def which_run(run: dict, branch_head: str, newest_id, compare: str) -> str:
    """Why a newer run has this one's place, or "".

    Tests cancels an older run on the same branch, so only the newest commit's
    run counts. TestFlight has its own path filter: a newer push that touches
    the phone has its own run, and one that does not has none, so the newest
    TestFlight run is retried while its commit is still on the branch.
    """
    if _workflow(run) == TESTFLIGHT:
        if newest_id != run.get("id") or run.get("id") is None:
            return "a newer TestFlight run exists on its branch"
        if compare not in ("ahead", "identical"):
            return "its commit is no longer on the branch"
    elif not branch_head or run.get("head_sha") != branch_head:
        return "its commit is no longer the branch's newest"
    return ""


def _maybe_dropped(job: dict) -> bool:
    return (job.get("conclusion") in ("cancelled", "failure")
            and not job.get("steps") and job.get("runner_id") == 0)


def sort_jobs(workflow: str, jobs: List[dict],
              annotations: Dict[int, List[str]]
              ) -> Tuple[List[dict], List[str]]:
    """(the jobs no machine took, the names of the jobs that failed)."""
    dropped, failed = [], []
    for job in jobs:
        notes = annotations.get(job.get("id")) or []
        if _maybe_dropped(job) and any(NOT_ACQUIRED in n for n in notes):
            dropped.append(job)
        elif job.get("conclusion") in _FAILED and not (
                workflow == TESTFLIGHT and job.get("name") == VERDICT_JOB):
            failed.append(str(job.get("name")))
    return dropped, failed


def _endpoint(workflow: str, dropped: List[dict]) -> str:
    """What to POST below the run's `actions/` path, or "" for nothing."""
    if workflow == TESTS:
        return "rerun-failed-jobs"
    uploads, others = [], []
    for job in dropped:
        name = str(job.get("name"))
        if name.startswith(UPLOAD_JOB):
            uploads.append(job)
        elif name != VERDICT_JOB:
            others.append(job)
    # The gate or the phone job was dropped: nothing after them ran.
    if others:
        return "rerun"
    if not uploads:
        return ""
    # One job and its dependents, which keeps the phone pass. Not
    # `rerun-failed-jobs`: `upload` carries `continue-on-error`.
    first = next((j for j in uploads if j.get("name") == UPLOAD_JOB),
                 uploads[0])
    return f"jobs/{int(first['id'])}/rerun"


def decide(run: dict, jobs: List[dict], annotations: Dict[int, List[str]],
           branch_head: str, now: float, *, newest_id=None,
           compare: str = "") -> Decision:
    """Whether to start this finished run again. `annotations` maps a job id to
    its annotation messages."""
    workflow = _workflow(run)
    if workflow not in NAMES:
        return Decision(False, "not a Tests or TestFlight run")
    if run.get("status") != "completed" or run.get("conclusion") == "success":
        return Decision(False, "the run is not a finished red run")
    ended = hard_end(run, now)
    if ended:
        return Decision(False, ended)
    dropped, failed = sort_jobs(workflow, jobs, annotations)
    if not dropped:
        return Decision(False, "no job was dropped for want of a machine")
    if failed:
        return Decision(False, f"{', '.join(failed)} failed on its own")
    if workflow == TESTFLIGHT and any(
            str(j.get("name")).startswith(UPLOAD_JOB)
            and j.get("conclusion") == "success" for j in jobs):
        return Decision(False, "a build was already uploaded, and the store "
                               "refuses its number twice")
    stale = which_run(run, branch_head, newest_id, compare)
    if stale:
        return Decision(False, stale)
    endpoint = _endpoint(workflow, dropped)
    if not endpoint:
        return Decision(False, "only the verdict job was dropped, and a build "
                               "may have gone up")
    names = ", ".join(str(j.get("name")) for j in dropped)
    reason = f"GitHub gave no machine to {names}"
    if run["run_attempt"] > QUICK_TRIES:
        started = _stamp(run.get("run_started_at"))
        if started is None:
            return Decision(False, "the time of its last try cannot be read")
        if now - started < SPACING_SECONDS:
            return Decision(
                False, f"{reason}; the next try is after "
                       f"{_when(started + SPACING_SECONDS)}", endpoint, "wait")
    return Decision(True, reason, endpoint, "restart")


def api(path: str, *, post: bool = False):
    argv = ["gh", "api", path]
    if post:
        argv[2:2] = ["-X", "POST"]
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=60)
        if done.returncode != 0:
            raise ApiError((done.stderr.strip() or "gh api failed")
                           .splitlines()[0][:200])
        return json.loads(done.stdout) if done.stdout.strip() else {}
    except (OSError, ValueError, subprocess.SubprocessError) as err:
        raise ApiError(type(err).__name__) from err


def _own(run: dict) -> bool:
    """Whether the run's code came from this repository, not a fork. A head
    repository that cannot be read (a deleted fork) is not this one."""
    head = (run.get("head_repository") or {}).get("full_name")
    return bool(head) and head == (run.get("repository") or {}).get("full_name")


def _current(repo: str, run: dict):
    """(branch_head, newest_id, compare, why it could not be compared)."""
    base = f"repos/{repo}"
    branch = str(run.get("head_branch") or "")
    none = "it has no branch to compare with (a tag push, or a deleted branch)"
    if not branch:
        return "", None, "", none
    # A branch name is somebody's text: quoted whole, `/` included.
    name = quote(branch, safe="")
    try:
        if _workflow(run) != TESTFLIGHT:
            return api(f"{base}/branches/{name}")["commit"]["sha"], None, "", ""
        found = api(f"{base}/actions/workflows/{TESTFLIGHT}/runs?"
                    f"branch={name}&per_page={_NEWEST_READ}")["workflow_runs"]
        newest = next((r["id"] for r in found if _own(r)), None)
        sha = quote(str(run.get("head_sha") or ""), safe="")
        compare = api(f"{base}/compare/{sha}...{name}?per_page=1")["status"]
    except ApiError as err:
        if "HTTP 404" not in str(err):
            raise
        return "", None, "", none
    return "", newest, compare, ""


def _jobs_and_notes(repo: str, run_id) -> Tuple[List[dict],
                                                Dict[int, List[str]]]:
    base = f"repos/{repo}"
    listing = api(f"{base}/actions/runs/{int(run_id)}/jobs?"
                  "filter=latest&per_page=100")
    jobs = listing.get("jobs") or []
    if listing.get("total_count", 0) > len(jobs):
        raise ApiError("too many jobs to read them all")
    notes = {
        job["id"]: [str(a.get("message") or "") for a in
                    api(f"{base}/check-runs/{int(job['id'])}/annotations")]
        for job in jobs if _maybe_dropped(job)
    }
    return jobs, notes


def look(repo: str, run: dict, now: float) -> Decision:
    """The decision for one run, asking no more than it needs: the hard end
    and the newest-run rule come before its jobs are read."""
    if (_workflow(run) not in NAMES or run.get("status") != "completed"
            or run.get("conclusion") == "success"):
        return decide(run, [], {}, "", now)
    ended = hard_end(run, now)
    if ended:
        return Decision(False, ended)
    head, newest, compare, unknown = _current(repo, run)
    stale = unknown or which_run(run, head, newest, compare)
    if stale:
        return Decision(False, stale)
    jobs, notes = _jobs_and_notes(repo, run["id"])
    return decide(run, jobs, notes, head, now, newest_id=newest,
                  compare=compare)


def _settle(repo: str, run: dict, dry_run: bool) -> bool:
    """Decide on one run, send at most one restart and say it in one line.
    False when GitHub could not be asked; nothing is repeated."""
    ident = run.get("id")
    try:
        decision = look(repo, run, clock())
        if decision.rerun and not dry_run:
            base = f"repos/{repo}/actions"
            where = (base if decision.endpoint.startswith("jobs/")
                     else f"{base}/runs/{int(ident)}")
            api(f"{where}/{decision.endpoint}", post=True)
    except _ERRORS as err:
        print(f"NO RERUN: run {ident} — GitHub could not be asked ({err})")
        return False
    word = "RERUN" if decision.rerun else "NO RERUN"
    how = f" ({decision.endpoint})" if decision.rerun else ""
    dry = " [dry run]" if dry_run else ""
    print(f"{word}: run {ident}{how} — {decision.reason}{dry}")
    return True


def recent_runs(repo: str, workflow: str, now: float) -> List[dict]:
    """The workflow's runs first started within the last day."""
    since = datetime.fromtimestamp(now - MAX_AGE_SECONDS, timezone.utc)
    created = quote(">=" + since.strftime("%Y-%m-%dT%H:%M:%SZ"), safe="")
    runs: List[dict] = []
    for page in range(1, _PAGES + 1):
        listing = api(f"repos/{repo}/actions/workflows/{workflow}/runs?"
                      f"created={created}&per_page=100&page={page}")
        found = listing["workflow_runs"]
        runs += found
        if not found or len(runs) >= listing.get("total_count", 0):
            break
    return runs


def sweep(repo: str, dry_run: bool) -> int:
    answered, seen = True, 0
    for workflow in NAMES:
        try:
            runs = recent_runs(repo, workflow, clock())
            red = [r for r in runs if r.get("status") == "completed"
                   and r.get("conclusion") not in _NOT_RED and _own(r)]
        except _ERRORS as err:
            print(f"NO RERUN: {workflow} — GitHub could not be asked ({err})")
            answered = False
            continue
        for run in red:
            seen += 1
            answered = _settle(repo, run, dry_run) and answered
    if not seen and answered:
        print("NO RERUN: no finished red run in the last day")
    return 0 if answered else 1


def _waiting_words(run: dict, what: str, promised: bool = True) -> str:
    """The words of a waiting line. Without `promised` nothing is said about
    another try: the sweep would not make one."""
    if not promised:
        return f"try {run.get('run_attempt')} {what}"
    created = _stamp(run.get("created_at"))
    until = _when(created + MAX_AGE_SECONDS) if created is not None else "?"
    return (f"try {run.get('run_attempt')} {what}, tried again by itself "
            f"until {until}")


def status_of(repo: str, run: dict, now: float) -> Tuple[str, str]:
    """(status word, plain words) for one run of a commit."""
    workflow = _workflow(run)
    conclusion = run.get("conclusion")
    if run.get("status") != "completed":
        jobs, _ = _jobs_and_notes(repo, run["id"])
        open_jobs = [j for j in jobs if j.get("status") != "completed"]
        # A job no machine took yet is not a failure of its own.
        failed = any(j.get("conclusion") in _FAILED and not _maybe_dropped(j)
                     for j in jobs)
        if (open_jobs and not failed
                and all(j.get("status") in _QUEUED for j in open_jobs)):
            # A retry is promised only where the sweep would make one.
            promised = not hard_end(run, now)
            if promised:
                head, newest, compare, unknown = _current(repo, run)
                promised = not (unknown or
                                which_run(run, head, newest, compare))
            return "WAITING FOR A GITHUB MACHINE", _waiting_words(
                run, "is in the queue", promised)
        return "RUNNING", "it has not finished"
    if conclusion == "success":
        return "PASSED", "every check passed"
    if conclusion in _NOT_RED:
        return "NOT RUN", "its jobs were skipped"
    jobs, notes = _jobs_and_notes(repo, run["id"])
    dropped, failed = sort_jobs(workflow, jobs, notes)
    if failed:
        return "FAILED", f"{', '.join(failed)} failed on its own"
    if not dropped:
        return "FAILED", f"the run ended as {conclusion}"
    head, newest, compare, unknown = _current(repo, run)
    decision = decide(run, jobs, notes, head, now, newest_id=newest,
                      compare=compare)
    if decision.state in ("restart", "wait"):
        return "WAITING FOR A GITHUB MACHINE", _waiting_words(run, "was dropped")
    return "GAVE UP", unknown or decision.reason


def status(repo: str, sha: str) -> int:
    answered = True
    for workflow, name in NAMES.items():
        try:
            found = api(f"repos/{repo}/actions/workflows/{workflow}/runs?"
                        f"head_sha={sha}&per_page={_NEWEST_READ}"
                        )["workflow_runs"]
            found = [r for r in found if _own(r)]
            if not found:
                print(f"{name}: NOT RUN — no run on this commit")
                continue
            word, words = status_of(repo, found[0], clock())
            url = str(found[0].get("html_url") or "")
        except _ERRORS as err:
            print(f"{name}: UNKNOWN — GitHub could not be asked ({err})")
            answered = False
            continue
        print(f"{name}: {word} — {words} {url}".rstrip())
    return 0 if answered else 1


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--run", type=int)
    what.add_argument("--sweep", action="store_true")
    what.add_argument("--status", action="store_true")
    parser.add_argument("--commit", default="")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    repo = os.environ.get("GITHUB_REPOSITORY") or "{owner}/{repo}"
    if args.status:
        # A short SHA finds no run at all, which would read as NOT RUN.
        if not re.fullmatch(r"[0-9a-f]{40}", args.commit):
            parser.error("--status needs --commit with the full 40-character "
                         "SHA")
        return status(repo, args.commit)
    if args.sweep:
        return sweep(repo, args.dry_run)
    try:
        run = api(f"repos/{repo}/actions/runs/{args.run}")
        run = dict(run, id=run.get("id", args.run))
    except _ERRORS as err:
        print(f"NO RERUN: run {args.run} — GitHub could not be asked ({err})")
        return 1
    return 0 if _settle(repo, run, args.dry_run) else 1


if __name__ == "__main__":
    sys.exit(main())
