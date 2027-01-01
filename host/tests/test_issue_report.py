"""`issue_report.py`: the bug-report template, the redaction, the labels, the
title rule and every `gh` argv (`docs/agent-issues.md`). Pure: plain strings."""
from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path

import pytest

from dark_army_daemon import issue_report as ir
from dark_army_daemon.paths import ISSUE_DRAFTS_DIR

REPO = Path(__file__).resolve().parents[2]
ROOT = "/work/proj"
HOME = "/Users/pat"
GH = "/opt/homebrew/bin/gh"


def _r(text, **kw):
    kw.setdefault("root", ROOT)
    kw.setdefault("home", HOME)
    kw.setdefault("known_secrets", ())
    return ir.redact(text, **kw)


# --- redaction, one rung at a time -------------------------------------------

def test_a_known_secret_is_removed_exactly():
    token = "desk-token-0123456789abcdef"
    out, n = _r("sent X-Bob-Token: %s to it" % token, known_secrets=[token, "short"])
    assert token not in out and n >= 1
    assert out.count(ir.SECRET_MARK) >= 1


def test_a_short_known_secret_is_left_alone():
    out, n = _r("the word hunter2 appears", known_secrets=["hunter2"])
    assert out == "the word hunter2 appears" and n == 0


def test_a_github_token_is_removed():
    out, n = _r("auth ghp_" + "a" * 36 + " done")
    assert out == "auth %s done" % ir.SECRET_MARK and n == 1
    out, n = _r("used phx_" + "a" * 43 + " to read")
    assert out == "used %s to read" % ir.SECRET_MARK and n == 1


def test_a_pem_block_is_removed():
    pem = ("-----BEGIN RSA PRIVATE KEY-----\nMIIabc\nxyz\n"
           "-----END RSA PRIVATE KEY-----")
    out, n = _r("key:\n%s\nend" % pem)
    assert "MIIabc" not in out and n == 1


def test_an_environment_line_is_removed():
    out, n = _r("ran\nexport AWS_SECRET_ACCESS_KEY=abcd1234\nthen")
    assert out == "ran\n%s\nthen" % ir.ENV_MARK and n == 1


def test_a_password_assignment_loses_its_value():
    out, n = _r("login with password=hunter2 failed")
    assert out == "login with password=%s failed" % ir.SECRET_MARK and n == 1


def test_a_url_loses_its_credentials():
    out, n = _r("fetch https://user:pw@example.com/x now")
    assert out == "fetch https://example.com/x now" and n == 1


def test_the_project_root_becomes_a_placeholder():
    out, n = _r("see %s/host/tests/x.py" % ROOT)
    assert out == "see <project>/host/tests/x.py" and n == 1


def test_a_path_in_the_home_folder_or_elsewhere_is_removed():
    out, n = _r("read ~/.dark-army/key then /Users/someone/elsewhere/a.txt")
    assert out == "read %s then %s" % (ir.OUTSIDE_MARK, ir.OUTSIDE_MARK) and n == 2


def test_ordinary_prose_and_relative_paths_are_untouched():
    text = ("host/tests/test_x.py::test_y fails: expected 3, got 4 after the "
            "private notes were read at about ~5 minutes. Basic idea: Basic "
            "configuration works, Basic Authentication is required, send "
            "Authorization: Basic <credentials> and retry\n"
            "docker run -u 1000:1000\nsort -u names\ngit add -u\n"
            "curl -u $USER:$PASS -dump --user-agent x\n"
            "curl -u <user>:<password> \n"
            "mytoken: a, notasecret: b, primaryKey: c, sortKey=d, "
            "pass: 12, passed=3")
    out, n = _r(text)
    assert out == text and n == 0


