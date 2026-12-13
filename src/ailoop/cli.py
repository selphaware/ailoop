"""The ailoop command line: init, new, key, doctor.

Every stage of the loop itself still runs through the kit's own driver,
`python loop/run_loop.py ...`, exactly as ailoop-engineering's SETUP-GUIDE.md
describes. ailoop only installs, briefs, signs in and checks.

Exit codes follow the kit: 0 done, 1 failed, 3 a problem with the environment.
"""
from __future__ import annotations

import argparse
import getpass
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__, auth, claude, kit

EXIT_OK, EXIT_FAILED, EXIT_PROBLEM = 0, 1, 3


class Problem(Exception):
    """Something the person must fix before ailoop can carry on."""


# ------------------------------------------------------------------ helpers --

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


def require_kit(project: Path) -> None:
    if not (project / "loop" / "run_loop.py").is_file():
        raise Problem(f"the loop kit is not installed in {project}. Run: ailoop init {project}")


def project_path(text: str) -> Path:
    return Path(text).expanduser().resolve()


def say(lines) -> None:
    for line in lines:
        print(line)


# --------------------------------------------------------------------- init --

def cmd_init(args) -> int:
    project = project_path(args.project)
    problem = interpreter_problem(sys.executable, sys.prefix)
    if problem:
        raise Problem(problem)
    bundled = claude.bundled_claude()
    if args.claude == "system":
        found = claude.system_claude()
        if found is None:
            raise Problem("no separately installed Claude Code was found on PATH (this "
                          "environment's own `claude` runs the bundled copy, so it does not "
                          "count). Install Claude Code, or leave out --claude system.")
        pin, always = [str(found)], True
    elif args.claude == "bundled":
        if bundled is None:
            raise Problem("the Claude Code that claude-agent-sdk bundles is not in this "
                          "installation. Reinstall ailoop, or use --claude system.")
        pin, always = [str(bundled)], True
    else:
        pin, always = ([str(bundled)] if bundled else None), False

    print(f"Installing the loop kit into {project}")
    print(f"Kit: {kit.kit_label()}")
    print(f"Pinning interpreter: {sys.executable}")
    if not in_venv():
        print("WARNING: this interpreter is not a virtual environment. The hooks, the gate and "
              "the tests will all use it, and the agents will install packages into it.")
    if str(project).startswith("\\\\"):
        print(f"WARNING: {project} is a network (UNC) path. Use a local disk.")

    say("  " + a for a in kit.install(project, sys.executable, pin, always))

    for module, why in (("pytest", "required"), ("playwright", "needed only if the gate drives a browser")):
        probe = subprocess.run([sys.executable, "-c", f"import {module}"], capture_output=True)
        if probe.returncode != 0:
            print(f"  NOTE: '{module}' is not installed in this interpreter ({why}).")

    print("\nNext:")
    print("  1. Sign in, once per machine: run `claude`, type /login, then /exit")
    print("     (your Claude plan), or store an API key: ailoop key set")
    print("  2. ailoop new                (the interview that writes BOOTSTRAP.md)")
    print("  3. commit                    (the kit and the brief are your baseline)")
    print("  4. ailoop doctor --live      (once per machine: one tiny real call)")
    print(f"  5. {sys.executable} loop/run_loop.py harness")
    return EXIT_OK


# ---------------------------------------------------------------------- new --

# One paragraph per line: the terminal wraps them, so no hard breaks mid-sentence.
INTERVIEW = (
    "You are the Bootstrap Writer for this project. Your instructions are in "
    "loop/briefs/{kind}/PROJECT-INSTRUCTIONS.md: read that file now and follow everything "
    "below its first '---' line.\n"
    "\n"
    "The project knowledge those instructions refer to is in this folder:\n"
    "{files}\n"
    "\n"
    "Where the instructions assume claude.ai, do this instead:\n"
    "- Write the finished brief to BOOTSTRAP.md in the project root, not as an artifact. "
    "Write no other file.\n"
    "- The loop kit is already installed in this project. The project interpreter, already "
    "pinned into the hooks, is: {python}\n"
    "- In your close-out, the user runs `ailoop doctor` (and `ailoop doctor --live` the "
    "first time on a machine) in place of `run_loop.py doctor`. Every other command is as "
    "the setup guide gives it.\n"
    "\n"
    "Begin by asking me what I want to build."
)
INTERVIEW_MODEL, INTERVIEW_EFFORT = "opus", "high"


