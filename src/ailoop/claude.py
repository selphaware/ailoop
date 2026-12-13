"""Finding Claude Code: the copy bundled in claude-agent-sdk, or one on PATH.

Nothing here runs Claude Code. The bundled version is read from the text file
the SDK ships beside the binary.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
from pathlib import Path


def bundled_claude() -> Path | None:
    """The Claude Code binary inside the installed claude-agent-sdk, if present."""
    spec = importlib.util.find_spec("claude_agent_sdk")
    if spec is None or not spec.origin:
        return None
    exe = Path(spec.origin).parent / "_bundled" / ("claude.exe" if os.name == "nt" else "claude")
    return exe if exe.is_file() else None


def bundled_version() -> str | None:
    exe = bundled_claude()
    if exe is None:
        return None
    try:
        return (exe.parent / "claude.version").read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def version_tuple(text: str | None):
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(x) for x in m.groups()) if m else None


def load_loop_config(project: Path) -> dict:
    return json.loads((project / "loop" / "loop.json").read_text(encoding="utf-8"))


def configured_cmd(project: Path) -> list[str] | None:
    """The command the driver will use, by the driver's own rules.

    LOOP_CLAUDE_CMD (JSON) wins, then claude_cmd in loop/loop.json, then PATH.
    """
    override = os.environ.get("LOOP_CLAUDE_CMD")
    if override:
        cmd = json.loads(override)
    else:
        cmd = load_loop_config(project).get("claude_cmd")
    if cmd:
        return list(cmd) if isinstance(cmd, list) else [cmd]
    found = shutil.which("claude")
    return [found] if found else None


def is_bundled(cmd: list[str] | None) -> bool:
    exe = bundled_claude()
    if not cmd or exe is None or len(cmd) != 1:
        return False
    try:
        return Path(cmd[0]).resolve() == exe.resolve()
    except OSError:
        return False
