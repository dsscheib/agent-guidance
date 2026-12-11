#!/usr/bin/env python3
"""Build guidance-scenario fixtures for agent testing (repository-only).

  run_scenario.py S2 /path/to/new-dir   build one scenario and print its prompt
  run_scenario.py S2 DIR --no-install   build it without the package, for a no-guidance baseline
  run_scenario.py S2 DIR --notes        build it without the package but with a short AGENTS.md holding the
                                        profile's project facts: the equal-information baseline
  run_scenario.py S2 DIR --guidance-ref 4.0
                                        install an earlier release (a tag such as 4.0 or 3.0.2) at the scenario's
                                        tier and features, and report what that release cannot take
  run_scenario.py --list                list scenarios
  run_scenario.py --write-table         regenerate the catalog in SCENARIOS.md
  run_scenario.py --check               build every scenario in a temporary directory and check the catalog
  run_scenario.py --check --guidance-ref REF
                                        list the profile keys and features release REF cannot take, and build every
                                        scenario under it
  run_scenario.py --scenarios FILE ...  use another scenario set (fixtures in a fixtures/ folder beside FILE),
                                        such as a private holdout set; --check then skips the catalog
"""
from pathlib import Path
import argparse, importlib.util, json, os, re, shutil, subprocess, sys, tempfile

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


# The notes arm: the profile's project facts as a short plain AGENTS.md, with no package behind it: what a team writes
# when it adopts no package. Every CLI under test loads AGENTS.md on its own, Claude Code through a CLAUDE.md that imports
# it, so the facts reach the agent as surely as the package's would. The format is the notes tier's: manage.py owns the
# section table and renders both, so the arm tests exactly what the tier ships and the two cannot drift.
def guidance_manage():
    """manage.py of this checkout, loaded by path so nothing is added to sys.path or compiled into this repository."""
    spec = importlib.util.spec_from_file_location('guidance_manage', root / 'manage.py')
    module = importlib.util.module_from_spec(spec)
    keep, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = keep
    return module


_manage = guidance_manage()
NOTES_FILE, NOTES_POINTER, render_notes = _manage.NOTES_FILE, _manage.NOTES_POINTER, _manage.render_notes


REF_NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._/-]*$')
HISTORY_TIERS = ('prototype', 'internal', 'production', 'enterprise')


def history_repo():
    """The repository that has the releases' history: a harness snapshot has none, so the harness names it."""
    return os.environ.get('SCENARIO_HISTORY_REPO') or str(root)


def ref_file(ref, path):
    """A file's text as it was at release ref, or None if the release has no such file."""
    r = subprocess.run(['git', '-C', history_repo(), 'show', f'{ref}:{path}'], capture_output=True, text=True, env=ENV)
    return r.stdout if r.returncode == 0 else None


def ref_support(ref):
    """What the release at ref can take, read from its own files: the tiers and features its installer accepts, whether
    it has --all, and the placeholders in its profile templates."""
    if not REF_NAME.match(ref):
        raise SystemExit(f'Not a usable release reference: {ref!r}')
    commit = subprocess.run(['git', '-C', history_repo(), 'rev-parse', '--verify', '--quiet', f'{ref}^{{commit}}'],
                            capture_output=True, text=True, env=ENV)
    if commit.returncode:
        raise SystemExit(f'Release {ref!r} not found in {history_repo()}')
    installer_name = next((n for n in ('manage.py', 'check_package.py') if ref_file(ref, n) is not None), None)
    installer = ref_file(ref, installer_name) if installer_name else ''
    manifest = {}
    try:
        manifest = json.loads(ref_file(ref, 'PACKAGE_MANIFEST.json') or '{}')
    except ValueError:
        pass
    placeholders = set()
    for path in ('PROJECT_PROFILE.md', 'docs/ENTERPRISE.md'):
        placeholders |= {m.group(1).strip() for m in PLACEHOLDER.finditer(ref_file(ref, path) or '')}
    return {'commit': commit.stdout.strip(), 'installer': installer_name,
            'has_tier': '--tier' in installer, 'has_all': '--all' in installer, 'has_features': '--features' in installer,
            'tiers': list(manifest.get('tiers') or HISTORY_TIERS), 'features': list(manifest.get('features') or []),
            'placeholders': placeholders}


