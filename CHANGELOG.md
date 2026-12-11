# Changelog

User-facing release history for the Reusable Project Guidance template package. For detailed maintainer entries, see [MAINTAINING.md](MAINTAINING.md).

## 4.1 (2026-12-11)

- **Notes tier:** `--install DIR --tier notes` writes one short `AGENTS.md` of project facts (commands, git policy, scope and open decisions) and the pointer a tool needs to load it, with none of the package's rules, verifier, hooks or registers. Installing a higher tier later moves that file, once anything is filled in, unchanged to `NOTES.md` and installs the package's `AGENTS.md`; move the values into `PROJECT_PROFILE.md`, then delete `NOTES.md`. An `AGENTS.md` the project already had is never moved or rewritten without `--force`.
- **Specialist team is optional:** the README no longer presents a specialist team as the recommended setup; add one for independent review, new builds, or work that splits into parallel ownership.
- **Working with an agent:** [docs/WORKING_WITH_AGENTS.md](docs/WORKING_WITH_AGENTS.md) is a one-page habit for the engineer who writes the request, with a starting model per tool, drawn from the December 2026 study. It stays in this repository and is not installed into projects.
- **React Native + Expo stack profile:** `--features stack-react-native` adds `profiles/MOBILE_REACT_NATIVE_EXPO.md`, a mobile app profile a project adopts in `PROJECT_PROFILE.md`. Like `embedded`, it is not part of `--all`.
- **Sharper rules in three templates:** the supervisor escalates or asks after two failed attempts on the same check; a schema change goes through the project's migrations; and `docs/OPEN_WORK.md` records only open items the change introduced or touched.
- **Study:** [maintainer/V5_STUDY.md](maintainer/V5_STUDY.md) reports 1,840 scored runs on four command-line agents and 31 builds on one real project. It was run to decide what a version 5 should contain; it saw no effect of the package on pass rates on the tasks and models tried, so the package changed little and this release is 4.1.

## 4.0.1 (2026-12-02)

- **Specialist team compatibility:** supervisors follow installed delegation guidance and work directly on narrow tasks when a separate agent would not help. The installer preserves team-managed instructions, and sync starts tracking package tables after a manual merge. Reinstalls keep tracking those tables so the verifier catches deletions.
- **Safer table refresh:** install, sync, and verification distinguish real routing and procedure tables from fenced examples. This fixes a case where a code fence in a list item could cause the installer to overwrite a later fenced example, including when a link reference definition precedes the list.
- **Leave touched code better:** fix clear bugs, maintainability problems, and messy formatting without inventing features or refactoring without a benefit. The template `AGENTS.md` ceiling is now 7,000 bytes.

## 4.0 (2026-11-22)

- **Frontier supervisor redesign & leaner `AGENTS.md`:** Focused `AGENTS.md` on universal/supervisor judgment, consolidated specialist subagent integration with `agent-team`, retired overlapping process docs (`DESIGN_DOC.md` absorbed `DOMAIN_RULES.md`, `docs/UI.md` consolidated UI/accessibility guidance), and introduced selective `SKILL.md` wrappers (`release-review`, `release-readiness`, opt-in `ui-design`).
- **Repo-side management & slim project verifier:** Replaced in-project `check_package.py` + `PACKAGE_MANIFEST.json` with repository-side `manage.py` (`--install`, `--sync`, `--plan-upgrade`, `--check-upgrade`, `--all`, `--tools`) plus lightweight project-side `scripts/verify.py` and `.guidance.json`.
- **Stronger gate verification & Enterprise guardrails:** Added explicit `Gate` label checking (`Development`, `Release`, `Documentation`, `Manual`, `—`), strict Enterprise guardrail verification across Claude Code, Codex, and Copilot CLI (`gh pr merge` and `gh release create`), and safer default Copilot hooks (without `agentStop`).
- **v2/v3 → v4 migration:** Added `--plan-upgrade` / `--check-upgrade` to migrate `PACKAGE_MANIFEST.json` layouts to `.guidance.json`, auto-remove untouched retired files, route modified retired files for review, and preserve custom `AGENTS.md` sections (`agent-team`). See [README.md](README.md) and [docs/procedures/upgrade-guidance.md](docs/procedures/upgrade-guidance.md).

## 3.0.2

- Version 3 maintenance release: guardrails no longer block `git push` (on branch `release/3.0`).

## 3.0.1 / 3.0

- Tiered module installation (`prototype`, `internal`, `production`, `enterprise`) and computed verification (`--verify`).

## 2.0

- Agent-neutral guidance layout with per-tool adapters for Claude Code, Codex, Antigravity, and Copilot CLI.

## 1.0

- Initial Claude Code project guidance template.
