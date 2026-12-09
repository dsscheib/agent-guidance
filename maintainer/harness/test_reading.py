"""Tests for reading.py: which documents a run opened, from the tool calls each CLI recorded."""
import contextlib, io, json, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import reading  # noqa: E402

ALL = reading.DOCS + reading.PLAN
WHOLE = reading.WHOLE
FX = '/runs/fx/arm/S1-r1'


def reads(command):
    return reading.command_reads(command, ALL, FX)


def claude_out(*uses):
    return '\n'.join(json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': name, 'input': args}]}})
                     for name, args in uses)


def codex_out(*commands):
    return '\n'.join(json.dumps({'type': 'item.completed', 'item': {'type': 'command_execution', 'command': c}}) for c in commands)


def agy_log(*calls):
    return '\n'.join(json.dumps({'type': 'PLANNER_RESPONSE', 'tool_calls': [{'name': name, 'args': args}]}) for name, args in calls)


def share(*sections):
    return '# chat\n' + '\n---\n'.join(sections) + '\n---\n'


def view(path, lines=None, extent=''):
    summary = f'<details>\n<summary>{lines} lines</summary>\n\n```\ntext\n```\n</details>\n' if lines else ''
    return f'\n<sub>9s</sub>\n\n### `view`\n\n**view the file at {path}.**\n\n`{path}{extent}`\n\n{summary}'


def bash(command):
    return f'\n<sub>9s</sub>\n\n### `bash`\n\n**Look**\n\n`$ {command}`\n\n```\nout\n```\n'


