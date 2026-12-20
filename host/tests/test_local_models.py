# host/tests/test_local_models.py
"""Everything about Ollama that needs no daemon (`docs/local-model.md`).

Pure: the readings come from injected bodies, and `probe()` with no injected
fetch reads nothing under pytest, so the real Ollama running on this machine
can never colour a result."""

import pytest

from dark_army_daemon import dispatch
from dark_army_daemon import local_models as lm
from dark_army_daemon import pricing

TAGS = {"models": [
    {"name": "qwen3.6:27b", "size": 19097542608,
     "capabilities": ["completion", "vision", "tools", "thinking"],
     "details": {"family": "qwen"}},
    {"name": "tiny:1b", "size": 1000, "capabilities": ["completion"]},
    {"name": "nocaps:7b", "size": 5000},
]}
PS = {"models": [{"name": "qwen3.6:27b", "size": 19097542608,
                  "size_vram": 19097542608, "context_length": 32768,
                  "expires_at": "2026-12-19T16:21:08+01:00"}]}
VERSION = {"version": "0.40.24"}


def _up(ps=PS, tags=TAGS):
    return lm.parse_reading(VERSION, tags, ps)


# --- the reading -------------------------------------------------------------


def test_parse_reading_offers_only_models_that_can_use_tools():
    reading = _up()
    assert reading["up"] is True
    assert reading["version"] == "0.40.24"
    names = [m["name"] for m in reading["models"]]
    assert names == ["qwen3.6:27b", "nocaps:7b"]


def test_a_model_without_a_capabilities_key_is_offered():
    assert "nocaps:7b" in [m["name"] for m in _up()["models"]]


def test_parse_reading_reads_the_loaded_model_and_its_memory():
    loaded = _up()["loaded"]
    assert loaded == [{"name": "qwen3.6:27b", "size_bytes": 19097542608,
                       "vram_bytes": 19097542608, "context_length": 32768,
                       "expires_at": "2026-12-19T16:21:08+01:00"}]


def test_parse_reading_tolerates_a_ps_without_context_length():
    ps = {"models": [{"name": "qwen3.6:27b", "size": 5, "size_vram": 4}]}
    assert _up(ps)["loaded"][0]["context_length"] == 0


def test_parse_reading_with_nothing_loaded():
    assert _up({"models": []})["loaded"] == []


@pytest.mark.parametrize("version,tags,ps", [
    (None, None, None), ({}, None, None), ("junk", [], 3)])
def test_a_missing_or_ragged_reading_is_down_never_a_crash(version, tags, ps):
    reading = lm.parse_reading(version, tags, ps)
    assert reading["up"] is False
    assert reading["models"] == [] and reading["loaded"] == []


def test_probe_with_no_injected_fetch_reads_nothing_under_pytest():
    assert lm.probe()["up"] is False


def test_probe_uses_an_injected_fetch_for_the_three_paths():
    seen = []

    def fetch(path):
        seen.append(path)
        return {"/api/version": VERSION, "/api/tags": TAGS,
                "/api/ps": PS}[path]

    reading = lm.probe(fetch)
    assert seen == ["/api/version", "/api/tags", "/api/ps"]
    assert reading["up"] is True


def test_a_raising_fetch_is_down():
    def fetch(path):
        raise OSError("refused")
    assert lm.probe(fetch)["up"] is False


# --- which model ids are local ----------------------------------------------


@pytest.mark.parametrize("model_id", ["qwen3.6:27b", "library/llama3:8b"])
def test_a_tag_is_a_local_model_id(model_id):
    assert lm.is_local_model_id(model_id) is True


@pytest.mark.parametrize("model_id", [
    "claude-opus-5-5", "claude-sonnet-5[1m]", "us.anthropic.claude-x:0",
    "opus", "-x:1", "", None, "Claude-Haiku:1"])
def test_a_claude_id_is_not_local(model_id):
    assert lm.is_local_model_id(model_id) is False


# --- the launch lead ---------------------------------------------------------


def test_env_pairs_exact():
    assert lm.env_pairs("qwen3.6:27b") == [
        "ANTHROPIC_BASE_URL=http://127.0.0.1:11434",
        "ANTHROPIC_AUTH_TOKEN=ollama",
        "ANTHROPIC_API_KEY=",
        "ANTHROPIC_MODEL=qwen3.6:27b",
        "ANTHROPIC_DEFAULT_OPUS_MODEL=qwen3.6:27b",
        "ANTHROPIC_DEFAULT_SONNET_MODEL=qwen3.6:27b",
        "ANTHROPIC_DEFAULT_HAIKU_MODEL=qwen3.6:27b",
        "CLAUDE_CODE_SUBAGENT_MODEL=qwen3.6:27b"]


def test_the_ollama_address_is_a_loopback_constant():
    assert lm.OLLAMA_URL == "http://127.0.0.1:11434"


