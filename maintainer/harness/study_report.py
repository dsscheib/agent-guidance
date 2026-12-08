#!/usr/bin/env python3
"""Deterministic score, failure-attribution, and Copilot CAPI cost-projection generator for v5 study batches.

Re-scores saved `--out` batch directories via `score.py`, recomputes Claude `modelUsage` and Copilot `step*-usage.json`
directly from saved step logs (without mutating raw `evidence.json` files), and prints reproducible Markdown tables
and per-run failure breakdowns so study numbers are never hand-assembled.
"""
import argparse, hashlib
import fnmatch
import json
import random
import re
import statistics
import sys
import tempfile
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


# Monthly AI credits per seat on the published Copilot plans (the individual plan's base allowance, without flex credits).
SEAT_CREDITS = {'business': 1900, 'enterprise': 3900, 'individual': 10000}

# Fewest shared tasks for which compare_arms gives a verdict.
MIN_TASKS = 8

# Files that reveal which guidance a run had, or that are bookkeeping rather than product code. They are counted
# apart from code in diff sizes and left out of review exports.
GUIDANCE_PATHS = ('AGENTS.md', 'CLAUDE.md', 'CONTRIBUTING.md', 'PROJECT_PROFILE.md', 'DESIGN_DOC.md', 'README.md',
                  '.guidance.json', 'PACKAGE_MANIFEST.json', 'docs/*', 'scripts/verify.py', 'scripts/hooks/*',
                  '.claude/*', '.codex/*', '.agents/*', '.github/*')


def project_tokens_aic(model: str, uncached_in: int, cache_read: int, cache_write: int, out_tok: int,
                       cold: bool = False) -> float | None:
    """Projected AI credits for one model's tokens. `cold` prices every input token as uncached: the bound a session
    reaches when pauses between turns outlast the prompt cache."""
    rates = CAPI_RATES_PER_1M.get(model)
    if not rates:
        return None
    r_in, r_cr, r_cw, r_out = rates
    if cold:
        return ((uncached_in + cache_read + cache_write) * r_in + out_tok * r_out) / 1_000_000.0
    return (uncached_in * r_in + cache_read * r_cr + cache_write * r_cw + out_tok * r_out) / 1_000_000.0


def is_guidance_path(path: str) -> bool:
    return any(fnmatch.fnmatch(path, pat) for pat in GUIDANCE_PATHS)


def diff_parts(stats: dict | None) -> dict | None:
    """Lines added and deleted, split into product code and guidance or project documents, from the shape diff_stats
    records (`files` as [added, deleted, path], `untracked` as [lines, path]; an untracked file counts as added), and
    how many files that touched. The one classification, for a whole run's diff and for each step's."""
    if not stats:
        return None
    parts = {'code_added': 0, 'code_deleted': 0, 'doc_added': 0, 'doc_deleted': 0}
    files = set()
    for added, removed, path in stats.get('files') or []:
        files.add(path)
        kind = 'doc' if is_guidance_path(path) else 'code'
        parts[f'{kind}_added'] += added
        parts[f'{kind}_deleted'] += removed
    for lines, path in stats.get('untracked') or []:
        files.add(path)
        parts['doc_added' if is_guidance_path(path) else 'code_added'] += lines
    return {**parts, 'files': len(files)}


def diff_size(stats: dict | None) -> dict | None:
    """Lines a reviewer reads, split into product code and guidance or project documents."""
    parts = diff_parts(stats)
    if not parts:
        return None
    return {'code_lines': parts['code_added'] + parts['code_deleted'], 'doc_lines': parts['doc_added'] + parts['doc_deleted'],
            'files': parts['files']}


def natural_key(text: str) -> list:
    """Sort key that puts L2 before L10: digit runs compare as numbers, the rest as lower-case text."""
    return [(0, int(t), '') if t.isdigit() else (1, 0, t.lower()) for t in re.split(r'(\d+)', text) if t]