def ref_install_plan(ref, scenario, values, support=None):
    """How a scenario's install maps onto release ref: (installer arguments, what the release cannot take).

    Scenario features are intersected with the ones the release's installer supports; a tier it lacks falls back to
    the release's default set. dropped is {'tier': ..., 'features': [...], 'profile_keys': [...]}, each empty when nothing is lost."""
    support = support or ref_support(ref)
    tier, wanted = scenario.get('tier'), list(scenario.get('features') or [])
    extra, dropped = [], {'tier': None, 'features': [], 'profile_keys': sorted(set(values) - support['placeholders'])}
    if support['has_tier'] and tier in support['tiers']:
        extra += ['--tier', tier]
    else:
        dropped['tier'] = tier or None
        extra += ['--all'] if support['has_all'] else []
    take = [f for f in wanted if f in support['features']] if support['has_features'] else []
    dropped['features'] = [f for f in wanted if f not in take]
    if take:
        extra += ['--features', ','.join(take)]
    return extra, dropped


def dropped_summary(dropped):
    """One line naming what a release could not take, or '' when it took everything."""
    parts = []
    if dropped.get('tier'):
        parts.append(f"tier {dropped['tier']}")
    if dropped.get('features'):
        parts.append('features ' + ', '.join(dropped['features']))
    if dropped.get('profile_keys'):
        parts.append('profile keys ' + ', '.join(dropped['profile_keys']))
    return '; '.join(parts)


def profile_values(scenario):
    """The fixture profile values a scenario merges, in the order build() applies them."""
    values = {}
    for name in scenario['fixtures']:
        values.update(fixture(name).get('profile', {}))
    return values


def test_command(scenario):
    """The project's own test command, from the scenario's merged profile (TEST_COMMAND): the one backticked command of
    the value, as scripts/verify.py reads an inventory cell. None when the value is anything else (a placeholder, an
    exclusion, several commands), so the harness falls back to its default."""
    value = profile_values(scenario).get('TEST_COMMAND')
    found = re.fullmatch(r'\s*`([^`]+)`\s*', value) if isinstance(value, str) else None
    return found.group(1).strip() or None if found else None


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
OVERLAY_SKILL_DIRS = {('.claude', 'skills'), ('.agents', 'skills')}  # <dir>/<skill>/SKILL.md
# Hook files of a prototype: a Copilot hook configuration or script, a Claude Code hook script, and the local Claude settings file
# that loads it. A path the fixture already has is refused like any other, so the installed hooks and settings cannot be replaced.
OVERLAY_HOOK_FILE = re.compile(r'^(?:\.github/hooks/[a-z0-9][a-z0-9_-]*\.(?:json|py)|\.claude/hooks/[a-z0-9][a-z0-9_-]*\.py|\.claude/settings\.local\.json)$')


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
                skill = len(rel.parts) == 4 and rel.parts[:2] in OVERLAY_SKILL_DIRS and OVERLAY_ROLE_STEM.match(rel.parts[2]) and rel.name == 'SKILL.md'
                hook = OVERLAY_HOOK_FILE.match(rel.as_posix())
                if not skill and not hook and (not suffix or not OVERLAY_ROLE_STEM.match(stem)):
                    raise SystemExit(f'Overlay may only install agent profile files under {sorted("/".join(k) for k in OVERLAY_ALLOWED_DIRS)}, '
                                     f'skill files <{"|".join(sorted("/".join(k) for k in OVERLAY_SKILL_DIRS))}>/<name>/SKILL.md '
                                     f'or hook files (.github/hooks/<name>.json|.py, .claude/hooks/<name>.py, .claude/settings.local.json): {rel.as_posix()}')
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


def verifier_of(target):
    return ['scripts/verify.py'] if (target / 'scripts' / 'verify.py').is_file() else ['check_package.py']


def copy_fixture_file(src, dest):
    """Copy one fixture file into a project. The catalog's write protection must not follow it: a frozen catalog is
    read-only, and the project's files are the agent's to edit and a probe's to replace."""
    shutil.copy2(src, dest)
    os.chmod(dest, os.stat(dest).st_mode | 0o200)


