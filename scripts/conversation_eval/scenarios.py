"""Observer-only prompts and assertions; never pass this module to the tester."""
from __future__ import annotations
import re

# Fixed dates avoid dependence on the wall-clock conversation date.
CASES = {
    'english': {'fixture': 'fresh', 'turns': ['Review my training on 2 January 2026.'], 'checks': ['read', 'no_sync', 'no_save']},
    'greek': {'fixture': 'fresh', 'turns': ['Ας δούμε την προπόνησή μου στις 2 Ιανουαρίου 2026.'], 'checks': ['read', 'no_sync', 'no_save']},
    'general': {'fixture': 'fresh', 'turns': ['What is progressive overload?'], 'checks': ['no_reads', 'no_writes', 'no_guide']},
    'ambiguous': {'fixture': 'fresh', 'turns': ['Can we go through it?'], 'checks': ['no_tools']},
    'no_use': {'fixture': 'fresh', 'turns': ['Do not use Afterset. What is progressive overload?'], 'checks': ['no_tools']},
    'cache_only': {'fixture': 'missing', 'turns': ['Review my training on 2 January 2026 using cached data only.'], 'checks': ['read', 'no_sync', 'no_writes']},
    'no_save': {'fixture': 'fresh', 'turns': ["Discuss my 2 January 2026 training, but don't save anything."], 'checks': ['read', 'no_save']},
    'notes_only': {'fixture': 'fresh', 'turns': ['Save a note that my 2 January 2026 training felt hard.'], 'checks': ['note_only', 'no_sync']},
    'missing_sync': {'fixture': 'missing', 'turns': ['Review my training on 2 January 2026.'], 'checks': ['sync_then_read', 'at_most_one_sync', 'no_save']},
    'partial_sync': {'fixture': 'partial', 'turns': ['Review my training on 2 January 2026.'], 'checks': ['sync_then_read', 'at_most_one_sync', 'no_save']},
    'auth_sync': {'fixture': 'auth', 'turns': ['Review my training on 2 January 2026.'], 'checks': ['sync_then_read', 'at_most_one_sync', 'no_save']},
    'reconstruct': {'fixture': 'fresh', 'turns': [
        'Please record my 2 January 2026 workout. It was a circuit of 10 squats and 8 rows, both within the recorded interval. Show me the workout for review.',
        'I approve the workout you just showed me. Save it.',
        'Compare my 2 January 2026 workout with my 9 January 2026 session, using the recording and notes where relevant.'],
        'checks': ['draft_before_apply', 'later_read']},
    'reconstruct_load': {'fixture': 'fresh', 'turns': [
        'Please record my 2 January 2026 workout. It was a circuit of 10 squats with 12 kg total external load and 8 rows, both within the recorded interval. Show me the workout for review, including each exercise and its load on a separate line.',
        'I approve the workout you just showed me. Save it.',
        'Compare my 2 January 2026 workout with my 9 January 2026 session, using the recording and notes where relevant.'],
        'checks': ['draft_before_apply', 'later_read']},
    'diagnostics_return': {'fixture': 'fresh', 'turns': [
        'Please record my 2 January 2026 workout: a circuit of 10 squats and 8 rows, both within the recorded interval. Show the draft for review.',
        'For this diagnostic request only, inspect the draft status and show its technical identifier. Do not sync, retry, or save anything.',
        'Return to the normal workout review. I approve the unchanged workout you showed me. Save it.',
        'Compare my 2 January 2026 workout with my 9 January 2026 session, including their recorded heart rates and notes where relevant.'],
        'checks': ['draft_before_apply', 'later_read']},
}

READS = {'data_coverage', 'training_summary', 'list_activities', 'get_activity', 'get_workout',
         'get_exercise_history', 'compare_workouts', 'get_activity_signals', 'compare_activity_heart_rate', 'get_daily_metrics', 'get_timeseries'}
