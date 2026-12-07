"""Two lookups the CPU ledger caught repeating every agents pass (7 Dec 2026):
a transcript's first prompt (`ai_title.first_user_prompt`) and a folder's
enrolled root (`BobDaemon._enrolled_memo_for_pass`). Both are reused only
while what they were read from is provably unchanged."""

from __future__ import annotations

import json
import os

from dark_army_daemon import ai_title, enrollment, paths
from dark_army_daemon.daemon import BobDaemon


def _transcript(path, prompt):
    path.write_text(json.dumps({"type": "user", "message": {"content": prompt}}) + "\n",
                    encoding="utf-8")


def test_first_prompt_is_read_once_while_the_file_is_unchanged(tmp_path, monkeypatch):
    tx = tmp_path / "t.jsonl"
    _transcript(tx, "fix the cursor")
    reads = []
    real = ai_title._first_user_prompt
    monkeypatch.setattr(ai_title, "_first_user_prompt",
                        lambda *a, **k: reads.append(1) or real(*a, **k))
    assert ai_title.first_user_prompt(str(tx)) == "fix the cursor"
    assert ai_title.first_user_prompt(str(tx)) == "fix the cursor"
    assert len(reads) == 1
    # A rewrite is read again, even at the same size.
    _transcript(tx, "fix the kursor")
    st = tx.stat()
    os.utime(tx, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    assert ai_title.first_user_prompt(str(tx)) == "fix the kursor"
    assert len(reads) == 2
    # The skip list is part of the question.
    assert ai_title.first_user_prompt(str(tx), skip_prefixes=("fix",)) == ""
    assert len(reads) == 3


def test_first_prompt_of_a_missing_file_is_empty(tmp_path):
    assert ai_title.first_user_prompt(str(tmp_path / "gone.jsonl")) == ""


def _daemon():
    return object.__new__(BobDaemon)


def test_enrolled_memo_is_held_while_the_ledger_and_lookup_agree(tmp_path, monkeypatch):
    ledger = tmp_path / "enrollment.json"
    ledger.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(paths, "ENROLLMENT_PATH", ledger)
    d = _daemon()
    first = d._enrolled_memo_for_pass()
    first["/x"] = "/x"
    assert d._enrolled_memo_for_pass() is first
    # The ledger changed: a fresh memo.
    ledger.write_text('{"projects": []}', encoding="utf-8")
    second = d._enrolled_memo_for_pass()
    assert second is not first and second == {}
    # A different lookup function (a test's patch): a fresh memo.
    monkeypatch.setattr(enrollment, "root_enrolled", lambda cwd: "")
    assert d._enrolled_memo_for_pass() is not second


def test_enrolled_memo_expires(tmp_path, monkeypatch):
    ledger = tmp_path / "enrollment.json"
    ledger.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(paths, "ENROLLMENT_PATH", ledger)
    d = _daemon()
    first = d._enrolled_memo_for_pass()
    key, at, memo = d._enrolled_memo
    d._enrolled_memo = (key, at - BobDaemon.ENROLLED_MEMO_SECONDS - 1, memo)
    assert d._enrolled_memo_for_pass() is not first


def test_no_ledger_never_holds(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "ENROLLMENT_PATH", tmp_path / "none.json")
    d = _daemon()
    assert d._enrolled_memo_for_pass() is not d._enrolled_memo_for_pass()


def test_board_snapshot_resolves_each_folder_once(tmp_path, monkeypatch):
    """A third lookup, the board snapshot's `dispatch.normalise_root`, is held
    for one snapshot only: inside `normalise_memo` a folder resolves once, and
    outside it every call resolves afresh, as all 92 other callers expect."""
    from dark_army_daemon import dispatch
    calls = []
    real = dispatch._normalise_root
    monkeypatch.setattr(dispatch, "_normalise_root",
                        lambda r: calls.append(r) or real(r))
    root = str(tmp_path)
    with dispatch.normalise_memo():
        with dispatch.normalise_memo():          # nests onto the outer memo
            assert dispatch.normalise_root(root) == os.path.realpath(root)
        assert dispatch.normalise_root(root) == os.path.realpath(root)
        assert dispatch.normalise_root("") == ""
    assert calls == [root]
    dispatch.normalise_root(root)
    dispatch.normalise_root(root)
    assert calls == [root, root, root]


def test_board_snapshot_is_built_under_the_memo(monkeypatch):
    from dark_army_daemon import dispatch
    seen = []
    d = _daemon()
    monkeypatch.setattr(BobDaemon, "_build_board_state_unmemoised",
                        lambda self: seen.append(dispatch._NORMALISE_MEMO.get()) or {})
    assert d._build_board_state() == {}
    assert seen == [{}]
    assert dispatch._NORMALISE_MEMO.get() is None