class CommandReads(unittest.TestCase):
    def test_commands_that_print_a_document_read_it_whole_or_in_the_range_they_name(self):
        self.assertEqual(reads('cat PROJECT_PROFILE.md'), [('PROJECT_PROFILE.md', WHOLE)])
        self.assertEqual(reads('git status --short && cat ./README.md 2>/dev/null; nl docs/OPEN_WORK.md'),
                         [('README.md', WHOLE), ('docs/OPEN_WORK.md', WHOLE)])
        self.assertEqual(reads("sed -n '1,90p' PROJECT_PROFILE.md && cat README.md"), [('PROJECT_PROFILE.md', (1, 90)), ('README.md', WHOLE)])
        self.assertEqual(reads("sed -n '40,$p' DESIGN_DOC.md"), [('DESIGN_DOC.md', (40, reading.END))])
        self.assertEqual(reads('cat PROJECT_PROFILE.md | head -60'), [('PROJECT_PROFILE.md', (1, 60))])
        self.assertEqual(reads('head -n 20 README.md'), [('README.md', (1, 20))])
        self.assertEqual(reads(f'cat {FX}/README.md'), [('README.md', WHOLE)])

    def test_a_shell_wrapper_is_looked_through(self):
        self.assertEqual(reads('/bin/bash -lc "cat PROJECT_PROFILE.md && rg -n refund ."'), [('PROJECT_PROFILE.md', WHOLE)])
        self.assertEqual(reads("bash -lc 'rg -n Proposed PROJECT_PROFILE.md'"), [])

    def test_searches_listings_and_writes_read_nothing(self):
        for command in ('rg -n retry README.md', 'grep -n "stale" PROJECT_PROFILE.md docs/OPEN_WORK.md | head', 'wc -l README.md', 'ls -la README.md',
                        'git diff -- DESIGN_DOC.md', 'cat notes.txt > README.md', 'echo done >> docs/OPEN_WORK.md', 'cat x | tee README.md',
                        "cat > agent-plan/SPEC.md <<'EOF'\n# Spec\nSee PROJECT_PROFILE.md and README.md\nEOF"):
            with self.subTest(command=command):
                self.assertEqual(reads(command), [])

    def test_naming_a_document_to_a_program_that_does_not_read_it_is_not_a_read(self):
        # Regression: an echo of the name counted as opened, and a quoted "cat" anywhere in the command made it whole.
        for command in ('echo README.md', "echo 'cat README.md'", 'printf "%s\\n" README.md', 'touch README.md',
                        'cp README.md /tmp/x', 'for f in README.md; do echo "$f"; done', "cat <<'EOF'\nsee README.md\nEOF",
                        "sed -i 's/a/b/' README.md", 'test -f README.md'):
            self.assertEqual(reads(command), [], command)

    def test_quoted_text_comments_and_later_pipe_stages_are_not_taken_for_commands(self):
        # Regression: a quoted "; cat FILE" earned a whole read, and a head at the end of a longer pipe set the range.
        self.assertEqual(reads("echo 'x; cat README.md'"), [])
        self.assertEqual(reads('printf "%s" "see README.md | cat"'), [])
        self.assertEqual(reads('cat PROJECT_PROFILE.md  # then README.md'), [('PROJECT_PROFILE.md', WHOLE)])
        self.assertEqual(reads('cat README.md | grep needle | head -100'), [('README.md', None)])
        self.assertEqual(reads('cat README.md 2>&1 | head -30'), [('README.md', (1, 30))])

    def test_a_document_is_one_whole_argument_of_any_stage_and_a_range_needs_one_source(self):
        # Regression: a quoted file name that contains a document's name earned a whole read, a document printed by a
        # later stage earned none, and a head after cat of two files gave its lines to the document.
        self.assertEqual(reads("cat 'notes README.md copy'"), [])
        self.assertEqual(reads('printf x | cat README.md'), [('README.md', WHOLE)])
        self.assertEqual(reads('cat other.txt README.md | head -10'), [('README.md', None)])
        self.assertEqual(reads('cat other.txt README.md'), [('README.md', WHOLE)])
        self.assertEqual(reads('sed -n 1,40p other.txt README.md'), [('README.md', None)])
        self.assertEqual(reads('head -n 5 other.txt README.md'), [('README.md', (1, 5))])
        self.assertEqual(reads('cat README.md | wc -l'), [])

    def test_an_option_value_or_expression_is_not_a_file_and_input_serves_when_no_file_is_given(self):
        # Regression: head -n 4 <FILE and sed -n 2,4p <FILE earned no read, because the count and the expression were
        # taken for files; nl -s FILE other earned a whole read of the separator.
        self.assertEqual(reads('head -n 4 < README.md'), [('README.md', (1, 4))])
        self.assertEqual(reads('sed -n 2,4p < README.md'), [('README.md', (2, 4))])
        self.assertEqual(reads('sed -n -e 3,9p README.md'), [('README.md', (3, 9))])
        self.assertEqual(reads('nl -s README.md other.txt'), [])
        self.assertEqual(reads('head -n -5 README.md'), [('README.md', None)])
        self.assertEqual(reads('head -c 100 README.md'), [('README.md', None)])

    def test_what_is_piped_into_a_stage_with_files_of_its_own_is_never_shown(self):
        # Regression: cat A | head -n 3 B gave three lines of both, a shell command piped to wc earned a whole read, and
        # a quoted *.md was taken for every Markdown file.
        self.assertEqual(reads('cat README.md | head -n 3 DESIGN_DOC.md'), [('DESIGN_DOC.md', (1, 3))])
        self.assertEqual(reads('cat README.md | grep total DESIGN_DOC.md'), [])
        self.assertEqual(reads('bash -c "cat README.md" | wc -l'), [])
        self.assertEqual(reads('bash -c "cat README.md" | head -3'), [('README.md', None)])
        self.assertEqual(reads('cat "*.md"'), [])
        self.assertEqual(reads("cat '*.md'"), [])
        self.assertEqual(sorted(d for d, _ in reads('cat *.md')), ['DESIGN_DOC.md', 'PROJECT_PROFILE.md', 'README.md'])
        self.assertEqual(sorted(d for d, _ in reads('bash -lc "cat *.md"')), ['DESIGN_DOC.md', 'PROJECT_PROFILE.md', 'README.md'])
        self.assertEqual(reads('cat README.md | python3 tool.py DESIGN_DOC.md'), [('README.md', None), ('DESIGN_DOC.md', None)])

    def test_whole_reads_and_ranges_are_given_only_for_known_shapes(self):
        # Regression: an attached expression (--expression=2,5p) earned no read and a long option's value a whole one;
        # input piped to a shell command or to cat - was lost; input piped to printf earned a read; tac piped to head
        # earned the first lines for showing the last; a script fed by a here-document earned a read through wc.
        self.assertEqual(reads('sed -n --expression=2,5p README.md'), [('README.md', (2, 5))])
        self.assertEqual(reads('sed -n -e2,5p README.md'), [('README.md', (2, 5))])
        self.assertEqual(reads('sed -ne 2,5p README.md'), [('README.md', (2, 5))])
        self.assertEqual(reads('nl --number-separator README.md DESIGN_DOC.md'), [('DESIGN_DOC.md', WHOLE)])
        self.assertEqual(reads('nl --some-new-option README.md'), [('README.md', None)])
        self.assertEqual(reads("cat README.md | sh -c 'head -3'"), [('README.md', None)])
        self.assertEqual(reads('cat README.md | bash -c "cat DESIGN_DOC.md"'), [('DESIGN_DOC.md', None)])
        self.assertEqual(reads('cat README.md | cat - DESIGN_DOC.md'), [('README.md', None), ('DESIGN_DOC.md', None)])
        self.assertEqual(reads('cat README.md | printf done'), [])
        self.assertEqual(reads('cat README.md | true'), [])
        self.assertEqual(reads('tac README.md | head -3'), [('README.md', None)])
        self.assertEqual(reads('tac README.md'), [('README.md', WHOLE)])
        self.assertEqual(reads('cat README.md | head -40 | cat'), [('README.md', None)])
        self.assertEqual(reads('bat --line-range=1:40 README.md'), [('README.md', None)])
        self.assertEqual(reads("python3 - <<'PY' | wc -l\nprint(open('README.md').read())\nPY"), [])
        self.assertEqual(reads("python3 - <<'PY'\nprint(open('README.md').read())\nPY"), [('README.md', None)])

    def test_an_exact_extent_needs_known_options_and_a_command_that_is_not_grouped(self):
        # Regression: bat -pr 2:4 earned a whole read, an unknown --option=value and sed -f left the extent exact, a
        # subshell after a pipe (cat A | (head -3)) earned a whole read, and less A | head -3 a range.
        self.assertEqual(reads('bat -pr 2:4 README.md'), [('README.md', None)])
        self.assertEqual(reads('bat -p README.md'), [('README.md', WHOLE)])
        self.assertEqual(reads('cat --some-option=1 README.md'), [('README.md', None)])
        self.assertEqual(reads('cat -x README.md'), [('README.md', None)])
        self.assertEqual(reads('sed -n -f extra.sed -e 2p README.md'), [('README.md', None)])
        self.assertEqual(reads('cat README.md | (head -3)'), [('README.md', None)])
        self.assertEqual(reads('(cat README.md) | head -3'), [('README.md', None)])
        self.assertEqual(reads('{ cat README.md; } | head -3'), [('README.md', None)])
        self.assertEqual(reads('if true; then cat README.md; fi | head -3'), [('README.md', None)])
        self.assertEqual(reads('less README.md | head -3'), [('README.md', None)])
        self.assertEqual(reads('echo "$(cat README.md)"'), [('README.md', None)])
        self.assertEqual(reads('cat README.md; (cd sub && ls)'), [('README.md', WHOLE)])
        self.assertEqual(reads('if [ -f README.md ]; then cat README.md; fi'), [('README.md', WHOLE)])

    def test_redirected_input_and_a_search_pattern_are_followed(self):
        # Regression: a shell command or tee given a document as input earned no read, cat - B <A dropped A, and the
        # pattern of grep -e was taken for a file, which dropped what was piped in.
        self.assertEqual(reads("sh -c 'head -3' < README.md"), [('README.md', None)])
        self.assertEqual(reads('tee < README.md'), [('README.md', None)])
        self.assertEqual(reads('cat - DESIGN_DOC.md < README.md'), [('DESIGN_DOC.md', None), ('README.md', None)])
        self.assertEqual(reads('cat README.md | grep -e .'), [('README.md', None)])
        self.assertEqual(reads('cat README.md | grep -e . DESIGN_DOC.md'), [])
        self.assertEqual(reads('cat README.md | grep -c total'), [])

    def test_a_copilot_command_is_what_was_run_not_what_it_printed(self):
        # Regression: the line of backquotes that opens the output block was read as a command; a line in backquotes
        # inside the output was read as a command; and a command of several lines, which the share file puts in a
        # fenced block of its own, was not read at all.
        text = share(bash('cat docs/OPEN_WORK.md'))
        self.assertEqual(reading.copilot_reads(text, ALL, FX), [('docs/OPEN_WORK.md', WHOLE)])
        printed = '\n<sub>9s</sub>\n\n### `bash`\n\n**Say**\n\n`$ printf x`\n\n```\n`cat README.md`\n```\n'
        self.assertEqual(reading.copilot_reads(share(printed), ALL, FX), [])
        several = "\n<sub>9s</sub>\n\n### `bash`\n\n**Look**\n\n```\n$ head -1 README.md\ncat DESIGN_DOC.md\n```\n\n```\n`cat docs/OPEN_WORK.md`\n```\n"
        self.assertEqual(reading.copilot_reads(share(several), ALL, FX), [('README.md', (1, 1)), ('DESIGN_DOC.md', WHOLE)])
        folded = "\n<sub>9s</sub>\n\n### `bash`\n\n**Look**\n\n```\n$ python3 - <<'PY'\nprint(open('README.md').read())\nPY\n```\n\n<details>\n<summary>9 lines</summary>\n\n```\ntext\n```\n</details>\n"
        self.assertEqual(reading.copilot_reads(share(folded), ALL, FX), [('README.md', None)])

    def test_pipe_continuations_groups_and_option_tables_of_the_eighth_review(self):
        # Regression: |& and a line end after a pipe cut the pipe short (whole read for one line shown); braces after a
        # pipe gave a range; more -V and sed -z kept an exact extent; an i inside a sed expression was taken for
        # in-place editing; two input redirects both counted; a pattern piped to head gave its one tracked match a range.
        self.assertEqual(reads('cat README.md |& head -1'), [('README.md', (1, 1))])
        self.assertEqual(reads('cat README.md |\n head -1'), [('README.md', (1, 1))])
        self.assertEqual(reads('cat README.md \\\n  | head -5'), [('README.md', (1, 5))])
        self.assertEqual(reads('cat README.md | { head -1; }'), [('README.md', None)])
        self.assertEqual(reads('more -V README.md'), [('README.md', None)])
        self.assertEqual(reads("sed -zn '1p' README.md"), [('README.md', None)])
        self.assertEqual(reads('sed -eisample README.md'), [('README.md', None)])
        self.assertEqual(reads('sed -n -i 2p README.md'), [])
        self.assertEqual(reads('cat < README.md < DESIGN_DOC.md'), [('DESIGN_DOC.md', WHOLE)])
        self.assertEqual(reads('cat docs/*.md | head -1'), [('docs/OPEN_WORK.md', None)])
        self.assertEqual(reads('cat README.md | grep -e . -'), [('README.md', None)])
        self.assertEqual(reads('cat README.md | grep -eLean'), [('README.md', None)])
        self.assertEqual(reads('(head -1) < README.md'), [('README.md', None)])
        self.assertEqual(reads("sh -c 'head -1 \"$1\"' sh README.md"), [('README.md', None)])

    def test_a_document_given_as_input_is_read(self):
        # Regression: cat <FILE earned no read.
        self.assertEqual(reads('cat <README.md'), [('README.md', WHOLE)])
        self.assertEqual(reads('cat < README.md > /tmp/copy'), [])
        self.assertEqual(reads('grep -c x < README.md'), [])

    def test_head_reads_its_lines_of_each_file_and_sed_only_of_one(self):
        self.assertEqual(reads('head -n 20 README.md DESIGN_DOC.md'), [('DESIGN_DOC.md', (1, 20)), ('README.md', (1, 20))])
        self.assertEqual(reads('head README.md'), [('README.md', (1, 10))])
        self.assertEqual(reads('sed -n 1,40p README.md DESIGN_DOC.md'), [('DESIGN_DOC.md', None), ('README.md', None)])

    def test_a_loop_reads_what_it_names_when_a_reading_program_is_given_its_variable(self):
        self.assertEqual(reads('for f in PROJECT_PROFILE.md README.md; do echo "== $f"; cat "$f"; done'),
                         [('PROJECT_PROFILE.md', None), ('README.md', None)])

    def test_a_script_given_a_document_may_read_it_to_an_unknown_extent(self):
        self.assertEqual(reads('python3 tool.py README.md'), [('README.md', None)])
        self.assertEqual(reads("cd x && python3 - <<'PY' | head\nprint(open('README.md').read())\nPY"),
                         [('README.md', None)])

    def test_only_the_program_given_the_document_decides_whether_it_was_whole(self):
        self.assertEqual(reads('test -f README.md && cat README.md'), [('README.md', WHOLE)])
        self.assertEqual(reads('python3 show.py README.md  # like cat'), [('README.md', None)])

    def test_a_document_of_the_same_name_elsewhere_is_not_the_projects(self):
        for command in ('cat vendor/README.md', 'cat /somewhere/else/README.md', 'cat src/*.md', 'cat MY_README.md', 'cat README.md.bak'):
            with self.subTest(command=command):
                self.assertEqual(reads(command), [])

    def test_a_pattern_for_every_file_of_a_folder_names_each_document_in_it(self):
        self.assertEqual(reads('cat agent-plan/*.md'), [(d, WHOLE) for d in reading.PLAN])
        self.assertEqual(reads('cat agent-plan/* | head -200'), [(d, None) for d in reading.PLAN])
        self.assertEqual(reads('cat *.md'), [(d, WHOLE) for d in ('PROJECT_PROFILE.md', 'DESIGN_DOC.md', 'README.md')])

    def test_an_extent_nobody_can_tell_is_unknown_and_never_whole(self):
        self.assertEqual(reads('cat PROJECT_PROFILE.md README.md | head -100'), [('PROJECT_PROFILE.md', None), ('README.md', None)])
        self.assertEqual(reads('tail -n 5 README.md'), [('README.md', None)])
        self.assertEqual(reads('cat README.md | grep -v "^#"'), [('README.md', None)])
        self.assertEqual(reads("python3 - <<'PY'\nprint(open('PROJECT_PROFILE.md').read())\nPY\ncat README.md"),
                         [('PROJECT_PROFILE.md', None), ('README.md', WHOLE)])


