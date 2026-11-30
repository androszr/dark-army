"""Delete settles a crew-file clash by itself (`_bring_crew_output_home`
with `resolve=True`): the main checkout's newer copy wins, a newer side copy
is kept beside it under a card-tagged name, and main is never overwritten.
Without `resolve` (the Done-time release) a clash still keeps the folder."""

import os
import time

from dark_army_daemon.daemon_board import _bring_crew_output_home


def _layout(tmp_path, side_text, main_text, side_newer):
    root = tmp_path / "proj"
    side = root / ".worktrees" / "card-03c0344f"
    rel = "manual-check/2026-11-29-x/check.md"
    (side / "manual-check/2026-11-29-x").mkdir(parents=True)
    (root / "manual-check/2026-11-29-x").mkdir(parents=True)
    (side / rel).write_text(side_text)
    (root / rel).write_text(main_text)
    old, new = time.time() - 100, time.time()
    os.utime(side / rel, (new, new) if side_newer else (old, old))
    os.utime(root / rel, (old, old) if side_newer else (new, new))
    output = b"!! manual-check/2026-11-29-x/\0"
    return str(root), str(side), rel, output


def test_a_newer_main_copy_wins_and_the_stale_side_copy_goes(tmp_path):
    root, side, rel, out = _layout(tmp_path, "open", "passed", side_newer=False)
    assert _bring_crew_output_home(out, side, root, resolve=True)
    assert open(os.path.join(root, rel)).read() == "passed"
    assert not os.path.exists(os.path.join(side, rel))
    assert sorted(os.listdir(os.path.dirname(os.path.join(root, rel)))) == ["check.md"]


def test_a_newer_side_copy_is_kept_beside_main(tmp_path):
    root, side, rel, out = _layout(tmp_path, "newer", "older", side_newer=True)
    assert _bring_crew_output_home(out, side, root, resolve=True)
    folder = os.path.dirname(os.path.join(root, rel))
    assert open(os.path.join(folder, "check.md")).read() == "older"
    assert open(os.path.join(folder, "check.from-card-03c0344f.md")).read() == "newer"
    assert not os.path.exists(os.path.join(side, rel))


def test_without_resolve_a_clash_keeps_the_folder(tmp_path):
    root, side, rel, out = _layout(tmp_path, "open", "passed", side_newer=False)
    assert not _bring_crew_output_home(out, side, root)
    assert os.path.exists(os.path.join(side, rel))
