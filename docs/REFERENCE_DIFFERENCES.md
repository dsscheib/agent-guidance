# Reference differences

Register of every difference between what was built and the approved reference (a design, specification, or worked example). Build to the reference. A difference may remain only when a written rule excludes it, the plan defers it to a named task, or it is blocked. Existing behavior, a passing test, or a line in a report does not make a difference acceptable.

- **Reason** starts with `Excluded`, `Deferred to`, or `Blocked`, then names the rule, the task, or what blocks it. A difference that will be fixed needs no reason.
- **Owner decision** is `Pending` until the owner answers. Only the owner's confirmation changes it to `Accepted`. `Fix` means close the difference, then delete the row.
- `python3 scripts/verify.py --verify` reads `incomplete` while any row lacks an accepted decision or such a reason, and names the rows.
- When [the reference check](procedures/reference-check.md) has written `docs/TASK_CHECKLIST.md` for the task, build to that checklist.
- Keep one row per difference and update it in place.

| Task | Difference | Reason | Owner decision |
|---|---|---|---|
