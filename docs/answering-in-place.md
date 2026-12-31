# Answering in place

Part of the Mac window's contract (`docs/panel-window-contract.md`).

The Mac answers what needs you where it is read: the band at the top of the
Dashboard (`AskBand`) and the list under the coral count (`NeedsYouList`)
draw each entry as an `AskCard`.

| File | Holds |
|---|---|
| `AskRules.swift` | which ask leads, how one may be answered and its words. Byte-equal with `ios/BobPhone/AskRules.swift` from `enum AskShape` down (`test_mac_ask_first.py`) |
| `AskModel.swift` | one `Ask` per Needs you entry, session or queued question. `answerableHere` is decided here alone, never without a proof (question id, request id, the choices, queue id) |
| `AskPresses.swift` | the one holding step in front of the existing answer verbs |
| `AskCards.swift`, `AskBand.swift` | the card and the band |
| `ChiefQueue.swift`, `ChiefOwnQuestion.swift`, `OrderHold.swift` | the queue and his own question in the Chief Agent's column; the order held still |
| `LeadFacts.swift` | the open Lead tabs, their names and projects |

- **Answerable here:** a one-choice question Dark Army can type, a permission
  it can answer, the named choices of an idle agent, an awake queued question,
  a question parked on a card with two or more choices (nothing else open in
  its session; *Read all of it* opens the card where words were left out).
  Several parts open the agent; what cannot be typed shows the daemon's note;
  everything else is one row with one button that opens it.
- **Held, then sent.** Each ask keeps its own `LookPresses`: five seconds,
  its own Undo, never flushed by another press. A second press does nothing.
  When the wait ends the ask is read again (`AskModel.current`): the same
  proof sends, anything else sends nothing and says "This was already
  answered." A queued question near its end goes at once, a risky one after
  one question. Hide and quit flush every held answer (`flush()` beside each
  `LookPresses.shared.flush()`); a direct answer anywhere else drops the held
  one (`drop(session:)`). A question replaced in place while its answer waited
  keeps a quiet line under the new one ("The question changed, so your last
  answer was not sent."), which is no state of the new question and goes when
  put away or when that one is answered. A refusal is kept until answered again, put away or
  gone, with *Try again* only where `RefusalRecovery.move` offers it; a lost
  answer is never resent. **Typed words outlive their question**: when an answer
  that was not sent loses its question, they move into that agent's chat field
  (`CommDrafts.restore`) and the card stays to say so until it is put away; an
  agent with no row has no chat, so the card says the words. The quit half of this holds only while the daemon
  outlives the panel.
- **Undo:** the card's button, ⌘Z (the newest of held answers and the
  window's held press, unless the person is typing), and the window's toast
  where the card it was pressed on is not on screen.
- **The band:** the headline (`AskRules.headline`), the oldest answerable ask
  at the left and up to three beside it (under it below 760pt), "All N",
  "+N elsewhere", Dismiss all and *Next waiting*. With nothing waiting, one
  line with the working count and the soonest finish. A silent daemon dims the whole page once (`WindowScaffold`), never the band again;
  it never says nothing waits before it knows. With the Map expanded only the
  head line stays. The order never changes under the pointer, a held card or
  an open field.
- **Keys:** at the first picture, with nobody typing (in a field or a hosted terminal), a leading question takes
  the keyboard; a permission never does until a click or ⌘J, and a later
  question never does, one replaced in place included. A window really put
  away (hidden or closed, never merely covered) offers it once more on the
  next show, to a leading question only, with the half second starting again. ⌘J moves through the
  cards that can still be answered and past the last goes on to the next thing
  waiting; *Next waiting* and the needs cell go there at once. 1 to 9 mark, Return sends, O writes, Esc lets go
  (Deny on a permission). Only fresh presses, none in the first half second.
  While a card holds it the window's key monitor stands aside
  (`keys.controlFocused`); there is no new monitor. The list takes no keys.
- **The queue:** in the Chief Agent's column, or on his page's Queue side, every answer goes through
  `AskPresses` too (`from: .queue`; *Answer goes to Cipher in 4 s*), several
  parts with their typed lines (`answer(_:parts:from:)`) and a group by its
  exact ids (`answerAll`, else *The list changed. Look again.*). Snooze, Wake
  and Dismiss go at once, each refusal under its item. Nothing re-sorts while
  the pointer, a menu or an open field is on the list (`OrderHold`). A
  half-typed answer, a part's pick and a refusal live until the question leaves,
  also while the Chat side shows (`ChiefQueueDesk`), and an answer still in its
  five seconds on the hidden side is offered Undo by the window's toast, never
  twice (`showing(_:_:)` counts single cards). There (`lookWordsSelect`)
  an answer's words select and their links open (`LookOptionButton`): the button
  lies behind them, and one plain click on the words answers once the time for
  a second click has passed; a drag, a double click or a link never does. What was answered there
  is not repeated on the band or the list (`kept(besides:inQueue:)`).
- A held answer's end is counted as `ask_answered_in_place`.
