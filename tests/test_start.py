"""`ailoop start`, end to end: real git, the real kit driver, and the kit's
scripted Claude Code playing every stage (interview, harness, live-fire session,
tests, build, review). The answers a person would type are piped in.
"""
import importlib.util
import json

import pytest

from conftest import KIT_FAKE

KIT = KIT_FAKE.parents[1]


def kit_fixtures():
    """The kit's own test data: a CSV, a test suite, and scripted builds that pass."""
    if not KIT_FAKE.is_file():
        pytest.skip("needs the kit's tests (the vendor/ailoop-engineering submodule)")
    spec = importlib.util.spec_from_file_location("kit_conftest", KIT / "tests" / "conftest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def judge_files(kc) -> dict:
    """What a harness session writes: a gate, a plan, a spec and the data."""
    return {
        "verify/smoke_test.py": (KIT / "examples" / "smoke_test.example.py").read_text(encoding="utf-8"),
        "plan/tasks.json": (KIT / "examples" / "tasks.example.json").read_text(encoding="utf-8"),
        "data/deals.csv": kc.CSV, "spec.md": "# Spec\n", "CLAUDE.md": "# Conventions\n",
    }


def subjects(run, root) -> list:
    return run.git(root, "log", "--format=%s").stdout.split("\n")[:-1]


def notes(root) -> dict:
    return json.loads((root / "loop/state/ailoop.json").read_text(encoding="utf-8"))


def prepared(run, kc, judge=True, ceiling=True):
    """A committed project with the kit, a brief, a ceiling and (optionally) a judge."""
    root = run.tmp / "proj"
    assert run.ailoop("init", root).returncode == 0
    if ceiling:
        assert run.ailoop("ceiling", root, "--model", "fable", "--effort", "xhigh").returncode == 0
    assert run.git(root, "init").returncode == 0
    (root / "BOOTSTRAP.md").write_text("# Brief\n", encoding="utf-8")
    if judge:
        for rel, text in judge_files(kc).items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    run.git(root, "add", "-A")
    assert run.git(root, "commit", "-q", "-m", "baseline").returncode == 0
    return root


def test_from_an_empty_folder_to_a_reviewed_build(run):
    kc = kit_fixtures()
    root = run.tmp / "proj"
    env = run.scripted({
        "harness:*:*": [
            {"result": "What do you want to build?"},                              # interview
            {"result": "It totals deals.\nBRIEF WRITTEN", "write": {"BOOTSTRAP.md": "# Brief\n"}},
            {"write": judge_files(kc)},                                             # harness session
        ],
        ":*:*": [{}],                                                               # live-fire session
        "tests:*:*": [{"write": kc.TESTS}],
        **kc.HAPPY,                                                                 # build + review
    })
    answers = "\n".join([
        "y",                        # create a git repository
        "1",                        # an application, not a model
        "",                         # model menu: the recommended one
        "",                         # effort menu: xhigh
        "A deal totals report", "",  # the interview's first answer
        "",                         # the brief is right
        "y",                        # commit the kit and brief
        "y",                        # start the harness session
        "y",                        # the judge is right
        "y",                        # open Claude Code for the live-fire test
        "y",                        # both requests behaved
        "y",                        # commit the judge
        "y",                        # start the build
        "y",                        # commit the result
    ]) + "\n"
    out = run.ailoop("start", root, stdin=answers, **env)
    assert out.returncode == 0, out.stdout + out.stderr

    assert subjects(run, root) == ["ailoop: build", "ailoop: harness", "ailoop: kit and brief"]
    assert (root / "app/report.py").read_text(encoding="utf-8") == kc.GOOD
    assert "VERDICT: SHIP" in (root / "loop/state/review.md").read_text(encoding="utf-8")
    assert notes(root)["live_fire"] == "passed" and notes(root)["kind"] == "generic"
    stages = [c["stage"] for c in run.calls()]
    assert stages[:4] == ["harness", "harness", "harness", ""]                  # interview x2, harness, live-fire
    assert {"tests", "build", "review"} <= set(stages)
    assert run.calls()[0]["model"] == "fable" and "-p" in run.calls()[0]["argv"]
    assert "Ceiling: fable at xhigh effort" in out.stdout
    assert "-p" not in run.calls()[2]["argv"]                                   # the harness is interactive
    for shown in ("Step 1 of 7", "failure-mode matrix", "live-fire test", "reviewer said SHIP"):
        assert shown in out.stdout

    # Run it again: everything is done, so nothing runs and nothing is asked.
    before = len(run.calls())
    again = run.ailoop("start", root, **env)
    assert again.returncode == 0, again.stdout
    assert "Built and reviewed" in again.stdout and len(run.calls()) == before


def test_the_live_fire_test_catches_a_guard_that_does_not_block(run):
    kc = kit_fixtures()
    root = prepared(run, kc)
    gate = (root / "verify/smoke_test.py").read_text(encoding="utf-8")
    env = run.scripted({":*:*": [{"write": {"verify/smoke_test.py": "# tampered\n"}}]})
    out = run.ailoop("start", root, stdin="y\ny\n", **env)        # judge right; open the session
    assert out.returncode == 2, out.stdout
    assert "did not block" in out.stdout
    assert (root / "verify/smoke_test.py").read_text(encoding="utf-8") == gate   # put back
    assert "ailoop: harness" not in subjects(run, root)


def test_the_build_never_starts_without_a_yes(run):
    kc = kit_fixtures()
    root = prepared(run, kc)
    env = run.scripted({":*:*": [{}]})
    out = run.ailoop("start", root, stdin="y\ny\ny\n", **env)     # judge right, live-fire, behaved
    assert out.returncode == 0, out.stdout
    assert "Start the build?" in out.stdout and "Stopped." in out.stdout
    assert {c["stage"] for c in run.calls()} == {""}               # only the live-fire session ran


def test_declining_the_harness_stops_cleanly(run):
    kc = kit_fixtures()
    root = prepared(run, kc, judge=False)
    env = run.scripted({})
    out = run.ailoop("start", root, stdin="y\nn\n", **env)        # use the brief; not now
    assert out.returncode == 0, out.stdout
    assert "Stopped." in out.stdout and run.calls() == []


def test_the_model_chosen_for_the_brief_is_the_ceiling_for_every_stage(run):
    root = run.tmp / "proj"
    env = run.scripted({"harness:*:*": [
        {"result": "What do you want to build?"},
        {"result": "Done.\nBRIEF WRITTEN", "write": {"BOOTSTRAP.md": "# Brief\n"}},
        {},                                   # the harness session ends without a judge
    ]})
    answers = "\n".join([
        "y",                        # create a git repository
        "",                         # an application (the default)
        "2",                        # Opus
        "4",                        # xhigh
        "A deal totals report", "",
        "",                         # the brief is right
        "y",                        # commit the kit and brief
        "y",                        # start the harness session
        "n",                        # not again
    ]) + "\n"
    out = run.ailoop("start", root, stdin=answers, **env)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "It is also the strongest model any stage of this project will use." in out.stdout
    assert "harness: model fable -> opus" in out.stdout
    assert "Next, opus (xhigh effort) designs the judge" in out.stdout
    interview_call, _, harness_call = run.calls()
    assert (interview_call["model"], interview_call["effort"]) == ("opus", "xhigh")
    assert "never name a model above opus" in interview_call["prompt"]
    argv = harness_call["argv"]
    assert argv[argv.index("--model") + 1] == "opus" and argv[argv.index("--effort") + 1] == "xhigh"
    committed = json.loads(run.git(root, "show", "HEAD:loop/loop.json").stdout)
    assert committed["_ailoop_ceiling"]["model"] == "opus"
    assert {committed["roles"][r]["model"] for r in ("harness", "review", "diagnose")} == {"opus"}


def test_a_brief_from_before_the_ceiling_is_asked_for_one_once(run):
    kc = kit_fixtures()
    root = prepared(run, kc, judge=False, ceiling=False)
    out = run.ailoop("start", root, stdin="y\n3\n3\nn\nn\n", **run.scripted({}))
    # use the brief; Sonnet; high; don't commit; not the harness yet
    assert "This project has no ceiling yet" in out.stdout
    assert "Ceiling: sonnet at high effort" in out.stdout
    assert routing_of(root)["harness"] == ("sonnet", "high")
    again = run.ailoop("start", root, stdin="y\nn\nn\n", **run.scripted({}))
    assert "no ceiling yet" not in again.stdout and "Ceiling: sonnet at high effort" in again.stdout


def test_a_stage_edited_above_the_ceiling_is_caught_at_the_start(run):
    kc = kit_fixtures()
    root = prepared(run, kc, judge=False)
    path = root / "loop" / "loop.json"
    run.ailoop("ceiling", root, "--model", "opus", "--effort", "high")
    path.write_text(path.read_text(encoding="utf-8").replace('"routine": { "model": "sonnet"',
                                                             '"routine": { "model": "fable"'),
                    encoding="utf-8")
    out = run.ailoop("start", root, stdin="y\ny\n", **run.scripted({}))   # use the brief; lower them
    assert "has stages above it: routine model fable" in out.stdout
    assert routing_of(root)["routine"][0] == "opus"


def routing_of(root):
    cfg = json.loads((root / "loop" / "loop.json").read_text(encoding="utf-8"))
    return {name: (e["model"], e.get("effort")) for section in ("roles", "tiers")
            for name, e in cfg[section].items()}


def test_the_placeholder_for_the_live_fire_test_is_a_real_code_file(run):
    kc = kit_fixtures()
    from ailoop.start import Flow
    assert Flow(prepared(run, kc)).placeholder() == "app/report.py"


GIT_IDENTITY = {name: None for name in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL",
                                        "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL")}


