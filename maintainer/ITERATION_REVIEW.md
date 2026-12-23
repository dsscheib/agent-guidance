# Proposal for workflow review and owner acceptance

**Decision requested** — Pilot a configurable review process for projects built over several iterations. Record the decision in [maintainer open work](OPEN_WORK.md#iteration-review). This is a proposal. It changes no installed rules, tiers or permissions.

## Why this is worth testing

The [Pintray case study](CASE_STUDIES.md#pintray-december-2026) documents six audited milestones. The audits found real engineering defects. The owner still received a product whose screens and interactions differed from the approved design. In a narrower review, the auditor compared the running shell with the original prototype and identified specific differences. The owner also tested the wrong build twice.

The missing link was a repeatable way to connect a user journey, its authoritative references, the running candidate and the owner's decision. The case study cannot establish that changing models caused the drift or that a new process will cost less. The [December study](V5_STUDY.md) also gives us reason to keep routine work lightweight.

The goal is for an owner to say **“Begin the next iteration using our established project workflow”** and get a consistent review even when a different agent takes over.

## 1. Agree on the working policy at bootstrap

Offer the following choices in [PROJECT_PROFILE.md](../PROJECT_PROFILE.md) when a project needs iteration review. Infer what the repository supports, recommend defaults and ask about unresolved decisions in one batch. An agent can propose an answer. Only the owner can authorize an exception or grant acceptance.

| Decision | Example for a product with an approved prototype |
|---|---|
| Unit of work | One end-to-end journey small enough to demonstrate and review |
| Authoritative references | Identify approved files, revision, relevant pages or states and which source governs each decision |
| Fidelity | Exact appearance and behavior where specified. Ask before departing from the reference. Other projects may use a reference for inspiration. |
| Plan approval | Owner reviews each workflow plan before implementation |
| Independent review | Every workflow, plus changes to shared behavior or persistent data |
| Remediation | Fix and independently retest in scope. Escalate after two failed attempts on the same check. |
| Owner acceptance | Required before building the next dependent workflow |
| Regression protection | Retain accepted examples and tests for affected earlier journeys |
| User acceptance testing (UAT) | Reuse an isolated environment with a stable address, preserved fixtures and a verifiable build |
| Completion | Report engineering verification, independent validation and owner acceptance separately |

Keep this optional and proportional. Leave the notes tier alone. A small utility may need only one example and its existing tests. An internal application can select the full workflow without adopting release management. Production and enterprise projects keep their existing release and authorization requirements. Use the same policy across tools and models.

## 2. Review one working journey at a time

Add an optional `iteration-review` procedure. Give [AGENTS.md](../AGENTS.md) one routing entry when installed. Keep the procedure in one place and reuse the existing verifier, authorization rules and escalation guidance.

1. **Plan from the source.** Read the requirement and approved artifacts directly. Identify starting data, roles, actions, visible results, stored outcomes and affected earlier workflows. Include the most consequential failure or recovery path. Surface conflicting references, assumptions and proposed departures before implementation. Obtain the approval selected in the profile.
2. **Build and verify.** Demonstrate the riskiest interaction early in the intended environment. Add focused regressions, then run the applicable project gates on the integrated candidate. Keep skipped checks and missing tools visible.
3. **Review independently.** Confirm the reviewer can inspect the actual revision or diff and the relevant evidence. Have the reviewer derive criteria from the original sources before reading the implementer's conclusions. Exercise the running workflow on isolated data where possible. If independent access is unavailable, record the gap and offer a separate human review.
4. **Fix and revalidate.** Reproduce each finding, add a failing regression where practical, fix it and have the reviewer repeat the affected checks. Rerun gates affected by the changes. Stop for a product decision, an authorization boundary, or repeated failure on the same check. Keep unresolved items visible.
5. **Hand off for acceptance.** Identify the tested build, give usable trial steps and record the owner's decision. Continue only as the profile permits. Acceptance does not authorize a commit, deployment or change to shared data.

A reviewer should report the outcome for each material criterion, with the reference, observed result and evidence location. Record severity and impact for discrepancies. Keep the comparison in the review response or an existing work item.

| Outcome | Evidence required |
|---|---|
| Matches | The observed result satisfies the cited requirement or reference |
| Approved deviation | A specific difference and the owner's recorded approval |
| Open discrepancy | Expected and observed behavior, including steps to reproduce |
| Unverified | What could not be checked, why and the next check |

Report three answers separately. **Engineering verification** quotes the verifier's result and limits. **Independent validation** identifies the candidate, coverage and findings. **Product acceptance** records the owner's decision and any outstanding conditions. A passing test suite or an empty findings list cannot supply an owner's decision.

## 3. Compare the actual design and interaction

Extend the existing [UI module](../docs/UI.md) for work with an approved design. Keep designing a new interface and verifying an existing one distinct. An owner can specify exact fidelity without installing a design specialist.

- Pin the approved artifact revision. Compare the same data, permissions, viewport, theme and interaction state. Show the reference and candidate side by side. Include navigation, focus, transitions and saved outcomes that a still image cannot establish.
- For pixel comparisons, capture the unchanged reference twice first. Preserve the raw differences and investigate variability. Never relax a threshold or overwrite the baseline to make a comparison pass.
- Record owner-approved departures beside the relevant pattern. Retain accepted examples for regression checks while keeping the original design available. Report unresolved differences even if the owner accepts the iteration.

For example, when a user creates their first storage unit and returns Home, check which actions appear, what the activity feed contains and how the row fits on a narrow phone. A test that only confirms successful storage creation leaves the return journey unverified.

## 4. Protect existing work and identify the build under review

For persistent data, include representative existing records and user customizations in upgrade, import, backup and restore checks. Verify supported prior versions, relationships and rollback with compatible builds on isolated fixtures. A useful test is retiring a factory preset after a user renames or reshapes it. Verify the customized copy remains usable after both upgrade and archive restore, while the untouched factory choice disappears.

For local UAT, include the following in the handoff reply.

- Branch, revision, worktree, environment and address or port. Check the running build identity against the reviewed artifact using an executable digest, build ID or equivalent.
- Setup, disposable test data, what persists across restarts and any reset consequences. Preserve existing instances unless replacement is authorized.
- Numbered actions with expected results, remaining limitations and physical or external checks the reviewer could not perform.

For a new session, model or computer, leave the branch or PR, accepted scope, relevant references, unresolved items and next check in the existing project register or PR. Update entries in place. Keep raw screenshots, logs and transcripts local. Avoid a new report for every iteration.

## Proposed adoption and evaluation

| Location | Proposed responsibility |
|---|---|
| Project profile and bootstrap | Offer the working policy once and record the owner's choices |
| Package manifest and generated routing | Expose an optional procedure through the existing module system |
| Proposed `docs/procedures/iteration-review.md` | Define the planning, review, remediation and handoff sequence |
| UI module | Define comparison evidence and handling of design changes |
| Project open-work register or existing verification matrix | Track outstanding decisions and evidence in place |
| Optional reviewer integration | Pass a bounded independent brief to an available reviewer. Keep the procedure usable without a specialist package. |

**First decision.** Approve a limited pilot of the profile choices, optional procedure and UI comparison rules. Defer any default tier change until the pilot is reviewed.

**Before wider adoption**, test a small non-UI task and a multi-iteration UI workflow. Give the second workflow to a fresh session with only the normal project records. Include a known design mismatch, a stale running build and an upgrade with user-edited data. Check whether reviewers catch each problem, distinguish unverified work, preserve prior acceptance and provide a usable trial without repeated owner prompting. Compare owner interventions, review time and rework with the existing process. Record observed costs and limitations.

Check installation and upgrades with and without the feature, including preservation of existing profile choices, document budgets and empty project registers. Use the package's normal review process before shipping. Any paid evaluation requires separate authorization.
