"""Agents has a tab, the Menu is behind the mask, and one search.

The three rules are Foundation-only and run here under `swiftc`
(`PhoneLanding`, `PillRule`, `SearchRules`); the wiring is pinned by source
greps. The XCTest twins (`PhoneLandingTests`, `PillRuleTests`,
`SearchRulesTests`, `TabsPicturesTests`) hold the cases that need the app.
Contract: `docs/phone-contract.md`, *Where a word lands*, *The top bar*, *Search*.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

from tests import swift_build

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
APP = PHONE / "BobPhoneApp.swift"
LANDING = PHONE / "PhoneLanding.swift"
PILL = PHONE / "PillRule.swift"
RULES = PHONE / "SearchRules.swift"
SEARCH = PHONE / "SearchView.swift"
TOP_BAR = PHONE / "PhoneTopBar.swift"
BARS = PHONE / "LookBars.swift"

HARNESS = r'''
import Foundation

// `KeyedDecodingContainer.value` lives in `Models.swift`.
extension KeyedDecodingContainer {
    func value<T: Decodable>(_ key: Key, _ fallback: T) -> T {
        ((try? decodeIfPresent(T.self, forKey: key)) ?? nil) ?? fallback
    }
}

var out: [String: Any] = [:]
let sections: Set<String> = ["plans", "comm", "fleet", "usage", "map"]
func say(_ spot: PhoneLanding.Spot?) -> String {
    guard let s = spot else { return "none" }
    var parts = [s.tab ?? "front"]
    if s.menu { parts.append("menu:" + s.section) }
    if s.settings { parts.append("settings") }
    if s.usage { parts.append("usage") }
    if s.composer { parts.append("composer") }
    if !s.agents.isEmpty { parts.append(s.agents) }
    return parts.joined(separator: " ")
}
var links: [String: String] = [:]
for word in ["dashboard", "needs", "review", "chief", "board", "search", "worktrees",
             "compose", "fleet", "usage", "menu", "comm", "terminals", "plans", "what"] {
    links[word] = say(PhoneLanding.link(word, sections: sections))
}
out["links"] = links
func place(_ tab: String, _ section: String = "", _ push: String = "",
           _ host: String = "") -> String {
    say(PhoneLanding.place(tab: tab, section: section, push: push, menuHost: host,
                           sections: sections))
}
out["places"] = [place("menu", "plans", "", "board"), place("menu", "fleet"),
                 place("menu", "", "profile"), place("board", "", "profile"),
                 place(""), place("comm"),
                 place("fleet", "comm"), place("menu", "comm", "", "board"),
                 place("menu", "terminals", "", "board"), place("fleet", "nonsense")]
out["composer"] = ["dashboard", "chief", "board", "fleet", "menu", "comm", "search", "x"]
    .map { PhoneLanding.composerTab($0) }

func pill(_ silent: Bool, _ pictured: Bool, _ needs: Int, _ unsent: Int,
          _ away: Bool) -> String {
    String(describing: PillRule.state(silent: silent, pictured: pictured, asOf: 1,
                                      needsYou: needs, unsent: unsent, away: away))
}
out["pill"] = [pill(true, false, 1, 1, true), pill(true, true, 1, 1, true),
               pill(false, true, 2, 1, true), pill(false, true, 0, 1, true),
               pill(false, true, 0, 0, true), pill(false, true, 0, 0, false)]
out["unsent"] = PillRule.unsentCount(
    [PillRule.Unsent(since: 100), PillRule.Unsent(since: 80),
     PillRule.Unsent(refused: true, since: 100),
     PillRule.Unsent(waitingCard: true, since: 100)], now: 110)

let card = SearchRules.Card(id: "c1", title: "Faster trail search", summary: "",
                            project: "p", source: "owner", column: "done",
                            createdAt: 100, needsYou: false)
let agent = SearchRules.Agent(id: "s1", title: "Vex", line: "Checking the trail",
                              fields: ["Vex", "Checking the trail"], waiting: false,
                              working: true, startedAt: 100, cardId: "c1")
let plan = try! JSONDecoder().decode(PlanRow.self,
    from: Data(#"{"path":"/p","title":"Trail plan","written_at":100}"#.utf8))
let report = try! JSONDecoder().decode(ScoutReportRow.self,
    from: Data(#"{"path":"/r","title":"Trail report","written_at":200}"#.utf8))
let found = SearchRules.search(query: "trail", chip: .everything, cards: [card],
                               agents: [agent], plans: [plan], reports: [report],
                               hits: ScoutReportIndex(), now: 300)
out["found"] = [found.cards.map(\.id), found.agents.map(\.id), found.docs.map(\.path)]
out["more"] = SearchRules.shown(count: 11, expanded: false).more
out["columns"] = [("backlog", true, true), ("backlog", true, false), ("done", true, true),
                  ("in_progress", false, true)].map {
    SearchRules.columnWord(SearchRules.column(stored: $0.0, queued: $0.1, queueColumn: $0.2))
}
out["emptied"] = [PillRule.unsentTitle(waiting: 0, stopped: 0),
                  PillRule.unsentSentence(waiting: 0, stopped: 0)]
let data = try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys])
print(String(data: data, encoding: .utf8)!)
'''


def _read(path: Path) -> str:
    assert path.is_file(), f"missing file: {path}"
    return path.read_text(encoding="utf-8")


def _code(path: Path) -> str:
    return "\n".join(line.split("//", 1)[0] for line in _read(path).splitlines())


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    binary = swift_build.build(
        [LANDING, PILL, RULES, PHONE / "BoardSearch.swift", PHONE / "ListSearch.swift",
         PHONE / "ScoutReports.swift", PHONE / "Plans.swift"],
        name="phone-tabs-and-search", harness=HARNESS, timeout=240,
        into=tmp_path_factory.mktemp("phone-tabs"))
    proc = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_words_land_on_their_pages(ran):
    links = ran["links"]
    assert links["needs"] == links["review"] == links["dashboard"] == "dashboard"
    assert links["worktrees"] == "board"
    assert links["compose"] == "board composer"
    assert links["fleet"] == "fleet"
    assert links["usage"] == "dashboard usage"
    assert links["menu"] == "dashboard menu:"
    assert links["comm"] == "fleet comm"
    assert links["terminals"] == "fleet terminals"
    assert links["plans"] == "front menu:plans"
    assert links["what"] == "none"
    assert ran["places"] == ["board menu:plans", "fleet", "dashboard menu: settings",
                             "board menu: settings", "dashboard", "fleet comm",
                             "fleet comm", "fleet comm", "fleet terminals", "fleet"]
    assert ran["composer"] == ["dashboard", "chief", "board", "fleet",
                               "dashboard", "dashboard", "dashboard", "dashboard"]


def test_the_label_keeps_one_order(ran):
    assert ran["pill"] == ["connecting", "notAnswering(asOf: 1.0)", "needsYou(2)",
                           "notSent(1)", "away", "clear"]
    assert ran["unsent"] == 3


def test_one_word_finds_all_four(ran):
    assert ran["found"] == [["c1"], ["s1"], ["/r", "/p"]]
    assert ran["more"] == 3


def test_a_queued_card_is_named_by_the_boards_own_column(ran):
    assert ran["columns"] == ["Queue", "Backlog", "Done", "In progress"]
    assert "queueColumn: board.queueColumnSupported" in _code(SEARCH)


def test_an_emptied_not_sent_sheet_promises_nothing(ran):
    assert ran["emptied"] == ["Nothing left to send", ""]


def test_the_fade_and_the_space_kept_for_it_are_one_number():
    bars = _code(BARS)
    assert "static let fadeTail: CGFloat = Look.Size.gap" in bars
    assert ".frame(height: LookTopBar.fadeTail)" in bars
    assert ".offset(y: LookTopBar.fadeTail)" in bars
    assert "safeAreaInset(edge: .top, spacing: LookTopBar.fadeTail)" in bars


def _tabs_source() -> str:
    app = _read(APP)
    start = app.index("private var liquidTabs")
    return app[start:app.index("private var classicTabs")], \
        app[app.index("private var classicTabs"):app.index("private var dashboardPage")]


def test_both_branches_hold_the_same_tabs_in_order():
    liquid, classic = _tabs_source()
    order = ["dashboard", "chief", "board", "fleet", "search"]
    assert re.findall(r"value: PhoneTab\.(\w+)", liquid) == order
    assert re.findall(r"\.tag\(PhoneTab\.(\w+)\)", classic) == order
    assert "role: .search" in liquid
    for branch in (liquid, classic):
        assert branch.count("badge(client.needsYouCount)") == 1
        at = branch.index("badge(client.needsYouCount)")
        assert at < branch.index("chiefPage")
        assert "PhoneTab.menu" not in branch and "PhoneTab.comm" not in branch
    app = _read(APP)
    assert 'Label("Menu"' not in app
    assert app.count("badge(client.needsYouCount)") == 2


def test_no_tab_bar_item_is_called_menu_and_the_old_bar_is_gone():
    for path in PHONE.glob("*.swift"):
        text = path.read_text(encoding="utf-8")
        for gone in ("struct PhoneBrandBar", "phoneScrollingBrandBar", "landFleet",
                     "landComm"):
            assert gone not in text, (path.name, gone)


def test_the_search_text_is_never_stored_or_sent():
    for path in (SEARCH, RULES):
        code = _code(path)
        for word in ("UserDefaults", "@AppStorage", "@SceneStorage", "PhonePlace",
                     ".write(to:"):
            assert word not in code, (path.name, word)
        # The one note is a count of Retry presses, with no argument.
        assert re.findall(r"PhoneAnalytics\.shared\.[^\n]*", code) in (
            [], ["PhoneAnalytics.shared.retryPressed()"]), path.name


def test_no_new_shared_part():
    # The new files declare views of their own screen only, never a `Look*`
    # type: those live in the shared files.
    for path in (TOP_BAR, SEARCH, LANDING, PILL, RULES):
        assert not re.search(r"(struct|enum|class) Look\w+", _read(path)), path.name


def test_a_project_press_pushes_on_the_page_that_shows_it():
    """Behaviour is driven by `TabsPicturesTests`; these are its wires."""
    needs = _code(PHONE / "NeedsYouView.swift")
    assert needs.count("choice: projectChoice, on: page)") == 1
    assert "push(project: trip.project, on: page)" in needs
    assert "NeedsYouView(client: client, page: pushes ?? tab)" in _code(TOP_BAR)
    assert "pushes: .menu" in _code(PHONE / "MenuView.swift")
    assert "binding(for: .menu)" in _code(PHONE / "NeedsYouView.swift")


def test_a_lost_pairing_says_so_once_over_whatever_is_in_front():
    # One sheet, presented from the front-most screen, so the Menu and Search
    # carry no banner of their own.
    app = _code(PHONE / "BobPhoneApp.swift")
    assert app.count("unpaired.update(unpaired: client.status == .unpaired") == 1
    assert "UnpairedSheet" in _code(PHONE / "BrandBar.swift")
    for path in (PHONE / "MenuView.swift", SEARCH):
        assert "UnpairedBanner" not in _code(path), path.name
    assert 'case .unpaired: return .notAnswering("Not paired")' in _code(TOP_BAR)
