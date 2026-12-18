"""The ailoop command line: start, init, new, ceiling, key, doctor.

`ailoop start` takes a project through the whole loop, one checkpoint at a
time. Every stage of the loop itself still runs through the kit's own driver,
`python loop/run_loop.py ...`, exactly as ailoop-engineering's SETUP-GUIDE.md
describes. The other commands are the individual steps.

Exit codes follow the kit: 0 done, 1 failed, 2 stopped and needs you,
3 a problem with the environment.
"""
from __future__ import annotations

import argparse
import getpass
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__, auth, ceiling, claude, interview, kit, start, ui
from .kit import in_venv, interpreter_problem

EXIT_OK, EXIT_FAILED, EXIT_PROBLEM = 0, 1, 3


class Problem(Exception):
    """Something the person must fix before ailoop can carry on."""


# ------------------------------------------------------------------ helpers --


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
    print("  2. ailoop start              (takes you through the rest, one checkpoint at a time)")
    return EXIT_OK


# ---------------------------------------------------------------------- new --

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
    record = None if args.chat else interview.saved(project)
    if record and not target.exists() and not record.get("done") and ui.ask(
            f"You have an interview under way ({record['model']}, {record['effort']} effort). "
            "Carry on with it? (n: start again)", "Yn", eof="y") == "y":
        cap = ceiling.read(project) or (record["model"], record["effort"])
        model = ceiling.lower("model", args.model or record["model"], cap)
        effort = ceiling.lower("effort", args.effort or record["effort"], cap)
        kind = record.get("kind") or args.kind
    else:
        record, kind = None, args.kind
        try:
            model, effort = interview.choose_model(args.model, args.effort,
                                                   current=ceiling.read(project))
        except ValueError as exc:
            raise Problem(str(exc))
        cap = (model, effort)
    try:
        ceiling.settle(project, *cap)
    except ValueError as exc:
        raise Problem(str(exc))
    before = target.stat().st_mtime_ns if target.exists() else None
    if args.chat:
        print(f"Starting the interview in Claude Code on {model} ({effort} effort). It ends by "
              "writing BOOTSTRAP.md; exit the session when it has.")
        try:
            interview.run_in_chat(project, cmd, model, effort, kind, sys.executable)
        except OSError as exc:
            raise Problem(f"could not start Claude Code ({cmd[0]}): {exc}")
    else:
        mode = claude.load_loop_config(project).get("permission_mode", "auto")
        interview.run(project, cmd, model, effort, kind, sys.executable, mode, args.verbose,
                      resume=record)
    if not target.is_file() or target.stat().st_mtime_ns == before:
        print("No BOOTSTRAP.md was written. Run `ailoop new` again"
              + (" to carry on with the interview" if interview.saved(project) else "")
              + ", or `ailoop new --template`.")
        return EXIT_FAILED
    print("\nBOOTSTRAP.md is written. Next: commit it, then run the harness stage; "
          "or run `ailoop start` to be taken through the rest.")
    return EXIT_OK


# ------------------------------------------------------------------ ceiling --

def cmd_ceiling(args) -> int:
    project = project_path(args.project)
    require_kit(project)
    if args.model or args.effort:
        cap = ceiling.read(project)
        try:
            model, effort = interview.choose_model(args.model or (cap and cap[0]),
                                                   args.effort or (cap and cap[1]), brief=False)
            ceiling.settle(project, model, effort)
        except ValueError as exc:
            raise Problem(str(exc))
        print("Commit loop/loop.json before the next stage runs: `ailoop start` offers to.")
        return EXIT_OK
    cfg = claude.load_loop_config(project)
    cap = ceiling.current(cfg)
    if cap:
        print(f"Ceiling: {cap[0]} at {cap[1]} effort. No stage uses a stronger model or a "
              "higher effort.")
    else:
        print("No ceiling yet: each stage uses the model in loop/loop.json. Set one with "
              "`ailoop ceiling --model MODEL --effort EFFORT`.")
    print("Each stage, from loop/loop.json:")
    for line in ceiling.table(cfg):
        print("    " + line)
    above, loose = ceiling.violations(cfg), ceiling.unenforced(project)
    fix = f"`ailoop ceiling --model {cap[0]} --effort {cap[1]}`" if cap else ""
    if above:
        print("Above the ceiling (edited by hand?): " + "; ".join(above) + f". Run {fix} to "
              "lower them again.")
    if loose:
        print(f"Claude Code is not holding the ceiling in this folder ({auth.LOCAL_SETTINGS}: "
              + "; ".join(loose) + f"). Run {fix} to put that back.")
    return EXIT_FAILED if above or loose else EXIT_OK


