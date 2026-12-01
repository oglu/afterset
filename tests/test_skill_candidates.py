"""Offline checks for portable, isolated skill candidate artifacts."""
import hashlib
import json
from pathlib import Path
import zipfile

import pytest

from scripts.build_skill_candidates import NAMES, SOURCE, build


def test_skill_packages_are_portable_and_deterministic(tmp_path):
    first, second = tmp_path / 'first', tmp_path / 'second'
    build(first)
    build(second)
    assert json.loads((first / 'manifest.json').read_text())['status'] == 'candidate-unverified'
    assert {p.name for p in (first / 'plugin' / 'skills').iterdir()} == set(NAMES)
    for name in NAMES:
        left, right = first / f'{name}.zip', second / f'{name}.zip'
        assert hashlib.sha256(left.read_bytes()).digest() == hashlib.sha256(right.read_bytes()).digest()
        with zipfile.ZipFile(left) as archive:
            members = archive.namelist()
            assert f'{name}/SKILL.md' in members
            assert all(p.startswith(f'{name}/') and '..' not in Path(p).parts for p in members)
            assert all(item.date_time == (1980, 1, 1, 0, 0, 0) for item in archive.infolist())
            for member in members:
                relative = Path(member).relative_to(name)
                assert archive.read(member) == (first / 'plugin' / 'skills' / name / relative).read_bytes()
            archive.extractall(tmp_path / 'independent' / name)
            entry = (tmp_path / 'independent' / name / name / 'SKILL.md').read_text()
            assert entry.startswith(f'---\nname: {name}\n')
            from scripts.build_skill_candidates import LINK
            for link in LINK.findall(entry):
                assert (tmp_path / 'independent' / name / name / link).is_file()


def test_packager_refuses_nonempty_destination_and_symlink_sources(tmp_path, monkeypatch):
    destination = tmp_path / 'nonempty'
    destination.mkdir()
    (destination / 'keep').write_text('unchanged')
    with pytest.raises(ValueError):
        build(destination)
    assert (destination / 'keep').read_text() == 'unchanged'
    source = tmp_path / 'sources'
    source.mkdir()
    for name in NAMES:
        (source / name).mkdir()
        (source / name / 'SKILL.md').write_text('[ref](../references/shared.md)')
    (source / 'references').mkdir()
    (source / 'references' / 'shared.md').symlink_to(SOURCE / 'references' / 'shared.md')
    monkeypatch.setattr('scripts.build_skill_candidates.SOURCE', source)
    with pytest.raises(ValueError):
        build(tmp_path / 'output')


def test_native_claude_staging_removes_real_mcp_and_requires_synthetic_fixture(tmp_path):
    from scripts.conversation_eval.native import stage_claude
    root = tmp_path / 'scratch'
    staged = stage_claude(root, 'afterset_eval_0123456789abcdef', '/synthetic/claude')
    plugin = Path(staged['plugin'])
    assert not (plugin / '.mcp.json').exists()
    assert not (plugin / '.codex-plugin').exists()
    assert json.loads((plugin / '.claude-plugin' / 'plugin.json').read_text())['name'] == 'afterset-eval-0123456789abcdef'
    config = json.loads((root / 'synthetic-mcp.json').read_text())
    assert list(config['mcpServers']) == [staged['server']]
    assert {'--restricted', '--strict-mcp-config', '--no-session-persistence'} <= set(staged['command'])
    assert '--dangerously-skip-permissions' not in staged['command']
    assert staged['status'] == 'unverified'
    with pytest.raises(ValueError):
        stage_claude(tmp_path / 'other', 'afterset', '/synthetic/claude')
    with pytest.raises(ValueError):
        stage_claude(root, 'afterset_eval_0123456789abcdef', '/synthetic/claude')


def test_workflow_guide_equals_packaged_skill_and_never_opens_personal_stores(tmp_path, monkeypatch):
    from afterset import connection
    from afterset.guides import get_workflow_guide

    def deny(*args, **kwargs):
        raise AssertionError('Guide accessed a personal store')

    monkeypatch.setattr(connection, 'connect', deny)
    output = tmp_path / 'artifacts'
    build(output)
    for workflow in ('review', 'record', 'troubleshoot'):
        guide = get_workflow_guide(workflow)
        folder = output / 'plugin' / 'skills' / f'afterset-{workflow}'
        assert guide['entry'] == (folder / 'SKILL.md').read_text()
        assert guide['delivery'] == 'mcp_guide'
        assert set(guide['references']) == {p.relative_to(folder).as_posix() for p in (folder / 'references').glob('*.md')}
        for path, contents in guide['references'].items():
            assert contents == (folder / path).read_text()
    with pytest.raises(ValueError):
        get_workflow_guide('../personal')


