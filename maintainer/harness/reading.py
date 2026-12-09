#!/usr/bin/env python3
"""Which documents each run opened, and how much of each, from the tool calls the CLIs recorded.

Usage: reading.py OUT [--report REPORT.json] [--save ROWS.json] [--all-docs [--catalog-is-public]]

OUT is a folder run.py wrote. For every run with a record of its tool calls, the documents are the four the package
routes an agent to (PROJECT_PROFILE.md, DESIGN_DOC.md, README.md, docs/OPEN_WORK.md) and the three plan files of a plan
workflow. The plan files are counted only where a session that did not write them had to read them (a handoff to another
agent, or a workflow or run with a new session per step), and only from that session's first step on. A document counts
as opened when a tool call read it: a file view, or a shell command that gives it to a program that prints files (cat,
nl, sed -n, head and the like) or to a script. A search, a listing, an echo, a write and an edit do not count, whatever
they quote. How much was read is the share of the
document's lines the reads covered, against the document as the run found it (the fixture's base tree; a plan file as it
stands at the end of the run), and "whole" means at least 95 percent.

--report takes the JSON of study_report.py --json for the same folder and adds, per document, how many runs passed among
those that opened it whole, opened it in part or to an unknown extent, and did not open it.

The default output is counts under those seven fixed names, and nothing else of a fixture: it is safe on runs of a
private task set. --all-docs instead lists every .md and .txt file of each run's base tree by name, one line per run, so
it is refused on runs that name a catalog unless --catalog-is-public says the tasks may be named.

Where the record comes from: Copilot's share file (step<k>-share.md), Claude Code's and Codex's stream output
(step<k>.out), Antigravity's conversation log (step<k>-transcript.jsonl, kept since DOC-187). A run without one is left
out and counted as such.

Limits. This classifies recorded tool calls by their text; it does not see what reached the model, so it can count a
read that did not happen and miss one that did. Opened is not used: a run that opened a document whole may still decide
against it. A document reached through xargs or find -exec, or by a relative path from another folder, is missed. A
script given a document's name counts as reading it, to an unknown extent. Only Codex's record says a file was missing;
for the other tools a call counts whether or not it succeeded.
Copilot's view reports how many non-blank lines it returned, which is compared with the document's non-blank lines.
Claude Code's Read without a limit is taken as 2000 lines from its offset. The share is of lines, not of what matters in them.

Known faults, left unfixed (found by the ninth review, DOC-197). The saved runs were not searched for these forms.
- Copilot's share file is split at every line of three dashes, also inside a fenced block. Printed output after such a
  line can then count as a call, the rest of a command of several lines after such a line is dropped, and a view's
  range can be taken from what the view printed.
- A comment between a pipe and the next line cuts the pipe short (a whole read where one line was shown). A file name
  in double quotes that is split over a backslash and a line end is not recognized.
- Input redirects written without a space between them (cat <A<B) and a here-string after a file redirect credit the
  wrong document.
- In a brace group fed by a pipe, only the first command is taken to read the input (cat A | { :; head -1; } counts no
  read).
- A search program's - among named files is dropped, and ripgrep's -L is taken for grep's option that prints no lines.
  A search that names a document (grep -m1 . A) is not a read by the rule above, though it prints lines of it.
- An option that changes what is printed or which lines come out keeps an exact range (sed --debug -n 2p A;
  cat -s A | sed -n 5p).
- A file pattern that matches a document at the top of the tree (READM?.md) is not followed.
The list is not complete. The tenth review added two: cat A &>/dev/null counts as a whole read though nothing is shown,
and cat /dev/stdin < A counts no read though A is printed.
"""
import argparse, collections, json, os, re, statistics, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run  # noqa: E402

DOCS = ['PROJECT_PROFILE.md', 'DESIGN_DOC.md', 'README.md', 'docs/OPEN_WORK.md']
PLAN = [f'{run.WORKFLOW_DIR}/{name}' for name in ('SPEC.md', 'PLAN.md', 'TASKS.md')]
WHOLE_SHARE = 0.95
END = 10 ** 9
WHOLE = (1, END)
CLAUDE_READ_DEFAULT = 2000
READ_PROGRAMS = {'cat', 'nl', 'bat', 'less', 'more', 'tac', 'head', 'tail', 'sed', 'awk'}  # print the files they are given
WHOLE_PROGRAMS = {'cat', 'nl', 'bat', 'less', 'more', 'tac'}  # print all of each file
NO_READ_PROGRAMS = {'rg', 'grep', 'egrep', 'fgrep', 'ag', 'wc', 'ls', 'find', 'test', '[', '[[', 'stat', 'file', 'diff', 'echo',
                    'printf', 'touch', 'mkdir', 'rm', 'mv', 'cp', 'chmod', 'cd', 'export', 'sha256sum', 'md5sum', 'du', 'realpath',
                    'apply_patch', 'patch', 'tee', 'true', 'false', ':', 'pwd', 'date', 'sleep', 'basename', 'dirname', 'which',
                    'whoami', 'uname'}