def test_joined_up_names_lose_their_values():
    text = ('clientSecret: a1 accessToken=b2 privateKey: c3\n'
            'secretAccessKey: d4 {"dbPassword": "e5"}\n'
            'githubApiKey=f6 accessTokens: g7 pwd=h8\n'
            'awsSecretAccessKey=i9 ClientSecret: j1 AWSSecretKey=k2 '
            'oauth2Token: l3\n'
            'clientSECRET: m1 accessTOKEN=m2 client2Secret: m3 privateKEY: m5\n'
            'pwd: token: m4\n'
            'password:\nclient_secret: n5\n'
            'password: "token: o6 p7"\n'
            '{\\"clientSecret\\":\\"q8 r\\\\\\"9\\",\\"n\\":1}\n'
            '{"token": "s\\"1 t2"}')
    assert _r(text) == (
        'clientSecret: [secret removed] accessToken=[secret removed] '
        'privateKey: [secret removed]\n'
        'secretAccessKey: [secret removed] {"dbPassword": [secret removed]}\n'
        'githubApiKey=[secret removed] accessTokens: [secret removed] '
        'pwd=[secret removed]\n'
        'awsSecretAccessKey=[secret removed] ClientSecret: [secret removed] '
        'AWSSecretKey=[secret removed] oauth2Token: [secret removed]\n'
        'clientSECRET: [secret removed] accessTOKEN=[secret removed] '
        'client2Secret: [secret removed] privateKEY: [secret removed]\n'
        'pwd: token: [secret removed]\n'
        'password:\nclient_secret: [secret removed]\n'
        'password: [secret removed]\n'
        '{\\"clientSecret\\":[secret removed],\\"n\\":1}\n'
        '{"token": [secret removed]}', 21)
    # Padding is no `name=value`, and a name hides no other field's value.
    out = _r('api_key: secret_Zm9vYmFyYmF6cXV4== x\n'
             'password=Hunter2Pwd== y\n'
             'password=Hunter2Pwd=\nnext line\n'
             'password=Hunter2Pwd= (old)\n'
             'password: hunter2-secret\n=====\n'
             'token="a\\" password="hunter2"\n'
             "password='C:\\' user=x token='hunter2'\n"
             'clientSECRET: (password: hunter2)\n'
             'clientSECRET: password= hunter2\n'
             '{\\"cmd\\":\\"login --password=Hunter2Pwd=\\"}\n'
             'password: `Hunter2Pwd=` password=Hunter2Pwd=. '
             '**password: Hunter2Pwd=** password=Hunter2Pwd=\\"')[0]
    assert not re.search("(?i)zm9v|hunter2", out) and "next line" in out


def test_a_curl_command_loses_only_its_credentials():
    spellings = [
        "-u alice:hunter2", "-u 'alice:hunter2'", '-u "alice:hunter2"',
        "--user=alice:hunter2", "--user alice:hunter2", "-ualice:hunter2",
        "-sSu alice:hunter2", "-u alice", "-u tok123456:",
        '-u alice:"pa ss"', '-u "alice":"hunter2"', '-u \\"alice:hunter2\\"',
        "-u alice:hun\\ter2", "-u \\\nalice:hunter2",
        '", "-u", "alice:hunter2"]', "-u [secret removed]:hunter2",
        "'-u' 'alice:hunter2'", '\\", \\"-u\\", \\"alice:hunter2\\"]',
        '"--user" "alice:hunter2"', '-u "alice:hun\\"ter2 tail"',
        "-u 'alice:hun'\\''ter2'", '-u alice:pre"fix hunter2"',
        '-u alice":hunter2"', "-u $'alice:hunter2'", '-u ""alice:hunter2',
        '-u "$U"":hunter2"', '-u password="hunter2 aa"',
        "-u alice:ghp_" + "a" * 36, "-u [secret removed]-tail9",
    ]
    text = "\n".join("curl %s https://x.example/p" % s for s in spellings)
    out, n = _r(text)
    assert not re.search("alice|hunter2|tok123456|pa ss|ter2|tail|aaaa| removed] r", out)
    # One each, and one more for the token an earlier rung took first.
    assert len(spellings) == 29 and n == 30
    assert out.count("https://x.example/p") == len(spellings)
    assert _r(out) == (out, 0)


