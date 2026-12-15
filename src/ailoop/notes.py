"""ailoop's own notes about a project: loop/state/ailoop.json.

git ignores loop/state/ and the kit's guard locks loop/ against agents, so
only ailoop, run by the person, writes here.
"""
from __future__ import annotations

import json
from pathlib import Path


def path(project: Path) -> Path:
    return project / "loop" / "state" / "ailoop.json"


def load(project: Path) -> dict:
    try:
        data = json.loads(path(project).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(project: Path, **values) -> None:
    """Set these notes; a value of None removes the note."""
    data = load(project)
    for key, value in values.items():
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
    target = path(project)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
