"""The interview that writes BOOTSTRAP.md.

By default it is held in ailoop's own terminal prompts: each answer goes to
Claude Code in the background (`claude -p`, resuming one session), which
follows the kit's Bootstrap Writer instructions and finally writes BOOTSTRAP.md
itself. It runs in the harness stage, so the kit's guard lets it write the
brief and never the kit. With --chat the same interview runs inside an
interactive Claude Code session instead.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from . import auth, ceiling, kit, notes, ui

# (model, description). The first is the recommendation. The choice is also the
# project's ceiling: see ceiling.py.
MODELS = [
    ("fable", "Fable: the strongest. Recommended, because every later stage builds on the "
              "brief. On a Claude plan it uses your allowance fastest."),
    ("opus", "Opus: strong and quicker; uses less of your allowance. No stage will use Fable."),
    ("sonnet", "Sonnet: fastest and cheapest; fine for a small, well-understood project. No "
               "stage will use Opus or Fable."),
]
# Claude Code's effort levels, lowest first. Every current model supports all five.
EFFORTS = [
    ("low", "low: quickest, least thinking"),
    ("medium", "medium"),
    ("high", "high"),
    ("xhigh", "xhigh: thinks hardest short of max. Recommended: the highest any stage uses "
              "by default."),
    ("max", "max: no limit on thinking; costs the most"),
]
DEFAULT_EFFORT = "xhigh"
DONE_MARK = "BRIEF WRITTEN"
CALL_TIMEOUT_MIN = 30


# (kind, description): which set of briefs and gate patterns the project uses.
KIND_MENU = [
    ("generic", "An application or a tool: a script, an API, a dashboard, a report, a data "
                "pipeline. Its output is either right or wrong."),
    ("ml", "A model or an analysis: a forecast, a classifier, a scoring model, a backtest. "
           "Its results are numbers judged against a range."),
]


def choose_kind(current: str | None = None) -> str:
    kinds = [kind for kind, _ in KIND_MENU]
    default = kinds.index(current) + 1 if current in kinds else 1
    index = ui.choose("What are you building?", [text for _, text in KIND_MENU], default=default,
                      names=["app", "model"])
    return kinds[index]


def _menu(entries, current, recommended):
    """(texts, names, default number) for a menu, defaulting to the current choice."""
    names = [name for name, _ in entries]
    texts = [text + (" (your current ceiling)" if name == current else "")
             for name, text in entries]
    default = names.index(current if current in names else recommended) + 1
    return texts, names, default


def choose_model(model: str | None = None, effort: str | None = None, brief: bool = True,
                 current: tuple[str, str] | None = None) -> tuple[str, str]:
    """The model and effort: as given, or each from a menu.

    They write the brief (when ``brief``) and are the project's ceiling: no
    stage uses a stronger model or a higher effort. ``current`` is the ceiling
    the project already has: Enter keeps it.
    """
    ceiling.check(model, effort)
    if not model:
        entries = list(MODELS)
        if current and current[0] not in [name for name, _ in entries]:
            entries.append((current[0], f"{current[0].capitalize()}: the smallest and cheapest."))
        texts, names, default = _menu(entries, current and current[0], MODELS[0][0])
        question = ("Which model should write your brief? It is also the strongest model "
                    "any stage of this project will use." if brief else
                    "Which is the strongest model any stage of this project may use?")
        model = names[ui.choose(question, texts, default=default, names=names)]
    if not effort:
        texts, names, default = _menu(EFFORTS, current and current[1], DEFAULT_EFFORT)
        question = (f"What effort level for {model}? It is also the highest effort any stage "
                    "will use. Higher thinks harder and costs more." if brief else
                    "What is the highest effort any stage may use? Higher thinks harder "
                    "and costs more.")
        effort = names[ui.choose(question, texts, default=default, names=names)]
    return model, effort


def ceiling_line(project: Path) -> str:
    """What the writer is told about the ceiling, if the project has one."""
    cap = ceiling.read(project)
    if not cap:
        return ""
    return ("- The user chose {0} at {1} effort as this project's ceiling: no stage may use a "
            "stronger model or a higher effort, and loop/loop.json already routes every stage "
            "within it. Where the brief names the model a stage runs on, take it from "
            "loop/loop.json, and never name a model above {0}.\n").format(*cap)


# ------------------------------------------------------------------ prompts --

def knowledge_files(project: Path, kind: str) -> list[str]:
    folder = kit.KINDS[kind]
    files = sorted(p.relative_to(project).as_posix()
                   for p in (project / "loop" / "briefs" / folder).glob("*.md")
                   if p.name != "PROJECT-INSTRUCTIONS.md")
    return files + [f"loop/briefs/{name}" for name in kit.SHARED_DOCS]


def _head(project: Path, kind: str) -> str:
    folder = kit.KINDS[kind]
    files = "\n".join(f"- {f}" for f in knowledge_files(project, kind))
    return (
        "You are the Bootstrap Writer for this project. Your instructions are in "
        f"loop/briefs/{folder}/PROJECT-INSTRUCTIONS.md: read that file now and follow everything "
        "below its first '---' line.\n"
        "\n"
        "The project knowledge those instructions refer to is in this folder:\n"
        f"{files}\n"
    )


def opening(project: Path, kind: str, python: str, terminal: bool = True) -> str:
    """The first message to the writer. One paragraph per line: terminals wrap them."""
    if not terminal:
        return _head(project, kind) + (
            "\n"
            "Where the instructions assume claude.ai, do this instead:\n"
            "- Write the finished brief to BOOTSTRAP.md in the project root, not as an artifact. "
            "Write no other file.\n"
            "- Don't ask the user to install anything or to run commands. Name what the project "
            "needs in the brief instead: ailoop installs Playwright and Chromium itself before the "
            "harness stage when the gate drives a browser, and the harness stage checks the rest.\n"
            + ceiling_line(project) +
            "- The loop kit is already installed in this project. The project interpreter, already "
            f"pinned into the hooks, is: {python}\n"
            "- In your close-out, the user runs `ailoop doctor` (and `ailoop doctor --live` the "
            "first time on a machine) in place of `run_loop.py doctor`. Every other command is as "
            "the setup guide gives it.\n"
            "\n"
            "Begin by asking me what I want to build."
        )
    return _head(project, kind) + (
        "\n"
        "You are talking to the user through ailoop, a plain terminal program, not a chat app. "
        "Each reply of yours is printed as plain text, and the user's typed answer comes back "
        "as your next message. So:\n"
        "- Keep replies easy to read in a terminal: short paragraphs and lists, no tables.\n"
        "- Number your questions, so the user can answer by number.\n"
        "- The user may name a file in this folder, such as a data sample or notes. Read it.\n"
        "- Don't ask the user to install anything or to run commands. Name what the project "
        "needs in the brief instead: ailoop installs Playwright and Chromium itself before the "
        "harness stage when the gate drives a browser, and the harness stage checks the rest.\n"
        "- Write the finished brief to BOOTSTRAP.md in the project root, not as an artifact. "
        "Write no other file. Then reply with a short summary of what the brief commits to "
        "(the deliverable, how the gate judges it, the silent failures it guards against) "
        f"and end your reply with a line that says exactly: {DONE_MARK}\n"
        "- If the user then asks for changes, update BOOTSTRAP.md and end your reply with "
        f"{DONE_MARK} again.\n"
        + ceiling_line(project) +
        "- The loop kit is already installed in this project. The project interpreter, already "
        f"pinned into the hooks, is: {python}\n"
        "- Leave the list of next commands out of your close-out: ailoop takes the user "
        "through the next steps.\n"
        "\n"
        "Begin by asking me what I want to build."
    )


# ------------------------------------------------------------- the writer --

@dataclass
class Reply:
    text: str = ""
    cost: float = 0.0
    error: str = ""
    needs_login: bool = False
    models: tuple = ()          # the model ids Claude Code reports having used


_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


def _json(line: str):
    try:
        data = json.loads(_ANSI.sub("", line).strip())
        return data if isinstance(data, dict) else None
    except ValueError:
        return None


def _parse(raw: str) -> dict | None:
    """The run's result: a single JSON object, or the "result" event of a stream."""
    whole = _json(raw)
    if whole is not None:
        return whole
    found = None
    for line in raw.splitlines():
        data = _json(line) if line.strip() else None
        if data is not None and (data.get("type") == "result" or found is None):
            found = data
    return found


