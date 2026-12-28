# Analytics — Dark Army

The event catalogue. Every event Dark Army sends is listed here, and
`python3 .claude/skills/analytics/analytics_check.py` fails when the code
sends one that is not. The contract is `docs/analytics.md`.

- **App id:** dark-army
- **Wrapper:** `host/dark_army_daemon/analytics.py`, the one sender. The panel
  uses `panel/Sources/BobPanel/PanelAnalytics.swift`, which posts
  `track_event` to the daemon, and the daemon passes on only what
  `host/dark_army_daemon/panel_analytics.py` lists (the panel's allow-list:
  an event's name and every value are checked; the rest is dropped).
  Phone presses are counted at the sealed door; the phone's own events (`phone_*` below) are kept on the phone and forwarded
  by the Mac through the sealed `analytics` kind (`phone_analytics.py`).
- **Key:** `~/.dark-army/analytics.json` → `project_api_key` (empty = off);
  Settings → Analytics → *Share anonymous usage analytics*
- **Platforms:** macos (daemon, panel), ios (phone presses and the phone's own events, sent by the Mac)

Every event carries `app`, `app_version`, `platform`, `source`
(`daemon` | `panel` | `phone_home` | `phone_away`), `build` and the
anonymous `distinct_id`.

## Events

### Lifecycle

| Event | When it fires | Properties | Question it answers | Status |
|---|---|---|---|---|
| `daemon_started` | the daemon's `run()` comes up | `security_scan` (`clean` / `not_installed` / `wrong_version` / `timed_out` / `failed` / `incomplete` / `unknown` / `source`) | How often is Dark Army (re)started; which versions are live; how often does it run from a build that was not scanned, and why? | live |
| `terminal_host_stopped` | the process holding the hosted terminals stopped, once per recorded stop (diary) | `reason` (`idle` / `stranded` / `shutdown` / `kill_switch` / `crashed` / `force_quit` / `signal` / `exited` / `mac_restart` / `unknown`), `count` (terminals), `via` (`live` / `startup`) | How often does the terminal keeper stop with agents still in it, and why? | mapped |
| `daemon_stopped` | `_shutdown` begins | — | Do sessions end in a clean quit or a crash? | live |
| `panel_opened` | the panel process finishes launching | `ui_look` (`glass` \| `classic`) | How often is the panel opened? | live |
| `preferences_guard_tripped` | a settings save is refused, or the file is found shrunk against its last-good copy | `guard` (refused_unreadable / refused_damaged / refused_not_an_object / shrank), `keys_dropped` | Are settings files being damaged or wiped in the field? | live |
| `preferences_shrink_warned` | a launch finds the settings file more than three settings short of its last-good copy, or unreadable, for the first time | `reason` (shrank / unreadable), `keys_dropped` (under_4 / 4_9 / 10_19 / 20_plus), `posted` | Do settings wipes still happen in the field, and how large are they? | live |

### Sessions and permissions (mapped from the diary)

| Event | When it fires | Properties | Question it answers | Status |
|---|---|---|---|---|
| `session_started` | a Claude, Codex or Grok session first appears | `provider`, `session_kind` | Which assistants are used, and how much? | mapped |
| `session_model_checked` | a Dark Army-launched session's observed model is first known (once per session) | `role` (slot enum), `planned_family`, `observed_family` (`opus`/`sonnet`/`haiku`/`other`/`none`), `state` (`match`/`fallback`/`differs`), `picked` (`card`/`project`/`table`) | Does each role really run on its planned model, how often does an account fall back, and how often does a hand-picked model override the table? | live |
| `terminal_group_set` | a hosted terminal opens through the terminal keeper (daemon) | `outcome` (`own` / `shared`), `reason` (`none` / `old_keeper` / `launchctl_failed` / `timed_out` / `bad_peer`) | Does every agent terminal really get its own macOS app group, and when does macOS refuse? | live |
| `terminal_window_opened` | Dark Army opens a Terminal window for a sign-in (`open_account_login`) or a new terminal under the Terminal app launcher (`open_adhoc_terminal`) | `kind` (`sign_in` / `adhoc`), `receipt` (bool: the launch helper wrote its pid within `LAUNCH_RECEIPT_SECONDS`) | Does the agent in a Terminal window Dark Army opened actually start, or does the window die before it answers? | live |
| `session_ended` | a logged session finishes | `provider`, `end_reason`, `duration_seconds` | How long do sessions run, and how do they end? | mapped |
| `session_errored` | a session reports an error | `provider`, `reason` (`usage_limit` / `api_error`) | Which assistant fails most? | mapped |
| `session_wait_started` | an agent's published waiting reason first appears or changes (daemon) | `reason` (`failure` / `question` / `turn`), `provider` | How often does a wait start because a turn failed rather than because the agent asked? | live |
| `permission_asked` | a permission prompt is raised | `tool`, `via`, `provider` | Which tools ask most often? Which deserve an allow rule? | mapped |
| `permission_answered` | a prompt is answered, denied or lapses | `outcome`, `tool`, `via` | How many prompts lapse unanswered? | mapped |
| `steer_dropped` | a queued message was not typed after a restart | — | Does the steering queue lose messages? | mapped |
| `steer_replayed` | a queued message was typed after a restart | — | Does the steering queue recover? | mapped |
| `waiting_message_cancelled` | a person took back a message still waiting for an agent | — | Do people take messages back instead of letting them go in? | mapped |
| `waiting_message_resent` | a person sent an undelivered message again | — | Does sending again replace typing a message twice? | mapped |
| `action_interrupted` | a step was cut off by a restart | `kind`, `step` | Which steps do restarts break? | mapped |
| `access_alert_raised` | a burst of refused knocks at a phone door | `door`, `count`, `window_seconds` | Is anybody probing the phone doors? | mapped |

### Board (mapped from the diary)

| Event | When it fires | Properties | Question it answers | Status |
|---|---|---|---|---|
| `card_started` | a card is dispatched to a session | `tool`, `phase`, `taste`, `restart`, `another_pass` | How many cards start each day, and on which assistant? | mapped |
| `card_start_failed` | a dispatch is refused or fails | `reason` | Why do starts fail: busy, cooldown, no tool, launcher, or a session already in the card's folder? | mapped |
| `card_finished` | a card closes to Done | `closed_by`, `status` | Do agents or people close cards? | mapped |
| `card_friction_filed` | an agent files a card whose title starts `Friction: ` (the improvement loop) | `pack` (bool) | Do runs in other projects leave friction cards, and how many next to Dark Army's own? | live |
| `card_plan_attached` | a planning run attaches its plan | — | How many plans are written? | mapped |
| `plan_waits_added` | a plan whose `Depends on:` line names a card is attached | `outcome` (`filled` / `added` / `unchanged` / `refused` / `started`), `count` (waits added) | How often does a plan bring waits the card did not have, and how often can they not be added? | live |
| `card_plan_approved` | a person approves a plan | — | How long do plans wait for approval? | mapped |
| `card_nothing_to_plan` | a planning run reports a Prep card needs no work | — | How often does a refinement find nothing to plan? | mapped |
| `card_split` | a too-big card is split into stages, or the split is refused | `status`, `count`, `own_project` | How often are too-big plans really split? | mapped |
| `card_decision_requested` | a card parks a one-way question | `status` | How often is a person's call needed? | mapped |
| `card_decision_answered` | the person answers it | `duration_seconds` | Are decisions answered or left? | mapped |
| `card_answer_delivered` | a send of a card's answer to its agent settles, or the agent had ended (daemon) | `outcome` (`arrived` / `working` / `unconfirmed` / `not_sent` / `ended` / `waiting`), `by` (`person` / `lead`), `again`, `seconds` (from send to turn, absent otherwise) | Do answers reach the agent, and is Send again used? | live |
| `manual_check_flagged` | a run hands back a manual check | — | How much is left for people to check by hand? | mapped |
| `manual_check_recorded` | a person records Passed or Failed | `status` | How often do manual checks fail? | mapped |
| `card_work_recorded` | a run's work record is collected | `files`, `added`, `removed`, `delegations`, `research`, `risk`, `procedure`, `procedure_missed` | How big is a typical card's change, and did its run keep the procedure? | mapped |
| `card_review_finished` | a review gives its verdict | `verdict`, `door`, `mode`, `risk`, `outcome` (`test_limits`, only on a STOP that named its raises) | How often does review say STOP? | mapped |
| `card_merged` | Review & merge lands a card | `mode` (a goal's card only: `goal_route` or `goal_cards`), `beside` (reviewed beside another card), `rounds`, `ready_seconds` (from the press to merged), `review_seconds` (Review & merge landings only), `batch` (cards joined in the landing, 0 for a card alone), `train` (cards that landed on the same check, 1 for a card alone) | How many cards reach main, how long from ready to merged, how often side by side, and how many of a goal's under a filed route? | mapped |
| `cleanup_card_filed` | a landed merge files its cleanup card (diary `card_cleanup_filed`) | `mode` (`merged` / `already`), `door` (`two-way` / `one-way`) | Does a review's "Cleanup: needed" turn into a card on the board? | mapped |
| `cleanup_card_skipped` | a landed merge finds a cleanup card already waiting (diary `card_cleanup_skipped`) | `reason` (`run_filed` / `same_title`) | How often had the building run already filed its own cleanup card? | mapped |
| `cleanup_card_failed` | the cleanup card could not be filed (diary `card_cleanup_failed`) | `reason` (`refused` / `error`) | Does filing a cleanup card ever fail? | mapped |
| `merge_text_scrubbed` | a review answer's words for the merge commit had at least one item replaced (diary `merge_body_scrubbed`) | `count` (items replaced), `kind` (`email` / `credential` / `address` / `host` / `issue_ref` / `mixed`) | How often does a merge body carry an email, address or issue reference that has to be cleaned? | mapped |
| `card_folder_seeded` | a new card folder is made in a project with a copy list (diary `card_seeded`) | `count`, `skipped`, `status` | Do card folders start with their heavy folders copied, and on which disks is the copy skipped? | mapped |
| `taste_canvas_made` | a card run's work record shows `taste/<slug>/index.html` added or changed (diary `card_taste_canvas`) | `status`, `count` | Do people make taste canvases, and once a project has one, do its screen cards get pointed at it (`card_started` with `taste`)? | mapped |
| `card_partner_switched` | a person flips a card's *Run with a partner* switch (diary `card_partner_switched`) | `state`, `tool` | Do people turn the partner on, and on which assistants? | mapped |
| `card_partner_handoffs_recorded` | a run's record is collected with at least one partner hand-off, or on an opted-in card (diary `card_partner_handoffs`) | `count`, `done`, `stuck`, `budget`, `failed`, `refused`, `turns`, `cost_bucket`, `opted_in` | Do hand-offs end done or stuck, at what turn count and cost, and do pair cards cost less than solo ones? | mapped |
| `helper_accounts_recorded` | a run's record is collected with at least one hand-off that ran on, or fell back from, another account (diary `card_helper_accounts`) | `on_account`, `fallbacks` | Do people with two accounts send helper jobs to the second account, and how often does a job fall back to where the lead runs? | planned |
| `card_merge_blocked` | a merge stops | `state`, `reason` (`red` / `lock_wait` / `rounds`, where it is one of those) | Why do merges stop: conflict, checks, a busy test queue, or too many rounds? | mapped |
| `merge_trip_raised` | a project's merges keep stopping and its automatic starts pause (diary `merge_trip`) | `count`, `state` | How often does a project pause because its merges keep conflicting, and is it conflicts or failed checks? | mapped |
| `merge_trip_resumed` | a person presses Resume on a paused project (diary `merge_trip_resumed`) | `duration_seconds`, `count` | How long does a paused project wait for Resume? | mapped |
| `merge_trip_healed` | a paused project's automatic starts resume by themselves (diary `merge_trip_healed`) | `duration_seconds`, `count` | How often does a pause end by itself, after how long, and does the project pause again soon after? | mapped |
| `branch_merge_all_started` | a person presses Review & merge all on a project's unmerged branches (diary `branch_merge_all`) | `count` | Do people clear a pile of loose branches in one press, and how big is the pile? | mapped |
| `autopilot_merge_started` | a running goal presses Review & merge itself | — | How much merging does autopilot do? | mapped |
| `autopilot_merge_refused` | autopilot's merge is refused | `reason` | Why does autopilot stall on merges? | mapped |
| `autopilot_pilot_swapped` | a goal's pilot session is replaced | — | How often does a pilot need relaunching? | mapped |
| `autopilot_card_superseded` | autopilot closes an older card a goal's merged card replaced | — | How many old cards does a goal tidy away by itself? | mapped |
| `deploy_closed_itself` | Dark Army closes a finished deploy's terminal unasked (daemon) | `outcome` (`clean` / `check_failed` / `check_waiting`) | How often does a deploy's terminal close by itself, how often after a red check, and how often while GitHub still has no machine for its checks? | live |
| `autopilot_pilot_woken` | Dark Army's wake or nudge reaches a goal's pilot (delivered, typed or swapped) | `kind`, `mode`, `status` | Does filing the whole route cut pilot wakes per merged goal step? | mapped |
| `autopilot_route_filed` | a goal's pilot's route call is answered | `status`, `count`, `removed` | Do pilots file whole routes, how often are they refused and why, and how many waiting steps does a revision replace? | mapped |
| `card_size_checked` | once per start of Dark Army, after the first board pass | `total`, `over`, `excepted`, `unreadable` | How many planned cards that wait are too big? | live |
| `card_over_size` | a version of a plan is first seen over the size limit | `trigger` (`steps` / `text` / `both`), `steps`, `chars_k`, `excepted`, `own_project` | Which limit trips, by how much, and how often does somebody write a reason instead? | live |
| `card_split_run_ended` | a splitting session opened at Start delivers its stages, or ends without them | `status` (`split` / `retry` / `gave_up`), `tries`, `minutes`, `via` (`press` / `queue`) | Does splitting at the start work by itself, how long does it take, and how often does it fail? | live |
| `pilot_lessons_read` | a pilot's read of the shared pilot lessons is answered | `version`, `chars`, `empty` | Do pilots read the lessons at START? | live |
| `pilot_lessons_written` | a write of the pilot lessons is stored or found unchanged | `by`, `status`, `chars`, `version` | Do pilots write a lesson at the finish, do people edit or restore, and does the page grow towards its limit? | live |
| `pilot_lessons_write_failed` | a write of the pilot lessons is refused | `by`, `reason` | Why are lesson writes refused (over the cap, stale, undated, not the pilot)? | live |
| `loop_renewed` | a person presses Keep going for a week on a standing loop (diary `loop_renewed`) | `status` | Do people keep loops going week after week, and is it a lapsed loop they renew? | mapped |
| `loop_lapsed` | a running standing loop's week ran out (diary `loop_lapsed`) | `count` | Is a lapse followed by a renewal within a few days, and how many cards were open when it lapsed? | mapped |
| `loop_reading_taken` | a day's reading is stored for a project that has a loop on that number (diary `loop_reading`) | `kind`, `count` | Does a loop's number fall after its cards merge? | mapped |
| `loop_card_refused` | a standing loop's pilot is refused a card (diary `loop_card_refused`) | `reason` | Do loops mostly hit their cap or run out of readings, so is the daily review rarely running? | mapped |
| `goal_thread_posted` | a post is stored on a goal's thread | `woken`, `told`, `unmatched`, `capped`, `poster`, `running`, `pruned` | Do a goal's cards use the thread to hand work to each other, and does naming a card reach it? | mapped |
| `goal_thread_post_refused` | a goal-thread post is refused for the card's hourly post limit | `poster` | Do busy goals or looping cards hit the hourly post limit, and is 20 an hour too tight? | mapped |
| `goal_thread_wake_landed` | a held goal-thread wake is typed, given up or dropped | `outcome`, `duration_seconds` | How often is a named card busy for so long that its wake gives up? | mapped |
| `card_setup_ran` | a Start's own setup script finishes or fails (not a merge check) | `status`, `duration_seconds`, `resumed` | How long do setup scripts keep people waiting, and how often does a long one fail? | live |
| `run_health_frozen` | a run's final run-health reading is written down (again only when a resumed run's later reading replaces it) | `size` (`typical` \| `large` \| `worrying` \| `unsized`), `attention`, `failed_calls` (quantised, omitted where not counted), `failed_kind` (`blocked` \| `bad_input` \| `module_missing` \| `not_found` \| `shell_exit` \| `tool_server` \| `other` \| `none`), `counted` | How often does a finished card run fight its environment, and which kind of failure dominates? | live |

### Panel

| Event | When it fires | Properties | Question it answers | Status |
|---|---|---|---|---|
| `board_viewed` | the person switches the panel to the board | — | Is the board the panel's main page? | live |
| `card_window_opened` | a card's window opens | `column` | Which columns do people read cards in? | live |
| `composer_opened` | the New card composer opens | — | How many cards start as a typed idea? | live |
| `terminals_toggled` | the Terminals view opens or closes | `open` | Do people work in Dark Army's own terminals? | live |
| `panel_banner_pressed` | a button on one of the window's banners is pressed | `banner`, `verb` | Do people act on a banner, and which fault do they meet? | live |
| `machine_processes_expanded` | a row on the dashboard's *what is using this Mac* box is opened to its processes | `kind` (`session`, `dark_army`, `app`), `sort` (`cpu`, `ram`, `gpu`) | Do people dig into what is loading the Mac, and is it Dark Army or other apps they look at? | live |
| `machine_sensors_read` | once per daemon run, after its second reading of the Mac (`BobDaemon._report_sensors`) | `chip` (bool: a chip temperature was read), `fans` (number, 0–8) | On how many Macs can Dark Army read the chip temperature and the fans? | live |
| `autopilot_fix_pressed` | Fix with an agent pressed on the Autopilot page's Trouble section | `ok` | Do people hand a goal's trouble to an agent, and does it start? | live |
| `hard_rules_opened` | the Hard rules window is opened | `via` (`settings`, `goal_card`, `card_window`, `maintenance`, `start_when_planned`, `composer`), `prose_only` | Do people look at the list before arming unattended work? | live |
| `hard_rules_counted` | a root's hard-rule counts change from its last measurement (and once per root after a daemon start) | `prose_only`, `enforced`, `judgment`, `total`, `own_checkout` | Does the number of only-asked-for rules fall once people have seen it? | live |
| `settings_opened` | the Settings window opens | — | How often are settings changed? | live |
| `first_hour_pressed` | a newcomer's press (panel): **Open terminal** on the line about a silent Claude, **New terminal…** on the setup list, **Show Setup Again**, or **Open** on an agent's first-press sentence | `what` (`quiet_terminal` / `setup_terminal` / `setup_again` / `first_agent`), `agent` (`chief` / `delivery` / `support` / `scout`, only with `first_agent`) | Where does a first hour get stuck, and which agents do new people start? | live |
| `permission_answer_pressed` | Allow or Deny pressed on a panel prompt | `allow` | How many prompts are answered at the desk? | live |
| `ask_answered_in_place` | A held answer from a Needs you card on the Mac ends: sent, refused, or the ask was already gone (panel) | `where` (`band` / `list` / `map` / `queue` / `agent` / `chat` / `menu`), `kind` (`question` / `permission` / `choices` / `queue`), `via` (`key` / `click`), `outcome` (`sent` / `refused` / `gone`) | Do people answer where they read, by key or by click, and how often is the ask gone first? | live |
| `panel_screen_viewed` | a panel view or rail pair leaves the front (moved off, or the window went away); dwells under 1 s are not sent | `screen`, `previous`, `rail`, `via`, `ended`, `duration_seconds`, `arrow_moves` | Which views and rail tabs are used, reached how, and for how long? (`screen: library_plans` is the Library on its plans, `reports` on its scout reports; `agents` is the Agents page; `test_machines` is the other Macs that run tests; `via: inbox` = the top bar's waiting tally, since 21 Dec 2026) | live |
| `panel_window_shown` | the panel window comes on screen from away | `how`, `cold` | How is the panel opened: strip, banner, Dock or the board? | live |
| `panel_window_hidden` | the panel window is put away | `how`, `duration_seconds` | How long is the panel kept open, and how is it closed? | live |
| `card_window_closed` | a card's window closes or swaps to another card | `column`, `duration_seconds`, `verbs` | How long are cards read, and are verbs pressed from the window? | live |
| `card_verb_pressed` | a card verb is sent (never an arm or a taken-back press) | `verb` (`move_prep`, `move_up`, `move_down`, `copy_title` among them), `via` (`context_menu` for the right-click list, `menu` for the three dots), `column`, `card_source`, `working` (bool, with `verb=done` only: the card was still being worked on) | Which card verbs are used, and from the tile, the card window, a menu, a drag or a row? Is the one button enough, or do people look in the list? Are plans approved from the Library (`verb` `approve`, `via` `library`)? Is the queue moved on the board (`verb` `queue_sooner`, `queue_later`, `queue_next` or `unqueue`, with `column` `queue`)? Is a card still finished by hand while its assistant works on it? | live |
| `history_viewed` | the History page's insights answer first lands on a visit | `range`, `findings`, `headline` (`thin`, `wait`, `rework`, `steady`) | Is History opened now that it says what to do, and what does it lead with? | live |
| `history_range_changed` | a range chip (7, 30 or 90 days) is pressed on History | `range` | Which ranges do people read? | live |
| `history_finding_pressed` | a What to do next button is pressed on History | `kind`, `verb` | Which findings earn a press, and which are candidates to drop? | live |
| `card_merge_held` | a MERGE or Fix press on a stopped card is finally refused because a session is open in its folder | `verb` (`merge` or `fix`), `state` | How often does an open session, not Dark Army's Fix assistant, hold a stopped merge back, and on which stop? | live |
| `session_verb_pressed` | an agent verb is sent | `verb`, `via` | Which agent verbs are used, by key, button or palette? (`inbox_dismiss` / `inbox_dismiss_all` are sent by the Mac again, `via` `inbox`, after an absence from 21 Dec 2026) | live |
| `panel_undo_pressed` | Undo takes back a press the panel was holding, before it is sent (the New look window's sample presses send nothing) | `action` (`answer`, `start`, `done`, `merge`, `clear`, `follow_up`, `plan`, `move`, `other`) | How often is a press taken back? The board's cards send it since the redesign; the older `card_verb_pressed` `undo` value stays accepted | live |
| `finished_session_reopened` | a person presses Open in terminal on a finished agent (`reopen_finished_session`) | `provider`, `ok` | Do people continue ended sessions, and does it work? | live |
| `finished_row_dismissed` | a finished agent's row is cleared off Fleet by a person (`dismiss_finished_session`) | `provider`, `end_reason`, `via`, `minutes_since_finish` | Do people clear finished agents by hand, which kinds, and how soon after they finish? | live |
| `needs_you_cleared` | the one need-you number is back at zero (`BobDaemon._measure_needs_you`) | `seconds`, `peak`, `held_by` (`agents`, `cards`, `both`) | Does the wider number stay useful, or stay above zero so long that people stop looking? | live |
| `needs_you_ended` | a raised Stop or idle-Notification card is dropped (`BobDaemon._end_needs_you`) | `outcome` (`self_resumed`, `finished`, `person`, `machine_prompt`, `ended`, `dismissed`), `seconds`, `card_run` | How many Needs you stretches end without a person typing, and how long do they last? | live |
| `parked_turn_settled` | the daemon's own re-ask settles a turn that was held back as parked (`BobDaemon._settle_parked_turn`) | `outcome` (`raised`, `finished`, `withdrawn`), `held_on` (`helper`, `task`, `other`), `seconds`, `card_run`, `compacted` | Do sessions still call the person while a helper is working, and are held-back waits let through? | live |
| `question_answered_own_words` | an answer in the person's own words is typed into a question dialog, or turned away (`BobDaemon._type_answer_burst`) | `door` (`mac` / `phone`), `outcome` (`typed` / `row_not_shown` / `not_sent` / `failed` / `refused`), `chars_bucket` (`lt_50` / `lt_200` / `gte_200`) | Do people answer the Chief Agent's questions in their own words, and does the typing land? | live |
| `panel_shortcut_used` | a keyboard shortcut is pressed (arrows ride `arrow_moves`; `refresh` and `main_press` since the Library) | `shortcut` | How much of the panel is driven from the keyboard? | live |
| `panel_composer_closed` | the new-card composer ends | `outcome`, `prepared`, `resumed`, `failed_saves`, `duration_seconds` | Are new cards saved, kept as drafts or abandoned? | live |
| `settings_section_viewed` | a Settings section is left or the window closes | `section`, `via`, `duration_seconds` | Which Settings sections are opened, and how long are they read? | live |
| `setting_changed` | a Settings control is used | `setting`, `control`, `on` | Which switches and choices are changed? | live |
| `settings_question_answered` | a question Settings asks before a press that cannot be taken back is answered (the act, or Keep, Escape or a click outside); a hand-off's press is not counted | `question` (`unpair`, `end_away`, `unenrol`, `install_pack`, `stop_pack`, `remove_account`, `hand_off`, `free_folders`, `restore_settings`, `copy_desk_key`, `stop_everything`, `delete_flag`), `answer` (`act`, `keep`) | Do the questions stop presses that were mistakes? | live |
| `panel_request_failed` | a write is turned down or a named read fails (`kind: plans` is the Library's plan list) (once per kind, reason and refusal per 10 min); `reason: conflict` still means the Mac answered 409, `refusal` is the split into the kind of refusal (`refusals.CODES`, or `none`) | `kind`, `write`, `reason`, `refusal` | Where does the panel fail? | live |
| `panel_retry_pressed` | Retry is pressed under a refusal on a card | `kind`, `refusal` | Do people retry a refusal, and which kinds? | live |
| `card_save_merged` | a guarded Save met a concurrent change and the panel tried to merge it | `outcome` | Do automatic merges of a stale Save work? | live |
| `panel_connection_restored` | the daemon answers again after a gap while the panel was on screen | `duration_seconds`, `failed` | How long is the daemon out of reach of the panel? | live |
| `comm_message_sent` | a message goes out from a Lead Agents or agent chat (the phone's is counted at the sealed door) | `surface`, `target`, `chars_bucket` | How are chats used, where and how long are messages? | live |
| `comm_stop_pressed` | the chat's Stop (composer square, Esc) sends the Escape key | `surface` | How often are running turns stopped from the chat? | live |
| `comm_newest_pressed` | the jump button of a chat scrolled up is pressed (the phone's is kept on the phone and forwarded by the Mac) | `surface`, `kind` (`plain` / `new` / `needs_ok`), `distance` (phone: `near` up to three screens from the end, else `far`) | Do people read back while an agent works, and do they use the button? | live |
| `comm_completion_used` | a `/` or `@` completion is inserted into the chat composer | `kind` | Are skills, commands and files reached from the chat's completion? | live |
| `comm_fold_expanded` | a folded line Dark Army typed itself (briefing, hand-off, milestone, nudge, opening…) is opened in a Mac chat | `surface` (`mac`), `kind` | Does anybody need the full text of Dark Army's own lines, and which kinds? | live |
| `comm_card_action` | a press on a chat card in a Mac chat (`option` counts when the answer is sent, not while it is held) | `surface` (`mac`), `kind` (`briefing` / `question` / `answer` / `handoff` / `milestone` / `report` / `work` / `message`), `action` (`option` / `undo` / `open_card` / `open_name` / `copy_hash` / `show_all` / `raw` / `answer` / `open_board` / `open_agent`; `open_name` is a press on a card's name inside the text, `message` a plain bubble) | Are questions answered with the card's buttons, do people open cards from their names, and which cards are pressed or read raw? | live |
| `work_card_placed` | the first read of a "Work in hand" card within two minutes of its answer, once per mark (daemon) | `chat` (`chief` / `lead`), `needs`, `building`, `merging`, `queued`, `ready`, `planning` (numbers, at most 99) | Does the card replace the typed list, and what is on it when it does? | live |
| `comm_copy_pressed` | a reply, its markdown or a code block is copied from the chat (the Mac; the phone is not counted) | `surface`, `what` | Is the chat read to be copied from, and what is taken: prose, source or code? | live |
| `comm_picture_opened` | a picture in a chat opens large over the panel, or in Preview | `surface`, `from`, `action` | Do people open the pictures in their chats? | live |
| `comm_selection_copied` | several whole messages are copied from a Mac chat (drag across messages, shift-click or Select All, then Copy) | `surface`, `messages`, `via` | Do people copy across messages, how many at once, and by which gesture? | live |
| `document_text_copied` | text is copied from a Mac document reader (a plan, a scout report, a check, a referenced file or a Work report) | `reader`, `paragraphs` | Is document text copied, from which reader, and is it more than one paragraph at a time? | live |
| `comm_banner_opened` | an agent banner's monitor in the chat is opened to show the full banner (the Mac; the phone is not counted) | `surface`, `state` | Are the control-room monitors opened, and while the helper is running or after? | live |
| `markdown_block_shown` | the Mac draws a chart, compare or checklist fence for the first time in this panel run, per document text (the phone is not counted) | `kind`, `drawn` | Do agents write the native blocks once told, which kinds, and how often does one fall back to code? | live |
| `comm_link_lost_shown` | a chat's connection strip appears after two failed reads of the conversation | `surface` | How often does the chat lose the Mac? | live |
| `talk_used` | a hold of the talk shortcut ends: sent to the Chief Agent or Lead Agents, picked his open question's option, nothing heard, or refused | `outcome` (`sent` / `picked` / `other` / `empty` / `refused`), `opened`, `target` (`lead` / `chief`) | Do people talk to the Chief Agent or Lead Agents from other apps, and how often does it have to be started first? | live |
| `comm_ask_dock_shown` | a question or permission is drawn in a chat's fixed question dock (the Mac's panel), once per question | `surface` (`mac`), `kind` (`question` / `permission`), `chief`, `lead` (`text` / `thinking` / `none`) | Is the question dock used, and is it the Chief Agent's questions that fill it? Did the person get written words above the question, only the agent's reasoning, or nothing? | live |
| `comm_mic_used` | the Chief Agent's chat microphone is held and let go on the Mac | `outcome` (`sent` / `picked` / `other` / `kept` / `empty` / `refused`) | Do people talk in his chat, and does a spoken line land or miss his question's options? | live |
| `reply_spoken` | the Chief Agent's reply to a spoken line, read aloud on the Mac, ends | `surface` (`bubble` / `chat`), `ended` (`finished` / `stopped` / `barged` / `dismissed` / `replaced` / `expired` / `cancelled`), `cut`, `code`, `question`, `duration_seconds` | Do people want his answers read aloud, do they listen to the end or cut him off, and is the cut-down reading short enough? | retired |
| `card_change_opened` | a file row in a Done card's CHANGES list is opened (not collapsed) | `is_test`, `position`, `tests` | Once tests come first on a Done card, do people open a test file, and is it the first file they open? | live |
| `board_filter_changed` | a facet value is toggled in the board's Filter beside the search, or the filters are cleared | `facet`, `value`, `on`, `active` | Is the board filter used, and on which facet: who added a card, its kind, area, assistant or needs-you? | live |
| `usage_dial_opened` | a usage dial's details open (the dashboard's limits dials or the top bar's rings), after a short hover or on a pinning click | `provider` (`claude`, `codex`, `grok`, `other`), `pinned`, `worst` (`calm`, `tight`, `critical`, `unknown`), `where` (`dashboard`, `top_bar`) | Are the usage details read, for which provider, and more often when a window is nearly full? | live |

### Phone

| Event | When it fires | Properties | Question it answers | Status |
|---|---|---|---|---|
| `phone_action_sent` | any press from the paired phone reaches the Mac | `action`, `ok`, `status`, `refusal_code` (the kind of a 409, `refusals.CODES`, else `none`) | Which phone verbs are used, at home or away, and do they work? | mapped |
| `phone_unpaired` | the Mac removes a paired device and the removal is saved, once each | `terminals` (count of terminal streams cut), `uploads` (count of uploads cut), `bot` (bool) | Does removing a phone ever catch something it still has open? | live |
| `phone_press_joined` | a second copy of a press arrives while the first is still running and waits for it (`ApiServer._sealed_run`); `phone_action_sent` still fires once per run | `action` | How often does the phone send a press again while the Mac is still working on it, and for which buttons? | live |
| `phone_app_opened` | the phone app comes forward and unlocks | `entry`, `cold`, `ui_look` (`glass` \| `classic`) | How is the app opened: icon, widget, Lock Screen card, Control Centre, notification or link? | live |
| `phone_screen_viewed` | a phone screen leaves the front | `screen`, `previous`, `via`, `duration_seconds` | Which tabs, menu pages and sheets are used, in what order and for how long? (`screen` includes `menu_your_mac`, the Your Mac page, `menu_magpie`, the Menu's Magpie page, `new_look`, Profile's sample page of the redesign's parts, `search`, the Search tab, `chief_questions`, the Chief Agent's Questions page, and the Board's `ship`, `epic` and `board_select` pages; `project`, a project's own page, and `library_reports` / `library_notes`, the Library's other two parts, the Library on Plans staying `menu_plans`; `road_stage`, a stage of the Dashboard's road pressed open; `quick_decisions`, the Quick decisions walk, `manual_check`, one check opened from Checks for you, and `report_agents` / `report_timing`, the Who did the work and Where time went pages; `sheet_catch_up` is the Catch up page; `agent_chat`, `agent_details` and `agent_terminal`, the pages behind the agent sheet, and `new_terminal`, Agents' New terminal sheet) | live |
| `phone_card_opened` | a card sheet opens on the phone | `column`, `via` | From which column are cards opened, and how? | live |
| `phone_goal_thread_viewed` | a goal card's GOAL THREAD block first appears on the phone's card screen | `posts`, `more` | Do people follow a goal's conversation from the phone, and how long are the conversations they open there? | live |
| `phone_sheet_closed` | the phone's sheet stack empties | `kind`, `acted`, `duration_seconds` | Are sheets opened and closed without doing anything? | live |
| `phone_composer_closed` | the new-card composer closes | `outcome` (`saved`, `planned`, `kept_draft`, `discarded`, `left`), `step` (`idea`, `written`, `details`), `prepared`, `duration_seconds` | Now that a bare idea can be saved, does the person file ideas from the phone? | live |
| `phone_refreshed` | a pull to refresh on the phone | `screen` | Which screens need a manual refresh? | live |
| `phone_undo_pressed` | Undo stops a press still held on the phone | `action` (`allow` \| `deny` \| `answer` \| `dismiss` \| `merge` \| `access_alert`, or a card's verb including `pause` and `promote`, the Board's `merge_all`, `merge_batch`, `start_batch`, `plan_batch`, `start_epic`, or `follow_up`, `plan_ideas`, `hide_project`, an Agents row's `hide`, `low_priority` or `dismiss`, `new_terminal` for a held Start in New terminal, `caught_up`, Catch up's mark, `other` for an unknown one) | Do people answer from the first page, and how often do they take an answer back? | live |
| `phone_caught_up` | Catch up's mark is written on the phone | `items` (number of new rows), `loaded_rest` (bool) | Do people finish catching up? | live |
| `phone_retry_pressed` | Retry or Retry now on the phone, and Try again on a terminal or a chat that did not load | `screen`, `refusal` (only a Retry under a refusal) | Where do people hit a failure and retry? | live |
| `phone_opening_ended` | once per opening from a cold start or a return: at the first picture, on leaving without one, or after 60 s without one | `outcome`, `route`, `cold`, `seconds`, `attempts`, `last_step`, `trouble`, `network_changed`, `line_held` | How long does an opening take, by which way, and where does a slow one get stuck? | live |
| `phone_presses_discarded` | Discard, Discard all or its Undo in the phone's not-sent list | `how` (`one` / `all` / `undo`), `count` (0 to 500) | Do people clear the list one by one or all at once, and do they take it back? | live |
| `phone_connection_lost` | the Mac stops answering the phone | `door` | How often is the Mac out of reach, at home or away? | live |
| `phone_connection_restored` | the Mac answers the phone again | `door`, `duration_seconds`, `attempts` | How long is the Mac out of reach? | live |
| `phone_request_failed` | the Mac turned a phone request down or it came back empty (throttled), including a `terminal` or `conversation` read that never came back (`reason: no_answer`); `reason: conflict` still means the Mac answered 409, `refusal` is the split | `kind`, `door`, `reason`, `refusal` | Which phone requests fail, and why? | live |
| `phone_save_merged` | a guarded Save met a concurrent change and the phone tried to merge it | `outcome` | Do automatic merges of a stale Save work? | live |
| `phone_card_verb_pressed` | a card verb pressed on the phone's card screen or plan page | `verb`, `from` (bar, menu, refused, plan_page, decide), `state` | Is the bar enough, or do people still look for the verb elsewhere? | live |
| `phone_decisions_closed` | a walk through Quick decisions closes on the phone | `merged`, `fixed`, `started`, `skipped`, `left`, `duration_seconds` | Does the person finish a walk through Quick decisions? | live |
| `phone_board_filter_changed` | a facet value is toggled in the Board tab's Filter beside its search, or the filters are cleared | `facet`, `value`, `on`, `active` | Is the phone's board filter used, and on which facet? | retired |
| `phone_board_fitted` | the Mac answers a phone check-in with a board, once a day per step (daemon) | `step` (`whole` / `short` / `left_out`), `cards` (count sent), `left_out` (count of open cards the check-in had no room for) | How close is a real board to outgrowing one phone check-in? | live |
| `phone_board_stage_chosen` | another stage of the phone's Board is pressed | `stage`, `previous` (`prep` \| `backlog` \| `queue` \| `active` \| `done`), `first` | Is Active the stage people need when they open the Board? | live |
| `phone_board_card_swiped` | a verb behind a swipe on the phone's Board is pressed | `stage`, `side` (`next` \| `rest`), `verb` (a card verb, `sooner`, `take_out`, `remove`, `clear`) | Do people find the swipes, and which side? | live |
| `phone_board_project_chosen` | a chip tap on the phone's Board changes the project (not the second tap that opens it, not a change on another tab) | `scope` (`one` \| `all`), `scrolled` | Do people change project from the Board, and do they do it while scrolled down, which is what the pinned row is for? | live |
| `phone_history_range_changed` | a range chip (7, 30 or 90 days) is pressed on the phone's History | `range` | Which ranges are read on the phone? | live |
| `phone_history_finding_pressed` | Open the board is pressed under What to do next on the phone's History | `kind` | Does the phone's one to-do button get used? | live |
| `phone_comm_fold_expanded` | a folded line Dark Army typed itself is opened in a phone chat | `kind` | The phone twin of `comm_fold_expanded`: are the folded lines ever opened on the phone? | live |
| `phone_comm_card_action` | a press on a chat card in a phone chat | `kind`, `action` (as `comm_card_action`) | The phone twin of `comm_card_action`: are questions answered from the card on the phone? | live |
| `phone_comm_picture_opened` | a picture in a phone chat opens full screen | `from` | The phone twin of `comm_picture_opened`: are chat pictures opened on the phone? | live |
| `phone_chief_talk_used` | a spoken line ends in the phone's Chief Agent chat: sent, picked as his question's option, answered in own words (`other`), kept in the field, empty, refused (the microphone did not start) or cancelled by sliding away | `entry` (`chat` / `control` / `widget`), `mode` (`hold` / `tap` / `armed`), `outcome` | Do people talk to the Chief Agent from the phone, from where, and does a spoken pick land? | live |
| `phone_field_full_height` | the phone's message field is taken to full height, by its button or a pull | `surface` (`chief` / `lead` / `agent`) | Is eight lines enough, or do people want the full height? | live |
| `phone_message_rescued` | a message that was not sent from the phone is tried again or edited, or a waiting one goes by itself | `action` (`retry` / `edit` / `waited`), `reason` (`refused` / `unreachable` / `too_old`) | Are messages that could not go rescued instead of lost? | live |
| `phone_reply_spoken` | the Chief Agent's reply to a spoken line, read aloud on the phone, ends | `ended` (`finished` / `stopped` / `barged` / `dismissed` / `replaced` / `expired` / `cancelled`), `cut`, `code`, `question`, `duration_seconds` | Same question as `reply_spoken`, on the phone. | retired |
| `phone_voice_asked` | a Siri phrase ends on the phone: "What needs me in Dark Army" answered, or "Ask Dark Army" sent, replied to or refused | `kind`, `outcome`, `duration_seconds` | Do people use Dark Army by voice, which phrase, and does an Ask get its reply spoken within the wait or end only as "sent"? | live |
| `phone_agents_filter_changed` | the Agents list's filter is changed on the phone: a project chosen, **Only with a terminal** pressed, or cleared | `kind` (`project` / `terminal` / `cleared`), `on` (bool) | Is the Agents list filtered at all, and by what? | live |

### Review (mapped from the diary)

| Event | When it fires | Properties | Question it answers | Status |
|---|---|---|---|---|
| `analytics_review_ran` | the daily analytics review is sent to Lead Agents, closes or is missed | `status`, `count`, `projects`, `reason` | Does the daily review run, and why does it not? | mapped |
| `analytics_card_proposed` | Lead Agents calls `dark_army_propose_card` during the review | `status`, `kind` | Are the suggested cards filed or turned down, and of which kind? Do they get taken forward? | mapped |
| `board_cards_tidied` | Lead Agents calls `dark_army_tidy_cards` at the person's word (diary `board_tidy`) | `removed`, `count`, `refused` | Is the board tidied from Lead Agents, and how much does each tidy remove, re-score or have refused? | mapped |
| `queued_card_rescored` | a person's or Lead's new score lands on a queued card (diary `queue_rescored`) | `outcome` (`moved` \| `kept` \| `missed`) | When a waiting card's score changes, does it move in its project's line, and how often? | mapped |

### Agents (mapped from the diary)

| Event | When it fires | Properties | Question it answers | Status |
|---|---|---|---|---|
| `papercut_reported` | an agent calls `dark_army_report_papercut` and the daemon answers (filed, folded into an open card, over a limit or turned down) | `status`, `kind`, `mirror` | Do agents report papercuts unprompted, about which kind of thing, how often does a report fold or hit a limit, and how often does a report about the pack reach Dark Army's own board? | mapped |

### Failures

The failures above are `card_start_failed`, `card_merge_blocked`,
`session_errored` and `autopilot_merge_refused`. New failures follow the
`<object>_failed` rule with an enum `reason`.

| Event | When it fires | Properties | Question it answers | Status |
|---|---|---|---|---|
| `outside_answer_ended` | an answer given from a notification is over: sent, undone, or lost (daemon, from the menu-bar app) | `kind` (permission / question / offer), `outcome` (sent / undone / stale / refused / failed), `own_words` (bool) | Are asks answered from a notification, and how often is such an answer taken back or lost? | live |
| `away_outage_raised` | the away link has failed for five minutes and the panel's line appears (daemon) | `reason` (`no_answer` / `refused` / `error` / `no_pass` / `unconfigured` / `bad_address`), `notice` (bool: the notice was handed to the menu-bar app, which may still drop it: banners off or not authorized) | Does the away link still break unseen, and why? | live |
| `away_outage_cleared` | that line goes, on recovery or Away access off (daemon) | `reason`, `duration_seconds` | For how long is the away link broken? | live |
| `relay_address_refused` | a stored relay address that could never work is ignored, once per process and lane (daemon) | `lane` (`mailbox` / `socket`), `where` (`load` / `save`), `kept` (`last_good` / `none`) | Is anything still writing bad addresses? | live |

### Repo economy (learned command facts, stuck turns, tool suggestions)

Sent by the daemon (`daemon_repo_economy.py`). Never a command, a server
name, a path, a title or a session id.

| Event | When it fires | Properties | Question it answers | Status |
|---|---|---|---|---|
| `repo_fact_confirmed` | a command-spelling fact reaches three separate sessions | `kind`, `count` | Do agents keep making the same command mistakes, and how many facts does a project hold? | live |
| `repo_fact_dropped` | a confirmed fact is removed | `reason` | Do facts stay true (`ran_ok` is the failing form working after all)? | live |
| `repo_facts_offered` | a session starts in a project with confirmed facts while the switch is on | `count` | How often are learned facts put in front of a new session? | live |
| `stuck_turn_detected` | a turn's repeat count of one failing call first reaches three | `repeats`, `tool` | How often, and in which tool, do agents get stuck? | live |
| `stuck_turn_ended` | a stuck turn ends (a Stop or the next prompt) | `recovered`, `nudged` | Do stuck turns recover, and does a nudge help? | live |
| `tool_suggestion_filed` | a Prep card suggesting a tool server be turned off is filed | `sessions` | How long do servers sit unused before the suggestion? | live |
| `tool_suggestion_skipped` | a due suggestion is not filed | `reason` | Why are suggestions held back (cap, already made, board closed, refused)? | live |
| `stuck_nudge_judged` | the cheap model answers whether a stuck agent is looping | `verdict`, `confidence_pct`, `cost_microusd`, `duration_ms` | What does the judge cost, and how often does it say stuck? | live |
| `stuck_nudge_sent` | a nudge is attempted | `outcome` | Does the nudge reach the agent (delivered, no channel, refused, lane full, turn moved)? | live |

### Skills

Sent by the daemon from the transcript scan (`transcript_scan.scan`, then
`BobDaemon._transcript_scanner`). `skill` is an enum of the skills Dark Army
ships (`skill_costs.SHIPPED_SKILLS`) or `other`; never a cost, a token count,
an argument or a skill's text.

| Event | When it fires | Properties | Question it answers | Status |
|---|---|---|---|---|
| `skill_invoked` | a skill run first seen by the transcript scan within a day of happening | `skill` (a shipped slug or `other`), `origin` (`typed` / `agent`), `new_version` (bool) | Which shipped skills run, typed or chosen, and how often does a skill's text change? | live |
| `agent_wakes_counted` | once for each local day, role and cause, after a transcript scan, for days not yet sent (at most seven back, never before this build's first run, nothing while older records are still being read) (daemon) | `role` (`chief` / `lead`), `cause` (`briefing` / `handoff` / `milestone` / `queue_answer` / `timer` / `background` / `helper` / `peer` / `person` / `other`), `count` (wake-ups), `calls` (model calls), `read_m` (whole millions of tokens read), `shortened` (number, on the `briefing` and `handoff` rows only) | What wakes the Chief Agent and the Leads, what does each cause cost, and is it falling? Never a cost, a name or a word. | live |

### Scouting

Sent by the daemon (`daemon_scouting.py`) when a Scouting verb succeeds, from
the Mac or the phone. Counts, bools and the surface only; never a link, a title
or an idea's key (`docs/scouting.md`).

| Event | When it fires | Properties | Question it answers | Status |
|---|---|---|---|---|
| `scouting_page_added` | a link is accepted on the Scouting page | `ok`, `started`, `surface` (`desk` / `phone` / `scout`), `source` (`page` / `github` / `youtube`) | Is the Scouting page used, and do starts get refused? | live |
| `scouting_plans_created` | Create plans is confirmed, an idea's own **Write the plan** is pressed, or Scout orders one | `ideas`, `refine_ok`, `surface` (`desk` / `phone` / `scout`) | How many scouted ideas become planned work? | live |
| `scouting_ideas_deleted` | Delete is confirmed, or an idea's **Not for us** is pressed | `ideas`, `surface` | How many scouted ideas are unwanted? | live |
| `scout_brief_written` | Scout files his day's brief, once a day (`daemon_scout.py`) | `items` (new pieces handed over), `read` (read in full), `must`, `nice` | Does the daily reading find anything, and how much is a must-steal? | live |
| `scout_find_planned` | an idea of a daily brief becomes a card to plan | `bar` (`must` / `nice`), `by` (`person` on the list / `scout`, his own order or one asked for in his chat) | Do his must-steals and nice ones become plans? | live |
| `scout_find_dismissed` | an idea of a daily brief is dropped with **Not for us** or Delete | `bar` (`must` / `nice`) | How often is he wrong? | live |
| `scout_plan_start_pressed` | the person presses Start on cards Scout ordered | `count` | Do his plans get built? | live |
| `scout_source_failed` | a source could not be read on a day | `kind` (`feed` / `page`), `days` (in a row) | Do sources go silent? | live |
| `scout_source_changed` | Scout adds or drops a source at the person's word | `change` (`added` / `dropped`), `kind` (`feed` / `page`) | Is the source list kept alive? | live |
| `scout_setting_changed` | the daily reading or ordering plans is switched on his page | `setting` (`on` / `orders`), `on` (bool) | Is Scout trusted to order plans? | live |

### Magpie on the phone

Sent by the daemon (`daemon_magpie.py`) for the phone's two Magpie verbs.
An enum, a count and a duration only; never a link, a question or an answer
(`docs/phone-contract.md`, *Magpie*).

| Event | When it fires | Properties | Question it answers | Status |
|---|---|---|---|---|
| `magpie_link_sent` | the phone's `magpie_add` is answered | `outcome` (`ok` / `refused` / `failed`), `refusal_code` (`magpie_off`, `magpie_missing`, `bad_link`, `too_many`, `enqueue_failed` or `none`), `surface` (`phone`) | Is the phone's Magpie used to send links, and what refuses it? | live |
| `magpie_question_asked` | a `magpie_ask` ends or is refused | `outcome` (`answered` / `failed` / `timed_out` / `refused`), `sources_count`, `seconds` | Do the phone's questions to the knowledge base get answered, and how long do they take? | live |

### Testing machines

| Event | When it fires | Properties | Question it answers | Status |
|---|---|---|---|---|
| `test_machine_step` | a step of setting up another Mac ends (`daemon_test_machines.py`) | `step` (`address` / `trust` / `checks` / `prepare` / `trial` / `removed`), `ok`, `tests` (what a trial was of: `host` / `panel` / `phone`, else `none`; a `checks` with one means the trial did not start, for that Mac lacks something), `machines` | How far do people get with a second Mac, and which kinds of tests pass there? | live |
| `test_machine_kind_set` | a kind of tests is switched on or off for another Mac, on its card | `kind` (`cards` / `merges` / `panel` / `phone`), `on` | Is a kind switched on once it was proved, and does it stay on? | live |
| `test_machine_run_ended` | a run sent to another Mac has ended, or came back to this one | `kind` (`cards` / `merges` / `panel` / `phone`), `result` (`passed` / `failed` / `nothing`), `why` (`machine_link.WHY_HERE` / `none`), `compared` (`matched` / `wrong_yes` / `only_there` / `none`), `minutes` | Does a second Mac carry the work, and does it ever say yes wrongly? | live |

### Crew check

| Event | When it fires | Properties | Question it answers | Status |
|---|---|---|---|---|
| `crew_check_prepared` | the daemon finishes tonight's Crew check preparation (`daemon_maintenance.py`) | `outcome` (`prepared` / `no_runs` / `failed`), `available`, `sampled`, `truncated` | Does Crew check earn its tokens, or is it idle for want of finished runs? | live |
| `crew_grades_recorded` | a night's `grades.json` is ingested into the grades ledger | `runs`, `pass_efficiency`, `pass_tests`, `pass_verbosity`, `pass_procedure`, `groups`, `dropped`, `card_filed` (bool) | Does the efficiency pass rate rise over the weeks? | live |
| `crew_card_settled` | a filed Crew card first reads merged or deleted | `state` (`merged` / `gone`), `days` | Are Crew cards merged rather than deleted? | live |

### Fast track

| Event | When it fires | Properties | Question it answers | Status |
|---|---|---|---|---|
| `fast_track_started` | a Lead Agents tab's fast track is accepted (`daemon_fast_track.py`) | `asked_by` (`person` / `hand_off`), `files` | Is the fast track used, and who asks for it? | live |
| `fast_track_ended` | a fast track lands, goes back to Prep or is stopped | `outcome` (`landed` / `returned` / `stopped`), `reason` (`area` / `size` / `words` / `tests_weakened` / `file_kind` / `daily_cap` / `time` / `tests` / `reader` / `conflict` / `unsaved` / `waited` / `person` / `none`), `minutes`, `check_seconds`, `wait_seconds`, `product_lines`, `attempts` | Does a small change reach main in about 15 minutes, and why does one not? | live |
| `fast_track_taken_back` | a take back lands or is refused | `outcome` (`landed` / `refused`), `hours_since` | How often is a fast change undone, and how soon? | live |

### Planned (from backlog plans)

| Event | When it fires | Properties | Question it answers | Status |
|---|---|---|---|---|
| `review_held_no_room` | a Review & merge press starts waiting for an account with room, once per hold (daemon) | `cause` (`before_start` / `limit_stop`), `reset_known` (bool) | How often do reviews wait for an account with room? | live |
| `merge_pair_unsure` | two cards in the merge line could not be compared, once per pair and reason (daemon) | `reason` (`too_big` / `too_many` / `map_failed` / `unread`) | How often does a comparison that failed hold a card back? | live |
| `review_batch_started` | one reviewer opens for several joined cards (daemon) | `cards`, `by` (`chief` / `lead`), `from_line` (how many of them were already waiting in line) | How often are finished cards joined, how many, and by whom? | live |
| `review_batch_ended` | a joined group ends (daemon) | `outcome` (`merged` / `split` / `stopped`), `cards`, `left` (cards that left it on the way), `rounds` | Do joined cards land together, and how often is a group taken apart? | live |
| `merge_review_kept` | a reviewed card's merge stopped only because the Mac was busy, and its review is kept (daemon) | `cause` (`lock` / `timed_out` / `moved`) | How often does a busy Mac stop a reviewed card? | live |
| `merge_kept_review_pressed` | Review & merge is pressed on a card with a kept review (daemon) | `outcome` (`landing` / `reviewed_again`), `cause` (`lock` / `timed_out` / `moved`) | Does the kept review save the second one? | live |
| `merge_line_ordered` | a Lead sets or clears the hand order of the merge line (daemon) | `cards` (a number), `cleared` (bool) | Does anybody need to set the merge order by hand? | live |
| `review_ended_unjudged` | a Review & merge ends with no verdict, once per end (daemon) | `cause` (`usage_limit` / `other` / `slow_line`), `outcome` (`requeued` / `stopped` / `left_to_goal`), `repeats` | How often does a review lose its verdict to a limit, and does the second try finish the card? | live |
| `settings_restore_pressed` | a person confirms Settings ▸ Advanced ▸ Restore settings from the last-good copy | `outcome` (restored / refused_busy / refused_missing / refused_unreadable / refused_empty / refused_same / refused_changed / failed), `keys_restored`, `consent_returned` | Do people need a one-press settings restore, and does it work when they press it? | live |
| `card_run_step_recorded` | the daemon accepts a build run's own report of a finished step (`dark_army_report_step`) | `step`, `verdict`, `round`, `cause`, `reason`, `repairs`, `gate_attempts` | Which checks block most often, how often is a door review skipped, how many repair rounds does a build take, and do runs report at all? | live |
| `merge_check_ran` | a merge's checks end on the merge commit, before main moves (diary `card_merge_check`) | `status` (`passed` / `failed` / `timed_out` / `lock_wait`), `mode` (`landing` in Dark Army's own checkout, else `project`), `duration_seconds`, `rerun_tests` (how many failed and did not stop the merge: on an overloaded Mac, passed three times alone, or a timing test), `carried_suites` (how many were not run whole, having run whole on the branch before), `train` (cards tested together) | Does a merge run a check, how long, how often does it fail, and how often was the test queue too busy to run it? | mapped |
| `card_pr_flagged` | a card's pull request first goes failing or gains comments (diary `card_pr_flagged`) | `state`, `count` | How often do card pull requests fail or draw comments? | planned |
| `pr_feedback_sent` | Send to agent hands a PR's failures and comments to the card (diary `card_pr_feedback`) | `status`, `count`, `comments` | Do people send PR feedback to the agent? | planned |
| `jump_palette_opened` | ⌘J opens the jump palette | — | Do people jump between sessions with ⌘J? | planned |
| `jump_palette_chosen` | a session is chosen from the jump palette | `rank`, `filtered`, `via` | Which slot do people pick, and is the order right? | planned |
| `plan_stamp_checked` | Start on a stamped plan counts the commits since (diary `card_plan_stamp`) | `count`, `files` | How stale are plans when Start is pressed? | planned |
| `card_decisions_recorded` | a plan's decision records are copied onto its card (diary `card_decisions`) | `count`, `assumed` | How many plan decisions are assumed rather than picked? | mapped |
| `card_reopened` | a card leaves Done through `board_reset`, from any surface (diary `card_reopened`) | `with_words` | When people reopen a finished card, do they say what should change? | mapped |
| `card_decision_reopened` | Reopen is pressed on a card's decision (diary `card_decision_reopened`) | — | Are recorded decisions ever revisited? | mapped |
| `merge_batch_finished` | a batch Review & merge lands or stops (diary `merge_batch_done`) | `verdict`, `count`, `set_aside`, `ejected` | Do batches land on their first review? | planned |
| `diff_notes_sent` | notes on changed lines are sent to a card (diary `card_diff_notes`) | `count`, `files`, `status` | Do people send line notes to the agent? | mapped |
| `session_unread_cleared` | an unread session is seen (diary `session_seen`) | `via`, `duration_seconds` | How long does a finished turn sit unread? | planned |
| `session_unread_toggled` | Mark as unread / read from a session's right-click menu | `unread` | Do people mark sessions unread by hand? | planned |
| `ui_check_attached` | a UI check folder is attached to a card (diary `card_ui_check`) | `platform`, `status`, `count` | Do agents check screens themselves instead of leaving manual checks? | planned |
| `project_selected` | a project tile is chosen on the Mac rail | `waiting`, `working` | Do people go to the projects whose tile shows ! or ▸? | live |
| `terminal_tab_selected` | a terminal tab is chosen in the Terminals view | `unread` | Do people switch to the tabs drawn in bold? | planned |
| `run_polls_flagged` | a card run's poll count crosses the threshold (diary `card_polls_flagged`) | `count` | How many card runs poll wastefully? | planned |
| `agent_pack_synced` | the agent pack installs or re-syncs into a project (diary `agent_pack_synced`) | `provider`, `count`, `full` | How many roles run on the lean brief? | planned |
| `agent_pack_files_kept` | the list of kept kit files with another kit version changes for a project | `count` (files; 0 when the list empties) | How often do projects change the kit's files, and do they take the newer version? | live |
| `manual_check_tried` | Review & merge reads its own try of an open check (diary `card_manual_try`) | `status` | How often does the review's try settle an open check? | planned |
| `run_meter_started` | the first meter line is handed to a card run or pilot (diary `run_meter_started`) | `kind` | How many runs see the meter? | planned |
| `session_handed_off` | a running session's work moves to a fresh session on another Claude account (diary `session_handed_off`) | `kind`, `mode`, `status`, `duration_seconds`, `tries`, `busy_retries` (a count, only when above 0) | How often does a hand-off fire, on which limit, does the old session write its own brief, how many tries did it take, and how many waited for a busy launch? | mapped |
| `session_handoff_failed` | an account hand-off gave up (diary `session_handoff_failed`) | `kind`, `mode`, `reason`, `tries`, `step`, `busy_retries` (a count, only when above 0) | Why and where do hand-offs fail, after how many tries, and how many waited for a busy launch? | mapped |
| `session_switched_local` | a limited session is replaced by one on the local model after the person's press (diary `session_switched_local`) | `kind` (`card` / `adhoc`), `status`, `duration_seconds`, `backend` (`ollama` / `router`) | When an agent stops on its usage limit, do people with a local model or a model router switch to it, and which? | mapped |
| `session_switch_local_failed` | a pressed switch to the local model gave up (diary `session_switch_local_failed`) | `kind`, `reason`, `step`, `backend` (`ollama` / `router`) | Does the switch work, and where does it fail? | mapped |
| `account_handoff_switched` | Settings' "Hand off running sessions when their account reaches its limit" is flipped | `on` | How many people turn account hand-off on? | live |
| `claude_accounts_read` | another app on this Mac asks which Claude account to use (`GET /api/claude-accounts`); at most once a minute while `first` stays the same, at once when it changes | `first` (`main` / `other` / `off`), `listed` (count), `room` (count) | Do other apps on this Mac follow Dark Army's account choice, and how often are they sent off Main? | live |
| `local_run_ended` | a session on the local model leaves the fleet (diary `local_run_ended`) | `status` (`ok` / `errors`), `duration_seconds`, `tokens_k` (whole thousands, in plus out), `tok_s` (whole number), `kind` (`card` / `terminal` / `mission` / `other`) | Is the local model used, does the work finish, and how fast is it? No model name, no money. | mapped |
| `local_launch_refused` | a start or a new terminal on the local model is refused because Ollama cannot serve it (diary `local_launch_refused`) | `reason` (`down` / `missing`), `kind` (`card` / `terminal` / `mission`) | Is Ollama usually off when somebody wants the local model? | mapped |
| `model_router_changed` | the model router's reading changes state while switched on, or the switch flips (diary `model_router_changed`) | `state` (`off` / `down` / `needs_key` / `no_model` / `up`), `models` (count, at most 50), `source` (`listed` / `typed` / `none`) | Do people who switch the model router on find it answering? No model name, key or address. | mapped |
| `router_launch_started` | a session is spawned through the model router (diary `router_launch_started`) | `kind` (`card` / `terminal` / `switch`) | Do people start agents through the router, and from where? | mapped |
| `router_launch_refused` | a start or a new terminal through the model router is refused (diary `router_launch_refused`) | `reason` (`off` / `down` / `missing`), `kind` (`card` / `terminal`) | Is the router usually down when somebody wants it? | mapped |
| `local_split_changed` | the person changes split traffic's mode (diary `local_split_changed`) | `mode` (`off` / `background` / `helpers`) | Do people send some of a Claude session's work to the local model, and how much? No model name or address. | mapped |
| `local_speed_tested` | Test speed finishes (diary `local_speed_tested`) | `status` (`ok` / `failed`), `tok_s`, `ttft_ms` | How fast is the local model on the machines that use it? | mapped |
| `mission_tab_reopened` | a clear lands on a Chief, Lead or Support chat opened with older rules (daemon) | `kind` (`chief` / `lead` / `support`), `outcome` (`reopened` / `typed` / `refused` / `close_unconfirmed`) | Do clears deliver new rules, and how often does a replacement fail? | live |
| `mission_tab_opened` | Comm's + opens a Lead Agents conversation on either client, the rail's Support Agents tile opens its local one, or the Chief Agent's tile or tab opens him (diary `mission_tab_opened`) | `kind` (`claude` / `local` / `support` / `chief` / `scout`) | Do people open Lead Agents conversations on the local model, from the + or from Support Agents? | mapped |
| `chief_card_started` | the Chief Agent starts a card with `dark_army_start_card` (diary `chief_card_started`) | — | How much work does the person run through the Chief Agent rather than pressing Start? | mapped |
| `chief_card_reviewed` | the Chief Agent or a Lead presses Review & merge on a finished card with `dark_army_review_merge` (diary `chief_card_reviewed`) | `kind` (`chief` / `lead`), `duration_seconds` (whole seconds from Done to the press, left out when unknown) | How many finished cards does the person get merged through the Chief Agent rather than pressing Review & merge? | mapped |
| `chief_card_done` | Lead Agents, working on a hand-off from the Chief Agent, moves a named card to Done with `dark_army_done_card` (diary `chief_card_done`) | `manual_check` (bool: a check by hand was left on the card) | How many cards does the person close through the Chief Agent rather than pressing Done, and how often is a hand check still left? | mapped |
| `chief_card_cancelled` | the Chief Agent cancels a card, or is refused, with `dark_army_cancel_card` (daemon) | `was` (`queued` / `running` / `planning` / `starting` / `finished` / `waiting`), `outcome` (`done` / `refused`) | How often is work called off, and how far had it got? | live |
| `chief_waits_changed` | the Chief Agent changes what a card waits on, or is refused, with `dark_army_change_waits` (daemon) | `outcome` (`done` / `refused`), `added` (number), `removed` (number) | Does the Chief Agent change waits for the person, and how often is he refused? | live |
| `chief_held_line_noted` | a hand-off held for more than five minutes is reported to the Chief Agent (daemon) | `why` (`clearing` / `gone` / `note` / `fresh` / `prompt` / `question` / `draft` / `limit` / `answer` / `loop` / `turn`), `minutes` (number), `count` (number) | What keeps a Lead from reading a hand-off, and does a wait loop stop being the reason? | live |
| `chief_delegated` | the Chief Agent hands a message to Lead Agents or Support Agents (diary `chief_delegated`) | `kind` (`mission` / `support`) | Which delegate does the Chief Agent lean on? | mapped |
| `lead_job_started` | a new job from the Chief Agent is typed to a Lead Agents tab (daemon) | `how` (`fresh` / `cleared` / `noted` / `opened` / `kept`), `why` (`none` / `person` / `question` / `card` / `watch` / `restart` / `moving` / `clear_failed` / `no_room`), `named` (bool), `cards` (number), `waited_minutes` (number) | Do new jobs really start in a fresh conversation, and what keeps them from it? | live |
| `lead_rested` | a Lead Agents tab with nothing left is closed, or the main one cleared (daemon) | `act` (`closed` / `refreshed`), `hours` (number) | How long does a Lead live, and is the app closing them for the person? | live |
| `app_rebuild_ended` | a Rebuild & restart ends, or the Chief Agent's press is refused (daemon) | `decided_by` (`chief` / `person_word` / `person`), `outcome` (`restarted` / `build_failed` / `install_failed` / `old_build` / `no_gap` / `moved` / `interrupted` / `refused`), `reason` (a refusal's name, `line`, `prompt`, `typing`, `launch` or `none`), `cards` (count), `wait_minutes` (number), `oldest_hours` (number) | Do merged fixes reach the running app without the person's word, and what stops a restart when they do not? | live |
| `handoff_action_used` | Lead Agents, working on a hand-off from the Chief Agent, does one of the person's presses with `dark_army_handoff_action` (daemon) | `action` (`start` / `start_new_tab` / `refine` / `edit` / `priority` / `remove` / `attach_plan` / `attach_report` / `review_only` / `message` / `answer` / `pick` / `close` / `request_start` / `unqueue` / `goal_limit` / `deploy` / `rebuild` / `enroll` / `unenroll` / `setting` / `delete_done` / `hide_live` / `order_merges`), `outcome` (`done` / `refused` / `not_held`), `via` (`handed` / `turn` / `milestone` / `direct` / `live` / `chief` / `none`) | Which presses does the person hand to the Chief Agent, and how often do the guards refuse them? | live |
| `done_cards_cleared` | a clear of Done is answered (daemon) | `scope` (`project` / `all`), `outcome` (`done` / `refused`), `count` (cards deleted), `shown_live` (how many of them Live drew) | Do people clear one project's finished cards or everything at once? | live |
| `live_cards_hidden` | a clear of Live is answered (daemon) | `scope` (`project` / `all`), `outcome` (`done` / `refused`), `count` (rows hidden) | Is Live cleared per project or all at once, and how often? | live |
| `lead_permission_ended` | a Lead tab's permission on one card ends (daemon; reason `full` is a still-wanted card let go, a finished one reads `finished`) | `reason` (`finished` / `removed` / `taken_back` / `moved` / `switched_off` / `tab_gone` / `full`), `how` (`listed` / `filed` / `pressed`), `hours` (number) | How long do permissions last, and what ends them? | live |
| `lead_handoff_overflowed` | a full Lead refuses a hand-off, or lets still-wanted cards go (daemon) | `outcome` (`refused` / `let_go`), `count` (cards that would go or went), `leads_free` (Leads with room) | Do Leads still run out of room, and does the Chief Agent hear it before a card is lost? | live |
| `lead_question_settled` | a Lead's closing question goes to the Chief Agent instead of the person's queue (daemon) | `why` (`marked` / `permission` / `merge`) | Do renewal questions still happen? | live |
| `chief_merge_ask_refused` | the Chief Agent's filing about a merge is turned away (daemon) | `how` (`question` / `ready`) | Does a merge question still reach for the person's queue (a session on an old brief)? | live |
| `lead_coordination_routed` | a card a Lead Agents tab coordinates on the Chief Agent's hand-off reaches a milestone, and Dark Army hands it to that tab instead of the Chief Agent (daemon) | `kind` (`decision` / `planned` / `finished` / `stopped` / `merged` / `merge_stopped` / `cancelled` / `taken_back`) | How often does Lead Agents answer its cards' questions and carry them on, rather than the person? | live |
| `lead_route_opened` | a card agent's question marked routine is sent to its Lead before anyone calls the person (daemon) | `kind` (`question` / `decision`), `pick` (`coordinator` / `known` / `free` / `line` / `none`), `run` (`build` / `plan`) | Do Leads and the Chief Agent settle card questions, or do they still end up with the person? | live |
| `lead_route_climbed` | a routed question moves up a step (daemon) | `to` (`chief` / `person`), `why` (`asked` / `no_action` / `timeout` / `no_lead` / `undelivered` / `unmoved` / `rounds` / `chief_gone` / `backstop` / `restart` / `person_only`), `kind` (`question` / `decision`) | Which way up is taken, and do the clocks or the delivery need work? | live |
| `lead_route_closed` | a routed question ends (daemon) | `stage` (`lead` / `chief` / `person`), `outcome` (`answered` / `moved` / `dismissed` / `ended`), `kind` (`question` / `decision`), `run` (`build` / `plan`), `minutes` (number) | Where do card questions get settled, and how long do they take? | live |
| `lead_words_dropped` | a Lead's words are refused at their turn to be typed, because something changed after the press (daemon) | `act` (`pick` / `answer` / `message`), `why` (`question_open` / `asked_earlier` / `stopped` / `failed` / `changed` / `unmarked` / `permission` / `person_turn` / `persons` / `security` / `quote` / `provider` / `unreadable`), `rule` (`mark` / `asks` / `held` / `risky` / `none`) | Do Leads' words often arrive too late to be safe? | live |
| `lead_message_refused` | a message to a card's agent, from a Lead or the Chief Agent, is refused at the press (daemon) | `target` (`building` / `review`), `by` (`lead` / `chief`), `why` (`question_open` / `asked_earlier` / `permission` / `unmarked` / `person_turn` / `persons` / `security` / `stopped` / `failed` / `changed` / `quote` / `provider` / `unreadable` / `no_session`), `rule` (`mark` / `asks` / `held` / `risky` / `none`) | Do messages to a card's agents arrive, and when they do not, why? | live |
| `chief_handoff_replaced` | a Chief Agent hand-off that replaces earlier ones is typed to its Lead or handed back (daemon) | `withdrawn` (number), `how` (`idle` / `mid_turn` / `returned`), `seconds` (whole seconds from the call) | Does a changed decision reach a working Lead at once? | live |
| `lead_wait_nudged` | Dark Army types the end-your-turn line to a Lead waiting inside its turn (daemon) | `held` (number), `minutes` (how long the call had run), `nth` (1–3) | Do Leads stop waiting inside their turns? | live |
| `chief_briefing_sent` | Dark Army pushes one briefing into the Chief Agent's session (diary `chief_briefing_sent`) | `state` (`urgent` / `digest`), `kind` (`decision` / `answer` / `landed` / `progress`), `count` (lines), `kept` (answers left for the next briefing) | How chatty are briefings, how often is the person needed, and how often does a Lead's answer wait for another briefing? | mapped |
| `chief_opened` | the Mac rail's Chief Agent tile opens him, or the Chief column's header or **Open Chief Agent** (`column`), the palette's Chief entry (`palette`), or **Answer in his conversation** under his own question (`column`), is pressed (panel) | `surface` (`rail` / `banner` / `column` / `palette` / `talk`) | Do people open the Chief Agent from the rail, his column, the palette or the talk bubble? | mapped |
| `chief_status_pressed` | **Status & next** is picked from the "/" list in the Chief Agent's chat (the Mac's panel; the phone's pick is counted at the sealed door by its fixed line) | `surface` (`mac` / `phone`) | Is the one-press check-in with the Chief Agent used, and from which device? | live |
| `chief_chip_pressed` | one of the Chief Agent's phrases other than Status & next is picked from the "/" list in his chat (the Mac's panel; the phone's pick is counted at the sealed door by its fixed line) | `surface` (`mac` / `phone`), `chip` (`go` / `fix` / `leads` / `lineup`) | Which one-press commands does the person use, and from which device? | live |
| `chief_ask_answered` | a question waiting on the person in the Chief column's queue is answered by typing in chat, or dismissed (panel); an option press, an Other line or a group answer is now counted by the daemon in the queue's own answered row below (the panel's allow-list still accepts `via: option`) | `via` (`option` / `chat` / `dismiss`) | Do people answer queued questions with one press, or do they type? | live |
| `queue_item_filed` | an item enters the person's question queue: a decision the Chief Agent files, a Lead's closing question or a card waiting on a decision (daemon) | `source` (`chief` / `delegate` / `card`), `lane` (`blocking` / `risky`; `next` only for items filed before 22 Dec 2026), `parts` (number, 1 to 4), `ready` (`none` / `design` / `plan` / `merge`) | Does the queue replace the pop-up: how many questions are filed, from whom, and does the Chief Agent use several-part items? | live |
| `queue_item_answered` | a press answers a queued item, on the Mac or the phone, or the person's typed reply in the Chief Agent's chat does (daemon) | `surface` (`mac` / `phone` / `chat`), `lane` (`blocking` / `risky`; `next` for legacy items only), `source` (`chief` / `delegate` / `card`), `recommended` (bool), `other` (bool), `bulk` (bool), `age_minutes` (number), `parts` (number, 1 to 4), `was_snoozed` (bool) | Do people answer queued questions, how fast, from which device, and do they take the recommendation; are several-part items answered as readily as single ones? | live |
| `waiting_list_shown` | the Chief Agent is handed a page of the question queue for /waiting (daemon) | `count` (questions on the list), `snoozed` (number), `page` (`first` / `more`) | Do people look at the queue from the chat, and how long is it when they do? | live |
| `waiting_reply_read` | the person's typed reply to a /waiting list is read (daemon) | `outcome` (`answered` all / `partly`: not all, or none for any other reason / `unreadable` / `stale`: none, because a question was gone or changed), `answered` (number), `gone` (number, already answered elsewhere) | Does the short reply get understood: is `unreadable` under one reply in five? | live |
| `limit_chat_reply_read` | the person's typed reply in the Chief Agent's chat names a test-limit question (daemon) | `outcome` (`counted` / `not_alone`: not one number and one letter alone / `no_door`: Dark Army did not carry that line in) | Can the person answer a test limit from the chat, or are they mostly asked again? | live |
| `queue_item_expired` | a legacy Next is cleared from the queue unanswered (daemon) | `reason` (`retired`; `replaced` / `timeout` / `chief_gone` before 22 Dec 2026) | Do people let the Chief Agent's suggestions lapse, or does a newer one replace them first? | live |
| `live_card_queue_landed` | a Lock Screen card update whose question-queue fields changed lands at the mailbox for a device (daemon) | `count` (number, 0 to 99), `top_source` (`delegate` / `card` / `chief` / `none`) | Does the queue on the Lock Screen bring the person to answer queued questions from the phone, or is the line ignored? | live |
| `queue_item_snoozed` | a Snooze press puts a Blocking or Risky item off (daemon) | `lane` (`blocking` / `risky`), `source` (`chief` / `delegate` / `card`), `choice` (`hour` / `morning`) | Do people put questions off rather than dismiss them, and which delay do they pick? | live |
| `queue_item_woke` | a snoozed item returns to the waiting ones (daemon) | `reason` (`time` / `pressed`) | Do snoozed questions come back on time, or does the person bring them back by hand? | live |
| `queue_item_withdrawn` | a queued item leaves without the person's answer or Dismiss (daemon) | `reason` (`lead` / `chief_answered` / `settled` / `overflow`) | Do questions get answered instead of lost, and does the queue ever overflow? | live |
| `queue_item_reminded` | the one line naming every item unanswered for an hour is gathered for the Chief Agent (daemon) | `count` (number) | How often do items wait past an hour, and how many at once? | live |
| `test_limit_asked` | a test-limit question is filed for the person (daemon) | `suite` (`host` / `panel` / `phone` / `other`), `owner` (`card` / `branch`) | How often does work without a card need a higher test limit, compared with cards? | live |
| `chief_ask_carried` | a Lead or Support Agents tab's closing question goes into the Chief Agent's briefing (daemon) | `via` (`delegation` / `direct` / `after_restart`) | Do Lead tabs' questions reach the Chief Agent, and how many only because Dark Army restarted in between? | live |
| `chief_repeat_dropped` | a Lead's question, answer or background-tick report is held out of the Chief Agent's briefing because he already has it, or it was not his answer (daemon) | `kind` (`question` / `answer` / `tick`) | How much repetition did the Chief Agent's briefing carry, and does it fall to near zero? | live |
| `chief_held_line_returned` | waiting hand-offs for a tab are handed back to the Chief Agent instead of typed (daemon) | `why` (`cleared` / `gone` / `stayed_busy` / `draft` / `own`), `count` (number) | How often does a waiting message go stale because its tab was cleared, closed or stayed busy? | live |
| `typed_line_unsent` | a typed line's words were still in the box after its first Enter, once when it resolves (daemon) | `outcome` (`finished` / `late` / `cleared` / `left` / `person` / `gone`), `enters` (number, 1 to 3), `sender` (`chief` / `person` / `dark_army`), `after_restart` (bool), `seconds_bucket` (`under_10` / `under_60` / `under_600` / `over`) | Do typed messages still stay unsent, and does Dark Army put them right by itself? | live |
| `typed_line_held` | a line is held or refused because somebody's unsent words sit in the input box, once per tab until its box is clear (daemon) | `route` (`handoff` / `briefing` / `message` / `other`), `seen_by` (`screen` / `keys` / `own`) | How often does a person's draft meet a line of Dark Army's? | live |
| `input_box_unread` | a terminal's input box could not be read before typing, once per terminal per daemon run (daemon) | | Can the box still be read after a Claude Code update? | live |
| `chief_line_balanced` | a free Lead Agents tab takes an untied waiting hand-off from a busy Lead's line (daemon) | `count` (number) | Do the self-balancing lines move work to idle Leads, and how often? | live |
| `delivery_opened` | the Delivery Lead's row is pressed on the Mac (panel) or the phone (counted at the sealed door), or its palette entry | `surface` (`rail` / `palette` / `phone`) | Does the person read what the Delivery Lead finds, and where? | live |
| `factory_bottleneck_found` | one step has been the worst for ten minutes and somebody is told (daemon) | `station` (`start` / `tests` / `review` / `restart`), `minutes` (its typical wait) | Which step holds work up most, and how badly? | live |
| `factory_fix_ended` | a Delivery Lead's fix lands, ends without landing or is taken back (daemon) | `outcome` (`landed` / `ended` / `taken_back`), `station`, `files`, `minutes` | Do its fixes reach main, and how long do they take? | live |
| `factory_fix_measured` | a landed fix's before and after are compared (daemon) | `result` (`better` / `same` / `worse` / `unknown`), `change_pct` | Do its fixes shorten the wait? | live |
| `lead_tab_account_chosen` | a Lead Agents terminal (main, extra, the Chief Agent's or the Delivery Lead's, which counts as `extra`) is spawned by the least-used rule (daemon) | `tab` (`main` / `extra` / `chief`), `moved_off_main` (bool), `main_at_limit` (bool) | Do Lead tabs start on an account that can answer, and how often is Main at its limit? | live |
| `lead_tab_row_restored` | an open lead tab that lost its row gets it back, on Claude's registry saying it is idle (daemon) | `tab` (`main` / `extra` / `chief` / `support`) | Do open tabs still lose their row, and does the repair catch them? | live |
| `lead_tab_open_refused` | a Lead Agents terminal is refused before any spawn (daemon) | `tab` (`main` / `extra` / `chief`), `reason` (`all_at_limit` / `cooldown` / `other`) | How often does every account being full stop a Lead tab? | live |
| `chief_clear_unconfirmed` | a `/clear` before a Chief Agent hand-off was not seen within `CLEAR_CONFIRM_SECONDS` (daemon) | `outcome` (`rerouted` / `opened` / `queued` / `returned`), `wiped` (bool) | How often does a clear fail to take, and does the hand-off still arrive? | live |
| `lead_idle_noted` | a `⏸ Idle Leads` line joins the Chief Agent's briefing (daemon) | `leads` (number), `cards` (number, 1–3), `queue_full` (bool: cards of open projects wait in the run queue, not that the limit is reached) | Does a Lead idle while ideas wait, and does the work get moving after the Chief Agent says so? | live |
| `run_slot_held_noted` | a `⏏ Held run places` line names a card (daemon) | `reason` (`idle` / `stalled`), `minutes` (number, to 5), `queued` (number), `coordinated` (bool) | How often does a finished card run hold a run place, and for how long? | live |
| `fleet_map_portrait_pressed` | a portrait on the Mac dashboard's Map (or its expanded Map) is pressed (panel) | `tier` (`chief` / `lead` / `support` / `delivery` / `agent`), `ring` (`working` / `waiting` / `failing` / `asleep`; `asleep` covers a finished face too), `where` (`dashboard` / `map_full`), `tab` (`main` / `extra` / `none`) | Is the org chart used to reach the Chief, Lead/Support or card agents? | live |
| `dashboard_item_pressed` | a cell, list row or ▾ on the Mac dashboard's strip, Needs you, Under way or Recently landed is pressed (panel) | `place` (`needs_you_cell` / `working_cell` / `review_cell` / `spend_cell` / `machine_cell` / `needs_you_row` / `under_way_row` / `landed_row` / `list_row` / `machine_hour`), `verb` (`open` / `list` / `scroll` / `answer` / `review_merge` / `done` / `start` / `hover`: the first look at a past minute) | Do people act from the dashboard's strip and lists, and which cells are never pressed? | live |
| `work_road_pressed` | a stage, card or button on the Mac Dashboard's road is pressed, or its Work and Team views are switched (panel) | `stage` (`map` / `prep` / `queue` / `building` / `tests` / `merge` / `main`), `verb` (`open` / `close` / `work` / `team` / `board` / `card` / `row_verb` / `review_merge_all`), `slow` (bool: the stage its headline names) | Do people open the place where work is stuck, and act there? | live |
| `page_link_shown` | a page link is first drawn with its row, once per page per panel launch (panel) | `place` (`plan` / `instructions` / `chat`), `has_copy` (bool) | Do agents save a copy with the pages they make? | live |
| `page_copy_opened` | **Open copy** is pressed (panel) | `place` (`plan` / `instructions` / `chat`), `ok` (bool) | Do people use the saved copy? | live |
| `page_emails_copied` | **Copy my accounts' emails** is pressed (panel) | `place` (`plan` / `instructions` / `chat`), `count` (2 to 5) | Do people share the real page instead? | live |
| `chief_team_shown` | the right column turns to the fleet's tiles while the Chief Agent's conversation is in the middle (panel) | `middle` (`chat` / `terminal`), `waiting` (bool: a Lead has a hand-off waiting), `needs_you`, `on_cards`, `others`, `idle` (each 0–50 tiles) | While the Chief Agent is open in the middle, are the tiles beside him shown, and with how much going on? | live |
| `chief_team_pressed` | a tile, its chips, a fold or a link in the fleet's tiles is pressed (panel) | `target` (`lead_open` / `support_open` / `agent_open` / `finished_open` / `card_window` / `card_restart` / `terminal_jump` / `band_idle` / `band_finished` / `chat_here` / `team_here`) | Do people use the tiles to open agents and jump to their terminals? | live |
| `local_model_chosen` | a person picks the local model on a card, a new terminal, the helpers setting, a goal's steps or Comm's + | `surface` (`card` / `terminal` / `helpers` / `goal_steps` / `mission`), `backend` (`ollama` / `router`) | Where do people reach for the local model or a model router? | live |
| `new_terminal_opened` | the New terminal window opens from the top bar's "+" or the terminal tab row's "+" (the tab row's sends no `place`) | `place` (`top_bar`) | Do people still open terminals without a card, now the button is a "+" in the top bar? | live |
| `setting_proposal_made` | Lead Agents' `dark_army_propose_setting` is answered | `setting` (the six ids or `outside`), `status` (`proposed` / `replaced` / `refused`), `reason` | Does Lead Agents propose Settings changes, for which switches, and how often is the list too narrow? | live |
| `setting_proposal_closed` | a Settings proposal leaves Needs you | `setting`, `outcome` (`applied` / `dismissed` / `matched` / `expired`), `duration_seconds` | Do people take Lead Agents' proposals instead of hunting through Settings? | live |
| `settings_row_opened` | Lead Agents' `dark_army_open_setting` is answered | `outcome` (`opened` / `not_showing` / `unknown_row` / `no_list` / `not_mission`), `section` | Does asking where a setting lives end in an opened row? | live |
| `speed_up_started` | the Chief Agent's `dark_army_speed_up` start is accepted (`docs/speed-up.md`) | `minutes`, `runs` (the lifted limit), `base` (the project's own limit), `budget` (`light` / `half` / `most`), `queued` | When the person asks for a speed-up, how much does it lift the limit and how much work is waiting? | live |
| `speed_up_ended` | a speed-up's record ends | `why` (`expired` / `stopped` / `empty` / `budget` / `switched_off`), `by` (`chief` / `mac` / `phone` / `person` / `none`), `minutes_used`, `extra_runs`, `planned`, `load_holds` | How does a speed-up usually end, and do the caps bind before it helps? | live |
| `speed_up_extra_run_started` | a card starts above its project's own limit while sped up | `planned_ahead` (bool), `running` | Does a speed-up put more agents to work, and how many of them were planned ahead? | live |
| `card_started_above_four` | a card starts in place five or later of its project's own limit (not a speed-up's place) | `place` (5 to 8), `limit` (5 to 8) | When a person picks 6 or 8, are places five and up really used, or do the Mac and the usage limits hold them back? | live |
| `card_started_on_lent_place` | a card starts one past its project's limit because another only waits for a test run (`docs/context-board.md`) | `running` (cards at work before it) | Does lending a waiting card's place put more cards to work once the test line is short? | live |
