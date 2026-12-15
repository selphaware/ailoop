"""The ailoop command line, run as a subprocess against the installed package."""
import importlib.metadata
import json
import os
import shlex
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest

import ailoop
from ailoop import auth, claude, cli, interview, kit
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


def fake_system_claude(folder: Path) -> Path:
    """A separately installed `claude` (never run) in its own folder."""
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        exe = folder / "claude.cmd"
        exe.write_text("@echo off\r\n", encoding="utf-8")
    else:
        exe = folder / "claude"
        exe.write_text("#!/bin/sh\n", encoding="utf-8")
        exe.chmod(0o755)
    return exe


def path_with(*folders) -> str:
    return os.pathsep.join([sysconfig.get_path("scripts"), *map(str, folders),
                            os.environ.get("PATH", "")])


def test_init_again_keeps_a_chosen_claude_code(run, project):
    kit.set_claude_cmd(project, ["C:/tools/claude.exe"])
    assert run.ailoop("init", project).returncode == 0
    assert claude.load_loop_config(project)["claude_cmd"] == ["C:/tools/claude.exe"]
    assert run.ailoop("init", project, "--claude", "bundled").returncode == 0
    assert claude.load_loop_config(project)["claude_cmd"] == [str(claude.bundled_claude())]


def test_init_system_pins_your_own_claude_code_not_this_environments(run, project):
    mine = fake_system_claude(run.tmp / "my-tools")
    out = run.ailoop("init", project, "--claude", "system", PATH=path_with(mine.parent))
    assert out.returncode == 0, out.stdout
    pinned = claude.load_loop_config(project)["claude_cmd"]
    assert len(pinned) == 1 and Path(pinned[0]) == mine   # Windows may report claude.CMD


def test_init_system_stops_when_there_is_no_claude_code_of_your_own(run, project):
    out = run.ailoop("init", project, "--claude", "system",
                     PATH=os.pathsep.join([sysconfig.get_path("scripts"), str(run.tmp)]))
    assert out.returncode == 3 and "no separately installed Claude Code" in out.stdout


# ------------------------------------------------------- the claude command --

def test_installing_ailoop_gives_you_a_claude_command():
    scripts = [ep for ep in importlib.metadata.entry_points(group="console_scripts")
               if ep.name == "claude" and ep.value == "ailoop.claude:main"]
    assert scripts, "the claude entry point is missing from the installed package"
    assert shutil.which("claude", path=sysconfig.get_path("scripts"))


def test_claude_runs_the_bundled_copy_with_your_arguments(monkeypatch):
    calls = []
    monkeypatch.setattr(claude, "_run", lambda argv: calls.append(argv) or 0)
    assert claude.main(["auth", "login"]) == 0
    assert calls == [[str(claude.bundled_claude()), "auth", "login"]]


def test_claude_says_so_when_the_bundled_copy_is_missing(monkeypatch, capsys):
    monkeypatch.setattr(claude, "bundled_claude", lambda: None)
    assert claude.main([]) == 127
    assert "Reinstall ailoop" in capsys.readouterr().err


def test_system_claude_skips_this_environments_own_claude(run, monkeypatch):
    mine = fake_system_claude(run.tmp / "elsewhere")
    monkeypatch.setenv("PATH", os.pathsep.join([sysconfig.get_path("scripts"), str(mine.parent)]))
    assert claude.system_claude() == mine
    monkeypatch.setenv("PATH", sysconfig.get_path("scripts"))
    assert claude.system_claude() is None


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


def answering(monkeypatch, *answers):
    replies = iter(answers)
    monkeypatch.setattr("builtins.input", lambda prompt="": next(replies))


def test_the_menus_recommend_fable_at_xhigh(monkeypatch, capsys):
    answering(monkeypatch, "", "")
    assert interview.choose_model() == ("fable", "xhigh")
    shown = capsys.readouterr().out
    assert "1) Fable" in shown and "Recommended" in shown
    assert "4) xhigh" in shown and "5) max" in shown


