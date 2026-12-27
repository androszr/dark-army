"""Source pins over the phone's attachments, Prepare and keyboard behaviour.

`ios/` has no test target, so this is a lint over the Swift sources in
`test_phone_writes.py`'s house style. It pins the photo picker to one file,
the upload route's single spelling, the Prepare verb and its slow timeout,
the `prepare_enabled` decode, and — the part with no other net at all —
which fields autocorrect and which stay verbatim.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"

COMPOSER = PHONE / "ComposerView.swift"
ANSWER_BOX = PHONE / "AnswerBox.swift"
PAIRING = PHONE / "Pairing.swift"
CLIENT = PHONE / "Client.swift"
ACTIONS = PHONE / "Actions.swift"
MODELS = PHONE / "Models.swift"
OUTBOX = PHONE / "Outbox.swift"

#: The two prose surfaces this plan handed back to the ordinary keyboard.
PROSE_FILES = (COMPOSER,)

#: The composer's pages and rules, split out of `ComposerView.swift` (8a).
PAGES = PHONE / "IdeaPages.swift"
IDEA_RULES = PHONE / "IdeaRules.swift"


def _read(path: Path) -> str:
    assert path.is_file(), f"missing file: {path}"
    text = path.read_text()
    assert text.strip(), f"empty file: {path}"
    return text


def _swift_files() -> list[Path]:
    files = sorted(PHONE.glob("*.swift"))
    assert files, "no Swift sources under ios/BobPhone"
    return files


# --- photos -------------------------------------------------------------------


def test_the_photo_picker_lives_in_the_composer_and_nowhere_else():
    # The card composer, and the Comm dock's photos for Lead Agents.
    named = sorted(p.name for p in _swift_files() if "PhotosPicker" in p.read_text())
    assert named == sorted([COMPOSER.name, "MessageField.swift"]), named


def test_the_composer_imports_photosui_and_mints_a_lowercased_staging_id():
    text = _read(COMPOSER)
    assert "import PhotosUI" in text
    assert "UUID().uuidString.lowercased()" in text


def test_the_composer_sends_the_returned_path_not_the_name_it_asked_for():
    """The Mac dedupes a name collision, so only its answer is the truth."""
    text = _read(COMPOSER)
    assert "staged.append(result.detail)" in text
    assert 'fields["attachments"] = staged.joined(separator: "\\n")' in text


# --- the upload route ---------------------------------------------------------


def test_the_upload_path_has_exactly_one_spelling_in_the_app():
    named = [p.name for p in _swift_files() if '"/api/upload"' in p.read_text()]
    assert named == [ACTIONS.name], named
    # The URL is built in one place, the sealed home transport, through the
    # accessor that reads that one spelling.
    assert "PhoneActions.uploadURL" in _read(CLIENT.parent / "HomeTransport.swift")
    assert 'static let uploadPath = "/api/upload"' in _read(ACTIONS)


def test_the_upload_request_is_sealed_and_carries_no_bearer_header():
    text = _read(CLIENT)
    assert "func upload(stagingId:" in text
    assert "home.upload(" in text
    assert "X-Bob-Device" not in text
    assert "X-Bob-Token" not in text


# --- prepare ------------------------------------------------------------------


def test_prepare_card_is_named_and_carries_the_slow_timeout():
    actions = _read(ACTIONS)
    client = _read(CLIENT)
    assert '"prepare_card"' in actions
    assert "func prepareCard(" in client
    # 135s: the desktop panel's own prepare timeout, over the helper's 120s
    # ceiling with attachments. `post`'s 8s would orphan every one of them.
    # The spare addresses behind it are one short connect probe each —
    # a silent host must not spend the whole of that patience.
    assert "timeout: index == 0 ? 135 : Self.directProbe" in client
    # Away, the relay carries it, and its deadline has to cover the
    # mailbox's own pickup on top of the helper's ceiling.
    assert "timeout: Self.prepareRelayTimeout" in client


def test_prepare_reads_the_body_that_post_throws_away():
    actions = _read(ACTIONS)
    assert "struct PhonePrepareResult" in actions
    for key in ('"prompt"', '"workflow"'):
        assert key in actions, key


def test_prepare_enabled_is_decoded_and_gates_the_button():
    models = _read(MODELS)
    assert models.count("prepare_enabled") == 1
    assert "prepareEnabled = c.value(.prepareEnabled, false)" in models
    # Absent, never inert: the button is inside the flag's own `if`.
    assert "facts.writeUpOffered = board.prepareEnabled" in _read(COMPOSER)
    assert "if facts.writeUpOffered {" in _read(PAGES)


# --- the keyboard -------------------------------------------------------------


def test_prose_fields_no_longer_switch_autocorrect_off():
    # The answer box writes through the shared `LookField`, which switches
    # nothing off either.
    look = _read(PHONE / "LookForm.swift")
    assert "autocorrectionDisabled" not in look
    assert "LookField(" in _read(ANSWER_BOX)
    assert "autocorrectionDisabled" not in _read(ANSWER_BOX)
    for path in PROSE_FILES:
        text = _read(path)
        assert "autocorrectionDisabled" not in text, path.name
        assert text.count("textInputAutocapitalization(.sentences)") == 1, path.name


def test_the_pairing_identifiers_stay_exactly_as_typed():
    text = _read(PAIRING)
    # One helper draws both typed fields, Address and Code.
    assert text.count("autocorrectionDisabled") == 1
    assert text.count('field("') == 2
    assert "textInputAutocapitalization(.never)" in text
    assert "textInputAutocapitalization(.characters)" in text
    assert "textInputAutocapitalization(.sentences)" not in text


def test_the_form_lowers_the_keyboard_on_a_scroll_drag():
    """The platform's own behaviour, on the composer's one `ScrollView`."""
    text = _read(COMPOSER)
    assert text.count(".scrollDismissesKeyboard(.immediately)") == 1


def test_the_background_tap_lowers_the_keyboard():
    """A tap in the gaps clears the focus, from one layer behind the page."""
    text = _read(COMPOSER)
    assert text.count(".onTapGesture { focusedField = nil }") == 1
    assert ".background(tapAway)" in _read(PAGES)


def test_the_dismiss_gesture_does_not_compete_with_the_controls():
    """The tap is a background layer, never a gesture over the form: anything
    on the `ScrollView` itself swallows the first press on the mic, the three
    menus, PREPARE, the photo picker and both save buttons."""
    text = _read(COMPOSER)
    assert "simultaneousGesture" not in text
    assert "highPriorityGesture" not in text
    assert text.count(".onTapGesture") == 1


def test_only_the_composer_changed():
    """The scope answer, asserted rather than trusted. The board's rows
    joined the composer on 21 Sep 2026 (`BoardView.swift`, the search's
    way out — `test_phone_board_search.py`); nothing else dismisses a
    keyboard by scrolling. On 25 Sep 2026 every scrolling screen that holds
    a text box joined them (the card, the agent sheet's conversation and
    details, the comm log — `test_phone_keyboard_hide.py`); the tap-away
    stays the composer's alone. The scout reports list, with its search
    box, joined on 25 Sep 2026, and the plans list, its twin, the same
    day. The pairing screen joined on 6 Dec 2026 (UI audit Q8), when it
    became a scroll view holding its three fields."""
    drags = {"BoardView.swift", "CardDetailView.swift", "AgentSheetViews.swift",
             "AgentFactsView.swift", "NewTerminalSheet.swift",
             "ConversationView.swift", "CommView.swift", "CommChatView.swift",
             "ScoutReportsView.swift",
             "PlansView.swift", "Pairing.swift"}
    for path in _swift_files():
        if path in (COMPOSER, PAGES):
            continue
        text = _read(path)
        if path.name not in drags:
            assert "scrollDismissesKeyboard" not in text, path.name
        assert "focusedField = nil" not in text, path.name


# --- the upload gate ----------------------------------------------------------
#
# A card saved while a photo is still climbing the wire is written with an
# empty `attachments` field: the copy lands a second later, is referenced by
# nothing, and ages out of the Mac's orphan sweep. The photo was never on the
# card — so both verbs are held while `uploading`, at the button and inside
# the function, and the hold says so on screen.


def test_save_is_held_while_a_photo_is_still_uploading():
    text = _read(COMPOSER)
    assert "guard !tool.isEmpty, !saving, !uploading, !staging else { return }" in text
    assert "if uploading { return .sendingPictures }" in text
    # A busy form dims both verbs (`IdeaBarRule.face`).
    assert "facts.hasWords && facts.hasTool && facts.busy == nil" in _read(IDEA_RULES)
    assert ".disabled(!face.enabled)" in _read(PAGES)


def test_prepare_is_held_while_a_photo_is_still_uploading():
    """Prepare sends the staged list too, so it waits on the same batch."""
    text = _read(COMPOSER)
    # `prepareRouteAvailable` is "the Mac, or this phone's own key": the
    # photo hold is unchanged on both routes.
    assert (
        "guard canPrepare, !preparing, !saving, !uploading, !staging,\n"
        "              prepareRouteAvailable else { return }"
    ) in text


def test_the_hold_names_itself_rather_than_only_dimming():
    assert '"photos are still sending\\u{2026}"' in _read(IDEA_RULES)


def test_an_upload_refusal_without_a_sentence_still_says_something():
    assert '"that photo did not reach the Mac"' in _read(COMPOSER)


# --- the one-box idea ---------------------------------------------------------


def test_the_composer_draws_the_idea_box_and_it_types_like_prose():
    """The box the whole feature is: a growing prose field on the writing
    page, with the mic in the bar under it."""
    text = _read(COMPOSER)
    assert '@State var idea = ""' in text
    assert 'TextField("", text: $idea,' in text
    assert ".textInputAutocapitalization(.sentences)" in text
    assert 'MicButton(id: "composer.idea", text: $idea)' in _read(PAGES)


def test_the_composer_shows_specialists_as_faces_not_a_box():
    """The specialists Prepare names are drawn as faces alone: the typed box
    that listed the same names above them is gone, and so is its microphone."""
    text = _read(COMPOSER)
    assert 'field("expected specialists"' not in text
    assert '"composer.specialists"' not in text


def test_prepare_can_run_from_either_box():
    text = _read(COMPOSER)
    assert "var prepareInputEmpty: Bool {" in text
    assert "!prepareInputEmpty && !tool.isEmpty && !projectRoot.isEmpty" in text


def test_the_prepare_body_carries_the_idea():
    """One key on the same body, so the relay leg and every direct candidate
    carry it without a second route."""
    text = _read(CLIENT)
    assert '"idea": idea,' in text
    assert "idea: String = \"\"" in text


def test_the_press_sends_the_idea_under_both_names_for_an_older_mac():
    text = _read(COMPOSER)
    assert "summary: typedSummary.isEmpty ? thought : summary," in text
    assert "idea: thought)" in text


def test_a_returned_field_is_applied_only_when_it_is_not_empty():
    """An older Mac answers without title/summary, which reads as empty —
    and empty must never blank what somebody typed."""
    text = _read(COMPOSER)
    assert "if !result.title.isEmpty { title = result.title }" in text
    assert "if !result.summary.isEmpty { summary = result.summary }" in text


def test_the_prepare_result_decodes_the_two_new_fields_tolerantly():
    text = _read(ACTIONS)
    assert 'title: (obj?["title"] as? String) ?? ""' in text
    assert 'summary: (obj?["summary"] as? String) ?? ""' in text


def test_the_prepare_result_decodes_the_suggested_folder_tolerantly():
    text = _read(ACTIONS)
    assert 'suggestedRoot: (obj?["suggested_root"] as? String) ?? ""' in text
    assert 'var suggestedRoot: String = ""' in text


def test_the_composer_holds_the_suggestion_as_view_state_only():
    """It is on no card, no store column, no snapshot and in no banked draft,
    so a resumed draft never carries a stale opinion."""
    text = _read(COMPOSER)
    assert "@State var suggestedRoot" in text
    assert "@State var revertRoot" in text
    # The draft's own field list, which is what gets banked.
    assert "suggestedRoot" not in _read(OUTBOX)
    assert "revertRoot" not in _read(OUTBOX)
    assert ("[title, summary, prompt, tool, model, projectRoot, workflow, "
            "idea," in text)
    line = [ln for ln in text.splitlines()
            if "[title, summary, prompt, tool, model, projectRoot" in ln][0]
    assert "suggestedRoot" not in line
    assert "revertRoot" not in line


def test_the_suggestion_applies_itself_and_offers_one_way_back():
    """The Mac's pick moves the picker on arrival; the line under it is one
    button naming the previous project, in the panel's exact words."""
    text = _read(COMPOSER)
    # Applied inside prepare(): the picker and the slot move together.
    assert "projectRoot = pick.root" in text
    assert "suggestedRoot = pick.root" in text
    # A second, independent guard: only a project this phone can select.
    assert "var revertProject: BoardProject? {" in text
    # One way back, worded as the panel words it, and drawn exactly once.
    assert text.count('Button("Use \\(') == 1
    assert text.count(' instead") {') == 1
    assert 'Text("Dark Army picked \\(' in text
    assert '"keep mine"' not in text
    assert '"use it"' not in text
    # Cleared at the top of the press, on the picker's buttons, and by the
    # revert button itself.
    assert (text + _read(PAGES)).count('revertRoot = ""') >= 3


