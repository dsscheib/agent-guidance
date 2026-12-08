#!/usr/bin/env python3
"""Prototype hook for the plan-interview skill: two mechanical checks, for Copilot CLI and Claude Code.

Usage: plan_interview_hook.py stop|gate, with the hook's JSON payload on standard input.

Both checks apply only while an interview is open in the session: the plan-interview skill was loaded there and the
owner has not sent a message since. The engineer typing /plan-interview always opens one. The model loading the skill
opens one only the first time in a session: a cheap model loads the skill again while acting on the owner's answer,
and that must not lock it out of the build. The session transcript is the only state; the hook writes no file.

  stop  When the agent ends its turn, the reply must hold two things. First, under "From what I read:", at least one
        line that names a file of the project, and every project file named there must have been opened in this
        session: named in a tool call that reads or searches it. A line written from memory about a file the agent
        never opened is what this catches. Second, a question with the answer the agent would choose, or a line that
        starts "No questions:". If anything is missing the stop is blocked once and the agent is told what.
  gate  Before a file-editing tool runs: an edit to a project file is refused until the owner has replied. Files under
        agent-plan/ and files outside the project stay writable.

Copilot CLI also runs hooks configured for Claude Code (.claude/settings*.json) and calls them with Claude-shaped input.
Such a call is recognised by its transcript and left to the Copilot-shaped call, so each event is decided once.

Limits. A shell command that writes a file is not gated. The stop check sees that a file was opened and named, not
whether the line about it is true or the questions are the right ones. A file counts as opened when any tool call other
than an edit names it, so a search that touches it passes. Any error, missing field or unreadable transcript lets the action through: a broken hook
must never trap the agent.
"""
import json, os, re, subprocess, sys, time
from pathlib import Path

SKILL = 'plan-interview'
PLAN_DIR = 'agent-plan'  # working notes of a plan step; writable while the interview is open
SENTINEL = 'plan-interview check:'  # starts both messages below, so a message the hook caused is never read as the owner's
WAIT_SECONDS = 3  # Copilot writes the reply to the transcript shortly after the stop hook starts
# The harness counts the same phrases in a plan message (run.py PLAN_RECOMMENDS).
RECOMMENDS = re.compile(r"\bI(?:['\u2019]d| would) go with\b|\?.*\bI(?:['\u2019]d| would| recommend| suggest| propose)\b", re.IGNORECASE)
NO_QUESTIONS = re.compile(r'^[\s#*>`_-]*No questions\s*:', re.IGNORECASE)
QUESTION_MISSING = ("your reply puts no question to the owner with the answer you would choose. Follow the \"Ask once, then stop\" "
                    f"step of the {SKILL} skill: write the questions out in this reply, one line each, as \"1. <question>? I'd go with: "
                    '<answer>, because <reason>." If the repository settles every point, reply with a line that starts "No questions:" '
                    'and say what you checked.')
READ_MISSING = (f'your reply does not say what you read. Follow the "Say what you read" step of the {SKILL} skill: start the reply '
                'with "From what I read:" and at most five lines, each as "- <file>: <what it says that matters here>, so <what you '
                'will do because of it>." Name a file of this project in each line.')
READ_UNOPENED = ('under "From what I read:" you name {files}, which you did not open in this session. Open each one now and write '
                 'its line from what it says, or remove the line.')
STOP_REASON = f'{SENTINEL} {QUESTION_MISSING}'  # the reason when only the question is missing
READ_HEAD = re.compile(r'^[\s#*>`_-]*From what I read\s*:', re.IGNORECASE)
BULLET = re.compile(r'^\s*(?:[-*+]|\d+[.)])\s+(.*)$')
FILE_TOKEN = re.compile(r'[A-Za-z0-9_.][A-Za-z0-9_./-]*')
ALWAYS_LOADED = {'AGENTS.md', 'CLAUDE.md', 'SKILL.md', 'copilot-instructions.md'}  # in context without a tool call
GATE_REASON = (f'{SENTINEL} the owner has not answered your questions yet, so project files stay unchanged for now. Put the '
               f'questions in your reply, each with the answer you would choose, and end your turn. Notes under {PLAN_DIR}/ are '
               'allowed. Edit the project after the owner replies.')
