"""Check installed wheel skill resources against deterministic candidates."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from build_skill_candidates import build


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wheel', type=Path, required=True)
    args = parser.parse_args()
    wheel = args.wheel.resolve(strict=True)
    # Isolated Python imports Afterset only from the wheel, with site packages
    # available for runtime dependencies and no checkout on sys.path.
    program = '''import json,sys
sys.path.insert(0, sys.argv[1])
from afterset.guides import get_workflow_guide
print(json.dumps({name:get_workflow_guide(name) for name in ("review","record","troubleshoot")}))
'''
    result = subprocess.run([sys.executable, '-I', '-c', program, str(wheel)],
                            capture_output=True, text=True, check=True)
    guides = json.loads(result.stdout)
    with tempfile.TemporaryDirectory(prefix='afterset-guide-check-') as temp:
        artifacts = Path(temp) / 'artifacts'
        build(artifacts)
        for workflow, guide in guides.items():
            skill = artifacts / 'plugin' / 'skills' / f'afterset-{workflow}'
            if guide['entry'] != (skill / 'SKILL.md').read_text():
                raise ValueError('Wheel entry differs from candidate')
            for path, content in guide['references'].items():
                if content != (skill / path).read_text():
                    raise ValueError('Wheel reference differs from candidate')
    print('Installed wheel workflow guides match candidate skills.')


if __name__ == '__main__':
    main()
