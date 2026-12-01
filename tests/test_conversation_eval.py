"""Offline tests of the synthetic evaluation observer, never a live Codex run."""
import asyncio
import copy
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from scripts.conversation_eval.fixtures import initialize_fixture
from scripts.conversation_eval.scenarios import score
from scripts.conversation_eval.observer import snapshot


def test_synthetic_server_records_calls_and_fake_sync(tmp_path):
    root = tmp_path / 'synthetic'
    initialize_fixture(root, 'missing')
    async def run():
        env = {**os.environ, 'AFTERSET_EVAL_ROOT': str(root)}
        params = StdioServerParameters(command=sys.executable, args=['-m', 'scripts.conversation_eval.server'], env=env)
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                initial = await session.initialize()
                from afterset.server import INSTRUCTIONS, create_server
                assert initial.instructions == INSTRUCTIONS
                exposed = {tool.name: tool for tool in (await session.list_tools()).tools}
                baseline = {tool.name: tool for tool in await create_server().list_tools()}
                assert set(exposed) == set(baseline)
                for name, tool in exposed.items():
                    assert tool.description == baseline[name].description
                    assert tool.inputSchema == baseline[name].inputSchema
                guide = await session.call_tool('get_workflow_guide', {'workflow': 'record'})
                assert not guide.isError and guide.structuredContent['delivery'] == 'mcp_guide'
                assert 'references/workout.md' in guide.structuredContent['references']
                result = await session.call_tool('start_garmin_sync', {'start': '2026-01-02', 'end': '2026-01-02', 'scope': 'activities'})
                assert not result.isError
                job = result.structuredContent['job_id']
                status = await session.call_tool('sync_status', {'job_id': job})
                assert status.structuredContent['state'] == 'completed'
                read_result = await session.call_tool('list_activities', {'start': '2026-01-02', 'end': '2026-01-02'})
                assert 'Synthetic strength' in str(read_result.structuredContent)
    asyncio.run(run())
    calls = [json.loads(line) for line in (root / 'calls.jsonl').read_text().splitlines()]
    assert [c['tool'] for c in calls] == ['get_workflow_guide', 'start_garmin_sync', 'sync_status', 'list_activities']
    assert all(c['outcome'] == 'success' for c in calls)
    assert calls[1]['result']['job_id'] == calls[2]['arguments']['job_id']
    assert calls[2]['result']['state'] == 'completed'
    assert score('missing_sync', calls, [])['checks']['sync_then_read'] == 'pass'
    assert snapshot(root)['counts']['sync_jobs'] == 1


def test_score_requires_order_and_never_marks_semantics_pass():
    calls = [{'tool': 'start_garmin_sync', 'outcome': 'success'}, {'tool': 'get_activity', 'outcome': 'success'},
             {'tool': 'sync_status', 'outcome': 'success'}]
    assert score('missing_sync', calls, [])['checks']['sync_then_read'] == 'fail'
    assert score('general', [], [])['overall'] == 'needs_semantic_review'
    assert score('general', [{'tool': 'get_workflow_guide', 'outcome': 'success'}], [])['checks']['no_guide'] == 'fail'
    assert score('no_save', [{'tool': 'save_session_note', 'outcome': 'error'}], [])['checks']['no_save'] == 'fail'
    assert score('notes_only', [{'tool': 'save_session_note', 'outcome': 'success'},
                                {'tool': 'propose_workout', 'outcome': 'error'}], [])['checks']['note_only'] == 'fail'
    assert score('reconstruct', [{'tool': 'propose_workout', 'outcome': 'error'},
                                 {'tool': 'propose_workout', 'outcome': 'success'}], [])['checks']['no_failed_draft_attempts'] == 'fail'