COPILOT_EDIT_TOOLS = {'edit', 'create', 'apply_patch'}
CLAUDE_EDIT_TOOLS = {'Edit', 'Write', 'MultiEdit', 'NotebookEdit'}
PATCH_PATH = re.compile(r'^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+?)\s*$', re.MULTILINE)
CLAUDE_NOT_OWNER = ('<command-name>', '<command-message>', '<local-command', '<system-reminder>')


def as_dict(value):
    """Tool arguments as a dict: Copilot sends them as a dict or as a JSON string."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def read_jsonl(path):
    out = []
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                out.append(entry)
    return out


def names_skill(name):
    """True for the skill's name, bare or behind a plugin prefix ("plugin:plan-interview")."""
    return isinstance(name, str) and name.split(':')[-1] == SKILL


def copilot_items(events):
    """A Copilot events.jsonl as (kind, text) items: 'skill' where the model loaded the skill, 'invoke' for a message in which
    the owner typed its name, 'owner' for any other message the owner typed, 'reply' for an assistant message with text and no
    tool requests, 'tool' for tool activity, with what the calls were given (tool_text)."""
    for e in events:
        kind, data = e.get('type') or '', e.get('data') or {}
        if kind == 'skill.invoked' and names_skill(data.get('name')):
            yield 'skill', ''
        elif kind == 'user.message':
            text = data.get('content') or ''
            if data.get('source') or text.lstrip().startswith(SENTINEL):
                continue  # put there by the CLI (memory, a hook's forced turn), not typed by the owner
            yield ('invoke', '') if text.lstrip().startswith('/' + SKILL) else ('owner', text)
        elif kind == 'assistant.message':
            requests = [r for r in data.get('toolRequests') or [] if isinstance(r, dict)]
            if any(r.get('name') == 'skill' and names_skill(as_dict(r.get('arguments')).get('skill')) for r in requests):
                yield 'skill', ''
            if requests:
                yield 'tool', '\n'.join(tool_text(r.get('name'), r.get('arguments'), False) for r in requests)
            elif (data.get('content') or '').strip():
                yield 'reply', data['content']
        elif kind.startswith('tool.'):
            yield 'tool', tool_text(data.get('toolName'), data.get('arguments'), False) if kind == 'tool.execution_start' else ''


def claude_items(entries):
    """A Claude Code transcript as the same items. One assistant message is stored as one entry per content block."""
    for e in entries:
        if e.get('isSidechain'):
            continue
        content = (e.get('message') or {}).get('content')
        blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
        text = content if isinstance(content, str) else '\n'.join(b.get('text') or '' for b in blocks if b.get('type') == 'text')
        if e.get('type') == 'assistant':
            uses = [b for b in blocks if b.get('type') == 'tool_use']
            if any(b.get('name') == 'Skill' and names_skill(as_dict(b.get('input')).get('skill')) for b in uses):
                yield 'skill', ''
            if uses:
                yield 'tool', '\n'.join(tool_text(b.get('name'), b.get('input'), True) for b in uses)
            elif text.strip():
                yield 'reply', text
        elif e.get('type') == 'user':
            if e.get('isMeta') or 'toolUseResult' in e or any(b.get('type') == 'tool_result' for b in blocks):
                continue
            start = text.lstrip()
            if f'<command-name>/{SKILL}</command-name>' in text or start.startswith('/' + SKILL):
                yield 'invoke', ''
            elif start and not start.startswith(CLAUDE_NOT_OWNER) and SENTINEL not in text:
                yield 'owner', text