def interview_prompt(project: Path, kind: str) -> str:
    folder = kit.KINDS[kind]
    files = sorted(p.relative_to(project).as_posix()
                   for p in (project / "loop" / "briefs" / folder).glob("*.md")
                   if p.name != "PROJECT-INSTRUCTIONS.md")
    files += [f"loop/briefs/{name}" for name in kit.SHARED_DOCS]
    return INTERVIEW.format(kind=folder, files="\n".join(f"- {f}" for f in files),
                            python=sys.executable)


def cmd_new(args) -> int:
    project = project_path(args.project)
    require_kit(project)
    target = project / "BOOTSTRAP.md"
    if target.exists() and not args.force:
        raise Problem(f"{target} already exists. Use --force to replace it.")
    folder = project / "loop" / "briefs" / kit.KINDS[args.kind]
    if not (folder / "BOOTSTRAP-TEMPLATE.md").is_file():
        raise Problem(f"the briefs are missing from {folder}. Run: ailoop init {project}")

    if args.template:
        shutil.copyfile(folder / "BOOTSTRAP-TEMPLATE.md", target)
        rel = folder.relative_to(project).as_posix()
        print(f"Wrote {target} from the {args.kind} template.")
        print(f"Fill in the project block at the top. A worked example: {rel}/BOOTSTRAP-EXAMPLE.md")
        return EXIT_OK

    cmd = claude.configured_cmd(project)
    if not cmd:
        raise Problem("Claude Code was not found. Run `ailoop init --claude bundled`, or "
                      "install Claude Code and put `claude` on PATH.")
    argv = cmd + ["--model", args.model, "--effort", args.effort,
                  interview_prompt(project, args.kind)]
    env = dict(os.environ, LOOP_STAGE="harness", LOOP_DRIVER="1")
    before = target.stat().st_mtime_ns if target.exists() else None
    print(f"Starting the interview on {args.model} ({args.effort} effort). "
          "It ends by writing BOOTSTRAP.md; exit the session when it has.")
    try:
        subprocess.call(argv, cwd=str(project), env=env)
    except OSError as exc:
        raise Problem(f"could not start Claude Code ({cmd[0]}): {exc}")
    if not target.is_file() or target.stat().st_mtime_ns == before:
        print("No BOOTSTRAP.md was written. Run `ailoop new` again, or `ailoop new --template`.")
        return EXIT_FAILED
    print(f"\nBOOTSTRAP.md is written. Read it, then commit, then: ailoop doctor")
    return EXIT_OK


# ---------------------------------------------------------------------- key --

def read_secret() -> str:
    if sys.stdin is not None and sys.stdin.isatty():
        return getpass.getpass("Anthropic API key (what you type is hidden): ").strip()
    return (sys.stdin.readline() if sys.stdin else "").strip()


def cmd_key(args) -> int:
    project = project_path(args.project)
    if args.key_command == "status":
        say(auth.describe(project))
        return EXIT_OK

    if args.key_command == "clear":
        removed_helper = auth.clear_helper(project)
        removed_key = False if args.keep_stored else auth.delete_key()
        print(("Removed" if removed_helper else "No ailoop helper in") + f" {auth.LOCAL_SETTINGS}.")
        if not args.keep_stored:
            print("Deleted the stored key." if removed_key else "No stored key to delete.")
        return EXIT_OK

    # set
    if not (project / ".claude" / "settings.json").is_file():
        raise Problem(f"the loop kit is not installed in {project}. Run: ailoop init {project}")
    try:
        key = read_secret()
        warnings = auth.check_key(key)
        auth.store_key(key)
        auth.set_helper(project)
    except auth.AuthProblem as exc:
        raise Problem(str(exc))
    for w in warnings:
        print(f"WARNING: {w}")
    print(f"Stored the key in the password store ({auth.backend_name()}).")
    print(f"This project now reads it through apiKeyHelper in {auth.LOCAL_SETTINGS} "
          "(not committed; agents cannot edit it).")
    say(auth.describe(project))
    print("Tip: use a key from a Claude Console workspace kept for ailoop, with a monthly "
          "spend limit. That limit is the hard cap; the loop's own budgets are estimates.")
    return EXIT_OK