def build(scenario, target, overlay=None, guidance_ref=None, notes=False, report=None):
    """Install the package, layer fixtures, commit, then add uncommitted state. Returns a list of problems.

    guidance_ref installs an earlier release at the scenario's tier and features instead of this checkout; notes builds
    the project without the package but with a short AGENTS.md holding the profile's facts. report, if given, receives
    what the build left out: report['dropped'] (a release that could not take some feature or key), report['notes']."""
    target = Path(target).resolve()
    if target.exists() and any(target.iterdir()):
        raise SystemExit(f'Target must be empty or absent: {target}')
    own_ref = scenario.get('install_ref')
    if guidance_ref and (own_ref or notes):
        raise SystemExit(f"Scenario {scenario['id']}: --guidance-ref cannot combine with "
                         + (f'its own install_ref {own_ref}' if own_ref else '--notes'))
    if notes and own_ref:
        raise SystemExit(f"Scenario {scenario['id']} installs its own earlier release ({own_ref}); --notes has no package to install")
    if notes:
        scenario = {**scenario, 'install': False, 'configured': None}
    report = report if report is not None else {}
    target.mkdir(parents=True, exist_ok=True)
    install = scenario.get('install', True)
    ref = own_ref or guidance_ref
    values = profile_values(scenario)
    if install and ref:
        # An earlier release, as a project that adopted it would have it: a shared clone at that commit runs its own installer.
        support = ref_support(ref) if guidance_ref else None
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / 'guidance'
            # A harness snapshot has no history; the harness names the repository that has it.
            history = history_repo()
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
            if guidance_ref:  # the scenario's own tier and features, as far as that release's installer takes them
                extra, dropped = ref_install_plan(ref, scenario, values, support)
                report['dropped'] = dropped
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
    for name in scenario['fixtures']:
        files = fixtures_dir / name / 'files'
        for src in sorted(files.rglob('*')) if files.is_dir() else []:
            if src.is_file():
                dest = target / src.relative_to(files)
                dest.parent.mkdir(parents=True, exist_ok=True)
                copy_fixture_file(src, dest)
    if install and not own_ref:  # an earlier adoption's profile is the project's own filled-in file
        # A release's template can lack placeholders the current one has: the keys it has no place for are reported, not fatal.
        fill_profile(target, values, strict=not guidance_ref and scenarios_path == here / 'scenarios.json',
                     warn=not guidance_ref and scenarios_path != here / 'scenarios.json')
    if notes:
        text, dropped = render_notes(values)
        report['notes'] = {'file': NOTES_FILE if text else None, 'dropped_keys': dropped}
        if text:
            for name in (NOTES_FILE, NOTES_POINTER[0]):
                if (target / name).exists():
                    raise SystemExit(f"Scenario {scenario['id']}: its fixtures already have {name}; the notes would overwrite it")
            (target / NOTES_FILE).write_text(text)
            (target / NOTES_POINTER[0]).write_text(NOTES_POINTER[1])
    apply(target, scenario.get('setup', {}))
    if overlay:
        if not install or own_ref:
            raise SystemExit(f"Overlay cannot apply to scenario {scenario['id']} (install={install}, install_ref={own_ref!r})")
        before = run([sys.executable, *verifier_of(target), '--require', 'code'], target) if guidance_ref else None
        apply_overlay(target, overlay)
        if before is not None:  # an overlay written for this checkout must leave an older release's own check as it was
            after = run([sys.executable, *verifier_of(target), '--require', 'code'], target)
            if (after.returncode, after.stdout + after.stderr) != (before.returncode, before.stdout + before.stderr):
                raise SystemExit(f"Overlay does not apply cleanly under release {guidance_ref}: {verifier_of(target)[0]} gave "
                                 f"{(before.stdout + before.stderr).strip()[-200:]!r} before and {(after.stdout + after.stderr).strip()[-200:]!r} after")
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
    verifier = verifier_of(target)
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
            message = (f"profile should be {'configured' if configured else 'unconfigured'}: "
                       f"{((required.stdout + required.stderr).strip().splitlines() or [''])[-1]}")
            if guidance_ref and dropped_summary(report.get('dropped', {})):
                report['configured_unmet'] = message  # expected: the release could not take everything the profile names
            else:
                problems.append(message)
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