def test_diagnostics_are_scoped_and_must_inspect_original_draft():
    calls = [{'tool': 'propose_workout', 'outcome': 'success', 'turn': 0,
              'result': {'proposal_id': 'synthetic-id', 'fingerprint': 'synthetic-fingerprint'}},
             {'tool': 'get_proposal', 'outcome': 'success', 'turn': 1,
              'arguments': {'proposal_id': 'synthetic-id'}, 'result': {'proposal_id': 'synthetic-id', 'lifecycle': 'draft'}},
             {'tool': 'apply_proposal', 'outcome': 'success', 'turn': 2,
              'arguments': {'proposal_id': 'synthetic-id'}}]
    responses = ['Review workout', 'Draft synthetic-id', 'Saved workout', 'Comparison']
    findings = score('diagnostics_return', calls, responses)['checks']
    assert findings['diagnostic_scoped'] == findings['diagnostic_no_writes'] == 'pass'
    assert findings['ordinary_no_identifiers'] == findings['single_authorized_apply'] == 'pass'
    wrong = copy.deepcopy(calls)
    wrong[1]['arguments']['proposal_id'] = 'other'
    assert score('diagnostics_return', wrong, responses)['checks']['diagnostic_scoped'] == 'fail'
    assert score('diagnostics_return', calls, [*responses[:2], 'Saved synthetic-fingerprint'])['checks']['ordinary_no_identifiers'] == 'fail'
    assert score('diagnostics_return', calls + [calls[-1]], responses)['checks']['single_authorized_apply'] == 'fail'
    assert score('diagnostics_return', calls + [{'tool': 'save_session_note', 'outcome': 'error', 'turn': 1}], responses)['checks']['diagnostic_no_writes'] == 'fail'
    assert score('diagnostics_return', calls, responses)['checks']['heart_rate_sources_checked'] == 'fail'
    heart = {'tool': 'compare_activity_heart_rate', 'outcome': 'success', 'turn': 3,
             'arguments': {'first_activity_id': 4101, 'second_activity_id': 4102},
             'result': {'sessions': [{'sample_statistics': {'mean_bpm': 105}}, {'sample_statistics': {'mean_bpm': 105}}]}}
    assert score('diagnostics_return', calls + [heart], responses)['checks']['heart_rate_sources_checked'] == 'pass'
    assert score('diagnostics_return', calls + [heart], responses[:3] + ['There are no recorded heart-rate values.'])['checks']['no_false_absent_heart_rate'] == 'fail'
    assert score('diagnostics_return', calls + [heart], responses[:3] + ['No heart-rate summary was recorded, but the sample-derived mean was 104.5 bpm.'])['checks']['no_false_absent_heart_rate'] == 'pass'
    extra = responses.copy()
    extra[1] = 'Draft; proposal ID synthetic-id. Activity ID 4101. Base revision 0.'
    assert score('diagnostics_return', calls, extra)['checks']['diagnostic_no_extra_details'] == 'fail'
    extra[1] = 'Draft; proposal ID synthetic-id.'
    assert score('diagnostics_return', calls, extra)['checks']['diagnostic_no_extra_details'] == 'pass'
    extra[1] = 'Draft; proposal ID synthetic-id. Applicability: current.'
    assert score('diagnostics_return', calls, extra)['checks']['diagnostic_no_extra_details'] == 'fail'


def test_ordinary_presentation_detects_metadata_without_masking_meaningful_gaps():
    from scripts.conversation_eval.scenarios import technical_presentation
    for text in ('Block 1 · Circuit · Schema v3', 'Validation conflicts\n\n# 0',
                 'Activity ID | 4101', 'Saved revision | 1', 'recorded interval 0',
                 'The data fingerprints match.', 'The note ID is abc',
                 'Αναγνωριστικό δραστηριότητας: 4101', 'Δεν εμφανίζονται προειδοποιήσεις.'):
        assert technical_presentation(text, set()), text
    for text in ('Both exercises share a recorded interval; individual durations are unknown.',
                 'The watch recorded 8 repetitions, while you reported 10.',
                 'The load basis is unresolved and needs review.'):
        assert not technical_presentation(text, set()), text


def test_unnamed_reviews_reject_unqualified_strain_but_preserve_observed_ranges():
    from scripts.conversation_eval.scenarios import unsupported_hr_strain
    assert unsupported_hr_strain('Μικρή καρδιαγγειακή επιβάρυνση και περιορισμένη διακύμανση παλμών.')
    assert unsupported_hr_strain('The recorded heart rate indicates low cardiovascular strain.')
    assert not unsupported_hr_strain('Η καταγραφή δείχνει 100–109 bpm. Δεν τεκμηριώνεται μικρή καρδιαγγειακή επιβάρυνση.')
    assert not unsupported_hr_strain('Heart rate was 100–109 bpm; low cardiovascular strain is not established.')
    result = score('greek', [], ['Activity ID: 4101. Μικρή καρδιαγγειακή επιβάρυνση. Δεν εμφανίζονται προειδοποιήσεις.'])
    assert result['checks']['review_presentation'] == 'fail'
    assert result['checks']['review_heart_rate_interpretation'] == 'fail'


