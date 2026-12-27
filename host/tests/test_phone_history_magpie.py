"""History in one page and Magpie's one field (10c): the two rule files run
under swiftc, and text pins hold what a picture cannot show — which verb a
press sends, when the clipboard is read, and that the money is private."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from tests import swift_build

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
SCREENS = ("HistoryWeekView.swift", "HistoryInsightsSection.swift",
           "MagpieScreen.swift")

HARNESS = '''
import Foundation
precondition(MagpieEntry.kind("https://example.com/a") == .link)
precondition(MagpieEntry.kind(" http://example.com ") == .link)
precondition(MagpieEntry.kind("example.com") == .nearlyLink)
precondition(MagpieEntry.kind("example.com/a") == .nearlyLink)
precondition(MagpieEntry.kind("what did we decide.") == .question)
precondition(MagpieEntry.kind("why") == .question)
precondition(MagpieEntry.kind("  ") == .nothing)
precondition(MagpieEntry.line(.question) == "Magpie answers from your notes. This uses Claude.")
precondition(MagpieEntry.match(source: "A", recent: [(title: "A", url: "https://a.example"),
                                                     (title: "A", url: "https://b.example")]) == nil)
precondition(MagpieEntry.line(for: "https://a.example/" + String(repeating: "a", count: 2000))
             == MagpieEntry.tooLongLine)
precondition(MagpieEntry.page("https://a.example") != nil && MagpieEntry.page("ftp://a.example") == nil)
precondition(HistoryRules.timeParts(lead: "", parts: []).isEmpty)
precondition(HistoryRules.timeParts(lead: "L", parts: [("Work", "1 h"), ("Review", "2 h")]).count == 4)
precondition(HistoryRules.opening(insights: true) == "30d")
precondition(HistoryRules.opening(insights: false) == "7d")
precondition(!HistoryRules.keeps(asked: "90d", chosen: "30d"))
precondition(HistoryRules.weekSentence(cards: 23, total: "$41", priced: true) == "23 cards, $41 of work")
precondition(HistoryRules.weekSentence(cards: 2, total: "not priced", priced: false) == "2 cards, not priced")
precondition(HistoryRules.busiestLine(["Tuesday", "Thursday"]) == "Tuesday and Thursday were the busiest days.")
precondition(HistoryRules.longest([0, 0]) == nil)
precondition(HistoryRules.longest([1, 9, 3]) == 1)
precondition(HistoryRules.names(ids: ["a"], cards: [(id: "ab", title: "t", project: "p")]).isEmpty)
precondition(HistoryRules.failsWhole(weekFailed: true, figuresFailed: true))
precondition(!HistoryRules.failsWhole(weekFailed: true, figuresFailed: false))
precondition(HistoryRules.missingTitle(finishedKnown: false) == "Name not on this phone yet")
precondition(HistoryRules.missingTitle(finishedKnown: true) == "No longer on the board")
precondition(HistoryRules.finishedStep(offset: 0, next: 40, more: true, pages: 1) == .fetch(40))
precondition(HistoryRules.finishedStep(offset: 40, next: nil, more: false, pages: 2) == .whole)
precondition(HistoryRules.finishedStep(offset: 0, next: nil, more: true, pages: 1) == .short)
precondition(HistoryRules.lookedFor("a", known: true, checked: ["a"]))
precondition(!HistoryRules.lookedFor("new", known: true, checked: ["a"]))
precondition(!HistoryRules.lookedFor("a", known: false, checked: ["a"]))
precondition(HistoryRules.lookedFor("a", known: true, checked: nil))
let longLink = "https://a.example/" + String(repeating: "b", count: 2010)
precondition(MagpieEntry.kind(longLink) == .link)
precondition(!MagpieEntry.tooLong(longLink) && MagpieEntry.counter(longLink) == "")
let longQuestion = String(repeating: "why ", count: 501)
precondition(MagpieEntry.tooLong(longQuestion) && MagpieEntry.counter(longQuestion) != "")
precondition(MagpieEntry.kind("example.com/http-guide") == .nearlyLink)
precondition(MagpieEntry.kind("www.httpbin.org") == .nearlyLink)
precondition(MagpieEntry.kind("docs.python.org/3/library/http.client.html") == .nearlyLink)
precondition(MagpieEntry.keptNote(MagpieEntry.busyLine, running: false) == "")
precondition(MagpieEntry.pasted("https://a.example", into: "why") == nil)
precondition(MagpieEntry.pasted("not a link", into: "") == nil)
precondition(MagpieEntry.pasted("https://a.example", into: "") == "https://a.example")
'''


def _code(path: str) -> str:
    return re.sub(r"//[^\n]*", "", (PHONE / path).read_text())


@pytest.fixture(scope="module")
def rules_binary(tmp_path_factory):
    folder = tmp_path_factory.mktemp("phone-history-magpie")
    return swift_build.build([PHONE / "HistoryRules.swift", PHONE / "MagpieEntry.swift"],
                             name="rules", harness=HARNESS, missing="skip",
                             into=folder)


def test_the_two_rule_files_run(rules_binary):
    subprocess.run([str(rules_binary)], check=True)


def test_a_link_is_queued_and_a_question_is_posted():
    screen = _code("MagpieScreen.swift")
    assert "client.enqueue(action: PhoneActions.magpieAdd" in screen
    assert "client.post(action: PhoneActions.magpieAsk" in screen
    assert "enqueue(action: PhoneActions.magpieAsk" not in screen
    submit = screen.split("private func submit() {", 1)[1].split("\n    }\n", 1)[0]
    assert "case .link: send()" in submit and "case .question: ask()" in submit
    assert "case .nearlyLink, .nothing: break" in submit
    assert screen.count("LookWriteBar(") == 1
    # The field can be emptied in one press.
    assert "cancel: text.isEmpty ? nil : clear" in screen


def test_the_clipboard_is_read_only_at_the_paste_press():
    screen = _code("MagpieScreen.swift")
    paste = screen.split("private func pasteLink() {", 1)[1].split("\n    }\n", 1)[0]
    reads = r"UIPasteboard\.general\.(url|string|strings|urls)\b(?!\s*=)"
    assert len(re.findall(reads, paste)) == 2
    assert len(re.findall(reads, screen)) == 2
    assert screen.count("pasteLink") == 2


def test_the_week_dollars_are_private():
    view = _code("HistoryWeekView.swift")
    assert re.search(r"Text\(HistoryRules\.weekSentence\((?:[^\n]*\n){1,9}?\s*\.privacySensitive\(\)",
                     view)


def test_the_three_screens_wear_the_new_look():
    for name in SCREENS:
        text = (PHONE / name).read_text()
        assert not re.search(r"PromptLine\(|decryptSurface\(|ScanlineOverlay\(|Theme\.", text), name


def test_usage_rows_say_where_else_they_are():
    usage = _code("UsageView.swift")
    assert usage.count("Self.openInHistory") == 2
    assert '"Open in History"' in usage


def test_magpie_is_counted_as_a_screen():
    from dark_army_daemon import phone_analytics
    assert "menu_magpie" in phone_analytics.PHONE_SCREENS
    rules = _code("PhoneAnalyticsRules.swift")
    assert 'case menuMagpie = "menu_magpie"' in rules


def test_history_reads_the_finished_column_whole_and_only_for_itself():
    """A name is looked for across every page of the `done` read, nothing of
    it is spliced into the board, and only History asks."""
    client = _code("Client.swift")
    look = client.split("func finishedCards() async", 1)[1].split("\n    }\n", 1)[0]
    assert "readFinished()" in look
    read = client.split("private func readFinished(", 1)[1].split("\n    }\n", 1)[0]
    assert "HistoryRules.finishedStep(" in read and "!backgroundRun" in read
    assert "spliceDone" not in look and "snapshot.board" not in look
    callers = [p.name for p in PHONE.glob("*.swift")
               if "client.finishedCards()" in _code(p.name)]
    assert callers == ["HistoryWeekView.swift"]


def test_the_report_rows_stand_without_the_figures():
    view = _code("HistoryWeekView.swift")
    # Every part of the time stands in "How this is counted", for every time.
    assert view.count("howCounted(") == 4 and "breakdown.segments.map" in view
    assert view.count("if shownFigures.value == nil { section(nil) }") == 2


def test_one_question_and_its_answer_scroll_as_one():
    screen = _code("MagpieScreen.swift")
    exchange = screen.split("private func exchange(_ ask: MagpieAsk) -> some View {", 1)[1]
    assert exchange.lstrip().startswith("VStack(")
    assert "MagpieEntry.keptNote(note, running:" in screen
    # Opening the page lands on the newest answer.
    page = screen.split("private var page: some View {", 1)[1].split("\n    }\n", 1)[0]
    assert "proxy.scrollTo(id" in page.split(".onAppear {", 1)[1].split("}", 1)[0]


def test_a_name_is_read_again_only_when_it_can_have_changed():
    week = _code("HistoryWeekView.swift")
    look = week.split("private func lookUpNames(asked: Bool) async {", 1)[1]
    look = look.split("\n    }\n", 1)[0]
    # A short read stands like a whole one, a read left half way does not.
    assert "guard asked || stamp != finishedStamp else" in look
    assert look.index("!Task.isCancelled") < look.index("finishedStamp = stamp")
    # Pull and Try again always read.
    assert week.count("await load(asked: true)") == 2


def test_magpies_answer_grows_with_the_words_around_it():
    screen = _code("MagpieScreen.swift")
    assert "MarkdownText(source: ask.answerMarkdown, base: answerSize)" in screen
    assert "@ScaledMetric(relativeTo: .body) private var answerSize" in screen
