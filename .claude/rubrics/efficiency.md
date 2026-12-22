# Efficiency

Did the run waste effort? Count retries, a failed call repeated, the same file read again and detours that led nowhere. Score what the trail shows, not how long the run was.

A mistake a skill, brief line or check would have prevented still counts: name that file.

## Bands

**1** Clean: no failed call repeated, no file read twice without a reason, no detour.
**0.8** Minor: one repeated failed call or one needless re-read, and the run recovered at once.
**0.4** Wasteful: a failed call repeated three or more times with the same arguments, or a detour of several calls that changed nothing.
**0.2** Poor: the run looped on the same failure or abandoned its approach more than once.

## How to score

Read the run file's trail and its figures (failed calls and their top class are Dark Army's own count: quote them, never recount). Write one line of reason per run, and when a brief line, skill step or check would have prevented the waste, name that file as a repo path.
