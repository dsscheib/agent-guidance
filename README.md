# Reusable project guidance (v4)

Lean project instructions, tiers, templates, and deterministic verification built for a capable model working alone, with `agent-team` specialists as an option. It works with Claude Code, Codex, Antigravity, Copilot CLI, and any agent that reads `AGENTS.md`. It is a starting point for a project—not evidence of implementation, testing, deployment authorization, or release acceptance.

## Quick start

**Existing repository, or upgrading from v2/v3?** Do not overwrite it with `--install`. From a checkout of this repository, read [the upgrade procedure](docs/procedures/upgrade-guidance.md) and run `python3 manage.py --plan-upgrade /path/to/project --patch /tmp/upgrade.patch`.

For a new project:

1. **Install the tier and features your project needs** (from this checkout):

   ```sh
   python3 manage.py --install /path/to/project --tier internal --dry-run
   python3 manage.py --install /path/to/project --tier internal
   ```

   Optional flags:
   - `--features release-review,ui,ui-design,reference,stack-go,stack-rust,stack-react-native,embedded` — opt-in modules (`release-review` adds the deep pre-release audit skill to `prototype`/`internal`; `ui` adds `docs/UI.md`; `ui-design` adds the interactive `ui-design` skill on top of `ui`; `reference` is for a project built from an approved design, specification, or worked example: it adds `docs/REFERENCE_DIFFERENCES.md` and the `reference-check` skill, and `--verify` then reads `incomplete` while a recorded difference awaits the owner).
   - `--tools claude,codex,antigravity,copilot` — install adapters and guardrails only for the agent CLIs you use (default: all).
   - `--all` — install all standard v2/v3-equivalent modules (everything except `enterprise`, `ui-design`, `reference`, `stack-react-native`, and `embedded`).

   Fresh installs omit optional sections that do not apply (such as `## Release qualification profile` below `production`). Running `--install` again never overwrites customized files without `--force`; it updates `.guidance.json`, refreshes generated tables inside `AGENTS.md`, adds applicable sections and inventory rows in `PROJECT_PROFILE.md`, updates unmodified guardrail files when modules change, preserves custom sections appended to `AGENTS.md` (such as an `agent-team` install), and refuses without upgrading if run from a different guidance commit (use `--plan-upgrade`).