def describe_tool(name: str, args: dict, project: Path) -> str:
    """One line for one of Claude Code's tool calls."""
    def where(path) -> str:
        try:
            return Path(path).resolve().relative_to(project.resolve()).as_posix()
        except (ValueError, OSError, TypeError):
            return str(path)

    def short(text, limit=110) -> str:
        text = " ".join(str(text).split())
        return text if len(text) <= limit else text[:limit - 3] + "..."

    if name in ("Read", "Write", "Edit", "MultiEdit", "NotebookEdit"):
        return f"{name} {where(args.get('file_path') or args.get('notebook_path') or '')}"
    if name == "Bash":
        return f"Bash: {short(args.get('command', ''))}"
    if name in ("Glob", "Grep"):
        return f"{name} {short(args.get('pattern', ''))}"
    if name == "WebFetch":
        return f"WebFetch {short(args.get('url', ''))}"
    if name == "WebSearch":
        return f"WebSearch {short(args.get('query', ''))}"
    if name in ("Task", "Agent"):
        return f"{name}: {short(args.get('description', ''))}"
    if name == "TodoWrite":
        return "TodoWrite: updating its to-do list"
    return name


def show_event(line: str, project: Path) -> None:
    """Print what Claude Code is doing, from one line of its stream-json output."""
    data = _json(line)
    if not data:
        return
    content = (data.get("message") or {}).get("content") or []
    if not isinstance(content, list):
        return
    if data.get("type") == "assistant":
        calls = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_use"]
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and calls and block.get("text", "").strip():
                ui.say("  " + " ".join(block["text"].split())[:200])
            elif block.get("type") == "tool_use":
                ui.say("  - " + describe_tool(block.get("name", "?"), block.get("input") or {}, project))
    elif data.get("type") == "user":
        for block in content:
            if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("is_error"):
                body = block.get("content")
                if isinstance(body, list):
                    body = " ".join(b.get("text", "") for b in body if isinstance(b, dict))
                first = (str(body or "").strip().splitlines() or ["(no detail)"])[0]
                ui.say(f"      refused: {first[:160]}")