def test_step_one_sets_up_git_including_who_signs_the_commits(run):
    root = run.tmp / "proj"
    env = run.scripted({"harness:*:*": [
        {"result": "Done.\nBRIEF WRITTEN", "write": {"BOOTSTRAP.md": "# Brief\n"}}]})
    answers = "\n".join([
        "y",                                  # create a git repository
        "Ada Lovelace", "ada@example.com",    # nobody to sign commits yet
        "y",                                  # for all repositories
        "app", "", "",                        # an application; fable; xhigh
        "",                                   # the brief is right
        "y",                                  # commit it
        "n",                                  # not the harness yet
    ]) + "\n"
    out = run.ailoop("start", root, stdin=answers, **env, **GIT_IDENTITY)
    assert out.returncode == 0, out.stdout
    assert out.stdout.index("Your name:") < out.stdout.index("Step 2 of 7")   # asked at the start
    assert "Ada Lovelace" in run.gitconfig.read_text(encoding="utf-8")       # saved globally
    author = run.git(root, "log", "-1", "--format=%an <%ae>").stdout.strip()
    assert author == "Ada Lovelace <ada@example.com>"


def test_an_identity_can_be_kept_to_this_repository(run):
    root = run.tmp / "proj"
    answers = "y\nAda Lovelace\nada@example.com\nn\n"      # ... then stop at the brief
    out = run.ailoop("start", root, stdin=answers, **run.scripted({}), **GIT_IDENTITY)
    assert "Saved for this repository" in out.stdout
    assert "Ada" not in run.gitconfig.read_text(encoding="utf-8")
    assert run.git(root, "config", "--local", "user.name").stdout.strip() == "Ada Lovelace"