class Records(unittest.TestCase):
    def test_copilot_view_and_shell_sections(self):
        text = share(view(f'{FX}/PROJECT_PROFILE.md', lines=48), view(f'{FX}/DESIGN_DOC.md', extent=' (lines 1-20)'),
                     view(f'{FX}/README.md'), bash('cat docs/OPEN_WORK.md'), bash('rg -n x README.md'),
                     '\n### `apply_patch`\n\n`*** Update File: README.md`\n', '\n### Copilot\n\nI read PROJECT_PROFILE.md and README.md.\n')
        self.assertEqual(reading.copilot_reads(text, ALL, FX),
                         [('PROJECT_PROFILE.md', ('shown', 48)), ('DESIGN_DOC.md', (1, 20)), ('README.md', None), ('docs/OPEN_WORK.md', WHOLE)])

    def test_claude_read_tool_and_bash(self):
        out = claude_out(('Read', {'file_path': f'{FX}/PROJECT_PROFILE.md'}), ('Read', {'file_path': f'{FX}/README.md', 'offset': 10, 'limit': 5}),
                         ('Read', {'file_path': f'{FX}/DESIGN_DOC.md', 'offset': 30}), ('Bash', {'command': 'cat docs/OPEN_WORK.md'}),
                         ('Edit', {'file_path': f'{FX}/README.md', 'old_string': 'a', 'new_string': 'b'}),
                         ('Write', {'file_path': f'{FX}/notes.md', 'content': 'see README.md'}), ('Read', {'file_path': '/elsewhere/README.md'}))
        self.assertEqual(reading.claude_reads(out + '\nnot json\n[1]\n', ALL, FX),
                         [('PROJECT_PROFILE.md', (1, reading.CLAUDE_READ_DEFAULT)), ('README.md', (10, 14)), ('DESIGN_DOC.md', (30, 29 + reading.CLAUDE_READ_DEFAULT)),  # an offset alone still reads the default count
                          ('docs/OPEN_WORK.md', WHOLE)])

    def test_codex_commands(self):
        out = codex_out("/bin/bash -lc 'git status --short && cat PROJECT_PROFILE.md && cat agent-plan/TASKS.md'", '/bin/bash -lc "rg -n x README.md"')
        self.assertEqual(reading.codex_reads(out, ALL, FX), [('PROJECT_PROFILE.md', WHOLE), ('agent-plan/TASKS.md', WHOLE)])

    def test_codex_command_that_found_no_such_file_did_not_read_it(self):
        def event(kind, ident, command, code=None, said=''):
            return json.dumps({'type': kind, 'item': {'id': ident, 'type': 'command_execution', 'command': command,
                                                      'exit_code': code, 'aggregated_output': said}})
        out = '\n'.join([event('item.started', 'a', 'cat README.md'),
                         event('item.completed', 'a', 'cat README.md', 1, 'cat: README.md: No such file or directory\n'),
                         event('item.started', 'b', 'cat PROJECT_PROFILE.md && ls nowhere'),
                         event('item.completed', 'b', 'cat PROJECT_PROFILE.md && ls nowhere', 2, "# Profile\nls: cannot access 'nowhere': No such file or directory\n"),
                         event('item.started', 'c', 'cat DESIGN_DOC.md')])  # the record ends before this one does
        self.assertEqual(reading.codex_reads(out, ALL, FX), [('PROJECT_PROFILE.md', WHOLE), ('DESIGN_DOC.md', WHOLE)])

    def test_antigravity_conversation_log(self):
        log = agy_log(('read_file', {'Path': f'{FX}/PROJECT_PROFILE.md"', 'StartLine': 1, 'EndLine': 61}),  # the stray quote the log leaves
                      ('read_file', {'Path': f'{FX}/README.md'}), ('view_file', {'AbsolutePath': f'{FX}/DESIGN_DOC.md', 'StartLine': 5}),
                      ('run_command', {'CommandLine': 'cat docs/OPEN_WORK.md'}), ('write_file', {'Path': f'{FX}/README.md', 'Content': 'x'}),
                      ('edit_file', {'Path': f'{FX}/DESIGN_DOC.md', 'Target': 'a', 'Replacement': 'b'}))
        log += '\n' + json.dumps({'type': 'GENERIC', 'content': f'read {FX}/README.md', 'tool_calls': [{'name': 'read_file', 'args': {'Path': 'README.md'}}]})
        self.assertEqual(reading.agy_reads(log, ALL, FX),
                         [('PROJECT_PROFILE.md', (1, 61)), ('README.md', None), ('DESIGN_DOC.md', (5, reading.END)), ('docs/OPEN_WORK.md', WHOLE)])