def test_claude_protocol_rejects_wrong_discovery_and_attributes_native_events(tmp_path):
    from queue import Queue
    from scripts.conversation_eval.claude_native import RestrictedClaude, score_native_scope

    client = object.__new__(RestrictedClaude)
    plugin = tmp_path / 'plugin'
    reference = plugin / 'skills' / 'afterset-review' / 'references' / 'shared.md'
    reference.parent.mkdir(parents=True)
    reference.write_text('synthetic')
    client.staged = {'server': 'afterset_eval_0123456789abcdef', 'skills': list(NAMES), 'plugin': str(plugin)}
    client.expected = {'get_workflow_guide'}
    client.events = []
    client.send = lambda payload: None
    client.control = lambda subtype, timeout: {'commands': [], 'current_permission_mode': 'dontAsk'}
    with pytest.raises(RuntimeError, match='skill inventory'):
        client.preflight(1)

    client.queue = Queue()
    for event in [
        {'type': 'assistant', 'message': {'content': [
            {'type': 'tool_use', 'id': 's', 'name': 'Skill', 'input': {'skill': 'afterset-eval-0123456789abcdef:afterset-review'}},
            {'type': 'tool_use', 'id': 'r', 'name': 'Read', 'input': {'file_path': str(reference)}},
            {'type': 'tool_use', 'id': 'm', 'name': 'mcp__afterset_eval_0123456789abcdef__get_workflow_guide', 'input': {'workflow': 'review'}},
        ]}},
        {'type': 'user', 'message': {'content': [
            {'type': 'tool_result', 'tool_use_id': 's'},
            {'type': 'tool_result', 'tool_use_id': 'r', 'is_error': True},
            {'type': 'tool_result', 'tool_use_id': 'm'},
        ]}},
        {'type': 'result', 'result': 'synthetic reply', 'is_error': False},
    ]:
        client.queue.put(event)
    response, _, skills, reads, mcp, native = client.turn('synthetic prompt', 1, 3)
    assert response == 'synthetic reply' and skills == ['afterset-eval-0123456789abcdef:afterset-review']
    assert not reads
    assert native == [{'turn': 3, 'tool': 'Skill', 'target': skills[0], 'outcome': 'success'},
                      {'turn': 3, 'tool': 'Read', 'target': 'afterset-review/references/shared.md', 'outcome': 'error'}]
    assert mcp == [{'tool': 'get_workflow_guide', 'arguments': {'workflow': 'review'}, 'outcome': 'success'}]
    assert score_native_scope('no_use', {'checks': {}, 'overall': 'needs_semantic_review'}, native)['overall'] == 'fail'

    client.queue = Queue()
    client.queue.put({'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'id': 's', 'name': 'Skill',
        'input': {'skill': 'afterset-eval-0123456789abcdef:afterset-review'}}]}})
    client.queue.put({'type': 'result', 'result': 'incomplete', 'is_error': False})
    with pytest.raises(RuntimeError, match='tool results unavailable'):
        client.turn('synthetic prompt', 1)


def test_codex_native_canaries_and_skill_inventory_fail_closed(tmp_path):
    from scripts.conversation_eval.codex_native import canaries, skills_inventory

    cwd = tmp_path / 'workspace'
    cwd.mkdir()
    outside = tmp_path / 'outside'
    candidates = {name: cwd / '.agents' / 'skills' / name / 'SKILL.md' for name in NAMES}

    class Client:
        def __init__(self, responses):
            self.responses = iter(responses)
            self.calls = []
        def request(self, method, args, timeout):
            self.calls.append((method, args))
            return next(self.responses)

    client = Client([{'exitCode': 0, 'stdout': 'synthetic-inside'}, {'exitCode': 1, 'stdout': '', 'stderr': 'Operation not permitted'},
                     {'exitCode': 0, 'stdout': '000'}])
    assert canaries(client, cwd, outside, 5)['credential_environment_absent'] == 'pass'
    assert all(method == 'command/exec' and args['permissionProfile'] == 'afterset-native-eval'
               for method, args in client.calls)
    unsafe = Client([{'exitCode': 0, 'stdout': 'synthetic-inside'}, {'exitCode': 0, 'stdout': 'synthetic-outside'}])
    with pytest.raises(RuntimeError, match='Outside read canary'):
        canaries(unsafe, cwd, outside, 5)
    inherited = Client([{'exitCode': 0, 'stdout': 'synthetic-inside'}, {'exitCode': 1, 'stdout': '', 'stderr': 'Permission denied'},
                        {'exitCode': 0, 'stdout': '100'}])
    with pytest.raises(RuntimeError, match='environment isolation'):
        canaries(inherited, cwd, outside, 5)
    inventory = [{'name': n, 'path': str(p), 'enabled': True} for n, p in candidates.items()]
    inventory.append({'name': 'outside', 'path': '/outside/SKILL.md', 'enabled': True})
    client = Client([{'data': [{'cwd': str(cwd), 'errors': [], 'skills': inventory}]}])
    assert skills_inventory(client, cwd, candidates, 5) == ['/outside/SKILL.md']
    inventory[0]['enabled'] = False
    client = Client([{'data': [{'cwd': str(cwd), 'errors': [], 'skills': inventory}]}])
    with pytest.raises(RuntimeError, match='inventory differs'):
        skills_inventory(client, cwd, candidates, 5)


