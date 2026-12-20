"""Everything Dark Army knows about the local model: Ollama on this Mac.

A *local* session is Claude Code pointed at Ollama's Anthropic-compatible
`/v1/messages`, so it keeps every tool, hook and permission prompt and spends
no Claude tokens (`docs/local-model.md`). This module holds the constants that
make that so, the pure parsers for what Ollama reports and the words the two
clients draw. The address below is a **constant in code**, never a preference
and never a payload: a request can name a model tag, never a place to send
the conversation.

Pure where it can be. `probe` and `speed_test` do the only I/O, both with a
short timeout, both on an executor, and **under pytest both read nothing**
unless a test injects `fetch` (`paths._home`'s precedent): Ollama is running on
the machine the suite runs on, and a real answer must never colour a result.
"""

import json
import logging
import os
import re
import sys
import urllib.request
from typing import Callable, Optional

from . import pricing

logger = logging.getLogger(__name__)

#: Ollama on this Mac. Loopback only, the one place this address is written.
OLLAMA_URL = "http://127.0.0.1:11434"

PROBE_TIMEOUT_SECONDS = 1.5
PROBE_INTERVAL_SECONDS = 15.0
#: A cold 18.8 GB model takes tens of seconds to load; the helpers' own
#: 45-90 s timeouts would fail them, so a local helper gets this instead.
HELPER_TIMEOUT_SECONDS = 180
SPEED_TEST_TIMEOUT_SECONDS = 240
#: Claude Code's system prompt is tens of thousands of tokens; a window below
#: this truncates it silently and the session talks nonsense.
MIN_CONTEXT_TOKENS = 32768

#: What a local session's savings are priced at. A list price, never spend.
REFERENCE_MODEL = "claude-sonnet-5-5"
REFERENCE_LABEL = "Claude Sonnet's list price"

CAVEAT = ("Runs on this Mac through Ollama: free and private, but much weaker "
          "than Claude on long, many-step work, and slower.")

#: What Lead Agents' + suggests, strongest first (`docs/local-model.md`,
#: *Lead Agents on the local model*), then the first tag Ollama lists.
#: The "first tag reporting the tools capability" rung collapses into "first
#: listed": `parse_reading` drops every model whose capabilities omit `tools`.
#: Benchmarked 2026-12-20 on this Mac (trimmed Support launch, real tasks):
#: qwen3.8 answered fastest; muse-glimmer-1.5 matched it on raw speed but was
#: slower end to end; gemma4 slower again. qwen3.6 was removed as superseded.
RECOMMENDED_TAGS = ("qwen3.8:27b", "muse-glimmer-1.5:latest", "gemma4:31b")


def suggest_tag(listed, chosen="") -> str:
    """The tag Lead Agents' local conversation runs on. Pure: a
    well-formed `chosen` that is listed, else the first of `RECOMMENDED_TAGS`
    listed, else the first listed, else `""`. Exact string equality only."""
    tags = [str(t) for t in listed or []]
    chosen = str(chosen or "")
    if chosen and LOCAL_TAG_RE.fullmatch(chosen) and chosen in tags:
        return chosen
    for tag in RECOMMENDED_TAGS:
        if tag in tags:
            return tag
    return tags[0] if tags else ""


def mission_offer(enabled, listed, known, chosen) -> dict:
    """What Comm's + shows about the local choice. Pure, and holds no URL,
    path or key: `offered` only while the switch is on and Ollama lists a
    model; `suggested` is the model Settings shows while none is picked."""
    model = suggest_tag(listed, chosen)
    return {"offered": bool(enabled and listed and model),
            "model": model,
            "label": f"Local \u00b7 {model}" if model else "",
            "suggested": suggest_tag(listed or known),
            "caveat": CAVEAT}


#: A local tag: segments start with a letter or digit, one optional `/`
#: namespace, one optional `:tag`, at most 100 characters. No leading `-`
#: (a flag), no `..`, no space, nothing a shell or a parser would read.
_SEG = r"[A-Za-z0-9][A-Za-z0-9._-]*"
LOCAL_TAG_RE = re.compile(
    r"\A(?=.{1,100}\Z)" + _SEG + "(?:/" + _SEG + ")?(?::" + _SEG + r")?\Z")