GIT_NO_READ = {'grep', 'status', 'diff', 'log', 'add', 'commit', 'ls-files', 'apply', 'mv', 'rm'}
SHELLS = {'sh', 'bash', 'zsh', 'dash'}
SEARCH_PROGRAMS = {'rg', 'grep', 'egrep', 'fgrep', 'ag'}
VALUE_OPTIONS = {  # options whose value is the next argument (or the rest of the word), per program that prints files
    'head': {'-n', '-c', '--lines', '--bytes'},
    'tail': {'-n', '-c', '-s', '--lines', '--bytes', '--sleep-interval', '--pid', '--max-unchanged-stats'},
    'nl': {'-b', '-d', '-f', '-h', '-i', '-l', '-n', '-s', '-v', '-w', '--body-numbering', '--section-delimiter', '--footer-numbering',
           '--header-numbering', '--line-increment', '--join-blank-lines', '--number-format', '--number-separator',
           '--starting-line-number', '--number-width'},
    'tac': {'-s', '--separator'},
    'sed': {'-e', '-f', '-l', '--expression', '--file', '--line-length'},
    'awk': {'-F', '-v', '-f', '-e', '--field-separator', '--assign', '--file', '--source'},
    'bat': {'-l', '--language', '-r', '--line-range', '-H', '--highlight-line', '--style', '--theme', '--paging', '--wrap', '--tabs',
            '--color', '--decorations', '--file-name', '-m', '--map-syntax', '--terminal-width', '--italic-text', '--pager'},
    'less': {'-b', '-h', '-j', '-k', '-o', '-O', '-p', '-P', '-t', '-T', '-x', '-y', '-z', '-#'},
    'more': {'-n', '--lines'},
}
FLAG_LETTERS = {'cat': 'AbeEnstTuv', 'nl': 'p', 'tac': 'br', 'bat': 'pnAuP', 'sed': 'nErsu', 'head': 'qv', 'tail': 'fFqvr',
                'less': 'NSRFXrnsiIgGqQwWaAMmuUJLeEfKcC~', 'more': 'dlfpcsu'}  # short options with no value, per program
SEARCH_VALUE_OPTIONS = {'-e', '-f', '-m', '-A', '-B', '-C', '-d', '-D', '-g', '-t', '-T', '-j', '--regexp', '--file', '--max-count',
                        '--after-context', '--before-context', '--context', '--include', '--exclude', '--exclude-dir', '--glob',
                        '--type', '--type-not'}
LONG_FLAGS = {'--number', '--number-nonblank', '--squeeze-blank', '--show-all', '--show-ends', '--show-tabs', '--show-nonprinting',
              '--quiet', '--silent', '--verbose', '--regexp-extended', '--posix', '--debug',
              '--separate', '--unbuffered', '--sandbox', '--plain', '--before', '--regex', '--no-renumber'}  # long options with no value
QUOTED_STAR = '\ue000'  # stands for a * inside quotes, which names no files
KEYWORDS = {'do', 'then', 'else', 'if', 'elif', 'while', 'until', 'time', '!', '{'}
SED_RANGE = re.compile(r'(\d+)(?:,(\d+|\$))?p')
MISSING = "['\"\u2018\u2019]?: No such file or directory"
CLOSERS = {'fi', 'done', 'esac', '}'}
SUBSTITUTION = re.compile(r'\$\(([^()]*)\)|`([^`]*)`')
HEREDOC = re.compile(r"^(?P<line>[^\n]*<<-?\s*(?P<quote>['\"]?)(?P<tag>\w+)(?P=quote)[^\n]*)\n(?P<body>.*?)\n[ \t]*(?P=tag)[ \t]*$", re.MULTILINE | re.DOTALL)


def names(doc, text, fixture='', whole=False):
    """Whether text names the document: by its path from the project root, as ./path, by its full path in the fixture, or
    by a pattern for every file, or every file of its kind, in its folder (agent-plan/*, *.md). With whole, the text must
    be that name and nothing else, as one argument of a command is."""
    root = f'(?:\\./|{re.escape(str(fixture).rstrip("/"))}/)?' if fixture else r'(?:\./)?'
    folder, _, name = doc.rpartition('/')
    suffix = re.escape(Path(name).suffix)
    every = re.escape(folder + '/' if folder else '') + r'\*(?:' + suffix + ')?'
    path = root + '(?:' + re.escape(doc) + '|' + every + ')'
    if whole:
        return re.fullmatch(path, text) is not None
    return re.search(r'(?:^|[\s"\'=(`])' + path + r'(?![\w.*-])', text) is not None