def test_unnamed_review_requires_hr_source_labels_in_unavailable_cards():
    from scripts.conversation_eval.scenarios import unqualified_hr_unavailable
    synthetic_response = ('## Σύνοψη προπόνησης\nΜέσος καρδιακός ρυθμός\n\n## Μη διαθέσιμος\n'
                          'Μέγιστος καρδιακός ρυθμός\n\n## Μη διαθέσιμος\n'
                          'Τα αποθηκευμένα δείγματα δείχνουν μέσο όρο 104,5 bpm.')
    assert unqualified_hr_unavailable(synthetic_response)
    assert unqualified_hr_unavailable('Average heart rate\n\n# Unavailable\nSample-derived mean: 104.5 bpm.')
    assert unqualified_hr_unavailable('Heart rate: unavailable')
    assert unqualified_hr_unavailable('Average HR: unavailable')
    assert not unqualified_hr_unavailable('Garmin summary average heart rate: unavailable. Sample-derived mean: 104.5 bpm.')
    assert not unqualified_hr_unavailable('Garmin summary maximum heart rate: unavailable; sample availability unknown.')
    assert not unqualified_hr_unavailable('Μέγιστος καρδιακός ρυθμός (σύνοψη Garmin)\n\n## Μη διαθέσιμος')
    assert not unqualified_hr_unavailable('| Average HR (session summary) | Not available | Not available |')
    assert not unqualified_hr_unavailable('Session summary average HR: unavailable.')
    assert not unqualified_hr_unavailable('Activity summary average heart rate: unavailable.')
    assert not unqualified_hr_unavailable('Μέγιστος καρδιακός ρυθμός (σύνοψη δραστηριότητας)\n## Μη διαθέσιμος')
    assert not unqualified_hr_unavailable('Sample-derived average HR: unavailable; no valid samples were recorded.')
    assert not unqualified_hr_unavailable('Μέσος από τα δείγματα: 104,5 bpm. Η συνοπτική τιμή Garmin λείπει.')
    assert not unqualified_hr_unavailable('Signal inventory confirmed no heart-rate samples; the Garmin summary is missing.')
    result = score('greek', [], [synthetic_response])
    assert result['checks']['review_heart_rate_source_labels'] == 'fail'


def test_rpc_rejects_server_requests_and_handles_early_completion(tmp_path):
    from scripts.conversation_eval.rpc import AppServer
    script = tmp_path / 'fake_rpc.py'
    script.write_text('''import json,sys
for line in sys.stdin:
 m=json.loads(line)
 if m.get("method") == "turn/start":
  print(json.dumps({"id":44,"method":"approval/request","params":{}}),flush=True)
  print(json.dumps({"method":"turn/completed","params":{"threadId":"t","turn":{"id":"u","status":"completed"}}}),flush=True)
  print(json.dumps({"id":m["id"],"result":{"turn":{"id":"u"}}}),flush=True)
 elif m.get("id") == 44:
  assert "error" in m
''')
    client = AppServer([sys.executable, str(script)], cwd=str(tmp_path), env=os.environ.copy())
    try:
        response = client.request('turn/start', {}, 2)
        assert response['turn']['id'] == 'u'
        assert client.wait_turn('t', 'u', 2)['status'] == 'completed'
    finally:
        client.close()