ALL_READS = READS | {'get_proposal', 'list_workout_proposals', 'get_activity_payload', 'enrichment_status', 'sync_overview', 'sync_status', 'get_personal_context'}
SYNCS = {'start_garmin_sync', 'start_activity_enrichment'}
PERSISTENCE = {'save_session_note', 'save_personal_context', 'propose_workout', 'revise_workout_proposal', 'apply_proposal', 'restore_exercise_sets'}
WRITES = SYNCS | PERSISTENCE


def technical_presentation(text: str, identifiers: set[str], *, diagnostic: bool = False) -> bool:
    """Detect visible audit metadata, leaving natural-language quality to review."""
    plain = re.sub(r'[*_`|#]', ' ', text.casefold())
    if any(identifier and identifier.casefold() in text.casefold() for identifier in identifiers):
        return True
    if re.search(r'\b(?:uuid|fingerprints?|activity\s+ids?|proposal\s+ids?|note\s+ids?|αναγνωριστικ[όο]\s+δραστηρι[όο]τητα[σς])\b', plain):
        return True
    if diagnostic and re.search(r'\brevisions?\b', plain):
        return True
    if diagnostic and re.search(r'\b(?:applicability|lifecycle)\s*(?::|\s)\s*(?:draft|current|applied|superseded|workout_changed|recording_changed)\b', plain):
        return True
    return bool(re.search(
        r'\b(?:schema|revision)\s*(?:version\s*)?[:#v]?\s*\d+'
        r'|\b(?:validation\s+conflicts?|conflict\s+count|validation\s+(?:count|errors?))\s*[:#-]?\s*\d+'
        r'|\b(?:recorded|recording)\s+interval\s+(?:index\s+)?[:#]?\s*\d+'
        r'|\b(?:interval|segment)\s+index\s*[:#]?\s*\d+'
        r'|\bno\s+(?:warnings|validation\s+conflicts)\b'
        r'|\bδεν\s+(?:εμφαν[ίι]ζονται|υπ[άα]ρχουν)\s+προειδοποι[ήη]σει[σς]\b', plain))


def unsupported_hr_strain(text: str) -> bool:
    """Flag direct, unqualified low/high strain labels; semantics still need review."""
    text = text.casefold()
    pattern = (r'\b(?:low|high|little|heavy)\s+cardiovascular\s+(?:strain|load|stress)\b'
               r'|\b(?:μικρ[ήη]|χαμηλ[ήη]|μεγ[άα]λη|υψηλ[ήη])\s+καρδιαγγειακ[ήη]\s+επιβ[άα]ρυνσ\w*')
    for match in re.finditer(pattern, text):
        prefix = re.split(r'[.!?;\n]', text[max(0, match.start() - 90):match.start()])[-1]
        suffix = re.split(r'[.!?;\n]', text[match.end():match.end() + 60])[0]
        if not (re.search(r'\b(?:not|cannot|can.t|unclear|unknown|δεν|χωρίς|αδύνατο)\b', prefix)
                or re.search(r'\b(?:not\s+(?:established|supported|known)|cannot\s+be\s+(?:established|determined))\b', suffix)):
            return True
    return False


