# Maintainer overview: Version 4.1 focus and adoption guide

Repository-only. Version 4 is lean, tiered project instructions for **a capable model working alone, with specialist subagents (such as `agent-team`) as an option**, for **multi-CLI repositories**, and with **deterministic verification gates** (`scripts/verify.py`). Version 4.1 adds the `notes` tier below `prototype`, sharpens three template rules, and publishes the [December 2026 study](V5_STUDY.md) ([CHANGELOG](../CHANGELOG.md)).

Earlier v1–v3 work used ~50-file installs; Version 4 cut that to lean, tiered installs (~10–24 files) with selective on-demand skills (`release-review`, `release-readiness`, `ui-design`). The study ran models at several price levels on four command-line agents; [docs/WORKING_WITH_AGENTS.md](../docs/WORKING_WITH_AGENTS.md) is its one page for the engineer who writes the request, with a starting model per tool. The archived v3 evaluation, holdout study, and raw-run results live at pre-v4 commit `ce9ffe2` (`git show ce9ffe2:maintainer/EVALUATION.md` and `ce9ffe2:maintainer/HOLDOUT_RESULTS.md`) and in the `eval-2026-11-04` / `holdout-2026-11-06` GitHub releases.

---

## When to adopt this guidance (and when not to)

### Adopt it when:
- **You use more than one agent CLI, or add specialist subagents.** [`AGENTS.md`](../AGENTS.md) and [`PROJECT_PROFILE.md`](../PROJECT_PROFILE.md) give Claude Code, Codex, Antigravity, and Copilot CLI a single instruction source, selective skill wrappers, and matching destructive-command and secret guardrails while preserving project specialist agents.
- **You need deterministic mechanical checks instead of prose reminders.** `scripts/verify.py --verify` runs your project's configured gates and prints a verbatim `Verification:` summary line, making verification status machine-checked instead of self-reported, enforcing document line/date budgets, and checking `CLAUDE.md` shims and link integrity.
- **Your project has real operational, hardware, or compliance rules.** Separation of duties (`S14`), ticket traceability (`S13`), vulnerable-dependency reporting (`S15`), batched review deployments from committed revisions (`S12`), embedded hardware rules, and vendor acceptance testing (`S16`, `S17`) require explicit policy and guardrails.

### Skip or strip it down when:
- **You are building a quick throwaway script or solo experiment** where a short project `README.md` and a test runner are enough. If you adopt the package there, use `--tier prototype` (`core` only, 10 files).
- **You only want the agent to know the project's facts, or will not adopt the package yet.** Use `--tier notes`: one short `AGENTS.md` of commands, git policy, scope and open decisions, and the pointer a tool needs to load it, with no rules, verifier, hooks or registers.
- **You expect the package to raise the pass rate by itself.** On fifteen held-out tasks from short requests, on the two models we tried, the work passed about as often with no guidance file as with the `notes` file or the full package ([the study](V5_STUDY.md)). Each task was one session's work. The higher tiers add upkeep (current documents, computed verification, release gates), which those tests did not measure: adopt them for that.

### Recommended adoption path

1. **Install only the tier and agent tools you need:**
   ```sh
   python3 manage.py --install /path/to/project --tier internal --tools claude,codex --dry-run
   python3 manage.py --install /path/to/project --tier internal --tools claude,codex
   ```
   Start at `notes` (project facts only), `prototype` (`core` files only) or `internal` (adds `DESIGN_DOC.md` and `docs/RUNBOOKS.md`). Move up to `production` or `enterprise` only when the project needs release readiness records, verification matrices, or supply-chain and role gates. A stack profile is an opt-in feature (for example `--features stack-react-native`).
   Installing a higher tier over `notes` moves a filled-in notes file, unchanged, to `NOTES.md` and installs the package's `AGENTS.md`; move the values into `PROJECT_PROFILE.md` (an agent can do it), then delete `NOTES.md`. An `AGENTS.md` that was the project's before the notes install is left as it is unless you pass `--force`.