def test_a_basic_credential_loses_only_its_value():
    text = ("Authorization: Basic dXNlcjpwYXNzd29yZA== then\n"
            "proxy-authorization: basic ab-cd_ef.gh here\n"
            '{"Authorization": "Basic dXNlcjpwYXNz"}\n'
            "curl sent Basic dXNlcjpwYXNzd29yZA== twice")
    out, n = _r(text)
    assert out == ("Authorization: Basic [secret removed] then\n"
                   "proxy-authorization: basic [secret removed] here\n"
                   '{"Authorization": "Basic [secret removed]"}\n'
                   "curl sent Basic [secret removed] twice")
    assert n == 4 and _r(out) == (out, 0)
    value = "dXNlcjpwYXNzd29yZA=="
    wrapped = ("`Basic V`\nAuthorization: `Basic ab-cd_ef`\nBasic `V` and "
               "**Basic V** or **Basic** V, Basic V! Basic V? Basic V| "
               "<code>Basic V</code> Basic V\u2026\n"
               'Authorization: Basic "V" then Authorization: Basic ab-cd!? '
               "<code>Authorization: Basic V</code>").replace("V", value)
    out, n = _r(wrapped)
    assert out == wrapped.replace(value, ir.SECRET_MARK).replace(
        "ab-cd_ef", ir.SECRET_MARK).replace("ab-cd", ir.SECRET_MARK)
    assert n == 13 and _r(out) == (out, 0)


def test_redaction_never_raises_on_odd_input():
    for odd in (None, 7, "", "\x00" * 10):
        out, n = ir.redact(odd, root=None, home=None, known_secrets=None)
        assert isinstance(out, str) and n >= 0


@pytest.mark.parametrize("text", [
    '{"token": "Zx9abcdEFGH1234ijkl"}', '{"password": "hunter2hunter2"}',
    '"api_key":"abcd1234"', "client_secret: s3cr3tvalue",
    "auth_token=s3cr3tvalue", "ANTHROPIC_API_KEY: sk-ant-xx",
])
def test_quoted_and_prefixed_keys_lose_their_values(text):
    out, n = _r(text)
    assert n == 1 and ir.SECRET_MARK in out
    for value in ("Zx9abcd", "hunter2", "abcd1234", "s3cr3t", "sk-ant-xx"):
        assert value not in out


@pytest.mark.parametrize("text", [
    "secret_key: abcdef", '"secret_key": "abcdef"', "private_key: abc",
    "see AWS_SECRET_ACCESS_KEY: abc here", "secrets: abc", "tokens=x",
    'password: "hunter2', "token: <abc>realsecret",
])
def test_suffixed_compound_and_unclosed_keys_lose_their_values(text):
    out, n = _r(text)
    assert n == 1 and ir.SECRET_MARK in out
    for value in ("abcdef", "abc", "=x", "hunter2", "realsecret"):
        if value in text and value not in ("abc", "=x"):
            assert value not in out
    assert "abc here" not in out


def test_a_bare_key_and_exact_placeholders_are_left_alone():
    for text in ('{"key": "value"}', "the key: lime", "token: <redacted>",
                 "token: [secret removed]"):
        assert _r(text) == (text, 0)


def test_a_long_dashed_run_redacts_in_linear_time():
    """Twice the text costs about twice the work (a pattern that backtracks
    costs three times and more). The quickest of three runs, in this thread's
    own processor time, so a slow or busy machine changes neither side."""
    import time

    def quickest(k):
        text = ("a-" * 4000 * k + " token=x " + "a-" * 4000 * k
                + " Basic " + "A" * 20000 * k + " basic" * 4000 * k
                + " curl -" + "v" * 20000 * k + " curl -u $A" * 4000 * k
                + " token_" * 4000 * k + "token_" * 4000 * k
                + "aToken_" * 4000 * k + " " + "aB" * 20000 * k
                + " " + "A" * 20000 * k + " " + "a1" * 9000 * k
                + " " + "token:" * 4000 * k
                + " token_a_b_c_d_e_f_g_h " * 2000 * k)
        runs = []
        for _ in range(3):
            start = time.thread_time()
            _out, n = _r(text)
            runs.append(time.thread_time() - start)
            assert n == 2
        return min(runs)

    assert quickest(2) < 2.8 * quickest(1)