def shell_commands(text, notes=None):
    """A shell line as commands, each a list of pipeline stages, each (words, redirects). Quotes and backslashes are
    respected and removed, comments dropped; a redirect is (operator, target) with operator '<', '>' or '<<'. A * inside
    quotes becomes QUOTED_STAR, since it names no files. Commands inside parentheses or backquotes are returned like any
    others; notes, when given, gets one flag per command: whether it stands inside them or is piped into them, so that
    what it prints may be cut down before it reaches the caller."""
    commands, stages, words, redirects = [], [], [], []
    word, quoted, i, n = [], False, 0, len(text)
    depth, cut = 0, False  # inside ( ) or ` `; piped into a group

    def end_word():
        nonlocal word, quoted
        if word or quoted:
            words.append(''.join(word))
        word, quoted = [], False

    def end_stage():
        nonlocal words, redirects
        end_word()
        if words or redirects:
            stages.append((words, redirects))
        words, redirects = [], []

    def end_command():
        nonlocal stages, cut
        end_stage()
        if stages:
            commands.append(stages)
            if notes is not None:
                notes.append(depth > 0 or cut)
        stages, cut = [], False

    pending = None  # a redirect operator waiting for its target
    while i < n:
        c = text[i]
        if c == '\\' and text.startswith('\n', i + 1):
            i += 2; continue  # the line goes on
        if c == '\\' and i + 1 < n:
            word.append(QUOTED_STAR if text[i + 1] == '*' else text[i + 1]); i += 2; continue
        if c == "'":
            close = text.find("'", i + 1)
            close = n if close < 0 else close
            word.append(text[i + 1:close].replace('*', QUOTED_STAR)); quoted = True; i = close + 1; continue
        if c == '"':
            i += 1
            while i < n and text[i] != '"':
                if text[i] == '\\' and i + 1 < n:
                    i += 1
                word.append(QUOTED_STAR if text[i] == '*' else text[i]); i += 1
            quoted = True; i += 1; continue
        if c == '#' and not word and not quoted:
            while i < n and text[i] != '\n':
                i += 1
            continue
        if c in ' \t':
            had = bool(word or quoted)
            if pending and had:
                redirects.append((pending, ''.join(word))); word, quoted, pending = [], False, None
            else:
                end_word()
            i += 1; continue
        if c in '<>':
            if word and ''.join(word).isdigit() and not quoted:
                fd, word = ''.join(word), []  # 2> is not the output the agent reads
            else:
                fd = ''
                end_word()
            if c == '<':
                op = '<<' if text.startswith('<<', i) else '<'
                i += 3 if text.startswith('<<<', i) or text.startswith('<<-', i) else len(op)
            else:
                op = '>' if fd in ('', '1') else 'err'
                i += 2 if text.startswith('>>', i) else 1
            if c == '>' and text.startswith('&', i):
                op = 'err'  # >&2, 2>&1: a copy of a stream, not a file
                i += 1
            pending = op
            continue
        if c in '()`':
            if pending and (word or quoted):
                redirects.append((pending, ''.join(word))); word, quoted = [], False
            pending = None
            opens = c == '(' or c == '`' and depth == 0
            end_stage()
            cut = opens and bool(stages)
            end_command()
            depth = depth + 1 if opens else max(depth - 1, 0)
            i += 1; continue
        if c in ';&|\n':
            if pending and (word or quoted):
                redirects.append((pending, ''.join(word))); word, quoted = [], False
            pending = None
            if c == '|' and not text.startswith('||', i):
                end_stage(); i += 2 if text.startswith('|&', i) else 1
                while i < n and text[i] in ' \t\n':  # the pipe goes on over a line end
                    i += 1
            else:
                end_command(); i += 2 if text[i:i + 2] in ('&&', '||', ';;') else 1
            continue
        word.append(c); i += 1
    if pending and (word or quoted):
        redirects.append((pending, ''.join(word))); word, quoted = [], False
    end_command()
    return commands


def program(words):
    """(program, arguments) of a stage's words, past shell keywords and VAR=value settings."""
    for k, word in enumerate(words):
        if word not in KEYWORDS and not re.fullmatch(r'\w+=.*', word):
            return word.rsplit('/', 1)[-1], words[k + 1:]
    return '', []


def reads_nothing(name, args):
    """Whether the program names files without printing them: a search, a listing, an echo, a file operation."""
    if name == 'git':
        rest = [a for k, a in enumerate(args) if not a.startswith('-') and not (k and args[k - 1] in ('-C', '-c'))]
        return bool(rest) and rest[0] in GIT_NO_READ
    return name in NO_READ_PROGRAMS


def operands(name, args):
    """(files, expressions, sure) among the arguments of a program that prints files, read as getopt would. The value of
    an option (nl -s X, head -n 4, sed -e X, --expression=X) is not a file, and neither is the expression sed or awk
    runs. sure is False whenever something keeps this from telling exactly what is printed: an option it does not know
    for this program, a script file (sed -f), a line range (bat -r), or input mixed in with the files (-)."""
    takes = VALUE_OPTIONS.get(name, ())
    letters = FLAG_LETTERS.get(name, '')
    files, expressions, state = [], [], {'by_option': False, 'sure': True}
    options_open, k = True, 0

    def value(option, text):
        if option in ('-e', '--expression'):
            expressions.append(text)
        state['by_option'] = state['by_option'] or option in ('-e', '--expression', '-f', '--file')
        if option in ('-f', '--file') and name == 'sed' or option in ('-r', '--line-range') and name == 'bat':
            state['sure'] = False

    while k < len(args):
        arg = args[k]
        k += 1
        if options_open and arg == '--':
            options_open = False
        elif options_open and arg.startswith('--'):
            option, attached, text = arg.partition('=')
            if option in takes:
                if attached:
                    value(option, text)
                elif k < len(args):
                    value(option, args[k])
                    k += 1
            elif attached or option not in LONG_FLAGS:
                state['sure'] = False
        elif options_open and arg.startswith('-') and arg != '-':
            for j, letter in enumerate(arg[1:], 1):
                if '-' + letter in takes:  # the rest of the word is its value, or else the next word is
                    if arg[j + 1:]:
                        value('-' + letter, arg[j + 1:])
                    elif k < len(args):
                        value('-' + letter, args[k])
                        k += 1
                    break
                if letters is not None and letter not in letters and not (letter.isdigit() and name in ('head', 'tail')):
                    state['sure'] = False
        elif not (arg.startswith('+') and name in ('less', 'more', 'tail')):
            files.append(arg)
    if name in ('sed', 'awk') and not state['by_option'] and files:
        expressions, files = [files[0]], files[1:]
    if name == 'awk':
        files = [f for f in files if not re.fullmatch(r'\w+=.*', f)]
    return files, expressions, state['sure'] and '-' not in files