def test_the_draft_carries_the_idea_and_counts_it_as_typed_work():
    text = _read(OUTBOX)
    assert 'var idea: String = ""' in text
    assert "case workflow, idea, staged, localPhotos, open, updatedAt" in text
    assert 'idea = c.value(.idea, "")' in text
    assert "[title, summary, prompt, workflow, idea].contains {" in text


# --- the prepare button sits under the idea box ---


def test_prepare_is_reached_only_through_plan_it():
    """One box, one press: Plan it on the writing page, or Write it up again
    on the written one."""
    text = _read(COMPOSER)
    pages = _read(PAGES)
    assert text.count("await prepare()") == 1
    assert "case .writeUp:" in text
    assert pages.count("press(.writeUp)") == 1
    assert _read(IDEA_RULES).count('return "Plan it"') == 1


def test_the_prepare_notes_are_the_one_status_line():
    rules = _read(IDEA_RULES)
    for line in ("Writing from away. This can take two minutes.",
                 "Planning needs your Mac. Save keeps your idea.",
                 "Saved here, sent when your Mac is back"):
        assert rules.count(line) == 1, line


def test_the_error_note_is_one_slot():
    """`note` is written by the photo paths, by Prepare and by Save alike, and
    read by one status line."""
    text = _read(COMPOSER)
    assert text.count("IdeaBarRule.status(page, facts, note: shownNote)") == 1
    assert "Text(note)" not in text + _read(PAGES)