def test_the_effort_menu_follows_any_model_and_defaults_to_xhigh(monkeypatch):
    answering(monkeypatch, "2", "")
    assert interview.choose_model() == ("opus", "xhigh")
    answering(monkeypatch, "3", "3")
    assert interview.choose_model() == ("sonnet", "high")
    answering(monkeypatch, "5")
    assert interview.choose_model("opus") == ("opus", "max")
    assert interview.choose_model("opus", "low") == ("opus", "low")       # no menus at all


def test_new_chat_holds_the_interview_inside_claude_code(run, project):
    record = run.tmp / "record.json"
    out = run.ailoop("new", project, "--kind", "ml", "--chat", "--model", "opus",
                     LOOP_CLAUDE_CMD=run.fake_claude(), AILOOP_TEST_RECORD=record,
                     AILOOP_TEST_WRITE_BOOTSTRAP=1)
    assert out.returncode == 0, out.stdout
    call = json.loads(record.read_text(encoding="utf-8"))
    argv = call["argv"]
    assert argv[argv.index("--model") + 1] == "opus"
    assert argv[argv.index("--effort") + 1] == "xhigh"
    assert "-p" not in argv
    assert "loop/briefs/ML/PROJECT-INSTRUCTIONS.md" in argv[-1]
    assert "loop/briefs/ML/ML-GATE-PATTERNS.md" in argv[-1]
    assert sys.executable in argv[-1]
    assert call["LOOP_STAGE"] == "harness" and Path(call["cwd"]) == project
    assert claude.load_loop_config(project)["roles"]["harness"]["model"] == "opus"   # the ceiling


@pytest.mark.parametrize("terminal", [True, False])
def test_the_opening_message_has_no_breaks_mid_sentence(project, terminal):
    for line in interview.opening(project, "generic", sys.executable, terminal).splitlines():
        assert not line or line.startswith(("- ", "You ", "The ", "Where ", "Begin ")), line


def test_new_reports_when_no_brief_was_written(run, project):
    out = run.ailoop("new", project, "--chat", "--model", "opus", LOOP_CLAUDE_CMD=run.fake_claude())
    assert out.returncode == 1 and "No BOOTSTRAP.md" in out.stdout
    (project / "BOOTSTRAP.md").write_text("# old\n", encoding="utf-8")
    again = run.ailoop("new", project, "--chat", "--model", "opus", "--force",
                       LOOP_CLAUDE_CMD=run.fake_claude())
    assert again.returncode == 1, "an untouched old brief is not a new one"


# --------------------------------------------- the interview, in this terminal --

WRITER = [
    {"result": "What do you want to build?"},
    {"result": "1. Which file holds the deals?\n2. What total do you need?"},
    {"result": "The brief commits to a totals report.\nBRIEF WRITTEN",
     "write": {"BOOTSTRAP.md": "# Brief\n"}},
]


def test_the_interview_happens_here_and_claude_code_writes_the_brief(run, project):
    env = run.scripted({"harness:*:*": WRITER})
    answers = "\n\n" "A deal totals report\n\n" "1. data/deals.csv\n2. the sum\n\n" "\n"
    out = run.ailoop("new", project, stdin=answers, **env)
    assert out.returncode == 0, out.stdout
    assert "What do you want to build?" in out.stdout and "Which file holds" in out.stdout
    assert "BRIEF WRITTEN" not in out.stdout                       # the marker is not shown
    assert (project / "BOOTSTRAP.md").read_text(encoding="utf-8") == "# Brief\n"
    calls = run.calls()
    assert [c["stage"] for c in calls] == ["harness"] * 3
    assert {(c["model"], c["effort"], c["permission_mode"]) for c in calls} == {("fable", "xhigh", "auto")}
    assert "-p" in calls[0]["argv"] and "Bootstrap Writer" in calls[0]["prompt"]
    assert "BRIEF WRITTEN" in calls[0]["prompt"]
    assert calls[1]["prompt"] == "A deal totals report"
    assert calls[2]["prompt"] == "1. data/deals.csv\n2. the sum"
    assert [c["resume"] for c in calls] == [None, "sess-1", "sess-2"]   # one session throughout


