# Maintainer open work

Repository-only decisions about the guidance package. Update each entry in place. Keep project-specific work in the consuming project's own register.

## Iteration review

| Field | Decision record |
|---|---|
| Status | Proposed. Awaiting a maintainer decision. |
| Request | Approve a limited pilot of [workflow review and owner acceptance](ITERATION_REVIEW.md) before deciding on wider adoption. |
| Reason | The [Pintray case study](CASE_STUDIES.md#pintray-december-2026) found that engineering checks and broad audits could pass while the delivered workflow differed from the approved design. |
| Proposed scope | Add configurable bootstrap choices, an optional iteration review procedure and design comparison guidance in the UI module. Keep existing permissions, release gates and tier defaults. |
| Next decision | Approve the pilot, request revisions, defer or decline. If approved, select the two trial tasks and agree on evaluation costs before any paid run. |
| Closure evidence | Record the decision and rationale here. For an approved pilot, link the evaluation and the subsequent adoption decision, including any open limitations. |

## Decision transparency

| Field | Decision record |
|---|---|
| Status | Proposed. Awaiting a maintainer decision. |
| Request | Pilot [decision transparency and owner approval](DECISION_TRANSPARENCY.md) independently of the optional iteration review process. |
| Reason | A plan can hide a conflict or raise it while omitting what users would lose. The [two Pintray scenarios](DECISION_TRANSPARENCY.md#adoption-test) check these failures separately. |
| Proposed scope | Require a recommendation to explain what it preserves and what users lose before a material decision. Check both disclosure and its completeness in independent review. Keep routine choices autonomous. |
| Next decision | Approve the pilot, request revisions, defer or decline. Agree on evaluation cases and costs before any paid run. |
| Closure evidence | Record the decision and rationale here. If piloted, link the results for missed conflicts, incomplete explanations, unnecessary interruptions and owner rework, then record the adoption decision. |

## Reference conformance

| Field | Decision record |
|---|---|
| Status | Approved for packaging by the maintainer on 24 December 2026, as an opt-in feature. Packaged as `--features reference` (DOC-224) on a branch that awaits the package audit and the maintainer's merge. Two projects pilot it locally. |
| Request | Pilot [building to an approved reference](REFERENCE_CONFORMANCE.md): a rule, a verification gate and a conformance check, adopted together. |
| Reason | An implementer told to list differences from an approved design listed eight on the first task and closed none, while verification read "complete". Wording alone did not make the reference the target. |
| Proposed scope | Extend the "Deliver what was asked" rule. Add a differences register that the verifier reads. Add a short reviewer procedure for a fresh session. Keep one register and one reviewer procedure if the other two proposals are also piloted. |
| Next decision | Merge after the package audit, or request revisions. Confirm the `AGENTS.md` ceiling of 7,300 bytes. Agree on a scenario and its cost before any paid run. The proposal's open questions on deferred rows and the plan step remain open. |
| Closure evidence | Record the decision here. If piloted, link the per-task counts of listed and added differences, check cost and owner-found differences, then record the adoption decision. |