def search_inputs(args):
    """(files, recursive, silent) of a search program's arguments. The pattern and the values of options are not files,
    and - is the input. silent: an option makes it print no lines of what it reads (-c, -q, -l, -L)."""
    files, by_option, recursive, silent, k = [], False, False, False, 0
    while k < len(args):
        arg = args[k]
        k += 1
        if arg == '--':
            files += args[k:]
            break
        if arg.startswith('--'):
            option, attached, _ = arg.partition('=')
            by_option = by_option or option in ('--regexp', '--file')
            recursive = recursive or option in ('--recursive', '--dereference-recursive')
            silent = silent or option in ('--count', '--quiet', '--silent', '--files-with-matches', '--files-without-match')
            k += 1 if not attached and option in SEARCH_VALUE_OPTIONS else 0
        elif arg.startswith('-') and arg != '-':
            for j, letter in enumerate(arg[1:], 1):
                if '-' + letter in SEARCH_VALUE_OPTIONS:  # the rest of the word is its value, or else the next word is
                    by_option = by_option or letter in 'ef'
                    k += 0 if arg[j + 1:] else 1
                    break
                recursive = recursive or letter in 'rR'
                silent = silent or letter in 'cqlL'
        else:
            files.append(arg)
    files = files if by_option else files[1:]
    return [f for f in files if f != '-'], recursive, silent


def sed_in_place(args):
    """Whether sed is told to edit its files (-i, --in-place), which prints nothing. An i inside an expression is not it."""
    takes, k = VALUE_OPTIONS['sed'], 0
    while k < len(args):
        arg = args[k]
        k += 1
        if arg == '--':
            break
        if arg.startswith('--'):
            if arg.partition('=')[0] == '--in-place':
                return True
            k += 1 if arg in takes else 0
        elif arg.startswith('-') and arg != '-':
            for j, letter in enumerate(arg[1:], 1):
                if letter == 'i':
                    return True
                if '-' + letter in takes:
                    k += 0 if arg[j + 1:] else 1
                    break
    return False


def line_range(name, args):
    """The lines head or sed -n print of their input, or None when that cannot be told."""
    if name == 'head':
        count, k = '10', 0
        while k < len(args):
            arg = args[k]
            k += 1
            if arg in ('-n', '--lines') and k < len(args):
                count = args[k]
                k += 1
            elif re.fullmatch(r'-n.+|--lines=.+|-\d+', arg):
                count = arg.split('=', 1)[1] if arg.startswith('--') else arg[2:] if arg.startswith('-n') else arg[1:]
            elif arg.startswith('-') and arg not in ('-', '--', '-q', '-v', '--quiet', '--silent', '--verbose'):
                return None  # bytes, or an option this does not know
        return (1, int(count)) if count.isdigit() else None  # -n -5 is all but the last five
    if name == 'sed':
        _, expressions, sure = operands(name, args)
        quiet = any(re.fullmatch(r'-[a-zA-Z]*n[a-zA-Z]*|--quiet|--silent', a) for a in args if a not in expressions)
        lines = SED_RANGE.fullmatch(expressions[0]) if sure and quiet and len(expressions) == 1 else None
        if lines:
            return (int(lines.group(1)), END if lines.group(2) == '$' else int(lines.group(2) or lines.group(1)))
    return None


def shell_script(name, args):
    """The command text a shell is given to run (bash -lc '...'), or None."""
    if name in SHELLS:
        for k, arg in enumerate(args[:-1]):
            if re.fullmatch(r'-\w*c', arg):
                return args[k + 1].replace(QUOTED_STAR, '*')
    return None


def script_arguments(name, args):
    """The words after the command text of bash -c '...' name A B: the script may read them as $1, $2."""
    for k, arg in enumerate(args[:-1]):
        if name in SHELLS and re.fullmatch(r'-\w*c', arg):
            return args[k + 2:]
    return []


def stage_docs(name, args, redirects, docs, fixture):
    """(documents, source files, passes) for one stage of a pipe: the documents it hands to a program that may print
    them, the files that program was given, and whether what is piped into the stage may show in its output. A stage
    with files of its own, an input redirect or no use for input (echo, a listing, a search given files) passes nothing
    on: what was piped into it is never shown. Redirected input counts like a file wherever the stage reads input."""
    if any(op == '>' for op, _ in redirects):
        return [], [], False
    given = [target for op, target in redirects if op == '<'][-1:]  # the last input redirect is the one that counts
    fed = [d for d in docs if any(names(d, f, fixture, whole=True) for f in given)]
    if not name:
        return fed, [], False  # input given to a group that ended just before: (head -1) < FILE
    script = shell_script(name, args)
    if script is not None:
        takes_input = any(stage_docs(*program(stages[0][0]), stages[0][1], docs, fixture)[2] for stages in shell_commands(script))
        handed = [d for d in docs if any(names(d, a, fixture, whole=True) for a in script_arguments(name, args))]
        return [d for d, _ in command_reads(script, docs, fixture)] + handed + (fed if takes_input else []), [], takes_input and not given
    if reads_nothing(name, args):
        files, recursive, silent = search_inputs(args) if name in SEARCH_PROGRAMS else ([], False, False)
        takes_input = name == 'tee' or name in SEARCH_PROGRAMS and not files and not recursive and not silent
        return (fed if takes_input else []), [], takes_input and not given
    if name not in READ_PROGRAMS:
        # a script or interpreter: what its arguments name anywhere, and it may read what is piped to it
        return [d for d in docs if d in fed or any(names(d, a, fixture) for a in args)], [], not given
    if name == 'sed' and sed_in_place(args):
        return [], [], False
    files = operands(name, args)[0]
    source = [f for f in files if f != '-']
    takes_input = not source or '-' in files
    source += given if takes_input else []
    found = [d for d in docs if any(names(d, f, fixture, whole=True) for f in source)]
    return found, source, takes_input and not given


