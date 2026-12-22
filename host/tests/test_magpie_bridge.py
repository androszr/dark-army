"""The pure half of Magpie on the phone (`magpie_bridge.py`): detection from a
fake app bundle, link and question validation, argument lists, Magpie's JSON
answers and the history match. Never the real Magpie or `~/Library`."""

import json
import plistlib

from dark_army_daemon import magpie_bridge as mb


def make_app(tmp_path, pipeline=True, key=True, executable=True,
             relative=False, name="Magpie.app"):
    app = tmp_path / name
    (app / "Contents").mkdir(parents=True)
    script = tmp_path / "repo" / "bin" / "magpie"
    script.parent.mkdir(parents=True, exist_ok=True)
    if pipeline:
        script.write_text("#!/bin/sh\nexit 0\n")
        script.chmod(0o755 if executable else 0o644)
    info = {"CFBundleIdentifier": "local.magpie.Magpie",
            "MagpieRepoPath": str(tmp_path / "repo")}
    if key:
        info["MagpiePipelinePath"] = "bin/magpie" if relative else str(script)
    with open(app / "Contents" / "Info.plist", "wb") as fh:
        plistlib.dump(info, fh)
    return app, script


def test_detects_a_good_bundle(tmp_path):
    app, script = make_app(tmp_path)
    found = mb.detect([app])
    assert found.installed
    assert found.pipeline == str(script)
    assert found.app_path == str(app)
    assert found.repo == str(tmp_path / "repo")


def test_a_missing_repo_key_falls_back_to_the_commands_own_folder(tmp_path):
    app, script = make_app(tmp_path)
    with open(app / "Contents" / "Info.plist", "wb") as fh:
        plistlib.dump({"MagpiePipelinePath": str(script)}, fh)
    assert mb.detect([app]).repo == str(tmp_path / "repo")


def test_the_second_candidate_is_tried(tmp_path):
    app, _ = make_app(tmp_path)
    assert mb.detect([tmp_path / "nope.app", app]).installed


def test_detection_refuses_a_bad_bundle(tmp_path):
    assert not mb.detect([tmp_path / "missing.app"]).installed
    d = tmp_path / "nokey"
    d.mkdir()
    assert not mb.detect([make_app(d, key=False)[0]]).installed


def test_detection_refuses_relative_missing_and_unexecutable(tmp_path):
    for sub, kw in (("rel", {"relative": True}),
                    ("gone", {"pipeline": False}),
                    ("noexec", {"executable": False})):
        d = tmp_path / sub
        d.mkdir()
        app, _ = make_app(d, **kw)
        assert not mb.detect([app]).installed, sub


def test_detection_refuses_a_command_not_named_magpie(tmp_path):
    app, script = make_app(tmp_path)
    other = script.with_name("other")
    script.rename(other)
    with open(app / "Contents" / "Info.plist", "wb") as fh:
        plistlib.dump({"MagpiePipelinePath": str(other)}, fh)
    assert not mb.detect([app]).installed


def test_a_broken_plist_is_not_installed(tmp_path):
    app = tmp_path / "Magpie.app"
    (app / "Contents").mkdir(parents=True)
    (app / "Contents" / "Info.plist").write_text("not a plist")
    assert not mb.detect([app]).installed


def test_candidates_are_the_two_application_folders(tmp_path, monkeypatch):
    monkeypatch.undo()  # the suite's stand-in; this test wants the real list
    cands = mb.app_candidates(tmp_path)
    assert str(cands[0]) == "/Applications/Magpie.app"
    assert cands[1] == tmp_path / "Applications" / "Magpie.app"


def test_links():
    assert mb.validate_link(" https://example.com/a ")[:2] == (
        True, "https://example.com/a")
    assert mb.validate_link("http://example.com")[0]
    for bad in ("", "file:///etc/passwd", "javascript:alert(1)",
                "ftp://x.org/a", "https://a b", "https://a\nb",
                "https://user:pw@example.com/", "https://",
                "https://" + "a" * 2050, "-x", None, 5):
        assert not mb.validate_link(bad)[0], bad


