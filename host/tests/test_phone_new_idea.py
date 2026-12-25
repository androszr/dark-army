"""The phone's new idea: two taps, plus then Save.

Source rules over `ios/`, and the rule file run under `swiftc`, the style of
`test_phone_composer_usage.py`: `IdeaRules.swift` is Foundation only.
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from dark_army_daemon import board
from dark_army_daemon.api_server import ApiServer

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
RULES = PHONE / "IdeaRules.swift"
PAGES = PHONE / "IdeaPages.swift"
ROW = PHONE / "IdeaDraftRow.swift"
COMPOSER = PHONE / "ComposerView.swift"
TOP_BAR = PHONE / "PhoneTopBar.swift"


def _read(path: Path) -> str:
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


def _block(text: str, start: str) -> str:
    """From `start` to the brace that closes its first brace."""
    at = text.index(start)
    depth = 0
    for i in range(text.index("{", at), len(text)):
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        if depth == 0:
            return text[at:i + 1]
    raise AssertionError(f"unbalanced after {start!r}")


def test_save_and_bank_take_their_words_from_the_rule():
    composer = _read(COMPOSER)
    for name in ("private func save(", "private func bank(",
                 "func createFields("):
        assert name in composer
    words = _block(composer, "var cardWords:")
    assert "IdeaCard.words(" in words
    assert "createFields(refine: false)" in _block(composer, "private func save(")
    assert "words." in _block(composer, "private func bank(")
    assert "cardWords" in _block(composer, "func createFields(")
    assert "IdeaCard.refusal(" in _block(composer, "private var refusal:")
    save = _block(composer, "private func save(")
    assert save.index("if let refusal {") < save.index("bank(")


def test_the_limits_are_the_stores():
    rules = _read(RULES)
    assert f"maxTitle = {board.MAX_TITLE_CHARS}" in rules
    assert f"maxPrompt = {board.MAX_PROMPT_CHARS}" in rules
    assert f"maxSummary = {board.MAX_SUMMARY_CHARS}" in rules


def test_the_create_is_on_both_doors():
    assert "board_create" in ApiServer.LAN_ACTIONS
    assert "board_create" in ApiServer.REMOTE_ACTIONS


def test_the_redrawn_files_use_the_new_look():
    for path in (PAGES, ROW, COMPOSER):
        text = _read(path)
        assert ".glassEffect(" not in text, path.name
        assert "Arm()" not in text, path.name
        assert "Really" not in text, path.name
        assert not re.search(r"(?<![\w.])Button\(", text), path.name
    assert "This card has not been saved" not in _read(COMPOSER)


def test_the_composer_is_a_sheet_and_closing_is_never_on_disappear():
    top = _read(TOP_BAR)
    assert "navigationDestination(isPresented: $composing)" not in top
    assert ".sheet(isPresented: composingBinding" in top
    assert "outbox.closeDraft()" in top
    for path in (TOP_BAR, COMPOSER, PAGES):
        text = _read(path)
        for match in re.finditer(r"\.onDisappear\s*\{", text):
            assert "closeDraft" not in _block(text[match.start():],
                                              ".onDisappear"), path.name


def test_the_held_press_reads_nothing_of_the_page():
    composer = _read(COMPOSER)
    body = _block(composer, "private func planNow()")
    held = _block(body[body.index("CardPress.hold("):], "title: words.title")
    assert "client.enqueueHeld(action: PhoneActions.boardCreate" in held
    assert "client.post(" not in held
    for state in ("title", "summary", "prompt", "idea", "projectRoot",
                  "stagingId", "staged"):
        assert not re.search(rf"(?<![\w.]){state}(?![\w:])", held), state


def test_every_box_of_the_old_form_is_on_the_details_pages():
    pages = _read(PAGES)
    for name in ("$startWhenPlanned", "$title", "$summary", "$prompt",
                 "$beneficiary", "$intendedBenefit", "$successCriterion",
                 "$draftPriority", "AreaGrid(selected: $area)",
                 "ComposerDependencyPicker(selected: $blockedBy",
                 "PhoneProviderSwitch(", "ComposerUsageRow(", "modelPicker",
                 "effortPicker", "projectPicker", "kindControl",
                 "Specialists.parse(workflow)"):
        assert name in pages, name
    for mic in ("composer.title", "composer.summary", "composer.notes",
                "composer.beneficiary", "composer.benefit",
                "composer.criterion"):
        assert f'mic: "{mic}"' in pages, mic


DRIVER = r"""
func check(_ ok: Bool, _ what: String) {
    if !ok { fatalError(what) }
}
check(IdeaCard.title(from: "Add a dark icon.") == "Add a dark icon", "stop")
check(IdeaCard.title(from: "e.g. Tags. More.") == "e.g. Tags", "abbrev")
let long = String(repeating: "abcdefg ", count: 20)
check(IdeaCard.title(from: long).count <= 80, "cut")
print(IdeaCard.words(title: "", prompt: "",
                     idea: "A thought. And all of it.", writtenFrom: "").title)
print(IdeaCard.title(from: String(repeating: "\u{1F468}\u{200D}\u{1F469}\u{200D}\u{1F467}", count: 90)))
var facts = IdeaFacts()
facts.hasWords = true; facts.hasTool = true
check(IdeaBarRule.face(.idea, facts).main == .save, "bare")
check(IdeaLanding.of(held: false, press: nil, onBoard: true) == .landed, "landed")
"""


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    if shutil.which("swiftc") is None:
        pytest.skip("no swiftc")
    folder = tmp_path_factory.mktemp("idea")
    main = folder / "main.swift"
    main.write_text(DRIVER)
    out = folder / "idea"
    subprocess.run(["swiftc", str(RULES), str(main), "-o", str(out)],
                   check=True, capture_output=True)
    return subprocess.run([str(out)], check=True, capture_output=True,
                          text=True).stdout.splitlines()


@pytest.mark.slow
def test_a_title_made_on_the_phone_is_taken_by_the_store(built, tmp_path):
    store = board.BoardStore(tmp_path / "board.db")
    store.connect()
    try:
        for title in built:
            assert title
            card, refusal = store.create({"title": title, "prompt": title,
                                          "column_name": "prep"})
            assert card, refusal
    finally:
        store.close()