def pipe_reads(parsed, docs, fixture):
    """(document, range) for a pipe whose output reaches the agent; parsed is [(program, arguments, redirects)]. Only a
    few shapes earn a whole read or a line range: one program that prints its files with options this knows (cat, nl,
    bat, less, more, tac; head; sed -n with one range and one file), or cat, nl or bat of one file piped to head or to
    sed -n with one range. Any other way of handing a document to a program that may print it is a read of unknown
    extent."""
    if (len(parsed) == 1 and shell_script(*parsed[0][:2]) is not None and not script_arguments(*parsed[0][:2])
            and not any(op == '<' for op, _ in parsed[0][2])):
        return command_reads(shell_script(*parsed[0][:2]), docs, fixture)
    found, sources, k = [], [], len(parsed)
    while k > 0:
        k -= 1
        mine, source, passes = stage_docs(*parsed[k], docs, fixture)
        found, sources = mine + found, [source] + sources
        if not passes:
            break
    shown = parsed[k:]
    name, args = shown[0][:2]
    sure = name in READ_PROGRAMS and operands(name, args)[2]
    whole = name in WHOLE_PROGRAMS
    # a line range of several files printed together says nothing of each, and a pattern may stand for several files
    one_file = len(sources[0]) == 1 and len(found) == 1 and not re.search(r'[*?\[]', sources[0][0])
    extent = None
    if sure and len(shown) == 1:
        if name == 'head':
            extent = line_range(name, args)  # of each file it is given
        elif name == 'sed':
            extent = line_range(name, args) if one_file else None
        elif whole:
            extent = WHOLE
    elif sure and len(shown) == 2 and name in ('cat', 'nl', 'bat') and one_file and shown[1][0] in ('head', 'sed'):
        files, _, known = operands(*shown[1][:2])
        if known and not files and not any(op == '<' for op, _ in shown[1][2]):
            extent = line_range(*shown[1][:2])  # cat A | head -40; nl A | sed -n 1,40p
    return [(d, extent) for d in dict.fromkeys(found)]


def command_reads(command, docs, fixture=''):
    """(document, range) for each document a shell command reads; range is (first, last) in lines, or None when the
    command reads it to an extent this cannot tell. The command is split as a shell would: quoted text and comments are
    not taken for commands, and a quoted * is not a pattern; inside a subshell, a group, a command substitution or a
    compound command that is piped on, every read is of unknown extent. In a pipe, what reaches the agent starts at the last stage
    that takes nothing from the pipe (it has files of its own, an input redirect, or no use for input): what was piped
    into that stage is never shown. A document counts where it is one whole file argument of a program that prints
    files, or that program's input; an option's value and the expression sed or awk runs are not files. The aim is
    that whole reads and line ranges are given only for the few shapes pipe_reads lists and every other such command
    reads to an unknown extent; it is not kept in every case (the module's docstring lists known faults). A search, a listing, an echo, a file operation, a patch, a command whose output goes to a file and a pipe
    that ends in a count read nothing. Any other program (a script, an interpreter) may read what it is given, what is
    piped to it, or what the text fed to it names, to an unknown extent."""
    out = []
    for text in HEREDOC.finditer(command):
        # Text fed to a program. A script may read what it names; text that cat prints or a patch applies reads nothing.
        fed = [(stage, stages[-1], stages[k + 1:]) for stages in shell_commands(text.group('line'))
               for k, stage in enumerate(stages) if any(op == '<<' for op, _ in stage[1])]
        name, args = program(fed[-1][0][0]) if fed else ('', [])
        to_file = any(op == '>' for stage, last, later in fed for op, _ in stage[1] + last[1])
        counted = any(program(words)[0] == 'wc' for stage, last, later in fed for words, _ in later)
        if name and not to_file and not counted and name not in READ_PROGRAMS and not reads_nothing(name, args):
            out += [(d, None) for d in docs if names(d, text.group('body'), fixture)]
    for inner in SUBSTITUTION.finditer(command):
        # $(...) and `...` run wherever they stand, inside double quotes too; what they print may or may not be shown
        out += [(d, None) for d, _ in command_reads(inner.group(1) or inner.group(2) or '', docs, fixture)]
    notes = []
    commands = shell_commands(HEREDOC.sub(lambda m: m.group('line'), command), notes)
    firsts = [stages[0][0][0] if stages[0][0] else '' for stages in commands]
    # the end of a compound command (fi, done, esac, }) that is piped on or sent to a file: the same holds for all before it
    closed = max((k for k, stages in enumerate(commands) if firsts[k] in CLOSERS and (len(stages) > 1 or stages[0][1])), default=-1)
    braces = 0
    for index, stages in enumerate(commands):
        marks = [words[0] for words, _ in stages if words and words[0] in ('{', '}')]
        inside = braces > 0 or bool(marks)
        braces = max(braces + marks.count('{') - marks.count('}'), 0)
        mine = command_line_reads(commands, index, docs, fixture)
        # in a subshell, a group or a command substitution, what a command shows may be cut down outside it
        out += [(d, None) for d, _ in mine] if notes[index] or inside or index < closed else mine
    return out