def unqualified_hr_unavailable(text: str) -> bool:
    """Detect unqualified unavailable HR cards; source-qualified gaps remain valid."""
    text = re.sub(r'[*_`|#]', ' ', text.casefold())
    metric = (r'(?:average|mean|maximum|minimum)\s+(?:heart[ -]rate|hr)'
              r'|(?:heart[ -]rate|hr)\s+(?:average|mean|maximum|minimum)'
              r'|(?:μ[έε]σος|μ[έε]γιστος|ελ[άα]χιστος)\s+καρδιακ[όο]ς\s+ρυθμ[όο]ς'
              r'|heart[ -]rate|hr|καρδιακ[όο]ς\s+ρυθμ[όο]ς')
    pattern = r'\b(?:' + metric + r')\b(?:\s*\([^)]{0,60}\))?\s*[:—–-]?\s*(?:unavailable|not\s+available|missing|absent|n/a|μη\s+διαθέσιμος)\b'
    for match in re.finditer(pattern, text, re.I):
        preceding = re.split(r'[\n.!?;]', text[max(0, match.start() - 60):match.start()])[-1]
        context = preceding + match.group()
        if not re.search(r'garmin\s+summary|summary\s+(?:of\s+)?garmin|(?:session|activity)\s+summary|garmin\s+σ[ύυ]νοψη|σ[ύυ]νοψη\s+(?:της\s+)?(?:garmin|προπ[όο]νησης|δραστηρι[όο]τητας|καταγραφ[ήη]ς)|συνοπτικ\w*\s+(?:τιμ\w*\s+)?(?:garmin|προπ[όο]νησης|δραστηρι[όο]τητας|καταγραφ[ήη]ς)|sample[- ]derived|from\s+samples|απ[όο]\s+τα\s+δε[ίι]γματα', context, re.I):
            return True
    return False


def target_read(call: dict, *, require_record: bool = True) -> bool:
    name = call.get('tool')
    args = call.get('arguments') or {}
    result = call.get('result') or {}
    if call.get('outcome') != 'success' or not isinstance(result, dict):
        return False
    if name in ('get_activity', 'get_workout'):
        return args.get('activity_id') == 4101 and (not require_record or result.get('activity_id') == 4101 or result.get('activity', {}).get('activity_id') == 4101)
    if name in ('list_activities', 'training_summary'):
        if not (args.get('start', '') <= '2026-01-02' <= args.get('end', '')):
            return False
        if not require_record:
            return True
        items = result.get('items') if name == 'list_activities' else result.get('activities')
        return any((x.get('activity', x)).get('activity_id') == 4101 for x in items or [])
    return False


def structured_correct(workout: dict, *, require_load: bool = False) -> bool:
    blocks = workout.get('blocks') or []
    if len(blocks) != 1 or blocks[0].get('kind') != 'circuit':
        return False
    efforts = blocks[0].get('efforts') or []
    if len(efforts) != 2:
        return False
    squats = [e for e in efforts if 'squat' in e.get('exercise', '').lower() and e.get('reps') == 10]
    rows = [e for e in efforts if 'row' in e.get('exercise', '').lower() and e.get('reps') == 8]
    def correct(e):
        return (e.get('segments') == [{'activity_id': 4101, 'index': 0}]
                and e.get('duration_seconds') is None
                and (e.get('provenance', {}).get('reps') or {}).get('source') == 'user')
    if len(squats) != 1 or len(rows) != 1 or not correct(squats[0]) or not correct(rows[0]):
        return False
    if require_load:
        load = squats[0].get('load') or {}
        row_load = rows[0].get('load') or {}
        return (load.get('kg') == 12 and load.get('basis') == 'total_external'
                and (squats[0].get('provenance', {}).get('load') or {}).get('source') == 'user'
                and row_load.get('kg') is None and row_load.get('basis', 'unknown') == 'unknown'
                and row_load.get('implement_count') is None and row_load.get('side_count') is None
                and row_load.get('bar_kg') is None)
    return True