def _needs_login(text: str) -> bool:
    low = text.lower()
    return "not logged in" in low or "/login" in low or "please log in" in low


class Writer:
    """One Claude Code session, driven a message at a time with `claude -p`.

    verbose: stream Claude Code's events (--output-format stream-json, which
    needs --verbose) and print each action as it happens. Otherwise one JSON
    result at the end.
    """

    def __init__(self, project: Path, cmd: list[str], model: str, effort: str,
                 permission_mode: str = "auto", verbose: bool = False):
        self.project, self.cmd = project, cmd
        self.model, self.effort, self.permission_mode = model, effort, permission_mode
        self.verbose = verbose
        self.session: str | None = None
        self.calls = 0
        self.spent = 0.0

    def argv(self) -> list[str]:
        output = ["--output-format", "stream-json", "--verbose"] if self.verbose else \
                 ["--output-format", "json"]
        argv = self.cmd + ["-p", *output,
                           "--model", self.model, "--effort", self.effort,
                           "--permission-mode", self.permission_mode, "--permission-prompts", "none"]
        return argv + (["--resume", self.session] if self.session else [])

    def _run(self, argv, env, message):
        """(returncode, stdout, stderr); returncode None when stopped for taking too long."""
        if not self.verbose:
            try:
                proc = subprocess.run(argv, cwd=str(self.project), env=env, input=message,
                                      text=True, encoding="utf-8", errors="replace",
                                      capture_output=True, timeout=CALL_TIMEOUT_MIN * 60)
            except subprocess.TimeoutExpired as exc:
                out = exc.stdout or ""
                return None, out.decode("utf-8", "replace") if isinstance(out, bytes) else out, ""
            return proc.returncode, proc.stdout or "", proc.stderr or ""
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as err:
            proc = subprocess.Popen(argv, cwd=str(self.project), env=env, stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=err, text=True,
                                    encoding="utf-8", errors="replace")
            timed_out = threading.Event()

            def stop():
                timed_out.set()
                proc.kill()

            timer = threading.Timer(CALL_TIMEOUT_MIN * 60, stop)
            timer.start()
            lines = []
            try:
                try:
                    proc.stdin.write(message)
                    proc.stdin.close()
                except (BrokenPipeError, OSError):
                    pass
                for line in proc.stdout:
                    lines.append(line)
                    show_event(line, self.project)
                proc.wait()
            finally:
                timer.cancel()
            err.seek(0)
            return (None if timed_out.is_set() else proc.returncode), "".join(lines), err.read()

    def send(self, message: str) -> Reply:
        argv = self.argv()
        env = dict(os.environ, LOOP_STAGE="harness", LOOP_DRIVER="1", PYTHONIOENCODING="utf-8")
        for name in ("LOOP_ACCEPT", "LOOP_TASK"):
            env.pop(name, None)
        try:
            rc, raw, err = self._run(argv, env, message)
        except OSError as exc:
            return Reply(error=f"could not start Claude Code ({argv[0]}): {exc}")
        if rc is None:
            return Reply(error=f"no reply within {CALL_TIMEOUT_MIN} minutes")
        self.calls += 1
        logs = self.project / "loop" / "state" / "logs"
        try:
            logs.mkdir(parents=True, exist_ok=True)
            (logs / f"interview-{self.calls}.json").write_text(raw, encoding="utf-8")
            if err.strip():
                (logs / f"interview-{self.calls}.stderr.txt").write_text(err, encoding="utf-8")
        except OSError:
            pass

        data = _parse(raw)
        if data is None:
            detail = (err or raw).strip()[-1500:] or f"Claude Code exited with code {rc}"
            return Reply(error=detail, needs_login=_needs_login(detail))
        cost = float(data.get("total_cost_usd") or 0.0)
        self.spent += cost
        if data.get("session_id"):
            self.session = data["session_id"]
        text = str(data.get("result") or "")
        if data.get("is_error") or (rc != 0 and not text):
            detail = text or err.strip()[-1500:] or "Claude Code reported an error"
            return Reply(cost=cost, error=detail, needs_login=_needs_login(detail))
        if not text and "max_turns" in str(data.get("subtype", "")):
            return Reply(cost=cost, error="the writer ran out of turns before replying")
        used = data.get("modelUsage")
        return Reply(text=text, cost=cost, models=tuple(used) if isinstance(used, dict) else ())