def command_line_reads(commands, index, docs, fixture):
    """(document, range) for one command of a shell line; the others are looked at only for a loop's body."""
    stages = commands[index]
    name, args = program(stages[0][0])
    if name == 'for' and len(args) > 2 and args[1] == 'in':
        # for f in A B; do cat "$f"; done reads A and B if a program that reads is given the variable later in the command
        found = [d for d in docs if any(names(d, a, fixture, whole=True) for a in args[2:])]
        uses = [program(s[0][0]) for s in commands[index + 1:] if any(re.search(r'\$\{?' + re.escape(args[0]) + r'\b', w) for w in s[0][0])]
        return [(d, None) for d in found] if found and any(n and not reads_nothing(n, a) for n, a in uses) else []
    if any(op == '>' for op, _ in stages[-1][1]):
        return []  # what the command prints goes to a file
    parsed = [(*program(words), redirects) for words, redirects in stages]
    counts = [k for k, stage in enumerate(parsed) if k and stage[0] == 'wc']
    parsed = parsed[counts[-1] + 1:] if counts else parsed  # only a count of what came before it comes back
    return pipe_reads(parsed, docs, fixture) if parsed else []


def copilot_command(body):
    """The command of a shell call in a Copilot share file, from the text under its heading: one line in backquotes
    (`$ command`), or a fenced block that starts with `$ ` when the command has several lines. The output block that
    follows is not part of it, whatever it holds."""
    lines = body.split('\n')
    for k, line in enumerate(lines):
        if line.startswith('`$ ') and line.rstrip().endswith('`'):
            return line.rstrip()[3:-1]
        if line.startswith('```'):
            if k + 1 < len(lines) and lines[k + 1].startswith('$ '):
                end = next((j for j in range(k + 1, len(lines)) if lines[j].rstrip() == '```'), len(lines))
                return '\n'.join(lines[k + 1:end])[2:]
            return ''
        if line.startswith('<details>'):
            return ''
    return ''


def copilot_reads(share, docs, fixture=''):
    """Reads in a Copilot share file: its view tool, and the commands of its shell tool."""
    out = []
    for section in share.split('\n---\n'):
        tool = re.search(r'^### `([a-z_]+)`', section, re.MULTILINE)
        if not tool:
            continue
        head = section[tool.end():].split('<details>', 1)[0]
        given = (re.search(r'(?m)^`(?!`)(.+)`\s*$', head) or [''] * 2)[1]  # the path a view was given
        if tool.group(1) == 'view':
            shown = re.search(r'<summary>(\d+) lines</summary>', section)
            lines = re.search(r'\(lines (\d+)-(\d+)\)', head) or re.search(r'"view_range":\s*\[\s*(\d+),\s*(-?\d+)', section)
            if lines:
                extent = (int(lines.group(1)), END if int(lines.group(2)) < 0 else int(lines.group(2)))
            else:
                extent = ('shown', int(shown.group(1))) if shown else None
            out += [(d, extent) for d in docs if names(d, given, fixture)]
        elif tool.group(1) in ('bash', 'powershell'):
            out += command_reads(copilot_command(section[tool.end():]), docs, fixture)
    return out


def claude_reads(out_text, docs, fixture=''):
    """Reads in Claude Code's stream output: the Read tool, and Bash commands."""
    out = []
    for event in run.json_lines(out_text):
        message = event.get('message') if isinstance(event, dict) else None
        content = message.get('content') if isinstance(message, dict) else None
        for item in content if isinstance(content, list) else []:
            if not isinstance(item, dict) or item.get('type') != 'tool_use' or not isinstance(item.get('input'), dict):
                continue
            args = item['input']
            if item.get('name') == 'Read' and args.get('file_path'):
                first = int(args.get('offset') or 1)
                last = first + int(args.get('limit') or CLAUDE_READ_DEFAULT) - 1
                out += [(d, (first, last)) for d in docs if names(d, str(args['file_path']), fixture)]
            elif item.get('name') == 'Bash' and args.get('command'):
                out += command_reads(str(args['command']), docs, fixture)
    return out


def codex_reads(out_text, docs, fixture=''):
    """Reads in Codex's stream output: every command it ran. A document the command's output reports as missing was not
    read; a command still running when the record ends has no output to tell, and counts."""
    events = [e for e in run.json_lines(out_text) if isinstance(e, dict) and isinstance(e.get('item'), dict)
              and e['item'].get('type') == 'command_execution' and isinstance(e['item'].get('command'), str)]
    finished = {e['item'].get('id') for e in events if e.get('type') == 'item.completed'}
    out = []
    for event in events:
        item = event['item']
        if event.get('type') == 'item.started' and item.get('id') in finished:
            continue  # its end is recorded too, with what it printed
        said = item.get('aggregated_output') if isinstance(item.get('aggregated_output'), str) else ''
        out += [(d, extent) for d, extent in command_reads(item['command'], docs, fixture)
                if not (item.get('exit_code') and re.search(re.escape(d) + MISSING, said))]
    return out


