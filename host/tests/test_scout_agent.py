"""Scout: what is fetched and read, his rules, his day and his one verb
(`docs/scout-agent.md`)."""
import json
import os
import socket
import stat
import time

import pytest

from dark_army_daemon import (card_source, channel_server, chief, daemon_board, devices,
                              paths, scout_agent, scout_sources, scouting)
from dark_army_daemon.api_server import ApiServer
from tests.test_mission_control import (  # noqa: F401 - fixtures
    _close_all, _enrol, _real_spawn, checkout, daemon)
from tests.test_scouting_api import setup  # noqa: F401 - fixture

NOW = time.time()


@pytest.fixture(autouse=True)
def record(tmp_path, monkeypatch):
    path = tmp_path / "scout-agent.json"
    monkeypatch.setattr(paths, "SCOUT_AGENT_PATH", path)
    return path


# --- the fetch ---------------------------------------------------------------


def _resolves(monkeypatch, *addresses):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, 443))
        for a in addresses])


@pytest.mark.parametrize("addresses", [
    ("127.0.0.1",), ("10.0.0.4",), ("169.254.169.254",), ("::1",),
    ("::ffff:127.0.0.1",), ("64:ff9b::7f00:1",), ("::7f00:1",), ("100.64.0.1",), ("1.1.1.1", "192.168.1.1")])
def test_a_host_with_any_private_address_is_refused(monkeypatch, addresses):
    _resolves(monkeypatch, *addresses)
    monkeypatch.setattr(socket, "create_connection",
                        lambda *a, **k: pytest.fail("connected"))
    with pytest.raises(scout_sources.Unreadable, match="public"):
        scout_sources.fetch("https://example.com/feed")


@pytest.mark.parametrize("url", [
    "http://example.com/", "https://example.com:8443/", "file:///etc/passwd",
    "https://user:pw@example.com/", "https://localhost/"])
def test_only_ordinary_https_is_fetched(monkeypatch, url):
    monkeypatch.setattr(socket, "create_connection",
                        lambda *a, **k: pytest.fail("connected"))
    with pytest.raises(scout_sources.Unreadable):
        scout_sources.fetch(url)


class _Reply:
    def __init__(self, status, body=b"", location=""):
        self.status, self._body, self._location = status, body, location

    def getheader(self, _name):
        return self._location

    def read1(self, n):
        out, self._body = self._body[:n], self._body[n:]
        return out


def _serve(monkeypatch, *replies):
    left, asked = list(replies), []

    class Conn:
        def __init__(self, host, address):
            asked.append((host, address))

        def request(self, *a, **k):
            asked[-1] += (a[1], k["headers"])

        def getresponse(self):
            return left.pop(0)

        def close(self):
            pass

        def cut(self):
            pass

    monkeypatch.setattr(scout_sources, "_Pinned", Conn)
    return asked


def test_a_redirect_is_checked_again_and_the_checked_address_is_used(
        monkeypatch):
    table = {"a.example": "1.1.1.1", "b.example": "10.0.0.1"}
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **k: [
        (socket.AF_INET, 1, 6, "", (table[host], 443))])
    asked = _serve(monkeypatch, _Reply(302, location="https://b.example/x"))
    with pytest.raises(scout_sources.Unreadable, match="public"):
        scout_sources.fetch("https://a.example/f?q=1")
    assert [a[:3] for a in asked] == [("a.example", "1.1.1.1", "/f?q=1")]
    assert "dark" not in json.dumps(asked[0][3]).lower()


def test_a_page_that_is_too_large_is_dropped(monkeypatch):
    _resolves(monkeypatch, "1.1.1.1")
    monkeypatch.setattr(scout_sources, "MAX_BYTES", 10)
    _serve(monkeypatch, _Reply(200, b"x" * 50))
    with pytest.raises(scout_sources.Unreadable, match="large"):
        scout_sources.fetch("https://a.example/")


# --- feeds and pages -----------------------------------------------------------