def is_local_model_id(model_id) -> bool:
    """Whether a status line's `model.id` names a model Ollama serves: not a
    Claude name (any case), carrying a `:tag`, and of the strict shape. Ollama
    always reports `name:tag` and Dark Army always launches with the full tag,
    so a Claude id (`claude-opus-5-5`, `claude-sonnet-5[1m]`,
    `us.anthropic.claude-x:0`) and an alias (`opus`) never match."""
    if not isinstance(model_id, str):
        return False
    text = model_id.strip()
    if not text or "claude" in text.lower() or ":" not in text:
        return False
    return LOCAL_TAG_RE.fullmatch(text) is not None


def env_pairs(tag: str) -> list:
    """The `KEY=value` words that lead a local launch (`dispatch.local_argv`).

    The four model variables matter: the pack writes `model:` into every agent
    brief and Claude Code makes its own small-model calls, and any Claude
    model name sent to Ollama is a 404. `ANTHROPIC_API_KEY` is empty and the
    token is Ollama's documented `ollama`, or interactive Claude Code asks
    whether to use an API key. `ANTHROPIC_MODEL` names the main model
    outright: without it Claude Code takes the default Opus alias and reports
    the model as `<tag>[1m]`, a one-million-token window no local model has,
    which skews its compaction (measured on claude 2.1.352). Read off claude
    2.1.352's own variable names."""
    tag = str(tag)
    return [
        f"ANTHROPIC_BASE_URL={OLLAMA_URL}",
        "ANTHROPIC_AUTH_TOKEN=ollama",
        "ANTHROPIC_API_KEY=",
        f"ANTHROPIC_MODEL={tag}",
        f"ANTHROPIC_DEFAULT_OPUS_MODEL={tag}",
        f"ANTHROPIC_DEFAULT_SONNET_MODEL={tag}",
        f"ANTHROPIC_DEFAULT_HAIKU_MODEL={tag}",
        f"CLAUDE_CODE_SUBAGENT_MODEL={tag}",
    ]


def helper_argv(argv, tag: str) -> list:
    """A helper's `claude -p` argv on the local model: the value after
    `--model` swapped for `tag` (added after the executable when absent), any
    `--effort` pair dropped (Ollama has no effort levels), the environment
    lead in front. Nothing else moves."""
    out = [str(a) for a in argv]
    if "--effort" in out:
        i = out.index("--effort")
        del out[i:i + 2]
    if "--model" in out and out.index("--model") + 1 < len(out):
        out[out.index("--model") + 1] = str(tag)
    elif out:
        out[1:1] = ["--model", str(tag)]
    return ["/usr/bin/env", *env_pairs(tag), *out]


# --- reading Ollama -----------------------------------------------------------


def unavailable() -> dict:
    """The reading of an Ollama that cannot be reached."""
    return {"up": False, "version": "", "models": [], "loaded": []}


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _int(value) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def parse_reading(version, tags, ps) -> dict:
    """`{"up", "version", "models", "loaded"}` out of the bodies of
    `/api/version`, `/api/tags` and `/api/ps`. Pure and tolerant: anything
    that is not the expected shape reads as an Ollama that is down, and a
    model is offered only when its `capabilities` list `tools` (or it says
    nothing about capabilities at all)."""
    ver = str(_dict(version).get("version") or "").strip()
    if not ver:
        return unavailable()
    models = []
    for item in _dict(tags).get("models") or []:
        item = _dict(item)
        name = str(item.get("name") or "").strip()
        if not name or LOCAL_TAG_RE.fullmatch(name) is None:
            continue
        caps = item.get("capabilities")
        if isinstance(caps, list) and "tools" not in caps:
            continue
        models.append({"name": name, "size_bytes": _int(item.get("size")),
                       "tools": True})
    loaded = []
    for item in _dict(ps).get("models") or []:
        item = _dict(item)
        name = str(item.get("name") or "").strip()
        if not name or LOCAL_TAG_RE.fullmatch(name) is None:
            continue
        loaded.append({
            "name": name,
            "size_bytes": _int(item.get("size")),
            "vram_bytes": _int(item.get("size_vram")),
            "expires_at": str(item.get("expires_at") or ""),
            "context_length": _int(item.get("context_length")),
        })
    return {"up": True, "version": ver, "models": models, "loaded": loaded}