def test_a_placeholder_value_is_not_counted_again():
    assert _r("token=[secret removed]") == ("token=[secret removed]", 0)
    assert _r("{token: [secret removed]}, x") == ("{token: [secret removed]}, x", 0)
    assert _r("token=[secret removed]hunter2") == ("token=[secret removed]", 1)
    assert _r('token: [secret removed]"hunter2 a" pwd=[secret removed]\'b\'c') == (
        "token: [secret removed] pwd=[secret removed]", 2)
    clean = ('{"token": [secret removed],"n":1} (`token: [secret removed]`) '
             '"pwd: [secret removed]" {\\"token\\": \\"<redacted>\\"}')
    assert _r(clean) == (clean, 0)


def test_paths_after_a_slash_scheme_or_in_other_prefixes_are_removed():
    out, n = ir.redact(
        "at file:///Users/bob/x/y.js:3 and /opt/secret/dir/z and /tmp/q "
        "and /Volumes/d/f and /home/u/f and a/tmp/relative",
        root="/Users/bob/proj", home="/Users/bob")
    assert n == 5 and "a/tmp/relative" in out
    for gone in ("/Users", "/opt/", "/tmp/q", "/Volumes", "/home/", "file://"):
        assert gone not in out


# --- the template ------------------------------------------------------------

def _fields(**over):
    base = {"title": "Button does nothing", "what_happened": "w", "what_you_wanted": "x",
            "how_to_reproduce": "1. press", "evidence": "line", "cost": "ten minutes",
            "severity": "P2", "found_by": "bc-verifier", "reproducible": True}
    base.update(over)
    return base


def test_the_body_has_the_six_headings_in_order_and_a_footer():
    body = ir.compose_body(_fields(), "- Project: p", "This run: $1.00.", 3)
    spots = [body.index(h) for h in ir.HEADINGS]
    assert spots == sorted(spots) and len(set(spots)) == 6
    assert body.rstrip().endswith(
        "Filed by Dark Army from an agent run; 3 things were removed before filing.")
    assert "- Project: p" in body and "This run: $1.00." in body


def test_the_body_stays_within_seven_thousand_characters_at_maximum_length():
    big = {k: "z" * lim for k, lim in ir.FIELD_LIMITS.items()}
    body = ir.compose_body(_fields(**big), "f" * 900, "c" * 900, 99)
    assert len(body) <= ir.MAX_BODY_CHARS
    assert all(h in body for h in ir.HEADINGS)


def test_evidence_is_clamped_to_forty_lines_and_cannot_close_its_fence():
    lines = "\n".join("line %d" % i for i in range(100)) + "\n```\nescape"
    cleaned = ir.clean_fields(_fields(evidence=lines))
    assert len(cleaned["evidence"].split("\n")) == ir.MAX_EVIDENCE_LINES
    body = ir.compose_body(_fields(evidence="a\n```\nb"), "", "", 0)
    assert body.count("```") == 2


def test_missing_required_fields_are_refused_in_words():
    out = ir.clean_fields({"title": "t"})
    assert "what happened" in out["refusal"] and "how to reproduce" in out["refusal"]
    assert ir.clean_fields(_fields())["refusal"] == ""


def test_unknown_severity_and_found_by_take_their_defaults():
    out = ir.clean_fields(_fields(severity="P9", found_by="a stranger"))
    assert out["severity"] == "P2" and out["found_by"] == "coordinator"


def test_a_prefix_the_agent_typed_is_dropped_once():
    assert ir.clean_fields(_fields(title="Bug: Button dead"))["title"] == "Button dead"


