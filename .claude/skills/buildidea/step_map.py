#!/usr/bin/env python3
"""The /buildidea step map's helper: validate the map, check it against the
prose, walk a run's recorded path through it, and say what comes next.

Stdlib only and parseable as Python 3.9 (it runs under the system python3).
Advisory: the prose in `.claude/skills/buildidea/references/` wins, and nothing
calls this script to gate a run. It reads files and prints; it changes nothing.

    step_map.py validate [--map F]
    step_map.py drift [--root R]
    step_map.py check --path F [--mode plan|implement|auto] [--map F]
    step_map.py next --mode M [--path F] [--map F]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_ROOT = HERE.parents[2]
MAP_REL = ".claude/skills/buildidea/step-map.json"
SKILL_REL = ".claude/skills/buildidea/SKILL.md"
ADAPTER_REL = ".agents/skills/buildidea/SKILL.md"
REFS = ".claude/skills/buildidea/references/"
RECORDED = ("preflight", "verify", "audit", "security", "repair")
#: Recorded once, read and passed over now: an old run's path still walks.
RETIRED = ("integration",)
CAP_RE = re.compile(
    r"\*\*(Max \d+[^*]*|[^*]*rounds, then [^*]*|six implementer dispatches)\*\*")
UNSTATED = ("the instructions name no next step here; ask the person")


# ---------------------------------------------------------------- map ----

def load_map(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def expand(m, name, _seen=None):
    """A mode's steps with `extends` and `drop` applied: {start, flow, steps}."""
    _seen = _seen or ()
    mode = m["modes"][name]
    steps = {}
    base = mode.get("extends")
    if base:
        if base in _seen or base not in m["modes"]:
            raise KeyError("extends %r" % base)
        steps.update(expand(m, base, _seen + (name,))["steps"])
    for sid in mode.get("drop", []):
        steps.pop(sid, None)
    for st in mode["steps"]:
        steps[st["id"]] = st
    return {"start": mode["start"], "flow": mode.get("flow"), "steps": steps}


def edges(step):
    out = [o["next"] for o in step.get("outcomes", {}).values()]
    out += step.get("group", {}).get("members", [])
    out += [c["then"] for c in step.get("caps", [])]  # where a spent cap leads
    return [n for n in out if n != "end"]


def validate(m):
    problems = []
    kinds = m.get("kinds", [])
    verdicts = m.get("verdicts", [])
    seen_recorded = set()
    for name in m.get("modes", {}):
        try:
            mode = expand(m, name)
        except (KeyError, TypeError) as exc:
            problems.append("PROBLEM: %s: cannot expand (%s)" % (name, exc))
            continue
        steps = mode["steps"]
        if mode["start"] not in steps:
            problems.append("PROBLEM: %s: start %r is not a step" % (name, mode["start"]))
            continue
        for sid, st in steps.items():
            where = "%s.%s" % (name, sid)
            if st.get("kind") not in kinds:
                problems.append("PROBLEM: %s: unknown kind %r" % (where, st.get("kind")))
            for key, oc in st.get("outcomes", {}).items():
                nxt = oc.get("next")
                if nxt != "end" and nxt not in steps:
                    problems.append("PROBLEM: %s: outcome %r has unknown next %r"
                                    % (where, key, nxt))
                if st.get("recorded") and sid != "repair" and key not in verdicts:
                    problems.append("PROBLEM: %s: recorded outcome %r is not a verdict"
                                    % (where, key))
            for cap in st.get("caps", []):
                then = cap.get("then")
                if then != "unstated" and then not in steps:
                    problems.append("PROBLEM: %s: cap %r then %r is not a step"
                                    % (where, cap.get("counter"), then))
            for member in st.get("group", {}).get("members", []):
                if member not in steps:
                    problems.append("PROBLEM: %s: group member %r is not a step"
                                    % (where, member))
            if st.get("recorded"):
                seen_recorded.add(sid)
                if sid not in RECORDED:
                    problems.append("PROBLEM: %s: %r is a sixth recorded id" % (where, sid))
        reach, todo = {mode["start"]}, [mode["start"]]
        while todo:
            for nxt in edges(steps.get(todo.pop(), {})):
                if nxt in steps and nxt not in reach:
                    reach.add(nxt)
                    todo.append(nxt)
        for sid in steps:
            if sid not in reach:
                problems.append("PROBLEM: %s.%s: unreachable from %r" % (name, sid, mode["start"]))
    missing = [s for s in RECORDED if s not in seen_recorded]
    if missing and m.get("modes"):
        problems.append("PROBLEM: recorded ids missing from the map: %s" % ", ".join(missing))
    return problems


