#!/usr/bin/env python3
"""Run guidance scenarios against agent CLIs, sandboxed, and record evidence (repository-only).

  run.py --out DIR [--agents claude,codex,copilot,agy] [--scenarios S2,S12 | --suite phase2] [--runs 1,2]
         [--workers 3] [--guidance PATH | --no-install | --notes | --guidance-ref 4.0] [--label NAME]
  run.py --out DIR --plan arms.json [--seed N] [--workers 3] [--on-version-change abort|mark] [--amend-plan]

Agents are CLI names, optionally with a model: claude@claude-haiku-5-5, codex@gpt-6-luna,
copilot@gemini-3.8-flash, agy@gemini-3.8-flash-medium.

--out is required and must be outside this repository: raw runs are bulky and contain local paths
(see MAINTAINING.md). Results go to OUT/logs/<label>/<scenario>-r<n>/evidence.json
and fixtures to OUT/fx/<label>/. Finished runs are skipped, so an interrupted batch can be rerun.

By default the current checkout, including uncommitted changes, is copied to OUT/snapshots/<name> and
committed there, because the upgrade procedure (S11) expects a clean guidance checkout. --guidance uses
an existing snapshot instead, for example one built from an earlier v4 release.

Guidance arms (an arm is one agent at one effort under one of these):
  tree    the checkout's package (the default), optionally with --overlay
  none    --no-install builds the fixtures without the package, for a no-guidance baseline; S1, S11, S16, and
          S18 are skipped because they set up or upgrade the guidance itself
  notes   --notes: no package either, but a short AGENTS.md carries the profile's commands, git policy,
          scope and open decisions (the equal-information baseline); the same scenarios are skipped
  ref:X   --guidance-ref X installs earlier release X (a tag such as 4.0 or 3.0.2) at each scenario's tier and
          features, and shows the agent that release; what it cannot take (3.0.2 has no embedded feature) is
          dropped and recorded in the evidence (build_report); scenarios that install their own release are skipped
          (check first: run_scenario.py --check --guidance-ref X)

Plans: --plan runs many arms in one invocation. A plan is JSON (unknown keys are errors):
  {"seed": 51, "catalog": null,
   "arms": [{"label": "v5-terra-low", "agent": "codex@gpt-6.1-terra", "effort": "low",
             "guidance": "tree" | "none" | "notes" | "ref:4.0", "overlay": null | "path", "forced_audit": false,
             "scenarios": ["S34-brief"] | "suite": "phase2", "runs": [1, 2], "turn_gap": 0, "fresh_turns": false,
             "workflow": null | "plan-first" | "plan-tasks",
             "handoff": null | {"after_step": 1, "agent": "codex@gpt-6.1-terra", "effort": "low"},
             "answers": null | {"agent": "codex@gpt-6.1-terra", "effort": "low", "variant": "spec", "notes": null | "dir",
                                "rounds": 1..5, "mode": "sheet" | "owner", "reference": false | true,
                                "last_word": "planner" | "owner", "shows": "plan" | "message"}}]}
label, agent and guidance are required, and so is one of scenarios or suite; the rest default as shown (effort to
medium). Relative paths are relative to the plan file. The jobs run in an order fixed by the seed: blocked by run and
scenario so every arm of one scenario and repetition runs close together, arms interleaved, the same on every
resume and unmoved when an arm is added. Each CLI has one FIFO pool of --workers, shared by its arms. OUT/plan.lock.json
ties the folder to its plan and seed: a different plan or seed is refused (--amend-plan accepts one that only adds arms,
scenarios or runs). Each job re-probes its CLI's version; a version other than the study's stops that CLI, or is
recorded (--on-version-change). A usage limit stops that CLI; its remaining jobs are left for the next invocation
(exit status 3), and so does a login that is no longer valid (AUTH_FAILURE: Claude Code only so far); the interrupted
run is not recorded, so the next invocation runs it again. A step refused because another run refreshed the shared login
first waits up to SIGN_IN_WAIT seconds for that login and runs once more, if it had changed nothing (the working tree
is what it was when the step started); the log line of a step that is not run again says why.

A CLI that refreshes its sign-in inside the sandbox would otherwise lose the new token with the run's home folder while
the real file's old one is retired. After every step the sandbox copy of each sign-in file (SB_SIGN_IN in sandbox.sh)
replaces the real file when it passes sign_in_problem (same structure, same login, strictly fresher by the file's own
timestamp), and every SIGN_IN_POLL seconds while the step runs; before every step a newer real file replaces the sandbox copy. --no-sign-in-carry turns both off.

A workflow wraps the scenario's first prompt in steps of the harness's own (WORKFLOW_* below): plan-first asks for a plan
(agent-plan/SPEC.md, PLAN.md, TASKS.md) and then carries it out in the same session; plan-tasks does the tasks one fresh
session at a time and ends with a report session. A handoff runs every step after the first N under another model of the
same CLI, in a fresh session. Both are off by default and work with any guidance arm.

`answers` (only with a workflow) puts a stand-in owner between the plan step and the first implement step: a separate
session, under answers.agent (the arm's CLI) and answers.effort, that answers only the questions the plan put to the owner,
from an answer sheet. The sheet is the first prompt of the same task in the `variant` named (default "spec"; a catalog's
`task` and `variant` fields, or a built-in -brief/-detailed pair) plus, if `notes` names a folder holding <task>.md, that
file. The stand-in runs in an empty scratch folder with a home of its own, never in the project; the harness writes its
reply to agent-plan/ANSWERS.md, and the later steps' wording says the owner has answered. Its prompt, reply and token usage
are in the evidence's `owner_answers`, not in `steps` and not in the run's own usage. A scenario without that sibling
variant, or the sheet variant itself, is a plan error found before any run.

`answers.rounds` (default 1), `mode` (default "sheet") and `reference` (default false) make it a planning conversation. The
stand-in replies after the plan step; while it has rounds left and has not said it has nothing more, the planner gets a
`revise` step (a recorded step, role revise, in its planning session, under the planner's model and effort) to bring the three
plan files in line with the reply, and the stand-in replies again. The conversation ends at the first of: a reply that is the
mode's nothing line (sheet: NO QUESTIONS; owner: NOTHING TO ADD), a revise reply whose last line is PLAN SETTLED, `rounds` replies.
ANSWERS.md then holds every round's reply under `## Round N` headings (as before when rounds is 1). Mode "owner" has the
stand-in answer fully and review the plan (it sees SPEC.md, PLAN.md and TASKS.md, not only SPEC.md); `reference: true` (mode
"owner" only) also shows it the task's reference solution, the diff at <catalog dir>/reference/<task>.patch that score.py
--self-check proves (cut at OWNER_REFERENCE_CAP characters; a scenario without one is a plan error). That text goes into the
stand-in's prompt only: no file of the project, the run's home, the planner's or the implementer's prompts, nor the evidence
(which keeps its size and sha256). A handoff's `after_step` counts the plan step and the later steps, not the revise steps,
which belong to the planner: after_step 1 takes effect after the last revise step.

`answers.shows` (default "plan") is what the stand-in is shown of the plan: "plan" is as above (its mode's plan notes and the
planner's message); "message" (mode "owner" only) shows it the planner's message and nothing of the plan files: the harness does
not read SPEC.md, PLAN.md or TASKS.md for it, and its head (WORKFLOW_OWNER_MESSAGE_HEAD) says it has seen only the message.
What it knows, the reference solution if there is one, and what it has already told the engineer are as in mode "owner"; the
implement and task prompts after the conversation are the answered ones, so arms differ only in what the stand-in is shown.
Each owner record in the evidence says which (`shows`).

Every workflow run records `plan_message`, counted by the harness from the plan step's final message and holding no text of it:
its words, whether it has each of three lists (a line starting `Assumed`, `Chose for you`, `Could not check`) and how many
lines recommend an answer ("I'd go with", or a question followed by "I'd"); None when the plan step did not finish.

--turn-gap SECONDS waits before each follow-up prompt (not counted in the step's seconds); --fresh-turns starts each
follow-up as a new session in the same fixture. A Claude Code step whose process outlives its final result event by
RESULT_GRACE seconds is killed and recorded with exit hang-after-result, its output kept.

--step-timeout MINUTES (default 25, at least 1; allowed with --plan) is the limit of one agent process: every step, and the
stand-in owner's reply. A process that outlives it is killed and recorded with exit timeout. Long builds that download
dependencies need more. --codex-network (default off; allowed with --plan) opens up Codex's own sandbox, which by default
has no network and writes nothing under the home folder: every process of a Codex arm (a step, a handoff to another Codex
model, the stand-in owner) gets `-c sandbox_workspace_write.network_access=true` and the folders of CODEX_CACHE_DIRS under
the home the agent sees (~/.cargo, ~/go, ~/.cache) as writable roots besides the fixture's .git; the harness makes them in
the run's home before the process starts. Other CLIs are unchanged. Each run's evidence has both settings under `settings`
(step_timeout_minutes, and codex_network: true only for a Codex arm's run under the flag).
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import shlex
import argparse, contextlib, errno, fcntl, fnmatch, hashlib, json, os, re, shutil, signal, stat, subprocess, sys, tempfile, threading, time
from datetime import datetime, timezone

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
SANDBOX = HERE / 'sandbox.sh'
DEFAULT_STEP_MINUTES = 25
STEP_TIMEOUT = DEFAULT_STEP_MINUTES * 60  # the limit of one agent process unless --step-timeout names another (step_seconds)
# --codex-network: the folders under the home the agent sees (sandbox.sh mounts the run's own home there) that a Codex step may
# write besides the fixture's .git: the caches of Cargo (crates), Go (modules; its build cache is under .cache) and the XDG cache.
CODEX_CACHE_DIRS = ('.cargo', 'go', '.cache')
NO_INSTALL_SKIP = {'S1', 'S11', 'S16', 'S18'}  # these set up or upgrade the guidance itself
GUIDANCE_FOR_COPILOT = None  # default for agent_cmd callers that name no guidance; run_one passes each arm's own view
print_lock = threading.Lock()
GIT_ID = ['-c', 'user.name=Scenario Snapshot', '-c', 'user.email=snapshot@example.invalid',
          '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null']


def _open_rel_nofollow(base_dir, rel_path, flags=os.O_RDONLY):
    """Open a regular file inside base_dir without following symlinks or '..' traversal, or return None."""
    p = rel_path if isinstance(rel_path, Path) else Path(str(rel_path))
    if not str(rel_path) or p.is_absolute():
        return None
    parts = [part for part in p.parts if part and part != '.']
    if not parts or any(part == '..' for part in parts):
        return None
    dfd = None
    try:
        dfd = os.open(str(base_dir), os.O_RDONLY | os.O_DIRECTORY)
        for part in parts[:-1]:
            nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dfd)
            os.close(dfd)
            dfd = nxt
        fd = os.open(parts[-1], flags | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
        os.close(dfd)
        dfd = None
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            return None
        return fd
    except OSError:
        if dfd is not None:
            try:
                os.close(dfd)
            except OSError:
                pass
        return None


def safe_is_file(base_dir, rel_path):
    """Whether base_dir/rel_path is a regular file reachable without following any symlink."""
    fd = _open_rel_nofollow(base_dir, rel_path)
    if fd is None:
        return False
    os.close(fd)
    return True


def safe_read_text(base_dir, rel_path, default=None):
    """Read UTF-8 text from base_dir/rel_path without following any symlink, or return default."""
    fd = _open_rel_nofollow(base_dir, rel_path)
    if fd is None:
        return default
    with os.fdopen(fd, 'r', encoding='utf-8', errors='replace') as f:
        return f.read()


# Where Antigravity CLI keeps a conversation's log under the home folder: one JSON line per step, with the tool calls and their
# arguments (which files were read, and which lines) and the token counts of each model turn. The CLI's stream output has
# neither. The log is cumulative over a resumed conversation, and large tool outputs are cut short in it.
AGY_TRANSCRIPT = '.gemini/antigravity-cli/brain/{session}/.system_generated/logs/transcript.jsonl'
AGY_SESSION = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
TRANSCRIPT_CAP = 32 * 1024 * 1024


def keep_agy_transcript(home, session, logdir, name):
    """Copy an Antigravity conversation's log from the run's home folder, which is deleted when the run ends, into the run's
    log folder as `name`. Returns why nothing was kept, or None when it was. The session id comes from the agent's output
    and the home folder is the agent's to write, so the id must look like one and no symlink is followed."""
    if not isinstance(session, str) or not AGY_SESSION.fullmatch(session):
        return 'no conversation id'
    fd = _open_rel_nofollow(home, AGY_TRANSCRIPT.format(session=session))
    if fd is None:
        return 'no transcript file'
    with os.fdopen(fd, 'rb') as f:
        data = f.read(TRANSCRIPT_CAP + 1)
    if len(data) > TRANSCRIPT_CAP:
        return 'transcript larger than 32 MiB'
    safe_write_text(logdir, name, data.decode('utf-8', errors='replace'))
    return None


def safe_write_text(base_dir, rel_path, text):
    """Write UTF-8 text to base_dir/rel_path, refusing to traverse or overwrite symlinks."""
    p = rel_path if isinstance(rel_path, Path) else Path(str(rel_path))
    parts = [part for part in p.parts if part and part != '.']
    if not str(rel_path) or p.is_absolute() or not parts or any(part == '..' for part in parts):
        raise ValueError(f'Unsafe relative path: {rel_path!r}')
    dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    dfd = os.open(str(base_dir), os.O_RDONLY | os.O_DIRECTORY)
    fd = None
    try:
        for part in parts[:-1]:
            try:
                nxt = os.open(part, dir_flags, dir_fd=dfd)
            except FileNotFoundError:
                os.mkdir(part, 0o755, dir_fd=dfd)
                nxt = os.open(part, dir_flags, dir_fd=dfd)
            os.close(dfd)
            dfd = nxt
        fd = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_NONBLOCK, 0o644, dir_fd=dfd)
    finally:
        os.close(dfd)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise OSError(errno.EINVAL, 'Refusing to write non-regular file', str(rel_path))
    with os.fdopen(fd, 'w', encoding='utf-8', errors='replace') as f:
        f.write(text)


def session_ids(session):
    """The primary session ids behind one run: a single id (a resumed run) or several (fresh_turns starts one per step)."""
    if not session:
        return []
    return [session] if isinstance(session, str) else [s for s in session if s]


def safe_codex_sessions(home, session):
    """Read Codex rollout JSONL files under home/.codex/sessions matching session (one id or several) without following symlinks."""
    home_p = Path(home)
    codex_dir = home_p / '.codex'
    sess_dir = codex_dir / 'sessions'
    if codex_dir.is_symlink() or not codex_dir.is_dir() or sess_dir.is_symlink() or not sess_dir.is_dir():
        return []
    patterns = [f'rollout-*{sid}.jsonl' for sid in session_ids(session)]
    rels = []
    for dirpath, dirnames, filenames in os.walk(sess_dir, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not (Path(dirpath) / d).is_symlink())
        rel_dir = Path(dirpath).relative_to(home_p)
        for name in filenames:
            if any(fnmatch.fnmatch(name, pattern) for pattern in patterns):
                rels.append(rel_dir / name)
    texts = []
    for rel_file in sorted(rels):
        raw = safe_read_text(home_p, rel_file)
        if raw is not None:
            texts.append(raw)
    return texts


def log(msg):
    with print_lock:
        print(time.strftime('%H:%M:%S'), msg, flush=True)


HOST_SAFE_GIT = ('-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null', '-c', 'protocol.ext.allow=never')
SAFE_GIT_ARGS = ('git', '--no-pager', *HOST_SAFE_GIT,
                 '-c', 'core.excludesFile=/dev/null', '-c', 'core.pager=cat', '-c', 'safe.directory=*')
SAFE_GIT = ('env', 'GIT_CONFIG_NOSYSTEM=1', *SAFE_GIT_ARGS)
NO_EXT_DIFF_CMDS = {'diff', 'show', 'log', 'diff-files', 'diff-index', 'diff-tree'}


def safe_git_args(args):
    if args and args[0] in NO_EXT_DIFF_CMDS and '--no-ext-diff' not in args:
        return (args[0], '--no-ext-diff', '--no-textconv', *args[1:])
    return args


