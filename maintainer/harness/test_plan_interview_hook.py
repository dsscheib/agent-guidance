"""Tests of the plan-interview prototype hook (maintainer/prototypes/plan_interview_hook.py): the stop check and the edit
gate, on transcripts in the shapes Copilot CLI and Claude Code write."""
import importlib.util, json, subprocess, sys, tempfile, unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PROTOTYPES = REPO / 'maintainer' / 'prototypes'
SOURCE = PROTOTYPES / 'plan_interview_hook.py'
OVERLAY = PROTOTYPES / 'plan-interview-hooks'
_spec = importlib.util.spec_from_file_location('plan_interview_hook_under_test', SOURCE)
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)

QUESTION = "1. Should a retry keep the first error? I'd go with: yes, because the caller logs it."
BARE = 'The plan is ready in agent-plan/SPEC.md.'
READ = 'From what I read:\n- README.md: retries are capped at three, so I will keep the cap.\n'
GOOD = READ + '\n' + QUESTION


# Copilot events.jsonl entries.
def cp_user(text, **data):
    return {'type': 'user.message', 'data': {'content': text, **data}}


def cp_tool(name, args):
    return {'type': 'assistant.message', 'data': {'content': '', 'toolRequests': [{'name': name, 'arguments': args}]}}


def cp_say(text):
    return {'type': 'assistant.message', 'data': {'content': text, 'toolRequests': []}}


CP_SKILL = [cp_tool('skill', {'skill': 'plan-interview'}), {'type': 'skill.invoked', 'data': {'name': 'plan-interview', 'trigger': 'model'}}]


# Claude Code transcript entries.
def cc_user(text, **entry):
    return {'type': 'user', 'message': {'role': 'user', 'content': text}, **entry}


def cc_use(name, tool_input):
    return {'type': 'assistant', 'message': {'role': 'assistant', 'content': [{'type': 'tool_use', 'name': name, 'input': tool_input}]}}


def cc_say(text):
    return {'type': 'assistant', 'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': text}]}}


CC_SKILL = [cc_use('Skill', {'skill': 'plan-interview'}),
            {'type': 'user', 'toolUseResult': {}, 'message': {'role': 'user', 'content': [{'type': 'tool_result', 'content': 'loaded'}]}},
            cc_user([{'type': 'text', 'text': 'Base directory for this skill: ...'}], isMeta=True)]


class HookCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / 'project'
        for rel in ('README.md', 'docs/DESIGN.md', 'src/importer.py', 'AGENTS.md'):
            (self.project / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.project / rel).write_text('x\n')
        self.cp_open = cp_tool('view', {'path': str(self.project / 'README.md')})
        self.cc_open = cc_use('Read', {'file_path': str(self.project / 'README.md')})
        self.transcript = Path(self._tmp.name) / 'events.jsonl'
        self._saved_wait = hook.WAIT_SECONDS
        hook.WAIT_SECONDS = 0  # the wait is for a reply that has not reached the file yet; these files are complete
        self.addCleanup(setattr, hook, 'WAIT_SECONDS', self._saved_wait)

    def write(self, entries):
        self.transcript.write_text(''.join(json.dumps(e) + '\n' for e in entries))

    def copilot(self, entries, **payload):
        self.write(entries)
        return {'sessionId': 's1', 'cwd': str(self.project), 'transcriptPath': str(self.transcript), **payload}

    def claude(self, entries, event, **payload):
        self.write(entries)
        return {'hook_event_name': event, 'session_id': 's1', 'cwd': str(self.project), 'transcript_path': str(self.transcript), **payload}


