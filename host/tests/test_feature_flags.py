# host/tests/test_feature_flags.py
"""Feature flags, the pure half: validation, the evaluation table, semver, the
git parsers, the summary, the section, the project file, the store's forward
compatibility and `enabled()`. Nothing here may spawn a process."""

import json
import subprocess

import pytest

from dark_army_daemon import feature_flags as ff

A = "/work/alpha"
B = "/work/beta"
SHA = "a" * 40


@pytest.fixture(autouse=True)
def _forget_published():
    ff.reset()
    yield
    ff.reset()


def _payload(**over):
    base = {"key": "try-me", "enabled": "true", "projects": "",
            "audiences": "", "description": "", "location": "",
            "from_version": "", "from_commit": ""}
    base.update(over)
    return base


def _ok(**over):
    flag, why = ff.validate(_payload(**over), enrolled={A, B},
                            devices={"dev1"})
    assert why == "", why
    return flag


def _refused(**over):
    flag, why = ff.validate(_payload(**over), enrolled={A, B},
                            devices={"dev1"})
    assert flag is None
    assert why
    return why


def _fact(root=A, version="", head=SHA, git=True, checked=True, ancestry=None):
    return {"root": root, "checked": checked, "repo": git, "version": version,
            "head": head, "ancestry": ancestry or {}}


# -- validation ----------------------------------------------------------------

def test_a_plain_payload_validates_with_the_panels_string_shapes():
    flag = _ok(projects=f"{A}\n{B}", audiences="mac, phone:dev1, person:Ana",
               enabled="false")
    assert flag["projects"] == [A, B]
    assert flag["audiences"] == ["mac", "phone:dev1", "person:Ana"]
    assert flag["enabled"] is False


def test_real_lists_are_accepted_too():
    flag = _ok(projects=[A], audiences=["mac"], enabled=True)
    assert flag["projects"] == [A] and flag["enabled"] is True


@pytest.mark.parametrize("key", ["", "Upper", "-lead", "a b", "x" * 65, 7, None])
def test_an_invalid_key_is_refused(key):
    assert "key" in _refused(key=key)


def test_an_unknown_project_is_refused():
    assert "not an enrolled project" in _refused(projects="/nowhere")


def test_a_version_that_does_not_parse_is_refused_and_a_v_is_tolerated():
    assert "1.2.3" in _refused(from_version="1.2")
    assert _ok(from_version="v1.2.0")["from_version"] == "1.2.0"


def test_a_malformed_commit_is_refused_and_case_is_folded():
    assert "hexadecimal" in _refused(from_commit="xyz1234")
    assert "hexadecimal" in _refused(from_commit="abc12")
    assert _ok(from_commit="ABCDEF1")["from_commit"] == "abcdef1"


def test_an_unknown_phone_is_refused():
    assert "not paired" in _refused(audiences="phone:ghost")


@pytest.mark.parametrize("aud", ["person:", "person:a\x01b", "robot", "person:x" * 40])
def test_a_bad_audience_is_refused(aud):
    assert _refused(audiences=aud)


def test_over_long_text_is_refused_not_truncated():
    assert "description" in _refused(description="d" * 201)
    assert "location" in _refused(location="l" * 201)
    assert len(_ok(description="d" * 200)["description"]) == 200


def test_control_characters_are_stripped_from_text():
    assert _ok(description="a\x00b\x07c")["description"] == "abc"


def test_the_bounds_on_projects_and_audiences():
    many = {f"/p/{i}" for i in range(20)}
    flag, why = ff.validate(_payload(projects=list(many)), enrolled=many,
                            devices=set())
    assert flag is None and "at most" in why
    people = ",".join(f"person:p{i}" for i in range(9))
    assert "at most" in _refused(audiences=people)


def test_enabled_must_be_a_boolean_word():
    assert "true or false" in _refused(enabled="maybe")


# -- semver ----------------------------------------------------------------------

def test_parse_version_and_highest_version():
    assert ff.parse_version("v1.2.3") == (1, 2, 3)
    assert ff.parse_version("1.2") is None
    assert ff.highest_version(["v1.9.0", "v1.10.0", "v1.2.3"]) == "1.10.0"


def test_highest_version_ignores_what_is_not_exactly_a_release_tag():
    assert ff.highest_version(["v1.2", "v1.2.3-rc1", "release-1", ""]) == ""
    assert ff.highest_version(["v1.2", "v0.1.0"]) == "0.1.0"