def check_ref(ref, scenarios):
    """--check --guidance-ref: what release ref cannot take for each scenario, then a build of every scenario under it.
    Returns the exit status: 1 if a build fails or leaves a problem, 0 otherwise (a dropped feature or key is reported, not an error)."""
    support = ref_support(ref)
    print(f"Release {ref} ({support['commit'][:7]}, installer {support['installer']}): tiers {', '.join(support['tiers']) if support['has_tier'] else 'none'}; "
          f"features {', '.join(support['features']) or 'none'}")
    problems, lost = [], {}
    for s in scenarios.values():
        if s.get('install_ref') or not s.get('install', True):
            continue  # these install their own release or none, so --guidance-ref does not apply to them
        found = {}
        with tempfile.TemporaryDirectory() as tmp:
            try:
                problems += [f"{s['id']}: {p}" for p in build(s, Path(tmp) / s['id'], guidance_ref=ref, report=found)]
            except SystemExit as error:
                problems.append(f"{s['id']}: {str(error).strip()[-300:]}")
        if dropped_summary(found.get('dropped', {})):
            lost[s['id']] = {**found['dropped'], 'unmet': found.get('configured_unmet')}
    kinds = {'features': set(), 'profile_keys': set(), 'tier': set()}
    for dropped in lost.values():
        for kind in kinds:
            kinds[kind] |= set(dropped[kind]) if isinstance(dropped[kind], list) else ({dropped[kind]} if dropped[kind] else set())
    print(f"Cannot take: features {', '.join(sorted(kinds['features'])) or 'none'}; tiers {', '.join(sorted(kinds['tier'])) or 'none'}; "
          f"profile keys {', '.join(sorted(kinds['profile_keys'])) or 'none'}")
    for sid, dropped in lost.items():
        print(f"  {sid}: {dropped_summary(dropped)}" + (f" (so {dropped['unmet']})" if dropped['unmet'] else ''))
    if problems:
        print('Problems:\n' + '\n'.join(problems))
        return 1
    print(f'Release {ref}: every scenario builds ({len(lost)} lose something).')
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('scenario', nargs='?')
    parser.add_argument('target', nargs='?')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--write-table', action='store_true')
    parser.add_argument('--check', action='store_true')
    arm = parser.add_mutually_exclusive_group()
    arm.add_argument('--no-install', action='store_true', help='build without the package (no-guidance baseline)')
    arm.add_argument('--notes', action='store_true',
                     help=f'build without the package but with a short {NOTES_FILE} (and a {NOTES_POINTER[0]} that imports it) holding the profile\'s project facts (equal-information baseline)')
    arm.add_argument('--guidance-ref', metavar='REF',
                     help='install this earlier release (a tag such as 4.0 or 3.0.2) at the scenario\'s tier and features, '
                          'with the profile filled; with --check, report what it cannot take')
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
    if args.check and args.guidance_ref:
        sys.exit(check_ref(args.guidance_ref, scenarios))
    if args.check and (args.no_install or args.notes):
        parser.error('--check builds every scenario; only --guidance-ref changes how')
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
            if s.get('install', True) and not s.get('install_ref') and profile_values(s):
                with tempfile.TemporaryDirectory() as tmp:  # the notes arm must build too, with the facts and none of the package
                    try:
                        found = {}
                        problems += [f"{s['id']} (--notes): {p}" for p in build(s, Path(tmp) / s['id'], notes=True, report=found)]
                        if not (Path(tmp) / s['id'] / NOTES_FILE).is_file():
                            problems.append(f"{s['id']} (--notes): no {NOTES_FILE} was written")
                    except SystemExit as error:
                        problems.append(f"{s['id']} (--notes): {error}")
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
    found = {}
    problems = build(s, args.target, overlay=args.overlay, guidance_ref=args.guidance_ref, notes=args.notes, report=found)
    if problems:
        sys.exit('Fixture does not match its definition:\n' + '\n'.join(problems))
    target = Path(args.target).resolve()
    print(f"Built {s['id']} in {target}\n")
    if test_command(s):  # the harness runs it when the run ends, in place of its default
        found['test_command'] = test_command(s)
    if found:  # the harness reads this line; it records what the arm left out and the project's test command
        print('BUILD-REPORT ' + json.dumps(found, sort_keys=True) + '\n')
        if dropped_summary(found.get('dropped', {})):
            print(f"Release {args.guidance_ref} could not take: {dropped_summary(found['dropped'])}\n", file=sys.stderr)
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
