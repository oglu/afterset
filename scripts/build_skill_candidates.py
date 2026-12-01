"""Build isolated candidate skill folders, upload ZIPs and a local plugin.

These are unverified candidates; this does not install or publish anything.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'afterset' / 'workflow_guides'
NAMES = ('afterset-review', 'afterset-record', 'afterset-troubleshoot')
LINK = re.compile(r'\]\((references/[a-z0-9-]+\.md)\)')
SOURCE_LINK = re.compile(r'\]\((\.\./references/[a-z0-9-]+\.md)\)')
ALL_LINKS = re.compile(r'\]\(([^)]+)\)')


def regular_file(path: Path, root: Path) -> bytes:
    if path.is_symlink() or any(p.is_symlink() for p in path.parents if p != root.parent):
        raise ValueError('Skill sources cannot contain symlinks')
    if not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError('Missing or unsafe skill source')
    return path.read_bytes()


def build(output: Path) -> None:
    output = output.resolve()
    if output.exists() and any(output.iterdir()):
        raise ValueError('Output directory must be empty')
    output.mkdir(parents=True, exist_ok=True)
    plugin = output / 'plugin'
    for name in NAMES:
        entry = regular_file(SOURCE / name / 'SKILL.md', SOURCE)
        source_text = entry.decode('utf-8')
        source_links = set(SOURCE_LINK.findall(source_text))
        if set(ALL_LINKS.findall(source_text)) != source_links:
            raise ValueError('Unsupported skill link')
        links = {link.removeprefix('../') for link in source_links}
        if not links:
            raise ValueError('A candidate must link to its references')
        files = {'SKILL.md': source_text.replace('](../references/', '](references/').encode('utf-8')}
        for link in links:
            files[link] = regular_file(SOURCE / link, SOURCE)
        # References may link to other files only when bundled in the same skill.
        for data in files.values():
            if set(ALL_LINKS.findall(data.decode('utf-8'))) != set(LINK.findall(data.decode('utf-8'))):
                raise ValueError('Unsupported or unbundled reference link')
            for link in LINK.findall(data.decode('utf-8')):
                if link not in files:
                    raise ValueError('Unbundled reference')
        folder = plugin / 'skills' / name
        for path, data in sorted(files.items()):
            target = folder / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        with zipfile.ZipFile(output / f'{name}.zip', 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for path, data in sorted(files.items()):
                member = zipfile.ZipInfo(f'{name}/{path}', date_time=(1980, 1, 1, 0, 0, 0))
                member.compress_type = zipfile.ZIP_DEFLATED
                member.external_attr = 0o100644 << 16
                archive.writestr(member, data)
    for path in ('.mcp.json', '.claude-plugin/plugin.json', '.codex-plugin/plugin.json'):
        target = plugin / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(regular_file(ROOT / 'plugin' / path, ROOT / 'plugin'))
    (output / 'manifest.json').write_text(json.dumps({'status': 'candidate-unverified', 'skills': list(NAMES)}, indent=2) + '\n')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    build(args.output)


if __name__ == '__main__':
    main()