def test_git_argv_and_parsers():
    head = ff.argv_head("/r")
    assert head[0] == "git" and "-C" in head and head[-2:] == ["rev-parse", "HEAD"]
    assert ff.argv_tags_merged("/r")[-4:] == ["--merged", "HEAD", "--list", "v*"]
    assert ff.argv_is_ancestor("/r", "abc1234")[-3:] == [
        "--is-ancestor", "abc1234", "HEAD"]
    assert "--no-optional-locks" in head
    assert ff.parse_head(b"%s\n" % SHA.encode()) == SHA
    assert ff.parse_head(b"fatal: not a repo") == ""
    assert ff.parse_tags(b"v1.0.0\nv1.1.0\n") == ["v1.0.0", "v1.1.0"]
    assert (ff.parse_ancestor(0), ff.parse_ancestor(1),
            ff.parse_ancestor(128)) == (True, False, None)


# -- the evaluation table -----------------------------------------------------------

def _flag(**over):
    base = dict(ff.FLAG_DEFAULTS, key="k", enabled=True)
    base.update(over)
    return base


def test_off_when_disabled_whatever_else_it_says():
    assert ff.evaluate(_flag(enabled=False, from_version="1.0.0"),
                       _fact(version="9.9.9")) == (False, "switched off")


def test_off_outside_its_projects():
    on, why = ff.evaluate(_flag(projects=[B]), _fact(root=A))
    assert (on, why) == (False, "not one of this flag's projects")
    assert ff.evaluate(_flag(projects=[A]), _fact(root=A)) == (True, "on")


def test_a_flag_with_no_condition_is_on_without_facts():
    assert ff.evaluate(_flag(), ff.unchecked_fact(A)) == (True, "on")


def test_version_below_equal_and_above():
    flag = _flag(from_version="1.2.0")
    assert ff.evaluate(flag, _fact(version="1.1.9")) == (
        False, "before 1.2.0 (this project is 1.1.9)")
    assert ff.evaluate(flag, _fact(version="1.2.0")) == (True, "on")
    assert ff.evaluate(flag, _fact(version="1.10.0")) == (True, "on")


def test_no_release_tag_yet():
    assert ff.evaluate(_flag(from_version="1.0.0"), _fact()) == (
        False, "no release tag yet")


def test_commit_known_yes_no_and_unknown():
    flag = _flag(from_commit="abc1234")
    assert ff.evaluate(flag, _fact(ancestry={"abc1234": True})) == (True, "on")
    assert ff.evaluate(flag, _fact(ancestry={"abc1234": False})) == (
        False, "commit abc1234 not in this checkout")
    assert ff.evaluate(flag, _fact(ancestry={"abc1234": None})) == (
        False, "not checked yet")
    assert ff.evaluate(flag, _fact(ancestry={})) == (False, "not checked yet")


def test_both_conditions_must_hold():
    flag = _flag(from_version="1.0.0", from_commit="abc1234")
    assert ff.evaluate(flag, _fact(version="1.0.0",
                                   ancestry={"abc1234": False}))[0] is False
    assert ff.evaluate(flag, _fact(version="0.9.0",
                                   ancestry={"abc1234": True}))[0] is False
    assert ff.evaluate(flag, _fact(version="1.0.0",
                                   ancestry={"abc1234": True})) == (True, "on")


def test_not_checked_and_not_a_checkout():
    flag = _flag(from_version="1.0.0")
    assert ff.evaluate(flag, ff.unchecked_fact(A)) == (False, "not checked yet")
    assert ff.evaluate(flag, _fact(git=False)) == (False, "not a git checkout")


# -- summary, section, project file ---------------------------------------------------

def test_summary_words():
    assert ff.summary(_flag(enabled=False)) == "off"
    flag = _flag(from_version="1.2.0", projects=[A, B],
                 audiences=["mac", "phone:dev1"])
    assert ff.summary(flag, {"phone:dev1": "Rob's iPhone"}) == (
        "on · from 1.2.0 · 2 projects · this Mac, Rob's iPhone")
    assert ff.summary(_flag()) == "on · every project"
    assert ff.summary(_flag(from_commit="abcdef1234", projects=[A])) == (
        "on · from commit abcdef1 · 1 project")


def _store(*flags):
    store = ff.empty_store()
    store["flags"] = list(flags)
    store["revision"] = 3
    return store


