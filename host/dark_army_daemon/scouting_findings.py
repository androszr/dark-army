"""The Scouting skill's `findings.json`: one shape, one strict checker, one
tolerant parser.

A scouting run (`/scouting <url>`) writes `scout/<YYYY-MM-DD>-scouting-<slug>/`
with a readable `report.md` and this file beside it:

    {"schema": 1,
     "source": {"url": "https://...", "title": "...", "fetched": "2026-12-16"},
     "inspiration": "The source's big idea and what it means for Dark Army.",
     "ideas": [{"id": "i1", "rank": 1, "priority": "high", "kind": "feature",
                "title": "...", "summary": "...",
                "insights": ["..."], "touches": ["host/..."],
                "effort": "S", "evidence": "...",
                "today": "What Dark Army does now, at path:line.",
                "who_benefits": "...", "intended_benefit": "...",
                "success_criterion": "..."}]}

This one file serves two callers, so it imports nothing but the standard
library and parses under Python 3.9:

* the daemon imports it (`dark_army_daemon.scouting_findings`): `parse` is
  forward-compatible — unknown keys are ignored, a newer `schema` is still
  read for the keys it knows, and an idea that fails its own bounds is
  dropped and counted rather than failing the file;
* Dark Army's own checkout runs a byte copy as
  `python3 .claude/skills/scouting/scouting_check.py <findings.json>`:
  `check` is strict and names every problem, one per line.

Edit this file and copy it over the other; never edit the copy.
`host/tests/test_scouting_findings.py` pins them byte-identical.
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys

SCHEMA = 1

#: The read bound for a findings file.
MAX_BYTES = 256 * 1024

MIN_IDEAS = 1
MAX_IDEAS = 20
PRIORITIES = ("high", "medium", "low")
EFFORTS = ("S", "M", "L")
#: What scale an idea works at: `direction` is the source's bigger bet taken
#: seriously (a new way for Dark Army to work), `feature` one capability,
#: `polish` a small touch a person notices (a word, a default, a shortcut).
KINDS = ("direction", "feature", "polish")
#: What a daily brief calls an idea: worth a plan now, or worth keeping.
BARS = ("must", "nice")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}\Z")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")

MAX_URL = 2000
MAX_SOURCE_TITLE = 300
MAX_TITLE = 120
MAX_SUMMARY = 600
MAX_INSIGHTS = 8
MAX_INSIGHT = 300
MAX_TOUCHES = 10
MAX_TOUCH = 160
MAX_EVIDENCE = 800
MAX_OBJECTIVE = 1000
#: The page-level paragraph: what the source is really about, its central
#: bet, and where Dark Army stands against it.
MIN_INSPIRATION = 40
MAX_INSPIRATION = 1500
OBJECTIVE_KEYS = ("who_benefits", "intended_benefit", "success_criterion")

#: The skill's shortlist (strict `check` only; `parse` still reads up to
#: `MAX_IDEAS`). The person plans the top one to three of a page and deletes
#: the tail (Dec 2026: 14 of 47 ideas planned, one page deleted whole), so a
#: run writes a shortlist and puts the rest under *Considered and set aside*.
SHORTLIST_PAGE = 6
SHORTLIST_REPO = 10
#: `high` has to mean something: at most this many per list.
MAX_HIGH = 2
#: Every idea names what Dark Army does today at a checked `path:line`, so a
#: ranked idea never rests on an unchecked premise (20 Dec 2026: a top idea
#: shipped with "not checked in code" as its open question).
MAX_TODAY = 600
TODAY_CITE_RE = re.compile(r"[\w./-]+\.[A-Za-z0-9]+:\d+")
GITHUB_URL_RE = re.compile(r"^https?://(www\.)?github\.com/[^/\s]+/[^/\s]+",
                           re.IGNORECASE)

OK = "ok"


def _text(value, low, high):
    """A string whose stripped length is within bounds, else None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) < low or len(text) > high:
        return None
    return text


def _url_ok(value) -> bool:
    if not isinstance(value, str) or not value or len(value) > MAX_URL:
        return False
    match = re.match(r"^https?://([^/?#\s]+)", value)
    if not match:
        return False
    return bool(match.group(1).strip("@:"))


