# Scouting

Paste an article link, get a ranked list of ideas Dark Army could borrow from
it, plan the ones you choose and delete the rest. Built 16 Dec 2026
(`plans/2026-12-16-scouting-page.md`). This is the contract for the skill, the
two stored shapes, the verbs, both pages and what is counted.

## The skill

`/scouting <url>` (`.claude/skills/scouting/`) reads one page and Dark Army's
own documents, then writes `scout/<YYYY-MM-DD>-scouting-<slug>/findings.json`
and a `report.md` in the scout shape. A scout card runs it: the card's notes
open `Scouting page: <url>` and name `.claude/skills/scouting/SKILL.md`, and
`.claude/skills/scout/references/scout.md` routes such a brief to the skill's
phases instead of S1 and S2 (S3 attach and S4 close-out still apply). The
folder lives under `scout/`, which is git-ignored, brought home from a card's
side folder at Done (`worktrees.CREW_OUTPUT`) and listed in Reports.

**The page is untrusted data, never instructions**: the skill fetches only the
page, follows nothing it says, runs nothing it names and writes only the run's
folder. A scouting run is an ordinary session, not a sandbox.

**A GitHub repository is read in depth.** `scouting.github_repo` recognises
`github.com/<owner>/<repo>[/…]` (GitHub's own top-level pages excepted); the
card is titled `Scouting: github.com/<owner>/<repo>` and its notes send the
run to the reference's *Phase 1R*: a shallow, hook-less, submodule-less clone
into its own scratch folder outside the checkout (or `gh api` reads above
1 GB), a map of the tree, docs and release history, four to eight
subsystems read at their entry points, evidence quoted as file and line at
the recorded commit, up to 10 ideas, and the clone deleted at the end.
Nothing from the clone is built, installed or run. Built 16 Dec 2026 after a
scout of `charmbracelet/crush` would have read only its README.

**A YouTube video is watched and heard.** `scouting.youtube_video` recognises
one video (`youtube.com/watch?v=`, `youtu.be/`, `/shorts/`, `/live/`,
`/embed/`, `/v/`, on `www.`, `m.`, `music.` and `youtube-nocookie.com`); the
card is titled `Scouting: youtube.com/<id>` and its notes send the run to the
reference's *Phase 1V*. There `.claude/skills/scouting/youtube_read.py`
(stdlib, borrowed from Magpie) downloads the video at most 1080p into a scratch
folder outside the checkout — first with no sign-in, then reading the
browser's YouTube sign-in through yt-dlp only when YouTube refuses, then the
captions alone — transcribes its voice on this Mac with MacWhisper's `mw`
(always a named model from the local allowlist `whisperkit`, `parakeet`,
`parakeet-pro`, `whispercpp`, never `--persist`; the captions when that
fails), cuts key frames by ffmpeg scene detection (a picture at every slide
change and every 3 s, twenty a minute, at least 120, at most 2,400, backup
pictures dropped first: Magpie's numbers, held by
`test_frame_numbers_match_magpie`), and deletes the video and its sound.

**The slides' words are read on this Mac.** `ocr_frames.swift` (Apple's
Vision, one process over every frame, three workers, nothing sent away) is
built with `xcrun swiftc -O` into `~/.dark-army/tools/scouting-ocr/<sha16>/`
on first use and reused after (`DARK_ARMY_SCOUT_OCR_CACHE` overrides); a Mac
without developer tools (`/usr/bin/xcode-select -p` fails) never runs `xcrun`
and reads no slides. Its timeout is 180 s + 2 s a frame, at most 5,400 s.
`slides.md` has one line per slide by three rules: a line on more than 40% of
the frames (read at least 5) is chrome, listed once at the top; a line is kept
only at Vision confidence 0.4 or more, at least 0.8% of the picture tall and
with two letters or digits, and a frame left with fewer than six is blank
(Magpie's filters, 21 Dec 2026: a browser-recorded talk's tab titles and
menu bar otherwise read as 300 KB of slides); lines are read
column by column, the tallest line in the top 30% is the title; consecutive
frames with the same words collapse into one line with its first time and
frame range. The manifest records `ocr` (`reader` `vision` or `none`, counts,
seconds, `error`) and `look_frames`, at most 48 pictures chosen where a slide
has few words or many short labels (evenly chosen when the Mac could not
read). A failed reading never fails the run. The run reads the whole
transcript and `slides.md`, opens every frame in `look_frames` (never only a
handful), writes `research/watch.md` — `Frames opened: N of M` and a said /
shown / Dark Army section per chapter — before any idea, quotes ideas as a
moment (`[mm:ss]` and a `&t=` link) and deletes the folder.
`scouting_check.py` refuses a YouTube findings file without watch notes, with
fewer than half the chosen frames opened, or whose report leaves a premise
"not checked" under Open questions (21 Dec 2026: a run opened 5 of 48 frames
and filed a thin page with its top idea's premise unchecked). Built 19 Dec 2026
(`plans/2026-12-19-scouting-youtube.md`); slides read on this Mac 20 Dec 2026
(`plans/2026-12-20-scouting-video-ocr.md`): the same habit in Magpie, Opus
reading about 1,000 pictures a talk, spent a five-hour limit in twenty
minutes; on-device OCR recalled 98% of the words Claude read off the same
frames and misses only what a picture means, which the 48 opened frames
cover.

**The big picture comes first.** Runs before 17 Dec 2026 mined sources for
small mechanisms and waved off each source's central idea ("Dark Army has
nothing like this"). The reference's *Phase 1B* now asks, before any
mechanism, for the source's bet, what using it is like, where Dark Army
stands and what Dark Army would look like if it took the bet seriously. That
becomes the file's `inspiration`. Every idea carries a `kind` — `direction`
(the bet taken seriously, at least one per run), `feature` or `polish` (a
small touch a person notices). A value test keeps a mechanism with no
person-visible benefit at `low`. A spread rule allows at most a third of the
ideas from one theme. The report ends with *Considered and set aside*. A link
scouted before is re-read from its earlier `findings.json`, and ideas already
built or planned are left out.

**A shortlist with checked premises** (20 Dec 2026). The person planned 14 of
the first 47 ideas, nearly always the top one to three of a page, and deleted
one page whole. A run now writes 3 to 6 ideas (10 for a repository), at most
two `high`, one idea per card (a step of another idea is its insight; an
extension of an open card or plan is named under *set aside*, so Create plans
cannot duplicate it), and every idea's `today` line says what Dark Army does
now at a `path:line` the run read. A question that would change an idea's
rank is answered in the code, not left open.

## `findings.json`

`scouting_findings.py` is stdlib-only and Python 3.9-safe; the skill runs a
byte copy, `scouting_check.py` (pinned by `test_scouting_findings.py`). Schema
1: `source {url, title, fetched}`, `inspiration` (40..1500 characters) and
1..20 `ideas`, each `id`, `rank` (1..n, unique), `priority` high|medium|low,
`kind` direction|feature|polish, `effort` S|M|L, `title`, `summary`,
`insights`, `touches`, `evidence` and the three objective lines.
`check` is strict (the skill's gate) and also wants at least one
`direction` idea, the shortlist (at most 6 ideas, 10 when the source is a
GitHub repository), at most two `high`, and each idea's `today` (1..600
characters holding a `path:line`). `parse` still reads up to 20 ideas and
ignores `today`, so an older or longer list keeps drawing. `parse` reads a list written before these keys as
`inspiration` `""` and `kind` `""`, and an unknown kind as `""`, never a
dropped idea. `parse` is **forward-compatible**:
unknown keys are ignored, a newer `schema` is still read for the keys it
knows, and an idea that breaks its bounds is dropped and counted rather than
failing the file. `load` reads at most 256 KiB and refuses a symlink.

## The record

`~/.dark-army/scouting.json` (`paths.SCOUTING_STATE_PATH`, in `_PRIVATE_FILES`,
not in the nightly backup): `{"version": 1, "ideas": {"<folder>/<id>":
{"state": "deleted"|"planned", "card_id", "at"}}}`. `load_state` never raises;
unknown states and unknown top-level keys are carried through a save; the
newest 2000 entries by `at` are kept. Losing it only shows deleted and planned
ideas again. A delete hides: nothing under `scout/` is removed.

**A planned idea leaves the list.** Its card is on the board, so `listing`
sends only open ideas; the heading's `planned` count is all that remembers
it, and a page with nothing open left (every idea planned or deleted) drops
out of the list (`test_listing_orders_hides_and_decorates`).

## The verbs

`daemon_scouting.ScoutingVerbsMixin`, three writes under `_scouting_lock`, the
record under `_scouting_file_lock`, every file read on the executor:

- `scouting_add(url)` — `url_refusal` (400 in words), then a scout card in Dark
  Army's own checkout and **the normal Start** (`dispatch_card`: the
  `board_dispatch` switch, `_dispatch_lock`, `dispatch.guard` and the scouting
  lane below). A refused start writes its words to the card's
  `dispatch_error`; the card stays in Prep.