def test_section_has_no_clock_and_its_on_indices_point_into_projects():
    facts = {B: _fact(root=B, version="1.0.0"), A: _fact(root=A, version="2.0.0")}
    sec = ff.section(_store(_flag(key="x", from_version="1.5.0")), facts, A)
    assert [p["root"] for p in sec["projects"]] == [A, B]
    flag = sec["flags"][0]
    assert flag["on"] == [0]
    assert all(0 <= i < len(sec["projects"]) for i in flag["on"])
    assert flag["why"][1].startswith("before 1.5.0")
    assert sec["projects"][0]["head"] == SHA[:12]
    assert sec["own_root"] == A and sec["max_flags"] == ff.MAX_FLAGS
    text = json.dumps(sec)
    assert "generated_at" not in text and "checked_at" not in text
    assert ff.section(_store(_flag(key="x", from_version="1.5.0")), facts, A) == sec


def test_project_file_bytes_are_stable_and_carry_no_clock():
    facts = {A: _fact(root=A, version="1.0.0")}
    sec = ff.section(_store(_flag(key="x", location="a.py")), facts, A)
    first = ff.project_file(sec, A)
    assert first == ff.project_file(sec, A)
    body = json.loads(first)
    assert body["schema"] == 1 and body["generated_by"] == "Dark Army"
    assert body["root"] == A and body["version"] == "1.0.0"
    assert body["flags"][0]["on"] is True and body["flags"][0]["why"] == "on"
    assert b"generated_at" not in first


def test_project_file_for_a_project_the_section_does_not_hold_is_all_off():
    sec = ff.section(_store(_flag(key="x")), {A: _fact()}, A)
    body = json.loads(ff.project_file(sec, "/elsewhere"))
    assert body["flags"][0]["on"] is False


# -- the store ---------------------------------------------------------------------------

def test_a_missing_file_is_an_empty_available_store(tmp_path):
    store = ff.load(tmp_path / "nope.json")
    assert store["available"] and store["flags"] == []


def test_a_damaged_file_is_unavailable_and_save_refuses_to_overwrite(tmp_path):
    path = tmp_path / "f.json"
    path.write_text("{not json")
    store = ff.load(path)
    assert store["available"] is False and store["reason"]
    with pytest.raises(OSError):
        ff.save(path, store)
    assert path.read_text() == "{not json"


@pytest.mark.parametrize("text", ['[]', '{"flags": 3}', '{"flags": [1]}'])
def test_other_damaged_shapes_are_unavailable(tmp_path, text):
    path = tmp_path / "f.json"
    path.write_text(text)
    assert ff.load(path)["available"] is False


def test_unknown_keys_survive_a_load_and_save(tmp_path):
    path = tmp_path / "f.json"
    path.write_text(json.dumps({
        "schema": 1, "revision": 4, "future": {"a": 1},
        "flags": [{"key": "x", "enabled": True, "newer": [1, 2]}]}))
    store = ff.load(path)
    assert store["flags"][0]["projects"] == []  # defaulted on read
    ff.save(path, store)
    data = json.loads(path.read_text())
    assert data["future"] == {"a": 1} and data["revision"] == 4
    assert data["flags"][0]["newer"] == [1, 2]
    assert oct(path.stat().st_mode & 0o777) == "0o600"


# -- enabled() ---------------------------------------------------------------------------

def _publish(*flags, own=A):
    facts = {A: _fact(root=A), B: _fact(root=B)}
    ff.publish(ff.section(_store(*flags), facts, own))


def test_enabled_before_publish_is_false():
    assert ff.enabled("anything") is False


def test_enabled_honours_root_and_audience():
    _publish(_flag(key="here", projects=[A]),
             _flag(key="phone-only", audiences=["phone:dev1"]),
             _flag(key="off", enabled=False))
    assert ff.enabled("here") is True
    assert ff.enabled("here", root=B) is False
    assert ff.enabled("phone-only") is False
    assert ff.enabled("phone-only", audience="phone:dev1") is True
    assert ff.enabled("off") is False
    assert ff.enabled("unknown") is False
    assert ff.enabled("here", root="/nowhere") is False


def test_a_person_audience_never_matches_the_mac():
    _publish(_flag(key="p", audiences=["person:Ana"]))
    assert ff.enabled("p", audience="mac") is False


def test_nothing_here_spawns(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("spawned")
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)
    sec = ff.section(_store(_flag(key="x")), {A: _fact()}, A)
    ff.publish(sec)
    assert ff.enabled("x") is True
    assert ff.project_file(sec, A)
    assert ff.report(sec)["projects"][0]["flags"][0]["on"] is True