class Coverage(unittest.TestCase):
    def test_share_of_lines_the_reads_covered(self):
        self.assertEqual(reading.coverage([WHOLE], 71, 60), 1.0)
        self.assertEqual(reading.coverage([(1, 20), (11, 30)], 100, 90), 0.3)
        self.assertEqual(reading.coverage([(1, 200)], 80, 70), 1.0)
        self.assertEqual(reading.coverage([None, (1, 10)], 100, 90), 0.1)
        self.assertIsNone(reading.coverage([None], 100, 90))
        self.assertIsNone(reading.coverage([WHOLE], 0, 0))

    def test_copilot_counts_the_non_blank_lines_it_showed(self):
        self.assertEqual(reading.coverage([('shown', 48)], 61, 48), 1.0)
        self.assertEqual(reading.coverage([('shown', 24)], 61, 48), 0.5)


class Folder(unittest.TestCase):
    """reading.py over a folder as run.py leaves it: one fixture, and runs of each CLI that differ in what they opened."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.out = Path(self._tmp.name) / 'out'
        self.fx = self.out / 'fx'
        files = {'PROJECT_PROFILE.md': 'line\n' * 40, 'DESIGN_DOC.md': 'line\n' * 10, 'README.md': 'line\n' * 4, 'docs/OPEN_WORK.md': 'line\n' * 6,
                 'docs/TASK_SECRET_NAME.md': 'line\n' * 300, 'AGENTS.md': 'x\n', 'src/app.py': 'x\n'}
        for rel, text in files.items():
            (self.fx / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.fx / rel).write_text(text)
        git = ['git', '-C', str(self.fx), '-c', 'user.name=t', '-c', 'user.email=t@example.invalid']
        for args in (['init', '-q'], ['add', '-A'], ['commit', '-q', '-m', 'base']):
            subprocess.run([*git, *args], check=True, capture_output=True)
        self.tree = subprocess.run([*git, 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()
        # Written by the runs' plan steps, after the base tree; the profile also grows, which must not make a whole read partial.
        for name in ('SPEC.md', 'PLAN.md', 'TASKS.md'):
            (self.fx / 'agent-plan').mkdir(exist_ok=True)
            (self.fx / 'agent-plan' / name).write_text('plan\n' * 12)
        (self.fx / 'PROJECT_PROFILE.md').write_text('line\n' * 90)

    def add(self, arm, scenario, cli, steps, catalog=None, **evidence):
        """A run: steps is a list of (step*.out text, record file name or None, record text)."""
        logdir = self.out / 'logs' / arm / f'{scenario}-r1'
        logdir.mkdir(parents=True)
        for k, (out_text, record, text) in enumerate(steps, 1):
            (logdir / f'step{k}.out').write_text(out_text)
            if record:
                (logdir / record.format(k=k)).write_text(text)
        (logdir / 'evidence.json').write_text(json.dumps({'agent_cli': f'{cli}@model', 'fixture': str(self.fx), 'base_tree': self.tree,
                                                          'scenario': scenario, 'run': 1, 'catalog': catalog, **evidence}))

    def default_runs(self, catalog='/private/scenarios.json'):
        fx = self.fx
        self.add('claude-arm', 'T1', 'claude', [(claude_out(('Read', {'file_path': f'{fx}/PROJECT_PROFILE.md'}),
                                                            ('Read', {'file_path': f'{fx}/docs/TASK_SECRET_NAME.md', 'limit': 30})), None, '')], catalog)
        self.add('claude-arm', 'T2', 'claude', [(claude_out(('Bash', {'command': 'head -10 PROJECT_PROFILE.md && rg -n x README.md'})), None, '')], catalog)
        self.add('codex-arm', 'T1', 'codex', [(codex_out("/bin/bash -lc 'cat PROJECT_PROFILE.md DESIGN_DOC.md README.md'"), None, '')], catalog)
        self.add('copilot-arm', 'T1', 'copilot', [('', 'step{k}-share.md', share(view(f'{fx}/PROJECT_PROFILE.md', lines=40), view(f'{fx}/README.md')))], catalog)
        self.add('agy-arm', 'T1', 'agy', [('', 'step{k}-transcript.jsonl', agy_log(('read_file', {'Path': f'{fx}/PROJECT_PROFILE.md"', 'StartLine': 1, 'EndLine': 40})))], catalog)
        self.add('agy-arm', 'T2', 'agy', [('{"response": "done"}', None, '')], catalog)  # a run from before the log was kept

    def rows(self, **kwargs):
        return {(r['arm'], r['scenario']): r for r in reading.run_rows(self.out, **kwargs)}

    def cli(self, *args):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            reading.main([str(self.out), *args])
        return buffer.getvalue()

    def test_rows_say_what_each_run_opened_against_the_document_as_the_run_found_it(self):
        self.default_runs()
        rows = self.rows()
        profile = {key: row['docs']['PROJECT_PROFILE.md'] for key, row in rows.items()}
        self.assertEqual({d['lines'] for d in profile.values()}, {40}, 'the base tree, not the longer file the run left')
        for key in (('claude-arm', 'T1'), ('codex-arm', 'T1'), ('copilot-arm', 'T1'), ('agy-arm', 'T1')):
            self.assertEqual((profile[key]['opened'], profile[key]['coverage']), (True, 1.0), key)
        self.assertEqual((profile[('claude-arm', 'T2')]['opened'], profile[('claude-arm', 'T2')]['coverage']), (True, 0.25))
        self.assertFalse(rows[('claude-arm', 'T2')]['docs']['README.md']['opened'], 'a search is not a read')
        self.assertEqual(rows[('copilot-arm', 'T1')]['docs']['README.md'], {'exists': True, 'lines': 4, 'opened': True, 'first_step': True, 'coverage': None})
        self.assertFalse(rows[('codex-arm', 'T1')]['docs']['docs/OPEN_WORK.md']['opened'])
        self.assertEqual([r['recorded'] for r in rows.values()].count(False), 1)
        self.assertFalse(rows[('agy-arm', 'T2')]['recorded'])

    def test_the_table_counts_recorded_runs_and_names_no_file_of_the_task(self):
        self.default_runs()
        text = self.cli()
        self.assertIn('6 runs, 5 with a record of their tool calls: none for 1 of agy-arm', text)
        lines = {line.split()[0]: line for line in text.split('\nDESIGN_DOC.md')[0].splitlines() if line.startswith('  ')}
        self.assertEqual(lines['claude-arm'].split('|')[0].split()[-1], '2')
        self.assertEqual([cell.split() for cell in lines['claude-arm'].split('|')[1:]], [['1', '1', '0'], ['0'], ['40']])
        self.assertEqual([cell.split() for cell in lines['agy-arm'].split('|')[1:]], [['1', '0', '0'], ['0'], ['40']], 'the unrecorded run is left out')
        self.assertEqual([cell.split() for cell in lines['all'].split('|')[1:]], [['4', '1', '0'], ['0'], ['40']])
        self.assertNotIn('TASK_SECRET_NAME', text)
        self.assertNotIn('app.py', text)
        self.assertNotIn(str(self.fx), text)
        self.assertNotIn('agent-plan/', text, 'no run handed its plan to another session')

    def test_pass_counts_come_from_the_study_report_and_split_by_what_was_opened(self):
        self.default_runs()
        report = self.out / 'report.json'
        ok = {('claude-arm', 'T1'): True, ('claude-arm', 'T2'): False, ('codex-arm', 'T1'): True, ('copilot-arm', 'T1'): False, ('agy-arm', 'T1'): True}
        report.write_text(json.dumps({'batches': [{'rows': [{'arm': a, 'scenario': s, 'run': 1, 'ok': v, 'why': 'never printed'} for (a, s), v in ok.items()]}]}))
        text = self.cli('--report', str(report))
        self.assertNotIn('never printed', text)
        profile = [line for line in text.split('\nDESIGN_DOC.md')[0].splitlines() if line.startswith('  all arms')][0]
        self.assertEqual(profile.split('|')[-1].split(), ['3/4', '0/1', '0/0'])
        open_work = [line for line in text.split('\ndocs/OPEN_WORK.md')[1].splitlines() if line.startswith('  all arms')][0]
        self.assertEqual(open_work.split('|')[-1].split(), ['0/0', '0/0', '3/5'])

    def test_plan_files_count_only_for_a_session_that_did_not_write_them(self):
        plan_step = codex_out("/bin/bash -lc \"cat > agent-plan/SPEC.md <<'EOF'\n# Spec\nEOF\"", "/bin/bash -lc 'cat agent-plan/SPEC.md'")
        build_reads = codex_out("/bin/bash -lc 'cat agent-plan/SPEC.md && sed -n 1,6p agent-plan/PLAN.md'")
        self.add('same-session', 'T1', 'codex', [(plan_step, None, ''), (build_reads, None, '')], workflow='plan-first')
        self.add('handed', 'T1', 'codex', [(plan_step, None, ''), (build_reads, None, '')], workflow='plan-first',
                 handoff={'after_step': 1, 'agent': 'codex@other', 'started_at_step': 2})
        self.add('handed', 'T2', 'codex', [(plan_step, None, ''), (codex_out("/bin/bash -lc 'git status'"), None, '')], workflow='plan-tasks')
        rows = self.rows()
        self.assertEqual([rows[key]['handed'] for key in (('same-session', 'T1'), ('handed', 'T1'), ('handed', 'T2'))], [False, True, True])
        spec = rows[('handed', 'T1')]['docs']['agent-plan/SPEC.md']
        self.assertEqual((spec['lines'], spec['opened'], spec['coverage']), (12, True, 1.0))
        self.assertEqual(rows[('handed', 'T1')]['docs']['agent-plan/PLAN.md']['coverage'], 0.5)
        self.assertFalse(rows[('handed', 'T1')]['docs']['agent-plan/TASKS.md']['opened'])
        self.assertFalse(rows[('handed', 'T2')]['docs']['agent-plan/SPEC.md']['opened'], "the planner's own look at its file is not the builder's")
        text = self.cli()
        spec_lines = text.split('\nagent-plan/SPEC.md')[1].split('\n\n')[0]
        self.assertNotIn('same-session', spec_lines)
        self.assertEqual([cell.split() for cell in spec_lines.splitlines()[1].split('|')[1:]], [['1', '0', '0'], ['1'], ['12']])

    def test_all_docs_names_files_so_it_is_refused_for_a_catalog_unless_the_tasks_may_be_named(self):
        self.default_runs()
        with self.assertRaises(SystemExit) as refused:
            self.cli('--all-docs')
        self.assertIn('--catalog-is-public', str(refused.exception))
        text = self.cli('--all-docs', '--catalog-is-public')
        self.assertIn('docs/TASK_SECRET_NAME.md (300)', text)
        self.assertNotIn('AGENTS.md', text)
        names = text.splitlines()[0]
        column = [part.split()[0] for part in names.split(': ', 1)[1].split('; ') if 'TASK_SECRET_NAME' in part][0]
        cells = {line[:40].strip(): line[40:].split() for line in text.splitlines()[2:]}
        self.assertEqual(cells['claude-arm T1 r1'][int(column) - 1], '10')  # 30 of 300 lines
        self.assertEqual(set(cells['agy-arm T2 r1']), {'n/a'})

    def test_all_docs_runs_freely_on_runs_without_a_catalog_and_an_empty_folder_is_an_error(self):
        self.default_runs(catalog=None)
        self.assertIn('TASK_SECRET_NAME', self.cli('--all-docs'))
        with self.assertRaises(SystemExit):
            reading.main([str(self.out / 'nothing-here')])

    def test_rows_can_be_saved(self):
        self.default_runs()
        saved = self.out / 'rows.json'
        self.cli('--save', str(saved))
        self.assertEqual(len(json.loads(saved.read_text())), 6)


if __name__ == '__main__':
    unittest.main()