# --- labels ------------------------------------------------------------------

def test_labels_for_names_only_table_labels():
    assert ir.labels_for("P1", True) == ["P1: next", "agent-found", "agent-ready"]
    assert ir.labels_for("P3", False) == ["P3: later", "agent-found"]
    assert ir.labels_for("nonsense", False)[0] == "P2: soon"
    table = {name for name, _c, _d in ir.LABELS}
    assert set(ir.labels_for("P1", True)) <= table and len(ir.LABELS) == 5


# --- argv --------------------------------------------------------------------

def _draft():
    return str(ISSUE_DRAFTS_DIR / "issue-x.md")


def test_the_fixed_argv_builders_start_with_the_binary():
    assert ir.argv_repo_view(GH)[:3] == [GH, "repo", "view"]
    assert ir.argv_auth_status(GH) == [GH, "auth", "status"]
    assert ir.argv_label_list(GH)[:3] == [GH, "label", "list"]
    with pytest.raises(ValueError):
        ir.argv_auth_status("gh")


def test_issue_create_refuses_what_the_table_and_prefix_do_not_allow():
    ok = ir.argv_issue_create(GH, "Bug: it breaks", _draft(), ["P1: next"])
    assert ok[-2:] == ["--label", "P1: next"] and "--body-file" in ok
    for title in ("it breaks", "Bug: ", "Bug: a\nb", "Bug: " + "x" * 120):
        with pytest.raises(ValueError):
            ir.argv_issue_create(GH, title, _draft(), [])
    with pytest.raises(ValueError):
        ir.argv_issue_create(GH, "Bug: ok", _draft(), ["bug"])
    with pytest.raises(ValueError):
        ir.argv_issue_create(GH, "Bug: ok", "/tmp/body.md", [])
    with pytest.raises(ValueError):
        ir.argv_issue_create(GH, "Bug: ok", str(ISSUE_DRAFTS_DIR / ".." / "x"), [])


def test_label_create_only_for_table_labels():
    assert ir.argv_label_create(GH, "agent-found")[3] == "agent-found"
    with pytest.raises(ValueError):
        ir.argv_label_create(GH, "--force")


def test_search_words_are_plain_and_never_begin_with_a_dash():
    assert "button dead in:title" in ir.argv_issue_search(GH, "button dead")
    for bad in ("-x", "--repo foo", "a;b", "", "  "):
        with pytest.raises(ValueError):
            ir.argv_issue_search(GH, bad)


def test_no_argv_carries_repo_hostname_or_token():
    argvs = [ir.argv_repo_view(GH), ir.argv_auth_status(GH),
             ir.argv_issue_search(GH, "a b"), ir.argv_label_list(GH),
             ir.argv_label_create(GH, "agent-ready"),
             ir.argv_issue_create(GH, "Bug: x", _draft(), [])]
    flat = {w for argv in argvs for w in argv}
    assert not flat & {"--repo", "--hostname", "--with-token", "--force"}


# --- parsers -----------------------------------------------------------------

def test_parse_repo_reads_visibility_and_issues():
    got = ir.parse_repo(b'{"nameWithOwner":"a/b","visibility":"private",'
                        b'"hasIssuesEnabled":true,"url":"https://github.com/a/b"}')
    assert got == {"name": "a/b", "visibility": "PRIVATE", "issues_enabled": True,
                   "url": "https://github.com/a/b"}
    assert ir.parse_repo(b"not json") is None and ir.parse_repo(b"{}") is None


def test_parse_issue_list_skips_ragged_rows():
    rows = ir.parse_issue_list(
        b'[{"number":4,"title":"Bug: x","url":"u"},{"title":"no number"},7]')
    assert rows == [{"number": 4, "title": "Bug: x", "url": "u"}]


