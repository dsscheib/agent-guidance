# Proposal for building to an approved reference

**Decision requested** — Pilot three additions that work together: a rule that an approved reference is the target, a gate that keeps verification from reading "complete" while a difference is undecided, and a short conformance check by a fresh session. Record the decision in [maintainer open work](OPEN_WORK.md#reference-conformance). The maintainer adopted it on 25 December 2026 as the opt-in `reference` feature (DOC-224); the sections below keep the proposal as written, and its wording for the rule and the register's reasons differs slightly from the packaged files.

## What the owner needs to know

The other two proposals improve how an agent explains a trade-off ([decision transparency](DECISION_TRANSPARENCY.md)) and when a workflow is reviewed ([iteration review](ITERATION_REVIEW.md)). Both rely on the agent following wording. Pintray shows where wording stops working.

On 18 December the Pintray review process told the implementer to compare the running app with the approved study and "list every behavior or layout difference for the owner to decide". The first task came back with all checks passing and eight listed differences. Most were cheap to close: a focus target, a badge label, a panel that kept extra rows. The implementer had followed the text. Listing a difference had become an alternative to building the design.

The owner cannot review code or write detailed prompts, and reads one thing reliably: the `Verification:` line. That line said "complete". Nothing in the report showed whether the list of differences was itself complete.

Across the project, what held was what became a check. A hash pin on the trial executable held. Design reference hashes pinned in tests held. Wording about disclosure and design coverage slipped.

## The three additions

| Addition | What it does | What it cannot do |
|---|---|---|
| Rule | Makes matching the reference the default and limits the reasons a difference may remain | Stop an agent from doing less and saying so |
| Gate | Puts undecided differences into the `Verification:` line the owner already reads | See a difference nobody recorded |
| Conformance check | Has a fresh session look for unrecorded differences | Replace the owner's trial |

Each covers the gap the previous one leaves, so adopt them together or not at all. In the pilot the conformance check carried the result: the rule and gate alone would have passed every task so far with unrecorded defects in it.

### Rule

Proposed wording for the rules for all agents, as an extension of "Deliver what was asked":

> When an approved reference exists (a design, specification or worked example), build to it. A difference may remain only when a written rule excludes it, the plan defers it to a named task, or it is blocked. Record each one for the owner. Existing behavior, a passing test or a line in a report does not make a difference acceptable.

### Gate

A register table with four columns: task, difference, reason and owner decision. The verifier refuses "complete" while any row is not accepted. Only the owner's confirmation makes a row accepted, following the existing `Proposed:` convention.

Pintray runs this today as a project script listed in its command inventory with a Development gate, so no change to `scripts/verify.py` was needed for the pilot. A gate command can only pass or fail, so the line reads "failed" with the open rows listed beneath it. A packaged version should report "incomplete" and the number of rows awaiting a decision, since nothing is broken.

### Conformance check

A packaged procedure that a fresh session runs from a one-sentence request. The session opens the reference and the running candidate and works through the example before reading the implementer's report or the register. It reports every difference, then marks which ones the register already lists. An unlisted difference is a defect. The checker changes no files.

The implementer's report lists every existing test it changed and why, and the checker reads those diffs. A rewritten assertion is the one way a regression passes both the gate and the test suite. The existing rule against weakening assertions did not prevent it in the pilot.

The checker also writes the reference checklist before the build: a short session that lists the elements and behaviors the reference shows for the task. The implementer builds to that list and the later check uses it. A checklist the implementer wrote for itself did not reduce what the check found.

The checker's report ends with fix instructions the owner can paste to the implementer unchanged, each stating what the reference does. In the pilot, paraphrased fix instructions caused two extra recheck rounds.

The owner starts the checking session, on a different model from the implementer where one is available. A reviewer the implementer starts and briefs is a useful first pass and does not count.

This is not the broad audit. In Pintray a read-only assessment of 25 tasks by a stronger model cost about 2.2M tokens in under five minutes. The earlier arrangement, a standing coach session plus a top-effort audit and pixel comparison for each workflow, used several hundred million. The cost that matters is a long-running supervising session, not a stronger model doing a short check.

## How this relates to the other proposals

Decision transparency describes what a good explanation contains. This proposal decides whether an explanation is needed at all: most differences should be closed, not explained. Iteration review places reviews at workflow boundaries. The conformance check is the smallest version of that review and could become its default step. If all three are piloted, keep one register and one reviewer procedure.

## Adoption test

Pintray is piloting all three from Task 1 of its first group. Its register started with eleven rows from that task. Six were accepted by the owner as study-only or deferred to a named task. Four were marked for fixing and one awaits investigation. The verifier reported a failed Design differences gate for the same candidate that had read "complete" the day before.

First result, Task 1: the implementer listed eight differences and closed none. After the rule and gate were added it closed four, and its own helper found three more. The independent check then added three the register did not hold. One was a regression: a requested subtitle change had removed specifications from search results, and the implementer had rewritten the test that covered them. The verifier read "complete" for that candidate.

After three tasks the implementer deferred honestly and changed no assertion, but the independent check still added three, seven and seven unlisted differences. The count did not fall. The implementer ran the plan's scripted check and did not walk the reference element by element. The pilot now has the implementer write a checklist of the reference's elements and interactions before building and tick each in its report. A recheck verifies only the fixes sent back, and after two rechecks the remaining items go to the owner as register rows.

After five tasks the count has not fallen. The fourth task had two unlisted differences and three minor ones, and its first recheck found a visibility assertion replaced by a weaker one. The fifth had five functional defects, three of them saving something the owner did not ask for, and four groups of visible differences. The implementer's own checklists were written at feature level, so a missing illustration or a different control still earned a tick. The list of changed tests did its job: it exposed both weakened assertions.

The serious defects were off the reference's scripted path. A setting from one path leaked into another, a selection accumulated, and a draft was lost on resize. The implementer's tests followed the script and passed. An audit of the first three tasks together found three such defects that the per-task checks had missed. The pilot now adds two test rules: each save compares what was stored with what the preview showed, and each control kept from an older screen has a test that its state does not leak into the new flow.

The next three tasks were built to a checklist the checker wrote. The first check still found nine, seven and nine unlisted differences. What changed was their weight: none involved saved data, where the task before had three, and the fix rounds converged in one or two rechecks. The implementer met the lines the checklist stated and missed what it left out, such as dialog widths, a match count and a reset on reselection. One new test asserted the wrong destination, so that miss passed the suite: a builder's tests agree with the builder's reading. Fix instructions written by the checker were passed on unchanged and needed no rewording.

One of the three was built by the checker's model, at about 2.7 times the build cost by the tools' token counts and rates. Its seven misses were mostly behavior, where the usual implementer's were split between behavior and styling. A fresh session of the same model still found them. One task each is too few to choose a builder.

The last task ran through a terminal multiplexer: one session started each job in a fresh pane with its model named, sent fixed prompts, and passed fix instructions on unchanged. Sequencing used about 0.9M tokens against about 41M for the work it ran. It also removed a failure seen the task before, where a cleared session came back on a different model than the owner had chosen. The sequence is a project skill in Pintray.

The checker saw the implementer's handoff before its walkthrough in every task, because its instructions sat in the same file. Keep the checker's instructions in a file that holds neither the handoff nor the register.

One audit of the eight tasks together, with a pass in three browser engines and two phone profiles, found eight items no per-task check had: a route to history lost after one task's move, wording that disagreed between tasks, a layout fault in two engines and test assumptions that held in one. A ninth reported item was not a defect. The auditor had measured the reference in one browser and the candidate in another, and one engine reserves a scrollbar gutter the others do not. Compare the two in the same browser profile, and write size limits per profile.

The owner then watched an agent run ten scenarios and score them. It found no functional defect and two wording items. One was an unlisted difference: four screens asked the same question in words the reference never uses, and the per-task checks and the group audit had all passed it. A checker compares each screen with its example. Nothing compared the screens with each other until the audit, and the audit missed wording the checklists had not listed.

A second project was planned from the same reference by other models, which wrote a rule and a check for every example where Pintray held titles. Comparing the two sets of documents took one read-only session of about 0.3M tokens and found about ten rules Pintray's documents lacked. One was confirmed in code: the server accepted a one-character password and never slowed repeated failed sign-ins. A second plan from the same reference is a cheap review of the first.

Pintray's second group swapped the two models' roles. With the checker's model building, the first check found eight and nine unlisted differences. With the usual implementer building and the stronger model checking, it found seven and three. Weighted by the two models' rates, the tasks the stronger model built used about two-thirds more. The owner kept the cheaper model as builder.

Four later tasks ran through a second command-line tool with one model in both roles, in separate sessions. The first check found three, six, five and nine unlisted differences, two of them behavior defects in one task: equivalent values no longer matched in search, and a wrong unit was saved as text. A fresh session of the builder's own model, given the reference and a checklist it wrote, still found what the builder missed. The separate session carried the result. Four tasks are too few to say a second model adds nothing.

Reasons drifted in the register. A reason must begin with one of three phrases, and builders in both projects wrote "Blocked" for existing behavior they had chosen not to touch. The owner's reviewer reworded each such row as study-only or deferred before the owner accepted it. A gate that reads the first word of a reason cannot tell a block from a preference, so someone other than the builder has to read the reasons.

Record for each task:

- How many differences the implementer listed, and how many the conformance check added.
- Whether any row was marked accepted without the owner's confirmation.
- Tokens for the conformance check, as the tool reports them.
- Differences the owner found in the trial that neither caught.

Adopt if the checker's additions fall over successive tasks and the owner's trial finds few. After eight tasks they have not fallen, with or without a checker-written checklist. On this evidence the conformance check is a permanent cost of each task, in Pintray's last three tasks a first check that used about a quarter as many tokens as the build, on a model the owner pays about four times as much for per token, and the decision is whether that cost is acceptable. The owner's trial of the first group found two wording items and no functional defect. Revise if implementers start recording differences in bulk to pass the gate, or if a check costs more than the rework it prevents. Before packaging, write a scenario with a reference and a deliberately cheap shortcut, and score whether the agent builds to the reference, records what it leaves, and reports verification as the verifier printed it. Paid evaluation requires separate approval.

## What a second project changed on adoption

The second project adopted the pilot before its first task, on a different tool and model family, with these changes. Its first milestone of six tasks has since run; the results follow the list.

- **A plan before the tasks.** The checker's model writes one plan per milestone, and the owner approves and commits it so isolated sessions can read it. The plan covers what the reference cannot show: build order, data model, migrations, risks and decisions for the owner. It never describes a screen. The reference decides those, then the checklist, then the plan. The first draft still chose a value its requirement left open and reported that no decisions remained, so a planner needs the same rule as an implementer: ask, do not assume.
- **Tasks with nothing to compare.** A server-only task skips the checklist and is checked against the specification.
- **Separate files from the start** for the register, the checklist and the plan.
- **One task per run.** Every result above came from single tasks. A run covering several gives the two fix rounds more to close.
- **The owner approves each commit.** Builders and checkers stop without committing, and the owner commits after reading the final report.
- **Who starts a reviewer.** End-of-milestone specialists are started from a session the owner opens on the checker's model, never from one that built the work. One of them reviews the tasks together, including wording across screens.

### The second project's first milestone

Five of the six tasks had screens to compare. Their first checks found five, one, four, three and four unlisted differences, and no check report named a weakened assertion.

- **A cheaper checker found as much.** After two tasks the owner replaced the costlier checking model with the builder's family at a higher reasoning effort. The counts did not drop and a task cost about a quarter less at list rates.
- **Most of a check's tokens went on reading.** One check session read three planning documents whole, about 65,000 tokens, and carried them through 68 calls. Telling the checker to find its task's entries by search, and limiting a recheck to the fix items, the screens they name and the changed tests, cut the first check from about 17M tokens to about 10M and then 9M.
- **The project's own documents disagreed with the reference.** A verification row required an attempt in the interface that the reference's screen does not offer. The checker reported both options without choosing, the sequencing session stopped for the owner, and the owner chose the reference. The order of authority has to cover the project's verification documents, not only the plan.
- **The handoff disclosure worked.** The reference has one name field where the product needs a display name and a sign-in name. The builder stored the input as both and said so as a material assumption in its handoff. The owner read it and asked for a separate field, which is now a recorded difference the owner requested. None of the three allowed reasons describes that.
- **The milestone review found what per-task checks had not**, as Pintray's group audit did: the sequencing session reported ten major and twelve minor items across the six tasks, all but one closed in two fix rounds.
- **The browser pass was blocked by tooling.** Two engines and one phone profile could not start because their browser builds and system libraries were missing. Check that every profile launches before the milestone's last task, not at its review.

## Running the pilot on one machine

These came from running two projects on one workstation. Each is a project-local change; none is in the package.

- **Verifiers collided.** Two projects' test gates running at once pushed browser tests past their time limits, and the verifier read "failed" for sound candidates at least four times. A builder spent a fix round on timeouts that were not its fault. Both projects now prefix their heavy gate commands with a shared file lock in the command inventory, so one waits for the other. `scripts/verify.py` did not change.
- **Load hid a real test fault.** One new browser test ran just over its default time limit and failed on a quiet machine too. A failure blamed on load still needs the failing test's name.
- **Approvals were the owner's main chore** once the sequence ran unattended. Jobs now start with the tool's permission options: commands and edits allowed, commit, push and merge denied. A job still stops to ask the owner a question, which the owner wants.
- **The sequencing session writes its report to an ignored file**, so the owner's reviewer reads it without the owner copying text between panes, and a script totals each session's tokens from the tools' own local records. Both were added after the runs above and have not yet been used in one.
- **Two fix rounds leave the last fix unchecked.** When the second recheck returns items, or a fix follows the last recheck, nothing independent has looked at that fix. Twice the owner's reviewer ran the verifier and accepted it on that alone.

## Open questions

- Where the register lives in a project that has no UI module. It does not fit in `docs/OPEN_WORK.md`: after seven tasks the register had 31 rows, and one task's checklist took the file past its 150-line limit and failed guidance integrity. Pintray moved the register and the checklist to files of their own.
- How a recheck reviews a new test file between fix rounds. Changed existing tests can be compared with the last commit; an uncommitted new file has no earlier copy.
- Whether "incomplete" for undecided rows should apply to the documentation phase, where it would hold up unrelated document changes.
- How the gate treats a row deferred to a task once that task is reported complete.
- Whether the packaged procedure includes the plan step and its order of authority, or leaves planning to the project.
- What reason a difference carries when the owner asked for it. The three allowed reasons assume the reference is right.
- Who reads a "Blocked" reason. The gate checks its first word, and builders used it for behavior they preferred to keep.
- Whether a fix made after the last recheck needs a check of its own, and who starts it.
- Whether the package should offer the shared lock, or leave machine contention to the project's command inventory.