def _under_pytest() -> bool:
    return "pytest" in sys.modules or bool(os.environ.get("PYTEST_CURRENT_TEST"))


def _http(path: str, body: Optional[dict] = None,
          timeout: float = PROBE_TIMEOUT_SECONDS) -> Optional[dict]:
    """One request to Ollama, the parsed JSON body or None. Blocking; the
    caller runs it on an executor. Reads nothing under pytest."""
    if _under_pytest():
        return None
    try:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            OLLAMA_URL + path, data=data,
            headers={"Content-Type": "application/json"} if data else {})
        # No proxy: Ollama is on this Mac's loopback.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=timeout) as reply:
            parsed = json.loads(reply.read().decode("utf-8", "replace"))
        return parsed if isinstance(parsed, dict) else None
    except (OSError, ValueError):
        return None


def probe(fetch: Optional[Callable] = None) -> dict:
    """Ask Ollama whether it is up, which models it has and which is loaded.
    Blocking (three GETs, each with `PROBE_TIMEOUT_SECONDS`); executor only.
    `fetch(path) -> dict | None` is the test seam. Never raises."""
    get = fetch or (lambda path: _http(path))
    try:
        version = get("/api/version")
        if not version:
            return unavailable()
        return parse_reading(version, get("/api/tags"), get("/api/ps"))
    except Exception:
        logger.debug("ollama probe failed", exc_info=True)
        return unavailable()


# --- the speed test -----------------------------------------------------------

SPEED_PROMPT = "Count from one to twenty in words, separated by commas."


def parse_speed(body) -> dict:
    """`{"ok", "tok_s", "ttft_ms", "tokens"}` out of a native `/api/generate`
    answer: tokens per second from `eval_count / eval_duration`, the time to
    the first word as `load_duration + prompt_eval_duration` (both nanoseconds).
    A body without an `eval_duration` is `ok: False`, never a division."""
    body = _dict(body)
    count = _int(body.get("eval_count"))
    took = _int(body.get("eval_duration"))
    if count <= 0 or took <= 0:
        return {"ok": False, "tok_s": 0, "ttft_ms": 0, "tokens": count}
    first = _int(body.get("load_duration")) + _int(
        body.get("prompt_eval_duration"))
    return {"ok": True, "tok_s": round(count / (took / 1e9), 1),
            "ttft_ms": int(round(first / 1e6)), "tokens": count}


def speed_test(tag: str, fetch: Optional[Callable] = None) -> dict:
    """Run the speed test against `tag`: one short generation, streaming off,
    thinking off. Blocking (up to `SPEED_TEST_TIMEOUT_SECONDS`); executor only.
    Never raises; a miss is `ok: False`."""
    body = {"model": str(tag), "prompt": SPEED_PROMPT, "stream": False,
            "think": False, "options": {"num_predict": 128},
            "keep_alive": "5m"}
    try:
        if fetch is not None:
            reply = fetch("/api/generate", body)
        else:
            reply = _http("/api/generate", body, SPEED_TEST_TIMEOUT_SECONDS)
    except Exception:
        logger.debug("ollama speed test failed", exc_info=True)
        reply = None
    return parse_speed(reply)


# --- money ----------------------------------------------------------------------


def saved_usd(input_tokens: int, output_tokens: int) -> float:
    """What the same tokens would cost at the reference Claude model's list
    price. Labelled "about $X at Claude Sonnet's list price", never summed
    into measured spend."""
    cost = pricing.cost_usd(REFERENCE_MODEL, input_tokens=max(0, input_tokens),
                            output_tokens=max(0, output_tokens))
    return float(cost or 0.0)


# --- the words the clients draw -------------------------------------------------


def _gb(n: int) -> str:
    return f"{n / (1024 ** 3):.1f} GB"


def _tokens(n) -> str:
    n = int(n or 0)
    if n < 1000:
        return str(n)
    k = n / 1000
    return f"{round(k)}k" if k >= 10 else f"{round(k, 1):g}k"