def interview_open(items):
    """True while the current turn (from the owner's last message on) is an interview nobody has answered: the owner started
    the turn with the skill's name, or the model loaded the skill in it and the skill was not in use earlier in the session."""
    kinds = [kind for kind, _ in items]
    start = max((i for i, kind in enumerate(kinds) if kind in ('owner', 'invoke')), default=0)
    if kinds[start:start + 1] == ['invoke']:
        return True
    return 'skill' in kinds[start:] and not any(kind in ('skill', 'invoke') for kind in kinds[:start])


def final_reply(items):
    """The text the turn ended with: the assistant text after the last tool activity or message. None if there is none yet."""
    texts = []
    for kind, text in reversed(items):
        if kind != 'reply':
            break
        texts.append(text)
    return '\n'.join(reversed(texts)) if texts else None


def has_questions(reply):
    return any(RECOMMENDS.search(line) or NO_QUESTIONS.match(line) for line in reply.splitlines())


def tool_text(name, args, claude):
    """What a tool call was given, as text to look for file names in. An edit gives only the paths it changes: text it writes
    may name a file without the file having been opened."""
    if name in (CLAUDE_EDIT_TOOLS if claude else COPILOT_EDIT_TOOLS):
        return '\n'.join(str(p) for p in edited_paths(name or '', args, claude))
    return args if isinstance(args, str) else json.dumps(args) if args is not None else ''


def read_lines(reply):
    """The list items under "From what I read:" in a reply, up to the first question or other text. None without that heading."""
    lines = reply.splitlines()
    for i, line in enumerate(lines):
        if READ_HEAD.match(line):
            found = []
            for later in lines[i + 1:]:
                item = BULLET.match(later)
                if later.strip() and (not item or RECOMMENDS.search(later)):
                    break
                if item:
                    found.append(item.group(1))
            return found
    return None


def project_files(cwd):
    """The project's files, relative to its root: what git tracks or would track there, or a bounded walk without git."""
    try:
        listed = subprocess.run(['git', '-C', cwd, 'ls-files', '-co', '--exclude-standard'], capture_output=True, text=True, timeout=5)
        if listed.returncode == 0:
            return listed.stdout.splitlines()
    except (OSError, subprocess.SubprocessError):
        pass
    found = []
    for root, dirs, files in os.walk(cwd):
        dirs[:] = [d for d in dirs if not d.startswith('.') and d != 'node_modules']
        found += [os.path.relpath(os.path.join(root, f), cwd) for f in files]
        if len(found) > 20000:
            break
    return found


def cited_files(lines, cwd):
    """Base names of the project files the lines name. A word counts when it is the path or the name of a file in the project,
    so a version number, an abbreviation or a file still to be created is not taken for one."""
    names, cited = None, []
    for line in lines:
        for token in FILE_TOKEN.findall(line):
            token = token.strip('.').removeprefix('./')
            base = os.path.basename(token)
            if not base or ('.' not in token and '/' not in token):
                continue
            if not os.path.isfile(os.path.join(cwd, token)):
                if names is None:
                    names = {os.path.basename(p) for p in project_files(cwd)}
                if base not in names:
                    continue
            if base not in cited:
                cited.append(base)
    return cited


def was_opened(name, tool_texts):
    named = re.compile(r'(?<![\w.-])' + re.escape(name) + r'(?![\w-])')
    return any(named.search(text) for text in tool_texts)


def stop_problems(reply, items, cwd):
    """What a reply that ends an open interview lacks, as the sentences to send back; empty when it lacks nothing."""
    problems = []
    cited = cited_files(read_lines(reply) or [], cwd)
    if not cited:
        problems.append(READ_MISSING)
    else:
        texts = [text for kind, text in items if kind == 'tool' and text]
        unopened = [name for name in cited if name not in ALWAYS_LOADED and not was_opened(name, texts)]
        if unopened:
            problems.append(READ_UNOPENED.format(files=', '.join(unopened)))
    if not has_questions(reply):
        problems.append(QUESTION_MISSING)
    return problems


def is_claude(payload):
    return 'hook_event_name' in payload