# -------------------------------------------------------------------- start --

def cmd_start(args) -> int:
    project = project_path(args.project)
    return start.Flow(project, args.model, args.effort, args.verbose).run()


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
    elsewhere = kit.other_environment(project, sys.executable)
    if elsewhere:
        note("WARN", f"this project's hooks run with {elsewhere}, not with the Python running "
                     f"ailoop ({sys.executable}). `ailoop start` or `ailoop init {project}` "
                     "points the project at this one")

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

    cfg = claude.load_loop_config(project)
    cap, above = ceiling.current(cfg), ceiling.violations(cfg)
    if above:
        note("FAIL", f"stages above the ceiling ({cap[0]}, {cap[1]} effort): " + "; ".join(above)
             + f". Run: ailoop ceiling --model {cap[0]} --effort {cap[1]}")
    elif cap and ceiling.unenforced(project):
        note("WARN", f"ceiling: {cap[0]} at {cap[1]} effort, but Claude Code is not holding it "
                     f"in this folder ({auth.LOCAL_SETTINGS}). Run: ailoop ceiling --model "
                     f"{cap[0]} --effort {cap[1]}")
    elif cap:
        note("ok", f"ceiling: {cap[0]} at {cap[1]} effort; every stage is within it, and "
                   "Claude Code holds it for helper agents")
    else:
        note("ok", "no ceiling set: each stage uses the model in loop/loop.json")

    print()
    sys.stdout.flush()          # keep ailoop's lines above the driver's when output is piped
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

    p = sub.add_parser("start", help="take a project through the whole loop, stopping for you "
                                     "at each checkpoint (run it again to carry on)")
    p.add_argument("project", nargs="?", default=".")
    p.add_argument("--model", help="model for the brief interview, and the strongest any stage "
                                   "uses (default: ask, recommending fable)")
    p.add_argument("--effort", help="effort for the brief interview, and the highest any stage "
                                    "uses (default: ask, recommending xhigh)")
    p.add_argument("-v", "--verbose", action="store_true",
                   help="show what Claude Code is doing during the interview")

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
    p.add_argument("--model", help="model for the interview, and the strongest any stage uses "
                                   "(default: ask, recommending fable)")
    p.add_argument("--effort", help="effort for the interview, and the highest any stage uses "
                                    "(default: ask, recommending xhigh)")
    p.add_argument("-v", "--verbose", action="store_true",
                   help="show what Claude Code is doing: files read and written, commands run")
    p.add_argument("--chat", action="store_true",
                   help="hold the interview inside a Claude Code session instead of here")
    p.add_argument("--force", action="store_true", help="replace an existing BOOTSTRAP.md")

    p = sub.add_parser("ceiling", help="show or set the strongest model and highest effort "
                                       "any stage may use")
    p.add_argument("project", nargs="?", default=".")
    p.add_argument("--model", help="the strongest model any stage may use: fable, opus, sonnet "
                                   "or haiku")
    p.add_argument("--effort", help="the highest effort any stage may use: low, medium, high, "
                                    "xhigh or max")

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
    handler = {"start": cmd_start, "init": cmd_init, "new": cmd_new, "ceiling": cmd_ceiling,
               "key": cmd_key, "doctor": cmd_doctor}[args.command]
    try:
        return handler(args)
    except (Problem, kit.KitMissing) as exc:
        print(f"STOP: {exc}")
        return EXIT_PROBLEM
    except KeyboardInterrupt:
        print("Interrupted.")
        return EXIT_FAILED