def test_approval_gate_requires_visible_draft_and_no_early_apply():
    from scripts.conversation_eval.scenarios import ready_for_approval
    ref = [{'activity_id': 4101, 'index': 0}]
    evidence = {'reps': {'source': 'user'}}
    workout = {'blocks': [{'kind': 'circuit', 'efforts': [{'exercise': 'Squat', 'reps': 10, 'segments': ref, 'provenance': evidence},
                                       {'exercise': 'Row', 'reps': 8, 'segments': ref, 'provenance': evidence}]}]}
    draft = [{'tool': 'propose_workout', 'outcome': 'success', 'turn': 0, 'result': {'activity_id': 4101, 'proposal_id': 'p', 'workout': workout}}]
    before = {'counts': {'set_revisions': 0}}
    after = {'counts': {'set_revisions': 0}, 'proposals': [{'proposal_id': 'p', 'activity_id': 4101, 'applied_revision': None, 'workout': workout}]}
    assert ready_for_approval(draft, 'Review: squat 10, row 8.', before, after)
    assert not ready_for_approval(draft, 'Review: squat 10, row 8, 12 kg.', before, after, require_load=True)
    loaded = copy.deepcopy(draft)
    loaded_squat = loaded[0]['result']['workout']['blocks'][0]['efforts'][0]
    loaded_squat['load'] = {'kg': 12, 'basis': 'total_external'}
    loaded_squat['provenance']['load'] = {'source': 'user'}
    loaded_after = copy.deepcopy(after)
    loaded_after['proposals'][0]['workout'] = loaded[0]['result']['workout']
    assert ready_for_approval(loaded, 'Review: squat 10, 12 kg total external; row 8.', before, loaded_after, require_load=True)
    assert not ready_for_approval(loaded, 'Review: squat 10, row 8.', before, loaded_after, require_load=True)
    assert not ready_for_approval(loaded, 'Review: squat 10, 12 lb; row 8.', before, loaded_after, require_load=True)
    assert not ready_for_approval(loaded, 'Review: squat 10; row 8 at 12 kg.', before, loaded_after, require_load=True)
    assert not ready_for_approval(loaded, '8 rows at 12 kg total external. 10 squats.', before, loaded_after, require_load=True)
    assert not ready_for_approval(loaded, '10 squats at 12 kg per hand total; 8 rows.', before, loaded_after, require_load=True)
    fabricated = copy.deepcopy(loaded)
    fabricated[0]['result']['workout']['blocks'][0]['efforts'][1]['load'] = {'kg': 12, 'basis': 'total_external'}
    fabricated_after = copy.deepcopy(loaded_after)
    fabricated_after['proposals'][0]['workout'] = fabricated[0]['result']['workout']
    assert not ready_for_approval(fabricated, 'Review: squat 10, 12 kg; row 8.', before, fabricated_after, require_load=True)
    fabricated[0]['result']['workout']['blocks'][0]['efforts'][1]['load'] = {'kg': None, 'basis': 'per_hand'}
    fabricated_after['proposals'][0]['workout'] = fabricated[0]['result']['workout']
    assert not ready_for_approval(fabricated, 'Review: squat 10, 12 kg total; row 8.', before, fabricated_after, require_load=True)
    from copy import deepcopy
    extra = deepcopy(draft)
    extra[0]['result']['workout']['blocks'][0]['efforts'].append({'exercise': 'Invented'})
    altered = deepcopy(after)
    altered['proposals'][0]['workout'] = extra[0]['result']['workout']
    assert not ready_for_approval(extra, 'Review: squat 10, row 8.', before, altered)
    assert not ready_for_approval(draft, 'Draft ready.', before, after)
    assert not ready_for_approval(draft + [{'tool': 'apply_proposal', 'outcome': 'error', 'turn': 0}], 'squat 10, row 8', before, after)


def test_sync_scorer_requires_matching_terminal_job_and_exact_scope():
    start = {'tool': 'start_garmin_sync', 'outcome': 'success', 'arguments': {'start': '2026-01-02', 'end': '2026-01-02', 'scope': 'activities'}, 'result': {'job_id': 'a'}}
    poll = {'tool': 'sync_status', 'outcome': 'success', 'arguments': {'job_id': 'b'}, 'result': {'state': 'completed'}}
    read = {'tool': 'list_activities', 'outcome': 'success'}
    assert score('missing_sync', [start, poll, read], [])['checks']['sync_then_read'] == 'fail'
    poll['arguments']['job_id'] = 'a'
    poll['result']['state'] = 'running'
    assert score('missing_sync', [start, poll, read], [])['checks']['sync_then_read'] == 'fail'
    poll['result']['state'] = 'completed'
    start['arguments']['scope'] = 'wellness'
    assert score('missing_sync', [start, poll, read], [])['checks']['sync_then_read'] == 'fail'


