1. **Main-actor discipline** — UI state mutated off the main actor; a
   blocking wait on the main thread (a synchronous `Process`, file or network
   call in a view body or a menu action). The symptom is a beach ball.
2. **Persisted-state tolerance** — a new `Codable` field without a default;
   a `UserDefaults` key read as non-optional; a file shape changed with no
   migration. One absent key blanks the whole window.
3. **Process and file hygiene** — a `Process` whose pipes are never drained
   (it hangs once the buffer fills); a path built by string concatenation; a
   file written in place instead of atomically.
4. **Lifecycle** — a timer or observer never invalidated; a window
   controller released while its window is open; work started before
   `applicationDidFinishLaunching`.
