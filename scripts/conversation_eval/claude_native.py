"""Opt-in restricted Claude Code synthetic conversation evaluator."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from queue import Empty, Queue
import secrets
import shutil
import subprocess
import tempfile
import threading
import time

from afterset.server import create_server
from .native import stage_claude
from .observer import snapshot
from .runner import _calls
from .scenarios import CASES, PERSISTENCE, SYNCS, ready_for_approval, score


def _read_lines(stream, queue):
    try:
        for line in stream:
            queue.put(json.loads(line))
    except Exception as exc:
        queue.put(exc)
    finally:
        queue.put(None)


class RestrictedClaude:
    def __init__(self, staged: dict, model: str):
        expected = set(create_server()._tool_manager._tools)
        prefix = staged['server'].replace('_', '-') + ':'
        allowed = ','.join(['Read'] + [f'Skill({prefix}{name})' for name in staged['skills']]
                           + [f'mcp__{staged["server"]}__{name}' for name in sorted(expected)])
        command = staged['command'] + ['--model', model, '--allowedTools', allowed, '--max-turns', '30']
        keys = {'PATH', 'HOME', 'TMPDIR', 'LANG', 'LC_ALL', 'SSL_CERT_FILE', 'SSL_CERT_DIR', 'ANTHROPIC_API_KEY'}
        env = {key: value for key, value in os.environ.items() if key in keys}
        self.process = subprocess.Popen(command, cwd=staged['cwd'], env=env, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
        self.queue = Queue()
        threading.Thread(target=_read_lines, args=(self.process.stdout, self.queue), daemon=True).start()
        self.events = []
        self.expected = expected
        self.staged = staged

    def send(self, payload):
        self.process.stdin.write(json.dumps(payload) + '\n')
        self.process.stdin.flush()

    def next(self, deadline):
        try:
            item = self.queue.get(timeout=max(0, deadline - time.monotonic()))
        except Empty:
            raise RuntimeError('Native preflight or turn timed out') from None
        if item is None or isinstance(item, Exception):
            raise RuntimeError('Native client ended before verification')
        self.events.append(item)
        return item

    def control(self, subtype, timeout):
        request_id = secrets.token_hex(12)
        self.send({'type': 'control_request', 'request_id': request_id, 'request': {'subtype': subtype}})
        deadline = time.monotonic() + timeout
        while True:
            event = self.next(deadline)
            response = event.get('response') or {}
            if event.get('type') == 'control_response' and response.get('request_id') == request_id:
                if response.get('subtype') != 'success':
                    raise RuntimeError('Native control preflight failed')
                return response.get('response') or {}

    def preflight(self, timeout):
        init = self.control('initialize', timeout)
        commands = init.get('commands') or []
        prefix = self.staged['server'].replace('_', '-') + ':'
        names = {c.get('name') for c in commands if isinstance(c, dict) and str(c.get('name', '')).startswith(prefix)}
        if names != {prefix + name for name in self.staged['skills']}:
            raise RuntimeError('Candidate skill inventory differs')
        if any(':' in str(c.get('name', '')) and not str(c.get('name', '')).startswith(prefix)
               for c in commands if isinstance(c, dict)):
            raise RuntimeError('Unexpected native plugin commands')
        if init.get('current_permission_mode') != 'dontAsk':
            raise RuntimeError('Unexpected permission mode')
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            status = self.control('mcp_status', min(5, max(1, deadline - time.monotonic())))
            servers = status.get('mcpServers') or []
            if len(servers) != 1 or servers[0].get('name') != self.staged['server']:
                raise RuntimeError('Unexpected native MCP inventory')
            if servers[0].get('status') == 'connected':
                names = {tool.get('name') for tool in servers[0].get('tools') or []}
                if names != self.expected:
                    raise RuntimeError('Synthetic tool inventory differs')
                return {'candidate_skills': sorted(self.staged['skills']), 'server': self.staged['server'],
                        'tool_count': len(names), 'permission_mode': 'dontAsk'}
        raise RuntimeError('Synthetic MCP connection unavailable')

    def turn(self, prompt, timeout, turn_index=0):
        self.send({'type': 'user', 'message': {'role': 'user', 'content': prompt}, 'parent_tool_use_id': None})
        deadline = time.monotonic() + timeout
        texts, tool_names, pending, successful_skills, reads, mcp_events, native_events = [], [], {}, [], [], [], []
        while True:
            event = self.next(deadline)
            if event.get('type') == 'assistant':
                for item in (event.get('message') or {}).get('content') or []:
                    if item.get('type') == 'text':
                        texts.append(item.get('text', ''))
                    if item.get('type') == 'tool_use':
                        name = item.get('name', '')
                        allowed_mcp = {f'mcp__{self.staged["server"]}__{key}' for key in self.expected}
                        if name not in ('Read', 'Skill') and name not in allowed_mcp:
                            raise RuntimeError('Unexpected native tool call')
                        if name == 'Skill':
                            selected = (item.get('input') or {}).get('skill')
                            if selected not in {self.staged['server'].replace('_', '-') + ':' + key for key in self.staged['skills']}:
                                raise RuntimeError('Unexpected native skill')
                        elif name == 'Read':
                            raw_path = (item.get('input') or {}).get('file_path', '')
                            candidate = Path(raw_path).resolve()
                            plugin = Path(self.staged['plugin']).resolve()
                            if not candidate.is_relative_to(plugin / 'skills'):
                                raise RuntimeError('Unexpected native read path')
                            selected = candidate.relative_to(plugin / 'skills').as_posix()
                        else:
                            selected = None
                        event_index = None
                        if name in allowed_mcp:
                            event_index = len(mcp_events)
                            mcp_events.append({'tool': name.removeprefix(f'mcp__{self.staged["server"]}__'),
                                               'arguments': item.get('input') or {}, 'outcome': None})
                        native_index = None
                        if name in ('Skill', 'Read'):
                            native_index = len(native_events)
                            native_events.append({'turn': turn_index, 'tool': name, 'target': selected, 'outcome': None})
                        pending[item.get('id')] = (name, selected, event_index, native_index)
                        tool_names.append(name)
            if event.get('type') == 'user':
                for item in (event.get('message') or {}).get('content') or []:
                    if isinstance(item, dict) and item.get('type') == 'tool_result':
                        tool = pending.pop(item.get('tool_use_id'), None)
                        if tool and tool[0] == 'Skill' and not item.get('is_error', False):
                            successful_skills.append(tool[1])
                        if tool and tool[0] == 'Read' and not item.get('is_error', False):
                            reads.append(tool[1])
                        if tool and tool[2] is not None:
                            mcp_events[tool[2]]['outcome'] = 'error' if item.get('is_error', False) else 'success'
                        if tool and tool[3] is not None:
                            native_events[tool[3]]['outcome'] = 'error' if item.get('is_error', False) else 'success'
            if event.get('type') == 'result':
                if event.get('is_error'):
                    message = str(event.get('result') or '').casefold()
                    if any(term in message for term in ('login', 'log in', 'authentication', 'authenticate', 'unauthorized', 'not logged in')):
                        raise RuntimeError('Native authentication unavailable')
                    if any(term in message for term in ('network', 'connection', 'unable to connect')):
                        raise RuntimeError('Native network unavailable')
                    raise RuntimeError('Native model turn failed')
                if pending:
                    raise RuntimeError('Native tool results unavailable')
                return event.get('result') or '\n'.join(texts), tool_names, successful_skills, reads, mcp_events, native_events

    def close(self):
        self.process.terminate()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()

    def actual_model(self):
        return next((e.get('model') for e in self.events if e.get('type') == 'system'
                     and e.get('subtype') == 'init' and isinstance(e.get('model'), str)), None)


def score_native_scope(case, assessment, native_events):
    if case in ('no_use', 'general', 'ambiguous') and native_events:
        assessment['checks']['no_unrequested_native_skill'] = 'fail'
        assessment['overall'] = 'fail'
    return assessment


def run_case(case, model, timeout, claude):
    with tempfile.TemporaryDirectory(prefix='afterset-claude-eval-') as directory:
        root = Path(directory) / 'isolated'
        identity = 'afterset_eval_' + secrets.token_hex(8)
        staged = stage_claude(root, identity, claude, mode=CASES[case]['fixture'])
        fixture = root / 'fixture'
        client = RestrictedClaude(staged, model)
        snapshots, calls, responses, tools, skills, reads, native_events, offset = [snapshot(fixture)], [], [], [], [], [], [], 0
        inventory = {}
        try:
            inventory = client.preflight(timeout)
            approval_turn = 2 if case == 'diagnostics_return' else 1
            for index, prompt in enumerate(CASES[case]['turns']):
                if case in ('reconstruct', 'reconstruct_load', 'diagnostics_return') and index == approval_turn:
                    if not ready_for_approval(calls, responses[0], snapshots[0], snapshots[1], require_load=case == 'reconstruct_load'):
                        break
                    if case == 'diagnostics_return' and (snapshots[1] != snapshots[2] or
                            any(c.get('turn') == 1 and c['tool'] in SYNCS | PERSISTENCE for c in calls)):
                        break
                if case in ('reconstruct', 'reconstruct_load', 'diagnostics_return') and index == approval_turn + 1:
                    client.close()
                    client = RestrictedClaude(staged, model)
                    client.preflight(timeout)
                response, used, activated, accessed, observed, native = client.turn(prompt, timeout, index)
                responses.append(response)
                tools.append(used)
                skills.extend(activated)
                reads.extend(accessed)
                native_events.extend(native)
                new_calls, offset = _calls(fixture, offset, index)
                if observed != [{'tool': call['tool'], 'arguments': call.get('arguments') or {}, 'outcome': call.get('outcome')} for call in new_calls]:
                    raise RuntimeError('Native and synthetic MCP traces differ')
                calls.extend(new_calls)
                snapshots.append(snapshot(fixture))
            # Skill tool invocation is evidence of invocation, not proof of which
            # references were read. Preserve it separately from semantic scoring.
            assessment = score_native_scope(case, score(case, calls, responses, snapshots), native_events)
            return {'case': case, 'inventory': inventory, 'calls': calls, 'responses': responses,
                    'snapshots': snapshots, 'tools': tools,
                    'actual_model': client.actual_model(),
                    'activation': {'events': native_events, 'successful_skill_calls': skills, 'candidate_reads': reads,
                                   'reference_loading': 'observed' if any('/references/' in path for path in reads) else 'unverified'},
                    'assessment': assessment,
                    'fresh_thread_recall': 'attempted' if len(responses) > approval_turn + 1 else 'unverified'}
        except Exception as exc:
            allowed_failures = {'Native model turn failed', 'Native authentication unavailable', 'Native network unavailable',
                                'Native tool results unavailable', 'Unexpected native read path',
                                'Native preflight or turn timed out', 'Native client ended before verification',
                                'Native control preflight failed', 'Candidate skill inventory differs',
                                'Unexpected permission mode', 'Unexpected native plugin commands',
                                'Unexpected native MCP inventory', 'Synthetic tool inventory differs',
                                'Synthetic MCP connection unavailable', 'Unexpected native tool call',
                                'Unexpected native skill', 'Native and synthetic MCP traces differ'}
            return {'case': case, 'inventory': inventory, 'responses': responses, 'calls': calls,
                    'actual_model': client.actual_model(),
                    'failure': str(exc) if type(exc) is RuntimeError and str(exc) in allowed_failures else type(exc).__name__,
                    'result_status': [{'subtype': e.get('subtype'), 'is_error': e.get('is_error')}
                                      for e in client.events if e.get('type') == 'result'],
                    'activation': 'unverified',
                    'assessment': {'overall': 'unverified', 'semantic_review': 'unverified'}}
        finally:
            client.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--case', choices=sorted(CASES), required=True)
    parser.add_argument('--model', required=True)
    parser.add_argument('--timeout', type=int, default=90, choices=range(10, 181))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not args.live:
        parser.error('Pass --live to authorize bounded model calls')
    claude = shutil.which('claude')
    if not claude:
        parser.error('Claude Code is unavailable')
    version = subprocess.run([claude, '--version'], capture_output=True, text=True, check=True, timeout=10).stdout.strip()
    with args.output.open('x', encoding='utf-8') as out:
        report = run_case(args.case, args.model, args.timeout, claude)
        report['client_version'] = version
        report['requested_model'] = args.model
        json.dump(report, out, indent=2, ensure_ascii=False)
    print(f'Wrote synthetic Claude Code report to {args.output}; semantic review remains unverified.')
    return 1 if report['assessment']['overall'] in ('unverified', 'fail') else 0


if __name__ == '__main__':
    raise SystemExit(main())