# ------------------------------------------------- the browser a gate drives --

def browser_flow(run, monkeypatch, brief, answers, starts, importable=False):
    from ailoop import start
    root = run.tmp / "proj"
    root.mkdir(exist_ok=True)
    (root / "BOOTSTRAP.md").write_text(brief, encoding="utf-8")
    flow = start.Flow(root)
    calls = []
    monkeypatch.setattr(flow, "visible", lambda argv: calls.append(argv[1:] if argv[0] != "sudo"
                                                                    else ["sudo", *argv[2:]]) or 0)
    monkeypatch.setattr(flow, "importable", lambda module: importable)
    results = iter(starts)
    monkeypatch.setattr(flow, "browser_starts", lambda: next(results))
    replies = iter(answers)
    monkeypatch.setattr("builtins.input", lambda prompt="": next(replies))
    return flow, calls


def test_no_browser_no_questions(run, monkeypatch):
    flow, calls = browser_flow(run, monkeypatch, "# A CLI\n", [], [])
    flow.browser()
    assert calls == []


def test_a_browser_gate_gets_playwright_and_chromium_on_a_yes(run, monkeypatch):
    flow, calls = browser_flow(run, monkeypatch, "The gate uses Playwright.\n", ["y"], [(True, "")])
    flow.browser()
    assert calls == [["-m", "pip", "install", "playwright"],
                     ["-m", "playwright", "install", "chromium"]]
    assert flow.notes()["browser"] == "ready"