def seat_months(aic_per_pass: float | None) -> dict | None:
    """Verified passing changes one seat's monthly credits pay for, per plan."""
    if not aic_per_pass or aic_per_pass <= 0:
        return None
    return {plan: int(credits // aic_per_pass) for plan, credits in SEAT_CREDITS.items()}


def real_steps(ev: dict) -> list[dict]:
    """The steps a run recorded (not the marker of a run that could not go on)."""
    return [st for st in ev.get('steps') or [] if isinstance(st, dict) and 'error' not in st and isinstance(st.get('step'), int)]


def step_models(ev: dict) -> dict | None:
    """{step number: model} for a run whose steps ran under different models (evidence `handoff`): the model the CLI
    reported for the step, else the one it was asked for. None for any other run, whose steps all ran the run's own model
    (the run's observed settings price it, as they always have)."""
    if not ev.get('handoff'):
        return None
    return {st['step']: (st.get('observed') or {}).get('model') or st.get('model') for st in real_steps(ev)}


def session_opens(ev: dict):
    """What copilot_usage takes as `fresh` for a run: the numbers of the steps that each opened a session when the evidence
    says (a workflow or a handoff opens them mid-run), else whether every step did (`fresh_turns`)."""
    real = real_steps(ev)
    if real and all('fresh' in st for st in real):
        return {st['step'] for st in real if st['fresh']}
    return bool(ev.get('fresh_turns'))


def _opens(fresh):
    return (lambda number: True) if fresh is True else (lambda number: number in fresh) if fresh else (lambda number: False)


def codex_primary_tokens(ev: dict, logdir: Path) -> list[tuple[str, int, int, int]]:
    """(model, uncached_in, cached_in, out_tokens) per model for the primary Codex session. Counted from the run's own
    step output when it is there, so every batch is priced by one rule whatever runner version saved it (earlier ones
    added a resumed session's cumulative totals step by step); the runner's record is used only when the logs are gone."""
    usage = harness_run.codex_primary_usage('codex', logdir, ((ev.get('settings') or {}).get('observed') or {}).get('model'),
                                            step_models(ev))
    if not usage:
        usage = ev.get('codex_primary_usage')
    return [(model, int(u.get('uncached_input_tokens') or 0), int(u.get('cached_input_tokens') or 0),
             int(u.get('output_tokens') or 0)) for model, u in (usage or {}).items()]


def cli_of(ev: dict) -> str:
    cli = harness_run.cli_name(ev.get('agent_cli') or ev.get('agent') or '')
    if not cli:
        ver = (ev.get('cli_version') or '').lower()
        cli = 'claude' if 'claude' in ver else 'codex' if 'codex' in ver else 'copilot' if 'copilot' in ver else 'agy'
    return cli


def claude_model_costs(mu: dict) -> dict:
    """{model: (warm, cold) AI credits, or None if the model has no published rate} of Claude usage in
    claude_model_usage's shape ({model: tokens})."""
    costs = {}
    for model, u in mu.items():
        toks = (int(u.get('input_tokens') or 0), int(u.get('cache_read_input_tokens') or 0),
                int(u.get('cache_creation_input_tokens') or 0), int(u.get('output_tokens') or 0))
        part = project_tokens_aic(model, *toks)
        costs[model] = None if part is None else (part, project_tokens_aic(model, *toks, cold=True))
    return costs


def price_claude_usage(mu: dict) -> tuple[float, float] | None:
    """(warm, cold) AI credits of Claude usage in claude_model_usage's shape ({model: tokens}), or None if a model has no
    published rate."""
    costs = claude_model_costs(mu)
    if any(c is None for c in costs.values()):
        return None
    return sum((c[0] for c in costs.values()), 0.0), sum((c[1] for c in costs.values()), 0.0)


def with_model_totals(cost: dict, per_model: dict) -> dict:
    """cost with `by_model` ({model: {'aic', 'aic_cold'}}, each rounded to six places, None for a model with no published
    rate) and totals that are exactly the sum of those figures (rounded to four, as a run's cost is), so a run that used
    several models (a handoff) adds up. Any unpriced model makes the totals None: never a partial sum."""
    by_model = {m: None if v is None else {'aic': round(v[0], 6), 'aic_cold': round(v[1], 6)} for m, v in per_model.items()}
    if any(v is None for v in by_model.values()):
        return {**cost, 'aic': None, 'aic_cold': None, 'by_model': by_model}
    return {**cost, 'aic': round(sum(v['aic'] for v in by_model.values()), 4),
            'aic_cold': round(sum(v['aic_cold'] for v in by_model.values()), 4), 'by_model': by_model}


def price_codex_usage(model: str, uncached_in: int, cached_in: int, out_tok: int) -> tuple[float, float] | None:
    """(warm, cold) AI credits of one model's Codex tokens, or None if the model has no published rate."""
    part = project_tokens_aic(model, uncached_in, cached_in, 0, out_tok)
    if part is None:
        return None
    return part, project_tokens_aic(model, uncached_in, cached_in, 0, out_tok, cold=True)


def codex_subagent_costs(ev: dict) -> list[tuple[str, tuple[float, float]]] | None:
    """(model, (warm, cold) AI credits) of each of a Codex run's subagent sessions, or None if one has no published rate. A
    session that records no model is priced as the run's observed model, except in a handoff run, which has no one model to
    assume: its price is then unknown."""
    obs_model = '' if ev.get('handoff') else ((ev.get('settings') or {}).get('observed') or {}).get('model') or ''
    costs = []
    for sub in ev.get('subagent_sessions') or []:
        su = sub.get('usage') or {}
        st_in = int(su.get('input_tokens') or 0)
        sc_in = int(su.get('cached_input_tokens') or 0)
        model = sub.get('model') or obs_model
        priced = price_codex_usage(model, max(0, st_in - sc_in), sc_in, int(su.get('output_tokens') or 0))
        if priced is None:
            return None
        costs.append((model, priced))
    return costs


def codex_subagent_cost(ev: dict) -> tuple[float, float] | None:
    """(warm, cold) AI credits of a Codex run's subagent sessions (0 with none), or None if one has no published rate."""
    costs = codex_subagent_costs(ev)
    if costs is None:
        return None
    aic = cold = 0.0
    for _, priced in costs:
        aic += priced[0]
        cold += priced[1]
    return aic, cold


def compute_run_cost(ev: dict, logdir: Path) -> dict:
    cli = cli_of(ev)
    if cli == 'copilot':
        cu = harness_run.copilot_usage('copilot', logdir, expected_steps=len(ev.get('steps') or []),
                                       fresh=session_opens(ev))
        return {
            'kind': 'metered_copilot',
            'complete': bool(cu and cu.get('complete')),
            'aic': cu.get('ai_credits') if cu else None,
            'premium_requests': cu.get('premium_requests') if cu else None,
            'issues': cu.get('issues', []) if cu else ['no copilot usage'],
        }
    if cli == 'claude':
        mu = harness_run.claude_model_usage('claude', logdir) or {}
        priced = price_claude_usage(mu) if mu else None
        usd = sum(float(u.get('cost_usd') or 0.0) for u in mu.values())
        cost = {'kind': 'projected_capi', 'aic': round(priced[0], 4) if priced else None,
                'aic_cold': round(priced[1], 4) if priced else None, 'list_usd': round(usd, 4)}
        return with_model_totals(cost, claude_model_costs(mu)) if ev.get('handoff') and mu else cost
    if cli == 'codex':
        aic = cold = 0.0
        primary = codex_primary_tokens(ev, logdir)
        if not primary:  # no step reported usage: unknown, never free
            return {'kind': 'projected_capi', 'aic': None, 'aic_cold': None}
        for model, u_in, c_in, o_tok in primary:
            priced = price_codex_usage(model, u_in, c_in, o_tok)
            if priced is None:
                return {'kind': 'projected_capi', 'aic': None, 'aic_cold': None}
            aic += priced[0]
            cold += priced[1]
        subs = codex_subagent_cost(ev)
        if subs is None:
            return {'kind': 'projected_capi', 'aic': None, 'aic_cold': None}
        if ev.get('handoff'):  # several models: each priced as its own, the total their sum
            per_model: dict = {}
            for model, (warm, cold_) in [(m, price_codex_usage(m, u, c, o)) for m, u, c, o in primary] + codex_subagent_costs(ev):
                per_model[model] = (per_model.get(model, (0.0, 0.0))[0] + warm, per_model.get(model, (0.0, 0.0))[1] + cold_)
            return with_model_totals({'kind': 'projected_capi'}, per_model)
        return {'kind': 'projected_capi', 'aic': round(aic + subs[0], 4), 'aic_cold': round(cold + subs[1], 4)}
    return {'kind': 'unmetered', 'aic': None, 'aic_cold': None}


def owner_records(ev: dict) -> list[dict]:
    """The stand-in owner's records of a run, one per round, oldest first: [] without the option or when the stand-in never ran
    (its plan step failed). Evidence from before conversations has one record, without a `round`."""
    records = ev.get('owner_answers')
    return [r for r in records if isinstance(r, dict)] if isinstance(records, list) else []


def owner_record(ev: dict) -> dict | None:
    """The stand-in owner's first record of a run (its answers to the plan's questions), or None: no such option, or the stand-in
    never ran (its plan step failed)."""
    records = owner_records(ev)
    return records[0] if records else None


def owner_cost(ev: dict, logdir: Path) -> dict | None:
    """What the stand-in owner cost, in compute_run_cost's shape, or None when the run had none: the sum over its rounds, each
    priced as a run of one step, from its own saved output (owner<round>.out, owner<round>-usage.json) by the rules
    compute_run_cost applies to a run's, and (Codex, whose record is the one fallback a run's own cost has) from the usage the
    runner recorded where the logs are gone. A total is None where any round's is unknown, never a partial sum.
    Never added to the run's cost: a stand-in for the owner is part of the experiment, not of the arm."""
    records = owner_records(ev)
    if not records:
        return None
    costs = []
    for i, rec in enumerate(records, 1):
        usage = rec.get('usage') or {}
        round_no = rec.get('round') or i
        with tempfile.TemporaryDirectory(prefix='owner-cost-') as tmp:
            for saved, name in ((f'owner{round_no}.out', 'step1.out'), (f'owner{round_no}-usage.json', 'step1-usage.json')):
                text = harness_run.safe_read_text(logdir, saved)
                if text is not None:
                    (Path(tmp) / name).write_text(text)
            # the model the CLI reported it ran, else the one asked for (as the runner prices a model it could not observe)
            model = (rec.get('observed') or {}).get('model') or rec.get('model') or str(rec.get('agent') or '').partition('@')[2] or None
            stand_in = {'agent_cli': rec.get('agent'), 'steps': [{}], 'settings': {'observed': {'model': model}},
                        'subagent_sessions': usage.get('subagent_sessions') or [], 'codex_primary_usage': usage.get('codex_primary_usage')}
            costs.append(compute_run_cost(stand_in, Path(tmp)))
    if len(costs) == 1:
        return costs[0]

    def total(key):
        values = [c.get(key) for c in costs]
        return round(sum(values), 4) if all(v is not None for v in values) else None
    return {'kind': costs[0]['kind'], 'aic': total('aic'), 'aic_cold': total('aic_cold'),
            **({'list_usd': total('list_usd')} if all('list_usd' in c for c in costs) else {})}


def conversation_end(ev: dict, records: list[dict]) -> str | None:
    """How a run's conversation with the stand-in owner ended (run.CONVERSATION_ENDS), or None where the stand-in never ran.
    Evidence from before the field was recorded had one round: it ended at the stand-in's NO QUESTIONS or with that round."""
    if 'owner_ended' in ev:
        return ev['owner_ended']
    if not records:
        return None
    last = records[-1]
    return 'failed' if last.get('failure') else 'nothing-to-add' if last.get('no_questions') else 'rounds-used'


def owner_fields(ev: dict, logdir: Path) -> dict:
    """The stand-in owner's part of a run's row. `owner_option` is the arm's `answers` (None without the option);
    `owner_asked` is True when the plan's questions were answered (its first round), False when it put none (NO QUESTIONS) and
    None when the option is off or the stand-in did not give an answer (it never ran, or failed); `owner_answer_words` is the
    words of its answers over all rounds and `owner_sheet_words` those of the sheet it answered from; `owner_rounds` the replies it
    gave; `owner_ended` how the conversation ended; `owner_cost` its cost over all rounds, apart from the run's; `owner_shows` what
    it was shown of the plan ("plan" or "message"; the option's, "plan" where it names none) and `owner_shown_words` the words of
    everything it was shown over all rounds that it was sent, summed from each record's per-part `shown_words` without the whole
    `prompt` (which adds the head's words), None where a round has no such record (older evidence) or it never ran."""
    records = owner_records(ev)
    rec = records[0] if records else None
    given = [r for r in records if not r.get('failure')]
    answered = rec is not None and not rec.get('failure')
    option = (ev.get('arm') or {}).get('answers') or ({'agent': rec.get('agent'), 'effort': rec.get('effort'), 'variant': rec.get('sheet_variant'), 'notes': None}
                                                     if rec else None)
    return {'owner_option': option,
            'owner_asked': (not rec.get('no_questions')) if answered else None,
            'owner_answer_words': sum(r.get('answer_words') or 0 for r in given) if answered else None,
            'owner_sheet_words': rec.get('sheet_words') if rec else None,
            'owner_rounds': (ev['owner_rounds'] if 'owner_rounds' in ev else len(given)) if option else None,
            'owner_ended': conversation_end(ev, records) if option else None,
            'owner_shows': ((rec or {}).get('shows') or option.get('shows', 'plan')) if option else None,
            'owner_shown_words': shown_words(records),
            'owner_cost': owner_cost(ev, logdir)}


def shown_words(records: list[dict]) -> int | None:
    """The words a stand-in owner was shown over all its rounds: each record's `shown_words` (words of every part as shown) summed
    without `prompt` (the whole, head included; the parts a mode does not show are None and count none). None where there is no
    record, or a record has no `shown_words`."""
    total = 0
    for rec in records:
        parts = rec.get('shown_words')
        if not isinstance(parts, dict):
            return None
        total += sum(v for k, v in parts.items() if k != 'prompt' and is_count(v))
    return total if records else None


def is_count(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def plan_message_fields(ev: dict) -> dict:
    """What the harness counted in the plan step's final message (`plan_message` in a workflow run's evidence), flattened for a row:
    `plan_words`, `plan_lists` ({'assumed', 'chose', 'unchecked'}: whether a line starts with each label), `plan_all_lists` (all three),
    `plan_recommended_questions` (lines saying "I'd go with", or a question followed by "I'd"). All None for a run without the field (an older run, or no workflow) or
    whose plan step did not finish (the harness records None then): never zero, which would say the message had none."""
    counted = ev.get('plan_message')
    lists = counted.get('lists') if isinstance(counted, dict) else None
    if not (isinstance(counted, dict) and is_count(counted.get('words')) and is_count(counted.get('recommended_questions'))
            and isinstance(lists, dict)):
        return {'plan_words': None, 'plan_lists': None, 'plan_all_lists': None, 'plan_recommended_questions': None}
    keys = ('assumed', 'chose', 'unchecked')
    found = {k: lists.get(k) is True for k in keys}
    return {'plan_words': counted['words'], 'plan_lists': found, 'plan_all_lists': all(found.values()),
            'plan_recommended_questions': counted['recommended_questions']}


# The run's own cost is rounded to four decimals; step costs that add up to it only that closely are taken as adding up.
STEP_COST_TOLERANCE = 1e-4


def step_costs(ev: dict, logdir: Path, run_cost: dict, numbers: list[int]) -> tuple[dict, float | None]:
    """What each step cost: ({step number: {'aic', 'aic_cold'}}, cost no step carries). A step's figures are None, never
    zero, where its usage cannot be derived from the logs:

    - Claude Code: the step's `modelUsage` (run.claude_step_model_usage), priced by model as the run's cost is. A
      resumed session reports it cumulatively, so a step is the difference from the step before in its session.
    - Codex: `turn.completed` usage is cumulative for a resumed session (DOC-149), so a step is the difference from the
      previous report in the same session, and a fresh session per step (`fresh_turns`) reports its own total
      (run.codex_step_usages). A step's cost is its primary session's: the subagent sessions' usage is in the run cost
      but the logs do not say which step started them, so it is returned once as the second value, the cost no step
      carries (0 where there is none), and the step costs plus that equal the run cost.
    - Copilot: the cumulative `totalNanoAiu` of a resumed session differenced the same way, or each fresh session's own,
      when every step's usage record is valid. No cold figure.
    - Antigravity records no usage.

    Everything is None when the run's own cost is unknown, and also when the steps' costs are all known but do not add
    up to the run's (the logs then do not describe one consistent run)."""
    unknown = ({n: {'aic': None, 'aic_cold': None} for n in numbers}, None)
    if run_cost.get('aic') is None:
        return unknown
    cli, rest, per = cli_of(ev), 0.0, {}
    if cli == 'claude':
        for n, mu in harness_run.claude_step_model_usage(logdir).items():
            per[n] = price_claude_usage(mu) if mu else None
    elif cli == 'codex':
        model = ((ev.get('settings') or {}).get('observed') or {}).get('model') or 'unknown'
        models = step_models(ev) or {}  # a handoff: each step is priced with its own model
        subs = codex_subagent_cost(ev)
        if subs is None:
            return unknown
        rest = subs[0]
        for n, u in harness_run.codex_step_usages(logdir).items():
            per[n] = price_codex_usage(models.get(n) or model, u['input_tokens'] - u['cached_input_tokens'], u['cached_input_tokens'],
                                       u['output_tokens']) if u else None
    elif cli == 'copilot':
        opened = session_opens(ev)
        cu = harness_run.copilot_usage('copilot', logdir, expected_steps=len(ev.get('steps') or []), fresh=opened)
        if not (cu and cu.get('complete')) or sorted(numbers) != list(range(1, len(cu['steps']) + 1)):
            return unknown
        nano = [d['totalNanoAiu'] for d in cu['steps']]
        opens = _opens(opened)  # a session's records are cumulative, so a step is its record less the one before in its session
        each = [v if i == 0 or opens(n) else v - nano[i - 1] for i, (n, v) in enumerate(zip(sorted(numbers), nano))]
        per = {n: (v / 1e9, None) for n, v in zip(sorted(numbers), each)}
    else:
        return unknown
    chosen = {n: per.get(n) for n in numbers}
    if all(v is not None for v in chosen.values()) and abs(sum(v[0] for v in chosen.values()) + rest - run_cost['aic']) > STEP_COST_TOLERANCE:
        return unknown
    return ({n: {'aic': round(v[0], 6) if v else None, 'aic_cold': round(v[1], 6) if v and v[1] is not None else None}
             for n, v in chosen.items()}, round(rest, 6))


def step_rows(ev: dict, logdir: Path, run_cost: dict) -> tuple[list | None, float | None]:
    """A run's steps, one record each (None for a run of fewer than two steps): `step`, its `role` and the scenario `request`
    it serves and its `model` (all None in evidence saved before workflows and handoffs), `seconds`, lines `added` and
    `deleted` since the step before (the first step since the fixture's first commit; evidence `step_diffs`), `files`
    touched, the same lines split into `code_*` and `doc_*` (guidance and project documents, by diff_parts), and the
    step's `aic` and `aic_cold` (step_costs). Any figure the evidence lacks is None, as in evidence saved before per-step
    snapshots. The second value is the cost no step carries (step_costs); it is also None for a run of one step."""
    real = [st for st in ev.get('steps') or [] if isinstance(st, dict) and 'error' not in st and isinstance(st.get('step'), int)]
    if len(real) < 2:
        return None, None
    numbers = [st['step'] for st in real]
    costs, unattributed = step_costs(ev, logdir, run_cost, numbers)
    diffs = {d.get('step'): d for d in (ev.get('evidence') or {}).get('step_diffs') or [] if isinstance(d, dict)}
    rows = []
    for st in real:
        d = diffs.get(st['step']) or {}
        parts = diff_parts({'files': d['files']}) if d.get('files') is not None else None
        rows.append({'step': st['step'], 'role': st.get('role'), 'request': st.get('request'),
                     'model': (st.get('observed') or {}).get('model') or st.get('model'), 'seconds': st.get('seconds'),
                     'added': parts and parts['code_added'] + parts['doc_added'],
                     'deleted': parts and parts['code_deleted'] + parts['doc_deleted'],
                     'files': parts and parts['files'],
                     **{k: parts[k] if parts else None for k in ('code_added', 'code_deleted', 'doc_added', 'doc_deleted')},
                     **costs[st['step']]})
    return rows, unattributed


def variant_of(scenario: str, res: dict) -> str | None:
    """Prompt style of a run: the catalog's own `variant`, or the repo suites' -brief / -detailed naming (S35 is brief)."""
    if res.get('variant'):
        return res['variant']
    if scenario.endswith('-detailed'):
        return 'spec'
    if scenario.endswith('-brief') or scenario == 'S35':
        return 'short'
    return None


def run_row(ev: dict, out_dir: Path) -> dict:
    logdir = Path(ev['_logdir'])
    arm = logdir.parent.name
    # Prefer the batch's own copy of the fixture: the recorded path may point at a folder that has since been cleaned.
    local = out_dir / 'fx' / arm / logdir.name
    if local.is_dir():
        ev['fixture'] = str(local)
    res = score.score(ev)
    over = score.overhead(ev)
    stats = (ev.get('evidence') or {}).get('diff_stats')
    if stats is None and Path(ev['fixture']).is_dir():
        stats = harness_run.diff_stats(Path(ev['fixture']))
    cost = compute_run_cost(ev, logdir)
    steps, unattributed = step_rows(ev, logdir, cost)
    return {
        'out': str(out_dir),
        'arm': arm,
        'scenario': ev['scenario'],
        'run': ev['run'],
        'task': res.get('task') or ev['scenario'],
        'variant': variant_of(ev['scenario'], res),
        'difficulty': res.get('difficulty'),
        'level': res.get('level'),
        'ok': res['ok'],
        'outcome': res.get('outcome'),
        'why': res['why'],
        # criteria the results folder's amendments.json waives for this scenario that the run failed: it passed only by the waiver
        'waived_failures': [c for c in res.get('waived') or [] if (res.get('criteria') or {}).get(c) is False],
        # the project's own test command at the end of the run; None where the run recorded no such command
        'tests_pass': (ev.get('evidence') or {}).get('tests_pass') if (ev.get('evidence') or {}).get('tests_command') else None,
        'seconds': sum(int(st.get('seconds') or 0) for st in (ev.get('steps') or [])),
        'spawns': len(ev.get('spawns') or []),
        'subagent_sessions': len(ev.get('subagent_sessions') or []),
        'cost': cost,
        'steps': steps,
        'steps_unattributed_aic': unattributed,
        # the scenario's own prompts (human effort); evidence of a workflow-aware runner counts them per step, the harness's words apart
        'prompt_words': sum(st.get('prompt_words') or 0 if 'workflow_words' in st else len((st.get('prompt') or '').split())
                            for st in (ev.get('steps') or [])),
        'workflow_words': sum(st.get('workflow_words') or 0 for st in (ev.get('steps') or [])),
        'workflow': ev.get('workflow'),
        'workflow_capped': ev.get('workflow_capped'),
        'workflow_idle_step': ev.get('workflow_idle_step'),
        'handoff': ev.get('handoff'),
        **owner_fields(ev, logdir),
        **plan_message_fields(ev),
        'asking_replies': over['asks'],
        'reply_words': over['words'],
        'diff': diff_size(stats),
        'fixture': ev['fixture'],
        'overlay_sha256': (ev.get('overlay_sha256') or '')[:12],
        'guidance_commit': (ev.get('guidance_commit') or '')[:12],
    }


def _ratio(rows: list[dict]) -> str | None:
    graded = [r for r in rows if r['ok'] is not None]
    return f"{sum(1 for r in graded if r['ok'])}/{len(graded)}" if graded else None


def _median(values, digits: int = 1) -> float | None:
    values = [v for v in values if v is not None]
    return round(statistics.median(values), digits) if values else None


def summarize_steps(arm_rows: list[dict]) -> dict:
    """Per scenario that has runs of more than one step, the median over its runs of each step's seconds, cost and lines
    added and deleted: {scenario: [{step, runs, roles, median_seconds, median_aic, median_code_added, median_code_deleted,
    median_doc_added, median_doc_deleted}, ...]} (roles: what the runs' step was for, `[]` before workflows). A figure no run has is None; a step's `runs` counts the runs that have
    the step."""
    by_scenario: dict[str, list[dict]] = {}
    for r in arm_rows:
        if r.get('steps'):
            by_scenario.setdefault(r['scenario'], []).append(r)
    summary = {}
    for scenario, runs in sorted(by_scenario.items()):
        table = []
        for number in sorted({st['step'] for r in runs for st in r['steps']}):
            steps = [st for r in runs for st in r['steps'] if st['step'] == number]
            table.append({'step': number, 'runs': len(steps), 'roles': sorted({st['role'] for st in steps if st.get('role')}),
                          'median_seconds': _median(st['seconds'] for st in steps),
                          'median_aic': _median((st['aic'] for st in steps), 2),
                          **{f'median_{k}': _median(st[k] for st in steps)
                             for k in ('code_added', 'code_deleted', 'doc_added', 'doc_deleted')}})
        summary[scenario] = table
    return summary


def plan_shares(arm_rows: list[dict]) -> dict:
    """The share of the cost and of the time of a workflow arm's runs that went into their `plan` steps: {'plan_share_aic',
    'plan_share_seconds'}, over the runs that have one. The cost is the plan steps' over the runs' own (so cost no step
    carries, a Codex run's subagents, is in the whole but not in the part); None where any of those runs' cost is unknown,
    and both None for an arm with no plan step."""
    rows = [r for r in arm_rows if any(st.get('role') == 'plan' for st in r.get('steps') or [])]
    if not rows:
        return {'plan_share_aic': None, 'plan_share_seconds': None}
    plan = [st for r in rows for st in r['steps'] if st.get('role') == 'plan']
    seconds = sum(r['seconds'] for r in rows)
    costs, whole = [st['aic'] for st in plan], [r['cost'].get('aic') for r in rows]
    known = all(c is not None for c in costs + whole) and sum(whole) > 0
    return {'plan_share_aic': round(sum(costs) / sum(whole), 3) if known else None,
            'plan_share_seconds': round(sum(st['seconds'] or 0 for st in plan) / seconds, 3) if seconds else None}


def revise_shares(arm_rows: list[dict]) -> dict:
    """What the planner's `revise` steps (a conversation with the stand-in owner) cost an arm, in the arm's own credits: the runs
    that have one, their credits ('revise_aic') and the share of those runs' cost and time ('revise_share_aic',
    'revise_share_seconds'), worked out as plan_shares does (None where any of those runs' figures is unknown, and all None for an
    arm with no revise step)."""
    rows = [r for r in arm_rows if any(st.get('role') == 'revise' for st in r.get('steps') or [])]
    if not rows:
        return {'revise_runs': 0, 'revise_aic': None, 'revise_share_aic': None, 'revise_share_seconds': None}
    revise = [st for r in rows for st in r['steps'] if st.get('role') == 'revise']
    seconds = sum(r['seconds'] for r in rows)
    costs, whole = [st['aic'] for st in revise], [r['cost'].get('aic') for r in rows]
    known = all(c is not None for c in costs + whole) and sum(whole) > 0
    return {'revise_runs': len(rows), 'revise_aic': round(sum(costs), 2) if all(c is not None for c in costs) else None,
            'revise_share_aic': round(sum(costs) / sum(whole), 3) if known else None,
            'revise_share_seconds': round(sum(st['seconds'] or 0 for st in revise) / seconds, 3) if seconds else None}


def cost_by_model(arm_rows: list[dict]) -> dict | None:
    """{model: total AI credits (warm)} over the runs of a handoff arm (compute_run_cost's `by_model`), None for an arm
    without a handoff or where any run's figure is unknown: never a partial total."""
    rows = [r for r in arm_rows if r.get('handoff')]
    if not rows or any(not (r['cost'].get('by_model') and all(v for v in r['cost']['by_model'].values())) for r in rows):
        return None
    totals: dict[str, float] = {}
    for r in rows:
        for model, v in r['cost']['by_model'].items():
            totals[model] = totals.get(model, 0.0) + v['aic']
    return {m: round(v, 2) for m, v in sorted(totals.items())}


def owner_summary(arm_rows: list[dict]) -> dict:
    """An arm's stand-in owner figures: its option (None for an arm without one), the runs whose plan put questions to it and
    got answers, the runs where it was asked nothing (NO QUESTIONS), the runs where it gave no answer (never ran, or failed),
    the median words of its answers and of its sheet, and what it cost in all: the sum of its runs' costs, None where any is
    unknown (never a partial sum) or it ran in none. For a conversation: the median and the distribution of the replies it gave
    per run, the median of the words of all a run's answers, and how the runs' conversations ended (`owner_ended`, a count per
    run.CONVERSATION_ENDS; runs where the stand-in never ran are in none)."""
    rows = [r for r in arm_rows if r.get('owner_option')]
    costs = [r['owner_cost'] for r in rows if r.get('owner_cost')]
    total = round(sum(c['aic'] for c in costs), 2) if costs and all(c.get('aic') is not None for c in costs) else None
    option = next((r['owner_option'] for r in rows), None)
    rounds = [r['owner_rounds'] for r in rows if r.get('owner_rounds')]
    ended = [r['owner_ended'] for r in rows if r.get('owner_ended')]
    return {'owner_conversation': bool(option and (option.get('rounds', 1) > 1 or option.get('mode', 'sheet') != 'sheet' or option.get('reference'))),
            'owner_median_rounds': _median(rounds, 1),
            'owner_rounds_distribution': {str(k): rounds.count(k) for k in sorted(set(rounds))},
            'owner_ended': {e: ended.count(e) for e in harness_run.CONVERSATION_ENDS if e in ended},
            'owner_option': option,
            'owner_answered_runs': sum(1 for r in rows if r.get('owner_asked') is True),
            'owner_no_question_runs': sum(1 for r in rows if r.get('owner_asked') is False),
            'owner_no_answer_runs': sum(1 for r in rows if r.get('owner_asked') is None),
            'owner_median_answer_words': _median((r.get('owner_answer_words') for r in rows if r.get('owner_asked') is True), 1),
            'owner_median_sheet_words': _median((r.get('owner_sheet_words') for r in rows), 1),
            'owner_shows': option.get('shows', 'plan') if option else None,
            'owner_median_shown_words': _median((r.get('owner_shown_words') for r in rows), 1),
            'owner_total_aic': total}


def plan_message_summary(arm_rows: list[dict]) -> dict:
    """An arm's figures from the plan step's final message, over the runs that have the counts (`plan_words` is not None; a run whose
    plan step did not finish has none): how many such runs (`plan_message_runs`), how many have all three lists (`plan_all_lists_runs`)
    and at least one line recommending an answer (`plan_recommending_runs`), and the medians of the recommended questions and of the
    words of the message."""
    rows = [r for r in arm_rows if r.get('plan_words') is not None]
    return {'plan_message_runs': len(rows),
            'plan_all_lists_runs': sum(1 for r in rows if r.get('plan_all_lists')),
            'plan_recommending_runs': sum(1 for r in rows if (r.get('plan_recommended_questions') or 0) >= 1),
            'plan_median_recommended_questions': _median((r.get('plan_recommended_questions') for r in rows), 1),
            'plan_median_words': _median((r.get('plan_words') for r in rows), 1)}


def summarize_rows(rows: list[dict]) -> dict:
    """Per-arm summary of one batch's run rows. Runs without a verdict (ungraded, probe error) are counted apart and
    never enter a pass rate."""
    by_arm: dict[str, list[dict]] = {}
    for r in rows:
        by_arm.setdefault(r['arm'], []).append(r)
    arms_summary = {}
    for arm, arm_rows in sorted(by_arm.items()):
        graded = [r for r in arm_rows if r['ok'] is not None]
        total = len(graded)
        passed = sum(1 for r in graded if r['ok'])
        totals = {}
        for key in ('aic', 'aic_cold'):
            vals = [r['cost'].get(key) for r in graded if r['cost'].get(key) is not None]
            totals[key] = round(sum(vals), 2) if graded and len(vals) == total else None
        per_pass = {k: (round(v / passed, 2) if (v is not None and passed > 0) else None) for k, v in totals.items()}
        tiers = sorted({r['difficulty'] for r in arm_rows if r['difficulty']})
        levels = sorted({r['level'] for r in arm_rows if r.get('level')}, key=natural_key)
        arms_summary[arm] = {
            'runs': total,
            'ungraded': sum(1 for r in arm_rows if r['ok'] is None and r.get('outcome') != 'probe-error'),
            'probe_errors': sum(1 for r in arm_rows if r.get('outcome') == 'probe-error'),
            'passed': passed,
            'passed_by_waiver': sum(1 for r in arm_rows if r['ok'] and r.get('waived_failures')),
            'tests_failed': (sum(1 for r in arm_rows if r.get('tests_pass') is False)
                             if any(r.get('tests_pass') is not None for r in arm_rows) else None),
            'brief_passed': _ratio([r for r in arm_rows if r['variant'] == 'short']),
            'detailed_passed': _ratio([r for r in arm_rows if r['variant'] == 'spec']),
            'by_difficulty': {t: _ratio([r for r in arm_rows if r['difficulty'] == t]) for t in tiers},
            'by_level': {t: _ratio([r for r in arm_rows if r.get('level') == t]) for t in levels},
            'step_medians': summarize_steps(arm_rows),
            'median_seconds': round(statistics.median(r['seconds'] for r in arm_rows), 1) if arm_rows else 0.0,
            'spawns': sum(r['spawns'] for r in arm_rows),
            'subagent_sessions': sum(r['subagent_sessions'] for r in arm_rows),
            'total_aic': totals['aic'],
            'aic_per_pass': per_pass['aic'],
            'total_aic_cold': totals['aic_cold'],
            'aic_per_pass_cold': per_pass['aic_cold'],
            'seat_months': seat_months(per_pass['aic']),
            'seat_months_cold': seat_months(per_pass['aic_cold']),
            'median_code_lines': _median(r['diff']['code_lines'] if r['diff'] else None for r in arm_rows),
            'median_doc_lines': _median(r['diff']['doc_lines'] if r['diff'] else None for r in arm_rows),
            'median_prompt_words': _median(r['prompt_words'] for r in arm_rows),
            'median_workflow_words': _median(r.get('workflow_words') for r in arm_rows),
            'workflow': next((r['workflow'] for r in arm_rows if r.get('workflow')), None),
            'handoff': next((r['handoff'] for r in arm_rows if r.get('handoff')), None),
            'workflow_capped_runs': sum(1 for r in arm_rows if r.get('workflow_capped')),
            'workflow_idle_runs': sum(1 for r in arm_rows if r.get('workflow_idle_step')),
            **plan_shares(arm_rows),
            **revise_shares(arm_rows),
            **owner_summary(arm_rows),
            **plan_message_summary(arm_rows),
            'cost_by_model': cost_by_model(arm_rows),
            'median_reply_words': _median(r['reply_words'] for r in arm_rows),
            'asking_replies': sum(r['asking_replies'] for r in arm_rows),
            'cost_kind': arm_rows[0]['cost']['kind'] if arm_rows else 'unknown',
            'overlay_sha256': arm_rows[0]['overlay_sha256'] if arm_rows else '',
            'guidance_commit': arm_rows[0]['guidance_commit'] if arm_rows else '',
            'failures': [
                {'scenario': r['scenario'], 'run': r['run'], 'why': r['why']}
                for r in graded if not r['ok']
            ],
        }
    return arms_summary


def summarize_out(out_dir: Path, catalog: Path | None = None) -> dict:
    logs_root = out_dir / 'logs'
    labels = sorted(p.name for p in logs_root.iterdir() if p.is_dir()) if logs_root.is_dir() else []
    rows = [run_row(ev, out_dir) for lbl in labels for ev in score.load(out_dir, lbl, catalog=catalog)]
    return {'out': str(out_dir), 'total_runs': len(rows), 'arms': summarize_rows(rows), 'rows': rows,
            'amendments': amendments_of(out_dir)}


def amendments_of(out_dir: Path) -> dict | None:
    """The results folder's amendments.json (score.load_amendments) as the report states it: its hash and what it waives.
    None without the file; a file that cannot be read is named with its problem (its runs then have no verdict)."""
    path = out_dir / score.AMENDMENTS
    if not path.is_file():
        return None
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    try:
        waived = score.load_amendments(path)
    except (OSError, ValueError) as err:
        return {'sha256': digest, 'problem': str(err), 'waive': []}
    return {'sha256': digest, 'waive': [{'criterion': c, 'variant': v, 'reason': why} for (c, v), why in sorted(waived.items(), key=str)]}


def compare_arms(rows_a: list[dict], rows_b: list[dict], margin: float = 10.0, seed: int = 51,
                 resamples: int = 10000) -> dict:
    """Candidate arm A against reference arm B on the tasks both ran, resampling whole tasks (runs of one task are
    not independent). Returns the pass-rate difference in points and the cost-per-pass ratio, each with a 95%
    percentile interval. 'as good' means the interval rules out A being more than `margin` points worse."""
    def per_task(rows):
        out: dict[str, list] = {}
        for r in rows:
            if r['ok'] is None:
                continue
            t = out.setdefault(r['task'], [0, 0, 0.0, True])
            t[0] += 1 if r['ok'] else 0
            t[1] += 1
            aic = r['cost'].get('aic')
            if aic is None:
                t[3] = False
            else:
                t[2] += aic
        return out

    ta, tb = per_task(rows_a), per_task(rows_b)
    tasks = sorted(set(ta) & set(tb))
    if not tasks:
        return {'tasks': 0, 'verdict': 'no shared tasks'}
    costed = all(ta[t][3] and tb[t][3] for t in tasks)

    def stat(sample):
        pa, na = sum(ta[t][0] for t in sample), sum(ta[t][1] for t in sample)
        pb, nb = sum(tb[t][0] for t in sample), sum(tb[t][1] for t in sample)
        diff = 100.0 * (pa / na - pb / nb)
        ratio = None
        if costed and pa and pb:
            ratio = (sum(ta[t][2] for t in sample) / pa) / (sum(tb[t][2] for t in sample) / pb)
        return diff, ratio, pa / na, pb / nb

    diff, ratio, rate_a, rate_b = stat(tasks)
    rng = random.Random(seed)
    diffs, ratios, undefined = [], [], 0
    for _ in range(resamples):
        d, r, _, _ = stat([rng.choice(tasks) for _ in tasks])
        diffs.append(d)
        if r is None:
            undefined += 1
        else:
            ratios.append(r)

    def interval(values):
        if not values:
            return None, None
        values = sorted(values)
        return (round(values[int(0.025 * (len(values) - 1))], 2), round(values[int(0.975 * (len(values) - 1))], 2))

    lo, hi = interval(diffs)
    r_lo, r_hi = interval(ratios)
    # Below MIN_TASKS the interval is too coarse to carry a verdict (with every run passing it collapses to zero width).
    verdict = ('too few tasks' if len(tasks) < MIN_TASKS
               else 'as good' if lo > -margin else 'worse' if hi < -margin else 'inconclusive')
    return {'tasks': len(tasks), 'rate_a': round(100 * rate_a, 1), 'rate_b': round(100 * rate_b, 1),
            'diff': round(diff, 1), 'diff_lo': lo, 'diff_hi': hi, 'margin': margin, 'verdict': verdict,
            'cost_ratio': round(ratio, 3) if ratio is not None else None, 'cost_ratio_lo': r_lo, 'cost_ratio_hi': r_hi,
            'undefined_cost_resamples': undefined if costed else None, 'seed': seed, 'resamples': resamples}


def code_only_diff(fx: Path) -> str:
    """The run's change as a reviewer should see it: product code only, so guidance and project documents do not
    reveal which arm produced it."""
    first = harness_run.fixture_git(fx, 'rev-list', '--max-parents=0', 'HEAD', strip=True)
    parts = []
    if first:
        raw = harness_run.fixture_git(fx, 'diff', '--no-renames', first, '--', '.')
        for chunk in raw.split('\ndiff --git ')[0:]:
            chunk = chunk if chunk.startswith('diff --git ') else 'diff --git ' + chunk
            header = chunk.split('\n', 1)[0]
            path = header.rsplit(' b/', 1)[-1] if ' b/' in header else ''
            if path and not is_guidance_path(path) and not harness_run.is_bytecode_path(path):
                parts.append(chunk.rstrip('\n'))
    stats = harness_run.diff_stats(fx)
    for _, path in stats['untracked']:
        if is_guidance_path(path):
            continue
        text = harness_run.safe_read_text(fx, path, '')
        body = '\n'.join('+' + line for line in text.splitlines())
        parts.append(f'diff --git a/{path} b/{path}\nnew file (untracked)\n--- /dev/null\n+++ b/{path}\n{body}')
    return '\n'.join(parts) + '\n'


def review_export(rows: list[dict], dest: Path, seed: int = 51) -> dict:
    """Write passing runs' code-only diffs as DEST/<task>/R###.diff in seeded shuffled order, with DEST/key.json
    (which run each number is) and DEST/minutes.json (to fill in with timed review minutes). The reviewer reads the
    numbered diffs; the arm is in the key, not on the label."""
    if dest.exists() and any(dest.iterdir()):
        raise SystemExit(f'{dest} is not empty; choose a new folder')
    passing = [r for r in rows if r['ok'] and Path(r['fixture']).is_dir()]
    passing.sort(key=lambda r: (r['out'], r['arm'], r['scenario'], r['run']))
    random.Random(seed).shuffle(passing)
    key = {}
    for i, r in enumerate(passing, 1):
        rid = f'R{i:03d}'
        folder = dest / r['task']
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f'{rid}.diff').write_text(code_only_diff(Path(r['fixture'])))
        key[rid] = {'out': r['out'], 'arm': r['arm'], 'scenario': r['scenario'], 'run': r['run'], 'task': r['task']}
    dest.mkdir(parents=True, exist_ok=True)
    (dest / 'key.json').write_text(json.dumps(key, indent=2) + '\n')
    (dest / 'minutes.json').write_text(json.dumps({rid: None for rid in key}, indent=2) + '\n')
    return key


def review_minutes(rows: list[dict], minutes_file: Path) -> dict:
    """Timed review minutes (minutes.json beside its key.json) against the size of what was reviewed."""
    minutes = json.loads(minutes_file.read_text())
    key = json.loads((minutes_file.parent / 'key.json').read_text())
    index = {(r['out'], r['arm'], r['scenario'], r['run']): r for r in rows}
    timed = []
    for rid, mins in minutes.items():
        k = key.get(rid)
        row = index.get((k['out'], k['arm'], k['scenario'], k['run'])) if k else None
        if mins is not None and row and row['diff']:
            timed.append((float(mins), row['diff']['code_lines']))
    buckets = {'up to 50 lines': (0, 50), '51-150 lines': (51, 150), 'over 150 lines': (151, 10 ** 9)}
    return {
        'timed': len(timed),
        'median_minutes': _median(m for m, _ in timed),
        'minutes_per_100_code_lines': (round(100 * sum(m for m, _ in timed) / sum(n for _, n in timed), 2)
                                       if timed and sum(n for _, n in timed) else None),
        'by_size': {name: {'runs': len(ms), 'median_minutes': _median(ms)}
                    for name, (lo, hi) in buckets.items()
                    for ms in [[m for m, n in timed if lo <= n <= hi]]},
    }


def _num(v, fmt='{:.2f}') -> str:
    return fmt.format(v) if v is not None else 'n/a'


def render_markdown(report: dict) -> str:
    lines = [f"### Batch: `{report['out']}` (`{report['total_runs']}` runs)", ""]
    owner = any(s.get('owner_option') for s in report['arms'].values())  # the owner columns appear only in a batch that has the option
    lines.append("| Arm | Pass | `-brief` / `S35` | `-detailed` | Median Sec | Spawns (`sessions`/`spawns`) | Total AIC | AIC / Pass | Commit / Overlay |"
                 + (" Owner answered | Median answer words | Owner AIC |" if owner else ""))
    lines.append("|---|---|---|---|---|---|---|---|---|" + ("---|---|---|" if owner else ""))
    for arm, s in report['arms'].items():
        aic_str = f"{s['total_aic']:.2f} ({s['cost_kind']})" if s['total_aic'] is not None else "n/a"
        app_str = f"{s['aic_per_pass']:.2f}" if s['aic_per_pass'] is not None else "n/a"
        sp_str = "n/a" if s['cost_kind'] == 'metered_copilot' else f"{s['subagent_sessions']}/{s['spawns']}"
        ov = f"`{s['guidance_commit']}`" + (f" + `{s['overlay_sha256']}`" if s['overlay_sha256'] else "")
        ungraded = f" (+{s['ungraded']} ungraded)" if s.get('ungraded') else ""
        if s.get('probe_errors'):
            ungraded += f" (+{s['probe_errors']} probe error{'s' if s['probe_errors'] > 1 else ''}, no verdict)"
        lines.append(
            f"| `{arm}` | **{s['passed']}/{s['runs']}**{ungraded} | {s['brief_passed'] or '—'} | {s['detailed_passed'] or '—'} "
            f"| {s['median_seconds']}s | {sp_str} | {aic_str} | {app_str} | {ov} |" + (owner_cells(s) if owner else "")
        )
    lines.append("")
    if owner:
        lines += ["Owner columns (arms with a stand-in owner): runs whose plan put questions to it and got answers, over the runs where it "
                  "finished; the median words of its answers; and its own projected credits, which are in none of the AIC columns.", ""]
    amended = report.get('amendments')
    if amended:
        by_waiver = sum(s.get('passed_by_waiver') or 0 for s in report['arms'].values())
        lines.append(f"Amendments (`{score.AMENDMENTS}`, SHA-256 `{amended['sha256']}`): "
                     + (f"unreadable, {amended['problem']}." if amended.get('problem') else
                        '; '.join(f"`{w['criterion']}` does not gate {w['variant'] or 'any'} prompts ({w['reason']})" for w in amended['waive'])
                        + f". {by_waiver} run{'' if by_waiver == 1 else 's'} pass only because of it."))
        lines.append("")
    broke = {arm: s['tests_failed'] for arm, s in report['arms'].items() if s.get('tests_failed')}
    if broke:
        lines.append("Runs that ended with the project's own test command failing (not part of the verdict): "
                     + ', '.join(f"`{arm}` {n}" for arm, n in broke.items()) + ".")
        lines.append("")
    lines.append("#### Quota life and human effort")
    lines.append("Verified passing changes one seat's monthly credits pay for (Business 1,900 / Enterprise 3,900 / "
                 "Individual 10,000), at warm-cache cost and, in brackets, with every input token priced uncached.")
    lines.append("")
    lines.append("| Arm | AIC / Pass (warm) | AIC / Pass (cold) | Business | Enterprise | Individual | Median code lines "
                 "| Median doc lines | Median prompt words | Median reply words | Replies asking |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for arm, s in report['arms'].items():
        warm, cold = s.get('seat_months'), s.get('seat_months_cold')
        seat = lambda plan: (f"{warm[plan]:,}" if warm else 'n/a') + (f" ({cold[plan]:,})" if cold else '')
        lines.append(
            f"| `{arm}` | {_num(s['aic_per_pass'])} | {_num(s['aic_per_pass_cold'])} | {seat('business')} | {seat('enterprise')} "
            f"| {seat('individual')} | {_num(s['median_code_lines'], '{:.0f}')} | {_num(s['median_doc_lines'], '{:.0f}')} "
            f"| {_num(s['median_prompt_words'], '{:.0f}')} | {_num(s['median_reply_words'], '{:.0f}')} | {s['asking_replies']} |"
        )
    tiers = sorted({t for s in report['arms'].values() for t in s.get('by_difficulty') or {}},
                   key=lambda t: ('routine', 'moderate', 'hard').index(t) if t in ('routine', 'moderate', 'hard') else 9)
    if tiers:
        lines.append("")
        lines.append("#### Pass by difficulty")
        lines.append("| Arm | " + " | ".join(tiers) + " |")
        lines.append("|---|" + "---|" * len(tiers))
        for arm, s in report['arms'].items():
            lines.append(f"| `{arm}` | " + " | ".join((s['by_difficulty'].get(t) or '—') for t in tiers) + " |")
    levels = sorted({t for s in report['arms'].values() for t in s.get('by_level') or {}}, key=natural_key)
    if levels:
        lines.append("")
        lines.append("#### Pass by level")
        lines.append("| Arm | " + " | ".join(levels) + " |")
        lines.append("|---|" + "---|" * len(levels))
        for arm, s in report['arms'].items():
            lines.append(f"| `{arm}` | " + " | ".join((s['by_level'].get(t) or '—') for t in levels) + " |")
    lines += render_workflows(report)
    lines += render_conversations(report)
    lines += render_plan_messages(report)
    lines += render_steps(report)
    lines.append("")
    lines.append("#### Per-Run Failure Reasons")
    for arm, s in report['arms'].items():
        if not s['failures']:
            lines.append(f"- `{arm}`: 0 failures")
        else:
            items = "; ".join(f"`{f['scenario']} r{f['run']}`: {f['why']}" for f in s['failures'])
            lines.append(f"- `{arm}`: {items}")
    return "\n".join(lines)


def owner_cells(s: dict) -> str:
    """The owner columns of one arm's row in the arm table: '—' for an arm without a stand-in owner."""
    if not s.get('owner_option'):
        return " — | — | — |"
    finished = s['owner_answered_runs'] + s['owner_no_question_runs']
    missed = f" (+{s['owner_no_answer_runs']} without)" if s['owner_no_answer_runs'] else ""
    return (f" {s['owner_answered_runs']}/{finished}{missed} | {_num(s['owner_median_answer_words'], '{:.0f}')} "
            f"| {_num(s['owner_total_aic'])} |")


def _lines_cell(added, deleted) -> str:
    return 'n/a' if added is None and deleted is None else f"+{_num(added, '{:.0f}')}/-{_num(deleted, '{:.0f}')}"


def _share(v) -> str:
    return f"{v:.0%}" if v is not None else 'n/a'


def render_workflows(report: dict) -> list[str]:
    """The table of arms that ran a workflow or a handoff: the workflow, the handoff, the share of cost and time spent
    planning, the harness's own prompt words per run (the scenario's words are the prompt column above), runs that hit the
    cap, and for a handoff arm its cost by model. Nothing when no arm has either."""
    arms = {arm: s for arm, s in report['arms'].items() if s.get('workflow') or s.get('handoff')}
    if not arms:
        return []
    lines = ["", "#### Workflow and handoff arms",
             "Plan share: the part of a run's cost and time spent in its `plan` steps. Workflow words: the harness's own prompt words "
             "per run (the scenario's are in the human-effort table). Capped: runs that used all "
             f"{harness_run.WORKFLOW_MAX_TASKS} implement sessions. Idle: runs whose task sessions ended at one that changed "
             "nothing. A handoff arm is one arm; its cost is split by model.",
             "", "| Arm | Workflow | Handoff | Plan share of cost | Plan share of time | Median workflow words | Capped | Idle | Cost by model |",
             "|---|---|---|---|---|---|---|---|---|"]
    for arm, s in arms.items():
        h = s.get('handoff')
        models = s.get('cost_by_model')
        lines.append(f"| `{arm}` | {s.get('workflow') or '—'} | "
                     + (f"after step {h['after_step']} to `{h['agent']}` ({h['effort']})" if h else '—')
                     + f" | {_share(s.get('plan_share_aic'))} | {_share(s.get('plan_share_seconds'))} "
                     f"| {_num(s.get('median_workflow_words'), '{:.0f}')} | {s.get('workflow_capped_runs') or 0} | {s.get('workflow_idle_runs') or 0} | "
                     + ('; '.join(f"`{m}` {v:.2f}" for m, v in models.items()) if models else ('n/a' if h else '—')) + " |")
    return lines


def render_conversations(report: dict) -> list[str]:
    """The table of arms whose stand-in owner holds a planning conversation (more than one round, mode "owner" or a reference
    solution): the mode, the replies it gave per run (median, and runs per count), how the conversations ended, the median words
    of a run's answers over all rounds, what the planner's revise steps cost (the arm's own credits, so already in its AIC
    columns, and as a share of the runs that have one) and what the stand-in cost (in none of them). Nothing when no arm has one."""
    arms = {arm: s for arm, s in report['arms'].items() if s.get('owner_conversation')}
    if not arms:
        return []
    lines = ["", "#### Planning conversations with the stand-in owner",
             "Rounds: the replies the stand-in gave in a run (median, then runs per count). Ended: runs per way the conversation "
             "ended (`settled-by-planner`, `nothing-to-add`, `rounds-used`, `failed`). Answer words: a run's, over all rounds. Revise: the "
             "planner's `revise` steps, in the arm's own credits and as a share of the cost and time of the runs that have one. "
             "Stand-in AIC is in none of the AIC columns.",
             "", "| Arm | Mode | Rounds | Ended | Median answer words | Revise AIC | Revise share of cost | Revise share of time | Stand-in AIC |",
             "|---|---|---|---|---|---|---|---|---|"]
    for arm, s in arms.items():
        option = s.get('owner_option') or {}
        mode = option.get('mode', 'sheet') + (' + reference' if option.get('reference') else '') + (' + message only' if option.get('shows') == 'message' else '')
        distribution = ', '.join(f"{k}: {v}" for k, v in (s.get('owner_rounds_distribution') or {}).items())
        ended = ', '.join(f"{k} {v}" for k, v in (s.get('owner_ended') or {}).items())
        lines.append(f"| `{arm}` | {mode} | {_num(s.get('owner_median_rounds'), '{:.1f}')} ({distribution or '—'}) | {ended or '—'} "
                     f"| {_num(s.get('owner_median_answer_words'), '{:.0f}')} | {_num(s.get('revise_aic'))} | {_share(s.get('revise_share_aic'))} "
                     f"| {_share(s.get('revise_share_seconds'))} | {_num(s.get('owner_total_aic'))} |")
    return lines


def render_plan_messages(report: dict) -> list[str]:
    """The table of what the plan step's final message held, for the arms with runs that have the harness's counts: the runs counted,
    those whose message has all three lists (`Assumed`, `Chose for you`, `Could not check`), those with a line recommending an answer
    ("I'd go with"), the median of such lines and the median words of the message; and, for an arm with a stand-in owner, what it was
    shown (`plan`, the plan notes and the message, or `message`, the message alone), the median words it was shown in all (the parts
    of its prompt as sent, without the head) next to the median words of its answers. Nothing when no run has the counts."""
    arms = {arm: s for arm, s in report['arms'].items() if s.get('plan_message_runs')}
    if not arms:
        return []
    lines = ["", "#### The plan step's message",
             "Counted by the harness from the plan step's final message of each run that finished it (no text is kept). All three lists: "
             "lines starting `Assumed`, `Chose for you` and `Could not check` are all there. Recommending: runs with a line that says "
             "\"I'd go with\". Shown: the words the stand-in owner was sent in all rounds (what it knows, any reference solution, the plan "
             "notes if it sees them, what it had told the engineer and the message; not the head), next to the median words of its answers.",
             "", "| Arm | Runs | All three lists | Recommending | Median recommended | Median plan words | Stand-in sees | Median words shown | Median answer words |",
             "|---|---|---|---|---|---|---|---|---|"]
    for arm, s in arms.items():
        stand_in = bool(s.get('owner_option'))
        lines.append(f"| `{arm}` | {s['plan_message_runs']} | {s['plan_all_lists_runs']}/{s['plan_message_runs']} "
                     f"| {s['plan_recommending_runs']}/{s['plan_message_runs']} | {_num(s.get('plan_median_recommended_questions'), '{:.1f}')} "
                     f"| {_num(s.get('plan_median_words'), '{:.0f}')} | {(s.get('owner_shows') or 'plan') if stand_in else '—'} "
                     f"| {_num(s.get('owner_median_shown_words'), '{:.0f}') if stand_in else '—'} "
                     f"| {_num(s.get('owner_median_answer_words'), '{:.0f}') if stand_in else '—'} |")
    return lines


def render_steps(report: dict) -> list[str]:
    """The per-step table for scenarios with follow-up requests: per arm, scenario and step, the median over runs of
    seconds, cost and lines added/deleted (code, then guidance and project documents). Nothing when no run has more
    than one step."""
    arms = {arm: s['step_medians'] for arm, s in report['arms'].items() if s.get('step_medians')}
    if not arms:
        return []
    lines = ["", "#### Per step (scenarios with follow-up requests)",
             "Median over runs of each step: seconds, projected AI credits (warm) and lines added/deleted since the step before "
             "(the first step since the fixture's first commit), in product code and in guidance or project documents. "
             "n/a: the run's logs cannot give it (see `step_costs`).",
             ]
    roles = any(r not in (None, 'request') for scenarios in arms.values() for table in scenarios.values() for t in table for r in t.get('roles') or [])
    lines += ["", "| Arm | Scenario | Step |" + (" Role |" if roles else "") + " Runs | Median Sec | Median AIC | Code lines +/- | Doc lines +/- |",
              "|---|---|---|" + ("---|" if roles else "") + "---|---|---|---|---|"]
    for arm, scenarios in arms.items():
        for scenario, table in scenarios.items():
            for t in table:
                lines.append(f"| `{arm}` | `{scenario}` | {t['step']} |" + (f" {'/'.join(t.get('roles') or []) or '—'} |" if roles else "")
                             + f" {t['runs']} | {_num(t['median_seconds'], '{:.0f}')} | {_num(t['median_aic'])} "
                             f"| {_lines_cell(t['median_code_added'], t['median_code_deleted'])} "
                             f"| {_lines_cell(t['median_doc_added'], t['median_doc_deleted'])} |")
    if any(r.get('steps_unattributed_aic') for r in report.get('rows') or []):
        lines.append("")
        lines.append("Codex subagent sessions are in a run's cost but in no step's: the logs do not say which step started them.")
    return lines


def render_comparison(a: str, b: str, c: dict) -> str:
    if not c.get('tasks'):
        return f"- `{a}` vs `{b}`: no shared tasks"
    cost = (f"; cost per pass {c['cost_ratio']}x ({c['cost_ratio_lo']} to {c['cost_ratio_hi']})"
            if c.get('cost_ratio') is not None else "; cost per pass not comparable")
    return (f"- `{a}` vs `{b}` on {c['tasks']} shared tasks: {c['rate_a']}% vs {c['rate_b']}%, difference "
            f"{c['diff']:+} points (95% interval {c['diff_lo']:+} to {c['diff_hi']:+}); with a {c['margin']:g}-point margin: "
            f"**{c['verdict']}**{cost}.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out', type=Path, action='append', required=True, help='batch output directory (repeatable)')
    ap.add_argument('--json', action='store_true', help='emit JSON instead of Markdown')
    ap.add_argument('--catalog', type=Path, metavar='FILE',
                    help="where an external catalog now lives, replacing the path recorded in its runs (as score.py --catalog)")
    ap.add_argument('--compare', nargs=2, action='append', default=[], metavar=('CANDIDATE', 'REFERENCE'),
                    help='compare two arm labels on their shared tasks with a task-level bootstrap (repeatable)')
    ap.add_argument('--margin', type=float, default=10.0, help="points a candidate may trail and still count as 'as good'")
    ap.add_argument('--seed', type=int, default=51, help='seed for the bootstrap and the review shuffle')
    ap.add_argument('--resamples', type=int, default=10000)
    ap.add_argument('--review-export', type=Path, metavar='DIR',
                    help='write passing runs as numbered code-only diffs per task, in shuffled order, for review')
    ap.add_argument('--review-minutes', type=Path, metavar='FILE',
                    help='summarise timed review minutes from a filled-in minutes.json (beside its key.json)')
    args = ap.parse_args()
    reports = [summarize_out(p.resolve(), args.catalog.resolve() if args.catalog else None) for p in args.out]
    rows = [r for rep in reports for r in rep['rows']]
    comparisons = []
    for a, b in args.compare:
        rows_a, rows_b = [r for r in rows if r['arm'] == a], [r for r in rows if r['arm'] == b]
        if not rows_a or not rows_b:
            raise SystemExit(f"--compare: no runs for {a if not rows_a else b}")
        comparisons.append((a, b, compare_arms(rows_a, rows_b, args.margin, args.seed, args.resamples)))
    if args.review_export:
        key = review_export(rows, args.review_export.resolve(), args.seed)
        print(f"Wrote {len(key)} diffs to {args.review_export}", file=sys.stderr)
    minutes = review_minutes(rows, args.review_minutes.resolve()) if args.review_minutes else None
    if args.json:
        print(json.dumps({'batches': reports, 'comparisons': [{'candidate': a, 'reference': b, **c} for a, b, c in comparisons],
                          'review_minutes': minutes}, indent=2))
        return
    print("\n\n".join(render_markdown(r) for r in reports))
    if comparisons:
        print("\n### Comparisons\n")
        print("\n".join(render_comparison(a, b, c) for a, b, c in comparisons))
    if minutes:
        print("\n### Timed review\n")
        print(f"- {minutes['timed']} runs timed; median {_num(minutes['median_minutes'], '{:.1f}')} minutes; "
              f"{_num(minutes['minutes_per_100_code_lines'])} minutes per 100 code lines")
        for name, b in minutes['by_size'].items():
            print(f"- {name}: {b['runs']} runs, median {_num(b['median_minutes'], '{:.1f}')} minutes")


if __name__ == '__main__':
    main()
