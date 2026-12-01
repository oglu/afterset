"""Prepare fail-closed native-skill probe environments; never send a model turn.

A product host must prove its inventory, file confinement and synthetic MCP
identity before a future live runner can use the staged candidate.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import sys

from scripts.build_skill_candidates import NAMES, build
from .fixtures import initialize_fixture

ROOT = Path(__file__).resolve().parents[2]


def stage_claude(root: Path, identity: str, claude: str, *, mode: str = 'fresh') -> dict:
    """Stage only synthetic files. No process or model is started by this function."""
    if not re.fullmatch(r'afterset_eval_[a-f0-9]{16}', identity):
        raise ValueError('A unique synthetic identity is required')
    if root.is_symlink() or (root.exists() and any(root.iterdir())):
        raise ValueError('An empty non-symlink scratch root is required')
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    fixture = root / 'fixture'
    initialize_fixture(fixture, mode)
    artifacts = root / 'artifacts'
    build(artifacts)
    plugin = artifacts / 'plugin'
    # Never launch the unmodified plugin connection: it targets the owner's
    # configured local server, not the synthetic observer.
    (plugin / '.mcp.json').unlink()
    shutil.rmtree(plugin / '.codex-plugin')
    manifest = plugin / '.claude-plugin' / 'plugin.json'
    data = json.loads(manifest.read_text())
    data['name'] = identity.replace('_', '-')
    manifest.write_text(json.dumps(data, indent=2) + '\n')
    config = root / 'synthetic-mcp.json'
    config.write_text(json.dumps({'mcpServers': {identity: {
        'command': sys.executable,
        'args': [str(ROOT / 'scripts/conversation_eval/server.py')],
        'env': {'AFTERSET_EVAL_ROOT': str(fixture)},
    }}}))
    work = root / 'workspace'
    work.mkdir()
    # --restricted confines Read to cwd/add-dir and ignores ordinary settings.
    # Strict MCP config plus removal of the plugin MCP are both needed; do not
    # assume either setting isolates managed plugins or their hooks.
    command = [claude, '--print', '--input-format', 'stream-json', '--output-format', 'stream-json',
               '--verbose', '--restricted', '--strict-mcp-config', '--plugin-dir', str(plugin),
               '--add-dir', str(plugin), '--mcp-config', str(config), '--tools', 'Read,Skill',
               '--permission-mode', 'dontAsk', '--permission-prompts', 'none', '--no-session-persistence']
    command += ['--settings', json.dumps({'disableClaudeAiConnectors': True,
                                           'permissions': {'blockReadsOutsideWorkingDirectories': True}})]
    return {'command': command, 'cwd': str(work), 'plugin': str(plugin), 'server': identity,
            'skills': list(NAMES), 'status': 'unverified',
            'blocker': 'Inventory and confinement must be verified before any model input.'}