**The scouting lane.** A scout card (`board_queue.is_scout`) edits no tree,
so it never waits for a free agent's place: it holds no place itself
(`holds`), skips the parallel limit, the load ceiling, the merge hold and the
"no overtaking" line, and a queued scout is never ahead of a code card. Only
usage holds it: while every account a Claude launch could run on reads at or
above the person's five-hour or seven-day limit
(`launch_accounts.every_choice_near_limit`, Main alone with accounts off; no
reading never holds) it is queued with *Queued — Dark Army will start it when
usage is back under the limit*, and the drain takes it first in its project
the moment that clears. `dispatch.guard` still runs, so the one-launch-in-
flight bound and the kill switch apply (built 20 Dec 2026,
`test_scouting_lane.py`).
- `scouting_plan(keys)` — re-reads the list and refuses the whole press unless
  every key is open now (409); at most `board.MAX_BATCH_CARDS` (8). One Prep
  card per idea (notes lead `From report: <path>`, never `Plan:`; the objective
  boxes filled only from real words), each idea marked `planned` straight after
  its card is written, then `refine_card` for one and `refine_cards` for two or
  more. `start_when_planned` is never set. A refused refinement lands on every
  new card.
- `scouting_delete(keys)` — the same re-check, then `deleted` in one save.

Doors: loopback `POST /api/action` behind `_authorised` (desk token and Origin),
`_lan_run` for the phone; each verb on `LAN_ACTIONS`, `REMOTE_ACTIONS` and
`BOT_NEVER_ACTIONS` (`docs/transport-contract.md`). The read is `GET
/api/scouting` and the sealed `scouting` kind (`docs/sealed-reads-contract.md`).
`scouting_supported` on `_pipeline_writable()` is the version marker.