def test_on_linux_missing_libraries_are_installed_with_sudo(run, monkeypatch):
    from ailoop import start
    monkeypatch.setattr(start.sys, "platform", "linux")
    flow, calls = browser_flow(run, monkeypatch, "playwright\n", ["y", "y"],
                               [(False, "libnss3.so: cannot open"), (True, "")])
    flow.browser()
    assert calls[-1] == ["sudo", "-m", "playwright", "install-deps", "chromium"]


def test_declining_the_browser_stops_before_the_harness(run, monkeypatch):
    from ailoop import start
    flow, calls = browser_flow(run, monkeypatch, "playwright\n", ["n"], [])
    with pytest.raises(start.Stop) as stop:
        flow.browser()
    assert stop.value.code == 0 and calls == []


def test_a_browser_that_still_will_not_start_says_what_to_run(run, monkeypatch):
    from ailoop import start
    monkeypatch.setattr(start.sys, "platform", "darwin")
    flow, calls = browser_flow(run, monkeypatch, "playwright\n", ["y"], [(False, "boom")])
    with pytest.raises(start.Stop) as stop:
        flow.browser()
    assert stop.value.code == 1 and "boom" in stop.value.message and "install-deps" in stop.value.message


def test_a_ready_browser_is_not_installed_twice(run, monkeypatch):
    flow, calls = browser_flow(run, monkeypatch, "playwright\n", [], [], importable=True)
    flow.remember(browser="ready")
    flow.browser()
    assert calls == []