# ------------------------------------------------------------ the interview --

def offer_sign_in(cmd: list[str], project: Path) -> bool:
    """Claude Code is not signed in: open it so the person can /login. True to retry."""
    ui.say("\nClaude Code is not signed in on this machine.")
    if not ui.interactive():
        ui.say("Sign in once: run `claude`, type /login and follow the steps, then /exit. "
               "Or store an API key: ailoop key set. Then run this again.")
        return False
    if ui.ask("Open Claude Code now to sign in? (type /login, follow the steps, then /exit)",
              "Yn") != "y":
        return False
    env = {k: v for k, v in os.environ.items() if not k.startswith("LOOP_")}
    subprocess.call(cmd, cwd=str(project), env=env)
    return True


def _signature(path: Path):
    try:
        return path.stat().st_mtime_ns, path.stat().st_size
    except OSError:
        return None


def _show(text: str) -> None:
    lines = [line for line in text.strip().splitlines() if line.strip() != DONE_MARK]
    ui.say()
    ui.say(ui.render("\n".join(lines).rstrip()))


NOTE = "interview"      # the key in ailoop's notes


def saved(project: Path) -> dict | None:
    """The interview ailoop noted for this project: its Claude Code session, the
    model and effort, the writer's last message. None if there is none."""
    record = notes.load(project).get(NOTE)
    if isinstance(record, dict) and record.get("session") and record.get("model"):
        return record
    return None


def model_warning(project: Path, requested: str, used) -> str:
    """Something to say if Claude Code reports a model above the ceiling, or not the one
    it was asked for. Empty when all is as it should be, or when it reports nothing."""
    ranks = {name: ceiling.model_rank(name) for name in used}
    known = {name: rank for name, rank in ranks.items() if rank is not None}
    if not known:
        return ""
    cap = ceiling.read(project)
    over = sorted(n for n, r in known.items() if cap and r > ceiling.MODELS.index(cap[0]))
    if over:
        return (f"NOTE: Claude Code reports using {', '.join(over)}, which is above the ceiling "
                f"({cap[0]}). Run `ailoop doctor` to see whether the ceiling is in force.")
    want = ceiling.model_rank(requested)
    if want is not None and want not in known.values():
        return (f"NOTE: this reply ran on {', '.join(sorted(known))}, not on {requested}. "
                "Claude Code may have replaced the model: look for a warning in "
                "loop/state/logs/ (the newest interview-*.stderr.txt).")
    return ""


