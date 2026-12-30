"""`tool_trail.py`: a session's transcript read for what its tools did."""
import json
import os

import pytest

from dark_army_daemon import tool_trail as tt


def _use(ident, name="Bash", **given):
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": ident, "name": name, "input": given}]}}


def _result(ident, text, is_error=False, as_list=False):
    content = [{"type": "text", "text": text}] if as_list else text
    return {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": ident, "content": content,
         "is_error": is_error}]}}


def _write(path, rows, tail=""):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows) + tail,
                    encoding="utf-8")


FAILED = "Exit code 127\n/bin/bash: pytest: command not found"


def test_a_call_and_its_failed_result_pair_across_lines(tmp_path):
    path = tmp_path / "t.jsonl"
    _write(path, [_use("a", command="pytest -q"), _result("a", FAILED, True)])
    calls, results, offset = tt.read_since(path, 0)
    assert [c["name"] for c in calls] == ["Bash"]
    assert calls[0]["input"] == {"command": "pytest -q"}
    pairs = tt.pair(calls, results, {})
    assert len(pairs) == 1
    call, result = pairs[0]
    assert call["id"] == "a" and result["is_error"] is True
    assert offset == path.stat().st_size


def test_is_error_with_and_without_the_exit_code_prefix(tmp_path):
    path = tmp_path / "t.jsonl"
    _write(path, [
        _use("a", command="x"), _result("a", "boom", True),
        _use("b", command="y"), _result("b", "Exit code 1\nfine", True),
        _use("c", command="z"), _result("c", "ok", False, as_list=True)])
    calls, results, _ = tt.read_since(path, 0)
    flags = {r["tool_use_id"]: r["is_error"] for r in results}
    assert flags == {"a": True, "b": True, "c": False}
    assert results[2]["text"] == "ok"


def test_the_three_failure_classes():
    assert tt.failure_class(FAILED) == tt.NOT_FOUND
    assert tt.failure_class("Exit code 127\nnope") == tt.NOT_FOUND
    assert tt.failure_class("bash: foo: command not found") == tt.NOT_FOUND
    assert tt.failure_class(
        "Exit code 1\nModuleNotFoundError: No module named 'x'") \
        == tt.MODULE_MISSING
    assert tt.failure_class("Exit code 1\nAssertionError") == tt.OTHER
    assert tt.failure_class(None) == tt.OTHER
    # Only the first 2 KiB is looked at.
    assert tt.failure_class("x" * 3000 + "command not found") == tt.OTHER


def test_a_signature_is_stable_across_exit_times_and_digits():
    a = tt.signature("Bash", {"command": "make  test"}, tt.OTHER,
                     "Exit code 2\nmake: *** [test] Error 2 at 12:01:09")
    b = tt.signature("Bash", {"command": "make test"}, tt.OTHER,
                     "Exit code 2\nmake: *** [test] Error 2 at 13:44:51")
    assert a == b and len(a) == 16
    other = tt.signature("Bash", {"command": "make build"}, tt.OTHER,
                         "Exit code 2\nmake: *** [test] Error 2 at 12:01:09")
    assert other != a
    assert tt.signature("Edit", {"file_path": "a"}, tt.OTHER, "no") != \
        tt.signature("Edit", {"file_path": "b"}, tt.OTHER, "no")


def test_a_partial_trailing_line_is_left_for_the_next_read(tmp_path):
    path = tmp_path / "t.jsonl"
    whole = json.dumps(_use("a", command="x")) + "\n"
    partial = json.dumps(_result("a", "boom", True))[:20]
    path.write_text(whole + partial, encoding="utf-8")
    calls, results, offset = tt.read_since(path, 0)
    assert len(calls) == 1 and results == []
    assert offset == len(whole.encode())
    path.write_text(whole + json.dumps(_result("a", "boom", True)) + "\n",
                    encoding="utf-8")
    calls, results, again = tt.read_since(path, offset)
    assert calls == [] and len(results) == 1
    assert again == path.stat().st_size


def test_none_starts_at_the_end_and_nothing_old_is_read(tmp_path):
    path = tmp_path / "t.jsonl"
    _write(path, [_use("a", command="x"), _result("a", "boom", True)])
    calls, results, offset = tt.read_since(path, None)
    assert calls == [] and results == []
    assert offset == path.stat().st_size


def test_more_than_the_limit_is_skipped_to_the_end(tmp_path):
    path = tmp_path / "t.jsonl"
    _write(path, [_use("a", command="x"), _result("a", "boom", True)])
    calls, results, offset = tt.read_since(path, 0, limit=10)
    assert calls == [] and results == []
    assert offset == path.stat().st_size and offset - 0 > 10