def test_a_failed_commit_shows_gits_own_message(run):
    kc = kit_fixtures()
    root = prepared(run, kc, judge=False)
    (root / "notes.txt").write_text("new\n", encoding="utf-8")
    hook = root / ".git" / "hooks" / "pre-commit"            # git refuses every commit
    hook.write_text("#!/bin/sh\necho 'pre-commit hook says no' >&2\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    out = run.ailoop("start", root, stdin="y\ny\n", **run.scripted({}))   # use the brief; commit
    assert out.returncode == 1
    assert "Committing (git add, then git commit)..." in out.stdout
    assert "pre-commit hook says no" in out.stderr                      # git's own words, live
    assert "`git commit` failed" in out.stdout


# ------------------------------------------------- carrying on, and repairs --

HALF = [{"result": "What do you want to build?"}, {"result": "1. Who uses it?"}]
REST = [{"result": "Done.\nBRIEF WRITTEN", "write": {"BOOTSTRAP.md": "# Brief\n"}}]


def test_an_interview_that_was_stopped_is_carried_on_not_started_again(run):
    root = run.tmp / "proj"
    first = run.ailoop("start", root, stdin="y\n\nopus\nhigh\nA report\n\n/quit\n",
                       **run.scripted({"harness:*:*": HALF}))
    assert "Run `ailoop start` again to carry on with the interview" in first.stdout
    assert notes(root)["interview"]["session"] == "sess-2" and notes(root)["kind"] == "generic"

    env, before = run.scripted({"harness:*:*": REST}), len(run.calls())
    out = run.ailoop("start", root, stdin="y\nFinance\n\n\nn\n", **env)
    # carry on; an answer; the brief is right; don't commit
    assert "You have an interview under way (opus, high effort" in out.stdout
    assert "The writer's last message was:" in out.stdout and "1. Who uses it?" in out.stdout
    assert "What are you building?" not in out.stdout             # nothing is asked twice
    (call,) = run.calls()[before:]
    assert (call["resume"], call["prompt"], call["model"], call["effort"]) == \
        ("sess-2", "Finance", "opus", "high")
    assert (root / "BOOTSTRAP.md").is_file() and notes(root)["interview"]["done"] is True


def test_starting_again_keeps_the_ceiling_already_chosen(run):
    root = run.tmp / "proj"
    run.ailoop("start", root, stdin="y\n\nopus\nhigh\n/quit\n", **run.scripted({"harness:*:*": HALF}))
    before = len(run.calls())
    out = run.ailoop("start", root, stdin="n\n\n\n\n/quit\n", **run.scripted({"harness:*:*": HALF}))
    # don't carry on; then Enter at all three menus
    assert "Opus: strong and quicker; uses less of your allowance. No stage will use Fable. " \
           "(your current ceiling)" in out.stdout
    assert "Ceiling: opus at high effort" in out.stdout
    assert run.calls()[before]["model"] == "opus" and run.calls()[before]["resume"] is None


def test_a_written_brief_can_be_changed_in_the_same_interview(run):
    root = run.tmp / "proj"
    run.ailoop("start", root, stdin="y\n\n\n\nA report\n\n\nn\n",
               **run.scripted({"harness:*:*": HALF[:1] + REST}))
    assert (root / "BOOTSTRAP.md").is_file()
    env = run.scripted({"harness:*:*": [
        {"result": "Weekly now.\nBRIEF WRITTEN", "write": {"BOOTSTRAP.md": "# Weekly\n"}}]})
    before = len(run.calls())
    out = run.ailoop("start", root, stdin="n\ny\nMake it weekly\n\n\nn\n", **env)
    # not as it is; in the same interview; the change; it's right; don't commit
    assert "Change it in the interview that wrote it?" in out.stdout
    (call,) = run.calls()[before:]
    assert call["resume"] == "sess-2" and call["prompt"] == "Make it weekly"
    assert (root / "BOOTSTRAP.md").read_text(encoding="utf-8") == "# Weekly\n"


def test_no_interview_is_started_when_nobody_is_there_to_answer(run):
    out = run.ailoop("start", run.tmp / "proj", stdin="y\n", **run.scripted({"harness:*:*": HALF}))
    assert "Input ended before the interview began" in out.stdout
    assert run.calls() == []                                      # nothing was spent


def test_the_flags_are_checked_before_anything_is_done(run):
    root = run.tmp / "proj"
    out = run.ailoop("start", root, "--model", "gpt-5", **run.scripted({}))
    assert out.returncode == 3 and "can't tell how strong the model 'gpt-5' is" in out.stdout
    assert "Step 1" not in out.stdout and not root.exists()
    out = run.ailoop("start", root, "--effort", "extreme", **run.scripted({}))
    assert out.returncode == 3 and "'extreme' is not an effort level" in out.stdout


def test_a_folder_inside_another_repository_gets_its_own_by_default(run):
    parent = run.tmp / "parent"
    parent.mkdir()
    run.git(parent, "init", "-q")
    (parent / "other.txt").write_text("mine\n", encoding="utf-8")
    run.git(parent, "add", "other.txt")                           # staged by the person
    root = parent / "proj"
    env = run.scripted({"harness:*:*": HALF[:1] + REST})
    out = run.ailoop("start", root, stdin="y\n\n\n\nA report\n\n\ny\nn\n", **env)
    assert "is inside a larger git repository" in out.stdout and (root / ".git").exists()
    assert subjects(run, root) == ["ailoop: kit and brief"]
    assert run.git(parent, "log", "--oneline").stdout == ""       # the parent has no commit
    assert run.git(parent, "status", "--short").stdout.splitlines()[0] == "A  other.txt"


def test_in_a_shared_repository_a_commit_holds_only_the_project_folder(run):
    parent = run.tmp / "parent"
    parent.mkdir()
    run.git(parent, "init", "-q")
    (parent / "other.txt").write_text("mine\n", encoding="utf-8")
    run.git(parent, "add", "other.txt")
    root = parent / "proj"
    env = run.scripted({"harness:*:*": HALF[:1] + REST})
    out = run.ailoop("start", root, stdin="n\n\n\n\nA report\n\n\ny\nn\n", **env)
    assert "ailoop's commits will include only this folder" in out.stdout
    assert not (root / ".git").exists()
    committed = run.git(parent, "show", "--name-only", "--format=").stdout.split()
    assert committed and all(name.startswith("proj/") for name in committed)
    assert "A  other.txt" in run.git(parent, "status", "--short").stdout   # still only staged
    again = run.ailoop("start", root, stdin="y\nn\n", **env)      # use the brief; not the harness
    assert "is inside a larger git repository" not in again.stdout         # asked once


def test_files_that_look_like_secrets_are_kept_out_of_the_commit(run):
    kc = kit_fixtures()
    root = prepared(run, kc, judge=False)
    for name in (".env", "server.pem", ".env.example", "notes.txt"):
        (root / name).write_text("x\n", encoding="utf-8")
    out = run.ailoop("start", root, stdin="y\ny\ny\nn\n", **run.scripted({}))
    # use the brief; leave them out; commit; not the harness
    assert "These look like passwords or keys" in out.stdout
    tracked = run.git(root, "ls-files").stdout.split()
    assert ".env" not in tracked and "server.pem" not in tracked
    assert ".env.example" in tracked and "notes.txt" in tracked
    assert "/.env\n/server.pem\n" in (root / ".gitignore").read_text(encoding="utf-8")


def test_a_project_set_up_from_a_python_that_is_gone_is_pointed_at_this_one(run):
    import sys
    kc = kit_fixtures()
    root = prepared(run, kc, judge=False)
    settings = root / ".claude" / "settings.json"
    gone = str(run.tmp / "old-venv" / "bin" / "python")
    settings.write_text(settings.read_text(encoding="utf-8").replace(
        json.dumps(sys.executable)[1:-1], json.dumps(gone)[1:-1]), encoding="utf-8")
    from ailoop import kit
    assert kit.pinned_python(root) == gone
    out = run.ailoop("start", root, stdin="y\nn\nn\n", **run.scripted({}))
    assert "set up with a Python that is no longer there" in out.stdout
    assert "Checks passed" in out.stdout and kit.pinned_python(root) == sys.executable


def test_another_python_that_still_exists_is_only_replaced_on_a_yes(run):
    import shutil
    import sys
    kc = kit_fixtures()
    root = prepared(run, kc, judge=False)
    other = run.tmp / ("python-copy.exe" if sys.platform == "win32" else "python-copy")
    shutil.copyfile(sys.executable, other)
    settings = root / ".claude" / "settings.json"
    before = settings.read_text(encoding="utf-8").replace(
        json.dumps(sys.executable)[1:-1], json.dumps(str(other))[1:-1])
    settings.write_text(before, encoding="utf-8")
    out = run.ailoop("start", root, stdin="n\n", **run.scripted({}))
    assert "The loop needs one Python for both" in out.stdout and "Step 2" not in out.stdout
    assert settings.read_text(encoding="utf-8") == before


def test_paths_into_an_old_environment_are_repaired(run, monkeypatch, capsys):
    import sys
    from ailoop import auth, claude, kit
    from ailoop.start import Flow
    if claude.bundled_claude() is None:
        pytest.skip("needs the bundled Claude Code")
    monkeypatch.delenv("LOOP_CLAUDE_CMD", raising=False)
    root = run.tmp / "proj"
    assert run.ailoop("init", root).returncode == 0
    kit.set_claude_cmd(root, ["/old/venv/lib/site-packages/claude_agent_sdk/_bundled/claude"])
    auth.write_settings(root / auth.LOCAL_SETTINGS,
                        {"apiKeyHelper": '"/old/venv/bin/python" -m ailoop.keyhelper', "keep": 1})
    Flow(root).repoint()
    assert claude.load_loop_config(root)["claude_cmd"] == [str(claude.bundled_claude())]
    local = auth.read_settings(root / auth.LOCAL_SETTINGS)
    assert local == {"apiKeyHelper": auth.helper_command(sys.executable), "keep": 1}
    # A command the person chose (not a bundled copy that vanished) is left alone.
    kit.set_claude_cmd(root, ["/opt/tools/claude"])
    Flow(root).repoint()
    assert claude.load_loop_config(root)["claude_cmd"] == ["/opt/tools/claude"]


def test_the_review_and_the_live_fire_session_follow_the_ceiling(run):
    kc = kit_fixtures()
    root = prepared(run, kc)
    assert run.ailoop("ceiling", root, "--model", "sonnet", "--effort", "medium").returncode == 0
    env = run.scripted({":*:*": [{}]})
    out = run.ailoop("start", root, stdin="y\ny\ny\nn\n", **env)
    # the judge is right; open the session; both behaved; don't commit
    assert "should start on the 'complex' tier (sonnet)" in out.stdout
    assert "The warning about uncommitted changes is expected here" in out.stdout
    (session,) = [c for c in run.calls() if c["stage"] == ""]
    assert session["model"] == "sonnet" and "-p" not in session["argv"]


def test_the_build_question_says_what_the_budget_means(run):
    kc = kit_fixtures()
    root = prepared(run, kc)
    from ailoop import notes as ailoop_notes
    from ailoop.start import Flow
    flow = Flow(root)
    ailoop_notes.save(root, judge_checked=flow.judge_hash())
    plan = run.ailoop("start", root, stdin="n\n", **run.scripted({}))
    assert "It stops at $150 of estimated usage" in plan.stdout
    assert "On a Claude plan that comes out of your allowance, not a bill" in plan.stdout
    key = run.ailoop("start", root, stdin="n\n", ANTHROPIC_API_KEY="sk-ant-" + "x" * 30,
                     **run.scripted({}))
    assert "a spend limit on the API key's workspace is the hard cap" in key.stdout


def test_two_names_for_one_python_are_the_same_environment(run, project):
    import sys
    from ailoop import kit
    here = sys.executable
    sibling = str(run.tmp / "another-venv" / "python")
    assert kit.pinned_python(project) == here
    assert kit.other_environment(project, here) is None
    twin = str(type(run.tmp)(here).with_name("python-by-another-name"))
    assert kit.other_environment(project, twin) is None           # same folder: same venv
    assert kit.other_environment(project, sibling) == here
    # The person's own hooks, listed first, are not mistaken for the kit's.
    path = project / ".claude" / "settings.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["hooks"]["PreToolUse"].insert(0, {"matcher": "Bash", "hooks": [
        {"type": "command", "command": "/usr/bin/my-linter"}]})
    path.write_text(json.dumps(data), encoding="utf-8")
    assert kit.pinned_python(project) == here
