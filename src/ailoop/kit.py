"""The shipped ailoop-engineering files, and installing them into a project.

The kit itself is installed by ailoop-engineering's own installer
(kit/install_kit.py), unchanged. This module adds three things around it:
reference copies of the briefs and guides under loop/briefs/, the Claude Code
command in loop/loop.json, and loop/KIT_VERSION.
"""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

from . import __version__
from ._kitref import KIT_REF, KIT_REPO, KIT_TAG

PKG = Path(__file__).resolve().parent
KINDS = {"generic": "generic", "ml": "ML"}
SHARED_DOCS = ("SETUP-GUIDE.md", "MODEL-ROUTING.md")
VERSION_FILE = "loop/KIT_VERSION"
_CLAUDE_CMD = re.compile(r'("claude_cmd"\s*:\s*)(null|"(?:[^"\\]|\\.)*"|\[[^\]]*\])')


class KitMissing(Exception):
    pass


def interpreter_problem(python: str, prefix: str) -> str | None:
    """Why ``python`` must not be pinned into a project's hooks, or None."""
    if "windowsapps" in python.lower():
        return (f"{python} is the Microsoft Store stub, not a real interpreter. Install "
                "ailoop into the project's own virtual environment and run it from there.")
    if "pipx" in (part.lower() for part in re.split(r"[\\/]", prefix)):
        return ("ailoop is running from a pipx environment. `ailoop init` pins the interpreter "
                "that runs it into the project's hooks, so install ailoop into the project's "
                "own virtual environment instead:\n    <venv python> -m pip install ailoop")
    return None


def in_venv() -> bool:
    return sys.prefix != getattr(sys, "base_prefix", sys.prefix)


def source_root() -> Path:
    """Root of the shipped ailoop-engineering files.

    In an installed wheel: ailoop/_kit. In a source checkout: the submodule.
    """
    for root in (PKG / "_kit", PKG.parents[1] / "vendor" / "ailoop-engineering"):
        if (root / "kit" / "install_kit.py").is_file():
            return root
    raise KitMissing("the ailoop-engineering kit files are missing from this installation "
                     "(in a source checkout, run: git submodule update --init)")


def kit_label() -> str:
    return f"ailoop {__version__}, ailoop-engineering {KIT_TAG or KIT_REF[:12]}"


def version_text() -> str:
    ref = f"{KIT_TAG} ({KIT_REF})" if KIT_TAG else KIT_REF
    return f"ailoop {__version__}\nailoop-engineering {ref}\n{KIT_REPO}\n"


def installed_version(project: Path) -> str | None:
    try:
        return (project / VERSION_FILE).read_text(encoding="utf-8")
    except OSError:
        return None


def pinned_python(project: Path) -> str | None:
    """The interpreter this project's hooks run with: the command of the kit's guard hook
    in .claude/settings.json. None if the kit's hooks are not there."""
    try:
        data = json.loads((project / ".claude" / "settings.json").read_text(encoding="utf-8"))
        for group in data["hooks"]["PreToolUse"]:
            for hook in group.get("hooks") or []:
                if "guard.py" in " ".join(hook.get("args") or []) + hook.get("command", ""):
                    return hook.get("command") or None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


def other_environment(project: Path, python: str) -> str | None:
    """The pinned interpreter, if it belongs to a different environment from ``python``.

    Two names in one folder (bin/python and bin/python3) are the same environment.
    """
    pinned = pinned_python(project)
    if pinned and Path(pinned).parent != Path(python).parent:
        return pinned
    return None


def _installer():
    path = source_root() / "kit" / "install_kit.py"
    spec = importlib.util.spec_from_file_location("ailoop_install_kit", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _copy(src: Path, project: Path, rel: str) -> list[str]:
    dest = project / rel
    if dest.exists() and dest.read_bytes() == src.read_bytes():
        return []
    verb = "updated  " if dest.exists() else "installed"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)
    return [f"{verb} {rel}"]


def copy_briefs(project: Path) -> list[str]:
    """Reference copies of the briefs and guides, for `ailoop new` and the agents."""
    root, actions = source_root(), []
    for folder in KINDS.values():
        for src in sorted((root / folder).glob("*.md")):
            actions += _copy(src, project, f"loop/briefs/{folder}/{src.name}")
    for name in SHARED_DOCS:
        actions += _copy(root / name, project, f"loop/briefs/{name}")
    return actions


def set_claude_cmd(project: Path, value) -> bool:
    """Set claude_cmd in loop/loop.json, keeping the rest of the file as written."""
    path = project / "loop" / "loop.json"
    text = path.read_text(encoding="utf-8")
    cfg = json.loads(text)
    if cfg.get("claude_cmd") == value:
        return False
    new, count = _CLAUDE_CMD.subn(lambda m: m.group(1) + json.dumps(value), text, count=1)
    if count == 0:
        cfg["claude_cmd"] = value
        new = json.dumps(cfg, indent=2) + "\n"
    if json.loads(new).get("claude_cmd") != value:
        raise ValueError("could not set claude_cmd in loop/loop.json")
    path.write_text(new, encoding="utf-8")
    return True


def install(project: Path, python: str, claude_cmd: list[str] | None,
            always: bool) -> list[str]:
    """Install or upgrade the kit in ``project``. Returns the actions taken.

    claude_cmd is the Claude Code command to set in loop/loop.json (None leaves
    it). With always=False it is set on a first install only, so re-running
    `ailoop init` keeps whatever the project already uses.
    """
    project.mkdir(parents=True, exist_ok=True)
    actions = _installer().install(project, python, quiet=True)
    actions += copy_briefs(project)

    fresh = any(a.startswith("installed loop/loop.json") for a in actions)
    if claude_cmd and (always or fresh):
        if set_claude_cmd(project, claude_cmd):
            actions.append(f"set       loop/loop.json claude_cmd -> {claude_cmd[0]}")

    if installed_version(project) != version_text():
        (project / VERSION_FILE).write_text(version_text(), encoding="utf-8")
        actions.append(f"wrote     {VERSION_FILE}")
    return actions