def test_parse_created_url_refuses_another_host_path_or_trailing_text():
    repo = "https://github.com/a/b"
    good = b"https://github.com/a/b/issues/12\n"
    assert ir.parse_created_url(good, repo) == (
        "https://github.com/a/b/issues/12", 12)
    assert ir.parse_created_url(b"https://evil.example/a/b/issues/12", repo) is None
    assert ir.parse_created_url(b"https://github.com/a/b/pull/12", repo) is None
    assert ir.parse_created_url(good + b"extra text", repo) is None
    assert ir.parse_created_url(good, "") is None


def test_line_for_gives_one_sentence_per_state():
    assert "#7" in ir.line_for("opened", 7)
    assert "#7" in ir.line_for("duplicate", 7)
    assert ir.line_for("failed", 0, "not signed in").startswith("Not opened")
    assert "Open as GitHub issue" in ir.line_for("held")
    assert ir.line_for("held", 0, "public repository — waiting") == (
        "public repository — waiting")
    assert ir.line_for("nonsense") == ""


# --- the title rule ------------------------------------------------------------

@pytest.mark.parametrize("a,b,expect", [
    ("Bug: the flaky timer test fails", "Bug: flaky timer test fails", True),
    ("Friction: gate 3 red", "Bug: gate 3 red", True),
    ("Button does nothing", "Totally unrelated paint job", False),
    ("gate 3 red", "gate 4 red", False),
    ("", "", True),
])
def test_similar_matches_a_table_of_pairs(a, b, expect):
    assert ir.similar(a, b) is expect


def test_title_rule_matches_loop_dedup():
    """Never copy loop.py's answer in: import its matcher and compare."""
    spec = importlib.util.spec_from_file_location(
        "ship_loop_parity", REPO / ".claude/skills/buildidea/loop.py")
    loop = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loop)
    table = [
        ("the flaky timer test fails", "flaky timer test fails"),
        ("Friction: gate 3 red", "Friction: gate 4 red"),
        ("Scout: map the board", "map the board"),
        # The one prefix the two copies once disagreed on: a bug report's
        # title against a friction title naming the same defect.
        ("Bug: the board", "Friction: the board"),
        ("Bug: gate 3 red", "gate 3 red"),
        ("Button does nothing", "Totally unrelated paint job"),
        ("the cap of 2 reports", "cap of 2 reports"),
        ("ab cd", "ef gh"),
    ]
    for a, b in table:
        assert ir.similar(a, b) == loop.similar(a, b), (a, b)
        assert ir.normalise_title(a) == loop.normalise(a), a


# --- the module is pure --------------------------------------------------------

def test_issue_report_imports_only_the_standard_library_and_paths():
    tree = ast.parse((REPO / "host/dark_army_daemon/issue_report.py").read_text())
    stdlib = {"__future__", "base64", "json", "os", "re", "typing"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert {a.name.split(".")[0] for a in node.names} <= stdlib
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                assert node.module == "paths"
            else:
                assert node.module.split(".")[0] in stdlib


# --- the crew's instructions ----------------------------------------------------

def _phase_67(text: str) -> str:
    start = text.index("### Phase 6.7")
    nxt = re.search(r"\n### ", text[start + 5:])
    return text[start:start + 5 + nxt.start()] if nxt else text[start:]


def test_workflow_routes_baseline_defects_to_the_issue_tool():
    own = (REPO / ".claude/skills/buildidea/references/implement.md").read_text()
    pack = (REPO / "host/dark_army_menubar/agent_pack/template/.claude/skills/"
            "buildidea/references/implement.md").read_text()
    assert "dark_army_report_issue" in _phase_67(own)
    assert "dark_army_report_issue" in _phase_67(pack) or \
        "dark_army_report_issue" in pack
    for brief in (
            REPO / ".claude/agents/bc-bug-auditor.md",
            REPO / "host/dark_army_menubar/agent_pack/template/.claude/agents/"
                   "{{P}}-bug-auditor.md"):
        text = brief.read_text()
        assert text.count("BASELINE:") >= 2, brief
        out = text[text.index("## Output"):]
        assert "BASELINE:" in out, brief