def test_helper_argv_swaps_the_model_and_drops_effort():
    from dark_army_daemon import card_epics, card_prepare, card_priority
    from dark_army_daemon import session_title
    tag = "qwen3.6:27b"
    for argv in (
            session_title.argv("/bin/claude", "name this", 0),
            card_priority.argv("/bin/claude", title="t", summary="s",
                               project="p"),
            card_epics.argv("/bin/claude", "group"),
            card_prepare.argv("/bin/claude", effort="high", title="t",
                              summary="s", tool="claude", project="p",
                              roster=[], roots=[], candidates=[],
                              attachments=[], idea="", brief="", brief_name="",
                              brief_description="", brief_path="")):
        out = lm.helper_argv(argv, tag)
        assert out[:1 + len(lm.env_pairs(tag))] == [
            "/usr/bin/env", *lm.env_pairs(tag)]
        rest = out[1 + len(lm.env_pairs(tag)):]
        assert "--effort" not in rest
        i = rest.index("--model")
        assert rest[i + 1] == tag
        # nothing else moved: the original with the model swapped and any
        # effort pair removed
        wanted = list(argv)
        j = wanted.index("--model")
        wanted[j + 1] = tag
        if "--effort" in wanted:
            k = wanted.index("--effort")
            del wanted[k:k + 2]
        assert rest == wanted


def test_helper_argv_without_a_model_pair_adds_one_after_the_executable():
    out = lm.helper_argv(["/bin/claude", "-p", "x"], "a:1")
    rest = out[1 + len(lm.env_pairs("a:1")):]
    assert rest == ["/bin/claude", "--model", "a:1", "-p", "x"]


# --- the speed test ----------------------------------------------------------


def test_parse_speed_from_a_native_generate_body():
    body = {"load_duration": 6_000_000_000, "prompt_eval_duration":
            400_000_000, "eval_count": 100, "eval_duration": 2_000_000_000}
    out = lm.parse_speed(body)
    assert out["ok"] is True
    assert out["tok_s"] == 50.0
    assert out["ttft_ms"] == 6400


def test_parse_speed_without_eval_duration_does_not_divide_by_zero():
    out = lm.parse_speed({"eval_count": 10})
    assert out["ok"] is False
    assert out["tok_s"] == 0


def test_parse_speed_of_nothing():
    assert lm.parse_speed(None)["ok"] is False


# --- money -------------------------------------------------------------------


def test_saved_usd_is_the_reference_models_list_price():
    assert lm.saved_usd(1_000_000, 100_000) == pricing.cost_usd(
        lm.REFERENCE_MODEL, input_tokens=1_000_000, output_tokens=100_000)
    assert lm.saved_usd(0, 0) == 0.0


# --- the section the clients draw -------------------------------------------

NOW = 1_800_000_000.0
FIG = {"today": {"sessions": 2, "tokens_in": 1000, "tokens_out": 500,
                 "tok_s": 30.0, "saved_usd": 0.1},
       "month": {"sessions": 5}}


def test_compose_up_says_model_and_memory():
    section = lm.compose_section(_up(), FIG, {}, ["qwen3.6:27b"], NOW)
    assert section["state"] == "up"
    assert "Ollama 0.40.24 is running" in section["headline"]
    assert "qwen3.6:27b loaded" in section["headline"]
    assert "GB in memory" in section["headline"]
    assert section["context_warning"] == ""
    assert section["terminal_supported"] is True
    assert section["today"]["sessions"] == 2
    assert section["month"]["sessions"] == 5


def test_compose_down_is_plain_words():
    section = lm.compose_section(lm.unavailable(), FIG, {}, ["qwen3.6:27b"],
                                 NOW)
    assert section["state"] == "down"
    assert section["headline"] == (
        "Ollama is not running on this Mac. Open the Ollama app to use the "
        "local model.")
    assert section["models"] == ["qwen3.6:27b"]


def test_compose_no_model():
    reading = lm.parse_reading(VERSION, {"models": []}, {"models": []})
    section = lm.compose_section(reading, {}, {}, [], NOW)
    assert section["state"] == "no_model"
    assert section["headline"] == (
        "Ollama is running but no model that can use tools is installed.")


def test_compose_warns_on_a_short_context():
    ps = {"models": [{"name": "qwen3.6:27b", "size": 1, "size_vram": 1,
                      "context_length": 4096}]}
    section = lm.compose_section(_up(ps), {}, {}, [], NOW)
    assert section["context_warning"] == (
        "Ollama is giving the model a short memory (4096 tokens). Claude Code "
        "needs at least 32,768: set OLLAMA_CONTEXT_LENGTH to 65536 and "
        "restart Ollama.")


def test_compose_carries_the_caveat_and_a_speed_result():
    speed = {"ok": True, "tok_s": 41.0, "ttft_ms": 900, "at": NOW - 5,
             "model": "qwen3.6:27b"}
    section = lm.compose_section(_up(), {}, speed, ["qwen3.6:27b"], NOW)
    assert "much weaker than Claude" in section["caveat"]
    assert section["speed_test"]["tok_s"] == 41.0
    assert section["speed_test"]["ttft_ms"] == 900


def test_the_section_never_carries_a_url_or_path():
    import json
    blob = json.dumps(lm.compose_section(_up(), FIG, {}, [], NOW))
    assert "127.0.0.1" not in blob and "11434" not in blob


def test_dispatch_and_local_models_agree_on_the_tag_shape():
    assert dispatch.LOCAL_TAG_RE is lm.LOCAL_TAG_RE