# ------------------------------------------------------------------- doctor --

def cmd_doctor(args) -> int:
    project = project_path(args.project)
    require_kit(project)
    problems = 0

    def note(level, message):
        nonlocal problems
        problems += level == "FAIL"
        print(f"  {level:<4} {message}")

    print("ailoop doctor")
    note("ok", kit.kit_label())
    if kit.installed_version(project) != kit.version_text():
        note("WARN", "this project's kit is from a different ailoop or kit version "
                     f"({kit.VERSION_FILE}). Run: ailoop init {project}")
    problem = interpreter_problem(sys.executable, sys.prefix)
    if problem:
        note("FAIL", problem.splitlines()[0])

    cmd = claude.configured_cmd(project)
    if not cmd:
        note("FAIL", "Claude Code not found: run `ailoop init --claude bundled`")
    elif claude.is_bundled(cmd):
        have = claude.bundled_version()
        need = claude.load_loop_config(project).get("min_claude_version")
        if have and need and claude.version_tuple(have) < claude.version_tuple(need):
            note("FAIL", f"bundled Claude Code {have} is older than {need}: upgrade ailoop")
        else:
            note("ok", f"bundled Claude Code {have or '(version unknown)'}")
    else:
        note("ok", f"Claude Code command: {' '.join(cmd)}")

    for line in auth.describe(project):
        print(f"       {line}")

    print()
    run = [sys.executable, str(project / "loop" / "run_loop.py"), "doctor"]
    rc = subprocess.call(run + (["--live"] if args.live else []), cwd=str(project))
    return rc if rc else (EXIT_PROBLEM if problems else EXIT_OK)


# --------------------------------------------------------------------- main --

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ailoop",
        description="Autonomous, model-routed build loops for Claude Code. The stages "
                    "themselves run through `python loop/run_loop.py`.")
    parser.add_argument("--version", action="version",
                        version=f"ailoop {__version__} ({kit.kit_label()})")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="install or upgrade the loop kit in a project")
    p.add_argument("project", nargs="?", default=".")
    p.add_argument("--claude", choices=["bundled", "system"],
                   help="which Claude Code the driver uses: the one bundled with ailoop "
                        "(the default on a first install), or one you installed separately "
                        "and have on PATH")

    p = sub.add_parser("new", help="write BOOTSTRAP.md, by interview (default) or from the template")
    p.add_argument("project", nargs="?", default=".")
    p.add_argument("--kind", choices=sorted(kit.KINDS), default="generic",
                   help="generic: applications; ml: modelling tools")
    p.add_argument("--template", action="store_true", help="copy the template instead of interviewing")
    p.add_argument("--model", default=INTERVIEW_MODEL,
                   help=f"model for the interview (default {INTERVIEW_MODEL}). The loop's "
                        "own stages keep their routing in loop/loop.json")
    p.add_argument("--effort", default=INTERVIEW_EFFORT,
                   help=f"effort for the interview (default {INTERVIEW_EFFORT})")
    p.add_argument("--force", action="store_true", help="replace an existing BOOTSTRAP.md")

    p = sub.add_parser("key", help="the Anthropic API key the loop uses")
    key_sub = p.add_subparsers(dest="key_command", required=True)
    for name, text in (("set", "store a key and point this project's Claude Code at it"),
                       ("status", "which credential Claude Code will use here"),
                       ("clear", "remove the helper from this project and delete the stored key")):
        k = key_sub.add_parser(name, help=text)
        k.add_argument("project", nargs="?", default=".")
        if name == "clear":
            k.add_argument("--keep-stored", action="store_true",
                           help="remove the helper from this project only; keep the stored key")

    p = sub.add_parser("doctor", help="check this installation and the project, then run the kit's doctor")
    p.add_argument("project", nargs="?", default=".")
    p.add_argument("--live", action="store_true", help="also make one tiny real call (costs a little)")
    return parser


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    handler = {"init": cmd_init, "new": cmd_new, "key": cmd_key, "doctor": cmd_doctor}[args.command]
    try:
        return handler(args)
    except (Problem, kit.KitMissing) as exc:
        print(f"STOP: {exc}")
        return EXIT_PROBLEM
    except KeyboardInterrupt:
        print("Interrupted.")
        return EXIT_FAILED