# --------------------------------------------------------------- text ----

def strip_fences(text):
    out, fenced = [], False
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            out.append("\n" if line.endswith("\n") else "")
        elif fenced:
            out.append("\n" if line.endswith("\n") else "")
        else:
            out.append(line)
    return "".join(out)


def collapse(text):
    """Whitespace runs become one space; returns (text, index map to the original)."""
    chars, idx, prev_space = [], [], True
    for i, ch in enumerate(text):
        if ch.isspace():
            if not prev_space:
                chars.append(" ")
                idx.append(i)
            prev_space = True
        else:
            chars.append(ch)
            idx.append(i)
            prev_space = False
    return "".join(chars), idx


def norm(text):
    return " ".join(text.split())


class Source:
    def __init__(self, root, rel):
        self.rel = rel
        path = Path(root) / rel
        self.exists = path.is_file()
        raw = path.read_text(encoding="utf-8") if self.exists else ""
        self.text = strip_fences(raw)
        self.collapsed, self.index = collapse(self.text)

    def line_of(self, pos):
        if not self.index:
            return 1
        orig = self.index[min(pos, len(self.index) - 1)]
        return self.text.count("\n", 0, orig) + 1

    def has(self, phrase):
        return norm(phrase) in self.collapsed

    def find_line(self, phrase):
        at = self.collapsed.find(norm(phrase))
        return self.line_of(at) if at >= 0 else 0


def _effective(step, oc=None):
    return (oc or {}).get("source") or step["source"]


def drift(root):
    root = Path(root)
    m = load_map(root / MAP_REL)
    srcs = {}

    def src(rel):
        if rel not in srcs:
            srcs[rel] = Source(root, rel)
        return srcs[rel]

    problems = []
    anchors = {}  # (source, title) present in the map
    cites = []    # (source, cite, label)
    for mname, mode in m["modes"].items():
        for st in mode["steps"]:
            label = "%s.%s" % (mname, st["id"])
            pairs = [(st["source"], st["anchor"])]
            pairs += [(a["source"], a["anchor"]) for a in st.get("also", [])]
            for rel, anchor in pairs:
                anchors[(rel, norm(anchor))] = label
                if not src(rel).has(anchor):
                    problems.append("DRIFT: step-map.json: %s anchor %s, not found in %s"
                                    % (label, anchor, rel))
            for key, oc in st.get("outcomes", {}).items():
                rel = _effective(st, oc)
                cites.append((rel, oc["cite"], "%s.%s" % (label, key)))
            for cap in st.get("caps", []):
                cites.append((st["source"], cap["cite"], "%s.%s" % (label, cap["counter"])))
    for rel, cite, label in cites:
        if not src(rel).has(cite):
            problems.append("DRIFT: step-map.json: %s cites %s, not found in %s"
                            % (label, cite, rel))

    # flow lines: the adapters and implement.md's opening sentence
    flow_re = re.compile(r"Flow, ([\w-]+) mode: \*\*(.+?)\*\*")
    for rel in (SKILL_REL, ADAPTER_REL):
        s = src(rel)
        found = {}
        for mt in flow_re.finditer(s.collapsed):
            found[mt.group(1)] = (mt.group(2).split(" → "), s.line_of(mt.start()))
        for mname in ("plan", "implement"):
            want = m["modes"][mname].get("flow")
            if mname in found:
                if found[mname][0] != want:
                    problems.append("DRIFT: %s:%d: flow for %s mode is %s, the map has %s"
                                    % (rel, found[mname][1], mname,
                                       " → ".join(found[mname][0]), " → ".join(want or [])))
            elif rel == SKILL_REL:
                problems.append("DRIFT: %s:1: no 'Flow, %s mode:' line" % (rel, mname))
        if "conditional domain review" in s.collapsed:
            problems.append("DRIFT: %s:%d: 'conditional domain review' is not a stage of the "
                            "implement flow" % (rel, s.find_line("conditional domain review")))
    impl = src(REFS + "implement.md")
    mt = re.search(r"through the handoff: (.+?)\.(?: |$)", impl.collapsed)
    want = m["modes"]["implement"].get("flow")
    if not mt:
        problems.append("DRIFT: %simplement.md:1: opening flow sentence not found" % REFS)
    elif mt.group(1).split(" → ") != want:
        problems.append("DRIFT: %simplement.md:%d: opening flow is %s, the map has %s"
                        % (REFS, impl.line_of(mt.start()), mt.group(1), " → ".join(want or [])))

    # reverse: Phase headings
    heading_files = [REFS + n for n in (
        "plan.md", "implement.md", "implement-batch.md", "implement-check-file.md",
        "implement-questions.md", "implement-release.md", "common.md")]
    for rel in heading_files:
        s = src(rel)
        for n, line in enumerate(s.text.splitlines(), 1):
            if re.match(r"^#{2,3} Phases? ", line):
                title = norm(line.lstrip("#"))
                if (rel, title) not in anchors:
                    problems.append('DRIFT: %s:%d: heading "%s" is not in the map'
                                    % (rel, n, title))

    # reverse: arrow bullets, cap phrases, failure-table rows
    for rel in (REFS + "plan.md", REFS + "implement.md"):
        s = src(rel)
        for n, line in enumerate(s.text.splitlines(), 1):
            if re.match(r"\s*[-*] ", line) and " → " in line:
                line_c = norm(line)
                hits = [lb for r, c, lb in cites
                        if r == rel and " → " in norm(c) and norm(c) in line_c]
                if len(hits) != 1:
                    problems.append('DRIFT: %s:%d: "%s" %s'
                                    % (rel, n, line_c[:70],
                                       "is not in the map" if not hits
                                       else "is cited %d times (%s)" % (len(hits), ", ".join(hits))))
        for mt in CAP_RE.finditer(s.collapsed):
            hits = [lb for r, c, lb in cites if r == rel and norm(c) == mt.group(0)]
            if len(hits) != 1:
                problems.append('DRIFT: %s:%d: "%s" %s'
                                % (rel, s.line_of(mt.start()), mt.group(0),
                                   "is not in the map" if not hits
                                   else "is cited %d times (%s)" % (len(hits), ", ".join(hits))))
    common = src(REFS + "common.md")
    lines = common.text.splitlines()
    start = next((i for i, ln in enumerate(lines) if ln.startswith("## When a step fails")), None)
    if start is not None:
        rows = [(i + 1, ln) for i, ln in enumerate(lines[start:], start) if ln.startswith("|")]
        for n, ln in rows[2:]:
            cell = norm(ln.split("|")[1])
            hits = [lb for r, c, lb in cites if r == REFS + "common.md" and norm(c) == cell]
            if len(hits) != 1:
                problems.append('DRIFT: %scommon.md:%d: row "%s" %s'
                                % (REFS, n, cell,
                                   "is not in the map" if not hits
                                   else "is cited %d times (%s)" % (len(hits), ", ".join(hits))))
    return problems