def test_changes_can_be_asked_for_after_the_brief_is_written(run, project):
    env = run.scripted({"harness:*:*": WRITER[:1] + WRITER[2:] + [
        {"result": "Done: weekly now.\nBRIEF WRITTEN", "write": {"BOOTSTRAP.md": "# Weekly\n"}}]})
    answers = "A report\n\n" "Make it weekly\n\n" "\n"
    out = run.ailoop("new", project, "--model", "opus", "--effort", "high", stdin=answers, **env)
    assert out.returncode == 0, out.stdout
    assert (project / "BOOTSTRAP.md").read_text(encoding="utf-8") == "# Weekly\n"
    assert run.calls()[-1]["prompt"] == "Make it weekly"


def test_quitting_before_the_brief_is_written(run, project):
    env = run.scripted({"harness:*:*": WRITER})
    out = run.ailoop("new", project, "--model", "opus", "--effort", "high", stdin="/quit\n", **env)
    assert out.returncode == 1 and "No BOOTSTRAP.md" in out.stdout
    assert len(run.calls()) == 1


def test_not_signed_in_says_how_to_sign_in(run, project):
    env = run.scripted({"harness:*:*": [
        {"is_error": True, "result": "Not logged in · Please run /login", "turns": 0, "cost": 0}]})
    out = run.ailoop("new", project, "--model", "opus", "--effort", "high", **env)
    assert out.returncode == 1
    assert "not signed in" in out.stdout and "/login" in out.stdout and "ailoop key set" in out.stdout


def test_an_error_from_claude_code_is_shown(run, project):
    env = run.scripted({"harness:*:*": [
        {"is_error": True, "result": "Overloaded, try later", "turns": 0, "cost": 0}]})
    out = run.ailoop("new", project, "--model", "opus", "--effort", "high", stdin="n\n", **env)
    assert out.returncode == 1 and "could not reply: Overloaded" in out.stdout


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


def test_key_set_without_a_password_store_points_to_the_other_ways(run, project):
    out = run.ailoop("key", "set", project, stdin=KEY,
                     PYTHON_KEYRING_BACKEND="keyring.backends.fail.Keyring")
    assert out.returncode == 3 and "no password store" in out.stdout
    assert "/login" in out.stdout and "read -rs ANTHROPIC_API_KEY" in out.stdout
    assert not (project / ".claude/settings.local.json").exists()


def test_status_with_nothing_set_explains_both_ways_to_sign_in(run, project):
    out = run.ailoop("key", "status", project)
    assert "Claude Code's own sign-in" in out.stdout
    assert "/login" in out.stdout and "ailoop key set" in out.stdout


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


# --------------------------------------------------------- verbose, and input --

def test_verbose_shows_what_claude_code_is_doing(run, project):
    record = run.tmp / "record.json"
    out = run.ailoop("new", project, "--model", "opus", "--effort", "high", "--verbose",
                     stdin="/quit\n", LOOP_CLAUDE_CMD=run.fake_claude(), AILOOP_TEST_RECORD=record)
    argv = json.loads(record.read_text(encoding="utf-8"))["argv"]
    assert "stream-json" in argv and "--verbose" in argv
    assert "- Read loop/briefs/generic/PROJECT-INSTRUCTIONS.md" in out.stdout
    assert "Let me read the instructions." in out.stdout
    assert "- Write loop/policy.py" in out.stdout
    assert "refused: BLOCKED by the harness guard" in out.stdout
    assert "What do you want to build?" in out.stdout             # the reply itself