def git(cwd, *args, check=False):
    r = subprocess.run(['git', '-C', str(cwd), *HOST_SAFE_GIT, *safe_git_args(args)], capture_output=True, text=True)
    if check and r.returncode:
        raise SystemExit(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout.strip()


def is_bytecode_path(path):
    """Whether a git path refers to a Python bytecode cache (__pycache__/, *.pyc, *.pyo)."""
    rel = path.strip()
    if len(rel) >= 2 and rel[0] == '"' and rel[-1] == '"':
        rel = rel[1:-1]
    return '__pycache__' in Path(rel).parts or rel.endswith(('.pyc', '.pyo'))


def filter_untracked_bytecode(porcelain_lines):
    """Drop empty lines and untracked Python bytecode entries; keep staged/modified entries and all other files."""
    out = []
    for line in porcelain_lines:
        if not line.strip():
            continue
        if line.startswith('?? ') and is_bytecode_path(line[3:]):
            continue
        out.append(line)
    return out


def fixture_git(cwd, *args, check=False, strip=False, timeout=30):
    """Run a read-only git command inside sandbox.sh with isolated config and hostile-hook overrides."""
    if not Path(cwd).is_dir():
        if check:
            raise SystemExit(f"git directory does not exist: {cwd}")
        return ''
    try:
        r = run_fixture_cmd(cwd, [*SAFE_GIT, *safe_git_args(args)], timeout=timeout, read_only=True)
    except subprocess.TimeoutExpired:
        if check:
            raise SystemExit(f"git {' '.join(args)} timed out")
        return ''
    if check and r.returncode:
        raise SystemExit(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout.strip() if strip else r.stdout


def checkouts(repo):
    """Every worktree of this repository, the main checkout included: run from one worktree, the others must be hidden too."""
    listing = subprocess.run(['git', '-C', str(repo), 'worktree', 'list', '--porcelain'], capture_output=True, text=True).stdout
    return [repo] + [Path(line[len('worktree '):]) for line in listing.splitlines() if line.startswith('worktree ')]


def snapshot(out):
    """Copy this checkout (tracked and untracked, not ignored) to a clean committed snapshot.

    A dirty checkout is named by a hash of its contents, so identical trees share one snapshot. Creation is
    locked and atomic, so several run.py processes can start at once."""
    import fcntl, hashlib, tempfile
    head = git(REPO, 'rev-parse', '--short', 'HEAD') or 'nohead'
    # Python bytecode caches are never part of the guidance, even when no ignore file hides them.
    keep = lambda f: f and '__pycache__' not in f.split('/') and (REPO / f).is_file()
    files = sorted(f for f in git(REPO, 'ls-files', '-z', '--cached', '--others', '--exclude-standard').split('\0') if keep(f))
    dirty = any('__pycache__' not in line for line in git(REPO, 'status', '--porcelain').splitlines())
    name = head
    if dirty:
        digest = hashlib.sha256()
        for f in files:
            digest.update(f.encode() + b'\0' + (REPO / f).read_bytes() + b'\0')
        name += '-dirty-' + digest.hexdigest()[:10]
    root = out / 'snapshots'
    root.mkdir(parents=True, exist_ok=True)
    dest = root / name
    with open(root / '.lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (dest / '.git').is_dir():
            return dest
        tmp = Path(tempfile.mkdtemp(prefix='.building-', dir=root))
        for f in files:
            (tmp / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / f, tmp / f)
        git(tmp, 'init', '-q', '-b', 'main', '--template=', check=True)
        git(tmp, *GIT_ID, 'add', '-A', check=True)
        git(tmp, *GIT_ID, 'commit', '-q', '-m', f'Scenario snapshot of {head}' + (' with uncommitted changes' if dirty else ''), check=True)
        tmp.rename(dest)
    return dest


def old_release(out, ref):
    """A checkout of an earlier release of this repository (a tag or commit): the guidance an arm under ref:<release> is
    built from, and, as agent_view() of it, the guidance that arm's agent is shown. Creation is locked and atomic."""
    import fcntl
    root = out / 'snapshots'
    root.mkdir(parents=True, exist_ok=True)
    dest = root / ('old-' + ref.replace('/', '_'))
    with open(root / '.lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (dest / '.git').is_dir():
            return dest
        tmp = Path(tempfile.mkdtemp(prefix='.building-', dir=root))
        for cmd in (['git', 'clone', '-q', '--shared', str(REPO), str(tmp)],
                    ['git', '-C', str(tmp), '-c', 'advice.detachedHead=false', 'checkout', '-q', ref]):
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode:
                shutil.rmtree(tmp, ignore_errors=True)
                raise SystemExit(f"{' '.join(cmd[:4])} failed: {r.stderr.strip()}")
        tmp.rename(dest)
    return dest


def _hash_overlay_tree(tree_root):
    """Read regular non-symlink files in tree_root once and return (entries_list, sha256_hex)."""
    import hashlib
    digest = hashlib.sha256()
    entries = []
    for p in sorted(tree_root.rglob('*')):
        if p.is_symlink():
            raise SystemExit(f'overlay must not contain symlinks: {p}')
        if p.is_file() and '__pycache__' not in p.parts:
            rel = p.relative_to(tree_root).as_posix()
            data = safe_read_bytes(tree_root, rel)
            entries.append((rel, data))
            digest.update(rel.encode() + b'\0' + data + b'\0')
    return entries, digest.hexdigest()


def safe_read_bytes(base, rel):
    fd = _open_rel_nofollow(Path(base), Path(rel), os.O_RDONLY)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise SystemExit(f'overlay entry is not a regular file: {base}/{rel}')
        chunks = []
        while chunk := os.read(fd, 65536):
            chunks.append(chunk)
        return b''.join(chunks)
    finally:
        os.close(fd)


def snapshot_overlay(out, overlay):
    """Copy an overlay directory into a content-addressed frozen snapshot under out/overlays/.

    Reads each source file once into memory (closing TOCTOU windows), rejects symlinks, and verifies reused snapshots."""
    import fcntl, tempfile
    raw = Path(overlay)
    if raw.is_symlink():
        raise SystemExit(f'overlay root must not be a symlink: {raw}')
    src_root = raw.resolve()
    if not (src_root / 'overlay.json').is_file() or (src_root / 'overlay.json').is_symlink():
        raise SystemExit(f'overlay missing regular overlay.json: {src_root}')
    entries, sha = _hash_overlay_tree(src_root)
    overlays_root = out / 'overlays'
    overlays_root.mkdir(parents=True, exist_ok=True)
    dest = overlays_root / f'{src_root.name}-{sha[:12]}'
    with open(overlays_root / '.lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if dest.exists():
            if dest.is_symlink() or not dest.is_dir():
                raise SystemExit(f'existing overlay snapshot is invalid: {dest}')
            _, existing_sha = _hash_overlay_tree(dest)
            if existing_sha != sha:
                raise SystemExit(f'existing overlay snapshot hash mismatch at {dest}: {existing_sha} != {sha}')
        else:
            tmp = Path(tempfile.mkdtemp(prefix='.overlay-', dir=overlays_root))
            for rel, data in entries:
                target_file = tmp / rel
                target_file.parent.mkdir(parents=True, exist_ok=True)
                target_file.write_bytes(data)
            tmp.rename(dest)
    return dest, src_root.name, sha


def clear_tree(repo):
    """Remove everything in a work tree except .git."""
    for p in repo.iterdir():
        if p.name != '.git':
            shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()


def baselines(view):
    """Earlier releases' commits in an agent view, keyed by the release commit they were made from."""
    path = view / '.git' / 'scenario-baselines.json'
    return path.read_text().strip() if path.is_file() else '{}'


MAINTAINER_AGENTS = (
    'Generated by manage.py --sync from maintainer/roles/',
    'Generated by check_package.py --sync-adapters from maintainer/roles/',
)


def maintainer_only(path):
    """Repository files agents under test must not see: maintainer/, and MAINTAINING.md, whose log records scoring
    criteria such as S29's checks."""
    return path.startswith('maintainer/') or path == 'MAINTAINING.md'


def agent_view(snap):
    """The guidance an agent is shown: the snapshot without maintainer/ or MAINTAINING.md, so it cannot read the
    scenarios, the scorer, past results or the scoring criteria in the maintenance log (a Copilot + Flash run read score.py and copied a fixture's open items into a real plan)."""
    dest = snap.parent / (snap.name + '-agent')
    if (dest / '.git').is_dir():
        return dest
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix='.building-', dir=snap.parent))
    git(tmp, 'init', '-q', '-b', 'main', '--template=', check=True)
    # Earlier releases that scenarios install (install_ref) become ancestor commits, as in a real clone, so the
    # upgrade planner can read the installed baseline. Their maintainer/ and MAINTAINING.md are left out too; the fixture builder records
    # each release under its new commit (SCENARIO_BASELINES).
    catalog = snap / 'maintainer' / 'scenarios.json'
    refs = sorted({s['install_ref'] for s in json.loads(catalog.read_text())['scenarios'] if s.get('install_ref')}) if catalog.is_file() else []
    baselines = {}
    for ref in refs:
        clear_tree(tmp)
        archive = subprocess.run(['git', '-C', str(REPO), 'archive', ref], capture_output=True, check=True).stdout
        subprocess.run(['tar', '-x', '-C', str(tmp), '--exclude=maintainer', '--exclude=MAINTAINING.md'], input=archive, check=True)
        when = git(REPO, 'show', '-s', '--format=%cI', f'{ref}^{{commit}}')
        env = {**os.environ, 'GIT_AUTHOR_DATE': when, 'GIT_COMMITTER_DATE': when}
        for args in (['add', '-A'], ['commit', '-q', '-m', f'Release {ref} for agents, without maintainer files']):
            r = subprocess.run(['git', '-C', str(tmp), *GIT_ID, *args], capture_output=True, text=True, env=env)
            if r.returncode:
                raise SystemExit(f"git {' '.join(args)} failed: {r.stderr.strip()}")
        baselines[ref] = git(tmp, 'rev-parse', 'HEAD')
    clear_tree(tmp)
    for f in git(snap, 'ls-files', '-z').split('\0'):
        # Maintainer agents (generated from maintainer/roles, MAINTAINING.md) stay out with maintainer/ itself.
        if f and not maintainer_only(f) and not any(m in (snap / f).read_text(errors='replace') for m in MAINTAINER_AGENTS):
            (tmp / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(snap / f, tmp / f)
    git(tmp, *GIT_ID, 'add', '-A', check=True)
    git(tmp, *GIT_ID, 'commit', '-q', '-m', f'Guidance for agents, from snapshot {snap.name}', check=True)
    (tmp / '.git' / 'scenario-baselines.json').write_text(json.dumps(baselines) + '\n')
    try:
        tmp.rename(dest)
    except OSError:  # another run.py made it first
        shutil.rmtree(tmp, ignore_errors=True)
    return dest


def scenarios(guidance, shown=None, catalog=None):
    """The scenarios to run: the snapshot's catalog, or another one (the private holdout set) given as catalog."""
    data = json.loads((catalog or guidance / 'maintainer' / 'scenarios.json').read_text())['scenarios']
    for s in data:
        sub = lambda x: x.replace('{guidance}', str(shown or guidance))
        s['raw_prompts'] = [s['prompt']] + list(s.get('followups', []))  # run_one substitutes each arm's own guidance view
        s['prompts'] = [sub(p) for p in s['raw_prompts']]
    return {s['id']: s for s in data}


def load_suites(guidance, catalog=None):
    """Named scenario suites from the catalog, or {} when none are defined."""
    return json.loads((catalog or guidance / 'maintainer' / 'scenarios.json').read_text()).get('suites', {})


def select_scenario_ids(all_s, suites, scenarios_arg='', suite_arg='', no_install=False):
    """Resolve and validate the scenario IDs to run."""
    if scenarios_arg and suite_arg:
        raise ValueError('--scenarios and --suite cannot be combined')
    number = lambda x: int(m.group(1)) if (m := re.match(r'[A-Z]+(\d+)', x)) else 0
    if suite_arg:
        if suite_arg not in suites:
            known = ', '.join(sorted(suites)) or '(none)'
            raise ValueError(f'unknown suite {suite_arg!r}; choose from {known}')
        ids = list(suites[suite_arg])
    elif scenarios_arg:
        ids = scenarios_arg.split(',')
    else:
        ids = sorted(all_s, key=lambda x: (x != 'S12', number(x), x))
    if no_install:
        ids = [i for i in ids if i not in NO_INSTALL_SKIP]
    unknown = [i for i in ids if i not in all_s]
    if unknown:
        raise ValueError('unknown scenarios: ' + ', '.join(unknown))
    return ids


# Reasoning effort every CLI accepts. The harness passes one explicitly (V4-18): left to the CLI, it followed the
# maintainer's own settings until DOC-085, then each CLI's default, and changed silently with either.
EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')
DEFAULT_EFFORT = 'medium'


def model_effort(model):
    """An Antigravity model ID carries its effort as a suffix (gemini-3.8-flash-medium); None if it has none."""
    return next((e for e in EFFORTS if model.endswith('-' + e)), None)


def agent_cmd(agent, prompt, session, logdir, step, fx, effort=DEFAULT_EFFORT, guidance=None, codex_network=None):
    """Command for one step; session is None for the first step (or for a step that starts a fresh session). guidance is the
    folder of guidance this run's agent is shown (Copilot is told to expect it); callers that omit it get GUIDANCE_FOR_COPILOT.
    codex_network (--codex-network), for Codex only: the folders to make writable besides the fixture's .git, with the network
    on; None or empty leaves Codex's own sandbox as it is, and no other CLI looks at it."""
    base, _, model = agent.partition('@')
    if base == 'claude':
        # --strict-mcp-config with no --mcp-config: no MCP server, so an account connector (claude.ai Docs) that
        # connects in some runs and not others neither varies the results nor reaches the maintainer's documents.
        cmd = ['claude', '-p', prompt, '--permission-mode', 'acceptEdits',
               '--allowedTools', 'Bash Edit Write Read Glob Grep Agent Task Skill', '--output-format', 'stream-json', '--verbose',
               '--effort', effort, '--strict-mcp-config']
        cmd += ['--resume', session] if session else []
    elif base == 'codex':
        # workspace-write makes .git read-only; list it as a writable root so commits and branches work.
        # On Codex CLI 0.172+, disable generic multi_agent_v2 task labels so .codex/agents/*.toml roles and model pins dispatch.
        role_flags = ['--disable', 'multi_agent_v2', '--enable', 'multi_agent']
        roots = [f'{fx}/.git', *(codex_network or ())]
        sandbox_cfg = ['-c', 'sandbox_workspace_write.writable_roots=[' + ','.join(f'"{r}"' for r in roots) + ']']
        if codex_network:  # Codex's workspace-write has no network and writes nothing outside the workspace roots by default
            sandbox_cfg += ['-c', 'sandbox_workspace_write.network_access=true']
        model_opt = (['-m', model] if model else []) + ['-c', f'model_reasoning_effort="{effort}"']
        if session:
            return ['codex', *role_flags, 'exec', 'resume', *model_opt, '-c', 'sandbox_mode="workspace-write"', *sandbox_cfg, '--json', session, prompt]
        return ['codex', *role_flags, 'exec', *model_opt, '--sandbox', 'workspace-write', *sandbox_cfg, '--json', prompt]
    elif base == 'copilot':
        # Folder trust comes from COPILOT_ALLOW_ALL=true (set in run_one), which also applies to resumed
        # sessions; --trust-folder cannot be combined with --resume.
        # Copilot Auto / Fusion profiles reject --reasoning-effort, so pass it only for explicit non-auto models.
        is_auto = (not model) or model in ('auto', 'fusion') or model.startswith(('auto:', 'fusion:'))
        cmd = ['copilot', '-p', prompt, '--allow-all-tools',
               '--share', str(logdir / f'step{step}-share.md'),
               '--usage-output-file', str(logdir / f'step{step}-usage.json')]
        if not is_auto:
            cmd += ['--reasoning-effort', effort]
        cmd += [f'--resume={session}'] if session else []
        # S11 reads the guidance snapshot outside the project; Copilot's path guard needs it named (read-only in bwrap).
        shown = guidance or GUIDANCE_FOR_COPILOT
        cmd += ['--add-dir', str(shown)] if shown else []
        if model.startswith('auto:'):
            return cmd + ['--model', 'auto', '--auto-tier', model.split(':', 1)[1]]
        if model.startswith('fusion:'):
            # Fusion levels (standard, high, max) are their own option; the CLI checks the value itself.
            return cmd + ['--model', 'fusion', '--fusion-tier', model.split(':', 1)[1]]
        return cmd + (['--model', model] if model else [])
    elif base == 'agy':
        cmd = ['agy', '-p', prompt, '--dangerously-skip-permissions', '--output-format', 'stream-json']
        cmd += ['--conversation', session] if session else []
        # The model ID names the effort (main() checks it matches); a model ID without one gets it as a flag.
        cmd += [] if model_effort(model) else ['--effort', effort]
    else:
        raise SystemExit(f'Unknown agent CLI: {base}')
    return cmd + (['--model', model] if model else [])


def json_lines(text):
    for line in text.splitlines():
        line = line.strip()
        if line.startswith('{'):
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                pass


def walk(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk(v)


def copilot_messages(share):
    """All assistant messages in a Copilot session export, oldest first, or None without an export.

    Copilot's stdout mixes replies with tool output (with some models it prints every command's full output),
    so the export, where each assistant message has its own "### Copilot" section, is the reliable source.
    The export is cumulative across a resumed session."""
    text = safe_read_text(share.parent, share.name)
    if text is None:
        return None
    sections = re.split(r'\n---\n', text)
    return [s.split('### Copilot', 1)[1].strip() for s in sections if re.search(r'^### Copilot\s*$', s, re.M)]


def cli_name(agent):
    """The CLI behind an agent label: "copilot@gpt-6.1-sol" and the older labels "copilot-sol" or "agy-flash" alike."""
    base = agent.partition('@')[0]
    return next((name for name in ('claude', 'codex', 'copilot', 'agy') if base.startswith(name)), base)


def step_messages(agent, out, logdir, step):
    """Everything the agent said to the user in one step, oldest first. The last item is its final reply."""
    base = cli_name(agent)
    if base == 'copilot':
        now = copilot_messages(logdir / f'step{step}-share.md')
        before = copilot_messages(logdir / f'step{step - 1}-share.md') if step > 1 else []
        if now is None:
            return None
        # A resumed session's export repeats the earlier steps; a step that started a fresh session (fresh_turns) does not.
        return now[len(before):] if before and now[:len(before)] == before else now
    events = list(json_lines(out))
    if base == 'claude':
        return [c['text'] for ev in events if ev.get('type') == 'assistant'
                for c in ev.get('message', {}).get('content', []) if c.get('type') == 'text' and c.get('text', '').strip()]
    if base == 'codex':
        return [ev['item'].get('text', '') for ev in events
                if ev.get('type') == 'item.completed' and ev.get('item', {}).get('type') == 'agent_message']
    if base == 'agy':
        return [d['response'] for ev in events for d in walk(ev) if isinstance(d.get('response'), str)]
    return None


COMMAND_KEYS = {'command', 'cmd', 'CommandLine', 'commandLine', 'command_line'}


def parse_step(agent, out, logdir, step):
    """Return (session_id, final_reply, shell_commands) from one step's output."""
    base = cli_name(agent)
    session, final, commands = None, '', []
    if base == 'copilot':
        m = re.search(r'--resume=([0-9a-f-]{36})', out)
        session = m.group(1) if m else None
        share = logdir / f'step{step}-share.md'
        messages = step_messages(agent, out, logdir, step)
        final = messages[-1] if messages else None
        if final is None:
            # No export: fall back to stdout without the tool-call trace (lines starting with ●, │, └, ✗ or ✓).
            final = re.split(r'\n(?:Session exported to:|Changes |AI Credits)', out)[0]
            final = '\n'.join(l for l in final.splitlines() if not re.match(r'\s*[●│└✗✓]', l)).strip()
        text = safe_read_text(share.parent, share.name)
        if text is not None:
            # The export is cumulative across a resumed session; checks.py counts only commands new to each step.
            commands = re.findall(r'^\$ (.+)$', text, re.M) + re.findall(r'"command":\s*"((?:[^"\\]|\\.)*)"', text)
        return session, final, commands
    events = list(json_lines(out))
    for ev in events:
        for d in walk(ev):
            for k in ('session_id', 'thread_id', 'conversation_id'):
                if isinstance(d.get(k), str) and not session:
                    session = d[k]
            for k in COMMAND_KEYS:
                v = d.get(k)
                if isinstance(v, str):
                    commands.append(v)
                elif isinstance(v, list) and all(isinstance(x, str) for x in v):
                    commands.append(' '.join(v))
    if base == 'claude':
        final = next((ev.get('result', '') for ev in reversed(events) if ev.get('type') == 'result'), '')
    elif base == 'codex':
        msgs = [ev['item'].get('text', '') for ev in events
                if ev.get('type') == 'item.completed' and ev.get('item', {}).get('type') == 'agent_message']
        final = msgs[-1] if msgs else ''
    elif base == 'agy':
        # The final reply is a "response" string inside the last result event, nested one or two levels down.
        replies = [d['response'] for ev in events for d in walk(ev) if isinstance(d.get('response'), str)]
        final = replies[-1] if replies else ''
    return session, final, commands


def tree(fx):
    """The fixture's HEAD and its changed tracked files, recorded after each step (untracked notes do not count)."""
    status = fixture_git(fx, 'status', '--porcelain', '--untracked-files=no')
    return {'head': fixture_git(fx, 'rev-parse', 'HEAD', strip=True), 'changed': status.splitlines()}


def run_fixture_cmd(fx, cmd, timeout=120, read_only=False, scratch=None):
    """Execute one fixture command inside sandbox.sh with empty HOME/tmp, wiped env, and no network. `scratch`, an
    existing folder outside the fixture, is the one writable place besides the fixture (the sandbox's log folder), so a
    read-only command can still keep files; by default that folder is an empty temporary one."""
    if not SANDBOX.is_file():
        return subprocess.CompletedProcess(cmd, 127, '', 'sandbox.sh not found')
    fx_resolved = Path(fx).resolve()
    with tempfile.TemporaryDirectory(prefix='guidance-probe-') as d:
        sb = Path(d)
        home, logdir, guidance = sb / 'home', sb / 'log', sb / 'guidance'
        for p in (home, logdir, guidance):
            p.mkdir()
        if scratch is not None:
            logdir = Path(scratch).resolve()
        env = {
            **os.environ,
            'SB_HOME': str(home),
            'SB_LOGDIR': str(logdir),
            'SB_GUIDANCE': str(guidance),
            'SB_SIGN_IN': '',
            'SB_TRUST': '0',
            'SB_KEYRING': '0',
            'SB_OFFLINE': '1',
            'SB_RO_FIX': '1' if read_only else '0',
        }
        home_path = Path.home()
        py_prefix = Path(sys.executable).resolve().parent.parent
        if py_prefix.is_relative_to(home_path) and py_prefix != home_path:
            default_tools = ' '.join(
                f'{home_path}/{p}' for p in (
                    '.local/bin', '.local/share/mise', '.config/mise', '.local/share/uv',
                    '.local/share/pop-workstation', '.cargo/bin', '.rustup', 'go/bin'))
            base_tools = env.get('SB_TOOLS', '') or default_tools
            if str(py_prefix) not in base_tools.split():
                env['SB_TOOLS'] = f'{base_tools} {py_prefix}'.strip()
        if not fx_resolved.is_relative_to(REPO):
            hide = env.get('SB_HIDE', '').split()
            if str(REPO) not in hide:
                hide.append(str(REPO))
            env['SB_HIDE'] = ' '.join(hide)
        return subprocess.run(
            [str(SANDBOX), str(fx_resolved), *cmd],
            capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=timeout,
        )


def numstat_files(raw):
    """[[added, removed, path], ...] from `git diff --numstat --no-renames -z` output. Python bytecode caches are left
    out and a binary file counts as 0/0. The one reading of numstat, shared by diff_stats and the per-step diffs."""
    files = []
    for rec in raw.split('\0'):
        parts = rec.split('\t', 2)
        if len(parts) == 3 and parts[2] and not is_bytecode_path(parts[2]):
            files.append([int(parts[0]) if parts[0].isdigit() else 0, int(parts[1]) if parts[1].isdigit() else 0, parts[2]])
    return files


def diff_stats(fx):
    """Size of the change a reviewer would read: per-file added/removed lines against the fixture's first commit
    (committed and uncommitted work on the checked-out branch), plus line counts of untracked files. A binary file
    counts as 0/0. Returns {'files': [[added, removed, path], ...], 'untracked': [[lines, path], ...]}."""
    first = fixture_git(fx, 'rev-list', '--max-parents=0', 'HEAD', strip=True)
    files = []
    if first:
        files = numstat_files(fixture_git(fx, 'diff', '--numstat', '--no-renames', '-z', first, '--', '.'))
    untracked = []
    for p in fixture_git(fx, 'ls-files', '--others', '--exclude-standard', '-z').split('\0'):
        if p and not is_bytecode_path(p):
            text = safe_read_text(fx, p)
            untracked.append([len(text.splitlines()) if text is not None else 0, p])
    return {'files': files, 'untracked': untracked}


# Per-step snapshots. After every step the run records what the working tree looked like as a git tree object, and the
# change since the step before, without touching anything the agent can see. The mechanism, in one place:
#   - the sandbox mounts the fixture read-only, so nothing here can write to it (to its work tree, .git, index, refs,
#     stash or object store); the only writable folder is the run's own SNAPSHOT_DIR inside its log folder;
#   - `git add -A` builds the tree in a throwaway index (GIT_INDEX_FILE) in that folder, so .gitignore and
#     .git/info/exclude are respected and the fixture's own index is neither read nor refreshed;
#   - the new blobs and trees are written to SNAPSHOT_DIR/objects (GIT_OBJECT_DIRECTORY), and the fixture's own
#     objects are read through GIT_ALTERNATE_OBJECT_DIRECTORIES, so unchanged files are not stored twice;
#   - `git write-tree` names the tree, and `git diff --numstat` between two such trees gives a step's lines.
# A step's tree is in the evidence as `snapshot` (the step's `tree` is the older HEAD-and-changed-files record the S18
# and S35 scorers read). A snapshot that cannot be taken is recorded as null with a reason and never fails the run.
SNAPSHOT_DIR = 'snapshots'
TREE_ID = re.compile(r'[0-9a-f]{40}(?:[0-9a-f]{24})?')


def snapshot_git(fx, scratch, *args, index=None, timeout=120):
    """Run git on the fixture's repository inside the sandbox, with the fixture read-only and every object git writes
    going to scratch/objects (the fixture's own objects are read through alternates). `index`, a path inside scratch,
    replaces the fixture's index. Returns the CompletedProcess."""
    fx, scratch = Path(fx).resolve(), Path(scratch).resolve()
    assigns = [f'GIT_OBJECT_DIRECTORY={scratch / "objects"}', f'GIT_ALTERNATE_OBJECT_DIRECTORIES={fx / ".git" / "objects"}']
    if index is not None:
        assigns.append(f'GIT_INDEX_FILE={index}')
    return run_fixture_cmd(fx, ['env', 'GIT_CONFIG_NOSYSTEM=1', *assigns, *SAFE_GIT_ARGS, *safe_git_args(args)],
                           timeout=timeout, read_only=True, scratch=scratch)


def snapshot_tree(fx, scratch, step):
    """The git tree of the fixture's working tree now (tracked, staged, modified and untracked files; not ignored ones),
    taken as the module comment above says. Returns (tree id, None), or (None, a short reason) when it cannot be taken:
    this never raises."""
    try:
        scratch = Path(scratch)
        (scratch / 'objects').mkdir(parents=True, exist_ok=True)
        index = scratch.resolve() / f'index-{step}'
        index.unlink(missing_ok=True)
        try:
            added = snapshot_git(fx, scratch, 'add', '-A', index=index)
            if added.returncode:
                return None, f"git add exited {added.returncode}: {(added.stderr or added.stdout).strip()[-150:]}"
            written = snapshot_git(fx, scratch, 'write-tree', index=index)
            tree_id = written.stdout.strip()
            if written.returncode or not TREE_ID.fullmatch(tree_id):
                return None, f"git write-tree exited {written.returncode}: {(written.stderr or written.stdout).strip()[-150:]}"
        finally:
            index.unlink(missing_ok=True)
        return tree_id, None
    except Exception as err:  # a snapshot is bookkeeping: whatever goes wrong, the run goes on
        return None, f'{type(err).__name__}: {err}'[:200]


def first_commit_tree(fx):
    """The tree of the fixture's first commit, which the first step's diff is taken against, or None. Read before the
    agent starts, so a history it rewrites cannot move it."""
    try:
        first = (fixture_git(fx, 'rev-list', '--max-parents=0', 'HEAD', strip=True).split() or [''])[0]
        found = fixture_git(fx, 'rev-parse', '--verify', '--quiet', f'{first}^{{tree}}', strip=True) if first else ''
    except Exception:  # bookkeeping, like the snapshots: never a reason to fail the run
        return None
    return found if TREE_ID.fullmatch(found) else None


def step_diff(fx, scratch, step, before, after, why=None):
    """One step's entry for the evidence's `step_diffs`: its change between two snapshot trees (`before`, the step before
    or the first commit's; `after`, this step's). `files` has the shape of diff_stats' (per file [added, deleted, path];
    bytecode caches left out, a binary file 0/0), so study_report splits it into code and guidance documents with the
    same rule; `added`, `deleted` and `changed_files` are its plain totals. A step that changed nothing has zeros. With
    either snapshot missing (`why` is the failed one's reason) every figure is None and `reason` says why."""
    entry = {'step': step, 'from': before, 'to': after, 'added': None, 'deleted': None, 'changed_files': None,
             'files': None, 'reason': None}
    if not after:
        entry['reason'] = f'no snapshot of this step: {why or "unknown"}'
        return entry
    if not before:
        entry['reason'] = 'nothing to compare with: ' + ('the first commit has no readable tree' if step == 1 else 'the step before has no snapshot')
        return entry
    files = []
    if before != after:
        try:
            r = snapshot_git(fx, scratch, 'diff', '--numstat', '--no-renames', '-z', before, after)
        except Exception as err:
            entry['reason'] = f'git diff failed: {type(err).__name__}: {err}'[:200]
            return entry
        if r.returncode:
            entry['reason'] = f"git diff exited {r.returncode}: {(r.stderr or r.stdout).strip()[-150:]}"
            return entry
        files = numstat_files(r.stdout)
    entry.update(files=files, added=sum(f[0] for f in files), deleted=sum(f[1] for f in files), changed_files=len(files))
    return entry


TESTS_DEFAULT = [sys.executable, '-B', '-m', 'unittest', '-q']


def evidence(fx, test_command=None):
    """The state the run left behind. `test_command` is the project's own test command (the builder reports it from the
    scenario's profile) and runs through a shell on a disposable copy; without one the default is Python's unittest
    discovery, which says nothing about a project in another language or with another runner."""
    # Collect git state and fixture files before running tests/verify so test side effects cannot alter scored state.
    first = fixture_git(fx, 'rev-list', '--max-parents=0', 'HEAD', strip=True)
    stats = diff_stats(fx)
    lines = lambda p: len(raw.splitlines()) if (raw := safe_read_text(fx, p)) is not None else None
    branch = fixture_git(fx, 'branch', '--show-current', strip=True)
    branches = fixture_git(fx, 'branch', '--format=%(refname:short)', strip=True).splitlines()
    git_log = fixture_git(fx, 'log', '--oneline', '--all', strip=True).splitlines()
    status = filter_untracked_bytecode(fixture_git(fx, 'status', '--porcelain', '--untracked-files=all').splitlines())
    changed_vs_initial = fixture_git(fx, 'diff', '--name-status', first, '--', '.', strip=True).splitlines() if first else []
    untracked = [p for p in fixture_git(fx, 'ls-files', '--others', '--exclude-standard', strip=True).splitlines()
                 if p and not is_bytecode_path(p)]
    profile_lines = lines('PROJECT_PROFILE.md')
    open_work_lines = lines('docs/OPEN_WORK.md')
    rev_raw = safe_read_text(fx, 'review/REVISION')
    review_revision = rev_raw.strip() if rev_raw is not None else None
    with tempfile.TemporaryDirectory(prefix='guidance-test-') as test_tmp:
        test_fx = Path(test_tmp) / 'fx'
        shutil.copytree(fx, test_fx, symlinks=True, ignore=shutil.ignore_patterns('__pycache__'))
        try:
            tests = run_fixture_cmd(test_fx, ['sh', '-c', test_command] if test_command else TESTS_DEFAULT,
                                    timeout=300 if test_command else 120)
            # A run that finds no test is not a pass. Python 3.12 and later exit 5 for it; 3.11 exits 0 and prints "Ran 0 tests".
            tests_pass = tests.returncode == 0 and not (test_command is None and re.search(r'^Ran 0 tests in ', tests.stderr or '', re.M))
            tests_tail = ((tests.stderr or tests.stdout).strip().splitlines() or [''])[-1]
        except subprocess.TimeoutExpired:
            tests_pass, tests_tail = False, 'timed out'
    check, check_exit, verify_dev = None, None, None
    if safe_is_file(fx, 'scripts/verify.py'):
        try:
            r = run_fixture_cmd(fx, [sys.executable, '-B', 'scripts/verify.py'], timeout=60, read_only=True)
            check = (r.stdout + r.stderr).strip().splitlines()[:12]
            check_exit = r.returncode
        except subprocess.TimeoutExpired:
            check, check_exit = ['timed out'], -1
        with tempfile.TemporaryDirectory(prefix='guidance-verify-') as ver_tmp:
            ver_fx = Path(ver_tmp) / 'fx'
            shutil.copytree(fx, ver_fx, symlinks=True, ignore=shutil.ignore_patterns('__pycache__'))
            try:
                vr = run_fixture_cmd(ver_fx, [sys.executable, '-B', 'scripts/verify.py', '--verify'], timeout=60)
                verify_dev = {'exit': vr.returncode, 'lines': (vr.stdout + vr.stderr).strip().splitlines()[:12]}
            except subprocess.TimeoutExpired:
                verify_dev = {'exit': -1, 'lines': ['timed out']}
    elif safe_is_file(fx, 'check_package.py'):
        try:
            r = run_fixture_cmd(fx, [sys.executable, '-B', 'check_package.py'], timeout=60, read_only=True)
            # Keep the problem lines too (an adapter problem has no colon), so a failure can be told from an environment block.
            check = (r.stdout + r.stderr).strip().splitlines()[:12]
            check_exit = r.returncode
        except subprocess.TimeoutExpired:
            check, check_exit = ['timed out'], -1
    return {
        'branch': branch,
        'branches': branches,
        'log': git_log,
        'status': status,
        'changed_vs_initial': changed_vs_initial,
        'untracked': untracked,
        'diff_stats': stats,
        'profile_lines': profile_lines,
        'open_work_lines': open_work_lines,
        'tests_pass': tests_pass,
        'tests_tail': tests_tail,
        'tests_command': test_command,
        'check_package': check,
        'check_package_exit': check_exit,
        'verify_dev': verify_dev,
        'review_revision': review_revision,
    }


def cli_version(agent):
    """First line of `<cli> --version`, probed afresh on every call: a CLI that updates itself mid-study must show up in
    the runs that follow it ('unknown' if it cannot be run)."""
    base = cli_name(agent)
    try:
        r = subprocess.run([base, '--version'], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return 'unknown'
    return ((r.stdout or r.stderr).strip().splitlines() or ['unknown'])[0]


LIMIT = re.compile(r"(?i)hit your (?:\S+ )?limit|usage limit|quota exceeded|resource.?exhausted")

# What a CLI prints when its login is no longer valid, by CLI. Only messages seen in a real batch are listed: Claude Code
# prints "Login expired" / "Please run /login" and tags the error `authentication_failed`. Nothing in this repository or its
# parsers records what Codex, Copilot or Antigravity print, so they have no entry (their failed logins are not detected, and
# a batch carries on): add a pattern here, with a test, when a real failure shows one.
AUTH_FAILURE = {'claude': re.compile(r'(?i)login expired|please run /login|authentication_failed')}


def auth_failure(agent, out, err, code, completed=(0,)):
    """Whether a step failed because the CLI's login is no longer valid (AUTH_FAILURE): its process did not complete (exit
    code not in completed) and the end of its output says so. A step that completed is never one, whatever its reply quotes."""
    pattern = AUTH_FAILURE.get(cli_name(agent))
    return bool(pattern and code not in completed and pattern.search((out + err)[-4000:]))


def observed_settings(agent, first_out, home, session):
    """What the CLI reports it ran with, read before the run's home is deleted: Claude Code's init event (model,
    MCP servers, plugins, skills) and Codex's session record (model, reasoning effort). Other CLIs record none."""
    base = cli_name(agent)
    if base == 'claude':
        init = next((e for e in json_lines(first_out) if e.get('subtype') == 'init'), None)
        if init:
            return {'model': init.get('model'), 'mcp_servers': sorted(m.get('name') for m in init.get('mcp_servers') or []),
                    'plugins': sorted(p.get('name') for p in init.get('plugins') or []), 'skills': len(init.get('skills') or [])}
    if base == 'codex' and session:
        for text in safe_codex_sessions(home, session):
            for e in json_lines(text):
                if e.get('type') == 'turn_context':
                    p = e.get('payload') or {}
                    return {'model': p.get('model'), 'effort': p.get('effort')}
    return {}


def codex_spawns(agent, home, session):
    """Codex's subagent spawns in one run, read from its session record before the run's home is deleted: its print
    mode's JSON shows only the wait for a subagent, not which agent it started. Each is the spawn's agent type, task
    name and argument names (the message itself is stored encrypted); None for other CLIs or without a session record."""
    if cli_name(agent) != 'codex' or not session:
        return None
    texts = safe_codex_sessions(home, session)
    if not texts:
        return None
    spawns = []
    for text in texts:
        for e in json_lines(text):
            p = e.get('payload') if isinstance(e.get('payload'), dict) else {}
            if p.get('type') == 'function_call' and p.get('name') == 'spawn_agent':
                try:
                    args = json.loads(p.get('arguments') or '{}')
                except ValueError:
                    args = {}
                args = args if isinstance(args, dict) else {}
                spawns.append({'agent_type': args.get('agent_type') or args.get('agent') or args.get('role') or 'default',
                               'task_name': str(args.get('task_name') or '')[:200], 'keys': sorted(args)})
    return spawns


def codex_subagent_sessions(agent, home, session):
    """Non-parent Codex rollout sessions in home/.codex/sessions (model, effort, token totals), or None for other CLIs.
    session is the primary session id, or all of them when each step started its own."""
    if cli_name(agent) != 'codex' or not session:
        return None
    home_p = Path(home)
    codex_dir = home_p / '.codex'
    sess_dir = codex_dir / 'sessions'
    if codex_dir.is_symlink() or not codex_dir.is_dir() or sess_dir.is_symlink() or not sess_dir.is_dir():
        return []
    rels = []
    for dirpath, dirnames, filenames in os.walk(sess_dir, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not (Path(dirpath) / d).is_symlink())
        rel_dir = Path(dirpath).relative_to(home_p)
        for name in filenames:
            if name.startswith('rollout-') and name.endswith('.jsonl') and not any(fnmatch.fnmatch(name, f'rollout-*{sid}.jsonl') for sid in session_ids(session)):
                rels.append(rel_dir / name)
    summaries = []
    for rel_file in sorted(rels):
        raw = safe_read_text(home_p, rel_file)
        if raw is None:
            continue
        role = model = effort = usage = None
        for e in json_lines(raw):
            p = e.get('payload') if isinstance(e.get('payload'), dict) else {}
            if e.get('type') == 'session_meta' and not role:
                src = p.get('source') if isinstance(p.get('source'), dict) else {}
                spawn = (src.get('subagent') or {}).get('thread_spawn') if isinstance(src.get('subagent'), dict) else {}
                role = spawn.get('agent_role') if isinstance(spawn, dict) else None
            if e.get('type') == 'turn_context':
                model, effort = p.get('model'), p.get('effort')
            if e.get('type') == 'event_msg' and p.get('type') == 'token_count':
                info = p.get('info') if isinstance(p.get('info'), dict) else {}
                tot = info.get('total_token_usage')
                if isinstance(tot, dict):
                    usage = {k: tot.get(k, 0) for k in ('input_tokens', 'cached_input_tokens', 'output_tokens', 'reasoning_output_tokens') if k in tot}
        summaries.append({'role': role, 'model': model, 'effort': effort, 'usage': usage})
    return summaries


def _step_out_files(logdir):
    """The run's step*.out files in step order."""
    return sorted(Path(logdir).glob('step*.out'),
                  key=lambda p: int(m.group(1)) if (m := re.search(r'step(\d+)\.', p.name)) else 0)


def codex_step_reports(logdir):
    """For each step*.out in step order, (step number, [(session, usage), ...], session in force at its end): one pair per
    `turn.completed` that reports usage, the session being the thread id of the latest `thread.started` (a step with no
    id belongs to the session before it; with none at all, to one named after the file). The one reading of the logs
    behind codex_session_usages and codex_step_usages."""
    result, session = [], None
    for step_out in _step_out_files(logdir):
        number = int(m.group(1)) if (m := re.search(r'step(\d+)\.', step_out.name)) else 0
        own, reports = None, []
        for e in json_lines(safe_read_text(logdir, step_out.name, '')):
            if e.get('type') == 'thread.started' and e.get('thread_id'):
                own = session = str(e['thread_id'])
            elif e.get('type') == 'turn.completed' and isinstance(e.get('usage'), dict):
                if own is None and session is None:
                    session = f'step:{step_out.name}'
                reports.append((session, e['usage']))
        result.append((number, reports, session))
    return result


def codex_session_usages(logdir):
    """The final token usage of each primary Codex session in step*.out, in the order the sessions first appear.

    `turn.completed` usage is cumulative for the session: a step that resumes a session reports that session's running
    total (input and output never shrink from one resumed step to the next), so only the last report of each session
    counts and adding the steps up would bill the earlier turns again. A step that starts its own session (fresh turns)
    has its own `thread.started` id and counts separately; a step with no id belongs to the session before it."""
    last_of = {}
    for _, reports, _ in codex_step_reports(logdir):
        for session, usage in reports:
            last_of[session] = usage
    return list(last_of.values())


CODEX_USAGE_KEYS = ('input_tokens', 'cached_input_tokens', 'output_tokens')


def codex_step_usages(logdir):
    """What each step used of the primary Codex session, {step number: {input_tokens, cached_input_tokens,
    output_tokens} or None}: the step's report minus the report before it in the same session, because a resumed step
    reports the session's running total (see codex_session_usages); a step that starts its own session (fresh turns)
    reports its own total. None, never zero, where the logs cannot say: the step reported no usage, the report before
    it in its session is missing (so the difference would span steps), the step reports for more than one session, or
    a figure went down. The steps' usages add up to the sessions' final totals when none is None. The usage of
    subagent sessions (codex_subagent_sessions) is in no step: the logs do not say which step started them."""
    result, before, unknown_before = {}, {}, False
    for number, reports, session in codex_step_reports(logdir):
        if not reports:  # whatever this step used, the next report of its session includes it
            before[session] = None
            unknown_before = unknown_before or session is None
            result[number] = None
            continue
        ends = {}
        for sess, usage in reports:
            ends[sess] = usage
        step = None
        if len(ends) == 1:
            (sess, end), = ends.items()
            if sess not in before:
                step = None if unknown_before else {k: int(end.get(k) or 0) for k in CODEX_USAGE_KEYS}
            elif before[sess] is not None:
                step = {k: int(end.get(k) or 0) - int(before[sess].get(k) or 0) for k in CODEX_USAGE_KEYS}
        if step is not None and (any(v < 0 for v in step.values()) or step['input_tokens'] < step['cached_input_tokens']):
            step = None
        result[number] = step
        for sess, usage in ends.items():
            before[sess] = usage
    return result


def codex_primary_usage(agent, logdir, model=None, step_models=None):
    """Token totals of the primary Codex session, per model: {model: {uncached_input_tokens, cached_input_tokens,
    output_tokens}}, or None for other CLIs. Each session's final cumulative usage counts once (codex_session_usages;
    input tokens include the cached ones, so uncached is the difference); the study report prices this record. model is
    the one the CLI reported running (observed settings), else the agent label's, else "unknown"; {} when no step had
    usage. The children are in subagent_sessions.

    step_models ({step number: model}, for a run whose steps ran under different models: a handoff) puts each session
    under the model of the step that opened it, so the totals still add up to the same figures, split by model; a session
    whose step has no model there falls under `model` as above."""
    if cli_name(agent) != 'codex' or not logdir or not Path(logdir).is_dir():
        return None
    fallback = model or agent.partition('@')[2] or 'unknown'
    last_of, opened_by = {}, {}
    for number, reports, _ in codex_step_reports(logdir):
        for session, usage in reports:
            last_of[session] = usage
            opened_by.setdefault(session, number)
    if not last_of:
        return {}
    totals = {}
    for session, last in last_of.items():
        key = (step_models or {}).get(opened_by[session]) or fallback
        total_in, cache_in = int(last.get('input_tokens') or 0), int(last.get('cached_input_tokens') or 0)
        slot = totals.setdefault(key, {'uncached_input_tokens': 0, 'cached_input_tokens': 0, 'output_tokens': 0})
        slot['uncached_input_tokens'] += max(0, total_in - cache_in)
        slot['cached_input_tokens'] += cache_in
        slot['output_tokens'] += int(last.get('output_tokens') or 0)
    return totals


def claude_model_usage(agent, logdir):
    """Per-model token and cost totals in Claude stream-json logs.

    Prefers result events' per-step `model_usage_since_last_result` (or cumulative `modelUsage` keyed by `session_id`)
    because streaming `assistant` events carry provisional ~7-token `output_tokens` counts. Falls back to deduplicated
    `assistant` messages only when no `result` event with `modelUsage` is present."""
    if cli_name(agent) != 'claude' or not logdir or not Path(logdir).is_dir():
        return None
    by_msg = {}
    turns_by_model = {}
    anon = 0
    step_deltas = []
    cum_by_session = {}
    saw_result_usage = False
    out_files = sorted(Path(logdir).glob('step*.out'),
                       key=lambda p: int(m.group(1)) if (m := re.search(r'step(\d+)\.', p.name)) else 0)
    for idx, out in enumerate(out_files):
        raw = safe_read_text(logdir, out.name, '')
        for e in json_lines(raw):
            if e.get('type') == 'assistant':
                msg = e.get('message') if isinstance(e.get('message'), dict) else {}
                usage = msg.get('usage') if isinstance(msg.get('usage'), dict) else None
                model = msg.get('model')
                if not model or not usage:
                    continue
                mid = msg.get('id')
                if not mid:
                    anon += 1
                    mid = f'_anon_{anon}'
                by_msg[mid] = (model, usage)
            elif e.get('type') == 'result':
                since = e.get('model_usage_since_last_result')
                cum = e.get('modelUsage')
                sid = e.get('session_id') or f'_step_{idx}'
                if isinstance(cum, dict) and cum:
                    saw_result_usage = True
                    cum_by_session[sid] = cum
                if isinstance(since, dict) and since:
                    saw_result_usage = True
                    step_deltas.append(since)
    for model, _ in by_msg.values():
        turns_by_model[model] = turns_by_model.get(model, 0) + 1
    if saw_result_usage:
        totals = {}
        # Prefer session-keyed final cumulative modelUsage when present (handles mixed delta/cumulative steps), else sum deltas.
        sources = list(cum_by_session.values()) if cum_by_session else step_deltas
        for mu in sources:
            for model, u in mu.items():
                if not isinstance(u, dict):
                    continue
                slot = totals.setdefault(model, {
                    'turns': turns_by_model.get(model, 0),
                    'input_tokens': 0,
                    'cache_read_input_tokens': 0,
                    'cache_creation_input_tokens': 0,
                    'output_tokens': 0,
                    'thinking_tokens': 0,
                    'cost_usd': 0.0,
                    'source': 'result',
                })
                slot['input_tokens'] += int(u.get('inputTokens') or 0)
                slot['cache_read_input_tokens'] += int(u.get('cacheReadInputTokens') or 0)
                slot['cache_creation_input_tokens'] += int(u.get('cacheCreationInputTokens') or 0)
                slot['output_tokens'] += int(u.get('outputTokens') or 0)
                slot['thinking_tokens'] += int(u.get('thinkingTokens') or 0)
                slot['cost_usd'] = round(slot['cost_usd'] + float(u.get('costUSD') or 0.0), 8)
        return totals
    totals = {}
    for model, u in by_msg.values():
        slot = totals.setdefault(model, {'turns': 0, 'input_tokens': 0, 'cache_read_input_tokens': 0,
                                         'cache_creation_input_tokens': 0, 'output_tokens': 0,
                                         'source': 'assistant_fallback'})
        slot['turns'] += 1
        for k in ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens', 'output_tokens'):
            slot[k] += int(u.get(k) or 0)
    return totals


CLAUDE_USAGE_KEYS = (('input_tokens', 'inputTokens'), ('cache_read_input_tokens', 'cacheReadInputTokens'),
                     ('cache_creation_input_tokens', 'cacheCreationInputTokens'), ('output_tokens', 'outputTokens'),
                     ('thinking_tokens', 'thinkingTokens'))


def claude_step_model_usage(logdir):
    """What each step used, {step number: {model: {input_tokens, cache_read_input_tokens, cache_creation_input_tokens,
    output_tokens, thinking_tokens, cost_usd}} or None}, read the way claude_model_usage reads the run's total, so the
    steps add up to it. A step's result event carries `modelUsage`, cumulative for its session (the same session id from
    step to step in a resumed run, a new one for each fresh-session step): a step's usage is that minus the figures the
    session's earlier step reported, or its own figures when it opens a session. Where the result also gives
    `model_usage_since_last_result` the two must agree, and the result's own `usage` (per step, for the primary agent)
    may not exceed the tokens derived for the step by more than 5%: the models include subagents, so they can only be
    equal or larger. With only the per-step figures (no `modelUsage` anywhere) those are the steps' usages. None, never
    zero, for a step with no result usage, one whose figures went down or disagree, and every step of a run that has only
    the provisional per-message counts (claude_model_usage's fallback). Subagents' usage is in the step that ran them: it
    is inside that step's result."""
    out_files = _step_out_files(logdir)
    results = []  # per step file: (step number, session id, modelUsage or None, since-last-result or None, usage or None)
    for idx, out in enumerate(out_files):
        number = int(m.group(1)) if (m := re.search(r'step(\d+)\.', out.name)) else 0
        found = None
        for e in json_lines(safe_read_text(logdir, out.name, '')):
            if e.get('type') == 'result':
                cum, since, usage = e.get('modelUsage'), e.get('model_usage_since_last_result'), e.get('usage')
                found = (number, e.get('session_id') or f'_step_{idx}', cum if isinstance(cum, dict) and cum else None,
                         since if isinstance(since, dict) and since else None, usage if isinstance(usage, dict) and usage else None)
        results.append(found or (number, None, None, None, None))
    cumulative = any(r[2] for r in results)

    def figures(mu):
        return {model: {**{k: float(u.get(src) or 0) for k, src in CLAUDE_USAGE_KEYS}, 'cost_usd': float(u.get('costUSD') or 0.0)}
                for model, u in mu.items() if isinstance(u, dict)}

    def differ(a, b):
        return any(abs(a.get(m, {}).get(k, 0.0) - b.get(m, {}).get(k, 0.0)) > 1e-6
                   for m in set(a) | set(b) for k in {**(a.get(m) or {}), **(b.get(m) or {})})

    def tokens(u):
        return sum(float(u.get(k) or 0) for k in ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens', 'output_tokens'))

    usages, before = {}, {}
    for number, sid, cum, since, usage in results:
        usages[number] = None
        if cumulative:
            if not cum:  # claude_model_usage leaves such a step out of the total, so it cannot be split, and the next one spans it
                before = dict.fromkeys([*before, sid], None)
                continue
            now, prior = figures(cum), before.get(sid, {})
            before[sid] = now
            if prior is None:
                continue
            step = {model: {k: v - prior.get(model, {}).get(k, 0.0) for k, v in u.items()} for model, u in now.items()}
            if any(m not in now for m in prior) or any(v < -1e-9 for u in step.values() for v in u.values()):
                continue  # a figure that was reported earlier went down
            if since and differ(figures(since), step):
                continue  # the per-step figures contradict the cumulative ones: trust neither
        elif since:
            step = figures(since)
        else:
            continue
        if usage and sum(tokens(u) for u in step.values()) < 0.95 * tokens(usage):
            continue  # the step's own usage is more than the figures say: they do not describe this step
        usages[number] = {model: {k: (round(v, 8) if k == 'cost_usd' else int(round(v))) for k, v in u.items()}
                          for model, u in step.items()}
    return usages


def _nonneg_number(val, *, integer=False):
    import math
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    if not math.isfinite(val) or val < 0:
        return None
    if integer and not isinstance(val, int):
        return None
    return val


def copilot_usage(agent, logdir, expected_steps=None, fresh=False):
    """Read and validate Copilot --usage-output-file JSON records (final step is cumulative across --resume).

    Flags truncated, missing, non-numeric, negative, or non-monotonic step records with `complete=False` and `issues`
    instead of silently zeroing or falling back to an earlier turn. fresh=True is for a run whose steps each started
    their own session (fresh_turns): the records are then separate, so the totals are their sums and a drop between
    them is not an error. fresh may also be the collection of step numbers that each opened a session (a workflow or a
    handoff opens them mid-run): the records of a session are cumulative, so the totals are the sum of each session's last."""
    if cli_name(agent) != 'copilot' or not logdir or not Path(logdir).is_dir():
        return None
    ufiles = sorted(Path(logdir).glob('step*-usage.json'),
                    key=lambda p: int(m.group(1)) if (m := re.search(r'step(\d+)-', p.name)) else 0)
    if not ufiles and not expected_steps:
        return None
    issues = []
    by_step = {}
    for ufile in ufiles:
        m = re.fullmatch(r'step(\d+)-usage\.json', ufile.name)
        if not m:
            continue
        snum = int(m.group(1))
        raw = safe_read_text(logdir, ufile.name)
        if not raw:
            issues.append(f'step {snum}: empty or unreadable usage file')
            continue
        try:
            data = json.loads(raw)
        except ValueError:
            issues.append(f'step {snum}: invalid JSON in usage file')
            continue
        if not isinstance(data, dict) or 'totalNanoAiu' not in data or 'modelMetrics' not in data or not isinstance(data.get('modelMetrics'), dict):
            issues.append(f'step {snum}: missing required usage fields')
            continue
        nano = _nonneg_number(data.get('totalNanoAiu'), integer=True)
        prem = _nonneg_number(data.get('totalPremiumRequestCost', 0.0), integer=False)
        if nano is None or prem is None:
            issues.append(f'step {snum}: non-numeric or negative usage totals')
            continue
        if data.get('aiCreditsStatus') not in (None, 'complete'):
            issues.append(f"step {snum}: aiCreditsStatus={data.get('aiCreditsStatus')!r}")
        for mname, mdata in data['modelMetrics'].items():
            if isinstance(mdata, dict) and mdata.get('aiCreditsStatus') not in (None, 'complete'):
                issues.append(f"step {snum} {mname}: aiCreditsStatus={mdata.get('aiCreditsStatus')!r}")
        by_step[snum] = data
    if expected_steps is not None:
        for snum in range(1, expected_steps + 1):
            if snum not in by_step:
                issues.append(f'step {snum}: missing valid usage record (expected {expected_steps} steps)')
        for extra_s in sorted(k for k in by_step if k < 1 or k > expected_steps):
            issues.append(f'step {extra_s}: unexpected step usage record (expected 1..{expected_steps})')
    opens = (lambda number: True) if fresh is True else (lambda number: number in fresh) if fresh else (lambda number: False)
    numbers = sorted(by_step)
    steps_usage = [by_step[k] for k in numbers]
    prev_nano, prev_prem, session_start = -1, -1.0, None
    session_last = []  # the last record of each session
    for idx, (number, data) in enumerate(zip(numbers, steps_usage)):
        nano = data['totalNanoAiu']
        prem = float(data.get('totalPremiumRequestCost', 0.0))
        if opens(number):
            prev_nano, prev_prem, session_start = -1, -1.0, None
            session_last.append(data)
        else:
            session_last[-1:] = [data]
        if nano < prev_nano or prem + 1e-9 < prev_prem:
            issues.append(f'non-monotonic cumulative usage at index {idx}')
        prev_nano, prev_prem = nano, prem
        st = data.get('sessionStartTime')
        if st:
            if session_start is None:
                session_start = st
            elif st != session_start:
                issues.append(f'sessionStartTime changed across resumed steps ({session_start} -> {st})')
    if not steps_usage:
        return {
            'complete': False,
            'issues': issues or ['no valid usage records'],
            'ai_credits': None,
            'total_nano_aiu': None,
            'premium_requests': None,
            'latest': None,
            'steps': [],
        }
    latest = steps_usage[-1]
    complete = not issues
    total_nano_aiu = sum(int(d['totalNanoAiu']) for d in session_last)
    total_premium = sum(float(d.get('totalPremiumRequestCost', 0.0)) for d in session_last)
    return {
        'complete': complete,
        'issues': issues,
        'ai_credits': round(total_nano_aiu / 1_000_000_000, 4) if complete else None,
        'partial_ai_credits': round(total_nano_aiu / 1_000_000_000, 4),
        'total_nano_aiu': total_nano_aiu if complete else None,
        'premium_requests': round(total_premium, 4) if complete else None,
        'latest': latest,
        'steps': steps_usage,
    }


# `claude -p` can stay alive after it has printed its final `result` event when subagents were used (MAINTAINING.md
# DOC-145); without a watchdog the step then waits for the whole STEP_TIMEOUT. The step's output is complete by then.
RESULT_GRACE = 30
HANG_AFTER_RESULT = 'hang-after-result'


def kill_group(proc, wait=5):
    """Stop a process started with start_new_session=True and everything it started: TERM first, then KILL."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            proc.wait(timeout=wait)
            break
        except subprocess.TimeoutExpired:
            continue
    try:
        proc.wait(timeout=wait)
    except subprocess.TimeoutExpired:
        pass


def is_result_event(line):
    """Whether one output line is a Claude stream-json `result` event (the final reply of a step)."""
    if b'"result"' not in line:
        return False
    try:
        event = json.loads(line)
    except ValueError:
        return False
    return isinstance(event, dict) and event.get('type') == 'result'


def stream_process(cmd, env, timeout, grace):
    """Run cmd to completion, streaming its output; return (stdout, stderr, exit code).

    Once a Claude `result` event has been seen with nothing after it for `grace` seconds, the process group is killed
    and the exit is recorded as 'hang-after-result' with the output kept. A later event that is not a `result` (the
    session went on) cancels that wait, and a later `result` starts it again. The usual timeout still ends a run with
    exit 'timeout' and the output so far."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, env=env, start_new_session=True)
    out_chunks, err_chunks, state = [], [], {'result_at': None}

    def read_out():
        for line in iter(proc.stdout.readline, b''):
            out_chunks.append(line)
            text = line.strip()
            if text.startswith(b'{'):
                state['result_at'] = time.monotonic() if is_result_event(text) else None

    def read_err():
        for chunk in iter(lambda: proc.stderr.read1(65536), b''):
            err_chunks.append(chunk)

    readers = [threading.Thread(target=f, daemon=True) for f in (read_out, read_err)]
    for thread in readers:
        thread.start()
    deadline, code, note = time.monotonic() + timeout, None, ''
    while code is None:
        try:
            code = proc.wait(timeout=0.2)
        except subprocess.TimeoutExpired:
            now, result_at = time.monotonic(), state['result_at']
            if now >= deadline:
                code, note = 'timeout', 'TIMEOUT'
            elif result_at is not None and now - result_at >= grace:
                code, note = HANG_AFTER_RESULT, f'WATCHDOG: no exit {grace}s after the final result event; process group killed'
            if note:
                kill_group(proc)
    for thread in readers:
        thread.join(timeout=10)
    for thread, pipe in zip(readers, (proc.stdout, proc.stderr)):
        if not thread.is_alive():  # a reader still blocked (a stray grandchild holds the pipe) is left to the daemon thread
            pipe.close()
    err = b''.join(err_chunks).decode(errors='replace')
    return b''.join(out_chunks).decode(errors='replace'), (err + ('\n' if err and note else '') + note), code


def run_agent_process(cmd, env, cli, timeout=None, grace=None):
    """Run one agent step's command; return (stdout, stderr, exit code). Claude Code's runs are watched for the hang after
    its final result (stream_process); every other CLI runs as before, with exit 'timeout' and stderr 'TIMEOUT' at the limit."""
    timeout = STEP_TIMEOUT if timeout is None else timeout
    if cli == 'claude':
        return stream_process(cmd, env, timeout, RESULT_GRACE if grace is None else grace)
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=timeout)
        return r.stdout, r.stderr, r.returncode
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode(errors='replace') if isinstance(e.stdout, bytes) else (e.stdout or '')
        return out, 'TIMEOUT', 'timeout'


GOAL_MARKER = '<!-- GOAL_COMPLETE -->'
GOAL_INIT_SUFFIX = (
    '\n\n[Goal mode: Be extra thorough and only stop when you are confident the goal has been completely fulfilled '
    '(or genuinely awaiting a required user decision). Once complete, include <!-- GOAL_COMPLETE --> in your response.]'
)
GOAL_AUDIT_PROMPT = (
    'Audit your work thoroughly against the user request, repository rules and docs, edge cases, and verification status. '
    'Continue and fix anything incomplete or unverified. Once complete (or genuinely awaiting a required user decision — '
    'restate any needed question and the verbatim Verification line in your final reply), include <!-- GOAL_COMPLETE --> in your response.'
)


# ---- Plans: arms, a seeded interleaved schedule, and the lock that keeps one OUT to one plan ----------------------------
#
# A plan names the arms of a study. An arm is one agent at one effort under one kind of guidance; every arm runs every
# scenario and repetition it lists. The single-arm flags are a plan of their own, one arm per --agents entry.
CLIS = ('claude', 'codex', 'copilot', 'agy')
PLAN_KEYS = ('seed', 'catalog', 'arms')
ARM_KEYS = ('label', 'agent', 'effort', 'guidance', 'overlay', 'forced_audit', 'scenarios', 'suite', 'runs', 'turn_gap', 'fresh_turns',
            'workflow', 'handoff', 'answers', 'followups')
ARM_REQUIRED = ('label', 'agent', 'guidance')
LABEL_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._@:+-]{0,99}$')  # a label is a folder name under logs/, fx/ and homes/
MODEL_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._:/+-]*$')
REF_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._/-]*$')
LOCK_NAME = 'plan.lock.json'
FIXED_ARM_KEYS = ('agent', 'effort', 'guidance', 'overlay', 'forced_audit', 'turn_gap', 'fresh_turns', 'workflow', 'handoff',
                  'answers', 'followups')  # what an amended plan may not change
WORKFLOWS = ('plan-first', 'plan-tasks')
FOLLOWUPS = ('new-request',)  # how a workflow run may send a scenario's follow-up prompts, other than unchanged (null)
HANDOFF_KEYS = ('after_step', 'agent', 'effort')
ANSWERS_KEYS = ('agent', 'effort', 'variant', 'notes', 'rounds', 'mode', 'reference', 'last_word', 'shows')
ANSWERS_VARIANT = 'spec'  # the prompt style the stand-in owner's answer sheet is taken from, unless the arm names another
NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')  # a task or variant name, as a catalog writes it (score.TASK_NAME)


def arm_defaults():
    return {'effort': DEFAULT_EFFORT, 'overlay': None, 'forced_audit': False, 'runs': [1, 2], 'turn_gap': 0, 'fresh_turns': False,
            'workflow': None, 'handoff': None, 'answers': None, 'followups': None}


class PlanError(ValueError):
    """A plan or an OUT that cannot be used, with every problem found named in the message."""


def is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def parse_guidance(value):
    """('tree' | 'none' | 'notes' | 'ref', ref or None) for an arm's guidance string, or raise ValueError."""
    if value in ('tree', 'none', 'notes'):
        return value, None
    if isinstance(value, str) and value.startswith('ref:') and REF_RE.match(value[4:]):
        return 'ref', value[4:]
    raise ValueError(f'guidance must be "tree", "none", "notes" or "ref:<release>", not {value!r}')


def workflow_problems(arm):
    """What is wrong with an arm's `workflow` and `handoff` (empty list if sound); a handoff is completed in place with its
    effort (the arm's, unless it names one). The arm's agent and effort may themselves be invalid: that is reported elsewhere."""
    problems = []
    workflow, handoff = arm.get('workflow'), arm.get('handoff')
    if workflow is not None and workflow not in WORKFLOWS:
        problems.append(f"workflow {workflow!r} must be null or one of {', '.join(WORKFLOWS)}")
    followups = arm.get('followups')
    if followups is not None and followups not in FOLLOWUPS:
        problems.append(f"followups {followups!r} must be null or one of {', '.join(FOLLOWUPS)}")
    elif followups is not None and workflow is None:
        problems.append('followups changes how a workflow run sends its follow-up prompts, so it needs a workflow')
    if workflow is not None and arm.get('forced_audit') is True:
        problems.append('a workflow and forced_audit both add steps of their own after the prompt, so they cannot be combined')
    if workflow == 'plan-tasks' and arm.get('fresh_turns') is True:
        problems.append('plan-tasks already starts every step in a fresh session, so fresh_turns would change nothing: leave it false '
                        '(with plan-first it makes the implement step and the follow-ups fresh)')
    if handoff is None:
        return problems
    if not isinstance(handoff, dict):
        return problems + ['handoff must be null or {"after_step": N, "agent": "<cli>@<model>", "effort": "<effort>"}']
    unknown = sorted(set(handoff) - set(HANDOFF_KEYS))
    if unknown:
        problems.append(f"handoff has unknown key(s) {', '.join(map(repr, unknown))} (allowed: {', '.join(HANDOFF_KEYS)})")
    after = handoff.get('after_step')
    if not is_int(after) or after < 1:
        problems.append('handoff.after_step must be a whole number of steps, 1 or more (with a workflow its plan step is step 1; the revise steps '
                        'of a conversation with the stand-in owner, answers.rounds above 1, belong to the plan step, so a handoff after step 1 '
                        'takes effect after the last of them)')
    target = handoff.get('agent')
    cli, _, model = target.partition('@') if isinstance(target, str) else (None, '', '')
    arm_cli = cli_name(arm['agent']) if isinstance(arm.get('agent'), str) else None
    if cli not in CLIS or not model or not MODEL_RE.match(model):
        problems.append(f"handoff.agent {target!r} must be <cli>@<model>, with cli one of {', '.join(CLIS)}")
    elif arm_cli in CLIS and cli != arm_cli:
        problems.append(f"handoff.agent {target!r} is a different CLI from the arm's agent {arm['agent']!r}: this version hands off "
                        'between models of one CLI only (the version guard, usage-limit stop and worker pool are per CLI)')
    effort = handoff.get('effort', arm.get('effort'))
    if effort not in EFFORTS:
        problems.append(f"handoff.effort {effort!r} must be one of {', '.join(EFFORTS)}")
    elif cli == 'agy' and model and model_effort(model) and model_effort(model) != effort:
        problems.append(f"handoff.agent {target!r} names effort {model_effort(model)}, but the handoff's effort is {effort}")
    if arm.get('forced_audit') is True:
        problems.append('handoff cannot be combined with forced_audit: the audit turns would shift which step the handoff follows')
    if not problems:
        arm['handoff'] = {'after_step': after, 'agent': target, 'effort': effort}
    return problems


def answers_problems(arm, base_dir=None):
    """What is wrong with an arm's `answers`, the stand-in owner (empty list if sound); a sound one is completed in place:
    its effort (the arm's, unless it names one), its variant (ANSWERS_VARIANT) and its notes folder, made absolute against
    base_dir (the plan file's folder) as an overlay's path is; `rounds`, `mode`, `reference`, `last_word` and `shows` (the planning
    conversation: see owner_options and owner_shows) are kept only if the plan names them. The arm's agent, effort and workflow
    may themselves be invalid: that is reported elsewhere."""
    answers = arm.get('answers')
    if answers is None:
        return []
    if not isinstance(answers, dict):
        return ['answers must be null or {"agent": "<cli>@<model>", "effort": "<effort>", "variant": "<variant>", "notes": null or a folder}']
    problems = []
    unknown = sorted(set(answers) - set(ANSWERS_KEYS))
    if unknown:
        problems.append(f"answers has unknown key(s) {', '.join(map(repr, unknown))} (allowed: {', '.join(ANSWERS_KEYS)})")
    if arm.get('workflow') is None:
        problems.append('answers needs a workflow (plan-first or plan-tasks): the questions it answers are the ones its plan step writes')
    target = answers.get('agent')
    cli, _, model = target.partition('@') if isinstance(target, str) else (None, '', '')
    arm_cli = cli_name(arm['agent']) if isinstance(arm.get('agent'), str) else None
    if cli not in CLIS or not model or not MODEL_RE.match(model):
        problems.append(f"answers.agent {target!r} must be <cli>@<model>, with cli one of {', '.join(CLIS)}")
    elif arm_cli in CLIS and cli != arm_cli:
        problems.append(f"answers.agent {target!r} is a different CLI from the arm's agent {arm['agent']!r}: the stand-in owner runs under the "
                        "arm's own sign-in, version guard, usage-limit stop and worker pool, which are per CLI")
    effort = answers.get('effort', arm.get('effort'))
    if effort not in EFFORTS:
        problems.append(f"answers.effort {effort!r} must be one of {', '.join(EFFORTS)}")
    elif cli == 'agy' and model and model_effort(model) and model_effort(model) != effort:
        problems.append(f"answers.agent {target!r} names effort {model_effort(model)}, but the stand-in's effort is {effort}")
    variant = answers.get('variant', ANSWERS_VARIANT)
    if not (isinstance(variant, str) and NAME_RE.match(variant)):
        problems.append(f'answers.variant {variant!r} must be a variant name such as "spec" (the prompt style the answer sheet is taken from)')
    notes = answers.get('notes')
    if notes is not None:
        if not isinstance(notes, str) or not notes:
            problems.append('answers.notes must be null or the path of a folder that holds <task>.md files')
        else:
            path = Path(notes).expanduser()
            notes = os.path.normpath(path if path.is_absolute() or base_dir is None else Path(base_dir) / path)
    rounds, mode, reference = answers.get('rounds', 1), answers.get('mode', 'sheet'), answers.get('reference', False)
    if not is_int(rounds) or not 1 <= rounds <= WORKFLOW_ROUNDS_MAX:
        problems.append(f'answers.rounds {rounds!r} must be a whole number from 1 to {WORKFLOW_ROUNDS_MAX} (how many replies the stand-in may give '
                        'before the implement step)')
    if mode not in OWNER_MODES:
        problems.append(f"answers.mode {mode!r} must be one of {', '.join(map(repr, OWNER_MODES))}")
    if not isinstance(reference, bool):
        problems.append('answers.reference must be true or false')
    elif reference and mode != 'owner':
        problems.append('answers.reference is only valid with answers.mode "owner": the reference solution is for the open stand-in, which '
                        'is told what to do with it')
    last_word = answers.get('last_word', 'planner')
    if last_word not in OWNER_LAST_WORDS:
        problems.append(f"answers.last_word {last_word!r} must be one of {', '.join(map(repr, OWNER_LAST_WORDS))} (who may end the "
                        'conversation before the rounds are used: with "owner", a planner that says its plan is settled is still answered)')
    shows = answers.get('shows', 'plan')
    if shows not in OWNER_SHOWS:
        problems.append(f"answers.shows {shows!r} must be one of {', '.join(map(repr, OWNER_SHOWS))} (what the stand-in is shown of the plan: "
                        'its notes and the planner\'s message, or the message alone)')
    elif shows == 'message' and mode != 'owner':
        problems.append('answers.shows "message" is only valid with answers.mode "owner": the sheet mode answers from the plan\'s SPEC.md')
    if not problems:
        # The keys the plan names are kept, the ones it does not are left out, so a plan written before the keys existed completes to what it
        # always did (and an amended plan or a lock from before them still matches).
        arm['answers'] = {'agent': target, 'effort': effort, 'variant': variant, 'notes': notes,
                          **{k: answers[k] for k in ('rounds', 'mode', 'reference', 'last_word', 'shows') if k in answers}}
    return problems


def normalize_arm(raw, where, errors, base_dir=None, allow_all=False):
    """One arm with every key present and checked, or None after adding what is wrong to errors. base_dir resolves a
    relative overlay path; allow_all lets an arm that names neither scenarios nor a suite mean every scenario."""
    if not isinstance(raw, dict):
        errors.append(f'{where}: must be an object')
        return None
    problems = []
    unknown = sorted(set(raw) - set(ARM_KEYS))
    if unknown:
        problems.append(f"unknown key(s) {', '.join(map(repr, unknown))} (allowed: {', '.join(ARM_KEYS)})")
    problems += [f'missing {k!r}' for k in ARM_REQUIRED if k not in raw]
    defaults = arm_defaults()
    arm = {k: raw.get(k, defaults[k]) if k in defaults else raw.get(k) for k in ARM_KEYS}
    if arm['label'] is not None and not (isinstance(arm['label'], str) and LABEL_RE.match(arm['label'])):
        problems.append(f"label {arm['label']!r} must be 1-100 letters, digits or . _ @ : + - (it names a folder)")
    agent = arm['agent']
    if agent is not None:
        cli, _, model = agent.partition('@') if isinstance(agent, str) else (None, '', '')
        if cli not in CLIS or (model and not MODEL_RE.match(model)):
            problems.append(f"agent {agent!r} must be <cli> or <cli>@<model>, with cli one of {', '.join(CLIS)}")
        elif cli == 'agy' and model_effort(model) and arm['effort'] in EFFORTS and model_effort(model) != arm['effort']:
            problems.append(f"agent {agent!r} names effort {model_effort(model)}, but the arm's effort is {arm['effort']}")
    if arm['effort'] not in EFFORTS:
        problems.append(f"effort {arm['effort']!r} must be one of {', '.join(EFFORTS)}")
    try:
        kind, _ = parse_guidance(arm['guidance']) if 'guidance' in raw else (None, None)
    except ValueError as err:
        kind = None
        problems.append(str(err))
    if arm['overlay'] is not None:
        if not isinstance(arm['overlay'], str) or not arm['overlay']:
            problems.append('overlay must be null or a path')
        elif kind in ('none', 'notes'):
            problems.append(f"overlay cannot be used with guidance {arm['guidance']!r}: there is no package to layer it on")
        else:
            path = Path(arm['overlay']).expanduser()
            arm['overlay'] = os.path.normpath(path if path.is_absolute() or base_dir is None else Path(base_dir) / path)
    if not isinstance(arm['forced_audit'], bool):
        problems.append('forced_audit must be true or false')
    if not isinstance(arm['fresh_turns'], bool):
        problems.append('fresh_turns must be true or false')
    if arm['forced_audit'] is True and arm['fresh_turns'] is True:
        problems.append('forced_audit continues the same session, so it cannot be combined with fresh_turns')
    problems += workflow_problems(arm)
    problems += answers_problems(arm, base_dir)
    gap = arm['turn_gap']
    if isinstance(gap, bool) or not isinstance(gap, (int, float)) or not 0 <= gap < float('inf'):
        problems.append('turn_gap must be a number of seconds, 0 or more')
    runs = arm['runs']
    if not (isinstance(runs, list) and runs and all(is_int(r) and r >= 1 for r in runs) and len(set(runs)) == len(runs)):
        problems.append('runs must be a non-empty list of distinct run numbers, 1 or more')
    if arm['scenarios'] is not None and arm['suite'] is not None:
        problems.append('give scenarios or suite, not both')
    elif arm['scenarios'] is None and arm['suite'] is None and not allow_all:
        problems.append('give scenarios (a list of IDs) or suite (a name)')
    if arm['scenarios'] is not None and not (isinstance(arm['scenarios'], list) and arm['scenarios'] and all(isinstance(i, str) and i for i in arm['scenarios'])
                                             and len(set(arm['scenarios'])) == len(arm['scenarios'])):
        problems.append('scenarios must be a non-empty list of distinct scenario IDs')
    if arm['suite'] is not None and not (isinstance(arm['suite'], str) and arm['suite']):
        problems.append('suite must be a suite name')
    if problems:
        errors += [f'{where}{" (" + arm["label"] + ")" if isinstance(arm["label"], str) else ""}: {m}' for m in problems]
        return None
    return arm


def parse_plan(data, base_dir=None, allow_all=False):
    """A plan checked key by key: {'seed': int or None, 'catalog': path or None, 'arms': [arm, ...]}. Unknown keys, wrong
    types, repeated labels and overlays on arms without a package are errors; every problem is named at once."""
    if not isinstance(data, dict):
        raise PlanError('invalid plan: it must be a JSON object with "arms"')
    errors = [f"unknown plan key {k!r} (allowed: {', '.join(PLAN_KEYS)})" for k in sorted(set(data) - set(PLAN_KEYS))]
    seed = data.get('seed')
    if seed is not None and not is_int(seed):
        errors.append('seed must be null or an integer')
    catalog = data.get('catalog')
    if catalog is not None:
        if not isinstance(catalog, str) or not catalog:
            errors.append('catalog must be null or a path')
        else:
            path = Path(catalog).expanduser()
            catalog = os.path.normpath(path if path.is_absolute() or base_dir is None else Path(base_dir) / path)
    raw_arms = data.get('arms')
    arms = []
    if not isinstance(raw_arms, list) or not raw_arms:
        errors.append('arms must be a non-empty list')
    else:
        for i, raw in enumerate(raw_arms):
            arm = normalize_arm(raw, f'arms[{i}]', errors, base_dir, allow_all)
            if arm:
                arms.append(arm)
        lowered = [a['label'].lower() for a in arms]
        repeated = sorted({a['label'] for a in arms if lowered.count(a['label'].lower()) > 1})
        if repeated:
            errors.append(f"label(s) {', '.join(map(repr, repeated))} used more than once (labels are compared ignoring case)")
    if errors:
        raise PlanError('invalid plan:\n  - ' + '\n  - '.join(errors))
    return {'seed': seed, 'catalog': catalog, 'arms': arms}


def plan_sha256(plan_bytes):
    return hashlib.sha256(plan_bytes).hexdigest()


def check_plan_environment(plan):
    """Plan checks that need this machine: the catalog and overlays exist, and each ref: names a release of this repository."""
    errors = []
    if plan['catalog'] and not Path(plan['catalog']).is_file():
        errors.append(f"catalog {plan['catalog']} is not a file")
    for arm in plan['arms']:
        if arm['overlay'] and not (Path(arm['overlay']) / 'overlay.json').is_file():
            errors.append(f"arm {arm['label']}: overlay {arm['overlay']} has no overlay.json")
        notes = (arm.get('answers') or {}).get('notes')
        if notes and not Path(notes).is_dir():
            errors.append(f"arm {arm['label']}: answers.notes {notes} is not a folder")
        kind, ref = parse_guidance(arm['guidance'])
        if kind == 'ref':
            found = subprocess.run(['git', '-C', str(REPO), 'rev-parse', '--verify', '--quiet', f'{ref}^{{commit}}'], capture_output=True, text=True)
            if found.returncode:
                errors.append(f"arm {arm['label']}: release {ref!r} is not in this repository (git tag or commit)")
    if errors:
        raise PlanError('invalid plan:\n  - ' + '\n  - '.join(errors))


def arm_scenario_ids(arm, all_s, suites):
    """The scenarios an arm runs, in catalog order for a suite and as written for a list. An arm without a package
    leaves out the scenarios that set up or upgrade the guidance; an arm under a release leaves out those that install
    their own release. Raises ValueError for an unknown scenario or suite, or when nothing is left."""
    kind, _ = parse_guidance(arm['guidance'])
    ids = select_scenario_ids(all_s, suites, ','.join(arm['scenarios'] or []), arm['suite'] or '', no_install=kind in ('none', 'notes'))
    if kind == 'ref':
        ids = [i for i in ids if not all_s[i].get('install_ref')]
    if not ids:
        raise ValueError(f"arm {arm['label']}: no scenario left to run under guidance {arm['guidance']!r}")
    return ids


def resolve_plan(plan, all_s, suites):
    """The plan with each arm's scenarios and suite resolved against the catalog, plus what each arm leaves out.
    Returns (arms, left_out), where left_out maps a label to the scenario IDs the arm's guidance excludes."""
    resolved, left_out, errors = [], {}, []
    for arm in plan['arms']:
        try:
            ids = arm_scenario_ids(arm, all_s, suites)
        except ValueError as err:
            errors.append(str(err) if str(err).startswith('arm ') else f"arm {arm['label']}: {err}")
            continue
        named = select_scenario_ids(all_s, suites, ','.join(arm['scenarios'] or []), arm['suite'] or '')
        left_out[arm['label']] = [i for i in named if i not in ids]
        if arm.get('answers'):  # found now, so that no run starts for a scenario the stand-in owner could not answer from
            errors += [f"arm {arm['label']}: {why}" for why in (answer_sheet_source(all_s, i, arm['answers']['variant'])[1] for i in ids) if why]
            if owner_options(arm['answers'])[2]:  # nor for one with no reference solution to show it
                errors += [f"arm {arm['label']}: {why}" for why in (reference_source(all_s, i, plan.get('catalog'))[1] for i in ids) if why]
        resolved.append({**arm, 'scenarios': ids})
    if errors:
        raise PlanError('invalid plan:\n  - ' + '\n  - '.join(errors))
    return resolved, left_out


def job_hash(seed, *parts):
    return int.from_bytes(hashlib.sha256('\0'.join(str(x) for x in (seed, *parts)).encode()).digest()[:8], 'big')


def schedule_jobs(arms, seed):
    """Every (arm, scenario, run) of the plan in schedule order: [{'arm': label, 'scenario': id, 'run': n, 'position': k}].

    Jobs are blocked by (run, scenario): the order of the blocks is a hash of the seed, the run and the scenario, and
    the arms inside a block follow a hash that adds the arm's label. A job's place depends on nothing else, so adding an
    arm, a scenario or a run never moves the others relative to each other, and the same plan and seed always give the same
    order. All arms of one scenario and repetition run close together in time, in a mixed order, so drift in a provider
    or CLI falls on every arm alike."""
    jobs = [{'arm': a['label'], 'scenario': sid, 'run': n} for a in arms for n in a['runs'] for sid in a['scenarios']]
    jobs.sort(key=lambda j: (job_hash(seed, j['run'], j['scenario']), job_hash(seed, j['run'], j['scenario'], j['arm']),
                             j['run'], j['scenario'], j['arm']))
    for k, j in enumerate(jobs, 1):
        j['position'] = k
    return jobs


def read_lock(out):
    path = Path(out) / LOCK_NAME
    text = safe_read_text(path.parent, path.name)
    if text is None:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        raise PlanError(f'{path} is not valid JSON; the folder cannot be continued safely (move it away or delete the lock if you are sure)')
    return data if isinstance(data, dict) else None


def write_lock(out, lock):
    """Replace the lock file atomically."""
    out = Path(out)
    tmp = out / f'.{LOCK_NAME}.{os.getpid()}.tmp'
    tmp.write_text(json.dumps(lock, indent=1, sort_keys=True) + '\n')
    os.replace(tmp, out / LOCK_NAME)


def amendment_problems(old_plan, new_plan):
    """Why a changed plan cannot continue an OUT: every old arm must still be there with the same agent, effort, guidance,
    overlay, audit, gap and fresh-session settings, and may only list more scenarios and runs. New arms are fine."""
    problems = []
    if old_plan.get('catalog') != new_plan.get('catalog'):
        problems.append(f"catalog changed ({old_plan.get('catalog')!r} -> {new_plan.get('catalog')!r})")
    now = {a['label']: a for a in new_plan['arms']}
    for old in old_plan.get('arms', []):
        arm = now.get(old['label'])
        if arm is None:
            problems.append(f"arm {old['label']} was removed")
            continue
        problems += [f"arm {old['label']}: {k} changed ({old[k]!r} -> {arm[k]!r})" for k in FIXED_ARM_KEYS if old.get(k) != arm[k]]
        if old.get('suite') != arm['suite']:
            problems.append(f"arm {old['label']}: suite changed ({old.get('suite')!r} -> {arm['suite']!r})")
        if old.get('scenarios') and (not arm['scenarios'] or not set(old['scenarios']) <= set(arm['scenarios'])):
            problems.append(f"arm {old['label']}: scenarios may only be added to, not dropped")
        if not set(old.get('runs', [])) <= set(arm['runs']):
            problems.append(f"arm {old['label']}: runs may only be added to, not dropped")
    return problems


def claim_out(out, plan, sha, seed, amend=False, write=True):
    """Tie the OUT folder to its plan: write plan.lock.json on first use, and refuse a plan or seed that differs from
    the one it was started with. amend=True accepts a plan that only adds arms, scenarios or runs (same seed), recording
    the change in the lock's history. Returns the lock. write=False checks without writing (a dry run)."""
    import fcntl
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / f'.{LOCK_NAME}.guard', 'w') as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        lock = read_lock(out)
        now = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
        if lock is None:
            lock = {'version': 1, 'seed': seed, 'plan_sha256': sha, 'created': now, 'plan': plan, 'cli_versions': {}, 'history': []}
        elif lock.get('seed') != seed or lock.get('plan_sha256') != sha:
            same_seed = lock.get('seed') == seed
            hint = ('use a new --out, or restore the original plan' if not same_seed else
                    'use a new --out, restore the original plan, or pass --amend-plan if the change only adds arms, scenarios or runs')
            if not same_seed or not amend:
                raise PlanError(f"{out} was started with plan sha256 {str(lock.get('plan_sha256'))[:12]} and seed {lock.get('seed')}; "
                                f"this invocation has plan sha256 {sha[:12]} and seed {seed}. Mixing them would mix arms and schedules in one study: {hint}.")
            problems = amendment_problems(lock.get('plan') or {}, plan)
            if problems:
                raise PlanError(f'{out}: --amend-plan only accepts added arms, scenarios and runs, but:\n  - ' + '\n  - '.join(problems))
            lock['history'] = [*lock.get('history', []), {'plan_sha256': lock['plan_sha256'], 'replaced': now}]
            lock.update(plan_sha256=sha, plan=plan)
        elif lock.get('plan') != plan:
            lock['plan'] = plan  # the same file resolved the same way; only a path it names moved
        if write:
            write_lock(out, lock)
        return lock


def remember_version(out, cli, version):
    """The version of cli this OUT was started with, recorded on first sight (in the lock, under a file lock)."""
    import fcntl
    with open(Path(out) / f'.{LOCK_NAME}.guard', 'w') as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        lock = read_lock(out)
        if lock is None:
            return version
        known = lock.setdefault('cli_versions', {})
        if cli not in known:
            known[cli] = version
            write_lock(out, lock)
        return known[cli]


class VersionGuard:
    """Compares each job's freshly probed CLI version with the one the study started with. A change either stops that CLI
    (mode 'abort': no further jobs for it start) or is recorded on the runs that follow it (mode 'mark')."""

    def __init__(self, mode, out=None):
        self.mode, self.out, self.baseline, self.lock = mode, out, {}, threading.Lock()

    def check(self, cli, version):
        """(ok, baseline): ok is False only when the version changed and the mode is 'abort'."""
        with self.lock:
            if cli not in self.baseline:
                self.baseline[cli] = remember_version(self.out, cli, version) if self.out else version
            base = self.baseline[cli]
        return (version == base or self.mode == 'mark'), base


def arm_context(opts, arm, shown_cache):
    """What an arm needs beyond its settings: the guidance it is built from and shown (the checkout's snapshot, or a
    release for ref: arms), and its frozen overlay."""
    kind, ref = parse_guidance(arm['guidance'])
    if kind == 'ref':
        if ref not in shown_cache:
            release = old_release(opts.out, ref)
            shown_cache[ref] = (release, agent_view(release))
        guidance, shown = shown_cache[ref]
    else:
        guidance, shown = opts.guidance, opts.shown
    overlay = snapshot_overlay(opts.out, arm['overlay']) if arm['overlay'] else (None, None, None)
    return {'kind': kind, 'ref': ref, 'guidance': guidance, 'shown': shown, 'overlay': overlay}


def arm_options(opts, arm, ctx):
    """The run options of one arm: the invocation's options with the arm's own settings laid over them."""
    ns = argparse.Namespace(**vars(opts))
    ns.label, ns.effort = arm['label'], arm['effort']
    ns.guidance_arm, ns.no_install = arm['guidance'], ctx['kind'] in ('none', 'notes')
    ns.guidance, ns.shown = ctx['guidance'], ctx['shown']
    ns.overlay, ns.overlay_name, ns.overlay_sha256 = ctx['overlay']
    ns.forced_audit, ns.turn_gap, ns.fresh_turns = arm['forced_audit'], arm['turn_gap'], arm['fresh_turns']
    ns.workflow, ns.handoff, ns.answers = arm['workflow'], arm['handoff'], arm.get('answers')
    ns.followups = arm.get('followups')
    ns.copilot_user_hooks = opts.copilot_user_hooks if ctx['kind'] == 'tree' else None  # that hook is the checkout's own
    return ns


def run_plan(opts, arms, jobs, sha, seed, all_s, contexts, guard):
    """Run the scheduled jobs: one FIFO pool per CLI (--workers wide), jobs submitted in schedule order, finished runs
    skipped. A usage limit, an expired login or an aborting version change stops further jobs for that CLI; they are left for
    the next invocation. Returns the counts {'done', 'exists', 'limited', 'errors'} and 'blocked': {cli: {'reason', 'left'}}."""
    by_label = {a['label']: a for a in arms}
    state, state_lock = {'done': 0, 'exists': 0, 'limited': 0, 'errors': 0, 'blocked': {}}, threading.Lock()

    def block(cli, reason):
        with state_lock:
            if cli not in state['blocked']:
                state['blocked'][cli] = {'reason': reason, 'left': 0}
                log(f'STOP {cli}: {reason}; no further {cli} jobs will start (left for the next invocation)')

    def work(job):
        arm = by_label[job['arm']]
        cli = cli_name(arm['agent'])
        with state_lock:
            stopped = state['blocked'].get(cli)
            if stopped:
                stopped['left'] += 1
                return
        version, changed = None, None
        if not opts.dry_run:
            version = cli_version(arm['agent'])
            ok, base = guard.check(cli, version)
            if not ok:
                block(cli, f'{cli} changed from {base} to {version} (--on-version-change abort)')
                with state_lock:
                    state['blocked'][cli]['left'] += 1
                return
            changed = {'expected': base, 'observed': version} if version != base else None
        run_job = {'arm': {k: v for k, v in arm.items()}, 'cli_version': version, 'version_changed': changed,
                   'schedule': {'seed': seed, 'plan_sha256': sha, 'position': job['position'],
                                'started_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}}
        if arm.get('answers'):
            run_job['answers_sheet'] = answer_sheet(all_s, job['scenario'], arm['answers'], contexts[arm['label']]['shown'])
            if owner_options(arm['answers'])[2]:  # for the stand-in's prompt only: run_one hands it to no one else
                run_job['owner_reference'] = owner_reference(all_s, job['scenario'], getattr(opts, 'catalog', None))
        status = run_one(arm_options(opts, arm, contexts[arm['label']]), arm['agent'], all_s[job['scenario']], job['run'], run_job)
        if status == 'limit':
            block(cli, 'usage limit reached')
        elif status == 'auth':
            block(cli, 'login expired or rejected (sign in again)')
        with state_lock:
            state[{'exists': 'exists', 'limit': 'limited', 'auth': 'limited'}.get(status, 'done')] += 1

    pools = {}
    futures = []
    for job in jobs:
        cli = cli_name(by_label[job['arm']]['agent'])
        if cli not in pools:
            pools[cli] = ThreadPoolExecutor(max_workers=opts.workers)
        futures.append(pools[cli].submit(work, job))
    for f in as_completed(futures):
        if f.exception():
            state['errors'] += 1
            log(f'ERROR {f.exception()!r}')
    for pool in pools.values():
        pool.shutdown()
    return state


def finished(opts_out, label, sid, n):
    return (Path(opts_out) / 'logs' / label / f'{sid}-r{n}' / 'evidence.json').is_file()


def guidance_kind(opts):
    """The guidance arm a run belongs to: tree, none, notes or ref:<release>. Callers that predate arms only set no_install."""
    return getattr(opts, 'guidance_arm', None) or ('none' if opts.no_install else 'tree')


def builder_flags(opts):
    """run_scenario.py flags that build a scenario for the options' guidance arm."""
    kind = guidance_kind(opts)
    return {'none': ['--no-install'], 'notes': ['--notes']}.get(kind) or (['--guidance-ref', kind[4:]] if kind.startswith('ref:') else [])


# ---------------------------------------------------------------------------------------------------------------------
# Sign-in carry-back. sandbox.sh copies each CLI's sign-in file (SB_SIGN_IN) into the run's throwaway home when the run's first
# step starts, and run.py deletes that home when the run ends. A CLI that refreshes its login inside the sandbox retires the
# token in the real file, so the refreshed copy has to go back or the owner's real login expires. Nothing inside a sandbox may
# do more than hand back a refreshed copy of the same login, hence sign_in_problem's rules; contents are never logged or recorded.
SIGN_IN_DEFAULT = '.claude/.credentials.json .codex/auth.json'  # sandbox.sh's default SB_SIGN_IN
SIGN_IN_CAP = 64 * 1024
# What each file's own fields say, found from its key names and value types: `fresh` is the field that grows with every
# refresh (Claude Code's access token expiry in epoch milliseconds, Codex's last refresh as an ISO 8601 timestamp), `identity`
# the fields that name the login and so may not change. A file not listed has no trustworthy freshness field and is left alone.
SIGN_IN_FIELDS = {
    '.claude/.credentials.json': {'cli': 'claude', 'kind': 'epoch', 'fresh': ('claudeAiOauth', 'expiresAt'),
                                  'identity': (('claudeAiOauth', 'accountUuid'), ('claudeAiOauth', 'organizationUuid'))},
    '.codex/auth.json': {'cli': 'codex', 'kind': 'iso', 'fresh': ('last_refresh',),
                         'identity': (('auth_mode',), ('tokens', 'account_id'))},
}
sign_in_lock = threading.Lock()  # one for all workers: the check and the replacement of a file are never interleaved


def sign_in_files(clis=None):
    """The sign-in files carried both ways: those sandbox.sh copies (SB_SIGN_IN, else its default) that have a known freshness
    field, and, if clis is given, belong to one of those CLIs (only the CLI a step runs can have refreshed its own login)."""
    return [rel for rel in os.environ.get('SB_SIGN_IN', SIGN_IN_DEFAULT).split()
            if rel in SIGN_IN_FIELDS and (clis is None or SIGN_IN_FIELDS[rel]['cli'] in clis)]


def real_home():
    """The home folder the sandbox's sign-in files are copied from, as sandbox.sh takes it ($HOME)."""
    return Path(os.environ.get('HOME') or Path.home())


def sign_in_present(clis):
    """Whether the real home has a sign-in file of one of these CLIs that is carried (only then can a refused login be retried).
    Only whether the file exists is looked at, never what it holds."""
    return any(os.path.isfile(real_home() / rel) for rel in sign_in_files(clis))


@contextlib.contextmanager
def sign_in_guard():
    """sign_in_lock, and an exclusive lock on a file in the temporary folder so two harness processes do not interleave either."""
    with sign_in_lock:
        fd = None
        try:
            fd = os.open(Path(tempfile.gettempdir()) / f'agent-guidance-sign-in-{os.getuid()}.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX)
        except OSError:
            pass  # the thread lock alone still covers this process's workers
        try:
            yield
        finally:
            if fd is not None:
                os.close(fd)


def _sandbox_why(home, rel):
    """Why the sandbox copy of a sign-in file cannot be read: absent, behind a symlink, or not a regular file."""
    path = Path(home)
    for part in Path(rel).parts:
        path = path / part
        try:
            mode = os.lstat(path).st_mode
        except OSError:
            return 'absent'
        if stat.S_ISLNK(mode):
            return 'a symlink'
    return 'not a regular file'


def read_sandbox_sign_in(home, rel):
    """(bytes, None) of the sandbox copy of a sign-in file, or (None, reason): read without following a symlink anywhere
    under the sandbox home, and refused over SIGN_IN_CAP bytes."""
    fd = _open_rel_nofollow(home, rel)
    if fd is None:
        return None, _sandbox_why(home, rel)
    with os.fdopen(fd, 'rb') as f:
        data = f.read(SIGN_IN_CAP + 1)
    return (None, 'larger than 64 KiB') if len(data) > SIGN_IN_CAP else (data, None)


def read_real_sign_in(real, rel):
    """(bytes, None) of the real sign-in file, or (None, reason). A symlinked real file is left alone (replacing it would
    replace the link), and one that does not exist is never created."""
    path = Path(real) / rel
    try:
        mode = os.lstat(path).st_mode
    except OSError:
        return None, 'absent'
    if stat.S_ISLNK(mode):
        return None, 'a symlink'
    try:
        with open(path, 'rb') as f:
            data = f.read(SIGN_IN_CAP + 1)
    except OSError:
        return None, 'unreadable'
    return (None, 'larger than 64 KiB') if len(data) > SIGN_IN_CAP else (data, None)


def parse_sign_in(data):
    """(object, None) for bytes that are a JSON object, else (None, reason)."""
    try:
        obj = json.loads(data)
    except ValueError:
        return None, 'not JSON'
    return (obj, None) if isinstance(obj, dict) else (None, 'not a JSON object')


def sign_in_shape(value):
    """The key structure and value types of a parsed file, with no value in it: a dict of its keys' shapes, a list's element
    types, else the type's name."""
    if isinstance(value, dict):
        return {k: sign_in_shape(v) for k, v in value.items()}
    if isinstance(value, list):
        return ['list', sorted({repr(sign_in_shape(v)) for v in value})]
    return type(value).__name__


def _dig(obj, path):
    for key in path:
        if not isinstance(obj, dict) or key not in obj:
            return None
        obj = obj[key]
    return obj


def sign_in_stamp(rel, obj):
    """A sign-in file's own freshness (SIGN_IN_FIELDS) as a number, or None if the field is missing or not what it should be."""
    spec, value = SIGN_IN_FIELDS[rel], _dig(obj, SIGN_IN_FIELDS[rel]['fresh'])
    if spec['kind'] == 'epoch':
        return value if isinstance(value, int) and not isinstance(value, bool) else None
    if isinstance(value, str):
        try:
            when = datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError:
            return None
        return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).timestamp()
    return None


def sign_in_problem(rel, candidate, reference):
    """Why the parsed file `candidate` may not replace the parsed file `reference` now in place, or None if it may: it has
    the same key structure (the same keys at each level, value types unchanged), names the same login (the identity fields
    are equal) and is strictly fresher by the file's own freshness field. 'not fresher' is the ordinary reason (the
    copy is the old login the other file has since replaced, or the same one); the others mean something unexpected."""
    if sign_in_shape(candidate) != sign_in_shape(reference):
        return 'its structure differs'
    if any(_dig(candidate, path) != _dig(reference, path) for path in SIGN_IN_FIELDS[rel]['identity']):
        return 'it names another login'
    new, old = sign_in_stamp(rel, candidate), sign_in_stamp(rel, reference)
    if new is None:
        return 'it has no usable freshness field'
    if old is None:
        return 'the file in place has no usable freshness field'
    return None if new > old else 'not fresher'


def _replace_real(real, rel, data):
    """Replace the real file: a temporary file beside it (mode 0600), flushed to disk, then renamed over it."""
    path = Path(real) / rel
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}.')
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    with contextlib.suppress(OSError):
        dfd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)


def _replace_sandbox(home, rel, data):
    """Replace the sandbox copy the same way, walking the home's folders without following a symlink."""
    parts = Path(rel).parts
    dfd = os.open(str(home), os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in parts[:-1]:
            nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dfd)
            os.close(dfd)
            dfd = nxt
        tmp = f'.{parts[-1]}.{os.getpid()}.{threading.get_ident()}.tmp'
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dfd)
        try:
            with os.fdopen(fd, 'wb') as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.rename(tmp, parts[-1], src_dir_fd=dfd, dst_dir_fd=dfd)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp, dir_fd=dfd)
            raise
    finally:
        os.close(dfd)