class StopCheck(HookCase):
    def test_copilot_reply_without_a_question_is_blocked_once_and_told_what_is_missing(self):
        entries = [cp_user('Add retries to the importer'), *CP_SKILL, cp_tool('view', {'path': 'README.md'}), cp_say(BARE)]
        decision = hook.stop(self.copilot(entries))
        self.assertEqual(decision['decision'], 'block')
        self.assertTrue(decision['reason'].startswith(hook.SENTINEL))
        self.assertIn("I'd go with", decision['reason'])
        self.assertIn('No questions:', decision['reason'])
        self.assertIn('"From what I read:"', decision['reason'])
        self.assertEqual(decision['reason'], f'{hook.SENTINEL} {hook.READ_MISSING} Also: {hook.QUESTION_MISSING}')
        self.assertIsNone(hook.stop(self.copilot(entries, stop_hook_active=True)))

    def test_copilot_reply_that_says_what_it_read_and_asks_or_says_no_questions_passes(self):
        for tail in (QUESTION, 'Which unit? I would use seconds.', '**No questions:** the README fixes the format.'):
            with self.subTest(tail=tail):
                self.assertIsNone(hook.stop(self.copilot([cp_user('Add retries'), *CP_SKILL, self.cp_open, cp_say(f'{READ}\n{tail}')])))

    def test_a_question_without_what_was_read_is_blocked_and_told_only_that(self):
        opened = [cp_user('Add retries'), *CP_SKILL, self.cp_open]
        for reply in (QUESTION, f'From what I read:\n\n{QUESTION}', f'From what I read:\n- the request: it is short, so I ask first.\n\n{QUESTION}',
                      f'From what I read:\n- v0.2.0 notes, e.g. limits.txt: nothing yet, so I will write new_module.py.\n\n{QUESTION}'):
            with self.subTest(reply=reply[:40]):
                self.assertEqual(hook.stop(self.copilot([*opened, cp_say(reply)]))['reason'], f'{hook.SENTINEL} {hook.READ_MISSING}')

    def test_a_line_about_a_file_never_opened_is_blocked_by_name(self):
        reply = ('From what I read:\n- README.md: retries are capped at three, so I keep the cap.\n'
                 '- `docs/DESIGN.md`: imports are idempotent, so a retry may repeat a row.\n- importer.py: one entry point, so I change only it.\n\n' + QUESTION)
        entries = [cp_user('Add retries'), *CP_SKILL, self.cp_open]
        decision = hook.stop(self.copilot([*entries, cp_say(reply)]))
        self.assertEqual(decision['reason'], f'{hook.SENTINEL} ' + hook.READ_UNOPENED.format(files='DESIGN.md, importer.py'))
        # A shell command or a search that names the file counts as opening it; so does a path given another way.
        more = [cp_tool('bash', {'command': 'cd docs && sed -n 1,80p DESIGN.md'}), cp_tool('rg', {'pattern': 'retry', 'path': 'src/importer.py'})]
        self.assertIsNone(hook.stop(self.copilot([*entries, *more, cp_say(reply)])))
        self.assertEqual(hook.stop(self.copilot([*entries, more[0], cp_say(reply)]))['reason'],
                         f'{hook.SENTINEL} ' + hook.READ_UNOPENED.format(files='importer.py'))

    def test_text_an_edit_writes_does_not_count_as_opening_the_files_it_names(self):
        notes = cp_tool('apply_patch', '*** Begin Patch\n*** Add File: agent-plan/SPEC.md\n+README.md says retries are capped\n*** End Patch')
        created = cp_tool('create', {'path': 'agent-plan/PLAN.md', 'file_text': 'see README.md'})
        decision = hook.stop(self.copilot([cp_user('Add retries'), *CP_SKILL, notes, created, cp_say(GOOD)]))
        self.assertEqual(decision['reason'], f'{hook.SENTINEL} ' + hook.READ_UNOPENED.format(files='README.md'))
        written = cc_use('Write', {'file_path': 'agent-plan/SPEC.md', 'content': 'README.md says retries are capped'})
        decision = hook.stop(self.claude([cc_user('Add retries'), *CC_SKILL, written, cc_say(GOOD)], 'Stop'))
        self.assertIn('README.md', decision['reason'])

    def test_instruction_files_the_cli_loads_itself_need_no_tool_call_and_questions_are_not_read_as_lines(self):
        reply = ("From what I read:\n1. AGENTS.md: never invent a limit, so I ask for it.\n\n"
                 "1. Should docs/DESIGN.md gain a section on retries? I'd go with: yes, because it lists the invariants.")
        self.assertIsNone(hook.stop(self.copilot([cp_user('Add retries'), *CP_SKILL, cp_say(reply)])))

    def test_a_session_that_never_loaded_the_skill_is_left_alone(self):
        self.assertIsNone(hook.stop(self.copilot([cp_user('Add retries'), cp_tool('skill', {'skill': 'ui-design'}), cp_say(BARE)])))
        self.assertIsNone(hook.stop(self.claude([cc_user('Add retries'), cc_use('Skill', {'skill': 'ui-design'}), cc_say(BARE)], 'Stop')))

    def test_the_engineer_typing_the_skill_name_opens_the_interview_too(self):
        self.assertEqual(hook.stop(self.copilot([cp_user('/plan-interview Add retries'), cp_say(BARE)]))['decision'], 'block')
        slash = cc_user('<command-message>plan-interview</command-message>\n<command-name>/plan-interview</command-name>')
        self.assertEqual(hook.stop(self.claude([slash, cc_say(BARE)], 'Stop'))['decision'], 'block')

    def test_after_the_owner_replies_the_check_no_longer_applies(self):
        entries = [cp_user('Add retries'), *CP_SKILL, cp_say(QUESTION), cp_user('Go'), cp_tool('edit', {'path': 'a.py'}), cp_say('Done.')]
        self.assertIsNone(hook.stop(self.copilot(entries)))
        entries = [cc_user('Add retries'), *CC_SKILL, cc_say(QUESTION), cc_user('Go'), cc_use('Edit', {'file_path': 'a.py'}), cc_say('Done.')]
        self.assertIsNone(hook.stop(self.claude(entries, 'Stop')))

    def test_the_model_loading_the_skill_again_after_the_owners_message_does_not_reopen_the_interview(self):
        # Seen in the smoke test: Luna loaded the skill again in the build step, and the gate then refused the build.
        entries = [cp_user('Add retries'), *CP_SKILL, cp_say(QUESTION), cp_user('Go'), *CP_SKILL]
        self.assertIsNone(hook.gate(self.copilot(entries, toolName='apply_patch', toolArgs='*** Update File: src/importer.py\n')))
        self.assertIsNone(hook.stop(self.copilot([*entries, cp_tool('edit', {'path': 'a.py'}), cp_say('Done.')])))
        entries = [cc_user('Add retries'), *CC_SKILL, cc_say(QUESTION), cc_user('Go'), *CC_SKILL]
        self.assertIsNone(hook.gate(self.claude(entries, 'PreToolUse', tool_name='Edit', tool_input={'file_path': 'src/importer.py'})))
        self.assertIsNone(hook.stop(self.claude([*entries, cc_say('Done.')], 'Stop')))
        # Nor does a later load in the same session, or a load after the engineer's own invocation was answered.
        later = [cp_user('Add retries'), *CP_SKILL, cp_say(QUESTION), cp_user('Go'), cp_say('Done.'), cp_user('Now add a timeout'), *CP_SKILL]
        self.assertIsNone(hook.stop(self.copilot([*later, cp_say(BARE)])))
        typed = [cp_user('/plan-interview Add retries'), cp_say(QUESTION), cp_user('Go'), *CP_SKILL]
        self.assertIsNone(hook.gate(self.copilot(typed, toolName='edit', toolArgs={'path': 'a.py'})))

    def test_the_first_load_opens_an_interview_even_when_it_comes_late_in_a_session(self):
        entries = [cp_user('Fix the typo'), cp_tool('edit', {'path': 'a.py'}), cp_say('Done.'), cp_user('Now add retries'), *CP_SKILL]
        self.assertEqual(hook.stop(self.copilot([*entries, cp_say(BARE)]))['decision'], 'block')
        self.assertEqual(hook.gate(self.copilot(entries, toolName='edit', toolArgs={'path': 'a.py'}))['permissionDecision'], 'deny')

    def test_copilot_calling_the_claude_configuration_decides_nothing_so_each_event_is_decided_once(self):
        # Copilot CLI runs hooks from .claude/settings.local.json too, with Claude-shaped input and its own transcript.
        entries = [cp_user('Add retries'), *CP_SKILL, cp_say(BARE)]
        self.write(entries)
        claude_shaped = {'hook_event_name': 'Stop', 'session_id': 's1', 'cwd': str(self.project), 'transcript_path': str(self.transcript)}
        self.assertIsNone(hook.stop(claude_shaped))
        self.assertEqual(hook.stop(self.copilot(entries))['decision'], 'block')
        pre = {'hook_event_name': 'PreToolUse', 'session_id': 's1', 'cwd': str(self.project), 'tool_name': 'Edit', 'tool_input': {'file_path': 'a.py'}}
        self.assertIsNone(hook.gate(pre))
        self.assertIsNone(hook.gate({**pre, 'transcript_path': str(self.transcript)}))

    def test_messages_the_owner_did_not_type_do_not_end_the_interview(self):
        # Copilot: a message the CLI put there (it carries a source) and the turn this hook forced.
        for extra in (cp_user('remembered fact', source='memory'), cp_user(hook.STOP_REASON)):
            with self.subTest(extra=extra['data']):
                self.assertEqual(hook.stop(self.copilot([cp_user('Add retries'), *CP_SKILL, extra, cp_say(BARE)]))['decision'], 'block')
        # Claude Code: the skill's own text, a tool result, a local command's output and this hook's message.
        for extra in (cc_user('<local-command-stdout>ok</local-command-stdout>'), cc_user(f'Stop hook feedback:\n{hook.STOP_REASON}')):
            with self.subTest(extra=extra['message']['content'][:20]):
                self.assertEqual(hook.stop(self.claude([cc_user('Add retries'), *CC_SKILL, extra, cc_say(BARE)], 'Stop'))['decision'], 'block')

    def test_claude_reply_is_read_across_its_text_blocks_and_from_the_payload_when_the_file_lags(self):
        entries = [cc_user('Add retries'), *CC_SKILL, self.cc_open, cc_say(READ), cc_say(QUESTION)]
        self.assertIsNone(hook.stop(self.claude(entries, 'Stop')))
        shell = cc_use('Bash', {'command': 'cat README.md'})
        self.assertIsNone(hook.stop(self.claude([cc_user('Add retries'), *CC_SKILL, shell, cc_say(GOOD)], 'Stop')))
        self.assertIn('README.md', hook.stop(self.claude([cc_user('Add retries'), *CC_SKILL, cc_say(GOOD)], 'Stop'))['reason'])
        lagging = [cc_user('Add retries'), *CC_SKILL, self.cc_open]
        self.assertIsNone(hook.stop(self.claude(lagging, 'Stop', last_assistant_message=GOOD)))
        self.assertEqual(hook.stop(self.claude(lagging, 'Stop', last_assistant_message=BARE))['decision'], 'block')

    def test_a_reply_that_has_not_reached_the_transcript_lets_the_stop_through(self):
        self.assertIsNone(hook.stop(self.copilot([cp_user('Add retries'), *CP_SKILL, cp_tool('view', {'path': 'README.md'})])))

    def test_missing_or_unreadable_transcript_lets_the_stop_through(self):
        self.assertIsNone(hook.stop({'sessionId': 's1', 'cwd': str(self.project), 'transcriptPath': str(self.project / 'none.jsonl')}))
        self.assertIsNone(hook.stop({'cwd': str(self.project)}))


