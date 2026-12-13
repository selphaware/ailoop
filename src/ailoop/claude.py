"""Claude Code: the copy bundled in claude-agent-sdk, and the `claude` command.

This package installs a `claude` command (main, below) that runs the bundled
Claude Code, unmodified, with whatever arguments you give it. With the
project's venv active, `claude` is therefore the same Claude Code the loop
uses: `claude`, then /login, signs it in to a Claude plan through Claude
Code's own flow. ailoop never sees that sign-in.

Nothing else here runs Claude Code. The bundled version is read from the text
file the SDK ships beside the binary.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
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


def _own_script_dirs() -> set[Path]:
    dirs = set()
    for folder in (Path(sys.executable).parent, sysconfig.get_path("scripts")):
        try:
            dirs.add(Path(folder).resolve())
        except (OSError, TypeError):
            pass
    return dirs


def system_claude() -> Path | None:
    """A Claude Code installed separately: `claude` on PATH, skipping this
    environment's own `claude` command (which runs the bundled copy)."""
    own = _own_script_dirs()
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        if not folder:
            continue
        try:
            if Path(folder).resolve() in own:
                continue
        except OSError:
            continue
        found = shutil.which("claude", path=folder)
        if found:
            return Path(found)
    return None


def main(argv=None) -> int:
    """The `claude` command: run the bundled Claude Code with your arguments."""
    args = sys.argv[1:] if argv is None else list(argv)
    exe = bundled_claude()
    if exe is None:
        sys.stderr.write("ailoop: the Claude Code bundled with claude-agent-sdk is missing. "
                         "Reinstall ailoop.\n")
        return 127
    return _run([str(exe), *args])


def _run(argv: list[str]) -> int:
    if os.name != "nt":
        os.execv(argv[0], argv)  # becomes Claude Code: the terminal and signals go straight to it
    import signal

    previous = signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C belongs to Claude Code
    try:
        return subprocess.call(argv)
    finally:
        signal.signal(signal.SIGINT, previous)


def is_bundled(cmd: list[str] | None) -> bool:
    exe = bundled_claude()
    if not cmd or exe is None or len(cmd) != 1:
        return False
    try:
        return Path(cmd[0]).resolve() == exe.resolve()
    except OSError:
        return False
