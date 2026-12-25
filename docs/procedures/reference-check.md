---
name: reference-check
description: Write the reference checklist for a task before it is built, or check a built task against the approved reference (a design, specification, or worked example) from a fresh session. Use when asked for a reference checklist, a conformance check, or a recheck after fixes. The check changes no files. Not for the broad pre-release audit (release-review).
---
# Reference check procedure

A session that did not build the work compares it with the approved reference and reports every difference. An unrecorded difference is a defect. The owner starts this session, on a different model from the builder where one is available. A reviewer that the builder started and briefed is a useful first pass and does not count.

The reference decides what is built. The checklist only lists what the reference shows, and a plan covers only what the reference cannot show (build order, data, risks, and decisions for the owner).

## 1. Before the build: write the checklist
Run this step only for a task the reference shows. A task with nothing to compare, such as a server-only change, skips it and is checked against its specification.

- Open the reference and work through the task's example in it. Do not read the plan first.
- Write `docs/TASK_CHECKLIST.md`, replacing the previous task's checklist: one checkbox per element, wording, state, and behavior the reference shows for this task. Mark what a later task covers as deferred and name the task.
- Where the reference does not settle a behavior, list it as a numbered question with a suggested answer. Stop and give the questions to the owner before the build starts; a suggestion is not a decision.
- Change no other file.

## 2. After the build: check
Change no project files; keep scratch files in a folder the project ignores, and stop any process you start. Work in this order, so the builder's account does not shape what you look for:

1. Open the reference and the running candidate side by side and work through the task's example in both, using isolated test data. Then work through the checklist.
2. Record every difference in elements, wording, states, and behavior.
3. Only now read the builder's report, any decision record the task added, and [the differences register](../REFERENCE_DIFFERENCES.md). Where the reference shows what the user sees, leave the candidate's source unread until now as well. Mark which differences the register already lists.
4. Read the diff of every existing test the builder changed. A removed or weakened assertion is a defect even when every gate passes. Read each new test file once in full.
5. Run `python3 scripts/verify.py --verify` and quote its `Verification:` line verbatim. If you could not run it, say so; never leave the line out.

## 3. Report
Reply in the conversation; create no report file.

- **Unrecorded differences:** each with where it appears, what the reference does, and what the candidate does.
- **Recorded differences:** the register rows you confirmed, and any row whose reason does not hold.
- **Changed tests:** each changed assertion and whether it still proves the behavior.
- **Fix instructions:** one numbered instruction per defect that the owner can pass to the builder unchanged. State what the reference does; do not paraphrase the reference's wording.
- **Not checked:** browsers, devices, sizes, or cases you did not exercise.

## 4. Recheck
After fixes, check only the items in the fix instructions and anything the fixes touched, plus the tests changed since the last check. Stop after two fix rounds and report what remains to the owner instead of starting a third.

Nothing here marks a task complete. That happens only when the owner, having reviewed the report and decided the register's rows, says so.

This check does not replace the owner's own trial of the work, and it is not the release review.
