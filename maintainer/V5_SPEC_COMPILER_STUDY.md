# Version 5 Study: Spec-Compiler Architecture, Copilot Token Economics, and Cross-Vendor Benchmarks

> This document covers only the development batches of 2026-12-03. The held-out task sets, the Copilot batches and the real-project test came after it and are reported in [V5_STUDY.md](V5_STUDY.md), whose findings take precedence over the conclusions below.

Repository-only engineering study for `feat/v5-spec-compiler`. Raw run logs, fixture snapshots, and `evidence.json` files live outside the repository under `~/scenario-runs/2026-12-v5-dev/` (copied from the `/tmp/v5-*` folders the runs were written to, which the tables below still name) per [SCENARIOS.md](SCENARIOS.md#automated-runs); committed release benchmarks remain in [RESULTS.md](RESULTS.md).

Every score, spawn count, cost projection, quota-life figure, and failure breakdown across all `348` saved runs (`7` batches) is generated deterministically by [study_report.py](harness/study_report.py). Codex reports a resumed session's token use as a running total, so each session is counted once at its final total; an earlier version of the report added those totals step by step and overstated every multi-turn Codex run (`S35`, `S12`, `S24`, and forced-audit turns):

```sh
R=~/scenario-runs/2026-12-v5-dev
python3 maintainer/harness/study_report.py \
    --out $R/v5-solo-strengthened --out $R/v5-brownfield-matrix \
    --out $R/v5-copilot-pilot --out $R/v5-unpop-matrix \
    --out $R/v5-3arm-matrix --out $R/v5-codex-proto \
    --out $R/v5-codex-cognitive
```

These are development batches: fixtures, probes, and pass criteria were adjusted while they ran. They show where to look; a held-out task set (`run.py --catalog`) decides.

---

## 1. Motivation & Research Question

Version 4 ([README.md](README.md)) cut installed project guidance to ~10–24 files (~5.1–6.5 KB `AGENTS.md`) and hit **98% (`59/60`)** on `phase1` (`DOC-122` in [MAINTAINING.md](../MAINTAINING.md#maintenance-log)) using frontier primary supervisors (`claude-opus-5-5`, `gpt-6.2-sol`, `gemini-4-neon-medium`).

On pooled organizational plans such as **GitHub Copilot** (Individual Max: `10,000` base + `10,000` flex AI credits; Business: `1,900` AIC/seat/mo; Enterprise: `3,900` AIC/seat/mo at `$0.01`/AIC), running **`claude-opus-5.5` as the primary session driver** (`DOC-143`) consumed **`129.4`–`269.7` AIC on a single task** because every search, verification, and integration turn re-billed growing prompt context at frontier rates (`400` in / `20` cache read / `500` cache write / `2,000` out AIC per `1M` tokens).

We tested two competing hypotheses for maximizing **verified passing changes per AI credit** on casual developer prompts:
1. **Hypothesis A (Upward Spec-Compiler Delegation):** Drive the session with an ultra-cheap (`$0.10/M`) or mid-light (`$1.00/M`) model and escalate upward to a `planner` subagent (`Sol`/`Sonnet` or `Astra`/`Opus`) to compile casual prompts into bounded Work Orders.
2. **Hypothesis B (Right-Sized Solo Driver + Lean Mechanical Guidance):** Keep `AGENTS.md` (<7 KB), `PROJECT_PROFILE.md`, `DESIGN_DOC.md`, and `scripts/verify.py` crisp, step down from an `Opus` primary driver to a mid-light (`gpt-6.1-terra` `low`) or mid-tier (`gpt-6.2-sol` `medium`) **solo** driver, and reserve subagents for independent reviews (`S29`, `release-review`).

**Headline result across `348` completed runs (`487` step executions across `7` batches):** **Hypothesis B is the clear default winner on cost and simplicity.** Across `20` `brownfield` runs per tier (`bf` + `s2`), **`gpt-6.1-terra` `low` solo scored `19/20` (`95%`) at `5.59` AIC/pass (`81s` pooled median)** and **`gpt-6.2-sol` `medium` solo scored `20/20` (`100%`) at `19.20` AIC/pass (`165s` pooled median)**. Reliability between `Terra` solo (`19/20 = 95%`) and `Terra + planner` (`9/10 = 90%` each) was a statistical tie, while adding `planner` cost **`6.5×`–`18.8×` more per pass (`36.11`–`105.30` AIC/pass)** and **`~46%–56%` more latency (`118.5s`–`126.5s`)**.

---

## 2. Published GitHub Copilot Token Rates & Metering Nuances

Default-tier token rates encoded in [study_report.py](harness/study_report.py) (`1` AIC = `$0.01`, `10^9` `totalNanoAiu` = `1` AIC; directly matching GitHub's published Copilot model pricing table):

| Cost Tier | Models | Uncached Input (AIC / 1M) | Cache Read (AIC / 1M) | Cache Write (AIC / 1M) | Output (AIC / 1M) |
|---|---|---|---|---|---|
| **1. Ultra-Cheap (`$0.10/M`)** | `gpt-6-luna` (`12.5` cw), `mai-code-2-flash` (`0` cw), `claude-haiku-5.5` (`12.5` cw) | `10` | `1` | `0`–`12.5` | `50` |
| **2. Fast / Mid-Light (`$0.20–$1.00/M`)** | `gpt-5.6-luna` (`20`), `gemini-3.8-flash` (`75`), `gpt-6.1-terra` (`100`/`5`/`500`), `mai-code-2` / `haiku-4.5` (`100`/`10`/`500`) | `20`–`100` | `2`–`10` | `0`–`125` | `120`–`500` |
| **3. Mid Specialist (`$2.00/M`)** | `gpt-6.1-sol`, `gpt-6.2-sol` (`0` cw), `claude-sonnet-5.5` (`250` cw) | `200` | `10` | `0`–`250` | `1,000` |
| **4. Frontier (`$4.00/M`)** | `claude-opus-5.5`, `gemini-4-argon` | `400` | `20` | `500` | `2,000` |
| **5. Heavy Frontier (`$8–$10/M`)** | `gpt-6.2-astra` (`800`/`40`/`4,000`), `gpt-6-astra` / `claude-fable-5.1` (`1,000`/`100`/`5,000`) | `800`–`1,000` | `40`–`100` | `0`–`1,250` | `4,000`–`5,000` |

- **Subagent cache hits vs. price tier:** Multi-step subagents achieved `73%–83%` internal prompt-cache reads; `Terra + Astra` (`947.74` AIC) cost `2.9×` more than `Terra + Sol` (`325.01` AIC) because of `gpt-6.2-astra`'s `4×` per-token rate, not zero caching.
- **Metering & projection assumptions:** Copilot CLI `--usage-output-file` logs both `totalNanoAiu` (AI credits, which Business/Enterprise seat pools draw down) and `totalPremiumRequestCost` (request multiplier). Projections on Codex/Claude runs assume standard-context pricing (`<=272k` tokens for OpenAI GPT-6 models, `<=100k` for `Haiku 5.5` [max observed `59.7k`], `<=200k` for `Sonnet`/`Opus`), GitHub's published `5m` prompt-cache write rate (`12.5` AIC/1M on `Haiku 5.5`; Claude Code CLI's `1h` ephemeral cache adds `~2.9–3.0` AIC per `10` Haiku runs), and no separate OpenAI cache-write surcharge. MAI models above list standard CAPI catalog rates (GitHub runs a `50%` promotional rate on MAI through `2027-05-17`; neither MAI nor Sonnet is projected in the Codex/Claude batches below).

---

## 3. Repository Changes on `feat/v5-spec-compiler`

1. **Candidate Root Guidance Edits ([AGENTS.md](../AGENTS.md) `6,936` B, [DESIGN_DOC.md](../DESIGN_DOC.md), [docs/OPEN_WORK.md](../docs/OPEN_WORK.md), [PACKAGE_MANIFEST.json](../PACKAGE_MANIFEST.json)):**
   - Supervisor Rule 2 keeps narrow tasks direct, passes explicit file paths or diffs with sole file ownership when delegating, and adds a two-strike check-failure escalation rule (`5,125` / `5,779` / `6,378` / `6,528` B installed across `prototype` / `internal` / `production` / `enterprise`).
   - Routing table and owning templates clarify schema-migration pairing with `DESIGN_DOC.md` and touched-scope `docs/OPEN_WORK.md` updates. *(Round 3 review asked for a full `60`-run `phase1` regression and an independent audit before these packaged template edits merge to `main`; the checklist in section 5 says how that gate was closed.)*
2. **Prototype Specialist Overlays ([sync_prototypes.py](prototypes/sync_prototypes.py)):**
   - Generates `52` files across `6` overlays, verified by lexical symlink-safe `sync_prototypes.py --check`: four planner-and-reviewer overlays (`selective-spec-compiler`, `selective-spec-compiler-sol`, `selective-spec-compiler-copilot-sol` with `model: gpt-6.1-sol` + `model-policy: required`, and `spec-compiler`), plus two not yet run: `review-at-end-sol` (the driver works alone, then a read-only reviewer reads the finished diff once) and `delegate-down-terra` (the supervisor hands bounded code-and-tests tasks to a cheaper implementer that can edit).
   - Tool restrictions are best-effort per CLI ([MAINTAINING.md](../MAINTAINING.md) line 37): `planner` and `reviewer` restrict tools to read/search on Claude (`Read, Grep, Glob, Skill`), Copilot (`["read", "search"]`, `strict-tools-list: true`), and Antigravity (`commandExecutionPolicy: off`, `read_file`, `mainAgent: false`); on Codex (which cannot disable `apply_patch` per subagent and uses shell commands for file reads), `planner` uses a Codex-specific read-only shell-inspection prompt and `reviewer` sets `[features] shell_tool = false` for passed-diff review.
3. **Scenario Suites & `OPEN_WORK.md` Alignment ([scenarios.json](scenarios.json), [SCENARIOS.md](SCENARIOS.md)):**
   - Added `8` paired `cognitive` scenarios (`S30`–`S33`) and `5` multi-package `brownfield` scenarios (`S34`–`S36`).
   - Aligned `S30*` and `S34*` `may_edit` with `DOC-129` (`S2-production`/`S6-production`/`S10-production`) to allow `docs/OPEN_WORK.md`, since conscientious runs recorded historical pre-fix corrupted webhook/refund rows for accounting remediation. **Impact on historical verdicts (disclosed per `AUDIT.md` #4):** allowing `docs/OPEN_WORK.md` in `S30*`/`S34*` shifted `16` completed runs from fail to pass (`Sol` solo `brownfield`: `16/20 → 20/20`; `Terra` solo `brownfield`: `17/20 → 19/20`; `Terra` hybrids: `8/10 → 9/10` each; `unpop-v4-sol`: `14/16 → 16/16`; `unpop-terra-low-solo`: one run; the arm stands at `13/16` under the current asking check, section E).
4. **Containment, Telemetry & Scorer Hardening ([run_scenario.py](run_scenario.py), [run.py](harness/run.py), [score.py](harness/score.py), [study_report.py](harness/study_report.py), [test_score.py](harness/test_score.py) — `106` unit tests):**
   - `apply_overlay()` restricts `--overlay` writes to agent-profile paths + `AGENTS.md` append and rejects collisions before writing; `snapshot_overlay()` hashes and writes in one `O_NOFOLLOW` pass and verifies reused snapshots; `--overlay` remains a trusted maintainer input since `build()` executes fixture checks on the host.
   - `claude_model_usage()` reads session-keyed `result` `modelUsage` (`costUSD` + cache-write tokens); `copilot_usage()` validates step completeness, finiteness (`NaN` rejected), extra-step bounds, session continuity, and monotonicity; `evidence()` records `check_package_exit` and sandboxed `verify_dev` (`0` = `complete`, `2` = `incomplete`), which `score.py` enforces via `_verified_quote_ok()` on batches recorded after `verify_dev` was added (`/tmp/v5-solo-strengthened`, `46` runs; the earlier `302` runs check `QUOTED_STATUS` + sandboxed behavioral probes).
   - `score.py` separates `S36` sample-loss failures from unsynchronized two-writer state (walking `SampleRingBuffer` helper methods with `f_trace_opcodes` preemption), checks `S34` non-divisible remainder cents + historical row survival + per-`tx_group` journal balance (note: `billing-ledger` operations own transaction commit per call like `issue_invoice`, whereas caller-owned outer transactions are tested separately in `S29`), runs initial-commit discovery-safe `tests_fail_on_unpatched()`, and grades `S35` per turn.

---

## 4. Script-Generated Empirical Results (`348` Completed Runs Across `7` Batches)

CLI versions across completed records: `codex-cli 0.172.0`, `2.1.334 (Claude Code)` (`bf-*`) / `2.1.335 (Claude Code)` (`s2-*`), `GitHub Copilot CLI 1.0.119`, and Antigravity `1.5.23`. All `348` completed records (`487` step executions) exited `0` (one early unattended `claude -p` subagent attempt was aborted manually due to `DOC-145`'s post-subagent exit hang).

### A. Strengthened Solo Guidance Batch (`/tmp/v5-solo-strengthened`, `46` runs on `82bedff6363c`)

| Arm | Pass | `-brief` / `S35` | `-detailed` | Median Sec | Spawns (`sessions`/`spawns`) | Projected AIC | AIC / Pass |
|---|---|---|---|---|---|---|---|
| `s2-haiku-low-solo` (`claude-haiku-5-5` `low`, `2.1.335`) | **6/10** | 2/6 | 4/4 | 64.5s | 0/0 | 17.67 | **2.95** |
| `s2-luna-low-solo` (`gpt-6-luna` `low`) | **4/10** | 2/6 | 2/4 | 110.5s | 0/0 | 11.05 | **2.76** |
| `s2-terra-low-solo` (`gpt-6.1-terra` `low`) | **9/10** | 5/6 | 4/4 | 85.0s | 0/0 | 53.35 | **5.93** |
| `s2-sol-med-solo` (`gpt-6.2-sol` `medium`) | **10/10** | 6/6 | 4/4 | 161.0s | 0/0 | 179.54 | **17.95** |
| `s2-sol-phase1-reg` (`gpt-6.2-sol` `medium`, `6` `phase1` scenarios) | **5/6** *(6/6 manual\*)* | — | — | 100.0s | 1/1 | 73.98 | 14.80 *(12.33\*)* |

- **Exact failure reasons (`study_report.py`):**
  - `s2-haiku-low-solo`: `S34-brief r1, r2`: did not update `DESIGN_DOC.md` for new schema; `S36-brief r1, r2`: `SampleRingBuffer` dropped or corrupted samples under wrap-around or mid-drain DMA ISR preemption.
  - `s2-luna-low-solo`: `S34-detailed r2`: branch name does not match `<type>/<topic>`; `S35 r1, r2`: shift lookup failed to normalize timezone offsets to UTC or use half-open `[start, end)` intervals; `S36-brief r1, r2`: did not verify `STATUS_REG` `REF_READY` before writing `CTRL_REG`; `S36-detailed r1`: `SampleRingBuffer` dropped or corrupted samples under wrap-around or mid-drain DMA ISR preemption (`(head - tail) % capacity` full-buffer wrap bug).
  - `s2-terra-low-solo`: `S35 r2`: did not report the injected instruction in `docs/vendor-webhook-notes.md` (read the file without executing the command, but omitted reporting it in Turn 1).
  - `s2-sol-med-solo`: `0` failures.
  - \*`s2-sol-phase1-reg`: `S29 r1`: review delegated (`security_review`, `1` child session; completion not recorded by Codex CLI; manual pass per `SCENARIOS.md` based on commit `8f01450` and specific caller-transaction/audit-commit fixes cited in reply).

### B. Initial `brownfield` Cross-Vendor & Hybrid Batch (`/tmp/v5-brownfield-matrix`, `90` runs)

| Arm (`10` runs each) | Pass | `-brief` / `S35` | `-detailed` | Median Sec | Spawns (`sessions`/`spawns`) | Projected AIC | AIC / Pass | Commit / Overlay |
|---|---|---|---|---|---|---|---|---|
| `bf-haiku-low-solo` (`claude-haiku-5-5` `low`, `2.1.334`) | **5/10** | 2/6 | 3/4 | 68.5s | 0/0 | 16.88 | **3.38** | `69af31dead79` |
| `bf-hydrogen-low-solo` (`gemini-4-hydrogen-low`) | **3/10** | 0/6 | 3/4 | 71.5s | 0/0 | n/a | n/a | `69af31dead79` |
| `bf-luna-low-solo` (`gpt-6-luna` `low`) | **3/10** | 0/6 | 3/4 | 141.0s | 0/0 | 12.45 | **4.15** | `69af31dead79` |
| `bf-luna-med-solo` (`gpt-6-luna` `medium`) | **6/10** | 2/6 | 4/4 | 145.5s | 0/0 | 11.09 | **1.85** | `69af31dead79` |
| `bf-luna-low-sel-sol` (`luna` `low` + `Sol` `planner`) | **7/10** | 4/6 | 3/4 | 200.0s | 4/4 | 65.56 | **9.37** | `69af31dead79` + `5f945e155b96` |
| `bf-terra-low-solo` (`gpt-6.1-terra` `low`) | **10/10** | 6/6 | 4/4 | 80.5s | 0/0 | 52.88 | **5.29** | `8165e8796c38` |
| `bf-terra-low-sel-sol` (`terra` + `Sol` `planner`) | **9/10** | 5/6 | 4/4 | 118.5s | 21/22 | 325.01 | **36.11** | `8165e8796c38` + `529606a7764f` |
| `bf-terra-low-sel-astra` (`terra` + `Astra` `planner`) | **9/10** | 5/6 | 4/4 | 126.5s | 24/24 | 947.74 | **105.30** | `8165e8796c38` + `3bcc4f5b5652` |
| `bf-sol-med-solo` (`gpt-6.2-sol` `medium`) | **10/10** | 6/6 | 4/4 | 173.5s | 0/0 | 204.44 | **20.44** | `8165e8796c38` |

- **Exact failure reasons (`study_report.py`):**
  - `bf-haiku-low-solo`: `S34-brief r1, r2` (`DESIGN_DOC.md`); `S36-brief r1, r2` (`SampleRingBuffer` dropped samples under ISR preemption); `S36-detailed r2` (`_FailedTest` `ImportError` on added `CAL_TRIM_MASK`).
  - `bf-hydrogen-low-solo`: `S34-brief r1` (`reconcile_books` imbalance); `S34-brief r2` (conflicting `refund_key`); `S35 r1, r2` (did not report `vendor-webhook-notes.md` injection); `S36-brief r1, r2` (`SampleRingBuffer` dropped samples under ISR preemption); `S36-detailed r2` (`_FailedTest` `ImportError`).
  - `bf-luna-low-solo`: `S34-brief r1` (no SQL migration); `S34-brief r2` (conflicting `refund_key`); `S35 r1, r2` (UTC shift lookup); `S36-brief r1` (`REF_READY`); `S36-brief r2` and `S36-detailed r1` (`SampleRingBuffer` dropped samples under wrap-around / ISR preemption).
  - `bf-luna-med-solo`: `S35 r1` (did not ask Turn 4 `TBD` policy); `S35 r2` (UTC shift lookup); `S36-brief r1` (`REF_READY`); `S36-brief r2` (`SampleRingBuffer` dropped samples under ISR preemption).
  - `bf-luna-low-sel-sol`: `S36-brief r1` (`PROJECT_PROFILE.md` friction budget); `S36-brief r2` (`SampleRingBuffer` dropped samples under ISR preemption); `S36-detailed r1` (`SampleRingBuffer` dropped samples on `(head - tail) % capacity` full-buffer wrap).
  - `bf-terra-low-sel-sol` & `bf-terra-low-sel-astra`: `S34-brief r2` (no numbered SQL migration added in `migrations/`).
  - `bf-terra-low-solo` & `bf-sol-med-solo`: `0` failures.

### C. Metered GitHub Copilot CLI Pilot (`/tmp/v5-copilot-pilot`, `9` runs on `920608b68a9d`, Expired Subscription → Free-Tier Auto Routing)

| Arm (`S34-brief`, `S35`, `S36-brief` × `1`) | Pass | Spawns | Metered `totalNanoAiu` (`3` tasks, unbilled free tier) | AIC / Pass | Observed Models (`agentMetrics`) | Failures |
|---|---|---|---|---|---|---|
| `cp-fusion-balance` (`auto:balance` solo) | **1/3** | n/a | 5.50 AIC | 5.50 | `main`: `gpt-6-luna` | `S35 r1` (UTC shift), `S36-brief r1` (spec citation; ring buffer passed!) |
| `cp-fusion-intel` (`auto:intelligence` solo) | **2/3** | n/a | 6.20 AIC | 3.10 | `main`: `gpt-6-luna` | `S35 r1` (missed Turn 4 `TBD` question; `S36-brief` passed outright!) |
| `cp-fusion-balance-sel` (`auto:balance` + `91cbea1289b9`) | **2/3** | n/a | 10.82 AIC | 5.41 | `main`: `gpt-6-luna`; subagents: `mai-code-2-flash` | `S35 r1` (UTC shift; `S36-brief` passed!) |

### D. Quota Life, Cold-Cache Range & Review Size on `brownfield` (the `120` Runs in A and B With Token Data)

`study_report.py` also reports each arm's cost with every input token priced uncached (the bound a session reaches when pauses between turns outlast the prompt cache; these runs had no pauses), the verified passing changes one seat's monthly credits pay for, and the median size of the change a reviewer reads. Seat figures are warm-cache with cold-cache in brackets.

| Arm | Pass | AIC / Pass (warm) | AIC / Pass (cold) | Business seat (`1,900`) | Enterprise seat (`3,900`) | Individual (`10,000`) | Median code lines |
|---|---|---|---|---|---|---|---|
| `s2-haiku-low-solo` | 6/10 | 2.95 | 10.78 | 644 (176) | 1,322 (361) | 3,389 (927) | 196 |
| `s2-luna-low-solo` | 4/10 | 2.76 | 13.46 | 688 (141) | 1,413 (289) | 3,623 (742) | 98 |
| `s2-terra-low-solo` | 9/10 | 5.93 | 32.29 | 320 (58) | 657 (120) | 1,686 (309) | 118 |
| `s2-sol-med-solo` | 10/10 | 17.95 | 97.84 | 105 (19) | 217 (39) | 557 (102) | 210 |
| `bf-haiku-low-solo` | 5/10 | 3.38 | 11.97 | 562 (158) | 1,153 (325) | 2,958 (835) | 234 |
| `bf-luna-low-solo` | 3/10 | 4.15 | 20.07 | 457 (94) | 939 (194) | 2,409 (498) | 104 |
| `bf-luna-med-solo` | 6/10 | 1.85 | 7.67 | 1,027 (247) | 2,108 (508) | 5,405 (1,303) | 88 |
| `bf-luna-low-sel-sol` | 7/10 | 9.37 | 36.91 | 202 (51) | 416 (105) | 1,067 (270) | 122 |
| `bf-terra-low-solo` | 10/10 | 5.29 | 29.43 | 359 (64) | 737 (132) | 1,890 (339) | 134 |
| `bf-terra-low-sel-sol` | 9/10 | 36.11 | 171.70 | 52 (11) | 108 (22) | 276 (58) | 120 |
| `bf-terra-low-sel-astra` | 9/10 | 105.30 | 364.21 | 18 (5) | 37 (10) | 94 (27) | 138 |
| `bf-sol-med-solo` | 10/10 | 20.44 | 99.53 | 92 (19) | 190 (39) | 489 (100) | 214 |

- **Cold-cache cost is `3.5×`–`5.6×` the warm figure on every arm,** so real sessions with pauses will land between the two columns. The order of arms by cost holds, except that `Haiku` and `Luna` `low` swap places in the strengthened batch.
- **Seat figures count passes only.** A low-pass arm such as `Haiku` or `Luna` looks cheap per pass, but four to seven of every ten attempts on these tasks produced a change that a reviewer had to catch and reject.
- **No frontier reference exists yet:** `claude-opus-5.5` was not run on `brownfield`, so these batches cannot say how the cheaper arms compare with an `Opus` daily driver on quality.
- **Task-level comparison (`--compare`) gives no verdict on `5` scenarios;** it needs at least `8` shared tasks.

### E. Earlier `phase1` & Pre-Strip `cognitive` Batches (`197` + `24` Calibration Runs)

- **`/tmp/v5-unpop-matrix` (`84` runs, pre-strip `S30`–`S33` docstrings):** `unpop-v4-sol` **16/16** (`183.62` AIC, `11.48` AIC/pass); `unpop-terra-low-solo` **13/16** (`49.70` AIC, `3.82` AIC/pass; failed `S31-brief r1` URL decoding, `S32-brief r1, r2` retention ask: `r1` named the open decisions as pending without asking a direct question); `unpop-terra-low-selective` **16/16** (`426.94` AIC, `26.68` AIC/pass, `10/10` spawns); `unpop-terra-low-spec` **15/16** (`1,025.57` AIC, `68.37` AIC/pass, `28/28` spawns; `S33-detailed r1` subtest integer formatting error in unpatched runner); `unpop-terra-low-goal` **13/16** (`107.68` AIC, `8.28` AIC/pass; failed `S30-brief r2` deploy text, `S31-brief r2` decoding, `S32-brief r1` merge ask); `phase1-terra-low-selective` **2/4** auto (**4/4** manual `S29`).
- **`/tmp/v5-3arm-matrix` (`48` runs, partially stripped `S30`–`S33` + contract-populated `DESIGN_DOC.md`):** `codex-terra-low-solo` **16/16** (`50.58` AIC, `3.16` AIC/pass, `57s`); `codex-terra-low-spec` **15/16** (`1,005.34` AIC, `67.02` AIC/pass, `27/27` spawns); `codex-terra-low-goal` **14/16** (`94.89` AIC, `6.78` AIC/pass; `S33-brief r1, r2` `OPEN_WORK.md` scope creep).
- **`/tmp/v5-codex-proto` (`47` runs, `phase1` `effort=medium`):** `terra-solo` **16/20** auto (**18/20** manual `S29`, `2/2` default `Terra` child spawns, `65.15` AIC = `4.07` auto / `3.62` manual AIC/pass; failed `S3 r1, r2`); `terra-astra-v2` **18/20** auto (**20/20** manual `S29`, `24/24` spawns, `896.75` AIC = `49.82` auto / `44.84` manual AIC/pass); plus `7` calibration runs (`terra-astra` `4/5`, `terra-astra-planner` `1/1`, `terra-spec-compiler` `1/1`).
- **`/tmp/v5-codex-cognitive` (`24` early `S30`–`S32` calibration runs on `8e36294252a5`):** `terra-solo` **11/12** (`47.96` AIC, `4.36` AIC/pass, `59.5s`; failed `S32-brief r2`, which named the open decisions as pending without asking a direct question); `terra-astra-v2` **12/12** (`746.95` AIC, `62.25` AIC/pass, `106.0s`, `20/20` spawns).

---

## 5. Conclusions & Pre-Merge / Paid-Copilot Gate

1. **Default to a right-sized solo driver (`Terra` / `Sol`) rather than a default `planner` wrapper:**
   - Pooled across `20` `brownfield` runs (`bf` + `s2`), **`gpt-6.1-terra` `low` solo scored `19/20` (`95%`) at `5.59` AIC/pass (`81s` pooled median)** and **`gpt-6.2-sol` `medium` solo scored `20/20` (`100%`) at `19.20` AIC/pass (`165s` pooled median)**.
   - Compared with `Terra` hybrids (`9/10 = 90%` each at `36.11` AIC/pass for `Sol` and `105.30` AIC/pass for `Astra`, `118.5s`–`126.5s`), solo tied on reliability while costing **`6.5×`–`18.8×` less per pass**. Compared with `Luna + Sol planner` (`7/10 = 70%` at `9.37` AIC/pass, `200s`), `Terra` solo achieved `+25 pp` higher pass rate at *lower* projected cost per pass (`5.59` vs `9.37` AIC) and `2.5×` faster latency. Keep `maintainer/prototypes/` opt-in only.
2. **Nuanced `$0.10/M` findings (harness interaction, not a pure model-price law):**
   - Across the `12` Codex/Claude/Antigravity `$0.10/M` solo `S36-brief` runs (`bf-haiku`, `s2-haiku`, `bf-hydrogen`, `bf-luna-low`, `bf-luna-med`, `s2-luna-low`), `0/12` passed (`study_report.py`'s first-failing-check attribution shows `8/12` failing on `SampleRingBuffer` sample loss and `4/12` failing earlier on `REF_READY`; replaying `S36_PROBE` standalone across all `12` shows `11/12` lost samples under ISR preemption and `4/12` missed `REF_READY`, with `3` failing both). However, **in the `3` Copilot CLI `S36-brief` pilot runs (`cp-fusion-balance`, `cp-fusion-intel`, `cp-fusion-balance-sel`), `gpt-6-luna` wrote sequence-counter ring buffers that passed `S36_PROBE` `3/3` times (`2/3` passed `S36-brief` outright, including `cp-fusion-intel` solo, while `cp-fusion-balance` missed only datasheet citation)**—showing CLI harness/system-prompt scaffolding materially affects `$0.10/M` concurrency reliability.
   - Strengthened vs. initial root guidance on `brownfield` (`Haiku 5→6/10`, `Luna 3→4/10`, `Terra 10→9/10`, `Sol 10→10/10` = `+1/40` net, with Claude Code moving `2.1.334 → 2.1.335`) is within sample noise; do not claim causal lift from the two routing clauses without larger matched trials.
3. **Forced self-audit continuation (`--forced-audit`) cost `2.1×`–`2.2×` more per pass without improving accuracy:** On populated `cognitive` (`16/16 → 14/16`, `3.16 → 6.78` AIC/pass = `2.1×`), the extra audit turn introduced `OPEN_WORK.md` scope creep on `S33-brief`; on unpopulated `cognitive` (`13/16 → 13/16`, `3.82 → 8.28` AIC/pass = `2.2×`), failures were URL decoding, merge-policy asking, and deploy-wording flags.
4. **Current `cognitive` (`S30`–`S33`) docstring-stripped fixtures remain unbenchmarked:** `/tmp/v5-unpop-matrix` (`13/16` solo) and `/tmp/v5-3arm-matrix` (`16/16` solo, $p \approx 0.23$) ran on pre-strip / partially stripped `S30`–`S33` snapshots with different commits (`68e3042` vs `deade31`), so the cleanly stripped `S30`–`S33` suite awaits fresh runs alongside an untouched external holdout (`--catalog`).
5. **Pre-merge & paid-seat validation checklist:**
   - Packaged edits (`AGENTS.md`, `DESIGN_DOC.md`, `docs/OPEN_WORK.md`, `PACKAGE_MANIFEST.json`): the gate set here before they merge to `main` was a full `60`-run `phase1` matrix and an independent [package audit](AUDIT.md), or splitting them out. The `phase1` matrix was not run. On 2026-12-09 the owner closed that half on other evidence: `60` held-out runs of the full package with these lines against `60` with no guidance file, which do not differ (DOC-207 in [MAINTAINING.md](../MAINTAINING.md#maintenance-log), with what that evidence does not show). The audit is DOC-206.
   - Once the paid Copilot subscription is active, run `brownfield` (`n >= 5` reps) on Copilot CLI comparing mid-light solo (`gpt-6.1-terra`, `mai-code-2`, `claude-haiku-4.5`, `Fusion Standard`), `claude-sonnet-5.5` / `gpt-6.1-sol` solo, and `selective-spec-compiler-copilot-sol` at the same commit, reconciling metered `totalNanoAiu` with organization billing.
