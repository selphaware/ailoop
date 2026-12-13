"""Small terminal helpers: one-letter questions, menus, typed answers, and a
waiting line while Claude Code works. Everything reads standard input, so a
script can answer by piping lines in; at the end of input every question
takes its safe answer.
"""
from __future__ import annotations

import importlib
import re
import shutil
import sys
import threading
import time

try:  # line editing: arrow keys move the cursor instead of typing escape codes
    importlib.import_module("readline")  # Linux and macOS; Windows consoles edit lines themselves
except ImportError:
    pass

_KEY_CODES = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[O\[]?[A-Za-z]?|[\x00-\x08\x0b-\x1f\x7f]")
_BOLD = re.compile(r"\*\*(.+?)\*\*")


def interactive() -> bool:
    return bool(sys.stdin) and sys.stdin.isatty()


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
            raw = clean(input(f"{question} [{'/'.join(choices)}] ")).strip().lower()
        except EOFError:
            say()
            return eof
        if not raw and default:
            return default
        if raw and raw[0] in allowed:
            return raw[0]
        say(f"  Please answer {', '.join(allowed[:-1])} or {allowed[-1]}.")


def choose(question: str, options: list[str], default: int = 1) -> int:
    """A numbered menu. Returns the 0-based index; Enter or end of input picks the default."""
    say(question)
    for number, text in enumerate(options, 1):
        say(f"  {number}) {text}")
    while True:
        try:
            raw = clean(input(f"Choice [{default}]: ")).strip()
        except EOFError:
            say()
            return default - 1
        if not raw:
            return default - 1
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            return int(raw) - 1
        say(f"  Please enter a number from 1 to {len(options)}.")


def read_answer(prompt: str = "> ") -> str | None:
    """A typed answer of any length, sent with an empty line.

    Returns "" for an empty answer, or None when input has run out.
    """
    lines: list[str] = []
    while True:
        try:
            line = clean(input(prompt if not lines else "  "))
        except EOFError:
            say()
            return "\n".join(lines) if lines else None
        if not line.strip():
            return "\n".join(lines)
        lines.append(line)


def read_line(prompt: str) -> str:
    """One line of text; empty at the end of input."""
    try:
        return clean(input(prompt)).strip()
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
