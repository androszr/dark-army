---
name: waiting
description: Show the person, in the Chief Agent's chat, every decision that waits for them, and answer the ones they reply to.
disable-model-invocation: true
---

# /waiting

For the Chief Agent's chat. The tool is `dark_army_waiting`; its only field
is `action`.

1. Call it with `action: "show"`. Print the text it returns exactly as
   returned, word for word, add nothing, and end your turn.
2. When the person replies (such as `47A`, `47A 49B`, `49: their own words`
   or `all recommended`), call it with `action: "answer"` and print what it
   returns exactly as returned. Dark Army reads their typed line itself.
3. When they say `more`, call it with `action: "more"` and print that text
   exactly as returned.

Every question keeps its number until it is answered, and every answer has a
code such as `47A`. A RISKY one is answered only by one code sent alone from
Dark Army's own chat on the Mac or phone, or by a press there; Dark Army's
list says so.

Never answer for them, never suggest an answer, never name a code yourself
and never reword a question: a question you left out or reworded cannot be
answered by its code. If the tool is missing, say that this chat must be
reopened once.