# ------------------------------------------------------------- walking ----

class Unreadable(Exception):
    pass


def read_path(path):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise Unreadable("%s: %s" % (path, exc.strerror or exc))
    try:
        data = json.loads(text)
    except ValueError:
        data = []
        for ln, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                data.append(json.loads(line))
            except ValueError:
                raise Unreadable("%s: line %d is not JSON" % (path, ln))
    if isinstance(data, dict):
        data = data.get("steps")
    if not isinstance(data, list) or not all(
            isinstance(e, dict) and isinstance(e.get("step"), str) for e in data):
        raise Unreadable("%s: expected a list of {step, verdict} entries" % path)
    return data


class Illegal(Exception):
    pass


class Walker:
    def __init__(self, m, mode_name):
        self.m = m
        self.mode_name = mode_name
        mode = expand(m, mode_name)
        self.steps = mode["steps"]
        self.start = mode["start"]
        self.prev = None          # (step id, verdict)
        self.round_seen = set()
        self.pending = []         # the steps whose blocks await the one repair
        self.repairs = 0
        self.counts = {}
        self.consecutive = {}
        self.inferred = []
        self.count = 0

    # the recorded steps reachable from `ids` through unrecorded steps only
    def frontier(self, ids):
        out, seen, todo = set(), set(), list(ids)
        while todo:
            sid = todo.pop()
            if sid == "end" or sid in seen or sid not in self.steps:
                continue
            seen.add(sid)
            st = self.steps[sid]
            if st.get("recorded"):
                out.add(sid)
                continue
            todo.extend(edges(st))
        return out

    def reaches(self, src_id, target):
        seen, todo = set(), [src_id]
        while todo:
            sid = todo.pop()
            if sid == target:
                return True
            if sid in seen or sid not in self.steps:
                continue
            seen.add(sid)
            todo.extend(edges(self.steps[sid]))
        return False

    def members(self):
        return {x for st in self.steps.values() for x in st.get("group", {}).get("members", [])}

    def candidates(self):
        if self.prev is None:
            return self.frontier([self.start])
        sid, verdict = self.prev
        st = self.steps[sid]
        oc = st["outcomes"].get(verdict)
        cand = self.frontier([oc["next"]]) if oc else set()
        members = self.members()
        cand = {c for c in cand if not (c in members and c in self.round_seen)}
        if self.pending and sid in members:
            cand.add("repair")
        if verdict == "block" and self.joins_panel(sid):
            # Every checker looks before the one repair: the panel opened
            # beside this one, so its members may still report.
            cand |= {c for c in self.frontier([st["outcomes"]["pass"]["next"]])
                     if c in members}
        return cand

    def joins_panel(self, sid):
        """Whether a pass of this step leads straight to a group's members."""
        oc = self.steps[sid].get("outcomes", {}).get("pass")
        return (sid not in self.members() and sid != "repair" and oc is not None
                and bool(self.frontier([oc["next"]]) & self.members()))

    def cap_for(self, step_id):
        for cap in self.steps.get(step_id, {}).get("caps", []):
            if not cap.get("looks"):
                return cap
        return None

    def shared_caps(self, causes):
        """The repair step's caps counted across the checks named in `causes`."""
        return [c for c in self.steps.get("repair", {}).get("caps", [])
                if set(causes) & set(c.get("causes", ()))]

    def spent(self, cap):
        return self.counts.get(cap["counter"], 0) >= cap["max"]

    def loops_back(self, then, target):
        if then not in self.steps or self.steps[then].get("kind") != "person":
            return None
        for key, oc in self.steps[then]["outcomes"].items():
            if oc["next"] != "end" and self.reaches(oc["next"], target):
                return key
        return None

    def feed(self, entry):
        self.count += 1
        sid = entry["step"]
        if sid in RETIRED and sid not in self.steps:
            return
        st = self.steps.get(sid)
        if st is None:
            raise Illegal("unknown step %r in %s mode" % (sid, self.mode_name))
        if not st.get("recorded"):
            raise Illegal("step %r is not a recorded step" % sid)
        verdict = entry.get("verdict")
        if sid == "repair" and verdict is None:
            verdict = "pass"
        if verdict not in self.m.get("verdicts", []):
            raise Illegal("unknown verdict %r for %s" % (verdict, sid))
        if verdict not in st["outcomes"]:
            if verdict == "skipped":
                raise Illegal("%s cannot be skipped: the map gives it no skipped outcome" % sid)
            raise Illegal("%s has no %s outcome" % (sid, verdict))
        if sid == "repair":
            self._feed_repair(entry)
        cand = self.candidates()
        if sid not in cand:
            if self.prev is None:
                raise Illegal("%s cannot be the first recorded step in %s mode"
                              % (sid, self.mode_name))
            raise Illegal("%s cannot follow %s (%s)" % (sid, self.prev[0], self.prev[1]))
        for cap in st.get("caps", []):
            if cap.get("looks"):
                if self.spent(cap):
                    raise Illegal("%s cap of %d reached; then %s (%s)"
                                  % (cap["counter"], cap["max"], cap["then"], cap["cite"]))
                self.counts[cap["counter"]] = self.counts.get(cap["counter"], 0) + 1
        members = self.members()
        if sid in members:
            self.round_seen.add(sid)
        else:
            self.round_seen = set()
        if verdict == "block" and sid != "repair":
            if sid not in self.pending:
                self.pending.append(sid)
            cap = self.cap_for(sid)
            if cap and not self.reaches(st["outcomes"]["block"]["next"], "repair"):
                n = self.consecutive.get(sid, 0) + 1
                self.consecutive[sid] = n
                if n == cap["max"] + 1:
                    key = self.loops_back(cap["then"], sid)
                    if key is None:
                        raise Illegal("%s cap of %d reached; then %s (%s)"
                                      % (cap["counter"], cap["max"], cap["then"], cap["cite"]))
                    self.inferred.append(cap["then"])
        elif sid != "repair":
            self.consecutive[sid] = 0
        self.prev = (sid, verdict)

    def _feed_repair(self, entry):
        rnd = entry.get("round")
        if not isinstance(rnd, int) or isinstance(rnd, bool) or rnd != self.repairs + 1:
            raise Illegal("repair round %r is out of order (expected %d)"
                          % (rnd, self.repairs + 1))
        if not self.pending:
            raise Illegal("repair needs a preceding block")
        shared = self.shared_caps(self.pending)
        for cap in shared:  # one repair counts once, however many causes
            if self.spent(cap):
                key = self.loops_back(cap["then"], "repair")
                if key is None:
                    raise Illegal("repair %d: %s cap of %d reached; then %s (%s)%s"
                                  % (rnd, cap["counter"], cap["max"], cap["then"], cap["cite"],
                                     "" if cap["then"] != "unstated" else ": " + UNSTATED))
                self.inferred.append("%s (%s)" % (cap["then"], key))
        rcap = self.cap_for("repair")
        if rcap and rnd + 1 > rcap["max"]:
            key = self.loops_back(rcap["then"], "repair")
            if key is None:
                raise Illegal("%s cap of %d reached; then %s" % (rcap["counter"], rcap["max"],
                                                                 rcap["then"]))
            self.inferred.append("%s (%s)" % (rcap["then"], key))
        for cap in shared:
            self.counts[cap["counter"]] = self.counts.get(cap["counter"], 0) + 1
        self.repairs = rnd
        self.pending = []


