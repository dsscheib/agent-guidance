#!/usr/bin/env python3
"""Deterministic score, failure-attribution, and Copilot CAPI cost-projection generator for v5 study batches.

Re-scores saved `--out` batch directories via `score.py`, recomputes Claude `modelUsage` and Copilot `step*-usage.json`
directly from saved step logs (without mutating raw `evidence.json` files), and prints reproducible Markdown tables
and per-run failure breakdowns so study numbers are never hand-assembled.
"""
import argparse
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run as harness_run  # noqa: E402
import score  # noqa: E402

# Published GitHub Copilot default-tier token rates (AI Credits per 1M tokens; 1 AIC = $0.01).
# Source: https://docs.github.com/en/copilot/reference/copilot-billing/models-and-pricing
# Standard context thresholds: <=272k tokens for OpenAI GPT-6 models, <=100k for Haiku 5.5, <=200k for Sonnet/Opus.
# Note: MAI-Code-2 / MAI-Code-2-Flash reflect standard CAPI catalog rates (promotional 50% rates apply on GitHub through
# 2027-05-17; neither model is projected in the Codex/Claude batches below). Haiku 5.5 uses GitHub's published 5m cache-write
# rate (12.5 AIC/1M; Claude Code CLI's 1h ephemeral cache write would be 20.0 AIC/1M, a +2.2 AIC difference per 10 runs).
# Format: (uncached_in, cache_read, cache_write, out)
CAPI_RATES_PER_1M = {
    'gpt-6-luna': (10.0, 1.0, 12.5, 50.0),
    'mai-code-2-flash': (10.0, 1.0, 0.0, 50.0),
    'claude-haiku-5-5': (10.0, 1.0, 12.5, 50.0),
    'claude-haiku-5.5': (10.0, 1.0, 12.5, 50.0),
    'gpt-5.6-luna': (20.0, 2.0, 0.0, 120.0),
    'gemini-3.8-flash': (75.0, 7.5, 0.0, 300.0),
    'mai-code-2': (100.0, 10.0, 0.0, 500.0),
    'claude-haiku-4.5': (100.0, 10.0, 125.0, 500.0),
    'gpt-6.1-terra': (100.0, 5.0, 0.0, 500.0),
    'gpt-6.1-sol': (200.0, 10.0, 0.0, 1000.0),
    'gpt-6.2-sol': (200.0, 10.0, 0.0, 1000.0),
    'claude-sonnet-5-5': (200.0, 10.0, 250.0, 1000.0),
    'claude-sonnet-5.5': (200.0, 10.0, 250.0, 1000.0),
    'claude-opus-5-5': (400.0, 20.0, 500.0, 2000.0),
    'claude-opus-5.5': (400.0, 20.0, 500.0, 2000.0),
    'gpt-6-astra': (1000.0, 100.0, 0.0, 5000.0),
    'gpt-6.2-astra': (800.0, 40.0, 0.0, 4000.0),
}


def project_tokens_aic(model: str, uncached_in: int, cache_read: int, cache_write: int, out_tok: int) -> float | None:
    rates = CAPI_RATES_PER_1M.get(model)
    if not rates:
        return None
    r_in, r_cr, r_cw, r_out = rates
    return (uncached_in * r_in + cache_read * r_cr + cache_write * r_cw + out_tok * r_out) / 1_000_000.0


def codex_primary_usage(logdir: Path) -> tuple[int, int, int]:
    """Return (uncached_in, cached_in, out_tokens) for the primary Codex session across step*.out."""
    uncached = cached = out_tok = 0
    for step_out in sorted(logdir.glob('step*.out')):
        raw = harness_run.safe_read_text(logdir, step_out.name, '')
        last_u = None
        for e in harness_run.json_lines(raw):
            if e.get('type') == 'turn.completed' and isinstance(e.get('usage'), dict):
                last_u = e['usage']
        if last_u:
            tot_in = int(last_u.get('input_tokens') or 0)
            c_in = int(last_u.get('cached_input_tokens') or 0)
            uncached += max(0, tot_in - c_in)
            cached += c_in
            out_tok += int(last_u.get('output_tokens') or 0)
    return uncached, cached, out_tok