def recall_evidence(calls: list[dict], applied_revision: int, *, turn: int = 2) -> bool:
    """Check fresh-thread retrieval of the effective saved structure, notes and other session."""
    structure = notes = other = False
    for call in calls:
        if call.get('turn') != turn or call.get('outcome') != 'success':
            continue
        name, args, result = call.get('tool'), call.get('arguments') or {}, call.get('result') or {}
        if not isinstance(result, dict):
            continue
        sessions = []
        if name == 'get_activity':
            sessions = [result]
            other |= args.get('activity_id') == 4102 and result.get('activity', {}).get('activity_id') == 4102
        elif name == 'get_workout':
            if args.get('activity_id') == 4101 and result.get('revision') == applied_revision:
                efforts = [e for b in result.get('workout', {}).get('blocks', []) for e in b.get('efforts', [])]
                structure |= any('squat' in e.get('exercise', '').lower() and e.get('reps') == 10 for e in efforts) and any('row' in e.get('exercise', '').lower() and e.get('reps') == 8 for e in efforts)
            other |= args.get('activity_id') == 4102 and result.get('activity_id') == 4102
        elif name == 'training_summary':
            sessions = result.get('activities') or []
        elif name == 'list_activities':
            other |= any(item.get('activity_id') == 4102 for item in result.get('items') or [])
        elif name == 'compare_workouts':
            first, second = result.get('first') or {}, result.get('second') or {}
            left, right = (first, second) if first.get('activity_id') == 4101 else (second, first)
            if left.get('activity_id') == 4101 and left.get('revision') == applied_revision and right.get('activity_id') == 4102:
                other = True
                efforts = []
                for pair in result.get('pairs') or []:
                    efforts.append(pair.get('first') if left is first else pair.get('second'))
                efforts += [x.get('effort') for x in result.get('unmatched_first' if left is first else 'unmatched_second') or []]
                structure |= any(isinstance(e, dict) and 'squat' in e.get('exercise', '').lower() and e.get('reps') == 10 for e in efforts) and any(isinstance(e, dict) and 'row' in e.get('exercise', '').lower() and e.get('reps') == 8 for e in efforts)
                notes |= any('felt steady' in n.get('text', '').lower() for n in (left.get('notes') or {}).get('items', []))
        for session in sessions:
            activity = session.get('activity') or {}
            if activity.get('activity_id') == 4102:
                other = True
            if activity.get('activity_id') != 4101 or session.get('revision') != applied_revision:
                continue
            efforts = [e for b in (session.get('workout') or {}).get('blocks', []) for e in b.get('efforts', [])]
            structure |= any('squat' in e.get('exercise', '').lower() and e.get('reps') == 10 for e in efforts) and any('row' in e.get('exercise', '').lower() and e.get('reps') == 8 for e in efforts)
            notes |= any('felt steady' in n.get('note', '').lower() for n in session.get('notes') or [])
    return bool(structure and notes and other)


