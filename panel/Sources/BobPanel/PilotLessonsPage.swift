import SwiftUI

/// Settings ▸ Advanced ▸ Pilot lessons: the text a goal's pilot reads at its start, with
/// a character count, Save, and the last 30 versions each with Show and
/// Restore. Draws the daemon's report verbatim; it computes only the counter
/// and whether Save and Restore are pressable (`PilotLessonsRules`).
struct PilotLessonsPage: View {
    let actions: SettingsActions
    @ObservedObject var state: SettingsWindowState

    private var report: PilotLessonsReport { state.pilotLessons ?? PilotLessonsReport() }
    private var dirty: Bool { state.pilotLessonsDraft != report.text }
    private var over: Bool {
        PilotLessonsRules.overCap(state.pilotLessonsDraft, limit: report.limit)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            if state.pilotLessons == nil {
                Text(state.pilotLessonsLine.isEmpty ? "Reading the lessons…" : state.pilotLessonsLine)
                    .font(Theme.prose(13))
                    .foregroundStyle(Theme.muted)
            } else if !report.available {
                Text(report.problem.isEmpty
                     ? "Dark Army could not read the pilot lessons."
                     : report.problem)
                    .font(Theme.prose(13))
                    .foregroundStyle(Theme.attention)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                editor
                versionList
            }
        }
        .onAppear {
            if PilotLessonsRules.rereadOnAppear(
                loaded: state.pilotLessons, draft: state.pilotLessonsDraft) {
                actions.loadPilotLessons()
            }
        }
    }

    private var editor: some View {
        VStack(alignment: .leading, spacing: 8) {
            TextEditor(text: $state.pilotLessonsDraft)
                .font(Theme.mono(12))
                .scrollContentBackground(.hidden)
                .padding(8)
                .frame(minHeight: 220)
                .background(Theme.field)
                .clipShape(RoundedRectangle(cornerRadius: Theme.controlRadius))
                .accessibilityLabel("Pilot lessons")
            HStack(spacing: 12) {
                Text(PilotLessonsRules.counter(state.pilotLessonsDraft, limit: report.limit))
                    .font(Theme.mono(11))
                    .foregroundStyle(over ? Theme.attention : Theme.muted)
                Spacer()
                Button("Save") { actions.savePilotLessons() }
                    .clickable(PilotLessonsRules.canSave(
                        draft: state.pilotLessonsDraft, loaded: report.text,
                        busy: state.pilotLessonsBusy, limit: report.limit))
                    .disabled(!PilotLessonsRules.canSave(
                        draft: state.pilotLessonsDraft, loaded: report.text,
                        busy: state.pilotLessonsBusy, limit: report.limit))
            }
            let line = over
                ? PilotLessonsRules.overCapLine(state.pilotLessonsDraft, limit: report.limit)
                : state.pilotLessonsLine
            if !line.isEmpty {
                Text(line)
                    .font(Theme.prose(12))
                    .foregroundStyle(over ? Theme.attention : Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private var versionList: some View {
        VStack(alignment: .leading, spacing: 8) {
            SettingsGroupHeading(title: "Earlier versions")
            if report.versions.isEmpty {
                Text("No versions yet. The first Save makes one.")
                    .font(Theme.prose(12))
                    .foregroundStyle(Theme.muted)
            }
            ForEach(report.versions) { version in
                VStack(alignment: .leading, spacing: 6) {
                    HStack(spacing: 10) {
                        Text("\(version.label) · \(version.chars) characters")
                            .font(Theme.prose(12))
                            .foregroundStyle(Theme.text)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer()
                        if version.current {
                            Text("Current")
                                .font(Theme.prose(11))
                                .foregroundStyle(Theme.muted)
                        }
                        Button(state.pilotLessonsShown == version.version ? "Hide" : "Show") {
                            actions.togglePilotLessonsVersion(version.version)
                        }
                        .clickable()
                        Button("Restore") { actions.restorePilotLessons(version: version.version) }
                            .clickable(PilotLessonsRules.canRestore(
                                dirty: dirty, busy: state.pilotLessonsBusy,
                                current: version.current))
                            .disabled(!PilotLessonsRules.canRestore(
                                dirty: dirty, busy: state.pilotLessonsBusy,
                                current: version.current))
                    }
                    if dirty && !version.current {
                        Text(PilotLessonsRules.dirtyRestoreNote)
                            .font(Theme.prose(11))
                            .foregroundStyle(Theme.muted)
                    }
                    if state.pilotLessonsShown == version.version {
                        Text(version.text.isEmpty ? "(empty)" : version.text)
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.muted)
                            .textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(8)
                            .background(Theme.field)
                            .clipShape(RoundedRectangle(cornerRadius: Theme.controlRadius))
                    }
                }
            }
        }
    }
}
