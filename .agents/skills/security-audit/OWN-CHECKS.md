# Dark Army's own checks

Extra checks for a security audit of Mac apps, iPhone apps and assistants, read
beside Cloudflare's method and never instead of it. The wording is Dark Army's
own, prompted by the newer edition of Cloudflare's skill. A check is a question
to put to the source, not a finding: `SKILL.md`, section 11, says when to read
this file and what to do with an answer.

## Mac and iPhone

### M1 Links that open the app
Look at: the link entitlements, the site's association file, the URL schemes and the handler that opens a link.
Must hold: hosts are exact and paths narrow; a plain scheme, which another app can claim, never carries a token or finishes a sign-in; a link opens a screen and does nothing further without a press.

### M2 Found on the local network
Look at: Bonjour adverts and browsing, and the address each listener binds to.
Must hold: an advert holds no secret or personal name; whatever was found proves itself with a key before anything is sent to it; a listener meant for this Mac only binds loopback and checks the Host header.

### M3 Face ID and Touch ID
Look at: every place an LAContext result is used, and every key that requires the person to be present.
Must hold: success unlocks a key used for this exact action, not a plain yes that the code trusts; a changed face or finger ends the key; the account and the action are checked again afterwards.

### M4 Keychain items
Look at: the attributes of each item, its access group, and what happens when a write fails.
Must hold: the tightest lock class that still works, this device only and not synced where the key belongs to the device, and the narrowest group; a failed write never falls back to a file or to preferences.

### M5 Backup and a new device
Look at: what is excluded from backup, and the first start after a restore.
Must hold: tokens and pairings are left out of a backup or are useless elsewhere; a restored copy signs in or pairs again before it acts.

### M6 What others can see
Look at: notifications, widgets, Lock Screen cards, the picture in the app switcher and the clipboard.
Must hold: private words are hidden while the device is locked; a copied secret stays on the device and expires; all of it is cleared on sign-out or unpairing.

### M7 Every road to the network
Look at: the app, its extensions, background sessions, web views, bundled libraries and any transport exceptions.
Must hold: one release rule for certificates applies to all of them, redirects included; no trust added for debugging is left in; an error refuses the connection.

### M8 Files handed to the app
Look at: the handlers for opening, sharing and dropping a file, and saved bookmarks.
Must hold: the item is opened once and checked through that same handle; links and the app's own private folder are refused; access is given back after use.

## Assistants and agents

### A1 Settings that come with a project
Look at: hooks, tool servers, and instruction or settings files that are read from a folder.
Must hold: none of them starts a process, widens a permission or changes an address before the person has trusted that folder.

### A2 Commands allowed without asking
Look at: the rules that allow a command and the code that matches against them.
Must hold: the match is on what will really run, so chaining, substitution, options and a different spelling do not slip through; a command that cannot be read is asked about.

### A3 Approved tools
Look at: how an approval of a tool is stored, and how the credentials of a tool server are stored.
Must hold: an approval belongs to the exact definition of the tool and is asked for again when that changes; a credential goes only to the server it was made for.

### A4 Who said it
Look at: how roles are mapped, and what summaries, shortened history and hand-overs between assistants keep.
Must hold: the source of each piece survives; tool results, notes and other people's words never turn into the words of the system or of the person.

### A5 Output shown in a terminal or a saved view
Look at: every place that writes text from a model or a tool to a terminal, a log, a notification or a page.
Must hold: control sequences are removed, and each view encodes the text for itself.

### A6 Hidden text in files and pictures
Look at: text recognition, transcripts, captions, comments and metadata that reach a model.
Must hold: that text keeps its mark as untrusted, and an action that follows it passes the same check as any other action.

### A7 Code written by a model
Look at: every place that runs code a model wrote, previews included.
Must hold: the code waits for a decision on that exact text and runs without keys, without the person's files and without an open network.

### A8 Filters on every road
Look at: filters and tool rules on the streaming, retry, spare-model and error paths.
Must hold: the same rule applies on each path, to the decoded text; a caller cannot switch it off.

### A9 What leaves the machine
Look at: prompts, traces, analytics, evaluation sets and tool arguments that are sent elsewhere.
Must hold: each receiver gets only what it may see, with secrets removed, and keeps it for a limited time.