def test_codex_native_trace_attributes_reads_and_rejects_other_actions(tmp_path):
    from scripts.conversation_eval.codex_native import verify_native_trace

    root = tmp_path / 'skills'
    target = root / 'afterset-review' / 'references' / 'analysis.md'
    target.parent.mkdir(parents=True)
    target.write_text('synthetic')
    event = {'method': 'item/completed', 'params': {'threadId': 't', 'turnId': 'u', 'item': {
        'type': 'commandExecution', 'cwd': str(root), 'status': 'completed', 'exitCode': 0,
        'commandActions': [{'type': 'read', 'path': str(target)}]}}}
    evidence = verify_native_trace([event], 't', 'u', [], 'synthetic', root, 2)
    assert evidence == [{'turn': 2, 'path': 'afterset-review/references/analysis.md', 'status': 'completed', 'exit_code': 0}]
    event['params']['item']['commandActions'] = [{'type': 'search', 'path': str(target)}]
    with pytest.raises(RuntimeError, match='Unverified native command'):
        verify_native_trace([event], 't', 'u', [], 'synthetic', root, 2)
    event['params']['item']['commandActions'] = [{'type': 'read', 'path': str(tmp_path / 'outside')}]
    with pytest.raises(RuntimeError, match='Unexpected native read'):
        verify_native_trace([event], 't', 'u', [], 'synthetic', root, 2)


def test_codex_native_trace_requires_matching_arguments_and_receipts(tmp_path):
    from copy import deepcopy
    from scripts.conversation_eval.codex_native import verify_native_trace

    root = tmp_path / 'skills'
    root.mkdir()
    call = {'tool': 'get_workflow_guide', 'arguments': {'workflow': 'review'},
            'outcome': 'success', 'result': {'workflow': 'review'}}
    item = {'type': 'mcpToolCall', 'server': 'synthetic', 'tool': call['tool'], 'arguments': call['arguments'],
            'status': 'completed', 'result': {'structuredContent': call['result'], 'content': []}}
    event = {'method': 'item/completed', 'params': {'threadId': 't', 'turnId': 'u', 'item': item}}
    check = lambda entry, observed: verify_native_trace([entry], 't', 'u', [observed], 'synthetic', root, 0)
    assert check(event, call) == []
    malformed = deepcopy(event)
    malformed['params']['item']['arguments'] = {'workflow': 'record'}
    with pytest.raises(RuntimeError, match='arguments mismatch'):
        check(malformed, call)
    missing = deepcopy(event)
    missing['params']['item']['result'] = {'content': []}
    with pytest.raises(RuntimeError, match='result not delivered'):
        check(missing, call)
    text = deepcopy(event)
    text['params']['item']['result'] = {'content': [{'type': 'text', 'text': '{"workflow":"review"}'}]}
    assert check(text, call) == []
    mismatch = deepcopy(event)
    mismatch['params']['item']['result']['structuredContent'] = {'workflow': 'record'}
    with pytest.raises(RuntimeError, match='result mismatch'):
        check(mismatch, call)
    failed_call = {**call, 'outcome': 'error'}
    failed = deepcopy(event)
    failed['params']['item']['status'] = 'failed'
    failed['params']['item']['result'] = None
    failed['params']['item']['error'] = {'message': 'synthetic rejection'}
    assert check(failed, failed_call) == []
    failed['params']['item']['error'] = None
    with pytest.raises(RuntimeError, match='error not delivered'):
        check(failed, failed_call)
