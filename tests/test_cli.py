"""The ailoop command line, run as a subprocess against the installed package."""
import json
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

import ailoop
from ailoop import auth, claude, cli, kit
from ailoop._kitref import KIT_REF

REPO = Path(__file__).resolve().parents[1]
KEY = "sk-ant-api03-" + "x" * 40 + "WXYZ"


# ------------------------------------------------------------ the package --

def test_version(run):
    out = run.ailoop("--version")
    assert out.returncode == 0 and ailoop.__version__ in out.stdout


def test_the_shipped_kit_is_the_pinned_commit():
    vendor = REPO / "vendor" / "ailoop-engineering"
    if not (vendor / ".git").exists():
        pytest.skip("no submodule checkout here")
    head = subprocess.run(["git", "-C", str(vendor), "rev-parse", "HEAD"],
                          capture_output=True, text=True).stdout.strip()
    assert head == KIT_REF, "update src/ailoop/_kitref.py when you move the submodule"


def test_the_shipped_kit_has_the_guard_rule_for_ailoop():
    policy = (kit.source_root() / "kit" / "template" / "loop" / "policy.py").read_text(encoding="utf-8")
    assert "_AILOOP" in policy, "the kit predates the guard rule that blocks the ailoop command"


def test_claude_code_is_bundled_and_new_enough():
    exe = claude.bundled_claude()
    assert exe is not None and exe.is_file()
    assert claude.version_tuple(claude.bundled_version()) >= (2, 1, 302)


@pytest.mark.parametrize("python,prefix,bad", [
    (r"C:\Users\u\AppData\Local\Microsoft\WindowsApps\python.exe", r"C:\x", True),
    ("/home/u/.local/pipx/venvs/ailoop/bin/python", "/home/u/.local/pipx/venvs/ailoop", True),
    (r"C:\Users\u\pipx\venvs\ailoop\Scripts\python.exe", r"C:\Users\u\pipx\venvs\ailoop", True),
    (r"A:\envs\proj\Scripts\python.exe", r"A:\envs\proj", False),
    ("/work/proj/.venv/bin/python", "/work/proj/.venv", False),
])
def test_interpreters_that_must_not_be_pinned(python, prefix, bad):
    assert (cli.interpreter_problem(python, prefix) is not None) is bad


# --------------------------------------------------------------------- init --

def test_init_installs_the_kit_and_pins_the_bundled_claude_code(project):
    for rel in ("loop/run_loop.py", "loop/policy.py", ".claude/hooks/guard.py",
                "verify/gatekit.py", "tests/pytest.ini", "loop/KIT_VERSION",
                "loop/briefs/generic/BOOTSTRAP-TEMPLATE.md",
                "loop/briefs/generic/PROJECT-INSTRUCTIONS.md",
                "loop/briefs/ML/ML-GATE-PATTERNS.md", "loop/briefs/MODEL-ROUTING.md"):
        assert (project / rel).is_file(), rel
    settings = json.loads((project / ".claude/settings.json").read_text(encoding="utf-8"))
    hook = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    assert Path(hook) == Path(sys.executable)
    cfg = json.loads((project / "loop/loop.json").read_text(encoding="utf-8"))
    assert cfg["claude_cmd"] == [str(claude.bundled_claude())]
    assert cfg["_readme"].startswith("Model routing")          # rest of the file untouched
    assert KIT_REF in (project / "loop/KIT_VERSION").read_text(encoding="utf-8")
    assert ".claude/settings.local.json" in (project / ".gitignore").read_text(encoding="utf-8")


def test_init_again_keeps_a_chosen_claude_code(run, project):
    kit.set_claude_cmd(project, ["C:/tools/claude.exe"])
    assert run.ailoop("init", project).returncode == 0
    assert claude.load_loop_config(project)["claude_cmd"] == ["C:/tools/claude.exe"]
    assert run.ailoop("init", project, "--claude", "system").returncode == 0
    assert claude.load_loop_config(project)["claude_cmd"] is None
    assert run.ailoop("init", project, "--claude", "bundled").returncode == 0
    assert claude.load_loop_config(project)["claude_cmd"] == [str(claude.bundled_claude())]


