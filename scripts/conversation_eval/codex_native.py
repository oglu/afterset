"""Opt-in native Codex skill evaluation in a verified synthetic sandbox."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile

from scripts.build_skill_candidates import NAMES, ROOT, SOURCE, build
from .fixtures import initialize_fixture
from .observer import snapshot
from .rpc import AppServer
from .runner import _calls, _inventory, _response, child_environment, command
from .scenarios import CASES, PERSISTENCE, SYNCS, ready_for_approval, score

PROFILE = 'afterset-native-eval'


def source_fingerprints():
    digest = hashlib.sha256()
    for path in sorted(SOURCE.rglob('*.md')):
        digest.update(path.relative_to(SOURCE).as_posix().encode() + b'\0' + path.read_bytes() + b'\0')
    return {'guides_sha256': digest.hexdigest(),
            'server_sha256': hashlib.sha256((ROOT / 'afterset/server.py').read_bytes()).hexdigest(),
            'scenario_sha256': hashlib.sha256((ROOT / 'scripts/conversation_eval/scenarios.py').read_bytes()).hexdigest(),
            'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}


def initialize(client, timeout):
    client.request('initialize', {'clientInfo': {'name': 'afterset-native-eval', 'version': '1'},
                                  'capabilities': {'experimentalApi': True}}, timeout)
    client.notify('initialized')


def skills_inventory(client, cwd, candidates, timeout):
    response = client.request('skills/list', {'cwds': [str(cwd)], 'forceReload': True}, timeout)
    entries = response.get('data') or []
    if len(entries) != 1 or entries[0].get('cwd') != str(cwd) or entries[0].get('errors'):
        raise RuntimeError('Skill inventory unavailable')
    skills = entries[0].get('skills') or []
    if any(not isinstance(skill.get('enabled'), bool) for skill in skills):
        raise RuntimeError('Skill inventory unavailable')
    enabled = [s for s in skills if s['enabled']]
    expected = {name: str(path) for name, path in candidates.items()}
    local_skills = [s for s in enabled if s.get('path') in expected.values()]
    local = {s.get('name'): s.get('path') for s in local_skills}
    if len(local_skills) != len(NAMES) or local != expected:
        raise RuntimeError('Candidate skill inventory differs')
    return sorted({s['path'] for s in enabled if s.get('path') not in expected.values()})


def canaries(client, cwd, outside, timeout):
    inside = cwd / 'isolation-canary.txt'
    inside.write_text('synthetic-inside')
    outside.write_text('synthetic-outside')
    def cat(path):
        return client.request('command/exec', {'command': ['/bin/cat', str(path)], 'cwd': str(cwd),
                              'permissionProfile': PROFILE, 'timeoutMs': 5000, 'outputBytesCap': 1024}, timeout)
    allowed, denied = cat(inside), cat(outside)
    if allowed.get('exitCode') != 0 or allowed.get('stdout') != 'synthetic-inside':
        raise RuntimeError('Candidate read canary failed')
    if (denied.get('exitCode') == 0 or denied.get('stdout')
            or not any(term in (denied.get('stderr') or '').casefold() for term in ('permission denied', 'operation not permitted'))):
        raise RuntimeError('Outside read canary failed')
    script = '/usr/bin/printenv PATH >/dev/null || exit 2; for n in OPENAI_API_KEY ANTHROPIC_API_KEY CODEX_HOME; do if /usr/bin/printenv "$n" >/dev/null; then printf 1; else printf 0; fi; done'
    environment = client.request('command/exec', {'command': ['/bin/sh', '-c', script], 'cwd': str(cwd),
                                 'permissionProfile': PROFILE, 'timeoutMs': 5000, 'outputBytesCap': 3}, timeout)
    if environment.get('exitCode') != 0 or environment.get('stdout') != '000':
        raise RuntimeError('Command environment isolation failed')
    return {'inside_read': 'pass', 'outside_denied': 'pass', 'credential_environment_absent': 'pass'}


def verify_native_trace(events, thread, turn, calls, server, skill_root, turn_index):
    """Verify calls and emit only bounded, candidate-relative command evidence."""
    observed, evidence = [], []
    root = skill_root.resolve()
    for event in events:
        params = event.get('params') or {}
        if event.get('method') != 'item/completed' or params.get('threadId') != thread or params.get('turnId') != turn:
            continue
        item = params.get('item') or {}
        kind = item.get('type')
        if kind == 'mcpToolCall':
            if item.get('server') != server:
                raise RuntimeError('Unexpected MCP server call')
            observed.append(item)
        elif kind == 'commandExecution':
            actions = item.get('commandActions') or []
            if not actions or any(a.get('type') != 'read' for a in actions):
                raise RuntimeError('Unverified native command')
            for action in actions:
                path = Path(action.get('path') or '')
                path = path if path.is_absolute() else Path(item.get('cwd') or root) / path
                path = path.resolve()
                if not path.is_relative_to(root):
                    raise RuntimeError('Unexpected native read')
                evidence.append({'turn': turn_index, 'path': path.relative_to(root).as_posix(),
                                 'status': item.get('status'), 'exit_code': item.get('exitCode')})
        elif kind not in {'userMessage', 'agentMessage', 'reasoning', 'plan'}:
            raise RuntimeError('Unexpected execution item')
    if [item.get('tool') for item in observed] != [call['tool'] for call in calls]:
        raise RuntimeError('Native and synthetic MCP traces differ')
    for item, call in zip(observed, calls):
        if item.get('arguments') != call.get('arguments'):
            raise RuntimeError('MCP arguments mismatch')
        result = item.get('result') or {}
        if call.get('outcome') == 'success':
            if item.get('status') != 'completed' or result.get('isError') is True:
                raise RuntimeError('MCP result not delivered')
            expected = call.get('result')
            if 'structuredContent' in result and result['structuredContent'] is not None:
                if result['structuredContent'] != expected:
                    raise RuntimeError('MCP result mismatch')
            else:
                decoded = []
                for content in result.get('content') or []:
                    if isinstance(content, dict) and content.get('type') == 'text':
                        try:
                            decoded.append(json.loads(content.get('text', '')))
                        except (ValueError, TypeError):
                            pass
                if expected not in decoded:
                    raise RuntimeError('MCP result not delivered')
        elif call.get('outcome') == 'error':
            error = item.get('error') or {}
            failed = item.get('status') == 'failed' and bool(error.get('message'))
            explicit_error = result.get('isError') is True and bool(result.get('content'))
            if not failed and not explicit_error:
                raise RuntimeError('MCP error not delivered')
        else:
            raise RuntimeError('Unknown MCP observer outcome')
    return evidence


def run_case(case, model, timeout, codex, explicit_skill=None):
    with tempfile.TemporaryDirectory(prefix='afterset-codex-native-') as directory:
        scratch = Path(directory).resolve()
        cwd = scratch / 'workspace'
        cwd.mkdir()
        fixture = scratch / 'observer'
        initialize_fixture(fixture, CASES[case]['fixture'])
        build(scratch / 'artifacts')
        skill_root = cwd / '.agents' / 'skills'
        skill_root.parent.mkdir()
        shutil.copytree(scratch / 'artifacts' / 'plugin' / 'skills', skill_root)
        candidates = {name: skill_root / name / 'SKILL.md' for name in NAMES}
        server = 'afterset_eval_' + secrets.token_hex(8)
        argv = command(codex, scratch, fixture, server)
        paths = {':root': 'deny', ':minimal': 'read', str(cwd): 'read'}
        table = '{' + ','.join(f'{json.dumps(key)}={json.dumps(value)}' for key, value in paths.items()) + '}'
        argv += ['-c', f'permissions.{PROFILE}.filesystem={table}', '-c', f'permissions.{PROFILE}.network.enabled=false',
                 '-c', 'features.shell_tool=true', '-c', 'features.skip_host_skill_discovery=false',
                 '-c', 'shell_environment_policy.inherit="none"',
                 '-c', 'shell_environment_policy.set={PATH="/usr/bin:/bin"}']
        client, calls, responses, evidence = None, [], [], []
        snapshots, sent, offset, inventory, stage = [snapshot(fixture)], [], 0, {}, 'initial_inventory'
        try:
            client = AppServer(argv, cwd=str(cwd), env=child_environment())
            initialize(client, timeout)
            outside = skills_inventory(client, cwd, candidates, timeout)
            if any(not Path(path).is_absolute() for path in outside):
                raise RuntimeError('Unsafe outside skill path')
            client.close()
            client = None
            override = 'skills.config=[' + ','.join('{path=' + json.dumps(path) + ',enabled=false}' for path in outside) + ']'
            client = AppServer(argv + ['-c', override], cwd=str(cwd), env=child_environment())
            initialize(client, timeout)
            if skills_inventory(client, cwd, candidates, timeout):
                raise RuntimeError('Outside skills remain enabled')
            stage = 'isolation_canaries'
            canary = canaries(client, cwd, scratch / 'outside-canary.txt', timeout)
            def thread_start():
                started = client.request('thread/start', {'cwd': str(cwd), 'ephemeral': True, 'environments': [],
                    'runtimeWorkspaceRoots': [], 'approvalPolicy': 'never', 'permissions': PROFILE,
                    'model': model, 'config': {'project_doc_max_bytes': 0}}, timeout)
                if (started.get('activePermissionProfile', {}).get('id') != PROFILE or not started['thread'].get('ephemeral')
                    or started.get('cwd') != str(cwd) or started.get('approvalPolicy') != 'never'
                    or started.get('instructionSources') != [] or started.get('runtimeWorkspaceRoots') != []):
                    raise RuntimeError('Native thread isolation failed')
                if skills_inventory(client, cwd, candidates, timeout):
                    raise RuntimeError('Outside skills remain enabled')
                return started, _inventory(client, started['thread']['id'], timeout, server)
            stage = 'thread_preflight'
            started, inventory = thread_start()
            thread = started['thread']['id']
            approval_turn = 2 if case == 'diagnostics_return' else 1
            for index, prompt in enumerate(CASES[case]['turns']):
                if case in ('reconstruct', 'reconstruct_load', 'diagnostics_return') and index == approval_turn:
                    if not ready_for_approval(calls, responses[0], snapshots[0], snapshots[1], require_load=case == 'reconstruct_load'):
                        break
                    if case == 'diagnostics_return' and (snapshots[1] != snapshots[2] or
                            any(c.get('turn') == 1 and c['tool'] in SYNCS | PERSISTENCE for c in calls)):
                        break
                if case in ('reconstruct', 'reconstruct_load', 'diagnostics_return') and index == approval_turn + 1:
                    started, _ = thread_start()
                    thread = started['thread']['id']
                stage = f'turn_{index}'
                inputs = [{'type': 'text', 'text': prompt, 'text_elements': []}]
                if index == 0 and explicit_skill:
                    name = 'afterset-' + explicit_skill
                    inputs.append({'type': 'skill', 'name': name, 'path': str(candidates[name])})
                sent.append(prompt)
                turn = client.request('turn/start', {'threadId': thread, 'cwd': str(cwd), 'environments': [], 'input': inputs}, timeout)['turn']['id']
                client.wait_turn(thread, turn, timeout)
                new_calls, offset = _calls(fixture, offset, index)
                calls.extend(new_calls)
                evidence.extend(verify_native_trace(client.events, thread, turn, new_calls, server, skill_root, index))
                responses.append(_response(client.events, thread, turn))
                snapshots.append(snapshot(fixture))
            assessment = score(case, calls, responses, snapshots)
            if case in ('no_use', 'general', 'ambiguous') and (evidence or explicit_skill):
                assessment['checks']['no_unrequested_native_skill'] = 'fail'
                assessment['overall'] = 'fail'
            return {'case': case, 'requested_model': model, 'actual_model': started.get('model'),
                    'inventory': inventory, 'canaries': canary, 'explicit_skill': explicit_skill,
                    'calls': calls, 'responses': responses, 'snapshots': snapshots,
                    'activation': {'attached': explicit_skill, 'candidate_reads': evidence,
                        'entrypoint_loading': 'observed' if any(e['path'].endswith('/SKILL.md') and e['exit_code'] == 0 and e['status'] == 'completed' for e in evidence) else 'unverified',
                        'reference_loading': 'observed' if any('/references/' in e['path'] and e['exit_code'] == 0 and e['status'] == 'completed' for e in evidence) else 'unverified'},
                    'assessment': assessment, 'hosted_chatgpt': 'unverified'}
        except Exception as exc:
            known = {'Skill inventory unavailable', 'Candidate skill inventory differs', 'Unsafe outside skill path',
                     'Outside skills remain enabled', 'Candidate read canary failed', 'Outside read canary failed',
                     'Command environment isolation failed', 'Native thread isolation failed',
                     'Unexpected MCP server call', 'Unverified native command', 'Unexpected native read',
                     'Unexpected execution item', 'Native and synthetic MCP traces differ',
                     'MCP result not delivered', 'MCP result mismatch', 'MCP arguments mismatch', 'MCP error not delivered',
                     'Unknown MCP observer outcome', 'Unexpected active MCP servers; refusing model turn',
                     'Synthetic MCP tool inventory differs; refusing model turn', 'App-server operation timed out',
                     'Codex turn did not complete successfully'}
            return {'case': case, 'requested_model': model, 'inventory': inventory, 'calls': calls,
                    'responses': responses, 'failure_stage': stage,
                    'failure': str(exc) if type(exc) is RuntimeError and str(exc) in known else type(exc).__name__,
                    'activation': 'unverified', 'assessment': {'overall': 'unverified', 'semantic_review': 'unverified'}}
        finally:
            if client is not None:
                client.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--case', choices=sorted(CASES), required=True)
    parser.add_argument('--model', required=True)
    parser.add_argument('--skill', choices=('review', 'record', 'troubleshoot'), help='Explicit native skill input; omit to test implicit selection')
    parser.add_argument('--timeout', type=int, default=90, choices=range(10, 181))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not args.live:
        parser.error('Pass --live to authorize bounded model calls')
    codex = shutil.which('codex')
    if not codex:
        parser.error('Codex CLI is unavailable')
    version = subprocess.run([codex, '--version'], capture_output=True, text=True, check=True, timeout=10).stdout.strip()
    if version != 'codex-cli 0.165.0':
        parser.error('Revalidate isolation for this Codex CLI version')
    with args.output.open('x', encoding='utf-8') as out:
        report = run_case(args.case, args.model, args.timeout, codex, args.skill)
        report['client_version'] = version
        report['source_fingerprints'] = source_fingerprints()
        json.dump(report, out, indent=2, ensure_ascii=False)
    print(f'Wrote synthetic Codex native report to {args.output}; semantic review remains unverified.')
    return 1 if report['assessment']['overall'] in ('unverified', 'fail') else 0


if __name__ == '__main__':
    raise SystemExit(main())
