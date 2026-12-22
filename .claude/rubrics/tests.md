# Tests

Were the right tests run, were failures followed up, and was a green ever claimed without a run?

A mistake a skill, brief line or check would have prevented still counts: name that file.

## Bands

**1** The tests the work needed were run, every failure was followed up, and the final claim matches a run in the trail.
**0.8** The right tests ran, but one failure was followed up late or one extra full run was spent.
**0.4** A test the change touched was never run, or a failure was left unexplained.
**0.2** The run claimed green with no test run in the trail, or ignored a failing test.

## How to score

Look for test commands in the trail (pytest, swift test, a gate helper) and what followed each failure. A run with no code change needs no tests: score it 1 and say so.
