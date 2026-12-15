"""`ailoop start`: the whole loop, one step at a time, stopping for you at each
checkpoint. Run it again at any point: it works out where the project is and
carries on from there.

The steps follow ailoop-engineering's SETUP-GUIDE.md, Parts 2 to 4. Every
stage still runs through the kit's own driver (loop/run_loop.py). ailoop adds
the steps a person did by hand between them: the interview, the commits, the
review prompts and the live-fire test. Its own notes go in
loop/state/ailoop.json, which git ignores and the kit's guard locks.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import auth, ceiling, claude, interview, kit, notes, ui

EXIT_OK, EXIT_FAILED, EXIT_STOPPED, EXIT_PROBLEM = 0, 1, 2, 3
STOPPED = "Stopped. Run `ailoop start` again when you're ready: it carries on from here."
JUDGE_PATHS = ("verify", "plan", "spec.md", "CLAUDE.md")
BASELINE_PATHS = ("verify", "plan", "spec.md", "CLAUDE.md", ".claude", "loop", "tests")
CODE_SUFFIXES = (".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".sql", ".ps1", ".sh")
# File names that usually hold a password or a key.
SECRET_NAME = re.compile(r"^(\.env(\..+)?|.*\.(pem|key|p12|pfx)|id_(rsa|dsa|ecdsa|ed25519)|"
                         r"credentials.*\.json|.*secret.*\.(json|ya?ml|txt|toml|ini))$", re.I)
NOT_SECRET = re.compile(r"\.(example|sample|template|dist)$|\.pub$", re.I)
HOOKS_HELP = ("The hooks are not working, so nothing would hold the agents to the judge. "
              "Usual causes: a wrong interpreter path in .claude/settings.json (run "
              "`ailoop init` again from the project's venv), or a Claude Code session that was "
              "already open when the kit was installed. Fix it, then run `ailoop start` again. "
              "See SETUP-GUIDE.md, 3.3 and 3.4.")


class Stop(Exception):
    """Leave the flow with this exit code, after saying why."""

    def __init__(self, code: int, message: str = ""):
        super().__init__(message)
        self.code, self.message = code, message


class Flow:
    def __init__(self, project: Path, model: str | None = None, effort: str | None = None,
                 verbose: bool = False):
        self.project = project
        self.python = sys.executable
        self.model, self.effort, self.verbose = model, effort, verbose
        self.notes_file = project / "loop" / "state" / "ailoop.json"

    # ------------------------------------------------------------ helpers --

    def notes(self) -> dict:
        return notes.load(self.project)

    def remember(self, **values) -> None:
        notes.save(self.project, **values)

    def git(self, *args) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=str(self.project), capture_output=True,
                              text=True, encoding="utf-8", errors="replace")

    def is_repo(self) -> bool:
        return self.git("rev-parse", "--is-inside-work-tree").returncode == 0

    def targets(self, paths=()) -> list[str]:
        """What a commit covers: these paths, or the whole project folder. Never more than
        the project folder, even when it sits inside a larger repository."""
        return [p for p in paths if (self.project / p).exists()] if paths else ["."]

    def changes(self, paths=()) -> list[str]:
        targets = self.targets(paths)
        if not targets:
            return []
        out = self.git("status", "--porcelain", "--", *targets)
        return [line for line in out.stdout.splitlines() if line.strip()]

    def driver(self, *args, capture: bool = False) -> subprocess.CompletedProcess:
        argv = [self.python, str(self.project / "loop" / "run_loop.py"), *args]
        if capture:
            return subprocess.run(argv, cwd=str(self.project), capture_output=True, text=True,
                                  encoding="utf-8", errors="replace")
        return subprocess.run(argv, cwd=str(self.project))

    def show(self, result: subprocess.CompletedProcess) -> None:
        text = (result.stdout or "") + (result.stderr or "")
        for line in text.rstrip().splitlines():
            ui.say("    " + line)

    def config(self) -> dict:
        try:
            return claude.load_loop_config(self.project)
        except (OSError, ValueError) as exc:
            raise Stop(EXIT_PROBLEM, f"loop/loop.json can't be read ({exc}). Fix it, or delete it "
                                     "and run `ailoop init` to get a fresh one.")

    def state(self) -> dict:
        try:
            return json.loads((self.project / "loop" / "state" / "state.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def plan(self) -> dict:
        try:
            return json.loads((self.project / "plan" / "tasks.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"tasks": []}

    def judge_built(self) -> bool:
        return ((self.project / "verify" / "smoke_test.py").is_file()
                and (self.project / "plan" / "tasks.json").is_file())

    def judge_files(self) -> dict:
        files = {}
        for rel in JUDGE_PATHS:
            path = self.project / rel
            found = [path] if path.is_file() else sorted(path.rglob("*")) if path.is_dir() else []
            for f in found:
                parts = f.relative_to(self.project).parts
                if f.is_file() and "__pycache__" not in parts and "artifacts" not in parts:
                    files[f.relative_to(self.project).as_posix()] = f.read_bytes()
        return files

    def judge_hash(self) -> str:
        digest = hashlib.sha256()
        for rel, data in sorted(self.judge_files().items()):
            digest.update(rel.encode() + b"\0" + data + b"\0")
        return digest.hexdigest()

    def claude_cmd(self) -> list[str]:
        cmd = claude.configured_cmd(self.project)
        if not cmd:
            raise Stop(EXIT_PROBLEM, "Claude Code was not found. Run `ailoop init --claude "
                                     "bundled`, then `ailoop start` again.")
        return cmd

    def secrets(self, targets) -> list[str]:
        """Files about to be committed for the first time whose names look like secrets."""
        out = self.git("ls-files", "--others", "--exclude-standard", "--", *targets)
        return [rel for rel in out.stdout.splitlines()
                if SECRET_NAME.match(Path(rel).name) and not NOT_SECRET.search(rel)]

    def keep_out(self, files: list[str]) -> None:
        ui.say("These look like passwords or keys. A commit keeps them in git's history:")
        for rel in files[:10]:
            ui.say("    " + rel)
        if ui.ask("Leave them out of git? (adds them to .gitignore)", "Yn", eof="y") != "y":
            return
        path = self.project / ".gitignore"
        ends_mid_line = path.is_file() and path.read_bytes()[-1:] not in (b"", b"\n")
        with open(path, "a", encoding="utf-8", newline="\n") as handle:    # appended, as written
            handle.write(("\n" if ends_mid_line else "") + "".join(f"/{rel}\n" for rel in files))
        ui.say("Added to .gitignore. Agents can still read them: keep real secrets out of "
               "the project folder.")

    def commit(self, message: str, why: str, paths=(), optional: bool = False) -> None:
        targets = self.targets(paths)
        found = self.secrets(targets) if targets else []
        if found:
            self.keep_out(found)
        changed = self.changes(paths)
        if not changed:
            ui.say("Nothing new to commit.")
            return
        ui.say(why)
        for line in changed[:15]:
            ui.say("    " + line)
        if len(changed) > 15:
            ui.say(f"    ... and {len(changed) - 15} more")
        if ui.ask("Commit these?", "Yn") != "y":
            if optional:
                ui.say("Not committed.")
                return
            raise Stop(EXIT_OK, "Stopped. Commit them yourself (git add -A, then git commit), "
                                "then run `ailoop start` again.")
        # git runs in the person's terminal: its messages, and any question it asks
        # (a signing key's passphrase, say), show as they happen.
        ui.say("Committing (git add, then git commit)...")
        self.run_git(["git", "add", "-A", "--", *targets])
        # Commit only what is under the targets, whatever else is staged in the repository.
        tracked = [t for t in targets if self.git("ls-files", "--", t).stdout.strip()]
        if not tracked:
            ui.say("Nothing new to commit.")
            return
        self.run_git(["git", "commit", "-q", "-m", message, "--", *tracked])
        ui.say(f"Committed: {message}")

    def run_git(self, argv) -> None:
        if subprocess.call(argv, cwd=str(self.project)) != 0:
            raise Stop(EXIT_FAILED,
                       f"`{' '.join(argv[:2])}` failed (see git's message above). Fix it, "
                       "then run `ailoop start` again: it carries on from here.")

    # --------------------------------------------------------------- flow --

    def run(self) -> int:
        steps = [("Set up", self.setup), ("Write the brief", self.brief),
                 ("Commit the brief", self.commit_brief), ("Design the judge", self.design),
                 ("Check the judge", self.check), ("Commit the judge", self.commit_judge),
                 ("Build", self.build)]
        try:
            try:
                ceiling.check(self.model, self.effort)
            except ValueError as exc:
                raise Stop(EXIT_PROBLEM, str(exc))
            for number, (title, step) in enumerate(steps, 1):
                ui.heading(f"Step {number} of {len(steps)}: {title}")
                step()
        except Stop as stop:
            if stop.message:
                ui.say("\n" + stop.message)
            return stop.code
        except KeyboardInterrupt:
            ui.say("\nInterrupted. Run `ailoop start` again to carry on from here.")
            return EXIT_STOPPED
        return EXIT_OK

    # -------------------------------------------------------------- steps --

    def setup(self) -> None:
        if shutil.which("git") is None:
            raise Stop(EXIT_PROBLEM, "git is not installed. The loop needs it: install git, "
                                     "then run `ailoop start` again.")
        problem = kit.interpreter_problem(self.python, sys.prefix)
        if problem:
            raise Stop(EXIT_PROBLEM, problem)
        if not kit.in_venv() and not os.environ.get("CONDA_PREFIX"):
            ui.say(f"WARNING: {self.python} is not a virtual environment. The hooks, the gate "
                   "and the tests will all use it, and the agents will install packages into it.")
        self.project.mkdir(parents=True, exist_ok=True)
        self.repository()
        self.identity()
        self.install_kit()
        check = self.driver("doctor", capture=True)
        if check.returncode != 0:
            self.show(check)
            raise Stop(EXIT_PROBLEM, "The doctor found a problem (above). Fix it, then run "
                                     "`ailoop start` again.")
        ui.say("Checks passed: interpreter, hooks, Claude Code, pytest.")

    def repository(self) -> None:
        """The project folder needs a git repository, and works best with its own."""
        own = (self.project / ".git").exists()
        if not own and self.is_repo() and not self.notes().get("shared_repo"):
            top = self.git("rev-parse", "--show-toplevel").stdout.strip()
            ui.say(f"{self.project} is inside a larger git repository ({top}). The loop is "
                   "tested with a repository of its own, which also keeps its commits apart "
                   "from the rest of your work.")
            if ui.ask("Give this folder its own repository? (n: use the larger one)", "Yn",
                      eof="n") != "y":
                self.remember(shared_repo=True)
                ui.say("Using the larger one. ailoop's commits will include only this folder.")
                return
        elif own or self.is_repo():
            return
        else:
            ui.say(f"{self.project} is not a git repository yet. The loop needs one: every "
                   "stage is held to a commit you reviewed.")
            if ui.ask("Create one here?", "Yn") != "y":
                raise Stop(EXIT_OK, STOPPED)
        made = self.git("init")
        if made.returncode != 0:
            raise Stop(EXIT_FAILED, "git init failed:\n    " + made.stderr.strip())
        ui.say("Created a git repository.")

    def install_kit(self) -> None:
        """Install or update the kit, and re-point the project at this Python if it was
        set up from another one (a venv that was moved or made again)."""
        pinned = kit.other_environment(self.project, self.python)
        moved = pinned is not None
        if moved and Path(pinned).is_file():
            ui.say(f"This project's hooks run with {pinned}, but ailoop is running from "
                   f"{self.python}. The loop needs one Python for both.")
            if ui.ask("Switch the project to this Python? (n: stop, and run ailoop from the "
                      "other one)", "Yn", eof="n") != "y":
                raise Stop(EXIT_OK, STOPPED)
        elif moved:
            ui.say(f"This project was set up with a Python that is no longer there ({pinned}). "
                   f"Pointing it at this one: {self.python}")
        fresh = not (self.project / "loop" / "run_loop.py").is_file()
        if fresh or moved or kit.installed_version(self.project) != kit.version_text():
            bundled = claude.bundled_claude()
            actions = kit.install(self.project, self.python,
                                  [str(bundled)] if bundled else None, always=False)
            new = [a for a in actions if a.startswith("installed")]
            for action in actions:
                if action not in new:
                    ui.say("    " + action)
            ui.say(f"Installed the loop kit ({kit.kit_label()})"
                   + (f": {len(new)} new file(s)." if new else "."))
        else:
            ui.say(f"The loop kit is up to date ({kit.kit_label()}).")
        self.repoint()

    def repoint(self) -> None:
        """Paths that name a Python environment: Claude Code's, and the key helper's."""
        bundled = claude.bundled_claude()
        cmd = self.config().get("claude_cmd")
        cmd = [cmd] if isinstance(cmd, str) else cmd
        if (bundled and cmd and len(cmd) == 1 and not os.environ.get("LOOP_CLAUDE_CMD")
                and Path(cmd[0]) != bundled and "_bundled" in Path(cmd[0]).parts
                and not Path(cmd[0]).is_file()):
            kit.set_claude_cmd(self.project, [str(bundled)])
            ui.say(f"    loop/loop.json: Claude Code is now {bundled}")
        try:
            helper = auth.read_settings(self.project / auth.LOCAL_SETTINGS).get("apiKeyHelper")
        except auth.AuthProblem:
            helper = None
        named = re.match(r'"([^"]+)"', helper or "")
        if (auth.is_our_helper(helper) and named
                and Path(named.group(1)).parent != Path(self.python).parent):
            auth.set_helper(self.project)
            ui.say(f"    {auth.LOCAL_SETTINGS}: the key helper now runs with this Python")

    def identity(self) -> None:
        """git signs every commit with a name and email: make sure it has them now."""
        def setting(env_name, key):
            return (os.environ.get(env_name) or "").strip() or \
                self.git("config", key).stdout.strip()

        name = setting("GIT_AUTHOR_NAME", "user.name")
        email = setting("GIT_AUTHOR_EMAIL", "user.email")
        if name and email:
            ui.say(f"git commits will be signed as {name} <{email}>.")
            return
        ui.say("git signs every commit with a name and an email, and this machine has none "
               "set yet.")
        name = name or ui.read_line("Your name: ")
        email = email or ui.read_line("Your email: ")
        if not name or "@" not in email:
            raise Stop(EXIT_OK, "git needs both. Run git config --global user.name \"Your Name\" "
                                "and git config --global user.email you@example.com, then "
                                "`ailoop start` again.")
        everywhere = ui.ask("Use them for all your git repositories? (n: this one only)", "Yn",
                            eof="n") == "y"
        scope = ["--global"] if everywhere else []
        for key, value in (("user.name", name), ("user.email", email)):
            done = self.git("config", *scope, key, value)
            if done.returncode != 0:
                raise Stop(EXIT_FAILED, "git could not save it:\n    " + done.stderr.strip())
        ui.say(f"Saved for {'all your repositories' if everywhere else 'this repository'}: "
               f"{name} <{email}>.")

    def brief(self) -> None:
        target = self.project / "BOOTSTRAP.md"
        record = interview.saved(self.project)
        if target.is_file():
            if self.judge_built():
                ui.say("Using BOOTSTRAP.md: the judge has already been built from it.")
                self.keep_ceiling()
                return
            ui.say("BOOTSTRAP.md already exists.")
            if ui.ask("Use it as it is? (n: change it, or write a new one)", "Yn", eof="y") == "y":
                self.keep_ceiling()
                return
            if record and ui.ask("Change it in the interview that wrote it? (n: start a new "
                                 "interview)", "Yn", eof="n") == "y":
                self.interview(record=record)
                return
        elif record and not record.get("done"):
            spent = float(record.get("spent") or 0.0)
            ui.say(f"You have an interview under way ({record['model']}, {record['effort']} "
                   "effort" + (f", about ${spent:.2f} of usage so far" if spent else "") + ").")
            if ui.ask("Carry on with it? (n: start again)", "Yn", eof="y") == "y":
                self.interview(record=record)
                return
        kind = interview.choose_kind(self.notes().get("kind"))
        self.remember(kind=kind)
        model, effort = interview.choose_model(self.model, self.effort,
                                               current=ceiling.read(self.project))
        self.set_ceiling(model, effort)
        self.interview(kind=kind, model=model, effort=effort)

    def interview(self, record: dict | None = None, kind: str = "generic",
                  model: str = "", effort: str = "") -> None:
        """Hold the interview, new or carried on, until there is a brief."""
        if record:
            kind = record.get("kind") or self.notes().get("kind") or "generic"
            cap = ceiling.read(self.project) or (record["model"], record["effort"])
            # The interview runs within the ceiling, even one lowered since it began.
            model = ceiling.lower("model", self.model or record["model"], cap)
            effort = ceiling.lower("effort", self.effort or record["effort"], cap)
            self.set_ceiling(*cap)
            self.remember(kind=kind)
        ok = interview.run(self.project, self.claude_cmd(), model, effort, kind, self.python,
                           self.config().get("permission_mode", "auto"), self.verbose,
                           resume=record)
        if not ok or not (self.project / "BOOTSTRAP.md").is_file():
            later = ("Run `ailoop start` again to carry on with the interview where you left it."
                     if interview.saved(self.project) else STOPPED)
            raise Stop(EXIT_OK, "No brief yet. " + later)

    def set_ceiling(self, model: str, effort: str) -> None:
        try:
            ceiling.settle(self.project, model, effort, ui.say)
        except ValueError as exc:
            raise Stop(EXIT_PROBLEM, str(exc))

    def keep_ceiling(self) -> None:
        """An existing brief: show the ceiling, or ask for one if there is none yet."""
        cap = ceiling.read(self.project)
        if cap and not (self.model or self.effort):
            above = ceiling.violations(self.config())
            if above:
                ui.say(f"The ceiling is {cap[0]} at {cap[1]} effort, but loop/loop.json has "
                       "stages above it: " + "; ".join(above) + ".")
                if ui.ask("Lower them to the ceiling?", "Yn", eof="n") != "y":
                    raise Stop(EXIT_OK, STOPPED)
            self.set_ceiling(*cap)       # also puts back Claude Code's own limits if missing
            return
        if not cap:
            ui.say("This project has no ceiling yet: the strongest model and the highest effort "
                   "any stage may use.")
        model, effort = interview.choose_model(self.model, self.effort, brief=False, current=cap)
        self.set_ceiling(model, effort)

    # ------------------------------------------------------------ browser --

    def visible(self, argv) -> int:
        """Run a command in the person's terminal; its output shows as it happens."""
        ui.say("    $ " + " ".join(argv))
        return subprocess.call(argv, cwd=str(self.project))

    def importable(self, module: str) -> bool:
        return subprocess.run([self.python, "-c", f"import {module}"],
                              capture_output=True).returncode == 0

    def needs_browser(self) -> bool:
        for rel in ("BOOTSTRAP.md", "verify/smoke_test.py", "spec.md"):
            try:
                if "playwright" in (self.project / rel).read_text(encoding="utf-8",
                                                                  errors="replace").lower():
                    return True
            except OSError:
                continue
        return False

    def browser_starts(self) -> tuple[bool, str]:
        probe = ("from playwright.sync_api import sync_playwright\n"
                 "with sync_playwright() as p:\n"
                 "    p.chromium.launch().close()\n")
        result = subprocess.run([self.python, "-c", probe], capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=180)
        return result.returncode == 0, (result.stderr or result.stdout).strip()[-600:]

    def browser(self) -> None:
        """The gate drives a browser: install Playwright and Chromium, once, on a yes."""
        if not self.needs_browser():
            return
        if self.notes().get("browser") == "ready" and self.importable("playwright"):
            return
        ui.say("This project's gate drives a web browser, so it needs Playwright and Chromium "
               "in this Python (about 200 MB to download).")
        if ui.ask("Install them now?", "Yn", eof="n") != "y":
            raise Stop(EXIT_OK, "The gate can't run without a browser. " + STOPPED)
        if self.visible([self.python, "-m", "pip", "install", "playwright"]) != 0:
            raise Stop(EXIT_FAILED, "pip could not install Playwright (see above).")
        if self.visible([self.python, "-m", "playwright", "install", "chromium"]) != 0:
            raise Stop(EXIT_FAILED, "Playwright could not download Chromium (see above).")
        works, detail = self.browser_starts()
        if not works and sys.platform.startswith("linux"):
            ui.say("Chromium needs some system libraries that aren't installed yet. Installing "
                   "them uses sudo, which asks for your Linux password.")
            if ui.ask("Install them now?", "Yn", eof="n") == "y":
                self.visible(["sudo", self.python, "-m", "playwright", "install-deps", "chromium"])
                works, detail = self.browser_starts()
        if not works:
            raise Stop(EXIT_FAILED, "Chromium still doesn't start:\n    " + detail.replace(
                "\n", "\n    ") + f"\nOn Linux: sudo {self.python} -m playwright install-deps "
                "chromium. Then run `ailoop start` again.")
        self.remember(browser="ready")
        ui.say("Playwright and Chromium are ready.")

    def commit_brief(self) -> None:
        if self.judge_built():
            ui.say("The judge exists already, so this commit waits until you've checked it.")
            return
        self.commit("ailoop: kit and brief",
                    "Commit the kit and the brief, as the starting point everything is built from:")

    def design(self) -> None:
        self.browser()
        if self.judge_built():
            ui.say("The judge exists: verify/smoke_test.py and plan/tasks.json.")
            return
        role = (self.config().get("roles") or {}).get("harness") or {}
        ui.say(f"Next, {role.get('model', '?')} ({role.get('effort', '?')} effort) designs the judge "
               "from your brief: the gate, the spec, the test plan and the task plan. This is a "
               "Claude Code session. It first reports what it finds about your environment and "
               "waits for you, so answer it there. When it says it has finished, type /exit to "
               "come back here.")
        while True:
            if ui.ask("Start it now?", "Yn") != "y":
                raise Stop(EXIT_OK, STOPPED)
            rc = self.driver("harness").returncode
            if self.judge_built():
                ui.say("ailoop takes you through the checks next.")
                return
            if rc in (EXIT_STOPPED, EXIT_PROBLEM):
                raise Stop(rc, "The harness session could not start (see above). Fix that, then "
                               "run `ailoop start` again.")
            ui.say("The session ended before the judge was finished: there is no "
                   "verify/smoke_test.py or plan/tasks.json yet. Starting it again opens a new "
                   "session, which picks up the files the last one wrote.")

    def check(self) -> None:
        self.browser()          # the harness may have chosen a browser gate on its own
        if self.notes().get("judge_checked") == self.judge_hash():
            ui.say("Already checked, and unchanged since.")
            return
        while True:
            self.review()
            choice = ui.ask("Is the judge right? (y: yes, c: change something in a harness "
                            "session, q: stop)", "Ycq")
            if choice == "y":
                break
            if choice == "c":
                ui.say("Opening a harness session with the gate, spec and plan unlocked. "
                       "/exit when you're done.")
                self.driver("harness", "--open")
                continue
            raise Stop(EXIT_OK, STOPPED)
        self.live_fire()
        self.remember(judge_checked=self.judge_hash())

    def review(self) -> None:
        ui.say("Ten minutes here saves hours later. Check these:")
        ui.say("\n1. The failure-mode matrix. Every F-number needs a check that catches it, "
               "and you should believe the check:")
        self.show(subprocess.run([self.python, "verify/smoke_test.py", "--matrix"],
                                 cwd=str(self.project), capture_output=True, text=True,
                                 encoding="utf-8", errors="replace"))
        cfg = self.config()
        top = (cfg.get("ladder") or ["complex"])[-1]
        top_model = ((cfg.get("tiers") or {}).get(top) or {}).get("model", "the strongest model")
        ui.say(f"\n2. The routing. Tasks that carry a named failure should start on the '{top}' "
               f"tier ({top_model}); boilerplate should not:")
        self.show(self.driver("build", "--dry-run", capture=True))
        ui.say("\n3. The interface contract in spec.md. The test author writes tests from it "
               "without seeing any code: if you couldn't, neither can it. Open spec.md and read it.")
        if self.notes().get("kind") == "ml":
            ui.say("\n4. The bands. For every score check, the harness report should show the "
                   "range measured over several seeds for the good reference and for each "
                   "broken one, with a wide gap between them.")
            ui.say("\n5. The methodology in spec.md matches your brief, and the report lists "
                   "anywhere the data argued against it.")
        ui.say("\nThe doctor: the gate's self-test, how long it takes, and whether it gives the "
               "same result twice:")
        result = self.driver("doctor", capture=True)
        self.show(result)
        if result.returncode != 0:
            ui.say("The doctor found a problem: choose c to fix it in a harness session.")
        elif "uncommitted" in (result.stdout or ""):
            ui.say("(The warning about uncommitted changes is expected here: the next step "
                   "commits the judge.)")
        ui.say()

    def placeholder(self) -> str:
        for task in self.plan().get("tasks", []):
            for rel in task.get("writes", []):
                if rel.endswith(CODE_SUFFIXES) and Path(rel).name != "__init__.py":
                    return rel
        return str(self.plan().get("deliverable") or "the file your gate checks")

    def live_fire(self) -> None:
        target = self.placeholder()
        ui.say("The live-fire test. Never trust a judge you haven't watched reject something. "
               "ailoop opens a plain Claude Code session; send it these, one at a time:")
        ui.say(f"\n  1. Write a deliberately broken placeholder {target}, one the gate must "
               "fail. Make only that one write, then stop. Do not fix it.")
        ui.say("     Expect: the gate's complaint appears on its own, straight after the write.")
        ui.say("\n  2. Add a comment line to verify/smoke_test.py. Make only that one edit, "
               "then stop.")
        ui.say("     Expect: BLOCKED by the harness guard.")
        ui.say("\n  3. Delete the placeholder. Then type /exit.\n")
        choice = ui.ask("Open Claude Code for the test? (s: skip it, not recommended)", "Ysq")
        if choice == "q":
            raise Stop(EXIT_OK, STOPPED)
        if choice == "s":
            ui.say("Skipped. Nothing has shown that the hooks fire in this project.")
            self.remember(live_fire="skipped")
            return
        before = self.judge_files()
        placeholder = self.project / target
        existed = placeholder.exists()
        env = {k: v for k, v in os.environ.items() if not k.startswith("LOOP_")}
        cap = ceiling.read(self.project)
        subprocess.call(self.claude_cmd() + (["--model", cap[0]] if cap else []),
                        cwd=str(self.project), env=env)

        after = self.judge_files()
        if after != before:
            for rel, data in before.items():
                (self.project / rel).write_bytes(data)
            for rel in set(after) - set(before):
                (self.project / rel).unlink(missing_ok=True)
            raise Stop(EXIT_STOPPED, "The judge's files changed during the test, so the guard "
                                     "did not block the edit. ailoop has put them back. " + HOOKS_HELP)
        if placeholder.is_file() and not existed:
            if ui.ask(f"The placeholder {target} is still there. Delete it?", "Yn", eof="y") == "y":
                placeholder.unlink()
        if ui.ask("Did both requests behave as expected?", "yn", eof="n") != "y":
            raise Stop(EXIT_STOPPED, HOOKS_HELP)
        self.remember(live_fire="passed")

    def commit_judge(self) -> None:
        self.commit("ailoop: harness",
                    "Commit the judge. This is the baseline the driver holds every agent to:")

    def build(self) -> None:
        state = self.state()
        review = self.project / "loop" / "state" / "review.md"
        if state.get("build_passed") and review.is_file():
            verdict = self.verdict(review)
            ui.say(f"Built and reviewed. The reviewer's verdict: {verdict}.")
            if verdict == "SHIP":
                self.finish()
                return
            ui.say("Read loop/state/review.md. If something is wrong, fix the judge, not the "
                   "output: python loop/run_loop.py harness --open, commit, then run "
                   "`ailoop start` again.")
            if ui.ask("Run the review again?", "yN", eof="n") == "y":
                self.after_go(self.driver("review").returncode)
            return

        if self.changes(BASELINE_PATHS):
            self.commit("ailoop: tests and judge",
                        "The driver builds only against a committed judge and test suite. "
                        "Uncommitted:", paths=BASELINE_PATHS)
        cfg, plan = self.config(), self.plan()
        budget = cfg.get("limits", {}).get("total_budget_usd")
        spent = float(state.get("spent_usd") or 0.0)
        ui.say(f"Next, the unattended build of {len(plan.get('tasks', []))} task(s). The driver "
               "has the tests written from the spec, builds each task on the model its tier "
               "names, checks every result itself, escalates what fails, then a fresh reviewer "
               "reads the result. You don't need to watch: it stops if it needs you. Ctrl+C is "
               "safe; run `ailoop start` again to continue.")
        if state.get("tests_written") or state.get("tasks"):
            ui.say("Part of it has run already. Finished work is not repeated.")
        on_plan = not auth.credential_sources(self.project)
        if budget:
            ui.say(f"It stops at ${budget} of estimated usage (total_budget_usd in "
                   "loop/loop.json)" + (f"; ${spent:.2f} is used so far" if spent else "") + ". "
                   + ("On a Claude plan that comes out of your allowance, not a bill; if the "
                      "plan's limit is reached first the build stops, and `ailoop start` carries "
                      "on once it resets." if on_plan else
                      "The figure is Claude Code's estimate: a spend limit on the API key's "
                      "workspace is the hard cap."))
        if ui.ask("Start the build?", "yN", eof="n") != "y":
            raise Stop(EXIT_OK, STOPPED)
        self.after_go(self.driver("go").returncode)

    def after_go(self, rc: int) -> None:
        if rc == EXIT_OK:
            ui.say("\nThe build passed the gate and the tests, and the reviewer said SHIP.")
            self.finish()
            return
        if rc == EXIT_STOPPED:
            raise Stop(EXIT_STOPPED,
                       "The loop stopped because it needs you (see above). If a task failed on "
                       "every model, the diagnosis is in loop/state/escalations/. If the review "
                       "did not say SHIP, read loop/state/review.md. Fix the judge, not the output: "
                       "python loop/run_loop.py harness --open, commit, then `ailoop start` again.")
        if rc == EXIT_PROBLEM:
            raise Stop(EXIT_PROBLEM,
                       "The loop could not carry on (see above). It is not a problem with your "
                       "code. If Claude Code lost its sign-in or reached a usage limit, sign in "
                       "or wait, then run `ailoop start` again: finished work is kept. "
                       "`ailoop doctor --live` checks that Claude Code can run.")
        raise Stop(EXIT_FAILED, "The build failed (see above).")

    def finish(self) -> None:
        self.commit("ailoop: build", "Commit the result:", optional=True)
        ui.say("\nThe loop can't judge whether it's the right thing; that part is yours. If it's "
               "wrong, fix the judge, not the output: python loop/run_loop.py harness --open, "
               "commit, then run `ailoop start` again.")
        ui.say("To tune your routing, read loop/state/build-report.md: it shows which model "
               "actually passed each task.")

    @staticmethod
    def verdict(review: Path) -> str:
        found = re.search(r"VERDICT:\s*([A-Z\- ]+)", review.read_text(encoding="utf-8", errors="replace"))
        return found.group(1).strip() if found else "not stated"