def test_a_pair_split_across_two_reads_still_pairs(tmp_path):
    path = tmp_path / "t.jsonl"
    _write(path, [_use("a", command="x")])
    pending = {}
    calls, results, offset = tt.read_since(path, 0)
    assert tt.pair(calls, results, pending) == []
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(_result("a", "boom", True)) + "\n")
    calls, results, _ = tt.read_since(path, offset)
    assert len(tt.pair(calls, results, pending)) == 1 and pending == {}


def test_the_pending_calls_are_bounded():
    pending = {}
    calls = [{"id": str(i), "name": "Bash", "input": {}}
             for i in range(tt.MAX_PENDING_CALLS + 50)]
    tt.pair(calls, [], pending)
    assert len(pending) == tt.MAX_PENDING_CALLS


def test_a_missing_path_and_a_fifo_read_as_nothing(tmp_path):
    assert tt.read_since(tmp_path / "nope.jsonl", 5) == ([], [], 5)
    fifo = tmp_path / "pipe.jsonl"
    os.mkfifo(fifo)
    assert tt.read_since(fifo, 0) == ([], [], 0)
    assert tt.read_since(tmp_path, 0) == ([], [], 0)


def test_a_nul_byte_refuses_the_read(tmp_path):
    path = tmp_path / "t.jsonl"
    path.write_bytes(b'{"a":1}\n\x00\n')
    assert tt.read_since(path, 0) == ([], [], 0)


def test_garbage_lines_are_skipped(tmp_path):
    path = tmp_path / "t.jsonl"
    path.write_text("not json\n[1,2]\n" + json.dumps(_use("a", command="x"))
                    + "\n", encoding="utf-8")
    calls, _, _ = tt.read_since(path, 0)
    assert len(calls) == 1


@pytest.mark.parametrize("name,kind", [
    ("Bash", "bash"), ("Edit", "edit"), ("Write", "edit"),
    ("mcp__x__y", "mcp"), ("Read", "other"), ("", "other")])
def test_the_analytics_label_of_a_tool(name, kind):
    assert tt.tool_kind(name) == kind


def test_error_head_is_one_clipped_line():
    assert tt.error_head("Exit code 1\n\nreal problem\nmore") == "real problem"
    assert len(tt.error_head("e" * 900)) == tt.ERROR_HEAD_CHARS


# ── the class is shell evidence, never a word in an output ───────────────────

def test_not_found_needs_the_shells_own_evidence():
    # A command that merely prints the words is not a missing command.
    assert tt.failure_class("Exit code 1\nnote: command not found in docs") == tt.OTHER
    assert tt.failure_class(
        "Exit code 1\nbash: x: command not found") == tt.OTHER
    assert tt.failure_class("hello\ncommand not found") == tt.OTHER
    assert tt.failure_class("Exit code 127\nanything") == tt.NOT_FOUND
    assert tt.failure_class("/bin/bash: line 1: x: command not found") == tt.NOT_FOUND
    assert tt.failure_class("zsh: command not found: x") == tt.NOT_FOUND


def test_module_missing_must_start_a_line():
    assert tt.failure_class(
        "Exit code 1\nTraceback\nModuleNotFoundError: No module named 'x'"
    ) == tt.MODULE_MISSING
    assert tt.failure_class(
        "Exit code 1\nprinted: No module named x") == tt.OTHER
    assert tt.failure_class(
        "Exit code 1\nwe saw ModuleNotFoundError once") == tt.OTHER


# --- read_calls_between / helper_journals (the procedure check's reader) ----

def _stamped(ident, ts, name="Bash", **given):
    row = _use(ident, name, **given)
    if ts is not None:
        row["timestamp"] = ts
    return row


def test_read_calls_between_keeps_only_the_window(tmp_path):
    p = tmp_path / "t.jsonl"
    _write(p, [_stamped("a", "2030-01-01T00:00:00Z", command="one"),
               _stamped("b", "2030-01-01T00:01:00Z", command="two"),
               _stamped("c", "2030-01-01T00:02:00Z", command="three")])
    base = 1893456000.0
    calls, complete = tt.read_calls_between(str(p), base + 30, base + 90)
    assert complete is True
    assert [c["input"]["command"] for c in calls] == ["two"]
    assert calls[0]["ts"] == base + 60 and calls[0]["name"] == "Bash"
    # Check time: a command in front, one in the background that ends in the
    # helper's record, one moved there after its time ran out, one with no end.
    moved = ("Command did not complete within its 600s timeout and was moved "
             "to the background (ID: m1). Output is being written to: /o/m1")
    done = {"type": "user", "message": {"content":
                                        "<task-id>m1</task-id>"}}
    parent, helper = tmp_path / "p.jsonl", tmp_path / "h.jsonl"

    def at(seconds, row):
        return {**row, "timestamp": f"2030-01-01T00:00:{seconds:02d}Z"}

    _write(parent, [
        at(1, _use("a", command="pytest front")), at(3, _result("a", "ok")),
        at(5, _use("b", command="pytest back")),
        at(6, _result("b", "Command running in background with ID: b1. "
                           "Output is being written to: /o/b1")),
        at(10, _use("c", command="pytest slow")), at(11, _result("c", moved)),
        at(14, done),
        at(20, _use("d", command="pytest open")),
        at(21, _result("d", "Command running in background with ID: d1. "
                            "Output is being written to: /o/d1")),
        at(22, _use("e", command="ls")), at(23, _result("e", "ok"))])
    _write(helper, [at(8, {"type": "user", "message": {
        "content": "<task-id>b1</task-id>"}})])
    spans, complete = tt.check_spans(
        [str(parent), str(helper)], base, base + 60,
        lambda c: c.startswith("pytest"), tt.MAX_TRAIL_BYTES)
    assert complete is True
    assert sorted((s - base, e - base) for s, e in spans) == [
        (1, 3), (5, 8), (10, 14)]