def walk(m, mode, entries):
    """Returns (walker, error) over the entries; the error names the entry."""
    if mode == "auto":
        cut = 0
        while cut < len(entries) and entries[cut]["step"] == "preflight":
            cut += 1
        parts = [("plan", entries[:cut], 0), ("implement", entries[cut:], cut)]
    else:
        parts = [(mode, entries, 0)]
    last = None
    inferred = []
    for name, chunk, offset in parts:
        if not chunk and last is not None:
            continue
        w = Walker(m, name)
        last = w
        for k, entry in enumerate(chunk, offset + 1):
            try:
                w.feed(entry)
            except Illegal as exc:
                return w, "ILLEGAL: entry %d: %s" % (k, exc), inferred
        inferred.extend(w.inferred)
    return last, None, inferred


def step_line(st):
    return "NEXT: %s (%s) — %s" % (st["id"], st["kind"], st.get("pass", ""))


def next_lines(m, mode, entries):
    w, error, _ = walk(m, mode, entries)
    if error:
        return 1, [error]
    steps = w.steps
    if w.prev is None:
        return 0, [step_line(steps[w.start])]
    sid, verdict = w.prev
    st = steps[sid]
    target = st["outcomes"][verdict]["next"]
    if verdict == "block" and sid != "repair":
        for cap in (c for c in w.shared_caps([sid]) if w.spent(c)):
            if w.loops_back(cap["then"], "repair") is None:
                if cap["then"] in steps:
                    return 0, [step_line(steps[cap["then"]])]
                return 0, ["NEXT: unstated — " + UNSTATED]
    if target == "end":
        return 0, ["DONE"]
    tgt = steps[target]
    if tgt.get("group"):
        left = [x for x in tgt["group"]["members"] if x not in w.round_seen]
        if left:
            return 0, [step_line(steps[x]) for x in left]
        nxt = tgt["outcomes"]["done"]["next"]
        return 0, ["DONE"] if nxt == "end" else [step_line(steps[nxt])]
    return 0, [step_line(tgt)]