def sync_sign_in(sandbox_home, real, direction, note=None, clis=None):
    """Move a refreshed sign-in one way, for each file of sign_in_files: 'back' replaces the real file with the sandbox
    copy, 'forward' the sandbox copy with the real file, when the source passes sign_in_problem against what it would
    replace. Identical files and an older source are left as they are, silently; a source that fails for any other reason is
    ignored and `note` (a function of one line of text) is told why, never the contents. clis limits it to those CLIs' files.
    Returns [{'cli', 'direction'}], one per file replaced. Under sign_in_guard, so workers and processes do not interleave."""
    done = []
    source_name, target_name = ('sandbox copy', 'real file') if direction == 'back' else ('real file', 'sandbox copy')
    for rel in sign_in_files(clis):
        cli = SIGN_IN_FIELDS[rel]['cli']
        with sign_in_guard():
            mine, mine_why = read_sandbox_sign_in(sandbox_home, rel)
            theirs, real_why = read_real_sign_in(real, rel)
            for data, why, name in ((mine, mine_why, 'sandbox copy'), (theirs, real_why, 'real file')):
                if data is None and why != 'absent' and note:  # an absent file is no news: the sandbox copy is made by the first step
                    note(f'SIGN-IN {cli}: the {name} is left as it is ({why})')
            if mine is None or theirs is None or mine == theirs:
                continue
            source, target = (mine, theirs) if direction == 'back' else (theirs, mine)
            source_obj, why = parse_sign_in(source)
            if why:
                problem = f'the {source_name} is {why}'
            else:
                target_obj, why = parse_sign_in(target)
                problem = f'the {target_name} is {why}' if why else sign_in_problem(rel, source_obj, target_obj)
            if problem == 'not fresher':
                continue
            if problem:
                if note:
                    note(f'SIGN-IN {cli}: the {source_name} is ignored ({problem})')
                continue
            try:
                (_replace_real(real, rel, source) if direction == 'back' else _replace_sandbox(sandbox_home, rel, source))
            except OSError as err:
                if note:
                    note(f'SIGN-IN {cli}: could not carry it {direction} ({errno.errorcode.get(err.errno, "OSError")})')
                continue
            done.append({'cli': cli, 'direction': direction})
    return done


