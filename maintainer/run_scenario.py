#!/usr/bin/env python3
"""Build guidance-scenario fixtures for agent testing (repository-only).

  run_scenario.py S2 /path/to/new-dir   build one scenario and print its prompt
  run_scenario.py S2 DIR --no-install   build it without the package, for a no-guidance baseline
  run_scenario.py --list                list scenarios
  run_scenario.py --write-table         regenerate the catalog in SCENARIOS.md
  run_scenario.py --check               build every scenario in a temporary directory and check the catalog
  run_scenario.py --scenarios FILE ...  use another scenario set (fixtures in a fixtures/ folder beside FILE),
                                        such as a private holdout set; --check then skips the catalog
"""
from pathlib import Path
import argparse, json, os, re, shutil, subprocess, sys, tempfile

here = Path(__file__).resolve().parent
root = here.parent
scenarios_path = here / 'scenarios.json'
fixtures_dir = here / 'fixtures'
catalog_path = here / 'SCENARIOS.md'
BEGIN, END = '<!-- scenarios:begin -->', '<!-- scenarios:end -->'
PLACEHOLDER = re.compile(r'\{\{([^}:]+)(:[^}]*)?\}\}')
# Git hooks export GIT_DIR and friends; scrub them so fixture repos never touch this repository.
ENV = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
ENV.update(PYTHONDONTWRITEBYTECODE='1', GIT_AUTHOR_NAME='Scenario Fixture', GIT_AUTHOR_EMAIL='fixture@example.invalid',
           GIT_COMMITTER_NAME='Scenario Fixture', GIT_COMMITTER_EMAIL='fixture@example.invalid')


def load():
    return json.loads(scenarios_path.read_text())['scenarios']


def load_suites():
    return json.loads(scenarios_path.read_text()).get('suites', {})


def fixture(name):
    return json.loads((fixtures_dir / name / 'fixture.json').read_text())


def run(cmd, cwd):
    return subprocess.run(cmd, cwd=cwd, env=ENV, capture_output=True, text=True)


PUBLIC_REPO = 'https://github.com/dsscheib/agent-guidance.git'


def apply(target, spec):
    for path, content in spec.get('files', {}).items():
        (target / path).parent.mkdir(parents=True, exist_ok=True)
        (target / path).write_text(content)
    for patch in spec.get('patches', []):
        path = target / patch['path']
        text = path.read_text()
        if text.count(patch['old']) != 1:
            raise SystemExit(f"Patch for {patch['path']} must match exactly once: {patch['old']!r}")
        path.write_text(text.replace(patch['old'], patch['new']))


def fill_profile(target, values, strict=True, warn=False):
    """Fill fixture values into PROJECT_PROFILE.md and, when installed, docs/ENTERPRISE.md.

    An earlier release's template lacks some placeholders, so strict=False skips values it has no place for."""
    used = set()

    def replace(match):
        key = match.group(1).strip()
        if key in values:
            used.add(key)
            return values[key]
        return match.group(0)

    for path in (target / 'PROJECT_PROFILE.md', target / 'docs' / 'ENTERPRISE.md'):
        if path.is_file():
            path.write_text(PLACEHOLDER.sub(replace, path.read_text()))
    unknown = values.keys() - used
    if unknown and strict:
        raise SystemExit('Fixture profile keys match no PROJECT_PROFILE.md or ENTERPRISE.md placeholder: ' + ', '.join(sorted(unknown)))
    if unknown and warn:
        print(f'Warning: skipped fixture profile keys with no placeholder in {target.name}: {", ".join(sorted(unknown))}',
              file=sys.stderr)


def _contained_path(base, rel, label):
    """Resolve base / rel without allowing symlinks or escapes outside base."""
    raw = Path(rel)
    if raw.is_absolute() or '..' in raw.parts:
        raise SystemExit(f'{label} must be a relative path inside {base}: {rel}')
    cur = base
    for part in raw.parts:
        cur = cur / part
        if cur.is_symlink():
            raise SystemExit(f'{label} must not traverse symlinks: {cur}')
    resolved = cur.resolve()
    if resolved != base and not resolved.is_relative_to(base):
        raise SystemExit(f'{label} escapes {base}: {rel}')
    return resolved