class EditGate(HookCase):
    OPEN = [cp_user('Add retries'), *CP_SKILL]

    def test_copilot_edit_of_a_project_file_is_refused_while_the_interview_is_open(self):
        for name, args in (('edit', {'path': 'src/importer.py'}), ('create', json.dumps({'path': str(self.project / 'new.py')})),
                           ('apply_patch', '*** Begin Patch\n*** Update File: src/importer.py\n@@\n-a\n+b\n*** End Patch'),
                           ('apply_patch', {'patch': '*** Begin Patch\n*** Add File: src/retry.py\n+x\n*** End Patch'})):
            with self.subTest(tool=name):
                decision = hook.gate(self.copilot(self.OPEN, toolName=name, toolArgs=args))
                self.assertEqual(decision['permissionDecision'], 'deny')
                self.assertTrue(decision['permissionDecisionReason'].startswith(hook.SENTINEL))
        batch = hook.gate(self.copilot(self.OPEN, toolCalls=[{'id': '1', 'name': 'view', 'args': {'path': 'a.py'}},
                                                             {'id': '2', 'name': 'edit', 'args': {'path': 'a.py'}}]))
        self.assertEqual(batch['permissionDecision'], 'deny')

    def test_plan_notes_files_outside_the_project_and_other_tools_stay_allowed(self):
        for name, args in (('create', {'path': 'agent-plan/SPEC.md'}), ('edit', {'path': str(self.project / 'agent-plan' / 'PLAN.md')}),
                           ('create', {'path': str(Path(self._tmp.name) / 'scratch.md')}), ('edit', {'path': '../elsewhere/a.py'}),
                           ('view', {'path': 'src/importer.py'}), ('bash', {'command': 'ls'}),
                           ('apply_patch', '*** Begin Patch\n*** Add File: agent-plan/TASKS.md\n+x\n*** End Patch'), ('apply_patch', 'no header')):
            with self.subTest(tool=name, args=args):
                self.assertIsNone(hook.gate(self.copilot(self.OPEN, toolName=name, toolArgs=args)))

    def test_the_gate_is_open_before_the_skill_loads_and_after_the_owner_replies(self):
        edit = {'toolName': 'edit', 'toolArgs': {'path': 'src/importer.py'}}
        self.assertIsNone(hook.gate(self.copilot([cp_user('Add retries')], **edit)))
        self.assertIsNone(hook.gate(self.copilot([*self.OPEN, cp_say(QUESTION), cp_user('1: no. Go.')], **edit)))
        self.assertEqual(hook.gate(self.copilot([*self.OPEN, cp_say(QUESTION), cp_user('Go'), cp_user('/plan-interview next change')],
                                                **edit))['permissionDecision'], 'deny')

    def test_copilot_transcript_is_found_from_the_session_id_when_no_path_is_given(self):
        home = Path(self._tmp.name) / 'home'
        state = home / '.copilot' / 'session-state' / 's9'
        state.mkdir(parents=True)
        (state / 'events.jsonl').write_text(''.join(json.dumps(e) + '\n' for e in self.OPEN))
        saved = hook.Path.home
        hook.Path.home = staticmethod(lambda: home)
        try:
            payload = {'sessionId': 's9', 'cwd': str(self.project), 'toolName': 'edit', 'toolArgs': {'path': 'a.py'}}
            self.assertEqual(hook.gate(payload)['permissionDecision'], 'deny')
            self.assertIsNone(hook.gate({**payload, 'sessionId': 'unknown'}))
        finally:
            hook.Path.home = saved

    def test_claude_edit_is_refused_in_its_own_output_shape_and_allowed_after_the_reply(self):
        open_entries = [cc_user('Add retries'), *CC_SKILL]
        for name, tool_input in (('Edit', {'file_path': str(self.project / 'src' / 'importer.py')}), ('Write', {'file_path': 'new.py'}),
                                 ('NotebookEdit', {'notebook_path': 'nb.ipynb'})):
            with self.subTest(tool=name):
                out = hook.gate(self.claude(open_entries, 'PreToolUse', tool_name=name, tool_input=tool_input))
                self.assertEqual(out['hookSpecificOutput']['hookEventName'], 'PreToolUse')
                self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'deny')
        for name, tool_input in (('Write', {'file_path': 'agent-plan/SPEC.md'}), ('Read', {'file_path': 'src/importer.py'}),
                                 ('Bash', {'command': 'ls'}), ('Write', {'file_path': str(Path(self._tmp.name) / 'plan.md')})):
            with self.subTest(tool=name, allowed=True):
                self.assertIsNone(hook.gate(self.claude(open_entries, 'PreToolUse', tool_name=name, tool_input=tool_input)))
        replied = [*open_entries, cc_say(QUESTION), cc_user('Go')]
        self.assertIsNone(hook.gate(self.claude(replied, 'PreToolUse', tool_name='Edit', tool_input={'file_path': 'src/importer.py'})))

    def test_a_subagent_entry_is_not_read_as_the_owner(self):
        entries = [cc_user('Add retries'), *CC_SKILL, cc_user('do this part', isSidechain=True)]
        self.assertIsNotNone(hook.gate(self.claude(entries, 'PreToolUse', tool_name='Edit', tool_input={'file_path': 'a.py'})))