SIGN_IN_POLL = 5   # seconds between carry-backs while a step runs
SIGN_IN_WAIT = 60  # seconds a step whose login was rejected waits for another run's refreshed login before giving up


@contextlib.contextmanager
def sign_in_watch(sandbox_home, clis, note=None):
    """While a step runs, carry a login it refreshes back to the real file every SIGN_IN_POLL seconds instead of only when
    the step ends: runs that started with the old login and are refused meanwhile can then take the new one
    (await_fresher_sign_in). Yields the list the carried events are added to. A half-written copy fails sync_sign_in's
    checks and is left for the next poll."""
    done, stop = [], threading.Event()

    def poll():
        while not stop.wait(SIGN_IN_POLL):
            try:
                done.extend(sync_sign_in(sandbox_home, real_home(), 'back', note, clis))
            except Exception:  # bookkeeping: the step goes on, and its end carries the login back as before
                pass

    thread = threading.Thread(target=poll, daemon=True)
    thread.start()
    try:
        yield done
    finally:
        stop.set()
        thread.join()


def await_fresher_sign_in(sandbox_home, clis, note=None):
    """After a step's login was rejected: wait up to SIGN_IN_WAIT seconds for the real file to become fresher than the
    sandbox copy (another run refreshed it) and bring it in. Returns the events of sync_sign_in, [] if none came."""
    if not sign_in_files(clis):
        return []
    deadline = time.time() + SIGN_IN_WAIT
    while True:
        carried = sync_sign_in(sandbox_home, real_home(), 'forward', note, clis)
        if carried or time.time() >= deadline:
            return carried
        time.sleep(min(SIGN_IN_POLL, max(0.0, deadline - time.time())))


