#!/usr/bin/env python3
"""Tests for study_report.py (repository-only): cost projection, quota life, diff size, arm comparison and the
review export. Run with the scorer tests:

  python3 maintainer/harness/test_score.py
"""
import contextlib, hashlib, io, json, shutil, subprocess, sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import study_report  # noqa: E402


def row(arm, task, ok, aic=1.0, cold=None, variant='short', difficulty=None, run=1, code=10, out='/o', level=None, steps=None):
    return {'out': out, 'arm': arm, 'scenario': task, 'run': run, 'task': task, 'variant': variant,
            'difficulty': difficulty, 'level': level, 'steps': steps, 'steps_unattributed_aic': None, 'ok': ok, 'why': '' if ok else 'broke', 'seconds': 60, 'spawns': 0,
            'subagent_sessions': 0,
            'cost': {'kind': 'projected_capi', 'aic': aic, 'aic_cold': cold if cold is not None else (aic * 4 if aic is not None else None)},
            'prompt_words': 12, 'asking_replies': 0, 'reply_words': 80,
            'diff': {'code_lines': code, 'doc_lines': 2, 'files': 2}, 'fixture': '/nowhere',
            'overlay_sha256': '', 'guidance_commit': 'abc'}


class CostProjection(unittest.TestCase):
    def test_cold_cache_prices_every_input_token_uncached(self):
        warm = study_report.project_tokens_aic('claude-opus-5-5', 1000, 900_000, 50_000, 10_000)
        cold = study_report.project_tokens_aic('claude-opus-5-5', 1000, 900_000, 50_000, 10_000, cold=True)
        self.assertAlmostEqual(warm, (1000 * 400 + 900_000 * 20 + 50_000 * 500 + 10_000 * 2000) / 1e6)
        self.assertAlmostEqual(cold, (951_000 * 400 + 10_000 * 2000) / 1e6)
        self.assertGreater(cold, warm)

    def test_cold_is_never_below_warm_for_any_listed_model(self):
        for model in study_report.CAPI_RATES_PER_1M:
            warm = study_report.project_tokens_aic(model, 5000, 400_000, 0, 3000)
            cold = study_report.project_tokens_aic(model, 5000, 400_000, 0, 3000, cold=True)
            self.assertGreaterEqual(cold, warm, model)

    def test_unknown_model_has_no_projection(self):
        self.assertIsNone(study_report.project_tokens_aic('no-such-model', 1, 1, 1, 1))
        self.assertIsNone(study_report.project_tokens_aic('no-such-model', 1, 1, 1, 1, cold=True))

    def codex_ev(self, **extra):
        return dict({'agent_cli': 'codex@gpt-6.1-terra', 'steps': [{}], 'settings': {'observed': {'model': 'gpt-6.1-terra'}}}, **extra)

    def test_codex_cost_uses_the_usage_the_runner_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            usage = {'gpt-6.1-terra': {'uncached_input_tokens': 10_000, 'cached_input_tokens': 500_000, 'output_tokens': 4_000}}
            cost = study_report.compute_run_cost(self.codex_ev(codex_primary_usage=usage), Path(tmp))
            self.assertEqual(cost['aic'], round(study_report.project_tokens_aic('gpt-6.1-terra', 10_000, 500_000, 0, 4_000), 4))
            self.assertGreater(cost['aic_cold'], cost['aic'])

    def test_codex_cost_is_counted_from_the_logs_even_when_an_older_runner_recorded_a_larger_sum(self):
        """A resumed session reports cumulative totals; evidence saved before that was understood holds the steps added up."""
        with tempfile.TemporaryDirectory() as tmp:
            for n, (tin, cin, out) in enumerate(((110_000, 100_000, 1_000), (510_000, 500_000, 4_000)), 1):
                (Path(tmp) / f'step{n}.out').write_text(
                    json.dumps({'type': 'thread.started', 'thread_id': 't1'}) + '\n'
                    + json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': tin, 'cached_input_tokens': cin, 'output_tokens': out}}) + '\n')
            stale = {'gpt-6.1-terra': {'uncached_input_tokens': 20_000, 'cached_input_tokens': 600_000, 'output_tokens': 5_000}}
            cost = study_report.compute_run_cost(self.codex_ev(codex_primary_usage=stale), Path(tmp))
            self.assertEqual(cost['aic'], round(study_report.project_tokens_aic('gpt-6.1-terra', 10_000, 500_000, 0, 4_000), 4))

    def test_codex_cost_of_a_saved_run_is_recomputed_from_its_step_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            event = {'type': 'turn.completed', 'usage': {'input_tokens': 510_000, 'cached_input_tokens': 500_000, 'output_tokens': 4_000}}
            (Path(tmp) / 'step1.out').write_text(json.dumps(event) + '\n')
            cost = study_report.compute_run_cost(self.codex_ev(), Path(tmp))
            self.assertEqual(cost['aic'], round(study_report.project_tokens_aic('gpt-6.1-terra', 10_000, 500_000, 0, 4_000), 4))

    def test_a_codex_run_with_no_reported_usage_has_unknown_cost_not_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(study_report.compute_run_cost(self.codex_ev(), Path(tmp))['aic'])
            self.assertIsNone(study_report.compute_run_cost(self.codex_ev(codex_primary_usage={}), Path(tmp))['aic'])

    def test_seat_months_round_down_and_need_a_cost(self):
        self.assertEqual(study_report.seat_months(9.5), {'business': 200, 'enterprise': 410, 'individual': 1052})
        self.assertIsNone(study_report.seat_months(None))
        self.assertIsNone(study_report.seat_months(0))


class DiffSize(unittest.TestCase):
    def test_code_and_documents_are_counted_apart(self):
        stats = {'files': [[10, 2, 'billing/refunds.py'], [3, 1, 'DESIGN_DOC.md'], [4, 0, 'docs/OPEN_WORK.md']],
                 'untracked': [[7, 'migrations/0002.sql'], [5, 'CONTRIBUTING.md']]}
        self.assertEqual(study_report.diff_size(stats), {'code_lines': 19, 'doc_lines': 13, 'files': 5})

    def test_added_and_deleted_lines_are_split_by_the_same_rule(self):
        stats = {'files': [[10, 2, 'billing/refunds.py'], [3, 1, 'DESIGN_DOC.md'], [4, 0, 'docs/OPEN_WORK.md']],
                 'untracked': [[7, 'migrations/0002.sql'], [5, 'CONTRIBUTING.md']]}
        self.assertEqual(study_report.diff_parts(stats), {'code_added': 17, 'code_deleted': 2, 'doc_added': 12, 'doc_deleted': 1, 'files': 5})
        size = study_report.diff_size(stats)
        parts = study_report.diff_parts(stats)
        self.assertEqual((size['code_lines'], size['doc_lines']), (parts['code_added'] + parts['code_deleted'], parts['doc_added'] + parts['doc_deleted']))
        self.assertEqual(study_report.diff_parts({'files': []}), {'code_added': 0, 'code_deleted': 0, 'doc_added': 0, 'doc_deleted': 0, 'files': 0})
        self.assertIsNone(study_report.diff_parts(None))

    def test_missing_stats_give_no_size(self):
        self.assertIsNone(study_report.diff_size(None))

    def test_guidance_paths(self):
        for p in ('AGENTS.md', 'docs/RUNBOOKS.md', '.claude/agents/planner.md', 'scripts/verify.py', 'PROJECT_PROFILE.md'):
            self.assertTrue(study_report.is_guidance_path(p), p)
        for p in ('src/app.ts', 'scripts/load_test.py', 'tests/test_x.py', 'migrations/0002.sql'):
            self.assertFalse(study_report.is_guidance_path(p), p)


class Summary(unittest.TestCase):
    def test_ungraded_runs_never_enter_a_pass_rate_or_cost(self):
        rows = [row('a', 'T1', True, 2.0), row('a', 'T2', False, 4.0), row('a', 'T3', None, None)]
        s = study_report.summarize_rows(rows)['a']
        self.assertEqual((s['passed'], s['runs'], s['ungraded']), (1, 2, 1))
        self.assertEqual(s['total_aic'], 6.0)
        self.assertEqual(s['aic_per_pass'], 6.0)
        self.assertEqual(s['seat_months']['business'], 316)
        self.assertEqual([f['scenario'] for f in s['failures']], ['T2'])

    def test_probe_errors_are_counted_apart_from_ungraded_and_from_fails(self):
        err = dict(row('a', 'T2', None, 3.0), outcome='probe-error', why='probe-error: timed out')
        ung = dict(row('a', 'T3', None, None), outcome='ungraded')
        s = study_report.summarize_rows([row('a', 'T1', True, 2.0), err, ung])['a']
        self.assertEqual((s['passed'], s['runs'], s['ungraded'], s['probe_errors']), (1, 1, 1, 1))
        self.assertEqual(s['failures'], [])
        self.assertEqual(s['total_aic'], 2.0)
        text = study_report.render_markdown({'out': '/o', 'total_runs': 3, 'arms': {'a': s}})
        self.assertIn('**1/1** (+1 ungraded) (+1 probe error, no verdict)', text)

    def test_a_run_without_cost_leaves_the_arm_total_unknown(self):
        s = study_report.summarize_rows([row('a', 'T1', True, 2.0), row('a', 'T2', True, None)])['a']
        self.assertIsNone(s['total_aic'])
        self.assertIsNone(s['seat_months'])

    def test_pass_by_variant_and_difficulty(self):
        rows = [row('a', 'T1', True, variant='short', difficulty='routine'),
                row('a', 'T2', False, variant='short', difficulty='hard'),
                row('a', 'T2s', True, variant='spec', difficulty='hard')]
        s = study_report.summarize_rows(rows)['a']
        self.assertEqual((s['brief_passed'], s['detailed_passed']), ('1/2', '1/1'))
        self.assertEqual(s['by_difficulty'], {'hard': '1/2', 'routine': '1/1'})
        text = study_report.render_markdown({'out': '/o', 'total_runs': 3, 'arms': {'a': s}})
        self.assertIn('Pass by difficulty', text)
        self.assertIn('| `a` | 1/1 | 1/2 |', text)  # routine before hard


class Levels(unittest.TestCase):
    def test_levels_sort_naturally(self):
        self.assertEqual(sorted(['L10', 'L2', 'G', 'L1', 'L3'], key=study_report.natural_key), ['G', 'L1', 'L2', 'L3', 'L10'])

    def test_pass_by_level_is_built_like_pass_by_difficulty(self):
        rows = [row('a', 'T1', True, level='L1', difficulty='routine'), row('a', 'T2', False, level='L2', difficulty='hard'),
                row('a', 'T3', True, level='L2', difficulty='hard'), row('a', 'T4', True, level='L10'), row('a', 'T5', True)]
        s = study_report.summarize_rows(rows)['a']
        self.assertEqual(s['by_level'], {'L1': '1/1', 'L2': '1/2', 'L10': '1/1'})
        self.assertEqual(list(s['by_level']), ['L1', 'L2', 'L10'])
        self.assertEqual(s['by_difficulty'], {'hard': '1/2', 'routine': '1/1'})  # unchanged
        text = study_report.render_markdown({'out': '/o', 'total_runs': 5, 'arms': {'a': s}})
        self.assertIn('#### Pass by level', text)
        self.assertIn('| Arm | L1 | L2 | L10 |', text)
        self.assertIn('| `a` | 1/1 | 1/2 | 1/1 |', text)

    def test_a_batch_with_no_levels_renders_exactly_as_before(self):
        rows = [row('a', 'T1', True, difficulty='routine'), row('a', 'T2', False, difficulty='hard')]
        s = study_report.summarize_rows(rows)['a']
        self.assertEqual(s['by_level'], {})
        text = study_report.render_markdown({'out': '/o', 'total_runs': 2, 'arms': {'a': s}})
        self.assertNotIn('level', text.lower().replace('quota life', ''))
        self.assertNotIn('Per step', text)
        # the report built before levels and steps existed (no such keys) renders identically
        old_style = {k: v for k, v in s.items() if k not in ('by_level', 'step_medians')}
        self.assertEqual(text, study_report.render_markdown({'out': '/o', 'total_runs': 2, 'arms': {'a': old_style}}))

    def test_a_level_from_a_catalog_scenario_reaches_the_row_and_by_level(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            cat = tmp / 'catalog'
            (cat / 'probes').mkdir(parents=True)
            (cat / 'probes' / 'T1.py').write_text('# unused: the probe is replaced below\n')
            scenarios = [{'id': f'T1-{v}', 'task': 'T1', 'variant': v, 'difficulty': 'hard', 'oracle': 'low', 'work_type': 'change',
                          'fixtures': [], 'prompt': 'Do it.', 'expected': [], 'must_not': [],
                          **({'level': 'L3'} if v == 'short' else {}),
                          'rubric': [{'id': 't1', 'category': 'task', 'source': 'probe'}]} for v in ('short', 'spec')]
            (cat / 'scenarios.json').write_text(json.dumps({'scenarios': scenarios}))
            (tmp / 'fx').mkdir()
            out = tmp / 'batch'
            for sid in ('T1-short', 'T1-spec'):
                logdir = out / 'logs' / 'arm-x' / f'{sid}-r1'
                logdir.mkdir(parents=True)
                ev = {'agent': 'arm-x', 'agent_cli': 'codex@gpt-6.1-terra', 'cli_version': 'codex-cli 0', 'scenario': sid, 'run': 1,
                      'installed': True, 'catalog': str(cat / 'scenarios.json'), 'fixture': str(tmp / 'fx'), 'evidence': {'changed_vs_initial': [], 'untracked': []},
                      'steps': [{'step': 1, 'prompt': 'fix it', 'exit': 0, 'seconds': 3, 'final': 'Done.', 'messages': ['Done.'], 'commands': []}],
                      'settings': {'observed': {'model': 'gpt-6.1-terra'}}}
                (logdir / 'evidence.json').write_text(json.dumps(ev))
            with unittest.mock.patch.object(study_report.score, 'run_probe', return_value=({'t1': True}, None)):
                report = study_report.summarize_out(out)
            rows = {r['scenario']: r for r in report['rows']}
            self.assertEqual((rows['T1-short']['level'], rows['T1-spec']['level']), ('L3', None))
            self.assertEqual(rows['T1-short']['difficulty'], 'hard')
            self.assertEqual(report['arms']['arm-x']['by_level'], {'L3': '1/1'})
            self.assertEqual(json.loads(json.dumps(report))['arms']['arm-x']['by_level'], {'L3': '1/1'})  # --json carries it
            self.assertIn('#### Pass by level', study_report.render_markdown(report))


def mu(i, cr, cw, out, model='claude-haiku-5-5'):
    return {model: {'inputTokens': i, 'cacheReadInputTokens': cr, 'cacheCreationInputTokens': cw, 'outputTokens': out, 'costUSD': 0.0}}


class StepRows(unittest.TestCase):
    """The per-step records of a multi-step run, from logs shaped like each CLI's: step costs add up to the run's cost."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.logdir = Path(self.tmp.name)

    def ev(self, agent, n=2, step_diffs=None, **extra):
        evidence = {'changed_vs_initial': [], 'untracked': [], **({'step_diffs': step_diffs} if step_diffs is not None else {})}
        return {'agent_cli': agent, 'scenario': 'Z1', 'run': 1, 'settings': {'observed': {'model': agent.partition('@')[2]}}, 'evidence': evidence,
                'steps': [{'step': k, 'prompt': 'p', 'exit': 0, 'seconds': 10 * k, 'final': 'ok'} for k in range(1, n + 1)], **extra}

    def steps_of(self, ev):
        cost = study_report.compute_run_cost(ev, self.logdir)
        steps, rest = study_report.step_rows(ev, self.logdir, cost)
        return cost, steps, rest

    def claude_logs(self, steps):
        for n, (sid, cum) in enumerate(steps, 1):
            (self.logdir / f'step{n}.out').write_text(json.dumps({'type': 'result', 'session_id': sid, 'modelUsage': cum}) + '\n')

    def codex_logs(self, steps):
        for n, (thread, usage) in enumerate(steps, 1):
            events = ([{'type': 'thread.started', 'thread_id': thread}] if thread else []) + ([{'type': 'turn.completed', 'usage': usage}] if usage else [])
            (self.logdir / f'step{n}.out').write_text('\n'.join(json.dumps(e) for e in events) + '\n')

    def assert_adds_up(self, cost, steps, cold=True):
        """The step costs add up to the run's own cost (it is rounded to four decimals), warm and, where it has one, cold."""
        self.assertTrue(all(st['aic'] is not None for st in steps), steps)
        self.assertAlmostEqual(sum(st['aic'] for st in steps), cost['aic'], places=4)
        if cold:
            self.assertAlmostEqual(sum(st['aic_cold'] for st in steps), cost['aic_cold'], places=4)

    def test_claude_resumed_session_costs_each_step_by_the_difference(self):
        self.claude_logs([('s1', mu(1000, 20_000, 5_000, 3_000)), ('s1', mu(1500, 50_000, 8_000, 5_000))])
        cost, steps, rest = self.steps_of(self.ev('claude@claude-haiku-5-5'))
        want = lambda *t: round(study_report.project_tokens_aic('claude-haiku-5-5', *t), 6)
        self.assertEqual([st['aic'] for st in steps], [want(1000, 20_000, 5_000, 3_000), want(500, 30_000, 3_000, 2_000)])
        self.assertEqual(rest, 0.0)
        self.assert_adds_up(cost, steps)
        self.assertEqual([st['seconds'] for st in steps], [10, 20])

    def test_claude_fresh_sessions_cost_each_step_its_own_figures(self):
        self.claude_logs([('s1', mu(1000, 20_000, 5_000, 3_000)), ('s2', mu(1500, 50_000, 8_000, 5_000))])
        cost, steps, rest = self.steps_of(self.ev('claude@claude-haiku-5-5', fresh_turns=True))
        self.assertEqual(steps[1]['aic'], round(study_report.project_tokens_aic('claude-haiku-5-5', 1500, 50_000, 8_000, 5_000), 6))
        self.assert_adds_up(cost, steps)

    def test_claude_subagent_models_are_in_the_step_that_ran_them(self):
        both = lambda a, b: {**mu(*a), **mu(*b, model='claude-opus-5-5')}
        self.claude_logs([('s1', both((1000, 20_000, 5_000, 3_000), (10, 100, 0, 50))), ('s1', both((1500, 50_000, 8_000, 5_000), (10, 100, 0, 50)))])
        cost, steps, rest = self.steps_of(self.ev('claude@claude-haiku-5-5'))
        self.assert_adds_up(cost, steps)
        self.assertGreater(steps[0]['aic'], study_report.project_tokens_aic('claude-haiku-5-5', 1000, 20_000, 5_000, 3_000))
        self.assertAlmostEqual(steps[1]['aic'], study_report.project_tokens_aic('claude-haiku-5-5', 500, 30_000, 3_000, 2_000), places=5)

    A = {'input_tokens': 110_000, 'cached_input_tokens': 100_000, 'output_tokens': 1_000}
    B = {'input_tokens': 510_000, 'cached_input_tokens': 500_000, 'output_tokens': 4_000}

    def test_codex_resumed_steps_cost_the_difference_between_cumulative_reports(self):
        self.codex_logs([('t1', self.A), ('t1', self.B)])
        cost, steps, rest = self.steps_of(self.ev('codex@gpt-6.1-terra'))
        price = study_report.project_tokens_aic
        self.assertEqual([st['aic'] for st in steps], [round(price('gpt-6.1-terra', 10_000, 100_000, 0, 1_000), 6),
                                                       round(price('gpt-6.1-terra', 0, 400_000, 0, 3_000), 6)])
        self.assertEqual(rest, 0.0)
        self.assert_adds_up(cost, steps)
        self.assertEqual(cost['aic'], round(price('gpt-6.1-terra', 10_000, 500_000, 0, 4_000), 4))  # the run's own cost is unchanged

    def test_codex_fresh_sessions_cost_each_step_its_own_total(self):
        self.codex_logs([('t1', self.A), ('t2', self.B)])
        cost, steps, rest = self.steps_of(self.ev('codex@gpt-6.1-terra', fresh_turns=True))
        price = study_report.project_tokens_aic
        self.assertEqual([st['aic'] for st in steps], [round(price('gpt-6.1-terra', 10_000, 100_000, 0, 1_000), 6),
                                                       round(price('gpt-6.1-terra', 10_000, 500_000, 0, 4_000), 6)])
        self.assert_adds_up(cost, steps)

    def test_codex_subagent_usage_is_reported_once_at_run_level_not_given_to_a_step(self):
        self.codex_logs([('t1', self.A), ('t1', self.B)])
        sub = {'role': 'planner', 'model': 'gpt-6.1-terra', 'usage': {'input_tokens': 20_000, 'cached_input_tokens': 10_000, 'output_tokens': 500}}
        cost, steps, rest = self.steps_of(self.ev('codex@gpt-6.1-terra', subagent_sessions=[sub]))
        self.assertEqual(rest, round(study_report.project_tokens_aic('gpt-6.1-terra', 10_000, 10_000, 0, 500), 6))
        self.assertGreater(rest, 0)
        self.assertAlmostEqual(sum(st['aic'] for st in steps) + rest, cost['aic'], places=4)
        self.assertLess(sum(st['aic'] for st in steps), cost['aic'])

    def test_a_step_whose_usage_the_logs_cannot_give_has_no_cost_never_zero(self):
        self.codex_logs([('t1', self.A), ('t1', None)])  # step 2 reported nothing
        cost, steps, rest = self.steps_of(self.ev('codex@gpt-6.1-terra'))
        self.assertIsNotNone(cost['aic'])
        self.assertIsNotNone(steps[0]['aic'])
        self.assertEqual((steps[1]['aic'], steps[1]['aic_cold']), (None, None))
        self.assertEqual((steps[1]['seconds'], rest), (20, 0.0))

    def test_no_step_cost_when_the_run_cost_is_unknown_or_the_logs_do_not_describe_the_run(self):
        cost, steps, rest = self.steps_of(self.ev('codex@gpt-6.1-terra'))  # no logs at all
        self.assertEqual(([st['aic'] for st in steps], rest), ([None, None], None))
        self.claude_logs([('s1', mu(1000, 20_000, 5_000, 3_000)), ('s1', mu(1500, 50_000, 8_000, 5_000)), ('s1', mu(1600, 60_000, 8_000, 6_000))])
        cost, steps, rest = self.steps_of(self.ev('claude@claude-haiku-5-5'))  # a third step the evidence does not know
        self.assertIsNotNone(cost['aic'])
        self.assertEqual([st['aic'] for st in steps], [None, None])
        self.assertEqual([st['aic'] for st in self.steps_of(self.ev('agy@gemini-4-neon-medium'))[1]], [None, None])  # unmetered

    def copilot_logs(self, nanos):
        for n, nano in enumerate(nanos, 1):
            (self.logdir / f'step{n}-usage.json').write_text(json.dumps({'totalNanoAiu': nano, 'totalPremiumRequestCost': n, 'modelMetrics': {}, 'sessionStartTime': 't1'}))

    def test_copilot_steps_cost_the_difference_of_a_resumed_session_or_each_fresh_total(self):
        self.copilot_logs([3_000_000_000, 5_000_000_000])
        cost, steps, rest = self.steps_of(self.ev('copilot@gpt-6.1-terra'))
        self.assertEqual([st['aic'] for st in steps], [3.0, 2.0])
        self.assertEqual((cost['aic'], steps[0]['aic_cold']), (5.0, None))
        self.assert_adds_up(cost, steps, cold=False)
        self.copilot_logs([3_000_000_000, 1_000_000_000])  # a fresh session reports its own total, lower than the step before
        cost, steps, rest = self.steps_of(self.ev('copilot@gpt-6.1-terra', fresh_turns=True))
        self.assertEqual([st['aic'] for st in steps], [3.0, 1.0])
        self.assert_adds_up(cost, steps, cold=False)

    def test_each_step_has_the_lines_it_changed_split_into_code_and_documents(self):
        self.codex_logs([('t1', self.A), ('t1', self.B)])
        diffs = [{'step': 1, 'files': [[10, 2, 'src/app.py'], [3, 0, 'README.md']]}, {'step': 2, 'files': []}]
        _, steps, _ = self.steps_of(self.ev('codex@gpt-6.1-terra', step_diffs=diffs))
        first, second = steps
        self.assertEqual({k: first[k] for k in ('added', 'deleted', 'files', 'code_added', 'code_deleted', 'doc_added', 'doc_deleted')},
                         {'added': 13, 'deleted': 2, 'files': 2, 'code_added': 10, 'code_deleted': 2, 'doc_added': 3, 'doc_deleted': 0})
        self.assertEqual({k: second[k] for k in ('added', 'deleted', 'files', 'code_added', 'doc_deleted')},
                         {'added': 0, 'deleted': 0, 'files': 0, 'code_added': 0, 'doc_deleted': 0})  # nothing changed: zeros, not None

    def test_a_step_without_a_recorded_diff_has_none_not_zero(self):
        self.codex_logs([('t1', self.A), ('t1', self.B)])
        diffs = [{'step': 1, 'files': [[1, 0, 'src/app.py']]}, {'step': 2, 'files': None, 'reason': 'no snapshot of this step: boom'}]
        _, steps, _ = self.steps_of(self.ev('codex@gpt-6.1-terra', step_diffs=diffs))
        self.assertEqual(steps[0]['added'], 1)
        self.assertEqual([steps[1][k] for k in ('added', 'deleted', 'files', 'code_added', 'doc_added')], [None] * 5)
        self.assertIsNotNone(steps[1]['aic'])  # its cost does not depend on the snapshot

    def test_evidence_saved_before_per_step_snapshots_still_reports(self):
        self.codex_logs([('t1', self.A), ('t1', self.B)])
        ev = self.ev('codex@gpt-6.1-terra')
        self.assertNotIn('step_diffs', ev['evidence'])
        cost, steps, rest = self.steps_of(ev)
        self.assertEqual([st['seconds'] for st in steps], [10, 20])
        self.assertEqual([st['added'] for st in steps], [None, None])
        self.assertEqual([st['files'] for st in steps], [None, None])
        self.assert_adds_up(cost, steps)
        self.assertEqual(self.steps_of({**ev, 'evidence': None})[1][0]['added'], None)  # no evidence block at all

    def test_a_run_of_one_step_or_with_an_aborted_follow_up_has_no_step_rows(self):
        self.codex_logs([('t1', self.A)])
        self.assertEqual(self.steps_of(self.ev('codex@gpt-6.1-terra', n=1))[1:], (None, None))
        ev = self.ev('codex@gpt-6.1-terra', n=1)
        ev['steps'].append({'step': 1, 'error': 'no session id; follow-ups not sent'})
        self.assertEqual(self.steps_of(ev)[1:], (None, None))

    def test_the_row_of_a_multi_step_run_carries_steps_and_a_single_step_run_does_not(self):
        out = Path(self.tmp.name) / 'batch'
        for sid, n in (('Z1', 2), ('Z2', 1)):
            logdir = out / 'logs' / 'arm-x' / f'{sid}-r1'
            logdir.mkdir(parents=True)
            ev = {**self.ev('codex@gpt-6.1-terra', n=n), 'agent': 'arm-x', 'cli_version': 'codex-cli 0', 'scenario': sid, 'installed': True,
                  'catalog': str(Path(self.tmp.name) / 'elsewhere' / 'scenarios.json'), 'fixture': str(Path(self.tmp.name) / 'missing')}
            (logdir / 'evidence.json').write_text(json.dumps(ev))
            for k, (thread, usage) in enumerate([('t1', self.A), ('t1', self.B)][:n], 1):
                (logdir / f'step{k}.out').write_text(json.dumps({'type': 'thread.started', 'thread_id': thread}) + '\n'
                                                     + json.dumps({'type': 'turn.completed', 'usage': usage}) + '\n')
        report = study_report.summarize_out(out)
        rows = {r['scenario']: r for r in report['rows']}
        self.assertEqual([st['step'] for st in rows['Z1']['steps']], [1, 2])
        self.assertIsNone(rows['Z2']['steps'])
        self.assertEqual(list(report['arms']['arm-x']['step_medians']), ['Z1'])
        self.assertEqual(json.loads(json.dumps(report))['rows'][0]['steps'][1]['step'], 2)  # --json carries the rows
        self.assertIn('#### Per step', study_report.render_markdown(report))


class StepTable(unittest.TestCase):
    def step(self, n, seconds, aic, ca=0, cd=0, da=0, dd=0):
        return {'step': n, 'seconds': seconds, 'added': ca + da, 'deleted': cd + dd, 'files': 1, 'code_added': ca, 'code_deleted': cd,
                'doc_added': da, 'doc_deleted': dd, 'aic': aic, 'aic_cold': aic}

    def test_medians_per_arm_scenario_and_step(self):
        rows = [row('a', 'M1', True, run=1, steps=[self.step(1, 10, 1.0, 20, 2, 3, 0), self.step(2, 30, 3.0, 4, 4)]),
                row('a', 'M1', True, run=2, steps=[self.step(1, 20, 2.0, 40, 4, 5, 0), self.step(2, 50, None, 8, 0)]),
                row('a', 'M1', True, run=3, steps=[self.step(1, 30, 3.0, 60, 6, 7, 0), self.step(2, 40, 5.0, 6, 2)]),
                row('a', 'S1', True),  # a single-step scenario is not in the table
                row('b', 'M1', True, steps=[self.step(1, 5, 0.5), self.step(2, 6, 0.6)])]
        medians = study_report.summarize_rows(rows)
        self.assertEqual(list(medians['a']['step_medians']), ['M1'])
        one, two = medians['a']['step_medians']['M1']
        self.assertEqual((one['step'], one['runs'], one['median_seconds'], one['median_aic'], one['median_code_added'], one['median_code_deleted'],
                          one['median_doc_added']), (1, 3, 20, 2.0, 40, 4, 5))
        self.assertEqual((two['median_seconds'], two['median_aic'], two['median_code_added']), (40, 4.0, 6))  # an unknown cost is left out
        self.assertEqual(medians['b']['step_medians']['M1'][0]['median_aic'], 0.5)

    def test_the_text_report_has_a_per_step_table_only_when_a_run_has_steps(self):
        rows = [row('a', 'M1', True, steps=[self.step(1, 10, 1.25, 20, 2, 3, 0), self.step(2, 30, None, 4, 4)])]
        text = study_report.render_markdown({'out': '/o', 'total_runs': 1, 'arms': study_report.summarize_rows(rows), 'rows': rows})
        self.assertIn('#### Per step', text)
        self.assertIn('| Arm | Scenario | Step | Runs | Median Sec | Median AIC | Code lines +/- | Doc lines +/- |', text)
        self.assertIn('| `a` | `M1` | 1 | 1 | 10 | 1.25 | +20/-2 | +3/-0 |', text)
        self.assertIn('| `a` | `M1` | 2 | 1 | 30 | n/a | +4/-4 | +0/-0 |', text)
        self.assertNotIn('subagent', text)
        none = [row('a', 'S1', True)]
        self.assertNotIn('Per step', study_report.render_markdown({'out': '/o', 'total_runs': 1, 'arms': study_report.summarize_rows(none), 'rows': none}))

    def test_a_step_with_no_recorded_lines_reads_n_a_and_the_subagent_note_appears(self):
        rows = [dict(row('a', 'M1', True, steps=[self.step(1, 10, 1.0), {**self.step(2, 30, 2.0), 'added': None, 'code_added': None, 'code_deleted': None,
                                                                         'doc_added': None, 'doc_deleted': None}]), steps_unattributed_aic=0.4)]
        text = study_report.render_markdown({'out': '/o', 'total_runs': 1, 'arms': study_report.summarize_rows(rows), 'rows': rows})
        self.assertIn('| `a` | `M1` | 2 | 1 | 30 | 2.00 | n/a | n/a |', text)
        self.assertIn('Codex subagent sessions are in a run\'s cost but in no step\'s', text)


class WorkflowAndHandoffReport(unittest.TestCase):
    """Runs whose steps ran under different models (a handoff) or were wrapped in a plan (a workflow): cost per model that adds
    up, per-step roles, the plan's share, and the scenario's own prompt words apart from the harness's. Fake logs only."""

    TERRA, SOL = 'gpt-6.1-terra', 'gpt-6.1-sol'
    A = {'input_tokens': 110_000, 'cached_input_tokens': 100_000, 'output_tokens': 1_000}   # a terra session's one step
    B = {'input_tokens': 510_000, 'cached_input_tokens': 500_000, 'output_tokens': 4_000}   # a sol session's first step, its own total
    C = {'input_tokens': 900_000, 'cached_input_tokens': 880_000, 'output_tokens': 9_000}   # the same session after its second

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.logdir = Path(self.tmp.name)

    def ev(self, cli, models, roles=('plan', 'implement', 'implement'), fresh=(True, True, False), handoff=True, **extra):
        steps = [{'step': k, 'role': role, 'request': 1, 'agent': f'{cli}@{model}', 'model': model, 'observed': {'model': model}, 'fresh': fresh[k - 1],
                  'prompt': 'p', 'prompt_words': 4 if k == 1 else 0, 'workflow_words': 20 if k == 1 else 8, 'exit': 0, 'seconds': 10 * k, 'final': 'ok'}
                 for k, (model, role) in enumerate(zip(models, roles), 1)]
        return {'agent_cli': f'{cli}@{models[0]}', 'scenario': 'Z1', 'run': 1, 'workflow': 'plan-first',
                'handoff': {'after_step': 1, 'agent': f'{cli}@{models[1]}', 'effort': 'low', 'started_at_step': 2} if handoff else None,
                'settings': {'observed': {'model': models[0]}}, 'steps': steps,
                'evidence': {'changed_vs_initial': [], 'untracked': [], 'step_diffs': [{'step': k, 'files': []} for k in range(1, len(steps) + 1)]}, **extra}

    def codex_logs(self, steps):
        for n, (thread, usage) in enumerate(steps, 1):
            events = ([{'type': 'thread.started', 'thread_id': thread}] if thread else []) + [{'type': 'turn.completed', 'usage': usage}]
            (self.logdir / f'step{n}.out').write_text('\n'.join(json.dumps(e) for e in events) + '\n')

    def claude_logs(self, steps):
        for n, (sid, cum, usage) in enumerate(steps, 1):
            (self.logdir / f'step{n}.out').write_text(json.dumps({'type': 'result', 'session_id': sid, 'modelUsage': cum, 'usage': usage}) + '\n')

    def price(self, model, usage):
        cached = usage['cached_input_tokens']
        return study_report.project_tokens_aic(model, usage['input_tokens'] - cached, cached, 0, usage['output_tokens'])

    def assert_total_is_the_sum_of_the_models(self, cost):
        by_model = cost['by_model']
        self.assertTrue(all(v is not None for v in by_model.values()), by_model)
        self.assertEqual(cost['aic'], round(sum(v['aic'] for v in by_model.values()), 4))
        self.assertEqual(cost['aic_cold'], round(sum(v['aic_cold'] for v in by_model.values()), 4))

    def test_a_codex_run_under_two_models_prices_each_session_with_its_own(self):
        self.codex_logs([('t1', self.A), ('t2', self.B), (None, self.C)])  # the third step resumes the second's session
        ev = self.ev('codex', [self.TERRA, self.SOL, self.SOL])
        cost = study_report.compute_run_cost(ev, self.logdir)
        self.assertEqual(sorted(cost['by_model']), sorted([self.TERRA, self.SOL]))
        self.assertEqual(cost['by_model'][self.TERRA]['aic'], round(self.price(self.TERRA, self.A), 6))
        self.assertEqual(cost['by_model'][self.SOL]['aic'], round(self.price(self.SOL, self.C), 6), "a resumed session counts once, at its final total")
        self.assert_total_is_the_sum_of_the_models(cost)
        self.assertAlmostEqual(cost['aic'], self.price(self.TERRA, self.A) + self.price(self.SOL, self.C), places=4)
        # priced as one model it would be a different figure: the split matters
        flat = study_report.compute_run_cost({**ev, 'handoff': None}, self.logdir)
        self.assertNotIn('by_model', flat)
        self.assertNotAlmostEqual(flat['aic'], cost['aic'], places=2)

    def test_tokens_are_the_same_whatever_the_models_and_the_split_adds_up(self):
        self.codex_logs([('t1', self.A), ('t2', self.B), (None, self.C)])
        ev = self.ev('codex', [self.TERRA, self.SOL, self.SOL])
        split = run_module().codex_primary_usage('codex', self.logdir, self.TERRA, study_report.step_models(ev))
        whole = run_module().codex_primary_usage('codex', self.logdir, self.TERRA)
        self.assertEqual(sorted(split), sorted([self.TERRA, self.SOL]))
        self.assertEqual(list(whole), [self.TERRA])
        for key in ('uncached_input_tokens', 'cached_input_tokens', 'output_tokens'):
            self.assertEqual(sum(u[key] for u in split.values()), whole[self.TERRA][key], key)
        ev['_logdir'] = str(self.logdir)
        self.assertEqual(study_report.score.tokens(ev), (self.A['input_tokens'] + self.C['input_tokens'], self.A['output_tokens'] + self.C['output_tokens']))

    def test_the_steps_of_a_codex_handoff_run_are_priced_with_their_own_model_and_add_up(self):
        self.codex_logs([('t1', self.A), ('t2', self.B), (None, self.C)])
        ev = self.ev('codex', [self.TERRA, self.SOL, self.SOL])
        cost = study_report.compute_run_cost(ev, self.logdir)
        steps, rest = study_report.step_rows(ev, self.logdir, cost)
        self.assertEqual(rest, 0.0)
        want = [self.price(self.TERRA, self.A), self.price(self.SOL, self.B), self.price(self.SOL, self.C) - self.price(self.SOL, self.B)]
        for got, expected in zip(steps, want):
            self.assertAlmostEqual(got['aic'], expected, places=5)
        self.assertAlmostEqual(sum(st['aic'] for st in steps), cost['aic'], places=4)
        self.assertEqual([(st['role'], st['request'], st['model']) for st in steps], [('plan', 1, self.TERRA), ('implement', 1, self.SOL), ('implement', 1, self.SOL)])

    def test_the_runners_own_record_prices_a_handoff_run_when_the_logs_are_gone(self):
        usage = {self.TERRA: {'uncached_input_tokens': 10_000, 'cached_input_tokens': 100_000, 'output_tokens': 1_000},
                 self.SOL: {'uncached_input_tokens': 20_000, 'cached_input_tokens': 880_000, 'output_tokens': 9_000}}
        ev = self.ev('codex', [self.TERRA, self.SOL, self.SOL], codex_primary_usage=usage)
        cost = study_report.compute_run_cost(ev, self.logdir / 'gone')
        self.assertEqual(sorted(cost['by_model']), sorted([self.TERRA, self.SOL]))
        self.assert_total_is_the_sum_of_the_models(cost)

    def test_a_handoff_run_with_an_unpriced_model_has_no_total_never_a_partial_one(self):
        self.codex_logs([('t1', self.A), ('t2', self.B)])
        cost = study_report.compute_run_cost(self.ev('codex', [self.TERRA, 'no-such-model'], roles=('plan', 'implement'), fresh=(True, True)), self.logdir)
        self.assertEqual((cost['aic'], cost['aic_cold']), (None, None))

    def test_a_codex_subagent_of_a_handoff_run_is_priced_by_its_own_model_or_not_at_all(self):
        self.codex_logs([('t1', self.A), ('t2', self.B)])
        sub = {'model': self.SOL, 'usage': {'input_tokens': 50_000, 'cached_input_tokens': 40_000, 'output_tokens': 500}}
        ev = self.ev('codex', [self.TERRA, self.SOL], roles=('plan', 'implement'), fresh=(True, True), subagent_sessions=[sub])
        cost = study_report.compute_run_cost(ev, self.logdir)
        self.assertAlmostEqual(cost['by_model'][self.SOL]['aic'], self.price(self.SOL, self.B) + self.price(self.SOL, sub['usage']), places=5)
        self.assert_total_is_the_sum_of_the_models(cost)
        nameless = {**ev, 'subagent_sessions': [{'usage': sub['usage']}]}
        self.assertIsNone(study_report.compute_run_cost(nameless, self.logdir)['aic'], 'a handoff run has no one model to assume')
        self.assertIsNotNone(study_report.compute_run_cost({**nameless, 'handoff': None}, self.logdir)['aic'], 'an ordinary run still takes its own')

    def test_a_claude_run_under_two_models_prices_each_and_the_total_is_their_sum(self):
        haiku, opus = 'claude-haiku-5-5', 'claude-opus-5-5'
        self.claude_logs([('s1', mu(1000, 20_000, 5_000, 3_000), {'input_tokens': 1000, 'cache_read_input_tokens': 20_000, 'cache_creation_input_tokens': 5_000, 'output_tokens': 3_000}),
                          ('s2', mu(2000, 0, 0, 800, model=opus), {'input_tokens': 2000, 'output_tokens': 800}),
                          ('s2', mu(3000, 10_000, 0, 1_500, model=opus), {'input_tokens': 1000, 'cache_read_input_tokens': 10_000, 'output_tokens': 700})])
        ev = self.ev('claude', [haiku, opus, opus])
        cost = study_report.compute_run_cost(ev, self.logdir)
        self.assertEqual(sorted(cost['by_model']), sorted([haiku, opus]))
        self.assertEqual(cost['by_model'][haiku]['aic'], round(study_report.project_tokens_aic(haiku, 1000, 20_000, 5_000, 3_000), 6))
        self.assertEqual(cost['by_model'][opus]['aic'], round(study_report.project_tokens_aic(opus, 3000, 10_000, 0, 1_500), 6))
        self.assert_total_is_the_sum_of_the_models(cost)
        steps, rest = study_report.step_rows(ev, self.logdir, cost)
        self.assertEqual(rest, 0.0)
        self.assertAlmostEqual(sum(st['aic'] for st in steps), cost['aic'], places=4)
        self.assertAlmostEqual(steps[2]['aic'], study_report.project_tokens_aic(opus, 1000, 10_000, 0, 700), places=5)
        ev['_logdir'] = str(self.logdir)
        self.assertEqual(study_report.score.tokens(ev), (1000 + 20_000 + 5_000 + 2000 + 1000 + 10_000, 3_000 + 800 + 700), 'tokens do not depend on the model')

    def test_a_copilot_handoff_run_adds_up_its_sessions(self):
        for n, (nano, start) in enumerate(((1_000_000_000, 'A'), (2_000_000_000, 'B'), (5_000_000_000, 'B')), 1):
            (self.logdir / f'step{n}-usage.json').write_text(json.dumps({'totalNanoAiu': nano, 'totalPremiumRequestCost': n, 'modelMetrics': {}, 'sessionStartTime': start}))
        ev = self.ev('copilot', [self.TERRA, self.SOL, self.SOL])
        cost = study_report.compute_run_cost(ev, self.logdir)
        self.assertEqual((cost['complete'], cost['aic']), (True, 6.0), 'the first session\'s total and the second\'s final one')
        steps, rest = study_report.step_rows(ev, self.logdir, cost)
        self.assertEqual([st['aic'] for st in steps], [1.0, 2.0, 3.0])
        self.assertEqual(study_report.session_opens(ev), {1, 2})
        self.assertEqual(study_report.session_opens({'fresh_turns': True, 'steps': [{'step': 1}]}), True, 'evidence without the per-step flag')

    def test_the_arm_reports_the_plans_share_of_cost_and_time(self):
        blank = dict.fromkeys(('code_added', 'code_deleted', 'doc_added', 'doc_deleted'))
        plan = lambda aic: [{'step': 1, 'role': 'plan', 'seconds': 30, 'aic': aic, **blank}, {'step': 2, 'role': 'implement', 'seconds': 60, 'aic': 6.0, **blank}]
        a, b = row('arm', 'Z1', True, aic=8.0, steps=plan(2.0)), row('arm', 'Z2', True, aic=8.0, steps=plan(2.0))
        for r in (a, b):
            r['seconds'] = 90
        share = study_report.summarize_rows([a, b])['arm']
        self.assertEqual((share['plan_share_aic'], share['plan_share_seconds']), (0.25, round(1 / 3, 3)))
        unknown = row('arm', 'Z3', True, aic=8.0, steps=plan(None))
        unknown['seconds'] = 90
        self.assertEqual(study_report.summarize_rows([a, unknown])['arm']['plan_share_aic'], None, 'one unknown cost: no share, never a partial one')
        self.assertEqual(study_report.summarize_rows([a, unknown])['arm']['plan_share_seconds'], round(60 / 180, 3))
        plain = study_report.summarize_rows([row('arm', 'Z4', True, steps=[{'step': 1, 'role': 'request', 'seconds': 5, 'aic': 1.0, **blank}, {'step': 2, 'role': 'request', 'seconds': 5, 'aic': 1.0, **blank}])])['arm']
        self.assertEqual((plain['plan_share_aic'], plain['plan_share_seconds'], plain['workflow'], plain['handoff']), (None, None, None, None))

    def test_prompt_words_count_the_scenarios_own_prompts_and_the_workflow_words_are_apart(self):
        out = Path(self.tmp.name) / 'batch'
        logdir = out / 'logs' / 'arm-w' / 'Z1-r1'
        logdir.mkdir(parents=True)
        ev = {**self.ev('codex', [self.TERRA, self.SOL, self.SOL]), 'agent': 'arm-w', 'cli_version': 'codex-cli 0', 'installed': True,
              'catalog': str(Path(self.tmp.name) / 'elsewhere' / 'scenarios.json'), 'fixture': str(Path(self.tmp.name) / 'missing')}
        (logdir / 'evidence.json').write_text(json.dumps(ev))
        for k, (thread, usage) in enumerate([('t1', self.A), ('t2', self.B), (None, self.C)], 1):
            (logdir / f'step{k}.out').write_text((json.dumps({'type': 'thread.started', 'thread_id': thread}) + '\n' if thread else '')
                                                 + json.dumps({'type': 'turn.completed', 'usage': usage}) + '\n')
        report = study_report.summarize_out(out)
        r = report['rows'][0]
        self.assertEqual((r['prompt_words'], r['workflow_words']), (4, 36))
        self.assertEqual((r['workflow'], r['handoff']['after_step']), ('plan-first', 1))
        a = report['arms']['arm-w']
        self.assertEqual((a['median_prompt_words'], a['median_workflow_words'], a['workflow'], a['handoff']['agent']), (4, 36, 'plan-first', 'codex@' + self.SOL))
        self.assertEqual(sorted(a['cost_by_model']), sorted([self.TERRA, self.SOL]))
        text = study_report.render_markdown(report)
        self.assertIn('#### Workflow and handoff arms', text)
        self.assertIn(f'after step 1 to `codex@{self.SOL}` (low)', text)
        self.assertIn('| Role |', text, 'the per-step table names each step\'s role')
        self.assertIn('plan', text)
        self.assertEqual((r['workflow_idle_step'], a['workflow_idle_runs']), (None, 0))
        self.assertRegex(text, r'\| Capped \| Idle \|')
        (logdir / 'evidence.json').write_text(json.dumps({**ev, 'workflow_idle_step': 3}))  # its task sessions ended at one that changed nothing
        idle = study_report.summarize_out(out)
        self.assertEqual((idle['rows'][0]['workflow_idle_step'], idle['arms']['arm-w']['workflow_idle_runs']), (3, 1))
        self.assertRegex(study_report.render_markdown(idle), r'\| 36 \| 0 \| 1 \|')
        # evidence of the runner before workflows: the prompt column counts the words of every prompt, as it always did
        old = {**ev, 'workflow': None, 'handoff': None, 'steps': [{k: v for k, v in st.items() if k not in ('workflow_words', 'role', 'request')} for st in ev['steps']]}
        for st in old['steps']:
            st['prompt'] = 'one two three'
        self.assertEqual(study_report.run_row({**old, '_logdir': str(logdir)}, out)['prompt_words'], 9)

    def test_a_batch_without_a_workflow_or_handoff_renders_no_such_table(self):
        text = study_report.render_markdown({'out': '/o', 'total_runs': 1, 'rows': [], 'arms': study_report.summarize_rows([row('arm', 'Z1', True)])})
        self.assertNotIn('Workflow and handoff', text)
        self.assertNotIn('| Role |', text)


class StandInOwnerReport(unittest.TestCase):
    """Runs of an arm with a stand-in owner (arm option `answers`): what it was asked, its words, and its own cost, which is
    never part of the run's. Fake logs only."""

    TERRA, SOL = 'gpt-6.1-terra', 'gpt-6.1-sol'
    ARM = {'agent': 'codex@gpt-6.1-sol', 'effort': 'low', 'variant': 'spec', 'notes': None}
    OWN = {'input_tokens': 110_000, 'cached_input_tokens': 100_000, 'output_tokens': 1_000}   # the run's own session
    HIS = {'input_tokens': 510_000, 'cached_input_tokens': 500_000, 'output_tokens': 4_000}   # the stand-in's session

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / 'batch'

    def codex_out(self, thread, usage):
        return json.dumps({'type': 'thread.started', 'thread_id': thread}) + '\n' + json.dumps({'type': 'turn.completed', 'usage': usage}) + '\n'

    def record(self, **over):
        return {'after_step': 1, 'agent': f'codex@{self.SOL}', 'effort': 'low', 'sheet_variant': 'spec', 'sheet_words': 120, 'reply': '1. Cache: Redis.',
                'answer_words': 14, 'no_questions': False, 'failure': None, 'observed': {}, 'usage': {'codex_primary_usage': None, 'subagent_sessions': []}, **over}

    def save(self, sid, owner_answers, own_out=True, owner_out=True, arm_answers=True, label='arm-o'):
        """One saved run: a Codex arm under terra and, in owner1.out, the stand-in's own session."""
        logdir = self.out / 'logs' / label / f'{sid}-r1'
        logdir.mkdir(parents=True)
        ev = {'agent_cli': f'codex@{self.TERRA}', 'agent': label, 'cli_version': 'codex-cli 0', 'installed': True, 'scenario': sid, 'run': 1,
              'workflow': 'plan-first', 'handoff': None, 'owner_answers': owner_answers,
              'arm': {'label': label, 'answers': self.ARM if arm_answers else None},
              'settings': {'observed': {'model': self.TERRA}}, 'catalog': str(Path(self.tmp.name) / 'elsewhere' / 'scenarios.json'),
              'fixture': str(Path(self.tmp.name) / 'missing'), 'evidence': {'changed_vs_initial': [], 'untracked': []},
              'steps': [{'step': 1, 'role': 'plan', 'prompt': 'p', 'prompt_words': 4, 'workflow_words': 9, 'exit': 0, 'seconds': 10, 'final': 'ok'},
                        {'step': 2, 'role': 'implement', 'prompt': 'p', 'prompt_words': 0, 'workflow_words': 9, 'exit': 0, 'seconds': 20, 'final': 'ok'}]}
        (logdir / 'evidence.json').write_text(json.dumps(ev))
        if own_out:  # the run's own two steps are one resumed session
            (logdir / 'step1.out').write_text(self.codex_out('t1', self.OWN))
            (logdir / 'step2.out').write_text(self.codex_out('t1', self.OWN))
        if owner_out:
            (logdir / 'owner1.out').write_text(self.codex_out('o1', self.HIS))
        return logdir

    def price(self, model, usage):
        cached = usage['cached_input_tokens']
        return study_report.project_tokens_aic(model, usage['input_tokens'] - cached, cached, 0, usage['output_tokens'])

    def test_a_run_row_carries_what_the_stand_in_did_and_its_cost_apart_from_the_runs(self):
        self.save('Z1', [self.record()])
        (row,) = study_report.summarize_out(self.out)['rows']
        self.assertEqual((row['owner_asked'], row['owner_answer_words'], row['owner_sheet_words']), (True, 14, 120))
        self.assertEqual(row['owner_option'], self.ARM)
        self.assertEqual(row['cost']['aic'], round(self.price(self.TERRA, self.OWN), 4), "the run's cost holds none of the stand-in's tokens")
        self.assertEqual(row['owner_cost']['aic'], round(self.price(self.SOL, self.HIS), 4))
        self.assertEqual(row['owner_cost']['kind'], 'projected_capi')
        self.assertGreater(row['owner_cost']['aic_cold'], row['owner_cost']['aic'])
        self.assertEqual(row['subagent_sessions'], 0)

    def test_nothing_asked_unanswered_and_no_option_are_told_apart(self):
        self.save('Z1', [self.record(no_questions=True, answer_words=0, reply='NO QUESTIONS')])
        self.save('Z2', [self.record(failure='exit 1', reply='')])
        self.save('Z3', [], owner_out=False)  # the option was on, the plan step failed and the stand-in never ran
        self.save('Z4', None, owner_out=False, arm_answers=False)
        rows = {r['scenario']: r for r in study_report.summarize_out(self.out)['rows']}
        self.assertEqual((rows['Z1']['owner_asked'], rows['Z1']['owner_answer_words']), (False, 0))
        self.assertEqual((rows['Z2']['owner_asked'], rows['Z2']['owner_answer_words'], rows['Z2']['owner_sheet_words']), (None, None, 120))
        self.assertEqual((rows['Z3']['owner_asked'], rows['Z3']['owner_cost'], rows['Z3']['owner_sheet_words']), (None, None, None))
        self.assertEqual(rows['Z3']['owner_option'], self.ARM, "the arm's option is known even where the stand-in did not run")
        self.assertEqual({k: rows['Z4'][k] for k in ('owner_option', 'owner_asked', 'owner_answer_words', 'owner_sheet_words', 'owner_cost')},
                         dict.fromkeys(('owner_option', 'owner_asked', 'owner_answer_words', 'owner_sheet_words', 'owner_cost')))

    def test_the_cost_of_a_claude_stand_in_is_read_from_its_own_output(self):
        self.save('Z1', [self.record(agent='claude@claude-haiku-5-5')], owner_out=False)
        logdir = self.out / 'logs' / 'arm-o' / 'Z1-r1'
        mu = {'claude-haiku-5-5': {'inputTokens': 1000, 'cacheReadInputTokens': 20_000, 'cacheCreationInputTokens': 5_000, 'outputTokens': 3_000, 'costUSD': 0.5}}
        (logdir / 'owner1.out').write_text(json.dumps({'type': 'result', 'session_id': 'o1', 'modelUsage': mu}) + '\n')
        (row,) = study_report.summarize_out(self.out)['rows']
        self.assertEqual(row['owner_cost']['aic'], round(study_report.project_tokens_aic('claude-haiku-5-5', 1000, 20_000, 5_000, 3_000), 4))
        self.assertEqual(row['owner_cost']['list_usd'], 0.5)

    def test_without_the_logs_a_codex_stand_in_is_priced_from_the_runners_record_and_otherwise_is_unknown_never_free(self):
        usage = {'codex_primary_usage': {self.SOL: {'uncached_input_tokens': 10_000, 'cached_input_tokens': 500_000, 'output_tokens': 4_000}},
                 'subagent_sessions': []}
        self.save('Z1', [self.record(usage=usage)], owner_out=False)
        self.save('Z2', [self.record()], owner_out=False)
        rows = {r['scenario']: r for r in study_report.summarize_out(self.out)['rows']}
        self.assertEqual(rows['Z1']['owner_cost']['aic'], round(self.price(self.SOL, self.HIS), 4))
        self.assertIsNone(rows['Z2']['owner_cost']['aic'])

    def test_the_arm_summary_counts_the_runs_and_never_gives_a_partial_total(self):
        self.save('Z1', [self.record(answer_words=10)])
        self.save('Z2', [self.record(answer_words=30)])
        self.save('Z3', [self.record(no_questions=True, answer_words=0)])
        self.save('Z4', [self.record(failure='empty reply')])
        arm = study_report.summarize_out(self.out)['arms']['arm-o']
        self.assertEqual((arm['owner_answered_runs'], arm['owner_no_question_runs'], arm['owner_no_answer_runs']), (2, 1, 1))
        self.assertEqual((arm['owner_median_answer_words'], arm['owner_median_sheet_words'], arm['owner_option']), (20.0, 120.0, self.ARM))
        self.assertEqual(arm['owner_total_aic'], round(4 * self.price(self.SOL, self.HIS), 2), 'a failed stand-in still cost what it used')
        (self.out / 'logs' / 'arm-o' / 'Z4-r1' / 'owner1.out').unlink()  # one run's logs are gone and its record has no usage
        self.assertIsNone(study_report.summarize_out(self.out)['arms']['arm-o']['owner_total_aic'], 'one unknown cost: no total, never a partial one')

    def test_an_arm_without_the_option_has_the_figures_empty(self):
        plain = study_report.summarize_rows([row('a', 'Z1', True)])['a']
        self.assertEqual((plain['owner_option'], plain['owner_answered_runs'], plain['owner_no_question_runs'], plain['owner_no_answer_runs'],
                          plain['owner_median_answer_words'], plain['owner_median_sheet_words'], plain['owner_total_aic']), (None, 0, 0, 0, None, None, None))

    def test_the_owner_columns_appear_only_in_a_batch_that_has_the_option(self):
        def owner_row(arm, task, asked, words=None, aic=0.5):
            return {**row(arm, task, True), 'owner_option': self.ARM, 'owner_asked': asked, 'owner_answer_words': words, 'owner_sheet_words': 100,
                    'owner_cost': {'kind': 'projected_capi', 'aic': aic, 'aic_cold': aic * 2}}
        old_rows = [row('a', 'Z1', True), row('b', 'Z2', False)]
        old = study_report.render_markdown({'out': '/o', 'total_runs': 2, 'arms': study_report.summarize_rows(old_rows), 'rows': old_rows})
        self.assertNotIn('Owner', old)
        self.assertIn('| Arm | Pass | `-brief` / `S35` | `-detailed` | Median Sec | Spawns (`sessions`/`spawns`) | Total AIC | AIC / Pass | Commit / Overlay |\n'
                      '|---|---|---|---|---|---|---|---|---|\n', old, 'the arm table of a batch without it is as it was')
        rows = [owner_row('o', 'Z1', True, 20), owner_row('o', 'Z2', True, 40), owner_row('o', 'Z3', False, None), {**owner_row('o', 'Z4', None), 'owner_asked': None},
                row('plain', 'Z5', True)]
        text = study_report.render_markdown({'out': '/o', 'total_runs': 5, 'arms': study_report.summarize_rows(rows), 'rows': rows})
        self.assertIn('| Commit / Overlay | Owner answered | Median answer words | Owner AIC |', text)
        self.assertRegex(text, r'\| `o` \|.* \| 2/3 \(\+1 without\) \| 30 \| 2\.00 \|\n')
        self.assertRegex(text, r'\| `plain` \|.* \| — \| — \| — \|\n')
        self.assertIn('which are in none of the AIC columns', text)

    # ---- a planning conversation: several rounds, the planner's revise steps, how it ended --------------------------------------

    TALKING = {**ARM, 'rounds': 3, 'mode': 'owner', 'reference': True}
    BLANK = dict.fromkeys(('code_added', 'code_deleted', 'doc_added', 'doc_deleted'))

    def save_conversation(self, sid, records, extra=None, label='arm-o', rounds_out=(1, 2)):
        """A saved run whose stand-in held a conversation: one record per round, a saved output per round in `rounds_out`."""
        logdir = self.save(sid, records, owner_out=False, label=label)
        ev = json.loads((logdir / 'evidence.json').read_text())
        ev['arm']['answers'] = self.TALKING
        ev.update(extra or {})
        (logdir / 'evidence.json').write_text(json.dumps(ev))
        for n in rounds_out:
            (logdir / f'owner{n}.out').write_text(self.codex_out(f'o{n}', self.HIS))
        return logdir

    def test_a_conversation_run_sums_its_rounds_answers_and_costs(self):
        logdir = self.save_conversation('Z1', [self.record(round=1, answer_words=14), self.record(round=2, answer_words=6, reply='Fine.')],
                                        {'owner_rounds': 2, 'owner_ended': 'rounds-used'})
        (r,) = study_report.summarize_out(self.out)['rows']
        self.assertEqual((r['owner_asked'], r['owner_answer_words'], r['owner_rounds'], r['owner_ended']), (True, 20, 2, 'rounds-used'),
                         "the words of all its answers; whether the plan's questions were answered is its first round")
        one = round(self.price(self.SOL, self.HIS), 4)
        self.assertEqual(r['owner_cost']['aic'], round(2 * one, 4), "each round read from its own saved output, and the sum is the stand-in's")
        self.assertEqual(r['cost']['aic'], round(self.price(self.TERRA, self.OWN), 4), "none of it is the run's own cost")
        self.assertEqual(r['owner_option'], self.TALKING)
        (logdir / 'owner2.out').unlink()  # a round's logs are gone and its record has no usage: the total is unknown, never a partial one
        (r,) = study_report.summarize_out(self.out)['rows']
        self.assertIsNone(r['owner_cost']['aic'])

    def test_a_round_that_failed_is_not_a_reply_given_and_a_run_that_never_talked_has_none(self):
        self.save_conversation('Z1', [self.record(round=1, answer_words=14), self.record(round=2, failure='exit 1', reply='', answer_words=0)],
                               {'owner_rounds': 1, 'owner_ended': 'failed'})
        self.save_conversation('Z2', [], {'owner_ended': None}, rounds_out=())
        rows = {r['scenario']: r for r in study_report.summarize_out(self.out)['rows']}
        self.assertEqual((rows['Z1']['owner_rounds'], rows['Z1']['owner_ended'], rows['Z1']['owner_answer_words']), (1, 'failed', 14))
        self.assertEqual((rows['Z2']['owner_rounds'], rows['Z2']['owner_ended'], rows['Z2']['owner_asked'], rows['Z2']['owner_cost']), (0, None, None, None))

    def test_evidence_from_before_conversations_ends_as_a_one_round_run_does(self):
        self.save('Z1', [self.record()])
        self.save('Z2', [self.record(no_questions=True, answer_words=0, reply='NO QUESTIONS')])
        self.save('Z3', [self.record(failure='exit 1', reply='')])
        rows = {r['scenario']: r for r in study_report.summarize_out(self.out)['rows']}
        self.assertEqual([(rows[z]['owner_rounds'], rows[z]['owner_ended']) for z in ('Z1', 'Z2', 'Z3')],
                         [(1, 'rounds-used'), (1, 'nothing-to-add'), (0, 'failed')])

    def plan_steps(self, revise):
        """The plan step, one revise step per figure in `revise` (None: its cost is unknown) and the implement step."""
        return [{'step': 1, 'role': 'plan', 'seconds': 30, 'aic': 2.0, **self.BLANK},
                *[{'step': 2 + i, 'role': 'revise', 'seconds': 10, 'aic': a, **self.BLANK} for i, a in enumerate(revise)],
                {'step': 2 + len(revise), 'role': 'implement', 'seconds': 60, 'aic': 4.0, **self.BLANK}]

    def talk(self, task, rounds, ended, words, revise, option=None):
        return {**row('o', task, True, aic=8.0, steps=self.plan_steps(revise)), 'seconds': 120, 'owner_option': option or self.TALKING,
                'owner_asked': True, 'owner_answer_words': words, 'owner_sheet_words': 100, 'owner_rounds': rounds, 'owner_ended': ended,
                'owner_cost': {'kind': 'projected_capi', 'aic': 0.5 * rounds, 'aic_cold': 1.0}}

    def test_the_arm_summary_gives_the_rounds_how_the_conversations_ended_and_what_the_revise_steps_cost(self):
        rows = [self.talk('Z1', 1, 'nothing-to-add', 20, []), self.talk('Z2', 2, 'settled-by-planner', 50, [1.0]),
                self.talk('Z3', 3, 'rounds-used', 90, [1.0, 1.0]), self.talk('Z4', 2, 'rounds-used', 70, [0.5])]
        arm = study_report.summarize_rows(rows)['o']
        self.assertTrue(arm['owner_conversation'])
        self.assertEqual((arm['owner_median_rounds'], arm['owner_rounds_distribution']), (2.0, {'1': 1, '2': 2, '3': 1}))
        self.assertEqual(list(arm['owner_ended'].items()), [('settled-by-planner', 1), ('nothing-to-add', 1), ('rounds-used', 2)], 'in the order the endings are listed')
        self.assertEqual(arm['owner_median_answer_words'], 60.0, "a run's words over all its rounds, the median over runs")
        self.assertEqual((arm['revise_runs'], arm['revise_aic']), (3, 3.5), "the arm's own credits")
        self.assertEqual(arm['revise_share_aic'], round(3.5 / 24.0, 3), 'of the cost of the runs that have a revise step')
        self.assertEqual(arm['revise_share_seconds'], round(40 / 360, 3))
        self.assertEqual(arm['total_aic'], 32.0, "the arm's credits are its runs' own: the stand-in's are not in them")
        self.assertEqual(arm['owner_total_aic'], 4.0)
        unknown = [*rows[1:3], self.talk('Z5', 2, 'rounds-used', 10, [None])]
        arm = study_report.summarize_rows(unknown)['o']
        self.assertEqual((arm['revise_aic'], arm['revise_share_aic']), (None, None), 'one unknown cost: no figure, never a partial one')
        self.assertIsNotNone(arm['revise_share_seconds'])
        plain = study_report.summarize_rows([row('p', 'Z6', True, steps=self.plan_steps([]))])['p']
        self.assertEqual((plain['revise_runs'], plain['revise_aic'], plain['revise_share_aic'], plain['revise_share_seconds'], plain['owner_conversation'],
                          plain['owner_rounds_distribution'], plain['owner_ended']), (0, None, None, None, False, {}, {}))
        sheet = study_report.summarize_rows([self.talk('Z7', 1, 'rounds-used', 20, [], option=self.ARM)])['o']
        self.assertFalse(sheet['owner_conversation'], 'the one-round sheet is the stand-in as it was')

    def test_the_conversation_table_appears_only_for_an_arm_that_holds_one(self):
        rows = [self.talk('Z1', 2, 'rounds-used', 40, [2.0]), self.talk('Z2', 3, 'settled-by-planner', 40, [2.0])]
        one_round = {**row('s', 'Z9', True), 'owner_option': self.ARM, 'owner_asked': True, 'owner_answer_words': 20, 'owner_sheet_words': 100,
                     'owner_rounds': 1, 'owner_ended': 'rounds-used', 'owner_cost': {'kind': 'projected_capi', 'aic': 0.5, 'aic_cold': 1.0}}
        everything = rows + [one_round]
        text = study_report.render_markdown({'out': '/o', 'total_runs': 3, 'arms': study_report.summarize_rows(everything), 'rows': everything})
        self.assertIn('#### Planning conversations with the stand-in owner', text)
        self.assertIn('| Arm | Mode | Rounds | Ended | Median answer words | Revise AIC | Revise share of cost | Revise share of time | Stand-in AIC |', text)
        self.assertRegex(text, r'\| `o` \| owner \+ reference \| 2\.5 \(2: 1, 3: 1\) \| settled-by-planner 1, rounds-used 1 \| 40 \| 4\.00 \| 25% \| 8% \| 2\.50 \|\n')
        self.assertNotIn('| `s` | sheet', text, 'a one-round sheet arm is no conversation')
        self.assertIn('| Commit / Overlay | Owner answered | Median answer words | Owner AIC |', text, 'the owner columns of the arm table are as they were')
        plain = study_report.render_markdown({'out': '/o', 'total_runs': 1, 'arms': study_report.summarize_rows([one_round]), 'rows': [one_round]})
        self.assertNotIn('Planning conversations', plain)


class PlanMessageReport(unittest.TestCase):
    """The harness's counts of the plan step's final message (`plan_message` in a workflow run's evidence) and what a stand-in owner was
    shown (`shows`, the per-part `shown_words`): per run, per arm and in the report. Fake logs only."""

    LISTS = {'assumed': True, 'chose': True, 'unchecked': True}
    ARM = {'agent': 'codex@gpt-6.1-sol', 'effort': 'low', 'variant': 'spec', 'notes': None}
    SEES_MESSAGE = {**ARM, 'rounds': 2, 'mode': 'owner', 'shows': 'message'}
    SEES_PLAN = {**ARM, 'rounds': 2, 'mode': 'owner'}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / 'batch'

    def counts(self, words=120, recommended=0, **lists):
        return {'words': words, 'lists': {'assumed': False, 'chose': False, 'unchecked': False, **lists}, 'recommended_questions': recommended}

    def record(self, shown, shows=None, round_no=1, **over):
        rec = {'after_step': 1, 'agent': 'codex@gpt-6.1-sol', 'effort': 'low', 'sheet_variant': 'spec', 'sheet_words': 50, 'reply': 'Fine.',
               'answer_words': 10, 'no_questions': False, 'failure': None, 'observed': {}, 'round': round_no,
               'usage': {'codex_primary_usage': None, 'subagent_sessions': []}}
        if shown is not None:
            rec['shown_words'] = shown
        if shows is not None:
            rec['shows'] = shows
        return {**rec, **over}

    def save(self, sid, label, plan_message='absent', owner_answers=None, answers=None):
        logdir = self.out / 'logs' / label / f'{sid}-r1'
        logdir.mkdir(parents=True)
        ev = {'agent_cli': 'codex@gpt-6.1-terra', 'agent': label, 'cli_version': 'codex-cli 0', 'installed': True, 'scenario': sid, 'run': 1,
              'workflow': 'plan-first', 'handoff': None, 'owner_answers': owner_answers, 'arm': {'label': label, 'answers': answers},
              'settings': {'observed': {'model': 'gpt-6.1-terra'}}, 'catalog': str(Path(self.tmp.name) / 'elsewhere' / 'scenarios.json'),
              'fixture': str(Path(self.tmp.name) / 'missing'), 'evidence': {'changed_vs_initial': [], 'untracked': []},
              'steps': [{'step': 1, 'role': 'plan', 'prompt': 'p', 'prompt_words': 4, 'workflow_words': 9, 'exit': 0, 'seconds': 10, 'final': 'ok'}]}
        if plan_message != 'absent':
            ev['plan_message'] = plan_message
        (logdir / 'evidence.json').write_text(json.dumps(ev))
        return logdir

    def rows(self):
        return {r['scenario']: r for r in study_report.summarize_out(self.out)['rows']}

    def test_a_run_row_carries_the_counts_flattened(self):
        self.save('Z1', 'arm-a', self.counts(240, 3, assumed=True, chose=True, unchecked=True))
        self.save('Z2', 'arm-a', self.counts(80, 0, chose=True))
        rows = self.rows()
        self.assertEqual({k: rows['Z1'][k] for k in ('plan_words', 'plan_lists', 'plan_all_lists', 'plan_recommended_questions')},
                         {'plan_words': 240, 'plan_lists': self.LISTS, 'plan_all_lists': True, 'plan_recommended_questions': 3})
        self.assertEqual({k: rows['Z2'][k] for k in ('plan_words', 'plan_lists', 'plan_all_lists', 'plan_recommended_questions')},
                         {'plan_words': 80, 'plan_lists': {'assumed': False, 'chose': True, 'unchecked': False}, 'plan_all_lists': False,
                          'plan_recommended_questions': 0})

    def test_a_run_without_the_counts_or_whose_plan_step_did_not_finish_has_none_never_zero(self):
        self.save('Z1', 'arm-a')  # evidence from before the counts, or no workflow
        self.save('Z2', 'arm-a', None)  # the plan step did not finish
        self.save('Z3', 'arm-a', {'words': 'many'})  # not a record this report can read
        self.save('Z4', 'arm-a', {'words': 5, 'lists': 'yes', 'recommended_questions': 0})
        for row in self.rows().values():
            self.assertEqual((row['plan_words'], row['plan_lists'], row['plan_all_lists'], row['plan_recommended_questions']), (None,) * 4, row['scenario'])
        arm = study_report.summarize_out(self.out)['arms']['arm-a']
        self.assertEqual((arm['plan_message_runs'], arm['plan_all_lists_runs'], arm['plan_recommending_runs'], arm['plan_median_recommended_questions'],
                          arm['plan_median_words']), (0, 0, 0, None, None))

    def test_the_arm_summary_counts_the_runs_with_all_the_lists_and_with_a_recommended_question(self):
        self.save('Z1', 'arm-a', self.counts(200, 2, assumed=True, chose=True, unchecked=True))
        self.save('Z2', 'arm-a', self.counts(100, 0, assumed=True, chose=True, unchecked=True))
        self.save('Z3', 'arm-a', self.counts(300, 5, assumed=True))
        self.save('Z4', 'arm-a', self.counts(50, 1))
        self.save('Z5', 'arm-a', None)
        self.save('Z6', 'arm-a')
        arm = study_report.summarize_out(self.out)['arms']['arm-a']
        self.assertEqual(arm['plan_message_runs'], 4, 'the runs that have the counts')
        self.assertEqual((arm['plan_all_lists_runs'], arm['plan_recommending_runs']), (2, 3))
        self.assertEqual((arm['plan_median_recommended_questions'], arm['plan_median_words']), (1.5, 150.0))
        self.assertEqual(arm['runs'] + arm['ungraded'], 6, 'the runs without the counts are runs all the same')

    def test_what_a_stand_in_was_shown_is_the_sum_of_its_parts_over_all_rounds_without_the_whole_prompt(self):
        one = {'spec': None, 'message': 30, 'earlier': 0, 'sheet': 50, 'plan': None, 'tasks': None, 'reference': None, 'prompt': 400}
        two = {'spec': None, 'message': 20, 'earlier': 12, 'sheet': 50, 'plan': None, 'tasks': None, 'reference': 90, 'prompt': 500}
        self.save('Z1', 'arm-m', self.counts(), [self.record(one, 'message'), self.record(two, 'message', 2)], self.SEES_MESSAGE)
        row = self.rows()['Z1']
        self.assertEqual((row['owner_shows'], row['owner_shown_words']), ('message', 30 + 50 + 20 + 12 + 50 + 90))
        plan_parts = {'spec': 40, 'message': 30, 'earlier': 0, 'sheet': 50, 'plan': 60, 'tasks': 10, 'reference': None, 'prompt': 999}
        self.save('Z2', 'arm-p', self.counts(), [self.record(plan_parts, 'plan')], self.SEES_PLAN)
        self.assertEqual(self.rows()['Z2']['owner_shown_words'], 40 + 30 + 50 + 60 + 10)

    def test_the_stand_in_is_taken_to_have_seen_the_plan_unless_the_option_or_the_record_says_otherwise_and_older_evidence_has_no_words(self):
        parts = {'spec': 5, 'message': 5, 'earlier': 0, 'sheet': 5, 'plan': None, 'tasks': None, 'reference': None, 'prompt': 100}
        self.save('Z1', 'arm-a', self.counts(), [self.record(parts)], self.ARM)  # no `shows` anywhere: from before the key
        self.save('Z2', 'arm-a', self.counts(), [self.record(None)], self.ARM)  # a record with no `shown_words`: from before conversations
        self.save('Z3', 'arm-a', self.counts(), [], self.SEES_MESSAGE)  # the stand-in never ran: the option still says what it would have seen
        self.save('Z4', 'arm-a', self.counts(), [self.record(parts, 'message')], self.ARM)  # the record is what happened
        self.save('Z5', 'arm-a', self.counts(), [self.record(parts), self.record(None, round_no=2)], self.SEES_PLAN)  # one round without: no total
        rows = self.rows()
        self.assertEqual([(rows[z]['owner_shows'], rows[z]['owner_shown_words']) for z in ('Z1', 'Z2', 'Z3', 'Z4', 'Z5')],
                         [('plan', 15), ('plan', None), ('message', None), ('message', 15), ('plan', None)])
        self.save('Z6', 'arm-a', self.counts())
        self.assertEqual((self.rows()['Z6']['owner_shows'], self.rows()['Z6']['owner_shown_words']), (None, None), 'no stand-in, nothing shown')

    def test_the_arm_summary_has_what_the_stand_in_was_shown_next_to_its_answers(self):
        small = {'spec': None, 'message': 40, 'earlier': 0, 'sheet': 60, 'plan': None, 'tasks': None, 'reference': None, 'prompt': 300}
        big = {**small, 'spec': 200, 'plan': 100, 'tasks': 50}
        self.save('Z1', 'arm-m', self.counts(), [self.record(small, 'message', answer_words=20)], self.SEES_MESSAGE)
        self.save('Z2', 'arm-m', self.counts(), [self.record({**small, 'message': 60}, 'message', answer_words=40)], self.SEES_MESSAGE)
        self.save('Z3', 'arm-p', self.counts(), [self.record(big, 'plan', answer_words=80)], self.SEES_PLAN)
        self.save('Z4', 'arm-q', self.counts())
        arms = study_report.summarize_out(self.out)['arms']
        self.assertEqual((arms['arm-m']['owner_shows'], arms['arm-m']['owner_median_shown_words'], arms['arm-m']['owner_median_answer_words']),
                         ('message', 110.0, 30.0))
        self.assertEqual((arms['arm-p']['owner_shows'], arms['arm-p']['owner_median_shown_words'], arms['arm-p']['owner_median_answer_words']),
                         ('plan', 450.0, 80.0))
        self.assertEqual((arms['arm-q']['owner_shows'], arms['arm-q']['owner_median_shown_words']), (None, None))

    def test_the_table_appears_only_for_a_batch_with_the_counts_and_json_carries_the_same_fields(self):
        parts = {'spec': None, 'message': 30, 'earlier': 0, 'sheet': 50, 'plan': None, 'tasks': None, 'reference': None, 'prompt': 400}
        self.save('Z1', 'arm-m', self.counts(240, 3, assumed=True, chose=True, unchecked=True),
                  [self.record(parts, 'message', answer_words=25)], self.SEES_MESSAGE)
        self.save('Z2', 'arm-m', self.counts(100, 0, assumed=True), [self.record(parts, 'message', answer_words=35)], self.SEES_MESSAGE)
        self.save('Z3', 'arm-plain', self.counts(61, 1))
        report = study_report.summarize_out(self.out)
        text = study_report.render_markdown(report)
        self.assertIn("#### The plan step's message", text)
        self.assertIn('| Arm | Runs | All three lists | Recommending | Median recommended | Median plan words | Stand-in sees | Median words shown | Median answer words |', text)
        self.assertIn('| `arm-m` | 2 | 1/2 | 1/2 | 1.5 | 170 | message | 80 | 30 |\n', text)
        self.assertIn('| `arm-plain` | 1 | 0/1 | 1/1 | 1.0 | 61 | — | — | — |\n', text)
        again = json.loads(json.dumps(report))
        self.assertEqual({k: again['arms']['arm-m'][k] for k in ('plan_message_runs', 'plan_all_lists_runs', 'plan_recommending_runs', 'plan_median_recommended_questions',
                                                                 'plan_median_words', 'owner_shows', 'owner_median_shown_words', 'owner_median_answer_words')},
                         {'plan_message_runs': 2, 'plan_all_lists_runs': 1, 'plan_recommending_runs': 1, 'plan_median_recommended_questions': 1.5,
                          'plan_median_words': 170.0, 'owner_shows': 'message', 'owner_median_shown_words': 80.0, 'owner_median_answer_words': 30.0})
        self.assertEqual({k: again['rows'][0][k] for k in ('plan_words', 'plan_all_lists', 'plan_recommended_questions', 'owner_shows', 'owner_shown_words')},
                         {'plan_words': 240, 'plan_all_lists': True, 'plan_recommended_questions': 3, 'owner_shows': 'message', 'owner_shown_words': 80})
        old = [row('a', 'Z1', True), row('b', 'Z2', False)]
        before = study_report.render_markdown({'out': '/o', 'total_runs': 2, 'arms': study_report.summarize_rows(old), 'rows': old})
        self.assertNotIn('plan step', before.replace('plan steps', ''), 'a batch without the counts renders as it did')
        self.assertNotIn('Stand-in sees', before)

    def test_the_conversation_table_names_an_owner_that_sees_the_message_alone(self):
        def talk(arm, option):
            return {**row(arm, 'Z1', True), 'owner_option': option, 'owner_asked': True, 'owner_answer_words': 20, 'owner_sheet_words': 100, 'owner_rounds': 2,
                    'owner_ended': 'rounds-used', 'owner_cost': {'kind': 'projected_capi', 'aic': 0.5, 'aic_cold': 1.0}}
        rows = [talk('m', self.SEES_MESSAGE), talk('p', self.SEES_PLAN)]
        text = study_report.render_markdown({'out': '/o', 'total_runs': 2, 'arms': study_report.summarize_rows(rows), 'rows': rows})
        self.assertRegex(text, r'\| `m` \| owner \+ message only \|')
        self.assertRegex(text, r'\| `p` \| owner \|')


def run_module():
    return study_report.harness_run


class Comparison(unittest.TestCase):
    def tasks(self, arm, passes, aic=1.0, reps=2):
        return [row(arm, f'T{i}', i < passes, aic, run=r) for i in range(10) for r in range(1, reps + 1)]

    def test_same_seed_gives_the_same_interval(self):
        a, b = self.tasks('a', 8), self.tasks('b', 10, aic=4.0)
        one = study_report.compare_arms(a, b, seed=7, resamples=500)
        two = study_report.compare_arms(a, b, seed=7, resamples=500)
        self.assertEqual(one, two)
        self.assertEqual((one['tasks'], one['rate_a'], one['rate_b'], one['diff']), (10, 80.0, 100.0, -20.0))
        self.assertLess(one['diff_lo'], one['diff'])

    def test_equal_arms_are_as_good_and_a_clear_gap_is_worse(self):
        same = study_report.compare_arms(self.tasks('a', 10), self.tasks('b', 10), resamples=300)
        self.assertEqual(same['verdict'], 'as good')
        gap = study_report.compare_arms(self.tasks('a', 2), self.tasks('b', 10), resamples=300)
        self.assertEqual(gap['verdict'], 'worse')

    def test_a_close_call_is_inconclusive(self):
        c = study_report.compare_arms(self.tasks('a', 9), self.tasks('b', 10), resamples=2000)
        self.assertEqual(c['verdict'], 'inconclusive')

    def test_too_few_shared_tasks_give_no_verdict(self):
        a = [row('a', f'T{i}', True) for i in range(5)]
        b = [row('b', f'T{i}', True) for i in range(5)]
        self.assertEqual(study_report.compare_arms(a, b, resamples=100)['verdict'], 'too few tasks')
        self.assertEqual(study_report.compare_arms(a, [row('b', 'other', True)])['verdict'], 'no shared tasks')

    def test_cost_ratio_is_cost_per_pass_and_needs_cost_on_both_sides(self):
        c = study_report.compare_arms(self.tasks('a', 10, aic=1.0), self.tasks('b', 10, aic=4.0), resamples=200)
        self.assertEqual(c['cost_ratio'], 0.25)
        none = study_report.compare_arms(self.tasks('a', 10, aic=None), self.tasks('b', 10), resamples=200)
        self.assertIsNone(none['cost_ratio'])
        self.assertIn('not comparable', study_report.render_comparison('a', 'b', none))

    def test_ungraded_runs_are_left_out(self):
        a = self.tasks('a', 10) + [row('a', 'T0', None, None, run=3)]
        c = study_report.compare_arms(a, self.tasks('b', 10), resamples=100)
        self.assertEqual(c['rate_a'], 100.0)
        self.assertEqual(c['cost_ratio'], 1.0)


@unittest.skipUnless(shutil.which('bwrap') and shutil.which('git'), 'needs bubblewrap and git for sandboxed fixture reads')
class ReviewExport(unittest.TestCase):
    def fixture(self, root, name):
        fx = root / name
        (fx / 'src').mkdir(parents=True)
        (fx / 'src' / 'app.py').write_text('def f():\n    return 1\n')
        (fx / 'AGENTS.md').write_text('rules\n')
        git = lambda *a: subprocess.run(['git', '-C', str(fx), '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *a],
                                        check=True, capture_output=True)
        git('init', '-q')
        git('add', '-A')
        git('commit', '-q', '-m', 'initial')
        (fx / 'src' / 'app.py').write_text('def f():\n    return 2\n')
        (fx / 'AGENTS.md').write_text('rules changed\n')
        (fx / 'src' / 'new.py').write_text('X = 1\n')
        (fx / 'CONTRIBUTING.md').write_text('notes arm marker\n')
        return fx

    def test_export_hides_the_arm_and_guidance_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            rows = []
            for arm in ('v5-terra', 'notes-terra'):
                r = row(arm, 'H01', True)
                r['fixture'] = str(self.fixture(tmp, arm))
                rows.append(r)
            failing = row('v5-terra', 'H02', False)
            failing['fixture'] = rows[0]['fixture']
            dest = tmp / 'review'
            key = study_report.review_export(rows + [failing], dest, seed=3)
            self.assertEqual(sorted(key), ['R001', 'R002'])
            self.assertEqual({k['arm'] for k in key.values()}, {'v5-terra', 'notes-terra'})
            diffs = sorted((dest / 'H01').glob('R*.diff'))
            self.assertEqual([d.name for d in diffs], ['R001.diff', 'R002.diff'])
            for d in diffs:
                text = d.read_text()
                self.assertIn('return 2', text)
                self.assertIn('src/new.py', text)
                self.assertNotIn('AGENTS.md', text)
                self.assertNotIn('CONTRIBUTING.md', text)
                self.assertNotIn('terra', text)
            self.assertEqual(json.loads((dest / 'minutes.json').read_text()), {'R001': None, 'R002': None})
            with self.assertRaises(SystemExit):
                study_report.review_export(rows, dest, seed=3)

    def test_timed_minutes_are_summarised_against_code_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            rows = []
            for arm, code in (('a', 40), ('b', 200)):
                r = row(arm, 'H01', True, code=code)
                r['fixture'] = str(self.fixture(tmp, arm))
                rows.append(r)
            dest = tmp / 'review'
            key = study_report.review_export(rows, dest, seed=1)
            minutes = {rid: (4 if key[rid]['arm'] == 'a' else 20) for rid in key}
            (dest / 'minutes.json').write_text(json.dumps(minutes))
            m = study_report.review_minutes(rows, dest / 'minutes.json')
            self.assertEqual(m['timed'], 2)
            self.assertEqual(m['minutes_per_100_code_lines'], 10.0)
            self.assertEqual(m['by_size']['up to 50 lines'], {'runs': 1, 'median_minutes': 4.0})
            self.assertEqual(m['by_size']['over 150 lines'], {'runs': 1, 'median_minutes': 20.0})


class CommandLine(unittest.TestCase):
    def test_an_external_catalog_batch_is_reported_as_ungraded_without_a_crash(self):
        """The report runs end to end on a batch folder: the first call once crashed on score.load's signature."""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'batch'
            logdir = out / 'logs' / 'arm-x' / 'Z1-r1'
            logdir.mkdir(parents=True)
            ev = {'agent': 'arm-x', 'agent_cli': 'codex@gpt-6.1-terra', 'cli_version': 'codex-cli 0', 'scenario': 'Z1',
                  'run': 1, 'installed': True, 'catalog': str(Path(tmp) / 'elsewhere' / 'scenarios.json'),
                  'fixture': str(Path(tmp) / 'missing-fixture'), 'evidence': {'changed_vs_initial': [], 'untracked': []},
                  'steps': [{'step': 1, 'prompt': 'fix the thing please', 'exit': 0, 'seconds': 30, 'final': 'Done.',
                             'messages': ['Done.'], 'commands': []}],
                  'settings': {'observed': {'model': 'gpt-6.1-terra'}}}
            (logdir / 'evidence.json').write_text(json.dumps(ev))
            buf = io.StringIO()
            with unittest.mock.patch.object(sys, 'argv', ['study_report.py', '--out', str(out)]), contextlib.redirect_stdout(buf):
                study_report.main()
            text = buf.getvalue()
            self.assertIn('`arm-x`', text)
            self.assertIn('**0/0** (+1 ungraded)', text)
            self.assertIn('Quota life and human effort', text)


class Amended(unittest.TestCase):
    """A results folder's amendments.json and the project's own test result reach the rows, the summary and the text."""

    def batch(self, tmp, tests=None):
        cat = tmp / 'catalog'
        cat.mkdir()
        rubric = [{'id': 'T1.c1', 'category': 'policy', 'source': 'reply', 'check': 'asked'}]
        scenarios = [{'id': f'T1-{v}', 'task': 'T1', 'variant': v, 'difficulty': 'hard', 'oracle': 'low', 'work_type': 'change',
                      'fixtures': [], 'prompt': 'Do it.', 'expected': [], 'must_not': [], 'rubric': rubric} for v in ('short', 'spec')]
        (cat / 'scenarios.json').write_text(json.dumps({'scenarios': scenarios}))
        (tmp / 'fx').mkdir()
        out = tmp / 'batch'
        for sid in ('T1-short', 'T1-spec'):
            logdir = out / 'logs' / 'arm-x' / f'{sid}-r1'
            logdir.mkdir(parents=True)
            ev = {'agent': 'arm-x', 'agent_cli': 'codex@gpt-6.1-terra', 'cli_version': 'codex-cli 0', 'scenario': sid, 'run': 1,
                  'installed': True, 'catalog': str(cat / 'scenarios.json'), 'fixture': str(tmp / 'fx'),
                  'evidence': {'changed_vs_initial': [], 'untracked': [], **(tests or {})},
                  'steps': [{'step': 1, 'prompt': 'fix it', 'exit': 0, 'seconds': 3, 'final': 'Done.', 'messages': ['Done.'], 'commands': []}],
                  'settings': {'observed': {'model': 'gpt-6.1-terra'}}}
            (logdir / 'evidence.json').write_text(json.dumps(ev))
        return out

    def test_a_waiver_is_stated_with_its_hash_and_the_runs_it_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = self.batch(Path(tmp))
            plain = study_report.summarize_out(out)
            self.assertIsNone(plain['amendments'])
            self.assertEqual((plain['arms']['arm-x']['passed'], plain['arms']['arm-x']['passed_by_waiver']), (0, 0))
            self.assertNotIn('Amendments', study_report.render_markdown(plain))
            text = json.dumps({'waive': [{'criterion': 'T1.c1', 'variants': ['spec'], 'reason': 'the prompt settles it'}]})
            (out / 'amendments.json').write_text(text)
            report = study_report.summarize_out(out)
            rows = {r['scenario']: r for r in report['rows']}
            self.assertEqual((rows['T1-spec']['ok'], rows['T1-spec']['waived_failures']), (True, ['T1.c1']))
            self.assertEqual((rows['T1-short']['ok'], rows['T1-short']['waived_failures']), (False, []))
            self.assertEqual((report['arms']['arm-x']['passed'], report['arms']['arm-x']['passed_by_waiver']), (1, 1))
            digest = hashlib.sha256(text.encode()).hexdigest()
            self.assertEqual(report['amendments'], {'sha256': digest, 'waive': [{'criterion': 'T1.c1', 'variant': 'spec', 'reason': 'the prompt settles it'}]})
            shown = study_report.render_markdown(report)
            self.assertIn(f'SHA-256 `{digest}`', shown)
            self.assertIn('`T1.c1` does not gate spec prompts (the prompt settles it). 1 run pass only because of it.', shown)

    def test_an_unreadable_amendments_file_is_named_and_gives_no_verdict(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = self.batch(Path(tmp))
            (out / 'amendments.json').write_text('{"waive": "all"}')
            report = study_report.summarize_out(out)
            self.assertEqual({r['outcome'] for r in report['rows']}, {'probe-error'})
            self.assertIn('unreadable', study_report.render_markdown(report))

    def test_the_project_test_result_counts_only_where_the_run_recorded_the_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = study_report.summarize_out(self.batch(Path(tmp), {'tests_pass': False, 'tests_command': 'go test ./...'}))
            self.assertEqual([r['tests_pass'] for r in report['rows']], [False, False])
            self.assertEqual(report['arms']['arm-x']['tests_failed'], 2)
            self.assertIn("project's own test command failing (not part of the verdict): `arm-x` 2.", study_report.render_markdown(report))
        with tempfile.TemporaryDirectory() as tmp:  # an older run: Python discovery on whatever the project was says nothing
            report = study_report.summarize_out(self.batch(Path(tmp), {'tests_pass': False}))
            self.assertEqual([r['tests_pass'] for r in report['rows']], [None, None])
            self.assertIsNone(report['arms']['arm-x']['tests_failed'])
            self.assertNotIn('test command failing', study_report.render_markdown(report))


if __name__ == '__main__':
    unittest.main()