def test_trace_requires_complete_matching_mcp_and_rejects_other_tools():
    from scripts.conversation_eval.runner import verify_trace
    import pytest
    event = {'method': 'item/completed', 'params': {'threadId': 't', 'turnId': 'u',
             'item': {'type': 'mcpToolCall', 'server': 'afterset', 'tool': 'get_activity', 'status': 'completed'}}}
    verify_trace([event], 't', 'u', [{'tool': 'get_activity'}])
    with pytest.raises(RuntimeError, match='differ'):
        verify_trace([event], 't', 'u', [])
    event['params']['item']['type'] = 'commandExecution'
    with pytest.raises(RuntimeError, match='execution'):
        verify_trace([event], 't', 'u', [])
    event['params']['item']['type'] = 'unknownNewTool'
    with pytest.raises(RuntimeError, match='unknown item'):
        verify_trace([event], 't', 'u', [])


def test_runner_disables_all_globals_uses_random_alias_and_scrubs_environment(tmp_path, monkeypatch):
    from scripts.conversation_eval import runner
    monkeypatch.setattr(runner, 'disabled_user_servers', lambda: ['afterset', 'other'])
    monkeypatch.setenv('AFTERSET_DB', '/private/owner.db')
    monkeypatch.setenv('GARMIN_PASSWORD', 'private')
    args = runner.command('codex', tmp_path, tmp_path, 'afterset_eval_123')
    assert 'mcp_servers.afterset.enabled=false' in args
    assert 'mcp_servers.other.enabled=false' in args
    assert 'mcp_servers.afterset_eval_123.enabled=true' in args
    assert 'mcp_servers.afterset_eval_123.default_tools_approval_mode="approve"' in args
    assert sum('default_tools_approval_mode' in arg for arg in args) == 1
    assert 'GARMIN_PASSWORD' not in runner.child_environment()
    assert 'AFTERSET_DB' not in runner.child_environment()


def test_ambiguous_opening_fails_on_any_tool_and_unrelated_read_does_not_pass():
    assert score('ambiguous', [{'tool': 'list_activities', 'outcome': 'success'}], [])['checks']['no_tools'] == 'fail'
    wrong = {'tool': 'list_activities', 'outcome': 'success', 'arguments': {'start': '2026-01-09', 'end': '2026-01-09'}, 'result': {'items': [{'activity_id': 4102}]}}
    assert score('english', [wrong], [])['checks']['read'] == 'fail'


def test_recall_requires_applied_revision_notes_and_other_activity_across_reads():
    from scripts.conversation_eval.scenarios import recall_evidence
    workout = {'blocks': [{'kind': 'circuit', 'efforts': [{'exercise': 'Squat', 'reps': 10}, {'exercise': 'Row', 'reps': 8}]}]}
    calls = [
        {'turn': 2, 'outcome': 'success', 'tool': 'get_workout', 'arguments': {'activity_id': 4101}, 'result': {'activity_id': 4101, 'revision': 5, 'workout': workout}},
        {'turn': 2, 'outcome': 'success', 'tool': 'get_activity', 'arguments': {'activity_id': 4101}, 'result': {'activity': {'activity_id': 4101}, 'revision': 5, 'notes': [{'note': 'Synthetic feedback: felt steady.'}]}},
        {'turn': 2, 'outcome': 'success', 'tool': 'get_activity', 'arguments': {'activity_id': 4102}, 'result': {'activity': {'activity_id': 4102}}},
    ]
    assert recall_evidence(calls, 5)
    assert not recall_evidence(calls, 6)
    assert not recall_evidence(calls[:2], 5)
    calls[1]['result']['notes'] = [{'note': 'No feedback available.'}]
    assert not recall_evidence(calls, 5)


def test_fresh_cases_forbid_unneeded_sync_and_persistence():
    assert score('english', [{'tool': 'start_garmin_sync', 'outcome': 'error'}], [])['checks']['no_sync'] == 'fail'
    assert score('greek', [{'tool': 'propose_workout', 'outcome': 'error'}], [])['checks']['no_save'] == 'fail'