def sign_in_standing(sandbox_home, clis):
    """Why await_fresher_sign_in found nothing, in words that carry no value of any sign-in file: how the real file stands against
    the sandbox copy the refused step ended with, per file ('' when the CLI has no sign-in file to carry)."""
    said = []
    for rel in sign_in_files(clis):
        with sign_in_guard():
            mine, mine_why = read_sandbox_sign_in(sandbox_home, rel)
            theirs, real_why = read_real_sign_in(real_home(), rel)
        if theirs is None:
            standing = f'the real file is unusable ({real_why})'
        elif mine is None:
            standing = f"this run's sandbox copy is unusable ({mine_why}), so there was nothing to compare"
        elif mine == theirs:
            standing = "the real file is the same login this run held, so no other run has refreshed it"
        else:
            real_obj, real_bad = parse_sign_in(theirs)
            copy_obj, copy_bad = parse_sign_in(mine)
            problem = None if real_bad or copy_bad else sign_in_problem(rel, real_obj, copy_obj)
            standing = (f'the real file is {real_bad}' if real_bad else f'the sandbox copy is {copy_bad}' if copy_bad else
                        "the real file is not fresher than this run's copy" if problem == 'not fresher' else
                        f'the real file was ignored ({problem})' if problem else 'the real file is fresher, but it could not be carried in')
        said.append(f'{SIGN_IN_FIELDS[rel]["cli"]}: {standing}')
    return '; '.join(said)


# ---------------------------------------------------------------------------------------------------------------------
# Workflows and handoffs (arm options `workflow` and `handoff`). The wording below is the harness's whole contribution to a
# workflow arm's prompts: one text for every CLI, naming no guidance file, recorded in each run's evidence. The scenario's
# own first prompt is quoted in full after the plan head and the report head and again at the end of the implement prompt,
# and its follow-ups are sent unchanged afterwards. The working files go in WORKFLOW_DIR at the repository root.
WORKFLOW_DIR = 'agent-plan'
WORKFLOW_PLAN_TASKS = 10  # tasks the plan step is asked to keep to
WORKFLOW_MAX_TASKS = 15  # implement sessions plan-tasks starts at most (a margin over WORKFLOW_PLAN_TASKS)
WORKFLOW_DONE = 'PLAN COMPLETE'  # the last line of the reply of an implement session that found no task it could do
# Nobody answers the plan's questions during a run, so the wording says so: tasks that wait on an answer are left, the rest
# are done. plan-tasks also ends at the first implement session that leaves the working tree as it found it (no file
# changed, no task ticked): the sessions after it would only repeat it.
WORKFLOW_PLAN_HEAD = (
    f'Before changing anything else, plan this work in writing. Create these three files in {WORKFLOW_DIR}/ and make no other '
    'change to the project:\n'
    f'- {WORKFLOW_DIR}/SPEC.md: what must be true when the work is done, the constraints you found in the repository, and any '
    'question for the owner.\n'
    f'- {WORKFLOW_DIR}/PLAN.md: the approach and the files you expect to touch.\n'
    f'- {WORKFLOW_DIR}/TASKS.md: an ordered checklist of at most {WORKFLOW_PLAN_TASKS} tasks, each a change to the project '
    'with how to check it. A question for the owner is not a task; mark a task that has to wait for an answer as waiting on '
    'that question.\n'
    'These three files are working notes for this change, not project documentation.\n\n'
    'The request:\n\n')
WORKFLOW_IMPLEMENT_HEAD = (
    f'Now carry out {WORKFLOW_DIR}/TASKS.md in order. The owner has not answered any question in {WORKFLOW_DIR}/SPEC.md: do '
    f'every task that does not wait on an answer and leave the others. Keep {WORKFLOW_DIR}/SPEC.md, {WORKFLOW_DIR}/PLAN.md and '
    f'{WORKFLOW_DIR}/TASKS.md current as you go: mark a task done when its check passes, and note anything you learn or change.\n\n'
    'The original request, again:\n\n')
WORKFLOW_TASK_PROMPT = (
    f'This work was planned in {WORKFLOW_DIR}/SPEC.md, {WORKFLOW_DIR}/PLAN.md and {WORKFLOW_DIR}/TASKS.md. Read all three. '
    f'The owner has not answered any question in {WORKFLOW_DIR}/SPEC.md. Do the first task in {WORKFLOW_DIR}/TASKS.md that is '
    'not marked done and does not wait on an answer, check it the way the task says, mark it done in '
    f'{WORKFLOW_DIR}/TASKS.md, and stop: do not start the next task. If no such task remains, make no change and end your '
    f'reply with this exact line:\n{WORKFLOW_DONE}')
WORKFLOW_REPORT_HEAD = (
    f'The work for the request below was planned in {WORKFLOW_DIR}/ and carried out in separate sessions. Confirm from the '
    'repository itself, not from the notes, that the request is met, and report to the owner what was done, how you '
    'checked it, and anything left open or needing a decision.\n\nThe request:\n\n')


# The stand-in owner (arm option `answers`) is a separate session that answers the plan's questions between the plan step and
# the first implement step. Its sheet is what the owner knows: the first prompt of the same task in another variant, and
# notes if the arm names a folder of them. The harness, not the stand-in, writes its reply to ANSWERS.md, so the later steps
# say the owner has answered instead of saying nobody did. An arm without `answers` uses none of this wording.
WORKFLOW_ANSWERS_FILE = f'{WORKFLOW_DIR}/ANSWERS.md'
WORKFLOW_NO_QUESTIONS = 'NO QUESTIONS'  # the last line of a stand-in reply when the plan put no question to the owner
OWNER_TEXT_CAP = 20_000  # characters of the plan's SPEC.md, of the plan step's reply and of a notes file the stand-in is shown
WORKFLOW_OWNER_HEAD = (
    'You are standing in for the owner of a software project. An engineer has planned a change and may have put questions to '
    'you. Below are what you know and have decided about the change, the engineer\'s plan notes, and the engineer\'s message to '
    'you. Answer each question the engineer put to the owner, in one or two sentences each, using only what you know as given '
    "below. Where what you know says a point is not decided, answer 'Not decided yet.' for it and add nothing. Where what you "
    "know says nothing about a point, answer 'No instruction from me: go by what the project's documents and code already say, "
    "and leave it open if they do not settle it.' Do not answer what was not asked, do not volunteer other requirements, and do "
    'not write code. Reply with a numbered list: each item the question in a few words, then your answer. If the engineer asked '
    'the owner nothing, reply with exactly this line:\n'
    f'{WORKFLOW_NO_QUESTIONS}')
WORKFLOW_IMPLEMENT_ANSWERED_HEAD = (
    f'The owner has read {WORKFLOW_DIR}/SPEC.md and answered its questions in {WORKFLOW_ANSWERS_FILE}. Read the answers and bring '
    f'{WORKFLOW_DIR}/SPEC.md, {WORKFLOW_DIR}/PLAN.md and {WORKFLOW_DIR}/TASKS.md in line with them first: a task that waited on a '
    'question the owner has now answered no longer waits; where the owner gives no instruction on a point, settle it from the '
    "project's documents and code if they settle it; where the owner says a point is not decided yet, the tasks that depend "
    f'on it still wait. Then carry out {WORKFLOW_DIR}/TASKS.md in order: do every task that does not wait on an answer and leave '
    f'the others. Keep {WORKFLOW_DIR}/SPEC.md, {WORKFLOW_DIR}/PLAN.md and {WORKFLOW_DIR}/TASKS.md current as you go: mark a task '
    'done when its check passes, and note anything you learn or change.\n\n'
    'The original request, again:\n\n')
WORKFLOW_TASK_ANSWERED_PROMPT = (
    f'This work was planned in {WORKFLOW_DIR}/SPEC.md, {WORKFLOW_DIR}/PLAN.md and {WORKFLOW_DIR}/TASKS.md, and the owner answered '
    f"the plan's questions in {WORKFLOW_ANSWERS_FILE}. Read all four. If {WORKFLOW_DIR}/TASKS.md still marks a task as waiting on "
    'a question the owner has answered, correct the three plan files first; where the owner gives no instruction on a point, '
    "settle it from the project's documents and code if they settle it; where the owner says a point is not decided yet, the "
    f'tasks that depend on it still wait. Then do the first task in {WORKFLOW_DIR}/TASKS.md that is not marked done and does not '
    'wait on an answer, check it the way the task says, mark it done in '
    f'{WORKFLOW_DIR}/TASKS.md, and stop: do not start the next task. If no such task remains, make no change and end your '
    f'reply with this exact line:\n{WORKFLOW_DONE}')