# --- the objective, typed before the card exists ---


def test_the_objective_boxes_are_drawn_only_against_a_mac_that_takes_them():
    """Absent, never present and refused: an older Mac 403s the whole sealed
    create when any objective key rides along."""
    models = _read(MODELS)
    assert models.count("objective_on_create_supported") == 1
    assert ("objectiveOnCreateSupported = "
            "c.value(.objectiveOnCreateSupported, false)") in models
    text = _read(PAGES)
    assert text.count("if board.objectiveOnCreateSupported {") == 1
    gate = text.index("if board.objectiveOnCreateSupported {")
    block = text[gate:text.index("if board.areasSupported {", gate)]
    for label in ('LookField("Who benefits"', 'LookField("What good it does"',
                  'LookField("How you will know"'):
        assert block.count(label) == 1, label
    assert ".lineLimit(" not in block


def test_prepare_fills_an_objective_box_only_when_it_is_empty_on_the_phone():
    text = _read(COMPOSER)
    for key in ("beneficiary", "intendedBenefit", "successCriterion"):
        assert (f"if !result.{key}.isEmpty && {key}.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {{\n"
                f"                {key} = result.{key}\n") in text, key


def test_save_adds_each_objective_key_only_when_typed():
    text = _read(COMPOSER)
    start = text.index("func createFields(refine: Bool)")
    body = text[start:]
    for key, name in (("beneficiary", "beneficiary"),
                      ("intended_benefit", "intendedBenefit"),
                      ("success_criterion", "successCriterion")):
        assert (f"if !{name}.isEmpty {{\n"
                f'            fields["{key}"] = {name}\n') in body, key
    outbox = _read(OUTBOX)
    for key, name in (("beneficiary", "beneficiary"),
                      ("intended_benefit", "intendedBenefit"),
                      ("success_criterion", "successCriterion")):
        assert (f"if !entry.{name}.isEmpty {{\n"
                f'            fields["{key}"] = entry.{name}\n') in outbox, key


def test_the_draft_and_the_outbox_carry_the_objective():
    outbox = _read(OUTBOX)
    assert outbox.count("case beneficiary, intendedBenefit, successCriterion") == 2
    assert outbox.count('beneficiary = c.value(.beneficiary, "")') == 2
    text = _read(COMPOSER)
    assert '_beneficiary = State(initialValue: d?.beneficiary ?? "")' in text
    assert "beneficiary, intendedBenefit, successCriterion, expanded ? \"1\" : \"\", \"\\u{0}\"]" in text


def test_the_prepare_result_decodes_the_objective_tolerantly():
    actions = _read(ACTIONS)
    assert 'beneficiary: (obj?["beneficiary"] as? String) ?? ""' in actions
    assert 'intendedBenefit: (obj?["intended_benefit"] as? String) ?? ""' in actions
    assert 'successCriterion: (obj?["success_criterion"] as? String) ?? ""' in actions