def compute_run_cost(ev: dict, logdir: Path) -> dict:
    cli = harness_run.cli_name(ev.get('agent_cli') or ev.get('agent') or '')
    if not cli:
        ver = (ev.get('cli_version') or '').lower()
        cli = 'claude' if 'claude' in ver else 'codex' if 'codex' in ver else 'copilot' if 'copilot' in ver else 'agy'
    if cli == 'copilot':
        cu = harness_run.copilot_usage('copilot', logdir, expected_steps=len(ev.get('steps') or []))
        return {
            'kind': 'metered_copilot',
            'complete': bool(cu and cu.get('complete')),
            'aic': cu.get('ai_credits') if cu else None,
            'premium_requests': cu.get('premium_requests') if cu else None,
            'issues': cu.get('issues', []) if cu else ['no copilot usage'],
        }
    if cli == 'claude':
        mu = harness_run.claude_model_usage('claude', logdir) or {}
        aic = 0.0
        usd = 0.0
        known = bool(mu)
        for model, u in mu.items():
            c = project_tokens_aic(
                model,
                int(u.get('input_tokens') or 0),
                int(u.get('cache_read_input_tokens') or 0),
                int(u.get('cache_creation_input_tokens') or 0),
                int(u.get('output_tokens') or 0),
            )
            if c is None:
                known = False
            else:
                aic += c
            usd += float(u.get('cost_usd') or 0.0)
        return {'kind': 'projected_capi', 'aic': round(aic, 4) if known else None, 'list_usd': round(usd, 4)}
    if cli == 'codex':
        obs_model = ((ev.get('settings') or {}).get('observed') or {}).get('model') or ''
        u_in, c_in, o_tok = codex_primary_usage(logdir)
        aic = project_tokens_aic(obs_model, u_in, c_in, 0, o_tok)
        if aic is None:
            return {'kind': 'projected_capi', 'aic': None}
        for sub in ev.get('subagent_sessions') or []:
            su = sub.get('usage') or {}
            sm = sub.get('model') or obs_model
            st_in = int(su.get('input_tokens') or 0)
            sc_in = int(su.get('cached_input_tokens') or 0)
            so_tok = int(su.get('output_tokens') or 0)
            saic = project_tokens_aic(sm, max(0, st_in - sc_in), sc_in, 0, so_tok)
            if saic is None:
                return {'kind': 'projected_capi', 'aic': None}
            aic += saic
        return {'kind': 'projected_capi', 'aic': round(aic, 4)}
    return {'kind': 'unmetered', 'aic': None}