def test_the_installed_guard_stops_agents_running_ailoop(run, project):
    def guard(command):
        payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(project)}
        return subprocess.run([sys.executable, str(project / ".claude/hooks/guard.py")],
                              input=json.dumps(payload), capture_output=True, text=True,
                              env=run.env(CLAUDE_PROJECT_DIR=project, LOOP_STAGE="build"))
    for blocked in ("python -m ailoop.keyhelper", "ailoop key status", "ailoop doctor --live"):
        result = guard(blocked)
        assert result.returncode == 2 and "ailoop command" in result.stderr, blocked
    assert guard("python -m pytest tests -q").returncode == 0


# ---------------------------------------------------------------------- new --

@pytest.mark.parametrize("kind,folder", [("generic", "generic"), ("ml", "ML")])
def test_new_from_the_template(run, project, kind, folder):
    out = run.ailoop("new", project, "--kind", kind, "--template")
    assert out.returncode == 0, out.stdout
    written = (project / "BOOTSTRAP.md").read_text(encoding="utf-8")
    assert written == (project / f"loop/briefs/{folder}/BOOTSTRAP-TEMPLATE.md").read_text(encoding="utf-8")
    again = run.ailoop("new", project, "--template")
    assert again.returncode == 3 and "already exists" in again.stdout
    assert run.ailoop("new", project, "--template", "--force").returncode == 0


def test_new_needs_the_kit(run):
    out = run.ailoop("new", run.tmp / "empty", "--template")
    assert out.returncode == 3 and "ailoop init" in out.stdout


def test_new_interviews_on_the_harness_model_in_the_harness_stage(run, project):
    record = run.tmp / "record.json"
    out = run.ailoop("new", project, "--kind", "ml", LOOP_CLAUDE_CMD=run.fake_claude(),
                     AILOOP_TEST_RECORD=record, AILOOP_TEST_WRITE_BOOTSTRAP=1)
    assert out.returncode == 0, out.stdout
    call = json.loads(record.read_text(encoding="utf-8"))
    argv = call["argv"]
    assert argv[argv.index("--model") + 1] == "fable"
    assert argv[argv.index("--effort") + 1] == "xhigh"
    assert "loop/briefs/ML/PROJECT-INSTRUCTIONS.md" in argv[-1]
    assert "loop/briefs/ML/ML-GATE-PATTERNS.md" in argv[-1]
    assert sys.executable in argv[-1]
    assert call["LOOP_STAGE"] == "harness" and Path(call["cwd"]) == project
    assert (project / "BOOTSTRAP.md").is_file()


def test_new_reports_when_no_brief_was_written(run, project):
    out = run.ailoop("new", project, LOOP_CLAUDE_CMD=run.fake_claude())
    assert out.returncode == 1 and "No BOOTSTRAP.md" in out.stdout
    (project / "BOOTSTRAP.md").write_text("# old\n", encoding="utf-8")
    again = run.ailoop("new", project, "--force", LOOP_CLAUDE_CMD=run.fake_claude())
    assert again.returncode == 1, "an untouched old brief is not a new one"


# ---------------------------------------------------------------------- key --

def test_key_set_stores_the_key_and_points_claude_code_at_the_helper(run, project):
    out = run.ailoop("key", "set", project, stdin=KEY + "\n")
    assert out.returncode == 0, out.stdout
    assert KEY not in out.stdout + out.stderr                       # never echoed
    assert "...WXYZ" in out.stdout
    assert run.stored() == {f"{auth.SERVICE}/{auth.ACCOUNT}": KEY}

    local = json.loads((project / ".claude/settings.local.json").read_text(encoding="utf-8"))
    helper = local["apiKeyHelper"]
    assert helper == auth.helper_command(sys.executable)
    # Run the helper as Claude Code would: through a shell, stdout is the key.
    result = subprocess.run(shlex.split(helper) if sys.platform != "win32" else helper,
                            shell=sys.platform == "win32", capture_output=True, text=True,
                            env=run.env())
    assert result.returncode == 0 and result.stdout == KEY

    status = run.ailoop("key", "status", project)
    assert "In use: apiKeyHelper" in status.stdout and KEY not in status.stdout