def agy_reads(transcript, docs, fixture=''):
    """Reads in an Antigravity conversation log: read_file and view_file calls, and run_command commands."""
    out = []
    for row in run.json_lines(transcript):
        if not isinstance(row, dict) or row.get('type') != 'PLANNER_RESPONSE':
            continue
        for call in row.get('tool_calls') or []:
            args = call.get('args') if isinstance(call, dict) else None
            if not isinstance(args, dict):
                continue
            if call.get('name') in ('read_file', 'view_file'):
                path = str(args.get('Path') or args.get('AbsolutePath') or '').strip('"\' ')  # the log can leave a quote on it
                first, last = args.get('StartLine'), args.get('EndLine')
                extent = (int(first or 1), int(last) if last else END) if first or last else None
                out += [(d, extent) for d in docs if names(d, path, fixture)]
            elif call.get('name') == 'run_command' and args.get('CommandLine'):
                out += command_reads(str(args['CommandLine']), docs, fixture)
    return out


READERS = {'copilot': ('step{k}-share.md', copilot_reads), 'claude': ('step{k}.out', claude_reads),
           'codex': ('step{k}.out', codex_reads), 'agy': ('step{k}-transcript.jsonl', agy_reads)}


def coverage(extents, total, nonblank):
    """The share of a document's lines its reads covered, or None when no read's extent is known."""
    if not total:
        return None
    covered, shown, known = set(), 0.0, False
    for extent in extents:
        if extent is None:
            continue
        known = True
        if extent[0] == 'shown':
            shown = max(shown, min(extent[1], nonblank) / nonblank if nonblank else 1.0)
        else:
            covered |= set(range(max(1, extent[0]), min(extent[1], total) + 1))
    return max(shown, len(covered) / total) if known else None


def document_lines(fixture, tree, doc):
    """The document's lines as the run found it: from the base tree, or for a plan file, which the run wrote, from the fixture."""
    if tree:
        shown = subprocess.run(['git', '-C', str(fixture), 'show', f'{tree}:{doc}'], capture_output=True, text=True, errors='replace')
        if shown.returncode == 0:
            return shown.stdout.splitlines()
        if doc not in PLAN:
            return []
    text = run.safe_read_text(fixture, doc) if fixture and os.path.isdir(fixture) else None
    return (text or '').splitlines()


def tree_documents(fixture, tree):
    """Every .md and .txt file of the base tree but the instruction files a CLI loads itself."""
    listed = subprocess.run(['git', '-C', str(fixture), 'ls-tree', '-r', '--name-only', str(tree)], capture_output=True, text=True)
    return [p for p in listed.stdout.splitlines() if p.lower().endswith(('.md', '.txt')) and p not in ('AGENTS.md', 'CLAUDE.md')]


def run_rows(out, all_docs=False):
    """One row per run: its arm, scenario, CLI, whether its tool calls were recorded, and per document whether it exists,
    its length, whether it was opened (and in the first step), and the share read."""
    rows = []
    for path in sorted(Path(out).glob('logs/*/*/evidence.json')):
        ev = json.loads(path.read_text())
        logdir, fixture = path.parent, ev.get('fixture') or ''
        cli = run.cli_name(ev.get('agent_cli') or ev.get('agent') or '')
        docs = list(dict.fromkeys((tree_documents(fixture, ev.get('base_tree')) if all_docs else DOCS) + PLAN))
        handoff = ev.get('handoff') if isinstance(ev.get('handoff'), dict) else None
        handed = bool(handoff) or ev.get('workflow') == 'plan-tasks' or bool(ev.get('fresh_turns'))
        reader_from = (handoff or {}).get('started_at_step') or 2  # the first step of a session that did not write the plan
        in_tree = set(tree_documents(fixture, ev.get('base_tree'))) if ev.get('base_tree') else set()
        name, reader = READERS.get(cli, ('', None))
        steps = sorted(int(m.group(1)) for p in logdir.glob('step*.out') if (m := re.fullmatch(r'step(\d+)\.out', p.name)))
        by_step = {}
        for k in steps:
            text = run.safe_read_text(logdir, name.format(k=k)) if reader else None
            if text is not None:
                by_step[k] = reader(text, docs, fixture)
        first = by_step.get(steps[0], []) if steps else []
        found = {}
        for doc in docs:
            lines = document_lines(fixture, ev.get('base_tree'), doc)
            written_here = doc in PLAN and doc not in in_tree  # a plan file the run wrote: only a later session's reads count
            # A resumed session's record repeats its earlier steps, which is harmless in a union of what was read.
            extents = [extent for k in by_step if not written_here or k >= reader_from for d, extent in by_step[k] if d == doc]
            found[doc] = {'exists': bool(lines), 'lines': len(lines), 'opened': bool(extents), 'first_step': any(d == doc for d, _ in first),
                          'coverage': coverage(extents, len(lines), sum(1 for line in lines if line.strip())) if extents else None}
        rows.append({'arm': logdir.parent.name, 'scenario': ev.get('scenario'), 'run': ev.get('run'), 'cli': cli,
                     'recorded': bool(by_step), 'catalog': bool(ev.get('catalog')), 'workflow': ev.get('workflow'),
                     'handed': handed, 'docs': found})
    return rows


