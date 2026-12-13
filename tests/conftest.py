"""Run the installed `ailoop` exactly as a person would, in throwaway projects.

The password store is a test file (filekeyring.py), Claude Code's user settings
point at an empty folder, and `claude` is a stand-in (fake_claude.py) wherever a
test needs one. The real Claude Code binary is never executed.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
CREDENTIAL_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN",
                   "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY",
                   "LOOP_CLAUDE_CMD", "LOOP_STAGE", "LOOP_DRIVER", "CLAUDE_PROJECT_DIR")


class Runner:
    def __init__(self, tmp_path: Path):
        self.tmp = tmp_path
        self.keyring_file = tmp_path / "keyring.json"
        self.config_dir = tmp_path / "claude-config"
        self.config_dir.mkdir()

    def env(self, **extra) -> dict:
        env = {k: v for k, v in os.environ.items() if k not in CREDENTIAL_VARS}
        env.update({
            "PYTHON_KEYRING_BACKEND": "filekeyring.FileKeyring",
            "AILOOP_TEST_KEYRING": str(self.keyring_file),
            "PYTHONPATH": os.pathsep.join([str(HERE), env.get("PYTHONPATH", "")]).rstrip(os.pathsep),
            "CLAUDE_CONFIG_DIR": str(self.config_dir),
            "PYTHONIOENCODING": "utf-8",
        })
        env.update({k: str(v) for k, v in extra.items()})
        return env

    def fake_claude(self) -> str:
        return json.dumps([sys.executable, str(HERE / "fake_claude.py")])

    def ailoop(self, *args, cwd=None, stdin="", **env):
        return subprocess.run([sys.executable, "-m", "ailoop", *map(str, args)],
                              cwd=cwd or self.tmp, env=self.env(**env), input=stdin,
                              capture_output=True, text=True, encoding="utf-8")

    def stored(self) -> dict:
        if not self.keyring_file.exists():
            return {}
        return json.loads(self.keyring_file.read_text(encoding="utf-8"))


@pytest.fixture
def run(tmp_path):
    return Runner(tmp_path)


@pytest.fixture
def project(run):
    root = run.tmp / "proj"
    result = run.ailoop("init", root)
    assert result.returncode == 0, result.stdout + result.stderr
    return root