def test_without_verbose_it_waits_quietly_for_one_result(run, project):
    record = run.tmp / "record.json"
    out = run.ailoop("new", project, "--model", "opus", "--effort", "high",
                     stdin="/quit\n", LOOP_CLAUDE_CMD=run.fake_claude(), AILOOP_TEST_RECORD=record)
    argv = json.loads(record.read_text(encoding="utf-8"))["argv"]
    assert argv[argv.index("--output-format") + 1] == "json" and "--verbose" not in argv
    assert "- Read" not in out.stdout and "What do you want to build?" in out.stdout


def test_tool_calls_are_described_in_one_line(tmp_path):
    say = interview.describe_tool
    assert say("Read", {"file_path": str(tmp_path / "spec.md")}, tmp_path) == "Read spec.md"
    assert say("Bash", {"command": "ls -la\n  loop"}, tmp_path) == "Bash: ls -la loop"
    assert say("Grep", {"pattern": "def test_"}, tmp_path) == "Grep def test_"
    assert say("Mystery", {}, tmp_path) == "Mystery"
    assert len(say("Bash", {"command": "x" * 500}, tmp_path)) < 130


def test_arrow_keys_are_not_sent_as_answers(monkeypatch):
    from ailoop import ui
    assert ui.clean("\x1b[B") == "" and ui.clean("yes\x1b[A") == "yes"
    replies = iter(["\x1b[B", ""])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(replies))
    assert ui.read_answer() == ""          # an arrow key alone is an empty answer


def test_bold_is_rendered_or_dropped():
    from ailoop import ui
    assert ui.render("**F1:** rules", tty=False) == "F1: rules"
    assert ui.render("**F1:** rules", tty=True) == "\x1b[1mF1:\x1b[0m rules"


@pytest.mark.parametrize("terminal", [True, False])
def test_the_writer_is_told_not_to_ask_for_installs(project, terminal):
    text = interview.opening(project, "generic", sys.executable, terminal)
    assert "Don't ask the user to install anything" in text and "Playwright and Chromium" in text


def test_new_carries_on_an_interview_that_was_stopped(run, project):
    first = run.ailoop("new", project, "--model", "opus", "--effort", "high",
                       stdin="A report\n\n/quit\n", **run.scripted({"harness:*:*": WRITER[:2]}))
    assert "Run `ailoop new` again to carry on with the interview" in first.stdout
    before = len(run.calls())
    out = run.ailoop("new", project, stdin="y\n1. deals.csv\n\n\n",
                     **run.scripted({"harness:*:*": WRITER[2:]}))
    assert out.returncode == 0, out.stdout
    assert "Which file holds the deals?" in out.stdout            # the question it was waiting on
    (call,) = run.calls()[before:]
    assert (call["resume"], call["model"], call["prompt"]) == ("sess-2", "opus", "1. deals.csv")


def test_an_interview_claude_code_no_longer_has_can_be_started_again(run, project):
    run.ailoop("new", project, "--model", "opus", "--effort", "high", stdin="A report\n\n/quit\n",
               **run.scripted({"harness:*:*": WRITER[:2]}))
    gone = {"raw": "", "rc": 1}                                   # nothing usable comes back
    env = run.scripted({"harness:*:*": [gone, WRITER[0], WRITER[2]]})
    before = len(run.calls())
    out = run.ailoop("new", project, stdin="y\nMy answer\n\ny\nA report\n\n\n", **env)
    # carry on; an answer; start again; the first answer again; the brief is right
    assert "Claude Code may no longer have that interview. Start it again" in out.stdout
    assert out.returncode == 0, out.stdout
    resumes = [c["resume"] for c in run.calls()[before:]]
    assert resumes[0] == "sess-2" and resumes[1] is None          # the second is a new session
    assert "Bootstrap Writer" in run.calls()[before + 1]["prompt"]
