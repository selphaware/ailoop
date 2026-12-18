"""The real, bundled Claude Code, as far as it goes with no sign-in.

These run the actual binary that ships with ailoop. They need no credential and
make no model call: the API address is pointed at a dead port, so nothing can be
spent even on a machine that is signed in. They check what the scripted
stand-in cannot: that this Claude Code still takes every flag the loop passes,
answers in the shape ailoop reads, and holds the ceiling ailoop writes.
"""
import json
import os
import subprocess

import pytest

from ailoop import ceiling, claude, kit

BUNDLED = claude.bundled_claude()
pytestmark = pytest.mark.skipif(BUNDLED is None, reason="no bundled Claude Code on this platform")


def run_claude(tmp_path, cwd, *args, text="hi"):
    keep = ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP",
            "LANG", "APPDATA", "LOCALAPPDATA", "USERPROFILE", "PROGRAMDATA")
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env.update(HOME=str(home), CLAUDE_CONFIG_DIR=str(tmp_path / "claude-config"), TERM="dumb",
               ANTHROPIC_BASE_URL="http://127.0.0.1:9", CLAUDE_CODE_MAX_RETRIES="0",
               DISABLE_AUTOUPDATER="1")
    return subprocess.run([str(BUNDLED), *args], input=text, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", cwd=str(cwd), env=env, timeout=180)


def test_it_runs_and_is_new_enough_for_the_kit():
    version = claude.version_tuple(claude.bundled_version() or "")
    assert version >= (2, 1, 302), version            # the kit's min_claude_version
    assert version >= (2, 1, 267), version            # maxEffortLevel needs this


def test_it_takes_every_flag_the_loop_passes(tmp_path):
    out = run_claude(tmp_path, tmp_path, "-p", "--output-format", "json", "--model", "opus",
                     "--effort", "xhigh", "--permission-mode", "auto", "--permission-prompts",
                     "none", "--max-turns", "5", "--max-budget-usd", "1", "--advisor", "opus")
    assert "unknown option" not in out.stdout + out.stderr, out.stdout + out.stderr
    reply = json.loads(out.stdout)                    # one JSON object, as ailoop parses it
    assert reply["type"] == "result" and "session_id" in reply and "total_cost_usd" in reply
    assert isinstance(reply.get("modelUsage"), dict)  # what the model check reads
    assert reply["is_error"] is True                  # no sign-in, and nowhere to call


def test_it_refuses_a_flag_it_does_not_know(tmp_path):
    out = run_claude(tmp_path, tmp_path, "-p", "--no-such-flag")
    assert "unknown option" in out.stdout + out.stderr        # so the test above means something


def test_a_session_it_does_not_have_is_an_error_ailoop_can_read(tmp_path):
    out = run_claude(tmp_path, tmp_path, "-p", "--output-format", "json", "--resume",
                     "00000000-0000-4000-8000-000000000000")
    assert out.returncode != 0 and "No conversation found" in out.stdout + out.stderr


def started_on(tmp_path, project, model) -> tuple[str, str]:
    """The model a session starts on, and anything Claude Code says about the choice."""
    out = run_claude(tmp_path, project, "-p", "--output-format", "stream-json", "--verbose",
                     "--model", model)
    events = [json.loads(line) for line in out.stdout.splitlines() if line.startswith("{")]
    init = next(e for e in events if e.get("type") == "system" and e.get("subtype") == "init")
    notes = " ".join(str(e.get("content", "")) for e in events if e.get("type") == "system")
    return init["model"], notes


def test_claude_code_holds_the_model_ceiling_ailoop_writes(tmp_path):
    project = tmp_path / "proj"
    (project / "loop").mkdir(parents=True)
    kit_json = kit.source_root() / "kit" / "template" / "loop" / "loop.json"
    (project / "loop" / "loop.json").write_text(kit_json.read_text(encoding="utf-8"),
                                                encoding="utf-8")
    ceiling.settle(project, "opus", "high", lambda line: None)

    model, said = started_on(tmp_path, project, "fable")
    assert "fable" not in model and "opus" in model, (model, said)     # replaced, within the list
    assert "restricted" in said
    for allowed in ("opus", "sonnet", "haiku"):
        model, said = started_on(tmp_path, project, allowed)
        assert allowed in model and "restricted" not in said, (model, said)

    ceiling.settle(project, "fable", "max", lambda line: None)         # raised: fable is back
    model, said = started_on(tmp_path, project, "fable")
    assert "fable" in model and "restricted" not in said, (model, said)
