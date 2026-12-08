<!-- guidance-prototype:begin plan-template -->
## Plans

For a change that crosses modules or a public boundary, write the plan for approval as:

1. **Questions:** Anything undecided, as `NEEDS CLARIFICATION: <question>`, first. Never assume an answer.
2. **Requirements and design:** The requirement IDs affected, where the project records them, with new or changed rows verbatim; boundary, schema, or dependency changes; and the routing-table rows this touches.
3. **Steps:** Each names the failing test or check that proves it, the files it owns, and what it depends on. Mark independent steps `[P]`.
4. **Verification:** The `--verify` phase to run.

Smaller changes need only the questions and the steps. After approval, record any question still open in [docs/OPEN_WORK](docs/OPEN_WORK.md).
<!-- guidance-prototype:end plan-template -->