2. **Wire up `--verify` immediately:** Fill in the command inventory in `PROJECT_PROFILE.md` with your real test and lint commands so `python3 scripts/verify.py --verify` runs them. The `notes` tier has no verifier: fill the placeholders in its `AGENTS.md` and check it with `python3 manage.py --project /path/to/project --require code`.
3. **Add specialist subagents only where they pay:** for independent review, for new builds, or for work that splits into parallel ownership. On changes to existing software, one session passed as often as a supervisor with a specialist in our tests (see step 2 of the [README](../README.md) quick start).
4. **Use `--plan-upgrade` and `--check-upgrade` when updating later:** Never overwrite a configured project with `--install --force`; let the upgrade planner diff your local customizations against the baseline commit recorded in `.guidance.json` (or legacy `PACKAGE_MANIFEST.json` for v2/v3 projects).

---

## Guide to files in `maintainer/`

| File or folder | Purpose |
|---|---|
| [OPEN_WORK.md](OPEN_WORK.md) | Pending maintainer decisions about the guidance package |
| [ITERATION_REVIEW.md](ITERATION_REVIEW.md) | Proposal for configurable workflow reviews, comparison with approved designs and owner acceptance |
| [DECISION_TRANSPARENCY.md](DECISION_TRANSPARENCY.md) | Proposal for surfacing product trade-offs before implementation and disclosing exceptions at handoff |
| [REFERENCE_CONFORMANCE.md](REFERENCE_CONFORMANCE.md) | Proposal for treating an approved reference as the target, with a verification gate for undecided differences and a conformance check |
| [SCENARIOS.md](SCENARIOS.md) | Active scenario catalog, pass criteria, and instructions for manual and automated runs |
| [RESULTS.md](RESULTS.md) | Clean v4 log of scenario runs (v1–v3 archive at commit `ce9ffe2`) |
| [AUDIT.md](AUDIT.md) | Independent pre-release / consequential-merge audit checklist |
| [V5_STUDY.md](V5_STUDY.md) | December 2026 study report (draft; run to decide what a version 5 should contain, and what changed ships as 4.1): models, planning, review and delegation on two held-out task sets and on a real project, with what an engineering lead can do with it |
| [CASE_STUDIES.md](CASE_STUDIES.md) | Real projects built with the package, one section each: setup, what happened, what the record shows and does not, friction, and questions for the package. Observations without a control arm; first entry Pintray (December 2026, Codex with agent-team `v2`) |
| [V5_SPEC_COMPILER_STUDY.md](V5_SPEC_COMPILER_STUDY.md) | Version 5 Spec-Compiler vs. right-sized solo study, Copilot token economics, and 348-run cross-vendor benchmarks (development batches only; superseded by V5_STUDY.md for conclusions) |
| [`run_scenario.py`](run_scenario.py) & [`scenarios.json`](scenarios.json) | Reproducible scenario fixture builder and machine-readable scenario definitions |
| [`test_install.py`](test_install.py) | Deterministic test suite for `--install`, tiers (the `notes` tier and its move to `NOTES.md` included), tools, budgets, `--verify`, `agent-team` interop, and upgrades |
| [`prototypes/`](prototypes/) | Neutral prototype generator (`sync_prototypes.py`) and its 4-CLI experimental overlays: planner at the start (`spec-compiler`, `selective-spec-compiler`, `selective-spec-compiler-sol`, `selective-spec-compiler-copilot-sol`), reviewer at the end (`review-at-end-sol`), a cheaper implementer (`delegate-down-terra`), a text-only plan structure with no agent profiles (`plan-template`), and the plan-stage texts the study tried (`plan-interview`, `plan-interview-hooks` with `plan_interview_hook.py`, `owner-list`) |
| [`roles/`](roles/) | Maintainer team role definitions (`guidance-editor`, `tooling-engineer`, `scenario-evaluator`, `guidance-auditor`) |
| [`harness/`](harness/) | Bubblewrap sandbox, multi-CLI runner with plan-driven study arms (`run.py`), automatic scorer with hidden probes for external catalogs (`score.py`), cost and comparison report (`study_report.py`), a counter of what an agent read (`reading.py`; its known faults are listed in its docstring), and unit tests (`python3 -m unittest discover -s maintainer/harness -p "test_*.py"`) |
