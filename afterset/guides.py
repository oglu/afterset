"""Portable workflow guides shared with candidate skills, with no personal reads."""
from importlib.resources import files
from typing import Any, Literal

Workflow = Literal['review', 'record', 'troubleshoot']
_REFERENCES = {
    'review': ('shared.md', 'sync.md', 'analysis.md', 'personal-context.md'),
    'record': ('shared.md', 'sync.md', 'workout.md', 'personal-context.md'),
    'troubleshoot': ('shared.md', 'troubleshooting.md'),
}


def get_workflow_guide(workflow: Workflow) -> dict[str, Any]:
    """Return maintained guidance for one workflow without reading personal data."""
    if workflow not in _REFERENCES:
        raise ValueError('Unknown workflow')
    root = files('afterset').joinpath('workflow_guides')
    entry = root.joinpath(f'afterset-{workflow}', 'SKILL.md').read_text(encoding='utf-8')
    entry = entry.replace('](../references/', '](references/')
    references = {f'references/{name}': root.joinpath('references', name).read_text(encoding='utf-8')
                  for name in _REFERENCES[workflow]}
    return {'workflow': workflow, 'delivery': 'mcp_guide', 'entry': entry, 'references': references}