def _idea_problems(idea, label):
    """Every way one idea breaks its bounds, as words."""
    if not isinstance(idea, dict):
        return ["%s: not an object" % label]
    out = []
    ident = idea.get("id")
    if not isinstance(ident, str) or not ID_RE.match(ident):
        out.append("%s: id must match [a-z0-9][a-z0-9-]{0,31}" % label)
    rank = idea.get("rank")
    if not isinstance(rank, int) or isinstance(rank, bool) or rank < 1:
        out.append("%s: rank must be a whole number from 1" % label)
    if idea.get("priority") not in PRIORITIES:
        out.append("%s: priority must be one of %s"
                   % (label, ", ".join(PRIORITIES)))
    if idea.get("effort") not in EFFORTS:
        out.append("%s: effort must be one of %s"
                   % (label, ", ".join(EFFORTS)))
    for key, high in (("title", MAX_TITLE), ("summary", MAX_SUMMARY),
                      ("evidence", MAX_EVIDENCE)):
        if key not in idea:
            out.append("%s: missing %s" % (label, key))
        elif _text(idea.get(key), 1, high) is None:
            out.append("%s: %s must be 1 to %d characters"
                       % (label, key, high))
    insights = idea.get("insights")
    if "insights" not in idea:
        out.append("%s: missing insights" % label)
    elif (not isinstance(insights, list)
          or not 1 <= len(insights) <= MAX_INSIGHTS
          or any(_text(i, 1, MAX_INSIGHT) is None for i in insights)):
        out.append("%s: insights must be 1 to %d items of 1 to %d characters"
                   % (label, MAX_INSIGHTS, MAX_INSIGHT))
    touches = idea.get("touches", [])
    if (not isinstance(touches, list) or len(touches) > MAX_TOUCHES
            or any(_text(t, 1, MAX_TOUCH) is None for t in touches)):
        out.append("%s: touches must be at most %d items of 1 to %d characters"
                   % (label, MAX_TOUCHES, MAX_TOUCH))
    for key in OBJECTIVE_KEYS:
        value = idea.get(key, "")
        if not isinstance(value, str) or len(value.strip()) > MAX_OBJECTIVE:
            out.append("%s: %s must be at most %d characters"
                       % (label, key, MAX_OBJECTIVE))
    return out


def _source_problems(source):
    if not isinstance(source, dict):
        return ["missing source"]
    out = []
    if not _url_ok(source.get("url")):
        out.append("source: url must be http or https with a host,"
                   " at most %d characters" % MAX_URL)
    if _text(source.get("title"), 1, MAX_SOURCE_TITLE) is None:
        out.append("source: title must be 1 to %d characters"
                   % MAX_SOURCE_TITLE)
    fetched = source.get("fetched")
    if not isinstance(fetched, str) or not DATE_RE.match(fetched):
        out.append("source: fetched must be YYYY-MM-DD")
    return out