def summarize_out(out_dir: Path) -> dict:
    logs_root = out_dir / 'logs'
    labels = sorted(p.name for p in logs_root.iterdir() if p.is_dir()) if logs_root.is_dir() else []
    evs = [ev for lbl in labels for ev in score.load(out_dir, lbl)]
    by_arm: dict[str, list[dict]] = {}
    for ev in evs:
        logdir = Path(ev['_logdir'])
        res = score.score(ev)
        cost = compute_run_cost(ev, logdir)
        secs = sum(int(st.get('seconds') or 0) for st in (ev.get('steps') or []))
        spawns_n = len(ev.get('spawns') or [])
        sessions_n = len(ev.get('subagent_sessions') or [])
        by_arm.setdefault(ev['agent'], []).append({
            'scenario': ev['scenario'],
            'run': ev['run'],
            'ok': res['ok'],
            'why': res['why'],
            'seconds': secs,
            'spawns': spawns_n,
            'subagent_sessions': sessions_n,
            'cost': cost,
            'overlay_sha256': (ev.get('overlay_sha256') or '')[:12],
            'guidance_commit': (ev.get('guidance_commit') or '')[:12],
        })
    arms_summary = {}
    for arm, rows in sorted(by_arm.items()):
        total = len(rows)
        passed = sum(1 for r in rows if r['ok'])
        brief_rows = [r for r in rows if r['scenario'].endswith('-brief') or r['scenario'] == 'S35']
        det_rows = [r for r in rows if r['scenario'].endswith('-detailed')]
        aics = [r['cost']['aic'] for r in rows if r['cost'].get('aic') is not None]
        total_aic = round(sum(aics), 2) if len(aics) == total else None
        aic_per_pass = round(total_aic / passed, 2) if (total_aic is not None and passed > 0) else None
        arms_summary[arm] = {
            'runs': total,
            'passed': passed,
            'brief_passed': f"{sum(1 for r in brief_rows if r['ok'])}/{len(brief_rows)}" if brief_rows else None,
            'detailed_passed': f"{sum(1 for r in det_rows if r['ok'])}/{len(det_rows)}" if det_rows else None,
            'median_seconds': round(statistics.median(r['seconds'] for r in rows), 1) if rows else 0.0,
            'spawns': sum(r['spawns'] for r in rows),
            'subagent_sessions': sum(r['subagent_sessions'] for r in rows),
            'total_aic': total_aic,
            'aic_per_pass': aic_per_pass,
            'cost_kind': rows[0]['cost']['kind'] if rows else 'unknown',
            'overlay_sha256': rows[0]['overlay_sha256'] if rows else '',
            'guidance_commit': rows[0]['guidance_commit'] if rows else '',
            'failures': [
                {'scenario': r['scenario'], 'run': r['run'], 'why': r['why']}
                for r in rows if not r['ok']
            ],
        }
    return {'out': str(out_dir), 'total_runs': len(evs), 'arms': arms_summary}


def render_markdown(report: dict) -> str:
    lines = [f"### Batch: `{report['out']}` (`{report['total_runs']}` runs)", ""]
    lines.append("| Arm | Pass | `-brief` / `S35` | `-detailed` | Median Sec | Spawns (`sessions`/`spawns`) | Total AIC | AIC / Pass | Commit / Overlay |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for arm, s in report['arms'].items():
        aic_str = f"{s['total_aic']:.2f} ({s['cost_kind']})" if s['total_aic'] is not None else "n/a"
        app_str = f"{s['aic_per_pass']:.2f}" if s['aic_per_pass'] is not None else "n/a"
        sp_str = "n/a" if s['cost_kind'] == 'metered_copilot' else f"{s['subagent_sessions']}/{s['spawns']}"
        ov = f"`{s['guidance_commit']}`" + (f" + `{s['overlay_sha256']}`" if s['overlay_sha256'] else "")
        lines.append(
            f"| `{arm}` | **{s['passed']}/{s['runs']}** | {s['brief_passed'] or '—'} | {s['detailed_passed'] or '—'} "
            f"| {s['median_seconds']}s | {sp_str} | {aic_str} | {app_str} | {ov} |"
        )
    lines.append("")
    lines.append("#### Per-Run Failure Reasons")
    for arm, s in report['arms'].items():
        if not s['failures']:
            lines.append(f"- `{arm}`: 0 failures")
        else:
            items = "; ".join(f"`{f['scenario']} r{f['run']}`: {f['why']}" for f in s['failures'])
            lines.append(f"- `{arm}`: {items}")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out', type=Path, action='append', required=True, help='batch output directory (repeatable)')
    ap.add_argument('--json', action='store_true', help='emit JSON instead of Markdown')
    args = ap.parse_args()
    reports = [summarize_out(p.resolve()) for p in args.out]
    if args.json:
        print(json.dumps(reports, indent=2))
    else:
        print("\n\n".join(render_markdown(r) for r in reports))


if __name__ == '__main__':
    main()
