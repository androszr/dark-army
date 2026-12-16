# Scouting: Ten habits of reliable agent tooling

- **Card:** Scouting: example.com
- **Project:** dark-army
- **Question:** What could Dark Army borrow from Ten habits of reliable agent tooling?
- **Verdict:** Keep a replayable log of every hook payload; two smaller ideas follow.
- **Confidence:** medium
- **Recommendation:** build
- **Sources:** https://example.com/agent-tooling

## Question

What could Dark Army borrow from the article "Ten habits of reliable agent tooling"?

## What was found

1. **Keep a replayable log of every hook payload** (high, effort S) - store raw payloads so a bug replays in a test. Insights: add a bounded ring to event_log; add a replay helper under tools/.
2. **Show a per-card cost badge** (medium, effort M) - surface the run's cost on the tile.
3. **Quiet hours for banners** (low, effort L) - mute banners overnight unless a card is blocked.

## Evidence

The article says every flaky agent bug it fixed began with a saved payload; a visible cost meter changed how people prompted.

## Recommendation

Build the replay log first: it is small and fits the hook handler's architecture.

## Open questions

None.
