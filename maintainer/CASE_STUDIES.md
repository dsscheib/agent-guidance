# Case studies: the guidance on real projects

Repository-only. Each section records one real project built with the package: how it was set up, what happened, and
what the record does and does not show. A case study is an observation of one project by its owner. It has no control
arm and no repeat runs, so it cannot say what another setup would have produced; the controlled comparisons are in the
[December 2026 study](V5_STUDY.md).

**Adding one.** Add a section at the end with the same six headings as the first, at most about 120 lines, and a row in
the table below. Write it from the session transcripts and the project's own records, which stay outside this
repository, and say which parts of them were read. Leave out hostnames, addresses, account names and credentials. Give
token counts as the tools report them; do not convert them to money unless the tool reports a price.

| Project | Dates | Kind of work | Guidance | Team | Tool and models |
|---|---|---|---|---|---|
| [Pintray](#pintray-december-2026) | 2026-12-12 to 22 | New build, design first, then rework to the design | `4.1`, `internal` tier, `ui` feature | agent-team `v2` at first; separate owner-started sessions from the 18th | Codex CLI `0.177`: Astra, Sol, Terra; Claude Code for review from the 18th |

## Pintray, December 2026

Status: in progress. Six milestones were built, audited and merged, and the build did not match the approved design.
Rework under a standing coach followed. On the 18th the owner reset the plan, and the first of three groups of
workflows is now rebuilt against the design under a pilot. Nothing is released. Written 2026-12-13, revised on the
14th and the 22nd. Through the 14th: the owner's messages and every final reply in the main sessions and the
auditors' final reports were read in full. From the 14th to the 22nd: token counts and model settings from all 363
session files, the project's records, the reports the owner relayed from each session, and the coach session in
part. Not readable: the briefs a supervisor sent to its agents, which the transcripts store encrypted.

### The project and its setup

Pintray is a self-hosted electronics parts inventory for hobbyists: a Go server with SQLite and an embedded Vue
single-page app, meant to run on a small ARMv7 NAS. The owner already had two working apps covering the same ground
and wanted a third with a new design. The owner works alone and cannot review code. The repository is private.

- **Guidance.** Version `4.1` at the `internal` tier with the `ui` feature, installed for Codex only.
- **Team for the milestones.** agent-team `v2`: `implementer` (Terra, medium) and `auditor-advisor` (Astra, `xhigh`),
  under a Sol supervisor at high effort. Design ran on Astra.
- **How the owner worked at first.** No code until the screens were settled. Each milestone then ran as one fresh
  session under a standing goal that ended "fix every issue it finds until the auditor finds no more problems".
- **From the 18th.** No supervisor. The owner starts every session: Astra at medium writes a checklist and checks,
  Sol at medium builds. A second assistant outside Codex reviews each report, runs the verifier and merges on the
  owner's approval. Pintray's local rules for this are the [reference conformance proposal](REFERENCE_CONFORMANCE.md).

### What happened

| Phase | When | Who | Result |
|---|---|---|---|
| Requirements and design | 12th | Sol, then Astra | 24 requirements; an interactive prototype of every workflow, a portfolio and 160 part illustrations |
| Milestones 1 to 6 | 12th to 14th | Sol supervising Terra and Sol workers | All capabilities built; each milestone audited; a whole-project audit signed off in 37 minutes |
| Retrospective | 14th | Astra | The owner: what was built "does not look or work like the design I approved" |
| Rework under a coach | 14th to 18th | Sol implementing; a standing Astra session coaching, with its own helpers | The shell and a second iteration merged; a top-effort audit and pixel comparison for each workflow |
| Reset and new plan | 18th | Astra, one short session | Read-only assessment: 1 of 25 primary workflows matched the design. Plan rebuilt as three groups of primary workflows, with 245 further examples deferred |
| Pilot, group 1 | 18th to 22nd | Sol building, Astra checking | Four server safeguards and eight workflows, each merged after an independent check |

Tokens, as Codex reported them: about 3,320 million in all, most of it cached input.

| Phase | Tokens (millions) | Where it went |
|---|---|---|
| Through the first rework iteration | 1,344 | Sol primary sessions 620, Terra implementers 264, Astra design and coaching 142, Astra auditors 138, Sol workers 122, command review 57 |
| Rework under a coach | about 1,600 | The coach session about 580 and its Astra helpers about 210; Sol sessions and workers about 710; command review about 110 |
| Pilot, group 1 | 378 | Sol 269, Astra 76, command review 33 |

### What the extra spending found

- **Audits found engineering defects the verifier had passed.** Milestone 2 reported
  `Verification: complete (development gates: 4 passed)` with the browser suite green. An audit the owner asked for
  found six defects by reading source, three of them high severity. Milestones 3 to 5 repeated the pattern.
- **Those audits did not find that the build had left the design.** Tool calls naming the prototype file: 466 in
  the design sessions, one in milestone 4, none in milestone 5. No milestone before the sixth had a design criterion.
- **A whole-project audit asked to confirm no gaps confirmed it.** The milestone 6 auditor confirmed "zero remaining
  functionality gaps". Within the hour a comparison of the shell alone measured a header 4 pixels short, a menu 100
  pixels narrow, a different breakpoint and two behaviors that differed.
- **A standing coach cost more than the work it supervised and did not close the gap.** After about 1,600 million
  tokens of coached rework, a fresh assessment that used about 2 million found 24 of 25 workflows still differing.
- **An implementer told to list differences listed them.** On the pilot's first task the builder reported every
  check passing and eight differences from the design, and closed none. A rule that the design is the target, a
  gate that keeps `Verification:` from reading complete while a difference is undecided, and an independent check
  were added together.
- **The independent check found unrecorded differences in every task.** Two to nine each time, across eight
  tasks and two builder models. The rule and gate alone would have passed every one. Three were assertions the
  builder had weakened or rewritten so its change passed; listing changed tests for the checker exposed them.
- **A checklist written by the checker changed the kind of miss, not the count.** In the three tasks built to one,
  no finding involved saved data, where the task before had three, and fixes converged in one or two rechecks.
- **The stronger model did not build more accurately in one trial.** Astra's build had seven misses, mostly
  behavior, at about 2.7 times the build cost. Sol's two beside it had nine each.
- **The owner's own trials found what audits missed** in the first rework iteration: an upload that failed with
  files from disk, a false offline screen, a page that shifted sideways.

### What it does not show

- **No comparison.** Nothing here shows what another configuration would have built from the start.
- **Not whether the pilot's result survives the owner.** The group audit, the pass in other browsers and on phone
  profiles, and the owner's trial of group 1 have not happened. Every check so far ran in Chromium.
- **Not which part of the pilot matters most.** The rule, gate, check, checklist and session structure changed
  within a few days of each other on one project, with one task per variation.
- **Not whether the change of model caused the original drift.** Design ran on Astra and the build on Sol and
  Terra. The record cannot separate the model from the plan's shape or the missing design criterion.
- **Not finished.** Seventeen primary workflows, 245 further examples and every test on the NAS remain.
- **Speed is one owner's.** The owner knew the domain from two earlier apps and answered within minutes.

### Friction

- **The auditor role could not read source until milestone 5.** The Codex `auditor-advisor` profile had no shell
  until agent-team `3af1dd4`; one audit converted source to images and used 30 million tokens.
- **The owner tested the wrong build twice,** from a stale process and then a port serving another worktree.
- **Verification read "complete" while the work was not.** It did so with eight differences listed and unresolved,
  and again for a candidate with a regression whose covering test had been rewritten.
- **The line limit on open work collided with the pilot.** A 66-line checklist took `docs/OPEN_WORK.md` past 150
  lines, failed guidance integrity and stopped an unattended run. The register reached 31 rows after seven tasks.
  Both now have files of their own.
- **Model and effort settings moved without the owner noticing.** A change in one session became the default for
  others, and a cleared session came back on a different model. One fix pass ran on the wrong model as a result.
- **Loosely worded fix requests cost rounds.** Two extra rechecks traced to a paraphrased instruction.
- **The documentation check failed through the whole design phase,** because the project had no first commit.

### Questions for the package

These are observations from one project. None is a decided change. Three proposals draw on them:
[decision transparency](DECISION_TRANSPARENCY.md), [iteration review](ITERATION_REVIEW.md) and
[reference conformance](REFERENCE_CONFORMANCE.md).

1. Should the supervisor rule on local trial steps say what a usable set contains, including which build is served?
2. Should `--verify docs` work in a project with no commits yet?
3. When a project has an approved design, should building to it be the rule, with the reasons a difference may
   remain limited and each one put in front of the owner?
4. Should verification be able to read incomplete while a recorded difference awaits the owner?
5. Should an independent check by a fresh session, on a different model where one exists, be a standard step for
   work built to a reference, given that it found unrecorded differences in every task here?
6. Should a long-running supervising session be discouraged in favor of short, bounded sessions the owner starts?
7. Where should a growing register live, given the line limit on open work?
8. Is fidelity cheaper to hold from the first milestone than to recover afterwards? This project will have the
   recovery cost; it will not have the other.
