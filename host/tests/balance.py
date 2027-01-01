"""Share the long test files between the workers, and start them first.

`--dist loadfile` keeps one file on one worker, so the longest file set the
length of the whole run. A file listed here goes in parts that different
workers take at once; every row of one function stays in the same part.
`host/conftest.py` wires it in; `docs/machine-load.md`, *Sharing the long
files*, says how to add a file. Stdlib only.

    cd host && .venv/bin/python -m tests.balance plan --workers 8
"""

from __future__ import annotations

import argparse
import heapq
import zlib

#: file name -> (seconds of test time, parts). The seconds are the reading of
#: 24 Dec 2026 and only order the work; a file with 1 part is named for that.
HEAVY: "dict[str, tuple[float, int]]" = {
    "test_ship_gate.py": (267.5, 8),
    "test_suite_lock.py": (139.9, 4),
    "test_suite_places.py": (30.0, 1),
    "test_merge_lanes.py": (97.8, 3),
    "test_simulator_lock.py": (80.7, 3),
    # Newer than that reading: their share of a run on 27 Dec, on its scale.
    "test_fault_check.py": (60.0, 4),
    "test_review_batch.py": (54.0, 3),
    "test_ship_brief_eval.py": (46.8, 2),
    "test_gate_failing_names.py": (44.7, 2),
    "test_chief_rebuild_daemon.py": (32.2, 1),
    "test_agent_pack_gate.py": (28.9, 1),
    "test_scouting_ocr_vision.py": (27.0, 1),
    "test_build_check.py": (27.0, 1),
    "test_brief_packet.py": (26.5, 1),
}

#: "file::function" -> part, for functions the split by name must not decide:
#: one so heavy that a part would hold more than a quarter of its file, or
#: several that must not run at the same time.
PLACED: "dict[str, int]" = {
    # Both start a pretend phone app for one phone that the watcher finds
    # anywhere on the Mac, so side by side one run's app kept the other's run
    # alive (25 Dec 2026). One part runs them one after the other.
    "test_suite_lock.py::test_end_to_end_only_the_runs_own_phone_keeps_it_from_being_stuck": 0,
    "test_suite_lock.py::test_end_to_end_an_app_that_exits_lets_a_hanging_xcodebuild_be_ended": 0,
}

#: The same reading: the whole suite's test time and the files not listed.
TOTAL_SECONDS = 1679.0
OTHER_FILES = 792


def _file_name(unit: str) -> str:
    return unit.split("::", 1)[0].split("#", 1)[0].rsplit("/", 1)[-1]


def unit_of(nodeid: str, heavy=None, placed=None) -> str:
    """The part of the work a test belongs to: its file, or `file#<k>`."""
    heavy = HEAVY if heavy is None else heavy
    placed = PLACED if placed is None else placed
    path, _, rest = nodeid.partition("::")
    name = _file_name(path)
    parts = heavy.get(name, (0.0, 1))[1]
    if parts <= 1:
        return path
    function = rest.split("[", 1)[0]
    # crc32, not hash(): every process has to give the same answer.
    part = placed.get("%s::%s" % (name, function))
    if part is None:
        part = zlib.crc32(function.encode("utf-8"))
    return "%s#%d" % (path, part % parts)


def order(units, heavy=None) -> "list[str]":
    """Listed units first, heaviest first and by name when equal; then the
    rest in the order they came."""
    heavy = HEAVY if heavy is None else heavy
    listed, rest = [], []
    for unit in units:
        entry = heavy.get(_file_name(unit))
        if entry is None:
            rest.append(unit)
        else:
            listed.append((-entry[0] / entry[1], unit))
    return [unit for _, unit in sorted(listed)] + rest


def scheduling(base):
    """`base` (xdist's by-file scheduler) with the split and the order."""

    class SharedLongFiles(base):
        _ordered = False

        def _split_scope(self, nodeid):
            return unit_of(nodeid)

        def _assign_work_unit(self, node):
            # The queue is full and nothing has been handed out yet.
            if not self._ordered:
                self._ordered = True
                for unit in order(list(self.workqueue)):
                    self.workqueue.move_to_end(unit)
            super()._assign_work_unit(node)

        # xdist 3.8.0: a worker starts a test only once it holds a second one
        # or is told to stop, and a dead worker's unit went back with the test
        # that killed it. Its replacement then waited for ever on one test
        # (31 Dec 2026), or ran the killer again and died too.
        def remove_node(self, node):
            work = self.assigned_work.pop(node)
            crashed = next(((unit, test) for unit in work.values()
                            for test, done in unit.items() if not done), None)
            if crashed is None:
                return None
            crashed[0][crashed[1]] = True  # reported failed, never run again
            self.workqueue.update(
                (scope, unit) for scope, unit in work.items() if not all(unit.values()))
            for other in self.assigned_work:
                self._reschedule(other)
            return crashed[1]

        def add_node_collection(self, node, collection, *group_names):
            # xdist 3.9.0 hands over the group names as well; 3.8.0 does not.
            super().add_node_collection(node, collection, *group_names)
            if node not in self.registered_collections:  # it could be given nothing
                raise RuntimeError("a replacement worker found other tests than the first ones")

        def _reschedule(self, node):
            # Workers that die together: one replacement is ready while another
            # still reads its tests. That one gets work when it has read them;
            # xdist would end the whole run on a KeyError here.
            if node not in self.registered_collections:
                return
            super()._reschedule(node)
            # Each turn hands out a unit or tells the worker to stop.
            while (not node.shutting_down
                   and self._pending_of(self.assigned_work[node]) < 2):
                super()._reschedule(node)

    return SharedLongFiles


def plan(workers: int, heavy=None, total: float = TOTAL_SECONDS,
         others: int = OTHER_FILES) -> "tuple[str, float, float]":
    """(longest unit, its seconds, expected test time) from the table alone,
    the unlisted files taken as equal small ones."""
    heavy = HEAVY if heavy is None else heavy
    seconds = {}
    for name, (took, parts) in heavy.items():
        for part in range(parts):
            unit = "%s#%d" % (name, part) if parts > 1 else name
            seconds[unit] = took / parts
    small = max(0.0, total - sum(took for took, _ in heavy.values())) / others
    for number in range(others):
        seconds["small_%d" % number] = small
    free = [0.0] * workers
    for unit in order(list(seconds), heavy):
        heapq.heappush(free, heapq.heappop(free) + seconds[unit])
    longest = max(seconds, key=lambda unit: (seconds[unit], unit))
    return longest, seconds[longest], max(free)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.balance")
    parser.add_argument("command", choices=["plan"])
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args(argv)
    workers = max(1, args.workers)
    longest, seconds, expected = plan(workers)
    whole = {name: (took, 1) for name, (took, _) in HEAVY.items()}
    print("longest unit: %.1f s (%s)" % (seconds, longest))
    print("expected test time: %.0f s on %d workers" % (expected, workers))
    print("without sharing: %.1f s" % plan(workers, heavy=whole)[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