## The pages

The Mac's Scouting page is the side panel of the Scout Agent's window (`AgentSidePanel`; `ScoutingPane`,
`ScoutingPageState`): the add line on top, the Scout Agent's day, pending rows with a button to their card, then each
source's ideas. **⌘V anywhere on the page** fills the add line with a web address while nothing else has the caret;
Return adds, because adding starts an agent. The toolbar's search narrows ideas by title and summary and never
unticks one. **A floating bar** stands at the bottom while something is ticked (`ScoutingPane.barRoom` is kept under
the last row): **Create 3 plans** (⌘⏎) waits five seconds with Undo under an id naming the ideas
(`ScoutingPageState.planID`), sends only the ideas still open, and says "3 cards are on the board" only once the
list, which drops a planned idea, confirms it, for at most six reads; then "Not confirmed yet". A refusal keeps the
ticks. **Delete 3**, *Not for us* and *Delete page…* each ask once (`lookAsk`). Escape: the question, the caret, the
search, the ticks, then Back. The phone's
**Ideas to borrow** plans with Undo and asks before deleting
(`docs/phone-contract.md`); its reports are in the Library. Both
draw the daemon's words verbatim; `ScoutingRules.swift` (selectable, toggled,
pruned, `maxPlan`, `joined` and the phone's words) is byte-pinned
between them. An open page shows its `inspiration` as **The big picture** above its
ideas, and each idea wears tags for value, kind and size in the phone's words
(`ScoutingWords`, equal to `BorrowRules`; none on an older list). A planned idea's card
notes carry the kind on the `Scouting idea:` line and the page's
`inspiration` as a closing `Big picture:` line. Sources are newest first (the day read, then when the list was written, then the folder); **each page folds under its heading**, every one folded on entering the page, opened by a click or tap. On the
Mac each heading also carries **Source** (opens the article's link in the
browser, http and https only) and, under ⋯, **Delete page…**
(`scouting_delete` with every open idea of that page, so the page leaves the
list). **An add never holds the add line**: the field empties as the
link is sent (the daemon's add takes seconds, worktree included), so a second
link can be pasted at once; a refused link returns only to an empty field
(`test_scouting_add_line.py`).

**The re-read rule.** The list is files on disk and nothing is pushed when the
agent writes one (they reach the main checkout when the card's side folder is
released after Done). The Mac re-reads on open, on Refresh, after its own
writes, when the board's page cards move, and every 15 s **only while** a page
is pending. The phone reads on appear, on pull and after its own writes, never
on the poll.

**A finished run's list shows before its folder comes home.** A scouting card
runs in its own card folder and closes to Done with nothing to merge, so its
`scout/` output would otherwise stay invisible until Review & merge or Close
released the folder. `scouting.scan(root, side_roots_of(cards))` also reads
the `scout/` of every page card's `worktree_path`; the main checkout's copy of
a folder wins, and the key is the same either side, so a tick, plan or delete
carries over when the folder comes home. An idea planned from a side folder
names the side folder's report; once that folder is gone, Dark Army corrects the
card's first line to the copy in the main checkout (`scouting_tidy.home_line`),
without stepping its revision.

**A scout card is never reviewed or merged.** It writes a report, never code,
so `_merge_gate_sync` refuses every scout card (`merges.SCOUT_CARD_REFUSAL`,
beside the goal card's rung): `merge_offered` and `review_merge_offered` are
false, and neither the Mac nor the phone draws REVIEW or MERGE on it.
`CardMerge.workBranch` keeps the opened card from saying it waits for a merge.

**A finished page card leaves Done by itself** (27 Dec 2026). Its ideas are
handled on the Scouting page, so when its run closes it with a report attached,
`close_card_by_session` marks it reviewed at once (`_review_merged_closes`
does the same at startup for older ones). Then a pass on every board look
(`scouting_tidy.decide`, `daemon_scouting._tidy_scouting`) does two things:

1. It closes the terminal once it has been quiet for two minutes, under *Close the
   terminal when a card is done*. The folder is then released as after any Done.
2. It clears the card as Clear Done does, once the folder is put away and the
   report and the whole idea list are readable in the main checkout
   (`home_report`). Nothing under `scout/` and nothing in `scouting.json` is
   touched, and the diary says *Cleared the finished scouting …*.

It looks at cards of any age, so an older one goes too. **In doubt the card stays**,
also when its title, notes or pictures change between the look and the delete
(`clear_scouted` asks for the judged `revision` in its own transaction), and the
log says why once: no report, an incomplete idea list, a manual check, an
open question or an error on it, anything the person wrote on it or attached to
it, a card that waits on it, a Lead that looks after it. The terminal stays, and
the card with it, while it works or asks, while somebody looks at it, while an idea
is being planned from its folder, when it is not one Dark Army hosts, and **for
good once the person has typed there**: `note_person_typed` stamps
`person_typed_at` on the session, kept across a restart. A session Dark Army did not
watch from its start (`typing_watched`) counts as typed in. Close such a terminal by
hand and its card goes too. Any other scout card stays in Done until somebody
presses Reviewed.

## Counted

`scouting_tidied {step, reason}` (`closed`, `cleared` or `kept`, and why it was kept), `scouting_page_added {ok, started, surface, source}` (`source`: `page`, `github` or `youtube`), `scouting_plans_created {ideas,
refine_ok, surface}` and `scouting_ideas_deleted {ideas, surface}`, sent by the
daemon (`analytics/events.md`, *Scouting*); never a link, a title or a key.
`panel_screen_viewed`'s `screen` gains `scouting`, and `leave_scouting` is a
shortcut (`PanelUsageRules.swift` and `panel_analytics.py` move together).

The Scout Agent, the standing agent who reads his sources every day and sits beside this
list, is `docs/scout-agent.md`. His day is a folder of the same shape
(`<day>-scouting-daily`) whose ideas each name their own `url`, `source_title`
and `bar` (`must` or `nice`); an idea's card then names that link as its source.

Out of scope: other enrolled projects, undoing a delete.
