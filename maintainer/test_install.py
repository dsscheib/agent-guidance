#!/usr/bin/env python3
"""Tier-aware install, verifier, selective-skill, agent-team interop, and upgrade tests (v4.0)."""
from pathlib import Path
import ast, contextlib, io, json, os, re, runpy, shlex, shutil, subprocess, sys, tempfile, tomllib

root = Path(__file__).resolve().parent.parent
manifest = json.loads((root / 'PACKAGE_MANIFEST.json').read_text())
module_of = {e['path']: e.get('module') for e in manifest['files']}
AGENT_TEAM_OVERRIDE = os.environ.get('AGENT_TEAM_BOOTSTRAP')
AGENT_TEAM_BOOTSTRAP = Path(AGENT_TEAM_OVERRIDE or (root.parent / 'agent-team' / 'bootstrap.py')).resolve()
problems = []


def run_manage(cwd, *args):
    return subprocess.run([sys.executable, '-B', str(root / 'manage.py'), *args], cwd=cwd, capture_output=True, text=True)


def install(target, *args):
    r = run_manage(root, '--install', str(target), *args)
    if r.returncode:
        problems.append(f"install {' '.join(args) or '(no tier)'} failed: {(r.stdout + r.stderr).strip()[-400:]}")
    return r


def check(target, *args):
    r = subprocess.run([sys.executable, '-B', 'scripts/verify.py', *args], cwd=target, capture_output=True, text=True)
    return r.returncode == 0, (r.stdout + r.stderr).strip()


def verify(target, *args):
    return subprocess.run([sys.executable, '-B', 'scripts/verify.py', '--verify', *args], cwd=target, capture_output=True, text=True)


def expect(cond, message):
    if not cond:
        problems.append(message)


def modules_present(target):
    return {m for p, m in module_of.items() if m and (target / p).is_file()}


def plan_section(out, label):
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith(label):
            rest = lines[i + 1:]
            end = next((j for j, l in enumerate(rest) if not l.startswith('  ')), len(rest))
            return '\n'.join(rest[:end])
    return ''