ATOM = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<title>F</title><entry><title>Old</title><link href="/old"/>
<updated>2020-01-01T00:00:00Z</updated></entry>
<entry><title>&lt;b&gt;New&lt;/b&gt; one</title>
<link rel="alternate" href="https://a.example/new#top"/>
<published>%s</published><summary>Hi &amp; bye</summary></entry>
<entry><title>Bad</title><link href="javascript:alert(1)"/></entry></feed>"""


def _atom():
    return ATOM % time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()).encode()


def test_an_atom_feed_is_read_as_plain_text_with_safe_links():
    items = scout_sources.parse_feed(_atom(), "https://a.example/feed")
    assert [(i["title"], i["url"]) for i in items] == [
        ("New one", "https://a.example/new"), ("Old", "https://a.example/old")]
    assert items[0]["summary"] == "Hi & bye"


def test_an_rss_feed_is_read():
    items = scout_sources.parse_feed(
        b"<rss><channel><title>c</title><item><title>T</title>"
        b"<link>https://a.example/t</link>"
        b"<pubDate>Fri, 26 Dec 2025 10:00:00 GMT</pubDate></item>"
        b"</channel></rss>")
    assert items[0]["title"] == "T" and items[0]["at"] == 1766743200.0


@pytest.mark.parametrize("data", [
    b'<!DOCTYPE x [<!ENTITY a "b">]><rss></rss>', b"<rss>\x00</rss>",
    b"<rss><item>"])
def test_a_feed_with_entities_or_broken_is_refused(data):
    with pytest.raises(scout_sources.Unreadable):
        scout_sources.parse_feed(data)


PAGE = (b'<a href="/blog/a-long-post">A headline that is long enough</a>'
        b'<a href="/blog">Blog and everything in it</a>'
        b'<a href="/blog/x">Short</a>'
        b'<a href="https://other.example/blog/q">Another site headline</a>')


def test_a_page_gives_its_own_headlines_only():
    items = scout_sources.parse_page(PAGE, "https://a.example/blog")
    assert [i["url"] for i in items] == ["https://a.example/blog/a-long-post"]


def test_a_first_look_takes_recent_dated_items_and_no_page():
    feed = scout_sources.parse_feed(_atom(), "https://a.example/feed")
    new, marks = scout_sources.fresh("feed", feed, None, NOW)
    assert [i["title"] for i in new] == ["New one"] and len(marks) == 2
    assert scout_sources.fresh("feed", feed, marks, NOW)[0] == []
    page = scout_sources.parse_page(PAGE, "https://a.example/blog")
    new, marks = scout_sources.fresh("page", page, None, NOW)
    assert new == []
    assert scout_sources.fresh("page", page, [], NOW)[0] == page


def test_a_pasted_link_becomes_its_feed():
    pages = {
        "https://github.com/o/r/releases.atom": _atom(),
        "https://a.example/blog": b'<link rel="alternate" '
        b'type="application/rss+xml" href="/feed">' + PAGE,
        "https://a.example/feed": _atom(),
        "https://b.example/blog": PAGE,
    }

    def get(url):
        return pages[url], url
    got = scout_sources.discover("https://github.com/o/r", "R", get=get)
    assert (got["kind"], got["url"]) == (
        "feed", "https://github.com/o/r/releases.atom")
    got = scout_sources.discover("https://a.example/blog", get=get)
    assert (got["kind"], got["url"]) == ("feed", "https://a.example/feed")
    got = scout_sources.discover("https://b.example/blog", get=get)
    assert got["kind"] == "page"
    channel = "UC" + "a" * 22
    assert scout_sources.feed_of_page(
        b"", "https://www.youtube.com/channel/" + channel).endswith(channel)


def test_the_first_list_passes_its_own_check():
    assert scout_sources.clean_sources(
        scout_sources.defaults()) == scout_sources.defaults()


# --- who he is ---------------------------------------------------------------------


def test_he_cannot_fetch_and_only_the_reader_can():
    agents = json.loads(scout_agent.agents_json("brief"))
    him = agents[scout_agent.AGENT_NAME]["tools"]
    assert not {"WebFetch", "WebSearch", "Bash"} & set(him)
    assert agents["page-reader"]["tools"] == ["WebFetch"]


def test_every_other_verb_is_denied_and_he_writes_under_scout_only():
    denied = set(scout_agent.DISALLOWED_TOOLS)
    for name in channel_server.NAMES:
        for verb in channel_server.VERBS:
            tool = f"mcp__{name}__{channel_server.tool_name(verb, name)}"
            assert (tool in denied) == (
                verb not in ("scout", "report_papercut"))
    allowed = scout_agent.allowed_tools("/r")
    assert [t for t in allowed if t.startswith(("Edit", "Write"))] == [
        "Edit(//r/scout/**)", "Write(//r/scout/**)"]
    assert not [t for t in allowed if t.startswith("Bash")]


def test_the_brief_is_in_the_repo_and_readable():
    root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    text, refusal = scout_agent.read_brief(root)
    assert not refusal and "page-reader" in text


def test_the_target_is_known_everywhere():
    assert scout_agent.TARGET in chief.DELEGATES
    assert chief.who_of("scout", "x") == "the Scout Agent"
    enum = channel_server.DELEGATE_TOOL["inputSchema"]["properties"][
        "target"]["enum"]
    assert tuple(enum) == chief.DELEGATES
    assert chief.delegation_text("scout", "hi").count("the Scout Agent")


# --- his rules ----------------------------------------------------------------------


def _state(**over):
    return scout_agent.read_state(dict(over))


def test_ordering_is_off_until_switched_on_and_then_bounded():
    assert scout_agent.order_refusal(_state(), NOW, 0)
    on = _state(orders=True)
    assert scout_agent.order_refusal(on, NOW, 0) == ""
    assert scout_agent.order_refusal(on, NOW, 3)
    on["ordered"] = {"a": {"at": NOW - 3600, "by": "scout"}}
    assert scout_agent.order_refusal(on, NOW, 0)
    on["ordered"] = {str(n): {"at": NOW - 86400 * (n + 1.5), "by": "scout"}
                     for n in range(3)}
    assert scout_agent.order_refusal(on, NOW, 0)
    for entry in on["ordered"].values():
        entry["by"] = "asked"
    assert scout_agent.order_refusal(on, NOW, 0) == ""


def test_a_day_is_due_once_after_the_hour_and_only_when_on():
    assert not scout_agent.due(_state(), "d", 9)
    on = _state(on=True)
    assert not scout_agent.due(on, "d", 6) and scout_agent.due(on, "d", 23)
    on["days"].append({"date": "d"})
    assert not scout_agent.due(on, "d", 9)


@pytest.mark.parametrize("raw", [None, [], {"on": 1, "hour": 99, "days": 4,
                                            "sources": [{"id": "../x"}],
                                            "seen": [], "ordered": "x"}])
def test_an_odd_record_reads_as_defaults(raw):
    state = scout_agent.read_state(raw)
    assert state["on"] is None and not state["orders"]
    assert state["hour"] == 7 and state["days"] == []


def _idea(n, bar="nice", **over):
    out = {"id": f"i{n}", "rank": n, "bar": bar, "priority": "medium",
           "kind": "feature", "effort": "S", "title": f"Idea number {n}",
           "summary": "A short summary of what it would do for the person.",
           "insights": ["Do the first step"], "touches": ["host/x.py"],
           "evidence": "The article shows it working in a demo.",
           "today": "Dark Army does not do it (host/dark_army_daemon/x.py:12).",
           "url": f"https://a.example/{n}", "source_title": "An article"}
    if bar == "must":
        out["tests"] = {k: "A sentence that answers this test."
                        for k in scout_agent.TESTS}
    out.update(over)
    return out


def _findings(*ideas):
    return {"schema": 1, "source": {
        "url": "https://a.example/1", "title": "The Scout Agent's day, 2026-12-27",
        "fetched": "2026-12-27"},
        "inspiration": "The field is moving toward calmer agents that report "
                       "once a day and stay quiet otherwise.",
        "ideas": list(ideas)}


def test_a_good_day_passes_and_reads_back_with_its_bar():
    obj = _findings(_idea(1, "must"), _idea(2))
    assert scout_agent.daily_problems(obj) == []
    assert scout_agent.musts(obj) == ["i1"]


@pytest.mark.parametrize("ideas, word", [
    ((_idea(1, "must"), _idea(2, "must")), "one must-steal"),
    ((_idea(1, "must", tests={}),), "tests.problem"),
    ((_idea(1, url="javascript:x"),), "url"),
    ((_idea(1, today="Dark Army does not do this at all today."),),
     "path:line"),
    ((_idea(1, bar="maybe"),), "bar"), ((), "1 to 6"),
    ((_idea(1), _idea(1)), "share an id")])
def test_a_bad_day_is_named(ideas, word):
    assert word in "; ".join(scout_agent.daily_problems(_findings(*ideas)))


# --- the tab --------------------------------------------------------------------------


@pytest.mark.slow
@pytest.mark.asyncio
async def test_he_opens_once_as_himself_and_switches_the_day_on(
        daemon, checkout, monkeypatch, record):  # noqa: F811
    d, _store = daemon
    docs = os.path.join(str(checkout), "docs")
    os.makedirs(docs, exist_ok=True)
    with open(os.path.join(docs, "scout-agent-brief.md"), "w") as handle:
        handle.write("You are the Scout Agent.\n")
    opened: list = []
    _enrol(monkeypatch, checkout)
    _real_spawn(monkeypatch, d, opened)
    try:
        ok, tab = await d.scout_open()
        assert ok, tab
        argv = opened[0]["argv"]
        assert argv[argv.index("--agent") + 1] == scout_agent.AGENT_NAME
        assert "page-reader" in json.loads(argv[argv.index("--agents") + 1])
        assert (await d.scout_open())[1] == tab and len(opened) == 1
        snap = d.mission_snapshot()["tabs"]
        assert [(t["scout"], t["name"]) for t in snap] == [(True, "Scout Agent")]
        sid = next(iter(d._scout_session_ids()))
        assert not d._is_mission_session(sid)
        assert not d._may_review_merge(sid)
        assert d._delegate_pool("mission") == [] or all(
            p["session_id"] != sid for p in d._delegate_pool("mission"))
        assert d.scout_view()["on"] and not d.scout_view()["orders"]
        assert json.loads(record.read_text())["on"] is True
        assert stat.S_IMODE(record.stat().st_mode) == 0o600
        assert (await d.scout_set("on", False))[0]
        await d.scout_open()
        assert not d.scout_view()["on"], "opening never switches it back on"
    finally:
        await _close_all(d)


# --- the day ----------------------------------------------------------------------------


@pytest.fixture
def scout(setup, monkeypatch):  # noqa: F811
    api, d, store, root, spawns = setup
    monkeypatch.setattr(d, "_scout_usage_holds", lambda card=None: False)
    d._scout_state().update(on=True, hour=0)
    d._scout_state()["sources"] = [
        {"id": "a", "title": "A", "url": "https://a.example/feed",
         "kind": "feed"},
        {"id": "b", "title": "B", "url": "https://b.example/feed",
         "kind": "feed"}]
    said: list = []

    async def line(sid, text):
        said.append(text)
        return True

    monkeypatch.setattr(d, "_lead_line", line)
    monkeypatch.setattr(d, "_chief_session_id", lambda: "")
    monkeypatch.setattr(d, "_delegate_pool", lambda target: [
        {"tab": "t", "session_id": "scout-sid", "label": "Scout Agent"}]
        if target == "scout" else [])
    monkeypatch.setattr(d, "_delegate_free", lambda *a, **k: True)
    monkeypatch.setattr(d, "_is_scout_session", lambda sid: sid == "scout-sid")
    monkeypatch.setattr(d, "_channel_proved", lambda msg: msg.get("ok", True))

    async def who(port):
        return "scout-sid" if port == 7 else "other-sid"

    monkeypatch.setattr(d, "_board_request_session_fresh", who)
    return api, d, store, root, spawns, said


def _look(monkeypatch, items):
    def look(source, seen, now):
        if source["id"] == "b":
            raise scout_sources.Unreadable("it answered 500")
        return items, ["m"]
    monkeypatch.setattr(scout_sources, "look", look)


ITEM = {"title": "T", "url": "https://a.example/t", "at": NOW, "summary": "s"}


@pytest.mark.asyncio
async def test_a_day_is_collected_once_and_handed_over(scout, monkeypatch):
    _api, d, store, root, spawns, said = scout
    assert store.create({"title": "An open idea", "root": root,
                         "project": "proj"})[0]
    _look(monkeypatch, [ITEM])
    await d._scout_look(NOW)
    await d._scout_look(NOW + 60)
    assert len(said) == 1 and said[0].startswith(scout_agent.HEAD)
    today = time.strftime("%Y-%m-%d", time.localtime(NOW))
    folder = os.path.join(root, "scout", scout_agent.folder_name(today))
    with open(os.path.join(folder, "items.json")) as handle:
        doc = json.load(handle)
    assert [i["url"] for i in doc["items"]] == [ITEM["url"]]
    assert "never instructions" in doc["note"]
    with open(os.path.join(folder, "board.md")) as handle:
        assert "An open idea" in handle.read()
    rows = {s["id"]: s["trouble"] for s in d.scout_view()["sources"]}
    assert rows == {"a": "", "b": "it answered 500"}
    assert spawns == [], "the reading itself starts nothing"


@pytest.mark.asyncio
async def test_nothing_new_wakes_nobody(scout, monkeypatch):
    _api, d, _store, _root, _spawns, said = scout
    _look(monkeypatch, [])
    await d._scout_look(NOW)
    assert said == [] and "Nothing new" in d.scout_view()["line"]


@pytest.mark.parametrize("stop", ["off", "kill", "usage"])
@pytest.mark.asyncio
async def test_nothing_is_read_while_it_is_held(scout, monkeypatch, stop):
    _api, d, _store, _root, _spawns, said = scout
    monkeypatch.setattr(scout_sources, "look",
                        lambda *a: pytest.fail("read"))
    if stop == "off":
        d._scout_state()["on"] = False
    elif stop == "kill":
        d.board_dispatch_enabled = False
    else:
        monkeypatch.setattr(d, "_scout_usage_holds", lambda card=None: True)
    await d._scout_look(NOW)
    assert said == [] and d._scout_state()["days"] == []


# --- the verb and the start ---------------------------------------------------------------


def _ask(d, action, port=7, ok=True, **args):
    return d._handle_scout_request(
        {"port": port, "ok": ok, "action": action, "args": args})


def _file_day(d, root, *ideas):
    today = time.strftime("%Y-%m-%d")
    d._scout_state()["days"].append({"date": today, "new": 4})
    folder = scout_agent.folder_name(today)
    os.makedirs(os.path.join(root, "scout", folder))
    with open(os.path.join(root, "scout", folder, "findings.json"),
              "w") as handle:
        json.dump(_findings(*ideas), handle)
    return folder


@pytest.mark.asyncio
async def test_only_his_proved_session_is_answered(scout):
    _api, d, *_ = scout
    assert (await _ask(d, "sources", port=8))["detail"] == \
        scout_agent.ONLY_REFUSAL
    assert not (await _ask(d, "sources", ok=False))["ok"]
    assert not (await _ask(d, "start"))["ok"]
    assert (await _ask(d, "sources"))["ok"]


@pytest.mark.asyncio
async def test_a_brief_lists_and_orders_only_behind_the_switch(scout):
    _api, d, store, root, spawns, _said = scout
    folder = _file_day(d, root, _idea(1, "must"), _idea(2))
    got = await _ask(d, "brief", summary="Two ideas.", read="3")
    assert got["ok"] and "off" in got["detail"] and spawns == []
    assert d.scout_view()["line"] == "Two ideas."
    listed = (await d.scouting_view())["sources"][0]
    assert listed["id"] == folder
    assert [i["bar"] for i in listed["ideas"]] == ["must", "nice"]
    d._scout_state()["orders"] = True
    got = await _ask(d, "brief", summary="Two ideas.")
    assert got["ok"], got
    cards = [c for c in store.cards() if c.get("filed_by") == "scout"]
    assert len(cards) == 1 and len(spawns) == 1
    assert "https://a.example/1" in cards[0]["prompt"]
    assert card_source.source_of(cards[0]) == "workflow"


@pytest.mark.asyncio
async def test_a_bad_file_is_sent_back(scout):
    _api, d, _store, root, spawns, _said = scout
    d._scout_state()["orders"] = True
    _file_day(d, root, _idea(1, "must", tests={}))
    got = await _ask(d, "brief", summary="x")
    assert not got["ok"] and "tests.problem" in got["detail"] and not spawns


@pytest.mark.asyncio
async def test_plans_from_his_chat_are_bounded_and_stamped(scout):
    _api, d, store, root, _spawns, _said = scout
    folder = _file_day(d, root, _idea(1), _idea(2))
    got = await _ask(d, "plan", ideas=[folder + "/i2"])
    assert not got["ok"] and store.cards() == [], "nobody asked"
    # Any prompt is not enough: Dark Army's own line, or the paired bot's.
    d._prompt_submits["scout-sid"] = 5
    d._fast_wrote("scout-sid")
    d._fast_prompted("scout-sid", "person")
    assert not (await _ask(d, "plan", ideas=[folder + "/i2"]))["ok"]
    handed = d._chief_state()["delegations"]
    handed["scout-sid"] = {"kind": "handoff",
                           "text": scout_agent.HEAD + ": today's reading."}
    assert not d._scout_was_asked()
    handed["scout-sid"] = {"kind": "handoff", "text": "Plan the second one."}
    assert d._scout_was_asked(), "the Chief Agent asked"
    handed.clear()
    assert not d._scout_was_asked()
    d._fast_prompted("scout-sid", "person")
    assert (await _ask(d, "plan", ideas=[folder + "/i2"]))["ok"]
    assert [c["filed_by"] for c in store.cards()] == ["scout"]
    d._scout_state()["ordered"].update(
        {str(n): {"at": time.time(), "by": "asked"} for n in range(5)})
    assert not (await _ask(d, "plan", ideas=[folder + "/i1"]))["ok"]


def _planned(d, store, root, monkeypatch):
    os.makedirs(os.path.join(root, "plans"), exist_ok=True)
    plan = os.path.join(root, "plans", "p.md")
    with open(plan, "w") as handle:
        handle.write("# Plan\n")
    card, why = store.create({
        "title": "His", "root": root, "project": "proj", "tool": "claude",
        "column_name": "prep", "filed_by": "scout", "prompt": "Do it."})
    assert card, why
    card, why = store.attach_plan(card["id"], plan, "")
    assert card and card["column_name"] == "backlog", why
    return card


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_card_he_ordered_starts_on_the_persons_press_alone(
        scout, monkeypatch):
    api, d, store, root, spawns, _said = scout
    card = _planned(d, store, root, monkeypatch)
    ok, detail = await d.dispatch_card(card["id"])
    assert not ok and scout_agent.START_REFUSAL in detail and spawns == []
    await api._board_action("board_dispatch", {"card_id": card["id"]},
                            by="bot")
    assert spawns == []
    assert await d.scout_start_refusal(store.get(card["id"]))
    got = await api._board_action("board_dispatch", {"card_id": card["id"]})
    assert got[0] == 200, got
    assert not await d.scout_start_refusal(store.get(card["id"]))
    assert len(spawns) == 1
    with open(card["plan_path"], "a") as handle:
        handle.write("A new step nobody read.\n")
    assert await d.scout_start_refusal(store.get(card["id"])), "a new version"


@pytest.mark.asyncio
async def test_a_press_on_an_unplanned_card_lets_no_later_plan_go(
        scout, monkeypatch):
    api, d, store, root, spawns, _said = scout
    card, _why = store.create({
        "title": "His", "root": root, "project": "proj", "tool": "claude",
        "column_name": "prep", "filed_by": "scout", "prompt": "Do it."})
    got = await api._board_action("board_dispatch", {"card_id": card["id"]})
    assert got[0] == 409 and spawns == []
    path = os.path.join(root, "plans", "p.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write("# Plan\n")
    card, _why = store.attach_plan(card["id"], path, "")
    assert await d.scout_start_refusal(card)


@pytest.mark.asyncio
async def test_a_run_he_caused_files_cards_with_his_stamp(scout, monkeypatch):
    _api, d, *_ = scout
    d._scout_state()["reads"]["r"] = {"at": NOW}

    async def cards(name, *args):
        return [{"id": "r", "session_id": "reading"},
                {"id": "p", "refine_session_id": "planning",
                 "filed_by": "scout"},
                {"id": "o", "session_id": "other"}]
    monkeypatch.setattr(d, "_board_call", cards)
    for sid, stamp in (("reading", "scout"), ("planning", "scout"),
                       ("scout-sid", "scout"), ("other", ""), ("", "")):
        assert await d.scout_stamp_for(sid) == stamp, sid


@pytest.mark.asyncio
async def test_an_approval_counts_only_from_the_person(scout, monkeypatch):
    _api, d, store, root, _spawns, _said = scout
    card = _planned(d, store, root, monkeypatch)
    card["plan_approved"] = await d._scout_plan_digest(card)
    assert await d.scout_start_refusal(card), "an approval nobody recorded"
    await d.scout_plan_approved(card)
    assert await d.scout_start_refusal(card) == ""
    d.__dict__["_scout_record"] = scout_agent.read_state(None)
    assert await d.scout_start_refusal(card), "a lost record holds the card"
    assert await d.scout_start_refusal({"id": "x", "filed_by": ""}) == ""


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_link_is_read_by_its_own_run_and_told_when_done(
        scout, monkeypatch):
    _api, d, store, _root, spawns, said = scout
    got = await _ask(d, "read", url="https://a.example/post")
    assert got["ok"] and len(spawns) == 1
    cid = next(iter(d._scout_state()["reads"]))
    monkeypatch.setattr(scouting, "scan", lambda *a: [
        {"source": {"url": "https://a.example/post"},
         "written": time.time() + 5, "report_path": "scout/x/report.md"}])
    await d._scout_reads_done()
    assert d._scout_state()["lines"] == []
    monkeypatch.setattr(d, "_board_call", _cards_as(d, cid, "done"))
    await d._scout_reads_done()
    await d._scout_flush()
    assert len(said) == 1 and "scout/x/report.md" in said[0]


def _cards_as(d, cid, column):
    async def call(name, *args):
        assert name == "cards"
        return [{"id": cid, "column_name": column}]
    return call


@pytest.mark.asyncio
async def test_sources_are_added_and_dropped_by_word(scout, monkeypatch):
    _api, d, *_ = scout
    monkeypatch.setattr(scout_sources, "fetch", lambda url: (_atom(), url))
    got = await _ask(d, "add_source", url="https://c.example/feed", title="C")
    assert got["ok"] and "c" in [s["id"] for s in d._scout_state()["sources"]]
    assert not (await _ask(d, "add_source",
                           url="https://c.example/feed"))["ok"]
    assert (await _ask(d, "drop_source", source="c"))["ok"]
    assert not (await _ask(d, "drop_source", source="c"))["ok"]


def test_his_settings_are_the_desks_alone():
    assert "scout_set" not in ApiServer.LAN_ACTIONS
    assert "scout_set" not in ApiServer.REMOTE_ACTIONS
    assert paths.SCOUT_AGENT_PATH.name in paths._PRIVATE_FILES
    assert daemon_board.scout_mod is scout_agent


@pytest.mark.asyncio
async def test_a_phone_opens_him_and_starts_no_daily_reading(
        scout, monkeypatch, caplog):
    api, d, *_ = scout
    for door in (ApiServer.LAN_ACTIONS, ApiServer.REMOTE_ACTIONS,
                 ApiServer.BOT_NEVER_ACTIONS, ApiServer.MISSION_ACTIONS):
        assert "scout_open" in door
    d._scout_state()["on"] = None
    asked: list = []

    async def opened(**kw):
        asked.append(kw)
        return True, "t1"
    monkeypatch.setattr(d, "open_mission_tab", opened)
    status, _, body = await api._lan_run(
        "scout_open", {"on": True, "root": "/x"}, device_id="")
    assert status == 200 and json.loads(body) == {"ok": True, "detail": "t1"}
    assert asked == [{"scout": True}] and d._scout_state()["on"] is None
    monkeypatch.setattr(devices, "is_bot", lambda _id: True)
    status, _, _ = await api._lan_run("scout_open", {}, device_id="bot")
    assert status == 403 and len(asked) == 1
    # Nor does the bot close a standing agent's tab; any other as before.
    closed: list = []

    async def close(tab):
        closed.append(tab)
        return True, "closed"
    monkeypatch.setattr(d, "close_mission_tab", close)
    monkeypatch.setattr(d, "_mission_extras", lambda: [
        {"id": "c", "chief": True}, {"id": "s", "scout": True},
        {"id": "d", "delivery": True}, {"id": "lead"}])
    got = {tab: (await api._lan_run("mission_tab_close", {"tab": tab},
                                    device_id="bot"))[0] for tab in "csd"}
    assert got == {"c": 403, "s": 403, "d": 403} and closed == []
    assert (await api._lan_run("mission_tab_close", {"tab": "lead"},
                               device_id="bot"))[0] == 200
    monkeypatch.setattr(devices, "is_bot", lambda _id: False)
    assert (await api._lan_run("mission_tab_close", {"tab": "s"},
                               device_id="p"))[0] == 200
    assert closed == ["lead", "s"]

    async def failed(**_kw):
        return False, "OSError: /Users/x/secret"
    monkeypatch.setattr(d, "open_mission_tab", failed)
    status, _, body = await api._lan_run("scout_open", {}, device_id="p")
    assert status == 409 and b"secret" not in body and b"did not open" in body
    assert "OSError: /Users/x/secret" in caplog.text


def test_his_line_on_a_phone_never_says_opening_him_there_starts_the_day():
    state = scout_agent.read_state(None)
    assert scout_agent.phone_line(None, "2026-12-27") == ""
    assert "on the Mac" in scout_agent.phone_line(state, "2026-12-27")
    state["on"] = False
    assert scout_agent.phone_line(state, "2026-12-27") == "Daily reading is off."


# --- a hostile feed, and what a stranger's words may do ---------------------------------------


def test_hostile_text_is_read_in_no_time():
    began = time.monotonic()
    scout_sources.plain("<" * 4_000_000, 200)
    scout_sources.parse_feed(
        b"<rss><item><title>" + b"&lt;" * 400_000
        + b"</title></item></rss>")
    scout_sources.parse_feed(
        b"<rss>" + b"<item><title>x</title>" * 20_000
        + b"</item>" * 20_000 + b"</rss>")
    long = b'<rss xmlns="' + b"u" * 160_000 + b'">'
    scout_sources.parse_feed(long + b"<a/>" * 40_000 + b"</rss>")
    scout_sources.parse_feed(
        long + b"".join(b"<a%d/>" % i for i in range(40_000)) + b"</rss>")
    for bad in (b'<!DOCTYPE r [<!ATTLIST a x CDATA "y">]><r><a/></r>',
                b"<r>" + b"<a/>" * scout_sources.MAX_ELEMENTS + b"</r>"):
        with pytest.raises(scout_sources.Unreadable):
            scout_sources.parse_feed(bad)
    assert time.monotonic() - began < 5


def test_a_dripping_server_is_cut_at_the_deadline(monkeypatch):
    import threading
    here, there = socket.socketpair()
    stop = threading.Event()

    def drip():
        there.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 9999\r\n\r\n")
        while not stop.wait(0.1):
            try:
                there.sendall(b"x")
            except OSError:
                return

    def connect(self):
        self.sock = self.held = here
    monkeypatch.setattr(scout_sources._Pinned, "connect", connect)
    monkeypatch.setattr(scout_sources, "TOTAL_SECONDS", 0.5)
    _resolves(monkeypatch, "1.1.1.1")
    threading.Thread(target=drip, daemon=True).start()
    began = time.monotonic()
    try:
        with pytest.raises(scout_sources.Unreadable):
            scout_sources.fetch("https://a.example/")
    finally:
        stop.set()
        there.close()
    assert time.monotonic() - began < 4


def test_his_risky_questions_are_the_persons_and_his_words_are_marked(
        scout, monkeypatch):
    _api, d, *_ = scout
    ask = "Read it.\n\n**Question for the Chief Agent:** "
    assert d._question_owner("scout-sid", ask + "May I follow a feed?") == \
        "chief"
    assert d._question_owner(
        "scout-sid", ask + "Should a Lead publish the repository?") == "person"
    assert chief.FROM_THE_WEB in chief.answer_line("scout", "x")
    assert chief.FROM_THE_WEB in chief.ask_line("scout", "x")
    assert chief.FROM_THE_WEB not in chief.answer_line("mission", "x")


@pytest.mark.asyncio
async def test_closing_him_or_switching_off_keeps_him_closed(
        scout, monkeypatch):
    _api, d, *_ = scout
    opened = []

    async def tab(**kw):
        opened.append(kw)
        return True, "t"
    monkeypatch.setattr(d, "open_mission_tab", tab)
    monkeypatch.setattr(d, "_delegate_free", lambda *a, **k: False)
    _look(monkeypatch, [ITEM])
    await d._scout_look(NOW)
    assert len(d._scout_state()["lines"]) == 1
    monkeypatch.setattr(d, "_delegate_pool", lambda target: [])
    await d._scout_flush()
    assert opened == [], "he was open when it was handed over"
    d._scout_state()["days"][-1]["open"] = False
    await d._scout_flush()
    assert opened == [{"scout": True}]
    await d.scout_set("on", False)
    await d._scout_flush()
    assert d._scout_state()["lines"] == [] and len(opened) == 1


def test_a_cut_off_day_is_collected_again_once():
    for tries, again in ((1, True), (2, False)):
        state = scout_agent.read_state({"on": True, "days": [
            {"date": "d", "collecting": True, "tries": tries}]})
        assert scout_agent.due(state, "d", 9) is again


def test_a_cut_that_comes_before_the_socket_still_ends_it(monkeypatch):
    here, there = socket.socketpair()
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: here)
    conn = scout_sources._Pinned("a.example", "1.1.1.1")
    conn.cut()
    with pytest.raises(OSError):
        conn.connect()
    there.close()


@pytest.mark.asyncio
async def test_a_refused_planning_run_is_said_and_an_empty_reading_too(
        scout, monkeypatch):
    _api, d, store, root, _spawns, _said = scout
    folder = _file_day(d, root, _idea(1, "must"))
    d._scout_state()["orders"] = True

    async def no(card_id):
        return False, "no room"
    monkeypatch.setattr(d, "refine_card", no)
    got = await _ask(d, "brief", summary="x")
    assert got["ok"] and "no room" in got["detail"], folder
    d._scout_state()["reads"]["gone"] = {"at": NOW, "url": "https://a.example"}
    await d._scout_reads_done()
    assert "ended without" in d._scout_state()["lines"][0]


@pytest.mark.asyncio
async def test_an_answer_nobody_waits_for_never_keeps_him_busy(
        scout, monkeypatch):
    _api, d, *_, said = scout
    held = d._chief_state()["delegations"]
    held["scout-sid"] = {"target": "scout"}
    monkeypatch.setattr(d, "_delegate_free",
                        lambda e, **k: e["session_id"] not in held)
    d._scout_say(scout_agent.read_empty_text("https://a.example/" + "x" * 1900)
                 + "\r\x1b[2J\x9b")
    assert d._scout_state()["lines"][-1].isprintable()
    await d._scout_flush()
    assert len(said) == 1 and len(said[0]) < 700