2. **Add specialist subagents (optional):** on changes to existing software, one session passed as often as a supervisor with a specialist in our tests, and over the whole task mix (new builds included) it cost less per passing change. Add a team for independent review, for new builds, or for work that splits into parallel ownership, such as a board, its firmware and its enclosure. Install this guidance first, then run [agent-team](https://github.com/dsscheib/agent-team) with a preset or roles. For example, from the team checkout:

   ```sh
   python3 bootstrap.py --project /path/to/project --platforms claude antigravity codex copilot \
     --preset software-lean --with-agents-md --apply
   ```

   When selecting a subset, use the same clients in guidance's `--tools` and the team's `--platforms`. Add `--with-skills` for the team's domain skills. The team appends managed delegation guidance to `AGENTS.md` and puts client-specific escalation notes in `docs/agent-team/`. If the team's `--check` reports the existing Claude import as untracked, use the same team options with `--refresh-managed` to preview adoption, then add `--apply` after reviewing the preview.

   If the team ran first with `--with-agents-md`, this installer preserves the existing `AGENTS.md`. A passing structural verifier does not mean the guidance rules were merged. Install guidance with the same tier, features and tools in a disposable directory, then incorporate its rules and generated blocks into the project's `AGENTS.md`. Keep local instructions outside the team's marked blocks and leave the blocks intact. Resolve duplicate starter rules instead of copying two instruction sets. Run `python3 manage.py --sync /path/to/project` to regenerate and track the merged blocks, then run the project verifier and the team's `--check` with the original selection. Do not use `--force` for this merge. On v3/v4 upgrades, the planner preserves appended content where the merge is clean. Resolve conflicts by hand, including appended content from v2 installs. Guidance sync and upgrades leave separately installed specialist profiles and domain skills alone.

3. **Fill [PROJECT_PROFILE.md](PROJECT_PROFILE.md):** ask your agent to inspect the repo, fill inferable values above `## Command inventory` as `Proposed — inferred from <file>`, mark inapplicable inventory rows `Proposed: Not applicable: <reason>`, ask you the remaining decisions in one batch, and confirm:

   ```sh
   python3 scripts/verify.py --require code
   ```

   **Installed `--tier notes`?** It has no profile and no verifier, so skip steps 3 and 4: fill the placeholders in its `AGENTS.md` (delete the lines that do not apply), then check it from this checkout:

   ```sh
   python3 manage.py --project /path/to/project --require code
   ```

4. **Verify changes before handoff:**

   ```sh
   python3 scripts/verify.py --verify            # development gates
   python3 scripts/verify.py --verify docs       # docs-only changes
   python3 scripts/verify.py --verify release    # release candidates
   ```

## Choosing a tier

Pick the lowest tier whose risks match your project; see [Tier gate expectations](docs/procedures/release-readiness.md#tier-gate-expectations) for the full gate matrix.

| Tier | Intended use | Included modules & extras |
|---|---|---|
| `notes` | Any project that will not adopt the package yet | One short `AGENTS.md` of project facts (commands, git policy, scope and open decisions) and the pointer a tool needs to load it. No rules, verifier, hooks or registers |
| `prototype` | Small / personal experiments | Core guidance, verifier, open-work register (`--features release-review` optional) |
| `internal` | Trusted users, data that matters | Adds `DESIGN_DOC.md` and `docs/RUNBOOKS.md` (`--features release-review` optional) |
| `production` | External users or uptime commitments | Adds `release-review`, `release-readiness`, readiness & verification registers |
| `enterprise` | Roles, traceability, supply chain | Adds `docs/ENTERPRISE.md`, PR template, CI/supply-chain gate rows, strict guardrails |

In our tests on fifteen held-out tasks from short requests (twelve changes to existing code and three new builds), on the two models we tried, the work passed about as often with no guidance file as with the `notes` file or the full package: on each model the three results were within two passes of thirty. The study had set a margin of four runs beforehand for calling an arm worse than a reference, and applied the same margin here ([the study](maintainer/V5_STUDY.md)). Each task was one session's work. The higher tiers add upkeep (current documents, computed verification, release gates), which those tests did not measure. Installing a higher tier over `notes` moves your notes file, unchanged, to `NOTES.md` (the install stops if a different `NOTES.md` is already there; nothing is moved when the notes file was never filled in) and installs the package's `AGENTS.md`; move the values into `PROJECT_PROFILE.md` (an agent can do it), then delete `NOTES.md`. An `AGENTS.md` that was yours before the notes install is left as it is unless you pass `--force`.

## Agent support and selective skills

[AGENTS.md](AGENTS.md) holds the compact universal and supervisor rules (plus generated routing and on-demand skill rows for installed modules). Always-on `AGENTS.md` does not load routine procedure skills; only explicit heavy workflows expose `SKILL.md` wrappers when their module is installed:

| Skill | Installed with | Purpose |
|---|---|---|
| `release-review` | `production`, `enterprise`, or `--features release-review` | Deep read-only pre-release audit across risk areas and subagents |
| `release-readiness` | `production`, `enterprise` | Assembling gate evidence and recording candidate readiness |
| `ui-design` | `--features ui-design` | Intentional visual direction, typography, layout rhythm, and craft polish |
| `reference-check` | `--features reference` | A reference checklist before a task is built, and a fresh session's check of the built work against the approved reference |

Per-tool adapters installed inside projects:
- **Claude Code:** `CLAUDE.md` (`@AGENTS.md`), `.claude/settings.json` (git/PR guardrails + `.env` read deny), `.claude/skills/`.
- **Codex:** `AGENTS.md`, `.codex/rules/guidance.rules`, `.agents/skills/`.
- **Antigravity:** `AGENTS.md`, `.agents/skills/` (user-level command rules live outside repos).
- **Copilot CLI:** `AGENTS.md`, `.github/hooks/guidance.json` + `guidance_guardrail.py`, `.agents/skills/` (validating/syncing existing generated `.claude/skills/` wrappers when present).

## Commands

**In an installed project** (`scripts/verify.py`, zero repo tooling bloat):
- `python3 scripts/verify.py` — checks links, `CLAUDE.md` shims, selective skill wrappers, document budgets (`PROJECT_PROFILE.md` <= 250 lines, `docs/OPEN_WORK.md` <= 150 lines, pointer files <= 10 lines), enterprise guardrails/notes, and placeholder counts.
- `python3 scripts/verify.py --require code` / `--require release` — fails if placeholders remain at that stage.
- `python3 scripts/verify.py --verify [development|docs|release]` — runs configured command-inventory gates (`timeout 60m` overrides `--timeout 900`; `--receipt FILE` writes JSON; a gate that reruns the phase already running fails instead of recursing) and prints the verbatim `Verification:` summary line. A failed gate's whole output is kept in one file per gate in the system temporary folder, named in the report and replaced on the next run. With the `reference` feature installed, the line reads `incomplete` while a row in `docs/REFERENCE_DIFFERENCES.md` awaits the owner.

**From this template repository** (`manage.py`):
- `python3 manage.py` — validates templates, links, adapters, budgets, manifest SHA-256 hashes, `test_install.py`, harness scorer tests, and `run_scenario.py --check`.
- `python3 manage.py --install DIR --tier T [--features ...] [--tools ...] [--dry-run] [--force]` — installs modules into a project and writes `.guidance.json`.
- `python3 manage.py --sync [DIR]` — regenerates `AGENTS.md` generated tables, selective `SKILL.md` wrappers (skipping repo-only procedures), and maintainer role agents (in template mode).
- `python3 manage.py --plan-upgrade DIR [--patch FILE]` — plans safe upgrades from v2/v3 (`PACKAGE_MANIFEST.json`) or v4 (`.guidance.json`), auto-removing untouched retired v3 docs and flagging customized ones for review.
- `python3 manage.py --check-upgrade DIR [--since REV]` — verifies open items, deployed revisions, and local edits survived an upgrade.
- `python3 manage.py --update-manifest` — refreshes `PACKAGE_MANIFEST.json` entries and hashes (template mode).

To run checks on every commit, enable the hook: `git config core.hooksPath scripts/hooks`.

## Further reading and benchmark results

- **Working with an agent:** see [docs/WORKING_WITH_AGENTS.md](docs/WORKING_WITH_AGENTS.md) for a one-page habit for the engineer who writes the request and a starting model per tool, drawn from [the study](maintainer/V5_STUDY.md).
- **Adoption guide & v4 overview:** see [maintainer/README.md](maintainer/README.md) for when to adopt (or skip) this package, recommended tier adoption steps, and a map of repository tooling.
- **Evaluation results:** see [maintainer/RESULTS.md](maintainer/RESULTS.md) for the no-guidance vs. v4 benchmark summary and full per-run log across Claude Code, Codex, and Antigravity.