def test_read_calls_between_skips_lines_without_a_timestamp(tmp_path):
    p = tmp_path / "t.jsonl"
    _write(p, [_stamped("a", None, command="x"),
               _stamped("b", "garbage", command="y"),
               _stamped("c", "2030-01-01T00:00:00Z", command="z")])
    calls, complete = tt.read_calls_between(str(p), 0.0)
    assert [c["input"]["command"] for c in calls] == ["z"] and complete


def test_read_calls_between_is_incomplete_over_budget(tmp_path):
    p = tmp_path / "t.jsonl"
    _write(p, [_stamped("a", "2030-01-01T00:00:00Z", command="x")])
    assert tt.read_calls_between(str(p), 0.0, budget=10) == ([], False)
    fifo = tmp_path / "f.jsonl"
    os.mkfifo(fifo)
    assert tt.read_calls_between(str(fifo), 0.0) == ([], False)
    p.write_bytes(b'{"x": "tool_use"}\x00\n')
    assert tt.read_calls_between(str(p), 0.0) == ([], False)


def test_helper_journals_lists_only_agent_journals(tmp_path):
    t = tmp_path / "s1.jsonl"
    t.write_text("")
    sub = tmp_path / "s1" / "subagents"
    sub.mkdir(parents=True)
    (sub / "agent-b.jsonl").write_text("")
    (sub / "agent-a.jsonl").write_text("")
    (sub / "agent-a.meta.json").write_text("{}")
    (sub / "other.jsonl").write_text("")
    os.mkfifo(sub / "agent-z.jsonl")
    got = tt.helper_journals(str(t))
    assert [os.path.basename(g) for g in got] == ["agent-a.jsonl",
                                                  "agent-b.jsonl"]
    assert tt.helper_journals("") == []


def test_helper_journals_over_the_cap_is_no_list_never_a_cut_one(
        tmp_path, monkeypatch):
    t = tmp_path / "s1.jsonl"
    t.write_text("")
    sub = tmp_path / "s1" / "subagents"
    sub.mkdir(parents=True)
    for i in range(3):
        (sub / ("agent-%d.jsonl" % i)).write_text("")
    monkeypatch.setattr(tt, "MAX_HELPER_FILES", 3)
    assert len(tt.helper_journals(str(t))) == 3
    (sub / "agent-9.jsonl").write_text("")
    assert tt.helper_journals(str(t)) is None


# --- run_failure_kind: the closed set a run's failures are sorted into ---

@pytest.mark.parametrize("name,text,kind", [
    ("Bash", "Permission for this action was denied by the user", "blocked"),
    ("Bash", "<tool_use_error>Blocked: sleep 60 is not allowed", "blocked"),
    ("Bash", "The server-side auto mode classifier refused", "blocked"),
    ("Read", "<tool_use_error>InputValidationError: bad</tool_use_error>",
     "bad_input"),
    ("Bash", "Exit code 1\nModuleNotFoundError: No module named 'x'",
     "module_missing"),
    ("Bash", "Exit code 127\nbash: x: command not found", "not_found"),
    ("Bash", "Exit code 1\nls: nothing: No such file", "shell_exit"),
    ("mcp__dark-army__x", "only Mission Control can file a card", "tool_server"),
    ("Read", "something else broke", "other"),
    ("Read", None, "other"),
])
def test_run_failure_kind_one_case_per_kind(name, text, kind):
    assert tt.run_failure_kind(name, text) == kind
    assert tt.run_failure_kind(name, text) in tt.RUN_FAILURE_KINDS


def test_run_failure_kinds_order_is_pinned_and_failure_class_is_unchanged():
    assert tt.RUN_FAILURE_KINDS == (
        "blocked", "bad_input", "module_missing", "not_found", "shell_exit",
        "tool_server", "other")
    assert tt.failure_class("Exit code 127\nx") == tt.NOT_FOUND
    assert tt.failure_class("ModuleNotFoundError: x") == tt.MODULE_MISSING
    assert tt.failure_class("Exit code 1\nboom") == tt.OTHER