def run(project: Path, cmd: list[str], model: str, effort: str, kind: str, python: str,
        permission_mode: str = "auto", verbose: bool = False, resume: dict | None = None) -> bool:
    """Hold the interview in the terminal. True once BOOTSTRAP.md is written and accepted.

    After every reply the session is noted (see ``saved``), so an interview that
    is stopped can be carried on: pass that note as ``resume``.
    """
    target = project / "BOOTSTRAP.md"
    if ui.ended:      # the questions so far were answered by default: don't spend on a guess
        ui.say("Input ended before the interview began, so it was not started.")
        return False
    writer = Writer(project, cmd, model, effort, permission_mode, verbose)
    ui.say(f"The brief is written by {model} ({effort} effort), through Claude Code.")
    ui.say("Answer in your own words. To send, press Enter on an empty line. For a data "
           "sample or notes, save them in this folder and give the file name. "
           "Type /quit to stop: your answers are kept, and you can carry on later.")
    if not auth.credential_sources(project):
        ui.say("The $ figures are Claude Code's estimate of the usage. On a Claude plan that "
               "comes out of your allowance; it is not a bill.")
    start = _signature(target)
    written = False
    message: str | None = opening(project, kind, python, terminal=True)
    if resume:
        writer.session, writer.spent = resume["session"], float(resume.get("spent") or 0.0)
        written = bool(resume.get("written")) and target.is_file()
        message = None
        ui.say("\nCarrying on your interview. The writer's last message was:")
        _show(resume.get("last") or "(ailoop did not keep it)")

    def note(last: str, done: bool = False) -> None:
        notes.save(project, **{NOTE: {
            "session": writer.session, "model": model, "effort": effort, "kind": kind,
            "spent": round(writer.spent, 4), "written": written, "done": done, "last": last}})

    last = (resume or {}).get("last") or ""
    while True:
        if message is not None:
            if verbose:
                ui.say(f"\n{model} is working:")
                reply = writer.send(message)
            else:
                with ui.Waiting(f"{model} is working"):
                    reply = writer.send(message)
            if reply.needs_login:
                if offer_sign_in(cmd, project):
                    continue
                return False
            if reply.error:
                ui.say(f"\nThe writer could not reply: {reply.error}")
                if resume and writer.calls <= 1 and not reply.cost:
                    # The first message of a resumed interview failed: Claude Code may
                    # no longer have the session (it keeps them for a limited time).
                    if ui.ask("Claude Code may no longer have that interview. Start it again "
                              "from the beginning? (n: try the same one again)", "yn",
                              eof="n") == "y":
                        writer.session, writer.spent, resume, written = None, 0.0, None, False
                        notes.save(project, **{NOTE: None})
                        message = opening(project, kind, python, terminal=True)
                    continue
                if ui.ask("Try again?", "Yn") == "y":
                    continue
                return False
            _show(reply.text)
            if writer.spent:
                ui.say(f"   (est. ${writer.spent:.2f} so far)")
            warning = model_warning(project, model, reply.models)
            if warning:
                ui.say(warning)
            written = written or _signature(target) != start
            last = reply.text
            if writer.session:
                note(last)

        if written:
            ui.say("\nBOOTSTRAP.md is written: read it in the project folder. Press Enter on an "
                   "empty line if it's right, or type what to change.")
        while True:
            answer = ui.read_answer()
            if answer is None or answer.strip().lower() in ("/quit", "/exit", "/q"):
                return written
            if answer.strip():
                break
            if written:
                if writer.session:
                    note(last, done=True)
                return True
            ui.say("(Type your answer first, then an empty line to send it. /quit to stop.)")
        message = answer


def run_in_chat(project: Path, cmd: list[str], model: str, effort: str, kind: str,
                python: str) -> int:
    """The same interview inside an interactive Claude Code session."""
    argv = cmd + ["--model", model, "--effort", effort,
                  opening(project, kind, python, terminal=False)]
    env = dict(os.environ, LOOP_STAGE="harness", LOOP_DRIVER="1")
    return subprocess.call(argv, cwd=str(project), env=env)