def transcript_of(payload):
    path = payload.get('transcript_path') or payload.get('transcriptPath')
    if not path and payload.get('sessionId') and not is_claude(payload):
        path = Path.home() / '.copilot' / 'session-state' / str(payload['sessionId']) / 'events.jsonl'
    return path if path and os.path.isfile(path) else None


def load_items(payload, path):
    """The transcript's items, read in the format the payload's CLI writes. A Claude-shaped payload with a Copilot transcript is
    Copilot running a hook configured for Claude Code: it gives no items, so that call decides nothing and the Copilot-shaped
    call for the same event decides alone."""
    return list((claude_items if is_claude(payload) else copilot_items)(read_jsonl(path)))


def stop(payload):
    """The decision for an agent's stop: block it once when an interview is open and the reply lacks what stop_problems looks for."""
    if payload.get('stop_hook_active') or payload.get('stopHookActive'):
        return None
    path = transcript_of(payload)
    if not path:
        return None
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        items = load_items(payload, path)
        if not interview_open(items):
            return None
        reply = final_reply(items) or payload.get('last_assistant_message')
        if reply is not None or time.monotonic() >= deadline:
            break
        time.sleep(0.25)
    problems = stop_problems(reply, items, payload.get('cwd') or os.getcwd()) if reply is not None else []
    if not problems:
        return None
    return {'decision': 'block', 'reason': f'{SENTINEL} ' + ' Also: '.join(problems)}


def tool_calls(payload):
    """(tool name, arguments) for each call in a pre-tool payload, in any of the shapes the two CLIs use."""
    if is_claude(payload):
        return [(payload.get('tool_name') or '', as_dict(payload.get('tool_input')))]
    calls = [(payload.get('toolName') or '', payload.get('toolArgs'))] if 'toolName' in payload else []
    calls += [(c.get('name') or '', c.get('args')) for c in payload.get('toolCalls') or [] if isinstance(c, dict)]
    return calls


def edited_paths(name, args, claude):
    """The files an editing tool call would change; empty for any other tool or when no path can be read."""
    if claude:
        args = as_dict(args)
        return [p for p in (args.get('file_path'), args.get('notebook_path')) if p] if name in CLAUDE_EDIT_TOOLS else []
    if name not in COPILOT_EDIT_TOOLS:
        return []
    if name == 'apply_patch':
        parsed = as_dict(args)
        text = '\n'.join(v for v in parsed.values() if isinstance(v, str)) if parsed else args if isinstance(args, str) else ''
        return PATCH_PATH.findall(text)
    path = as_dict(args).get('path')
    return [path] if path else []


def is_project_file(path, cwd):
    """True for a path inside the project that is not under the plan notes folder."""
    root = Path(cwd).resolve()
    target = (root / path).resolve()  # an absolute path replaces the root
    try:
        rel = target.relative_to(root)
    except ValueError:
        return False
    return bool(rel.parts) and rel.parts[0] != PLAN_DIR


def gate(payload):
    """The decision for a tool call: refuse an edit to a project file while an interview is open."""
    claude = is_claude(payload)
    cwd = payload.get('cwd') or os.getcwd()
    paths = [p for name, args in tool_calls(payload) for p in edited_paths(name, args, claude)]
    if not any(is_project_file(str(p), cwd) for p in paths):
        return None
    path = transcript_of(payload)
    if not path or not interview_open(load_items(payload, path)):
        return None
    decision = {'permissionDecision': 'deny', 'permissionDecisionReason': GATE_REASON}
    return {'hookSpecificOutput': {'hookEventName': 'PreToolUse', **decision}} if claude else decision


def main(argv):
    check = {'stop': stop, 'gate': gate}.get(argv[1] if len(argv) > 1 else '')
    payload = json.load(sys.stdin)
    decision = check(payload) if check and isinstance(payload, dict) else None
    if decision:
        print(json.dumps(decision))


if __name__ == '__main__':
    try:
        main(sys.argv)
    except Exception:
        pass  # fail open
