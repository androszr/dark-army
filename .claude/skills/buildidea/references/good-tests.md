# Good tests

Read this before you write or judge a test. A project's own rules win.
A good test fails when the thing it names breaks, and only then.

1. Test what a person or a caller sees, through the public side: the screen,
   the answer, the saved file. Never a private helper.
2. One behaviour a test. Its name says which.
3. Extend first: a new row in a table, then a new test, then a new file.
4. No fixed waits. Wait for the thing itself, with an upper bound.
5. No test of source text, document wording or a count of pictures, unless
   that text is itself the promise (a saved format, two copies that must
   match). Then the test says so.
6. Real parts first. Stand in only for what is slow, random or outside this
   computer, never for the thing under test.
7. See it fail for the right reason: its own check, not a missing file or an
   import error.
8. Check the exact result, at the edge where a mistake would show.
9. Never copy the rule into the test and check the copy.
10. No good test possible? Write none, and say so with the reason.

Weak: the style sheet contains "prefers-reduced-motion". It stayed green with
the rule turned upside down.
Good: ask for reduced motion, press the button, expect no animation.

Somebody else breaks the feature on purpose and looks whether your test
notices. A weak new test is repaired or taken out. Older and protected tests
stay, no limit is raised and no check is skipped.