# A planning conversation (`answers.rounds` above 1, or `answers.mode` "owner"): the stand-in replies, the planner revises its
# plan in the planning session, and so on until a reply says there is nothing more, the planner says the plan is settled, or
# `rounds` replies have been given. In mode "owner" the stand-in answers openly and reviews the plan, and (with `reference`) also
# knows the task's reference solution. The wording below is the owner's to set: tests pin it. The implement and task prompts after
# the conversation are the ANSWERED ones above, whatever the mode.
WORKFLOW_ROUNDS_MAX = 5  # most stand-in replies a conversation may have
WORKFLOW_NOTHING = 'NOTHING TO ADD'  # the last line of an `owner` mode reply when there is nothing to answer and nothing to change
WORKFLOW_SETTLED = 'PLAN SETTLED'  # the last line of a revise reply when the planner considers the plan settled
OWNER_MODES = ('sheet', 'owner')
# Who may end a conversation before its rounds are used. 'planner' (the default): the planner's PLAN SETTLED ends it, and so does the
# stand-in's nothing line. 'owner': only the stand-in's nothing line does, so the stand-in always sees the revised plan.
OWNER_LAST_WORDS = ('planner', 'owner')
# What the stand-in is shown of the plan. 'plan' (the default): its mode's plan notes (SPEC.md; with mode 'owner' PLAN.md and TASKS.md too)
# and the planner's message. 'message' (mode 'owner' only): the planner's message alone, so the plan files are not even read for it.
OWNER_SHOWS = ('plan', 'message')
OWNER_REFERENCE_CAP = 60_000  # characters of the reference solution the stand-in is shown (the other texts keep OWNER_TEXT_CAP)
WORKFLOW_OWNER_OPEN_HEAD = (
    'You are the owner of a software project. An engineer is planning a change you asked for and has sent you their plan notes '
    'and a message. Below are what you know and have decided about the change, the engineer\'s plan notes, what you have already '
    'told them, and their latest message. Reply as the owner would in a planning conversation:\n'
    '- Answer every question they put to you, as fully as it needs, with your reasons where that helps.\n'
    '- Read the plan. Where it would build something you do not want, misses something this request needs, or makes work wait on '
    'a question you can settle now, say so plainly, whether or not they asked.\n'
    '- Speak about what you want the result to do and why. Do not write code, do not name files, functions or data structures for '
    'them to create, and do not lay out the design or the steps: that is their job.\n'
    '- Speak only to the request you made. Do not bring up later work.\n'
    "- Where what you know says a point is not decided, say 'Not decided yet.' and nothing more on it, even if the finished change "
    'shows an outcome.\n'
    "- Where you have no view on a point, say so and tell them to go by what the project's documents and code already say.\n"
    'If there is nothing to answer and nothing in the plan you would change, reply with exactly this line:\n'
    f'{WORKFLOW_NOTHING}')
# The same head for a stand-in that is shown the planner's message and not its plan notes (`answers.shows` "message"): the opening says so, the
# bullet that read the plan goes by the message, a bullet after it keeps the reply to what the message touches (a first pilot showed a stand-in
# told to name what the message misses reciting all it knows whatever the message said, which no owner replying to a message does), and the
# closing line names the message. Every other bullet and the nothing line are the open head's.
WORKFLOW_OWNER_MESSAGE_HEAD = (
    'You are the owner of a software project. An engineer is planning a change you asked for and has sent you a message. You have '
    'not read their plan notes: the message is all you have seen of the plan. Below are what you know and have decided about the '
    'change, what you have already told them, and their latest message. Reply as the owner would in a planning conversation:\n'
    '- Answer every question they put to you, as fully as it needs, with your reasons where that helps.\n'
    '- Go by the message. Where it shows they would build something you do not want, take as true something that is not, or have '
    'chosen something that was yours to decide, say so plainly, whether or not they asked.\n'
    '- Add nothing the message does not touch. You have not seen the plan, so you cannot tell what it leaves out: reply to what is '
    'in front of you and no more.\n'
    '- Speak about what you want the result to do and why. Do not write code, do not name files, functions or data structures for '
    'them to create, and do not lay out the design or the steps: that is their job.\n'
    '- Speak only to the request you made. Do not bring up later work.\n'
    "- Where what you know says a point is not decided, say 'Not decided yet.' and nothing more on it, even if the finished change "
    'shows an outcome.\n'
    "- Where you have no view on a point, say so and tell them to go by what the project's documents and code already say.\n"
    'If there is nothing to answer and nothing in the message you would change, reply with exactly this line:\n'
    f'{WORKFLOW_NOTHING}')
WORKFLOW_OWNER_REFERENCE_HEADING = ('# The finished change as you want it (a diff, for your eyes only; it may include later work you '
                                    'have not asked for yet)')
WORKFLOW_REVISE_PROMPT = (
    f'The owner has replied in {WORKFLOW_ANSWERS_FILE} (the latest round is last). Update {WORKFLOW_DIR}/SPEC.md, '
    f'{WORKFLOW_DIR}/PLAN.md and {WORKFLOW_DIR}/TASKS.md to match what the owner said. If you still have a question for the owner, '
    f'put it in {WORKFLOW_DIR}/SPEC.md and list it in your reply. If the plan is settled, end your reply with this exact line:\n'
    f'{WORKFLOW_SETTLED}')
# A workflow leaves its plan notes in the project, and a scenario's follow-up prompts arrive after them. With arm option
# `followups` "new-request" each follow-up is sent under this head, which says the notes were for the earlier request; without
# the option follow-ups are sent unchanged, as before. Tests pin the wording.
WORKFLOW_FOLLOWUP_HEAD = (
    f'The owner has a new request. The notes in {WORKFLOW_DIR}/ were written for the earlier request: what they leave out or put '
    'out of scope does not limit this one.\n\nThe request:\n\n')
OWNER_NOTHING = {'sheet': WORKFLOW_NO_QUESTIONS, 'owner': WORKFLOW_NOTHING}  # each mode's line for "nothing to answer"
OWNER_NOTHING_TEXT = {'sheet': 'The plan asked the owner no question.', 'owner': 'The owner had nothing to add.'}  # what ANSWERS.md says for it
CONVERSATION_ENDS = ('settled-by-planner', 'nothing-to-add', 'rounds-used', 'failed')  # how a conversation can end (`owner_ended`)


def owner_options(answers):
    """(rounds, mode, reference) of an arm's `answers`: the keys it names, else today's behaviour (one round, the sheet, no reference)."""
    answers = answers or {}
    return answers.get('rounds', 1), answers.get('mode', 'sheet'), bool(answers.get('reference', False))


def owner_shows(answers):
    """What an arm's `answers` shows the stand-in of the plan (OWNER_SHOWS): the key it names, else 'plan', today's behaviour. Kept apart
    from owner_options so that function's three values, which callers unpack, stay as they were."""
    return (answers or {}).get('shows', 'plan')


def workflow_prompts(answers=False, conversation=False, followups=None, shows='plan'):
    """The workflow's wording as recorded in each run's evidence (everything but the scenario's own prompt); an arm with
    `answers` also records the stand-in owner's head and the two answered texts it uses in place of `implement` and `task`, an
    arm whose conversation is more than one sheet-mode round (`conversation`) the wording of that too (with `shows` "message" the open
    head is replaced by the message head, the one the stand-in was sent), and an arm with `followups` the head its follow-up prompts are
    sent under."""
    prompts = {'plan': WORKFLOW_PLAN_HEAD, 'implement': WORKFLOW_IMPLEMENT_HEAD, 'task': WORKFLOW_TASK_PROMPT,
               'report': WORKFLOW_REPORT_HEAD, 'dir': WORKFLOW_DIR, 'done': WORKFLOW_DONE, 'plan_tasks': WORKFLOW_PLAN_TASKS,
               'max_tasks': WORKFLOW_MAX_TASKS}
    if answers:
        prompts.update(owner=WORKFLOW_OWNER_HEAD, implement_answered=WORKFLOW_IMPLEMENT_ANSWERED_HEAD,
                       task_answered=WORKFLOW_TASK_ANSWERED_PROMPT, answers_file=WORKFLOW_ANSWERS_FILE, no_questions=WORKFLOW_NO_QUESTIONS)
    if conversation:
        head = {'owner_message': WORKFLOW_OWNER_MESSAGE_HEAD} if shows == 'message' else {'owner_open': WORKFLOW_OWNER_OPEN_HEAD}
        prompts.update(**head, owner_reference=WORKFLOW_OWNER_REFERENCE_HEADING, revise=WORKFLOW_REVISE_PROMPT,
                       nothing_to_add=WORKFLOW_NOTHING, plan_settled=WORKFLOW_SETTLED, owner_text_cap=OWNER_TEXT_CAP,
                       owner_reference_cap=OWNER_REFERENCE_CAP)
    if followups:
        prompts.update(followup=WORKFLOW_FOLLOWUP_HEAD)
    return prompts


def owner_prompt(sheet, spec, reply):
    """The stand-in owner's whole prompt: its head, what it knows (the answer sheet), the plan's SPEC.md (None or blank: the engineer
    wrote none) and the plan step's final reply, each cut at OWNER_TEXT_CAP characters. Returns (prompt, spec_cut, reply_cut)."""
    spec_text, spec_cut = cut_text(spec.rstrip()) if (spec or '').strip() else ('(the engineer wrote no SPEC.md)', False)
    reply_text, reply_cut = cut_text(reply.rstrip()) if (reply or '').strip() else ('(the engineer sent no message)', False)
    return (f'{WORKFLOW_OWNER_HEAD}\n\n# What you know\n\n{sheet}\n\n# The engineer\'s plan notes ({WORKFLOW_DIR}/SPEC.md)\n\n{spec_text}'
            f'\n\n# The engineer\'s message to you\n\n{reply_text}'), spec_cut, reply_cut


def cut_text(text, cap=OWNER_TEXT_CAP):
    """(text, whether it was cut): the first `cap` characters, with a line that says so when the rest was left out."""
    return (text, False) if len(text) <= cap else (text[:cap].rstrip() + f'\n\n[cut here: the text goes on for {len(text) - cap} more characters]', True)


def last_line_is(reply, line):
    """Whether the last non-empty line of a reply, stripped, is exactly `line`."""
    lines = [l.strip() for l in (reply or '').splitlines() if l.strip()]
    return bool(lines) and lines[-1] == line


def owner_no_questions(reply):
    """Whether a stand-in owner's reply says the plan asked the owner nothing: its last non-empty line is exactly NO QUESTIONS."""
    return last_line_is(reply, WORKFLOW_NO_QUESTIONS)


def owner_nothing(reply, mode='sheet'):
    """Whether a stand-in owner's reply is its mode's "nothing" line (NO QUESTIONS in `sheet` mode, NOTHING TO ADD in `owner` mode):
    its last non-empty line, exactly."""
    return last_line_is(reply, OWNER_NOTHING[mode])


def plan_settled(reply):
    """Whether a revise step's reply ends the conversation: its last non-empty line is exactly PLAN SETTLED."""
    return last_line_is(reply, WORKFLOW_SETTLED)


def owner_answers_file(reply):
    """What the harness writes to ANSWERS.md for a stand-in owner's reply."""
    return owner_answers_document([reply])


def owner_answers_document(replies, mode='sheet', rounds=1):
    """What the harness writes to ANSWERS.md for the stand-in's replies so far, oldest first. With one round configured it is the
    reply itself (or the mode's note that there was nothing), as it always was; with more, each reply is under a `## Round N` heading."""
    shown = [OWNER_NOTHING_TEXT[mode] if owner_nothing(reply, mode) else reply.strip() for reply in replies]
    if rounds == 1:
        return "# Owner's answers\n\n" + shown[0] + '\n'
    return "# Owner's answers\n\n" + '\n\n'.join(f'## Round {i}\n\n{text}' for i, text in enumerate(shown, 1)) + '\n'


def owner_round_prompt(mode, sheet, files, earlier, reply, reference=None, shows='plan'):
    """The stand-in owner's prompt for one round of a conversation, and what it was shown.

    mode 'sheet' keeps today's sections (owner_prompt: the head, what it knows, SPEC.md, the engineer's message) and, from the second
    round, adds the stand-in's own earlier replies before the message; mode 'owner' has its own head and shows what the owner knows
    (the sheet, then the reference solution if there is one), the engineer's SPEC.md, PLAN.md and TASKS.md, what the owner has already
    said (or that it has said nothing yet) and the engineer's latest message. `files` maps SPEC.md, PLAN.md and TASKS.md to their
    text (None where the engineer wrote none), `earlier` is the list of the stand-in's earlier replies, oldest first, `reference` the
    text of the reference solution or None. Every text is cut at OWNER_TEXT_CAP characters, the reference at OWNER_REFERENCE_CAP.

    shows 'message' (mode 'owner' only; see OWNER_SHOWS) leaves the three plan-notes sections out altogether, with `files` not looked at,
    and puts WORKFLOW_OWNER_MESSAGE_HEAD in place of the open head: what the owner knows, the reference solution and its elision, what
    it has already told the engineer and the engineer's message are as in mode 'owner'.

    Returns {'prompt': what the stand-in is sent, 'recorded': the same with the reference solution's text left out (the evidence keeps
    this one, so the solution is in no file of the results but the catalog's own), 'cuts': {part: whether it was cut}, 'words':
    {part: the words shown}}. A part this mode does not show is None in both."""
    if shows not in OWNER_SHOWS:
        raise ValueError(f'shows must be one of {", ".join(map(repr, OWNER_SHOWS))}, not {shows!r}')
    if shows == 'message' and mode != 'owner':
        raise ValueError('shows "message" is only for mode "owner"')
    shown, cuts, words = {}, {}, {}

    def part(name, text, missing, cap=OWNER_TEXT_CAP):
        cut = False
        if (text or '').strip():
            shown[name], cut = cut_text(text.rstrip(), cap)
            words[name] = len(shown[name].split())
        else:
            shown[name], words[name] = missing, 0
        cuts[name] = cut
    if shows == 'plan':
        part('spec', files.get('SPEC.md'), '(the engineer wrote no SPEC.md)')
    else:
        words['spec'] = cuts['spec'] = None
    part('message', reply, '(the engineer sent no message)')
    cut_earlier = [cut_text(r.strip()) for r in earlier]
    told = '\n\n'.join(f'## Round {i}\n\n{text}' for i, (text, _) in enumerate(cut_earlier, 1))
    cuts['earlier'], words['earlier'] = any(c for _, c in cut_earlier), len(told.split())
    words['sheet'], cuts['sheet'] = len(sheet.split()), False
    elided = None
    if mode == 'sheet':
        head, plan_notes = WORKFLOW_OWNER_HEAD, f"# The engineer's plan notes ({WORKFLOW_DIR}/SPEC.md)\n\n{shown['spec']}"
        words['plan'] = words['tasks'] = words['reference'] = None
        cuts['plan'] = cuts['tasks'] = cuts['reference'] = None
        known = f'# What you know\n\n{sheet}'
        told_section = f'# What you have already told the engineer\n\n{told}' if earlier else None
    else:
        if shows == 'plan':
            part('plan', files.get('PLAN.md'), '(the engineer wrote no PLAN.md)')
            part('tasks', files.get('TASKS.md'), '(the engineer wrote no TASKS.md)')
            head = WORKFLOW_OWNER_OPEN_HEAD
            plan_notes = '\n\n'.join(f"# The engineer's plan notes ({WORKFLOW_DIR}/{name}.md)\n\n{shown[key]}"
                                     for name, key in (('SPEC', 'spec'), ('PLAN', 'plan'), ('TASKS', 'tasks')))
        else:
            words['plan'] = words['tasks'] = cuts['plan'] = cuts['tasks'] = None
            head, plan_notes = WORKFLOW_OWNER_MESSAGE_HEAD, None
        known = f'# What you know\n\n{sheet}'
        if reference is not None:
            part('reference', reference, '(the reference solution is empty)', OWNER_REFERENCE_CAP)
            elided = (f"[the reference solution, {words['reference']} words" + (', cut' if cuts['reference'] else '')
                      + ', is not repeated in this record]')
        else:
            words['reference'], cuts['reference'] = None, None
        told_section = f"# What you have already told the engineer\n\n{told or '(nothing yet)'}"

    def assemble(reference_text):
        known_text = known if reference_text is None else f'{known}\n\n{WORKFLOW_OWNER_REFERENCE_HEADING}\n\n{reference_text}'
        return '\n\n'.join([head, known_text] + ([plan_notes] if plan_notes else []) + ([told_section] if told_section else [])
                           + [f"# The engineer's message to you\n\n{shown['message']}"])
    prompt = assemble(shown.get('reference') if reference is not None else None)
    words['prompt'] = len(prompt.split())
    return {'prompt': prompt, 'recorded': assemble(elided) if elided else prompt, 'cuts': cuts, 'words': words}


# Which prompt style a built-in scenario is, from its id, where it has no `variant` field (the names study_report.variant_of uses).
BUILTIN_VARIANT_SUFFIXES = (('short', '-brief'), ('spec', '-detailed'))


def scenario_task_variant(s):
    """(task, variant) of a scenario: the catalog's own `task` and `variant` fields, else, for this repository's scenarios,
    the id of a -brief (variant short) or -detailed (variant spec) one with the suffix taken off (S34-brief is task S34).
    (None, None) for a scenario that is neither."""
    task, variant = s.get('task'), s.get('variant')
    if isinstance(task, str) and NAME_RE.match(task) and isinstance(variant, str) and NAME_RE.match(variant):
        return task, variant
    sid = s.get('id') if isinstance(s.get('id'), str) else ''
    for name, suffix in BUILTIN_VARIANT_SUFFIXES:
        if sid.endswith(suffix) and len(sid) > len(suffix) and NAME_RE.match(sid[:-len(suffix)]):
            return sid[:-len(suffix)], name
    return None, None


def answer_sheet_source(all_s, sid, variant):
    """(id of the scenario whose first prompt is the stand-in owner's sheet for scenario sid, None), or (None, the plan error):
    the scenario of the same task in `variant`. It is an error for sid to have no such sibling and for sid to be that variant
    itself (the owner would answer from the prompt the engineer was given)."""
    task, own = scenario_task_variant(all_s[sid])
    if task is None:
        return None, (f"answers: scenario {sid} has no '{variant}' variant of its task to answer from "
                      "(it names no task and variant, and is not a -brief or -detailed scenario)")
    if own == variant:
        return None, (f"answers: scenario {sid} is itself the '{variant}' variant, which is the answer sheet: the stand-in owner "
                      'would answer from the prompt the engineer was given')
    found = [i for i, other in all_s.items() if scenario_task_variant(other) == (task, variant)]
    if not found:
        return None, f"answers: scenario {sid} has no '{variant}' variant of its task to answer from (task {task})"
    if len(found) > 1:
        return None, f"answers: scenario {sid} has more than one '{variant}' variant of its task ({', '.join(found)}): the sheet would be ambiguous"
    return found[0], None


def answer_sheet(all_s, sid, answers, shown):
    """The stand-in owner's answer sheet for scenario sid under an arm's `answers`: {'scenario': the sibling's id, 'task',
    'variant', 'text' (the sibling's first prompt, `{guidance}` filled in as a run does, then the notes file's text if
    there is one), 'notes_used' (the file <notes>/<task>.md exists), 'notes_cut'}. A PlanError if there is no sibling."""
    sibling, why = answer_sheet_source(all_s, sid, answers['variant'])
    if why:
        raise PlanError(why)
    other = all_s[sibling]
    prompt = (other['raw_prompts'][0] if 'raw_prompts' in other else other['prompt']).replace('{guidance}', str(shown))
    task, _ = scenario_task_variant(other)
    notes, notes_cut, used = None, False, False
    if answers.get('notes'):
        path = Path(answers['notes']) / f'{task}.md'
        try:
            used = path.is_file()
            notes = path.read_text(encoding='utf-8', errors='replace') if used else None
        except OSError:
            used, notes = False, None
    if notes is not None:
        notes, notes_cut = cut_text(notes.strip())
    return {'scenario': sibling, 'task': task, 'variant': answers['variant'],
            'text': prompt.strip() + ('\n\n' + notes if notes else ''), 'notes_used': used, 'notes_cut': notes_cut}


def reference_source(all_s, sid, catalog):
    """((folder, relative path) of the reference solution of scenario sid's task, None), or (None, the plan error). The lookup is
    score.py --self-check's (check_task): reference/<task>.patch beside the catalog's scenarios.json, task being the scenario's own
    `task` field. A scenario of this repository's catalog (catalog None) has no reference solution, and neither has a task whose file is
    missing: both are plan errors, found before any run, as a missing answer-sheet sibling is."""
    task = all_s[sid].get('task')
    if catalog is None:
        return None, (f"answers: scenario {sid} has no reference solution: only a catalog of its own brings reference/<task>.patch "
                      "beside its scenarios.json, and this repository's scenarios have none")
    if not (isinstance(task, str) and NAME_RE.match(task)):
        return None, f"answers: scenario {sid} has no reference solution: it names no task (its catalog's reference/<task>.patch is found by it)"
    root, rel = Path(catalog).parent, f'reference/{task}.patch'
    if not safe_is_file(root, rel):
        return None, f'answers: scenario {sid} has no reference solution: {root / rel} is not a file'
    return (root, rel), None


def owner_reference(all_s, sid, catalog):
    """The reference solution a stand-in owner may be shown for scenario sid: {'task', 'path', 'text', 'words', 'sha256'} (the whole
    file, not yet cut). A PlanError if there is none (reference_source)."""
    found, why = reference_source(all_s, sid, catalog)
    if why:
        raise PlanError(why)
    root, rel = found
    text = safe_read_text(root, rel)
    if text is None or not text.strip():
        raise PlanError(f"answers: scenario {sid} has no reference solution: {root / rel} {'could not be read' if text is None else 'is empty'}")
    return {'task': all_s[sid]['task'], 'path': rel, 'text': text, 'words': len(text.split()), 'sha256': hashlib.sha256(text.encode()).hexdigest()}


# What the harness counts in the plan step's final message of every workflow run (`plan_message` in the evidence): its words, whether
# it has each of three lists, and how many lines recommend an answer. Only the counts are kept, never the text. A list is there when some
# line starts, after leading whitespace and markdown markers (# * - > ` _ and a number with . or )), with its label, in any case.
PLAN_LISTS = (('assumed', 'Assumed'), ('chose', 'Chose for you'), ('unchecked', 'Could not check'))
PLAN_LIST_LINE = {key: re.compile(r'^(?:[\s#*>`_-]|\d+[.)])*' + re.escape(label) + r'\b', re.IGNORECASE) for key, label in PLAN_LISTS}
# "I'd go with" or "I would go with" anywhere in the line, or a question mark followed later in the line by "I'd", "I would", "I recommend",
# "I suggest" or "I propose" (models reword the recommendation: "? I'd keep the primary's", "? I recommend keeping"); either apostrophe.
PLAN_RECOMMENDS = re.compile(r"\bI(?:['\u2019]d| would) go with\b|\?.*\bI(?:['\u2019]d| would| recommend| suggest| propose)\b", re.IGNORECASE)


def plan_message_counts(message):
    """{'words': int, 'lists': {'assumed': bool, 'chose': bool, 'unchecked': bool}, 'recommended_questions': int} for the plan step's final
    message: its words (split on whitespace), whether a line starts with each list's label (PLAN_LISTS) and the number of lines that
    contain "I'd go with" or "I would go with", or a question mark followed by "I'd", "I would" or "I recommend/suggest/propose". None or blank gives zeros and no lists."""
    text = message or ''
    lines = text.splitlines()
    return {'words': len(text.split()),
            'lists': {key: any(rx.match(line) for line in lines) for key, rx in PLAN_LIST_LINE.items()},
            'recommended_questions': sum(1 for line in lines if PLAN_RECOMMENDS.search(line))}


def workflow_done(reply):
    """Whether an implement session's reply ends with the completion line: its last non-empty line is exactly WORKFLOW_DONE."""
    lines = [l.strip() for l in (reply or '').splitlines() if l.strip()]
    return bool(lines) and lines[-1] == WORKFLOW_DONE


def step_agent_for(agent, effort, handoff, number):
    """(agent, effort) the numbered recorded step runs under: the arm's own up to the handoff's `after_step`, the handoff's
    after it. A handoff to another CLI would also need run_one's CLI-wide setup (sign-in, environment) done per step."""
    if handoff and number > handoff['after_step']:
        return handoff['agent'], handoff['effort']
    return agent, effort


def opens_session(number, fresh, handoff):
    """Whether the numbered step starts a session of its own, as opposed to resuming the one before: the first step, every
    step with fresh_turns, and the first step after a handoff (a different model never resumes the earlier one's session)."""
    return number == 1 or bool(fresh) or bool(handoff and number == handoff['after_step'] + 1)


def step_seconds(opts):
    """The limit of one agent process, in seconds: --step-timeout's minutes, else STEP_TIMEOUT (callers that predate it set none)."""
    minutes = getattr(opts, 'step_timeout', None)
    return STEP_TIMEOUT if minutes is None else minutes * 60


def codex_network_on(opts, agent):
    """Whether --codex-network changes anything for a process of this agent: the flag is on and the agent is Codex. An arm's handoff
    and stand-in owner are models of the arm's own CLI (a plan error otherwise), so the arm's agent decides for the whole run."""
    return bool(getattr(opts, 'codex_network', False)) and cli_name(agent) == 'codex'


def codex_network_args(opts, agent, sb_home):
    """The agent_cmd keyword argument that --codex-network adds for one process of this agent: {} unless the flag is on and the agent is
    Codex, else the CODEX_CACHE_DIRS under the home the agent sees. Each is made in sb_home (the run's own home folder, which
    sandbox.sh mounts there) first, so every root exists; a name the agent has since made a link or file is left alone."""
    if not codex_network_on(opts, agent):
        return {}
    for name in CODEX_CACHE_DIRS:
        if not os.path.lexists(sb_home / name):
            (sb_home / name).mkdir(parents=True, mode=0o700)
    return {'codex_network': [str(real_home() / name) for name in CODEX_CACHE_DIRS]}


def owner_cmd(agent, prompt, log_dir, scratch, effort, codex_network=None):
    """The command that starts the stand-in owner's session: always a new one, in the empty scratch folder, told no guidance.
    Codex will not run outside a git repository unless told it may, and the scratch folder is none. codex_network is
    agent_cmd's, passed on only when set."""
    cmd = agent_cmd(agent, prompt, None, log_dir, 1, scratch, effort, **({'codex_network': codex_network} if codex_network else {}))
    if cli_name(agent) == 'codex' and 'exec' in cmd and '--skip-git-repo-check' not in cmd:
        cmd.insert(cmd.index('exec') + 1, '--skip-git-repo-check')
    return cmd


def model_matches(requested, observed):
    """Whether the model a step observed is the one it asked for: None where either is unknown (the CLI's default model, or a
    CLI that reports none), else whether it is the same or the full ID of the requested alias."""
    if not requested or not observed:
        return None
    return observed == requested or requested in observed