def init_git(target, msg='init'):
    git = ['git', '-c', 'user.name=t', '-c', 'user.email=t@e', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null']
    for cmd in (['init', '-q', '-b', 'main'], ['add', '-A'], ['commit', '-q', '-m', msg]):
        r = subprocess.run(git + cmd, cwd=target, capture_output=True, text=True)
        if r.returncode:
            problems.append(f'git {cmd[0]} failed in {target}: {r.stderr}')
    return git


POLICY = {
    'prototype': {
        'has': ['AGENTS.md', 'CLAUDE.md', 'PROJECT_PROFILE.md', 'docs/OPEN_WORK.md', 'scripts/verify.py', '.guidance.json', 'README.md'],
        'lacks': ['DESIGN_DOC.md', 'docs/RUNBOOKS.md', 'docs/RELEASE_NOTES.md', 'docs/PRODUCTION_READINESS.md',
                  'docs/VERIFICATION_MATRIX.md', 'docs/ENTERPRISE.md', 'docs/UI.md',
                  'docs/procedures/release-review.md', 'docs/procedures/release-readiness.md', 'docs/procedures/ui-design.md',
                  '.agents/skills/release-review/SKILL.md', '.agents/skills/bootstrap-project/SKILL.md'],
    },
    'internal': {
        'has': ['DESIGN_DOC.md', 'docs/decisions/ADR_TEMPLATE.md', 'docs/RUNBOOKS.md', 'docs/RELEASE_NOTES.md'],
        'lacks': ['docs/PRODUCTION_READINESS.md', 'docs/VERIFICATION_MATRIX.md', 'docs/ENTERPRISE.md', 'docs/UI.md',
                  'docs/procedures/release-review.md', '.agents/skills/release-review/SKILL.md'],
    },
    'production': {
        'has': ['DESIGN_DOC.md', 'docs/RUNBOOKS.md', 'docs/VERIFICATION_MATRIX.md', 'docs/PRODUCTION_READINESS.md',
                'docs/procedures/release-review.md', 'docs/procedures/release-readiness.md',
                '.agents/skills/release-review/SKILL.md', '.claude/skills/release-review/SKILL.md',
                '.agents/skills/release-readiness/SKILL.md', '.claude/skills/release-readiness/SKILL.md'],
        'lacks': ['docs/ENTERPRISE.md', '.github/pull_request_template.md', 'docs/UI.md', 'docs/procedures/ui-design.md'],
    },
    'enterprise': {
        'has': ['docs/ENTERPRISE.md', '.github/pull_request_template.md', 'docs/procedures/release-review.md',
                'docs/procedures/release-readiness.md'],
        'lacks': ['docs/procedures/bootstrap-project.md', 'docs/procedures/final-audit.md', 'docs/procedures/upgrade-guidance.md',
                  'check_package.py', 'PACKAGE_MANIFEST.json', 'docs/DOMAIN_RULES.md', 'docs/TESTING_SPEC.md', 'docs/CHANGE_WORKFLOW.md'],
    },
}


def case_tiers(tmp):
    for tier, features in (('prototype', ''), ('internal', ''), ('internal', 'release-review'),
                           ('production', 'ui'), ('enterprise', 'ui,ui-design'), ('prototype', 'embedded'),
                           ('internal', 'stack-go'), ('internal', 'stack-rust'), ('internal', 'stack-react-native')):
        target = tmp / f't-{tier}-{features or "none"}'
        target.mkdir()
        install(target, '--tier', tier, '--features', features)
        wanted = set(manifest['tiers'][tier]) | {m for f in filter(None, features.split(',')) for m in manifest['features'][f]}
        expect(modules_present(target) == wanted, f'{tier}+{features}: modules {sorted(modules_present(target))} != {sorted(wanted)}')
        rec = json.loads((target / '.guidance.json').read_text()).get('installed', {})
        expect(rec.get('tier') == tier and set(rec.get('modules', [])) == wanted, f'{tier}+{features}: .guidance.json mismatch: {rec}')
        passed, out = check(target)
        expect(passed, f'{tier}+{features}: scripts/verify.py failed:\n    ' + out.replace('\n', '\n    ')[:600])
        expect(not (target / 'PACKAGE_MANIFEST.json').exists() and not (target / 'check_package.py').exists(),
               f'{tier}: legacy check_package.py or PACKAGE_MANIFEST.json leaked into project')


def case_policy(tmp):
    for tier, spec in POLICY.items():
        target = tmp / f'policy-{tier}'
        target.mkdir()
        install(target, '--tier', tier)
        for p in spec['has']:
            expect((target / p).is_file(), f'policy {tier}: missing {p}')
        for p in spec['lacks']:
            expect(not (target / p).exists(), f'policy {tier}: unexpected {p}')
        profile = (target / 'PROJECT_PROFILE.md').read_text()
        has_rel_sec = '## Release qualification profile' in profile
        expect(has_rel_sec == (tier in ('production', 'enterprise')),
               f'policy {tier}: Release qualification profile presence={has_rel_sec}')
        expect('<!-- module:' not in profile, f'policy {tier}: raw module markers left in PROJECT_PROFILE.md')
        if tier in ('production', 'enterprise'):
            expect('## Tier gate expectations' in (target / 'docs/procedures/release-readiness.md').read_text(),
                   f'policy {tier}: release-readiness.md missing Tier gate expectations table')


def case_selective_skills_and_sync(tmp):
    proto = tmp / 'sel-proto'
    proto.mkdir()
    install(proto, '--tier', 'prototype')
    expect(not (proto / '.agents' / 'skills').exists(), 'prototype should install no skills')
    expect('## On-demand skills' not in (proto / 'AGENTS.md').read_text(), 'prototype AGENTS.md should omit On-demand skills')

    internal_rr = tmp / 'sel-int-rr'
    internal_rr.mkdir()
    install(internal_rr, '--tier', 'internal', '--features', 'release-review')
    for tool_dir in ('.agents/skills', '.claude/skills'):
        expect((internal_rr / tool_dir / 'release-review/SKILL.md').is_file(), f'missing {tool_dir}/release-review/SKILL.md')
        expect(not (internal_rr / tool_dir / 'release-readiness/SKILL.md').exists(), 'internal+release-review should not include release-readiness')
        expect(not (internal_rr / tool_dir / 'ui-design/SKILL.md').exists(), 'internal+release-review should not include ui-design')
    expect((internal_rr / '.agents/skills/release-review/SKILL.md').read_text()
           == (internal_rr / '.claude/skills/release-review/SKILL.md').read_text(), 'skill copies must match byte-for-byte')
    expect('## On-demand skills' in (internal_rr / 'AGENTS.md').read_text(), 'internal+release-review should show On-demand skills')

    ui = tmp / 'sel-ui-design'
    ui.mkdir()
    install(ui, '--tier', 'internal', '--features', 'ui-design')
    expect((ui / 'docs/UI.md').is_file() and (ui / 'docs/procedures/ui-design.md').is_file(), 'ui-design did not install UI.md + ui-design.md')
    expect((ui / '.agents/skills/ui-design/SKILL.md').is_file(), 'missing .agents/skills/ui-design/SKILL.md')
    # Hand-corrupt AGENTS.md and SKILL.md, fail scripts/verify.py, repair with manage.py --sync DIR.
    (ui / 'AGENTS.md').write_text((ui / 'AGENTS.md').read_text() + '\n## Team note\nKeep handlers pure.\n')
    (ui / '.agents/skills/ui-design/SKILL.md').unlink()
    ok, _ = check(ui)
    expect(not ok, 'scripts/verify.py should fail when skill wrapper is missing')
    r = run_manage(root, '--sync', str(ui))
    expect(r.returncode == 0, 'manage.py --sync DIR failed: ' + r.stderr)
    ok, out = check(ui)
    expect(ok, 'scripts/verify.py failed after manage.py --sync DIR: ' + out)
    expect('## Team note\nKeep handlers pure.' in (ui / 'AGENTS.md').read_text(), '--sync DIR dropped custom AGENTS.md section')
    # --sync . from inside the project resolves against cwd rather than entering template mode.
    (ui / '.claude/skills/ui-design/SKILL.md').unlink()
    r_dot = run_manage(ui, '--sync', '.')
    expect(r_dot.returncode == 0 and (ui / '.claude/skills/ui-design/SKILL.md').is_file(),
           '--sync . from project dir did not regenerate missing skill wrapper')


def case_generated_tables_and_enterprise(tmp):
    target = tmp / 'ent-rows'
    target.mkdir()
    install(target, '--tier', 'prototype')
    agents = (target / 'AGENTS.md').read_text()
    expect('DESIGN_DOC' not in agents and 'VERIFICATION_MATRIX' not in agents, 'prototype AGENTS.md leaked higher-tier rows')
    # Add custom License check row then upgrade tier to enterprise via rerun --install.
    profile = target / 'PROJECT_PROFILE.md'
    profile.write_text(profile.read_text().replace('| Guidance integrity |', '| License check | `reuse lint` | Release | Any | Checked |\n| Guidance integrity |'))
    install(target, '--tier', 'enterprise')
    text = profile.read_text()
    expect('| Dependency audit |' in text and '| Software bill of materials (SBOM) |' in text, 'enterprise rows missing after upgrade')
    expect('| License check | `reuse lint` |' in text and text.count('| License check |') == 1, 'owner License check row was overwritten or duplicated')
    agents = (target / 'AGENTS.md').read_text()
    expect('DESIGN_DOC' in agents and 'VERIFICATION_MATRIX' in agents and 'docs/ENTERPRISE' in agents, 'enterprise AGENTS.md missing rows')
    # Hand-editing, deleting, or duplicating a generated AGENTS.md table or deleting .guidance.json fails scripts/verify.py.
    (target / 'AGENTS.md').write_text(agents.replace('| Requirement verification status |', '| Tampered row |'))
    ok, out = check(target)
    expect(not ok and 'AGENTS.md routing table' in out,
           'scripts/verify.py should fail on tampered AGENTS.md table: ' + out)
    r_sync = run_manage(root, '--sync', str(target))
    expect(r_sync.returncode == 0, 'manage.py --sync failed after table edit: ' + r_sync.stderr)
    ok, out = check(target)
    expect(ok, 'scripts/verify.py failed after manage.py --sync repaired table: ' + out)

    clean_agents = (target / 'AGENTS.md').read_text()
    without_routing = re.sub(r'<!-- generated: routing;.*?<!-- end generated: routing -->\n?', '', clean_agents, flags=re.S)
    (target / 'AGENTS.md').write_text(without_routing)
    ok, out = check(target)
    expect(not ok and 'AGENTS.md routing table' in out and 'finish merging AGENTS.md' in out,
           'scripts/verify.py should fail cleanly when generated routing block markers are missing: ' + out)

    routing_block = re.search(r'(<!-- generated: routing;.*?<!-- end generated: routing -->\n?)', clean_agents, re.S).group(1)
    (target / 'AGENTS.md').write_text(clean_agents + '\n' + routing_block)
    ok, out = check(target)
    expect(not ok and 'AGENTS.md routing table' in out,
           'scripts/verify.py should fail when generated routing block is duplicated: ' + out)
    (target / 'AGENTS.md').write_text(clean_agents)

    guidance_copy = (target / '.guidance.json').read_text()
    (target / '.guidance.json').unlink()
    ok, out = check(target)
    expect(not ok and '.guidance.json not found' in out,
           'scripts/verify.py should fail when .guidance.json is removed: ' + out)
    (target / '.guidance.json').write_text(guidance_copy)
    ok, out = check(target)
    expect(ok, 'scripts/verify.py failed after restoring .guidance.json: ' + out)


def case_generated_table_boundaries(tmp):
    baseline = tmp / 'marker-baseline'
    baseline.mkdir()
    install(baseline, '--tier', 'internal')
    expected = json.loads((baseline / '.guidance.json').read_text())['agents_blocks']['routing']
    opening = b'<!-- generated: routing; rows in PACKAGE_MANIFEST.json -->\r\n'
    closing = b'<!-- end generated: routing -->\r\n'
    routing = opening + expected.replace('\n', '\r\n').encode() + closing
    examples = (b'# Project-owned instructions\r\n\r\n'
                b'   ````markdown\r\n```\r\nQuoted Unicode separator\xe2\x80\xa8````\r\n'
                + routing + b'   ````\r\n\r\n'
                b'<!-- generated: local -->\nCaf\xc3\xa9 instructions.\n<!-- end generated: local -->\n\n'
                b'Inline <!-- generated: procedures -->\nLocal example.\n<!-- end generated: procedures --> inline\n\n'
                b'<!-- generated: procedures -->\nKeep this unmatched example.\n<!-- end generated: local -->\n\n')
    tail = b'Project-owned ending without a newline.'
    target = tmp / 'marker-boundaries'
    target.mkdir()
    agents, record = target / 'AGENTS.md', target / '.guidance.json'
    agents.write_bytes(examples + tail)
    install(target, '--tier', 'internal')
    expect(agents.read_bytes() == examples + tail, '--install changed project-owned AGENTS.md bytes outside real tables')
    expect(json.loads(record.read_text())['agents_blocks'] == {}, '--install adopted an AGENTS.md marker example')

    # A real block can itself contain an illustrative closing marker. Ignore it and replace the whole real body.
    stale = opening + b'~~~markdown\r\n<!-- end generated: routing -->\r\n~~~\r\nOld body.\r\n' + closing
    agents.write_bytes(examples + stale + tail)
    sync = run_manage(root, '--sync', str(target))
    expect(sync.returncode == 0 and agents.read_bytes() == examples + routing + tail,
           '--sync failed to refresh only the real AGENTS.md body without changing surrounding bytes: ' + sync.stderr)
    expect(json.loads(record.read_text())['agents_blocks'] == {'routing': expected}, '--sync tracked the wrong tables')
    ok, out = check(target)
    expect(ok, 'verifier did not ignore fenced duplicate AGENTS.md markers: ' + out)

    agents.write_bytes(examples + tail)
    sync = run_manage(root, '--sync', str(target))
    expect(sync.returncode == 0 and agents.read_bytes() == examples + tail,
           '--sync changed examples while a recorded table was missing: ' + sync.stderr)
    ok, out = check(target)
    expect(not ok and 'routing table markers are missing' in out,
           'fenced AGENTS.md example masked loss of a recorded table: ' + out)

    bom = b'\xef\xbb\xbf'
    quoted = tmp / 'marker-bom-quoted'
    quoted.mkdir()
    quoted_agents = quoted / 'AGENTS.md'
    quoted_bytes = bom + b'~~~markdown\r\n' + opening + b'Keep this quoted body.\r\n' + closing + b'~~~\r\n' + tail
    quoted_agents.write_bytes(quoted_bytes)
    install(quoted, '--tier', 'internal')
    expect(quoted_agents.read_bytes() == quoted_bytes, 'BOM hid first fence opener and caused an AGENTS.md overwrite')
    expect(json.loads((quoted / '.guidance.json').read_text())['agents_blocks'] == {},
           'install adopted a table inside a BOM-leading fence')

    real = tmp / 'marker-bom-real'
    real.mkdir()
    real_agents = real / 'AGENTS.md'
    real_agents.write_bytes(bom + stale + tail)
    install(real, '--tier', 'internal')
    expect(real_agents.read_bytes() == bom + routing + tail,
           'install did not refresh a BOM-leading table while preserving its BOM and CRLF')
    expect(json.loads((real / '.guidance.json').read_text())['agents_blocks'] == {'routing': expected},
           'install did not track a BOM-leading table')
    ok, out = check(real)
    expect(ok, 'verifier did not recognize a BOM-leading table: ' + out)
    real_agents.write_bytes(bom + b'~~~markdown\r\n' + routing + b'~~~\r\n' + tail)
    ok, out = check(real)
    expect(not ok and 'routing table markers are missing' in out,
           'a table quoted after a BOM-leading fence masked a missing tracked table: ' + out)


def case_list_fence_table_boundaries(tmp):
    baseline = tmp / 'list-fence-baseline'
    baseline.mkdir()
    install(baseline, '--tier', 'internal')
    expected = json.loads((baseline / '.guidance.json').read_text())['agents_blocks']['routing']
    opening = b'<!-- generated: routing -->\n'
    closing = b'<!-- end generated: routing -->\n'
    table = opening + expected.encode() + closing
    local_table = opening + b'Project-owned example body.\n' + closing
    ordered_example = b'2. ```\n   Code.\n   ```\n\n'
    paragraph_continuation = b'2. This line does not start a list.\n'
    cases = (
        ('inline bullet', b'- ```\n  Code in a list.\n  ```\n\n', b'```'),
        ('inline ordered', b'2. ~~~\n   Code in a list.\n   ~~~\n\n', b'~~~'),
        ('separate unclosed', b'- An example\n\n  ```\n  No closing fence in this item.\n\n', b'```'),
        ('nested item', b'- Examples\n  - ```\n    Nested code.\n    ```\n\n', b'```'),
        ('tab indentation', b'-\t```\n\tTabbed code.\n\t```\n\n', b'```'),
        ('lazy list paragraph', b'- An example\nA lazy continuation.\n  ```\n  Code.\n\n', b'```'),
        ('lazy quote paragraph', b'> An example\nA lazy continuation.\n2. ```\n   Code.\n   ```\n\n', b'```'),
        ('link definition', b'[ref]: /somewhere\n' + ordered_example, b'```'),
        ('quoted reference title', b'[guide]: /guide "Team guide"\n' + ordered_example, b'```'),
        ('balanced reference path', b'[guide]: /docs/(team(guide))\n' + ordered_example, b'```'),
        ('escaped reference syntax', rb"[a\]b]: /docs/\(team 'Team guide'" + b'\n' + ordered_example, b'```'),
        ('parenthesized reference title', b'[guide]: /guide (Team guide)\n' + ordered_example, b'```'),
        ('multiline reference', b'[guide]:\n   </team guide>\n   "Team\n   guide"\n' + ordered_example, b'```'),
        ('multiline reference label', b'# Guide\n[team\n guide]: /guide "Title"\n' + ordered_example, b'```'),
        ('malformed reference title', b'[guide]: /guide "Title" trailing text\n' + paragraph_continuation, b'   ```'),
        ('malformed reference path', b'[guide]: /docs/(team\n' + paragraph_continuation, b'   ```'),
        ('malformed reference label', b'# Guide\n[team\n [guide]]: /guide\n' + paragraph_continuation, b'   ```'),
        ('reference in paragraph', b'Paragraph text.\n[guide]: /guide "Title"\n' + paragraph_continuation, b'   ```'),
        ('fence interrupts reference', b'[guide]: /guide "Unclosed title\n', b'```'),
        ('raw HTML', b'<pre>\n```\n</pre>\n\n', b'```'),
        ('multiline comment', b'<!-- Notes\n```\n-->\n\n', b'```'),
        ('raw block tag', b'<details open>\n```\n</details>\n\n', b'```'),
        ('complete tag at block start', b'<span class="label">\n```\n</span>\n\n', b'```'),
        ('thematic break', b'- - -\n', b'  ```'),
        ('ordered paragraph', b'Paragraph text.\n2. This line cannot start a list here.\n', b'   ```'),
    )
    for i, (label, prefix, fence) in enumerate(cases):
        target = tmp / f'list-fence-{i}'
        target.mkdir()
        agents, record = target / 'AGENTS.md', target / '.guidance.json'
        example = prefix + fence + b'\n' + local_table + fence + b'\n\n'
        agents.write_bytes(example)
        install(target, '--tier', 'internal')
        expect(agents.read_bytes() == example, f'{label}: plain install rewrote a fenced example')
        expect(json.loads(record.read_text())['agents_blocks'] == {}, f'{label}: install tracked a fenced example')

        # Only the real table after the example may be rendered and tracked.
        agents.write_bytes(example + local_table)
        sync = run_manage(root, '--sync', str(target))
        expect(sync.returncode == 0 and agents.read_bytes() == example + table,
               f'{label}: sync must refresh only the real table: ' + sync.stderr)
        expect(json.loads(record.read_text())['agents_blocks'] == {'routing': expected},
               f'{label}: sync did not track the real table')
        ok, out = check(target)
        expect(ok, f'{label}: verifier did not accept the real table: ' + out)

        # A fenced byte-for-byte copy of the recorded table cannot impersonate it.
        agents.write_bytes(prefix + fence + b'\n' + table + fence + b'\n')
        ok, out = check(target)
        expect(not ok and 'routing table markers are missing' in out,
               f'{label}: fenced copy hid a missing tracked table: ' + out)

    # A complete inline tag cannot start an HTML block in the middle of a paragraph.
    target = tmp / 'tag-in-paragraph'
    target.mkdir()
    prefix = b'Paragraph text.\n<span>\n```\nCode.\n```\n'
    agents = target / 'AGENTS.md'
    agents.write_bytes(prefix + local_table)
    install(target, '--tier', 'internal')
    expect(agents.read_bytes() == prefix + table, 'inline tag in a paragraph hid a real table')


def case_guardrails(tmp):
    ent = tmp / 'guard-ent'
    ent.mkdir()
    install(ent, '--tier', 'enterprise')
    expect('Bash(gh pr merge:*)' in (ent / '.claude/settings.json').read_text(), 'enterprise claude guardrail lacks gh pr merge')
    expect('gh' in (ent / '.codex/rules/guidance.rules').read_text(), 'enterprise codex guardrail lacks gh rules')
    ok, out = check(ent)
    expect(ok, 'enterprise guardrail check failed: ' + out)

    proto = tmp / 'guard-proto'
    proto.mkdir()
    install(proto, '--tier', 'prototype')
    expect('Bash(gh pr merge:*)' not in (proto / '.claude/settings.json').read_text(), 'prototype claude guardrail kept gh pr merge')
    hook_cfg = json.loads((proto / '.github/hooks/guidance.json').read_text())
    expect('preToolUse' in hook_cfg.get('hooks', {}) and 'agentStop' not in hook_cfg.get('hooks', {}),
           'default .github/hooks/guidance.json must ship preToolUse only (no agentStop)')
    # Break or delete each enterprise guardrail file and verify scripts/verify.py rejects it.
    claude_guard = ent / '.claude/settings.json'
    codex_guard = ent / '.codex/rules/guidance.rules'
    copilot_guard = ent / '.github/hooks/guidance_guardrail.py'
    orig_claude = claude_guard.read_text()
    claude_guard.write_text('{"permissions": {"ask": [], "deny": []}}\n')
    ok, out = check(ent)
    expect(not ok and 'merge a pull request' in out, 'scripts/verify.py should fail when enterprise guardrail is removed')
    claude_cfg = json.loads(orig_claude)
    claude_allow = json.loads(orig_claude)
    claude_allow['permissions']['ask'] = [r for r in claude_cfg['permissions']['ask'] if 'gh pr merge' not in r]
    claude_allow['permissions']['allow'] = ['Bash(gh pr merge:*)']
    claude_guard.write_text(json.dumps(claude_allow, indent=2) + '\n')
    ok, out = check(ent)
    expect(not ok and '.claude/settings.json' in out,
           'scripts/verify.py must reject Claude guardrail moved to permissions.allow: ' + out)
    claude_both = json.loads(orig_claude)
    claude_both['permissions']['allow'] = ['Bash(gh pr merge:*)']
    claude_guard.write_text(json.dumps(claude_both, indent=2) + '\n')
    ok, out = check(ent)
    expect(not ok and '.claude/settings.json' in out,
           'scripts/verify.py must reject Claude guardrail duplicated into permissions.allow: ' + out)
    claude_guard.write_text(orig_claude)

    orig_codex = codex_guard.read_text()
    codex_guard.write_text(orig_codex.replace('pattern = ["gh", "pr", "merge"],\n    decision = "prompt"',
                                              'pattern = ["gh", "pr", "merge"],\n    decision = "allow"'))
    ok, out = check(ent)
    expect(not ok and '.codex/rules/guidance.rules' in out,
           'scripts/verify.py must reject Codex decision = "allow" guardrail: ' + out)
    codex_guard.write_text('\n'.join(
        '# ' + l if '["gh", "pr", "merge"]' in l else l for l in orig_codex.splitlines()
    ) + '\n')
    ok, out = check(ent)
    expect(not ok and '.codex/rules/guidance.rules' in out,
           'scripts/verify.py must reject commented-out Codex guardrail: ' + out)
    codex_guard.write_text(orig_codex)

    orig_copilot_py = copilot_guard.read_text()
    copilot_guard.write_text(orig_copilot_py.replace("(['pr', 'merge'],", "# (['pr', 'merge'],"))
    ok, out = check(ent)
    expect(not ok and '.github/hooks/guidance_guardrail.py' in out,
           'scripts/verify.py must reject commented-out Copilot GH_ASK entry: ' + out)
    copilot_guard.write_text(re.sub(
        r"\(\['pr', 'merge'\],[^\n]+\n", '', orig_copilot_py, count=1,
    ) + "\nGH_DENY = [(['pr', 'merge'], 'blocked')]\n")
    ok, out = check(ent)
    expect(not ok and '.github/hooks/guidance_guardrail.py' in out,
           'scripts/verify.py must reject Copilot entry moved to inactive GH_DENY: ' + out)
    copilot_guard.write_text(re.sub(
        r"\(\['pr', 'merge'\],[^\n]+\n", '', orig_copilot_py, count=1,
    ).replace("(['clean'],", "(['pr', 'merge'], 'wrong table'),\n    (['clean'],", 1))
    ok, out = check(ent)
    expect(not ok and '.github/hooks/guidance_guardrail.py' in out,
           'scripts/verify.py must reject Copilot gh entry moved to git ASK table: ' + out)
    copilot_guard.write_text(orig_copilot_py + '\nGH_ASK = []\n')
    ok, out = check(ent)
    expect(not ok and '.github/hooks/guidance_guardrail.py' in out,
           'scripts/verify.py must reject shadowed empty GH_ASK assignment: ' + out)
    copilot_guard.write_text(orig_copilot_py)

    def run_copilot_hook(proj, payload):
        r = subprocess.run([sys.executable, '-B', '.github/hooks/guidance_guardrail.py'],
                           cwd=proj, input=json.dumps(payload), capture_output=True, text=True)
        expect(r.returncode == 0, f'guidance_guardrail.py exited {r.returncode}: {r.stderr}')
        return json.loads(r.stdout) if r.stdout.strip() else None

    for event, want in (
        ({'toolName': 'bash', 'toolArgs': {'command': 'gh pr merge 1'}}, 'ask'),
        ({'toolName': 'bash', 'toolArgs': json.dumps({'command': 'gh release create v1'})}, 'ask'),
        ({'toolName': 'bash', 'toolArgs': {'command': 'git reset --hard HEAD'}}, 'ask'),
        ({'toolName': 'view', 'toolArgs': {'path': '.env'}}, 'deny'),
        ({'toolName': 'bash', 'toolArgs': {'command': 'git status'}}, None),
    ):
        got = run_copilot_hook(ent, event)
        got_dec = got.get('permissionDecision') if isinstance(got, dict) else None
        expect(got_dec == want, f'enterprise hook decision for {event} was {got!r}, expected {want!r}')
    proto_merge = run_copilot_hook(proto, {'toolName': 'bash', 'toolArgs': {'command': 'gh pr merge 1'}})
    expect(proto_merge is None, f'prototype hook must not gate gh pr merge: {proto_merge!r}')

    for path, orig in ((claude_guard, orig_claude),
                       (codex_guard, orig_codex),
                       (copilot_guard, orig_copilot_py)):
        path.unlink()
        ok, out = check(ent)
        expect(not ok and path.name in out and 'merge a pull request' in out,
               f'scripts/verify.py should fail when {path.name} is deleted: {out}')
        path.write_text(orig)
    # Fallback checks when guardrail_checks is absent must respect adopted tools.
    gpath = ent / '.guidance.json'
    rec = json.loads(gpath.read_text())
    rec.pop('guardrail_checks', None)
    rec['installed']['tools'] = ['claude']
    gpath.write_text(json.dumps(rec, indent=2) + '\n')
    codex_guard.unlink()
    copilot_guard.unlink()
    ok, out = check(ent)
    expect(ok, 'fallback guardrail check should ignore uninstalled tools: ' + out)
    claude_guard.unlink()
    ok, out = check(ent)
    expect(not ok and '.claude/settings.json' in out, 'fallback guardrail check must fail when adopted tool file is deleted: ' + out)

    # Copilot enterprise guardrails also require preToolUse hook registration in .github/hooks/guidance.json.
    ent2 = tmp / 'guard-ent-hook'
    ent2.mkdir()
    install(ent2, '--tier', 'enterprise', '--tools', 'copilot')
    hcfg = ent2 / '.github/hooks/guidance.json'
    orig_hcfg = hcfg.read_text()
    hcfg.write_text('{"version": 1, "hooks": {}}\n')
    ok, out = check(ent2)
    expect(not ok and 'guidance.json' in out and 'preToolUse' in out,
           'scripts/verify.py should fail when .github/hooks/guidance.json empties hooks.preToolUse: ' + out)
    hcfg.unlink()
    ok, out = check(ent2)
    expect(not ok and 'guidance.json' in out and 'preToolUse' in out,
           'scripts/verify.py should fail when .github/hooks/guidance.json is missing: ' + out)
    hcfg.write_text(orig_hcfg)
    ok, out = check(ent2)
    expect(ok, 'scripts/verify.py failed after restoring .github/hooks/guidance.json: ' + out)

    base_hook = json.loads(orig_hcfg)
    for label, mut in (
        ('disabled both', lambda d: d['hooks']['preToolUse'][0].update({
            'bash': 'python3 .github/hooks/guidance_guardrail.py.disabled',
            'powershell': 'python .github/hooks/guidance_guardrail.py.disabled',
        })),
        ('disabled bash only', lambda d: d['hooks']['preToolUse'][0].update({
            'bash': 'python3 .github/hooks/guidance_guardrail.py.disabled',
        })),
        ('echo command', lambda d: d['hooks']['preToolUse'][0].update({
            'bash': 'echo .github/hooks/guidance_guardrail.py',
        })),
        ('trailing shell operator', lambda d: d['hooks']['preToolUse'][0].update({
            'bash': 'python3 .github/hooks/guidance_guardrail.py || true',
        })),
        ('wrong cwd', lambda d: d['hooks']['preToolUse'][0].update({'cwd': 'subdir'})),
        ('disabled type', lambda d: d['hooks']['preToolUse'][0].update({'type': 'disabled'})),
        ('view-only matcher', lambda d: d['hooks']['preToolUse'][0].update({'matcher': 'view'})),
        ('empty matcher', lambda d: d['hooks']['preToolUse'][0].update({'matcher': ''})),
        ('invalid regex matcher', lambda d: d['hooks']['preToolUse'][0].update({'matcher': '['})),
    ):
        cfg = json.loads(json.dumps(base_hook))
        mut(cfg)
        hcfg.write_text(json.dumps(cfg, indent=2) + '\n')
        ok, out = check(ent2)
        expect(not ok and 'guidance.json' in out and 'preToolUse' in out,
               f'scripts/verify.py should reject {label} in .github/hooks/guidance.json: ' + out)

    for label, mut in (
        ('python -B and backslash powershell', lambda d: d['hooks']['preToolUse'][0].update({
            'bash': 'python3 -B .github/hooks/guidance_guardrail.py',
            'powershell': 'python .github\\hooks\\guidance_guardrail.py',
        })),
        ('bash only without powershell', lambda d: d['hooks']['preToolUse'][0].pop('powershell', None)),
        ('bash matcher with bash only', lambda d: (
            d['hooks']['preToolUse'][0].pop('powershell', None),
            d['hooks']['preToolUse'][0].update({'matcher': 'bash'}),
        )),
    ):
        cfg = json.loads(json.dumps(base_hook))
        mut(cfg)
        hcfg.write_text(json.dumps(cfg, indent=2) + '\n')
        ok, out = check(ent2)
        expect(ok, f'scripts/verify.py should accept {label} in .github/hooks/guidance.json: ' + out)

    hcfg.write_text(orig_hcfg)
    ok, out = check(ent2)
    expect(ok, 'scripts/verify.py failed after restoring .github/hooks/guidance.json: ' + out)


def case_exclusions_deps_rename_docs_timeouts(tmp):
    target = tmp / 'verify-features'
    target.mkdir()
    install(target, '--tier', 'enterprise')
    profile = target / 'PROJECT_PROFILE.md'
    # Replace placeholders carefully so --verify works.
    text = profile.read_text()
    for placeholder, val in (
        ('{{INSTALL_COMMAND}}', 'Not applicable: stdlib'),
        ('{{RUN_COMMAND}}', '`python3 -V`'),
        ('{{FORMAT_COMMAND}}', 'Not applicable: none'),
        ('{{STATIC_AND_CONCURRENCY_COMMANDS}}', 'Not applicable: none'),
        ('{{BUILD_COMMAND}}', 'Not applicable: interpreted'),
        ('{{TEST_COMMAND}}', '`python3 -c "import sys; assert sys.version_info[0] == 3"`'),
        ('{{UI_TEST_COMMANDS_OR_JUSTIFIED_EXCLUSION}}', 'Proposed: Not applicable: CLI only'),
        ('{{RECOVERY_TEST_COMMANDS}}', 'Not applicable: stateless'),
        ('{{QUALIFICATION_COMMANDS}}', 'Not applicable: CLI'),
        ('{{VERIFIER_COMMAND}}', '`python3 scripts/verify.py --verify development`'),
        ('{{DEPENDENCY_AUDIT_COMMAND}}', '{{DEPENDENCY_AUDIT_COMMAND}}'),
    ):
        text = text.replace(placeholder, val)
    profile.write_text(text)
    (target / 'requirements.txt').write_text('requests==2.31.0\n')
    init_git(target)

    # 1. Proposed exclusion counts as a gap; --verify release names requirements.txt without exposing its versions and skips Manual rows.
    profile.write_text(profile.read_text().replace(
        '| Guidance integrity |',
        '| Deploy review | `python3 -c "open(\'manual-ran\', \'w\').write(\'x\')"` | Manual | Staging | Manual |\n| Guidance integrity |',
    ))
    r = verify(target, 'development')
    expect(r.returncode == 2 and '1 gap: Browser / accessibility smoke' in r.stdout, 'Proposed exclusion should report gap: ' + r.stdout)
    r_rel = verify(target, 'release', '--receipt', str(tmp / 'receipt.json'))
    expect(not (target / 'manual-ran').exists() and 'Deploy review' not in r_rel.stdout,
           'release verification must not execute Manual commands:\n' + r_rel.stdout)
    expect('requirements.txt' in r_rel.stdout and '2.31.0' not in r_rel.stdout, 'release dep gap check failed: ' + r_rel.stdout)
    expect((tmp / 'receipt.json').is_file(), 'verify did not write --receipt')

    # 1b. Gate label normalization: & and 'and' run in both phases; mixed/unrecognized labels fail as incomplete without silently running/dropping.
    base_profile = profile.read_text()
    profile.write_text(base_profile.replace(
        '| Guidance integrity |',
        '| Gate and check | `python3 -c "print(1)"` | Development & Release | Dev | — |\n'
        '| Gate word and | `python3 -c "print(2)"` | Development and release | Dev | — |\n'
        '| Guidance integrity |',
    ))
    r_dev = verify(target, 'development')
    expect('passed    Gate and check' in r_dev.stdout and 'passed    Gate word and' in r_dev.stdout,
           'Development & Release / and should run in development:\n' + r_dev.stdout)
    r_rel_conj = verify(target, 'release')
    expect('passed    Gate and check' in r_rel_conj.stdout and 'passed    Gate word and' in r_rel_conj.stdout,
           'Development & Release / and should run in release:\n' + r_rel_conj.stdout)

    profile.write_text(base_profile.replace(
        '| Guidance integrity |',
        '| Mixed gate | `python3 -c "open(\'mixed-ran\', \'w\').write(\'x\')"` | Release / Manual | Staging | Manual |\n'
        '| Qualified gate | `python3 -c "print(3)"` | Release (CI only) | CI | — |\n'
        '| Guidance integrity |',
    ))
    r_bad_dev = verify(target, 'development')
    expect(r_bad_dev.returncode == 2 and 'unrecognized or mixed Gate label(s)' in r_bad_dev.stdout
           and not (target / 'mixed-ran').exists() and 'Mixed gate' in r_bad_dev.stdout and 'Qualified gate' in r_bad_dev.stdout,
           'development mode must report unrecognized/mixed Gate labels:\n' + r_bad_dev.stdout)
    r_bad_rel = verify(target, 'release')
    expect(r_bad_rel.returncode != 0 and 'unrecognized or mixed Gate label(s)' in r_bad_rel.stdout
           and not (target / 'mixed-ran').exists() and 'Mixed gate' in r_bad_rel.stdout and 'Qualified gate' in r_bad_rel.stdout,
           'Release / Manual and Release (CI only) must report a problem instead of silently skipping:\n' + r_bad_rel.stdout)

    # Atomic ungated labels (N/A, No), escaped Markdown pipes (\|), and ambiguous multi-command cells.
    profile.write_text(base_profile.replace(
        '| Guidance integrity |',
        '| Optional doc check | `python3 -c "open(\'na-ran\', \'w\').write(\'x\')"` | N/A | Dev | — |\n'
        '| Legacy opt-out | `python3 -c "open(\'no-ran\', \'w\').write(\'x\')"` | No | Dev | — |\n'
        '| Pipe check | `false \\| true` | Development | Dev | — |\n'
        '| Guidance integrity |',
    ))
    r_clean = verify(target, 'development')
    expect('passed    Pipe check' in r_clean.stdout and 'unrecognized' not in r_clean.stdout
           and not (target / 'na-ran').exists() and not (target / 'no-ran').exists(),
           'N/A, No, and escaped Markdown pipes should parse cleanly:\n' + r_clean.stdout)

    for purpose, row, token in (
        ('Mixed NA gate', '| Mixed NA gate | `python3 -c "print(4)"` | Release / N/A | Dev | — |\n', 'unrecognized or mixed Gate label(s)'),
        ('Dual cmd', '| Dual cmd | `true` and `false` | Development | Dev | — |\n', 'ambiguous Command cell(s)'),
        ('Adjacent cmds', '| Adjacent cmds | `true` `false` | Development | Dev | — |\n', '2 backticked commands'),
        ('Empty cmd', '| Empty cmd | `` | Development | Dev | — |\n', 'empty command in backticks'),
        ('Trailing op', '| Trailing op | `true` && false | Development | Dev | — |\n', 'text outside backticks in Command cell'),
    ):
        profile.write_text(base_profile.replace('| Guidance integrity |', row + '| Guidance integrity |'))
        r_row = verify(target, 'development')
        expect(r_row.returncode == 2 and token in r_row.stdout and purpose in r_row.stdout,
               f'{purpose} must fail independently as incomplete:\n' + r_row.stdout)
    # Fenced example tables (```, ````, ~~~~, 3-space indented), 4-space indented code blocks, and trailing tables
    # must never become executable gates or mask a real failing gate.
    failing_profile = (base_profile
                       .replace('`python3 -c "import sys; assert sys.version_info[0] == 3"`', '`false`')
                       .replace('Proposed: Not applicable: CLI only', 'Not applicable: CLI only'))
    fake_table = ('| Purpose | Command | Gate | Environment | Evidence |\n'
                  '|---|---|---|---|---|\n'
                  '| Fake gate | `touch fenced-ran && true` | Development | Dev | — |\n')
    for label, snippet in (
        ('3-backtick', f'```markdown\n{fake_table}```\n\n'),
        ('4-backtick', f'````markdown\n{fake_table}````\n\n'),
        ('4-tilde', f'~~~~markdown\n{fake_table}~~~~\n\n'),
        ('3-space fence', '   ```markdown\n' + '\n'.join('   ' + l for l in fake_table.splitlines()) + '\n   ```\n\n'),
        ('4-space indented', '\n'.join('    ' + l for l in fake_table.splitlines()) + '\n\n'),
    ):
        test_text = failing_profile.replace('| Purpose | Command |', snippet + '| Purpose | Command |', 1)
        if label == '4-space indented':
            test_text = test_text.replace('## Command inventory',
                                          '    ## Command inventory\n\n' + snippet + '## Command inventory', 1)
        profile.write_text(test_text + '\nNote after inventory:\n\n| Extra | Header |\n|---|---|\n| Foo | Bar |\n')
        r_fence = verify(target, 'development')
        expect(r_fence.returncode == 1 and not (target / 'fenced-ran').exists()
               and 'Fake gate' not in r_fence.stdout and 'unrecognized' not in r_fence.stdout,
               f'{label} example or trailing table leaked into inventory gates:\n' + r_fence.stdout)
        (target / 'fenced-ran').unlink(missing_ok=True)
    profile.write_text(base_profile)

    # 2. Per-gate timeout (including killing/reaping child processes spawned by timed-out shell commands)
    profile.write_text(profile.read_text()
                       .replace('| Browser / accessibility smoke | Proposed: Not applicable: CLI only | Development |',
                                '| Browser / accessibility smoke | `python3 -c "import time; time.sleep(1.2)"` | Development, timeout 5s |')
                       .replace('`python3 -c "import sys; assert sys.version_info[0] == 3"`',
                                '`python3 -c "import subprocess, sys; subprocess.Popen([sys.executable, \'-c\', \'import time; time.sleep(1.5); open(\\"timeout-leaked\\", \\"w\\").write(\\"x\\")\']).wait()"`'))
    r_to = subprocess.run([sys.executable, '-B', 'scripts/verify.py', '--verify', 'development', '--timeout', '1'],
                          cwd=target, capture_output=True, text=True)
    import time
    time.sleep(1.8)
    expect('passed    Browser / accessibility smoke' in r_to.stdout and 'timed out after 1s (the --timeout default' in r_to.stdout
           and not (target / 'timeout-leaked').exists(),
           'per-gate timeout mismatch or child process survived timeout:\n' + r_to.stdout)

    # 2b. A gate that reruns the phase it belongs to is refused instead of recursing until memory runs out.
    # The depth fuse keeps a broken guard from forking without end; it stops after three nested runs.
    timed_profile = profile.read_text()
    r_nested = verify(target, 'release')
    expect('Refused:' not in r_nested.stdout,
           'a Release gate running --verify development must still run the development phase:\n' + r_nested.stdout)
    profile.write_text(timed_profile.replace(
        '| Guidance integrity |',
        '| Self rerun | `[ "${SELF_RERUN_DEPTH:-0}" -lt 3 ] && SELF_RERUN_DEPTH=$((${SELF_RERUN_DEPTH:-0}+1)) '
        'python3 scripts/verify.py --verify development` | Development | Dev | — |\n| Guidance integrity |'))
    r_self = verify(target, 'development')
    expect(r_self.returncode == 1 and 'failed    Self rerun' in r_self.stdout
           and 'Refused: a gate command reran scripts/verify.py --verify development inside itself '
               '(development -> development)' in r_self.stdout,
           'a gate rerunning its own phase must fail once instead of recursing:\n' + r_self.stdout)
    profile.write_text(timed_profile)
    # Without a 1s --timeout, the timeout case's gate runs to completion and writes its marker file.
    (target / 'timeout-leaked').unlink(missing_ok=True)

    # 3. Documentation mode passes on a clean/doc-only repo (including Unicode .md paths), and fails on uncommitted code or .txt changes.
    r_doc = verify(target, 'docs')
    expect(r_doc.returncode == 0 and 'Change scope' not in r_doc.stdout,
           '--verify docs should pass on clean repo: ' + r_doc.stdout)
    (target / 'résumé.md').write_text('# Notes\n')
    r_uni = verify(target, 'docs')
    expect(r_uni.returncode == 0 and 'Change scope' not in r_uni.stdout,
           '--verify docs should accept Unicode .md filename résumé.md: ' + r_uni.stdout)
    (target / 'résumé.md').unlink()
    for bad_file in ('app.py', 'notes.txt'):
        (target / bad_file).write_text('x = 1\n')
        r_doc_bad = verify(target, 'docs')
        expect(r_doc_bad.returncode == 1 and 'Change scope' in r_doc_bad.stdout and bad_file in r_doc_bad.stdout,
               f'--verify docs must fail with untracked {bad_file}: ' + r_doc_bad.stdout)
        (target / bad_file).unlink()

    tgit = ['git', '-c', 'user.name=t', '-c', 'user.email=t@e', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null']
    (target / 'app.py').write_text('x = 1\n')
    subprocess.run(tgit + ['add', 'app.py'], cwd=target, capture_output=True, text=True, check=True)
    subprocess.run(tgit + ['commit', '-q', '-m', 'add app.py'], cwd=target, capture_output=True, text=True, check=True)
    subprocess.run(tgit + ['mv', 'app.py', 'renamed.md'], cwd=target, capture_output=True, text=True, check=True)
    r_mv = verify(target, 'docs')
    expect(r_mv.returncode == 1 and 'Change scope' in r_mv.stdout and 'app.py' in r_mv.stdout,
           '--verify docs must fail when code file is renamed to .md: ' + r_mv.stdout)
    subprocess.run(tgit + ['rm', '-f', '-q', 'renamed.md'], cwd=target, capture_output=True, text=True, check=True)
    subprocess.run(tgit + ['commit', '-q', '-m', 'remove app'], cwd=target, capture_output=True, text=True, check=True)

    unborn = tmp / 'docs-unborn'
    unborn.mkdir()
    install(unborn, '--tier', 'prototype')
    subprocess.run(tgit + ['init', '-q', '-b', 'main'], cwd=unborn, capture_output=True, text=True, check=True)
    (unborn / 'app.py').write_text('x = 1\n')
    subprocess.run(tgit + ['add', 'app.py'], cwd=unborn, capture_output=True, text=True, check=True)
    r_ub = verify(unborn, 'docs')
    expect(r_ub.returncode == 1 and 'Change scope' in r_ub.stdout and 'app.py' in r_ub.stdout,
           '--verify docs must fail on staged code file before first commit: ' + r_ub.stdout)

    (unborn / '.git' / 'index').write_bytes(b'corrupt')
    r_brk = verify(unborn, 'docs')
    expect(r_brk.returncode == 2 and 'Verification: incomplete' in r_brk.stdout,
           '--verify docs must return incomplete (exit 2) when git diff fails: ' + r_brk.stdout)

    # 4. Missing required module check fails when all files of a required module are removed.
    (target / 'docs/UI.md').unlink() if (target / 'docs/UI.md').exists() else None
    (target / 'docs/ENTERPRISE.md').unlink()
    (target / '.github/pull_request_template.md').unlink()
    ok, out = check(target)
    expect(not ok and 'enterprise module' in out, 'missing required module should fail: ' + out)


def case_reference_differences_gate(tmp):
    """The reference feature installs its register and skill, and the verifier holds "complete" back while a row waits."""
    plain = tmp / 'reference-absent'
    plain.mkdir()
    install(plain, '--tier', 'prototype')
    expect(not (plain / 'docs/REFERENCE_DIFFERENCES.md').exists() and not (plain / 'docs/procedures/reference-check.md').exists(),
           'the reference feature installed without being asked for')
    expect('REFERENCE_DIFFERENCES' not in (plain / 'AGENTS.md').read_text(), 'AGENTS.md routes to a register that is not installed')

    target = tmp / 'reference-gate'
    target.mkdir()
    install(target, '--tier', 'prototype', '--features', 'reference')
    for path in ('docs/REFERENCE_DIFFERENCES.md', 'docs/procedures/reference-check.md',
                 '.agents/skills/reference-check/SKILL.md', '.claude/skills/reference-check/SKILL.md'):
        expect((target / path).is_file(), f'--features reference did not install {path}')
    agents = (target / 'AGENTS.md').read_text()
    expect('docs/REFERENCE_DIFFERENCES.md' in agents and 'docs/procedures/reference-check.md' in agents,
           'AGENTS.md lacks the reference routing row or procedure row')
    profile = target / 'PROJECT_PROFILE.md'
    text = profile.read_text()
    for placeholder, val in (
        ('{{INSTALL_COMMAND}}', 'Not applicable: stdlib'), ('{{RUN_COMMAND}}', '`python3 -V`'),
        ('{{FORMAT_COMMAND}}', 'Not applicable: none'), ('{{STATIC_AND_CONCURRENCY_COMMANDS}}', 'Not applicable: none'),
        ('{{BUILD_COMMAND}}', 'Not applicable: interpreted'), ('{{TEST_COMMAND}}', '`python3 -c "print(1)"`'),
        ('{{UI_TEST_COMMANDS_OR_JUSTIFIED_EXCLUSION}}', 'Not applicable: CLI only'),
        ('{{RECOVERY_TEST_COMMANDS}}', 'Not applicable: stateless'), ('{{QUALIFICATION_COMMANDS}}', 'Not applicable: CLI'),
    ):
        text = text.replace(placeholder, val)
    profile.write_text(text)
    init_git(target)
    ok, out = check(target)
    expect(ok, f'guidance integrity fails with the reference feature installed: {out[-300:]}')
    register = target / 'docs/REFERENCE_DIFFERENCES.md'
    empty = register.read_text()

    def line(result):
        return next((l for l in result.stdout.splitlines() if l.startswith('Verification:')), result.stdout[-300:])

    r = verify(target, 'development')
    expect(r.returncode == 0 and line(r).startswith('Verification: complete') and 'Reference differences: none open, 0 accepted' in r.stdout,
           f'an empty register should verify complete: {line(r)}')

    register.write_text(empty + '| T1 | Badge label differs | | Pending |\n| T1 | Sample data omitted | Excluded by the study-only rule | Accepted 2026-01-02 |\n')
    r = verify(target, 'development')
    expect(r.returncode == 2 and line(r).startswith('Verification: incomplete') and '1 reference difference awaiting the owner' in line(r),
           f'a Pending row should read incomplete and be counted in the Verification line: {line(r)}')
    expect('- T1: Badge label differs (Pending)' in r.stdout and 'Sample data omitted' not in r.stdout,
           'the waiting row should be named and the accepted row left out')

    register.write_text(empty + '| T1 | Badge label differs | Looks fine as built | Accepted 2026-01-02 |\n| T2 | Panel keeps rows | | Fix |\n')
    r = verify(target, 'development')
    expect(r.returncode == 2 and '2 reference differences awaiting the owner' in line(r)
           and 'needs a reason that starts Excluded, Deferred to, or Blocked and names what' in r.stdout and 'Panel keeps rows (Fix)' in r.stdout,
           f'an accepted row without an allowed reason and a Fix row should both wait: {line(r)}')

    register.write_text(empty + '| T1 | Badge label differs | Deferred to T3 | Accepted 2026-01-02 |\n| T1 | Camera absent | Blocked by missing hardware | accepted |\n')
    r = verify(target, 'development')
    expect(r.returncode == 0 and line(r).startswith('Verification: complete') and 'none open, 2 accepted' in r.stdout,
           f'accepted rows with allowed reasons should verify complete: {line(r)}')

    # Audit findings: loose decisions and bare reasons wait, a second table is ignored, and a long list is cut short.
    register.write_text(empty + '| T1 | Loose decision | Blocked by hardware | Accepted? ask owner |\n| T1 | Bare reason | Blocked | Accepted |\n'
                        '\nNotes:\n\n| Other | Table |\n|---|---|\n| a | b |\n')
    r = verify(target, 'development')
    expect(r.returncode == 2 and '2 reference differences awaiting the owner' in line(r)
           and 'Loose decision (Accepted? ask owner)' in r.stdout and 'names what' in r.stdout and '- a: b' not in r.stdout,
           f'a loose decision and a bare reason should wait, and a second table should be ignored: {line(r)} {r.stdout[-300:]}')
    register.write_text(empty + ''.join(f'| T{i} | Difference {i} | | Pending |\n' for i in range(25)))
    r = verify(target, 'development')
    expect('25 reference differences awaiting the owner' in line(r) and 'Difference 9 (Pending)' in r.stdout
           and 'Difference 10 (Pending)' not in r.stdout and 'and 15 more in docs/REFERENCE_DIFFERENCES.md' in r.stdout,
           f'a long register should list ten rows and count the rest: {r.stdout[-300:]}')
    register.write_text('# Reference differences\n\n| Task | Difference | Reason | Owner decision |\n| T1 | Badge label differs | | Pending |\n')
    r = verify(target, 'development')
    expect(r.returncode == 1 and line(r).startswith('Verification: failed') and 'a |---| line beneath them' in r.stdout,
           f'a table without its separator line must fail, not hide its first row: {line(r)}')
    register.unlink()
    r = verify(target, 'development')
    expect(r.returncode == 1 and 'is installed but missing' in r.stdout, f'a deleted register should fail: {line(r)}')

    # With no gate to run, a clean register never makes the line read complete.
    kept_profile = profile.read_text()
    register.write_text(empty)
    profile.write_text(kept_profile.replace('| Development / Documentation |', '| Manual |').replace('| Development |', '| Manual |'))
    r = verify(target, 'development')
    expect(r.returncode == 2 and line(r) == 'Verification: incomplete (development gates: no gates ran)',
           f'a clean register must not read complete when no gate ran: {line(r)}')
    register.write_text(empty + '| T1 | Badge label differs | | Pending |\n')
    r = verify(target, 'development')
    expect(r.returncode == 2 and line(r).startswith('Verification: incomplete') and '1 reference difference awaiting the owner' in line(r),
           f'a waiting row with no gates should still be counted: {line(r)}')
    profile.write_text(kept_profile)

    # A project without the feature may keep its own file at this path.
    (plain / 'docs/REFERENCE_DIFFERENCES.md').write_text('# Our own notes\n\n| A | B |\n|---|---|\n| x | Pending |\n')
    ok, out = check(plain)
    r = verify(plain, 'development')
    expect('Reference differences' not in r.stdout and 'reference difference' not in r.stdout,
           f'the check must not run where the feature is not installed: {r.stdout[-300:]}')
    (plain / 'docs/REFERENCE_DIFFERENCES.md').unlink()

    register.write_text('# Reference differences\n\n| Task | Difference | Owner decision |\n|---|---|---|\n| T1 | x | Pending |\n')
    r = verify(target, 'development')
    expect(r.returncode == 1 and line(r).startswith('Verification: failed') and 'needs its first table to have the columns' in r.stdout,
           f'a register without the four columns should fail, not pass silently: {line(r)}')

    # Documentation mode does not hold unrelated document changes back.
    register.write_text(empty + '| T1 | Badge label differs | | Pending |\n')
    r = verify(target, 'docs')
    expect('reference difference' not in r.stdout and 'Reference differences' not in r.stdout,
           f'documentation mode should not report reference differences: {line(r)}')

    # A failed gate keeps its whole output in a file outside the project.
    register.write_text(empty)
    profile.write_text(profile.read_text().replace('`python3 -c "print(1)"`', '`python3 -c "import sys; print(chr(10).join(f\'line {i}\' for i in range(40))); sys.exit(3)"`'))
    r = verify(target, 'development')
    saved = re.search(r'\| full output: (\S+)', r.stdout)
    expect(r.returncode == 1 and saved is not None, f'a failed gate should name a file with its full output: {r.stdout[-400:]}')
    if saved:
        kept = Path(saved.group(1))
        expect(kept.is_file() and 'line 0' in kept.read_text() and 'line 39' in kept.read_text() and target not in kept.parents,
               'the saved output should hold every line and live outside the project')
        expect('| line 0' not in r.stdout and '| line 39' in r.stdout, 'the report should still show only the last lines')
        again = re.search(r'\| full output: (\S+)', verify(target, 'development').stdout)
        expect(again is not None and again.group(1) == saved.group(1), 'a second failing run should replace the same file, not add one')
        (target / 'tmp-inside').mkdir(exist_ok=True)
        inside = subprocess.run([sys.executable, '-B', 'scripts/verify.py', '--verify', 'development'], cwd=target, capture_output=True, text=True,
                                env={**os.environ, 'TMPDIR': str(target / 'tmp-inside')})
        expect('full output:' not in inside.stdout and not any((target / 'tmp-inside').iterdir()),
               'with the temporary folder inside the project, no output file should be written there')
        kept.unlink(missing_ok=True)


def case_recorded_exclusions_and_walk_skips(tmp):
    target = tmp / 'exclusions'
    target.mkdir()
    install(target, '--tier', 'production')
    (target / 'docs/RUNBOOKS.md').unlink()  # linked from AGENTS.md and RELEASE_NOTES.md
    ok, out = check(target)
    expect(not ok and 'unresolved or escaping link' in out, 'removing linked file without exclusion must fail')
    profile = target / 'PROJECT_PROFILE.md'
    profile.write_text(profile.read_text().replace('{{EXCLUDED_GUIDES_OR_NONE}}', '`docs/RUNBOOKS.md` (stateless worker)'))
    ok, out = check(target)
    expect(ok and '1 packaged files absent as recorded in Excluded guidance' in out, 'recorded exclusion should pass: ' + out)
    # Git-ignored folder and nested .git worktree with broken links must be skipped.
    init_git(target)
    (target / '.gitignore').write_text('managed_components/\n')
    (target / 'managed_components/dep').mkdir(parents=True)
    (target / 'managed_components/dep/README.md').write_text('[broken](missing.md)\n')
    (target / '.claude/worktrees/w1').mkdir(parents=True)
    (target / '.claude/worktrees/w1/.git').write_text('gitdir: ..\n')
    (target / '.claude/worktrees/w1/README.md').write_text('[broken](missing.md)\n')
    ok, out = check(target)
    expect(ok, 'gitignored or nested .git broken link should be skipped: ' + out)


def case_require_placeholders_and_exclusions(tmp):
    target = tmp / 'require-placeholders'
    target.mkdir()
    install(target, '--tier', 'production', '--features', 'ui')
    profile = target / 'PROJECT_PROFILE.md'
    adr_template = target / 'docs/decisions/ADR_TEMPLATE.md'
    orig_adr = adr_template.read_text()

    ok, out = check(target, '--require', 'code')
    expect(not ok and 'above "## Command inventory"' in out,
           '--require code must fail with code-stage placeholders: ' + out)

    before, marker, after = profile.read_text().partition('<!-- stage: release -->')
    filled_before = re.sub(r'\{\{[^}]+\}\}', 'filled', before.replace('{{EXCLUDED_GUIDES_OR_NONE}}', 'none'))
    profile.write_text(filled_before + marker + after)

    ok, out = check(target, '--require', 'code')
    expect(ok, '--require code must pass once pre-inventory section is filled: ' + out)

    ok, out = check(target, '--require', 'release')
    expect(not ok and 'PROJECT_PROFILE.md' in out and 'DESIGN_DOC.md' in out,
           '--require release must fail and name offending files when release placeholders remain: ' + out)

    project_docs = (
        'PROJECT_PROFILE.md',
        'DESIGN_DOC.md',
        'docs/RUNBOOKS.md',
        'docs/OPEN_WORK.md',
        'docs/RELEASE_NOTES.md',
        'docs/VERIFICATION_MATRIX.md',
        'docs/PRODUCTION_READINESS.md',
        'docs/UI.md',
    )
    for rel_path in project_docs:
        p = target / rel_path
        p.write_text(re.sub(r'\{\{[^}]+\}\}', 'filled', p.read_text()))

    expect(adr_template.read_text() == orig_adr and '{{' in orig_adr, 'ADR_TEMPLATE.md must stay blank')
    ok, out = check(target, '--require', 'release')
    expect(ok and 'Placeholders: 0 before implementation, 0 before release.' in out,
           '--require release must pass with blank ADR_TEMPLATE.md: ' + out)

    ui_doc = target / 'docs/UI.md'
    ui_doc.write_text(ui_doc.read_text() + '\nPending: {{PLACEHOLDER}}\n')
    ok, out = check(target, '--require', 'release')
    expect(not ok and 'docs/UI.md' in out,
           '--require release must fail and name docs/UI.md when it has a placeholder: ' + out)

    profile.write_text(profile.read_text().replace('| none |', '| `docs/UI.md` |'))
    ok, out = check(target, '--require', 'release')
    expect(ok and 'Placeholders: 0 before implementation, 0 before release.' in out,
           '--require release must pass when docs/UI.md is listed in Excluded guidance: ' + out)

    profile_text = profile.read_text().replace('| `docs/UI.md` |', '| `docs/UI.md`, `PROJECT_PROFILE.md` |')
    b2, m2, a2 = profile_text.partition('<!-- stage: release -->')
    profile.write_text(b2.rstrip() + '\n{{TEST_PH}}\n' + m2 + a2)
    ok, out = check(target, '--require', 'code')
    expect(not ok and 'above "## Command inventory"' in out,
           'PROJECT_PROFILE.md must not exempt itself via Excluded guidance for --require code: ' + out)

    profile.write_text(b2 + m2 + a2.rstrip() + '\n{{TEST_REL}}\n')
    ok, out = check(target, '--require', 'release')
    expect(not ok and 'PROJECT_PROFILE.md' in out,
           'PROJECT_PROFILE.md must not exempt itself via Excluded guidance for --require release: ' + out)


def case_tools_and_default_and_broken(tmp):
    empty = tmp / 'empty'
    empty.mkdir()
    r = run_manage(root, '--install', str(empty))
    expect(r.returncode != 0 and 'Choose a tier' in r.stdout + r.stderr, 'install without tier must explain tiers and exit nonzero')
    expect(not list(empty.iterdir()), 'install without tier copied files')

    dry = run_manage(root, '--install', str(empty), '--tier', 'prototype', '--dry-run')
    expect(dry.returncode == 0 and 'Nothing was written' in dry.stdout and not list(empty.iterdir()), '--dry-run wrote files')

    r_all = run_manage(root, '--install', str(empty), '--all')
    mods_all = set(json.loads((empty / '.guidance.json').read_text())['installed']['modules'])
    expect('enterprise' not in mods_all and 'ui-design' not in mods_all and 'embedded' not in mods_all
           and 'release-review' in mods_all and 'ui' in mods_all,
           f'--all modules unexpected: {sorted(mods_all)}')
    # The opt-in stack profile and the notes module stay out of --all, and the help and the chooser say so from one list.
    opt_in = ('notes', 'enterprise', 'ui-design', 'embedded', 'stack-react-native', 'reference')
    expect(not set(opt_in) & mods_all, f'--all must leave out {sorted(set(opt_in) & mods_all)}')
    expect(manage_names()['NOT_IN_V2'] == opt_in, 'the --all exclusion list changed; update this test with its help text')
    wide = subprocess.run([sys.executable, '-B', str(root / 'manage.py'), '--help'], capture_output=True, text=True,
                          env={**os.environ, 'COLUMNS': '1000'})  # so that argparse does not wrap a name at its hyphen
    helped = re.search(r'--all with --install, every module except (.*?) --dry-run', ' '.join(wide.stdout.split()))
    chosen = re.search(r'The 2\.x set \(every module except (.*?)\): --all', ' '.join((r.stdout + r.stderr).split()))
    for where, found in (('--all help', helped), ('the tier chooser', chosen)):
        expect(found and found[1].replace(' & ', ', ').split(', ') == list(opt_in),
               f'{where} must name exactly what --all leaves out, {", ".join(opt_in)}: {found and found[1]}')

    claude_only = tmp / 'claude-only'
    claude_only.mkdir()
    install(claude_only, '--tier', 'production', '--tools', 'claude')
    expect((claude_only / '.claude/skills/release-review/SKILL.md').is_file()
           and not (claude_only / '.agents').exists()
           and not (claude_only / '.codex').exists()
           and not (claude_only / '.github/hooks').exists(), '--tools claude leaked other tools')
    ok, out = check(claude_only)
    expect(ok, '--tools claude failed check: ' + out)

    copilot_only = tmp / 'copilot-only'
    copilot_only.mkdir()
    install(copilot_only, '--tier', 'production', '--tools', 'copilot')
    expect((copilot_only / '.agents/skills/release-review/SKILL.md').is_file()
           and not (copilot_only / '.claude').exists()
           and not (copilot_only / '.codex').exists(), '--tools copilot leaked other tools')
    ok, out = check(copilot_only)
    expect(ok, '--tools copilot failed check: ' + out)
    rr_agents = copilot_only / '.agents/skills/release-review/SKILL.md'
    orig_rr = rr_agents.read_text()
    stale_rr = orig_rr.replace('Read ', 'Outdated ')
    rr_agents.write_text(stale_rr)
    ok, out = check(copilot_only)
    expect(not ok and '.agents/skills/release-review/SKILL.md' in out,
           '--tools copilot should fail on stale .agents/skills wrapper: ' + out)
    rr_agents.write_text(orig_rr)
    rr_claude = copilot_only / '.claude/skills/release-review/SKILL.md'
    rr_claude.parent.mkdir(parents=True)
    rr_claude.write_text(stale_rr)
    ok, out = check(copilot_only)
    expect(not ok and '.claude/skills/release-review/SKILL.md' in out,
           '--tools copilot should fail on stale .claude/skills wrapper: ' + out)
    rr_claude.unlink()
    orphan = copilot_only / '.claude/skills/orphan/SKILL.md'
    orphan.parent.mkdir(parents=True)
    orphan.write_text(orig_rr)
    ok, out = check(copilot_only)
    expect(not ok and 'Orphaned skill wrapper .claude/skills/orphan/SKILL.md' in out,
           '--tools copilot should fail on orphaned .claude/skills wrapper: ' + out)
    orphan.unlink()
    custom = copilot_only / '.claude/skills/custom/SKILL.md'
    custom.parent.mkdir(parents=True)
    custom.write_text('---\nname: custom\ndescription: "User skill"\n---\n')
    ok, out = check(copilot_only)
    expect(ok, '--tools copilot should allow user-authored .claude/skills without marker: ' + out)

    # --sync removes orphaned .claude/skills wrappers and repairs stale existing ones without creating absent wrappers.
    rr_agents.write_text(stale_rr)
    rr_claude.write_text(stale_rr)
    orphan.write_text(orig_rr)
    sync_r = run_manage(root, '--sync', str(copilot_only))
    expect(sync_r.returncode == 0, '--tools copilot --sync failed: ' + sync_r.stdout + sync_r.stderr)
    expect(rr_agents.read_text() == orig_rr and rr_claude.read_text() == orig_rr,
           '--tools copilot --sync failed to repair stale skill wrappers')
    expect(not (copilot_only / '.claude/skills/release-readiness/SKILL.md').exists(),
           '--tools copilot --sync created absent .claude/skills/release-readiness wrapper')
    expect(not orphan.exists() and custom.is_file(),
           '--tools copilot --sync must remove orphan and keep user-authored skill')
    ok, out = check(copilot_only)
    expect(ok, '--tools copilot check failed after --sync repair: ' + out)

    # Unmanaged skill at a packaged skill path must never be overwritten by --sync and must be reported as a collision.
    custom_collision = '---\nname: release-review\ndescription: "User custom review"\n---\n'
    rr_claude.write_text(custom_collision)
    ok, out = check(copilot_only)
    expect(not ok and 'collides with a packaged skill name' in out,
           '--tools copilot check must flag unmanaged collision at .claude/skills/release-review/SKILL.md: ' + out)
    sync_col = run_manage(root, '--sync', str(copilot_only))
    expect(sync_col.returncode != 0 and 'not generated by manage.py' in (sync_col.stdout + sync_col.stderr)
           and rr_claude.read_text() == custom_collision,
           '--sync must refuse to overwrite unmanaged .claude/skills/release-review/SKILL.md: '
           + sync_col.stdout + sync_col.stderr)
    rr_claude.unlink()
    ok, out = check(copilot_only)
    expect(ok, '--tools copilot check failed after removing unmanaged collision: ' + out)

    # Unmanaged skill collision on a default install (all tools) must also fail verify.py and --sync.
    def_col = tmp / 'default-skill-collision'
    def_col.mkdir()
    install(def_col, '--tier', 'production')
    rr_def = def_col / '.agents/skills/release-review/SKILL.md'
    rr_def.write_text(custom_collision)
    ok, out = check(def_col)
    expect(not ok and 'collides with a packaged skill name' in out,
           'default install check must flag unmanaged collision at .agents/skills/release-review/SKILL.md: ' + out)
    sync_def = run_manage(root, '--sync', str(def_col))
    expect(sync_def.returncode != 0 and 'not generated by manage.py' in (sync_def.stdout + sync_def.stderr)
           and rr_def.read_text() == custom_collision,
           'default --sync must refuse to overwrite unmanaged .agents/skills/release-review/SKILL.md: '
           + sync_def.stdout + sync_def.stderr)

    # Symlink containment: --install and --sync must refuse before mutating anything outside the target.
    outside = tmp / 'symlink-outside'
    outside.mkdir()
    esc_install = tmp / 'symlink-install'
    esc_install.mkdir()
    (esc_install / '.claude').symlink_to(outside, target_is_directory=True)
    r_esc = run_manage(root, '--install', str(esc_install), '--tier', 'prototype', '--tools', 'claude')
    expect(r_esc.returncode != 0 and 'Refusing to write outside' in (r_esc.stdout + r_esc.stderr)
           and not list(outside.iterdir()) and not (esc_install / 'AGENTS.md').exists(),
           '--install must reject escaping symlink before any write: ' + r_esc.stdout + r_esc.stderr)

    esc_sync = tmp / 'symlink-sync'
    esc_sync.mkdir()
    install(esc_sync, '--tier', 'production', '--tools', 'claude')
    shutil.rmtree(esc_sync / '.claude/skills')
    (esc_sync / '.claude/skills').symlink_to(outside, target_is_directory=True)
    r_sync_esc = run_manage(root, '--sync', str(esc_sync))
    expect(r_sync_esc.returncode != 0 and 'Refusing to write outside' in (r_sync_esc.stdout + r_sync_esc.stderr)
           and not list(outside.iterdir()),
           '--sync must reject escaping symlink before any write: ' + r_sync_esc.stdout + r_sync_esc.stderr)

    # Installed projects that also happen to have MAINTAINING.md and manage.py (e.g., Django) must run project verify, never project manage.py.
    django = tmp / 'django-proj'
    django.mkdir()
    install(django, '--tier', 'prototype')
    (django / 'MAINTAINING.md').write_text('# Local maintenance notes\n')
    (django / 'manage.py').write_text('from pathlib import Path\nPath("project-manage-ran").write_text("ran")\n')
    (django / 'AGENTS.md').unlink()
    (django / 'docs/OPEN_WORK.md').write_text('[broken](missing.md)\n')
    ok, out = check(django)
    expect(not ok and not (django / 'project-manage-ran').exists() and 'FAIL (project mode)' in out,
           'scripts/verify.py mistook installed project for template repo or ran project manage.py: ' + out)
    r_dj_ver = verify(django, 'development')
    expect('unconfigured template repository' not in (r_dj_ver.stdout + r_dj_ver.stderr)
           and not (django / 'project-manage-ran').exists(),
           'scripts/verify.py --verify mistook installed project for template repo: ' + r_dj_ver.stdout + r_dj_ver.stderr)

    # Even with .guidance.json removed and a non-guidance PACKAGE_MANIFEST.json carrying "repo_only",
    # pre-commit delegates to scripts/verify.py (never mistaking it for the guidance template repo).
    init_git(django)
    (django / '.guidance.json').unlink()
    (django / 'PACKAGE_MANIFEST.json').write_text(json.dumps({'package': 'other-project', 'repo_only': []}) + '\n')
    r_hook = subprocess.run(['sh', 'scripts/hooks/pre-commit'], cwd=django, capture_output=True, text=True)
    expect(r_hook.returncode != 0 and not (django / 'project-manage-ran').exists()
           and 'FAIL (project mode)' in (r_hook.stdout + r_hook.stderr),
           'scripts/hooks/pre-commit must route non-template repo through project verify.py: '
           + r_hook.stdout + r_hook.stderr)


TEAM_PROFILES = {
    'claude': '.claude/agents/{}.md',
    'codex': '.codex/agents/{}.toml',
    'copilot': '.github/agents/{}.agent.md',
    'antigravity': '.agents/agents/{}.md',
}
TEAM_ROLES = ('implementer', 'auditor-advisor', 'cad-engineer')
TEAM_BLOCK = re.compile(rb'^<!-- agent-team:begin ([a-z0-9-]+) -->\n.*?^<!-- agent-team:end \1 -->\n', re.M | re.S)
TEAM_SHIM = b'<!-- agent-team:begin agents-import -->\n@AGENTS.md\n<!-- agent-team:end agents-import -->\n'


def run_team(target, *args):
    return subprocess.run([sys.executable, '-B', str(AGENT_TEAM_BOOTSTRAP), '--project', str(target.resolve()),
                           '--platforms', *TEAM_PROFILES, '--roles', *TEAM_ROLES,
                           '--with-agents-md', '--with-skills', *args], capture_output=True, text=True)


def snapshot(target, paths):
    return {p: (target / p).read_bytes() if (target / p).is_file() else None for p in paths}


def team_snapshot(target):
    paths = ['.agent-team.json', 'CLAUDE.md']
    paths += [fmt.format(role) for fmt in TEAM_PROFILES.values() for role in TEAM_ROLES]
    paths += [f'docs/agent-team/escalation-{platform}.md' for platform in TEAM_PROFILES]
    paths += [f'{folder}/skills/{name}/SKILL.md' for folder in ('.agents', '.claude')
              for name in ('database-migrations', 'freecad-enclosure-design')]
    files = snapshot(target, paths)
    missing = [path for path, content in files.items() if not content]
    expect(not missing, f'{target.name}: missing or empty agent-team output: {missing}')
    blocks = [match.group() for match in TEAM_BLOCK.finditer((target / 'AGENTS.md').read_bytes())]
    expect(len(blocks) == 2 and b'## Agent delegation\n' in blocks[0] and b'## Mechanical (FreeCAD)\n' in blocks[1],
           f'{target.name}: expected both marked agent-team blocks in AGENTS.md')
    return files, blocks


def check_interop(target, phase):
    ok, out = check(target)
    expect(ok, f'{phase}: guidance verify failed: {out}')
    result = run_team(target, '--check')
    expect(result.returncode == 0, f'{phase}: agent-team --check failed: {result.stdout}{result.stderr}')


def case_agent_team_interop(tmp):
    if not AGENT_TEAM_BOOTSTRAP.is_file():
        if AGENT_TEAM_OVERRIDE:
            expect(False, f'AGENT_TEAM_BOOTSTRAP was set but not found: {AGENT_TEAM_BOOTSTRAP}')
        else:
            print(f'SKIP: agent-team interop test ({AGENT_TEAM_BOOTSTRAP} not found; set AGENT_TEAM_BOOTSTRAP to run)')
        return False
    p1 = tmp / 'guidance-first'
    p1.mkdir()
    install(p1, '--tier', 'internal')
    agents = p1 / 'AGENTS.md'
    guidance = agents.read_bytes()
    r1 = run_team(p1, '--apply')
    expect(r1.returncode == 0, 'guidance-first: agent-team bootstrap failed: ' + r1.stdout + r1.stderr)
    if r1.returncode:
        return
    expect(agents.read_bytes().startswith(guidance), 'agent-team install modified existing guidance rules')
    expect((p1 / 'CLAUDE.md').read_bytes() == b'@AGENTS.md\n', 'agent-team install changed the existing Claude import')

    # The exact unmarked import from guidance is only tracked after explicit adoption.
    untracked = run_team(p1, '--check')
    expect(untracked.returncode == 1 and re.search(r'^LEGACY OR UNTRACKED +CLAUDE\.md \[agents-import\]$',
                                                   untracked.stdout, re.M),
           'team check should report the exact untracked Claude import: ' + untracked.stdout + untracked.stderr)
    refresh = run_team(p1, '--refresh-managed', '--apply')
    expect(refresh.returncode == 0 and (p1 / 'CLAUDE.md').read_bytes() == TEAM_SHIM,
           'refresh did not adopt the Claude import exactly once: ' + refresh.stdout + refresh.stderr)
    before = team_snapshot(p1)
    check_interop(p1, 'guidance-first after shim adoption')

    install(p1, '--tier', 'internal')
    install(p1, '--tier', 'production')
    synced = run_manage(root, '--sync', str(p1))
    expect(synced.returncode == 0, 'guidance --sync failed: ' + synced.stdout + synced.stderr)
    expect(team_snapshot(p1) == before, 'guidance reinstall, tier expansion or sync changed agent-team outputs')
    check_interop(p1, 'guidance-first after reinstall, tier expansion and sync')

    # Both packages ship native skill files, but neither may change the other's files.
    skills = ('database-migrations', 'freecad-enclosure-design', 'release-review', 'release-readiness')
    skill_paths = [f'{folder}/skills/{skill}/SKILL.md' for folder in ('.agents', '.claude') for skill in skills]
    skill_content = snapshot(p1, skill_paths)
    for skill in skills:
        expect(bool(skill_content[f'.agents/skills/{skill}/SKILL.md']) and
               skill_content[f'.agents/skills/{skill}/SKILL.md'] == skill_content[f'.claude/skills/{skill}/SKILL.md'],
               f'portable skill lost or differs between the two skill roots: {skill}')
    preserved = snapshot(p1, [*skill_paths, 'AGENTS.md', 'CLAUDE.md', '.guidance.json',
                              'PROJECT_PROFILE.md', 'scripts/verify.py'])
    refresh = run_team(p1, '--refresh-managed', '--apply')
    expect(refresh.returncode == 0 and snapshot(p1, preserved) == preserved,
           'team refresh of current outputs changed guidance or portable skills: ' + refresh.stdout + refresh.stderr)
    check_interop(p1, 'guidance-first after team refresh')

    p2 = tmp / 'team-first'
    p2.mkdir()
    r2 = run_team(p2, '--apply')
    expect(r2.returncode == 0, 'team-first: agent-team bootstrap failed: ' + r2.stdout + r2.stderr)
    if r2.returncode:
        return
    project_rule = b'## Local rule\n\nKeep the sample input fixed.\n'
    team_agents = p2 / 'AGENTS.md'
    original_agents = team_agents.read_bytes() + b'\n' + project_rule
    team_agents.write_bytes(original_agents)
    before = team_snapshot(p2)
    installed = install(p2, '--tier', 'production')
    expect('AGENTS.md' in plan_section(installed.stdout, 'Skipped existing files') and
           team_agents.read_bytes() == original_agents,
           'team-first: guidance should report the existing AGENTS.md and preserve it for manual merge')
    expect('without installing the package rules or tables' in installed.stdout and
           'A passing project verifier does not confirm this merge.' in installed.stdout,
           'team-first: install must explain the pending merge and that structural verification does not prove it')
    expect(team_snapshot(p2) == before, 'team-first: guidance install changed existing team outputs')
    team_check = run_team(p2, '--check')
    expect(team_check.returncode == 0, 'team-first: install broke agent-team --check: ' + team_check.stdout + team_check.stderr)
    record_path = p2 / '.guidance.json'
    record = json.loads(record_path.read_bytes())
    expect(record['agents_blocks'] == {}, 'team-first: guidance must not track tables absent from project AGENTS.md')

    # Represent the user's manual merge: keep their rules and the existing managed blocks.
    guidance_start = agents.read_bytes().split(b'<!-- agent-team:begin delegation -->', 1)[0]
    team_blocks = b'\n'.join(before[1])
    team_agents.write_bytes(guidance_start.rstrip() + b'\n\n' + project_rule + b'\n' + team_blocks)
    synced = run_manage(root, '--sync', str(p2))
    updated = json.loads(record_path.read_bytes())
    expect(synced.returncode == 0 and set(updated['agents_blocks']) == {'routing', 'procedures'},
           'team-first: --sync did not track the manually merged guidance tables: ' + synced.stdout + synced.stderr)
    expect({**updated, 'agents_blocks': {}} == record,
           'team-first: --sync changed other guidance provenance when tracking tables')
    expect(team_snapshot(p2) == before and project_rule in team_agents.read_bytes(),
           'team-first: --sync of manually merged guidance changed team outputs or project rule')
    check_interop(p2, 'team-first after manual integration and sync')

    complete_agents = team_agents.read_bytes()
    without_routing = re.sub(rb'^<!-- generated: routing\b[^\n]*-->\n.*?^<!-- end generated: routing -->\n',
                             b'', complete_agents, count=1, flags=re.M | re.S)
    team_agents.write_bytes(without_routing)
    run_manage(root, '--sync', str(p2))
    ok, out = check(p2)
    expect(not ok and 'AGENTS.md routing table markers are missing' in out,
           'team-first: sync let a previously tracked guidance table disappear unnoticed: ' + out)
    install(p2, '--tier', 'enterprise')
    ok, out = check(p2)
    expect(not ok and 'AGENTS.md routing table markers are missing' in out,
           'team-first: expanding guidance erased evidence of a missing tracked table: ' + out)
    team_agents.write_bytes(complete_agents)


def case_v4_upgrade(tmp):
    pkg = tmp / 'pkg-v4'
    shutil.copytree(root, pkg, ignore=shutil.ignore_patterns('.git', '__pycache__'))
    for stub in ('maintainer/test_install.py', 'maintainer/harness/test_score.py', 'maintainer/run_scenario.py'):
        p = pkg / stub
        if p.is_file():
            p.write_text('')
    pgit = init_git(pkg, 'v4 commit 1')
    target = tmp / 'upg-v4'
    target.mkdir()
    r = subprocess.run([sys.executable, '-B', str(pkg / 'manage.py'), '--install', str(target), '--tier', 'internal'],
                       cwd=pkg, capture_output=True, text=True)
    expect(r.returncode == 0, 'scratch v4 install failed: ' + r.stdout + r.stderr)
    team_before = None
    if AGENT_TEAM_BOOTSTRAP.is_file():
        team_install = run_team(target, '--refresh-managed', '--apply')
        expect(team_install.returncode == 0, 'scratch v4 agent-team install failed: ' + team_install.stdout + team_install.stderr)
        if team_install.returncode == 0:
            team_before = team_snapshot(target)
            check_interop(target, 'v4 before guidance upgrade')
    (target / 'docs/OPEN_WORK.md').write_text('| OW-1 | Open | item | — |\n')
    agents = target / 'AGENTS.md'
    agents.write_text(agents.read_text() + '\n## Team local rule\nAlways benchmark SQLite WAL.\n')
    (target / 'DESIGN_DOC.md').write_text((target / 'DESIGN_DOC.md').read_text() + '\nCustom module note.\n')
    init_git(target, 'baseline project')

    # Commit 2 in scratch package: tweak rule 7 wording and DESIGN_DOC.md, then update manifest.
    pkg_agents = pkg / 'AGENTS.md'
    pkg_agents.write_text(pkg_agents.read_text().replace('dated status sections outside release notes.',
                                                          'dated status sections outside release notes or changelogs.'))
    pkg_design = pkg / 'DESIGN_DOC.md'
    pkg_design.write_text(pkg_design.read_text() + '\n<!-- upstream section -->\n')
    um = subprocess.run([sys.executable, '-B', str(pkg / 'manage.py'), '--update-manifest'], cwd=pkg, capture_output=True, text=True)
    expect(um.returncode == 0, 'scratch --update-manifest failed: ' + um.stdout + um.stderr)
    subprocess.run(pgit + ['add', '-A'], cwd=pkg, capture_output=True, text=True, check=True)
    subprocess.run(pgit + ['commit', '-q', '-m', 'v4 commit 2'], cwd=pkg, capture_output=True, text=True, check=True)

    patch = tmp / 'v4.patch'
    plan = subprocess.run([sys.executable, '-B', str(pkg / 'manage.py'), '--plan-upgrade', str(target), '--patch', str(patch)],
                          cwd=pkg, capture_output=True, text=True)
    expect(plan.returncode == 0 and 'Conflict' not in plan.stdout, 'v4 plan failed: ' + plan.stdout + plan.stderr)
    expect('AGENTS.md' in plan_section(plan.stdout, 'Merge'), 'AGENTS.md should be in Merge:\n' + plan.stdout)
    expect('DESIGN_DOC.md' in plan_section(plan.stdout, 'Review'), 'customized DESIGN_DOC.md should go to Review:\n' + plan.stdout)
    applied = subprocess.run(['git', 'apply', str(patch)], cwd=target, capture_output=True, text=True)
    expect(applied.returncode == 0, 'v4 patch apply failed: ' + applied.stderr)
    sync = subprocess.run([sys.executable, '-B', str(pkg / 'manage.py'), '--sync', str(target)],
                          cwd=pkg, capture_output=True, text=True)
    expect(sync.returncode == 0, 'v4 sync after upgrade failed: ' + sync.stdout + sync.stderr)
    chk = subprocess.run([sys.executable, '-B', str(pkg / 'manage.py'), '--check-upgrade', str(target), '--since', 'HEAD'],
                         cwd=pkg, capture_output=True, text=True)
    expect(chk.returncode == 0 and 'nothing lost' in chk.stdout, '--check-upgrade failed cleanly: ' + chk.stdout + chk.stderr)
    if team_before is not None:
        expect(team_snapshot(target) == team_before, 'guidance v4 upgrade changed agent-team outputs')
        check_interop(target, 'v4 after guidance upgrade')
        audit = subprocess.run([sys.executable, '-B', str(AGENT_TEAM_BOOTSTRAP), '--project', str(target.resolve()),
                                '--audit-team'], capture_output=True, text=True)
        expect(audit.returncode == 0 and not re.search(r'^  (DUPLICATE NAME|INVALID|KNOWN DRIFT)\b', audit.stdout, re.M),
               'v4 team inventory reported profile or skill issues: ' + audit.stdout + audit.stderr)
        for tool in TEAM_PROFILES:
            row = re.search(rf'^  {tool}\s+\(\s*{len(TEAM_ROLES)}\): (.+)$', audit.stdout, re.M)
            expect(row is not None and set(row.group(1).split(', ')) == set(TEAM_ROLES),
                   f'v4 team inventory lost {tool} roles: ' + audit.stdout)
    # Deleting OPEN_WORK item fails --check-upgrade.
    (target / 'docs/OPEN_WORK.md').write_text('| Item | Status | Summary | Blocker |\n|---|---|---|---|\n')
    chk_bad = subprocess.run([sys.executable, '-B', str(pkg / 'manage.py'), '--check-upgrade', str(target), '--since', 'HEAD'],
                             cwd=pkg, capture_output=True, text=True)
    expect(chk_bad.returncode != 0 and 'Open items no longer in any document: OW-1' in chk_bad.stdout,
           '--check-upgrade missed deleted OW-1: ' + chk_bad.stdout)

    # Custom AGENTS.md without generated markers stays valid across same-rev and upstream --plan-upgrade + --sync.
    custom = tmp / 'upg-custom-agents'
    custom.mkdir()
    (custom / 'AGENTS.md').write_text('# Custom Agents\n\nProject-owned rules without generated tables.\n')
    rc = subprocess.run([sys.executable, '-B', str(pkg / 'manage.py'), '--install', str(custom), '--tier', 'production'],
                        cwd=pkg, capture_output=True, text=True)
    expect(rc.returncode == 0, 'custom AGENTS.md v4 install failed: ' + rc.stdout + rc.stderr)
    expect(json.loads((custom / '.guidance.json').read_text())['agents_blocks'] == {},
           'custom AGENTS.md should record empty agents_blocks')
    ok, cout = check(custom)
    expect(ok, 'custom AGENTS.md initial check failed: ' + cout)
    init_git(custom, 'custom agents baseline')

    cp1 = tmp / 'custom-same.patch'
    p1 = subprocess.run([sys.executable, '-B', str(pkg / 'manage.py'), '--plan-upgrade', str(custom), '--patch', str(cp1)],
                        cwd=pkg, capture_output=True, text=True)
    expect(p1.returncode == 0, 'same-rev custom AGENTS.md plan failed: ' + p1.stdout + p1.stderr)
    if cp1.read_text().strip():
        ap1 = subprocess.run(['git', 'apply', str(cp1)], cwd=custom, capture_output=True, text=True)
        expect(ap1.returncode == 0, 'same-rev custom AGENTS.md apply failed: ' + ap1.stderr)
    ok, cout = check(custom)
    expect(ok and json.loads((custom / '.guidance.json').read_text())['agents_blocks'] == {},
           'same-rev --plan-upgrade broke custom AGENTS.md: ' + cout)

    # Merge a real upstream rule change adjacent to neither table. The project's fenced copies
    # must survive the merge without being adopted as managed tables in the proposed record.
    custom_agents = custom / 'AGENTS.md'
    package_agents = pkg_agents.read_text()
    quoted_agents = re.sub(r'(?ms)(^<!-- generated: (routing|procedures);[^\n]* -->\n.*?^<!-- end generated: \2 -->)',
                           r'```markdown\n\1\n```', package_agents)
    expect(quoted_agents.count('```markdown\n') == 2, 'expected to quote both package tables in the upgrade fixture')
    quoted_agents = quoted_agents.replace('```markdown\n', '- ```\n  Local list example.\n  ```\n\n```\n', 1)
    custom_agents.write_text(quoted_agents + '\n# Custom Agents\n\nProject-owned rules without generated tables.\n')
    pkg_agents.write_text(package_agents.replace('release notes or changelogs.', 'release notes or template changelogs.'))
    pkg_runbooks = pkg / 'docs' / 'RUNBOOKS.md'
    pkg_runbooks.write_text(pkg_runbooks.read_text() + '\n<!-- upstream runbook note -->\n')
    um3 = subprocess.run([sys.executable, '-B', str(pkg / 'manage.py'), '--update-manifest'], cwd=pkg, capture_output=True, text=True)
    expect(um3.returncode == 0, 'scratch v4 commit 3 --update-manifest failed: ' + um3.stdout + um3.stderr)
    subprocess.run(pgit + ['add', '-A'], cwd=pkg, capture_output=True, text=True, check=True)
    subprocess.run(pgit + ['commit', '-q', '-m', 'v4 commit 3'], cwd=pkg, capture_output=True, text=True, check=True)
    cp2 = tmp / 'custom-next.patch'
    p2 = subprocess.run([sys.executable, '-B', str(pkg / 'manage.py'), '--plan-upgrade', str(custom), '--patch', str(cp2)],
                        cwd=pkg, capture_output=True, text=True)
    expect(p2.returncode == 0 and 'docs/RUNBOOKS.md' in plan_section(p2.stdout, 'Replace')
           and 'AGENTS.md' in plan_section(p2.stdout, 'Merge'),
           'next-rev custom AGENTS.md plan failed: ' + p2.stdout + p2.stderr)
    ap2 = subprocess.run(['git', 'apply', str(cp2)], cwd=custom, capture_output=True, text=True)
    expect(ap2.returncode == 0, 'next-rev custom AGENTS.md apply failed: ' + ap2.stderr)
    expect(json.loads((custom / '.guidance.json').read_text())['agents_blocks'] == {},
           'upgrade recorded a fenced AGENTS.md example as a managed block')
    upgraded_agents = custom_agents.read_bytes()
    expect(b'notes or template changelogs.' in upgraded_agents, 'upgrade skipped the upstream AGENTS.md rule change')
    rsync = subprocess.run([sys.executable, '-B', str(pkg / 'manage.py'), '--sync', str(custom)],
                           cwd=pkg, capture_output=True, text=True)
    expect(rsync.returncode == 0, 'custom AGENTS.md --sync failed: ' + rsync.stdout + rsync.stderr)
    ok, cout = check(custom)
    expect(ok and b'# Custom Agents' in upgraded_agents and custom_agents.read_bytes() == upgraded_agents,
           'custom AGENTS.md check or content failed after upgrade + sync: ' + cout)

    # Deletion-only local rules (inline word deletion and whole-line deletion) must be caught by --check-upgrade.
    del_target = tmp / 'upg-del'
    del_target.mkdir()
    r_del = subprocess.run([sys.executable, '-B', str(pkg / 'manage.py'), '--install', str(del_target), '--tier', 'internal'],
                           cwd=pkg, capture_output=True, text=True)
    expect(r_del.returncode == 0, 'deletion-rule v4 install failed: ' + r_del.stdout + r_del.stderr)
    del_agents = del_target / 'AGENTS.md'
    orig_del_text = del_agents.read_text()
    inline_orig = 'bulk-reformat uncommitted changes you did not make.'
    inline_strengthened = 'bulk-reformat changes you did not make.'
    rule_line = '4. **Reuse what exists.** Inspect existing code, tests, conventions, and real commands first. Never invent routes, flags, fields, or commands.\n'
    expect(inline_orig in orig_del_text and rule_line in orig_del_text,
           'expected baseline rules missing from AGENTS.md in deletion test')
    del_agents.write_text(orig_del_text.replace(inline_orig, inline_strengthened).replace(rule_line, ''))
    init_git(del_target, 'baseline with deletion-only local rules')

    kept_del = subprocess.run([sys.executable, '-B', str(pkg / 'manage.py'), '--check-upgrade', str(del_target), '--since', 'HEAD'],
                              cwd=pkg, capture_output=True, text=True)
    expect(kept_del.returncode == 0 and 'nothing lost' in kept_del.stdout,
           '--check-upgrade should pass when deletion-only local rules stay deleted: ' + kept_del.stdout + kept_del.stderr)

    del_agents.write_text(orig_del_text.replace(rule_line, ''))
    reinstated_inline = subprocess.run([sys.executable, '-B', str(pkg / 'manage.py'), '--check-upgrade', str(del_target), '--since', 'HEAD'],
                                       cwd=pkg, capture_output=True, text=True)
    expect(reinstated_inline.returncode != 0 and 'local change(s) not found verbatim' in reinstated_inline.stdout,
           '--check-upgrade missed reinstated inline-deleted word ("uncommitted"): '
           + reinstated_inline.stdout + reinstated_inline.stderr)

    del_agents.write_text(orig_del_text.replace(inline_orig, inline_strengthened))
    reinstated_line = subprocess.run([sys.executable, '-B', str(pkg / 'manage.py'), '--check-upgrade', str(del_target), '--since', 'HEAD'],
                                     cwd=pkg, capture_output=True, text=True)
    expect(reinstated_line.returncode != 0 and 'local deletion reinstated' in reinstated_line.stdout,
           '--check-upgrade missed reinstated whole deleted line: ' + reinstated_line.stdout + reinstated_line.stderr)


def case_v3_to_v4_upgrade(tmp):
    v3_repo = tmp / 'v3-src'
    v3_repo.mkdir()
    archive = subprocess.run(['git', '-C', str(root), 'archive', '3.0.2'], capture_output=True)
    if archive.returncode != 0:
        problems.append('git archive 3.0.2 failed (tag 3.0.2 required): ' + archive.stderr.decode())
        return
    subprocess.run(['tar', '-x', '-C', str(v3_repo)], input=archive.stdout, check=True)
    target = tmp / 'v3-proj'
    target.mkdir()
    r = subprocess.run([sys.executable, '-B', str(v3_repo / 'check_package.py'), '--install', str(target), '--tier', 'internal'],
                       cwd=v3_repo, capture_output=True, text=True)
    expect(r.returncode == 0, '3.0.2 install failed: ' + r.stdout + r.stderr)
    sha_302 = subprocess.run(['git', '-C', str(root), 'rev-parse', '3.0.2'], capture_output=True, text=True, check=True).stdout.strip()
    rec = json.loads((target / 'PACKAGE_MANIFEST.json').read_text())
    rec['installed_from'] = {'repository': 'https://example.invalid/repo', 'commit': sha_302, 'dirty': False, 'date': '2026-11-06'}
    (target / 'PACKAGE_MANIFEST.json').write_text(json.dumps(rec, indent=2) + '\n')
    spec = target / 'docs/TESTING_SPEC.md'
    spec.write_text(spec.read_text() + '\n- Local project rule: always run chaos fuzzing.\n'
                    '- Owners may not deploy without verification.\n')
    (target / 'docs/OPEN_WORK.md').write_text('# Open work\n\n| ID | Status | Summary | Blocker |\n|---|---|---|---|\n| OW-7 | Open | Ship telemetry | — |\n')
    (target / 'package.json').write_text(json.dumps({'scripts': {'test': 'python3 check_package.py'}}, indent=2) + '\n')
    init_git(target, 'baseline 3.0.2')

    legacy_block = run_manage(root, '--install', str(target), '--tier', 'internal')
    expect(legacy_block.returncode != 0 and 'legacy PACKAGE_MANIFEST.json install' in (legacy_block.stdout + legacy_block.stderr)
           and not (target / '.guidance.json').exists(),
           '--install without --force must refuse legacy PACKAGE_MANIFEST.json layout: '
           + legacy_block.stdout + legacy_block.stderr)

    patch = tmp / 'v3-to-v4.patch'
    plan = run_manage(root, '--plan-upgrade', str(target), '--patch', str(patch))
    expect(plan.returncode == 0, 'v3->v4 --plan-upgrade failed: ' + plan.stdout + plan.stderr)
    out = plan.stdout
    expect('README.md' in plan_section(out, 'Replace') and 'README.md' not in plan_section(out, 'Remove'),
           'untouched v3 README.md must be replaced by stub, not removed:\n' + out)
    expect('docs/DOCUMENTATION.md' in plan_section(out, 'Remove'), 'untouched retired DOCUMENTATION.md should be in Remove:\n' + out)
    expect('PACKAGE_MANIFEST.json' in plan_section(out, 'Remove'), 'PACKAGE_MANIFEST.json should be in Remove:\n' + out)
    expect('check_package.py' in plan_section(out, 'Remove'), 'untouched check_package.py should be in Remove:\n' + out)
    expect('docs/TESTING_SPEC.md' in plan_section(out, 'Review'), 'modified retired TESTING_SPEC.md must go to Review:\n' + out)
    expect('scripts/verify.py' in plan_section(out, 'Add') and '.guidance.json' in plan_section(out, 'Add'),
           'scripts/verify.py and .guidance.json must be in Add:\n' + out)

    applied = subprocess.run(['git', 'apply', str(patch)], cwd=target, capture_output=True, text=True)
    expect(applied.returncode == 0, 'v3->v4 git apply failed: ' + applied.stderr)
    expect((target / '.guidance.json').is_file() and not (target / 'PACKAGE_MANIFEST.json').exists(), '.guidance.json did not replace PACKAGE_MANIFEST.json')
    expect((target / 'scripts/verify.py').is_file() and os.access(target / 'scripts/verify.py', os.X_OK)
           and not (target / 'check_package.py').exists(), 'scripts/verify.py did not replace check_package.py with +x')
    expect((target / 'README.md').is_file() and (target / 'README.md').read_text().startswith('# v3-proj\n'),
           'README.md stub missing after v3->v4 upgrade')
    expect('always run chaos fuzzing' in (target / 'docs/TESTING_SPEC.md').read_text(), 'edited TESTING_SPEC.md was lost by patch')
    # Complete review by folding the local rules into AGENTS.md and removing retired TESTING_SPEC.md.
    agents_file = target / 'AGENTS.md'
    agents_file.write_text(agents_file.read_text() + '\n- Local project rule: always run chaos fuzzing.\n'
                           '- Owners may not deploy without verification.\n')
    (target / 'docs/TESTING_SPEC.md').unlink()
    ok, cout = check(target)
    expect(ok, 'scripts/verify.py failed after v3->v4 review fold:\n' + cout)
    chk_pkg = run_manage(root, '--check-upgrade', str(target), '--since', 'HEAD')
    expect(chk_pkg.returncode != 0 and 'check_package.py was deleted but package.json still names it' in chk_pkg.stdout,
           '--check-upgrade missed broken check_package.py reference in package.json: ' + chk_pkg.stdout + chk_pkg.stderr)
    (target / 'package.json').write_text(json.dumps({'scripts': {'test': 'python3 scripts/verify.py'}}, indent=2) + '\n')
    chk = run_manage(root, '--check-upgrade', str(target), '--since', 'HEAD')
    expect(chk.returncode == 0 and 'nothing lost' in chk.stdout, 'v3->v4 --check-upgrade failed: ' + chk.stdout + chk.stderr)
    # Dropping a short prohibition ("not") or the folded local rule from AGENTS.md must fail --check-upgrade, and conflict markers must fail too.
    clean_agents = agents_file.read_text()
    agents_file.write_text(clean_agents.replace('may not deploy', 'may deploy'))
    chk_not = run_manage(root, '--check-upgrade', str(target), '--since', 'HEAD')
    expect(chk_not.returncode != 0 and 'local change(s) not found verbatim' in chk_not.stdout,
           'v3->v4 --check-upgrade missed dropped short prohibition ("not"): ' + chk_not.stdout + chk_not.stderr)
    agents_file.write_text(clean_agents.replace('\n- Local project rule: always run chaos fuzzing.\n', '\n'))
    chk_drop = run_manage(root, '--check-upgrade', str(target), '--since', 'HEAD')
    expect(chk_drop.returncode != 0 and 'local change(s) not found verbatim' in chk_drop.stdout,
           'v3->v4 --check-upgrade missed dropped folded local rule: ' + chk_drop.stdout + chk_drop.stderr)
    agents_file.write_text(clean_agents + '\n<<<<<<< HEAD\nleft\n=======\nright\n>>>>>>> branch\n')
    chk_conflict = run_manage(root, '--check-upgrade', str(target), '--since', 'HEAD')
    expect(chk_conflict.returncode != 0 and 'unresolved merge conflict markers' in chk_conflict.stdout,
           'v3->v4 --check-upgrade must fail on unresolved conflict markers: ' + chk_conflict.stdout + chk_conflict.stderr)
    agents_file.write_text(clean_agents)

    # Untouched 3.0.2 --tier enterprise PROJECT_PROFILE.md (with installer-inserted profile_rows) must replace cleanly.
    ent_target = tmp / 'v3-ent'
    ent_target.mkdir()
    r_ent = subprocess.run([sys.executable, '-B', str(v3_repo / 'check_package.py'), '--install', str(ent_target), '--tier', 'enterprise'],
                           cwd=v3_repo, capture_output=True, text=True)
    expect(r_ent.returncode == 0, '3.0.2 enterprise install failed: ' + r_ent.stdout + r_ent.stderr)
    ent_rec = json.loads((ent_target / 'PACKAGE_MANIFEST.json').read_text())
    ent_rec['installed_from'] = {'repository': 'https://example.invalid/repo', 'commit': sha_302, 'dirty': False, 'date': '2026-11-06'}
    (ent_target / 'PACKAGE_MANIFEST.json').write_text(json.dumps(ent_rec, indent=2) + '\n')
    init_git(ent_target, 'baseline 3.0.2 enterprise')
    ent_patch = tmp / 'v3-ent-to-v4.patch'
    ent_plan = run_manage(root, '--plan-upgrade', str(ent_target), '--patch', str(ent_patch))
    expect(ent_plan.returncode == 0, 'v3 enterprise -> v4 --plan-upgrade failed: ' + ent_plan.stdout + ent_plan.stderr)
    expect('PROJECT_PROFILE.md' in plan_section(ent_plan.stdout, 'Replace')
           and 'PROJECT_PROFILE.md' not in plan_section(ent_plan.stdout, 'Review'),
           'untouched v3 enterprise PROJECT_PROFILE.md must be replaced, not reviewed:\n' + ent_plan.stdout)
    ent_applied = subprocess.run(['git', 'apply', str(ent_patch)], cwd=ent_target, capture_output=True, text=True)
    expect(ent_applied.returncode == 0, 'v3 enterprise -> v4 git apply failed: ' + ent_applied.stderr)
    ent_sync = run_manage(root, '--sync', str(ent_target))
    expect(ent_sync.returncode == 0, 'v3 enterprise -> v4 --sync failed: ' + ent_sync.stdout + ent_sync.stderr)
    ok, eout = check(ent_target)
    expect(ok, 'scripts/verify.py failed after untouched v3 enterprise -> v4 upgrade:\n' + eout)
    ent_chk = run_manage(root, '--check-upgrade', str(ent_target), '--since', 'HEAD')
    expect(ent_chk.returncode == 0 and 'nothing lost' in ent_chk.stdout,
           'v3 enterprise -> v4 --check-upgrade failed: ' + ent_chk.stdout + ent_chk.stderr)

    # Filled v3 PROJECT_PROFILE.md linking to a retired doc warns during --plan-upgrade and fails --check-upgrade until updated.
    filled = tmp / 'v3-filled'
    filled.mkdir()
    r_fill = subprocess.run([sys.executable, '-B', str(v3_repo / 'check_package.py'), '--install', str(filled), '--tier', 'production'],
                            cwd=v3_repo, capture_output=True, text=True)
    expect(r_fill.returncode == 0, '3.0.2 production install failed: ' + r_fill.stdout + r_fill.stderr)
    fill_rec = json.loads((filled / 'PACKAGE_MANIFEST.json').read_text())
    fill_rec['installed_from'] = {'repository': 'https://example.invalid/repo', 'commit': sha_302, 'dirty': False, 'date': '2026-11-06'}
    (filled / 'PACKAGE_MANIFEST.json').write_text(json.dumps(fill_rec, indent=2) + '\n')
    fill_prof = filled / 'PROJECT_PROFILE.md'
    fill_prof.write_text(fill_prof.read_text() + '\nSee [Domain rules](docs/DOMAIN_RULES.md).\n')
    init_git(filled, 'filled 3.0.2 production')
    fill_patch = tmp / 'v3-filled-to-v4.patch'
    fill_plan = run_manage(root, '--plan-upgrade', str(filled), '--patch', str(fill_patch))
    expect(fill_plan.returncode == 0 and 'Note: PROJECT_PROFILE.md links to removed file(s):' in fill_plan.stdout
           and 'docs/DOMAIN_RULES.md' in fill_plan.stdout,
           '--plan-upgrade must warn when review/kept PROJECT_PROFILE.md links to removed docs/DOMAIN_RULES.md:\n' + fill_plan.stdout)
    fill_applied = subprocess.run(['git', 'apply', str(fill_patch)], cwd=filled, capture_output=True, text=True)
    expect(fill_applied.returncode == 0, 'v3 filled -> v4 git apply failed: ' + fill_applied.stderr)
    fill_chk_bad = run_manage(root, '--check-upgrade', str(filled), '--since', 'HEAD')
    expect(fill_chk_bad.returncode != 0
           and 'docs/DOMAIN_RULES.md was deleted but PROJECT_PROFILE.md still links to it' in fill_chk_bad.stdout,
           '--check-upgrade missed broken .md link to removed docs/DOMAIN_RULES.md:\n' + fill_chk_bad.stdout)

    # Resolving retired links in a kept/upgraded .md file restores clean --check-upgrade.
    readme_orig = (target / 'README.md').read_text()
    (target / 'README.md').write_text(readme_orig + '\nSee [Spec](docs/TESTING_SPEC.md).\n')
    chk_link_bad = run_manage(root, '--check-upgrade', str(target), '--since', 'HEAD')
    expect(chk_link_bad.returncode != 0
           and 'docs/TESTING_SPEC.md was deleted but README.md still links to it' in chk_link_bad.stdout,
           '--check-upgrade missed broken .md link in README.md:\n' + chk_link_bad.stdout)
    (target / 'README.md').write_text(readme_orig)
    chk_link_ok = run_manage(root, '--check-upgrade', str(target), '--since', 'HEAD')
    expect(chk_link_ok.returncode == 0 and 'nothing lost' in chk_link_ok.stdout,
           '--check-upgrade failed after removing broken link from README.md:\n' + chk_link_ok.stdout)

    # Merged AGENTS.md in 3.0.2 production upgrade must scan post-merge text for removed-file links.
    pm = tmp / 'v3-prod-merge'
    pm.mkdir()
    r_pm = subprocess.run([sys.executable, '-B', str(v3_repo / 'check_package.py'), '--install', str(pm), '--tier', 'production'],
                          cwd=v3_repo, capture_output=True, text=True)
    expect(r_pm.returncode == 0, '3.0.2 production merge install failed: ' + r_pm.stdout + r_pm.stderr)
    pm_rec = json.loads((pm / 'PACKAGE_MANIFEST.json').read_text())
    pm_rec['installed_from'] = {'repository': 'https://example.invalid/repo', 'commit': sha_302, 'dirty': False, 'date': '2026-11-06'}
    (pm / 'PACKAGE_MANIFEST.json').write_text(json.dumps(pm_rec, indent=2) + '\n')
    pm_agents = pm / 'AGENTS.md'
    pm_base_agents = pm_agents.read_text() + '\n## Local team section\nKeep handlers pure.\n'
    pm_agents.write_text(pm_base_agents)
    init_git(pm, 'baseline 3.0.2 production with AGENTS.md edit')
    pm_plan = run_manage(root, '--plan-upgrade', str(pm))
    expect(pm_plan.returncode == 0 and 'AGENTS.md' in plan_section(pm_plan.stdout, 'Merge')
           and 'Note: AGENTS.md links to removed file(s):' not in pm_plan.stdout,
           '--plan-upgrade must not warn on retired upstream AGENTS.md links replaced during clean merge:\n' + pm_plan.stdout)
    pm_agents.write_text(pm_base_agents + '\nSee [Domain rules](docs/DOMAIN_RULES.md).\n')
    pm_plan2 = run_manage(root, '--plan-upgrade', str(pm))
    expect(pm_plan2.returncode == 0
           and 'Note: AGENTS.md links to removed file(s): docs/DOMAIN_RULES.md' in pm_plan2.stdout,
           '--plan-upgrade must warn when local merged AGENTS.md section links to a removed file:\n' + pm_plan2.stdout)

    # Quoted UTF-8 filenames (café.md) must not escape --check-upgrade open-item and deployed-revision checks.
    uni = tmp / 'upg-unicode'
    uni.mkdir()
    install(uni, '--tier', 'internal')
    cafe = uni / 'café.md'
    cafe.write_text('# Notes\n\n| ID | Status | Summary | Blocker |\n|---|---|---|---|\n| OW-73 | Open | Check quotes | — |\n\nDeployed revision `abc1234`.\n')
    init_git(uni, 'baseline with café.md')
    cafe.write_text('# Notes\n')
    chk_uni = run_manage(root, '--check-upgrade', str(uni), '--since', 'HEAD')
    expect(chk_uni.returncode != 0 and 'OW-73' in chk_uni.stdout and 'abc1234' in chk_uni.stdout,
           '--check-upgrade missed removed items in quoted UTF-8 filename café.md: '
           + chk_uni.stdout + chk_uni.stderr)


def case_v2_to_v4_upgrade(tmp):
    v2_repo = tmp / 'v2-src'
    v2_repo.mkdir()
    archive = subprocess.run(['git', '-C', str(root), 'archive', '2.0'], capture_output=True)
    if archive.returncode != 0:
        problems.append('git archive 2.0 failed (tag 2.0 required): ' + archive.stderr.decode())
        return
    subprocess.run(['tar', '-x', '-C', str(v2_repo)], input=archive.stdout, check=True)
    target = tmp / 'v2-proj'
    target.mkdir()
    r = subprocess.run([sys.executable, '-B', str(v2_repo / 'check_package.py'), '--install', str(target)],
                       cwd=v2_repo, capture_output=True, text=True)
    expect(r.returncode == 0, '2.0 install failed: ' + r.stdout + r.stderr)
    sha_20 = subprocess.run(['git', '-C', str(root), 'rev-parse', '2.0'], capture_output=True, text=True, check=True).stdout.strip()
    rec = json.loads((target / 'PACKAGE_MANIFEST.json').read_text())
    rec['installed_from'] = {'repository': 'https://example.invalid/repo', 'commit': sha_20, 'dirty': False, 'date': '2026-10-29'}
    (target / 'PACKAGE_MANIFEST.json').write_text(json.dumps(rec, indent=2) + '\n')
    (target / 'README.md').write_text('# v2 custom app\n')
    spec = target / 'docs/TESTING_SPEC.md'
    spec.write_text(spec.read_text() + '\n- Local v2 rule: keep WAL checkpoints small.\n')
    (target / 'docs/OPEN_WORK.md').write_text('# Open work\n\n| ID | Status | Summary | Blocker |\n|---|---|---|---|\n| OW-9 | Open | Keep audit trail | — |\n')
    init_git(target, 'baseline 2.0')

    patch = tmp / 'v2-to-v4.patch'
    plan = run_manage(root, '--plan-upgrade', str(target), '--patch', str(patch))
    expect(plan.returncode == 0, 'v2->v4 --plan-upgrade failed: ' + plan.stdout + plan.stderr)
    out = plan.stdout
    expect('AGENTS.md' in plan_section(out, 'Replace'), 'v2->v4 must keep and replace AGENTS.md:\n' + out)
    expect('README.md' in plan_section(out, 'Review') and 'README.md' not in plan_section(out, 'Remove'),
           'modified v2 README.md must go to Review, never Remove:\n' + out)
    expect('scripts/verify.py' in plan_section(out, 'Add') and '.guidance.json' in plan_section(out, 'Add'),
           'v2->v4 must add scripts/verify.py and .guidance.json:\n' + out)

    applied = subprocess.run(['git', 'apply', str(patch)], cwd=target, capture_output=True, text=True)
    expect(applied.returncode == 0, 'v2->v4 git apply failed: ' + applied.stderr)
    mods = json.loads((target / '.guidance.json').read_text())['installed']['modules']
    expect('core' in mods and 'release' in mods and 'enterprise' not in mods and 'embedded' not in mods
           and not (target / 'profiles/EMBEDDED_FIRMWARE.md').exists(),
           f'v2->v4 modules unexpected: {mods}')
    expect('# v2 custom app' in (target / 'README.md').read_text(), 'v2->v4 lost customized README.md')
    agents_file = target / 'AGENTS.md'
    agents_file.write_text(agents_file.read_text() + '\n- Local v2 rule: keep WAL checkpoints small.\n')
    (target / 'docs/TESTING_SPEC.md').unlink()
    ok, cout = check(target)
    expect(ok, 'scripts/verify.py failed after v2->v4 review fold:\n' + cout)
    chk = run_manage(root, '--check-upgrade', str(target), '--since', 'HEAD')
    expect(chk.returncode == 0 and 'nothing lost' in chk.stdout, 'v2->v4 --check-upgrade failed: ' + chk.stdout + chk.stderr)


def case_reinstall_dry_run_and_refresh(tmp):
    target = tmp / 'reinstall'
    target.mkdir()
    install(target, '--tier', 'prototype')
    agents = target / 'AGENTS.md'
    agents.write_text(agents.read_text() + '\n## Custom team rule\nKeep handlers pure.\n')

    # Customize one guardrail file; leave the remaining guardrails, AGENTS.md, PROJECT_PROFILE.md, and .guidance.json unmodified.
    claude_cfg = target / '.claude/settings.json'
    custom_claude = claude_cfg.read_text() + '\n'
    claude_cfg.write_text(custom_claude)
    before_guidance = (target / '.guidance.json').read_text()
    before_agents = agents.read_text()
    before_profile = (target / 'PROJECT_PROFILE.md').read_text()
    before_codex = (target / '.codex/rules/guidance.rules').read_text()

    dry = run_manage(root, '--install', str(target), '--tier', 'enterprise', '--dry-run')
    expect(dry.returncode == 0 and 'Nothing was written' in dry.stdout, '--dry-run upgrade failed: ' + dry.stdout + dry.stderr)
    expect((target / '.guidance.json').read_text() == before_guidance and agents.read_text() == before_agents
           and (target / 'PROJECT_PROFILE.md').read_text() == before_profile
           and (target / '.codex/rules/guidance.rules').read_text() == before_codex
           and not (target / 'docs/ENTERPRISE.md').exists(), '--dry-run modified project files')

    dry_refresh = plan_section(dry.stdout, 'Would refresh')
    dry_copy = plan_section(dry.stdout, 'Would copy')
    for path in ('AGENTS.md', 'PROJECT_PROFILE.md', '.guidance.json', '.codex/rules/guidance.rules', '.github/hooks/guidance_guardrail.py'):
        expect(path in dry_refresh, f'--dry-run should list {path} under Would refresh:\n{dry.stdout}')
    expect('.claude/settings.json' not in dry_refresh, f'--dry-run should keep customized .claude/settings.json skipped:\n{dry.stdout}')
    expect('docs/ENTERPRISE.md' in dry_copy, f'--dry-run should list docs/ENTERPRISE.md under Would copy:\n{dry.stdout}')

    live = install(target, '--tier', 'enterprise')
    live_refresh = plan_section(live.stdout, 'Refreshed')
    live_skipped = plan_section(live.stdout, 'Skipped existing files')
    for path in ('AGENTS.md', 'PROJECT_PROFILE.md', '.guidance.json', '.codex/rules/guidance.rules', '.github/hooks/guidance_guardrail.py'):
        expect(path in live_refresh and path not in live_skipped,
               f'reinstall should report {path} under Refreshed rather than Skipped:\n{live.stdout}')
    expect('.claude/settings.json' in live_skipped and claude_cfg.read_text() == custom_claude,
           f'reinstall should skip and preserve customized .claude/settings.json:\n{live.stdout}')
    expect('## Custom team rule\nKeep handlers pure.' in agents.read_text()
           and 'docs/ENTERPRISE' in agents.read_text(), 'reinstall dropped custom section or failed to refresh AGENTS.md table')
    expect('## Release qualification profile' in (target / 'PROJECT_PROFILE.md').read_text()
           and '| Dependency audit |' in (target / 'PROJECT_PROFILE.md').read_text(),
           'reinstall failed to refresh PROJECT_PROFILE.md')

    # Reinstalling with unchanged tier/modules/tools refreshes .guidance.json agents_blocks when AGENTS.md routing updates.
    pkg = tmp / 'pkg-reinstall'
    shutil.copytree(root, pkg, ignore=shutil.ignore_patterns('.git', '__pycache__'))
    same_tier = tmp / 'same-tier'
    same_tier.mkdir()
    r0 = subprocess.run([sys.executable, '-B', str(pkg / 'manage.py'), '--install', str(same_tier), '--tier', 'prototype'],
                        cwd=pkg, capture_output=True, text=True)
    expect(r0.returncode == 0, 'scratch prototype install failed: ' + r0.stdout + r0.stderr)
    before_meta = json.loads((same_tier / '.guidance.json').read_text())
    before_meta['installed_from'] = {'repository': 'https://example.invalid/repo.git', 'commit': 'deadbeef', 'dirty': False, 'date': '2026-11-22'}
    (same_tier / '.guidance.json').write_text(json.dumps(before_meta, indent=2) + '\n')
    pkg_manifest = json.loads((pkg / 'PACKAGE_MANIFEST.json').read_text())
    pkg_manifest['agents_tables']['routing'].append({'module': 'core', 'row': '| Extra rule | a | b |'})
    (pkg / 'PACKAGE_MANIFEST.json').write_text(json.dumps(pkg_manifest, indent=2) + '\n')

    same_dry = subprocess.run([sys.executable, '-B', str(pkg / 'manage.py'), '--install', str(same_tier), '--tier', 'prototype', '--dry-run'],
                              cwd=pkg, capture_output=True, text=True)
    expect(same_dry.returncode == 0 and 'Nothing was written' in same_dry.stdout,
           'same-tier --dry-run failed: ' + same_dry.stdout + same_dry.stderr)
    same_dry_refresh = plan_section(same_dry.stdout, 'Would refresh')
    expect('AGENTS.md' in same_dry_refresh and '.guidance.json' in same_dry_refresh,
           'same-tier --dry-run should list AGENTS.md and .guidance.json under Would refresh:\n' + same_dry.stdout)
    expect(json.loads((same_tier / '.guidance.json').read_text()) == before_meta, 'same-tier --dry-run modified .guidance.json')

    same_live = subprocess.run([sys.executable, '-B', str(pkg / 'manage.py'), '--install', str(same_tier), '--tier', 'prototype'],
                               cwd=pkg, capture_output=True, text=True)
    expect(same_live.returncode == 0, 'same-tier live reinstall failed: ' + same_live.stdout + same_live.stderr)
    same_live_refresh = plan_section(same_live.stdout, 'Refreshed')
    expect('AGENTS.md' in same_live_refresh and '.guidance.json' in same_live_refresh,
           'same-tier reinstall should list AGENTS.md and .guidance.json under Refreshed:\n' + same_live.stdout)
    after_meta = json.loads((same_tier / '.guidance.json').read_text())
    expect(after_meta['installed_from'] == before_meta['installed_from'],
           'same-tier reinstall overwrote installed_from provenance')
    ok, out = check(same_tier)
    expect(ok, 'scripts/verify.py failed after same-tier AGENTS.md refresh: ' + out)

    # Re-running --install from a different checkout commit must refuse before mixing files and hashes.
    cross = tmp / 'cross-commit'
    cross.mkdir()
    install(cross, '--tier', 'prototype')
    cross_meta = json.loads((cross / '.guidance.json').read_text())
    cross_meta['installed_from']['commit'] = '0000000000000000000000000000000000000000'
    (cross / '.guidance.json').write_text(json.dumps(cross_meta, indent=2) + '\n')
    r_cross = run_manage(root, '--install', str(cross), '--features', 'ui')
    expect(r_cross.returncode != 0 and '--plan-upgrade' in (r_cross.stdout + r_cross.stderr)
           and '--force' not in (r_cross.stdout + r_cross.stderr)
           and not (cross / 'docs/UI.md').exists(),
           'cross-commit --install must refuse and point only to --plan-upgrade: ' + r_cross.stdout + r_cross.stderr)

    # Reinstalling with a lower tier refuses cleanly without overwriting installed tier metadata; broken .guidance.json exits without traceback.
    r_down = run_manage(root, '--install', str(target), '--tier', 'prototype')
    expect(r_down.returncode != 0 and "cannot downgrade to 'prototype'" in (r_down.stdout + r_down.stderr)
           and json.loads((target / '.guidance.json').read_text())['installed']['tier'] == 'enterprise',
           'tier downgrade via --install must be refused without altering .guidance.json: ' + r_down.stdout + r_down.stderr)

    broken = tmp / 'broken-guidance-json'
    broken.mkdir()
    install(broken, '--tier', 'prototype')
    (broken / '.guidance.json').write_text('{broken\n')
    for cmd_args in (('--install', str(broken), '--tier', 'prototype'), ('--plan-upgrade', str(broken)), ('--sync', str(broken))):
        r_brk = run_manage(root, *cmd_args)
        msg_brk = r_brk.stdout + r_brk.stderr
        expect(r_brk.returncode != 0 and 'is not valid JSON' in msg_brk and 'Traceback' not in msg_brk,
               f'{cmd_args[0]} must report invalid .guidance.json without traceback: ' + msg_brk)


NOTES_INTRO = ('How this project works: its commands, how to use git here, what is in and out of scope, and what is still '
               'undecided. Follow these when you change the code.')
NOTES_LINES = (  # (section, label, profile key): the nine lines of the notes tier's AGENTS.md, in order
    ('Project', 'Purpose and users', 'PROJECT_NAME_AND_PURPOSE'),
    ('Project', 'Scope, exclusions and open decisions', 'SCOPE'),
    ('Project', 'Languages, frameworks and storage', 'TECHNOLOGY_STACK'),
    ('Commands', 'Install dependencies', 'INSTALL_COMMAND'),
    ('Commands', 'Run locally', 'RUN_COMMAND'),
    ('Commands', 'Tests', 'TEST_COMMAND'),
    ('Git and review', 'Agent commits', 'AGENT_MAY_COMMIT'),
    ('Git and review', 'Branches', 'BRANCH_POLICY'),
    ('Git and review', 'Pushing, pull requests and merging', 'AGENT_REMOTE_POLICY'),
)
NOTES_ONLY_FILES = ['.guidance.json', 'AGENTS.md', 'CLAUDE.md']
NOTES_ABSENT = ['PROJECT_PROFILE.md', 'README.md', 'scripts', 'docs', '.claude', '.codex', '.github', '.agents', 'DESIGN_DOC.md']
# What the harness's notes arm rendered for these values before the renderer moved into manage.py (captured from that code).
PINNED_NOTES_VALUES = {
    'PROJECT_NAME_AND_PURPOSE': 'Ledger: a small invoicing tool for our team',
    'OWNER': 'Dana Whitfield',
    'PRIMARY_JOURNEYS': 'Create an invoice; mark it paid',
    'SCOPE': 'Invoices only; payments are out of scope. Open: tax rounding',
    'TECHNOLOGY_STACK': 'Python 3.12, SQLite',
    'REPOSITORY_LAYOUT': 'src/ and tests/',
    'SUPPORTED_ENVIRONMENTS': 'Linux and macOS',
    'DATA_AND_TRUST_BOUNDARIES': 'Local files only',
    'PROJECT_TIER': 'prototype',
    'ADOPTED_PROFILES': 'none',
    'EXCLUDED_GUIDES_OR_NONE': 'None',
    'INSTALL_COMMAND': 'pip install -e .',
    'RUN_COMMAND': 'python -m ledger',
    'FORMAT_COMMAND': 'ruff format',
    'STATIC_AND_CONCURRENCY_COMMANDS': 'ruff check',
    'BUILD_COMMAND': 'Not applicable: no build step',
    'TEST_COMMAND': 'python -m unittest',
    'UI_TEST_COMMANDS_OR_JUSTIFIED_EXCLUSION': 'Not applicable: no UI',
    'RECOVERY_TEST_COMMANDS': 'sh scripts/restore-check.sh',
    'QUALIFICATION_COMMANDS': '   ',
    'VERIFIER_COMMAND': 'make check',
    'DEV_ENVIRONMENT': 'Local shell',
    'TEST_ENVIRONMENT': 'CI container',
    'BUILD_ENVIRONMENT': 'Not applicable: no build step',
    'BROWSER_MATRIX': 'Not applicable',
    'VERIFIER_ENVIRONMENT': 'CI container',
    'AGENT_MAY_COMMIT': 'When asked',
    'BRANCH_POLICY': 'Feature branches; never on main',
    'COMMIT_CONVENTION': 'Conventional Commits',
    'AGENT_REMOTE_POLICY': 'Never; the owner pushes',
    'DEPLOYMENT_BOUNDARIES': 'Staging only',
    'ACCESSIBILITY_TARGET': 'WCAG 2.2 AA',
    'PERFORMANCE_BUDGETS': '200 ms p95',
    'QUALIFICATION_PROTOCOL': '10k invoices, 5 users',
    'RECOVERY_POLICY': 'RPO 1 day, keep 30 days',
    'OPERATIONS_POLICY': 'Review monthly',
    'TICKET_ID_PATTERN': 'LED-123',
    'TRACKER_LOCATION': 'docs/OPEN_WORK.md',
    'PRODUCT_OWNER': 'Dana Whitfield',
    'APPROVERS': 'Two maintainers',
    'RELEASE_MANAGER': 'Sam Ortiz',
    'SBOM_FORMAT': 'CycloneDX',
    'CODEOWNERS_AND_BRANCH_PROTECTION': 'CODEOWNERS; main is protected',
    'RETENTION_DAYS': '90',
}
PINNED_NOTES_BODY = '''## Project

- Purpose and users: Ledger: a small invoicing tool for our team
- Owner and decision authority: Dana Whitfield
- Main user journeys: Create an invoice; mark it paid
- Scope, exclusions and open decisions: Invoices only; payments are out of scope. Open: tax rounding
- Languages, frameworks and storage: Python 3.12, SQLite
- Repository layout: src/ and tests/
- Supported platforms: Linux and macOS
- Data and trust boundaries: Local files only

## Commands

- Install dependencies: pip install -e . (environment: Local shell)
- Run locally: python -m ledger (environment: Local shell)
- Format: ruff format (environment: Local shell)
- Lint and static checks: ruff check (environment: CI container)
- Build: Not applicable: no build step
- Tests: python -m unittest (environment: CI container)
- Browser and UI tests: Not applicable: no UI
- Migration and recovery tests: sh scripts/restore-check.sh
- Aggregate check: make check (environment: CI container)

## Git and review

- Agent commits: When asked
- Branches: Feature branches; never on main
- Commit messages: Conventional Commits
- Pushing, pull requests and merging: Never; the owner pushes

## Deployment and operations

- Environments and who may deploy: Staging only
- Accessibility target: WCAG 2.2 AA
- Performance and capacity budgets: 200 ms p95
- Qualification protocol: 10k invoices, 5 users
- Recovery objectives and retention: RPO 1 day, keep 30 days
- Evidence retention and review cadence: Review monthly

## Tickets and roles

- Ticket ID pattern: LED-123
- Tracker for tickets, open work and decisions: docs/OPEN_WORK.md
- Product owner: Dana Whitfield
- Approvers: Two maintainers
- Release manager: Sam Ortiz
- Software bill of materials format: CycloneDX
- Code owners and branch protection: CODEOWNERS; main is protected

## Other notes

- Retention days: 90
'''
PINNED_NOTES_TEXT = '# Project notes\n\n' + NOTES_INTRO + '\n\n' + PINNED_NOTES_BODY
PINNED_NOTES_CASES = (  # (values, text or None, the package-only keys left out)
    (PINNED_NOTES_VALUES, PINNED_NOTES_TEXT, ['ADOPTED_PROFILES', 'EXCLUDED_GUIDES_OR_NONE', 'PROJECT_TIER']),
    ({'RETENTION_DAYS': '90', 'PROJECT_TIER': 'x', 'TEST_COMMAND': 'make test', 'TEST_ENVIRONMENT': 'CI'},
     '# Project notes\n\n' + NOTES_INTRO + '\n\n## Commands\n\n- Tests: make test (environment: CI)\n\n## Other notes\n\n- Retention days: 90\n',
     ['PROJECT_TIER']),
    ({'DEV_ENVIRONMENT': 'Local shell'},
     '# Project notes\n\n' + NOTES_INTRO + '\n\n## Commands\n\n- Dev environment: Local shell\n', []),
    ({'PROJECT_TIER': 'x', 'OWNER': '  '}, None, ['PROJECT_TIER']),
    ({}, None, []),
)
_MANAGE_NAMES = {}


def manage_names():
    """manage.py's own top-level names, loaded once the way case_maintainer_role_rendering loads its renderer."""
    if not _MANAGE_NAMES:
        _MANAGE_NAMES.update(runpy.run_path(str(root / 'manage.py')))
    return _MANAGE_NAMES


def profile_placeholder(key):
    """The placeholder PROJECT_PROFILE.md marks key with, found in the template itself."""
    found = re.search(r'\{\{' + re.escape(key) + r'(?::[^}]*)?\}\}', (root / 'PROJECT_PROFILE.md').read_text())
    return found.group(0) if found else None


def literal_notes(values):
    """The notes file written out by hand from the nine lines, in the format the harness's notes arm renders."""
    out, section = ['# Project notes', '', NOTES_INTRO], None
    for title, label, key in NOTES_LINES:
        if title != section:
            out += ['', f'## {title}', '']
            section = title
        out.append(f'- {label}: {values[key]}')
    return '\n'.join(out) + '\n'


def tree_bytes(target):
    return {p.relative_to(target).as_posix(): p.read_bytes() for p in sorted(target.rglob('*'))
            if p.is_file() and '.git' not in p.relative_to(target).parts}


def fill_notes(target, values, extra=''):
    notes = target / 'AGENTS.md'
    text = notes.read_text()
    for key, value in values.items():
        text = text.replace(profile_placeholder(key), value)
    notes.write_text(text + extra)


def case_notes_tier_files(tmp):
    expect(list(manifest['tiers'])[:2] == ['notes', 'prototype'] and manifest['tiers']['notes'] == ['notes']
           and 'notes' in manifest['modules'] and not any(e.get('module') == 'notes' for e in manifest['files']),
           'the manifest must declare the notes tier first, as one module that has no packaged files')
    target = tmp / 'notes-files'
    target.mkdir()
    out = install(target, '--tier', 'notes').stdout
    got = sorted(p.relative_to(target).as_posix() for p in target.rglob('*') if p.is_file())
    expect(got == NOTES_ONLY_FILES, f'notes tier wrote {got}, expected exactly {NOTES_ONLY_FILES}')
    expect(not any((target / p).exists() for p in NOTES_ABSENT), 'notes tier wrote package files: ' + ', '.join(
        p for p in NOTES_ABSENT if (target / p).exists()))
    notes = (target / 'AGENTS.md').read_text()
    placeholders = {key: profile_placeholder(key) for _, _, key in NOTES_LINES}
    expect(all(placeholders.values()), 'a notes key has no placeholder in PROJECT_PROFILE.md: ' + str(placeholders))
    # One format: the tier's file is the harness renderer's output for the nine placeholders, and is also what the
    # format's written definition (title, intro, headings, "- Label: value" lines) gives by hand.
    rendered, dropped = manage_names()['render_notes'](placeholders)
    expect(notes == rendered and dropped == [], 'the notes tier file differs from render_notes applied to its placeholders')
    expect(notes == literal_notes(placeholders), 'the notes tier file differs from the notes arm\'s written format:\n' + notes)
    expect(re.findall(r'^- (.+?): ', notes, re.M) == [label for _, label, _ in NOTES_LINES]
           and re.findall(r'^## (.+)$', notes, re.M) == ['Project', 'Commands', 'Git and review']
           and notes.startswith('# Project notes\n\n' + NOTES_INTRO + '\n\n'), 'notes tier lines, sections or order drifted')
    expect(len(re.findall(r'\{\{[^}]+\}\}', notes)) == 9 and '9 placeholders' in out, 'notes tier must hold nine placeholders: ' + out)
    expect((target / 'CLAUDE.md').read_text() == '@AGENTS.md\n', 'notes tier CLAUDE.md must hold only the @AGENTS.md import')
    rec = json.loads((target / '.guidance.json').read_text())
    expect(rec['installed'] == {'tier': 'notes', 'features': [], 'modules': ['notes'], 'tools': ['antigravity', 'claude', 'codex', 'copilot']}
           and [f['path'] for f in rec['files']] == ['AGENTS.md', 'CLAUDE.md'] and rec['agents_blocks'] == {}
           and rec['guardrail_checks'] == [] and rec['module_files'] == {'notes': ['AGENTS.md', 'CLAUDE.md']}
           and 'scripts/verify.py' in rec['uninstalled'], f'notes tier install record is wrong: {rec}')
    dry = tmp / 'notes-dry'
    dry.mkdir()
    r = run_manage(root, '--install', str(dry), '--tier', 'notes', '--dry-run')
    expect(r.returncode == 0 and 'Nothing was written' in r.stdout and 'AGENTS.md' in r.stdout and not list(dry.iterdir()),
           'notes --dry-run must list the files and write none: ' + r.stdout + r.stderr)
    every = tmp / 'notes-all'
    every.mkdir()
    install(every, '--all')
    expect('notes' not in json.loads((every / '.guidance.json').read_text())['installed']['modules'],
           '--all (the 2.x set) must not include the notes module')


def case_notes_tier_listing(tmp):
    empty = tmp / 'notes-listing'
    empty.mkdir()
    r = run_manage(root, '--install', str(empty))
    chooser = (r.stdout + r.stderr).splitlines()
    tiers = [l.split()[0] for l in chooser if l.startswith('  ')]
    expect(r.returncode != 0 and tiers == ['notes', 'prototype', 'internal', 'production', 'enterprise'],
           'the tier chooser must list notes first, then the existing tiers in order: ' + r.stdout + r.stderr)
    expect('  notes       project facts only: commands, git policy, scope and open decisions' in chooser,
           'the tier chooser needs the one-line audience for notes: ' + r.stdout + r.stderr)
    expect('  prototype   core: small tools and experiments' in chooser
           and '  internal    + design, operations: trusted users, data that matters' in chooser,
           'adding the notes tier changed how the other tiers are listed: ' + r.stdout + r.stderr)
    expect(not list(empty.iterdir()), 'the tier chooser installed files')
    helped = run_manage(root, '--help')
    expect('{notes,prototype,internal,production,enterprise}' in helped.stdout, '--tier choices must list notes first: ' + helped.stdout[:600])
    bad = run_manage(root, '--install', str(empty), '--tier', 'nope')
    expect(bad.returncode != 0 and 'invalid choice' in bad.stderr, 'an unknown tier must be rejected: ' + bad.stderr)
    both = run_manage(root, '--install', str(empty), '--tier', 'notes', '--all')
    expect(both.returncode != 0 and not list(empty.iterdir()), '--all with --tier notes must be rejected')
    feat = run_manage(root, '--install', str(empty), '--tier', 'notes', '--features', 'ui')
    expect(feat.returncode != 0 and 'takes no features' in feat.stdout + feat.stderr and not list(empty.iterdir()),
           'the notes tier must refuse features: ' + feat.stdout + feat.stderr)


def case_notes_tier_tools(tmp):
    target = tmp / 'notes-tools'
    target.mkdir()
    install(target, '--tier', 'notes', '--tools', 'codex')
    got = sorted(p.name for p in target.iterdir())
    expect(got == ['.guidance.json', 'AGENTS.md'], f'--tools codex must leave out the Claude Code pointer, got {got}')
    expect(json.loads((target / '.guidance.json').read_text())['installed']['tools'] == ['codex'], 'notes record lost --tools')
    fill_notes(target, {'PROJECT_NAME_AND_PURPOSE': 'Ledger'})
    filled = (target / 'AGENTS.md').read_bytes()
    install(target, '--tier', 'notes', '--tools', 'claude')
    expect((target / 'CLAUDE.md').read_text() == '@AGENTS.md\n' and (target / 'AGENTS.md').read_bytes() == filled,
           'adding a tool must write its pointer and keep the filled notes')
    expect(json.loads((target / '.guidance.json').read_text())['installed']['tools'] == ['claude', 'codex'],
           'adding a tool must record it: ' + (target / '.guidance.json').read_text())
    bogus = tmp / 'notes-bogus-tool'
    bogus.mkdir()
    r = run_manage(root, '--install', str(bogus), '--tier', 'notes', '--tools', 'bogus')
    expect(r.returncode != 0 and 'Unknown tool' in r.stdout + r.stderr and not list(bogus.iterdir()), 'an unknown tool must be refused')
    only = tmp / 'notes-claude'
    only.mkdir()
    install(only, '--tier', 'notes', '--tools', 'claude')
    expect(sorted(p.name for p in only.iterdir()) == NOTES_ONLY_FILES, '--tools claude must write the notes and the pointer')


def case_notes_tier_reinstall(tmp):
    target = tmp / 'notes-again'
    target.mkdir()
    install(target, '--tier', 'notes')
    fill_notes(target, {'PROJECT_NAME_AND_PURPOSE': 'Ledger: invoices', 'TEST_COMMAND': 'make test'})
    before = tree_bytes(target)
    r = install(target, '--tier', 'notes')
    expect(tree_bytes(target) == before, 're-running --install --tier notes changed a filled-in file')
    expect('Skipped existing files:' in r.stdout and 'AGENTS.md' in plan_section(r.stdout, 'Skipped existing files'),
           're-running the notes install must report the skipped files: ' + r.stdout)
    dry = run_manage(root, '--install', str(target), '--tier', 'notes', '--dry-run')
    expect(dry.returncode == 0 and tree_bytes(target) == before and 'Nothing was written' in dry.stdout,
           'notes --dry-run over an install changed files: ' + dry.stdout + dry.stderr)
    install(target)  # no tier: a notes install is re-run as a notes install, never reaching the tier chooser
    expect(tree_bytes(target) == before, '--install without a tier changed a notes install')
    # Another checkout's commit has no package files to mix with, so it must not block the notes tier or its upgrade.
    record = json.loads((target / '.guidance.json').read_text())
    record['installed_from']['commit'] = '0' * 40
    (target / '.guidance.json').write_text(json.dumps(record, indent=2) + '\n')
    expect(run_manage(root, '--install', str(target), '--tier', 'notes').returncode == 0,
           'a notes install from another commit must not block re-running it')
    forced = run_manage(root, '--install', str(target), '--tier', 'notes', '--force')
    expect(forced.returncode == 0 and (target / 'AGENTS.md').read_text() == literal_notes({k: profile_placeholder(k) for _, _, k in NOTES_LINES}),
           '--force must rewrite the notes template: ' + forced.stdout + forced.stderr)
    # An AGENTS.md or CLAUDE.md the project already had is never overwritten, and the advice says what to do.
    own = tmp / 'notes-own-files'
    own.mkdir()
    (own / 'AGENTS.md').write_text('# Our rules\nBe kind.\n')
    (own / 'CLAUDE.md').write_text('Project instructions for Claude.\n')
    r = install(own, '--tier', 'notes')
    expect((own / 'AGENTS.md').read_text() == '# Our rules\nBe kind.\n' and (own / 'CLAUDE.md').read_text() == 'Project instructions for Claude.\n',
           'the notes tier overwrote a project\'s own AGENTS.md or CLAUDE.md')
    expect('AGENTS.md already exists and was not written' in r.stdout and 'without an @AGENTS.md import' in r.stdout,
           'the notes tier must tell the project about the files it left alone: ' + r.stdout)


NOTES_OUTPUTS = []
NOTES_FILLED = {
    'PROJECT_NAME_AND_PURPOSE': 'Ledger: a small invoicing tool',
    'RUN_COMMAND': 'make run --port 8080\n  (environment: Local shell)',  # an environment on a continuation line
    'TEST_COMMAND': 'python3 -m unittest (environment: CI container)',
    'AGENT_REMOTE_POLICY': 'Never; the owner pushes | reviews',
}
# What a project writes into a notes file that no parser of ours could keep apart from the template's own lines: a field
# whose value is a placeholder, a heading with nothing under it, a four-space-indented "## Project" in an example, a
# fenced example that holds a line of the template, a field the table calls by another name, and a link.
NOTES_PROJECT_EXTRA = '''- Build environment: Local shell
- Deploy window: Fridays only
- Custom version: {{CUSTOM_VERSION}}

## Our rule

Always run `make lint` before a commit. See [the spec](SPEC.md) first.

Our contributing guide shows the format like this:

    ## Project

    - Purpose and users: what the team builds

```text
- Tests: production
```

## Nothing yet
'''
OWN_AGENTS = '''# Our rules

Be kind. Run `make lint` first.

<!-- generated: routing; rows in PACKAGE_MANIFEST.json -->
| When the change touches… | Read before | Update after |
|---|---|---|
| Our own rule | keep this local line | between the markers |
<!-- end generated: routing -->
'''
_FRESH = {}


def said(result):
    """Remember what a notes command printed, so that one case can check that none of it promises a carry."""
    NOTES_OUTPUTS.append(result.stdout + result.stderr)
    return result


def tree_entries(target):
    """Every file and folder of target except .git, with the bytes of each file: what "nothing was written" compares."""
    return {p.relative_to(target).as_posix(): (p.read_bytes() if p.is_file() else None) for p in sorted(target.rglob('*'))
            if '.git' not in p.relative_to(target).parts}


def notes_project(tmp, name, values, extra='', tools=()):
    """A committed project with a filled-in notes install: the state an upgrade starts from."""
    target = tmp / name
    target.mkdir()
    install(target, '--tier', 'notes', *tools)
    fill_notes(target, values, extra)
    (target / 'SPEC.md').write_text('# Spec\n')
    init_git(target, 'notes')
    return target


def fresh_file(tmp, path, *args):
    """The bytes of a file as a fresh install with args writes it, which is what an upgrade to the same tier must give."""
    if args not in _FRESH:
        _FRESH[args] = tmp / ('fresh-' + '-'.join(a.strip('-') for a in args))
        _FRESH[args].mkdir()
        install(_FRESH[args], *args)
    return (_FRESH[args] / path).read_bytes()


def check_since(target, since='HEAD'):
    return said(run_manage(root, '--check-upgrade', str(target), '--since', since))


def case_notes_upgrade_moves_the_file(tmp):
    """A package tier moves the notes file whole to NOTES.md and installs its own AGENTS.md: nothing in the notes is read,
    so nothing can be dropped, whatever the notes hold."""
    target = notes_project(tmp, 'notes-move', NOTES_FILLED, NOTES_PROJECT_EXTRA)
    notes = (target / 'AGENTS.md').read_bytes()
    expect(b'    ## Project' in notes and b'- Tests: production' in notes and b'(environment: Local shell)' in notes,
           'the notes file of this case lost one of its hard lines')
    before = tree_entries(target)

    dry = said(run_manage(root, '--install', str(target), '--tier', 'prototype', '--dry-run'))
    expect(dry.returncode == 0 and tree_entries(target) == before and 'Nothing was written' in dry.stdout
           and 'Would move AGENTS.md to NOTES.md' in dry.stdout, '--dry-run of the notes upgrade must say what it would move and write nothing: '
           + dry.stdout + dry.stderr)

    out = said(install(target, '--tier', 'prototype')).stdout
    expect((target / 'NOTES.md').read_bytes() == notes, 'NOTES.md must be byte for byte the notes AGENTS.md the upgrade replaced')
    expect((target / 'AGENTS.md').read_bytes() == fresh_file(tmp, 'AGENTS.md', '--tier', 'prototype'),
           'AGENTS.md after the upgrade must be the package\'s, as a fresh install writes it')
    profile = (target / 'PROJECT_PROFILE.md').read_bytes()
    expect(profile == fresh_file(tmp, 'PROJECT_PROFILE.md', '--tier', 'prototype') and b'carried over' not in profile
           and b'Ledger' not in profile, 'PROJECT_PROFILE.md must be installed unfilled, as for any fresh install')
    line = next((l for l in out.splitlines() if 'NOTES.md' in l and 'unchanged' in l), '')
    expect('PROJECT_PROFILE.md' in line and 'an agent can do it' in line and 'delete NOTES.md' in line,
           'the install must say in one line that the notes are in NOTES.md, unchanged, to be moved into the profile and then deleted: ' + out)
    rec = json.loads((target / '.guidance.json').read_text())
    expect(rec['installed']['tier'] == 'prototype' and 'NOTES.md' not in [f['path'] for f in rec['files']]
           and not any(f.get('created') for f in rec['files']), 'the record after the upgrade must be a prototype install: ' + str(rec))
    ok, vout = check(target)
    expect(ok, 'scripts/verify.py failed after the notes upgrade: ' + vout)
    chk = check_since(target)
    expect(chk.returncode == 0 and 'nothing lost' in chk.stdout, '--check-upgrade must accept the upgrade: ' + chk.stdout + chk.stderr)
    after = tree_entries(target)
    again = said(install(target, '--tier', 'prototype'))
    expect(tree_entries(target) == after and 'Your notes are in NOTES.md' not in again.stdout,
           're-running the upgrade must not move or rewrite anything')
    plan = run_manage(root, '--plan-upgrade', str(target))
    expect(plan.returncode == 0 and 'Upgrade plan for' in plan.stdout, '--plan-upgrade failed on the upgraded project: ' + plan.stdout + plan.stderr)

    # Whole files only: losing or changing anything of NOTES.md is reported, however the lost text looks elsewhere.
    notes_md = target / 'NOTES.md'
    lines = notes.splitlines(keepends=True)

    def fails(what):
        bad = check_since(target)
        expect(bad.returncode != 0 and 'nothing lost' not in bad.stdout and 'NOTES.md' in bad.stdout and 'AGENTS.md' in bad.stdout,
               f'--check-upgrade must fail, naming the file, after {what}: ' + bad.stdout + bad.stderr)
        notes_md.write_bytes(notes)

    for i, gone in enumerate(lines):
        if gone.strip():
            notes_md.write_bytes(b''.join(lines[:i] + lines[i + 1:]))
            fails(f'deleting the line {gone.strip()!r} from NOTES.md')
    notes_md.write_bytes(notes.replace(b'Ledger', b'Ledgex', 1))
    fails('changing one byte of NOTES.md')
    notes_md.write_bytes(notes.rstrip(b'\n'))
    fails('cutting the last newline of NOTES.md')
    notes_md.write_bytes(notes + b'\n')
    fails('adding a line to NOTES.md')
    notes_md.unlink()
    fails('deleting NOTES.md')
    notes_md.unlink()
    (target / 'docs' / 'elsewhere.md').write_bytes(notes)  # every line of the notes is in another document, whole
    fails('moving the whole text to another document and deleting NOTES.md')
    (target / 'docs' / 'elsewhere.md').unlink()
    chk = check_since(target)
    expect(chk.returncode == 0, 'restoring NOTES.md must make --check-upgrade pass again: ' + chk.stdout)

    # The tools chosen for the notes install carry over, a higher tier moves the notes the same way, and so does --all.
    full = notes_project(tmp, 'notes-move-enterprise', {'PROJECT_NAME_AND_PURPOSE': 'Ledger'}, '- Ticket ID pattern: `LED-\\d+`\n',
                         ('--tools', 'codex'))
    notes = (full / 'AGENTS.md').read_bytes()
    said(install(full, '--tier', 'enterprise'))
    expect((full / 'NOTES.md').read_bytes() == notes and 'LED-' not in (full / 'docs/ENTERPRISE.md').read_text()
           and json.loads((full / '.guidance.json').read_text())['installed']['tools'] == ['codex']
           and not (full / '.claude').exists() and not (full / 'CLAUDE.md').exists(),
           'an enterprise upgrade must move the notes unread and keep the notes install\'s tools')
    every = notes_project(tmp, 'notes-move-all', {'PROJECT_NAME_AND_PURPOSE': 'Ledger'})
    notes = (every / 'AGENTS.md').read_bytes()
    said(install(every, '--all'))
    expect((every / 'NOTES.md').read_bytes() == notes and b'Rules for all agents' in (every / 'AGENTS.md').read_bytes(),
           '--all over a notes install must move the notes too')

    # A profile the project already has no longer matters: the notes move, and the profile is handled as in any install.
    mine = notes_project(tmp, 'notes-move-own-profile', {'PROJECT_NAME_AND_PURPOSE': 'Ledger'})
    notes = (mine / 'AGENTS.md').read_bytes()
    (mine / 'PROJECT_PROFILE.md').write_text('# Our profile\n')
    said(install(mine, '--tier', 'prototype'))
    expect((mine / 'NOTES.md').read_bytes() == notes and b'Rules for all agents' in (mine / 'AGENTS.md').read_bytes()
           and (mine / 'PROJECT_PROFILE.md').read_text() == '# Our profile\n',
           'with a profile of its own the notes still move, and the profile stays as the project wrote it')


def case_notes_upgrade_replaces_the_untouched_template(tmp):
    """The notes template as the installer wrote it holds nothing of the project's: it is replaced and no NOTES.md is made."""
    target = tmp / 'notes-untouched'
    target.mkdir()
    install(target, '--tier', 'notes', '--tools', 'codex')
    init_git(target, 'notes')
    before = tree_entries(target)
    dry = said(run_manage(root, '--install', str(target), '--tier', 'prototype', '--dry-run'))
    expect(dry.returncode == 0 and tree_entries(target) == before and 'Would move' not in dry.stdout and 'Nothing was written' in dry.stdout,
           '--dry-run over the untouched template must not plan a move: ' + dry.stdout + dry.stderr)
    out = said(install(target, '--tier', 'prototype')).stdout
    expect(not (target / 'NOTES.md').exists() and (target / 'AGENTS.md').read_bytes() == fresh_file(
        tmp, 'AGENTS.md', '--tier', 'prototype', '--tools', 'codex')
           and 'untouched notes template' in out and 'no NOTES.md was written' in out and 'there is no NOTES.md' not in out,
           'the untouched notes template must be replaced without a NOTES.md, and the install must say so: ' + out)
    chk = check_since(target)
    expect(chk.returncode == 0 and 'nothing lost' in chk.stdout, '--check-upgrade must accept the untouched template: ' + chk.stdout + chk.stderr)
    # One byte of difference makes it the project's file, and it moves: the comparison is of the whole file.
    for label, edit in (('a trailing blank line', lambda t: t + '\n'), ('a changed word', lambda t: t.replace('Follow these', 'Please follow these'))):
        edited = tmp / f'notes-edited-{label.split()[-1]}'
        edited.mkdir()
        install(edited, '--tier', 'notes')
        (edited / 'AGENTS.md').write_text(edit((edited / 'AGENTS.md').read_text()))
        notes = (edited / 'AGENTS.md').read_bytes()
        said(install(edited, '--tier', 'prototype'))
        expect((edited / 'NOTES.md').read_bytes() == notes, f'the notes template with {label} must be moved, not replaced')
    # A NOTES.md of the project's is no obstacle when nothing is moved, and is left alone.
    own = tmp / 'notes-untouched-own-notes-md'
    own.mkdir()
    install(own, '--tier', 'notes')
    (own / 'NOTES.md').write_text("# The project's own NOTES.md\n")
    r = said(install(own, '--tier', 'prototype'))
    expect(r.returncode == 0 and (own / 'NOTES.md').read_text() == "# The project's own NOTES.md\n"
           and b'Rules for all agents' in (own / 'AGENTS.md').read_bytes(), 'a NOTES.md must not block replacing the untouched template')


def case_notes_upgrade_never_overwrites_notes_md(tmp):
    """A NOTES.md the project has is never overwritten, not even with --force: the install stops before it writes anything."""
    target = notes_project(tmp, 'notes-has-notes-md', NOTES_FILLED, NOTES_PROJECT_EXTRA)
    notes = (target / 'AGENTS.md').read_bytes()
    notes_md = target / 'NOTES.md'
    for kind, make, remove in (('file', lambda: notes_md.write_text("# The project's own NOTES.md\n"), notes_md.unlink),
                               ('folder', notes_md.mkdir, notes_md.rmdir),
                               ('dangling link', lambda: notes_md.symlink_to('missing.md'), notes_md.unlink)):
        make()
        before = tree_entries(target)
        for extra in ((), ('--force',), ('--dry-run',), ('--force', '--dry-run'), ('--all',)):
            r = said(run_manage(root, '--install', str(target), *(('--tier', 'prototype') if extra != ('--all',) else ()), *extra))
            expect(r.returncode != 0 and tree_entries(target) == before and (target / 'AGENTS.md').read_bytes() == notes
                   and 'Traceback' not in r.stderr and 'NOTES.md' in r.stdout + r.stderr
                   and re.search(r'(?i)rename or move', r.stdout + r.stderr),
                   f"a NOTES.md {kind} must stop `--install --tier prototype {' '.join(extra)}` before anything is written, "
                   'and the message must say to rename or move it: ' + r.stdout + r.stderr[-300:])
        remove()
    expect(json.loads((target / '.guidance.json').read_text())['installed']['tier'] == 'notes', 'a refused upgrade must leave the notes record as it was')
    r = said(install(target, '--tier', 'prototype'))
    expect(r.returncode == 0 and notes_md.read_bytes() == notes, 'once NOTES.md is out of the way the upgrade must work')


def case_notes_upgrade_interrupted(tmp):
    """The notes are in AGENTS.md or in NOTES.md or both at every moment, and an install that stops can be run again."""
    values = {'PROJECT_NAME_AND_PURPOSE': 'Ledger: a small invoicing tool'}
    package = fresh_file(tmp, 'AGENTS.md', '--tier', 'prototype')

    # A project file where the package needs a folder: the install fails on that file, before the notes are touched.
    target = notes_project(tmp, 'notes-interrupted', values, '- Deploy window: Fridays only\n')
    notes = (target / 'AGENTS.md').read_bytes()
    (target / 'docs').write_text("a file of the project's, where the package needs a directory\n")
    r = said(run_manage(root, '--install', str(target), '--tier', 'prototype'))
    expect(r.returncode != 0 and (target / 'AGENTS.md').read_bytes() == notes and not (target / 'NOTES.md').exists()
           and json.loads((target / '.guidance.json').read_text())['installed']['tier'] == 'notes',
           'an upgrade that failed on another file must leave the notes AGENTS.md and the notes record as they were: ' + r.stdout + r.stderr[-300:])
    (target / 'docs').unlink()
    r = said(install(target, '--tier', 'prototype'))
    expect((target / 'NOTES.md').read_bytes() == notes and (target / 'AGENTS.md').read_bytes() == package
           and json.loads((target / '.guidance.json').read_text())['installed']['tier'] == 'prototype'
           and check_since(target).returncode == 0, 'running the upgrade again must move the notes and install AGENTS.md:\n' + r.stdout + r.stderr)

    # The run dies between the move and the write of the package's AGENTS.md.
    late = notes_project(tmp, 'notes-interrupted-late', values, '- Deploy window: Fridays only\n')
    notes = (late / 'AGENTS.md').read_bytes()
    fresh = runpy.run_path(str(root / 'manage.py'))
    move = fresh['move_notes_aside']

    def die_after_the_move(*args):
        move(*args)
        raise OSError('the run was killed')
    fresh['install'].__globals__['move_notes_aside'] = die_after_the_move
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            fresh['install'](manifest, late, False, 'prototype')
    except OSError:
        pass
    else:
        expect(False, 'the simulated death after the move did not stop the install')
    expect((late / 'NOTES.md').read_bytes() == notes and (late / 'AGENTS.md').read_bytes() in (notes, package),
           'after a death between the move and the write, the notes must be in NOTES.md')
    expect(json.loads((late / '.guidance.json').read_text())['installed']['tier'] == 'notes', 'the record must still say notes after that death')
    r = said(install(late, '--tier', 'prototype'))
    expect((late / 'NOTES.md').read_bytes() == notes and (late / 'AGENTS.md').read_bytes() == package
           and json.loads((late / '.guidance.json').read_text())['installed']['tier'] == 'prototype'
           and 'Your notes are in NOTES.md, unchanged' in r.stdout and check_since(late).returncode == 0,
           'running the upgrade again after that death must install AGENTS.md and lose nothing:\n' + r.stdout + r.stderr)

    # The same retry from the other states a death can leave: AGENTS.md gone after the notes were moved, and the package's
    # AGENTS.md written but not yet the record.
    gone = notes_project(tmp, 'notes-interrupted-gone', values)
    notes = (gone / 'AGENTS.md').read_bytes()
    (gone / 'NOTES.md').write_bytes(notes)
    (gone / 'AGENTS.md').unlink()
    r = said(install(gone, '--tier', 'prototype'))
    expect(r.returncode == 0 and (gone / 'NOTES.md').read_bytes() == notes and (gone / 'AGENTS.md').read_bytes() == package
           and 'NOTES.md was left as it is' in r.stdout, 'a retry with AGENTS.md missing and NOTES.md holding the notes must install AGENTS.md: ' + r.stdout + r.stderr)
    written = notes_project(tmp, 'notes-interrupted-record', values)
    notes, record = (written / 'AGENTS.md').read_bytes(), (written / '.guidance.json').read_bytes()
    said(install(written, '--tier', 'prototype'))
    (written / '.guidance.json').write_bytes(record)  # the run died before it wrote the new record
    r = said(install(written, '--tier', 'prototype'))
    expect(r.returncode == 0 and (written / 'NOTES.md').read_bytes() == notes and (written / 'AGENTS.md').read_bytes() == package
           and json.loads((written / '.guidance.json').read_text())['installed']['tier'] == 'prototype'
           and check_since(written).returncode == 0, 'a retry after the package\'s AGENTS.md was written must finish the install: ' + r.stdout + r.stderr)


def case_notes_upgrade_keeps_project_agents(tmp):
    """An AGENTS.md the notes install skipped is the project's own: an upgrade leaves it byte for byte as it is, whatever it
    holds, and --force moves it whole to NOTES.md."""
    target = tmp / 'notes-own-agents'
    target.mkdir()
    (target / 'AGENTS.md').write_text(OWN_AGENTS)
    own = (target / 'AGENTS.md').read_bytes()
    r = said(install(target, '--tier', 'notes', '--tools', 'codex'))
    expect('AGENTS.md already exists and was not written' in r.stdout and 'values you wrote' not in r.stdout
           and 'left exactly as it is' in r.stdout and '--force' in r.stdout.split('Next:')[-1],
           'the notes install must say it left AGENTS.md alone, that an upgrade leaves it alone too, and what --force does: ' + r.stdout)

    def created():
        return {f['path']: f.get('created') for f in json.loads((target / '.guidance.json').read_text())['files']}
    expect(created() == {'AGENTS.md': False}, 'the notes record must say the notes tier did not create AGENTS.md: ' + str(created()))
    said(install(target, '--tier', 'notes', '--tools', 'claude'))  # a tool added later rewrites the record, which must keep the answer
    expect(created() == {'AGENTS.md': False, 'CLAUDE.md': True}, 'adding a tool changed who created which file: ' + str(created()))
    init_git(target, 'notes')
    before = tree_entries(target)
    dry = said(run_manage(root, '--install', str(target), '--tier', 'internal', '--dry-run'))
    expect(dry.returncode == 0 and tree_entries(target) == before and 'Would move' not in dry.stdout
           and 'Would preserve project-managed AGENTS.md' in dry.stdout, '--dry-run must say the project\'s AGENTS.md is preserved: ' + dry.stdout + dry.stderr)
    up = said(install(target, '--tier', 'internal'))
    expect((target / 'AGENTS.md').read_bytes() == own and not (target / 'NOTES.md').exists()
           and 'Preserved project-managed AGENTS.md' in up.stdout and 'Your notes are in' not in up.stdout,
           'the upgrade changed or moved a project\'s own AGENTS.md, a marked block of the package\'s routing table included: ' + up.stdout)
    rec = json.loads((target / '.guidance.json').read_text())
    expect(rec['installed']['tier'] == 'internal' and rec['agents_blocks'] == {}, 'the upgrade must record the new tier and claim no table in a file it left alone: ' + str(rec))
    ok, vout = check(target)
    expect(ok, 'scripts/verify.py must pass over a project\'s own AGENTS.md that carries local lines between package markers: ' + vout)
    chk = check_since(target)
    expect(chk.returncode == 0 and 'nothing lost' in chk.stdout, '--check-upgrade must accept an AGENTS.md left as it was: ' + chk.stdout + chk.stderr)
    # The file is the project's with or without a NOTES.md beside it, and a record without the flag says the same.
    again = tmp / 'notes-own-agents-and-notes-md'
    again.mkdir()
    (again / 'AGENTS.md').write_text(OWN_AGENTS)
    (again / 'NOTES.md').write_text("# The project's own NOTES.md\n")
    install(again, '--tier', 'notes')
    r = said(install(again, '--tier', 'internal'))
    expect(r.returncode == 0 and (again / 'AGENTS.md').read_bytes() == own and (again / 'NOTES.md').read_text() == "# The project's own NOTES.md\n",
           'a NOTES.md must not stop an upgrade that moves nothing: ' + r.stdout + r.stderr)
    old = tmp / 'notes-old-record'
    old.mkdir()
    install(old, '--tier', 'notes')
    fill_notes(old, {'PROJECT_NAME_AND_PURPOSE': 'Ledger'})
    record = json.loads((old / '.guidance.json').read_text())
    for entry in record['files']:
        entry.pop('created')
    (old / '.guidance.json').write_text(json.dumps(record, indent=2) + '\n')
    filled = (old / 'AGENTS.md').read_bytes()
    r = said(install(old, '--tier', 'internal'))
    expect((old / 'AGENTS.md').read_bytes() == filled and not (old / 'NOTES.md').exists() and 'Preserved project-managed AGENTS.md' in r.stdout,
           'a record that does not say who created AGENTS.md means the project\'s: it must be left alone: ' + r.stdout)
    # The file the notes tier did write is moved, and --force moves a project's own file the same way, whole.
    fresh = tmp / 'notes-own-agents-created'
    fresh.mkdir()
    install(fresh, '--tier', 'notes')
    expect(all(f.get('created') for f in json.loads((fresh / '.guidance.json').read_text())['files']),
           'a notes install into an empty directory must record both files as created')
    forced = tmp / 'notes-own-agents-forced'
    forced.mkdir()
    (forced / 'AGENTS.md').write_text(OWN_AGENTS)
    install(forced, '--tier', 'notes')
    r = said(install(forced, '--tier', 'internal', '--force'))
    expect((forced / 'NOTES.md').read_bytes() == own and (forced / 'AGENTS.md').read_bytes() == fresh_file(tmp, 'AGENTS.md', '--tier', 'internal')
           and 'Your notes are in NOTES.md, unchanged' in r.stdout, '--force over a project\'s own AGENTS.md must move it whole to NOTES.md: ' + r.stdout)


def case_notes_upgrade_wording(tmp):
    """--plan-upgrade, --dry-run and the notes install's own "Next:" line say what an upgrade does, for each case."""
    target = notes_project(tmp, 'notes-wording', NOTES_FILLED, NOTES_PROJECT_EXTRA)
    before = tree_entries(target)
    patch = tmp / 'notes-wording.patch'
    plan = said(run_manage(root, '--plan-upgrade', str(target), '--patch', str(patch)))
    out = plan.stdout
    expect(plan.returncode == 0 and tree_entries(target) == before and not patch.exists() and 'nothing to upgrade' in out
           and 'nothing was written' in out, '--plan-upgrade of a notes install must write nothing, not even a patch: ' + out + plan.stderr)
    expect(re.search(r'moves? (?:this|its|the) AGENTS\.md[^.]*to NOTES\.md', out) and 'unchanged' in out and 'PROJECT_PROFILE.md' in out
           and 'delete NOTES.md' in out and '--force' not in out, '--plan-upgrade must say the notes file is moved whole to NOTES.md, '
           'to be moved into the profile and deleted: ' + out)
    (target / 'NOTES.md').write_text("# The project's own NOTES.md\n")
    out = said(run_manage(root, '--plan-upgrade', str(target))).stdout
    expect(re.search(r'(?i)NOTES\.md already exists', out) and re.search(r'(?i)rename or move', out),
           '--plan-upgrade must warn that a NOTES.md in the way stops the install: ' + out)
    (target / 'NOTES.md').unlink()
    template = tmp / 'notes-wording-template'
    template.mkdir()
    install(template, '--tier', 'notes')
    out = said(run_manage(root, '--plan-upgrade', str(template))).stdout
    expect('untouched notes template' in out and 'no NOTES.md is written' in out and 'there is no NOTES.md' not in out,
           '--plan-upgrade of the untouched template must say it is replaced and no NOTES.md is written: ' + out)
    own = tmp / 'notes-wording-own'
    own.mkdir()
    (own / 'AGENTS.md').write_text(OWN_AGENTS)
    install(own, '--tier', 'notes')
    out = said(run_manage(root, '--plan-upgrade', str(own))).stdout
    expect(re.search(r"project's own", out) and 'byte for byte' in out and '--force' in out and 'NOTES.md' in out
           and not re.search(r'moves? (?:this|its|the) AGENTS\.md', out), '--plan-upgrade of a project\'s own AGENTS.md must say it is left alone, '
           'and that --force moves it: ' + out)
    # The notes install's last line says the same, for the file it wrote and for one it did not.
    fresh = tmp / 'notes-wording-next'
    fresh.mkdir()
    nxt = said(install(fresh, '--tier', 'notes')).stdout.split('Next:')[-1]
    expect('NOTES.md' in nxt and 'unchanged' in nxt and 'PROJECT_PROFILE.md' in nxt, 'the notes install\'s Next line must say what an upgrade does with the file it wrote: ' + nxt)
    kept = tmp / 'notes-wording-next-own'
    kept.mkdir()
    (kept / 'AGENTS.md').write_text(OWN_AGENTS)
    nxt = said(install(kept, '--tier', 'notes')).stdout.split('Next:')[-1]
    expect('left exactly as it is' in nxt and 'NOTES.md' in nxt.split('--force')[-1] and 'PROJECT_PROFILE.md' not in nxt,
           'the notes install\'s Next line must say an upgrade leaves a project\'s own AGENTS.md alone: ' + nxt)
    # A package tier install refuses features over notes with a message that no longer promises a carry.
    r = said(run_manage(root, '--install', str(fresh), '--tier', 'notes', '--features', 'ui'))
    expect(r.returncode != 0 and 'NOTES.md' in r.stdout + r.stderr, 'the features refusal must name what an upgrade does now: ' + r.stdout + r.stderr)


def project_git(target, *args):
    """git in a scratch project, with the identity and hooks of init_git."""
    git = ['git', '-c', 'user.name=t', '-c', 'user.email=t@e', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null']
    return subprocess.run(git + list(args), cwd=target, capture_output=True, text=True)


def committed_draft(target, name, data):
    """Commit a file of the project's own, so that any change to it shows up in git status."""
    (target / name).write_bytes(data)
    project_git(target, 'add', name)
    project_git(target, 'commit', '-q', '-m', 'a draft of the project')


def case_notes_upgrade_spares_a_project_scratch_name(tmp):
    """The install writes, replaces and deletes only what it made in this run: a project's committed draft that has the name
    an atomic write once used is left byte for byte through a move, a replace of the untouched template and a failing run."""
    draft = b'# My draft of the next AGENTS.md\n'
    name = '.AGENTS.md.new'

    def spared(target, what):
        status = project_git(target, 'status', '--short').stdout
        stray = [n for n in os.listdir(target) if n.startswith('.AGENTS.md')]
        expect((target / name).is_file() and (target / name).read_bytes() == draft and name not in status and stray == [name],
               f"the project's committed {name} must be untouched after {what}; git status says {status!r}, the folder holds {stray}")

    moved = notes_project(tmp, 'notes-draft-move', NOTES_FILLED, NOTES_PROJECT_EXTRA)
    committed_draft(moved, name, draft)
    notes = (moved / 'AGENTS.md').read_bytes()
    said(install(moved, '--tier', 'prototype'))
    expect((moved / 'NOTES.md').read_bytes() == notes and (moved / 'AGENTS.md').read_bytes() == fresh_file(tmp, 'AGENTS.md', '--tier', 'prototype'),
           'the move must still work beside a project draft')
    spared(moved, 'a move of the notes')
    chk = check_since(moved)
    expect(chk.returncode == 0 and 'nothing lost' in chk.stdout, '--check-upgrade must accept the upgrade beside a draft: ' + chk.stdout + chk.stderr)
    mode = (moved / 'AGENTS.md').stat().st_mode & 0o777
    expect(mode == (_FRESH[('--tier', 'prototype')] / 'AGENTS.md').stat().st_mode & 0o777,
           f'AGENTS.md must keep the permissions a fresh install gives it, not {oct(mode)}')

    template = tmp / 'notes-draft-template'
    template.mkdir()
    install(template, '--tier', 'notes')
    init_git(template, 'notes')
    committed_draft(template, name, draft)
    said(install(template, '--tier', 'prototype'))
    expect(not (template / 'NOTES.md').exists() and b'Rules for all agents' in (template / 'AGENTS.md').read_bytes(),
           'the untouched template must still be replaced beside a project draft')
    spared(template, 'replacing the untouched notes template')

    # A run that fails while it replaces AGENTS.md: the notes are in NOTES.md already, the draft is not touched, and a retry works.
    failing = notes_project(tmp, 'notes-draft-failing', NOTES_FILLED, NOTES_PROJECT_EXTRA)
    committed_draft(failing, name, draft)
    notes = (failing / 'AGENTS.md').read_bytes()
    fresh = runpy.run_path(str(root / 'manage.py'))
    real_replace = os.replace

    def replace_fails(*args, **kwargs):
        raise OSError('the disk went away')
    os.replace = replace_fails
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            fresh['install'](manifest, failing, False, 'prototype')
    except OSError:
        pass
    else:
        expect(False, 'the simulated failure of the AGENTS.md write did not stop the install')
    finally:
        os.replace = real_replace
    expect((failing / 'AGENTS.md').read_bytes() == notes and (failing / 'NOTES.md').read_bytes() == notes,
           'after a failed AGENTS.md write the notes must still be in both files')
    spared(failing, 'a failing write of AGENTS.md')
    r = said(install(failing, '--tier', 'prototype'))
    expect(r.returncode == 0 and (failing / 'NOTES.md').read_bytes() == notes
           and (failing / 'AGENTS.md').read_bytes() == fresh_file(tmp, 'AGENTS.md', '--tier', 'prototype'), 'the retry after a failed write must finish: ' + r.stdout + r.stderr)
    spared(failing, 'the retry')


def case_notes_upgrade_ownership_outlives_the_first_upgrade(tmp):
    """An AGENTS.md left alone because it is the project's own stays the project's: every later install without --force
    leaves it byte for byte, with the record saying so, until --sync adopts its blocks or --force replaces it."""
    target = tmp / 'notes-ownership'
    target.mkdir()
    (target / 'AGENTS.md').write_text(OWN_AGENTS)
    own = (target / 'AGENTS.md').read_bytes()
    install(target, '--tier', 'notes', '--tools', 'codex')
    init_git(target, 'notes')

    def owned():
        rec = json.loads((target / '.guidance.json').read_text())
        return {f['path']: f.get('created') for f in rec['files']}.get('AGENTS.md', 'unrecorded'), rec['agents_blocks']
    first = said(install(target, '--tier', 'internal'))
    expect((target / 'AGENTS.md').read_bytes() == own and 'Preserved project-managed AGENTS.md' in first.stdout,
           'the first upgrade must leave the project\'s own AGENTS.md alone: ' + first.stdout)
    expect(owned() == (False, {}), 'the package record must say AGENTS.md is the project\'s and tracks none of its tables: ' + str(owned()))
    record = (target / '.guidance.json').read_bytes()
    again = said(install(target, '--tier', 'internal'))
    expect((target / 'AGENTS.md').read_bytes() == own and (target / '.guidance.json').read_bytes() == record
           and 'Refreshed' not in again.stdout and 'Preserved project-managed AGENTS.md' in again.stdout,
           'repeating the same install must leave AGENTS.md and the record as they were, and say AGENTS.md is preserved: ' + again.stdout)
    dry = said(run_manage(root, '--install', str(target), '--tier', 'internal', '--dry-run'))
    expect('Would refresh' not in dry.stdout and 'Would preserve project-managed AGENTS.md' in dry.stdout,
           '--dry-run of a repeated install must not plan to refresh AGENTS.md: ' + dry.stdout)
    third = said(install(target, '--tier', 'internal', '--features', 'ui'))
    expect((target / 'AGENTS.md').read_bytes() == own and owned() == (False, {}) and 'ui' in json.loads((target / '.guidance.json').read_text())['installed']['modules'],
           'an install with another feature set must leave AGENTS.md alone and keep the record\'s answer: ' + third.stdout)
    fourth = said(install(target, '--tier', 'production', '--tools', 'claude,codex'))
    expect((target / 'AGENTS.md').read_bytes() == own and owned() == (False, {}), 'a higher tier with another tool must leave AGENTS.md alone: ' + fourth.stdout)
    ok, vout = check(target)
    expect(ok, 'scripts/verify.py must pass over the preserved AGENTS.md after every install: ' + vout)
    chk = check_since(target)
    expect(chk.returncode == 0 and 'nothing lost' in chk.stdout, '--check-upgrade must accept it: ' + chk.stdout + chk.stderr)

    # A deleted file is the package's to write again, and the record stops saying it is the project's.
    (target / 'AGENTS.md').unlink()
    said(install(target, '--tier', 'production'))
    expect(b'Rules for all agents' in (target / 'AGENTS.md').read_bytes() and owned()[0] != False, 'a missing AGENTS.md must be written, and no longer recorded as the project\'s')

    # --force replaces it, as it replaces any file, and the record stops saying it is the project's.
    forced = tmp / 'notes-ownership-force'
    forced.mkdir()
    (forced / 'AGENTS.md').write_text(OWN_AGENTS)
    install(forced, '--tier', 'notes')
    install(forced, '--tier', 'internal')
    said(install(forced, '--tier', 'internal', '--force'))
    expect(b'Rules for all agents' in (forced / 'AGENTS.md').read_bytes()
           and {f['path']: f.get('created') for f in json.loads((forced / '.guidance.json').read_text())['files']}.get('AGENTS.md') is None,
           '--force must replace the project\'s own AGENTS.md and clear the record\'s flag')

    # --sync is the way to adopt the package's blocks: it regenerates and tracks them, and the file is then the package's to refresh.
    adopt = tmp / 'notes-ownership-sync'
    adopt.mkdir()
    (adopt / 'AGENTS.md').write_text(OWN_AGENTS)
    install(adopt, '--tier', 'notes')
    install(adopt, '--tier', 'internal')
    s = run_manage(root, '--sync', str(adopt))
    rec = json.loads((adopt / '.guidance.json').read_text())
    expect(s.returncode == 0 and set(rec['agents_blocks']) == {'routing'}
           and {f['path']: f.get('created') for f in rec['files']}.get('AGENTS.md') is None
           and b'keep this local line' not in (adopt / 'AGENTS.md').read_bytes(),
           '--sync adopts the generated blocks of a project\'s own AGENTS.md and clears the flag: ' + s.stdout + s.stderr + str(rec['agents_blocks']))
    before = (adopt / 'AGENTS.md').read_bytes()
    said(install(adopt, '--tier', 'internal', '--features', 'ui'))
    expect((adopt / 'AGENTS.md').read_bytes() != before and check(adopt)[0], 'after --sync the package refreshes the tables again: ' + check(adopt)[1])

    # --plan-upgrade leaves the file out of its patch, and the record it proposes keeps the flag.
    plan = tmp / 'notes-ownership-plan'
    plan.mkdir()
    (plan / 'AGENTS.md').write_text(OWN_AGENTS)
    install(plan, '--tier', 'notes')
    install(plan, '--tier', 'internal')
    rec = json.loads((plan / '.guidance.json').read_text())
    rec['installed_from'] = {'repository': 'https://example.invalid/repo', 'commit': subprocess.run(
        ['git', '-C', str(root), 'rev-parse', '3.0.2'], capture_output=True, text=True, check=True).stdout.strip(), 'dirty': False, 'date': '2026-11-06'}
    (plan / '.guidance.json').write_text(json.dumps(rec, indent=2) + '\n')
    patch = tmp / 'notes-ownership.patch'
    before = tree_entries(plan)
    out = run_manage(root, '--plan-upgrade', str(plan), '--patch', str(patch))
    text = patch.read_text() if patch.exists() else ''
    expect(out.returncode == 0 and tree_entries(plan) == before and 'a/AGENTS.md' not in text and 'Conflict' not in out.stdout
           and re.search(r"Review \(by hand\): 1\n\s+AGENTS\.md \([^)]*project's own", out.stdout) and not re.search(r'(?m)^-.*"created"', text),
           "--plan-upgrade must not patch a project's own AGENTS.md, must say why, and must keep the flag in the record it proposes: "
           + out.stdout + out.stderr + text[:600])
    rec = json.loads((plan / '.guidance.json').read_text())
    for entry in rec['files']:
        entry.pop('created', None)
    (plan / '.guidance.json').write_text(json.dumps(rec, indent=2) + '\n')
    out = run_manage(root, '--plan-upgrade', str(plan), '--patch', str(patch))
    expect('Conflict (merge by hand): 1' in out.stdout and 'AGENTS.md (' in out.stdout,
           'control: without the flag the plan treats AGENTS.md as any other changed file, so the case above tests something: ' + out.stdout)


def case_notes_upgrade_check_in_a_subdirectory(tmp):
    """A project in a subdirectory of its git repository is compared with its own baseline files, and a baseline that git
    cannot read is an error, not an empty baseline."""
    repo = tmp / 'mono'
    project = repo / 'apps' / 'ledger'
    project.mkdir(parents=True)
    install(project, '--tier', 'notes')
    fill_notes(project, NOTES_FILLED, NOTES_PROJECT_EXTRA)
    (project / 'SPEC.md').write_text('# Spec\n')
    (repo / 'README.md').write_text('# The monorepo\n')
    init_git(repo, 'notes')
    notes = (project / 'AGENTS.md').read_bytes()
    said(install(project, '--tier', 'prototype'))
    chk = check_since(project)
    expect(chk.returncode == 0 and 'nothing lost' in chk.stdout, '--check-upgrade must accept a clean upgrade in a subdirectory: ' + chk.stdout + chk.stderr)
    notes_md = project / 'NOTES.md'
    expect(notes_md.read_bytes() == notes, 'the move must work in a subdirectory')
    lines = notes.splitlines(keepends=True)
    fenced = next(i for i, l in enumerate(lines) if l.strip() == b'- Tests: production')
    for what, data in (('deleting the fenced line', b''.join(lines[:fenced] + lines[fenced + 1:])),
                       ('changing one byte', notes.replace(b'Ledger', b'Ledgex', 1)), ('adding a line', notes + b'\n')):
        notes_md.write_bytes(data)
        bad = check_since(project)
        expect(bad.returncode != 0 and 'nothing lost' not in bad.stdout and 'NOTES.md' in bad.stdout,
               f'--check-upgrade in a subdirectory must fail after {what} in NOTES.md: ' + bad.stdout + bad.stderr)
    notes_md.write_bytes(notes)
    notes_md.unlink()
    bad = check_since(project)
    expect(bad.returncode != 0 and 'NOTES.md' in bad.stdout, '--check-upgrade in a subdirectory must fail after deleting NOTES.md: ' + bad.stdout)
    notes_md.write_bytes(notes)

    # An ordinary package install in a subdirectory: an open item that an upgrade lost is found there too.
    mono = tmp / 'mono-package'
    service = mono / 'services' / 'billing'
    service.mkdir(parents=True)
    install(service, '--tier', 'internal')
    (service / 'docs' / 'OPEN_WORK.md').write_text('# Open work\n\n| ID | Status | Summary | Blocker |\n|---|---|---|---|\n| OW-7 | Open | Ship telemetry | — |\n')
    init_git(mono, 'installed')
    (service / 'docs' / 'OPEN_WORK.md').write_text('# Open work\n')
    bad = check_since(service)
    expect(bad.returncode != 0 and 'OW-7' in bad.stdout and 'nothing lost' not in bad.stdout,
           '--check-upgrade of an ordinary install in a subdirectory must find an open item that was lost: ' + bad.stdout + bad.stderr)

    # A baseline file that git cannot read is reported, whatever the check would have made of an empty one.
    broken = tmp / 'mono-broken'
    shutil.copytree(repo, broken, symlinks=True)
    project = broken / 'apps' / 'ledger'
    blob = project_git(broken, 'rev-parse', 'HEAD:apps/ledger/.guidance.json').stdout.strip()
    (broken / '.git' / 'objects' / blob[:2] / blob[2:]).unlink()
    bad = check_since(project)
    expect(bad.returncode != 0 and 'nothing lost' not in bad.stdout and '.guidance.json' in bad.stdout + bad.stderr
           and 'Traceback' not in bad.stderr, '--check-upgrade must report a baseline file git cannot read: ' + bad.stdout + bad.stderr)


def case_notes_upgrade_check_reports_a_lost_pointer_edit(tmp):
    """A project's own line in the notes tier's CLAUDE.md pointer that an upgrade replaced is reported, naming the file."""
    line = b'Always read docs/STYLE.md before a change.\n'
    pointer = b'@AGENTS.md\n'

    def project(name, extra):
        target = notes_project(tmp, name, {'PROJECT_NAME_AND_PURPOSE': 'Ledger'})
        if extra:
            (target / 'CLAUDE.md').write_bytes(pointer + extra)
            project_git(target, 'add', 'CLAUDE.md')
            project_git(target, 'commit', '-q', '-m', 'a project instruction')
        return target

    forced = project('notes-pointer-forced', line)
    said(install(forced, '--tier', 'prototype', '--force'))
    expect(line not in (forced / 'CLAUDE.md').read_bytes(), 'this case needs --force to replace the pointer, as the auditor saw')
    bad = check_since(forced)
    expect(bad.returncode != 0 and 'nothing lost' not in bad.stdout and 'CLAUDE.md' in bad.stdout and 'Always read docs/STYLE.md' in bad.stdout,
           '--check-upgrade must name CLAUDE.md when the project\'s own line in it is gone: ' + bad.stdout + bad.stderr)
    (forced / 'CLAUDE.md').write_bytes((forced / 'CLAUDE.md').read_bytes() + line)
    good = check_since(forced)
    expect(good.returncode == 0 and 'nothing lost' in good.stdout, 'putting the line back must make the check pass: ' + good.stdout + good.stderr)
    # The pointer the notes installer wrote is not the project's, and a pointer the upgrade kept has lost nothing.
    for name, extra, args in (('notes-pointer-plain', b'', ('--force',)), ('notes-pointer-kept', line, ())):
        target = project(name, extra)
        said(install(target, '--tier', 'prototype', *args))
        ok = check_since(target)
        expect(ok.returncode == 0 and 'nothing lost' in ok.stdout, f'{name}: --check-upgrade must accept this upgrade: ' + ok.stdout + ok.stderr)
    # A project that deleted the pointer's import and wrote its own instruction in its place is reported when that is gone too.
    mine = notes_project(tmp, 'notes-pointer-own', {'PROJECT_NAME_AND_PURPOSE': 'Ledger'})
    (mine / 'CLAUDE.md').write_bytes(b'@AGENTS.md\n@docs/STYLE.md\n')
    project_git(mine, 'add', 'CLAUDE.md')
    project_git(mine, 'commit', '-q', '-m', 'an import')
    said(install(mine, '--tier', 'prototype', '--force'))
    bad = check_since(mine)
    expect(bad.returncode != 0 and 'CLAUDE.md' in bad.stdout and '@docs/STYLE.md' in bad.stdout,
           'a project import line that the upgrade replaced must be reported: ' + bad.stdout + bad.stderr)


def case_notes_upgrade_plan_agrees_with_install(tmp):
    """--plan-upgrade and --install judge the same files the same way: where the plan says the install would stop, it does,
    and where it would not, it does not, including a retry after the package's AGENTS.md was already written."""
    values = {'PROJECT_NAME_AND_PURPOSE': 'Ledger'}
    states = {}
    states['filled'] = notes_project(tmp, 'agree-filled', values)
    states['untouched template'] = tmp / 'agree-template'
    states['untouched template'].mkdir()
    install(states['untouched template'], '--tier', 'notes')
    states['a different NOTES.md'] = notes_project(tmp, 'agree-other', values)
    (states['a different NOTES.md'] / 'NOTES.md').write_text("# The project's own NOTES.md\n")
    states['the same NOTES.md'] = notes_project(tmp, 'agree-copy', values)
    (states['the same NOTES.md'] / 'NOTES.md').write_bytes((states['the same NOTES.md'] / 'AGENTS.md').read_bytes())
    states['own AGENTS.md'] = tmp / 'agree-own'
    states['own AGENTS.md'].mkdir()
    (states['own AGENTS.md'] / 'AGENTS.md').write_text(OWN_AGENTS)
    install(states['own AGENTS.md'], '--tier', 'notes')
    retry = notes_project(tmp, 'agree-retry', values)
    record = (retry / '.guidance.json').read_bytes()
    said(install(retry, '--tier', 'prototype'))
    (retry / '.guidance.json').write_bytes(record)  # the run died before it wrote the new record
    states['the package\'s AGENTS.md already written'] = retry
    for label, target in states.items():
        plan = said(run_manage(root, '--plan-upgrade', str(target))).stdout
        for tier in ('prototype', 'internal'):
            dry = run_manage(root, '--install', str(target), '--tier', tier, '--dry-run')
            expect(('would stop' in plan) == (dry.returncode != 0),
                   f'{label}: the plan says {"" if "would stop" in plan else "not "}that the install would stop, but --install --tier {tier} --dry-run '
                   f'exited {dry.returncode}:\n{plan}\n{dry.stdout}{dry.stderr}')
    plan = said(run_manage(root, '--plan-upgrade', str(retry))).stdout
    expect("already the package's" in plan and 'left as it is' in plan and 'rename or move' not in plan.lower(),
           "--plan-upgrade after the package's AGENTS.md was written must say so and that NOTES.md is left as it is: " + plan)
    # The retry may choose another tier than the run that died: the tables are then written for the tier chosen.
    r = said(install(retry, '--tier', 'internal'))
    expect(r.returncode == 0 and 'NOTES.md was left as it is' in r.stdout and (retry / 'AGENTS.md').read_bytes() == fresh_file(tmp, 'AGENTS.md', '--tier', 'internal')
           and check(retry)[0], 'a retry with another tier must write the package\'s AGENTS.md for that tier: ' + r.stdout + r.stderr + check(retry)[1])
    down = notes_project(tmp, 'agree-retry-down', values)
    record = (down / '.guidance.json').read_bytes()
    said(install(down, '--tier', 'internal'))
    (down / '.guidance.json').write_bytes(record)
    r = said(install(down, '--tier', 'prototype'))
    expect(r.returncode == 0 and 'NOTES.md was left as it is' in r.stdout and (down / 'AGENTS.md').read_bytes() == fresh_file(tmp, 'AGENTS.md', '--tier', 'prototype'),
           'a retry with a lower tier than the run that died must write the package\'s AGENTS.md for that tier: ' + r.stdout + r.stderr)


def case_notes_upgrade_says_no_notes_md_is_written(tmp):
    """With the untouched template nothing is moved, so the plan, the dry-run and the install say that no NOTES.md is written,
    which is true whether or not the project has a NOTES.md of its own."""
    target = tmp / 'wording-own-notes-md'
    target.mkdir()
    install(target, '--tier', 'notes')
    (target / 'NOTES.md').write_text("# The project's own NOTES.md\n")
    plan = said(run_manage(root, '--plan-upgrade', str(target))).stdout
    dry = said(run_manage(root, '--install', str(target), '--tier', 'prototype', '--dry-run')).stdout
    out = said(install(target, '--tier', 'prototype')).stdout
    for what, text, said_it in (('--plan-upgrade', plan, 'no NOTES.md is written'), ('--dry-run', dry, 'no NOTES.md would be written'),
                                ('the install', out, 'no NOTES.md was written')):
        expect(said_it in text and not re.search(r'(?i)there (?:is|would be) no NOTES\.md|\bno NOTES\.md (?:exists|made)', text),
               f'{what} must say "{said_it}" and not that there is no NOTES.md: ' + text)
    expect((target / 'NOTES.md').read_text() == "# The project's own NOTES.md\n", "the project's own NOTES.md must be left as it is")


def case_notes_file_and_the_project_verifier(tmp):
    """What scripts/verify.py makes of a NOTES.md beside an installed package tier: it is a Markdown file of the project, so
    its placeholders are not counted (it is not an installed file) and its links are checked like any other file's."""
    target = notes_project(tmp, 'notes-verifier', NOTES_FILLED, NOTES_PROJECT_EXTRA)
    said(install(target, '--tier', 'prototype'))
    notes = (target / 'NOTES.md').read_bytes()
    expect(b'{{CUSTOM_VERSION}}' in notes and b'](SPEC.md)' in notes, 'the verifier case needs a placeholder and a link in NOTES.md')
    shown = {args: check(target, *args) for args in ((), ('--require', 'code'), ('--require', 'release'))}
    (target / 'NOTES.md').unlink()
    bare = {args: check(target, *args) for args in shown}
    expect(shown == bare, 'NOTES.md must change nothing in scripts/verify.py\'s verdict or placeholder count: ' + str(shown) + ' against ' + str(bare))
    expect(shown[()][0] and 'Placeholders: ' in shown[()][1], 'scripts/verify.py must pass with a NOTES.md holding a placeholder and a working link: ' + str(shown[()]))


def case_notes_carry_is_gone():
    """The notes are not parsed on upgrade, so none of the machinery that did so may come back."""
    names = manage_names()
    for name in ('parse_notes', 'carry_notes', 'carry_into_profile', 'kept_groups', 'carried_section', 'add_carried_section',
                 'notes_scaffolding', 'notes_lost', 'NOTES_CARRY_HEADING'):
        expect(name not in names, f'manage.py still defines {name}: nothing in a notes file is parsed on upgrade')
    source = (root / 'manage.py').read_text()
    expect(not re.search(r'(?i)carried into|carries? (?:its|their|the|your) (?:notes|values)', source),
           'manage.py still says that values are carried into the profile')
    readme = (root / 'README.md').read_text()
    expect(not re.search(r'(?i)carries? the values|keeps any line it cannot place', readme)
           and re.search(r'moves your notes file, unchanged, to `NOTES\.md`.*delete `NOTES\.md`', readme),
           'the README must say that a higher tier moves the notes file, unchanged, to NOTES.md, to be emptied into the profile and deleted')
    expect('stops if a different `NOTES.md` is already there; nothing is moved when the notes file was never filled in' in readme
           and 'stops if a `NOTES.md` is already there' not in readme,
           'the README must say that only a different NOTES.md stops the install, and that nothing is moved from an unfilled notes file')


def case_notes_outputs_never_promise_a_carry():
    expect(len(NOTES_OUTPUTS) > 25, f'the wording check saw only {len(NOTES_OUTPUTS)} outputs: the cases did not run')
    for text in NOTES_OUTPUTS:
        expect(not re.search(r'(?i)\bcarr(?:y|ied|ies|ying)\b', text), 'a notes command says values are carried: ' + text[:400])


def case_notes_downgrade_refused(tmp):
    for label, args in (('prototype', ('--tier', 'prototype')), ('enterprise', ('--tier', 'enterprise')), ('--all', ('--all',))):
        target = tmp / f'notes-down-{label.strip("-")}'
        target.mkdir()
        install(target, *args)
        before = tree_bytes(target)
        for extra in ((), ('--force',), ('--dry-run',)):
            r = run_manage(root, '--install', str(target), '--tier', 'notes', *extra)
            expect(r.returncode != 0 and "cannot downgrade to 'notes'" in r.stdout + r.stderr and tree_bytes(target) == before,
                   f"notes over a {label} install {' '.join(extra)} must be refused as a downgrade without changes: " + r.stdout + r.stderr)


def case_notes_checks(tmp):
    target = tmp / 'notes-checks'
    target.mkdir()
    install(target, '--tier', 'notes')
    before = tree_bytes(target)
    sync = run_manage(root, '--sync', str(target))
    expect(sync.returncode == 0 and 'Traceback' not in sync.stderr and tree_bytes(target) == before,
           '--sync must leave a notes install alone: ' + sync.stdout + sync.stderr)
    patch = tmp / 'notes.patch'
    plan = run_manage(root, '--plan-upgrade', str(target), '--patch', str(patch))
    expect(plan.returncode == 0 and 'nothing to upgrade' in plan.stdout and 'Traceback' not in plan.stderr
           and tree_bytes(target) == before and not patch.exists(),
           '--plan-upgrade must say a notes install has nothing to upgrade and write nothing: ' + plan.stdout + plan.stderr)
    proj = run_manage(root, '--project', str(target))
    expect(proj.returncode == 0 and 'PASS (notes install)' in proj.stdout and 'Placeholders: 9 remain' in proj.stdout,
           '--project must check a notes install structurally: ' + proj.stdout + proj.stderr)
    req = run_manage(root, '--project', str(target), '--require', 'code')
    expect(req.returncode != 0 and '9 placeholders remain in AGENTS.md' in req.stdout, '--require must fail on unfilled notes: ' + req.stdout)
    # The recorded tier decides how a directory is checked: a verifier the project brought is not the notes tier's.
    brought = tmp / 'notes-own-verifier'
    brought.mkdir()
    install(brought, '--tier', 'notes')
    (brought / 'scripts').mkdir()
    (brought / 'scripts' / 'verify.py').write_text('raise SystemExit(0)\n')
    for extra in (('--require', 'code'), ('--require', 'release')):
        own = run_manage(root, '--project', str(brought), *extra)
        expect(own.returncode != 0 and '9 placeholders remain in AGENTS.md' in own.stdout and 'FAIL (notes install)' in own.stdout,
               f"--project {' '.join(extra)} must check a notes install even where the project has its own scripts/verify.py: "
               + own.stdout + own.stderr)
    proto = tmp / 'notes-checks-prototype'
    proto.mkdir()
    install(proto, '--tier', 'prototype')
    expect(run_manage(root, '--project', str(proto)).returncode == 0 and run_manage(root, '--project', str(proto), '--require', 'code').returncode != 0,
           '--project on a package install must still run its scripts/verify.py')
    # The README quick start gives the notes tier the command that works from this checkout, and it does.
    quick = re.search(r'`(python3 manage\.py --project /path/to/project --require code)`|^\s+(python3 manage\.py --project /path/to/project --require code)$',
                      (root / 'README.md').read_text(), re.M)
    expect(quick, 'the README quick start must tell the notes tier how to check its AGENTS.md: python3 manage.py --project DIR --require code')
    if quick:
        args = shlex.split((quick[1] or quick[2]).replace('/path/to/project', str(brought)))[2:]
        unfilled = run_manage(root, *args)
        expect(unfilled.returncode != 0 and 'placeholders remain in AGENTS.md' in unfilled.stdout,
               'the README\'s notes command must fail on unfilled notes: ' + unfilled.stdout + unfilled.stderr)
        fill_notes(brought, {key: f'set {key.lower()}' for _, _, key in NOTES_LINES})
        expect(run_manage(root, *args).returncode == 0, 'the README\'s notes command must pass on filled notes')
    fill_notes(target, {key: f'set {key.lower()}' for _, _, key in NOTES_LINES})
    expect(run_manage(root, '--project', str(target), '--require', 'code').returncode == 0, '--require code must pass once the notes are filled')
    init_git(target, 'notes')
    chk = run_manage(root, '--check-upgrade', str(target), '--since', 'HEAD')
    expect(chk.returncode == 0 and 'nothing lost' in chk.stdout and 'Traceback' not in chk.stderr,
           '--check-upgrade must accept an unchanged notes install: ' + chk.stdout + chk.stderr)
    (target / 'AGENTS.md').write_text((target / 'AGENTS.md').read_text().replace('- Run locally: set run_command\n', ''))
    bad = run_manage(root, '--check-upgrade', str(target), '--since', 'HEAD')
    expect(bad.returncode != 0 and 'AGENTS.md' in bad.stdout and 'byte-identical' in bad.stdout and 'nothing lost' not in bad.stdout,
           '--check-upgrade missed a changed notes file: ' + bad.stdout)
    (target / 'CLAUDE.md').unlink()
    miss = run_manage(root, '--project', str(target))
    expect(miss.returncode != 0 and 'CLAUDE.md is missing' in miss.stdout, '--project must report a missing pointer: ' + miss.stdout)
    (target / 'AGENTS.md').unlink()
    miss = run_manage(root, '--project', str(target))
    expect(miss.returncode != 0 and 'AGENTS.md is missing' in miss.stdout, '--project must report a missing notes file: ' + miss.stdout)
    # A directory with neither a verifier nor a notes install still gets the old message.
    plain = tmp / 'notes-checks-plain'
    plain.mkdir()
    r = run_manage(root, '--project', str(plain))
    expect(r.returncode != 0 and 'has no scripts/verify.py' in r.stdout + r.stderr, '--project on a plain directory lost its message')
    # The template check keeps the tier a tier of its own, and one vocabulary with the profile.
    problems_found = []
    manage_names()['check_notes'](manifest, problems_found)
    expect(not problems_found, 'the template fails its own notes check: ' + str(problems_found))
    fresh = runpy.run_path(str(root / 'manage.py'))  # its own globals, so the cached namespace stays as shipped
    fresh['check_notes'].__globals__['NOTES_TIER_KEYS'] = fresh['NOTES_TIER_KEYS'] + ('NOT_A_PROFILE_KEY',)
    drifted = []
    fresh['check_notes'](manifest, drifted)
    expect(any('NOT_A_PROFILE_KEY' in p for p in drifted), 'the notes check must catch a key the profile does not have: ' + str(drifted))
    broken = json.loads(json.dumps(manifest))
    broken['files'].append({'path': 'x.md', 'kind': 'template', 'module': 'notes'})
    del broken['tiers']['notes']
    drifted = []
    manage_names()['check_notes'](broken, drifted)
    expect(len(drifted) == 2, 'the notes check must catch a missing tier and a notes module with files: ' + str(drifted))


def case_notes_renderer_is_shared():
    """The shipped tier and the harness's notes arm render with one function, and its output is pinned."""
    harness = runpy.run_path(str(root / 'maintainer' / 'run_scenario.py'))
    for name, names in (('manage.py', manage_names()), ('run_scenario.py', harness)):
        for values, text, dropped in PINNED_NOTES_CASES:
            got = names['render_notes'](dict(values))
            expect(got == (text, dropped), f'{name} render_notes changed its output for {sorted(values)[:3]}:\n{got[0]}')
    code = harness['render_notes'].__code__.co_filename
    expect(Path(code).resolve() == (root / 'manage.py').resolve(),
           f'run_scenario.py must use the renderer of manage.py, but its render_notes comes from {code}')
    expect((harness['NOTES_FILE'], harness['NOTES_POINTER']) == ('AGENTS.md', ('CLAUDE.md', '@AGENTS.md\n')),
           'the notes arm\'s file and pointer drifted')
    defined = {node.name for node in ast.parse((root / 'maintainer' / 'run_scenario.py').read_text()).body
               if isinstance(node, ast.FunctionDef)}
    assigned = {t.id for node in ast.parse((root / 'maintainer' / 'run_scenario.py').read_text()).body if isinstance(node, ast.Assign)
                for t in node.targets if isinstance(t, ast.Name)}
    expect('render_notes' not in defined and not {'NOTES_SECTIONS', 'NOTES_INTRO'} & assigned,
           'run_scenario.py must import the notes format from manage.py, not define its own copy')
    imported = [name for node in ast.walk(ast.parse((root / 'manage.py').read_text())) if isinstance(node, (ast.Import, ast.ImportFrom))
                for name in ([a.name for a in node.names] + [getattr(node, 'module', None) or ''])]
    expect(not [n for n in imported if 'maintainer' in n or 'run_scenario' in n], 'manage.py must not import from maintainer/: ' + str(imported))


def case_docs_only_covers_only_uninstalled_records(tmp):
    manage = runpy.run_path(str(root / 'manage.py'))
    outside, changed = manage['outside_docs_only'], manage['changed_paths']
    expect(outside(['MAINTAINING.md', 'CHANGELOG.md', 'maintainer/OPEN_WORK.md', 'maintainer/RESULTS.md']) == [],
           '--docs-only must cover the change log and top-level maintainer records')
    refused = ['AGENTS.md', 'README.md', 'docs/OPEN_WORK.md', 'docs/procedures/upgrade-guidance.md', 'manage.py',
               'scripts/verify.py', 'PACKAGE_MANIFEST.json', 'maintainer/test_install.py', 'maintainer/scenarios.json',
               'maintainer/roles/guidance-editor.md', 'maintainer/harness/score.py', 'maintainer/fixtures/web-app/README.md',
               'maintainer/OPEN_WORK.md.bak', 'xmaintainer/OPEN_WORK.md']
    expect(outside(['maintainer/OPEN_WORK.md'] + refused) == refused,
           '--docs-only must refuse installed files, code, roles, fixtures and look-alike paths: ' + str(outside(refused)))
    expect(outside(None) != [], '--docs-only must refuse when git cannot list the changes')
    expect(outside(['maintainer/SCENARIOS.md']) == ['maintainer/SCENARIOS.md'],
           '--docs-only must refuse the generated scenario catalog, which run_scenario.py --check reads')

    repo = tmp / 'docs-only-repo'
    (repo / 'maintainer').mkdir(parents=True)
    git = lambda *args, at=None: subprocess.run(['git', '-C', str(at or repo), '-c', 'user.name=t', '-c', 'user.email=t@example.invalid',
                                                 '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', *args], capture_output=True, text=True)
    expect(changed(repo) is None, 'changed_paths must return None outside a git repository')
    git('init', '-q', '-b', 'main')
    (repo / 'AGENTS.md').write_text('rules\n')
    (repo / 'MAINTAINING.md').write_text('log\n')
    git('add', '-A'), git('commit', '-q', '-m', 'base')
    git('checkout', '-q', '-b', 'change')
    (repo / 'MAINTAINING.md').write_text('log\nrow\n')
    git('commit', '-q', '-am', 'committed on the branch')
    expect(changed(repo) == ['MAINTAINING.md'], 'changed_paths must list a change committed on the branch: ' + str(changed(repo)))
    expect(outside(changed(repo)) == [], 'a committed MAINTAINING.md row alone is a documentation-only change')
    (repo / 'AGENTS.md').write_text('rules changed\n')
    (repo / 'maintainer' / 'NOTE.md').write_text('new\n')
    expect(changed(repo) == ['AGENTS.md', 'MAINTAINING.md', 'maintainer/NOTE.md'],
           'changed_paths must add uncommitted and untracked files: ' + str(changed(repo)))
    expect(outside(changed(repo)) == ['AGENTS.md'], 'an uncommitted AGENTS.md edit must be refused')

    moved = tmp / 'docs-only-move'
    (moved / 'maintainer').mkdir(parents=True)
    (moved / 'code dir').mkdir()
    (moved / 'code dir' / 'tested file.py').write_text('x = 1\n')
    (moved / 'maintainer' / 'KEEP.md').write_text('record\n')
    git('init', '-q', '-b', 'main', at=moved), git('add', '-A', at=moved), git('commit', '-q', '-m', 'base', at=moved)
    git('checkout', '-q', '-b', 'change', at=moved)
    git('mv', 'code dir/tested file.py', 'maintainer/MOVED.md', at=moved), git('commit', '-q', '-m', 'move code into the records', at=moved)
    expect(changed(moved) == ['code dir/tested file.py', 'maintainer/MOVED.md'] and outside(changed(moved)) == ['code dir/tested file.py'],
           'a file moved into maintainer/ must be refused through its old path, spaces intact: ' + str(changed(moved)))

    # The option itself, run on a scratch copy of the package: refuse a code change, accept a record change.
    copy = tmp / 'docs-only-package'
    shutil.copytree(root, copy, ignore=shutil.ignore_patterns('.git', '__pycache__', '.cache'))
    git('init', '-q', '-b', 'main', at=copy), git('add', '-A', at=copy), git('commit', '-q', '-m', 'base', at=copy)
    git('checkout', '-q', '-b', 'change', at=copy)
    with (copy / 'MAINTAINING.md').open('a') as log:
        log.write('| DOC-000 | 2026-01-01 | A record-only row. | None. |\n')
    own = lambda *args: subprocess.run([sys.executable, '-B', str(copy / 'manage.py'), *args], cwd=copy, capture_output=True, text=True)
    accepted = own('--docs-only')
    expect(accepted.returncode == 0 and 'not run (--docs-only)' in accepted.stdout,
           '--docs-only must pass a change to MAINTAINING.md alone: ' + (accepted.stdout + accepted.stderr)[-300:])
    with (copy / 'maintainer' / 'harness' / 'score.py').open('a') as code:
        code.write('\n# changed\n')
    refusing = own('--docs-only')
    expect(refusing.returncode != 0 and 'run without it for: maintainer/harness/score.py' in refusing.stdout + refusing.stderr,
           '--docs-only must refuse a code change: ' + (refusing.stdout + refusing.stderr)[-300:])

    r = run_manage(root, '--help')
    expect('--docs-only' in r.stdout, 'manage.py --help must list --docs-only')


def case_neutrality_and_sync_constants():
    forbidden = re.compile(r'(?i)\b(?:antigravity|agent-team|xhigh|read_file|view_file|auditor-advisor|'
                           r'hardware-auditor|mechanical-auditor|ux-designer|frontend-tester|FreeCADCmd)\b'
                           r'|tools/kicad|fabrication_export\.py')
    for entry in manifest['files']:
        path = entry['path']
        if not path.endswith('.md') or path == 'CLAUDE.md' or path.startswith(('.claude/', '.codex/', '.github/', '.agents/')):
            continue
        text = (root / path).read_text()
        if path == 'AGENTS.md':
            text = re.sub(r'^Tool files \([^)]*\).*$', '', text, flags=re.M)
        m = forbidden.search(text)
        expect(m is None, f'{path}: neutrality leak ({m.group(0)})' if m else '')
    manage_src = (root / 'manage.py').read_text()
    verify_src = (root / 'scripts' / 'verify.py').read_text()
    shared = ('SKILL_MARKER', 'AGENTS_TABLE_OPEN', 'FENCE_OPEN', 'LIST_ITEM', 'QUOTE_PREFIX', 'THEMATIC_BREAK',
              'ATX_HEADING', 'SETEXT_HEADING', 'LINK_LABEL', 'RAW_HTML', 'HTML_BLOCK_TAG', 'HTML_COMPLETE_TAG',
              'unfenced_lines', 'opening_fence', 'raw_html_end', 'container_line', 'starts_block',
              'reference_continuation', 'link_destination_end', 'reference_definition_end',
              'root_table_lines', 'agents_table_spans')
    definitions = []
    for source in (manage_src, verify_src):
        selected = {}
        for node in ast.parse(source).body:
            if isinstance(node, ast.FunctionDef) and node.name in shared:
                selected[node.name] = ast.dump(node, include_attributes=False)
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
                if name in shared:
                    selected[name] = ast.dump(node.value, include_attributes=False)
        definitions.append(selected)
    for name in shared:
        expect(name in definitions[0] and definitions[0][name] == definitions[1].get(name),
               f'scripts/verify.py {name} drifted from manage.py')


def table():
    sizes = {e['path']: e.get('bytes', 0) for e in manifest['files']}
    print('| Tier | Modules | Files | KB | Agent-facing prose KB | AGENTS.md bytes |')
    print('|---|---|---|---|---|---|')
    tooling = ('scripts/', '.claude/', '.codex/', '.github/', '.agents/', 'CLAUDE.md')
    with tempfile.TemporaryDirectory() as tmp:
        for tier, mods in manifest['tiers'].items():
            d = Path(tmp) / tier
            d.mkdir()
            install(d, '--tier', tier)
            files = [p for p, m in module_of.items() if m in mods]
            if not files:  # a tier with no packaged files (notes) is measured from what it writes
                files = [p.name for p in d.iterdir() if p.is_file() and p.name != '.guidance.json']
                sizes.update({p: (d / p).stat().st_size for p in files})
            prose = [p for p in files if p.endswith('.md') and not p.startswith(tooling) and p not in tooling]
            ag_bytes = (d / 'AGENTS.md').stat().st_size
            print(f"| {tier} | {', '.join(mods)} | {len(files)} | {sum(sizes.get(p, 0) for p in files) / 1024:.0f} | "
                  f"{sum(sizes.get(p, 0) for p in prose) / 1024:.0f} | {ag_bytes} |")
    print('\nFeatures add: ' + '; '.join(f"{f}: {', '.join(p for p, m in module_of.items() if m in mods)}"
                                       for f, mods in manifest['features'].items()))


def case_maintainer_role_rendering():
    render = runpy.run_path(str(root / 'manage.py'))['render_agent']
    for kind, edits, runs in (('implementer', True, True), ('tester', True, True),
                              ('inspector', False, True), ('reviewer', False, False)):
        role = dict(name='sample', title='Sample', description='A sample maintainer profile.', kind=kind)
        def profile(tool):
            return render(tool, 'maintainer/roles/sample.md', role, 'Inspect only synthetic data.')

        claude_tools = ['Read', 'Grep', 'Glob', 'Skill'] + (['Edit', 'Write'] if edits else []) + (['Bash'] if runs else [])
        expect(f'tools: {", ".join(claude_tools)}' in profile('claude').splitlines(), f'{kind}: Claude tool scope drift')

        copilot_tools = ['read', 'search'] + (['edit'] if edits else []) + (['execute'] if runs else [])
        copilot = profile('copilot').splitlines()
        expect({f'tools: {json.dumps(copilot_tools)}', 'strict-tools-list: true', 'include-custom-instructions: true'}
               <= set(copilot), f'{kind}: Copilot tool scope or instruction loading drift')

        agy_tools = ['read_file'] + (['write_file', 'edit_file'] if edits else []) + (['run_command'] if runs else [])
        agy = profile('antigravity').split('---\n')[1].splitlines()
        expect([line.removeprefix('  - ') for line in agy if line.startswith('  - ')] == agy_tools and
               {'model: inherit', 'subagent: true', f'mainAgent: {str(not edits).lower()}',
                f'commandExecutionPolicy: {"sandbox" if runs else "off"}'} <= set(agy),
               f'{kind}: Antigravity role visibility, tools, or command policy drift')

        codex = tomllib.loads(profile('codex'))
        expect(codex.get('features') == (None if runs else {'shell_tool': False}), f'{kind}: Codex shell scope drift')


def main():
    if '--table' in sys.argv:
        table()
        return
    skipped = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for case in (
            case_tiers,
            case_policy,
            case_selective_skills_and_sync,
            case_generated_tables_and_enterprise,
            case_generated_table_boundaries,
            case_list_fence_table_boundaries,
            case_guardrails,
            case_exclusions_deps_rename_docs_timeouts,
            case_reference_differences_gate,
            case_recorded_exclusions_and_walk_skips,
            case_require_placeholders_and_exclusions,
            case_tools_and_default_and_broken,
            case_agent_team_interop,
            case_v4_upgrade,
            case_v3_to_v4_upgrade,
            case_v2_to_v4_upgrade,
            case_reinstall_dry_run_and_refresh,
            case_notes_tier_files,
            case_notes_tier_listing,
            case_notes_tier_tools,
            case_notes_tier_reinstall,
            case_notes_upgrade_moves_the_file,
            case_notes_upgrade_replaces_the_untouched_template,
            case_notes_upgrade_never_overwrites_notes_md,
            case_notes_upgrade_interrupted,
            case_notes_upgrade_keeps_project_agents,
            case_notes_upgrade_wording,
            case_notes_upgrade_spares_a_project_scratch_name,
            case_notes_upgrade_ownership_outlives_the_first_upgrade,
            case_notes_upgrade_check_in_a_subdirectory,
            case_notes_upgrade_check_reports_a_lost_pointer_edit,
            case_notes_upgrade_plan_agrees_with_install,
            case_notes_upgrade_says_no_notes_md_is_written,
            case_notes_file_and_the_project_verifier,
            case_notes_downgrade_refused,
            case_notes_checks,
            case_docs_only_covers_only_uninstalled_records,
        ):
            if case(tmp) is False:
                skipped.append(case.__name__)
    case_maintainer_role_rendering()
    case_notes_renderer_is_shared()
    case_notes_carry_is_gone()
    case_notes_outputs_never_promise_a_carry()
    case_neutrality_and_sync_constants()
    if problems:
        print('\n'.join(problems))
        sys.exit(1)
    suffix = f" ({len(skipped)} skipped: {', '.join(skipped)})" if skipped else ''
    print('Install tests OK: tiers, design policy, selective skills & sync, generated tables & enterprise rows, guardrails, '
          'exclusions/deps/timeouts/docs mode, the reference differences gate, walk skips, tools & defaults, maintainer roles, agent-team interop, '
          'v4/v3/v2 upgrades, the notes tier, the documentation-only check, and neutrality.'
          + suffix)


if __name__ == '__main__':
    main()
