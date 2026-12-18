import Foundation

/// The Done card's CHANGES list as two groups: the tests the branch added or
/// changed, then everything else.
///
/// The daemon decides which file is a test (`tests_first.is_test_path`),
/// states it as `is_test` on every row and lists the tests first; this rule
/// only splits what it is handed, keeps each row's **listing index** (the
/// diff fetch is by that index into the same list) and owns the words, so
/// the view composes none.
enum CardChangeGroups {
    typealias Row = (index: Int, file: CardChangeFile)

    static func split(_ files: [CardChangeFile]) -> (tests: [Row], rest: [Row]) {
        var tests: [Row] = []
        var rest: [Row] = []
        for (index, file) in files.enumerated() {
            if file.isTest {
                tests.append((index: index, file: file))
            } else {
                rest.append((index: index, file: file))
            }
        }
        return (tests: tests, rest: rest)
    }

    static func testsTitle(_ count: Int) -> String {
        "TESTS ADDED OR CHANGED \u{00B7} \(count)"
    }

    static func restTitle(_ count: Int) -> String {
        "EVERYTHING ELSE \u{00B7} \(count)"
    }

    static let noTestsLine = "No tests changed on this branch."
}
