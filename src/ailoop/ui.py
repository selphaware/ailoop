"""Small terminal helpers: one-letter questions, menus, typed answers, and a
waiting line while Claude Code works. Everything reads standard input, so a
script can answer by piping lines in; at the end of input every question
takes its safe answer.
"""
from __future__ import annotations

import importlib
import os
import re
import shutil
import sys
import threading
import time

try:  # line editing: arrow keys move the cursor instead of typing escape codes
    importlib.import_module("readline")  # Linux and macOS; Windows consoles edit lines themselves
except ImportError:
    pass

ended = False     # set once standard input has run out: nobody is there to answer

_KEY_CODES = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[O\[]?[A-Za-z]?|[\x00-\x08\x0b-\x1f\x7f]")
_BOLD = re.compile(r"\*\*(.+?)\*\*")


def interactive() -> bool:
    return bool(sys.stdin) and sys.stdin.isatty()


def _input(prompt: str) -> str:
    global ended
    try:
        return input(prompt)
    except EOFError:
        ended = True
        raise


def clean(line: str) -> str:
    """Typed text without terminal key codes, such as an arrow key's ESC [ B."""
    return _KEY_CODES.sub("", line)


def render(text: str, tty: bool | None = None) -> str:
    """Markdown **bold** as real bold in a terminal, plain text elsewhere."""
    tty = sys.stdout.isatty() if tty is None else tty
    return _BOLD.sub("\x1b[1m\\1\x1b[0m" if tty else "\\1", text)


def say(text: str = "") -> None:
    print(text, flush=True)


def heading(text: str) -> None:
    width = min(shutil.get_terminal_size((80, 20)).columns, 78)
    say()
    say(f"-- {text} " + "-" * max(3, width - len(text) - 4))


def ask(question: str, choices: str = "Yn", eof: str = "q") -> str:
    """A one-letter answer. The capital letter is the default (Enter).

    Returns the lower-case letter, or ``eof`` when input has run out.
    """
    default = next((c.lower() for c in choices if c.isupper()), None)
    allowed = choices.lower()
    while True:
        try:
            raw = clean(_input(f"{question} [{'/'.join(choices)}] ")).strip().lower()
        except EOFError:
            say()
            return eof
        if not raw and default:
            return default
        if raw and raw[0] in allowed:
            return raw[0]
        say(f"  Please answer {', '.join(allowed[:-1])} or {allowed[-1]}.")


def choose(question: str, options: list[str], default: int = 1,
           names: list[str] | None = None) -> int:
    """A numbered menu. Returns the 0-based index; Enter or end of input picks the default.

    ``names`` are the options' short names: typing one (or the start of one)
    picks it, as its number does.
    """
    say(question)
    for number, text in enumerate(options, 1):
        say(f"  {number}) {text}")
    while True:
        try:
            raw = clean(_input(f"Choice [{default}]: ")).strip().lower()
        except EOFError:
            say()
            return default - 1
        if not raw:
            return default - 1
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            return int(raw) - 1
        matches = [i for i, name in enumerate(names or []) if name.lower().startswith(raw)]
        exact = [i for i, name in enumerate(names or []) if name.lower() == raw]
        if len(exact) == 1 or len(matches) == 1:
            return (exact or matches)[0]
        say(f"  Please enter a number from 1 to {len(options)}"
            + (", or one of: " + ", ".join(names) if names else "") + ".")


def more_typed() -> bool:
    """True when more input is already waiting: the rest of a pasted text."""
    if not interactive():
        return False
    try:
        if os.name == "nt":
            import msvcrt

            time.sleep(0.05)
            return bool(msvcrt.kbhit())
        import select

        return bool(select.select([sys.stdin], [], [], 0.05)[0])
    except Exception:  # no way to tell here: treat the line as the last
        return False


def read_answer(prompt: str = "> ") -> str | None:
    """A typed answer of any length, sent with an empty line.

    An empty line inside a pasted text does not send it: when more input is
    already waiting, the empty line is kept and reading carries on.
    Returns "" for an empty answer, or None when input has run out.
    """
    lines: list[str] = []
    while True:
        try:
            line = clean(_input(prompt if not lines else "  "))
        except EOFError:
            say()
            return "\n".join(lines).strip("\n") if lines else None
        if not line.strip():
            if more_typed():
                if lines:
                    lines.append("")
                continue
            return "\n".join(lines).strip("\n")
        lines.append(line)


def read_line(prompt: str) -> str:
    """One line of text; empty at the end of input."""
    try:
        return clean(_input(prompt)).strip()
    except EOFError:
        say()
        return ""


class Waiting:
    """'<label>... 12s' on one line while something runs; terminals only."""

    def __init__(self, label: str):
        self.label = label
        self._stop = threading.Event()
        self._thread = None

    def _spin(self) -> None:
        started = time.time()
        while not self._stop.wait(0.5):
            sys.stdout.write(f"\r{self.label}... {int(time.time() - started)}s ")
            sys.stdout.flush()

    def __enter__(self):
        if sys.stdout.isatty():
            self._thread = threading.Thread(target=self._spin, daemon=True)
            self._thread.start()
        else:
            say(f"{self.label}...")
        return self

    def __exit__(self, *exc):
        if self._thread:
            self._stop.set()
            self._thread.join()
            sys.stdout.write("\r" + " " * (len(self.label) + 12) + "\r")
            sys.stdout.flush()
        return False
