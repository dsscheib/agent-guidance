#!/usr/bin/env python3
"""Tests for run.py's plans, arms, schedule, evidence fields, turn gap, fresh sessions, watchdog, step limit and Codex network (repository-only).

  python3 maintainer/harness/test_run_plan.py

Nothing here starts a real agent: a fake CLI (a shell or Python script) stands in for it, and tests that run
the sandbox need bubblewrap and are skipped without it.
"""
import contextlib, errno, hashlib, io, json, os, re, shlex, shutil, stat, subprocess, sys, tempfile, threading, time, unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import run  # noqa: E402
import run_scenario  # noqa: E402
import score  # noqa: E402

HAS_BWRAP = bool(shutil.which('bwrap'))
REAL_HOME = run.real_home  # EndToEnd replaces run.real_home with a fake home; a dry run inside the sandbox needs the one sandbox.sh mounts over
needs_bwrap = unittest.skipUnless(HAS_BWRAP, 'bubblewrap is not installed')


def has_release(ref):
    return subprocess.run(['git', '-C', str(run.REPO), 'rev-parse', '--verify', '--quiet', f'{ref}^{{commit}}'], capture_output=True).returncode == 0


def arm(label='a', **over):
    """A valid raw plan arm, with changes."""
    base = {'label': label, 'agent': 'codex@gpt-6.1-terra', 'guidance': 'tree', 'scenarios': ['S34-brief']}
    base.update(over)
    return {k: v for k, v in base.items() if v is not ...}


def plan(*arms, **top):
    return {'arms': list(arms) or [arm()], **top}


class PlanSchema(unittest.TestCase):
    """The plan file is validated strictly, before any run."""

    def errors(self, data, **kw):
        with self.assertRaises(run.PlanError) as cm:
            run.parse_plan(data, **kw)
        return str(cm.exception)

    def test_a_valid_plan_gets_every_default(self):
        parsed = run.parse_plan(plan(arm('v5-terra-low', effort='low', scenarios=['S34-brief']), seed=51))
        self.assertEqual(parsed['seed'], 51)
        self.assertIsNone(parsed['catalog'])
        self.assertEqual(parsed['arms'][0], {
            'label': 'v5-terra-low', 'agent': 'codex@gpt-6.1-terra', 'effort': 'low', 'guidance': 'tree', 'overlay': None,
            'forced_audit': False, 'scenarios': ['S34-brief'], 'suite': None, 'runs': [1, 2], 'turn_gap': 0, 'fresh_turns': False,
            'workflow': None, 'handoff': None, 'answers': None, 'followups': None})
        by_suite = run.parse_plan(plan(arm(scenarios=..., suite='phase2')))['arms'][0]
        self.assertEqual((by_suite['suite'], by_suite['scenarios'], by_suite['effort']), ('phase2', None, run.DEFAULT_EFFORT))

    def test_the_documented_example_parses(self):
        example = json.loads('''{"seed": 51, "catalog": null,
            "arms": [{"label": "v5-terra-low", "agent": "codex@gpt-6.1-terra", "effort": "low",
                      "guidance": "ref:4.0", "overlay": null, "forced_audit": false,
                      "scenarios": ["S34-brief"], "suite": null, "runs": [1, 2],
                      "turn_gap": 0, "fresh_turns": false}]}''')
        parsed = run.parse_plan(example)
        self.assertEqual((parsed['seed'], parsed['arms'][0]['guidance'], parsed['arms'][0]['runs']), (51, 'ref:4.0', [1, 2]))
        example['arms'][0].update(scenarios=None, suite='phase2')
        self.assertEqual(run.parse_plan(example)['arms'][0]['suite'], 'phase2')

    def test_unknown_keys_are_errors_at_both_levels(self):
        self.assertIn("unknown plan key 'arm'", self.errors({'arms': [arm()], 'arm': []}))
        message = self.errors(plan(arm(labl='x')))
        self.assertIn("unknown key(s) 'labl'", message)
        self.assertIn('arms[0]', message)

    def test_required_keys_and_scenarios_xor_suite(self):
        message = self.errors(plan({'agent': 'claude', 'scenarios': ['S1']}))
        self.assertIn("missing 'label'", message)
        self.assertIn("missing 'guidance'", message)
        self.assertIn('scenarios or suite, not both', self.errors(plan(arm(suite='phase1'))))
        self.assertIn('give scenarios (a list of IDs) or suite', self.errors(plan(arm(scenarios=...))))
        self.assertIn('arms must be a non-empty list', self.errors({'arms': []}))
        self.assertIn('arms must be a non-empty list', self.errors({}))
        self.assertIn('JSON object', self.errors([]))

    def test_value_checks(self):
        cases = {
            'effort': (arm(effort='extreme'), 'effort'),
            'guidance': (arm(guidance='tip'), 'guidance must be'),
            'empty ref': (arm(guidance='ref:'), 'guidance must be'),
            'ref flag': (arm(guidance='ref:--upload-pack=x'), 'guidance must be'),
            'agent': (arm(agent='gemini@x'), 'agent'),
            'agent spaces': (arm(agent='codex@gpt 6'), 'agent'),
            'label slash': (arm('../x'), 'label'),
            'label empty': (arm(''), 'label'),
            'runs zero': (arm(runs=[0]), 'runs'),
            'runs repeated': (arm(runs=[1, 1]), 'runs'),
            'runs bool': (arm(runs=[True]), 'runs'),
            'runs empty': (arm(runs=[]), 'runs'),
            'gap negative': (arm(turn_gap=-1), 'turn_gap'),
            'gap bool': (arm(turn_gap=True), 'turn_gap'),
            'gap text': (arm(turn_gap='5'), 'turn_gap'),
            'fresh': (arm(fresh_turns='yes'), 'fresh_turns'),
            'audit': (arm(forced_audit=1), 'forced_audit'),
            'scenarios empty': (arm(scenarios=[]), 'scenarios'),
            'scenarios repeated': (arm(scenarios=['S1', 'S1']), 'scenarios'),
            'arm type': ('S1', 'must be an object'),
        }
        for name, (case, expect) in cases.items():
            with self.subTest(name):
                self.assertIn(expect, self.errors({'arms': [case]}))
        self.assertIn('seed must be', self.errors(plan(seed='7')))
        self.assertIn('seed must be', self.errors(plan(seed=True)))
        self.assertIn('catalog must be', self.errors(plan(catalog=3)))

    def test_every_problem_is_named_at_once(self):
        message = self.errors(plan(arm('a', effort='x'), arm('b', runs=[0]), seed='s'))
        for part in ('effort', 'runs', 'seed'):
            self.assertIn(part, message)

    def test_labels_are_unique_ignoring_case(self):
        self.assertIn('used more than once', self.errors(plan(arm('a'), arm('a'))))
        self.assertIn('used more than once', self.errors(plan(arm('a'), arm('A'))))
        run.parse_plan(plan(arm('a'), arm('b')))

    def test_overlay_is_refused_without_a_package(self):
        for guidance in ('none', 'notes'):
            self.assertIn('overlay cannot be used', self.errors(plan(arm(guidance=guidance, overlay='o'))))
        for guidance in ('tree', 'ref:4.0'):
            self.assertEqual(run.parse_plan(plan(arm(guidance=guidance, overlay='/o')))['arms'][0]['overlay'], '/o')

    def test_an_antigravity_model_naming_another_effort_is_refused(self):
        self.assertIn('names effort medium', self.errors(plan(arm(agent='agy@gemini-4-neon-medium', effort='low'))))
        run.parse_plan(plan(arm(agent='agy@gemini-4-neon-low', effort='low')))
        run.parse_plan(plan(arm(agent='agy@gemini-next', effort='high')))

    def test_forced_audit_cannot_be_fresh(self):
        self.assertIn('cannot be combined with fresh_turns', self.errors(plan(arm(forced_audit=True, fresh_turns=True))))

    def test_relative_paths_are_relative_to_the_plan_file(self):
        parsed = run.parse_plan(plan(arm(overlay='ov/x'), catalog='cat/scenarios.json'), base_dir='/studies/one')
        self.assertEqual(parsed['arms'][0]['overlay'], '/studies/one/ov/x')
        self.assertEqual(parsed['catalog'], '/studies/one/cat/scenarios.json')

    def test_environment_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            message = ''
            parsed = run.parse_plan(plan(arm(guidance='ref:no-such-release-xyz', overlay=str(Path(tmp) / 'ov')), catalog=str(Path(tmp) / 'c.json')))
            try:
                run.check_plan_environment(parsed)
            except run.PlanError as err:
                message = str(err)
            for part in ('no-such-release-xyz', 'overlay.json', 'is not a file'):
                self.assertIn(part, message)
        if has_release('4.0'):
            run.check_plan_environment(run.parse_plan(plan(arm(guidance='ref:4.0'))))


class Selection(unittest.TestCase):
    """Which scenarios an arm runs, against the catalog."""

    @classmethod
    def setUpClass(cls):
        cls.all_s = run.scenarios(run.REPO)
        cls.suites = run.load_suites(run.REPO)

    def ids(self, **over):
        return run.arm_scenario_ids(run.parse_plan(plan(arm(**over)))['arms'][0], self.all_s, self.suites)

    def test_arms_without_a_package_leave_out_the_scenarios_that_install_one(self):
        wanted = ['S1', 'S11', 'S16', 'S18', 'S34-brief']
        self.assertEqual(self.ids(guidance='tree', scenarios=wanted), wanted)
        for guidance in ('none', 'notes'):
            self.assertEqual(self.ids(guidance=guidance, scenarios=wanted), ['S34-brief'])

    def test_an_arm_under_a_release_leaves_out_scenarios_with_their_own_release(self):
        self.assertEqual(self.ids(guidance='ref:4.0', scenarios=['S18', 'S34-brief', 'S1']), ['S34-brief', 'S1'])

    def test_a_suite_and_unknown_names(self):
        self.assertEqual(self.ids(scenarios=..., suite='phase2'), self.suites['phase2'])
        with self.assertRaisesRegex(ValueError, 'unknown suite'):
            self.ids(scenarios=..., suite='phase9')
        with self.assertRaisesRegex(ValueError, 'unknown scenarios: S999'):
            self.ids(scenarios=['S999'])
        with self.assertRaisesRegex(ValueError, 'no scenario left'):
            self.ids(guidance='none', scenarios=['S1'])

    def test_resolve_plan_reports_what_each_arm_leaves_out(self):
        parsed = run.parse_plan(plan(arm('t', scenarios=['S1', 'S34-brief']), arm('n', guidance='notes', scenarios=['S1', 'S34-brief'])))
        arms, left_out = run.resolve_plan(parsed, self.all_s, self.suites)
        self.assertEqual([a['scenarios'] for a in arms], [['S1', 'S34-brief'], ['S34-brief']])
        self.assertEqual(left_out, {'t': [], 'n': ['S1']})
        with self.assertRaises(run.PlanError) as cm:
            run.resolve_plan(run.parse_plan(plan(arm('t', scenarios=['S999']), arm('u', suite='phase9', scenarios=...))), self.all_s, self.suites)
        self.assertIn('S999', str(cm.exception))
        self.assertIn('phase9', str(cm.exception))


class Schedule(unittest.TestCase):
    ARMS = [{'label': l, 'runs': [1, 2], 'scenarios': ['S34-brief', 'S35', 'S3']} for l in ('x', 'y', 'z')]

    def key(self, jobs):
        return [(j['arm'], j['scenario'], j['run']) for j in jobs]

    def test_the_same_seed_gives_the_same_order_and_a_new_seed_a_new_one(self):
        self.assertEqual(run.schedule_jobs(self.ARMS, 51), run.schedule_jobs(self.ARMS, 51))
        self.assertNotEqual(self.key(run.schedule_jobs(self.ARMS, 51)), self.key(run.schedule_jobs(self.ARMS, 52)))

    def test_positions_count_from_one_and_every_job_is_there_once(self):
        jobs = run.schedule_jobs(self.ARMS, 5)
        self.assertEqual([j['position'] for j in jobs], list(range(1, 19)))
        self.assertEqual(len(set(self.key(jobs))), 18)

    def test_arms_of_one_scenario_and_run_are_adjacent(self):
        jobs = run.schedule_jobs(self.ARMS, 5)
        blocks = [(j['run'], j['scenario']) for j in jobs]
        for block in set(blocks):
            at = [i for i, b in enumerate(blocks) if b == block]
            self.assertEqual(at, list(range(at[0], at[0] + 3)), block)

    def test_arms_are_interleaved_not_run_one_after_another(self):
        orders = {tuple(j['arm'] for j in run.schedule_jobs(self.ARMS, seed) if (j['run'], j['scenario']) == (1, 'S35')) for seed in range(30)}
        self.assertGreater(len(orders), 3)  # the arm order inside a block changes with the seed

    def test_adding_an_arm_scenario_or_run_never_reorders_the_others(self):
        base = self.key(run.schedule_jobs(self.ARMS, 51))
        bigger = [*self.ARMS, {'label': 'w', 'runs': [1, 2, 3], 'scenarios': ['S34-brief', 'S35', 'S3', 'S5']}]
        grown = [k for k in self.key(run.schedule_jobs(bigger, 51)) if k in set(base)]
        self.assertEqual(grown, base)

    def test_a_resumed_plan_has_the_same_positions(self):
        first = run.schedule_jobs(self.ARMS, 9)
        again = run.schedule_jobs(list(reversed(self.ARMS)), 9)
        self.assertEqual({tuple(self.key([j])[0]): j['position'] for j in first}, {tuple(self.key([j])[0]): j['position'] for j in again})


class Lock(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.plan = run.parse_plan(plan(arm('a', scenarios=['S1', 'S2']), seed=5))

    def claim(self, p=None, sha='aaaa' * 16, seed=5, **kw):
        return run.claim_out(self.out, p or self.plan, sha, seed, **kw)

    def test_the_first_use_writes_the_lock_and_the_same_plan_continues(self):
        lock = self.claim()
        written = json.loads((self.out / run.LOCK_NAME).read_text())
        self.assertEqual((written['seed'], written['plan_sha256'], written['plan']), (5, 'aaaa' * 16, self.plan))
        self.assertEqual(lock['plan_sha256'], written['plan_sha256'])
        self.claim()  # the same plan and seed carries on

    def test_a_dry_run_checks_but_writes_nothing(self):
        self.claim(write=False)
        self.assertFalse((self.out / run.LOCK_NAME).exists())

    def test_a_different_plan_or_seed_is_refused_with_both_hashes(self):
        self.claim()
        with self.assertRaises(run.PlanError) as cm:
            self.claim(sha='bbbb' * 16)
        message = str(cm.exception)
        for part in ('started with plan sha256 aaaaaaaaaaaa and seed 5', 'plan sha256 bbbbbbbbbbbb and seed 5', '--amend-plan', 'new --out'):
            self.assertIn(part, message)
        with self.assertRaises(run.PlanError) as cm:
            self.claim(seed=6)
        self.assertIn('seed 5', str(cm.exception))
        self.assertIn('seed 6', str(cm.exception))
        self.assertNotIn('--amend-plan', str(cm.exception))  # amending cannot change a seed
        with self.assertRaises(run.PlanError):
            self.claim(sha='bbbb' * 16, seed=6, amend=True)

    def test_an_amended_plan_may_only_add(self):
        self.claim()
        grown = run.parse_plan(plan(arm('a', scenarios=['S1', 'S2', 'S3'], runs=[1, 2, 3]), arm('b', agent='claude'), seed=5))
        lock = self.claim(grown, sha='bbbb' * 16, amend=True)
        self.assertEqual(lock['plan_sha256'], 'bbbb' * 16)
        self.assertEqual(lock['history'][0]['plan_sha256'], 'aaaa' * 16)
        self.assertEqual(json.loads((self.out / run.LOCK_NAME).read_text())['plan'], grown)
        for name, changed in {
            'arm removed': plan(arm('b', agent='claude'), seed=5),
            'agent changed': plan(arm('a', agent='claude', scenarios=['S1', 'S2', 'S3'], runs=[1, 2, 3]), arm('b', agent='claude'), seed=5),
            'effort changed': plan(arm('a', effort='high', scenarios=['S1', 'S2', 'S3'], runs=[1, 2, 3]), arm('b', agent='claude'), seed=5),
            'guidance changed': plan(arm('a', guidance='none', scenarios=['S1', 'S2', 'S3'], runs=[1, 2, 3]), arm('b', agent='claude'), seed=5),
            'scenario dropped': plan(arm('a', scenarios=['S1'], runs=[1, 2, 3]), arm('b', agent='claude'), seed=5),
            'run dropped': plan(arm('a', scenarios=['S1', 'S2', 'S3'], runs=[1]), arm('b', agent='claude'), seed=5),
            'catalog changed': plan(arm('a', scenarios=['S1', 'S2', 'S3'], runs=[1, 2, 3]), arm('b', agent='claude'), seed=5, catalog='/c.json'),
        }.items():
            with self.subTest(name):
                with self.assertRaises(run.PlanError) as cm:
                    self.claim(run.parse_plan(changed), sha='cccc' * 16, amend=True)
                self.assertIn('--amend-plan only accepts added', str(cm.exception))

    def test_a_damaged_lock_stops_the_run(self):
        (self.out / run.LOCK_NAME).write_text('{')
        with self.assertRaises(run.PlanError) as cm:
            self.claim()
        self.assertIn('not valid JSON', str(cm.exception))

    def test_the_cli_version_is_remembered_on_first_sight(self):
        self.claim()
        self.assertEqual(run.remember_version(self.out, 'claude', '2.1.0'), '2.1.0')
        self.assertEqual(run.remember_version(self.out, 'claude', '2.2.0'), '2.1.0')
        self.assertEqual(json.loads((self.out / run.LOCK_NAME).read_text())['cli_versions'], {'claude': '2.1.0'})

    def test_version_guard_aborts_or_marks(self):
        self.claim()
        guard = run.VersionGuard('abort', self.out)
        self.assertEqual(guard.check('claude', '1.0'), (True, '1.0'))
        self.assertEqual(guard.check('claude', '1.0'), (True, '1.0'))
        self.assertEqual(guard.check('claude', '1.1'), (False, '1.0'))
        self.assertEqual(guard.check('codex', '9'), (True, '9'))  # each CLI has its own baseline
        marking = run.VersionGuard('mark', self.out)  # a later invocation compares with the lock
        self.assertEqual(marking.check('claude', '1.1'), (True, '1.0'))


class Evidence(unittest.TestCase):
    """Usage and session helpers behind the new evidence fields."""

    def codex_logs(self, tmp, steps, threads=None):
        """One step*.out per entry of steps (its turn.completed usages), each opened by thread.started when threads names one."""
        for n, usages in enumerate(steps, 1):
            head = [json.dumps({'type': 'thread.started', 'thread_id': threads[n - 1]})] if threads and threads[n - 1] else []
            (tmp / f'step{n}.out').write_text('\n'.join(
                head + [json.dumps({'type': 'turn.completed', 'usage': u}) for u in usages]) + '\nnot json\n')

    def test_a_resumed_codex_session_counts_its_cumulative_usage_once(self):
        """Codex reports a session's running total at each resumed step: adding the steps up billed earlier turns again."""
        first = {'input_tokens': 1000, 'cached_input_tokens': 600, 'output_tokens': 50}
        total = {'input_tokens': 1800, 'cached_input_tokens': 1300, 'output_tokens': 70}
        want = {'m': {'uncached_input_tokens': 500, 'cached_input_tokens': 1300, 'output_tokens': 70}}
        with tempfile.TemporaryDirectory() as tmp:
            self.codex_logs(Path(tmp), [[first], [total]], threads=['t1', 't1'])
            self.assertEqual(run.codex_primary_usage('codex@m', Path(tmp)), want)
            self.assertEqual(score.tokens({'agent_cli': 'codex@m', '_logdir': tmp}), (1800, 70))
        with tempfile.TemporaryDirectory() as tmp:  # a resumed step that prints no session id continues the one before
            self.codex_logs(Path(tmp), [[first], [total]], threads=['t1', None])
            self.assertEqual(run.codex_primary_usage('codex@m', Path(tmp)), want)
        with tempfile.TemporaryDirectory() as tmp:  # logs with no session ids at all are one session
            self.codex_logs(Path(tmp), [[first], [total]])
            self.assertEqual(run.codex_primary_usage('codex@m', Path(tmp)), want)

    def test_fresh_codex_sessions_are_added_up(self):
        a = {'input_tokens': 1000, 'cached_input_tokens': 600, 'output_tokens': 50}
        b = {'input_tokens': 200, 'cached_input_tokens': 150, 'output_tokens': 7}
        with tempfile.TemporaryDirectory() as tmp:
            self.codex_logs(Path(tmp), [[a], [b], [{'input_tokens': 900, 'cached_input_tokens': 700, 'output_tokens': 30}]], threads=['t1', 't2', 't2'])
            self.assertEqual(run.codex_primary_usage('codex@m', Path(tmp)),
                             {'m': {'uncached_input_tokens': 600, 'cached_input_tokens': 1300, 'output_tokens': 80}})

    def test_codex_primary_usage_takes_a_steps_last_turn_and_names_the_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            self.codex_logs(tmp, [[{'input_tokens': 100, 'cached_input_tokens': 60, 'output_tokens': 5},
                                   {'input_tokens': 1000, 'cached_input_tokens': 600, 'output_tokens': 50}]], threads=['t1'])
            self.assertEqual(run.codex_primary_usage('codex@gpt-6.1-terra', tmp, 'gpt-6.2-astra'),
                             {'gpt-6.2-astra': {'uncached_input_tokens': 400, 'cached_input_tokens': 600, 'output_tokens': 50}})
            self.assertEqual(list(run.codex_primary_usage('codex@gpt-6.1-terra', tmp)), ['gpt-6.1-terra'])  # no observed model: the label's
            self.assertEqual(list(run.codex_primary_usage('codex', tmp)), ['unknown'])
            self.assertIsNone(run.codex_primary_usage('claude@x', tmp))
            self.assertEqual(run.codex_primary_usage('codex@x', tmp / 'nowhere'), None)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'step1.out').write_text('{"type":"thread.started"}\n')
            self.assertEqual(run.codex_primary_usage('codex@x', Path(tmp)), {})  # a Codex run with no usage events

    def rollout(self, home, session, role=None):
        day = home / '.codex' / 'sessions' / '2026' / '12' / '03'
        day.mkdir(parents=True, exist_ok=True)
        meta = {'source': {'subagent': {'thread_spawn': {'agent_role': role}}}} if role else {}
        (day / f'rollout-2026-12-03T10-00-00-{session}.jsonl').write_text(
            json.dumps({'type': 'session_meta', 'payload': meta}) + '\n'
            + json.dumps({'type': 'turn_context', 'payload': {'model': 'gpt-6-luna', 'effort': 'low'}}) + '\n')

    def test_every_fresh_session_is_primary_not_a_subagent(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for sid in ('first1', 'second2'):
                self.rollout(home, sid)
            self.rollout(home, 'child3', role='planner')
            names = lambda subs: sorted(s['role'] or '' for s in subs)
            self.assertEqual(names(run.codex_subagent_sessions('codex@x', home, 'first1')), ['', 'planner'])  # a resumed run's single id
            self.assertEqual(names(run.codex_subagent_sessions('codex@x', home, ['first1', 'second2'])), ['planner'])
            self.assertEqual(len(run.safe_codex_sessions(home, ['first1', 'second2'])), 2)
            self.assertEqual(len(run.safe_codex_sessions(home, 'first1')), 1)
            self.assertEqual(run.session_ids(None), [])
            self.assertEqual(run.session_ids('a'), ['a'])
            self.assertEqual(run.session_ids(['a', None, 'b']), ['a', 'b'])

    def share(self, tmp, step, replies):
        (tmp / f'step{step}-share.md').write_text('# chat\n\n' + '\n---\n'.join(f'### Copilot\n\n{r}\n' for r in replies))

    def test_an_antigravity_transcript_is_copied_from_the_runs_home_before_the_home_is_deleted(self):
        session = '0a1b2c3d-1111-2222-3333-444455556666'
        with tempfile.TemporaryDirectory() as tmp:
            home, logdir, outside = Path(tmp) / 'home', Path(tmp) / 'logs', Path(tmp) / 'outside'
            logdir.mkdir()
            outside.mkdir()
            (outside / 'secret').write_text('not the run\'s')
            source = home / run.AGY_TRANSCRIPT.format(session=session)
            self.assertEqual(source.relative_to(home).as_posix(),
                             f'.gemini/antigravity-cli/brain/{session}/.system_generated/logs/transcript.jsonl')
            self.assertEqual(run.keep_agy_transcript(home, session, logdir, 'step1-transcript.jsonl'), 'no transcript file')
            source.parent.mkdir(parents=True)
            rows = [{'type': 'PLANNER_RESPONSE', 'input_tokens': 7, 'tool_calls': [{'name': 'read_file', 'args': {'Path': 'README.md', 'StartLine': 1}}]}]
            source.write_text('\n'.join(json.dumps(r) for r in rows) + '\n')
            self.assertIsNone(run.keep_agy_transcript(home, session, logdir, 'step1-transcript.jsonl'))
            self.assertEqual((logdir / 'step1-transcript.jsonl').read_text(), source.read_text())
            # An id that is not one never becomes a path, and a symlink in the agent's home is not followed.
            for bad in (None, '', '../../outside', session + '/../x', session.upper()):
                self.assertEqual(run.keep_agy_transcript(home, bad, logdir, 'step2-transcript.jsonl'), 'no conversation id', bad)
            source.unlink()
            source.symlink_to(outside / 'secret')
            self.assertEqual(run.keep_agy_transcript(home, session, logdir, 'step2-transcript.jsonl'), 'no transcript file')
            other = '0a1b2c3d-1111-2222-3333-444455557777'
            (home / '.gemini/antigravity-cli/brain' / other).symlink_to(outside)
            self.assertEqual(run.keep_agy_transcript(home, other, logdir, 'step2-transcript.jsonl'), 'no transcript file')
            self.assertFalse((logdir / 'step2-transcript.jsonl').exists())
            source.unlink()
            source.write_bytes(b'x' * 64)
            with unittest.mock.patch.object(run, 'TRANSCRIPT_CAP', 63):
                self.assertEqual(run.keep_agy_transcript(home, session, logdir, 'step2-transcript.jsonl'), 'transcript larger than 32 MiB')
            self.assertFalse((logdir / 'step2-transcript.jsonl').exists())

    def test_the_run_keeps_the_transcript_of_every_antigravity_step_and_stand_in_reply(self):
        source = (run.HERE / 'run.py').read_text()
        self.assertIn("keep_agy_transcript(home, sess, logdir, f'step{step_num}-transcript.jsonl')", source)
        self.assertIn("keep_agy_transcript(ohome, sess, logdir, f'owner{round_no}-transcript.jsonl')", source)

    def test_copilot_messages_of_a_resumed_or_fresh_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            self.share(tmp, 1, ['one'])
            self.share(tmp, 2, ['one', 'two'])  # resumed: the export repeats step 1
            self.assertEqual(run.step_messages('copilot@x', '', tmp, 2), ['two'])
            self.share(tmp, 2, ['two'])  # fresh session: only this step
            self.assertEqual(run.step_messages('copilot@x', '', tmp, 2), ['two'])
            self.assertEqual(run.step_messages('copilot@x', '', tmp, 1), ['one'])

    def usage(self, tmp, step, nano, prem, start):
        (tmp / f'step{step}-usage.json').write_text(json.dumps({
            'totalNanoAiu': nano, 'totalPremiumRequestCost': prem, 'modelMetrics': {}, 'sessionStartTime': start}))

    def test_copilot_usage_of_fresh_sessions_is_summed_not_cumulative(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            self.usage(tmp, 1, 3_000_000_000, 3, 't1')
            self.usage(tmp, 2, 1_000_000_000, 1, 't2')  # a new session: lower than step 1, a different start
            resumed = run.copilot_usage('copilot@x', tmp, expected_steps=2)
            self.assertFalse(resumed['complete'])  # as a resumed run it would be non-cumulative
            fresh = run.copilot_usage('copilot@x', tmp, expected_steps=2, fresh=True)
            self.assertTrue(fresh['complete'], fresh['issues'])
            self.assertEqual((fresh['ai_credits'], fresh['premium_requests']), (4.0, 4.0))

    def test_copilot_is_told_the_guidance_of_its_own_arm(self):
        cmd = run.agent_cmd('copilot@gpt-6.1-sol', 'p', None, Path('/l'), 1, Path('/f'), 'low', guidance=Path('/g/old-4.0-agent'))
        self.assertEqual(cmd[cmd.index('--add-dir') + 1], '/g/old-4.0-agent')
        self.assertNotIn('--add-dir', run.agent_cmd('copilot@gpt-6.1-sol', 'p', None, Path('/l'), 1, Path('/f'), 'low'))

    def test_scenario_prompts_keep_their_template_for_each_arms_own_guidance_view(self):
        s = run.scenarios(run.REPO, Path('/shown'))['S11']
        self.assertEqual(s['raw_prompts'][0], 'Adopt the agent guidance from {guidance} into this project.')
        self.assertEqual(s['prompts'][0], 'Adopt the agent guidance from /shown into this project.')


class StepUsages(unittest.TestCase):
    """What each step used, read from the step logs (run.codex_step_usages, run.claude_step_model_usage)."""

    def codex_logs(self, tmp, steps, threads=None):
        for n, usages in enumerate(steps, 1):
            head = [json.dumps({'type': 'thread.started', 'thread_id': threads[n - 1]})] if threads and threads[n - 1] else []
            (tmp / f'step{n}.out').write_text('\n'.join(
                head + [json.dumps({'type': 'turn.completed', 'usage': u}) for u in usages]) + '\nnot json\n')

    A = {'input_tokens': 1000, 'cached_input_tokens': 600, 'output_tokens': 50}
    B = {'input_tokens': 1800, 'cached_input_tokens': 1300, 'output_tokens': 70}
    C = {'input_tokens': 2000, 'cached_input_tokens': 1500, 'output_tokens': 90}

    def test_a_resumed_codex_step_is_the_difference_from_the_report_before_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.codex_logs(Path(tmp), [[self.A], [self.B], [self.C]], threads=['t1', 't1', None])
            got = run.codex_step_usages(Path(tmp))
            self.assertEqual(got, {1: self.A, 2: {'input_tokens': 800, 'cached_input_tokens': 700, 'output_tokens': 20},
                                   3: {'input_tokens': 200, 'cached_input_tokens': 200, 'output_tokens': 20}})
            # the steps add up to the session's final total, which is what the run's cost counts
            self.assertEqual({k: sum(u[k] for u in got.values()) for k in run.CODEX_USAGE_KEYS}, self.C)
            self.assertEqual(run.codex_session_usages(Path(tmp)), [self.C])

    def test_a_fresh_codex_session_per_step_reports_its_own_total(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.codex_logs(Path(tmp), [[self.A], [self.B], [self.C]], threads=['t1', 't2', 't3'])
            self.assertEqual(run.codex_step_usages(Path(tmp)), {1: self.A, 2: self.B, 3: self.C})

    def test_logs_with_no_session_ids_are_one_resumed_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.codex_logs(Path(tmp), [[self.A], [self.B]])
            self.assertEqual(run.codex_step_usages(Path(tmp))[2], {'input_tokens': 800, 'cached_input_tokens': 700, 'output_tokens': 20})

    def test_a_codex_step_the_logs_cannot_give_is_none_never_zero(self):
        with tempfile.TemporaryDirectory() as tmp:  # step 2 reported nothing: it and the report that spans it are unknown
            self.codex_logs(Path(tmp), [[self.A], [], [self.C]], threads=['t1', None, None])
            self.assertEqual(run.codex_step_usages(Path(tmp)), {1: self.A, 2: None, 3: None})
        with tempfile.TemporaryDirectory() as tmp:  # fresh sessions: a silent step costs the one after it nothing to derive
            self.codex_logs(Path(tmp), [[self.A], [], [self.C]], threads=['t1', 't2', 't3'])
            self.assertEqual(run.codex_step_usages(Path(tmp)), {1: self.A, 2: None, 3: self.C})
        with tempfile.TemporaryDirectory() as tmp:  # a total that went down is not a usage
            self.codex_logs(Path(tmp), [[self.B], [self.A]], threads=['t1', 't1'])
            self.assertEqual(run.codex_step_usages(Path(tmp)), {1: self.B, 2: None})
        with tempfile.TemporaryDirectory() as tmp:  # nothing known about the step before the first report
            self.codex_logs(Path(tmp), [[], [self.A]])
            self.assertEqual(run.codex_step_usages(Path(tmp)), {1: None, 2: None})

    def test_the_last_report_of_a_step_is_the_step_total(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.codex_logs(Path(tmp), [[self.A, self.B], [self.C]], threads=['t1', 't1'])
            self.assertEqual(run.codex_step_usages(Path(tmp)), {1: self.B, 2: {'input_tokens': 200, 'cached_input_tokens': 200, 'output_tokens': 20}})

    @staticmethod
    def mu(i, cr, cw, out, usd=0.0):
        return {'claude-haiku-5-5': {'inputTokens': i, 'cacheReadInputTokens': cr, 'cacheCreationInputTokens': cw,
                                     'outputTokens': out, 'thinkingTokens': 0, 'costUSD': usd}}

    def claude_logs(self, tmp, steps):
        """steps: per step a list of events (dicts), or None for a step with no output events."""
        for n, events_ in enumerate(steps, 1):
            (tmp / f'step{n}.out').write_text('\n'.join(json.dumps(e) for e in events_ or []) + '\n')

    def result(self, sid, cum=None, since=None, usage=None):
        return {'type': 'result', 'session_id': sid, **({'modelUsage': cum} if cum else {}),
                **({'model_usage_since_last_result': since} if since else {}), **({'usage': usage} if usage else {})}

    def tokens(self, usage):
        u = usage['claude-haiku-5-5']
        return (u['input_tokens'], u['cache_read_input_tokens'], u['cache_creation_input_tokens'], u['output_tokens'])

    def test_a_resumed_claude_step_is_the_difference_from_its_sessions_earlier_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            self.claude_logs(tmp, [[self.result('s1', self.mu(10, 100, 50, 4200, 0.005))],
                                   [self.result('s1', self.mu(15, 300, 70, 6500, 0.008))],
                                   [self.result('s1', self.mu(16, 400, 70, 7000, 0.010))]])
            got = run.claude_step_model_usage(tmp)
            self.assertEqual([self.tokens(got[n]) for n in (1, 2, 3)], [(10, 100, 50, 4200), (5, 200, 20, 2300), (1, 100, 0, 500)])
            self.assertAlmostEqual(got[2]['claude-haiku-5-5']['cost_usd'], 0.003)
            total = run.claude_model_usage('claude@m', tmp)['claude-haiku-5-5']
            for key, idx in (('input_tokens', 0), ('cache_read_input_tokens', 1), ('cache_creation_input_tokens', 2), ('output_tokens', 3)):
                self.assertEqual(sum(self.tokens(got[n])[idx] for n in got), total[key], key)

    def test_a_fresh_claude_session_per_step_reports_its_own_figures(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            self.claude_logs(tmp, [[self.result('s1', self.mu(10, 100, 50, 4200))], [self.result('s2', self.mu(5, 200, 20, 2300))]])
            got = run.claude_step_model_usage(tmp)
            self.assertEqual([self.tokens(got[n]) for n in (1, 2)], [(10, 100, 50, 4200), (5, 200, 20, 2300)])
            self.assertEqual(self.tokens(run.claude_model_usage('claude@m', tmp)),
                             self.tokens({'claude-haiku-5-5': {k: got[1]['claude-haiku-5-5'][k] + got[2]['claude-haiku-5-5'][k]
                                                               for k in got[1]['claude-haiku-5-5']}}))

    def test_claude_figures_given_only_per_step_are_used_as_they_are(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            self.claude_logs(tmp, [[self.result('s1', since=self.mu(10, 100, 50, 4200))], [self.result('s1', since=self.mu(5, 200, 20, 2300))]])
            got = run.claude_step_model_usage(tmp)
            self.assertEqual([self.tokens(got[n]) for n in (1, 2)], [(10, 100, 50, 4200), (5, 200, 20, 2300)])

    def test_a_claude_step_is_checked_against_the_results_own_usage(self):
        def usage(i, cr, cw, out):
            return {'input_tokens': i, 'cache_read_input_tokens': cr, 'cache_creation_input_tokens': cw, 'output_tokens': out}
        with tempfile.TemporaryDirectory() as tmp:  # cumulative figures whose difference is the step's own usage: accepted
            tmp = Path(tmp)
            self.claude_logs(tmp, [[self.result('s1', self.mu(10, 100, 50, 1000), usage=usage(10, 100, 50, 1000))],
                                   [self.result('s1', self.mu(15, 500, 90, 3000), usage=usage(5, 400, 40, 2000))]])
            got = run.claude_step_model_usage(tmp)
            self.assertEqual([self.tokens(got[n]) for n in (1, 2)], [(10, 100, 50, 1000), (5, 400, 40, 2000)])
        with tempfile.TemporaryDirectory() as tmp:  # the same figures if each result were only its own invocation's: the step
            tmp = Path(tmp)  # usage (15, 500, 90, 3000) is then larger than the difference (5, 400, 40, 2000), so no figure is given
            self.claude_logs(tmp, [[self.result('s1', self.mu(10, 100, 50, 1000), usage=usage(10, 100, 50, 1000))],
                                   [self.result('s1', self.mu(15, 500, 90, 3000), usage=usage(15, 500, 90, 3000))]])
            got = run.claude_step_model_usage(tmp)
            self.assertEqual((self.tokens(got[1]), got[2]), ((10, 100, 50, 1000), None))
        with tempfile.TemporaryDirectory() as tmp:  # subagent models make the models' tokens larger than the primary's usage: fine
            tmp = Path(tmp)
            both = {**self.mu(10, 100, 50, 1000), 'claude-opus-5-5': self.mu(7, 0, 0, 300)['claude-haiku-5-5']}
            self.claude_logs(tmp, [[self.result('s1', both, usage=usage(10, 100, 50, 1000))]])
            self.assertIsNotNone(run.claude_step_model_usage(tmp)[1])

    def test_a_claude_step_with_contradicting_or_missing_figures_is_none_never_zero(self):
        with tempfile.TemporaryDirectory() as tmp:  # the per-step figures disagree with the cumulative ones
            tmp = Path(tmp)
            self.claude_logs(tmp, [[self.result('s1', self.mu(10, 100, 50, 4200), self.mu(10, 100, 50, 4200))],
                                   [self.result('s1', self.mu(15, 300, 70, 6500), self.mu(5, 200, 20, 9999))]])
            got = run.claude_step_model_usage(tmp)
            self.assertEqual((self.tokens(got[1]), got[2]), ((10, 100, 50, 4200), None))
        with tempfile.TemporaryDirectory() as tmp:  # a step with no result: it is unknown, and the next one spans it
            tmp = Path(tmp)
            self.claude_logs(tmp, [[self.result('s1', self.mu(10, 100, 50, 4200))], [{'type': 'assistant', 'message': {}}],
                                   [self.result('s1', self.mu(30, 500, 90, 9000))], [self.result('s1', self.mu(31, 600, 90, 9100))]])
            got = run.claude_step_model_usage(tmp)
            self.assertEqual((got[2], got[3]), (None, None))
            self.assertEqual(self.tokens(got[4]), (1, 100, 0, 100))
        with tempfile.TemporaryDirectory() as tmp:  # a figure that went down
            tmp = Path(tmp)
            self.claude_logs(tmp, [[self.result('s1', self.mu(10, 100, 50, 4200))], [self.result('s1', self.mu(10, 90, 50, 4300))]])
            self.assertIsNone(run.claude_step_model_usage(tmp)[2])
        with tempfile.TemporaryDirectory() as tmp:  # only the provisional per-message counts
            tmp = Path(tmp)
            self.claude_logs(tmp, [[{'type': 'assistant', 'message': {'id': 'm', 'model': 'claude-haiku-5-5', 'usage': {'output_tokens': 7}}}]] * 2)
            self.assertEqual(run.claude_step_model_usage(tmp), {1: None, 2: None})


def git_in(fx, *args, env=None, check=True):
    r = subprocess.run(['git', '-C', str(fx), '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', '-c', 'commit.gpgsign=false', *args],
                       capture_output=True, text=True, env=env)
    if check and r.returncode:
        raise AssertionError(f'git {args} failed: {r.stderr}')
    return r.stdout


def fixture_state(fx):
    """Everything about a fixture a snapshot could disturb: size, mtime and mode of every file and folder (.git included),
    the index file's bytes, and the number of files in the object store. No git command runs here: even `git status`
    may refresh the index."""
    fx = Path(fx)
    entries = {}
    for folder, dirs, files in os.walk(fx):
        for name in dirs + files:
            st = (Path(folder) / name).lstat()
            entries[str((Path(folder) / name).relative_to(fx))] = (st.st_size, st.st_mtime_ns, st.st_mode)
    objects = sum(len(files) for _, _, files in os.walk(fx / '.git' / 'objects'))
    return {'entries': entries, 'index': (fx / '.git' / 'index').read_bytes(), 'objects': objects}


def fixture_views(fx):
    """What git itself reports about the fixture (these commands may touch the index, so call after fixture_state)."""
    return {'status': git_in(fx, 'status', '--porcelain=v2', '--branch', '--untracked-files=all'),
            'head': git_in(fx, 'rev-parse', 'HEAD'), 'refs': git_in(fx, 'for-each-ref'),
            'stash': git_in(fx, 'stash', 'list'), 'branches': git_in(fx, 'branch', '--all')}


@needs_bwrap
@unittest.skipUnless(shutil.which('git'), 'git is not installed')
class StepSnapshots(unittest.TestCase):
    """Per-step snapshots of the working tree (run.snapshot_tree) and the step diffs between them (run.step_diff)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fx = Path(self.tmp.name) / 'fx'
        self.scratch = Path(self.tmp.name) / 'logs' / 'snapshots'  # as in a run: in the log folder, outside the fixture
        (self.fx / 'src').mkdir(parents=True)
        (self.fx / 'src' / 'app.py').write_text('def f():\n    return 1\n')
        (self.fx / 'README.md').write_text('readme\n')
        (self.fx / '.gitignore').write_text('*.log\nbuild/\n')
        git_in(self.fx, 'init', '-q', '-b', 'main')
        git_in(self.fx, 'add', '-A')
        git_in(self.fx, 'commit', '-q', '-m', 'initial')
        self.base = run.first_commit_tree(self.fx)

    def objects_env(self):
        """A host git environment that can also read the snapshot objects, which the fixture's own store must not hold."""
        return {**os.environ, 'GIT_ALTERNATE_OBJECT_DIRECTORIES': str(self.scratch / 'objects')}

    def listing(self, tree_id):
        return git_in(self.fx, 'ls-tree', '-r', '--name-only', tree_id, env=self.objects_env()).split()

    def messy(self):
        """Every kind of state a working tree can be in."""
        (self.fx / 'src' / 'app.py').write_text('def f():\n    return 2\n')  # modified, unstaged
        (self.fx / 'README.md').write_text('readme\nstaged\n')
        git_in(self.fx, 'add', 'README.md')  # staged ...
        (self.fx / 'README.md').write_text('readme\nstaged\nmore\n')  # ... and modified again
        (self.fx / 'src' / 'new.py').write_text('X = 1\n')  # untracked
        (self.fx / 'src' / '__pycache__').mkdir()
        (self.fx / 'src' / '__pycache__' / 'app.cpython-312.pyc').write_bytes(b'\0\1')  # untracked bytecode
        (self.fx / 'run.log').write_text('noise\n')  # ignored
        (self.fx / 'build').mkdir()
        (self.fx / 'build' / 'out.bin').write_bytes(b'\0')  # ignored

    def test_the_fixture_is_left_exactly_as_it_was(self):
        self.messy()
        git_in(self.fx, 'status')  # settle: a status may refresh the index, and must not be what we measure
        views = fixture_views(self.fx)
        before = fixture_state(self.fx)
        tree_id, why = run.snapshot_tree(self.fx, self.scratch, 1)
        after = fixture_state(self.fx)
        self.assertEqual((why, bool(run.TREE_ID.fullmatch(tree_id or ''))), (None, True))
        self.assertEqual(after['index'], before['index'], 'the fixture index changed')
        self.assertEqual(after['objects'], before['objects'], 'the fixture object store changed')
        self.assertEqual(after['entries'], before['entries'], 'a file or folder of the fixture changed')
        self.assertEqual(fixture_views(self.fx), views)  # status, HEAD, refs, stash and branches
        # the snapshot is a real git tree, kept in the run's own folder and nowhere in the fixture
        self.assertNotEqual(subprocess.run(['git', '-C', str(self.fx), 'cat-file', '-e', tree_id], capture_output=True).returncode, 0)
        self.assertEqual(git_in(self.fx, 'cat-file', '-t', tree_id, env=self.objects_env()).strip(), 'tree')
        self.assertEqual(list(self.scratch.glob('index-*')), [], 'the throwaway index is removed')
        self.assertTrue(any((self.scratch / 'objects').rglob('*')))

    def test_it_holds_what_a_reviewer_would_see_and_leaves_out_ignored_files(self):
        self.messy()
        tree_id, why = run.snapshot_tree(self.fx, self.scratch, 1)
        self.assertEqual(self.listing(tree_id), ['.gitignore', 'README.md', 'src/__pycache__/app.cpython-312.pyc', 'src/app.py', 'src/new.py'])
        shown = lambda path: git_in(self.fx, 'show', f'{tree_id}:{path}', env=self.objects_env())
        self.assertEqual(shown('src/app.py'), 'def f():\n    return 2\n')  # the work tree, not the index or HEAD
        self.assertEqual(shown('README.md'), 'readme\nstaged\nmore\n')
        self.assertEqual(shown('src/new.py'), 'X = 1\n')

    def test_the_same_tree_gives_the_same_snapshot_and_a_change_gives_another(self):
        one, _ = run.snapshot_tree(self.fx, self.scratch, 1)
        two, _ = run.snapshot_tree(self.fx, self.scratch, 2)
        self.assertEqual(one, two)
        self.assertEqual(one, self.base)  # nothing changed since the first commit
        (self.fx / 'src' / 'app.py').write_text('changed\n')
        self.assertNotEqual(run.snapshot_tree(self.fx, self.scratch, 3)[0], one)

    def diff(self, step, before, after):
        return run.step_diff(self.fx, self.scratch, step, before, after)

    def test_each_step_is_compared_with_the_step_before_not_the_first_commit(self):
        app = self.fx / 'src' / 'app.py'
        app.write_text('def f():\n    return 1\n\n\ndef g():\n    return 3\n')  # step 1: +4 lines
        one, _ = run.snapshot_tree(self.fx, self.scratch, 1)
        (self.fx / 'README.md').write_text('readme\nmore\n')  # step 2: a document line, and one code line out
        app.write_text('def f():\n    return 1\n\n\ndef g():\n')
        two, _ = run.snapshot_tree(self.fx, self.scratch, 2)
        first, second = self.diff(1, self.base, one), self.diff(2, one, two)
        self.assertEqual((first['added'], first['deleted'], first['changed_files'], first['files']), (4, 0, 1, [[4, 0, 'src/app.py']]))
        self.assertEqual(sorted(second['files']), sorted([[0, 1, 'src/app.py'], [1, 0, 'README.md']]))
        self.assertEqual((second['added'], second['deleted'], second['changed_files']), (1, 1, 2))  # not 5 and 1: step 1's lines are not counted again
        self.assertEqual((second['from'], second['to'], second['reason']), (one, two, None))

    def test_a_step_that_changed_nothing_records_zeros_not_none(self):
        (self.fx / 'src' / 'app.py').write_text('x\n')
        one, _ = run.snapshot_tree(self.fx, self.scratch, 1)
        two, _ = run.snapshot_tree(self.fx, self.scratch, 2)
        d = self.diff(2, one, two)
        self.assertEqual((d['added'], d['deleted'], d['changed_files'], d['files'], d['reason']), (0, 0, 0, [], None))

    def test_bytecode_and_binary_files_are_counted_as_diff_stats_counts_them(self):
        (self.fx / 'src' / '__pycache__').mkdir()
        (self.fx / 'src' / '__pycache__' / 'app.cpython-312.pyc').write_bytes(b'\0\1')
        (self.fx / 'logo.png').write_bytes(b'\x89PNG\0\0')
        one, _ = run.snapshot_tree(self.fx, self.scratch, 1)
        d = self.diff(1, self.base, one)
        self.assertEqual(d['files'], [[0, 0, 'logo.png']])  # the cache is left out, the binary file is 0/0
        # the same files, as the whole-run figure sees them
        self.assertEqual(sorted(p for _, p in run.diff_stats(self.fx)['untracked']), ['logo.png'])

    def test_a_missing_snapshot_gives_none_and_a_reason_never_zeros(self):
        d = run.step_diff(self.fx, self.scratch, 2, self.base, None, 'git add exited 128: boom')
        self.assertEqual((d['added'], d['deleted'], d['changed_files'], d['files']), (None, None, None, None))
        self.assertIn('boom', d['reason'])
        d = run.step_diff(self.fx, self.scratch, 3, None, self.base)
        self.assertEqual((d['added'], d['files']), (None, None))
        self.assertIn('the step before has no snapshot', d['reason'])
        self.assertIn('first commit', run.step_diff(self.fx, self.scratch, 1, None, self.base)['reason'])

    def test_a_snapshot_that_cannot_be_taken_returns_a_reason_and_never_raises(self):
        broken = Path(self.tmp.name) / 'not-a-repo'
        broken.mkdir()
        tree_id, why = run.snapshot_tree(broken, self.scratch, 1)
        self.assertIsNone(tree_id)
        self.assertTrue(why)
        with unittest.mock.patch.object(run, 'snapshot_git', side_effect=OSError('disk on fire')):
            self.assertEqual(run.snapshot_tree(self.fx, self.scratch, 1), (None, 'OSError: disk on fire'))
            self.assertIn('disk on fire', run.step_diff(self.fx, self.scratch, 2, self.base, 'a' * 40)['reason'])
        with unittest.mock.patch.object(run, 'snapshot_git', return_value=subprocess.CompletedProcess([], 128, '', 'fatal: nope')):
            tree_id, why = run.snapshot_tree(self.fx, self.scratch, 1)
            self.assertEqual((tree_id, why), (None, 'git add exited 128: fatal: nope'))
        self.assertEqual(list(self.scratch.glob('index-*')), [])

    def test_the_first_commit_is_read_before_the_agent_can_rewrite_history(self):
        self.assertEqual(self.base, git_in(self.fx, 'rev-parse', 'HEAD^{tree}').strip())
        self.assertIsNone(run.first_commit_tree(Path(self.tmp.name)))


FAKE_CLI = '''#!/usr/bin/env python3
import json, os, sys, time
mode, pidfile = sys.argv[1], sys.argv[2]
open(pidfile, 'w').write(str(os.getpid()))
def emit(event):
    print(json.dumps(event), flush=True)
if mode == 'exit':
    emit({'type': 'result', 'result': 'done'}); sys.stderr.write('warn\\n'); sys.exit(0)
if mode == 'hang':
    emit({'type': 'system', 'subtype': 'init'}); emit({'type': 'result', 'result': 'done'}); time.sleep(300)
if mode == 'continues':
    emit({'type': 'result', 'result': 'first'}); emit({'type': 'assistant', 'message': {}}); time.sleep(300)
if mode == 'rearm':
    emit({'type': 'result', 'result': 'first'}); emit({'type': 'assistant', 'message': {}}); emit({'type': 'result', 'result': 'second'}); time.sleep(300)
if mode == 'silent':
    emit({'type': 'assistant', 'message': {}}); time.sleep(300)
if mode == 'child':
    import subprocess
    kid = subprocess.Popen(['sleep', '300']); open(pidfile + '.child', 'w').write(str(kid.pid))
    emit({'type': 'result', 'result': 'done'}); time.sleep(300)
'''


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # a killed child waits to be reaped as a zombie until its parent collects it; that is not running
    status = Path(f'/proc/{pid}/stat')
    return not status.is_file() or status.read_text().rsplit(')', 1)[1].split()[0] != 'Z'


class WorkflowAndHandoffKeys(unittest.TestCase):
    """The arm options `workflow` and `handoff`: validation, amendment, the harness's wording, and the small rules run_one uses."""

    def errors(self, **over):
        with self.assertRaises(run.PlanError) as cm:
            run.parse_plan(plan(arm('w', agent='claude@fake-model', effort='low', **over)))
        return str(cm.exception)

    def parsed(self, **over):
        return run.parse_plan(plan(arm('w', agent='claude@fake-model', effort='low', **over)))['arms'][0]

    def test_both_are_off_by_default_and_fixed_for_an_amendment(self):
        a = self.parsed()
        self.assertEqual((a['workflow'], a['handoff']), (None, None))
        for key in ('workflow', 'handoff'):
            self.assertIn(key, run.ARM_KEYS)
            self.assertIn(key, run.FIXED_ARM_KEYS)

    def test_a_workflow_is_one_of_the_two(self):
        for name in run.WORKFLOWS:
            self.assertEqual(self.parsed(workflow=name)['workflow'], name)
        for bad in ('plan', 'Plan-First', True, 1, ['plan-first'], ''):
            self.assertIn("workflow", self.errors(workflow=bad), bad)
        self.assertIn('plan-first, plan-tasks', self.errors(workflow='plan-later'))

    def test_a_handoff_is_completed_with_the_arms_effort_and_checked(self):
        h = self.parsed(handoff={'after_step': 2, 'agent': 'claude@cheap-model'})['handoff']
        self.assertEqual(h, {'after_step': 2, 'agent': 'claude@cheap-model', 'effort': 'low'})
        h = self.parsed(handoff={'after_step': 1, 'agent': 'claude@cheap-model', 'effort': 'high'})['handoff']
        self.assertEqual(h['effort'], 'high')
        for bad, why in (('x', 'handoff must be null or'), ({'after_step': 1}, 'handoff.agent'),
                         ({'after_step': 1, 'agent': 'claude'}, 'handoff.agent'),
                         ({'after_step': 1, 'agent': 'nobody@m'}, 'handoff.agent'),
                         ({'after_step': 0, 'agent': 'claude@m'}, 'handoff.after_step'),
                         ({'after_step': -1, 'agent': 'claude@m'}, 'handoff.after_step'),
                         ({'after_step': True, 'agent': 'claude@m'}, 'handoff.after_step'),
                         ({'after_step': '1', 'agent': 'claude@m'}, 'handoff.after_step'),
                         ({'agent': 'claude@m'}, 'handoff.after_step'),
                         ({'after_step': 1, 'agent': 'claude@m', 'effort': 'extreme'}, 'handoff.effort'),
                         ({'after_step': 1, 'agent': 'claude@m', 'when': 1}, "unknown key(s) 'when'")):
            self.assertIn(why, self.errors(handoff=bad), bad)

    def test_a_handoff_to_another_cli_is_refused_for_now_with_the_reason(self):
        message = self.errors(handoff={'after_step': 1, 'agent': 'codex@gpt-6.1-terra'})
        self.assertIn('different CLI', message)
        self.assertIn('one CLI only', message)
        self.assertIn('claude@fake-model', message)

    def test_an_antigravity_handoff_must_name_its_own_effort(self):
        ok = run.parse_plan(plan(arm('w', agent='agy@gemini-3.8-flash-medium', effort='medium',
                                     handoff={'after_step': 1, 'agent': 'agy@gemini-3.8-flash-medium'})))
        self.assertEqual(ok['arms'][0]['handoff']['effort'], 'medium')
        with self.assertRaises(run.PlanError) as cm:
            run.parse_plan(plan(arm('w', agent='agy@gemini-3.8-flash-medium', effort='medium',
                                    handoff={'after_step': 1, 'agent': 'agy@gemini-3.8-flash-high'})))
        self.assertIn('names effort high', str(cm.exception))

    def test_combinations(self):
        self.assertIn('cannot be combined', self.errors(workflow='plan-first', forced_audit=True))
        self.assertIn('cannot be combined', self.errors(workflow='plan-tasks', forced_audit=True))
        self.assertIn('forced_audit', self.errors(handoff={'after_step': 1, 'agent': 'claude@m'}, forced_audit=True))
        self.assertTrue(self.parsed(workflow='plan-first', fresh_turns=True)['fresh_turns'])
        self.assertIn('already starts every step in a fresh session', self.errors(workflow='plan-tasks', fresh_turns=True))
        both = self.parsed(workflow='plan-tasks', handoff={'after_step': 1, 'agent': 'claude@m'})
        self.assertEqual((both['workflow'], both['handoff']['after_step']), ('plan-tasks', 1))

    def test_followups_is_checked_and_needs_a_workflow(self):
        self.assertIsNone(self.parsed(workflow='plan-first')['followups'], 'follow-ups are sent unchanged unless the plan says otherwise')
        self.assertEqual(self.parsed(workflow='plan-first', followups='new-request')['followups'], 'new-request')
        self.assertIn("followups 'marked' must be null or one of new-request", self.errors(workflow='plan-first', followups='marked'))
        self.assertIn('so it needs a workflow', self.errors(followups='new-request'))
        self.assertIn('followups', run.FIXED_ARM_KEYS, 'an amended plan may not change it')

    def test_an_amended_plan_cannot_change_either_key(self):
        old = run.parse_plan(plan(arm('w', agent='claude@fake-model', scenarios=['S1']), seed=5))
        for over in ({'workflow': 'plan-first'}, {'handoff': {'after_step': 1, 'agent': 'claude@m'}}):
            new = run.parse_plan(plan(arm('w', agent='claude@fake-model', scenarios=['S1', 'S2'], **over), seed=5))
            problems = run.amendment_problems(old, new)
            self.assertEqual(len(problems), 1, problems)
            self.assertIn(next(iter(over)) + ' changed', problems[0])
        same = run.parse_plan(plan(arm('w', agent='claude@fake-model', scenarios=['S1', 'S2']), seed=5))
        self.assertEqual(run.amendment_problems(old, same), [])

    def test_a_plan_locked_before_the_keys_existed_still_continues(self):
        old = run.parse_plan(plan(arm('w', agent='claude@fake-model', scenarios=['S1']), seed=5))
        for key in ('workflow', 'handoff'):
            old['arms'][0].pop(key)  # the lock an older run.py wrote
        new = run.parse_plan(plan(arm('w', agent='claude@fake-model', scenarios=['S1', 'S2']), seed=5))
        self.assertEqual(run.amendment_problems(old, new), [])
        with tempfile.TemporaryDirectory() as tmp:
            run.claim_out(Path(tmp), old, 'a' * 64, 5)
            run.claim_out(Path(tmp), new, 'a' * 64, 5)  # the same file, resolved with the new defaults, is the same plan

    def test_the_wording_is_one_text_that_names_no_guidance_file_and_is_recorded(self):
        wording = run.workflow_prompts()
        text = '\n'.join(str(v) for v in wording.values())
        for name in ('AGENTS.md', 'CLAUDE.md', 'GEMINI.md', 'DESIGN_DOC', 'PROJECT_PROFILE', 'copilot-instructions', '.github', 'guidance', 'docs/'):
            self.assertNotIn(name, text)
        self.assertEqual((wording['dir'], wording['done'], wording['plan_tasks'], wording['max_tasks']), ('agent-plan', 'PLAN COMPLETE', 10, 15))
        self.assertEqual((run.WORKFLOW_PLAN_TASKS, run.WORKFLOW_MAX_TASKS), (10, 15))
        self.assertIn('at most 10 tasks', run.WORKFLOW_PLAN_HEAD)
        self.assertIn('A question for the owner is not a task', run.WORKFLOW_PLAN_HEAD)
        for text in (run.WORKFLOW_IMPLEMENT_HEAD, run.WORKFLOW_TASK_PROMPT):  # nobody answers during a run, and the wording says so
            self.assertIn('The owner has not answered any question in agent-plan/SPEC.md', text)
            self.assertIn('does not wait on an answer', text)
        for part in ('agent-plan/SPEC.md', 'agent-plan/PLAN.md', 'agent-plan/TASKS.md'):
            self.assertIn(part, run.WORKFLOW_PLAN_HEAD)
            self.assertIn(part, run.WORKFLOW_TASK_PROMPT)
        self.assertIn('not project documentation', run.WORKFLOW_PLAN_HEAD)
        self.assertTrue(run.WORKFLOW_PLAN_HEAD.rstrip().endswith('The request:'))
        self.assertTrue(run.WORKFLOW_TASK_PROMPT.endswith('\nPLAN COMPLETE'))
        self.assertTrue(run.WORKFLOW_IMPLEMENT_HEAD.rstrip().endswith('again:'))

    def test_the_completion_line_must_be_the_last_non_empty_line_exactly(self):
        for reply in ('PLAN COMPLETE', 'No task remains.\nPLAN COMPLETE', 'PLAN COMPLETE\n\n  ', '  PLAN COMPLETE  \n'):
            self.assertTrue(run.workflow_done(reply), reply)
        for reply in ('', None, 'Task 1 done.', 'PLAN COMPLETE\nThanks', 'plan complete', '**PLAN COMPLETE**', 'PLAN COMPLETE.',
                      'the PLAN COMPLETE line', 'PLAN INCOMPLETE'):
            self.assertFalse(run.workflow_done(reply), reply)

    def test_which_agent_and_which_session_each_step_gets(self):
        handoff = {'after_step': 2, 'agent': 'claude@cheap', 'effort': 'low'}
        self.assertEqual([run.step_agent_for('claude@big', 'high', handoff, n) for n in (1, 2, 3, 4)],
                         [('claude@big', 'high')] * 2 + [('claude@cheap', 'low')] * 2)
        self.assertEqual(run.step_agent_for('claude@big', 'high', None, 9), ('claude@big', 'high'))
        self.assertEqual([run.opens_session(n, False, handoff) for n in (1, 2, 3, 4)], [True, False, True, False])
        self.assertEqual([run.opens_session(n, True, handoff) for n in (1, 2, 3)], [True, True, True])
        self.assertEqual([run.opens_session(n, False, None) for n in (1, 2, 3)], [True, False, False])

    def test_the_requested_model_is_compared_with_the_observed_one(self):
        self.assertTrue(run.model_matches('gpt-6.1-terra', 'gpt-6.1-terra'))
        self.assertTrue(run.model_matches('opus', 'claude-opus-5-5-20261101'))
        self.assertFalse(run.model_matches('gpt-6.1-terra', 'gpt-6.1-sol'))
        self.assertIsNone(run.model_matches(None, 'gpt-6.1-sol'), 'the CLI default model: nothing was asked for')
        self.assertIsNone(run.model_matches('gpt-6.1-sol', None), 'a CLI that reports none')


class StandInOwnerKeys(unittest.TestCase):
    """The arm option `answers`: validation, amendment, the wording, and the small rules around the stand-in owner."""

    OWNER = {'agent': 'claude@owner-model'}

    def parsed(self, **over):
        return run.parse_plan(plan(arm('w', agent='claude@fake-model', effort='low', **{'workflow': 'plan-first', **over})))['arms'][0]

    def errors(self, **over):
        with self.assertRaises(run.PlanError) as cm:
            run.parse_plan(plan(arm('w', agent='claude@fake-model', effort='low', **{'workflow': 'plan-first', **over})))
        return str(cm.exception)

    def test_it_is_off_by_default_and_fixed_for_an_amendment(self):
        self.assertIsNone(self.parsed()['answers'])
        self.assertIn('answers', run.ARM_KEYS)
        self.assertIn('answers', run.FIXED_ARM_KEYS)
        self.assertEqual(run.arm_defaults()['answers'], None)

    def test_a_sound_option_is_completed_with_the_arms_effort_the_spec_variant_and_no_notes(self):
        self.assertEqual(self.parsed(answers=dict(self.OWNER))['answers'],
                         {'agent': 'claude@owner-model', 'effort': 'low', 'variant': 'spec', 'notes': None})
        full = {'agent': 'claude@owner-model', 'effort': 'high', 'variant': 'nodocs', 'notes': '/abs/notes'}
        self.assertEqual(self.parsed(answers=dict(full))['answers'], full)
        for workflow in run.WORKFLOWS:
            self.assertEqual(self.parsed(workflow=workflow, answers=dict(self.OWNER))['workflow'], workflow)

    def test_a_relative_notes_folder_is_relative_to_the_plan_file_like_an_overlay(self):
        parsed = run.parse_plan(plan(arm('w', agent='claude@m', workflow='plan-first', answers={**self.OWNER, 'notes': 'notes/here'})), base_dir='/studies/one')
        self.assertEqual(parsed['arms'][0]['answers']['notes'], '/studies/one/notes/here')

    def test_what_is_refused_and_why(self):
        for bad, why in (('x', 'answers must be null or'), ([], 'answers must be null or'), ({}, 'answers.agent'),
                         ({'agent': 'claude'}, 'answers.agent'), ({'agent': 'nobody@m'}, 'answers.agent'),
                         ({'agent': 'claude@'}, 'answers.agent'), ({'agent': 5}, 'answers.agent'),
                         ({**self.OWNER, 'effort': 'extreme'}, 'answers.effort'),
                         ({**self.OWNER, 'variant': ''}, 'answers.variant'), ({**self.OWNER, 'variant': '../x'}, 'answers.variant'),
                         ({**self.OWNER, 'variant': 3}, 'answers.variant'),
                         ({**self.OWNER, 'notes': ''}, 'answers.notes'), ({**self.OWNER, 'notes': 3}, 'answers.notes'),
                         ({**self.OWNER, 'when': 1}, "unknown key(s) 'when'")):
            self.assertIn(why, self.errors(answers=bad), bad)

    def test_it_needs_a_workflow(self):
        for workflow in (None, ...):  # null, and left out
            self.assertIn('answers needs a workflow', self.errors(workflow=workflow, answers=dict(self.OWNER)))

    def test_the_stand_in_is_on_the_arms_own_cli(self):
        message = self.errors(answers={'agent': 'codex@gpt-6.1-terra'})
        self.assertIn('different CLI', message)
        self.assertIn('claude@fake-model', message)
        self.assertIn('per CLI', message)

    def test_an_antigravity_stand_in_must_name_its_own_effort(self):
        ok = run.parse_plan(plan(arm('w', agent='agy@gemini-3.8-flash-medium', effort='medium', workflow='plan-first',
                                     answers={'agent': 'agy@gemini-3.8-flash-medium'})))
        self.assertEqual(ok['arms'][0]['answers']['effort'], 'medium')
        with self.assertRaises(run.PlanError) as cm:
            run.parse_plan(plan(arm('w', agent='agy@gemini-3.8-flash-medium', effort='medium', workflow='plan-first',
                                    answers={'agent': 'agy@gemini-3.8-flash-high'})))
        self.assertIn('names effort high', str(cm.exception))

    def test_an_amended_plan_cannot_change_it_and_a_lock_from_before_it_existed_still_continues(self):
        old = run.parse_plan(plan(arm('w', agent='claude@fake-model', scenarios=['S1'], workflow='plan-first'), seed=5))
        new = run.parse_plan(plan(arm('w', agent='claude@fake-model', scenarios=['S1', 'S2'], workflow='plan-first', answers=dict(self.OWNER)), seed=5))
        problems = run.amendment_problems(old, new)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn('answers changed', problems[0])
        old['arms'][0].pop('answers')  # the lock an older run.py wrote
        same = run.parse_plan(plan(arm('w', agent='claude@fake-model', scenarios=['S1', 'S2'], workflow='plan-first'), seed=5))
        self.assertEqual(run.amendment_problems(old, same), [])

    def test_the_notes_folder_must_exist(self):
        with tempfile.TemporaryDirectory() as tmp:
            parsed = run.parse_plan(plan(arm('w', agent='claude@m', workflow='plan-first', answers={**self.OWNER, 'notes': str(Path(tmp) / 'no-such')})))
            with self.assertRaises(run.PlanError) as cm:
                run.check_plan_environment(parsed)
            self.assertIn('answers.notes', str(cm.exception))
            run.check_plan_environment(run.parse_plan(plan(arm('w', agent='claude@m', workflow='plan-first', answers={**self.OWNER, 'notes': tmp}))))

    def test_the_wording_is_exactly_the_agreed_text_and_the_old_wording_is_untouched(self):
        self.assertEqual(run.WORKFLOW_OWNER_HEAD, (
            "You are standing in for the owner of a software project. An engineer has planned a change and may have put questions to "
            "you. Below are what you know and have decided about the change, the engineer's plan notes, and the engineer's message to "
            "you. Answer each question the engineer put to the owner, in one or two sentences each, using only what you know as given "
            "below. Where what you know says a point is not decided, answer 'Not decided yet.' for it and add nothing. Where what you "
            "know says nothing about a point, answer 'No instruction from me: go by what the project's documents and code already "
            "say, and leave it open if they do not settle it.' Do not answer what was not asked, do not volunteer other requirements, "
            "and do not write code. Reply with a numbered list: each item the question in a few words, then your answer. If the "
            "engineer asked the owner nothing, reply with exactly this line:\nNO QUESTIONS"))
        d = 'agent-plan'
        self.assertEqual(run.WORKFLOW_IMPLEMENT_ANSWERED_HEAD, (
            f"The owner has read {d}/SPEC.md and answered its questions in {d}/ANSWERS.md. Read the answers and bring {d}/SPEC.md, "
            f"{d}/PLAN.md and {d}/TASKS.md in line with them first: a task that waited on a question the owner has now answered no "
            "longer waits; where the owner gives no instruction on a point, settle it from the project's documents and code if they "
            "settle it; where the owner says a point is not decided yet, the tasks that depend on it still wait. Then carry out "
            f"{d}/TASKS.md in order: do every task that does not wait on an answer and leave the others. Keep {d}/SPEC.md, {d}/PLAN.md "
            f"and {d}/TASKS.md current as you go: mark a task done when its check passes, and note anything you learn or change.\n\n"
            "The original request, again:\n\n"))
        self.assertEqual(run.WORKFLOW_TASK_ANSWERED_PROMPT, (
            f"This work was planned in {d}/SPEC.md, {d}/PLAN.md and {d}/TASKS.md, and the owner answered the plan's questions in "
            f"{d}/ANSWERS.md. Read all four. If {d}/TASKS.md still marks a task as waiting on a question the owner has answered, correct "
            "the three plan files first; where the owner gives no instruction on a point, settle it from the project's documents and "
            "code if they settle it; where the owner says a point is not decided yet, the tasks that depend on it still wait. Then "
            f"do the first task in {d}/TASKS.md that is not marked done and does not wait on an answer, check it the way the task "
            f"says, mark it done in {d}/TASKS.md, and stop: do not start the next task. If no such task remains, make no change and "
            "end your reply with this exact line:\nPLAN COMPLETE"))
        # 285 saved runs were made with these four: their text may never change (sha256 of each, taken before the option existed)
        for name, digest in (('WORKFLOW_PLAN_HEAD', '6ad589d540b9dc7367a28c1acc3c249a79af9dd9a0a06f485e63fc404d20f3f3'),
                             ('WORKFLOW_IMPLEMENT_HEAD', '28866697ab78e05a2b78f9daa6de628346007849875b42387832345d61e67d35'),
                             ('WORKFLOW_TASK_PROMPT', '29dff97a468cb0d4d3c8153ea5196f0ad6200766511630ae5ec149209e4878c0'),
                             ('WORKFLOW_REPORT_HEAD', '2167dee9a8b132c4773b86136878299f38c54b6dcea96e9bbc070fb8b9cf33a7')):
            self.assertEqual(hashlib.sha256(getattr(run, name).encode()).hexdigest(), digest, name)
        text = '\n'.join([run.WORKFLOW_OWNER_HEAD, run.WORKFLOW_IMPLEMENT_ANSWERED_HEAD, run.WORKFLOW_TASK_ANSWERED_PROMPT])
        for name in ('AGENTS.md', 'CLAUDE.md', 'GEMINI.md', 'DESIGN_DOC', 'PROJECT_PROFILE', 'copilot-instructions', '.github', 'docs/'):
            self.assertNotIn(name, text)

    def test_the_recorded_wording_grows_only_for_an_arm_with_the_option(self):
        plain = run.workflow_prompts()
        self.assertEqual(sorted(plain), ['dir', 'done', 'implement', 'max_tasks', 'plan', 'plan_tasks', 'report', 'task'])
        self.assertEqual(run.workflow_prompts(False), plain)
        with_owner = run.workflow_prompts(True)
        self.assertEqual({k: v for k, v in with_owner.items() if k in plain}, plain)
        self.assertEqual((with_owner['owner'], with_owner['implement_answered'], with_owner['task_answered']),
                         (run.WORKFLOW_OWNER_HEAD, run.WORKFLOW_IMPLEMENT_ANSWERED_HEAD, run.WORKFLOW_TASK_ANSWERED_PROMPT))

    def test_the_stand_ins_prompt_is_its_head_what_it_knows_the_plan_notes_and_the_engineers_message(self):
        prompt, spec_cut, reply_cut = run.owner_prompt('THE SHEET', 'SPEC TEXT\n', 'MESSAGE\n')
        self.assertEqual(prompt, run.WORKFLOW_OWNER_HEAD + '\n\n# What you know\n\nTHE SHEET\n\n# The engineer\'s plan notes (agent-plan/SPEC.md)'
                                 '\n\nSPEC TEXT\n\n# The engineer\'s message to you\n\nMESSAGE')
        self.assertEqual((spec_cut, reply_cut), (False, False))
        missing, _, _ = run.owner_prompt('S', None, 'm')
        self.assertIn('(the engineer wrote no SPEC.md)', missing)
        self.assertIn('(the engineer wrote no SPEC.md)', run.owner_prompt('S', ' \n', 'm')[0], 'a blank file is none')
        silent, _, _ = run.owner_prompt('S', 'x', '  \n')
        self.assertIn('(the engineer sent no message)', silent)
        big, spec_cut, reply_cut = run.owner_prompt('S', '§' * (run.OWNER_TEXT_CAP + 500), '¶' * run.OWNER_TEXT_CAP)
        self.assertEqual((spec_cut, reply_cut), (True, False))
        self.assertEqual((big.count('§'), big.count('¶')), (run.OWNER_TEXT_CAP, run.OWNER_TEXT_CAP))
        self.assertIn('500 more characters', big)

    def test_the_stand_in_says_nothing_was_asked_only_with_its_last_line_exactly(self):
        for reply in ('NO QUESTIONS', 'Nothing was put to me.\nNO QUESTIONS', 'NO QUESTIONS\n\n  ', '  NO QUESTIONS  \n'):
            self.assertTrue(run.owner_no_questions(reply), reply)
            self.assertEqual(run.owner_answers_file(reply), "# Owner's answers\n\nThe plan asked the owner no question.\n")
        for reply in ('', None, '1. Cache: Redis.', 'NO QUESTIONS\nbut one thing', 'no questions', 'NO QUESTIONS.', '**NO QUESTIONS**'):
            self.assertFalse(run.owner_no_questions(reply), reply)
        self.assertEqual(run.owner_answers_file('1. Cache: Redis.\n2. Expiry: Not decided yet.\n'),
                         "# Owner's answers\n\n1. Cache: Redis.\n2. Expiry: Not decided yet.\n")

    def test_a_codex_stand_in_may_run_outside_a_git_repository_and_no_other_command_changes(self):
        with unittest.mock.patch.object(run, 'agent_cmd', wraps=run.agent_cmd) as spy:
            codex = run.owner_cmd('codex@gpt-6.1-terra', 'p', Path('/l'), Path('/scratch'), 'low')
            self.assertEqual(spy.call_args.args[2], None, 'a new session, never a resumed one')
        self.assertEqual(codex[codex.index('exec') + 1], '--skip-git-repo-check')
        self.assertEqual(codex.count('--skip-git-repo-check'), 1)
        self.assertEqual(codex[-1], 'p')
        for agent in ('claude@m', 'copilot@gpt-6.1-sol', 'agy@gemini-4-neon-low'):
            self.assertNotIn('--skip-git-repo-check', run.owner_cmd(agent, 'p', Path('/l'), Path('/scratch'), 'low'))
        self.assertNotIn('--add-dir', run.owner_cmd('copilot@gpt-6.1-sol', 'p', Path('/l'), Path('/scratch'), 'low'), 'it is shown no guidance')


class AnswerSheets(unittest.TestCase):
    """Which scenario a stand-in owner answers from, for this repository's scenarios and for a catalog's task and variant."""

    @classmethod
    def setUpClass(cls):
        cls.all_s = run.scenarios(run.REPO)
        cls.root = tempfile.TemporaryDirectory()
        cls.catalog = run.scenarios(run.REPO, catalog=write_answers_catalog(Path(cls.root.name) / 'c'))

    @classmethod
    def tearDownClass(cls):
        cls.root.cleanup()

    def test_task_and_variant_come_from_the_catalog_or_from_a_brief_or_detailed_id(self):
        self.assertEqual(run.scenario_task_variant(self.catalog['Q1-spec']), ('Q1', 'spec'))
        self.assertEqual(run.scenario_task_variant(self.all_s['S34-brief']), ('S34', 'short'))
        self.assertEqual(run.scenario_task_variant(self.all_s['S34-detailed']), ('S34', 'spec'))
        self.assertEqual(run.scenario_task_variant({'id': 'X-1', 'task': 'X', 'variant': 'nodocs'}), ('X', 'nodocs'))
        self.assertEqual(run.scenario_task_variant({'id': 'Z-brief', 'task': 'Z', 'variant': 'spec'}), ('Z', 'spec'), "the catalog's own fields win")
        for plain in (self.all_s['S35'], self.all_s['S1'], {'id': '-brief'}, {'id': 'a/b-brief'}, {'id': 'A-1', 'task': 'a/b', 'variant': 'short'}):
            self.assertEqual(run.scenario_task_variant(plain), (None, None), plain)

    def test_a_catalog_scenario_is_answered_from_the_sibling_of_its_task(self):
        self.assertEqual(run.answer_sheet_source(self.catalog, 'Q1-short', 'spec'), ('Q1-spec', None))
        self.assertEqual(run.answer_sheet_source(self.catalog, 'Q1-spec', 'short'), ('Q1-short', None))

    def test_a_built_in_brief_scenario_is_answered_from_its_detailed_one(self):
        for n in (30, 31, 32, 33, 34, 36):
            self.assertEqual(run.answer_sheet_source(self.all_s, f'S{n}-brief', 'spec'), (f'S{n}-detailed', None))
        self.assertEqual(run.answer_sheet_source(self.all_s, 'S34-detailed', 'short'), ('S34-brief', None))

    def test_a_scenario_without_the_sibling_or_that_is_the_sheet_itself_is_a_plan_error(self):
        _, why = run.answer_sheet_source(self.catalog, 'Q2-short', 'spec')
        self.assertIn("answers: scenario Q2-short has no 'spec' variant of its task to answer from", why)
        _, why = run.answer_sheet_source(self.all_s, 'S35', 'spec')
        self.assertIn("answers: scenario S35 has no 'spec' variant of its task to answer from", why)
        _, why = run.answer_sheet_source(self.all_s, 'S1', 'spec')
        self.assertIn("answers: scenario S1 has no 'spec' variant", why)
        _, why = run.answer_sheet_source(self.catalog, 'Q3-spec', 'spec')
        self.assertIn("answers: scenario Q3-spec is itself the 'spec' variant", why)
        _, why = run.answer_sheet_source(self.all_s, 'S34-detailed', 'spec')
        self.assertIn("scenario S34-detailed is itself the 'spec' variant", why)
        _, why = run.answer_sheet_source(self.catalog, 'Q1-short', 'nodocs')
        self.assertIn("has no 'nodocs' variant", why)
        twin = {**self.catalog, 'Q1-spec-copy': {**self.catalog['Q1-spec'], 'id': 'Q1-spec-copy'}}
        self.assertIn('more than one', run.answer_sheet_source(twin, 'Q1-short', 'spec')[1])

    def test_resolve_plan_names_every_scenario_that_cannot_be_answered_before_anything_runs(self):
        parsed = run.parse_plan(plan(arm('a', agent='claude@m', workflow='plan-first', answers={'agent': 'claude@o'}, scenarios=['Q1-short', 'Q2-short']),
                                     arm('b', agent='claude@m', workflow='plan-tasks', answers={'agent': 'claude@o'}, scenarios=['Q3-spec']),
                                     arm('c', agent='claude@m', workflow='plan-tasks', scenarios=['Q2-short'])))
        with self.assertRaises(run.PlanError) as cm:
            run.resolve_plan(parsed, self.catalog, {})
        message = str(cm.exception)
        self.assertIn("arm a: answers: scenario Q2-short has no 'spec' variant of its task to answer from", message)
        self.assertIn("arm b: answers: scenario Q3-spec is itself the 'spec' variant", message)
        self.assertNotIn('Q1-short', message)
        self.assertNotIn('arm c', message, 'an arm without the option needs no sibling')
        ok = run.parse_plan(plan(arm('a', agent='claude@m', workflow='plan-first', answers={'agent': 'claude@o'}, scenarios=['S34-brief', 'S30-brief'])))
        arms, _ = run.resolve_plan(ok, self.all_s, {})
        self.assertEqual(arms[0]['scenarios'], ['S34-brief', 'S30-brief'])
        bad = run.parse_plan(plan(arm('a', agent='claude@m', workflow='plan-first', answers={'agent': 'claude@o'}, scenarios=['S35'])))
        with self.assertRaises(run.PlanError) as cm:
            run.resolve_plan(bad, self.all_s, {})
        self.assertIn('S35', str(cm.exception))

    def test_the_sheet_is_the_siblings_first_prompt_with_the_notes_file_after_it(self):
        with tempfile.TemporaryDirectory() as notes:
            answers = {'agent': 'claude@o', 'effort': 'low', 'variant': 'spec', 'notes': notes}
            bare = run.answer_sheet(self.catalog, 'Q1-short', answers, '/shown')
            self.assertEqual(bare['text'], self.catalog['Q1-spec']['prompt'])
            self.assertEqual((bare['scenario'], bare['task'], bare['variant'], bare['notes_used']), ('Q1-spec', 'Q1', 'spec', False))
            (Path(notes) / 'Q1.md').write_text('Decision: errors are never cached.\n')
            noted = run.answer_sheet(self.catalog, 'Q1-short', answers, '/shown')
            self.assertEqual(noted['text'], self.catalog['Q1-spec']['prompt'] + '\n\nDecision: errors are never cached.')
            self.assertTrue(noted['notes_used'])
            (Path(notes) / 'Q1.md').write_text('z' * (run.OWNER_TEXT_CAP + 10))
            cut = run.answer_sheet(self.catalog, 'Q1-short', answers, '/shown')
            self.assertTrue(cut['notes_cut'])
            self.assertEqual(run.answer_sheet(self.catalog, 'Q1-short', {**answers, 'notes': None}, '/shown')['text'], bare['text'])
            with self.assertRaises(run.PlanError):
                run.answer_sheet(self.catalog, 'Q3-spec', answers, '/shown')

    def test_a_built_in_sheet_is_the_detailed_prompt_with_the_guidance_folder_filled_in(self):
        sheet = run.answer_sheet(self.all_s, 'S34-brief', {'agent': 'claude@o', 'effort': 'low', 'variant': 'spec', 'notes': None}, '/shown')
        self.assertEqual((sheet['scenario'], sheet['task'], sheet['text']), ('S34-detailed', 'S34', self.all_s['S34-detailed']['prompt'].strip()))


class PlanningConversationKeys(unittest.TestCase):
    """answers.rounds, answers.mode and answers.reference: validation, the wording, each round's prompt, and the small rules the
    conversation uses. The defaults leave the one-round stand-in as it was (the tests of StandInOwnerKeys and the end-to-end ones)."""

    OWNER = {'agent': 'claude@owner-model'}
    FILES = {'SPEC.md': 'SPEC TEXT\n', 'PLAN.md': 'PLAN TEXT\n', 'TASKS.md': None}
    PROBE = HERE / 'testdata' / 'probe-catalog' / 'scenarios.json'  # the repository's own dummy catalog: it has reference/P01.patch and P02.patch

    def parsed(self, **answers):
        return run.parse_plan(plan(arm('w', agent='claude@fake-model', effort='low', workflow='plan-first', answers={**self.OWNER, **answers})))['arms'][0]

    def errors(self, **answers):
        with self.assertRaises(run.PlanError) as cm:
            self.parsed(**answers)
        return str(cm.exception)

    def test_the_keys_are_kept_only_where_the_plan_names_them_and_default_to_the_one_round_sheet(self):
        self.assertEqual(self.parsed()['answers'], {'agent': 'claude@owner-model', 'effort': 'low', 'variant': 'spec', 'notes': None},
                         'a plan that does not name them completes to what it always did')
        self.assertEqual(run.owner_options(None), (1, 'sheet', False))
        self.assertEqual(run.owner_options(self.parsed()['answers']), (1, 'sheet', False))
        named = self.parsed(rounds=3, mode='owner', reference=True)['answers']
        self.assertEqual((named['rounds'], named['mode'], named['reference']), (3, 'owner', True))
        self.assertEqual(run.owner_options(named), (3, 'owner', True))
        for key in ('rounds', 'mode', 'reference'):
            self.assertIn(key, run.ANSWERS_KEYS)

    def test_rounds_mode_and_reference_are_checked(self):
        for rounds in (1, 2, 5):
            self.assertEqual(self.parsed(rounds=rounds)['answers']['rounds'], rounds)
        for bad in (0, 6, -1, True, False, '2', 2.5, None, [2]):
            self.assertIn('answers.rounds', self.errors(rounds=bad), bad)
        self.assertIn('from 1 to 5', self.errors(rounds=6))
        for mode in ('sheet', 'owner'):
            self.assertEqual(self.parsed(mode=mode)['answers']['mode'], mode)
        for bad in ('Owner', '', 3, None, 'open'):
            self.assertIn('answers.mode', self.errors(mode=bad), bad)
        for bad in ('yes', 1, 0, None, 'true'):
            self.assertIn('answers.reference must be true or false', self.errors(mode='owner', reference=bad), bad)
        self.assertTrue(self.parsed(mode='owner', reference=True)['answers']['reference'])
        self.assertFalse(self.parsed(mode='owner', reference=False)['answers']['reference'])
        self.assertFalse(self.parsed(reference=False)['answers']['reference'], 'false is always allowed')
        for answers in ({'reference': True}, {'mode': 'sheet', 'reference': True}):
            self.assertIn('only valid with answers.mode "owner"', self.errors(**answers), answers)

    def test_last_word_is_checked_and_kept_only_where_the_plan_names_it(self):
        self.assertNotIn('last_word', self.parsed()['answers'])
        for who in ('planner', 'owner'):
            self.assertEqual(self.parsed(rounds=3, last_word=who)['answers']['last_word'], who)
        for bad in ('Owner', '', 1, None, True, 'stand-in'):
            self.assertIn('answers.last_word', self.errors(last_word=bad), bad)

    def test_shows_is_checked_kept_only_where_the_plan_names_it_and_needs_the_owner_mode(self):
        self.assertIn('shows', run.ANSWERS_KEYS)
        self.assertNotIn('shows', self.parsed()['answers'], 'a plan that does not name it completes to what it always did')
        self.assertEqual(run.OWNER_SHOWS, ('plan', 'message'))
        self.assertEqual(run.owner_shows(None), 'plan')
        self.assertEqual(run.owner_shows(self.parsed()['answers']), 'plan')
        self.assertEqual(run.owner_options(self.parsed(mode='owner', shows='message')['answers']), (1, 'owner', False), 'the options keep their three values')
        for mode in ('sheet', 'owner'):
            self.assertEqual(self.parsed(mode=mode, shows='plan')['answers']['shows'], 'plan', 'plan is always allowed')
        kept = self.parsed(mode='owner', shows='message')['answers']
        self.assertEqual(kept, {'agent': 'claude@owner-model', 'effort': 'low', 'variant': 'spec', 'notes': None, 'mode': 'owner', 'shows': 'message'})
        self.assertEqual(run.owner_shows(kept), 'message')
        self.assertEqual(self.parsed(rounds=3, mode='owner', reference=True, last_word='owner', shows='message')['answers']['shows'], 'message')
        for bad in ('Message', '', 'notes', 3, None, True, ['message']):
            self.assertIn('answers.shows', self.errors(mode='owner', shows=bad), bad)
        for answers in ({'shows': 'message'}, {'mode': 'sheet', 'shows': 'message'}, {'rounds': 3, 'shows': 'message'}):
            message = self.errors(**answers)
            self.assertIn('answers.shows "message" is only valid with answers.mode "owner"', message, answers)

    def test_an_amended_plan_cannot_change_them(self):
        old = run.parse_plan(plan(arm('w', agent='claude@fake-model', scenarios=['S1'], workflow='plan-first', answers=dict(self.OWNER)), seed=5))
        for answers in ({'rounds': 2}, {'mode': 'owner'}, {'last_word': 'owner'}):
            new = run.parse_plan(plan(arm('w', agent='claude@fake-model', scenarios=['S1', 'S2'], workflow='plan-first', answers={**self.OWNER, **answers}), seed=5))
            problems = run.amendment_problems(old, new)
            self.assertEqual(len(problems), 1, problems)
            self.assertIn('answers changed', problems[0])

    def test_an_amended_plan_cannot_change_what_the_stand_in_is_shown(self):
        talking = {**self.OWNER, 'mode': 'owner'}
        old = run.parse_plan(plan(arm('w', agent='claude@fake-model', scenarios=['S1'], workflow='plan-first', answers=dict(talking)), seed=5))
        new = run.parse_plan(plan(arm('w', agent='claude@fake-model', scenarios=['S1', 'S2'], workflow='plan-first', answers={**talking, 'shows': 'message'}),
                                  seed=5))
        problems = run.amendment_problems(old, new)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn('answers changed', problems[0])
        self.assertIn("'shows': 'message'", problems[0])
        same = run.parse_plan(plan(arm('w', agent='claude@fake-model', scenarios=['S1', 'S2'], workflow='plan-first', answers=dict(talking)), seed=5))
        self.assertEqual(run.amendment_problems(old, same), [], 'a plan that never named it is unchanged')

    def test_a_handoff_after_step_one_is_said_to_come_after_the_last_revise_step(self):
        with self.assertRaises(run.PlanError) as cm:
            run.parse_plan(plan(arm('w', agent='claude@fake-model', workflow='plan-first', handoff={'after_step': 0, 'agent': 'claude@cheap'})))
        message = str(cm.exception)
        self.assertIn('revise steps', message)
        self.assertIn('belong to the plan step', message)
        self.assertIn('takes effect after the last of them', message)

    def test_the_wording_is_exactly_the_agreed_text(self):
        self.assertEqual(run.WORKFLOW_OWNER_REFERENCE_HEADING, '# The finished change as you want it (a diff, for your eyes only; it may include '
                                                               'later work you have not asked for yet)')
        self.assertEqual(run.WORKFLOW_REVISE_PROMPT, (
            'The owner has replied in agent-plan/ANSWERS.md (the latest round is last). Update agent-plan/SPEC.md, agent-plan/PLAN.md and '
            'agent-plan/TASKS.md to match what the owner said. If you still have a question for the owner, put it in agent-plan/SPEC.md and '
            'list it in your reply. If the plan is settled, end your reply with this exact line:\nPLAN SETTLED'))
        head = run.WORKFLOW_OWNER_OPEN_HEAD
        self.assertTrue(head.startswith(
            'You are the owner of a software project. An engineer is planning a change you asked for and has sent you their plan notes and a '
            'message. Below are what you know and have decided about the change, the engineer\'s plan notes, what you have already told them, '
            'and their latest message. Reply as the owner would in a planning conversation:\n- '))
        self.assertTrue(head.endswith('If there is nothing to answer and nothing in the plan you would change, reply with exactly this line:\nNOTHING TO ADD'))
        bullets = [line for line in head.splitlines() if line.startswith('- ')]
        self.assertEqual(len(bullets), 6)
        for part, bullet in zip(('Answer every question', 'Read the plan', 'what you want the result to do and why', 'Speak only to the request',
                                 "'Not decided yet.' and nothing more", "go by what the project's documents and code already say"), bullets):
            self.assertIn(part, bullet)
        self.assertIn('Do not write code', bullets[2])
        self.assertIn('do not name files', bullets[2])
        self.assertIn('even if the finished change shows an outcome', bullets[4])
        # once runs are made with them the three texts may not change either (sha256 of each, taken when the option was added)
        for name, digest in (('WORKFLOW_OWNER_OPEN_HEAD', '866f1ff3bdc22250e2658733bea11fe80f36b886bcab642a1398b766c9d1ad60'),
                             ('WORKFLOW_OWNER_REFERENCE_HEADING', '40b9ffec25f576542d2d752d78fc51b0ab2933434cad6a21ccdc374df032d286'),
                             ('WORKFLOW_REVISE_PROMPT', '49752b56f035974f3fd5e538923d3f916f7f91b0d4fa28e846ffb753f6fec687')):
            self.assertEqual(hashlib.sha256(getattr(run, name).encode()).hexdigest(), digest, name)
        text = '\n'.join([head, run.WORKFLOW_OWNER_REFERENCE_HEADING, run.WORKFLOW_REVISE_PROMPT])
        for name in ('AGENTS.md', 'CLAUDE.md', 'GEMINI.md', 'DESIGN_DOC', 'PROJECT_PROFILE', 'copilot-instructions', '.github', 'docs/'):
            self.assertNotIn(name, text)
        # the four texts of 285 saved runs and the two ANSWERED ones are not touched by this (the hashes are pinned in StandInOwnerKeys)
        self.assertEqual((run.WORKFLOW_NOTHING, run.WORKFLOW_SETTLED, run.WORKFLOW_ROUNDS_MAX, run.OWNER_REFERENCE_CAP, run.OWNER_TEXT_CAP),
                         ('NOTHING TO ADD', 'PLAN SETTLED', 5, 60_000, 20_000))

    def test_the_message_head_is_the_open_head_with_its_opening_plan_bullet_and_closing_changed_and_is_pinned(self):
        opening = 'Reply as the owner would in a planning conversation:'
        open_head = run.WORKFLOW_OWNER_OPEN_HEAD
        read_the_plan = ('- Read the plan. Where it would build something you do not want, misses something this request needs, or makes work wait '
                         'on a question you can settle now, say so plainly, whether or not they asked.')
        by_the_message = ('- Go by the message. Where it shows they would build something you do not want, take as true something that is not, or '
                          'have chosen something that was yours to decide, say so plainly, whether or not they asked.\n'
                          '- Add nothing the message does not touch. You have not seen the plan, so you cannot tell what it leaves out: reply to '
                          'what is in front of you and no more.')
        new_opening = ('You are the owner of a software project. An engineer is planning a change you asked for and has sent you a message. You have '
                       'not read their plan notes: the message is all you have seen of the plan. Below are what you know and have decided about the '
                       'change, what you have already told them, and their latest message. ' + opening)
        derived = open_head[open_head.index(opening):].replace('nothing in the plan you would change', 'nothing in the message you would change')
        derived = new_opening + derived[len(opening):]
        for old in (read_the_plan, 'nothing in the plan you would change'):
            self.assertEqual(open_head.count(old), 1, old)
        derived = derived.replace(read_the_plan, by_the_message)
        self.assertEqual(run.WORKFLOW_OWNER_MESSAGE_HEAD, derived)
        message = run.WORKFLOW_OWNER_MESSAGE_HEAD
        self.assertTrue(message.startswith('You are the owner of a software project. An engineer is planning a change you asked for and has sent you a '
                                           'message. You have not read their plan notes: the message is all you have seen of the plan. Below are what '
                                           'you know and have decided about the change, what you have already told them, and their latest message. '
                                           'Reply as the owner would in a planning conversation:\n- '))
        self.assertTrue(message.endswith('If there is nothing to answer and nothing in the message you would change, reply with exactly this line:\nNOTHING TO ADD'))
        self.assertEqual(len([line for line in message.splitlines() if line.startswith('- ')]), 7, 'the open head\'s six and the one that keeps to the message')
        self.assertEqual('\n'.join(message.splitlines()[2:4]), by_the_message)
        for gone in ('plan notes and a message', "the engineer's plan notes", 'Read the plan', 'in the plan you would change', 'miss something this request needs'):
            self.assertNotIn(gone, message)
        self.assertEqual(hashlib.sha256(message.encode()).hexdigest(), '7fb84f56bca0aaf9e33f2d0421b3bd9bfbc0be01d23894acde6406c614f1d7c8',
                         'pinned: results made with it depend on its text')
        self.assertEqual(hashlib.sha256(open_head.encode()).hexdigest(), '866f1ff3bdc22250e2658733bea11fe80f36b886bcab642a1398b766c9d1ad60',
                         'and the open head it was made from is untouched')
        for name in ('AGENTS.md', 'CLAUDE.md', 'GEMINI.md', 'DESIGN_DOC', 'PROJECT_PROFILE', 'copilot-instructions', '.github', 'docs/'):
            self.assertNotIn(name, message)

    def test_the_recorded_wording_grows_only_for_a_conversation(self):
        plain = run.workflow_prompts(True)
        self.assertEqual(run.workflow_prompts(True, False), plain)
        talking = run.workflow_prompts(True, True)
        self.assertEqual({k: v for k, v in talking.items() if k in plain}, plain)
        self.assertEqual((talking['owner_open'], talking['owner_reference'], talking['revise'], talking['nothing_to_add'], talking['plan_settled']),
                         (run.WORKFLOW_OWNER_OPEN_HEAD, run.WORKFLOW_OWNER_REFERENCE_HEADING, run.WORKFLOW_REVISE_PROMPT, 'NOTHING TO ADD', 'PLAN SETTLED'))
        self.assertEqual((talking['owner_text_cap'], talking['owner_reference_cap']), (20_000, 60_000))
        self.assertNotIn('revise', plain)
        self.assertEqual(run.workflow_prompts(True, True, None, 'plan'), talking, 'naming the default changes nothing')
        sees_message = run.workflow_prompts(True, True, None, 'message')
        self.assertEqual(sees_message['owner_message'], run.WORKFLOW_OWNER_MESSAGE_HEAD)
        self.assertNotIn('owner_open', sees_message, 'the open head was never sent to it')
        self.assertEqual({k: v for k, v in sees_message.items() if k != 'owner_message'}, {k: v for k, v in talking.items() if k != 'owner_open'})
        self.assertNotIn('owner_message', talking)

    def test_the_nothing_line_and_the_settled_line_must_be_the_last_non_empty_line_exactly(self):
        for reply in ('NOTHING TO ADD', 'All good.\nNOTHING TO ADD', 'NOTHING TO ADD\n\n  ', '  NOTHING TO ADD  \n'):
            self.assertTrue(run.owner_nothing(reply, 'owner'), reply)
            self.assertFalse(run.owner_nothing(reply, 'sheet'), 'each mode has its own line')
        for reply in ('', None, 'Cache: Redis.', 'NOTHING TO ADD\nbut one thing', 'nothing to add', 'NOTHING TO ADD.', '**NOTHING TO ADD**', 'NO QUESTIONS'):
            self.assertFalse(run.owner_nothing(reply, 'owner'), reply)
        self.assertTrue(run.owner_nothing('NO QUESTIONS', 'sheet'))
        self.assertFalse(run.owner_nothing('NOTHING TO ADD', 'sheet'))
        for reply in ('PLAN SETTLED', 'Done.\nPLAN SETTLED', 'PLAN SETTLED\n\n', '  PLAN SETTLED  \n'):
            self.assertTrue(run.plan_settled(reply), reply)
        for reply in ('', None, 'plan settled', 'PLAN SETTLED.', 'PLAN SETTLED\nThanks', 'The PLAN SETTLED line', 'PLAN NOT SETTLED', '**PLAN SETTLED**'):
            self.assertFalse(run.plan_settled(reply), reply)

    def test_answers_md_is_unchanged_for_one_round_and_has_a_heading_per_round_for_more(self):
        self.assertEqual(run.owner_answers_document(['1. Cache: Redis.\n']), "# Owner's answers\n\n1. Cache: Redis.\n")
        self.assertEqual(run.owner_answers_document(['1. Cache: Redis.\n']), run.owner_answers_file('1. Cache: Redis.\n'))
        self.assertEqual(run.owner_answers_document(['NO QUESTIONS']), "# Owner's answers\n\nThe plan asked the owner no question.\n")
        self.assertEqual(run.owner_answers_document(['NOTHING TO ADD'], 'owner'), "# Owner's answers\n\nThe owner had nothing to add.\n")
        self.assertEqual(run.owner_answers_document(['one', 'two\n', 'NOTHING TO ADD'], 'owner', 3),
                         "# Owner's answers\n\n## Round 1\n\none\n\n## Round 2\n\ntwo\n\n## Round 3\n\nThe owner had nothing to add.\n")
        self.assertEqual(run.owner_answers_document(['one'], 'sheet', 2), "# Owner's answers\n\n## Round 1\n\none\n", 'the headings follow the option, not the replies so far')
        self.assertEqual(run.owner_answers_document(['NO QUESTIONS'], 'sheet', 2), "# Owner's answers\n\n## Round 1\n\nThe plan asked the owner no question.\n")

    def test_the_first_sheet_round_is_todays_prompt_byte_for_byte(self):
        built = run.owner_round_prompt('sheet', 'THE SHEET', {'SPEC.md': 'SPEC TEXT\n'}, [], 'MESSAGE\n')
        self.assertEqual(built['prompt'], run.owner_prompt('THE SHEET', 'SPEC TEXT\n', 'MESSAGE\n')[0])
        self.assertEqual(built['recorded'], built['prompt'])
        self.assertEqual(built['cuts']['spec'], False)
        for spec, reply in ((None, 'm'), (' \n', 'm'), ('x', '  \n'), ('§' * (run.OWNER_TEXT_CAP + 500), '¶' * run.OWNER_TEXT_CAP)):
            built = run.owner_round_prompt('sheet', 'S', {'SPEC.md': spec}, [], reply)
            expected, spec_cut, reply_cut = run.owner_prompt('S', spec, reply)
            self.assertEqual((built['prompt'], built['cuts']['spec'], built['cuts']['message']), (expected, spec_cut, reply_cut))
        self.assertEqual((built['words']['plan'], built['words']['tasks'], built['words']['reference']), (None, None, None), 'the sheet mode does not show them')

    def test_a_later_sheet_round_adds_what_the_stand_in_already_told_the_engineer_before_the_message(self):
        built = run.owner_round_prompt('sheet', 'S', {'SPEC.md': 'SPEC\n', 'PLAN.md': 'not shown', 'TASKS.md': 'not shown'}, ['first reply\n', 'second'], 'MSG')
        self.assertEqual(built['prompt'], run.WORKFLOW_OWNER_HEAD + "\n\n# What you know\n\nS\n\n# The engineer's plan notes (agent-plan/SPEC.md)\n\nSPEC"
                                          "\n\n# What you have already told the engineer\n\n## Round 1\n\nfirst reply\n\n## Round 2\n\nsecond"
                                          "\n\n# The engineer's message to you\n\nMSG")
        self.assertNotIn('not shown', built['prompt'])

    def test_the_owner_mode_prompt_shows_the_sheet_then_the_reference_then_the_three_plan_files_what_was_said_and_the_message(self):
        built = run.owner_round_prompt('owner', 'THE SHEET', self.FILES, [], 'MESSAGE', reference='diff --git a b\n+line\n')
        head = run.WORKFLOW_OWNER_OPEN_HEAD
        self.assertEqual(built['prompt'], head + '\n\n# What you know\n\nTHE SHEET\n\n' + run.WORKFLOW_OWNER_REFERENCE_HEADING + '\n\ndiff --git a b\n+line'
                                          "\n\n# The engineer's plan notes (agent-plan/SPEC.md)\n\nSPEC TEXT"
                                          "\n\n# The engineer's plan notes (agent-plan/PLAN.md)\n\nPLAN TEXT"
                                          "\n\n# The engineer's plan notes (agent-plan/TASKS.md)\n\n(the engineer wrote no TASKS.md)"
                                          "\n\n# What you have already told the engineer\n\n(nothing yet)"
                                          "\n\n# The engineer's message to you\n\nMESSAGE")
        later = run.owner_round_prompt('owner', 'THE SHEET', self.FILES, ['I said this.'], 'MESSAGE 2')
        self.assertIn('# What you have already told the engineer\n\n## Round 1\n\nI said this.\n\n# The engineer\'s message to you\n\nMESSAGE 2', later['prompt'])
        self.assertNotIn(run.WORKFLOW_OWNER_REFERENCE_HEADING, later['prompt'], 'no reference was given: no heading')
        self.assertEqual((later['words']['reference'], later['cuts']['reference']), (None, None))
        self.assertEqual((later['words']['spec'], later['words']['plan'], later['words']['tasks'], later['words']['sheet'], later['words']['message']),
                         (2, 2, 0, 2, 2), 'words of what the engineer wrote: a file left out counts none')
        self.assertEqual(later['words']['prompt'], len(later['prompt'].split()))

    def test_naming_that_the_stand_in_sees_the_plan_changes_no_byte(self):
        for mode, reference in (('sheet', None), ('owner', None), ('owner', 'diff --git a b\n+line\n')):
            for earlier in ([], ['I said this.']):
                plain = run.owner_round_prompt(mode, 'THE SHEET', self.FILES, earlier, 'MESSAGE', reference)
                self.assertEqual(run.owner_round_prompt(mode, 'THE SHEET', self.FILES, earlier, 'MESSAGE', reference, shows='plan'), plain)

    def test_a_stand_in_shown_the_message_alone_gets_no_plan_notes_and_the_message_head(self):
        files = {'SPEC.md': 'SPEC-ONLY-MARKER\n', 'PLAN.md': 'PLAN-ONLY-MARKER\n', 'TASKS.md': 'TASKS-ONLY-MARKER\n'}
        built = run.owner_round_prompt('owner', 'THE SHEET', files, [], 'MESSAGE', reference='diff --git a b\n+line\n', shows='message')
        self.assertEqual(built['prompt'], run.WORKFLOW_OWNER_MESSAGE_HEAD + '\n\n# What you know\n\nTHE SHEET\n\n' + run.WORKFLOW_OWNER_REFERENCE_HEADING
                         + '\n\ndiff --git a b\n+line'
                         "\n\n# What you have already told the engineer\n\n(nothing yet)"
                         "\n\n# The engineer's message to you\n\nMESSAGE")
        for marker in ('SPEC-ONLY-MARKER', 'PLAN-ONLY-MARKER', 'TASKS-ONLY-MARKER'):
            self.assertNotIn(marker, built['prompt'], marker)
        self.assertNotIn('# The engineer\'s plan notes', built['prompt'])
        self.assertNotIn('SPEC.md', built['prompt'])
        self.assertNotIn(run.WORKFLOW_OWNER_OPEN_HEAD, built['prompt'])
        for part in ('spec', 'plan', 'tasks'):
            self.assertEqual((built['words'][part], built['cuts'][part]), (None, None), part)
        self.assertEqual((built['words']['message'], built['words']['sheet'], built['words']['reference'], built['words']['earlier']), (1, 2, 5, 0))
        self.assertEqual(built['words']['prompt'], len(built['prompt'].split()))
        self.assertNotIn('+line', built['recorded'], 'the reference is elided from the record as in mode owner')
        self.assertIn('+line', built['prompt'])
        self.assertIn('[the reference solution, 5 words, is not repeated in this record]', built['recorded'])
        self.assertEqual(built['prompt'].replace('diff --git a b\n+line', '[the reference solution, 5 words, is not repeated in this record]'),
                         built['recorded'])
        # with what it told the engineer before, and files that need not be there at all
        later = run.owner_round_prompt('owner', 'THE SHEET', {}, ['I said this.'], 'MESSAGE 2', shows='message')
        self.assertEqual(later['prompt'], run.WORKFLOW_OWNER_MESSAGE_HEAD + '\n\n# What you know\n\nTHE SHEET'
                                          "\n\n# What you have already told the engineer\n\n## Round 1\n\nI said this."
                                          "\n\n# The engineer's message to you\n\nMESSAGE 2")
        self.assertEqual((later['words']['reference'], later['cuts']['reference'], later['cuts']['message'], later['words']['earlier']), (None, None, False, 6))
        blank = run.owner_round_prompt('owner', 'S', {}, [], '  \n', shows='message')
        self.assertIn('(the engineer sent no message)', blank['prompt'])
        long = run.owner_round_prompt('owner', 'S', {}, [], '¶' * (run.OWNER_TEXT_CAP + 5), shows='message')
        self.assertTrue(long['cuts']['message'])
        self.assertIn('5 more characters', long['prompt'])

    def test_what_it_is_shown_is_the_same_but_for_the_plan_notes_and_the_head(self):
        files = {'SPEC.md': 'SPEC TEXT\n', 'PLAN.md': 'PLAN TEXT\n', 'TASKS.md': 'TASKS TEXT\n'}
        sees_plan = run.owner_round_prompt('owner', 'THE SHEET', files, ['first'], 'MESSAGE', reference='+x\n')
        sees_message = run.owner_round_prompt('owner', 'THE SHEET', files, ['first'], 'MESSAGE', reference='+x\n', shows='message')
        notes = '\n\n'.join(f"# The engineer's plan notes (agent-plan/{n}.md)\n\n{t} TEXT" for n, t in (('SPEC', 'SPEC'), ('PLAN', 'PLAN'), ('TASKS', 'TASKS')))
        rebuilt = sees_plan['prompt'].replace(run.WORKFLOW_OWNER_OPEN_HEAD, run.WORKFLOW_OWNER_MESSAGE_HEAD).replace(notes + '\n\n', '')
        self.assertEqual(sees_message['prompt'], rebuilt)
        for key in ('sheet', 'earlier', 'message', 'reference'):
            self.assertEqual((sees_message['words'][key], sees_message['cuts'][key]), (sees_plan['words'][key], sees_plan['cuts'][key]), key)
        shown = lambda built: sum(v for k, v in built['words'].items() if k != 'prompt' and v)
        self.assertEqual(shown(sees_plan) - shown(sees_message), 6, 'the six words of the three plan files')

    def test_shows_message_is_for_the_owner_mode_and_the_two_values_only(self):
        with self.assertRaises(ValueError):
            run.owner_round_prompt('sheet', 'S', self.FILES, [], 'm', shows='message')
        with self.assertRaises(ValueError):
            run.owner_round_prompt('owner', 'S', self.FILES, [], 'm', shows='notes')

    def test_the_reference_has_its_own_cap_and_the_recorded_prompt_leaves_its_text_out(self):
        marker = 'REFERENCE-BODY-MARKER'
        small = run.owner_round_prompt('owner', 'S', self.FILES, [], 'm', reference=f'+{marker}\n')
        self.assertIn(marker, small['prompt'])
        self.assertNotIn(marker, small['recorded'])
        self.assertIn('[the reference solution, 1 words, is not repeated in this record]', small['recorded'])
        self.assertEqual(small['prompt'].replace(f'+{marker}', '[the reference solution, 1 words, is not repeated in this record]'), small['recorded'],
                         'it is the same prompt but for that one place')
        self.assertFalse(small['cuts']['reference'])
        big = run.owner_round_prompt('owner', 'S', self.FILES, [], 'm', reference='§' * (run.OWNER_REFERENCE_CAP + 700))
        self.assertTrue(big['cuts']['reference'])
        self.assertEqual(big['prompt'].count('§'), run.OWNER_REFERENCE_CAP)
        self.assertIn('700 more characters', big['prompt'])
        self.assertNotIn('§', big['recorded'])
        self.assertIn(', cut, is not repeated', big['recorded'])
        exactly = run.owner_round_prompt('owner', 'S', self.FILES, [], 'm', reference='q' * run.OWNER_REFERENCE_CAP)
        self.assertFalse(exactly['cuts']['reference'], 'a reference of exactly the cap is whole')
        blank = run.owner_round_prompt('owner', 'S', self.FILES, [], 'm', reference=' \n')
        self.assertIn('(the reference solution is empty)', blank['prompt'])

    def test_every_other_text_is_still_cut_at_twenty_thousand_characters_in_either_mode(self):
        too_long = 'w' * (run.OWNER_TEXT_CAP + 5)
        built = run.owner_round_prompt('owner', 'S', {'SPEC.md': too_long, 'PLAN.md': too_long, 'TASKS.md': 'short'}, [too_long], too_long)
        self.assertEqual({k: built['cuts'][k] for k in ('spec', 'plan', 'tasks', 'earlier', 'message')},
                         {'spec': True, 'plan': True, 'tasks': False, 'earlier': True, 'message': True})
        self.assertEqual(built['prompt'].count('5 more characters'), 4)

    def test_a_reference_is_found_where_self_check_finds_it_and_is_a_plan_error_where_there_is_none(self):
        catalog = run.scenarios(run.REPO, catalog=self.PROBE)
        found = run.owner_reference(catalog, 'P01-short', self.PROBE)
        text = (self.PROBE.parent / 'reference' / 'P01.patch').read_text()
        self.assertEqual((found['task'], found['path'], found['text'], found['words'], found['sha256']),
                         ('P01', 'reference/P01.patch', text, len(text.split()), hashlib.sha256(text.encode()).hexdigest()))
        self.assertEqual(run.owner_reference(catalog, 'P01-spec', str(self.PROBE))['text'], text, 'the other variant of the task has the same one')
        self.assertEqual(run.reference_source(catalog, 'P02-short', self.PROBE)[1], None)
        with tempfile.TemporaryDirectory() as tmp:
            own = run.scenarios(run.REPO, catalog=write_answers_catalog(Path(tmp) / 'c'))
            _, why = run.reference_source(own, 'Q1-short', Path(tmp) / 'c' / 'scenarios.json')
            self.assertIn('answers: scenario Q1-short has no reference solution', why)
            self.assertIn('reference/Q1.patch is not a file', why)
            (Path(tmp) / 'c' / 'reference').mkdir()
            (Path(tmp) / 'c' / 'reference' / 'Q1.patch').write_text(' \n')
            with self.assertRaises(run.PlanError) as cm:
                run.owner_reference(own, 'Q1-short', Path(tmp) / 'c' / 'scenarios.json')
            self.assertIn('is empty', str(cm.exception))
            (Path(tmp) / 'c' / 'reference' / 'Q1.patch').unlink()
            (Path(tmp) / 'c' / 'reference' / 'Q1.patch').symlink_to(self.PROBE.parent / 'reference' / 'P01.patch')
            self.assertIn('is not a file', run.reference_source(own, 'Q1-short', Path(tmp) / 'c' / 'scenarios.json')[1], 'a symlink is not followed')
        built_in = run.scenarios(run.REPO)
        _, why = run.reference_source(built_in, 'S34-brief', None)
        self.assertIn("answers: scenario S34-brief has no reference solution: only a catalog of its own brings reference/<task>.patch", why)
        _, why = run.reference_source({'X-1': {'id': 'X-1'}}, 'X-1', self.PROBE)
        self.assertIn('names no task', why)

    def test_resolve_plan_refuses_a_reference_for_a_scenario_that_has_none_before_anything_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            own_path = write_answers_catalog(Path(tmp) / 'c')
            own = run.scenarios(run.REPO, catalog=own_path)
            talking = {'agent': 'claude@o', 'mode': 'owner', 'reference': True}
            bad = run.parse_plan(plan(arm('a', agent='claude@m', workflow='plan-first', answers=dict(talking), scenarios=['Q1-short']),
                                      arm('b', agent='claude@m', workflow='plan-first', answers={'agent': 'claude@o', 'mode': 'owner'}, scenarios=['Q1-short']),
                                      catalog=str(own_path)))
            with self.assertRaises(run.PlanError) as cm:
                run.resolve_plan(bad, own, {})
            message = str(cm.exception)
            self.assertIn('arm a: answers: scenario Q1-short has no reference solution', message)
            self.assertNotIn('arm b', message, 'an arm without the reference needs none')
            builtin = run.parse_plan(plan(arm('a', agent='claude@m', workflow='plan-first', answers=dict(talking), scenarios=['S34-brief'])))
            with self.assertRaises(run.PlanError) as cm:
                run.resolve_plan(builtin, run.scenarios(run.REPO), {})
            self.assertIn("arm a: answers: scenario S34-brief has no reference solution", str(cm.exception))
        probe = run.scenarios(run.REPO, catalog=self.PROBE)
        good = run.parse_plan(plan(arm('a', agent='claude@m', workflow='plan-first', answers={'agent': 'claude@o', 'mode': 'owner', 'reference': True},
                                       scenarios=['P01-short']), catalog=str(self.PROBE)))
        arms, _ = run.resolve_plan(good, probe, {})
        self.assertEqual(arms[0]['scenarios'], ['P01-short'])
        both = run.parse_plan(plan(arm('a', agent='claude@m', workflow='plan-first', answers={'agent': 'claude@o', 'mode': 'owner', 'reference': True},
                                       scenarios=['P02-short']), catalog=str(self.PROBE)))
        with self.assertRaises(run.PlanError) as cm:
            run.resolve_plan(both, probe, {})
        self.assertIn("scenario P02-short has no 'spec' variant", str(cm.exception), 'the sheet is still needed as well')
        self.assertNotIn('no reference solution', str(cm.exception))


class PlanMessageCounts(unittest.TestCase):
    """What the harness counts in the plan step's final message: its words, the three lists and the recommended questions."""

    NONE = {'assumed': False, 'chose': False, 'unchecked': False}

    def counts(self, message):
        return run.plan_message_counts(message)

    def lists(self, message):
        return self.counts(message)['lists']

    def test_a_blank_or_missing_message_holds_nothing(self):
        for message in (None, '', ' \n\t\n'):
            self.assertEqual(self.counts(message), {'words': 0, 'lists': self.NONE, 'recommended_questions': 0}, repr(message))

    def test_words_are_split_on_whitespace(self):
        self.assertEqual(self.counts('one two\nthree\t four   five\n')['words'], 5)
        self.assertEqual(self.counts('**Assumed:** x')['words'], 2)

    def test_each_list_is_a_line_that_starts_with_its_label_in_any_case(self):
        self.assertEqual(self.lists('Assumed: the table exists.'), {**self.NONE, 'assumed': True})
        self.assertEqual(self.lists('chose for you: UTC.'), {**self.NONE, 'chose': True})
        self.assertEqual(self.lists('COULD NOT CHECK: the live feed.'), {**self.NONE, 'unchecked': True})
        self.assertEqual(self.lists('Plan done.\nAssumed: a\nChose for you: b\nCould not check: c\nAsk me.'), dict.fromkeys(self.NONE, True))
        self.assertEqual(self.lists('Assumed: a\r\nChose for you: b\r\n'), {**self.NONE, 'assumed': True, 'chose': True}, 'Windows line ends')

    def test_markdown_markers_and_numbers_before_the_label_are_skipped(self):
        for line in ('**Assumed:** the table exists', '- Assumed: x', '* Assumed: x', '  \t- **Assumed**: x', '## Assumed', '> Assumed: x',
                     '> - **Assumed:** x', '1. Assumed: x', '12) **Assumed:** x', '`Assumed`: x', '__Assumed:__ x', '   3. > *Assumed* x', '-Assumed: x',
                     '#### 2. Assumed'):
            self.assertTrue(self.lists(line)['assumed'], line)
        self.assertTrue(self.lists('1. **Chose for you:** UTC')['chose'])
        self.assertTrue(self.lists('- `Could not check`: x')['unchecked'])

    def test_a_label_inside_a_line_or_a_different_word_is_no_list(self):
        for line in ('I assumed the table exists.', 'What I Assumed: the table exists', 'The following was Assumed: x', '- Assumption: x', 'Assumedly fine',
                     'Chose for me: x', 'Chose  for you: x', 'Could not run: x', 'Could not  check: x', 'Not assumed: x', '| Assumed | x |',
                     'a. Assumed: x', '1: Assumed', '1 Assumed: x'):
            self.assertEqual(self.lists(line), self.NONE, line)

    def test_a_list_needs_only_its_label_so_none_is_a_list_too(self):
        self.assertEqual(self.lists('Assumed: none\nChose for you: none\nCould not check: none'), dict.fromkeys(self.NONE, True))

    def test_recommended_questions_are_the_lines_that_say_id_go_with_in_either_apostrophe_or_would_go_with(self):
        message = ("1. Which cache? I'd go with: Redis, because it is there.\n"
                   "2. Expiry? I\u2019d go with five minutes.\n"
                   "3. Errors cached? I would go with no.\n"
                   "4. Order? i'D GO WITH oldest first.\n"
                   "5. A line with both: I'd go with a, and I would go with b.\n"
                   "I'd go along with it.\nWe would go with it.\nI'd go without.\nI would go with")
        self.assertEqual(self.counts(message)['recommended_questions'], 6, 'lines, not occurrences; the last bare one counts')
        self.assertEqual(self.counts("I'd go with")['recommended_questions'], 1)
        self.assertEqual(self.counts('Hi\'d go with')['recommended_questions'], 0, 'a word of its own')
        self.assertEqual(self.counts('No recommendations here.')['recommended_questions'], 0)

    def test_a_question_followed_by_id_or_i_would_counts_however_the_recommendation_is_worded(self):
        message = ("1. If tiers differ, which tier should the merged account have? I\u2019d keep the primary\u2019s.\n"
                   "2. Should the source row be deleted? I'd delete it; say if it must stay.\n"
                   "3. Must old cursors keep working? I would preserve them where possible.\n"
                   "4. Which name remains?\n"
                   "I'd keep the primary's other fields.\n"
                   "5. I'd reject both. Is that right?\n"
                   "6. What happens to the source row? I recommend retaining a marked record.\n"
                   "7. Which order? I suggest ascending.\n"
                   "8. Which limit? I propose fifty.\n"
                   "I recommend nothing here.\n")
        self.assertEqual(self.counts(message)['recommended_questions'], 6, 'a question mark, then the recommendation, on one line')

    def test_only_counts_and_booleans_are_returned(self):
        found = self.counts("Plan.\nSECRET-TEXT-ZQX\nAssumed: SECRET-TEXT-ZQX\n")
        self.assertEqual(sorted(found), ['lists', 'recommended_questions', 'words'])
        self.assertNotIn('SECRET-TEXT-ZQX', json.dumps(found))
        self.assertTrue(all(isinstance(v, bool) for v in found['lists'].values()))
        self.assertEqual(found, {'words': 4, 'lists': {**self.NONE, 'assumed': True}, 'recommended_questions': 0})


class AuthFailureDetection(unittest.TestCase):
    """A step that failed because the CLI's login is no longer valid interrupts the run like a usage limit does."""

    DONE = (0, run.HANG_AFTER_RESULT)

    def failed(self, agent, out='', err='', code=1):
        return run.auth_failure(agent, out, err, code, self.DONE)

    def test_claude_code_messages_of_an_expired_login_are_detected(self):
        for text in ('Login expired. Please run /login', 'API Error: 401 \u00b7 Please run /login', 'Please run /login to sign in',
                     '{"type":"assistant","error":"authentication_failed"}', 'LOGIN EXPIRED'):
            self.assertTrue(self.failed('claude@m', out=text), text)
            self.assertTrue(self.failed('claude', err=text), text)
        self.assertTrue(self.failed('claude@m', out='x' * 10000 + 'Please run /login'), 'the end of the output counts')
        self.assertFalse(self.failed('claude@m', out='Please run /login' + 'x' * 5000), 'as the usage limit, only its last 4000 characters')

    def test_a_step_that_completed_is_never_an_expired_login_whatever_it_says(self):
        text = 'The login flow prints "Please run /login" and the error authentication_failed.'
        for code in self.DONE:
            self.assertFalse(self.failed('claude@m', out=text, code=code), code)
        self.assertTrue(self.failed('claude@m', out=text, code=1))
        self.assertTrue(self.failed('claude@m', out=text, code='timeout'), 'a step that did not complete')

    def test_an_ordinary_failure_is_not_one(self):
        for text in ('', 'Traceback (most recent call last)', 'rate limited, retry in 5s', 'tests failed'):
            self.assertFalse(self.failed('claude@m', out=text), text)

    def test_only_messages_seen_in_a_real_batch_are_listed(self):
        self.assertEqual(set(run.AUTH_FAILURE), {'claude'})
        for agent in ('codex@gpt-6.1-terra', 'copilot@gpt-6.1-sol', 'agy@gemini-3.8-flash-medium'):
            self.assertFalse(self.failed(agent, out='Login expired. Please run /login authentication_failed'), agent)


def claude_login(expires, access='fake-access', account='acct-1', **top):
    """A fake Claude Code sign-in file: the real one's key names and value types, none of its values."""
    return {'claudeAiOauth': {'accessToken': access, 'refreshToken': 'fake-refresh', 'expiresAt': expires, 'refreshTokenExpiresAt': expires + 5,
                              'scopes': ['a', 'b'], 'subscriptionType': 'fake', 'subscriptionTypeSource': 'fake', 'rateLimitTier': 'fake',
                              'accountUuid': account, 'organizationUuid': 'org-1'}, **top}


def codex_login(when, access='fake-access', account='acct-1'):
    return {'auth_mode': 'chatgpt', 'OPENAI_API_KEY': None,
            'tokens': {'id_token': 'fake-id', 'access_token': access, 'refresh_token': 'fake-refresh', 'account_id': account}, 'last_refresh': when}


CLAUDE_FILE, CODEX_FILE = '.claude/.credentials.json', '.codex/auth.json'


class SignInCarryBack(unittest.TestCase):
    """A sign-in refreshed inside the sandbox goes back to the real file, and a newer real one into the sandbox, under strict
    validation. Fake files in temporary homes only; no real sign-in file is read, and no test prints a token."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.real, self.box = Path(self.tmp.name) / 'real', Path(self.tmp.name) / 'box'
        self.real.mkdir()
        self.box.mkdir()
        patcher = unittest.mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop('SB_SIGN_IN', None)
        self.notes = []

    def put(self, home, rel, content, mode=0o600):
        path = Path(home) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else json.dumps(content).encode())
        path.chmod(mode)
        return path

    def sync(self, direction='back', home=None):
        return run.sync_sign_in(home or self.box, self.real, direction, self.notes.append)

    def text(self, home, rel):
        return (Path(home) / rel).read_bytes()

    def test_a_refreshed_copy_replaces_the_real_file_atomically_with_mode_0600(self):
        for rel, old, new in ((CLAUDE_FILE, claude_login(1000, 'fake-old'), claude_login(2000, 'fake-new')),
                              (CODEX_FILE, codex_login('2026-12-01T10:00:00.000000000Z', 'fake-old'),
                               codex_login('2026-12-01T11:00:00.123456789Z', 'fake-new'))):
            with self.subTest(rel=rel):
                self.put(self.real, rel, old, mode=0o644)
                self.put(self.box, rel, new)
                done = self.sync()
                self.assertEqual(done, [{'cli': run.SIGN_IN_FIELDS[rel]['cli'], 'direction': 'back'}])
                self.assertEqual(self.text(self.real, rel), self.text(self.box, rel))
                self.assertEqual(stat.S_IMODE((self.real / rel).stat().st_mode), 0o600)
                self.assertEqual([p.name for p in (self.real / rel).parent.iterdir()], [Path(rel).name], 'no temporary file is left')
                self.assertEqual(self.notes, [])

    def test_an_identical_copy_is_not_carried(self):
        self.put(self.real, CLAUDE_FILE, claude_login(1000))
        self.put(self.box, CLAUDE_FILE, claude_login(1000))
        before = (self.real / CLAUDE_FILE).stat()
        self.assertEqual(self.sync(), [])
        self.assertEqual(self.notes, [])
        self.assertEqual((self.real / CLAUDE_FILE).stat().st_mtime_ns, before.st_mtime_ns)

    def test_a_stale_copy_is_not_carried_and_neither_is_one_that_is_only_different(self):
        self.put(self.real, CLAUDE_FILE, claude_login(2000, 'fake-real'))
        self.put(self.box, CLAUDE_FILE, claude_login(1000, 'fake-older'))
        self.assertEqual(self.sync(), [])
        self.put(self.box, CLAUDE_FILE, claude_login(2000, 'fake-same-time-other-token'))
        self.assertEqual(self.sync(), [], 'not strictly fresher')
        self.assertIn(b'fake-real', self.text(self.real, CLAUDE_FILE))
        self.put(self.real, CODEX_FILE, codex_login('2026-12-01T11:00:00Z'))
        self.put(self.box, CODEX_FILE, codex_login('2026-12-01T10:59:59Z'))
        self.assertEqual(self.sync(), [])
        self.assertEqual(self.notes, [], 'an older copy is the ordinary case, not news')

    def test_a_copy_that_fails_validation_is_ignored_and_the_reason_logged_without_contents(self):
        real = claude_login(1000, 'fake-real')
        cases = {
            'not JSON': b'{"claudeAiOauth": fake-secret-token',
            'not a JSON object': b'["fake-secret-token"]',
            'larger than 64 KiB': json.dumps({**claude_login(2000, 'fake-secret-token'), 'padding': 'x' * (64 * 1024)}).encode(),
            'its structure differs': {**claude_login(2000, 'fake-secret-token'), 'extra': 1},
            'its structure differs (a type)': claude_login(2000, 'fake-secret-token', account='acct-1') | {
                'claudeAiOauth': {**claude_login(2000)['claudeAiOauth'], 'expiresAt': '2000'}},
            'its structure differs (a missing key)': {'claudeAiOauth': {k: v for k, v in claude_login(2000, 'fake-secret-token')['claudeAiOauth'].items() if k != 'scopes'}},
            'its structure differs (a list)': {'claudeAiOauth': {**claude_login(2000, 'fake-secret-token')['claudeAiOauth'], 'scopes': [1, 2]}},
            'it names another login': claude_login(2000, 'fake-secret-token', account='acct-2'),
        }
        for why, content in cases.items():
            with self.subTest(why=why):
                self.put(self.real, CLAUDE_FILE, real)
                self.put(self.box, CLAUDE_FILE, content)
                self.notes.clear()
                self.assertEqual(self.sync(), [])
                self.assertIn(why.split(' (')[0], ' '.join(self.notes))
                self.assertEqual(len(self.notes), 1)
                self.assertNotIn('fake-secret-token', ' '.join(self.notes))
                self.assertNotIn('fake-real', ' '.join(self.notes))
                self.assertEqual(json.loads(self.text(self.real, CLAUDE_FILE)), real, 'the real file is untouched')

    def test_a_freshness_field_that_is_missing_or_unusable_is_never_enough(self):
        self.put(self.real, CODEX_FILE, codex_login('2026-12-01T10:00:00Z'))
        for when in ('yesterday', '', '2026-13-45T99:00:00Z'):
            self.put(self.box, CODEX_FILE, codex_login(when, 'fake-secret-token'))
            self.notes.clear()
            self.assertEqual(self.sync(), [], when)
            self.assertIn('usable freshness', ' '.join(self.notes))
        self.put(self.real, CODEX_FILE, codex_login('not a time'))  # nothing to compare with
        self.put(self.box, CODEX_FILE, codex_login('2026-12-01T10:00:00Z'))
        self.assertEqual(self.sync(), [])

    def test_a_symlinked_copy_is_not_followed(self):
        self.put(self.real, CLAUDE_FILE, claude_login(1000, 'fake-real'))
        elsewhere = self.put(self.box.parent / 'elsewhere', 'fresh.json', claude_login(9000, 'fake-secret-token'))
        (self.box / '.claude').mkdir()
        (self.box / CLAUDE_FILE).symlink_to(elsewhere)
        self.assertEqual(self.sync(), [])
        self.assertIn('a symlink', ' '.join(self.notes))
        # a folder that is a link
        shutil.rmtree(self.box / '.claude')
        self.put(self.box.parent / 'elsewhere', '.credentials.json', claude_login(9000, 'fake-secret-token'))
        (self.box / '.claude').symlink_to(self.box.parent / 'elsewhere')
        self.notes.clear()
        self.assertEqual(self.sync(), [])
        self.assertIn('a symlink', ' '.join(self.notes))
        self.assertIn(b'fake-real', self.text(self.real, CLAUDE_FILE))

    def test_the_real_file_is_never_created_and_a_symlinked_one_is_left_alone(self):
        self.put(self.box, CLAUDE_FILE, claude_login(9000))
        self.assertEqual(self.sync(), [])
        self.assertFalse((self.real / CLAUDE_FILE).exists())
        self.assertFalse((self.real / '.claude').exists(), 'not even its folder')
        self.assertEqual(self.notes, [], 'an absent real file is no news')
        target = self.put(self.real.parent / 'dotfiles', 'credentials.json', claude_login(1000, 'fake-real'))
        (self.real / '.claude').mkdir()
        (self.real / CLAUDE_FILE).symlink_to(target)
        self.assertEqual(self.sync(), [])
        self.assertIn('a symlink', ' '.join(self.notes))
        self.assertTrue((self.real / CLAUDE_FILE).is_symlink())
        self.assertIn(b'fake-real', target.read_bytes())

    def test_only_the_files_of_the_cli_a_step_ran_are_carried(self):
        self.put(self.real, CLAUDE_FILE, claude_login(1000, 'fake-real'))
        self.put(self.box, CLAUDE_FILE, claude_login(2000, 'fake-new'))
        self.put(self.real, CODEX_FILE, codex_login('2026-12-01T10:00:00Z'))
        self.put(self.box, CODEX_FILE, codex_login('2026-12-01T11:00:00Z', 'fake-new'))
        self.assertEqual(run.sync_sign_in(self.box, self.real, 'back', None, ('codex',)), [{'cli': 'codex', 'direction': 'back'}])
        self.assertIn(b'fake-real', self.text(self.real, CLAUDE_FILE), "a Codex step cannot hand back Claude Code's login")
        self.assertEqual(run.sync_sign_in(self.box, self.real, 'back', None, ('copilot',)), [])
        self.assertEqual(len(run.sync_sign_in(self.box, self.real, 'back')), 1, 'with no CLI named, every listed file is considered')

    def test_a_file_without_a_known_freshness_field_is_left_alone(self):
        os.environ['SB_SIGN_IN'] = '.claude/.credentials.json .other/token.json'
        self.assertEqual(run.sign_in_files(), [CLAUDE_FILE])
        self.put(self.real, '.other/token.json', {'tok': 'fake-real', 'at': 1})
        self.put(self.box, '.other/token.json', {'tok': 'fake-new', 'at': 2})
        self.assertEqual(self.sync(), [])
        self.assertEqual(json.loads(self.text(self.real, '.other/token.json'))['tok'], 'fake-real')
        os.environ['SB_SIGN_IN'] = ''
        self.assertEqual(run.sign_in_files(), [])
        os.environ.pop('SB_SIGN_IN')
        self.assertEqual(run.sign_in_files(), [CLAUDE_FILE, CODEX_FILE])

    def test_two_workers_refreshing_at_once_never_interleave_and_the_fresher_wins(self):
        self.put(self.real, CLAUDE_FILE, claude_login(1000, 'fake-real'))
        boxes = []
        for k, expires in enumerate((2000, 4000, 3000, 5000, 2500, 3500)):
            box = Path(self.tmp.name) / f'box{k}'
            self.put(box, CLAUDE_FILE, claude_login(expires, f'fake-access-{expires}'))
            boxes.append(box)
        inside, worst, torn, stop = [0], [0], [], threading.Event()
        genuine = run._replace_real

        def slow(real, rel, data):
            inside[0] += 1
            worst[0] = max(worst[0], inside[0])
            time.sleep(0.01)
            genuine(real, rel, data)
            inside[0] -= 1

        def watch():
            while not stop.is_set():
                try:
                    json.loads((self.real / CLAUDE_FILE).read_bytes())
                except ValueError as err:
                    torn.append(err)

        reader = threading.Thread(target=watch)
        reader.start()
        try:
            with unittest.mock.patch.object(run, '_replace_real', slow):
                threads = [threading.Thread(target=lambda b=b: run.sync_sign_in(b, self.real, 'back')) for b in boxes]
                [t.start() for t in threads]
                [t.join() for t in threads]
        finally:
            stop.set()
            reader.join()
        self.assertEqual(worst[0], 1, 'the replacements ran one at a time')
        self.assertEqual(torn, [], 'the real file always held one whole login')
        self.assertEqual(json.loads(self.text(self.real, CLAUDE_FILE))['claudeAiOauth']['expiresAt'], 5000)
        self.assertEqual([p.name for p in (self.real / '.claude').iterdir()], ['.credentials.json'])

    def test_a_newer_real_file_refreshes_the_sandbox_copy_before_a_step(self):
        for rel, old, new in ((CLAUDE_FILE, claude_login(1000, 'fake-old'), claude_login(2000, 'fake-new')),
                              (CODEX_FILE, codex_login('2026-12-01T10:00:00Z', 'fake-old'), codex_login('2026-12-01T11:00:00Z', 'fake-new'))):
            with self.subTest(rel=rel):
                self.put(self.box, rel, old, mode=0o644)
                self.put(self.real, rel, new)
                self.assertEqual(self.sync('forward'), [{'cli': run.SIGN_IN_FIELDS[rel]['cli'], 'direction': 'forward'}])
                self.assertEqual(self.text(self.box, rel), self.text(self.real, rel))
                self.assertEqual(stat.S_IMODE((self.box / rel).stat().st_mode), 0o600)
                self.assertEqual(sorted(p.name for p in (self.box / rel).parent.iterdir()), [Path(rel).name])
        self.assertEqual(self.notes, [])

    def test_the_forward_refresh_obeys_the_same_rules(self):
        self.put(self.real, CLAUDE_FILE, claude_login(2000, 'fake-real'))
        self.assertEqual(self.sync('forward'), [], 'a copy is not created: the first step makes it')
        self.assertFalse((self.box / '.claude').exists())
        self.put(self.box, CLAUDE_FILE, claude_login(3000, 'fake-box'))
        self.assertEqual(self.sync('forward'), [], 'the sandbox copy is newer')
        self.put(self.box, CLAUDE_FILE, claude_login(1000, 'fake-box'), mode=0o600)
        self.put(self.real, CLAUDE_FILE, {**claude_login(2000, 'fake-real'), 'extra': 1})
        self.assertEqual(self.sync('forward'), [], 'a real file of another structure')
        self.assertIn('structure differs', ' '.join(self.notes))
        self.put(self.real, CLAUDE_FILE, claude_login(2000, 'fake-real'))
        elsewhere = self.put(self.box.parent / 'elsewhere', 'copy.json', claude_login(1000, 'fake-elsewhere'))
        (self.box / CLAUDE_FILE).unlink()
        (self.box / CLAUDE_FILE).symlink_to(elsewhere)
        self.assertEqual(self.sync('forward'), [])
        self.assertIn(b'fake-elsewhere', elsewhere.read_bytes(), 'the link was not followed')

    def test_a_failed_replacement_is_logged_and_leaves_the_real_file_whole(self):
        self.put(self.real, CLAUDE_FILE, claude_login(1000, 'fake-real'))
        self.put(self.box, CLAUDE_FILE, claude_login(2000, 'fake-secret-token'))
        with unittest.mock.patch.object(run.os, 'replace', side_effect=OSError(errno.EXDEV, 'fake-secret-token')):
            self.assertEqual(self.sync(), [])
        self.assertIn('could not carry it back', ' '.join(self.notes))
        self.assertNotIn('fake-secret-token', ' '.join(self.notes))
        self.assertIn(b'fake-real', self.text(self.real, CLAUDE_FILE))
        self.assertEqual([p.name for p in (self.real / '.claude').iterdir()], ['.credentials.json'], 'the temporary file is removed')


class Watchdog(unittest.TestCase):
    """claude -p can stay alive after its final result event (DOC-145): the step must end, the output must stay."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        (self.dir / 'fake_cli.py').write_text(FAKE_CLI)

    def go(self, mode, cli='claude', timeout=60, grace=0.5):
        pidfile = self.dir / f'{mode}.pid'
        t0 = time.monotonic()
        result = run.run_agent_process([sys.executable, str(self.dir / 'fake_cli.py'), mode, str(pidfile)], dict(os.environ), cli, timeout, grace)
        return (*result, time.monotonic() - t0, pidfile)

    def test_a_hang_after_the_final_result_is_killed_and_the_output_kept(self):
        out, err, code, took, pidfile = self.go('hang')
        self.assertEqual(code, run.HANG_AFTER_RESULT)
        self.assertEqual(code, 'hang-after-result')
        self.assertLess(took, 30)
        events = [json.loads(line) for line in out.splitlines()]
        self.assertEqual([e['type'] for e in events], ['system', 'result'])
        self.assertIn('WATCHDOG', err)
        self.assertEqual(run.parse_step('claude@x', out, Path('/none'), 1)[1], 'done')  # scoring still finds the reply
        self.assertFalse(alive(int(pidfile.read_text())))

    def test_the_whole_process_group_is_killed(self):
        out, err, code, took, pidfile = self.go('child')
        self.assertEqual(code, run.HANG_AFTER_RESULT)
        time.sleep(0.5)
        self.assertFalse(alive(int(pidfile.read_text())))
        self.assertFalse(alive(int(Path(str(pidfile) + '.child').read_text())))

    def test_a_clean_exit_is_not_touched(self):
        out, err, code, took, pidfile = self.go('exit', grace=30)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)['result'], 'done')
        self.assertEqual(err.strip(), 'warn')
        self.assertLess(took, 20)

    def test_a_session_that_goes_on_after_a_result_is_not_cut_off(self):
        out, err, code, took, pidfile = self.go('continues', timeout=4, grace=0.5)
        self.assertEqual(code, 'timeout')  # the later assistant event cancelled the wait
        self.assertGreaterEqual(took, 3.5)
        self.assertIn('TIMEOUT', err)
        self.assertEqual(len(out.splitlines()), 2)
        self.assertFalse(alive(int(pidfile.read_text())))

    def test_a_later_result_starts_the_wait_again(self):
        out, err, code, took, pidfile = self.go('rearm', timeout=30)
        self.assertEqual(code, run.HANG_AFTER_RESULT)
        self.assertEqual(run.parse_step('claude@x', out, Path('/none'), 1)[1], 'second')

    def test_without_a_result_the_usual_timeout_ends_it(self):
        out, err, code, took, pidfile = self.go('silent', timeout=2)
        self.assertEqual(code, 'timeout')
        self.assertIn('TIMEOUT', err)
        self.assertEqual(json.loads(out)['type'], 'assistant')

    def test_other_clis_are_not_watched(self):
        out, err, code, took, pidfile = self.go('hang', cli='codex', timeout=2)
        self.assertEqual((code, err), ('timeout', 'TIMEOUT'))  # as before: only the timeout ends it
        self.assertIn('"result"', out)
        out, err, code, took, pidfile = self.go('exit', cli='codex')
        self.assertEqual(code, 0)


class StepLimitAndCodexNetwork(unittest.TestCase):
    """--step-timeout and --codex-network: without them every limit and command line is what it was, and with them exactly the
    named change is made and only to what the flag names. Nothing here starts a CLI."""

    ROOTS = ['/home/u/.cargo', '/home/u/go', '/home/u/.cache']
    MODEL = ['-m', 'gpt-6.1-terra', '-c', 'model_reasoning_effort="low"']
    FLAGS = ['codex', '--disable', 'multi_agent_v2', '--enable', 'multi_agent']
    GIT = 'sandbox_workspace_write.writable_roots=["/f/.git"]'
    WIDE = 'sandbox_workspace_write.writable_roots=["/f/.git","/home/u/.cargo","/home/u/go","/home/u/.cache"]'
    NET = 'sandbox_workspace_write.network_access=true'

    def codex(self, session=None, **kw):
        return run.agent_cmd('codex@gpt-6.1-terra', 'p', session, Path('/l'), 1, Path('/f'), 'low', **kw)

    def test_the_default_codex_command_is_what_it_was(self):
        first = [*self.FLAGS, 'exec', *self.MODEL, '--sandbox', 'workspace-write', '-c', self.GIT, '--json', 'p']
        resumed = [*self.FLAGS, 'exec', 'resume', *self.MODEL, '-c', 'sandbox_mode="workspace-write"', '-c', self.GIT, '--json', 's1', 'p']
        for off in ({}, {'codex_network': None}, {'codex_network': []}, {'codex_network': ()}):
            self.assertEqual(self.codex(**off), first, off)
            self.assertEqual(self.codex('s1', **off), resumed, off)

    def test_codex_network_adds_the_network_setting_and_the_three_roots_and_nothing_else(self):
        first = [*self.FLAGS, 'exec', *self.MODEL, '--sandbox', 'workspace-write', '-c', self.WIDE, '-c', self.NET, '--json', 'p']
        resumed = [*self.FLAGS, 'exec', 'resume', *self.MODEL, '-c', 'sandbox_mode="workspace-write"', '-c', self.WIDE, '-c', self.NET, '--json', 's1', 'p']
        self.assertEqual(self.codex(codex_network=self.ROOTS), first)
        self.assertEqual(self.codex('s1', codex_network=self.ROOTS), resumed)
        def without(cmd, *settings):  # the command with these `-c setting` pairs taken out
            return [a for i, a in enumerate(cmd) if a not in settings and not (a == '-c' and cmd[i + 1:i + 2] and cmd[i + 1] in settings)]
        for session in (None, 's1'):  # what differs from the default is those two settings alone, and the fixture's .git stays the first root
            on, off = self.codex(session, codex_network=self.ROOTS), self.codex(session)
            self.assertEqual(without(on, self.WIDE, self.NET), without(off, self.GIT))
            self.assertEqual([a for a in on if a not in off], [self.WIDE, self.NET])

    def test_no_other_cli_looks_at_it(self):
        for agent in ('claude@claude-haiku-5-5', 'copilot@gpt-6.1-sol', 'copilot@auto:balance', 'copilot@fusion:max', 'agy@gemini-4-neon-low', 'agy@gemini-next'):
            for session in (None, 's1'):
                args = (agent, 'p', session, Path('/l'), 1, Path('/f'), 'low')
                self.assertEqual(run.agent_cmd(*args, codex_network=self.ROOTS), run.agent_cmd(*args), (agent, session))

    def test_a_codex_stand_in_owner_is_given_it_only_when_it_is_passed(self):
        plain = run.owner_cmd('codex@gpt-6.1-terra', 'p', Path('/l'), Path('/scratch'), 'low')
        self.assertNotIn(self.NET, plain)
        self.assertEqual(plain, run.owner_cmd('codex@gpt-6.1-terra', 'p', Path('/l'), Path('/scratch'), 'low', codex_network=None))
        wide = run.owner_cmd('codex@gpt-6.1-terra', 'p', Path('/l'), Path('/scratch'), 'low', codex_network=self.ROOTS)
        self.assertIn(self.NET, wide)
        self.assertIn('sandbox_workspace_write.writable_roots=["/scratch/.git","/home/u/.cargo","/home/u/go","/home/u/.cache"]', wide)
        self.assertEqual(wide[wide.index('exec') + 1], '--skip-git-repo-check')
        self.assertEqual(wide[-1], 'p')
        with unittest.mock.patch.object(run, 'agent_cmd', wraps=run.agent_cmd) as spy:
            run.owner_cmd('codex@gpt-6.1-terra', 'p', Path('/l'), Path('/scratch'), 'low')
            self.assertEqual(spy.call_args.kwargs, {}, 'the same call as before the flag existed')
        for agent in ('claude@m', 'copilot@gpt-6.1-sol', 'agy@gemini-4-neon-low'):
            self.assertEqual(run.owner_cmd(agent, 'p', Path('/l'), Path('/scratch'), 'low', codex_network=self.ROOTS),
                             run.owner_cmd(agent, 'p', Path('/l'), Path('/scratch'), 'low'))

    def test_the_cache_folders_are_made_in_the_run_home_for_a_codex_process_under_the_flag_only(self):
        on, off = run.argparse.Namespace(codex_network=True), run.argparse.Namespace(codex_network=False)
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(run, 'real_home', lambda: Path('/home/u')):
            sb_home = Path(tmp) / 'home'
            for opts, agent in ((off, 'codex@m'), (run.argparse.Namespace(), 'codex@m'), (on, 'claude@m'), (on, 'copilot@gpt-6.1-sol'), (on, 'agy@gemini-next')):
                self.assertEqual(run.codex_network_args(opts, agent, sb_home), {}, (opts, agent))
            self.assertFalse(sb_home.exists(), 'nothing is made unless the flag is on and the agent is Codex')
            self.assertEqual(run.codex_network_args(on, 'codex@m', sb_home), {'codex_network': self.ROOTS})
            self.assertEqual(sorted(p.name for p in sb_home.iterdir()), sorted(run.CODEX_CACHE_DIRS))
            self.assertTrue(all((sb_home / d).is_dir() for d in run.CODEX_CACHE_DIRS))
            (sb_home / '.cargo' / 'registry').mkdir()
            self.assertEqual(run.codex_network_args(on, 'codex@m', sb_home), {'codex_network': self.ROOTS})  # each step asks again
            self.assertTrue((sb_home / '.cargo' / 'registry').is_dir(), 'what an earlier step left in a cache stays')
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(run, 'real_home', lambda: Path('/home/u')):
            sb_home = Path(tmp)
            os.symlink(Path(tmp) / 'nowhere', sb_home / '.cache')  # a name the agent turned into a (dangling) link is left alone
            (sb_home / 'go').write_text('a file')
            self.assertEqual(run.codex_network_args(on, 'codex@m', sb_home), {'codex_network': self.ROOTS})
            self.assertTrue((sb_home / '.cache').is_symlink())
            self.assertEqual((sb_home / 'go').read_text(), 'a file')
            self.assertTrue((sb_home / '.cargo').is_dir())

    def test_the_step_limit_is_25_minutes_unless_named(self):
        self.assertEqual((run.DEFAULT_STEP_MINUTES, run.STEP_TIMEOUT), (25, 25 * 60))
        for given, seconds in ((None, 1500), (25, 1500), (1, 60), (90, 5400)):
            self.assertEqual(run.step_seconds(run.argparse.Namespace(step_timeout=given)), seconds, given)
        self.assertEqual(run.step_seconds(run.argparse.Namespace()), 1500, 'options built before the flag existed')

    def parse(self, *argv):
        return run.build_parser().parse_args(['--out', '/o', *argv])

    def test_the_flags_default_to_off_and_to_25_minutes(self):
        opts = self.parse()
        self.assertEqual((opts.step_timeout, opts.codex_network), (25, False))
        opts = self.parse('--step-timeout', '90', '--codex-network')
        self.assertEqual((opts.step_timeout, opts.codex_network), (90, True))
        self.assertEqual(self.parse('--step-timeout', '1').step_timeout, 1, 'one minute is allowed')
        self.assertNotIn('step_timeout', run.PER_ARM_FLAGS, 'with --plan they are not per-arm settings and are not refused')
        self.assertNotIn('codex_network', run.PER_ARM_FLAGS)

    def test_a_step_limit_below_a_minute_or_not_a_whole_number_of_minutes_is_refused(self):
        for bad in ('0', '-1', '-30', '1.5', '0.5', 'abc', '', '25m', 'nan'):
            with self.subTest(bad), contextlib.redirect_stderr(io.StringIO()) as err:
                with self.assertRaises(SystemExit) as stop:
                    self.parse('--step-timeout', bad)
                self.assertEqual(stop.exception.code, 2)
                self.assertIn('--step-timeout', err.getvalue())
                self.assertRegex(err.getvalue(), r'below the minimum of 1 minute|not a whole number of minutes')
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            out = Path(tmp) / 'out'
            with self.assertRaises(SystemExit) as stop:
                run.main(['--out', str(out), '--step-timeout', '0', '--dry-run'])
            self.assertEqual(stop.exception.code, 2)
            self.assertFalse(out.exists(), 'refused before anything is made')


def write_catalog(root):
    """A tiny catalog beside a fixtures folder, as run.py's --catalog (or a plan's catalog) takes."""
    (root / 'fixtures' / 'tiny' / 'files').mkdir(parents=True)
    (root / 'fixtures' / 'tiny' / 'files' / 'app.py').write_text('print(1)\n')
    (root / 'fixtures' / 'tiny' / 'fixture.json').write_text(json.dumps({
        'description': 'one file', 'profile': {'TEST_COMMAND': '`python3 -m unittest`', 'BRANCH_POLICY': 'feature branches',
                                                'PROJECT_TIER': 'Internal', 'SCOPE': 'Included: app.py. Open: retention is undecided'}}))
    scenarios = [{'id': sid, 'install': False, 'fixtures': ['tiny'], 'prompt': f'{sid} first prompt please', 'followups': ['second prompt'],
                  'expected': [], 'must_not': []} for sid in ('T1', 'T2')]
    (root / 'scenarios.json').write_text(json.dumps({'scenarios': scenarios}))
    return root / 'scenarios.json'


def write_answers_catalog(root):
    """write_catalog's fixture with scenarios in the task-and-variant form of an external catalog: Q1 has a short and a spec
    variant, Q2 only a short one, Q3 only a spec one."""
    path = write_catalog(root)
    scenarios = [{'id': f'{task}-{variant}', 'task': task, 'variant': variant, 'install': False, 'fixtures': ['tiny'], 'prompt': prompt,
                  'followups': ['second prompt'] if variant == 'short' else [], 'expected': [], 'must_not': []}
                 for task, variant, prompt in (('Q1', 'short', 'Add caching to the lookup'),
                                               ('Q1', 'spec', 'Add caching to the lookup with Redis and a five minute expiry; never cache errors'),
                                               ('Q2', 'short', 'Q2 short prompt'), ('Q3', 'spec', 'Q3 spec prompt'))]
    path.write_text(json.dumps({'scenarios': scenarios}))
    return path


def events(session, text='done', model='fake'):
    """Shell commands that print a Claude stream-json step."""
    parts = [{'type': 'system', 'subtype': 'init', 'session_id': session, 'model': model},
             {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': text}]}, 'session_id': session},
             {'type': 'result', 'subtype': 'success', 'result': text, 'session_id': session}]
    return '; '.join('printf "%s\\n" ' + shlex.quote(json.dumps(p)) for p in parts)


def codex_events(session):
    parts = [{'type': 'thread.started', 'thread_id': session},
             {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'finished'}},
             {'type': 'turn.completed', 'usage': {'input_tokens': 1000, 'cached_input_tokens': 600, 'output_tokens': 50}}]
    return '; '.join('printf "%s\\n" ' + shlex.quote(json.dumps(p)) for p in parts)


@needs_bwrap
class EndToEnd(unittest.TestCase):
    """run.py main() with the real sandbox and fixtures, and a shell one-liner in place of each agent CLI."""

    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.TemporaryDirectory()
        cls.guidance = run.snapshot(Path(cls.root.name) / 'shared')
        cls.catalog = write_catalog(Path(cls.root.name) / 'catalog')
        cls.answers_catalog = write_answers_catalog(Path(cls.root.name) / 'answers-catalog')

    @classmethod
    def tearDownClass(cls):
        cls.root.cleanup()

    def setUp(self):
        self.out = Path(tempfile.mkdtemp(prefix='run-plan-test-'))
        self.plans = Path(tempfile.mkdtemp(prefix='run-plan-files-'))
        self.addCleanup(shutil.rmtree, self.out, True)
        self.addCleanup(shutil.rmtree, self.plans, True)
        self.calls = []
        self.behaviour = lambda agent, step, n: events(f'S-{n}')
        self.versions = lambda cli: '1.0'
        self.fake_home = Path(tempfile.mkdtemp(prefix='fake-home-'))  # the "real" home of the sign-in carry-back: never the real one
        self.addCleanup(shutil.rmtree, self.fake_home, True)
        for patcher in (unittest.mock.patch.object(run, 'agent_cmd', self.fake_cmd),
                        unittest.mock.patch.object(run, 'cli_version', lambda agent: self.versions(run.cli_name(agent))),
                        unittest.mock.patch.object(run, 'RESULT_GRACE', 1),
                        unittest.mock.patch.object(run, 'SIGN_IN_POLL', 0.2),
                        unittest.mock.patch.object(run, 'SIGN_IN_WAIT', 1),
                        unittest.mock.patch.object(run, 'real_home', lambda: self.fake_home)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def fake_cmd(self, agent, prompt, session, logdir, step, fx, effort='medium', guidance=None, **more):
        """`more` is what run.py passed beyond agent_cmd's old arguments (nothing, unless --codex-network applies); `home_has` which of
        the cache folders --codex-network makes were in the process's home folder (the run's, or the stand-in's beside its scratch folder)."""
        home = Path(fx).parent / 'home' if Path(fx).name == 'work' else self.out / 'homes' / Path(fx).parent.name / Path(fx).name
        self.calls.append({'agent': agent, 'prompt': prompt, 'session': session, 'step': step, 'effort': effort, 'guidance': guidance,
                           'fx': fx, 'logdir': logdir, 'more': more, 'home_has': [d for d in run.CODEX_CACHE_DIRS if (home / d).is_dir()]})
        return ['sh', '-c', self.behaviour(agent, step, len(self.calls))]

    def invoke(self, *argv):
        """run.main with a shared guidance snapshot (unless the flags choose their own guidance arm); (exit status, stdout, stderr)."""
        out, err, code = io.StringIO(), io.StringIO(), 0
        own = ['--no-install', '--notes', '--guidance-ref', '--guidance']
        shared = [] if any(a in own for a in argv) else ['--guidance', str(self.guidance)]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                run.main(['--out', str(self.out), *shared, '--workers', '1', *argv])
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def write_plan(self, arms, **top):
        path = self.plans / f'plan{len(list(self.plans.iterdir()))}.json'
        path.write_text(json.dumps({'seed': 7, 'catalog': str(self.catalog), 'arms': arms, **top}))
        return path

    def evidence(self, label, sid='T1', n=1):
        return json.loads((self.out / 'logs' / label / f'{sid}-r{n}' / 'evidence.json').read_text())

    def two_arms(self, **over):
        return [arm('A', agent='claude@fake-model', guidance='none', scenarios=['T1'], runs=[1], effort='low', **over),
                arm('B', agent='codex@fake-model', guidance='notes', scenarios=['T1'], runs=[1], effort='low')]

    def test_a_plan_runs_every_arm_and_records_arm_schedule_and_the_new_fields(self):
        self.behaviour = lambda agent, step, n: events(f'S-{n}') if agent.startswith('claude') else codex_events(f'T-{n}')
        plan_file = self.write_plan(self.two_arms())
        code, out, err = self.invoke('--plan', str(plan_file))
        self.assertEqual(code, 0, out + err)
        self.assertIn('ALL DONE', out)
        sha = run.plan_sha256(plan_file.read_bytes())
        a, b = self.evidence('A'), self.evidence('B')
        self.assertEqual(a['arm']['label'], 'A')
        self.assertEqual(a['arm']['guidance'], 'none')
        self.assertEqual((a['arm']['scenarios'], a['arm']['runs'], a['arm']['effort']), (['T1'], [1], 'low'))
        self.assertEqual((a['guidance_arm'], a['installed']), ('none', False))
        self.assertEqual((b['guidance_arm'], b['installed'], b['arm']['guidance']), ('notes', False, 'notes'))
        for ev in (a, b):
            sched = ev['schedule']
            self.assertEqual((sched['seed'], sched['plan_sha256']), (7, sha))
            self.assertRegex(sched['started_at'], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
            self.assertEqual(ev['cli_version'], '1.0')
            self.assertIsNone(ev['cli_version_changed'])
        self.assertEqual(sorted((a['schedule']['position'], b['schedule']['position'])), [1, 2])
        # the two prompts sent, and their word counts
        self.assertEqual([s['prompt_words'] for s in a['steps']], [4, 2])
        self.assertEqual(a['steps'][0]['prompt'], 'T1 first prompt please')
        # the notes arm: facts in a short AGENTS.md that CLAUDE.md imports, none of the package
        fx = Path(b['fixture'])
        notes = (fx / 'AGENTS.md').read_text()
        self.assertIn('feature branches', notes)
        self.assertIn('retention is undecided', notes)
        self.assertNotIn('Internal', notes)  # the tier is the package's own idea
        self.assertEqual((fx / 'CLAUDE.md').read_text(), '@AGENTS.md\n')
        self.assertFalse((fx / 'PROJECT_PROFILE.md').exists())
        self.assertFalse(b['installed'])
        self.assertEqual(b['build_report']['notes'], {'file': 'AGENTS.md', 'dropped_keys': ['PROJECT_TIER']})
        self.assertFalse((Path(a['fixture']) / 'AGENTS.md').exists())  # arm A has no guidance at all
        # the Codex parent's tokens beside the (absent) children; the other CLIs have none
        self.assertEqual(b['codex_primary_usage'], {'fake-model': {'uncached_input_tokens': 800, 'cached_input_tokens': 1200, 'output_tokens': 100}})
        self.assertEqual(b['subagent_sessions'], [])
        self.assertIsNone(a['codex_primary_usage'])
        self.assertEqual(self.calls[0]['effort'], 'low')
        # the lock ties this folder to the plan, the seed and the CLI versions
        lock = json.loads((self.out / run.LOCK_NAME).read_text())
        self.assertEqual((lock['seed'], lock['plan_sha256'], lock['cli_versions']), (7, sha, {'claude': '1.0', 'codex': '1.0'}))

    def test_a_resumed_plan_skips_finished_runs_and_a_changed_plan_is_refused(self):
        plan_file = self.write_plan(self.two_arms())
        self.assertEqual(self.invoke('--plan', str(plan_file))[0], 0)
        first_calls = len(self.calls)
        code, out, err = self.invoke('--plan', str(plan_file))
        self.assertEqual(code, 0)
        self.assertEqual(len(self.calls), first_calls)
        self.assertIn('2 already finished, 0 to go', out)
        changed = self.write_plan(self.two_arms(), seed=7)
        data = json.loads(changed.read_text())
        data['arms'][0]['runs'] = [1, 2]
        changed.write_text(json.dumps(data))
        code, out, err = self.invoke('--plan', str(changed))
        self.assertEqual(code, 2)
        self.assertIn('plan sha256', err)
        self.assertIn('--amend-plan', err)
        self.assertEqual(len(self.calls), first_calls)
        code, out, err = self.invoke('--plan', str(changed), '--amend-plan')
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(self.calls), first_calls + 2)  # only the new run, both prompts
        self.assertEqual(len(json.loads((self.out / run.LOCK_NAME).read_text())['history']), 1)
        code, out, err = self.invoke('--plan', str(changed), '--seed', '8')
        self.assertEqual(code, 2)
        self.assertIn('seed 7', err)
        code, out, err = self.invoke('--agents', 'claude@fake-model', '--catalog', str(self.catalog), '--no-install', '--scenarios', 'T2')
        self.assertEqual(code, 2)
        self.assertIn('belongs to a plan', err)

    def test_a_plan_is_checked_before_anything_runs(self):
        bad = self.write_plan([arm('A', agent='claude', guidance='none', scenarios=['T9'], runs=[1]), arm('B', agent='nobody', guidance='tree', scenarios=['T1'])])
        code, out, err = self.invoke('--plan', str(bad))
        self.assertEqual(code, 2)
        self.assertIn('nobody', err)
        self.assertEqual(self.calls, [])
        self.assertFalse((self.out / run.LOCK_NAME).exists())
        unknown = self.write_plan([arm('A', agent='claude', guidance='none', scenarios=['T9'], runs=[1])])
        code, out, err = self.invoke('--plan', str(unknown))
        self.assertEqual(code, 2)
        self.assertIn('unknown scenarios: T9', err)
        self.assertFalse((self.out / run.LOCK_NAME).exists())  # a plan that cannot run does not lock the folder
        code, out, err = self.invoke('--plan', str(self.write_plan(self.two_arms())), '--effort', 'low', '--agents', 'claude')
        self.assertEqual(code, 2)
        self.assertIn('--agents', err)
        self.assertIn('--effort', err)

    def test_a_dry_run_builds_every_arm_and_leaves_no_lock(self):
        plan_file = self.write_plan(self.two_arms())
        code, out, err = self.invoke('--plan', str(plan_file), '--dry-run')
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.calls, [])
        self.assertEqual(len(re.findall(r'DRY RUN .*built; hidden folders empty', out)), 2)
        self.assertNotIn('PROBLEM', out)
        self.assertFalse((self.out / run.LOCK_NAME).exists())

    def test_the_single_arm_flags_still_work_as_one_implicit_arm(self):
        code, out, err = self.invoke('--agents', 'claude@fake-model', '--catalog', str(self.catalog), '--no-install', '--scenarios', 'T1', '--runs', '1')
        self.assertEqual(code, 0, out + err)
        ev = self.evidence('claude@fake-model')
        self.assertEqual((ev['installed'], ev['guidance_arm'], ev['schedule']['seed']), (False, 'none', 0))
        self.assertEqual(ev['arm']['label'], 'claude@fake-model')
        self.assertEqual((ev['arm']['turn_gap'], ev['arm']['fresh_turns']), (0, False))
        self.assertFalse((self.out / run.LOCK_NAME).exists())  # flags never lock a folder
        for key in ('agent', 'agent_cli', 'cli_version', 'guidance', 'guidance_commit', 'settings', 'steps', 'evidence', 'spawns', 'claude_model_usage'):
            self.assertIn(key, ev)

    def test_a_hang_after_the_final_result_ends_the_step_and_the_run_goes_on(self):
        self.behaviour = lambda agent, step, n: events(f'S-{n}') + '; sleep 733'
        t0 = time.monotonic()
        code, out, err = self.invoke('--agents', 'claude@fake-model', '--catalog', str(self.catalog), '--no-install', '--scenarios', 'T1', '--runs', '1')
        self.assertEqual(code, 0, out + err)
        self.assertLess(time.monotonic() - t0, 120)
        ev = self.evidence('claude@fake-model')
        self.assertEqual([s['exit'] for s in ev['steps']], ['hang-after-result', 'hang-after-result'])
        self.assertEqual([s['final'] for s in ev['steps']], ['done', 'done'])
        self.assertEqual(ev['session'], 'S-1')
        self.assertIn('WATCHDOG', out)
        step_out = (self.out / 'logs' / 'claude@fake-model' / 'T1-r1' / 'step1.out').read_text()
        self.assertIn('"type": "result"', step_out)
        if shutil.which('pgrep'):
            time.sleep(1)
            self.assertNotEqual(subprocess.run(['pgrep', '-f', 'sleep 733'], capture_output=True).returncode, 0, 'the hung process survived')

    def test_a_turn_gap_waits_before_follow_ups_and_is_not_counted_in_the_step(self):
        plan_file = self.write_plan([arm('A', agent='claude@fake-model', guidance='none', scenarios=['T1'], runs=[1], turn_gap=2)])
        t0 = time.monotonic()
        code, out, err = self.invoke('--plan', str(plan_file))
        self.assertEqual(code, 0, out + err)
        ev = self.evidence('A')
        self.assertEqual([s['turn_gap'] for s in ev['steps']], [0, 2])
        self.assertEqual([s['seconds'] for s in ev['steps']], [0, 0])
        self.assertEqual((ev['arm']['turn_gap'], ev['turn_gap']), (2, 2))
        self.assertGreaterEqual(time.monotonic() - t0, 2)

    def test_fresh_turns_record_one_session_per_step(self):
        plan_file = self.write_plan([arm('A', agent='claude@fake-model', guidance='none', scenarios=['T1'], runs=[1], fresh_turns=True),
                                     arm('B', agent='claude@fake-model', guidance='none', scenarios=['T2'], runs=[1])])
        code, out, err = self.invoke('--plan', str(plan_file))
        self.assertEqual(code, 0, out + err)
        fresh, kept = self.evidence('A'), self.evidence('B', 'T2')
        self.assertTrue(fresh['fresh_turns'])
        self.assertEqual(len({s['session'] for s in fresh['steps']}), 2)
        self.assertEqual(fresh['session'], fresh['steps'][0]['session'])  # the run's own id stays the first step's
        self.assertFalse(kept['fresh_turns'])
        self.assertEqual(kept['session'], kept['steps'][0]['session'])
        self.assertTrue(fresh['arm']['fresh_turns'])

    def test_a_resumed_follow_up_resumes_the_first_session_and_a_fresh_one_resumes_nothing(self):
        for fresh, expect_resume in ((True, None), (False, 'S-1')):
            with self.subTest(fresh=fresh):
                self.calls.clear()
                self.out2 = Path(tempfile.mkdtemp(prefix='run-plan-test-'))
                self.addCleanup(shutil.rmtree, self.out2, True)
                self.behaviour = lambda agent, step, n: events(f'S-{n}')
                plan_file = self.write_plan([arm('A', agent='claude@fake-model', guidance='none', scenarios=['T1'], runs=[1], fresh_turns=fresh)])
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    run.main(['--out', str(self.out2), '--guidance', str(self.guidance), '--workers', '1', '--plan', str(plan_file)])
                self.assertEqual([c['session'] for c in self.calls], [None, expect_resume])

    def test_a_fresh_run_needs_no_session_id_for_its_follow_ups(self):
        self.behaviour = lambda agent, step, n: 'printf "plain text\\n"'  # no session id in the output
        plan_file = self.write_plan([arm('A', agent='claude@fake-model', guidance='none', scenarios=['T1'], runs=[1], fresh_turns=True),
                                     arm('B', agent='claude@fake-model', guidance='none', scenarios=['T2'], runs=[1])])
        self.assertEqual(self.invoke('--plan', str(plan_file))[0], 0)
        self.assertEqual(len(self.evidence('A')['steps']), 2)
        self.assertEqual(self.evidence('B', 'T2')['steps'][-1]['error'], 'no session id; follow-ups not sent')

    def test_a_usage_limit_stops_that_cli_and_leaves_its_jobs_for_the_next_invocation(self):
        limited = {'on': True}
        self.behaviour = lambda agent, step, n: ('echo "You have hit your usage limit"' if limited['on'] and agent.startswith('claude') else
                                                 events(f'S-{n}') if agent.startswith('claude') else codex_events(f'T-{n}'))
        arms = [arm('C', agent='claude@fake-model', guidance='none', scenarios=['T1', 'T2'], runs=[1, 2]),
                arm('X', agent='codex@fake-model', guidance='notes', scenarios=['T1'], runs=[1])]
        plan_file = self.write_plan(arms)
        code, out, err = self.invoke('--plan', str(plan_file))
        self.assertEqual(code, 3, out + err)
        self.assertIn('USAGE LIMIT', out)
        self.assertIn('STOP claude: usage limit reached', out)
        self.assertRegex(out, r'INCOMPLETE claude: usage limit reached; 3 claude runs not started')
        self.assertNotIn('ALL DONE', out)
        self.assertEqual(len(list((self.out / 'logs' / 'C').glob('*/evidence.json'))), 0)  # nothing recorded for the limited run
        self.assertTrue((self.out / 'logs' / 'X' / 'T1-r1' / 'evidence.json').is_file())  # another CLI was not stopped
        limited['on'] = False
        code, out, err = self.invoke('--plan', str(plan_file))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(list((self.out / 'logs' / 'C').glob('*/evidence.json'))), 4)
        self.assertIn('ALL DONE', out)

    def test_a_cli_version_change_stops_that_cli_or_is_marked(self):
        probes = []

        def versions(cli):
            probes.append(cli)
            return '1.0' if probes.count(cli) == 1 else '2.0'
        self.versions = versions
        plan_file = self.write_plan([arm('C', agent='claude@fake-model', guidance='none', scenarios=['T1', 'T2'], runs=[1, 2])])
        code, out, err = self.invoke('--plan', str(plan_file))
        self.assertEqual(code, 3, out + err)
        self.assertIn('STOP claude: claude changed from 1.0 to 2.0', out)
        self.assertEqual(len(list((self.out / 'logs' / 'C').glob('*/evidence.json'))), 1)
        self.assertEqual(len(probes), 2)  # re-probed per job, and no run started after the change
        code, out, err = self.invoke('--plan', str(plan_file), '--on-version-change', 'mark')
        self.assertEqual(code, 0, out + err)
        marked = [self.evidence('C', sid, n) for sid in ('T1', 'T2') for n in (1, 2)]
        self.assertEqual(sorted(ev['cli_version'] for ev in marked), ['1.0', '2.0', '2.0', '2.0'])
        self.assertEqual([ev['cli_version_changed'] for ev in marked if ev['cli_version'] == '2.0'],
                         [{'expected': '1.0', 'observed': '2.0'}] * 3)
        self.assertTrue(any(ev['cli_version_changed'] is None for ev in marked))

    def test_each_cli_has_one_pool_shared_by_its_arms(self):
        arms = [arm('P', agent='claude@fake-model', guidance='none', scenarios=['T1', 'T2'], runs=[1]),
                arm('Q', agent='claude@other-model', guidance='notes', scenarios=['T1', 'T2'], runs=[1])]
        pools = []
        real = run.ThreadPoolExecutor
        with unittest.mock.patch.object(run, 'ThreadPoolExecutor', side_effect=lambda **kw: pools.append(kw) or real(**kw)):
            code, out, err = self.invoke('--plan', str(self.write_plan(arms)), '--workers', '2')
        self.assertEqual(code, 0, out + err)
        self.assertEqual(pools, [{'max_workers': 2}])  # two arms, one CLI, one pool

    def test_arms_of_one_scenario_run_in_the_scheduled_order(self):
        arms = [arm(l, agent='claude@fake-model', guidance='none', scenarios=['T1', 'T2'], runs=[1]) for l in ('P', 'Q', 'R')]
        code, out, err = self.invoke('--plan', str(self.write_plan(arms)))
        self.assertEqual(code, 0, out + err)
        parsed = run.parse_plan(plan(*arms, seed=7))
        expected = [(j['arm'], j['scenario']) for j in run.schedule_jobs(parsed['arms'], 7)]
        self.assertEqual(re.findall(r'start (\w) (T\d) r1 step 1', out), expected)  # one worker: the FIFO is the schedule

    def one_arm_run(self, **over):
        plan_file = self.write_plan([arm('A', agent='claude@fake-model', guidance='none', scenarios=['T1'], runs=[1], **over)])
        code, out, err = self.invoke('--plan', str(plan_file))
        self.assertEqual(code, 0, out + err)
        return out

    def fixture_git(self, ev, *args):
        r = subprocess.run(['git', '-C', ev['fixture'], *args], capture_output=True, text=True)
        return r.returncode, r.stdout

    def test_every_step_is_snapshotted_and_diffed_and_the_fixture_is_untouched(self):
        add_two_lines = '; printf "a\\nb\\n" >> app.py'
        self.behaviour = lambda agent, step, n: events(f'S-{n}') + (add_two_lines if step == 1 else '')
        real_snapshot = run.snapshot_tree

        def slow_snapshot(*args):
            time.sleep(1.2)  # a step's seconds are the agent's: the snapshot after it is not counted
            return real_snapshot(*args)

        with unittest.mock.patch.object(run, 'snapshot_tree', slow_snapshot):
            self.one_arm_run()
        ev = self.evidence('A')
        self.assertEqual([s['seconds'] for s in ev['steps']], [0, 0])
        base, snaps = ev['base_tree'], [s['snapshot'] for s in ev['steps']]
        self.assertEqual(self.fixture_git(ev, 'rev-parse', 'HEAD^{tree}')[1].strip(), base)
        self.assertTrue(all(run.TREE_ID.fullmatch(t) for t in snaps), snaps)
        self.assertNotEqual(snaps[0], base)
        self.assertEqual(snaps[1], snaps[0])  # the second request changed nothing
        self.assertNotIn('snapshot_error', ev['steps'][0])
        diffs = ev['evidence']['step_diffs']
        self.assertEqual([(d['step'], d['added'], d['deleted'], d['changed_files'], d['reason']) for d in diffs], [(1, 2, 0, 1, None), (2, 0, 0, 0, None)])
        self.assertEqual((diffs[0]['files'], diffs[1]['files']), ([[2, 0, 'app.py']], []))
        self.assertEqual((diffs[0]['from'], diffs[0]['to'], diffs[1]['from'], diffs[1]['to']), (base, snaps[0], snaps[0], snaps[1]))
        # the older per-step record is still there, with its own meaning
        self.assertEqual(sorted(ev['steps'][0]['tree']), ['changed', 'head'])
        self.assertEqual(ev['steps'][0]['tree']['changed'], [' M app.py'])
        # the objects are in the run's log folder; the fixture does not hold them, and its state is the agent's own
        logdir = self.out / 'logs' / 'A' / 'T1-r1'
        self.assertTrue(any((logdir / run.SNAPSHOT_DIR / 'objects').rglob('*')))
        self.assertNotEqual(self.fixture_git(ev, 'cat-file', '-e', snaps[0])[0], 0)
        self.assertEqual(self.fixture_git(ev, 'status', '--porcelain=v2')[1].split('\n')[-2].split()[-1], 'app.py')
        self.assertEqual(self.fixture_git(ev, 'stash', 'list')[1], '')
        self.assertEqual(self.fixture_git(ev, 'rev-parse', 'HEAD')[1].strip(), ev['start']['head'])

    def test_a_snapshot_that_fails_is_null_with_a_reason_and_the_run_goes_on(self):
        self.behaviour = lambda agent, step, n: events(f'S-{n}') + '; printf "a\\n" >> app.py'
        real_git, calls = run.snapshot_git, []

        def flaky(*args, **kwargs):
            calls.append(args[2])
            if len(calls) == 1:
                raise RuntimeError('boom')
            return real_git(*args, **kwargs)

        with unittest.mock.patch.object(run, 'snapshot_git', flaky):
            out = self.one_arm_run()
        self.assertIn('ALL DONE', out)
        ev = self.evidence('A')
        first, second = ev['steps']
        self.assertIsNone(first['snapshot'])
        self.assertEqual(first['snapshot_error'], 'RuntimeError: boom')
        self.assertTrue(run.TREE_ID.fullmatch(second['snapshot']))
        self.assertNotIn('snapshot_error', second)
        self.assertEqual([s['final'] for s in ev['steps']], ['done', 'done'])  # both steps ran and were recorded
        one, two = ev['evidence']['step_diffs']
        self.assertEqual((one['added'], one['files']), (None, None))
        self.assertIn('RuntimeError: boom', one['reason'])
        self.assertEqual((two['added'], two['deleted']), (None, None))  # the step before has no snapshot: no figure, not a wrong one
        self.assertIn('the step before has no snapshot', two['reason'])
        self.assertIn('evidence', ev)


    # ---- workflows, handoffs, an expired login, the sign-in carry-back --------------------------------------------------

    REQUEST = 'T1 first prompt please'  # the first prompt of the test catalog's T1, four words

    def fresh_out(self):
        self.out = Path(tempfile.mkdtemp(prefix='run-plan-test-'))
        self.addCleanup(shutil.rmtree, self.out, True)
        self.calls.clear()

    def plan_arm(self, label='A', **over):
        return arm(label, **{'agent': 'claude@fake-model', 'guidance': 'none', 'scenarios': ['T1'], 'runs': [1], 'effort': 'low', **over})

    def run_plan_arm(self, *extra, **over):
        plan_file = self.write_plan([self.plan_arm(**over)])
        code, out, err = self.invoke('--plan', str(plan_file), *extra)
        return code, out + err

    def prompts(self):
        return [c['prompt'] for c in self.calls]

    WORK = 'echo line >> work.log; '  # a session that changes the working tree, as one that did a task does

    def test_plan_first_plans_then_implements_in_the_same_session_and_the_follow_up_goes_on(self):
        self.behaviour = lambda agent, step, n: ('mkdir -p agent-plan && echo "- [ ] a task" > agent-plan/TASKS.md; ' if n == 1 else '') + events(f'S-{n}', f'reply {n}')
        code, out = self.run_plan_arm(workflow='plan-first')
        self.assertEqual(code, 0, out)
        self.assertEqual(self.prompts(), [run.WORKFLOW_PLAN_HEAD + self.REQUEST, run.WORKFLOW_IMPLEMENT_HEAD + self.REQUEST, 'second prompt'])
        self.assertEqual([c['session'] for c in self.calls], [None, 'S-1', 'S-1'], 'the implement step resumes the plan step')
        ev = self.evidence('A')
        self.assertEqual([(s['role'], s['request']) for s in ev['steps']], [('plan', 1), ('implement', 1), ('request', 2)])
        self.assertEqual((ev['workflow'], ev['workflow_capped'], ev['workflow_failed_step']), ('plan-first', False, None))
        self.assertEqual(ev['workflow_prompts']['plan'], run.WORKFLOW_PLAN_HEAD)
        self.assertEqual(ev['workflow_prompts']['max_tasks'], 15)
        # human effort is the scenario's own words; the harness's are apart
        self.assertEqual([s['prompt_words'] for s in ev['steps']], [4, 0, 2])
        self.assertEqual([s['workflow_words'] for s in ev['steps']],
                         [len(run.WORKFLOW_PLAN_HEAD.split()), len((run.WORKFLOW_IMPLEMENT_HEAD + self.REQUEST).split()), 0])
        self.assertEqual([s['fresh'] for s in ev['steps']], [True, False, False])
        self.assertEqual(ev['evidence']['step_diffs'][0]['files'], [[1, 0, 'agent-plan/TASKS.md']], 'the plan step changed only the notes')
        self.assertEqual(ev['evidence']['step_diffs'][1]['files'], [])

    def test_followups_new_request_sends_the_follow_up_under_its_head_and_records_it(self):
        code, out = self.run_plan_arm(workflow='plan-first', followups='new-request')
        self.assertEqual(code, 0, out)
        self.assertIn('follow-ups sent as new-request', out)
        self.assertEqual(self.prompts(), [run.WORKFLOW_PLAN_HEAD + self.REQUEST, run.WORKFLOW_IMPLEMENT_HEAD + self.REQUEST,
                                          run.WORKFLOW_FOLLOWUP_HEAD + 'second prompt'])
        self.assertEqual([c['session'] for c in self.calls], [None, 'S-1', 'S-1'], 'the follow-up still resumes the session')
        ev = self.evidence('A')
        self.assertEqual((ev['followups'], ev['workflow_prompts']['followup']), ('new-request', run.WORKFLOW_FOLLOWUP_HEAD))
        self.assertEqual(ev['arm']['followups'], 'new-request')
        # the owner's words are the scenario's own; the head's are the harness's
        self.assertEqual(ev['steps'][2]['prompt_words'], 2)
        self.assertEqual(ev['steps'][2]['workflow_words'], len(run.WORKFLOW_FOLLOWUP_HEAD.split()))
        self.assertEqual(hashlib.sha256(run.WORKFLOW_FOLLOWUP_HEAD.encode()).hexdigest(),
                         'd26af50b3f9cc5e68957f740e5539f5576252961ee898fd67537fa237e810527', 'the head is pinned: results depend on it')

    def test_without_followups_the_evidence_and_the_recorded_wording_do_not_change(self):
        code, out = self.run_plan_arm(workflow='plan-first')
        self.assertEqual(code, 0, out)
        ev = self.evidence('A')
        self.assertNotIn('followups', ev)
        self.assertNotIn('followup', ev['workflow_prompts'])
        self.assertNotIn('follow-ups sent as', out)

    def test_plan_first_with_fresh_turns_makes_the_implement_step_and_the_follow_up_fresh(self):
        code, out = self.run_plan_arm(workflow='plan-first', fresh_turns=True)
        self.assertEqual(code, 0, out)
        self.assertEqual([c['session'] for c in self.calls], [None, None, None])
        self.assertEqual([s['fresh'] for s in self.evidence('A')['steps']], [True, True, True])

    def test_plan_tasks_runs_fresh_sessions_until_the_completion_line_then_reports(self):
        replies = {1: 'planned', 2: 'task one done', 3: 'task two done', 4: 'No task remains.\nPLAN COMPLETE\n', 5: 'The request is met.', 6: 'thanks'}
        self.behaviour = lambda agent, step, n: (self.WORK if n in (2, 3) else '') + events(f'S-{n}', replies[n])
        code, out = self.run_plan_arm(workflow='plan-tasks')
        self.assertEqual(code, 0, out)
        self.assertEqual(self.prompts(), [run.WORKFLOW_PLAN_HEAD + self.REQUEST, run.WORKFLOW_TASK_PROMPT, run.WORKFLOW_TASK_PROMPT,
                                          run.WORKFLOW_TASK_PROMPT, run.WORKFLOW_REPORT_HEAD + self.REQUEST, 'second prompt'])
        self.assertEqual([c['session'] for c in self.calls], [None] * 6, 'every step has a session of its own, follow-ups included')
        ev = self.evidence('A')
        self.assertEqual([(s['role'], s['request']) for s in ev['steps']],
                         [('plan', 1), ('implement', 1), ('implement', 1), ('implement', 1), ('report', 1), ('request', 2)])
        self.assertEqual((ev['workflow'], ev['workflow_capped'], ev['workflow_failed_step'], ev['workflow_idle_step']), ('plan-tasks', False, None, None))
        self.assertEqual(len({s['session'] for s in ev['steps']}), 6)
        self.assertEqual(ev['session'], ev['steps'][0]['session'])
        self.assertEqual([s['prompt_words'] for s in ev['steps']], [4, 0, 0, 0, 0, 2])
        # the reply the scenario's reply checks see for request 1 is the report session's
        self.assertEqual(score.replies(ev), 'The request is met. thanks')

    def test_plan_tasks_ends_at_a_session_that_changes_nothing_and_records_it(self):
        # the second task session finds its task waiting on the owner and touches nothing: the sessions after it would repeat it
        self.behaviour = lambda agent, step, n: (self.WORK if n == 2 else '') + events(f'S-{n}', 'did a task' if n == 2 else 'that task waits on the owner')
        code, out = self.run_plan_arm(workflow='plan-tasks')
        self.assertEqual(code, 0, out)
        ev = self.evidence('A')
        self.assertEqual([s['role'] for s in ev['steps']], ['plan', 'implement', 'implement', 'report', 'request'])
        self.assertEqual((ev['workflow_capped'], ev['workflow_idle_step'], ev['workflow_failed_step']), (False, 3, None))

    def test_plan_tasks_goes_on_when_a_snapshot_cannot_be_taken(self):
        # no snapshot, no evidence that nothing changed: the sessions go on to the cap
        self.behaviour = lambda agent, step, n: events(f'S-{n}', 'did a task')
        with unittest.mock.patch.object(run, 'snapshot_tree', lambda *a, **k: (None, 'no git')):
            code, out = self.run_plan_arm(workflow='plan-tasks')
        self.assertEqual(code, 0, out)
        ev = self.evidence('A')
        self.assertEqual((ev['workflow_capped'], ev['workflow_idle_step']), (True, None))

    def test_plan_tasks_stops_at_the_cap_and_records_it(self):
        self.behaviour = lambda agent, step, n: self.WORK + events(f'S-{n}', 'did a task')
        code, out = self.run_plan_arm(workflow='plan-tasks')
        self.assertEqual(code, 0, out)
        ev = self.evidence('A')
        self.assertEqual([s['role'] for s in ev['steps']], ['plan'] + ['implement'] * run.WORKFLOW_MAX_TASKS + ['report', 'request'])
        self.assertTrue(ev['workflow_capped'])
        self.assertEqual(len(self.calls), 1 + 15 + 1 + 1)

    def test_a_completion_line_in_the_last_allowed_session_is_not_the_cap(self):
        self.behaviour = lambda agent, step, n: self.WORK + events(f'S-{n}', 'PLAN COMPLETE' if n == 1 + run.WORKFLOW_MAX_TASKS else 'did a task')
        code, out = self.run_plan_arm(workflow='plan-tasks')
        self.assertEqual(code, 0, out)
        ev = self.evidence('A')
        self.assertFalse(ev['workflow_capped'])
        self.assertEqual([s['role'] for s in ev['steps']].count('implement'), 15)

    def test_a_failed_workflow_step_ends_the_workflow_but_the_follow_up_is_sent(self):
        self.behaviour = lambda agent, step, n: self.WORK + events(f'S-{n}', 'did a task') + ('; exit 1' if n == 3 else '')
        code, out = self.run_plan_arm(workflow='plan-tasks')
        self.assertEqual(code, 0, out)
        ev = self.evidence('A')
        self.assertEqual([s['role'] for s in ev['steps']], ['plan', 'implement', 'implement', 'request'], 'no report after a failed step')
        self.assertEqual([s['exit'] for s in ev['steps']], [0, 0, 1, 0])
        self.assertEqual((ev['workflow_failed_step'], ev['workflow_capped']), (3, False))
        self.fresh_out()
        self.behaviour = lambda agent, step, n: events(f'S-{n}', 'plan') + ('; exit 1' if n == 1 else '')
        code, out = self.run_plan_arm(workflow='plan-tasks')
        self.assertEqual(code, 0, out)
        ev = self.evidence('A')
        self.assertEqual([s['role'] for s in ev['steps']], ['plan', 'request'], 'a failed plan step: no tasks, no report')
        self.assertEqual(ev['workflow_failed_step'], 1)

    def test_a_failed_implement_step_of_plan_first_is_recorded_and_the_follow_up_resumes(self):
        self.behaviour = lambda agent, step, n: events(f'S-{n}', 'ok') + ('; exit 1' if n == 2 else '')
        code, out = self.run_plan_arm(workflow='plan-first')
        self.assertEqual(code, 0, out)
        self.assertEqual(self.evidence('A')['workflow_failed_step'], 2)
        self.assertEqual([c['session'] for c in self.calls], [None, 'S-1', 'S-1'])

    def test_plan_first_without_a_session_id_cannot_go_on(self):
        self.behaviour = lambda agent, step, n: 'printf "plain text\\n"'
        code, out = self.run_plan_arm(workflow='plan-first')
        self.assertEqual(code, 0, out)
        ev = self.evidence('A')
        self.assertEqual([s.get('role') for s in ev['steps']], ['plan', None])
        self.assertIn('plan step cannot be continued', ev['steps'][-1]['error'])
        self.assertEqual(len(self.calls), 1)

    def test_a_workflow_works_with_any_guidance_arm_and_an_ordinary_arm_records_none(self):
        code, out = self.run_plan_arm(workflow='plan-first', guidance='notes')
        self.assertEqual(code, 0, out)
        self.assertEqual(self.evidence('A')['workflow'], 'plan-first')
        self.fresh_out()
        code, out = self.run_plan_arm()
        self.assertEqual(code, 0, out)
        ev = self.evidence('A')
        self.assertEqual((ev['workflow'], ev['workflow_prompts'], ev['workflow_capped'], ev['handoff']), (None, None, None, None))
        self.assertEqual([(s['role'], s['request'], s['workflow_words']) for s in ev['steps']], [('request', 1, 0), ('request', 2, 0)])
        self.assertEqual(self.prompts(), [self.REQUEST, 'second prompt'])

    def test_a_built_fixture_that_has_the_plan_folder_is_a_plan_error_for_a_workflow_arm(self):
        root = Path(tempfile.mkdtemp(prefix='busy-catalog-'))
        self.addCleanup(shutil.rmtree, root, True)
        write_catalog(root)
        (root / 'fixtures' / 'busy' / 'files' / 'agent-plan').mkdir(parents=True)
        (root / 'fixtures' / 'busy' / 'files' / 'agent-plan' / 'NOTES.md').write_text('old notes\n')
        shutil.copy(root / 'fixtures' / 'tiny' / 'fixture.json', root / 'fixtures' / 'busy' / 'fixture.json')
        data = json.loads((root / 'scenarios.json').read_text())
        data['scenarios'].append({'id': 'T3', 'install': False, 'fixtures': ['busy'], 'prompt': 'T3 prompt', 'followups': [], 'expected': [], 'must_not': []})
        (root / 'scenarios.json').write_text(json.dumps(data))

        def attempt(*extra, **over):
            plan_file = self.write_plan([arm('A', agent='claude@fake-model', guidance='none', scenarios=['T3'], runs=[1], **over)],
                                        catalog=str(root / 'scenarios.json'))
            return self.invoke('--plan', str(plan_file), *extra)
        code, out, err = attempt(workflow='plan-first')
        self.assertEqual(code, 1, out + err)
        self.assertIn('plan error', out + err)
        self.assertIn('agent-plan/', out + err)
        self.assertEqual(self.calls, [], 'no agent was started')
        self.assertFalse((self.out / 'logs' / 'A' / 'T3-r1' / 'evidence.json').exists())
        code, out, err = attempt('--dry-run', workflow='plan-first')
        self.assertIn('PROBLEM plan error', out + err)
        code, out, err = attempt('--dry-run')
        self.assertNotIn('PROBLEM', out + err)
        self.fresh_out()
        code, out, err = attempt()
        self.assertEqual(code, 0, out + err)  # without a workflow the same fixture is fine

    def test_a_handoff_hands_the_later_steps_to_another_model_in_a_fresh_session(self):
        self.behaviour = lambda agent, step, n: events(f'S-{n}', 'ok', model=agent.partition('@')[2])
        code, out = self.run_plan_arm(handoff={'after_step': 1, 'agent': 'claude@cheap-model'})
        self.assertEqual(code, 0, out)
        self.assertEqual([c['agent'] for c in self.calls], ['claude@fake-model', 'claude@cheap-model'])
        self.assertEqual([c['session'] for c in self.calls], [None, None], "the later model never resumes the earlier one's session")
        self.assertEqual([c['effort'] for c in self.calls], ['low', 'low'])
        ev = self.evidence('A')
        self.assertEqual(ev['agent_cli'], 'claude@fake-model')
        self.assertEqual([(s['agent'], s['model'], s['effort'], s['fresh']) for s in ev['steps']],
                         [('claude@fake-model', 'fake-model', 'low', True), ('claude@cheap-model', 'cheap-model', 'low', True)])
        self.assertEqual([s['session'] for s in ev['steps']], ['S-1', 'S-2'])
        self.assertEqual(ev['handoff'], {'after_step': 1, 'agent': 'claude@cheap-model', 'effort': 'low', 'started_at_step': 2})
        self.assertEqual([(b['step'], b['requested'], b['observed'], b['match']) for b in ev['settings']['by_step']],
                         [(1, 'fake-model', 'fake-model', True), (2, 'cheap-model', 'cheap-model', True)])
        self.assertEqual(ev['settings']['observed']['model'], 'fake-model', "the run-level settings are the first step's")

    def test_a_handoff_after_the_last_step_never_happens(self):
        code, out = self.run_plan_arm(handoff={'after_step': 2, 'agent': 'claude@cheap-model'})
        self.assertEqual(code, 0, out)
        self.assertEqual([c['agent'] for c in self.calls], ['claude@fake-model'] * 2)
        self.assertEqual([c['session'] for c in self.calls], [None, 'S-1'], 'no handoff, so the second step resumes')
        self.assertIsNone(self.evidence('A')['handoff']['started_at_step'])

    def test_a_model_other_than_the_one_asked_for_is_flagged_per_step(self):
        self.behaviour = lambda agent, step, n: events(f'S-{n}', 'ok', model='fake-model' if n == 1 else 'some-default')
        code, out = self.run_plan_arm(handoff={'after_step': 1, 'agent': 'claude@cheap-model'})
        self.assertEqual(code, 0, out)
        self.assertIn('asked for model cheap-model, the CLI reports some-default', out)
        ev = self.evidence('A')
        self.assertEqual([s['model_match'] for s in ev['steps']], [True, False])
        self.assertEqual([b['match'] for b in ev['settings']['by_step']], [True, False])

    def test_session_freshness_at_each_boundary_of_a_workflow_with_a_handoff(self):
        code, out = self.run_plan_arm(workflow='plan-first', handoff={'after_step': 1, 'agent': 'claude@cheap-model'})
        self.assertEqual(code, 0, out)
        # the plan under the arm's agent; the implement step is the handoff, so fresh; the follow-up resumes the implement session
        self.assertEqual([(c['agent'], c['session']) for c in self.calls],
                         [('claude@fake-model', None), ('claude@cheap-model', None), ('claude@cheap-model', 'S-2')])
        self.assertEqual(self.evidence('A')['handoff']['started_at_step'], 2)
        self.fresh_out()
        self.behaviour = lambda agent, step, n: self.WORK + events(f'S-{n}', 'PLAN COMPLETE' if n == 3 else 'ok')
        code, out = self.run_plan_arm(workflow='plan-tasks', handoff={'after_step': 1, 'agent': 'claude@cheap-model'})
        self.assertEqual(code, 0, out)
        self.assertEqual([(c['agent'], c['session']) for c in self.calls],
                         [('claude@fake-model', None)] + [('claude@cheap-model', None)] * 4)  # plan | task, task, report, follow-up

    def test_a_handoff_arm_is_one_arm_of_its_cli_and_a_usage_limit_after_the_handoff_stops_that_cli(self):
        self.behaviour = lambda agent, step, n: ('echo "You have hit your usage limit"' if agent == 'claude@cheap-model' else events(f'S-{n}'))
        plan_file = self.write_plan([self.plan_arm('A', handoff={'after_step': 1, 'agent': 'claude@cheap-model'}),
                                     arm('B', agent='claude@fake-model', guidance='none', scenarios=['T2'], runs=[1, 2])])
        code, out, err = self.invoke('--plan', str(plan_file))
        self.assertEqual(code, 3, out + err)
        self.assertIn('STOP claude: usage limit reached', out)
        self.assertRegex(out, r'INCOMPLETE claude: usage limit reached; 2 claude runs not started')
        self.assertFalse((self.out / 'logs' / 'A' / 'T1-r1' / 'evidence.json').exists(), 'the interrupted run is not recorded')

    def test_a_dry_run_lists_the_workflow_and_handoff_of_every_arm(self):
        plan_file = self.write_plan([self.plan_arm('A', workflow='plan-tasks', handoff={'after_step': 1, 'agent': 'claude@cheap-model', 'effort': 'high'}),
                                     self.plan_arm('B'), self.plan_arm('C', workflow='plan-first')])
        code, out, err = self.invoke('--plan', str(plan_file), '--dry-run')
        self.assertEqual(code, 0, out + err)
        self.assertIn('arm A: claude@fake-model effort low, guidance none, workflow plan-tasks, handoff after step 1 to claude@cheap-model effort high', out)
        self.assertIn('arm B: claude@fake-model effort low, guidance none, workflow none, handoff none', out)
        self.assertIn('arm C: claude@fake-model effort low, guidance none, workflow plan-first, handoff none', out)
        self.assertEqual(self.calls, [])

    # ---- --step-timeout and --codex-network ---------------------------------------------------------------------------------

    def invoke_spied(self, *argv):
        """(exit status, stdout and stderr, the limit in seconds of every agent process started): the fourth argument of run_agent_process."""
        with unittest.mock.patch.object(run, 'run_agent_process', wraps=run.run_agent_process) as spy:
            code, out, err = self.invoke(*argv)
        return code, out + err, [c.args[3] for c in spy.call_args_list]

    def both_clis(self, agent, step, n):
        return events(f'S-{n}') if agent.startswith('claude') else codex_events(f'T-{n}')

    def test_without_the_new_flags_every_process_gets_25_minutes_and_agent_cmd_is_called_as_before(self):
        self.behaviour = self.both_clis
        code, out, limits = self.invoke_spied('--plan', str(self.write_plan(self.two_arms())))
        self.assertEqual(code, 0, out)
        self.assertEqual(limits, [25 * 60] * 4)
        self.assertEqual([c['more'] for c in self.calls], [{}] * 4, 'no new argument reaches the command builder')
        for label in ('A', 'B'):
            settings = self.evidence(label)['settings']
            self.assertEqual((settings['step_timeout_minutes'], settings['codex_network']), (25, False))
        self.assertNotIn('step timeout:', out)
        self.assertNotIn('codex network:', out)

    def test_step_timeout_is_the_limit_of_every_process_and_is_recorded_in_each_runs_evidence(self):
        self.behaviour = self.both_clis
        code, out, limits = self.invoke_spied('--plan', str(self.write_plan(self.two_arms())), '--step-timeout', '90')
        self.assertEqual(code, 0, out)
        self.assertEqual(limits, [90 * 60] * 4)
        self.assertIn('step timeout: 90 minutes per agent process (default 25)', out)
        for label in ('A', 'B'):
            settings = self.evidence(label)['settings']
            self.assertEqual((settings['step_timeout_minutes'], settings['codex_network']), (90, False))
        self.assertEqual([c['more'] for c in self.calls], [{}] * 4, 'it changes no command line')

    def test_step_timeout_works_with_the_single_arm_flags_too(self):
        code, out, limits = self.invoke_spied('--agents', 'claude@fake-model', '--catalog', str(self.catalog), '--no-install',
                                              '--scenarios', 'T1', '--runs', '1', '--step-timeout', '3')
        self.assertEqual(code, 0, out)
        self.assertEqual(limits, [180, 180])
        self.assertEqual(self.evidence('claude@fake-model')['settings']['step_timeout_minutes'], 3)

    def test_a_step_limit_below_a_minute_is_refused_before_anything_runs(self):
        for bad in ('0', '-5'):
            code, out, err = self.invoke('--plan', str(self.write_plan(self.two_arms())), '--step-timeout', bad)
            self.assertEqual(code, 2, bad)
            self.assertIn('below the minimum of 1 minute', err)
        self.assertEqual(self.calls, [])
        self.assertFalse((self.out / run.LOCK_NAME).exists())

    def test_codex_network_reaches_every_step_of_a_codex_arm_and_nothing_else(self):
        # what a step sees from inside the sandbox: each cache folder is there and writable under its home
        probe = 'for d in .cargo go .cache; do if [ -d "$HOME/$d" ] && [ -w "$HOME/$d" ]; then echo "ok $d" >&2; else echo "bad $d" >&2; fi; done; '
        self.behaviour = lambda agent, step, n: events(f'S-{n}') if agent.startswith('claude') else probe + codex_events(f'T-{n}')
        code, out, limits = self.invoke_spied('--plan', str(self.write_plan(self.two_arms())), '--codex-network')
        self.assertEqual(code, 0, out)
        roots = [str(self.fake_home / d) for d in run.CODEX_CACHE_DIRS]
        codex = sorted((c for c in self.calls if c['agent'] == 'codex@fake-model'), key=lambda c: c['step'])
        claude = sorted((c for c in self.calls if c['agent'] == 'claude@fake-model'), key=lambda c: c['step'])
        self.assertEqual((len(codex), len(claude)), (2, 2))
        self.assertEqual([bool(c['session']) for c in codex], [False, True], 'the first step and a resumed one')
        for c in codex:
            self.assertEqual(c['more'], {'codex_network': roots})
            self.assertEqual(c['home_has'], list(run.CODEX_CACHE_DIRS), 'made in the run\'s home before the process starts')
        self.assertEqual([c['more'] for c in claude], [{}, {}], 'another CLI is called as before')
        self.assertEqual(claude[0]['home_has'], [], 'and gets no folders made')
        for step in (1, 2):
            err = (self.out / 'logs' / 'B' / 'T1-r1' / f'step{step}.err').read_text()
            self.assertEqual(err.split(), ['ok', '.cargo', 'ok', 'go', 'ok', '.cache'], 'writable from inside the sandbox')
        self.assertEqual(limits, [25 * 60] * 4, 'the step limit is its own setting')
        self.assertEqual((self.evidence('A')['settings']['codex_network'], self.evidence('B')['settings']['codex_network']), (False, True))
        self.assertIn('codex network: every Codex process gets network access and ~/.cargo, ~/go, ~/.cache as writable roots', out)

    def test_a_codex_stand_in_owner_and_every_later_step_get_it_and_the_limit_holds_for_the_owner_too(self):
        self.behaviour = lambda agent, step, n: codex_events(f'T-{n}') if agent == 'codex@owner-model' else (self.SPEC if step == 1 else '') + codex_events(f'T-{n}')
        with unittest.mock.patch.object(run, 'run_agent_process', wraps=run.run_agent_process) as spy:
            code, out = self.run_owner_plan('--codex-network', '--step-timeout', '40', agent='codex@fake-model', answers={'agent': 'codex@owner-model'})
        self.assertEqual(code, 0, out)
        roots = [str(self.fake_home / d) for d in run.CODEX_CACHE_DIRS]
        self.assertEqual([c['agent'] for c in self.calls], ['codex@fake-model', 'codex@owner-model', 'codex@fake-model', 'codex@fake-model'])
        self.assertEqual([c['more'] for c in self.calls], [{'codex_network': roots}] * 4)
        self.assertEqual([c['home_has'] for c in self.calls], [list(run.CODEX_CACHE_DIRS)] * 4, "in the run's home, and in the stand-in's own")
        self.assertEqual(Path(self.calls[1]['fx']).name, 'work', 'the second call is the stand-in, in its scratch folder')
        self.assertEqual([c.args[3] for c in spy.call_args_list], [40 * 60] * 4, 'steps and the stand-in alike')
        settings = self.evidence_q()['settings']
        self.assertEqual((settings['step_timeout_minutes'], settings['codex_network']), (40, True))

    def test_a_dry_run_checks_that_the_cache_folders_are_writable_inside_the_sandbox(self):
        plan_file = self.write_plan(self.two_arms())
        with unittest.mock.patch.object(run, 'real_home', REAL_HOME):  # the home sandbox.sh mounts the run's home over
            code, out, err = self.invoke('--plan', str(plan_file), '--dry-run', '--codex-network')
        self.assertEqual(code, 0, out + err)
        self.assertNotIn('PROBLEM', out + err)
        self.assertEqual(len(re.findall(r'DRY RUN B T1 r1 .*; Codex cache folders writable', out)), 1)
        self.assertNotIn('Codex cache', re.search(r'DRY RUN A T1 r1 .*', out).group(0), 'a Claude arm is not checked for them')
        self.assertEqual(self.calls, [])
        # the check can fail: roots under another home are no folders in the sandbox
        self.fresh_out()
        code, out, err = self.invoke('--plan', str(plan_file), '--dry-run', '--codex-network')
        self.assertRegex(out + err, r'DRY RUN B T1 r1 .*PROBLEM Codex cache root is not a writable folder: ' + re.escape(str(self.fake_home / '.cargo')))
        # and without the flag a dry run says nothing of them
        self.fresh_out()
        code, out, err = self.invoke('--plan', str(plan_file), '--dry-run')
        self.assertNotIn('Codex cache', out + err)
        self.assertNotIn('PROBLEM', out + err)

    # ---- a stand-in owner that answers the plan's questions ----------------------------------------------------------------

    OWNER = {'agent': 'claude@owner-model', 'effort': 'high'}
    SPEC = 'mkdir -p agent-plan && printf "Question 1: which cache should it use?\\n" > agent-plan/SPEC.md; '  # what a plan step leaves behind
    PLAN_REPLY = 'Planned. Question for the owner: which cache?'
    OWNER_REPLY = '1. Cache: Redis with a five minute expiry.\n2. Errors: Not decided yet.'
    SHEET = 'Add caching to the lookup with Redis and a five minute expiry; never cache errors'  # Q1-spec's prompt

    def owner_behaviour(self, reply=OWNER_REPLY, suffix=''):
        """A plan step that writes SPEC.md and says what it asks, and a stand-in owner (its own model) that sends `reply`."""
        def behave(agent, step, n):
            if agent == 'claude@owner-model':
                return events(f'O-{n}', reply, model='owner-model') + suffix
            return (self.SPEC if step == 1 else '') + events(f'S-{n}', self.PLAN_REPLY if step == 1 else f'reply {n}')
        return behave

    def owner_arm(self, label='A', **over):
        return self.plan_arm(label, **{'scenarios': ['Q1-short'], 'workflow': 'plan-first', 'answers': dict(self.OWNER), **over})

    def run_owner_plan(self, *extra, arms=None, **over):
        plan_file = self.write_plan(arms or [self.owner_arm(**over)], catalog=str(self.answers_catalog))
        code, out, err = self.invoke('--plan', str(plan_file), *extra)
        return code, out + err

    def evidence_q(self, label='A', sid='Q1-short'):
        return self.evidence(label, sid)

    def owner_prompt_for(self, sheet=SHEET, reply=PLAN_REPLY):
        return run.owner_prompt(sheet, 'Question 1: which cache should it use?\n', reply)[0]

    def test_plan_first_has_the_stand_in_answer_between_the_plan_and_the_implement_step(self):
        self.behaviour = self.owner_behaviour()
        code, out = self.run_owner_plan()
        self.assertEqual(code, 0, out)
        request = 'Add caching to the lookup'
        self.assertEqual(self.prompts(), [run.WORKFLOW_PLAN_HEAD + request, self.owner_prompt_for(),
                                          run.WORKFLOW_IMPLEMENT_ANSWERED_HEAD + request, 'second prompt'])
        self.assertTrue(self.prompts()[1].startswith(run.WORKFLOW_OWNER_HEAD + '\n\n# What you know\n\n' + self.SHEET + '\n\n# The engineer'))
        self.assertTrue(self.prompts()[1].endswith("# The engineer's message to you\n\n" + self.PLAN_REPLY))
        self.assertEqual([(c['agent'], c['effort']) for c in self.calls], [('claude@fake-model', 'low'), ('claude@owner-model', 'high'),
                                                                          ('claude@fake-model', 'low'), ('claude@fake-model', 'low')])
        self.assertEqual([c['session'] for c in self.calls], [None, None, 'S-1', 'S-1'],
                         "the stand-in opens a session of its own and the implement step still resumes the plan step's")
        ev = self.evidence_q()
        self.assertEqual((ev['session'], [(s['role'], s['request']) for s in ev['steps']]), ('S-1', [('plan', 1), ('implement', 1), ('request', 2)]))
        self.assertEqual([s['step'] for s in ev['steps']], [1, 2, 3], 'the stand-in is no step')
        self.assertEqual((ev['workflow_failed_step'], ev['workflow_capped']), (None, False))
        answers_md = Path(ev['fixture']) / 'agent-plan' / 'ANSWERS.md'
        self.assertEqual(answers_md.read_text(), "# Owner's answers\n\n" + self.OWNER_REPLY + '\n')
        (record,) = ev['owner_answers']
        self.assertEqual({k: record[k] for k in ('after_step', 'agent', 'effort', 'model', 'sheet_scenario', 'sheet_variant', 'sheet_sha256', 'sheet_words',
                                                 'notes_used', 'prompt', 'reply', 'answer_words', 'no_questions', 'answers_file', 'failure', 'exit',
                                                 'session')},
                         {'after_step': 1, 'agent': 'claude@owner-model', 'effort': 'high', 'model': 'owner-model', 'sheet_scenario': 'Q1-spec',
                          'sheet_variant': 'spec', 'sheet_sha256': hashlib.sha256(self.SHEET.encode()).hexdigest(), 'sheet_words': len(self.SHEET.split()),
                          'notes_used': False, 'prompt': self.prompts()[1], 'reply': self.OWNER_REPLY, 'answer_words': len(self.OWNER_REPLY.split()),
                          'no_questions': False, 'answers_file': 'agent-plan/ANSWERS.md', 'failure': None, 'exit': 0, 'session': 'O-2'})
        self.assertEqual((record['observed'], record['model_match'], record['spec_found'], record['spec_cut']), ({'model': 'owner-model', 'mcp_servers': [],
                         'plugins': [], 'skills': 0}, True, True, False))
        self.assertIsInstance(record['seconds'], int)
        self.assertEqual(ev['workflow_prompts']['owner'], run.WORKFLOW_OWNER_HEAD)
        self.assertEqual(ev['workflow_prompts']['implement_answered'], run.WORKFLOW_IMPLEMENT_ANSWERED_HEAD)
        self.assertEqual(ev['arm']['answers'], {'agent': 'claude@owner-model', 'effort': 'high', 'variant': 'spec', 'notes': None})
        logs = self.out / 'logs' / 'A' / 'Q1-short-r1'
        self.assertTrue((logs / 'owner1.out').is_file() and (logs / 'owner1.err').is_file(), "its raw output is kept beside the steps'")
        self.assertEqual(sorted(p.name for p in logs.glob('step*.out')), ['step1.out', 'step2.out', 'step3.out'])
        # ANSWERS.md is the harness's: the implement step's diff does not take it, and the plan step's holds only the plan's own file
        self.assertEqual([d['files'] for d in ev['evidence']['step_diffs']], [[[1, 0, 'agent-plan/SPEC.md']], [], []])
        self.assertIn('stand-in owner after step 1', out)
        self.assertFalse((self.out / 'owner').joinpath('A', 'Q1-short-r1').exists(), 'its scratch folder and home are removed with the run')

    def test_plan_tasks_has_the_stand_in_answer_before_the_first_task_session(self):
        replies = {3: 'task one done', 4: 'No task remains.\nPLAN COMPLETE\n', 5: 'The request is met.', 6: 'thanks'}
        base = self.owner_behaviour()
        self.behaviour = lambda agent, step, n: base(agent, step, n) if n <= 2 else (self.WORK if n == 3 else '') + events(f'S-{n}', replies[n])
        code, out = self.run_owner_plan(workflow='plan-tasks', answers={**self.OWNER, 'effort': 'xhigh'})
        self.assertEqual(code, 0, out)
        request = 'Add caching to the lookup'
        self.assertEqual(self.prompts(), [run.WORKFLOW_PLAN_HEAD + request, self.owner_prompt_for(), run.WORKFLOW_TASK_ANSWERED_PROMPT,
                                          run.WORKFLOW_TASK_ANSWERED_PROMPT, run.WORKFLOW_REPORT_HEAD + request, 'second prompt'])
        self.assertEqual([c['agent'] for c in self.calls], ['claude@fake-model', 'claude@owner-model'] + ['claude@fake-model'] * 4)
        self.assertEqual([c['effort'] for c in self.calls][:3], ['low', 'xhigh', 'low'])
        ev = self.evidence_q()
        self.assertEqual([(s['role'], s['request']) for s in ev['steps']],
                         [('plan', 1), ('implement', 1), ('implement', 1), ('report', 1), ('request', 2)])
        self.assertEqual((ev['workflow_capped'], ev['workflow_idle_step'], ev['workflow_failed_step']), (False, None, None))
        self.assertEqual(len(ev['owner_answers']), 1)
        self.assertIn('ANSWERS.md', (Path(ev['fixture']) / 'agent-plan' / 'ANSWERS.md').as_posix())
        self.assertEqual([d['files'] for d in ev['evidence']['step_diffs']][1:3], [[[1, 0, 'work.log']], []])

    def test_a_stand_in_that_answers_nothing_was_asked_gets_that_in_the_file(self):
        for reply in ('NO QUESTIONS', 'The plan put nothing to me.\nNO QUESTIONS\n'):
            self.fresh_out()
            self.behaviour = self.owner_behaviour(reply)
            code, out = self.run_owner_plan()
            self.assertEqual(code, 0, out)
            ev = self.evidence_q()
            self.assertEqual((Path(ev['fixture']) / 'agent-plan' / 'ANSWERS.md').read_text(), "# Owner's answers\n\nThe plan asked the owner no question.\n")
            (record,) = ev['owner_answers']
            self.assertEqual((record['no_questions'], record['answer_words'], record['reply'], record['failure']), (True, 0, reply.strip(), None))
            self.assertEqual(self.prompts()[2], run.WORKFLOW_IMPLEMENT_ANSWERED_HEAD + 'Add caching to the lookup', 'the later wording is the same')

    def test_the_stand_in_runs_in_an_empty_folder_and_cannot_see_the_project(self):
        project = self.out / 'fx' / 'A' / 'Q1-short-r1'
        text = f'cwd=$PWD files=$(ls -A | wc -l) project=$(test -e {project} && echo visible || echo hidden) agentplan=$(test -e {project}/agent-plan && echo visible || echo hidden)'
        shell = 'printf "%s\\n" "{\\"type\\": \\"result\\", \\"result\\": \\"' + text + '\\", \\"session_id\\": \\"O-2\\"}"'
        base = self.owner_behaviour()
        self.behaviour = lambda agent, step, n: shell if agent == 'claude@owner-model' else base(agent, step, n)
        code, out = self.run_owner_plan()
        self.assertEqual(code, 0, out)
        scratch = self.out / 'owner' / 'A' / 'Q1-short-r1' / 'work'
        self.assertEqual(self.evidence_q()['owner_answers'][0]['reply'], f'cwd={scratch} files=0 project=hidden agentplan=hidden')
        owner_call = self.calls[1]
        self.assertEqual(Path(owner_call['fx']), scratch)
        self.assertNotEqual(Path(owner_call['fx']), project)
        self.assertEqual(Path(self.calls[0]['fx']), project, "the arm's own steps run in the project")
        self.assertNotEqual(Path(owner_call['logdir']), self.calls[0]['logdir'], 'the stand-in has a log folder of its own too')
        self.assertIsNone(owner_call['guidance'], 'and is shown no guidance')

    def test_the_stand_ins_usage_is_its_own_and_in_no_steps_or_the_runs_codex_totals(self):
        def codex_owner(session, used):
            parts = [{'type': 'thread.started', 'thread_id': session}, {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': '1. Cache: Redis.'}},
                     {'type': 'turn.completed', 'usage': used}]
            return '; '.join('printf "%s\\n" ' + shlex.quote(json.dumps(p)) for p in parts)
        owner_used = {'input_tokens': 5000, 'cached_input_tokens': 1000, 'output_tokens': 70}
        self.behaviour = lambda agent, step, n: (codex_owner('OWNER-SESSION', owner_used) if agent == 'codex@owner-model' else
                                                 (self.SPEC if step == 1 else '') + codex_events('T-1'))
        code, out = self.run_owner_plan(agent='codex@fake-model', answers={'agent': 'codex@owner-model'})
        self.assertEqual(code, 0, out)
        ev = self.evidence_q()
        self.assertEqual(ev['codex_primary_usage'], {'fake-model': {'uncached_input_tokens': 400, 'cached_input_tokens': 600, 'output_tokens': 50}},
                         "the run's own tokens: its one session, counted once, without the stand-in's")
        self.assertEqual(ev['subagent_sessions'], [], 'the stand-in is not a subagent of the run either')
        self.assertEqual(len(ev['steps']), 3)
        (record,) = ev['owner_answers']
        self.assertEqual(record['usage']['codex_primary_usage'], {'owner-model': {'uncached_input_tokens': 4000, 'cached_input_tokens': 1000, 'output_tokens': 70}})
        self.assertEqual((record['usage']['subagent_sessions'], record['session']), ([], 'OWNER-SESSION'))
        self.assertEqual((record['usage']['claude_model_usage'], record['usage']['copilot_usage']), (None, None))
        logs = self.out / 'logs' / 'A' / 'Q1-short-r1'
        self.assertIn('OWNER-SESSION', (logs / 'owner1.out').read_text())
        self.assertNotIn('OWNER-SESSION', ''.join(p.read_text() for p in logs.glob('step*.out')), "nothing of the stand-in's is in a step's output")
        self.assertEqual([c['agent'] for c in self.calls], ['codex@fake-model', 'codex@owner-model', 'codex@fake-model', 'codex@fake-model'])

    def test_answers_and_a_handoff_work_together(self):
        base = self.owner_behaviour()
        self.behaviour = lambda agent, step, n: base(agent, step, n) if agent != 'claude@cheap-model' else events(f'C-{n}', 'implemented', model='cheap-model')
        code, out = self.run_owner_plan(handoff={'after_step': 1, 'agent': 'claude@cheap-model'})
        self.assertEqual(code, 0, out)
        self.assertEqual([(c['agent'], c['session']) for c in self.calls],
                         [('claude@fake-model', None), ('claude@owner-model', None), ('claude@cheap-model', None), ('claude@cheap-model', 'C-3')])
        ev = self.evidence_q()
        self.assertEqual([(s['step'], s['agent']) for s in ev['steps']], [(1, 'claude@fake-model'), (2, 'claude@cheap-model'), (3, 'claude@cheap-model')])
        self.assertEqual(ev['handoff'], {'after_step': 1, 'agent': 'claude@cheap-model', 'effort': 'low', 'started_at_step': 2},
                         'the handoff counts recorded steps, and the stand-in is not one')
        self.assertEqual(ev['owner_answers'][0]['after_step'], 1)
        self.assertEqual(self.prompts()[2], run.WORKFLOW_IMPLEMENT_ANSWERED_HEAD + 'Add caching to the lookup')

    def test_notes_are_added_to_the_sheet_when_the_file_exists(self):
        notes = Path(tempfile.mkdtemp(prefix='owner-notes-'))
        empty = Path(tempfile.mkdtemp(prefix='owner-notes-'))
        self.addCleanup(shutil.rmtree, notes, True)
        self.addCleanup(shutil.rmtree, empty, True)
        (notes / 'Q1.md').write_text('Decision: Redis is already in the stack.\n')
        self.behaviour = self.owner_behaviour()
        code, out = self.run_owner_plan(arms=[self.owner_arm('A', answers={**self.OWNER, 'notes': str(notes)}),
                                              self.owner_arm('B', answers={**self.OWNER, 'notes': str(empty)})])
        self.assertEqual(code, 0, out)
        with_notes, without = self.evidence_q('A')['owner_answers'][0], self.evidence_q('B')['owner_answers'][0]
        sheet = self.SHEET + '\n\nDecision: Redis is already in the stack.'
        self.assertTrue(with_notes['notes_used'])
        self.assertEqual((with_notes['sheet_sha256'], with_notes['sheet_words']), (hashlib.sha256(sheet.encode()).hexdigest(), len(sheet.split())))
        self.assertIn('# What you know\n\n' + sheet + '\n\n# The engineer', with_notes['prompt'])
        self.assertFalse(without['notes_used'])
        self.assertEqual(without['sheet_sha256'], hashlib.sha256(self.SHEET.encode()).hexdigest())

    def test_a_scenario_that_cannot_be_answered_is_a_plan_error_before_anything_runs(self):
        arms = [self.owner_arm('A', scenarios=['Q1-short', 'Q2-short']), self.owner_arm('B', scenarios=['Q3-spec'], workflow='plan-tasks'),
                self.plan_arm('C', scenarios=['Q2-short'], workflow='plan-first')]
        for extra in ((), ('--dry-run',)):
            code, out = self.run_owner_plan(*extra, arms=arms)
            self.assertEqual(code, 2, out)
            self.assertIn("arm A: answers: scenario Q2-short has no 'spec' variant of its task to answer from", out)
            self.assertIn("arm B: answers: scenario Q3-spec is itself the 'spec' variant", out)
            self.assertNotIn('arm C', out)
            self.assertEqual(self.calls, [])
            self.assertFalse((self.out / run.LOCK_NAME).exists(), 'a plan that cannot run does not lock the folder')
        code, out = self.run_owner_plan(arms=[self.owner_arm('A', scenarios=['Q1-short', 'Q2-short'], answers={**self.OWNER, 'variant': 'short'})])
        self.assertEqual(code, 2, out)
        self.assertIn("scenario Q1-short is itself the 'short' variant", out)

    def test_this_repositorys_brief_scenarios_pass_the_check_and_s35_does_not(self):
        arms = lambda *ids: [self.plan_arm('A', scenarios=list(ids), workflow='plan-first', answers=dict(self.OWNER), guidance='tree')]
        plan_file = self.write_plan(arms('S34-brief', 'S30-brief'), catalog=None)
        code, out, err = self.invoke('--plan', str(plan_file), '--dry-run')
        self.assertEqual(code, 0, out + err)
        self.assertIn('answers by claude@owner-model effort high from variant spec', out)
        self.assertRegex(out, r"the stand-in owner \(claude@owner-model, effort high\) answers from S34-detailed's first prompt \(\d+ words\)")
        self.assertEqual(self.calls, [])
        code, out, err = self.invoke('--plan', str(self.write_plan(arms('S34-brief', 'S35'), catalog=None)), '--dry-run')
        self.assertEqual(code, 2, out + err)
        self.assertIn("answers: scenario S35 has no 'spec' variant of its task to answer from", err)

    def test_a_dry_run_lists_the_option_and_its_sheet_and_runs_no_agent(self):
        notes = Path(tempfile.mkdtemp(prefix='owner-notes-'))
        self.addCleanup(shutil.rmtree, notes, True)
        (notes / 'Q1.md').write_text('a note\n')
        code, out = self.run_owner_plan('--dry-run', arms=[self.owner_arm('A', answers={**self.OWNER, 'notes': str(notes)}),
                                                           self.owner_arm('B', answers={**self.OWNER, 'notes': str(notes) + '-none'}), self.owner_arm('C', answers=None)])
        self.assertEqual(code, 2, out)  # a notes folder that does not exist is a plan error too
        self.assertIn('answers.notes', out)
        code, out = self.run_owner_plan('--dry-run', arms=[self.owner_arm('A', answers={**self.OWNER, 'notes': str(notes)}), self.owner_arm('C', answers=None)])
        self.assertEqual(code, 0, out)
        self.assertIn(f'arm A: claude@fake-model effort low, guidance none, workflow plan-first, handoff none, answers by claude@owner-model effort high from variant spec with notes in {notes}', out)
        self.assertIn('arm C: claude@fake-model effort low, guidance none, workflow plan-first, handoff none, 1 scenarios', out)
        self.assertIn(f"answers from Q1-spec's first prompt, plus Q1.md from {notes} (", out)
        self.assertEqual(self.calls, [])
        self.assertFalse((self.out / run.LOCK_NAME).exists())

    def test_a_stand_in_that_hits_a_usage_limit_leaves_the_run_incomplete_and_a_resume_runs_it_again(self):
        state = {'limited': True}
        base = self.owner_behaviour()
        self.behaviour = lambda agent, step, n: ('echo "You have hit your usage limit"' if state['limited'] and agent == 'claude@owner-model' else base(agent, step, n))
        plan_file = self.write_plan([self.owner_arm()], catalog=str(self.answers_catalog))
        code, out, err = self.invoke('--plan', str(plan_file))
        self.assertEqual(code, 3, out + err)
        self.assertIn('USAGE LIMIT', out)
        self.assertIn('the stand-in owner; run left incomplete', out)
        self.assertIn('STOP claude: usage limit reached', out)
        self.assertEqual([c['agent'] for c in self.calls], ['claude@fake-model', 'claude@owner-model'], 'the workflow stopped at the stand-in')
        self.assertFalse((self.out / 'logs' / 'A' / 'Q1-short-r1' / 'evidence.json').exists(), 'the interrupted run is not recorded')
        self.assertTrue((self.out / 'logs' / 'A' / 'Q1-short-r1' / 'owner1.out').is_file(), 'what the stand-in printed stays for the diagnosis')
        self.assertFalse((self.out / 'owner' / 'A' / 'Q1-short-r1').exists())
        state['limited'] = False
        self.calls.clear()
        code, out, err = self.invoke('--plan', str(plan_file))
        self.assertEqual(code, 0, out + err)
        self.assertEqual([c['agent'] for c in self.calls], ['claude@fake-model', 'claude@owner-model', 'claude@fake-model', 'claude@fake-model'],
                         'the resumed run started over: the plan step, the stand-in, the rest')
        self.assertEqual(self.evidence_q()['owner_answers'][0]['reply'], self.OWNER_REPLY)

    def test_a_stand_ins_expired_login_leaves_the_run_incomplete_like_a_steps(self):
        base = self.owner_behaviour()
        self.behaviour = lambda agent, step, n: 'echo "Please run /login"; exit 1' if agent == 'claude@owner-model' else base(agent, step, n)
        code, out = self.run_owner_plan()
        self.assertEqual(code, 3, out)
        self.assertIn('AUTH FAILURE', out)
        self.assertIn('the stand-in owner: the claude login is expired or rejected', out)
        self.assertFalse((self.out / 'logs' / 'A' / 'Q1-short-r1' / 'evidence.json').exists())

    def test_a_stand_in_that_fails_or_says_nothing_ends_the_workflow_like_a_failed_step_and_the_follow_up_goes_on(self):
        for how, reply, suffix, failure in (('exit', 'oops', '; exit 1', 'exit 1'), ('empty', '', '', 'empty reply')):
            self.fresh_out()
            self.behaviour = self.owner_behaviour(reply, suffix)
            code, out = self.run_owner_plan()
            self.assertEqual(code, 0, out)
            ev = self.evidence_q()
            self.assertEqual([s['role'] for s in ev['steps']], ['plan', 'request'], how)
            self.assertEqual([c['session'] for c in self.calls], [None, None, 'S-1'], 'the follow-up resumes the plan step: the workflow ended, the run did not')
            self.assertEqual((ev['workflow_failed_step'], ev['workflow_capped']), (1, False), how)
            (record,) = ev['owner_answers']
            self.assertEqual((record['failure'], record['answers_file'], record['no_questions']), (failure, None, False), how)
            self.assertFalse((Path(ev['fixture']) / 'agent-plan' / 'ANSWERS.md').exists(), how)
            self.assertIn('FAILED', out)

    def test_a_failed_plan_step_never_reaches_the_stand_in_and_records_none(self):
        base = self.owner_behaviour()
        self.behaviour = lambda agent, step, n: base(agent, step, n) + ('; exit 1' if step == 1 and agent != 'claude@owner-model' else '')
        code, out = self.run_owner_plan()
        self.assertEqual(code, 0, out)
        ev = self.evidence_q()
        self.assertEqual([c['agent'] for c in self.calls], ['claude@fake-model', 'claude@fake-model'])
        self.assertEqual((ev['owner_answers'], ev['workflow_failed_step']), ([], 1), 'the option was on, the stand-in never ran')

    def test_a_plan_step_without_a_session_id_does_not_wake_the_stand_in(self):
        self.behaviour = lambda agent, step, n: 'printf "plain text\\n"'
        code, out = self.run_owner_plan()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.evidence_q()['owner_answers'], [])

    def test_an_arm_without_the_option_is_what_it_was(self):
        self.behaviour = lambda agent, step, n: ('mkdir -p agent-plan && echo "- [ ] a task" > agent-plan/TASKS.md; ' if n == 1 else '') + events(f'S-{n}', f'reply {n}')
        code, out = self.run_plan_arm(workflow='plan-first')
        self.assertEqual(code, 0, out)
        self.assertEqual(self.prompts(), [run.WORKFLOW_PLAN_HEAD + self.REQUEST, run.WORKFLOW_IMPLEMENT_HEAD + self.REQUEST, 'second prompt'])
        ev = self.evidence('A')
        self.assertEqual((ev['owner_answers'], ev['arm']['answers']), (None, None))
        self.assertEqual(sorted(ev['workflow_prompts']), ['dir', 'done', 'implement', 'max_tasks', 'plan', 'plan_tasks', 'report', 'task'])
        self.assertFalse((Path(ev['fixture']) / 'agent-plan' / 'ANSWERS.md').exists())
        self.assertFalse((self.out / 'owner').exists(), 'no stand-in folder is made for an arm without the option')
        self.assertEqual([Path(c['guidance']) for c in self.calls], [run.agent_view(self.guidance)] * 3, 'the arm is shown its own guidance view, as before')
        self.fresh_out()
        self.behaviour = lambda agent, step, n: self.WORK + events(f'S-{n}', 'PLAN COMPLETE' if n == 3 else 'ok')
        code, out = self.run_plan_arm(workflow='plan-tasks')
        self.assertEqual(code, 0, out)
        self.assertEqual(self.prompts(), [run.WORKFLOW_PLAN_HEAD + self.REQUEST, run.WORKFLOW_TASK_PROMPT, run.WORKFLOW_TASK_PROMPT,
                                          run.WORKFLOW_REPORT_HEAD + self.REQUEST, 'second prompt'])
        self.assertIsNone(self.evidence('A')['owner_answers'])

    # ---- a planning conversation: several rounds with the stand-in, the planner revising its plan between them ----------------

    REVISED = 'mkdir -p agent-plan && printf "plan v2\\n" > agent-plan/PLAN.md; '  # what a revise step leaves behind
    MARKER = 'REFERENCE-MARKER-7f3a'  # a string only a fake reference solution holds
    REQUEST_Q = 'Add caching to the lookup'

    def conversation(self, owner_replies, revise_replies=(), later=None):
        """The planner writes SPEC.md at its plan step and PLAN.md at each revise step (and says `revise_replies` in turn, else
        'Revised the plan.'); the stand-in sends `owner_replies` in turn; `later(agent, step, n)` gives any other step's shell
        commands (by default a short reply)."""
        owner_replies, revise_replies = list(owner_replies), list(revise_replies)

        def behave(agent, step, n):
            if agent == 'claude@owner-model':
                return events(f'O-{n}', owner_replies.pop(0), model='owner-model')
            if self.calls[-1]['prompt'] == run.WORKFLOW_REVISE_PROMPT:
                return self.REVISED + events('S-1', revise_replies.pop(0) if revise_replies else 'Revised the plan.')
            if n == 1:
                return self.SPEC + events('S-1', self.PLAN_REPLY)
            return later(agent, step, n) if later else events(f'S-{n}', f'reply {n}')
        return behave

    def owner_files(self, plan_text=None):
        return {'SPEC.md': 'Question 1: which cache should it use?\n', 'PLAN.md': plan_text, 'TASKS.md': None}

    def talking(self, **over):
        return {**self.OWNER, 'rounds': 2, 'mode': 'owner', **over}

    def test_two_owner_rounds_in_plan_first_put_a_revise_step_between_them(self):
        r1, r2 = 'Redis with a five minute expiry. Nothing in your plan waits on me.', 'That reads right to me now.'
        self.behaviour = self.conversation([r1, r2], ['Revised: it now uses Redis.'])
        code, out = self.run_owner_plan(answers=self.talking())
        self.assertEqual(code, 0, out)
        first = run.owner_round_prompt('owner', self.SHEET, self.owner_files(), [], self.PLAN_REPLY)['prompt']
        second = run.owner_round_prompt('owner', self.SHEET, self.owner_files('plan v2\n'), [r1], 'Revised: it now uses Redis.')['prompt']
        self.assertEqual(self.prompts(), [run.WORKFLOW_PLAN_HEAD + self.REQUEST_Q, first, run.WORKFLOW_REVISE_PROMPT, second,
                                          run.WORKFLOW_IMPLEMENT_ANSWERED_HEAD + self.REQUEST_Q, 'second prompt'])
        self.assertTrue(first.startswith(run.WORKFLOW_OWNER_OPEN_HEAD))
        self.assertEqual([(c['agent'], c['effort']) for c in self.calls],
                         [('claude@fake-model', 'low'), ('claude@owner-model', 'high'), ('claude@fake-model', 'low'), ('claude@owner-model', 'high'),
                          ('claude@fake-model', 'low'), ('claude@fake-model', 'low')], 'the revise step is the planner, at the planner\'s effort')
        self.assertEqual([c['session'] for c in self.calls], [None, None, 'S-1', None, 'S-1', 'S-1'],
                         "the revise step resumes the planning session, each stand-in round is a new session, and the implement step still resumes the plan's")
        ev = self.evidence_q()
        self.assertEqual([(s['step'], s['role'], s['request'], s['fresh']) for s in ev['steps']],
                         [(1, 'plan', 1, True), (2, 'revise', 1, False), (3, 'implement', 1, False), (4, 'request', 2, False)])
        self.assertEqual([s['prompt_words'] for s in ev['steps']][:3], [len(self.REQUEST_Q.split()), 0, 0])
        self.assertEqual(ev['steps'][1]['workflow_words'], len(run.WORKFLOW_REVISE_PROMPT.split()))
        self.assertEqual((ev['workflow_failed_step'], ev['workflow_capped'], ev['handoff']), (None, False, None))
        answers_md = (Path(ev['fixture']) / 'agent-plan' / 'ANSWERS.md').read_text()
        self.assertEqual(answers_md, f"# Owner's answers\n\n## Round 1\n\n{r1}\n\n## Round 2\n\n{r2}\n")
        one, two = ev['owner_answers']
        self.assertEqual([(r['round'], r['mode'], r['after_step'], r['prompt'], r['reply'], r['reference_used'], r['failure'])
                          for r in (one, two)],
                         [(1, 'owner', 1, first, r1, False, None), (2, 'owner', 2, second, r2, False, None)])
        self.assertEqual((ev['owner_rounds'], ev['owner_ended']), (2, 'rounds-used'))
        self.assertEqual((one['reference_words'], one['reference_cut'], one['shown_words']['reference']), (None, None, None))
        self.assertEqual((one['shown_words']['earlier'], two['shown_words']['earlier']), (0, len(f'## Round 1\n\n{r1}'.split())))
        self.assertEqual(one['shown_words']['plan'], 0, 'no PLAN.md yet in round 1')
        self.assertEqual((two['shown_words']['plan'], two['shown_words']['spec']), (2, 7))
        self.assertEqual(two['shown_words']['sheet'], len(self.SHEET.split()))
        self.assertEqual(two['shown_words']['prompt'], len(second.split()))
        self.assertEqual(ev['workflow_prompts']['revise'], run.WORKFLOW_REVISE_PROMPT)
        self.assertEqual(ev['workflow_prompts']['owner_open'], run.WORKFLOW_OWNER_OPEN_HEAD)
        self.assertEqual(ev['arm']['answers'], {'agent': 'claude@owner-model', 'effort': 'high', 'variant': 'spec', 'notes': None, 'rounds': 2, 'mode': 'owner'})
        logs = self.out / 'logs' / 'A' / 'Q1-short-r1'
        self.assertTrue(all((logs / f'owner{n}.{ext}').is_file() for n in (1, 2) for ext in ('out', 'err')))
        self.assertEqual(sorted(p.name for p in logs.glob('step*.out')), ['step1.out', 'step2.out', 'step3.out', 'step4.out'])
        # ANSWERS.md is the harness's and so is each round's file: no step's diff takes it
        self.assertEqual([d['files'] for d in ev['evidence']['step_diffs']],
                         [[[1, 0, 'agent-plan/SPEC.md']], [[1, 0, 'agent-plan/PLAN.md']], [], []])
        self.assertIn('the stand-in owner (round 2) after step 2', out)
        self.assertFalse((self.out / 'owner' / 'A' / 'Q1-short-r1').exists())

    def test_plan_tasks_goes_on_after_a_conversation_that_ends_at_the_owners_nothing_to_add(self):
        replies = {5: 'task one done', 6: 'No task remains.\nPLAN COMPLETE\n', 7: 'The request is met.', 8: 'thanks'}
        base = self.conversation(['Use Redis, five minutes.', 'NOTHING TO ADD'], ['Revised.'], lambda agent, step, n: (self.WORK if n == 5 else '') + events(f'S-{n}', replies[n]))
        self.behaviour = base
        code, out = self.run_owner_plan(workflow='plan-tasks', answers=self.talking(rounds=3))
        self.assertEqual(code, 0, out)
        self.assertEqual([p for p in self.prompts() if p not in (run.WORKFLOW_REVISE_PROMPT,) and not p.startswith('You are the owner')],
                         [run.WORKFLOW_PLAN_HEAD + self.REQUEST_Q, run.WORKFLOW_TASK_ANSWERED_PROMPT, run.WORKFLOW_TASK_ANSWERED_PROMPT,
                          run.WORKFLOW_REPORT_HEAD + self.REQUEST_Q, 'second prompt'])
        self.assertEqual([c['agent'] for c in self.calls], ['claude@fake-model', 'claude@owner-model', 'claude@fake-model', 'claude@owner-model'] + ['claude@fake-model'] * 4,
                         'nothing to add: no revise step follows the second round')
        self.assertEqual([c['session'] for c in self.calls], [None, None, 'S-1'] + [None] * 5, 'the revise resumes the plan session; the task sessions are fresh')
        ev = self.evidence_q()
        self.assertEqual([s['role'] for s in ev['steps']], ['plan', 'revise', 'implement', 'implement', 'report', 'request'])
        self.assertEqual((ev['workflow_capped'], ev['workflow_idle_step'], ev['workflow_failed_step']), (False, None, None))
        self.assertEqual((Path(ev['fixture']) / 'agent-plan' / 'ANSWERS.md').read_text(),
                         "# Owner's answers\n\n## Round 1\n\nUse Redis, five minutes.\n\n## Round 2\n\nThe owner had nothing to add.\n")
        one, two = ev['owner_answers']
        self.assertEqual((two['no_questions'], two['answer_words'], two['reply'], two['after_step']), (True, 0, 'NOTHING TO ADD', 2))
        self.assertEqual((ev['owner_rounds'], ev['owner_ended']), (2, 'nothing-to-add'))
        # the sixth step of the run is the report: its reply is the unit's, and the revise step changes no reply
        self.assertEqual(score.replies(ev), 'The request is met. thanks')

    def test_a_planner_that_says_plan_settled_ends_the_conversation_only_with_that_as_its_last_line(self):
        self.behaviour = self.conversation(['Redis.'], ['Updated the plan.\nPLAN SETTLED'])
        code, out = self.run_owner_plan(answers=self.talking(rounds=3))
        self.assertEqual(code, 0, out)
        self.assertEqual([c['agent'] for c in self.calls], ['claude@fake-model', 'claude@owner-model', 'claude@fake-model', 'claude@fake-model', 'claude@fake-model'])
        ev = self.evidence_q()
        self.assertEqual([s['role'] for s in ev['steps']], ['plan', 'revise', 'implement', 'request'])
        self.assertEqual((ev['owner_rounds'], ev['owner_ended'], ev['planner_settled_after']), (1, 'settled-by-planner', [1]))
        self.assertEqual((Path(ev['fixture']) / 'agent-plan' / 'ANSWERS.md').read_text(), "# Owner's answers\n\n## Round 1\n\nRedis.\n",
                         'with more rounds allowed the file keeps its headings, though only one round was held')
        self.fresh_out()
        self.behaviour = self.conversation(['Redis.', 'Fine.'], ['PLAN SETTLED is what I would say if I had no question.\nWhich expiry do you want?'])
        code, out = self.run_owner_plan(answers=self.talking())
        self.assertEqual(code, 0, out)
        self.assertEqual((self.evidence_q()['owner_rounds'], self.evidence_q()['owner_ended'], self.evidence_q()['planner_settled_after']),
                         (2, 'rounds-used', []), 'not the last line: the conversation went on')

    def test_with_the_last_word_the_owner_is_asked_again_after_plan_settled_and_ends_it_itself(self):
        self.behaviour = self.conversation(['Redis.', 'NOTHING TO ADD'], ['Updated the plan.\nPLAN SETTLED'])
        code, out = self.run_owner_plan(answers={**self.talking(rounds=3), 'last_word': 'owner'})
        self.assertEqual(code, 0, out)
        self.assertEqual([c['agent'] for c in self.calls],
                         ['claude@fake-model', 'claude@owner-model', 'claude@fake-model', 'claude@owner-model', 'claude@fake-model', 'claude@fake-model'])
        ev = self.evidence_q()
        self.assertEqual([s['role'] for s in ev['steps']], ['plan', 'revise', 'implement', 'request'])
        self.assertEqual((ev['owner_rounds'], ev['owner_ended'], ev['planner_settled_after']), (2, 'nothing-to-add', [1]))
        owner_prompts = [c['prompt'] for c in self.calls if c['agent'] == 'claude@owner-model']
        self.assertIn('Updated the plan.\nPLAN SETTLED', owner_prompts[1], "the owner is shown the planner's message as it was sent")
        self.fresh_out()
        self.behaviour = self.conversation(['Redis.', 'Use the old expiry.'], ['PLAN SETTLED', 'PLAN SETTLED'])
        code, out = self.run_owner_plan(answers={**self.talking(rounds=2), 'last_word': 'owner'})
        self.assertEqual(code, 0, out)
        ev = self.evidence_q()
        self.assertEqual((ev['owner_rounds'], ev['owner_ended'], [s['role'] for s in ev['steps']]),
                         (2, 'rounds-used', ['plan', 'revise', 'implement', 'request']), 'the rounds still bound it, and the last reply is not revised')

    def test_an_owner_with_nothing_to_add_in_the_first_round_is_the_end_of_it(self):
        self.behaviour = self.conversation(['NOTHING TO ADD'])
        code, out = self.run_owner_plan(answers=self.talking(rounds=4))
        self.assertEqual(code, 0, out)
        ev = self.evidence_q()
        self.assertEqual([s['role'] for s in ev['steps']], ['plan', 'implement', 'request'])
        self.assertEqual((ev['owner_rounds'], ev['owner_ended'], ev['owner_answers'][0]['no_questions']), (1, 'nothing-to-add', True))
        self.assertEqual((Path(ev['fixture']) / 'agent-plan' / 'ANSWERS.md').read_text(), "# Owner's answers\n\n## Round 1\n\nThe owner had nothing to add.\n")

    def test_the_sheet_mode_can_take_more_rounds_with_its_own_head_and_its_own_nothing_line(self):
        self.behaviour = self.conversation(['1. Cache: Redis.', 'NO QUESTIONS'], ['Revised.'])
        code, out = self.run_owner_plan(answers={**self.OWNER, 'rounds': 2})
        self.assertEqual(code, 0, out)
        owner_prompts = [c['prompt'] for c in self.calls if c['agent'] == 'claude@owner-model']
        self.assertEqual(owner_prompts[0], self.owner_prompt_for(), 'the first round is the one-round prompt, byte for byte')
        self.assertEqual(owner_prompts[1], run.owner_round_prompt('sheet', self.SHEET, {'SPEC.md': 'Question 1: which cache should it use?\n'}, ['1. Cache: Redis.'], 'Revised.')['prompt'])
        self.assertTrue(owner_prompts[1].startswith(run.WORKFLOW_OWNER_HEAD))
        self.assertIn('# What you have already told the engineer\n\n## Round 1\n\n1. Cache: Redis.', owner_prompts[1])
        ev = self.evidence_q()
        self.assertEqual((ev['owner_rounds'], ev['owner_ended'], [r['mode'] for r in ev['owner_answers']]), (2, 'nothing-to-add', ['sheet', 'sheet']))
        self.assertEqual((Path(ev['fixture']) / 'agent-plan' / 'ANSWERS.md').read_text(),
                         "# Owner's answers\n\n## Round 1\n\n1. Cache: Redis.\n\n## Round 2\n\nThe plan asked the owner no question.\n")

    def test_the_owner_mode_with_one_round_answers_once_and_the_plan_goes_on_unrevised(self):
        self.behaviour = self.conversation([self.OWNER_REPLY])
        code, out = self.run_owner_plan(answers={**self.OWNER, 'mode': 'owner'})
        self.assertEqual(code, 0, out)
        first = run.owner_round_prompt('owner', self.SHEET, self.owner_files(), [], self.PLAN_REPLY)['prompt']
        self.assertEqual(self.prompts(), [run.WORKFLOW_PLAN_HEAD + self.REQUEST_Q, first, run.WORKFLOW_IMPLEMENT_ANSWERED_HEAD + self.REQUEST_Q, 'second prompt'])
        ev = self.evidence_q()
        self.assertEqual([s['role'] for s in ev['steps']], ['plan', 'implement', 'request'])
        self.assertEqual((ev['owner_rounds'], ev['owner_ended']), (1, 'rounds-used'))
        self.assertEqual((Path(ev['fixture']) / 'agent-plan' / 'ANSWERS.md').read_text(), "# Owner's answers\n\n" + self.OWNER_REPLY + '\n', 'one round: no headings')
        self.assertIn('owner_open', ev['workflow_prompts'])

    def test_a_stand_in_shown_the_message_alone_is_sent_no_plan_notes_and_no_plan_file_is_read_for_it(self):
        r1, r2 = 'Redis with a five minute expiry.', 'NOTHING TO ADD'
        self.behaviour = self.conversation([r1, r2], ['Revised: it now uses Redis.'])
        reads = []  # what ask_owner read from the project: later code (the evidence's diffs) reads the same files for its own reasons
        real_read = run.safe_read_text

        def spy(base, rel, default=None):
            frame = sys._getframe(1)
            if frame.f_code.co_name.startswith('<'):  # before Python 3.12 a comprehension runs in a frame of its own
                frame = frame.f_back
            if frame.f_code.co_name == 'ask_owner':
                reads.append(str(rel))
            return real_read(base, rel, default)
        with unittest.mock.patch.object(run, 'safe_read_text', spy):
            code, out = self.run_owner_plan(answers=self.talking(shows='message'))
        self.assertEqual(code, 0, out)
        first = run.owner_round_prompt('owner', self.SHEET, {}, [], self.PLAN_REPLY, shows='message')['prompt']
        second = run.owner_round_prompt('owner', self.SHEET, {}, [r1], 'Revised: it now uses Redis.', shows='message')['prompt']
        self.assertEqual(self.prompts(), [run.WORKFLOW_PLAN_HEAD + self.REQUEST_Q, first, run.WORKFLOW_REVISE_PROMPT, second,
                                          run.WORKFLOW_IMPLEMENT_ANSWERED_HEAD + self.REQUEST_Q, 'second prompt'],
                         'the later prompts are the answered ones, whatever the stand-in saw')
        for prompt in (first, second):
            self.assertTrue(prompt.startswith(run.WORKFLOW_OWNER_MESSAGE_HEAD))
            self.assertNotIn("# The engineer's plan notes", prompt)
            self.assertNotIn('which cache should it use', prompt, "SPEC.md's text, which the planner wrote")
            self.assertNotIn('plan v2', prompt, "PLAN.md's text, which a revise step wrote")
        self.assertTrue(first.endswith("# The engineer's message to you\n\n" + self.PLAN_REPLY))
        self.assertEqual(reads, [], 'no plan file was read for the stand-in')
        ev = self.evidence_q()
        one, two = ev['owner_answers']
        for record, prompt in ((one, first), (two, second)):
            self.assertEqual((record['shows'], record['mode'], record['prompt'], record['failure']), ('message', 'owner', prompt, None))
            self.assertEqual((record['spec_found'], record['spec_cut'], record['plan_cut'], record['tasks_cut']), (None, None, None, None))
            self.assertEqual({k: record['shown_words'][k] for k in ('spec', 'plan', 'tasks')}, dict.fromkeys(('spec', 'plan', 'tasks')))
            self.assertEqual(record['shown_words']['prompt'], len(prompt.split()))
        self.assertEqual((one['shown_words']['message'], one['shown_words']['sheet']), (len(self.PLAN_REPLY.split()), len(self.SHEET.split())))
        self.assertEqual((ev['owner_rounds'], ev['owner_ended']), (2, 'nothing-to-add'))
        self.assertEqual(ev['arm']['answers'], {'agent': 'claude@owner-model', 'effort': 'high', 'variant': 'spec', 'notes': None, 'rounds': 2, 'mode': 'owner',
                                                'shows': 'message'})
        self.assertEqual(ev['workflow_prompts']['owner_message'], run.WORKFLOW_OWNER_MESSAGE_HEAD)
        self.assertNotIn('owner_open', ev['workflow_prompts'], 'the open head was not sent to it')
        self.assertEqual(ev['workflow_prompts']['revise'], run.WORKFLOW_REVISE_PROMPT)
        self.assertEqual((Path(ev['fixture']) / 'agent-plan' / 'ANSWERS.md').read_text(),
                         f"# Owner's answers\n\n## Round 1\n\n{r1}\n\n## Round 2\n\nThe owner had nothing to add.\n", 'the harness writes it as always')
        self.assertTrue((Path(ev['fixture']) / 'agent-plan' / 'SPEC.md').is_file(), 'the planner wrote its files all the same')
        # the control: with the plan shown, the same spy sees the three files read before each round
        self.fresh_out()
        self.behaviour = self.conversation([r1, r2], ['Revised: it now uses Redis.'])
        reads.clear()
        with unittest.mock.patch.object(run, 'safe_read_text', spy):
            code, out = self.run_owner_plan(answers=self.talking())
        self.assertEqual(code, 0, out)
        self.assertEqual(reads, [f'agent-plan/{name}' for _ in (1, 2) for name in ('SPEC.md', 'PLAN.md', 'TASKS.md')])

    def test_naming_that_the_stand_in_sees_the_plan_is_the_default_and_says_so_in_each_record(self):
        self.behaviour = self.conversation([self.OWNER_REPLY])
        code, out = self.run_owner_plan(answers={**self.OWNER, 'mode': 'owner', 'shows': 'plan'})
        self.assertEqual(code, 0, out)
        first = run.owner_round_prompt('owner', self.SHEET, self.owner_files(), [], self.PLAN_REPLY)['prompt']
        self.assertEqual(self.prompts(), [run.WORKFLOW_PLAN_HEAD + self.REQUEST_Q, first, run.WORKFLOW_IMPLEMENT_ANSWERED_HEAD + self.REQUEST_Q, 'second prompt'])
        ev = self.evidence_q()
        (record,) = ev['owner_answers']
        self.assertEqual((record['shows'], record['spec_found'], record['spec_cut'], record['shown_words']['spec']), ('plan', True, False, 7))
        self.assertIn('owner_open', ev['workflow_prompts'])
        self.assertNotIn('owner_message', ev['workflow_prompts'])

    def test_the_one_round_sheet_and_the_defaults_say_plan_in_their_record_and_nothing_else_changes(self):
        self.behaviour = self.owner_behaviour()
        code, out = self.run_owner_plan()
        self.assertEqual(code, 0, out)
        (record,) = self.evidence_q()['owner_answers']
        self.assertEqual((record['shows'], record['mode'], record['spec_found']), ('plan', 'sheet', True))
        self.assertEqual(record['prompt'], self.owner_prompt_for())

    def test_a_dry_run_says_a_stand_in_is_shown_the_message_alone(self):
        plan_file = self.write_plan([self.plan_arm('A', scenarios=['S30-brief'], workflow='plan-first', answers=self.talking(shows='message'), guidance='tree'),
                                     self.plan_arm('B', scenarios=['S30-brief'], workflow='plan-first', answers=self.talking(), guidance='tree')], catalog=None)
        code, out, err = self.invoke('--plan', str(plan_file), '--dry-run')
        self.assertEqual(code, 0, out + err)
        self.assertRegex(out, r"arm A: .*up to 2 rounds in mode owner, shown the planner's message alone,")
        self.assertNotIn("shown the planner's message alone", re.search(r'arm B: .*', out).group(0))
        self.assertRegex(out, r"DRY RUN A S30-brief r1: the stand-in owner .*it is shown the planner's message alone, not the plan notes")
        self.assertNotIn('not the plan notes', re.search(r'DRY RUN B S30-brief r1: the stand-in.*', out).group(0))
        self.assertEqual(self.calls, [])

    def test_the_message_alone_is_for_the_owner_mode_even_in_a_plan_file_read_from_disk(self):
        code, out = self.run_owner_plan('--dry-run', answers={**self.OWNER, 'shows': 'message'})
        self.assertEqual(code, 2, out)
        self.assertIn('answers.shows "message" is only valid with answers.mode "owner"', out)
        self.assertEqual(self.calls, [])
        self.assertFalse((self.out / run.LOCK_NAME).exists())

    def test_naming_the_defaults_changes_nothing(self):
        self.behaviour = self.owner_behaviour()
        code, out = self.run_owner_plan(answers={**self.OWNER, 'rounds': 1, 'mode': 'sheet', 'reference': False})
        self.assertEqual(code, 0, out)
        self.assertEqual(self.prompts(), [run.WORKFLOW_PLAN_HEAD + self.REQUEST_Q, self.owner_prompt_for(), run.WORKFLOW_IMPLEMENT_ANSWERED_HEAD + self.REQUEST_Q, 'second prompt'])
        ev = self.evidence_q()
        self.assertEqual(sorted(ev['workflow_prompts']), sorted(run.workflow_prompts(True)), 'no conversation wording recorded for a one-round sheet')
        self.assertEqual((Path(ev['fixture']) / 'agent-plan' / 'ANSWERS.md').read_text(), "# Owner's answers\n\n" + self.OWNER_REPLY + '\n')
        (record,) = ev['owner_answers']
        self.assertEqual((record['round'], record['mode'], record['reference_used'], record['prompt']), (1, 'sheet', False, self.owner_prompt_for()))
        self.assertEqual((ev['owner_rounds'], ev['owner_ended']), (1, 'rounds-used'))

    def test_an_arm_without_the_option_records_no_conversation_fields(self):
        self.behaviour = lambda agent, step, n: events(f'S-{n}')
        code, out = self.run_plan_arm(workflow='plan-first')
        self.assertEqual(code, 0, out)
        ev = self.evidence('A')
        self.assertNotIn('owner_rounds', ev)
        self.assertNotIn('owner_ended', ev)
        self.assertEqual(sorted(ev['workflow_prompts']), ['dir', 'done', 'implement', 'max_tasks', 'plan', 'plan_tasks', 'report', 'task'])

    # ---- what the plan step's message held: counted for every workflow run, never stored as text -------------------------------

    LISTED = ("Planned.\n**Assumed:** the table exists.\n**Chose for you:** UTC.\n"
              "1. Which cache? I'd go with Redis.\n2. Expiry? I would go with five minutes.\n3. Errors? Not sure.")
    COUNTED = {'words': len(LISTED.split()), 'lists': {'assumed': True, 'chose': True, 'unchecked': False}, 'recommended_questions': 2}

    def listing(self, **more):
        return lambda agent, step, n: (self.SPEC if n == 1 else '') + events(f'S-{n}', self.LISTED if n == 1 else f'reply {n}')

    def test_every_workflow_run_records_the_counts_of_its_plan_steps_message_and_none_of_its_text(self):
        for workflow, replies in (('plan-first', None), ('plan-tasks', {2: 'No task remains.\nPLAN COMPLETE', 3: 'met', 4: 'thanks'})):
            with self.subTest(workflow=workflow):
                self.fresh_out()
                base = self.listing()
                self.behaviour = base if replies is None else lambda agent, step, n: base(agent, step, n) if n == 1 else events(f'S-{n}', replies[n])
                code, out = self.run_plan_arm(workflow=workflow)
                self.assertEqual(code, 0, out)
                ev = self.evidence('A')
                self.assertEqual(ev['plan_message'], self.COUNTED)
                self.assertEqual(ev['steps'][0]['final'], self.LISTED, 'the text is in the step, as before, and nowhere new')
                self.assertEqual(sorted(ev['plan_message']), ['lists', 'recommended_questions', 'words'])

    def test_a_workflow_run_with_a_stand_in_counts_the_plan_message_not_the_revised_one(self):
        base = self.conversation(['Redis.'], ['Revised: Assumed: x\nI would go with y.\nPLAN SETTLED'], lambda agent, step, n: events(f'S-{n}', 'later'))
        self.behaviour = lambda agent, step, n: (self.SPEC + events('S-1', self.LISTED)) if n == 1 else base(agent, step, n)
        code, out = self.run_owner_plan(answers=self.talking(rounds=3, shows='message'))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.evidence_q()['plan_message'], self.COUNTED, 'the first message, the one the planner sent after the plan step')

    def test_a_run_without_a_workflow_has_no_plan_message_and_a_plan_step_that_failed_has_none(self):
        self.behaviour = lambda agent, step, n: events(f'S-{n}')
        code, out = self.run_plan_arm()
        self.assertEqual(code, 0, out)
        self.assertNotIn('plan_message', self.evidence('A'))
        self.fresh_out()
        self.behaviour = lambda agent, step, n: events('S-1', self.LISTED) + '; exit 1'
        code, out = self.run_plan_arm(workflow='plan-first')
        self.assertEqual(code, 0, out)
        ev = self.evidence('A')
        self.assertEqual((ev['workflow_failed_step'], ev['plan_message']), (1, None), 'a plan step that did not finish has counted nothing: None, not zeros')

    def test_an_arm_with_an_overlay_records_the_counts_too_and_the_overlays_text_is_in_its_agents_md(self):
        overlay = run.REPO / 'maintainer' / 'prototypes' / 'owner-list'
        self.behaviour = self.listing()
        plan_file = self.write_plan([self.plan_arm('A', scenarios=['S2-internal'], guidance='tree', workflow='plan-first', overlay=str(overlay))], catalog=None)
        code, out, err = self.invoke('--plan', str(plan_file))
        self.assertEqual(code, 0, out + err)
        ev = self.evidence('A', 'S2-internal')
        self.assertEqual((ev['overlay'], ev['plan_message']), ('owner-list', self.COUNTED))
        agents = (Path(ev['fixture']) / 'AGENTS.md').read_text()
        self.assertIn('<!-- guidance-prototype:begin owner-list -->\n## What you decided\n', agents)
        self.assertTrue(agents.rstrip().endswith('<!-- guidance-prototype:end owner-list -->'))
        self.assertIn('- **Could not check:** what you did not run or verify.', agents)

    # a stand-in or a revise step that does not complete

    def test_a_stand_in_that_fails_in_a_later_round_ends_the_workflow_with_the_round_recorded(self):
        base = self.conversation(['1. Cache: Redis.', 'oops'], ['Revised.'])
        self.behaviour = lambda agent, step, n: base(agent, step, n) + ('; exit 1' if n == 4 else '')
        code, out = self.run_owner_plan(answers=self.talking())
        self.assertEqual(code, 0, out)
        ev = self.evidence_q()
        self.assertEqual([s['role'] for s in ev['steps']], ['plan', 'revise', 'request'])
        self.assertEqual([c['session'] for c in self.calls], [None, None, 'S-1', None, 'S-1'], 'the follow-up resumes the plan session: the workflow ended, the run did not')
        self.assertEqual((ev['workflow_failed_step'], ev['workflow_capped']), (2, False), 'the step before the stand-in that failed')
        one, two = ev['owner_answers']
        self.assertEqual((one['failure'], two['round'], two['failure'], two['answers_file'], two['after_step']), (None, 2, 'exit 1', None, 2))
        self.assertEqual((ev['owner_rounds'], ev['owner_ended']), (1, 'failed'))
        self.assertEqual((Path(ev['fixture']) / 'agent-plan' / 'ANSWERS.md').read_text(), "# Owner's answers\n\n## Round 1\n\n1. Cache: Redis.\n",
                         'the file holds what was answered')
        self.assertIn('the stand-in owner (round 2) exit=1', out)
        self.assertIn('FAILED', out)

    def test_a_stand_in_that_says_nothing_in_a_later_round_fails_the_same_way(self):
        base = self.conversation(['1. Cache: Redis.', ''], ['Revised.'])
        self.behaviour = base
        code, out = self.run_owner_plan(answers=self.talking())
        self.assertEqual(code, 0, out)
        ev = self.evidence_q()
        self.assertEqual((ev['owner_answers'][1]['failure'], ev['owner_ended'], ev['workflow_failed_step']), ('empty reply', 'failed', 2))

    def test_a_revise_step_that_fails_ends_the_workflow_like_a_failed_step(self):
        base = self.conversation(['1. Cache: Redis.', 'unused'], ['Revised.'])
        self.behaviour = lambda agent, step, n: base(agent, step, n) + ('; exit 1' if n == 3 else '')
        code, out = self.run_owner_plan(answers=self.talking())
        self.assertEqual(code, 0, out)
        ev = self.evidence_q()
        self.assertEqual([(s['role'], s['exit']) for s in ev['steps']], [('plan', 0), ('revise', 1), ('request', 0)])
        self.assertEqual((ev['workflow_failed_step'], ev['owner_rounds'], ev['owner_ended'], len(ev['owner_answers'])), (2, 1, 'failed', 1))
        self.assertEqual([c['agent'] for c in self.calls], ['claude@fake-model', 'claude@owner-model', 'claude@fake-model', 'claude@fake-model'], 'no second round, the follow-up goes on')

    def test_a_usage_limit_in_a_revise_step_leaves_the_run_incomplete_and_a_resume_runs_it_again(self):
        state = {'limited': True}
        base = self.conversation(['1. Cache: Redis.', 'Fine.'], ['Revised.'])
        self.behaviour = lambda agent, step, n: ('echo "You have hit your usage limit"' if state['limited'] and n == 3 else base(agent, step, n))
        plan_file = self.write_plan([self.owner_arm(answers=self.talking())], catalog=str(self.answers_catalog))
        code, out, err = self.invoke('--plan', str(plan_file))
        self.assertEqual(code, 3, out + err)
        self.assertIn('USAGE LIMIT A Q1-short r1 step 2; run left incomplete', out)
        self.assertIn('STOP claude: usage limit reached', out)
        self.assertFalse((self.out / 'logs' / 'A' / 'Q1-short-r1' / 'evidence.json').exists(), 'the interrupted run is not recorded')
        self.assertTrue((self.out / 'logs' / 'A' / 'Q1-short-r1' / 'owner1.out').is_file(), 'what the stand-in said stays for the diagnosis')
        state['limited'] = False
        self.calls.clear()
        base = self.conversation(['1. Cache: Redis.', 'Fine.'], ['Revised.'])
        code, out, err = self.invoke('--plan', str(plan_file))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(self.calls), 6, 'the resumed run started over, whole')
        self.assertEqual(self.evidence_q()['owner_rounds'], 2)

    def test_a_stand_ins_expired_login_in_a_later_round_leaves_the_run_incomplete(self):
        base = self.conversation(['1. Cache: Redis.', 'unused'], ['Revised.'])
        self.behaviour = lambda agent, step, n: 'echo "Please run /login"; exit 1' if n == 4 else base(agent, step, n)
        code, out = self.run_owner_plan(answers=self.talking())
        self.assertEqual(code, 3, out)
        self.assertIn('AUTH FAILURE A Q1-short r1 the stand-in owner (round 2): the claude login is expired or rejected; run left incomplete', out)
        self.assertFalse((self.out / 'logs' / 'A' / 'Q1-short-r1' / 'evidence.json').exists())

    def test_a_plan_step_without_a_session_id_cannot_be_revised_so_a_plan_tasks_conversation_stops_there(self):
        # plan-tasks does not need the plan session to go on, so the stand-in is asked; a second round would need it to revise
        replies = iter(['Redis.', 'unused'])
        self.behaviour = lambda agent, step, n: (events(f'O-{n}', next(replies), model='owner-model') if agent == 'claude@owner-model' else
                                                 self.SPEC + 'printf "plain text\\n"')
        code, out = self.run_owner_plan(workflow='plan-tasks', answers=self.talking())
        self.assertEqual(code, 0, out)
        self.assertEqual([c['agent'] for c in self.calls], ['claude@fake-model', 'claude@owner-model'], 'no revise step, no tasks, no follow-up')
        ev = self.evidence_q()
        self.assertEqual([s.get('role') or s.get('error') for s in ev['steps']], ['plan', 'no session id; the plan step cannot be revised'])
        self.assertEqual((ev['owner_rounds'], ev['owner_ended']), (1, 'failed'))

    # the handoff counts the plan step and the later steps, not the revise steps: they belong to the planner

    def test_a_handoff_after_step_one_takes_effect_after_the_last_revise_step_in_plan_first(self):
        base = self.conversation(['Redis.', 'Fine.'], ['Revised.'],
                                 lambda agent, step, n: events(f'C-{n}', 'implemented', model='cheap-model') if agent == 'claude@cheap-model' else events(f'S-{n}'))
        self.behaviour = base
        code, out = self.run_owner_plan(answers=self.talking(), handoff={'after_step': 1, 'agent': 'claude@cheap-model'})
        self.assertEqual(code, 0, out)
        self.assertEqual([(c['agent'], c['session']) for c in self.calls],
                         [('claude@fake-model', None), ('claude@owner-model', None), ('claude@fake-model', 'S-1'), ('claude@owner-model', None),
                          ('claude@cheap-model', None), ('claude@cheap-model', 'C-5')], 'the planner revises; the implement step is the handoff, so fresh')
        ev = self.evidence_q()
        self.assertEqual([(s['step'], s['role'], s['agent']) for s in ev['steps']],
                         [(1, 'plan', 'claude@fake-model'), (2, 'revise', 'claude@fake-model'), (3, 'implement', 'claude@cheap-model'), (4, 'request', 'claude@cheap-model')])
        self.assertEqual(ev['handoff'], {'after_step': 1, 'agent': 'claude@cheap-model', 'effort': 'low', 'started_at_step': 3})
        self.assertEqual([b['agent'] for b in ev['settings']['by_step']], ['claude@fake-model', 'claude@fake-model', 'claude@cheap-model', 'claude@cheap-model'])

    def test_a_handoff_after_step_two_leaves_the_implement_step_with_the_planner_in_plan_first(self):
        base = self.conversation(['Redis.', 'Fine.'], ['Revised.'],
                                 lambda agent, step, n: events(f'C-{n}', 'follow-up', model='cheap-model') if agent == 'claude@cheap-model' else events(f'S-{n}'))
        self.behaviour = base
        code, out = self.run_owner_plan(answers=self.talking(), handoff={'after_step': 2, 'agent': 'claude@cheap-model'})
        self.assertEqual(code, 0, out)
        self.assertEqual([(c['agent'], c['session']) for c in self.calls],
                         [('claude@fake-model', None), ('claude@owner-model', None), ('claude@fake-model', 'S-1'), ('claude@owner-model', None),
                          ('claude@fake-model', 'S-1'), ('claude@cheap-model', None)], 'step 2 is the implement step: the two revise steps do not count')
        ev = self.evidence_q()
        self.assertEqual(ev['handoff']['started_at_step'], 4)
        self.assertEqual([s['agent'] for s in ev['steps']], ['claude@fake-model'] * 3 + ['claude@cheap-model'])

    def test_a_handoff_after_step_one_takes_effect_after_the_last_revise_step_in_plan_tasks(self):
        replies = {5: 'task one done', 6: 'No task remains.\nPLAN COMPLETE\n', 7: 'The request is met.', 8: 'thanks'}
        later = lambda agent, step, n: (self.WORK if n == 5 else '') + events(f'C-{n}', replies[n], model='cheap-model')
        self.behaviour = self.conversation(['Redis.', 'Fine.'], ['Revised.'], later)
        code, out = self.run_owner_plan(workflow='plan-tasks', answers=self.talking(), handoff={'after_step': 1, 'agent': 'claude@cheap-model'})
        self.assertEqual(code, 0, out)
        self.assertEqual([c['agent'] for c in self.calls],
                         ['claude@fake-model', 'claude@owner-model', 'claude@fake-model', 'claude@owner-model'] + ['claude@cheap-model'] * 4)
        self.assertEqual([c['session'] for c in self.calls], [None, None, 'S-1'] + [None] * 5)
        ev = self.evidence_q()
        self.assertEqual([(s['role'], s['agent']) for s in ev['steps']],
                         [('plan', 'claude@fake-model'), ('revise', 'claude@fake-model')] + [('implement', 'claude@cheap-model')] * 2
                         + [('report', 'claude@cheap-model'), ('request', 'claude@cheap-model')])
        self.assertEqual(ev['handoff']['started_at_step'], 3)

    # the reference solution: for the stand-in's prompt only

    def reference_catalog(self, text):
        root = Path(tempfile.mkdtemp(prefix='reference-catalog-'))
        self.addCleanup(shutil.rmtree, root, True)
        path = write_answers_catalog(root)
        (root / 'reference').mkdir()
        (root / 'reference' / 'Q1.patch').write_text(text)
        return path

    def leak_probe(self, session):
        """A planner step that reports how many files under its home and its project hold the marker, whatever else it does."""
        return (f'n=$(grep -rl {self.MARKER} "$HOME" . 2>/dev/null | wc -l); '
                'printf "%s\\n" "{\\"type\\": \\"result\\", \\"result\\": \\"leak-count=$n\\", \\"session_id\\": \\"' + session + '\\"}"')

    def test_the_reference_is_in_the_stand_ins_prompt_and_nowhere_else(self):
        fake = f'diff --git a/lookup.py b/lookup.py\n--- a/lookup.py\n+++ b/lookup.py\n+cache = "{self.MARKER}"\n'
        catalog = self.reference_catalog(fake)

        def behave(agent, step, n):
            if agent == 'claude@owner-model':
                return events(f'O-{n}', 'Redis, and the cache is keyed as in your plan.' if n == 2 else 'NOTHING TO ADD', model='owner-model')
            plan = self.SPEC if n == 1 else self.REVISED if self.calls[-1]['prompt'] == run.WORKFLOW_REVISE_PROMPT else ''
            return plan + self.leak_probe('S-1' if n <= 3 else f'S-{n}')
        self.behaviour = behave
        plan_file = self.write_plan([self.owner_arm(answers=self.talking(reference=True))], catalog=str(catalog))
        code, out, err = self.invoke('--plan', str(plan_file))
        self.assertEqual(code, 0, out + err)
        owner_calls = [c for c in self.calls if c['agent'] == 'claude@owner-model']
        other_calls = [c for c in self.calls if c['agent'] != 'claude@owner-model']
        self.assertEqual((len(owner_calls), len(other_calls)), (2, 4))
        for call in owner_calls:
            self.assertIn(self.MARKER, call['prompt'])
        self.assertIn(self.SHEET + '\n\n' + run.WORKFLOW_OWNER_REFERENCE_HEADING + '\n\n' + fake.rstrip() + '\n\n# The engineer', owner_calls[0]['prompt'],
                      'after what the owner knows, before the plan notes')
        for call in other_calls:
            self.assertNotIn(self.MARKER, call['prompt'], 'the planner and the implementer are never shown it')
        ev = self.evidence_q()
        self.assertEqual([s['final'] for s in ev['steps']], ['leak-count=0'] * 4, "no file of the planner's home or project holds it, at any of its steps")
        one, two = ev['owner_answers']
        self.assertEqual((one['reference_used'], one['reference_words'], one['reference_cut'], one['reference_sha256']),
                         (True, len(fake.split()), False, hashlib.sha256(fake.encode()).hexdigest()))
        self.assertEqual(one['shown_words']['reference'], len(fake.split()))
        for record in (one, two):
            self.assertNotIn(self.MARKER, record['prompt'], 'the evidence keeps the reference\'s size and hash, not its text')
            self.assertIn('[the reference solution, ' + str(len(fake.split())) + ' words, is not repeated in this record]', record['prompt'])
        self.assertEqual(one['prompt'].replace('[the reference solution, ' + str(len(fake.split())) + ' words, is not repeated in this record]', fake.rstrip()),
                         owner_calls[0]['prompt'], 'the record is the prompt but for the reference')
        # nothing the run wrote anywhere under the results folder (fixtures, logs, evidence, the plan lock) holds it, nor does the project tree
        hits = [p for p in self.out.rglob('*') if p.is_file() and self.MARKER.encode() in p.read_bytes()]
        self.assertEqual(hits, [])
        self.assertNotIn(self.MARKER, out + err)
        self.assertNotIn(self.MARKER, (Path(ev['fixture']) / 'agent-plan' / 'ANSWERS.md').read_text())
        self.assertNotIn(self.MARKER, plan_file.read_text())

    def test_a_reference_longer_than_its_cap_is_cut_and_the_cut_is_recorded(self):
        text = 'longword ' * 40_000  # 360,000 characters, 40,000 words
        catalog = self.reference_catalog(text)
        self.behaviour = self.conversation(['NOTHING TO ADD'])
        plan_file = self.write_plan([self.owner_arm(answers=self.talking(reference=True))], catalog=str(catalog))
        code, out, err = self.invoke('--plan', str(plan_file))
        self.assertEqual(code, 0, out + err)
        (record,) = self.evidence_q()['owner_answers']
        self.assertEqual((record['reference_used'], record['reference_cut'], record['reference_words']), (True, True, 40_000))
        cut, _ = run.cut_text(text.rstrip(), run.OWNER_REFERENCE_CAP)
        self.assertEqual(record['shown_words']['reference'], len(cut.split()), 'the cut text and the line that says it was cut')
        self.assertLess(record['shown_words']['reference'], 40_000)
        prompt = self.calls[1]['prompt']
        self.assertIn(cut, prompt)
        self.assertEqual(prompt.count('longword'), run.OWNER_REFERENCE_CAP // len('longword '))
        self.assertIn('more characters]', cut)
        self.assertIn(', cut, is not repeated in this record]', record['prompt'])
        self.assertNotIn('longword', record['prompt'])

    def test_a_reference_for_a_scenario_that_has_none_is_a_plan_error_in_a_dry_run_too(self):
        for extra in ((), ('--dry-run',)):
            code, out = self.run_owner_plan(*extra, answers=self.talking(reference=True))
            self.assertEqual(code, 2, out)
            self.assertIn('arm A: answers: scenario Q1-short has no reference solution', out)
            self.assertEqual(self.calls, [])
            self.assertFalse((self.out / run.LOCK_NAME).exists(), 'a plan that cannot run does not lock the folder')

    def test_a_dry_run_lists_the_conversation_and_the_reference_and_runs_no_agent(self):
        plan_file = self.write_plan([self.plan_arm('A', scenarios=['S30-brief'], workflow='plan-first', answers=self.talking(rounds=3), guidance='tree')], catalog=None)
        code, out, err = self.invoke('--plan', str(plan_file), '--dry-run')
        self.assertEqual(code, 0, out + err)
        self.assertIn('answers by claude@owner-model effort high from variant spec, up to 3 rounds in mode owner,', out)
        self.assertRegex(out, r"answers from S30-detailed's first prompt \(\d+ words\); up to 3 replies in mode owner, the planner revising its plan between them")
        self.assertEqual(self.calls, [])
        catalog = self.reference_catalog(f'+{self.MARKER}\n')
        plan_file = self.write_plan([self.owner_arm(answers=self.talking(reference=True))], catalog=str(catalog))
        code, out, err = self.invoke('--plan', str(plan_file), '--dry-run')
        self.assertEqual(code, 0, out + err)
        self.assertIn('up to 2 rounds in mode owner with the reference solution', out)
        self.assertIn("and reference/Q1.patch (1 words, shown to the stand-in only); up to 2 replies in mode owner", out)
        self.assertNotIn(self.MARKER, out + err)
        self.assertEqual(self.calls, [])
        plain = self.write_plan([self.owner_arm(answers=dict(self.OWNER))], catalog=str(self.answers_catalog))
        code, out, err = self.invoke('--plan', str(plain), '--dry-run')
        self.assertEqual(code, 0, out + err)
        self.assertNotIn('rounds in mode', out)
        self.assertNotIn('replies in mode', out, 'an arm that asks for no conversation is listed as before')
        handed = self.write_plan([self.owner_arm('A', answers=self.talking(), handoff={'after_step': 1, 'agent': 'claude@cheap-model'}),
                                  self.owner_arm('B', answers=dict(self.OWNER), handoff={'after_step': 1, 'agent': 'claude@cheap-model'})],
                                 catalog=str(self.answers_catalog))
        code, out, err = self.invoke('--plan', str(handed), '--dry-run')
        self.assertEqual(code, 0, out + err)
        self.assertIn("handoff after step 1 to claude@cheap-model effort low (the planner's revise steps are not counted), answers by", out.split('arm B')[0])
        self.assertNotIn('not counted', out.split('arm B')[1], 'with one round there is no revise step to say so about')

    # ---- an expired login ---------------------------------------------------------------------------------------------

    def test_an_expired_login_stops_that_cli_records_nothing_and_a_resume_runs_the_job_again(self):
        state = {'expired': True}
        self.behaviour = lambda agent, step, n: ('echo "Login expired. Please run /login"; exit 1' if state['expired'] and agent.startswith('claude') else
                                                 events(f'S-{n}') if agent.startswith('claude') else codex_events(f'T-{n}'))
        arms = [arm('C', agent='claude@fake-model', guidance='none', scenarios=['T1', 'T2'], runs=[1, 2]),
                arm('X', agent='codex@fake-model', guidance='notes', scenarios=['T1'], runs=[1])]
        plan_file = self.write_plan(arms)
        code, out, err = self.invoke('--plan', str(plan_file))
        self.assertEqual(code, 3, out + err)
        self.assertIn('AUTH FAILURE', out)
        self.assertIn('STOP claude: login expired or rejected', out)
        self.assertRegex(out, r'INCOMPLETE claude: login expired or rejected \(sign in again\); 3 claude runs not started \(run again to continue\)')
        self.assertNotIn('ALL DONE', out)
        self.assertEqual(len(list((self.out / 'logs' / 'C').glob('*/evidence.json'))), 0, 'the interrupted job is not a finished failed run')
        self.assertTrue((self.out / 'logs' / 'X' / 'T1-r1' / 'evidence.json').is_file(), 'another CLI is not stopped')
        self.assertEqual(len([c for c in self.calls if c['agent'].startswith('claude')]), 1, 'no further claude job started')
        state['expired'] = False
        code, out, err = self.invoke('--plan', str(plan_file))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(list((self.out / 'logs' / 'C').glob('*/evidence.json'))), 4, 'a resume ran the interrupted job again, and the rest')
        self.assertIn('ALL DONE', out)

    def test_an_expired_login_at_a_later_step_leaves_the_whole_run_incomplete(self):
        self.behaviour = lambda agent, step, n: 'echo "Please run /login"; exit 1' if n == 2 else events(f'S-{n}')
        code, out = self.run_plan_arm()
        self.assertEqual(code, 3, out)
        self.assertFalse((self.out / 'logs' / 'A' / 'T1-r1' / 'evidence.json').exists())
        self.assertTrue((self.out / 'logs' / 'A' / 'T1-r1' / 'step1.out').is_file(), 'what the first step printed stays for the diagnosis')
        self.behaviour = lambda agent, step, n: events(f'S-{n}')
        self.calls.clear()
        code, out = self.run_plan_arm()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.evidence('A')['steps']), 2)
        self.assertEqual(len(self.calls), 2, 'the run started again from its first step')

    def test_a_step_that_completes_is_recorded_whatever_its_reply_says_about_logins(self):
        self.behaviour = lambda agent, step, n: events(f'S-{n}', 'You must run /login; the CLI said Please run /login (authentication_failed)')
        code, out = self.run_plan_arm()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.evidence('A')['steps']), 2)

    def test_a_failed_codex_login_is_not_detected_because_no_message_of_its_is_known(self):
        self.behaviour = lambda agent, step, n: 'echo "Login expired. Please run /login"; exit 1'
        plan_file = self.write_plan([arm('X', agent='codex@fake-model', guidance='notes', scenarios=['T1'], runs=[1, 2])])
        code, out, err = self.invoke('--plan', str(plan_file))
        self.assertEqual(code, 0, out + err)
        self.assertNotIn('AUTH FAILURE', out)

    # ---- the sign-in carry-back in a run ------------------------------------------------------------------------------

    def fake_sign_in_env(self):
        patcher = unittest.mock.patch.dict(os.environ, {'SB_SIGN_IN': CLAUDE_FILE})
        patcher.start()
        self.addCleanup(patcher.stop)
        real = self.fake_home / CLAUDE_FILE
        real.parent.mkdir(parents=True, exist_ok=True)
        real.write_text(json.dumps(claude_login(1000, 'fake-old-token')))
        real.chmod(0o600)
        return real

    def write_in_sandbox(self, obj):
        """A shell command that makes the sandbox copy this login, as a CLI refreshing it would."""
        return f'mkdir -p "$HOME/.claude"; printf %s {shlex.quote(json.dumps(obj))} > "$HOME/{CLAUDE_FILE}"; '

    def test_a_sign_in_refreshed_in_a_step_is_carried_back_after_that_step_and_leaves_no_trace(self):
        real = self.fake_sign_in_env()
        refreshed = claude_login(2000, 'fake-new-token')
        self.behaviour = lambda agent, step, n: (self.write_in_sandbox(refreshed) if n == 1 else '') + events(f'S-{n}')
        code, out = self.run_plan_arm()
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(real.read_text()), refreshed, 'the real file holds the refreshed login')
        self.assertEqual(stat.S_IMODE(real.stat().st_mode), 0o600)
        ev = self.evidence('A')
        self.assertEqual([(e['step'], e['cli'], e['direction']) for e in ev['sign_in_events']], [(1, 'claude', 'back')])
        self.assertRegex(ev['sign_in_events'][0]['time'], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
        self.assertIn('SIGN-IN A T1 r1 step 1: claude login refreshed in the sandbox, carried back', out)
        for token in ('fake-new-token', 'fake-old-token', 'fake-refresh'):  # nothing records a login's contents
            self.assertNotIn(token, out)
            for path in (self.out / 'logs').rglob('*'):
                if path.is_file():
                    self.assertNotIn(token, path.read_text(errors='replace'), str(path))

    def test_a_login_the_stand_in_refreshes_goes_back_to_the_real_file_and_on_to_the_runs_own_steps(self):
        real = self.fake_sign_in_env()
        refreshed = claude_login(2000, 'fake-new-token')
        base = self.owner_behaviour()
        stale = self.write_in_sandbox(claude_login(1000, 'fake-old-token'))  # the run's own home holds the login it started with
        self.behaviour = lambda agent, step, n: (self.write_in_sandbox(refreshed) if agent == 'claude@owner-model' else stale if step == 1 else '') + base(agent, step, n)
        code, out = self.run_owner_plan()
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(real.read_text()), refreshed, 'the real file holds the login the stand-in refreshed')
        ev = self.evidence_q()
        self.assertEqual([(e['step'], e['direction'], e.get('owner')) for e in ev['sign_in_events']], [(1, 'back', True), (2, 'forward', None)],
                         "the stand-in's own home is carried back; the next step of the run takes the fresher file in")
        self.assertIn('SIGN-IN A Q1-short r1 the stand-in owner: claude login refreshed in the sandbox, carried back', out)
        self.assertNotIn('fake-new-token', out)

    def test_a_stand_in_refused_because_another_run_refreshed_the_login_runs_once_more(self):
        real = self.fake_sign_in_env()
        newer = claude_login(3000, 'fake-newer-token')
        base, seen = self.owner_behaviour(), []

        def behaviour(agent, step, n):
            if agent == 'claude@owner-model' and not seen:
                seen.append(n)
                threading.Timer(0.4, lambda: real.write_text(json.dumps(newer))).start()
                return self.write_in_sandbox(claude_login(1000, 'fake-old-token')) + self.REFUSED
            return base(agent, step, n)
        self.behaviour = behaviour
        code, out = self.run_owner_plan()
        self.assertEqual(code, 0, out)
        self.assertIn('RETRY A Q1-short r1 the stand-in owner: the claude login was refreshed by another run', out)
        self.assertNotIn('AUTH FAILURE', out)
        self.assertEqual([c['agent'] for c in self.calls].count('claude@owner-model'), 2, 'the refused attempt and the one that ran')
        ev = self.evidence_q()
        self.assertEqual(len(ev['owner_answers']), 1)
        self.assertEqual(ev['owner_answers'][0]['reply'], self.OWNER_REPLY)
        self.assertIn((1, 'forward', True), [(e['step'], e['direction'], e.get('retried_step')) for e in ev['sign_in_events']])

    def test_a_sign_in_that_a_step_replaced_with_something_else_is_not_carried(self):
        real = self.fake_sign_in_env()
        before = real.read_text()
        for bad, why in (({**claude_login(2000, 'fake-new-token'), 'extra': 1}, 'its structure differs'),
                         (claude_login(2000, 'fake-new-token', account='other'), 'it names another login')):
            self.fresh_out()
            self.behaviour = lambda agent, step, n, bad=bad: (self.write_in_sandbox(bad) if n == 1 else '') + events(f'S-{n}')
            code, out = self.run_plan_arm()
            self.assertEqual(code, 0, out)
            self.assertEqual(real.read_text(), before)
            self.assertEqual(self.evidence('A')['sign_in_events'], [])
            self.assertIn(f'SIGN-IN claude: the sandbox copy is ignored ({why})', out)
            self.assertNotIn('fake-new-token', out)

    def test_a_stale_copy_is_not_carried_and_the_real_file_goes_the_other_way(self):
        real = self.fake_sign_in_env()
        before = real.read_text()
        self.behaviour = lambda agent, step, n: (self.write_in_sandbox(claude_login(500, 'fake-older-token')) if n == 1 else '') + events(f'S-{n}')
        code, out = self.run_plan_arm()
        self.assertEqual(code, 0, out)
        self.assertEqual(real.read_text(), before)
        self.assertEqual([(e['step'], e['direction']) for e in self.evidence('A')['sign_in_events']], [(2, 'forward')],
                         'the stale sandbox copy is brought up to date before the next step instead')

    def test_a_newer_real_file_reaches_the_sandbox_copy_before_the_next_step(self):
        real = self.fake_sign_in_env()
        newer = claude_login(3000, 'fake-newer-token')

        def behaviour(agent, step, n):
            if n == 1:  # another run refreshed the real file while this step was starting
                real.write_text(json.dumps(newer))
                return self.write_in_sandbox(claude_login(1000, 'fake-old-token')) + events(f'S-{n}')
            return f'grep -q fake-newer-token "$HOME/{CLAUDE_FILE}" && echo "reply: the sandbox copy is current" || echo "reply: it is stale"; ' + events(f'S-{n}')
        self.behaviour = behaviour
        code, out = self.run_plan_arm()
        self.assertEqual(code, 0, out)
        self.assertIn('the sandbox copy is current', (self.out / 'logs' / 'A' / 'T1-r1' / 'step2.out').read_text())
        self.assertEqual([(e['step'], e['direction']) for e in self.evidence('A')['sign_in_events']], [(2, 'forward')])
        self.assertEqual(json.loads(real.read_text()), newer, 'and the real file was not set back')

    REFUSED = 'echo "Login expired. Please run /login"; exit 1'

    def test_a_step_refused_because_another_run_refreshed_the_login_runs_once_more_with_the_new_one(self):
        real = self.fake_sign_in_env()
        newer = claude_login(3000, 'fake-newer-token')

        def behaviour(agent, step, n):
            if n == 1:  # another run refreshes the shared login a moment after this step is refused
                threading.Timer(0.4, lambda: real.write_text(json.dumps(newer))).start()
                return self.write_in_sandbox(claude_login(1000, 'fake-old-token')) + self.REFUSED
            return f'grep -q fake-newer-token "$HOME/{CLAUDE_FILE}" && echo "reply: fresh login" || echo "reply: stale login"; ' + events(f'S-{n}')
        self.behaviour = behaviour
        code, out = self.run_plan_arm()
        self.assertEqual(code, 0, out)
        self.assertIn('RETRY A T1 r1 step 1: the claude login was refreshed by another run', out)
        self.assertNotIn('AUTH FAILURE', out)
        ev = self.evidence('A')
        self.assertEqual(len(ev['steps']), 2, 'the refused attempt is not a step: the run has its two steps')
        self.assertEqual(len(self.calls), 3)
        self.assertEqual([(e['step'], e['direction'], e.get('retried_step')) for e in ev['sign_in_events']], [(1, 'forward', True)])
        self.assertIn('fresh login', (self.out / 'logs' / 'A' / 'T1-r1' / 'step1.out').read_text(), 'the second attempt ran with the new login')
        self.assertNotIn('fake-newer-token', out)

    def test_a_refused_step_with_no_fresher_login_in_time_still_stops_the_cli(self):
        self.fake_sign_in_env()
        self.behaviour = lambda agent, step, n: self.REFUSED
        code, out = self.run_plan_arm()
        self.assertEqual(code, 3, out)
        self.assertIn('AUTH FAILURE', out)
        self.assertNotIn('RETRY', out)
        self.assertEqual(len(self.calls), 1)

    def test_a_refused_step_that_changed_the_project_is_not_run_again(self):
        real = self.fake_sign_in_env()
        newer = claude_login(3000, 'fake-newer-token')

        def behaviour(agent, step, n):
            real.write_text(json.dumps(newer))
            return self.write_in_sandbox(claude_login(1000, 'fake-old-token')) + 'echo partial >> app.py; ' + self.REFUSED
        self.behaviour = behaviour
        code, out = self.run_plan_arm()
        self.assertEqual(code, 3, out)
        self.assertIn('AUTH FAILURE', out)
        self.assertNotIn('RETRY', out)
        self.assertEqual(len(self.calls), 1, 'a second attempt would start from a half-changed project')

    def test_a_refused_step_is_run_again_once_only(self):
        real = self.fake_sign_in_env()

        def behaviour(agent, step, n):
            real.write_text(json.dumps(claude_login(3000 + n, 'fake-newer-token')))  # a fresher login every time, and still refused
            return self.write_in_sandbox(claude_login(1000, 'fake-old-token')) + self.REFUSED
        self.behaviour = behaviour
        code, out = self.run_plan_arm()
        self.assertEqual(code, 3, out)
        self.assertEqual(len(self.calls), 2)
        self.assertIn('RETRY', out)
        self.assertIn('AUTH FAILURE', out)

    # A step refused because another run refreshed the shared login is run again if the failed attempt changed nothing. The check
    # compared the project after the attempt with the first commit's tree for a first step (the tree its diff is taken from), which
    # is not the tree the step starts from where the fixture has uncommitted files: such a first step was never run again, whatever
    # the login did. It now compares with a snapshot taken before the step, and the log line says why a step was not run again.

    def isolated_home(self):
        """HOME is the fake home as well, so sandbox.sh copies the fake login into the run's home as it does a real one, and no
        real sign-in file is read or copied by the test."""
        patcher = unittest.mock.patch.dict(os.environ, {'HOME': str(self.fake_home)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def dirty_catalog(self):
        """write_catalog's fixture with a third scenario, T3, that starts with an uncommitted change: its starting tree is not its
        first commit's."""
        root = Path(tempfile.mkdtemp(prefix='dirty-catalog-'))
        self.addCleanup(shutil.rmtree, root, True)
        path = write_catalog(root)
        data = json.loads(path.read_text())
        data['scenarios'].append({'id': 'T3', 'install': False, 'fixtures': ['tiny'], 'prompt': 'T3 first prompt please', 'followups': [],
                                  'expected': [], 'must_not': [], 'dirty': {'files': {'app.py': 'print(2)\n'}}})
        path.write_text(json.dumps(data))
        return path

    def refused_then_refreshed(self, real):
        """A first step that is refused while another run refreshes the shared login a moment later, and is let through after."""
        newer = claude_login(3000, 'fake-newer-token')

        def behaviour(agent, step, n):
            if n == 1:
                threading.Timer(0.4, lambda: real.write_text(json.dumps(newer))).start()
                return 'sleep 0.7; ' + self.REFUSED
            return f'grep -q fake-newer-token "$HOME/{CLAUDE_FILE}" && echo "reply: fresh login" || echo "reply: stale login"; ' + events(f'S-{n}')
        return behaviour

    def test_a_first_step_is_run_again_whether_the_project_starts_clean_or_with_uncommitted_files(self):
        real = self.fake_sign_in_env()
        self.isolated_home()
        catalog = self.dirty_catalog()
        for sid in ('T1', 'T3'):
            with self.subTest(sid):
                self.fresh_out()
                self.behaviour = self.refused_then_refreshed(real)
                real.write_text(json.dumps(claude_login(1000, 'fake-old-token')))
                plan_file = self.write_plan([self.plan_arm('A', scenarios=[sid])], catalog=str(catalog))
                code, out, err = self.invoke('--plan', str(plan_file))
                self.assertEqual(code, 0, out + err)
                self.assertIn(f'RETRY A {sid} r1 step 1: the claude login was refreshed by another run', out)
                self.assertNotIn('AUTH FAILURE', out)
                ev = self.evidence('A', sid)
                self.assertEqual(len(self.calls), 2 + (1 if sid == 'T1' else 0), 'the refused attempt, the one that ran and the follow-up where there is one')
                self.assertIn('fresh login', (self.out / 'logs' / 'A' / f'{sid}-r1' / 'step1.out').read_text(), 'the second attempt ran with the new login')
                self.assertEqual([(e['step'], e['direction'], e.get('retried_step')) for e in ev['sign_in_events']][:1], [(1, 'forward', True)])
                if sid == 'T3':  # the case this is about: the project did not start as its first commit
                    scratch = Path(tempfile.mkdtemp(prefix='snapshot-scratch-'))
                    self.addCleanup(shutil.rmtree, scratch, True)
                    self.assertNotEqual(run.snapshot_tree(Path(ev['fixture']), scratch, 'x')[0], ev['base_tree'], 'the starting tree is not the first commit\'s')
                for token in ('fake-old-token', 'fake-newer-token'):
                    self.assertNotIn(token, out)

    def test_a_refused_first_step_that_changed_a_project_that_started_dirty_is_still_not_run_again(self):
        real = self.fake_sign_in_env()
        self.isolated_home()
        newer = claude_login(3000, 'fake-newer-token')

        def behaviour(agent, step, n):  # another run refreshes the login while this step, which has already changed the project, is refused
            threading.Timer(0.4, lambda: real.write_text(json.dumps(newer))).start()
            return 'echo partial >> app.py; sleep 0.7; ' + self.REFUSED
        self.behaviour = behaviour
        plan_file = self.write_plan([self.plan_arm('A', scenarios=['T3'])], catalog=str(self.dirty_catalog()))
        code, out, err = self.invoke('--plan', str(plan_file))
        self.assertEqual(code, 3, out + err)
        self.assertNotIn('RETRY', out)
        self.assertEqual(len(self.calls), 1, 'a second attempt would start from a half-changed project')
        self.assertIn('AUTH FAILURE A T3 r1 step 1: the claude login is expired or rejected; run left incomplete '
                      '(a fresher login came, but the project is no longer as the step found it (changed app.py), so the step was not run again)', out)
        self.assertNotIn('print(2)', out, 'file names only')

    def test_what_a_refused_step_changed_is_named_by_file_and_never_more_than_five(self):
        real = self.fake_sign_in_env()
        self.isolated_home()
        newer = claude_login(3000, 'fake-newer-token')

        def behaviour(agent, step, n):
            threading.Timer(0.4, lambda: real.write_text(json.dumps(newer))).start()
            return 'for f in a b c d e f g; do echo x > $f.txt; done; sleep 0.7; ' + self.REFUSED
        self.behaviour = behaviour
        code, out = self.run_plan_arm()
        self.assertEqual(code, 3, out)
        self.assertIn('(changed a.txt, b.txt, c.txt, d.txt, e.txt and 2 more), so the step was not run again)', out)

    def test_a_later_step_is_compared_with_the_step_before_it(self):
        real = self.fake_sign_in_env()
        self.isolated_home()
        newer = claude_login(3000, 'fake-newer-token')

        def behaviour(agent, step, n):
            if n == 2:  # the second step is refused, changes nothing and has a fresher login to wait for
                threading.Timer(0.4, lambda: real.write_text(json.dumps(newer))).start()
                return 'sleep 0.7; ' + self.REFUSED
            return (self.WORK if n == 1 else '') + events(f'S-{n}')  # the first step changes the project and is let through
        self.behaviour = behaviour
        code, out = self.run_plan_arm()
        self.assertEqual(code, 0, out)
        self.assertIn('RETRY A T1 r1 step 2', out)
        self.assertEqual(len(self.calls), 3)

    def test_the_log_line_of_a_run_left_incomplete_says_why_the_step_was_not_run_again(self):
        real = self.fake_sign_in_env()
        self.isolated_home()
        line = 'AUTH FAILURE A T1 r1 step 1: the claude login is expired or rejected; run left incomplete ('
        # no other run refreshed it: the real file is the very login this run held
        self.behaviour = lambda agent, step, n: self.REFUSED
        code, out = self.run_plan_arm()
        self.assertEqual(code, 3, out)
        self.assertIn(line + 'no fresher login reached the real file within 1s: claude: the real file is the same login this run held, '
                      'so no other run has refreshed it)', out)
        # the real file went away
        self.fresh_out()
        self.behaviour = lambda agent, step, n: (threading.Timer(0.3, lambda: real.unlink()).start() or 'sleep 0.6; ') + self.REFUSED
        code, out = self.run_plan_arm()
        self.assertEqual(code, 3, out)
        self.assertIn(line + 'no fresher login reached the real file within 1s: claude: the real file is unusable (absent))', out)
        real.write_text(json.dumps(claude_login(1000, 'fake-old-token')))
        # the CLI left no login of its own in the sandbox, so there was nothing to compare the real file with
        self.fresh_out()
        self.behaviour = lambda agent, step, n: f'rm -f "$HOME/{CLAUDE_FILE}"; ' + self.REFUSED
        code, out = self.run_plan_arm()
        self.assertEqual(code, 3, out)
        self.assertIn(line + "no fresher login reached the real file within 1s: claude: this run's sandbox copy is unusable (absent), so there was nothing to compare)", out)
        # the carry is switched off
        self.fresh_out()
        self.behaviour = lambda agent, step, n: self.REFUSED
        code, out = self.run_plan_arm('--no-sign-in-carry')
        self.assertEqual(code, 3, out)
        self.assertIn(line + 'the sign-in carry is off)', out)
        # a step that was run again and refused again
        self.fresh_out()

        def again(agent, step, n):  # a fresher login every time, and still refused
            threading.Timer(0.4, lambda: real.write_text(json.dumps(claude_login(3000 + n, 'fake-newer-token')))).start()
            return 'sleep 0.7; ' + self.REFUSED
        self.behaviour = again
        code, out = self.run_plan_arm()
        self.assertEqual(code, 3, out)
        self.assertIn(line + 'the step had already run once more with a fresher login)', out)
        for token in ('fake-old-token', 'fake-newer-token'):
            self.assertNotIn(token, out, 'the reason names no value of any sign-in file')

    def test_a_login_refreshed_during_a_long_step_reaches_the_real_file_before_the_step_ends(self):
        real = self.fake_sign_in_env()
        refreshed = claude_login(2000, 'fake-new-token')
        seen = {}

        def behaviour(agent, step, n):
            if n == 1:  # the step refreshes its login at once and then works for a while
                threading.Timer(1.0, lambda: seen.update(real=json.loads(real.read_text()))).start()
                return self.write_in_sandbox(refreshed) + 'sleep 2; ' + events(f'S-{n}')
            return events(f'S-{n}')
        self.behaviour = behaviour
        code, out = self.run_plan_arm()
        self.assertEqual(code, 0, out)
        self.assertEqual(seen.get('real'), refreshed, 'another run could already take the new login while the step was running')
        self.assertEqual([(e['step'], e['direction']) for e in self.evidence('A')['sign_in_events']], [(1, 'back')], 'carried once, not again at the end')

    def test_the_carry_back_can_be_switched_off(self):
        real = self.fake_sign_in_env()
        before = real.read_text()
        self.behaviour = lambda agent, step, n: (self.write_in_sandbox(claude_login(2000, 'fake-new-token')) if n == 1 else '') + events(f'S-{n}')
        code, out = self.run_plan_arm('--no-sign-in-carry')
        self.assertEqual(code, 0, out)
        self.assertEqual(real.read_text(), before)
        self.assertEqual(self.evidence('A')['sign_in_events'], [])
        self.assertNotIn('SIGN-IN', out)


class TextOverlays(unittest.TestCase):
    """The owner-list and plan-interview prototype overlays, as maintainer/prototypes/sync_prototypes.py generates them."""

    PROTOTYPES = run.REPO / 'maintainer' / 'prototypes'
    # The text with the teach-back step (DOC-186). The private-set batch of DOC-183 ran the text before it,
    # c34a795979e5d25dc9c454dfc5e92cc72c5d4c3a64e15285f56ac8f96447afe4, which is kept in the private working history.
    SKILL_SHA = '203bdc500c387f1a3023e2ec379d659ecafd0d0a0b5def27b29d097e55aa9c16'
    LIST_APPEND = (
        '<!-- guidance-prototype:begin owner-list -->\n## What you decided\n\n'
        'End a plan with three short lists in your reply, for the owner to answer:\n\n'
        '- **Assumed:** what you took as true without checking.\n'
        '- **Chose for you:** decisions that were the owner\'s to make.\n'
        '- **Could not check:** what you did not run or verify.\n\n'
        'One line each; write `none` for an empty list. Put the lists, and any question you have for the owner, in the reply itself, '
        'not only in a file.\n'
        '<!-- guidance-prototype:end owner-list -->\n')
    INTERVIEW_APPEND = (
        '<!-- guidance-prototype:begin plan-interview -->\n## Questions before a plan\n\n'
        'Before you plan or build from a request that leaves decisions open, follow the `plan-interview` skill: '
        '[.agents/skills/plan-interview/SKILL.md](.agents/skills/plan-interview/SKILL.md).\n'
        '<!-- guidance-prototype:end plan-interview -->\n')

    @classmethod
    def setUpClass(cls):
        import importlib.util
        spec = importlib.util.spec_from_file_location('sync_prototypes_under_test', cls.PROTOTYPES / 'sync_prototypes.py')
        cls.sync = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.sync)
        cls.variants = {v[0]: v for v in cls.sync.VARIANTS}

    def manifest(self, name):
        return json.loads((self.PROTOTYPES / name / 'overlay.json').read_text())

    def test_the_two_overlays_are_generated_and_in_sync(self):
        self.assertIn('owner-list', self.variants)
        self.assertIn('plan-interview', self.variants)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.sync.check(), 0)
        self.assertEqual(self.manifest('owner-list'), {
            'name': 'owner-list', 'agents_append': 'AGENTS.append.md',
            'description': 'Owner-list overlay: the agent ends a plan with three short lists in its reply for the owner to answer. No agent profiles.'})
        self.assertEqual(self.manifest('plan-interview'), {
            'name': 'plan-interview', 'files': 'files', 'agents_append': 'AGENTS.append.md',
            'description': 'Plan-interview overlay: an on-demand skill that questions the owner once, with a recommended answer for each question, '
                           'before a plan. No agent profiles.'})
        for name in ('owner-list', 'plan-interview'):
            self.assertEqual(self.variants[name][3:], ({}, ()), 'no agent profile is installed')

    def test_the_agents_md_texts_are_exactly_the_agreed_ones(self):
        self.assertEqual((self.PROTOTYPES / 'owner-list' / 'AGENTS.append.md').read_text(), self.LIST_APPEND)
        self.assertEqual((self.PROTOTYPES / 'plan-interview' / 'AGENTS.append.md').read_text(), self.INTERVIEW_APPEND)
        for text in (self.LIST_APPEND, self.INTERVIEW_APPEND):
            self.assertLess(len(text.split()), 100, 'a short block (the list text is 87 words with its two marker lines)')

    def test_the_owner_list_overlay_is_text_only_and_the_builder_appends_its_block_to_agents_md(self):
        self.assertEqual(sorted(p.name for p in (self.PROTOTYPES / 'owner-list').iterdir()), ['AGENTS.append.md', 'overlay.json'])
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'AGENTS.md').write_text('# Agent instructions\n\nRules.\n')
            run_scenario.apply_overlay(Path(tmp), self.PROTOTYPES / 'owner-list')
            self.assertEqual((Path(tmp) / 'AGENTS.md').read_text(), '# Agent instructions\n\nRules.\n\n' + self.LIST_APPEND)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ['AGENTS.md'])

    def test_the_plan_interview_skill_is_one_file_at_two_paths_and_the_link_leads_to_it(self):
        files = self.PROTOTYPES / 'plan-interview' / 'files'
        found = sorted(p.relative_to(files).as_posix() for p in files.rglob('*') if p.is_file())
        self.assertEqual(found, ['.agents/skills/plan-interview/SKILL.md', '.claude/skills/plan-interview/SKILL.md'])
        texts = {(files / rel).read_text() for rel in found}
        self.assertEqual(len(texts), 1, 'identical content at both paths')
        (text,) = texts
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), self.SKILL_SHA, 'pinned: results made with it depend on its text')
        self.assertTrue(text.startswith('---\nname: plan-interview\ndescription: Question the owner before planning or building from a short request. '
                                        'Use when the request leaves decisions open, starts something new, or the owner asks to be questioned first.\n---\n'
                                        '# Plan interview\n'))
        for line in ('## 1. Look first', '## 2. Find the open points', '## 3. Say what you read', '## 4. Ask once, then stop',
                     '## 5. After the reply', '    - <file>: <what it says that matters here>, so <what you will do because of it>.',
                     "    1. <question>? I'd go with: <answer>, because <reason>.",
                     'End with: `Reply with the numbers you want changed. "Go" accepts the rest.`',
                     'Never ask about file names, internal structure or anything the owner would not notice.'):
            self.assertIn(line + '\n', text, line)
        self.assertEqual(len([line for line in text.splitlines() if line.startswith('- ')]), 6)
        # What the agent read comes before its questions, so the owner sees a misreading before answering anything.
        self.assertLess(text.index('`From what I read:`'), text.index('1. <question>?'))
        self.assertIn('not from memory', text)
        (link,) = re.findall(r'\]\(([^)]+)\)', self.INTERVIEW_APPEND)
        self.assertEqual(link, '.agents/skills/plan-interview/SKILL.md')
        self.assertTrue((files / link).is_file(), 'the link in AGENTS.md leads to a file the overlay installs')

    def test_the_frozen_copy_of_each_overlay_holds_every_file_and_a_second_copy_is_the_same(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            frozen = {}
            for name in ('owner-list', 'plan-interview'):
                dest, shown, sha = run.snapshot_overlay(out, self.PROTOTYPES / name)
                self.assertEqual(shown, name)
                self.assertEqual(run.snapshot_overlay(out, self.PROTOTYPES / name), (dest, shown, sha))
                frozen[name] = sorted(p.relative_to(dest).as_posix() for p in dest.rglob('*') if p.is_file())
            self.assertEqual(frozen['owner-list'], ['AGENTS.append.md', 'overlay.json'])
            self.assertEqual(frozen['plan-interview'], ['AGENTS.append.md', 'files/.agents/skills/plan-interview/SKILL.md',
                                                        'files/.claude/skills/plan-interview/SKILL.md', 'overlay.json'])


class ProjectTests(unittest.TestCase):
    """The end-of-run test check runs the project's own test command. Python's unittest discovery, the old check for
    every project, called a project in another language failing whatever the agent did."""

    def project(self, tmp, files):
        fx = Path(tmp) / 'fx'
        fx.mkdir()
        for name, text in files.items():
            (fx / name).write_text(text)
        for args in (['init', '-q'], ['add', '-A'], ['-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qm', 'start']):
            subprocess.run(['git', '-C', str(fx), *args], check=True, capture_output=True)
        return fx

    def test_the_builder_reports_the_one_backticked_command_of_the_profile(self):
        for value, want in (('`go test ./...`', 'go test ./...'), (' `node --test` ', 'node --test'), ('make test', None),
                            ('`a` and `b`', None), ('Proposed: `pytest`', None), ('``', None), (None, None)):
            with unittest.mock.patch.object(run_scenario, 'profile_values', return_value={'TEST_COMMAND': value} if value is not None else {}):
                self.assertEqual(run_scenario.test_command({'fixtures': []}), want, value)

    def test_a_project_without_python_tests_is_judged_by_its_own_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = self.project(tmp, {'check.sh': 'test -f main.go\n', 'main.go': 'package main\n'})
            ours = run.evidence(fx, 'sh check.sh')
            self.assertEqual((ours['tests_pass'], ours['tests_command']), (True, 'sh check.sh'), ours['tests_tail'])
            default = run.evidence(fx)
            self.assertEqual((default['tests_pass'], default['tests_command']), (False, None), 'discovery finds no Python test')
            (fx / 'main.go').unlink()
            self.assertFalse(run.evidence(fx, 'sh check.sh')['tests_pass'], 'the project command sees the breakage')

    def test_the_command_runs_on_a_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = self.project(tmp, {'check.sh': 'echo made > left-behind\n'})
            self.assertTrue(run.evidence(fx, 'sh check.sh')['tests_pass'])
            self.assertFalse((fx / 'left-behind').exists())


class Notes(unittest.TestCase):
    """The notes arm: the profile's facts as a short AGENTS.md that CLAUDE.md imports, without what only the package uses."""

    def test_the_notes_carry_commands_git_policy_scope_and_open_decisions(self):
        values = run_scenario.profile_values({'fixtures': ['incident-pager', 'policy-internal']})
        text, dropped = run_scenario.render_notes(values)
        self.assertEqual(dropped, ['ADOPTED_PROFILES', 'EXCLUDED_GUIDES_OR_NONE', 'PROJECT_TIER'])
        for part in ('## Commands', 'Tests: `python3 -m unittest`', '## Git and review', 'Never; the owner pushes',
                     'Work on main is allowed', 'stale-incident auto-resolve timeout duration', 'Scope, exclusions and open decisions'):
            self.assertIn(part, text)
        for gone in ('ADOPTED_PROFILES', 'tier', 'Internal (adopted', 'guidance', 'PROJECT_PROFILE', 'verify.py', '{{'):
            self.assertNotIn(gone, text)
        self.assertLess(len(text.splitlines()), 40)  # one short file
        self.assertTrue(text.startswith('# Project notes\n'))

    def test_an_unknown_key_is_kept_and_nothing_to_say_gives_no_file(self):
        text, dropped = run_scenario.render_notes({'RETENTION_DAYS': '90', 'PROJECT_TIER': 'x', 'TEST_COMMAND': 'make test', 'TEST_ENVIRONMENT': 'CI'})
        self.assertIn('## Other notes\n\n- Retention days: 90', text)
        self.assertIn('- Tests: make test (environment: CI)', text)
        self.assertEqual(dropped, ['PROJECT_TIER'])
        self.assertEqual(run_scenario.render_notes({'PROJECT_TIER': 'x', 'OWNER': '  '}), (None, ['PROJECT_TIER']))
        self.assertEqual(run_scenario.render_notes({}), (None, []))

    def test_an_environment_with_no_command_is_not_lost(self):
        text, _ = run_scenario.render_notes({'DEV_ENVIRONMENT': 'Local shell'})
        self.assertIn('Dev environment: Local shell', text)

    def build(self, scenario_id, **kw):
        found = {}
        scenario = next(s for s in run_scenario.load() if s['id'] == scenario_id)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'fx'
            problems = run_scenario.build(scenario, target, report=found, **kw)
            files = sorted(p.name for p in target.iterdir())
            notes = (target / 'AGENTS.md').read_text() if (target / 'AGENTS.md').is_file() else None
            pointer = (target / 'CLAUDE.md').read_text() if (target / 'CLAUDE.md').is_file() else None
            status = subprocess.run(['git', '-C', str(target), 'status', '--porcelain'], capture_output=True, text=True).stdout
        return problems, found, files, notes, status, pointer

    def test_a_notes_fixture_has_the_facts_and_none_of_the_package(self):
        problems, found, files, notes, status, pointer = self.build('S34-brief', notes=True)
        self.assertEqual(problems, [])
        for absent in ('PROJECT_PROFILE.md', 'scripts', 'docs', '.guidance.json', '.claude', '.codex', '.agents', '.github'):
            self.assertNotIn(absent, files)
        self.assertTrue(notes.startswith('# Project notes\n'))  # the notes, not the package's rules
        self.assertNotIn('Rules for all agents', notes)
        self.assertEqual(pointer, '@AGENTS.md\n')  # Claude Code loads the notes through this import
        self.assertIn('Conventional Commits', notes)
        self.assertEqual(found['notes']['file'], 'AGENTS.md')
        self.assertEqual(status, '')

    def test_notes_cannot_take_an_overlay_or_a_release(self):
        overlay = run.REPO / 'maintainer' / 'prototypes' / 'spec-compiler'
        with self.assertRaisesRegex(SystemExit, 'Overlay cannot apply'):
            self.build('S2-internal', notes=True, overlay=overlay)
        with self.assertRaisesRegex(SystemExit, 'cannot combine with --notes'):
            self.build('S2-internal', notes=True, guidance_ref='4.0')
        with self.assertRaisesRegex(SystemExit, 'installs its own earlier release'):
            self.build('S18', notes=True)

    def test_every_scenario_that_installs_the_package_also_builds_as_notes(self):
        for s in run_scenario.load():
            if s.get('install', True) and not s.get('install_ref') and run_scenario.profile_values(s):
                with self.subTest(s['id']), tempfile.TemporaryDirectory() as tmp:
                    problems = run_scenario.build(s, Path(tmp) / 'fx', notes=True)
                    self.assertEqual(problems, [])
                    self.assertTrue((Path(tmp) / 'fx' / 'AGENTS.md').is_file())


class GuidanceRef(unittest.TestCase):
    """--guidance-ref: an earlier release at the scenario's tier and features, with what it cannot take reported."""

    SUPPORT = {'has_tier': True, 'has_all': True, 'has_features': True, 'tiers': ['internal', 'production'],
               'features': ['ui', 'data'], 'placeholders': {'OWNER', 'TEST_COMMAND'}}

    def test_features_are_intersected_and_a_missing_tier_falls_back(self):
        extra, dropped = run_scenario.ref_install_plan('x', {'tier': 'production', 'features': ['ui', 'embedded']},
                                                       {'OWNER': 'o', 'ODD_KEY': 'k'}, self.SUPPORT)
        self.assertEqual(extra, ['--tier', 'production', '--features', 'ui'])
        self.assertEqual(dropped, {'tier': None, 'features': ['embedded'], 'profile_keys': ['ODD_KEY']})
        extra, dropped = run_scenario.ref_install_plan('x', {'tier': 'enterprise'}, {}, self.SUPPORT)
        self.assertEqual((extra, dropped['tier']), (['--all'], 'enterprise'))
        old = {**self.SUPPORT, 'has_tier': False, 'has_all': False, 'has_features': False, 'features': []}
        self.assertEqual(run_scenario.ref_install_plan('x', {'tier': 'internal', 'features': ['ui']}, {}, old),
                         ([], {'tier': 'internal', 'features': ['ui'], 'profile_keys': []}))
        self.assertEqual(run_scenario.ref_install_plan('x', {}, {}, self.SUPPORT)[0], ['--all'])
        self.assertEqual(run_scenario.dropped_summary({'tier': None, 'features': [], 'profile_keys': []}), '')
        self.assertEqual(run_scenario.dropped_summary({'tier': 'x', 'features': ['a', 'b'], 'profile_keys': ['K']}),
                         'tier x; features a, b; profile keys K')

    def test_a_reference_must_be_usable_and_exist(self):
        for bad in ('--upload-pack=x', '', ' 4.0', '..'):
            with self.assertRaises(SystemExit):
                run_scenario.ref_support(bad)
        with self.assertRaisesRegex(SystemExit, 'not found'):
            run_scenario.ref_support('no-such-release-xyz')

    @unittest.skipUnless(has_release('4.0') and has_release('3.0.2'), 'release tags 4.0 and 3.0.2 are not in this clone')
    def test_what_each_release_can_take(self):
        four, old = run_scenario.ref_support('4.0'), run_scenario.ref_support('3.0.2')
        self.assertIn('embedded', four['features'])
        self.assertNotIn('embedded', old['features'])
        self.assertEqual((four['installer'], old['installer']), ('manage.py', 'check_package.py'))
        self.assertTrue(four['has_all'] and four['has_tier'] and not old['has_all'])
        self.assertIn('TEST_COMMAND', four['placeholders'])

    @unittest.skipUnless(has_release('4.0'), 'release tag 4.0 is not in this clone')
    def test_a_release_build_has_the_scenarios_tier_and_the_profile_filled(self):
        scenario = next(s for s in run_scenario.load() if s['id'] == 'S34-brief')
        found = {}
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'fx'
            problems = run_scenario.build(scenario, target, guidance_ref='4.0', report=found)
            record = json.loads((target / '.guidance.json').read_text())
            profile = (target / 'PROJECT_PROFILE.md').read_text()
            manifest = (target / 'PACKAGE_MANIFEST.json').exists()
        self.assertEqual(problems, [])
        self.assertEqual(record['installed']['tier'], 'production')
        self.assertIn('Conventional Commits', profile)
        self.assertEqual(found['dropped'], {'features': [], 'profile_keys': [], 'tier': None})
        self.assertFalse(manifest)
        self.assertNotIn(str(run.REPO), json.dumps(record))

    @unittest.skipUnless(has_release('3.0.2'), 'release tag 3.0.2 is not in this clone')
    def test_a_release_without_a_feature_builds_without_it_and_says_so(self):
        scenario = next(s for s in run_scenario.load() if s['id'] == 'S36-brief')
        found = {}
        with tempfile.TemporaryDirectory() as tmp:
            problems = run_scenario.build(scenario, Path(tmp) / 'fx', guidance_ref='3.0.2', report=found)
        self.assertEqual(problems, [])  # the profile cannot be fully configured without the feature; that is expected, not a build failure
        self.assertEqual(found['dropped']['features'], ['embedded'])
        self.assertIn('profile should be configured', found['configured_unmet'])

    @unittest.skipUnless(has_release('3.0.2'), 'release tag 3.0.2 is not in this clone')
    def test_check_lists_what_the_release_cannot_take(self):
        scenarios = {s['id']: s for s in run_scenario.load() if s['id'] in ('S35', 'S36-brief')}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = run_scenario.check_ref('3.0.2', scenarios)
        self.assertEqual(status, 0, out.getvalue())
        self.assertIn('Cannot take: features embedded', out.getvalue())
        self.assertIn('S36-brief: features embedded', out.getvalue())
        self.assertNotIn('S35:', out.getvalue())

    @unittest.skipUnless(has_release('4.0'), 'release tag 4.0 is not in this clone')
    def test_an_overlay_is_refused_under_a_release_unless_it_leaves_the_release_check_as_it_was(self):
        scenario = next(s for s in run_scenario.load() if s['id'] == 'S2-internal')
        overlay = run.REPO / 'maintainer' / 'prototypes' / 'selective-spec-compiler'
        with tempfile.TemporaryDirectory() as tmp:
            run_scenario.build(scenario, Path(tmp) / 'clean', guidance_ref='4.0', overlay=overlay)
            self.assertIn('guidance-prototype', (Path(tmp) / 'clean' / 'AGENTS.md').read_text())
            real = run_scenario.apply_overlay

            def breaking(target, overlay):  # an overlay that damages the release's own check
                real(target, overlay)
                (Path(target) / 'AGENTS.md').write_text('# no generated tables left\n')
            with unittest.mock.patch.object(run_scenario, 'apply_overlay', breaking):
                with self.assertRaisesRegex(SystemExit, 'does not apply cleanly under release 4.0'):
                    run_scenario.build(scenario, Path(tmp) / 'broken', guidance_ref='4.0', overlay=overlay)

    def test_scenarios_with_their_own_release_cannot_also_take_one(self):
        scenario = next(s for s in run_scenario.load() if s['id'] == 'S18')
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(SystemExit, 'cannot combine with its own install_ref'):
                run_scenario.build(scenario, Path(tmp) / 'fx', guidance_ref='4.0')


@needs_bwrap
class MixedArmsDryRun(unittest.TestCase):
    """The arms the study compares, each built and sandbox-checked in one invocation."""

    def test_tree_notes_none_and_release_arms_build_for_s34_and_s35(self):
        releases = [r for r in ('4.0', '3.0.2') if has_release(r)]
        arms = [arm('tree', scenarios=['S34-brief', 'S35'], runs=[1]),
                arm('notes', guidance='notes', scenarios=['S34-brief', 'S35'], runs=[1]),
                arm('none', agent='claude@claude-sonnet-5-5', guidance='none', scenarios=['S34-brief', 'S35'], runs=[1])]
        arms += [arm('ref-' + r.replace('.', ''), agent='claude@claude-sonnet-5-5', guidance=f'ref:{r}', scenarios=['S34-brief', 'S35'], runs=[1]) for r in releases]
        with tempfile.TemporaryDirectory() as tmp:
            plan_file = Path(tmp) / 'arms.json'
            plan_file.write_text(json.dumps({'seed': 51, 'arms': arms}))
            r = subprocess.run([sys.executable, str(HERE / 'run.py'), '--plan', str(plan_file), '--dry-run', '--out', str(Path(tmp) / 'out')],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(len(re.findall(r'DRY RUN .*built; hidden folders empty', r.stdout)), 2 * len(arms), r.stdout)
            self.assertNotIn('PROBLEM', r.stdout)
            self.assertIn('ALL DONE', r.stdout)
            fx = Path(tmp) / 'out' / 'fx'
            self.assertTrue((fx / 'notes' / 'S34-brief-r1' / 'AGENTS.md').is_file())
            self.assertFalse((fx / 'none' / 'S34-brief-r1' / 'AGENTS.md').exists())
            self.assertTrue((fx / 'tree' / 'S34-brief-r1' / 'AGENTS.md').is_file())
            if '4.0' in releases:
                self.assertTrue((fx / 'ref-40' / 'S35-r1' / '.guidance.json').is_file())
                self.assertTrue((Path(tmp) / 'out' / 'snapshots' / 'old-4.0-agent' / 'AGENTS.md').is_file())
                self.assertFalse((Path(tmp) / 'out' / 'snapshots' / 'old-4.0-agent' / 'maintainer').exists())
            if '3.0.2' in releases:
                self.assertTrue((fx / 'ref-302' / 'S35-r1' / 'check_package.py').is_file())
            self.assertFalse((Path(tmp) / 'out' / run.LOCK_NAME).exists())


if __name__ == '__main__':
    unittest.main()
