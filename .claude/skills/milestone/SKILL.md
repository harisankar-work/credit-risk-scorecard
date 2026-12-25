---
name: milestone
description: Build one milestone from the implementation plan, with tests, evidence and interview questions.
argument-hint: "[M0 to M9]"
disable-model-invocation: true
---

Build milestone $ARGUMENTS.

1. Read `PROGRESS.md`, this milestone in `docs/IMPLEMENTATION_PLAN.md`, and only the specs it needs. Confirm the previous milestone is complete. If it isn't, stop and say so.
2. State the plan in at most eight lines, including the files you will create or change.
3. Build it. Write tests with the code. Test on the synthetic fixture first, then run on the real data.
4. Run `python -m pytest -q` and `python -m ruff check .`. Fix the cause of any failure. Do not weaken a test to make it pass.
5. Check each "Done when" item separately and quote the evidence. If one fails, mark the milestone incomplete.
6. Update `PROGRESS.md`. Add any departures from the specs to `docs/DECISIONS.md`.
7. Report in the format under "After each milestone" in `CLAUDE.md`.

Do not start the next milestone. Do not open OOT data before M5. Do not commit until the owner agrees.