def test_questions():
    assert mb.validate_question(" what? ")[:2] == (True, "what?")
    assert not mb.validate_question("   ")[0]
    assert not mb.validate_question("x" * 2001)[0]
    assert mb.validate_question("x" * 2000)[0]
    assert not mb.validate_question(None)[0]


def test_links_with_unicode_control_or_space_characters_are_refused():
    for bad in ("https://a.com/\u200bx", "https://a.com/\u00a0x",
                "https://a.com/\u2028x", "https://a.com/\u202ex"):
        assert not mb.validate_link(bad)[0], repr(bad)


def test_argv_has_the_double_dash_and_no_shell():
    argv = mb.enqueue_argv("/m/bin/magpie", "-https://x")
    assert argv == ["/m/bin/magpie", "enqueue", "--json", "--", "-https://x"]
    assert mb.ask_argv("/m/bin/magpie", "-q")[-2:] == ["--", "-q"]
    assert mb.open_argv("/Applications/Magpie.app") == [
        "/usr/bin/open", "-g", "-a", "/Applications/Magpie.app"]
    for argv in (mb.enqueue_argv("/m", "a"), mb.ask_argv("/m", "a")):
        assert "sh" not in argv and "-c" not in argv


def test_parse_enqueue():
    ok = mb.parse_enqueue(
        b'{"event":"enqueued","status":"ok","id":"abc-1","error":null}\n', 0)
    assert ok["ok"] and ok["id"] == "abc-1"
    bad = mb.parse_enqueue(
        b'{"event":"enqueued","status":"failed","id":"","error":"bad_url"}', 1)
    assert not bad["ok"] and "bad_url" in bad["detail"]
    assert not mb.parse_enqueue(b"garbage", 0)["ok"]
    assert not mb.parse_enqueue(b"", 2)["ok"]
    path_id = mb.parse_enqueue(
        b'{"status":"ok","id":"../../etc/x"}', 0)
    assert path_id["ok"] and path_id["id"] == ""


def test_parse_ask_rebuilds_the_markdown_and_drops_every_path():
    out = json.dumps({
        "event": "answer", "status": "ok", "mode": "ask",
        "answer_markdown": (
            "Retail agents [1].\n\n## Sources\n\n"
            "1. [Agentic retail](/Users/me/Magpie/Knowledge/a.md)\n"),
        "paragraphs": [
            {"text": "Retail agents [docs](/Users/me/a.md) see "
                     "file:///Users/me/b.md and https://x.example/p", "sources": [1, 2]},
            "junk"],
        "sources": [{"n": 1, "title": "Agentic retail",
                     "path": "/Users/me/Magpie/Knowledge/a.md",
                     "label": "x"}, "junk", {"n": "2"}],
        "not_covered": ["pricing"], "uncited": ["a loose claim"],
        "saved_path": "/Users/me/answers/a.md", "warnings": [], "error": None})
    got = mb.parse_ask(out.encode(), 0)
    assert got["state"] == "answered"
    assert got["answer_markdown"] == (
        "Retail agents docs see and [1][2]\n\n"
        "**Not backed by a note:**\n- a loose claim")
    assert got["sources"] == [{"n": 1, "title": "Agentic retail"}]
    assert got["not_covered"] == ["pricing"]
    assert "/Users/" not in json.dumps(got)
    assert "Sources" not in got["answer_markdown"]


def test_parse_ask_caps_the_answer():
    out = json.dumps({"status": "ok", "paragraphs": [
        {"text": "w " * 1900, "sources": [1]} for _ in range(10)],
        "sources": []})
    got = mb.parse_ask(out.encode(), 0)
    assert len(got["answer_markdown"]) <= mb.MAX_ANSWER_CHARS


def test_parse_ask_failure_and_garbage():
    failed = mb.parse_ask(
        b'{"status":"failed","answer_markdown":"","error":"no claude"}', 1)
    assert failed["state"] == "failed" and "no claude" in failed["detail"]
    for out, code in ((b"not json", 0), (b"", 0), (b"[1]", 0),
                      (b'{"status":"ok","answer_markdown":"x"}', 0),
                      (b'{"status":"ok","paragraphs":[]}', 0)):
        assert mb.parse_ask(out, code)["state"] == "failed"