def test_an_environment_key_wins_and_status_says_so(run, project):
    assert run.ailoop("key", "set", project, stdin=KEY).returncode == 0
    other = "sk-ant-api03-" + "y" * 40 + "ENVV"
    status = run.ailoop("key", "status", project, ANTHROPIC_API_KEY=other)
    assert "In use: ANTHROPIC_API_KEY" in status.stdout
    assert "Ignored while that is set: apiKeyHelper" in status.stdout
    assert other not in status.stdout


def test_a_cloud_provider_comes_first(run, project):
    status = run.ailoop("key", "status", project, CLAUDE_CODE_USE_BEDROCK=1, ANTHROPIC_API_KEY=KEY)
    assert "In use: cloud provider (Amazon Bedrock" in status.stdout


@pytest.mark.parametrize("bad,why", [
    ("", "no key"),
    ("sk-ant-api03-abc def", "spaces"),
    ("sk-ant-admin01-" + "z" * 40, "Admin API key"),
])
def test_key_set_refuses_bad_keys(run, project, bad, why):
    out = run.ailoop("key", "set", project, stdin=bad)
    assert out.returncode == 3 and why in out.stdout
    assert run.stored() == {} and not (project / ".claude/settings.local.json").exists()


def test_key_set_needs_the_kit(run):
    out = run.ailoop("key", "set", run.tmp / "empty", stdin=KEY)
    assert out.returncode == 3 and run.stored() == {}


def test_key_clear(run, project):
    assert run.ailoop("key", "set", project, stdin=KEY).returncode == 0
    out = run.ailoop("key", "clear", project, "--keep-stored")
    assert out.returncode == 0 and run.stored()
    assert not (project / ".claude/settings.local.json").exists()
    assert run.ailoop("key", "clear", project).returncode == 0
    assert run.stored() == {}


def test_the_helper_prints_nothing_without_a_key(run):
    out = subprocess.run([sys.executable, "-m", "ailoop.keyhelper"], capture_output=True,
                         text=True, env=run.env())
    assert out.returncode == 1 and out.stdout == "" and "ailoop key set" in out.stderr


# ------------------------------------------------------------------- doctor --

def test_doctor_checks_then_runs_the_kit_doctor(run, project):
    out = run.ailoop("doctor", project, LOOP_CLAUDE_CMD=run.fake_claude())
    assert "ailoop doctor" in out.stdout and kit.kit_label() in out.stdout
    assert "Loop doctor" in out.stdout and "Claude Code 2.9.9" in out.stdout
    assert out.returncode == 0, out.stdout


def test_doctor_reports_the_bundled_version_without_running_it(project, monkeypatch, capsys):
    # The project is pinned to the bundled binary. The kit's doctor (which would
    # run it) is replaced, so only ailoop's own checks run, in this process.
    for name in ("LOOP_CLAUDE_CMD", "ANTHROPIC_API_KEY", "CLAUDE_CODE_USE_BEDROCK"):
        monkeypatch.delenv(name, raising=False)
    calls = []
    monkeypatch.setattr(cli.subprocess, "call", lambda argv, **kw: calls.append(argv) or 0)
    assert cli.main(["doctor", str(project)]) == 0
    out = capsys.readouterr().out
    assert f"bundled Claude Code {claude.bundled_version()}" in out
    assert calls and calls[0][1:] == [str(project / "loop" / "run_loop.py"), "doctor"]


def test_doctor_warns_when_the_project_kit_is_from_another_version(run, project):
    (project / kit.VERSION_FILE).write_text("ailoop 0.0.1\n", encoding="utf-8")
    out = run.ailoop("doctor", project, LOOP_CLAUDE_CMD=run.fake_claude())
    assert "different ailoop or kit version" in out.stdout