# ----------------------------------------------------------------- cli ----

def build_parser():
    p = argparse.ArgumentParser(prog="step_map.py", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate")
    v.add_argument("--map")
    d = sub.add_parser("drift")
    d.add_argument("--root")
    c = sub.add_parser("check")
    c.add_argument("--path", required=True)
    c.add_argument("--mode", default="auto")
    c.add_argument("--map")
    n = sub.add_parser("next")
    n.add_argument("--mode", required=True)
    n.add_argument("--path")
    n.add_argument("--map")
    return p


def main(argv=None, out=print):
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    try:
        return _run(args, out)
    except (Unreadable, OSError, ValueError, KeyError) as exc:
        out("UNREADABLE: %s" % exc)
        return 2


def _run(args, out):
    if args.cmd == "drift":
        root = Path(args.root) if args.root else DEFAULT_ROOT
        problems = drift(root)
        for line in problems or ["ok"]:
            out(line)
        return 1 if problems else 0
    m = load_map(args.map or HERE / "step-map.json")
    if args.cmd == "validate":
        problems = validate(m)
        for line in problems or ["ok"]:
            out(line)
        return 1 if problems else 0
    if args.cmd == "check":
        entries = read_path(args.path)
        w, error, inferred = walk(m, args.mode, entries)
        if error:
            out(error)
            return 1
        out("LEGAL")
        for name in inferred:
            out("inferred: %s" % name)
        out("last step: %s" % (w.prev[0] if w.prev else "none"))
        return 0
    entries = read_path(args.path) if args.path else []
    code, lines = next_lines(m, args.mode, entries)
    for line in lines:
        out(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
