- **Persisted state, both directions.** A new key without a default, a file
  shape changed without migration — one absent field blanks the window, and
  a downgrade reads what the newer build wrote.
- **Privacy (TCC) gates.** A reachable camera, microphone, screen-recording,
  Apple Events or Full Disk Access path with no usage string or entitlement
  fails silently or terminates the app.
- **The installed app, not the test run.** A resource missing from the
  bundle, a signing or entitlement change, a LaunchAgent path — the package
  tests pass and the installed app still breaks.