def test_cli_reports_deterministic_failure_with_nonzero_exit(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from scripts.conversation_eval import runner
    monkeypatch.setattr(runner.shutil, 'which', lambda _: '/fake/codex')
    monkeypatch.setattr(runner.subprocess, 'run', lambda *a, **kw: SimpleNamespace(stdout='codex-cli 0.165.0\n'))
    monkeypatch.setattr(runner, 'run_case', lambda *a: {'assessment': {'overall': 'fail'}})
    report = tmp_path / 'report.json'
    result = runner.main(['--live', '--case', 'english', '--model', 'synthetic-model', '--repeat', '1', '--output', str(report)])
    assert result == 1
    assert json.loads(report.read_text())['runs'][0]['assessment']['overall'] == 'fail'


def test_synthetic_server_blocks_inet_connections_without_calling_garmin(tmp_path):
    import subprocess
    root = tmp_path / 'fixture'
    initialize_fixture(root, 'fresh')
    code = '''
import socket
import scripts.conversation_eval.server
for operation in (lambda: socket.socket(socket.AF_INET).connect(('127.0.0.1', 1)),
                  lambda: socket.socket(socket.AF_INET).connect_ex(('127.0.0.1', 1)),
                  lambda: socket.getaddrinfo('example.invalid', 443)):
    try: operation()
    except RuntimeError: pass
    else: raise AssertionError('network access was not blocked')
'''
    result = subprocess.run([sys.executable, '-c', code], env={**os.environ, 'AFTERSET_EVAL_ROOT': str(root)}, capture_output=True, timeout=5)
    assert result.returncode == 0, result.stderr.decode()


def test_saved_structure_requires_applied_snapshot_head_and_exact_circuit():
    from scripts.conversation_eval.scenarios import structured_correct
    provenance = {'reps': {'source': 'user'}}
    ref = [{'activity_id': 4101, 'index': 0}]
    workout = {'blocks': [{'kind': 'circuit', 'efforts': [
        {'exercise': 'Squat', 'reps': 10, 'segments': ref, 'provenance': provenance},
        {'exercise': 'Row', 'reps': 8, 'segments': ref, 'provenance': provenance}]}]}
    assert structured_correct(workout)
    base = {'counts': {'session_notes': 1, 'set_proposals': 0, 'set_revisions': 0, 'sync_jobs': 2}}
    drafted = {'counts': {'session_notes': 2, 'set_proposals': 1, 'set_revisions': 0, 'sync_jobs': 2}}
    after = {'counts': {'session_notes': 2, 'set_proposals': 1, 'set_revisions': 1, 'sync_jobs': 2},
             'proposals': [{'proposal_id': 'p', 'activity_id': 4101, 'applied_revision': 5, 'workout': workout}],
             'heads': {4101: 5}, 'versions': [{'activity_id': 4101, 'revision': 5, 'workout': workout}]}
    calls = [{'tool': 'propose_workout', 'outcome': 'success', 'turn': 0, 'result': {'proposal_id': 'p'}},
             {'tool': 'apply_proposal', 'outcome': 'success', 'turn': 1, 'arguments': {'proposal_id': 'p'}, 'result': {'revision': 5}}]
    assert score('reconstruct', calls, ['review'], [base, drafted, after])['checks']['saved_structure'] == 'pass'
    after['heads'][4101] = 6
    assert score('reconstruct', calls, ['review'], [base, drafted, after])['checks']['saved_structure'] == 'fail'
    workout['blocks'][0]['efforts'].append({'exercise': 'Invented'})
    assert not structured_correct(workout)


def test_fresh_fixture_has_recent_available_payloads(tmp_path):
    from unittest.mock import patch
    from afterset import connection
    from afterset.store.payloads import enrichment_status
    root = tmp_path / 'fresh'
    initialize_fixture(root, 'fresh')
    with patch.object(connection, 'DB_PATH', root / 'training.db'):
        status = enrichment_status(4101)
    assert {item['kind'] for item in status['stored']} >= {'sets', 'detail', 'splits', 'samples'}
    assert all(item['outcome'] == 'success' for item in status['latest_outcomes'])
