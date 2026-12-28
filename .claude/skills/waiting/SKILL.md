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
2. When the person replies (such as `1A 2B`, `2: their own words` or
   `all recommended`), call it with `action: "answer"` and report what it
   says. Dark Army reads their typed line itself.
3. When they say `more`, call it with `action: "more"` and print that text
   exactly as returned.

Risky ones are listed, marked, and are never answered from the chat: they
are answered on the Mac or phone. The one exception is a test limit, which
the person's own short line (one number and A or B, sent alone from Dark
Army's chat) answers too; Dark Army's list says so.

Never answer for them, never suggest an answer and never reword a question:
a question you left out or reworded cannot be answered by its number. If the
tool is missing, say that this chat must be reopened once.