def test_history_is_read_tolerantly(tmp_path):
    p = tmp_path / "app-history.json"
    assert mb.read_history(p) == []
    p.write_text("{nope")
    assert mb.read_history(p) == []
    p.write_text(json.dumps({"jobs": [{"input": "a"}, 5, "x"]}))
    assert mb.read_history(p) == [{"input": "a"}]
    p.write_text(json.dumps({"jobs": "no"}))
    assert mb.read_history(p) == []
    p.write_text("x" * (mb.HISTORY_MAX_BYTES + 1))
    assert mb.read_history(p) == []


def test_inbox_holds_by_file_stem(tmp_path):
    (tmp_path / "abc.json").write_text("{}")
    (tmp_path / ".tmp-def.json").write_text("{}")
    assert mb.inbox_holds("abc", tmp_path)
    assert not mb.inbox_holds("def", tmp_path)
    assert not mb.inbox_holds("", tmp_path)
    assert not mb.inbox_holds("abc", tmp_path / "missing")


def job(text, kind, title="T", at="2026-12-19T10:00:00Z"):
    return {"input": text, "state": {"type": kind}, "title": title,
            "createdAt": at}


def test_send_state_words():
    link = "https://example.com/a"
    assert mb.send_state(link, True, [job(link, "succeeded")])[0] == "waiting"
    assert mb.send_state(link, False, [])[0] == "waiting"
    for kind, want in (("queued", "queued"), ("running", "running"),
                       ("succeeded", "filed"), ("failed", "failed")):
        state, title, detail = mb.send_state(link, False, [job(link, kind)])
        assert (state, title) == (want, "T") and detail


def test_an_older_job_for_the_same_link_is_not_this_send():
    link = "https://example.com/a"
    since = mb._stamp("2026-12-19T10:00:00Z")
    old = job(link, "succeeded", at="2026-12-19T09:00:00Z")
    assert mb.send_state(link, False, [old], since=since)[0] == "waiting"
    skew = job(link, "queued", at="2026-12-19T09:59:57Z")
    assert mb.send_state(link, False, [skew], since=since)[0] == "queued"
    assert mb.send_state(link, False, [job(link, "queued", at=None)],
                         since=since)[0] == "queued"


def test_send_state_matches_exact_then_trailing_slash_and_takes_newest():
    link = "https://example.com/a"
    assert mb.send_state(
        link, False, [job(link + "/", "running")])[0] == "running"
    jobs = [job(link, "failed", at="2026-12-19T09:00:00Z"),
            job(link, "succeeded", at="2026-12-19T11:00:00Z")]
    assert mb.send_state(link, False, jobs)[0] == "filed"
    both = [job(link + "/", "running"), job(link, "queued")]
    assert mb.send_state(link, False, both)[0] == "queued"
    assert mb.send_state(link, False, [{"input": 3}])[0] == "waiting"


def test_a_send_id_is_letters_digits_and_dashes():
    assert mb.validate_send_id("6A1B-c3") == "6A1B-c3"
    for bad in ("", "a b", "x" * 65, "a/b", "a_b", 3, None):
        assert mb.validate_send_id(bad) == ""


def test_the_saved_sends_round_trip_without_the_monotonic_stamp():
    row = {"id": "s-1", "send_id": "a", "url": "https://x.example", "at": "t",
           "state": "waiting", "title": "", "detail": "d", "since": 5.0,
           "magpie_id": "job1", "sent_mono": 12.0, "reserved": True}
    text = mb.encode_sends([row])
    assert "sent_mono" not in text and "reserved" not in text
    assert mb.decode_sends(text) == [{k: v for k, v in row.items()
                                      if k not in ("sent_mono", "reserved")}]
    assert mb.decode_sends("nonsense") == []
    assert mb.decode_sends('{"version": 2, "sends": [{}]}') == []
    assert mb.decode_sends('{"version": 1, "sends": [3, {"id": 4}]}') == []