def check(obj) -> list:
    """Every problem in a findings object, in words; `[]` means it is good.
    Strict: this is what the skill runs before it hands the file over."""
    if not isinstance(obj, dict):
        return ["the file must hold one JSON object"]
    problems = []
    if obj.get("schema") != SCHEMA:
        problems.append("schema must be %d" % SCHEMA)
    problems.extend(_source_problems(obj.get("source")))
    if _text(obj.get("inspiration"), MIN_INSPIRATION, MAX_INSPIRATION) is None:
        problems.append("inspiration must be %d to %d characters: the"
                        " source's big idea and what it means for Dark Army"
                        % (MIN_INSPIRATION, MAX_INSPIRATION))
    ideas = obj.get("ideas")
    if not isinstance(ideas, list):
        problems.append("missing ideas")
        return problems
    source = obj.get("source")
    repo = isinstance(source, dict) and isinstance(source.get("url"), str) \
        and bool(GITHUB_URL_RE.match(source["url"]))
    shortlist = SHORTLIST_REPO if repo else SHORTLIST_PAGE
    if not MIN_IDEAS <= len(ideas) <= shortlist:
        problems.append("ideas must number %d to %d for %s, not %d: keep the"
                        " shortlist and list the rest under Considered and"
                        " set aside"
                        % (MIN_IDEAS, shortlist,
                           "a repository" if repo else "a page", len(ideas)))
    highs = sum(1 for i in ideas
                if isinstance(i, dict) and i.get("priority") == "high")
    if highs > MAX_HIGH:
        problems.append("at most %d high ideas, not %d: high is the one or"
                        " two a person should plan first" % (MAX_HIGH, highs))
    seen = set()
    ranks = []
    for position, idea in enumerate(ideas, start=1):
        label = "idea %s" % (
            idea.get("id") if isinstance(idea, dict)
            and isinstance(idea.get("id"), str) and idea.get("id")
            else "#%d" % position)
        problems.extend(_idea_problems(idea, label))
        if isinstance(idea, dict) and idea.get("kind") not in KINDS:
            problems.append("%s: kind must be one of %s"
                            % (label, ", ".join(KINDS)))
        if isinstance(idea, dict):
            today = _text(idea.get("today"), 1, MAX_TODAY)
            if today is None or not TODAY_CITE_RE.search(today):
                problems.append(
                    "%s: today must be 1 to %d characters naming what Dark"
                    " Army does now at a path:line you read"
                    % (label, MAX_TODAY))
        if isinstance(idea, dict):
            ident = idea.get("id")
            if isinstance(ident, str):
                if ident in seen:
                    problems.append("%s: duplicate id" % label)
                seen.add(ident)
            rank = idea.get("rank")
            if isinstance(rank, int) and not isinstance(rank, bool):
                ranks.append(rank)
    if ranks and sorted(ranks) != list(range(1, len(ideas) + 1)):
        problems.append("ranks are not 1..%d" % len(ideas))
    if not any(isinstance(i, dict) and i.get("kind") == "direction"
               for i in ideas):
        problems.append("no direction idea: take the source's bigger bet"
                        " seriously at least once, even at low priority")
    return problems


def parse(obj):
    """`(source, ideas, dropped)` from a findings object, tolerantly.

    `source` is `{"url", "title", "fetched", "inspiration"}` or `None`
    (`inspiration` is `""` in a file written before it existed, or out of
    bounds); each idea's `kind` is `""` when absent; `ideas` the valid
    ideas sorted by rank (unknown keys removed); `dropped` how many ideas
    failed their own bounds or repeated an id. No valid source or no valid
    idea reads as `(None, [], dropped)` — nothing. Never raises."""
    if not isinstance(obj, dict):
        return None, [], 0
    source = obj.get("source")
    if _source_problems(source):
        return None, [], 0
    clean_source = {"url": source["url"],
                    "title": source["title"].strip(),
                    "fetched": source["fetched"],
                    "inspiration": _text(obj.get("inspiration"), 1,
                                         MAX_INSPIRATION) or ""}
    raw = obj.get("ideas")
    if not isinstance(raw, list):
        return None, [], 0
    ideas = []
    seen = set()
    dropped = 0
    for idea in raw[:MAX_IDEAS * 2]:
        if _idea_problems(idea, "idea") or idea["id"] in seen:
            dropped += 1
            continue
        seen.add(idea["id"])
        ideas.append({
            "id": idea["id"],
            "rank": idea["rank"],
            "priority": idea["priority"],
            # A kind this build does not know reads as none, never a drop.
            "kind": idea.get("kind") if idea.get("kind") in KINDS else "",
            "title": idea["title"].strip(),
            "summary": idea["summary"].strip(),
            "insights": [i.strip() for i in idea["insights"]],
            "touches": [t.strip() for t in idea.get("touches", [])],
            "effort": idea["effort"],
            "evidence": idea["evidence"].strip(),
            "who_benefits": str(idea.get("who_benefits") or "").strip(),
            "intended_benefit": str(
                idea.get("intended_benefit") or "").strip(),
            "success_criterion": str(
                idea.get("success_criterion") or "").strip(),
            # A daily brief's idea (`docs/scout-agent.md`) names its own
            # source and whether it is a must-steal; "" everywhere else.
            "bar": idea.get("bar") if idea.get("bar") in BARS else "",
            "url": idea.get("url") if _url_ok(idea.get("url")) else "",
            "source_title": _text(idea.get("source_title"), 1,
                                  MAX_SOURCE_TITLE) or "",
        })
        if len(ideas) >= MAX_IDEAS:
            break
    if not ideas:
        return None, [], dropped
    ideas.sort(key=lambda i: (i["rank"], i["id"]))
    return clean_source, ideas, dropped