def _block_words(label: str, block: dict) -> str:
    sessions = int(block.get("sessions") or 0)
    helpers = int(block.get("helper_calls") or 0)
    if not sessions and not helpers:
        return f"{label}: nothing ran on the local model"
    parts = [f"{sessions} session{'s' if sessions != 1 else ''}"]
    if helpers:
        parts.append(f"{helpers} helper call{'s' if helpers != 1 else ''}")
    parts.append(f"{_tokens(block.get('tokens_in'))} in / "
                 f"{_tokens(block.get('tokens_out'))} out")
    if block.get("tok_s"):
        parts.append(f"{block['tok_s']:g} tok/s (incl. reading)")
    if block.get("run_minutes"):
        parts.append(f"{block['run_minutes']:g} min a run")
    parts.append(f"{int(block.get('finished') or 0)} finished, "
                 f"{int(block.get('errored') or 0)} with errors")
    parts.append(f"saved about ${float(block.get('saved_usd') or 0):.2f} "
                 f"at {REFERENCE_LABEL}")
    return f"{label}: " + " · ".join(parts)


def compose_section(reading: dict, figures: dict, speed: dict, known,
                    now: float) -> dict:
    """The `local_model` section of `/api/state`, every word included: the
    clients draw it and compute nothing. Pure. No path, URL, key or prompt
    rides it (the sealed doors carry it too)."""
    reading = reading if isinstance(reading, dict) else unavailable()
    figures = figures if isinstance(figures, dict) else {}
    speed = speed if isinstance(speed, dict) else {}
    models = [m["name"] for m in reading.get("models") or []]
    loaded = list(reading.get("loaded") or [])
    warning = ""
    if not reading.get("up"):
        state = "down"
        headline = ("Ollama is not running on this Mac. Open the Ollama app "
                    "to use the local model.")
        models = [str(k) for k in (known or [])]
    elif not models:
        state = "no_model"
        headline = ("Ollama is running but no model that can use tools is "
                    "installed.")
    else:
        state = "up"
        headline = f"Ollama {reading.get('version')} is running"
        if loaded:
            first = loaded[0]
            memory = int(first.get("vram_bytes") or first.get("size_bytes")
                         or 0)
            headline += f" \u00b7 {first['name']} loaded"
            if memory:
                headline += f" \u00b7 {_gb(memory)} in memory"
        else:
            headline += " \u00b7 no model loaded yet (it loads on first use)"
    for item in loaded:
        length = int(item.get("context_length") or 0)
        if 0 < length < MIN_CONTEXT_TOKENS:
            warning = (f"Ollama is giving the model a short memory "
                       f"({length} tokens). Claude Code needs at least "
                       f"{MIN_CONTEXT_TOKENS:,}: set OLLAMA_CONTEXT_LENGTH to "
                       f"65536 and restart Ollama.")
            break
    today = dict(_dict(figures.get("today")))
    month = dict(_dict(figures.get("month")))
    today["words"] = _block_words("Today", today)
    month["words"] = _block_words("Last 30 days", month)
    memory_words = ""
    if loaded:
        memory_words = _gb(int(loaded[0].get("vram_bytes")
                               or loaded[0].get("size_bytes") or 0))
    shown_speed = {"ran": False, "running": bool(speed.get("running")),
                   "words": ("Measuring\u2026" if speed.get("running")
                             else "Not measured yet")}
    if speed.get("at"):
        if speed.get("ok"):
            shown_speed = {
                "ran": True, "running": bool(speed.get("running")),
                "ok": True, "tok_s": speed.get("tok_s", 0),
                "ttft_ms": speed.get("ttft_ms", 0),
                "model": str(speed.get("model") or ""),
                "at": float(speed.get("at") or 0),
                "words": (f"{speed.get('tok_s', 0):g} tok/s \u00b7 first word "
                          f"in {int(speed.get('ttft_ms', 0)) / 1000:.1f} s")}
        else:
            shown_speed = {
                "ran": True, "running": bool(speed.get("running")),
                "ok": False, "tok_s": 0, "ttft_ms": 0,
                "model": str(speed.get("model") or ""),
                "at": float(speed.get("at") or 0),
                "words": "The last speed test did not finish"}
    return {
        "state": state,
        "headline": headline,
        "version": str(reading.get("version") or ""),
        "models": models,
        "loaded": [{"name": i["name"], "context_length": i["context_length"]}
                   for i in loaded],
        "memory_words": memory_words,
        "context_warning": warning,
        "caveat": CAVEAT,
        "savings_note": f"about, at {REFERENCE_LABEL}",
        "today": today,
        "month": month,
        "speed_test": shown_speed,
        "terminal_supported": True,
    }