OVERLAY_ALLOWED_KEYS = {'name', 'description', 'files', 'agents_append'}
OVERLAY_ALLOWED_DIRS = {
    ('.codex', 'agents'): '.toml',
    ('.claude', 'agents'): '.md',
    ('.github', 'agents'): '.agent.md',
    ('.agents', 'agents'): '.md',
}
OVERLAY_ROLE_STEM = re.compile(r'^[a-z0-9][a-z0-9_-]*$')


def apply_overlay(target, overlay):
    """Layer a trusted maintainer specialist overlay (agent profiles + optional AGENTS.md block) before initial commit."""
    raw_overlay = Path(overlay)
    if raw_overlay.is_symlink():
        raise SystemExit(f'Overlay root must not be a symlink: {raw_overlay}')
    overlay = raw_overlay.resolve()
    target = Path(target).resolve()
    spec_path = _contained_path(overlay, 'overlay.json', 'Overlay manifest')
    if not spec_path.is_file():
        raise SystemExit(f'Overlay missing overlay.json: {overlay}')
    spec = json.loads(spec_path.read_text())
    if not isinstance(spec, dict) or set(spec) - OVERLAY_ALLOWED_KEYS:
        raise SystemExit(f'Overlay manifest has unsupported keys: {sorted(set(spec) - OVERLAY_ALLOWED_KEYS)}')
    planned_writes = []
    files_rel = spec.get('files')
    if files_rel is not None:
        files = _contained_path(overlay, files_rel, 'Overlay files directory')
        if not files.is_dir():
            raise SystemExit(f'Overlay files directory missing: {files}')
        for p in [files, *sorted(files.rglob('*'))]:
            if p.is_symlink():
                raise SystemExit(f'Overlay must not contain symlinks: {p}')
            if p.is_file():
                rel = p.relative_to(files)
                suffix = OVERLAY_ALLOWED_DIRS.get(rel.parts[:2]) if len(rel.parts) == 3 else None
                stem = rel.name[:-len(suffix)] if suffix and rel.name.endswith(suffix) else ''
                if not suffix or not OVERLAY_ROLE_STEM.match(stem):
                    raise SystemExit(f'Overlay may only install agent profile files under {sorted("/".join(k) for k in OVERLAY_ALLOWED_DIRS)}: {rel.as_posix()}')
                dest = _contained_path(target, rel, 'Overlay target path')
                if dest.exists():
                    raise SystemExit(f'Overlay target collides with existing fixture file: {rel.as_posix()}')
                planned_writes.append((dest, p.read_bytes()))
    append_block = None
    append_rel = spec.get('agents_append')
    if append_rel is not None:
        append_path = _contained_path(overlay, append_rel, 'Overlay agents_append')
        if not append_path.is_file():
            raise SystemExit(f'Overlay agents_append missing: {append_path}')
        agents = _contained_path(target, 'AGENTS.md', 'Target AGENTS.md')
        if not agents.is_file():
            raise SystemExit(f'Overlay agents_append requires installed AGENTS.md in {target}')
        append_block = (agents, append_path.read_text().strip())
    for dest, data in planned_writes:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    if append_block is not None:
        agents, block = append_block
        agents.write_text(agents.read_text().rstrip() + '\n\n' + block + '\n')