def load(path):
    """The parsed JSON of a findings file, or `None` on any error. At most
    `MAX_BYTES` are read; a symlink or a non-regular file is refused."""
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_BYTES:
            return None
        with open(path, "rb") as handle:
            data = handle.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            return None
        return json.loads(data.decode("utf-8"))
    except (OSError, ValueError):
        return None


YOUTUBE_HOSTS = ("youtube.com", "www.youtube.com", "m.youtube.com",
                 "music.youtube.com", "youtu.be", "www.youtu.be")
#: The watch notes a YouTube run writes beside its findings (the reference's
#: Phase 1V step 5): how many chosen frames were opened, and a section per
#: chapter.
WATCH_NOTES = os.path.join("research", "watch.md")
WATCH_MIN_SECTIONS = 3
WATCH_MIN_OPENED_SHARE = 0.5
_OPENED_RE = re.compile(r"^Frames opened:\s*(\d+)\s+of\s+(\d+)", re.M | re.I)
_SECTION_RE = re.compile(r"^##\s*\[\d{1,2}:\d{2}(?::\d{2})?\]", re.M)
_UNCHECKED_RE = re.compile(r"\bnot (?:been )?(?:checked|verified)\b|\bunchecked\b|\bunverified\b",
                           re.I)


def _read_small(path):
    """The text of a regular file of at most MAX_BYTES, or None."""
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_BYTES:
            return None
        with open(path, "rb") as handle:
            return handle.read(MAX_BYTES).decode("utf-8", "replace")
    except OSError:
        return None


def _is_youtube(url) -> bool:
    match = re.match(r"^https?://([^/?#\s:]+)", url if isinstance(url, str) else "")
    return bool(match) and match.group(1).lower() in YOUTUBE_HOSTS


def folder_problems(findings_path, obj) -> list:
    """What the folder around a findings file lacks: a YouTube run's watch
    notes, and a report that leaves a premise unchecked under `## Open
    questions`. Only the command line runs this; `parse` never does."""
    problems = []
    folder = os.path.dirname(os.path.abspath(findings_path))
    source = obj.get("source") if isinstance(obj, dict) else None
    url = source.get("url") if isinstance(source, dict) else None
    if _is_youtube(url):
        notes = _read_small(os.path.join(folder, WATCH_NOTES))
        if notes is None:
            problems.append("%s is missing: a YouTube run writes its watch notes "
                            "before any idea" % WATCH_NOTES)
        else:
            opened = _OPENED_RE.search(notes)
            if not opened:
                problems.append("%s has no 'Frames opened: N of M' line" % WATCH_NOTES)
            else:
                n, m = int(opened.group(1)), int(opened.group(2))
                if m and n < WATCH_MIN_OPENED_SHARE * m:
                    problems.append("%s: %d of %d chosen frames opened; open every "
                                    "look_frame, at least half" % (WATCH_NOTES, n, m))
            if len(_SECTION_RE.findall(notes)) < WATCH_MIN_SECTIONS:
                problems.append("%s has fewer than %d '## [mm:ss] chapter' sections"
                                % (WATCH_NOTES, WATCH_MIN_SECTIONS))
    report = _read_small(os.path.join(folder, "report.md"))
    if report:
        match = re.search(r"^## Open questions\s*$(.*?)(?=^## |\Z)", report, re.M | re.S)
        for line in (match.group(1).splitlines() if match else []):
            if _UNCHECKED_RE.search(line):
                problems.append("report.md leaves a premise unchecked under Open questions "
                                "(check it now or drop the idea): %s" % line.strip()[:120])
    return problems


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: scouting_check.py <findings.json>")
        return 2
    obj = load(args[0])
    if obj is None:
        print("cannot read %s as a JSON findings file" % args[0])
        return 1
    problems = check(obj) + folder_problems(args[0], obj)
    if problems:
        for problem in problems:
            print(problem)
        return 1
    print(OK)
    return 0


if __name__ == "__main__":
    sys.exit(main())
