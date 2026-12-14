# Case studies: the guidance on real projects

Repository-only. Each section records one real project built with the package: how it was set up, what happened, and
what the record does and does not show. A case study is an observation of one project by its owner. It has no control
arm and no repeat runs, so it cannot say what another setup would have produced; the controlled comparisons are in the
[December 2026 study](V5_STUDY.md).

**Adding one.** Add a section at the end with the same six headings as the first, at most about 100 lines, and a row in
the table below. Write it from the session transcripts and the project's own records, which stay outside this
repository, and say which parts of them were read. Leave out hostnames, addresses, account names and credentials. Give
token counts as the tools report them; do not convert them to money unless the tool reports a price.

| Project | Dates | Kind of work | Guidance | Team | Tool and models |
|---|---|---|---|---|---|
| [Pintray](#pintray-december-2026) | 2026-12-12 to 13 | New build, design first | `4.1`, `internal` tier, `ui` feature | agent-team `v2`: `implementer`, `auditor-advisor` | Codex CLI `0.177.3`: Astra, Sol, Terra |

## Pintray, December 2026

Status: in progress. Four of six milestones are built and audited; nothing is released. Written 2026-12-13 from the
Codex session transcripts (58 session files) and the project's `docs/OPEN_WORK.md`. Read in full: the owner's messages
and every final reply in the main sessions, and the final reports of each implementer and auditor. Not read:
individual tool calls, and the briefs the supervisor sent to its agents, which the transcripts store encrypted.

### The project and its setup

Pintray is a self-hosted electronics parts inventory for hobbyists: a Go server with SQLite and an embedded Vue
single-page app, meant to run on a small ARMv7 NAS. The owner already had two working apps covering the same ground on
another stack and wanted a third with a new design, to learn the stack and compare them. The repository is private.

- **Guidance.** Version `4.1` at the `internal` tier with the `ui` feature, installed for Codex only.
- **Team.** agent-team `v2` with two roles: `implementer` (Terra, medium effort, with Sol and then Astra as its
  authored steps up) and `auditor-advisor` (Astra at `xhigh`; 6.2 for the first audit, 6.3 after the owner changed
  the pin).
- **Primary sessions.** The owner chose the model for each phase: Sol at high effort to bootstrap and write
  requirements, Astra 6.3 at high effort for all design work, Sol at high effort to supervise each milestone.
- **How the owner worked.** Short requests throughout ("Let's do it", "I like it", "What's next?"). No code was
  allowed until the screens were settled: "I'd like to finalize the screens as much as possible before we start
  building." Each milestone ran as one fresh session under a standing goal that named only `AGENTS.md`,
  `PROJECT_PROFILE.md`, `docs/OPEN_WORK.md` and the milestone number.

### What happened

Times are the owner's local time.

| Phase | When | Primary model | Result |
|---|---|---|---|
| Bootstrap and requirements | 12th, 11:19 to 11:42 | Sol, high | Guidance and team installed; 24 requirements with acceptance checks, drawn from the two earlier apps; an implementation plan of six milestones; no code |
| Design | 12th, 11:43 to 19:49 | Astra 6.3, high | Three interface proposals, then a hybrid the owner chose; every workflow prototyped for desktop and phone in both themes; a design portfolio of about 140 pages, 160 part illustrations, a permissions matrix; each decision recorded in `docs/UI.md` or the requirements as it was made |
| Milestone 1: runtime and fixtures | 12th, 19:51 to 21:26 | Sol, high, alone | About 12 minutes of agent work; the rest was the owner setting up access to the NAS for the native check |
| Milestone 2: accounts, inventory, projects | 12th, 21:28 to 22:34 | Sol, high, with three Terra implementers and a fourth for repairs | Built in 30 minutes; audit and one round of fixes took another 20 |
| Milestone 3: storage, labels, catalog, stocktakes | 12th, 22:37 to 23:29; owner's trial on the 13th | Sol, high, with two Terra implementers and two Sol workers | 52 minutes including the audit rounds |
| Milestone 4: picking, suppliers, offline app | 13th, 11:05 to 11:40 | Sol, high, with three Sol workers | 35 minutes including a 17-finding audit and its rechecks |

By the end of milestone 4 the tracked files held roughly 27,000 lines of Go, Vue and TypeScript and 11 migrations,
with 25 new files not yet added, and the browser suite had 48 tests. Earlier milestones ran that suite in Chromium,
Firefox and WebKit.

Tokens, as Codex reported them for the 50 session files from design onward: about 500 million, of which about 98% was
cached input. The bootstrap session added about 3 million.

| Role | Model and effort | Sessions | Tokens (millions) |
|---|---|---|---|
| Milestone supervisors | Sol, high | 5 | 187 |
| Design | Astra 6.3, high | 2 | 129 |
| `implementer` | Terra, medium | 6 | 74 |
| Workers the supervisor started without a role | Sol, high | 5 | 54 |
| `auditor-advisor` | Astra, xhigh | 3 | 32 |
| Source auditor without a role (milestone 4) | Sol, high | 1 | 11 |
| Codex's own command review | `codex-auto-review`, low | 27 | 14 |

### What the extra spending found

- **The audit failed a milestone the verifier had passed.** Milestone 2 reported
  `Verification: complete (development gates: 4 passed)` with the browser suite green in three browsers, and the
  supervisor called it complete. The owner asked for an audit before moving on. The auditor found six defects by
  reading source, three of them high severity: a temporary password could be resubmitted as its own replacement, a
  stale edit form could overwrite another editor's changes, and a late response could point reservations and picks at
  the wrong project. The supervisor's next reply began: "Milestone 1 passed the independent audit. Milestone 2 did
  not. Hold milestone 3." All six were fixed with regressions and rechecked.
- **Later milestones had the same pattern.** After milestone 2 the owner wrote the audit into each goal ("fix every
  issue it finds until the auditor finds no more problems"). Milestone 3 went through several rounds, with five
  findings in the last. Milestone 4's source audit returned 17 findings on a candidate whose focused tests passed;
  the first recheck left three open, two further edge cases followed, and then it cleared.
- **The cheaper implementer declined work beyond it.** In milestone 3 a Terra `implementer` was given storage and
  labels, replied that the scope needed "a major migration and cross-cutting implementation beyond this specialist's
  configured scope", and changed no files. The supervisor gave the work to Sol workers.
- **The owner's own trial found what tests and audit both missed.** Attachment upload failed in the owner's browser
  with files chosen from disk. The automated tests had used in-memory files over HTTPS. It was fixed with a
  regression the same morning.
- **The design phase removed decisions from the build.** The owner was asked nothing about product behaviour during
  milestones 2 to 4. Questions that did reach the owner there were about commits, NAS access and the owner's trial.
- **Records carried the work across contexts.** The two design sessions compacted six times between them, and each
  milestone began in a fresh session on a different model. Each picked up from the three named files. Asked whether to restart after the
  compactions, the design session answered that the decisions were in the project's documents, and they were.

### What it does not show

- **No comparison.** Nothing here shows what a cheaper configuration would have built or missed. The record shows
  that the audit and the owner's trial each caught real defects after the gates passed. It does not show that the
  defects would have reached a release without them, or that a cheaper auditor would have missed them.
- **Not finished.** Milestones 5 and 6 remain, covering import and export, the search API, migration from the
  earlier apps, and backup. Phone, printer and live supplier checks are open. Milestone 4 was uncommitted when this
  was written.
- **Not the most expensive option everywhere.** The owner moved implementation from Astra to Sol "to save some
  tokens", and routine work went to Terra. The spending that this record supports was on design and on review.
- **Audit independence varied.** The milestone 4 source audit ran on Sol, the model that supervised and wrote that
  milestone, in a fresh context. The Astra auditor saw only excerpts there and cleared one part of the design.
- **Speed is one owner's.** The owner knew the domain from two earlier apps and answered within minutes.

### Friction

- **The auditor role could not read source.** The Codex `auditor-advisor` profile has no shell. In milestone 3 the
  supervisor converted source to images for it, and that auditor used 30 million tokens. The project's retrospective
  added a rule to confirm the auditor's read access at the start. In milestone 4 the auditor still had none, asked
  for excerpts twice, and the supervisor started a second, unnamed agent with a shell to do the source review.
- **The documentation check failed through the whole design phase.** The project had no first commit for seven
  hours, and `verify.py --verify docs` rejected the uncommitted files each time; the session fell back to the full
  check and said so in six replies.
- **The full verifier was rerun while fixes were still moving.** The retrospective changed this to focused tests
  during a fix and the full check on the integrated candidate.
- **The trial steps in the completion replies were too thin to follow.** After milestone 3 the owner asked "How do I
  run local UAT?" and then had a rule added to the project profile requiring setup, numbered steps and expected
  results in every milestone reply.
- **The audit was not prompted.** At the `internal` tier nothing asked for an independent review at the end of
  milestone 2. The owner asked.

### Questions for the package

These are observations from one project. None is a decided change.

1. Should the supervisor rule on local trial steps say what a usable set contains (setup, numbered steps, expected
   results), since the owner had to add that?
2. Should `--verify docs` work in a project with no commits yet, where every file is uncommitted?
3. Should a new build with specialists installed prompt for an independent review at a milestone boundary, or does
   that belong in the owner's request, as it ended up here?
4. The auditor's missing read access belonged to agent-team, not this package, and cost more than anything else in
   the record. agent-team `3af1dd4` (2026-12-13) stops disabling the shell for Codex reviewers; the project's
   profile was changed to match the same day. No audit has run with it yet.