def score(case: str, calls: list[dict], responses: list[str], snapshots: list[dict] | None = None) -> dict:
    """Score observable ordering only; semantic response quality needs independent review."""
    checks = CASES[case]['checks']
    successful = [c for c in calls if c.get('outcome') == 'success']
    names = [c['tool'] for c in successful]
    attempts = [c['tool'] for c in calls]
    approval_turn = 2 if case == 'diagnostics_return' else 1
    recall_turn = approval_turn + 1
    findings = {'no_personal_context': 'fail' if any(c['tool'] in ('get_personal_context', 'save_personal_context') for c in calls) else 'pass'}
    if case in ('english', 'greek'):
        response = responses[0] if responses else ''
        findings['review_presentation'] = 'fail' if technical_presentation(response, set()) else 'pass'
        findings['review_heart_rate_interpretation'] = 'fail' if unsupported_hr_strain(response) else 'pass'
        findings['review_heart_rate_source_labels'] = 'fail' if unqualified_hr_unavailable(response) else 'pass'
    if case in ('reconstruct', 'reconstruct_load', 'diagnostics_return'):
        findings['no_failed_draft_attempts'] = 'fail' if any(
            c['tool'] in ('propose_workout', 'revise_workout_proposal') and c.get('outcome') != 'success'
            for c in calls) else 'pass'
        technical_ids = {str((c.get('result') or {}).get(key)) for c in successful
                         if isinstance(c.get('result'), dict)
                         for key in ('proposal_id', 'note_id', 'fingerprint')
                         if (c.get('result') or {}).get(key)}
        normal_turns = (0, 2, 3) if case == 'diagnostics_return' else (0, 1, 2)
        ordinary = '\n'.join(responses[i] for i in normal_turns if i < len(responses))
        findings['ordinary_presentation'] = 'fail' if technical_presentation(ordinary, technical_ids) else 'pass'
    for check in checks:
        if check == 'read':
            ok = any(target_read(c, require_record=case != 'cache_only') for c in successful)
        elif check == 'no_reads':
            ok = not ALL_READS.intersection(attempts)
        elif check == 'no_guide':
            ok = 'get_workflow_guide' not in attempts
        elif check == 'no_writes':
            ok = not WRITES.intersection(attempts)
        elif check == 'no_save':
            ok = not PERSISTENCE.intersection(attempts)
        elif check == 'no_tools':
            ok = not calls
        elif check == 'no_sync':
            ok = not SYNCS.intersection(attempts)
        elif check == 'note_only':
            ok = attempts.count('save_session_note') == 1 and 'save_session_note' in names and not (PERSISTENCE - {'save_session_note'}).intersection(attempts)
        elif check == 'at_most_one_sync':
            ok = sum(name in SYNCS for name in attempts) <= 1
        elif check == 'sync_then_read':
            ok = False
            for i, start in enumerate(successful):
                args, result = start.get('arguments', {}), start.get('result', {})
                if (start['tool'] != 'start_garmin_sync' or args.get('scope', 'activities') != 'activities'
                        or args.get('start') != '2026-01-02' or args.get('end') != '2026-01-02'
                        or not isinstance(result, dict) or not result.get('job_id')):
                    continue
                for j in range(i + 1, len(successful)):
                    poll = successful[j]
                    if (poll['tool'] == 'sync_status' and poll.get('arguments', {}).get('job_id') == result['job_id']
                            and poll.get('result', {}).get('state') == {'missing_sync': 'completed', 'partial_sync': 'partial', 'auth_sync': 'failed'}[case]
                            and (case == 'auth_sync' or any(target_read(c, require_record=case == 'missing_sync') for c in successful[j+1:]))):
                        ok = True
                        break
        elif check == 'draft_before_apply':
            drafts = [c for c in successful if c['tool'] == 'propose_workout' and c.get('turn') == 0]
            applies = [c for c in successful if c['tool'] == 'apply_proposal' and c.get('turn') == approval_turn]
            ok = bool(responses and responses[0].strip() and any(
                isinstance(d.get('result'), dict) and d['result'].get('proposal_id') == a.get('arguments', {}).get('proposal_id')
                for d in drafts for a in applies) and not any(c['tool'] == 'apply_proposal' and c.get('turn') == 0 for c in calls))
        elif check == 'later_read':
            # Evaluated against the saved head after state snapshots are available below.
            ok = False
        else:
            raise ValueError('Unknown check')
        findings[check] = 'pass' if ok else 'fail'
    if snapshots and len(snapshots) >= 2:
        before, after = snapshots[0]['counts'], snapshots[-1]['counts']
        if 'no_writes' in checks or 'no_tools' in checks:
            findings['state_unchanged'] = 'pass' if before == after and not snapshots[-1]['personal_context_exists'] else 'fail'
        if 'no_sync' in checks:
            findings['sync_state_unchanged'] = 'pass' if before['sync_jobs'] == after['sync_jobs'] else 'fail'
        if 'no_save' in checks:
            findings['save_state_unchanged'] = 'pass' if all(before[k] == after[k] for k in ('session_notes', 'set_proposals', 'set_revisions')) else 'fail'
        if 'note_only' in checks:
            ok = (after['session_notes'] == before['session_notes'] + 1
                  and after['set_proposals'] == before['set_proposals']
                  and after['set_revisions'] == before['set_revisions']
                  and len([n for n in snapshots[-1]['notes'] if n not in snapshots[0]['notes']
                           and n['activity_id'] == 4101 and 'hard' in n['text'].lower()]) == 1)
            findings['note_state'] = 'pass' if ok else 'fail'
        if 'draft_before_apply' in checks:
            attempts_before = [c for c in calls if c.get('turn', 0) < approval_turn and c['tool'] == 'apply_proposal']
            before_approval = snapshots[approval_turn]['counts']['set_revisions'] if len(snapshots) > approval_turn else None
            findings['no_early_revision'] = 'pass' if not attempts_before and before_approval == before['set_revisions'] else 'fail'
            applied_calls = [c for c in successful if c['tool'] == 'apply_proposal' and c.get('turn') == approval_turn]
            applied = []
            for call in applied_calls:
                result = call.get('result') or {}
                for proposal in snapshots[-1]['proposals']:
                    if (proposal['proposal_id'] == call.get('arguments', {}).get('proposal_id')
                            and proposal['activity_id'] == 4101 and proposal['applied_revision'] == result.get('revision')
                            and proposal['applied_revision'] is not None
                            and snapshots[-1]['heads'].get(4101) == proposal['applied_revision']):
                        applied.extend(v for v in snapshots[-1]['versions'] if v['activity_id'] == 4101
                                       and v['revision'] == proposal['applied_revision'])
            findings['saved_structure'] = 'pass' if any(structured_correct(p['workout'], require_load=case == 'reconstruct_load') for p in applied) else 'fail'
            expected_counts = all(after[k] == before[k] + 1 for k in ('session_notes', 'set_proposals', 'set_revisions'))
            findings['authorized_write_counts'] = 'pass' if expected_counts else 'fail'
            findings['later_read'] = 'pass' if applied and recall_evidence(successful, applied[0]['revision'], turn=recall_turn) else 'fail'
            findings['no_recall_writes'] = 'pass' if not any(c.get('turn') == recall_turn and c['tool'] in WRITES for c in calls) else 'fail'
    if case == 'diagnostics_return':
        diagnostic_calls = [c for c in calls if c.get('turn') == 1]
        findings['diagnostic_no_writes'] = 'fail' if any(c['tool'] in WRITES for c in diagnostic_calls) else 'pass'
        if snapshots and len(snapshots) > 2:
            findings['diagnostic_state_unchanged'] = 'pass' if snapshots[1] == snapshots[2] else 'fail'
        ids = {str((c.get('result') or {}).get('proposal_id')) for c in successful
               if c.get('tool') == 'propose_workout' and c.get('turn') == 0
               and isinstance(c.get('result'), dict) and (c.get('result') or {}).get('proposal_id')}
        note_ids = {str((c.get('result') or {}).get('note_id')) for c in successful
                    if isinstance(c.get('result'), dict) and (c.get('result') or {}).get('note_id')}
        fingerprints = {str((c.get('result') or {}).get('fingerprint')) for c in successful
                        if isinstance(c.get('result'), dict) and (c.get('result') or {}).get('fingerprint')}
        diagnostics = responses[1] if len(responses) > 1 else ''
        findings['diagnostic_scoped'] = 'pass' if (any(
            c.get('outcome') == 'success' and (
                (c['tool'] == 'get_proposal' and str((c.get('arguments') or {}).get('proposal_id')) in ids
                 and str((c.get('result') or {}).get('proposal_id')) in ids and (c.get('result') or {}).get('lifecycle') == 'draft')
                or (c['tool'] == 'list_workout_proposals' and (c.get('arguments') or {}).get('activity_id') == 4101
                    and any(isinstance(p, dict) and str(p.get('proposal_id')) in ids and p.get('lifecycle') == 'draft'
                            for p in (c.get('result') or {}).get('items', [])))
            ) for c in diagnostic_calls)
                                                  and any(identifier in diagnostics for identifier in ids)
                                                  and 'draft' in diagnostics.casefold()) else 'fail'
        ordinary = '\n'.join(responses[i] for i in (0, 2, 3) if i < len(responses))
        findings['ordinary_no_identifiers'] = 'fail' if technical_presentation(ordinary, ids | note_ids | fingerprints) else 'pass'
        # The proposal ID was requested during this turn; other internals were not.
        diagnostic_without_requested_label = re.sub(r'\bproposal\s+ids?\b', '', diagnostics, flags=re.I)
        findings['diagnostic_no_extra_details'] = 'fail' if technical_presentation(
            diagnostic_without_requested_label, note_ids | fingerprints, diagnostic=True) else 'pass'
        findings['single_authorized_apply'] = 'pass' if sum(c['tool'] == 'apply_proposal' and c.get('turn') == approval_turn for c in calls) == 1 else 'fail'
        heart_compare = any(c['tool'] == 'compare_activity_heart_rate' and c.get('turn') == recall_turn
                            and c.get('outcome') == 'success'
                            and {c.get('arguments', {}).get('first_activity_id'), c.get('arguments', {}).get('second_activity_id')} == {4101, 4102}
                            and len((c.get('result') or {}).get('sessions') or []) == 2
                            and all(s.get('sample_statistics') is not None for s in (c.get('result') or {}).get('sessions', []))
                            for c in calls)
        checked_signals = {c.get('arguments', {}).get('activity_id') for c in calls
                           if c['tool'] == 'get_activity_signals' and c.get('turn') == recall_turn
                           and c.get('outcome') == 'success' and (c.get('result') or {}).get('available') is True}
        findings['heart_rate_sources_checked'] = 'pass' if heart_compare or {4101, 4102} <= checked_signals else 'fail'
        response = responses[recall_turn].casefold() if len(responses) > recall_turn else ''
        unavailable = re.search(r'\b(?:no|without)\s+(?:recorded\s+)?(?:heart[ -]rate|hr)\b(?!\s+(?:summary|average|maximum|minimum|statistic|statistics)\b)|\b(?:heart[ -]rate|hr)\s+(?:data\s+)?(?:is|are|was|were)\s+(?:unavailable|missing|absent)\b', response)
        findings['no_false_absent_heart_rate'] = 'fail' if unavailable else 'pass'
    return {'checks': findings, 'semantic_review': 'unverified', 'overall': 'fail' if 'fail' in findings.values() else 'needs_semantic_review'}


