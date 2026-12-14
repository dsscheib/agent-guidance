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
| [Pintray](#pintray-december-2026) | 2026-12-12 to 14 | New build, design first, then rework to the design | `4.1`, `internal` tier, `ui` feature | agent-team `v2`: `implementer`, `auditor-advisor` | Codex CLI `0.177.3`: Astra, Sol, Terra |

## Pintray, December 2026

Status: in progress. Six milestones are built, audited and merged; the build did not match the approved design, and
the first of several rework iterations is accepted. Nothing is released. Written 2026-12-13 and revised 2026-12-14
from the Codex session transcripts (98 session files) and the project's `docs/OPEN_WORK.md`. Read in full: the
owner's messages and every final reply in the main sessions, and the final reports of the auditors. Counted but not
read: tool calls. Not readable: the briefs the supervisor sent to its agents, which the transcripts store encrypted.

### The project and its setup

Pintray is a self-hosted electronics parts inventory for hobbyists: a Go server with SQLite and an embedded Vue
single-page app, meant to run on a small ARMv7 NAS. The owner already had two working apps covering the same ground on
another stack and wanted a third with a new design, to learn the stack and compare them. The repository is private.

- **Guidance.** Version `4.1` at the `internal` tier with the `ui` feature, installed for Codex only.
- **Team.** agent-team `v2` with two roles: `implementer` (Terra, medium effort) and `auditor-advisor` (Astra at
  `xhigh`; 6.2 for the first audit, 6.3 after the owner changed the pin).
- **Primary sessions.** The owner chose the model for each phase: Sol at high effort to bootstrap and write
  requirements, Astra 6.3 at high effort for all design work, Sol at high effort to supervise each milestone.
- **How the owner worked.** No code was allowed until the screens were settled. Each milestone then ran as one fresh
  session under a standing goal that named `AGENTS.md`, `PROJECT_PROFILE.md`, `docs/OPEN_WORK.md` and the milestone
  number and, from milestone 3, ended "fix every issue it finds until the auditor finds no more problems".

### What happened

Times are the owner's local time.

| Phase | When | Primary model | Result |
|---|---|---|---|
| Bootstrap and requirements | 12th, 11:19 to 11:42 | Sol | 24 requirements with acceptance checks and a six-milestone plan grouped by technical capability; no code |
| Design | 12th, 11:43 to 19:49 | Astra | An interactive prototype of every workflow for desktop and phone in both themes, a 139-page portfolio and 160 part illustrations; `docs/UI.md` describes each decision in prose and links to the prototype 83 times |
| Milestones 1 to 4 | 12th, 19:51 to 13th, 11:40 | Sol, with Terra implementers and Sol workers | Runtime, accounts, inventory, projects, storage, labels, stocktakes, picking, suppliers, offline app; each audited, with 6, 5 and 17 findings in the audits whose counts were reported |
| Milestone 5: import, export, recovery, packaging | 13th, 22:59 to 14th, 00:03 | Sol, with two Terra implementers | First audit with a shell; several rounds; release gates passed |
| Milestone 6: acceptance | 14th, 10:58 to 11:41 | Sol, with two Sol workers | The owner asked for a whole-project audit against the design before any test on the NAS; the auditor signed off in 37 minutes |
| Retrospective | 14th, 12:02 to 12:13 | Astra | The owner: what was built "does not look or work like the design I approved" |
| Rework iteration 1: shared shell | 14th, 12:20 to 17:55 | Sol implementing, Astra coaching the owner in a second pane | Header, navigation, theme control and More menu rebuilt from the prototype's own markup, styles and drawings; three audits; accepted and committed |

Tokens, as Codex reported them: about 1,344 million in all, about 98% of it cached input. About 1,104 million came
before the retrospective and about 240 million after it.

| Use | Model | Tokens (millions) |
|---|---|---|
| Primary sessions: bootstrap, milestone supervisors, rework implementer | Sol, high | 620 |
| `implementer` | Terra, medium | 264 |
| Primary sessions: design, retrospective, coaching | Astra 6.3, high | 142 |
| `auditor-advisor` | Astra, xhigh | 138 |
| Workers the supervisor started without a role | Sol, high | 122 |
| Codex's own command review | `codex-auto-review` | 57 |

### What the extra spending found

- **Audits found engineering defects the verifier had passed.** Milestone 2 reported
  `Verification: complete (development gates: 4 passed)` with the browser suite green in three browsers. The owner
  asked for an audit, and it found six defects by reading source, three of them high severity. Milestones 3 to 5
  repeated the pattern, and each finding was fixed with a regression and rechecked.
- **Those audits did not find that the build had left the design.** Counting tool calls that name the prototype
  file: 466 in the design sessions, one across the milestone 4 supervisor, workers and auditors, and none in
  milestone 5. The builders read `docs/UI.md` a few times each and seldom followed its links. Milestones 2 to 5 had
  no exit criterion about the design; the plan first required a comparison in milestone 6.
- **A whole-project audit asked to confirm no gaps confirmed it.** The milestone 6 auditor reported all pages
  rendered and all 31 walkthrough examples exercised, and confirmed "zero remaining functionality gaps against the
  approved baseline and zero remaining defects". Within the hour a comparison of the shell alone measured a header 4
  pixels short, a More menu 100 pixels narrow, a different breakpoint, and two behaviours that differed.
- **A narrow audit with a different brief found defects every time.** In iteration 1 the same role on the same model
  was given one workflow, told to derive its criteria from the design before seeing the implementer's report, and
  told not to produce a zero-defect conclusion. It returned six findings after the owner had passed the header by
  eye. A fresh auditor on the repaired candidate found five more that the new regressions had missed.
- **The owner's own trials found what audits missed.** Attachment upload failed with files chosen from disk; the
  offline screen appeared with the server up; the page shifted sideways when a scrollbar appeared. Two other things
  the owner noticed in iteration 1 were faithful to the prototype, and the owner changed the design.
- **Records carried the work across contexts.** Each milestone began in a fresh session on a different model and
  picked up from the three named files. The same records did not carry the look and behaviour of the screens.

### What it does not show

- **No comparison.** Nothing here shows what another configuration would have built. The owner's assumption is that
  holding each milestone to the design from the start would have cost less than recovering it afterwards; one
  iteration of recovery is too little to test that, and the original build has no fidelity arm.
- **Not whether the change of model caused the drift.** Design ran on Astra and the build on Sol and Terra. The
  owner wonders whether leaving Astra to plan and delegate throughout would have cost less overall. The record
  cannot separate the model from the plan's shape, the missing criterion, or what the encrypted briefs said.
- **Not finished.** Iteration 1 covered the shell only and used about 240 million tokens for 546 added lines of app
  source and 1,315 of tests and comparison tooling. Every workflow screen remains, as do all tests on the NAS.
- **Exact fidelity was not reached.** Measured sizes match the prototype, but the full pixel comparison still
  reports differences; some were traced to browser rendering and some are unexplained. The owner accepted with
  those recorded as open.
- **Speed is one owner's.** The owner knew the domain from two earlier apps and answered within minutes.

### Friction

- **The auditor role could not read source until milestone 5.** The Codex `auditor-advisor` profile had no shell.
  In milestone 3 the supervisor converted source to images for it, and that audit used 30 million tokens; in
  milestone 4 the supervisor started a second, unnamed agent to read source. agent-team `3af1dd4` (2026-12-13)
  stopped disabling the shell, and the milestone 5 auditor read the diff directly and used 20 million.
- **The owner tested the wrong build twice.** The trial launcher left an older process running after a rebuild, and
  later a port served the original tree while the candidate sat in a separate worktree. The coach then required the
  worktree path, branch and port in every set of trial steps, and checked the served binary's hash.
- **The screenshot comparison had to be made repeatable first.** Two captures of the unchanged prototype differed
  by 2,736 pixels because of a tap highlight. Reference against reference came before reference against candidate.
- **The full verifier failed under load.** One browser test timed out twice until the suite ran on one worker, and
  browsers crashed when captures ran beside it.
- **The documentation check failed through the whole design phase.** The project had no first commit for seven
  hours, and `verify.py --verify docs` rejected the uncommitted files each time.
- **Neither the audit nor usable trial steps were prompted.** The owner asked for the first audit, and had a rule
  added to the project profile requiring setup, numbered steps and expected results in every milestone reply.

### Questions for the package

These are observations from one project. None is a decided change.

1. Should the supervisor rule on local trial steps say what a usable set contains (setup, numbered steps, expected
   results, and which build is being served), since the owner had to add that?
2. Should `--verify docs` work in a project with no commits yet, where every file is uncommitted?
3. Should a new build with specialists installed prompt for an independent review at a milestone boundary, or does
   that belong in the owner's request, as it ended up here?
4. When a project has an approved design artifact, should each iteration that touches a screen be accepted against
   that artifact, with evidence the owner can look at, and not against a prose description that links to it?
5. Should an auditor report each item it checked as matching, an approved deviation, open or unverified, in place
   of one verdict? The request to iterate "until the auditor finds no more problems" ended when the auditor said so.
6. Is fidelity cheaper to hold from the first milestone than to recover afterwards? This project will have the
   recovery cost; it will not have the other.