def groups(rows, doc):
    """The recorded runs where the document exists, split into opened whole, opened in part, opened to an unknown extent, not opened."""
    there = [r for r in rows if r['recorded'] and r['docs'].get(doc, {}).get('exists') and (doc not in PLAN or r['handed'])]
    opened = [r for r in there if r['docs'][doc]['opened']]
    whole = [r for r in opened if (r['docs'][doc]['coverage'] or 0) >= WHOLE_SHARE]
    unknown = [r for r in opened if r['docs'][doc]['coverage'] is None]
    part = [r for r in opened if r not in whole and r not in unknown]
    return {'exists': there, 'whole': whole, 'part': part, 'unknown': unknown, 'closed': [r for r in there if not r['docs'][doc]['opened']]}


def passed(rows):
    known = [r for r in rows if r.get('ok') is not None]
    return f"{sum(1 for r in known if r['ok'])}/{len(known)}"


def table(rows, with_pass):
    """The counts as text: per document, a line per arm and a line for all arms."""
    arms = collections.OrderedDict()
    for row in rows:
        arms.setdefault(row['arm'], []).append(row)
    out = []
    unrecorded = collections.Counter(r['arm'] for r in rows if not r['recorded'])
    out.append(f"{len(rows)} runs, {len(rows) - sum(unrecorded.values())} with a record of their tool calls"
               + (': none for ' + ', '.join(f'{n} of {arm}' for arm, n in unrecorded.items()) if unrecorded else ''))
    for doc in DOCS + PLAN:
        if not groups(rows, doc)['exists']:
            continue
        out.append(f'\n{doc}: runs where it exists | opened whole, in part, to an unknown extent | not opened | median lines'
                   + (' | passed of: whole, part or unknown, not opened' if with_pass else ''))
        for arm, of_arm in [*arms.items(), ('all arms', rows)]:
            g = groups(of_arm, doc)
            if not g['exists']:
                continue
            line = (f"  {arm:28} {of_arm[0]['cli'] if arm != 'all arms' else '':8} {len(g['exists']):4} | {len(g['whole']):4} {len(g['part']):4} "
                    f"{len(g['unknown']):4} | {len(g['closed']):4} | {statistics.median(r['docs'][doc]['lines'] for r in g['exists']):5.0f}")
            if with_pass:
                line += f" | {passed(g['whole']):>7} {passed(g['part'] + g['unknown']):>7} {passed(g['closed']):>7}"
            out.append(line)
    return '\n'.join(out)


def grid(rows):
    """--all-docs: a line per run and a column per document. W whole, a number the percent read, ? opened to an unknown
    extent, - not opened, blank where the run has no such file."""
    docs = list(collections.OrderedDict((d, None) for r in rows for d in r['docs']))
    out = ['Documents (lines at most): ' + '; '.join(f"{i + 1} {d} ({max((r['docs'].get(d, {}).get('lines', 0) for r in rows), default=0)})"
                                                     for i, d in enumerate(docs))]
    out.append(f"{'run':40} " + ' '.join(f'{i + 1:>3}' for i in range(len(docs))))
    for r in rows:
        cells = []
        for d in docs:
            x = r['docs'].get(d) or {'exists': False}
            cells.append('' if not x['exists'] else 'n/a' if not r['recorded'] else '-' if not x['opened'] else '?' if x['coverage'] is None
                         else 'W' if x['coverage'] >= WHOLE_SHARE else str(round(100 * x['coverage'])))
        out.append(f"{(r['arm'] + ' ' + str(r['scenario']) + ' r' + str(r['run']))[:40]:40} " + ' '.join(f'{c:>3}' for c in cells))
    return '\n'.join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('out', help='a folder run.py wrote')
    ap.add_argument('--report', help='JSON of study_report.py --json for the same folder: adds pass counts')
    ap.add_argument('--save', help='write the rows as JSON to this file')
    ap.add_argument('--all-docs', action='store_true', help="list every .md and .txt file of each run's base tree by name")
    ap.add_argument('--catalog-is-public', action='store_true', help='with --all-docs: the tasks of these runs may be named')
    args = ap.parse_args(argv)
    out = Path(args.out).expanduser()
    if not sorted(out.glob('logs/*/*/evidence.json')):
        raise SystemExit(f'No finished runs under {out}/logs')
    rows = run_rows(out, args.all_docs)
    if args.all_docs and any(r['catalog'] for r in rows) and not args.catalog_is_public:
        raise SystemExit('--all-docs prints file names of the tasks, and these runs name a catalog: add --catalog-is-public '
                         'only if its tasks may be named')
    if args.report:
        batches = json.loads(Path(args.report).expanduser().read_text()).get('batches') or [{}]
        ok = {(r.get('arm'), r.get('scenario'), r.get('run')): r.get('ok') for b in batches for r in b.get('rows') or []}
        for row in rows:
            row['ok'] = ok.get((row['arm'], row['scenario'], row['run']))
    if args.save:
        Path(args.save).expanduser().write_text(json.dumps(rows, indent=1))
    print(grid(rows) if args.all_docs else table(rows, bool(args.report)))


if __name__ == '__main__':
    main()
