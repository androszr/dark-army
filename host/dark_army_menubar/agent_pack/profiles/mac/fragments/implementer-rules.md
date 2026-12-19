- **UI on the main actor.** AppKit and SwiftUI state that feeds a view is
  mutated on the main actor; long work (a process, a file walk, the network)
  runs off it and hops back.
- **Tolerant decode** for any new persisted field: a `Codable` key gets a
  default, a `UserDefaults` key is read as optional. A build a person runs
  next week reads what this build wrote.
- **Entitlements and Info.plist move together.** A capability added in code
  (a TCC-gated API, a network server, Apple Events) is declared in the
  plist and the entitlements in the same pass.
- **Never kill or relaunch the person's running app** to check a change
  unless the plan says so; build and test with the package gates.
