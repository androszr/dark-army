**Drive a web check yourself.** Where `package.json` already depends on
`@playwright/test`, start the app on a spare port in the background (`PORT=3999
pnpm dev`), then `pnpm exec playwright test` or `pnpm exec playwright
screenshot http://localhost:3999/<page> manual-check/<date>-<slug>/<name>.png`.
Keep the screenshots and the trace in that folder, list them in `evidence.md`,
and stop the dev server you started: a leftover one holds the port for the
person's own run. Never install anything and never `pnpm dlx`. With no
Playwright, the reason is `no-driver:` naming what you tried, and a Prep
follow-up "add Playwright" is filed.
A project with no `package.json` is not a web app: this paragraph does not
apply there, and no "add Playwright" follow-up is filed.

Any Chrome or Chromium you start yourself, in a file or by hand, passes
`--use-mock-keychain --password-store=basic`; without them macOS can put a
"Keychain not found" message on the person's screen. Playwright already does.
Never change the person's keychain or its settings.