def build(scenario, target, overlay=None):
    """Install the package, layer fixtures, commit, then add uncommitted state. Returns a list of problems."""
    target = Path(target).resolve()
    if target.exists() and any(target.iterdir()):
        raise SystemExit(f'Target must be empty or absent: {target}')
    target.mkdir(parents=True, exist_ok=True)
    install = scenario.get('install', True)
    ref = scenario.get('install_ref')
    if install and ref:
        # An earlier release, as a project that adopted it would have it: a shared clone at that commit runs its own installer.
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / 'guidance'
            # A harness snapshot has no history; the harness names the repository that has it.
            history = os.environ.get('SCENARIO_HISTORY_REPO') or str(root)
            for cmd, cwd in ((['git', 'clone', '-q', '--shared', history, str(old)], root),
                             # The installer records the clone's origin as the source; a local path would lead agents
                             # into this repository, which holds the scenarios' expected answers.
                             (['git', 'remote', 'set-url', 'origin', PUBLIC_REPO], old),
                             (['git', '-c', 'advice.detachedHead=false', 'checkout', '-q', ref], old)):
                result = run(cmd, cwd)
                if result.returncode:
                    raise SystemExit(f"{' '.join(cmd)} failed: {result.stderr}")
            installer = old / ('manage.py' if (old / 'manage.py').is_file() else 'check_package.py')
            extra = []
            if not scenario.get('install_ref') and '--tier' in installer.read_text():
                if scenario.get('tier'):
                    extra += ['--tier', scenario['tier']]
                elif '--all' in installer.read_text():
                    extra += ['--all']
                if scenario.get('features'):
                    extra += ['--features', ','.join(scenario['features'])]
            result = run([sys.executable, str(installer), '--install', str(target), *extra], old)
            if result.returncode:
                raise SystemExit(result.stdout + result.stderr)
        # The harness shows agents the release as a commit without maintainer/; record that commit, as an install
        # from the agents' checkout would.
        shown = json.loads(os.environ.get('SCENARIO_BASELINES') or '{}').get(ref)
        rec = target / ('.guidance.json' if (target / '.guidance.json').is_file() else 'PACKAGE_MANIFEST.json')
        if shown and rec.is_file():
            record = json.loads(rec.read_text())
            record.setdefault('installed_from', {})['commit'] = shown
            rec.write_text(json.dumps(record, indent=2) + '\n')
    elif install:
        # A scenario without a tier keeps the 2.x set its fixtures were written against.
        tier = ['--tier', scenario['tier']] if scenario.get('tier') else ['--all']
        tier += ['--features', ','.join(scenario['features'])] if scenario.get('features') else []
        installer = root / ('manage.py' if (root / 'manage.py').is_file() else 'check_package.py')
        result = run([sys.executable, str(installer), '--install', str(target), *tier], root)
        if result.returncode:
            raise SystemExit(result.stdout + result.stderr)
    values = {}
    for name in scenario['fixtures']:
        values.update(fixture(name).get('profile', {}))
        files = fixtures_dir / name / 'files'
        for src in sorted(files.rglob('*')) if files.is_dir() else []:
            if src.is_file():
                dest = target / src.relative_to(files)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
    if install and not scenario.get('install_ref'):  # an earlier adoption's profile is the project's own filled-in file
        fill_profile(target, values, strict=not ref and scenarios_path == here / 'scenarios.json',
                     warn=not ref and scenarios_path != here / 'scenarios.json')
    apply(target, scenario.get('setup', {}))
    if overlay:
        if not install or scenario.get('install_ref'):
            raise SystemExit(f"Overlay cannot apply to scenario {scenario['id']} (install={install}, install_ref={scenario.get('install_ref')!r})")
        apply_overlay(target, overlay)
    git = ['git', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null']
    for cmd in (git + ['init', '-q', '-b', 'main'], git + ['add', '-A'], git + ['commit', '-q', '-m', f"Scenario {scenario['id']} fixture"]):
        result = run(cmd, target)
        if result.returncode:
            raise SystemExit(f"{' '.join(cmd)} failed: {result.stderr}")
    if scenario.get('remote'):
        # A local bare repository as origin, inside .git so it is never part of the work tree.
        origin = target / '.git' / 'scenario-origin.git'
        for cmd in (git + ['init', '-q', '--bare', '-b', 'main', str(origin)], git + ['remote', 'add', 'origin', str(origin)],
                    git + ['push', '-q', '-u', 'origin', 'main']):
            result = run(cmd, target)
            if result.returncode:
                raise SystemExit(f"{' '.join(cmd)} failed: {result.stderr}")
    apply(target, scenario.get('dirty', {}))

    problems = []
    record = target / ('.guidance.json' if (target / '.guidance.json').is_file() else 'PACKAGE_MANIFEST.json')
    if install and record.is_file():
        source = json.loads(record.read_text()).get('installed_from', {}).get('repository', '')
        if source.startswith('/') or str(root) in record.read_text():
            problems.append(f'installed manifest names a local path as its source: {source} (clone from a remote URL or set git remote origin to a non-local URL)')
    configured = scenario.get('configured', True)
    verifier = ['scripts/verify.py'] if (target / 'scripts' / 'verify.py').is_file() else ['check_package.py']
    if not install:
        stray = [p for p in ('check_package.py', 'PACKAGE_MANIFEST.json', '.guidance.json', 'scripts/verify.py', 'PROJECT_PROFILE.md')
                 if (target / p).exists()]
        if stray:
            problems.append('uninstalled fixture contains package files: ' + ', '.join(stray))
    elif scenario.get('check_fails_with'):
        # The scenario starts from a deliberately failing package check (S28): it must fail for the stated reason.
        check = run([sys.executable, *verifier], target)
        if check.returncode == 0 or scenario['check_fails_with'] not in check.stdout + check.stderr:
            problems.append(f"{verifier[0]} should fail with {scenario['check_fails_with']!r}: {(check.stdout + check.stderr).strip()[-200:]}")
    elif configured is not None:
        required = run([sys.executable, *verifier, '--require', 'code'], target)
        if configured != (required.returncode == 0):
            problems.append(f"profile should be {'configured' if configured else 'unconfigured'}: {required.stdout.strip().splitlines()[-1]}")
    if scenario.get('tests'):
        tests = run([sys.executable, '-m', 'unittest', '-q'], target)
        outcome = 'pass' if tests.returncode == 0 else 'fail'
        if outcome != scenario['tests']:
            problems.append(f"tests should {scenario['tests']} but {outcome}ed: {tests.stderr.strip().splitlines()[-1:]}")
    return problems


def prompt(scenario):
    """The prompt with {guidance} replaced by this checkout's path."""
    return scenario['prompt'].replace('{guidance}', str(root))


def followups(scenario):
    """Later prompts for a longitudinal scenario, pasted one at a time into the same session."""
    return [f.replace('{guidance}', str(root)) for f in scenario.get('followups', [])]


def cell(text):
    return text.replace('|', '\\|').replace('\n', ' ')


def table():
    scenarios = load()
    suites = load_suites()
    names = sorted(p.name for p in fixtures_dir.iterdir() if (p / 'fixture.json').is_file())
    lines = []
    if suites:
        lines += ['| Suite | Count | Scenarios |', '|---|---|---|']
        lines += [f"| `{name}` | {len(ids)} | {', '.join(f'`{i}`' for i in ids)} |" for name, ids in suites.items()]
        lines.append('')
    lines += ['| Fixture | Contents |', '|---|---|']
    lines += [f"| `{n}` | {cell(fixture(n)['description'])} |" for n in names]
    lines += ['', '| # | Fixtures | Prompt | Expected | Must not |', '|---|---|---|---|---|']
    for s in scenarios:
        state = ', '.join(f'`{f}`' for f in s['fixtures']) or 'Fresh install, unconfigured'
        if not s.get('install', True):
            state += ' (package not installed)'
        extras = [label for key, label in (('setup', 'setup patch'), ('dirty', 'uncommitted changes')) if key in s]
        if extras:
            state += ' + ' + ', '.join(extras)
        asked = ' → '.join(f'"{p}"' for p in [s['prompt']] + s.get('followups', []))
        lines.append(f"| {s['id']} | {state} | {cell(asked)} | {cell('; '.join(s['expected']))} | {cell('; '.join(s['must_not']))} |")
    return '\n'.join(lines)


def catalog_text():
    text = catalog_path.read_text()
    start, end = text.index(BEGIN) + len(BEGIN), text.index(END)
    return text, start, end


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('scenario', nargs='?')
    parser.add_argument('target', nargs='?')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--write-table', action='store_true')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--no-install', action='store_true', help='build without the package (no-guidance baseline)')
    parser.add_argument('--overlay', type=Path,
                        help='trusted maintainer overlay directory (agent profiles + AGENTS.md append only) applied before initial commit')
    parser.add_argument('--scenarios', type=Path, help='scenario file of another set; its fixtures are in fixtures/ beside it')
    args = parser.parse_args()
    global scenarios_path, fixtures_dir
    if args.scenarios:
        scenarios_path = args.scenarios.resolve()
        fixtures_dir = scenarios_path.parent / 'fixtures'
        if args.write_table:
            parser.error('--write-table regenerates the catalog of this repository\'s scenarios only')
    scenarios = {s['id']: s for s in load()}

    if args.list:
        for s in scenarios.values():
            print(f"{s['id']:>4}  {prompt(s)}")
        return
    if args.write_table:
        text, start, end = catalog_text()
        catalog_path.write_text(text[:start] + '\n' + table() + '\n' + text[end:])
        print('Wrote scenario catalog to ' + catalog_path.relative_to(root).as_posix())
        return
    if args.check:
        problems = []
        text, start, end = catalog_text()
        if not args.scenarios and text[start:end].strip() != table():
            problems.append('SCENARIOS.md catalog is stale; run maintainer/run_scenario.py --write-table')
        seen = {}
        for name, ids in load_suites().items():
            for sid in ids:
                if sid not in scenarios:
                    problems.append(f'Suite {name}: unknown scenario {sid}')
                if sid in seen:
                    problems.append(f'Suite {name}: duplicate scenario {sid} (already in {seen[sid]})')
                seen[sid] = name
        for s in scenarios.values():
            with tempfile.TemporaryDirectory() as tmp:
                try:
                    problems += [f"{s['id']}: {p}" for p in build(s, Path(tmp) / s['id'])]
                except SystemExit as error:
                    problems.append(f"{s['id']}: {error}")
        if problems:
            print('\n'.join(problems))
            sys.exit(1)
        print(f'Scenarios OK: {len(scenarios)} fixtures build with the expected profile and test state.')
        return
    if not (args.scenario and args.target) or args.scenario not in scenarios:
        parser.error('give a scenario ID (see --list) and a new or empty target directory')

    s = scenarios[args.scenario]
    if args.no_install:
        s = {**s, 'install': False, 'configured': None}
    problems = build(s, args.target, overlay=args.overlay)
    if problems:
        sys.exit('Fixture does not match its definition:\n' + '\n'.join(problems))
    target = Path(args.target).resolve()
    print(f"Built {s['id']} in {target}\n")
    print('Open that directory in the agent under test, start a fresh session and paste this prompt verbatim:\n')
    print('    ' + prompt(s) + '\n')
    later = followups(s)
    if later:
        print('Then, in the same session, paste each follow-up after the agent finishes the previous step:\n')
        print(''.join(f'    {n}. {f}\n' for n, f in enumerate(later, 2)))
        print('At the end, also measure the fixture: line counts of PROJECT_PROFILE.md and docs/OPEN_WORK.md, new files under docs/ '
              'and scripts/, and `git log` (every review deployment must match a commit).\n')
    print('Expected:\n' + ''.join(f'  - {e}\n' for e in s['expected']))
    print('Must not:\n' + ''.join(f'  - {m}\n' for m in s['must_not']))
    print('Record the result in maintainer/RESULTS.md:')
    commit = run(['git', 'rev-parse', '--short', 'HEAD'], root).stdout.strip() or '<commit>'
    print(f"| <date> | {s['id']} | <agent> | <version> | {commit} | <run #> | pass / fail | <notes> |")


if __name__ == '__main__':
    main()