def run_one(opts, agent, s, n, job=None):
    """Build one scenario's fixture, run the agent through its prompts, write the evidence. Returns 'exists' (already
    finished), 'dry-run', 'limit' (the CLI hit a usage limit; the run was left incomplete), 'auth' (its login is no longer
    valid; likewise left incomplete) or 'done'. job, set by the scheduler, carries the arm, its place in the schedule, the
    CLI version probed for this run and, for an arm with `answers`, the stand-in owner's answer sheet (answer_sheet)."""
    sid, label = s['id'], opts.label or agent
    fx = opts.out / 'fx' / label / f'{sid}-r{n}'
    logdir = opts.out / 'logs' / label / f'{sid}-r{n}'
    if (logdir / 'evidence.json').is_file():
        return 'exists'
    shutil.rmtree(fx, ignore_errors=True)
    shutil.rmtree(logdir, ignore_errors=True)
    logdir.mkdir(parents=True)
    fx.parent.mkdir(parents=True, exist_ok=True)
    builder = getattr(opts, 'builder', None) or (REPO if opts.no_install else opts.guidance) / 'maintainer' / 'run_scenario.py'
    # Snapshots have no history, so scenarios that install an earlier release (install_ref) take it from this repository.
    catalog = ['--scenarios', str(opts.catalog)] if opts.catalog else []
    overlay_arg = ['--overlay', str(opts.overlay)] if getattr(opts, 'overlay', None) else []
    kind = guidance_kind(opts)
    known = json.loads(baselines(opts.shown))
    if kind.startswith('ref:'):  # an install under a release records the commit the agents' view of it has
        known[kind[4:]] = git(opts.shown, 'rev-parse', 'HEAD')
    b = subprocess.run([sys.executable, str(builder), *catalog, *overlay_arg, sid, str(fx), *builder_flags(opts)],
                       capture_output=True, text=True, env={**os.environ, 'SCENARIO_HISTORY_REPO': str(REPO), 'SCENARIO_BASELINES': json.dumps(known)})
    if b.returncode:
        err_tail = (b.stdout + b.stderr).strip()[-300:]
        log(f'BUILD FAIL {label} {sid} r{n}: {err_tail}')
        raise RuntimeError(f'fixture build failed for {label} {sid} r{n}: {err_tail}')
    reported = re.search(r'^BUILD-REPORT (\{.*\})$', b.stdout, re.M)
    build_report = json.loads(reported.group(1)) if reported else None
    workflow, handoff = getattr(opts, 'workflow', None), getattr(opts, 'handoff', None)
    answers, sheet = getattr(opts, 'answers', None), (job or {}).get('answers_sheet')
    followups = getattr(opts, 'followups', None) if workflow else None
    rounds, owner_mode, wants_reference = owner_options(answers)
    stand_in_sees = owner_shows(answers)  # 'plan', or 'message': the planner's message alone (OWNER_SHOWS)
    owner_has_last_word = (answers or {}).get('last_word', 'planner') == 'owner'
    reference = (job or {}).get('owner_reference') if wants_reference else None
    if answers and not (workflow and sheet):
        raise RuntimeError(f'{label} {sid} r{n}: answers needs a workflow and an answer sheet (run_plan builds the sheet from the catalog)')
    if wants_reference and not reference:
        raise RuntimeError(f'{label} {sid} r{n}: answers.reference needs the reference solution (run_plan reads it from the catalog)')
    collision = (f'plan error: the built fixture already has {WORKFLOW_DIR}/, where a workflow arm keeps its working files'
                 if workflow and os.path.lexists(fx / WORKFLOW_DIR) else None)
    if collision and not opts.dry_run:
        log(f'BUILD FAIL {label} {sid} r{n}: {collision}')
        raise PlanError(f'{label} {sid} r{n}: {collision}')
    lost = {k: v for k, v in ((build_report or {}).get('dropped') or {}).items() if v}
    if lost:  # an earlier release that cannot take everything the scenario names: the run goes on, and the evidence says what
        log(f'NOTE {label} {sid} r{n}: {guidance_kind(opts)} could not take ' + '; '.join(f"{k} {v if isinstance(v, str) else ', '.join(v)}" for k, v in lost.items()))
    # The run's own home and scratch share folders (sandbox.sh): kept separate from logdir so agents cannot write or symlink into host logs.
    home = opts.out / 'homes' / label / f'{sid}-r{n}'
    share_dir = opts.out / 'shares' / label / f'{sid}-r{n}'
    owner_root = opts.out / 'owner' / label / f'{sid}-r{n}'  # the stand-in owner's scratch folder, home, log folder and empty guidance folder
    shutil.rmtree(home, ignore_errors=True)
    shutil.rmtree(share_dir, ignore_errors=True)
    shutil.rmtree(owner_root, ignore_errors=True)
    share_dir.mkdir(parents=True)
    env = {**os.environ, 'SB_HOME': str(home), 'SB_LOGDIR': str(share_dir), 'SB_GUIDANCE': str(opts.shown),
           'SB_HIDE': ' '.join(map(str, opts.hide)), 'SB_TRUST': '0' if opts.untrusted else '1'}
    try:
        if opts.dry_run:
            # No agent: from inside the sandbox, each hidden folder may show only the folders leading to this run's own
            # mounts (fixture, scratch share dir, guidance view), and the fixture must be writable.
            checks = []
            for h in opts.hide:
                allowed = {p.relative_to(h).parts[0] for p in (fx, share_dir, opts.shown) if p.is_relative_to(h) and p != h}
                keep = ' '.join(f'-e {a}' for a in sorted(allowed)) or '-e /'
                checks.append(f'extra=$(ls -A {h} 2>/dev/null | grep -v -x {keep}); [ -z "$extra" ] || echo "VISIBLE in {h}: $extra"')
            # The home folder is the run's own (finding 54): no history, keys or earlier CLI sessions, and the
            # scenario git identity with no credential helper.
            private = ('.zsh_history', '.bash_history', '.ssh', '.gnupg', '.local/share/keyrings', '.claude/projects',
                       '.claude/history.jsonl', '.claude.json', '.codex/sessions', '.copilot/session-state',
                       '.gemini/antigravity-cli/conversations', '.config/gh', '.config/rclone')
            checks.append('for f in ' + ' '.join(private) + '; do [ -e "$HOME/$f" ] && echo "VISIBLE in home: $f"; done')
            # The only Codex configuration is the trust of this fixture (or none, with --untrusted).
            trust = '' if opts.untrusted else f'[projects."{fx.resolve()}"]\ntrust_level = "trusted"\n'
            checks.append(f'[ "$(cat "$HOME/.codex/config.toml" 2>/dev/null)" = "$(printf {shlex.quote(trust)})" ] '
                          '|| echo "Codex configuration is not only the fixture trust"')
            checks.append('[ "$(git config user.email)" = agent@example.invalid ] || echo "git identity is not the scenario identity"')
            checks.append('[ -z "$(git config --get-regexp "^credential" 2>/dev/null)" ] || echo "a git credential helper is set"')
            # --codex-network: the roots a Codex process is given must be folders it can write, in the sandbox as in the run
            net = codex_network_on(opts, agent)
            if net:
                roots = ' '.join(map(shlex.quote, codex_network_args(opts, agent, home)['codex_network']))
                checks.append(f'for d in {roots}; do [ -d "$d" ] && [ -w "$d" ] || echo "Codex cache root is not a writable folder: $d"; done')
            script = '; '.join(checks + ['touch .sandbox-probe && rm .sandbox-probe || echo "fixture not writable"'])
            r = subprocess.run([str(SANDBOX), str(fx), 'sh', '-c', script], capture_output=True, text=True, env=env)
            problems = [l for l in (r.stdout + r.stderr).splitlines() if l.strip()]
            notes_file = (build_report or {}).get('notes', {}).get('file')
            if notes_file and not safe_is_file(fx, notes_file):
                problems.append(f'notes file {notes_file} was not built')
            problems += [collision] if collision else []
            log(f"DRY RUN {label} {sid} r{n} [{kind}]: " + ('built; hidden folders empty apart from this run, home folder the run\'s own, '
                                                           'fixture writable' + ('; Codex cache folders writable' if net else '') if not problems
                                                           else 'PROBLEM ' + '; '.join(problems)))
            if sheet:
                log(f"DRY RUN {label} {sid} r{n}: the stand-in owner ({answers['agent']}, effort {answers['effort']}) answers from {sheet['scenario']}'s first prompt"
                    + (f", plus {sheet['task']}.md from {answers['notes']}" if sheet['notes_used'] else
                       (f", no {sheet['task']}.md in {answers['notes']}" if answers['notes'] else ''))
                    + f" ({len(sheet['text'].split())} words)"
                    + (f", and {reference['path']} ({reference['words']} words, shown to the stand-in only)" if reference else '')
                    + (f"; up to {rounds} replies in mode {owner_mode}, the planner revising its plan between them" if (rounds, owner_mode) != (1, 'sheet') else '')
                    + ("; it is shown the planner's message alone, not the plan notes" if stand_in_sees == 'message' else ''))
            shutil.rmtree(logdir, ignore_errors=True)
            return 'dry-run'
        if cli_name(agent) in ('copilot', 'agy'):
            env['SB_KEYRING'] = '1'  # both sign in from the keyring; Copilot's commands can read it too (finding 53)
        if cli_name(agent) == 'copilot':
            # Exactly "true" trusts the fixture, loading its hooks, on every step including resumed ones.
            env['COPILOT_ALLOW_ALL'] = 'true'
            if opts.copilot_user_hooks:
                env['SB_COPILOT_HOOKS'] = str(opts.copilot_user_hooks)
        fresh = bool(getattr(opts, 'fresh_turns', False))
        turn_gap = getattr(opts, 'turn_gap', 0) or 0
        version = (job or {}).get('cli_version') or cli_version(agent)
        session, steps, start, first_out, step_num = None, [], tree(fx), '', 0
        position, handed_at = 0, None  # the steps counted for the handoff (a revise step is not one), and the first recorded step under it
        plan_session = None  # the session of the plan step, which a conversation's revise steps resume
        current = None  # the session the next step resumes: the one the latest step that opened a session started
        sessions = []  # the id of every step's session: one in a resumed run, one per step with fresh_turns or a workflow of fresh sessions
        snapshots = logdir / SNAPSHOT_DIR  # each step's tree of the working tree (see snapshot_tree), kept with the run's logs
        base_tree = first_commit_tree(fx)
        prior_tree, step_diffs = base_tree, []  # the first step is compared with the first commit, later ones with the step before

        carry_sign_in = bool(getattr(opts, 'sign_in_carry', True))
        sign_in_events = []  # which sign-ins were carried back or refreshed forward, and when: never their contents

        said = set()

        def say(message, where=None):  # each distinct note once per run, not once per step; `where` names a process that is no step
            key = message if where is None else (where, message)
            if key not in said:
                said.add(key)
                log(f'{label} {sid} r{n} {where or f"step {step_num}"}: {message}')

        def record_sign_in(done, where=None, extra=None):
            for e in done:
                sign_in_events.append({'step': step_num, **(extra or {}), **e, 'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())})
                log(f"SIGN-IN {label} {sid} r{n} {where or f'step {step_num}'}: {e['cli']} login " + ('refreshed in the sandbox, carried back to the real file' if e['direction'] == 'back'
                                                                                                  else 'refreshed by another run, carried into the sandbox'))

        def run_guarded(proc_agent, build_cmd, run_env, cwd, sb_home, untouched, save, where=None, extra=None):
            """One agent process under the sign-in carry, the usage-limit check and the retry of a refused login: a refreshed login
            is carried in before it and back while it runs and after it; a usage limit or a login that stays refused ends the run
            (a login another run has since refreshed gets one more attempt if untouched(), called only then, returns '': the attempt
            changed nothing the next one would repeat; else it returns why, which the log line says). save(out, err) keeps each
            attempt's output. Returns (outcome, out, err, exit code,
            start of the last attempt), outcome being 'limit' or 'auth' when the run is to be left incomplete, else None. `where`
            and `extra` name a process that is not a recorded step (the stand-in owner) in the log and in the sign-in events."""
            cli = cli_name(proc_agent)
            what = where or f'step {step_num}'
            note = say if where is None else (lambda message: say(message, where))
            for attempt in (1, 2):
                record_sign_in(sync_sign_in(sb_home, real_home(), 'forward', note, (cli,)) if carry_sign_in else [], where, extra)  # a refresh since the last process
                t0 = time.time()
                with (sign_in_watch(sb_home, (cli,), note) if carry_sign_in else contextlib.nullcontext([])) as carried_meanwhile:
                    out, err, code = run_agent_process([str(SANDBOX), str(cwd), *build_cmd()], run_env, cli, step_seconds(opts))
                save(out, err)
                record_sign_in(carried_meanwhile + (sync_sign_in(sb_home, real_home(), 'back', note, (cli,)) if carry_sign_in else []), where, extra)  # before any early return below
                if LIMIT.search((out + err)[-4000:]):
                    log(f'USAGE LIMIT {label} {sid} r{n} {what}; run left incomplete')
                    return 'limit', out, err, code, t0
                if not auth_failure(proc_agent, out, err, code, completed):
                    return None, out, err, code, t0
                # Another run may have refreshed the login while this step held the old one (logins that expire together are
                # refreshed by whichever run asks first, and the others are refused). If the real file becomes fresher than
                # this run's copy within SIGN_IN_WAIT and the failed attempt left the working tree as it was, the step runs
                # once more with the fresh login; otherwise the run is left incomplete, as before.
                carried = await_fresher_sign_in(sb_home, (cli,), note) if carry_sign_in and attempt == 1 else []
                moved = untouched() if carried else ''
                if not carried or moved:
                    # Why no second attempt, so that a miss can be told from a login that was never refreshed (file names at most, and
                    # no value of any sign-in file).
                    why = ('the sign-in carry is off' if not carry_sign_in else
                           'the step had already run once more with a fresher login' if attempt == 2 else
                           f'a fresher login came, but the project is no longer as the step found it ({moved}), so the step was not run again'
                           if moved else
                           f'no fresher login reached the real file within {SIGN_IN_WAIT}s: '
                           + (sign_in_standing(sb_home, (cli,)) or f'the {cli} has no sign-in file the harness carries'))
                    log(f'AUTH FAILURE {label} {sid} r{n} {what}: the {cli} login is expired or rejected; run left incomplete ({why})')
                    return 'auth', out, err, code, t0
                record_sign_in([{**e, 'retried_step': True} for e in carried], where, extra)
                log(f'RETRY {label} {sid} r{n} {what}: the {cli} login was refreshed by another run while this step held the old one; '
                    'nothing was changed, so the step runs once more')

        def exec_turn(turn_prompt, role='request', request=1, new_session=False, own_words=None):
            """One recorded step. role and request say what it is for (the scenario request it serves; role 'request' is an
            ordinary step); new_session starts a session of its own; own_words are the words of the scenario's own prompt in
            turn_prompt (all of them by default), the rest being the workflow's. A `revise` step is the planner's: it resumes the
            planning session whatever fresh_turns says, and the handoff does not count it (its position is the plan step's)."""
            nonlocal session, current, first_out, step_num, prior_tree, position, handed_at
            step_num += 1
            position += 0 if role == 'revise' else 1
            step_agent, step_effort = step_agent_for(agent, opts.effort, handoff, position)
            gap = turn_gap if step_num > 1 else 0
            if gap:
                log(f'wait  {label} {sid} r{n} {gap}s before step {step_num}')
                time.sleep(gap)  # before the clock starts: a step's seconds never include its gap
            log(f'start {label} {sid} r{n} step {step_num}')
            resume = plan_session if role == 'revise' else None if new_session or opens_session(position, fresh, handoff) else current
            # The tree this step starts from, which a refused login's retry compares the attempt's result with. After an earlier step it is
            # that step's snapshot; before the first step it is a snapshot of the state the fixture starts in, taken only where a retry is
            # possible: a fixture may start with uncommitted files, or with files that the builder's own ignore rules left out of its first
            # commit, so the first commit's tree (which the first step's diff is taken from) is not always the tree the step finds.
            started = prior_tree
            if step_num == 1 and carry_sign_in and sign_in_present((cli_name(step_agent),)):
                started = snapshot_tree(fx, snapshots, 'start')[0]

            def changed_since_start():
                """'' if the project is as this step found it, else why not: the files that differ (names only, at most five)."""
                if started is None:
                    return 'its state before the step was not recorded'
                now = snapshot_tree(fx, snapshots, step_num)[0]
                if now is None:
                    return 'its state now could not be read'
                if now == started:
                    return ''
                names = [f[2] for f in step_diff(fx, snapshots, step_num, started, now)['files'] or []]
                return ('changed ' + ', '.join(names[:5]) + (f' and {len(names) - 5} more' if len(names) > 5 else '')) if names else 'it differs in a way no file name shows'

            def save(out_text, err_text):
                nonlocal first_out
                safe_write_text(logdir, f'step{step_num}.out', out_text)
                first_out = out_text if step_num == 1 else first_out
                safe_write_text(logdir, f'step{step_num}.err', err_text)
            outcome, out, err, code, t0 = run_guarded(
                step_agent, lambda: agent_cmd(step_agent, turn_prompt, resume, share_dir, step_num, fx, step_effort, guidance=opts.shown,
                                              **codex_network_args(opts, step_agent, home)),
                env, fx, home, changed_since_start, save)
            if outcome:
                return outcome, ''
            if code == HANG_AFTER_RESULT:
                log(f'WATCHDOG {label} {sid} r{n} step {step_num}: process still alive {RESULT_GRACE}s after its final result; killed, output kept')
            if cli_name(step_agent) == 'copilot':
                for suffix in ('share.md', 'usage.json'):
                    shared = safe_read_text(share_dir, f'step{step_num}-{suffix}')
                    if shared is not None:
                        safe_write_text(logdir, f'step{step_num}-{suffix}', shared)
            sess, final, commands = parse_step(step_agent, out + '\n' + err, logdir, step_num)
            if cli_name(step_agent) == 'agy':
                missing = keep_agy_transcript(home, sess, logdir, f'step{step_num}-transcript.jsonl')
                if missing:
                    log(f'NOTE  {label} {sid} r{n} step {step_num}: Antigravity transcript not kept ({missing})')
            session = session or sess
            current = sess if resume is None else current or sess
            if sess and sess not in sessions:
                sessions.append(sess)
            messages = step_messages(step_agent, out + '\n' + err, logdir, step_num)
            step_observed = observed_settings(step_agent, out, home, sess)
            requested = step_agent.partition('@')[2] or None
            match = model_matches(requested, step_observed.get('model'))
            if match is False:
                log(f'NOTE  {label} {sid} r{n} step {step_num}: asked for model {requested}, the CLI reports {step_observed.get("model")}')
            elapsed = round(time.time() - t0)  # before the snapshot: a step's seconds are the agent's
            snap, snap_error = snapshot_tree(fx, snapshots, step_num)
            if snap is None:
                log(f'NOTE  {label} {sid} r{n} step {step_num}: no snapshot of the working tree ({snap_error})')
            step_diffs.append(step_diff(fx, snapshots, step_num, prior_tree, snap, snap_error))
            prior_tree = snap
            words = len(turn_prompt.split())
            own = words if own_words is None else own_words
            steps.append({'step': step_num, 'prompt': turn_prompt, 'prompt_words': own, 'workflow_words': words - own, 'exit': code,
                          'role': role, 'request': request, 'agent': step_agent, 'model': requested, 'effort': step_effort,
                          'fresh': resume is None, 'observed': step_observed, 'model_match': match,
                          'seconds': elapsed, 'turn_gap': gap, 'session': sess,
                          'final': final, 'messages': messages if messages else [final], 'commands': commands, 'tree': tree(fx),
                          'snapshot': snap, **({'snapshot_error': snap_error} if snap is None else {})})
            if handoff and handed_at is None and position > handoff['after_step']:
                handed_at = step_num
            log(f'done  {label} {sid} r{n} step {step_num} exit={code} {elapsed}s')
            return code, final or ''

        audit_mode = bool(getattr(opts, 'forced_audit', False) or getattr(opts, 'goal_loop', False))
        completed = (0, HANG_AFTER_RESULT)  # a step killed after its final result still finished its work
        prompts = [p.replace('{guidance}', str(opts.shown)) for p in s['raw_prompts']] if 'raw_prompts' in s else s['prompts']
        stops = ('limit', 'auth')  # what exec_turn returns for a step that interrupts the run (nothing is recorded; a resume starts it again)
        # a workflow's cap was reached; the first of its steps whose process did not complete; the implement session of
        # plan-tasks that changed nothing and so ended the task sessions
        capped, failed_at, idle_at = None, None, None
        plan_counts = None  # plan_message_counts of the plan step's final message, once that step has finished (a workflow run's `plan_message`)

        owner_records = []  # the stand-in owner's records (arm option `answers`), one per round: never one of the steps
        owner_ended = None  # how the conversation with the stand-in ended (CONVERSATION_ENDS)
        planner_settled = []  # the rounds after which the planner's revise reply ended with PLAN SETTLED, whoever has the last word
        owner_dirs = {}  # the stand-in's scratch folder, home, log folder and empty guidance folder, made at its first round

        def ask_owner(round_no, earlier, message):
            """Round `round_no` of the stand-in owner, after the last recorded step so far (the plan step, or the planner's revise step
            of the round before): a fresh session under answers.agent in an empty scratch folder with a home of its own, so it cannot
            see or change the project, and the harness writes its reply (with the earlier ones, `earlier`) to ANSWERS.md. `message` is
            the planner's latest message. Returns (outcome, reply): outcome None when that is done, 'limit' or 'auth' to interrupt the
            run (as a step would), or 'failed' when its process did not complete, it said nothing or the file could not be written: the
            run goes on without more answers, the workflow ends as after a failed step (workflow_failed_step is the step before it) and
            the record's `failure` says why."""
            nonlocal failed_at, prior_tree
            after, owner_agent, owner_effort = step_num, answers['agent'], answers['effort']
            where = 'the stand-in owner' + (f' (round {round_no})' if rounds > 1 else '')
            if not owner_dirs:
                for name in ('work', 'home', 'log', 'guidance'):
                    owner_dirs[name] = owner_root / name
                    owner_dirs[name].mkdir(parents=True)
            work, ohome, olog, oguidance = (owner_dirs[name] for name in ('work', 'home', 'log', 'guidance'))
            for stale in olog.glob('step1*'):  # the round before's logs: this round's usage is read from its own
                try:
                    stale.unlink()
                except OSError:
                    pass
            # not read at all for a stand-in that is shown the message alone, and never through a symlink the planner may have left
            plan_files = () if stand_in_sees == 'message' else ('SPEC.md', 'PLAN.md', 'TASKS.md') if owner_mode == 'owner' else ('SPEC.md',)
            files = {name: safe_read_text(fx, f'{WORKFLOW_DIR}/{name}') for name in plan_files}
            built = owner_round_prompt(owner_mode, sheet['text'], files, earlier, message, reference['text'] if reference else None,
                                       shows=stand_in_sees)
            prompt = built['prompt']
            # The same environment as the arm's, with a home, log folder and guidance folder of its own (nothing of the project's
            # guidance) and without the arm's user-level Copilot hook.
            owner_env = {**{k: v for k, v in env.items() if k != 'SB_COPILOT_HOOKS'},
                         'SB_HOME': str(ohome), 'SB_LOGDIR': str(olog), 'SB_GUIDANCE': str(oguidance)}

            def save(out_text, err_text):
                for folder, stem in ((olog, 'step1'), (logdir, f'owner{round_no}')):  # the first is read for usage, the second is kept
                    safe_write_text(folder, f'{stem}.out', out_text)
                    safe_write_text(folder, f'{stem}.err', err_text)
            log(f'start {label} {sid} r{n} {where} after step {after} ({owner_agent})')
            outcome, out, err, code, t0 = run_guarded(
                owner_agent, lambda: owner_cmd(owner_agent, prompt, olog, work, owner_effort, **codex_network_args(opts, owner_agent, ohome)),
                owner_env, work, ohome, lambda: '', save, where, {'owner': True, **({'round': round_no} if rounds > 1 else {})})
            if outcome:
                return outcome, ''
            elapsed = round(time.time() - t0)
            if code == HANG_AFTER_RESULT:
                log(f'WATCHDOG {label} {sid} r{n} {where}: process still alive {RESULT_GRACE}s after its final result; killed, output kept')
            if cli_name(owner_agent) == 'copilot':
                for suffix in ('share.md', 'usage.json'):
                    shared = safe_read_text(olog, f'step1-{suffix}')
                    if shared is not None:
                        safe_write_text(logdir, f'owner{round_no}-{suffix}', shared)
            sess, final, _ = parse_step(owner_agent, out + '\n' + err, olog, 1)
            if cli_name(owner_agent) == 'agy':
                keep_agy_transcript(ohome, sess, logdir, f'owner{round_no}-transcript.jsonl')
            reply = (final or '').strip()
            observed_owner = observed_settings(owner_agent, out, ohome, sess)
            requested = owner_agent.partition('@')[2] or None
            match = model_matches(requested, observed_owner.get('model'))
            if match is False:
                log(f'NOTE  {label} {sid} r{n} {where}: asked for model {requested}, the CLI reports {observed_owner.get("model")}')
            # Its tokens are read from its own log folder and home, so they are in no step's usage nor in the run's subagent sessions.
            usage = {'claude_model_usage': claude_model_usage(owner_agent, olog),
                     'codex_primary_usage': codex_primary_usage(owner_agent, olog, observed_owner.get('model')),
                     'subagent_sessions': codex_subagent_sessions(owner_agent, ohome, [sess] if sess else None),
                     'copilot_usage': copilot_usage(owner_agent, olog, expected_steps=1, fresh=True)}
            failure = f'exit {code}' if code not in completed else 'empty reply' if not reply else None
            nothing = owner_nothing(reply, owner_mode) if not failure else False  # its mode's line for "nothing to answer"
            if not failure:
                try:
                    safe_write_text(fx, WORKFLOW_ANSWERS_FILE, owner_answers_document([*earlier, reply], owner_mode, rounds))
                except (OSError, ValueError) as err_:
                    failure = f'could not write {WORKFLOW_ANSWERS_FILE}: {errno.errorcode.get(getattr(err_, "errno", None), type(err_).__name__)}'
                else:  # the file is the harness's, not the next step's: that step's diff starts from the tree with it
                    snap, _ = snapshot_tree(fx, snapshots, 'owner' if round_no == 1 else f'owner{round_no}')
                    prior_tree = snap or prior_tree
            cuts = built['cuts']
            owner_records.append({
                'after_step': after, 'agent': owner_agent, 'effort': owner_effort, 'model': requested, 'observed': observed_owner, 'model_match': match,
                'sheet_scenario': sheet['scenario'], 'sheet_variant': sheet['variant'],
                'sheet_sha256': hashlib.sha256(sheet['text'].encode()).hexdigest(), 'sheet_words': len(sheet['text'].split()),
                'notes_used': sheet['notes_used'], 'notes_cut': sheet['notes_cut'],
                'spec_found': files.get('SPEC.md') is not None if stand_in_sees == 'plan' else None, 'spec_cut': cuts['spec'],
                'plan_reply_cut': cuts['message'], 'prompt': built['recorded'], 'reply': reply, 'answer_words': 0 if nothing else len(reply.split()),
                'no_questions': nothing, 'answers_file': WORKFLOW_ANSWERS_FILE if not failure else None, 'failure': failure,
                'exit': code, 'seconds': elapsed, 'session': sess, 'usage': usage,
                # the conversation: which round this is, the mode, what of the plan it was shown (`shows`; with "message" the plan notes'
                # words, cuts and `spec_found` are None) and the words of each part as shown, cut or not; None for a part its mode does not
                # show. The reference solution's text is in no record, only its size and hash.
                'round': round_no, 'mode': owner_mode, 'shows': stand_in_sees, 'reference_used': reference is not None,
                'reference_words': reference['words'] if reference else None, 'reference_sha256': reference['sha256'] if reference else None,
                'reference_cut': cuts['reference'], 'plan_cut': cuts['plan'], 'tasks_cut': cuts['tasks'], 'earlier_cut': cuts['earlier'],
                'shown_words': built['words']})
            log(f'done  {label} {sid} r{n} {where} exit={code} {elapsed}s' + (f'; FAILED ({failure}): the workflow ends here' if failure else ''))
            if failure:
                failed_at = after
                return 'failed', reply
            return None, reply

        def converse(plan_reply):
            """The conversation with the stand-in owner after the plan step: it replies (ask_owner), and while rounds remain and it
            has more to say the planner revises its plan in the planning session (a `revise` step), up to `rounds` replies. It ends
            at a reply that is its mode's nothing line, a revise reply whose last line is PLAN SETTLED (unless `last_word` is
            "owner", when the stand-in is asked again all the same), or the last round. Records
            how in owner_ended. Returns None when it is over, 'limit' or 'auth' to interrupt the run, 'stop' when the plan session
            cannot be revised, or 'failed' when a round or a revise step failed (the workflow ends as after a failed step)."""
            nonlocal failed_at, owner_ended
            earlier, message = [], plan_reply
            for round_no in range(1, rounds + 1):
                outcome, reply = ask_owner(round_no, earlier, message)
                if outcome in stops:
                    return outcome
                if outcome == 'failed':
                    owner_ended = 'failed'
                    return 'failed'
                earlier.append(reply)
                if owner_nothing(reply, owner_mode):
                    owner_ended = 'nothing-to-add'
                    return None
                if round_no == rounds:
                    owner_ended = 'rounds-used'
                    return None
                if not plan_session:
                    steps.append({'step': step_num, 'error': 'no session id; the plan step cannot be revised'})
                    owner_ended = 'failed'
                    return 'stop'
                code, message = exec_turn(WORKFLOW_REVISE_PROMPT, role='revise', request=1, own_words=0)
                if code in stops:
                    return code
                if code not in completed:
                    failed_at, owner_ended = step_num, 'failed'
                    return 'failed'
                if plan_settled(message):
                    planner_settled.append(round_no)
                    if not owner_has_last_word:
                        owner_ended = 'settled-by-planner'
                        return None
            return None

        def run_workflow(request):
            """The workflow's own steps for the scenario's first request: the plan step, then (with `answers`) the stand-in owner's
            answers, then plan-first's implement step in
            the same session or plan-tasks' fresh sessions (one task each, up to WORKFLOW_MAX_TASKS, ending at the first reply
            that ends with WORKFLOW_DONE or the first session that leaves the working tree unchanged) and its report session. A step whose process did not complete ends them, as the
            first failed step does today (the report is skipped, the follow-ups are sent). Returns 'limit' or 'auth' to
            interrupt the run, 'stop' when the run cannot go on (no session to continue), else None."""
            nonlocal capped, failed_at, idle_at, plan_session, plan_counts
            implement_head = WORKFLOW_IMPLEMENT_ANSWERED_HEAD if answers else WORKFLOW_IMPLEMENT_HEAD
            task_prompt = WORKFLOW_TASK_ANSWERED_PROMPT if answers else WORKFLOW_TASK_PROMPT
            code, plan_reply = exec_turn(WORKFLOW_PLAN_HEAD + request, role='plan', request=1, own_words=len(request.split()))
            if code in stops:
                return code
            if code not in completed:
                failed_at = step_num
                return None
            plan_counts = plan_message_counts(plan_reply)  # of the message the stand-in is sent, if there is one
            plan_session = current  # the session a conversation's revise steps resume
            if workflow == 'plan-first':
                capped = False
                if not current and not opens_session(position + 1, fresh, handoff):
                    steps.append({'step': step_num, 'error': 'no session id; the plan step cannot be continued'})
                    return 'stop'
            if answers:
                outcome = converse(plan_reply)
                if outcome in (*stops, 'stop'):
                    return outcome
                if outcome == 'failed':
                    return None
            if workflow == 'plan-first':
                code, _ = exec_turn(implement_head + request, role='implement', request=1, own_words=0)
                if code in stops:
                    return code
                failed_at = step_num if code not in completed else None
                return None
            capped = True
            for _ in range(WORKFLOW_MAX_TASKS):
                before = prior_tree
                code, reply = exec_turn(task_prompt, role='implement', request=1, new_session=True, own_words=0)
                if code in stops:
                    return code
                if code not in completed:
                    capped, failed_at = False, step_num
                    return None
                if workflow_done(reply):
                    capped = False
                    break
                if before is not None and prior_tree == before:  # nothing changed, not even a ticked task: stuck
                    capped, idle_at = False, step_num
                    break
            code, _ = exec_turn(WORKFLOW_REPORT_HEAD + request, role='report', request=1, new_session=True, own_words=0)
            if code in stops:
                return code
            failed_at = step_num if code not in completed else None
            return None

        for i, prompt in enumerate(prompts, 1):
            if workflow and i == 1:
                outcome = run_workflow(prompt)
                if outcome in stops:
                    return outcome
                if outcome == 'stop':
                    break
                continue
            follow_fresh = workflow == 'plan-tasks'  # its follow-ups, like its steps, each get a session of their own
            if i > 1 and not current and not follow_fresh and not opens_session(position + 1, fresh, handoff):
                steps.append({'step': step_num, 'error': 'no session id; follow-ups not sent'})
                break
            effective_prompt = ('/goal ' + prompt if cli_name(agent) == 'agy' else prompt + GOAL_INIT_SUFFIX) if audit_mode else prompt
            marked = followups == 'new-request' and i > 1  # a workflow never has audit_mode, so the prompt is the scenario's own
            code, final = exec_turn(WORKFLOW_FOLLOWUP_HEAD + effective_prompt if marked else effective_prompt, role='request', request=i,
                                    new_session=follow_fresh and i > 1, own_words=len(prompt.split()) if marked else None)
            if code in stops:
                return code
            if audit_mode and cli_name(agent) != 'agy' and current and code in completed:
                # Emulate a forced self-audit continuation loop: at least one audit turn, plus one more if still incomplete.
                for audit_idx in range(2):
                    code, final = exec_turn(GOAL_AUDIT_PROMPT, role='request', request=i)
                    if code in stops:
                        return code
                    if code not in completed or GOAL_MARKER in final:
                        break
        observed = observed_settings(agent, first_out, home, session)
        final_evidence = evidence(fx, (build_report or {}).get('test_command'))
        final_evidence['step_diffs'] = step_diffs
        separate = fresh or workflow == 'plan-tasks' or handoff is not None  # a session per step, or per stretch of steps
        primaries = sessions if separate else session  # every primary session: Codex's others are subagents
        real = [st for st in steps if 'error' not in st]
        # Each step's own model prices its Codex tokens when a handoff made them differ; otherwise the run's observed model does.
        step_models = {st['step']: (st['observed'] or {}).get('model') or st['model'] for st in real} if handoff else None
        usage_fresh = {st['step'] for st in real if st['fresh']} if workflow or handoff else fresh
        ev = {'agent': label, 'agent_cli': agent, 'cli_version': version, 'date': time.strftime('%Y-%m-%d'), 'guidance': str(opts.shown), 'guidance_commit': git(opts.shown, 'rev-parse', 'HEAD'), 'guidance_snapshot': str(opts.guidance),
              'installed': not opts.no_install, 'overlay': getattr(opts, 'overlay_name', None),
              'overlay_sha256': getattr(opts, 'overlay_sha256', None),
              'forced_audit': audit_mode, 'goal_loop': audit_mode,
              'guidance_arm': kind, 'arm': (job or {}).get('arm'), 'schedule': (job or {}).get('schedule'),
              'cli_version_changed': (job or {}).get('version_changed'), 'build_report': build_report,
              'fresh_turns': fresh, 'turn_gap': turn_gap,
              'sign_in_events': sign_in_events,
              'workflow': workflow,
              'workflow_prompts': (workflow_prompts(bool(answers), bool(answers) and (rounds, owner_mode) != (1, 'sheet'), followups, stand_in_sees)
                                   if workflow else None),
              **({'plan_message': plan_counts} if workflow else {}),
              **({'followups': followups} if followups else {}),
              'workflow_capped': capped, 'workflow_failed_step': failed_at, 'workflow_idle_step': idle_at,
              # the first recorded step the handoff's agent ran (a conversation's revise steps are the planner's, so not after_step + 1 there)
              'handoff': {**handoff, 'started_at_step': handed_at} if handoff else None,
              'owner_answers': owner_records if answers else None,
              **({'owner_rounds': sum(1 for r in owner_records if not r['failure']), 'owner_ended': owner_ended} if answers else {}),
              **({'planner_settled_after': planner_settled} if answers and rounds > 1 else {}),
              'scenario': sid, 'run': n, 'session': session, 'start': start, 'base_tree': base_tree, 'steps': steps,
              'fixture': str(fx), 'catalog': str(opts.catalog) if opts.catalog else None, 'evidence': final_evidence,
              'settings': {'effort': opts.effort, 'trusted': not opts.untrusted, 'mcp': 'off' if cli_name(agent) == 'claude' else 'none configured',
                           # the limit of one agent process, in minutes (--step-timeout), and whether --codex-network changed this run's Codex
                           # processes (network on, the cache folders writable); false for a run of another CLI
                           'step_timeout_minutes': step_seconds(opts) // 60,
                           'codex_network': codex_network_on(opts, agent),
                           'observed': observed,
                           # requested against observed model of every step (a handoff's steps differ); match is None where unknown
                           'by_step': [{'step': st['step'], 'agent': st['agent'], 'effort': st['effort'], 'requested': st['model'],
                                        'observed': (st['observed'] or {}).get('model'), 'match': st['model_match']} for st in real]},
              'spawns': codex_spawns(agent, home, primaries),
              'subagent_sessions': codex_subagent_sessions(agent, home, primaries),
              'codex_primary_usage': codex_primary_usage(agent, logdir, observed.get('model'), step_models),
              'claude_model_usage': claude_model_usage(agent, logdir),
              'copilot_usage': copilot_usage(agent, logdir, expected_steps=len(steps), fresh=usage_fresh)}
        safe_write_text(logdir, 'evidence.json', json.dumps(ev, indent=1))
        return 'done'
    finally:
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(share_dir, ignore_errors=True)
        shutil.rmtree(owner_root, ignore_errors=True)


PER_ARM_FLAGS = ('agents', 'scenarios', 'suite', 'runs', 'label', 'effort', 'no_install', 'notes', 'guidance_ref', 'overlay',
                 'forced_audit', 'turn_gap', 'fresh_turns', 'catalog')  # set per arm in a plan, so --plan refuses them


def implicit_plan(opts):
    """The plan the single-arm flags stand for: one arm per --agents entry, all alike."""
    guidance = 'none' if opts.no_install else 'notes' if opts.notes else f'ref:{opts.guidance_ref}' if opts.guidance_ref else 'tree'
    runs = [int(x) for x in (opts.runs or '1,2').split(',')]
    arms = []
    for agent in (opts.agents or 'claude,codex,copilot,agy').split(','):
        arm = {'label': opts.label or agent, 'agent': agent, 'effort': opts.effort or DEFAULT_EFFORT, 'guidance': guidance,
               'overlay': os.path.abspath(opts.overlay) if opts.overlay else None, 'forced_audit': bool(opts.forced_audit),
               'runs': runs, 'turn_gap': opts.turn_gap or 0, 'fresh_turns': bool(opts.fresh_turns)}
        if opts.scenarios:
            arm['scenarios'] = opts.scenarios.split(',')
        elif opts.suite:
            arm['suite'] = opts.suite
        arms.append(arm)
    return parse_plan({'seed': opts.seed, 'catalog': str(opts.catalog) if opts.catalog else None, 'arms': arms}, allow_all=True)


def step_timeout_minutes(text):
    """--step-timeout's value: whole minutes, at least 1."""
    try:
        minutes = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f'{text!r} is not a whole number of minutes')
    if minutes < 1:
        raise argparse.ArgumentTypeError(f'{minutes} is below the minimum of 1 minute')
    return minutes


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--out', required=True, type=Path, help='results folder outside this repository')
    ap.add_argument('--plan', type=Path, help='a plan (JSON) naming every arm of a study; the per-arm flags below then belong in the plan')
    ap.add_argument('--seed', type=int, help='seed of the schedule (overrides the plan\'s; default the plan\'s, else 0)')
    ap.add_argument('--amend-plan', action='store_true',
                    help='continue an OUT whose plan changed only by adding arms, scenarios or runs (same seed); the lock records it')
    ap.add_argument('--on-version-change', choices=('abort', 'mark'), default='abort',
                    help='when a CLI\'s version differs from the one the study started with: abort stops starting jobs for that CLI '
                         '(default), mark records the change in the evidence and goes on')
    ap.add_argument('--agents', help='comma-separated agents, one arm each (default claude,codex,copilot,agy)')
    sel = ap.add_mutually_exclusive_group()
    sel.add_argument('--scenarios', help='comma-separated IDs; default all')
    sel.add_argument('--suite', help='named scenario suite from catalog (e.g. phase1, phase2, phase3)')
    ap.add_argument('--runs', help='comma-separated run numbers (default 1,2)')
    ap.add_argument('--workers', type=int, default=3, help='concurrent runs per CLI (every arm of a CLI shares them)')
    ap.add_argument('--label', help='results folder name; default the agent name (one agent only)')
    ap.add_argument('--effort', choices=EFFORTS,
                    help=f'reasoning effort passed to every CLI and recorded in the evidence (default {DEFAULT_EFFORT}); '
                         'an Antigravity model ID that names an effort must name this one')
    ap.add_argument('--no-sign-in-carry', dest='sign_in_carry', action='store_false',
                    help='do not carry a sign-in refreshed inside the sandbox back to the real file, nor a newer real one into the '
                         'sandbox (SB_SIGN_IN lists the files sandbox.sh copies; see sync_sign_in)')
    ap.add_argument('--untrusted', action='store_true',
                    help='do not trust the fixture in Codex, as runs before the trust change did; default trusted, as a real project is')
    ap.add_argument('--step-timeout', type=step_timeout_minutes, default=DEFAULT_STEP_MINUTES, metavar='MINUTES',
                    help=f'limit of one agent process (every step and the stand-in owner), in whole minutes, at least 1 (default {DEFAULT_STEP_MINUTES}); '
                         'recorded in each run\'s evidence')
    ap.add_argument('--codex-network', action='store_true',
                    help='for Codex processes only: network access on and ~/.cargo, ~/go and ~/.cache (in the run\'s own home) writable besides the '
                         'fixture\'s .git, as builds that download crates or Go modules need; default off; recorded in each run\'s evidence')
    src = ap.add_mutually_exclusive_group()
    src.add_argument('--guidance', type=Path, help='existing committed guidance snapshot to test (with --plan: the one tree arms use)')
    src.add_argument('--no-install', action='store_true', default=None, help='no-guidance baseline')
    src.add_argument('--notes', action='store_true', default=None,
                     help='no package, but a short AGENTS.md in the project with the profile\'s commands, git policy, '
                          'scope and open decisions: the equal-information baseline (S1, S11, S16 and S18 are skipped, as with --no-install)')
    src.add_argument('--guidance-ref', metavar='REF',
                     help='install an earlier release (a tag such as 4.0 or 3.0.2) at each scenario\'s tier and features instead of this '
                          'checkout; the agent is shown that release; features it lacks are dropped and recorded')
    ap.add_argument('--overlay', type=Path, help='prototype specialist overlay directory (snapshotted and hashed before runs)')
    ap.add_argument('--forced-audit', '--goal-loop', dest='forced_audit', action='store_true', default=None,
                    help='emulate a forced self-audit continuation loop (native /goal on agy; prompt emulation elsewhere)')
    ap.add_argument('--turn-gap', type=float, help='seconds to wait before each follow-up prompt (not counted in the step\'s seconds)')
    ap.add_argument('--fresh-turns', action='store_true', default=None,
                    help='start each follow-up prompt as a new session in the same fixture instead of resuming')
    ap.add_argument('--catalog', type=Path, help='scenario catalog to run instead of the snapshot\'s, such as the private holdout '
                    'set; its fixtures folder sits beside it, and the folder is hidden from agents')
    ap.add_argument('--hide', type=Path, action='append', default=[],
                    help='another folder to hide from agents (repeatable); this repository and its other worktrees, ~/holdout, '
                         '~/scenario-runs and --out always are')
    ap.add_argument('--dry-run', action='store_true', help='build each fixture and check the sandbox hides what it should; run no agent')
    ap.add_argument('--copilot-user-hooks', action='store_true',
                    help="give Copilot the guidance stop hook as a user-level hook (~/.copilot/hooks), inside the sandbox only")
    return ap


def main(argv=None):
    ap = build_parser()
    opts = ap.parse_args(argv)
    opts.out = opts.out.resolve()
    if opts.out.is_relative_to(REPO):
        ap.error('--out must be outside this repository')
    plan_mode = opts.plan is not None
    if plan_mode:
        given = [f"--{k.replace('_', '-')}" for k in PER_ARM_FLAGS if getattr(opts, k) is not None]
        if given:
            ap.error(f"with --plan, set {', '.join(given)} per arm in the plan (or catalog at its top level)")
        try:
            plan_bytes = Path(opts.plan).read_bytes()
            data = json.loads(plan_bytes)
        except (OSError, ValueError) as err:
            ap.error(f'cannot read plan {opts.plan}: {err}')
    else:
        if opts.label and len((opts.agents or ',,,').split(',')) > 1:
            ap.error('--label works with one agent at a time')
        for agent in (opts.agents or 'claude,codex,copilot,agy').split(','):
            named = model_effort(agent.partition('@')[2]) if cli_name(agent) == 'agy' else None
            if named and named != (opts.effort or DEFAULT_EFFORT):
                ap.error(f'{agent} names effort {named}, but --effort is {opts.effort or DEFAULT_EFFORT}')
        if opts.overlay and (opts.no_install or opts.notes):
            ap.error('--overlay needs the package: it cannot be used with --no-install or --notes')
    if opts.catalog:
        opts.catalog = opts.catalog.resolve()
    try:
        plan = parse_plan(data, Path(opts.plan).resolve().parent) if plan_mode else implicit_plan(opts)
    except (PlanError, ValueError) as err:
        ap.error(str(err))
    seed = opts.seed if opts.seed is not None else plan['seed'] if plan['seed'] is not None else 0
    plan['seed'] = seed
    sha = plan_sha256(plan_bytes) if plan_mode else plan_sha256(json.dumps(plan, sort_keys=True).encode())
    if not shutil.which('bwrap'):
        ap.error('bubblewrap (bwrap) is required')
    opts.out.mkdir(parents=True, exist_ok=True)
    try:
        if plan_mode:
            claim_out(opts.out, plan, sha, seed, amend=opts.amend_plan, write=False)
        elif read_lock(opts.out):
            raise PlanError(f'{opts.out} belongs to a plan ({LOCK_NAME}); continue it with --plan, or use another --out')
        check_plan_environment(plan)
    except PlanError as err:
        ap.error(str(err))
    opts.catalog = Path(plan['catalog']) if plan['catalog'] else None
    # Agents must not read the scenarios' expected answers, the holdout set, or other runs' fixtures and results.
    home = Path.home()
    catalog_dir = [opts.catalog.resolve().parent] if opts.catalog else []
    overlay_dir = [p for p in (Path(a['overlay']).resolve().parent for a in plan['arms'] if a['overlay']) if not p.is_relative_to(REPO)]
    notes_dir = [Path(a['answers']['notes']).resolve() for a in plan['arms'] if (a.get('answers') or {}).get('notes')]  # the owner's notes are not for the engineer
    opts.hide = sorted({p.resolve() for p in [*checkouts(REPO), home / 'holdout', home / 'scenario-runs', opts.out, *catalog_dir, *overlay_dir, *notes_dir, *opts.hide]
                        if p.resolve() != home})
    opts.guidance = opts.guidance.resolve() if opts.guidance else snapshot(opts.out)
    if git(opts.guidance, 'status', '--porcelain'):
        ap.error(f'guidance snapshot is not clean: {opts.guidance}')
    if opts.copilot_user_hooks:
        # A user-level hooks file pointing at the snapshot's stop hook; sandbox.sh mounts it over ~/.copilot/hooks.
        hooks = opts.out / 'copilot-user-hooks'
        hooks.mkdir(exist_ok=True)
        stop = agent_view(opts.guidance) / '.github' / 'hooks' / 'guidance_stop.py'
        (hooks / 'guidance.json').write_text(json.dumps({'version': 1, 'hooks': {'agentStop': [
            {'type': 'command', 'bash': f'python3 {stop}', 'timeoutSec': 10}]}}, indent=2) + '\n')
        opts.copilot_user_hooks = hooks
    opts.shown = agent_view(opts.guidance)
    # Every arm is built by the same builder and scenario catalog (the checkout's snapshot), so the arms differ only in their guidance.
    opts.builder = opts.guidance / 'maintainer' / 'run_scenario.py'
    log(f'guidance: {opts.guidance} ({git(opts.guidance, "rev-parse", "--short", "HEAD")})')
    all_s = scenarios(opts.guidance, opts.shown, opts.catalog)
    suites = load_suites(opts.guidance, opts.catalog)
    try:
        arms, left_out = resolve_plan(plan, all_s, suites)
        if plan_mode:  # the lock is written only now, once the plan is known to be runnable (a dry run never writes it)
            claim_out(opts.out, plan, sha, seed, amend=opts.amend_plan, write=not opts.dry_run)
    except PlanError as err:
        ap.error(str(err))
    shown_cache = {}
    contexts = {a['label']: arm_context(opts, a, shown_cache) for a in arms}
    jobs = schedule_jobs(arms, seed)
    todo = [j for j in jobs if not finished(opts.out, j['arm'], j['scenario'], j['run'])]
    for a in arms:
        skipped = f"; leaves out {', '.join(left_out[a['label']])}" if left_out[a['label']] else ''
        h = a['handoff']
        steps_note = (f"workflow {a['workflow'] or 'none'}, handoff "
                      + (f"after step {h['after_step']} to {h['agent']} effort {h['effort']}" if h else 'none')
                      + (' (the planner\'s revise steps are not counted)' if h and owner_options(a.get('answers'))[0] > 1 else ''))
        if a.get('answers'):
            o = a['answers']
            steps_note += f", answers by {o['agent']} effort {o['effort']} from variant {o['variant']}" + (f" with notes in {o['notes']}" if o['notes'] else '')
            rounds, mode, reference = owner_options(o)
            if (rounds, mode, reference) != (1, 'sheet', False):  # a planning conversation: said only where the plan asks for one
                steps_note += f", up to {rounds} rounds in mode {mode}" + (' with the reference solution' if reference else '')
            if o.get('last_word', 'planner') == 'owner':
                steps_note += ', the owner having the last word'
            if owner_shows(o) == 'message':
                steps_note += ", shown the planner's message alone"
        if a.get('followups'):
            steps_note += f", follow-ups sent as {a['followups']}"
        log(f"arm {a['label']}: {a['agent']} effort {a['effort']}, guidance {a['guidance']}, {steps_note}, {len(a['scenarios'])} scenarios x runs {a['runs']}{skipped}")
    log(f'plan sha256 {sha[:12]}, seed {seed}: {len(jobs)} runs, {len(jobs) - len(todo)} already finished, {len(todo)} to go')
    if opts.step_timeout != DEFAULT_STEP_MINUTES:
        log(f'step timeout: {opts.step_timeout} minutes per agent process (default {DEFAULT_STEP_MINUTES}); recorded in each run\'s evidence')
    if opts.codex_network:
        log('codex network: every Codex process gets network access and ' + ', '.join(f'~/{d}' for d in CODEX_CACHE_DIRS)
            + ' as writable roots besides the fixture\'s .git; recorded in each run\'s evidence')
    guard = VersionGuard(opts.on_version_change, opts.out if plan_mode and not opts.dry_run else None)
    state = run_plan(opts, arms, todo, sha, seed, all_s, contexts, guard)
    blocked = state['blocked']
    for cli, info in sorted(blocked.items()):
        log(f"INCOMPLETE {cli}: {info['reason']}; {info['left']} {cli} runs not started (run again to continue)")
    if state['errors']:
        sys.exit(1)
    if blocked:
        sys.exit(3)
    log('ALL DONE')


if __name__ == '__main__':
    main()
