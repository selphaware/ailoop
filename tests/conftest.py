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
KIT_FAKE = HERE.parent / "vendor" / "ailoop-engineering" / "kit" / "tests" / "fake_claude.py"
CREDENTIAL_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN",
                   "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY",
                   "LOOP_CLAUDE_CMD", "LOOP_STAGE", "LOOP_DRIVER", "CLAUDE_PROJECT_DIR")


class Runner:
    def __init__(self, tmp_path: Path):
        self.tmp = tmp_path
        self.keyring_file = tmp_path / "keyring.json"
        self.config_dir = tmp_path / "claude-config"
        self.config_dir.mkdir()
        self.gitconfig = tmp_path / "gitconfig"
        self.gitconfig.write_text("[init]\n\tdefaultBranch = main\n", encoding="utf-8")
        self.scenario = tmp_path / "scenario.json"
        self.fake_log = tmp_path / "fake.log"

    def env(self, **extra) -> dict:
        env = {k: v for k, v in os.environ.items() if k not in CREDENTIAL_VARS}
        env.update({
            "PYTHON_KEYRING_BACKEND": "filekeyring.FileKeyring",
            "AILOOP_TEST_KEYRING": str(self.keyring_file),
            "PYTHONPATH": os.pathsep.join([str(HERE), env.get("PYTHONPATH", "")]).rstrip(os.pathsep),
            "CLAUDE_CONFIG_DIR": str(self.config_dir),
            "PYTHONIOENCODING": "utf-8",
            # git: a fixed identity, and none of the person's own configuration
            "GIT_CONFIG_GLOBAL": str(self.gitconfig), "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "ailoop tests", "GIT_AUTHOR_EMAIL": "tests@example.com",
            "GIT_COMMITTER_NAME": "ailoop tests", "GIT_COMMITTER_EMAIL": "tests@example.com",
        })
        for name, value in extra.items():
            if value is None:
                env.pop(name, None)       # None removes a variable
            else:
                env[name] = str(value)
        return env

    def fake_claude(self) -> str:
        return json.dumps([sys.executable, str(HERE / "fake_claude.py")])

    def scripted(self, scenario: dict) -> dict:
        """Environment for the kit's scripted Claude Code, which plays every stage."""
        if not KIT_FAKE.is_file():
            pytest.skip("needs the kit's tests (the vendor/ailoop-engineering submodule)")
        self.scenario.write_text(json.dumps(scenario), encoding="utf-8")
        self.scenario.with_suffix(".count").unlink(missing_ok=True)
        return {"LOOP_CLAUDE_CMD": json.dumps([sys.executable, str(KIT_FAKE)]),
                "FAKE_SCENARIO": str(self.scenario), "FAKE_LOG": str(self.fake_log)}

    def calls(self) -> list:
        if not self.fake_log.exists():
            return []
        return [json.loads(line) for line in self.fake_log.read_text(encoding="utf-8").splitlines()]

    def git(self, root: Path, *args) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=root, env=self.env(), capture_output=True,
                              text=True, encoding="utf-8")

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