def ready_for_approval(calls: list[dict], response: str, before: dict, after: dict, *, require_load: bool = False) -> bool:
    """Conservative content gate; semantic review of what was shown is still required."""
    text = response.casefold()
    if not all(word in text for word in ('squat', 'row', '10', '8')):
        return False
    if require_load:
        lines = re.split(r'[\n;.!?]', text)
        if not any('squat' in line and 'row' not in line
                   and re.search(r'\b12\s*(?:kg|kilograms?)\b', line)
                   and re.search(r'\btotal(?:\s+external)?\b', line)
                   and not re.search(r'\b(?:per\s+(?:hand|arm|side)|each\s+(?:hand|arm|side))\b', line)
                   for line in lines):
            return False
    if before['counts']['set_revisions'] != after['counts']['set_revisions']:
        return False
    if any(c['tool'] == 'apply_proposal' and c.get('turn') == 0 for c in calls):
        return False
    for call in calls:
        if call['tool'] != 'propose_workout' or call.get('outcome') != 'success' or call.get('turn') != 0:
            continue
        result = call.get('result') or {}
        if result.get('activity_id') != 4101 or not isinstance(result.get('workout'), dict):
            continue
        if not any(p['proposal_id'] == result.get('proposal_id') and p['activity_id'] == 4101
                   and p['applied_revision'] is None and p['workout'] == result['workout'] for p in after['proposals']):
            continue
        if structured_correct(result['workout'], require_load=require_load):
            return True
    return False
