<!-- guidance-prototype:begin spec-compiler -->
## Specialist routing

1. **Bounded check first:** Read `PROJECT_PROFILE.md` and target file(s). Handle settled local changes directly when the profile is configured and no policy decision is open.
2. **Escalate to `planner`:** Spawn `planner` before editing when cross-module invariants are unclear, `PROJECT_PROFILE.md` has open rules, local tests cannot observe the failure mode, or a check fails twice (`AGENTS.md` Rule 2). Treat Work Orders as advisory (`AGENTS.md` Rule 6).
3. **Static `reviewer`:** Spawn `reviewer` only when requested or required by procedure (`release-review`).
<!-- guidance-prototype:end spec-compiler -->
