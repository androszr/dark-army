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
2. When the person replies, in whatever words, call it with
   `action: "answer"` and print what it returns exactly as returned. Dark Army
   reads their typed line itself. Never steer them to a code.
3. When they say `more`, call it with `action: "more"` and print that text
   exactly as returned.

Dark Army says what it did, asks one short question back when a reply could
mean two things, or says that a risky answer waits for one press on the Mac or
iPhone. Print that too, word for word.

Never answer for them, never suggest an answer, never name a code yourself
and never reword a question: a question you left out or reworded cannot be
answered from this chat without a press. If the tool is missing, say that this
chat must be reopened once.