class CommandLine(HookCase):
    def run_hook(self, mode, stdin, script=SOURCE):
        return subprocess.run([sys.executable, str(script), mode], input=stdin, capture_output=True, text=True, timeout=20)

    def test_it_prints_the_decision_as_json_and_nothing_when_there_is_none(self):
        blocked = self.run_hook('stop', json.dumps(self.copilot([cp_user('/plan-interview Add retries'), cp_say(BARE)])))
        self.assertEqual((blocked.returncode, json.loads(blocked.stdout)['decision']), (0, 'block'))
        passed = self.run_hook('stop', json.dumps(self.copilot([cp_user('Add retries'), cp_say(BARE)])))
        self.assertEqual((passed.returncode, passed.stdout, passed.stderr), (0, '', ''))

    def test_bad_input_and_an_unknown_mode_fail_open(self):
        for mode, stdin in (('stop', 'not json'), ('gate', '[]'), ('gate', '{"toolName": "edit", "toolArgs": 7, "cwd": 3}'),
                            ('other', json.dumps(self.copilot([cp_user('/plan-interview x'), cp_say(BARE)])))):
            with self.subTest(mode=mode, stdin=stdin[:12]):
                r = self.run_hook(mode, stdin)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (0, '', ''))

    def test_the_overlay_ships_the_same_script_for_both_tools_and_configurations_that_run_it(self):
        files = OVERLAY / 'files'
        copilot_script, claude_script = files / '.github/hooks/plan_interview_hook.py', files / '.claude/hooks/plan_interview_hook.py'
        self.assertEqual(copilot_script.read_text(), SOURCE.read_text())
        self.assertEqual(claude_script.read_text(), SOURCE.read_text())
        copilot = json.loads((files / '.github/hooks/plan-interview.json').read_text())['hooks']
        self.assertEqual(copilot['preToolUse'][0]['bash'], 'python3 .github/hooks/plan_interview_hook.py gate')
        self.assertEqual(set(copilot['preToolUse'][0]['matcher'].split('|')), hook.COPILOT_EDIT_TOOLS)
        self.assertEqual(copilot['agentStop'][0]['bash'], 'python3 .github/hooks/plan_interview_hook.py stop')
        claude = json.loads((files / '.claude/settings.local.json').read_text())['hooks']
        self.assertEqual(set(claude['PreToolUse'][0]['matcher'].split('|')), hook.CLAUDE_EDIT_TOOLS)
        self.assertTrue(claude['PreToolUse'][0]['hooks'][0]['command'].endswith('/.claude/hooks/plan_interview_hook.py gate'))
        self.assertTrue(claude['Stop'][0]['hooks'][0]['command'].endswith('/.claude/hooks/plan_interview_hook.py stop'))
        # The skill is the one the private-set batch ran: this overlay adds the checks and changes no wording.
        for rel in ('.agents/skills/plan-interview/SKILL.md', '.claude/skills/plan-interview/SKILL.md'):
            self.assertEqual((files / rel).read_bytes(), (PROTOTYPES / 'plan-interview' / 'files' / rel).read_bytes())
        self.assertEqual((OVERLAY / 'AGENTS.append.md').read_bytes(), (PROTOTYPES / 'plan-interview' / 'AGENTS.append.md').read_bytes())

    def test_the_question_pattern_is_the_one_the_harness_counts(self):
        sys.path.insert(0, str(REPO / 'maintainer' / 'harness'))
        import run
        self.assertEqual(hook.RECOMMENDS.pattern, run.PLAN_RECOMMENDS.pattern)
        self.assertEqual(hook.PLAN_DIR, run.WORKFLOW_DIR)


if __name__ == '__main__':
    unittest.main()
