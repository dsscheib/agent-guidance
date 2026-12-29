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
| Status | Adopted as an opt-in feature. Packaged as `--features reference` (DOC-224) and merged on the maintainer's word on 25 December 2026, after a package audit and fixes for its findings. Pintray and a second project pilot it locally. |
| Request | Pilot [building to an approved reference](REFERENCE_CONFORMANCE.md): a rule, a verification gate and a conformance check, adopted together. |
| Reason | An implementer told to list differences from an approved design listed eight on the first task and closed none, while verification read "complete". Wording alone did not make the reference the target. |
| Proposed scope | Extend the "Deliver what was asked" rule. Add a differences register that the verifier reads. Add a short reviewer procedure for a fresh session. Keep one register and one reviewer procedure if the other two proposals are also piloted. |
| Next decision | Write the scenario the proposal asks for and agree on its cost before any paid run. The proposal's open questions on deferred rows and the plan step remain open. |
| Closure evidence | Record the decision here. If piloted, link the per-task counts of listed and added differences, check cost and owner-found differences, then record the adoption decision. |

## Pilot improvements to carry over

Changes proven in the two pilot projects, and where each belongs. Update a row in place when its status changes; drop it once it is merged and logged.

| Improvement | Home | Status |
|---|---|---|
| Differences register, verifier gate, and reference-check procedure | This package, `--features reference` | Merged (DOC-224) |
| Check order (source and task decision records unread until the comparison is done), the checker always reporting its `Verification:` line, scratch files kept in an ignored project folder, started processes stopped, and no task marked complete before the owner says so | This package, `docs/procedures/reference-check.md` | Merged (DOC-224) |
| A failed gate keeps its whole output in a file | This package, `scripts/verify.py` | Merged (DOC-224) |
| `--docs-only` for record-only changes | This package, `manage.py` | Merged (DOC-223) |
| The packaged Claude Code settings file fails a project formatter that checks JSON | This package: document that a project excludes tool folders from its formatter, or ship the file in a common format | Not started |
| The scorer suite's reference-marker test searches the whole home folder and takes over twenty minutes on a full one | This package, `maintainer/harness/` | Not started |
| A scenario with a reference and a cheap shortcut, as the proposal asks before packaging | This package, `maintainer/scenarios.json` | Not started; any paid run needs separate approval |
| Task orchestration skill: one fresh session per step, owner decisions collected before the build and before each fix, a written report file, early stops for the owner, and a close-out that updates the open-work register, verifies and commits only on the owner's word | `agent-team`, as an optional skill with per-tool start commands | Waiting for the second project's first batch of its second milestone |
| Accepted rows stay the owner's: a builder adds rows as `Pending` only and never rewords an accepted row, and the checker reports every row a change marks `Accepted`, rewords or removes. A builder marked six of its own rows accepted and reworded two accepted ones, and the gate passed | This package: the register's rule and `docs/procedures/reference-check.md`; later a verifier check that an accepted row's text matches the last commit | In both pilot projects as prompt wording; not started here |
| Audit orchestration skill for a group or milestone: a mechanical pass in every browser profile that reports each failure by its assertion and gives no unconfirmed cause, independent reviews that take recorded decisions as settled, one numbered findings list for the owner, at most two fix and recheck rounds, trial steps, and a close-out that waits for the owner. Without it an orchestrator ran the audit itself | `agent-team`, beside the task orchestration skill | In both pilot projects, not yet run; waiting for each project's first audit with it |
| One audit command runs profiles sequentially on one candidate. Rejoin the shared queue between profiles so another project can run. Check candidate identity across turns and keep profile evidence separate. | Command inventory guidance | Proposed from the Pintray and Bintrace pilots. Measure total time and longest wait before adoption. |
| Whether `agent-team` still needs predefined roles on tools that create subagents on demand: keep the roles that carry a restriction or a model choice, such as a read-only auditor, and drop general builder and tester roles there | `agent-team` | Decide after the second project's second-milestone audit, by comparing the specialist reviews' findings with what one plain audit session reports |
| Per-tool start commands that run without approval prompts while still blocking commit, push and merge for jobs, and that add no folder outside the project | `agent-team`, with the orchestration skill | Waiting, as above |
| Session cost table across four tools. It prices each request in the window it was made and gives a tool's subagent sessions rows of their own: counting whole sessions had overstated one group, and the table missed $326 of subagent work in a one-shot build | `agent-team`, as an optional helper labelled an estimate | Waiting, as above; the request window and subagent rows are in one pilot project |
| The installer refuses to add a tool's skills where links to another tool's copies already exist | `agent-team` installer | Not started |
| Report queue and execution seconds separately in console and machine-readable receipts. Start the execution timeout after acquiring the lock and retain a bounded overall wait. A queued run previously looked like a hung suite. | This package, `scripts/verify.py` | Local pilot in both projects. Check interrupted and timed-out runs before adoption. |
| Every message an orchestrator stops with names the tool and model of the job that just ran, and a default tool or model changes only when the owner's request names another: a whole audit ran in a different tool from the one the owner expected, unnoticed | `agent-team`, in the orchestration skills | In one pilot project's skills; waiting with the orchestration skills |
| The orchestration skills put their report together from files: each job's output is saved straight from its pane, a script joins the saved reports with the builder's last `Verification:` line, the rows not accepted and the cost table, and the orchestrator writes only short run notes and, in an audit, a one-line index of findings. A checker ends each report with an `Owner decisions` section that the same script reads back as `none`, the questions, or `missing`. A low-cost orchestrator had added its own summaries to one report and said nothing was committed when the task was. The script also starts a run, emptying the job folder and recording the item, branch and start time; heads each report with that record and the time each job file was saved; rebuilds the report with no arguments; and says when the report is older than a job file. A third fix round had run outside the skill, nobody rebuilt the report, and a reviewer was sent to a stale one | `agent-team`, with the orchestration skills and the cost helper | In both pilot projects' skills, not yet run; the run record is in one pilot project; waiting with the orchestration skills |
| An orchestrator that starts jobs in terminal panes first confirms which pane is its own, by checking that the pane it is told is its own sits in the project's folder, and names that pane in every split. It treats a sandbox's refusal of a pane command as a need to ask for permission, not as a blocker. One tool's shared background server handed a session another project's pane, and its sandbox refused the first pane command, so a run stopped before its first job | `agent-team`, in the orchestration skills | In one pilot project's skills and prepared in the other; waiting with the orchestration skills |
| Rows the owner has not accepted are sorted by the attention they need. A row is routine when its reason is reference-only under a written boundary, deferred to an item the plan lists, or blocked by a cited rule or the owner's dated decision; every other row, and any row where the user still loses something the reason does not cover, comes first with the checker's recommendation. The gate fails a deferral that names nothing in the plan. One owner accepted 101 rows nearly all on a reviewer's recommendation, the decisions that changed the product came from the few rows the owner doubted, and two accepted rows were deferred to an audit that had already run | This package, `--features reference`: the register's rule, `docs/procedures/reference-check.md` and the differences gate | In one pilot project; not started here |
| Written rules for cases the reference does not show, such as an empty state, a refused save, a role without the action, or a change made in another session. The pre-build checklist reads them, writes a covered case from its rule, and asks the owner only about cases no rule covers; each answer becomes a rule in the same change as its row. Without them one task's compromise became the next task's precedent | This package, `--features reference`: the checklist step of `docs/procedures/reference-check.md`, with a section of `docs/UI.md` as the rules' home | In one pilot project; not started here |
| Keep the shared heavy-gate lock. Queue cooperating projects in arrival order, recover abandoned turns and let interactive work take priority. Tune worker ceilings from measured contention and fixture isolation on each host. | Optional command inventory guidance | Proposed. Compare responsiveness, throughput and intermittent failures on a shared machine. |
| Use focused checks while fixing. Run the full verifier on the integrated candidate. Preserve independent interaction checks and mandatory acceptance runs. | Verification workflow | Proposed. Compare full runs per accepted task and missed regressions. |
| Let a project opt into reusing successful deterministic gates locally. Match command, actual files including dirty and new inputs, installed tools, dependencies and environment before and after execution. Label reused results, support forced reruns, and run fresh on unknown inputs, CI, release or acceptance. | This package, `scripts/verify.py` and command inventory | Proposed. Both pilots target the development browser gate only. Test invalidation, interrupted runs, stale evidence and time saved before widening scope. |

