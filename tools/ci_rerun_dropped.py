#!/usr/bin/env python3
"""ci_rerun_dropped.py: try once more a run GitHub never gave a machine.

    python3 tools/ci_rerun_dropped.py --run ID [--dry-run]

A hosted job no machine takes is dropped after about 15 minutes with "was not
acquired by Runner", and the run goes red with nothing built. This starts such
a run again, once. A job that ran and failed is never started again.
`.github/workflows/rerun-dropped.yml` runs it when Tests or TestFlight ends.

Prints one line. Exit 0 when it decided (either way), 1 when GitHub could not
be asked. It reads and writes through `gh api` alone. Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from typing import Dict, List, NamedTuple, Optional
from urllib.parse import quote

NOT_ACQUIRED = "was not acquired by Runner"
TESTS = "tests.yml"
TESTFLIGHT = "testflight.yml"
#: TestFlight's verdict job: it fails because nothing shipped, which is what
#: a dropped upload looks like, so it is not a failure of its own.
VERDICT_JOB = "A build reached TestFlight"
UPLOAD_JOB = "Archive and upload to TestFlight"
_FAILED = ("failure", "cancelled", "timed_out", "startup_failure",
           "action_required")


class Decision(NamedTuple):
    rerun: bool
    reason: str
    endpoint: str = ""


class ApiError(Exception):
    pass


def _maybe_dropped(job: dict) -> bool:
    return (job.get("conclusion") in ("cancelled", "failure")
            and not job.get("steps") and job.get("runner_id") == 0)


def decide(run: dict, jobs: List[dict], annotations: Dict[int, List[str]],
           branch_head: str) -> Decision:
    """Whether to run this finished run again. `annotations` maps a job id to
    its annotation messages."""
    workflow = str(run.get("path") or "").split("@")[0].rsplit("/", 1)[-1]
    if workflow not in (TESTS, TESTFLIGHT):
        return Decision(False, "not a Tests or TestFlight run")
    if run.get("status") != "completed" or run.get("conclusion") == "success":
        return Decision(False, "the run is not a finished red run")
    if run.get("run_attempt") != 1:
        return Decision(False, "this is already a later attempt")
    dropped, failed = [], []
    for job in jobs:
        notes = annotations.get(job.get("id")) or []
        if _maybe_dropped(job) and any(NOT_ACQUIRED in n for n in notes):
            dropped.append(str(job.get("name")))
        elif job.get("conclusion") in _FAILED and not (
                workflow == TESTFLIGHT and job.get("name") == VERDICT_JOB):
            failed.append(str(job.get("name")))
    if not dropped:
        return Decision(False, "no job was dropped for want of a machine")
    if failed:
        return Decision(False, f"{', '.join(failed)} failed on its own")
    if workflow == TESTFLIGHT and any(
            str(j.get("name")).startswith(UPLOAD_JOB)
            and j.get("conclusion") == "success" for j in jobs):
        return Decision(False, "a build was already uploaded, and the store "
                               "refuses its number twice")
    if not branch_head or run.get("head_sha") != branch_head:
        return Decision(False, "its commit is no longer the branch's newest")
    # TestFlight runs whole: its dropped job carries `continue-on-error`, and
    # whether a failed-only re-run picks that up is unproven.
    endpoint = "rerun" if workflow == TESTFLIGHT else "rerun-failed-jobs"
    return Decision(True, f"GitHub gave no machine to {', '.join(dropped)}",
                    endpoint)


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


def look(run_id: int, repo: str):
    """(decision, run's API path)."""
    base = f"repos/{repo}"
    path = f"{base}/actions/runs/{run_id}"
    run = api(path)
    listing = api(f"{path}/jobs?filter=latest&per_page=100")
    jobs = listing.get("jobs") or []
    if listing.get("total_count", 0) > len(jobs):
        return Decision(False, "too many jobs to read them all"), path
    notes = {
        job["id"]: [str(a.get("message") or "") for a in
                    api(f"{base}/check-runs/{int(job['id'])}/annotations")]
        for job in jobs if _maybe_dropped(job)
    }
    branch = str(run.get("head_branch") or "")
    head = ""
    if notes and branch:
        # A branch name is somebody's text: quoted whole, `/` included.
        try:
            found = api(f"{base}/branches/{quote(branch, safe='')}")
        except ApiError as err:
            if "HTTP 404" not in str(err):
                raise
            return Decision(False, "it has no branch to compare with (a tag "
                                   "push, or a deleted branch)"), path
        head = found["commit"]["sha"]
    return decide(run, jobs, notes, head), path


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--run", type=int, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    repo = os.environ.get("GITHUB_REPOSITORY") or "{owner}/{repo}"
    try:
        decision, path = look(args.run, repo)
        if decision.rerun and not args.dry_run:
            api(f"{path}/{decision.endpoint}", post=True)
    except (ApiError, KeyError, TypeError, AttributeError) as err:
        print(f"NO RERUN: run {args.run} — GitHub could not be asked ({err})")
        return 1
    word = "RERUN" if decision.rerun else "NO RERUN"
    how = f" ({decision.endpoint})" if decision.rerun else ""
    dry = " [dry run]" if args.dry_run else ""
    print(f"{word}: run {args.run}{how} — {decision.reason}{dry}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
