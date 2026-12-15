"""The terminal prompts: menus that take a name, and answers that survive a paste."""
import os
import select
import subprocess
import sys
import time

import pytest

from ailoop import ui


def typed(monkeypatch, lines, waiting=()):
    """Answer input() with these lines; ``waiting`` says, per empty line, whether more is pending."""
    feed, pending = iter(lines), iter(waiting)

    def fake_input(prompt=""):
        try:
            return next(feed)
        except StopIteration:
            raise EOFError

    monkeypatch.setattr("builtins.input", fake_input)
    monkeypatch.setattr(ui, "more_typed", lambda: next(pending, False))


def test_a_menu_takes_a_number_a_name_or_the_start_of_one(monkeypatch, capsys):
    names = ["low", "medium", "high", "xhigh", "max"]
    for answer, expected in (("3", 2), ("xhigh", 3), ("HIGH", 2), ("lo", 0), ("", 3)):
        typed(monkeypatch, [answer])
        assert ui.choose("Effort?", names, default=4, names=names) == expected


def test_a_menu_asks_again_when_it_cannot_tell(monkeypatch, capsys):
    names = ["low", "medium", "high", "xhigh", "max"]
    typed(monkeypatch, ["m", "9", "yes", "max"])        # m: medium or max?
    assert ui.choose("Effort?", names, default=4, names=names) == 4
    out = capsys.readouterr().out
    assert out.count("Please enter a number from 1 to 5, or one of: low, medium") == 3


def test_an_empty_line_sends_the_answer(monkeypatch):
    typed(monkeypatch, ["first line", "second line", "", "never read"])
    assert ui.read_answer() == "first line\nsecond line"


def test_an_empty_line_inside_a_paste_does_not_send_it(monkeypatch):
    typed(monkeypatch, ["para one", "", "para two", "", "", "typed after"],
          waiting=[True, True, False])
    assert ui.read_answer() == "para one\n\npara two"


def test_the_end_of_input_is_remembered(monkeypatch):
    monkeypatch.setattr(ui, "ended", False)
    typed(monkeypatch, [])
    assert ui.ask("Go on?", "yN", eof="n") == "n" and ui.ended is True


@pytest.mark.skipif(os.name == "nt", reason="needs a POSIX pseudo-terminal")
def test_in_a_real_terminal_a_pasted_answer_stays_whole(tmp_path):
    """read_answer in a child on a pseudo-terminal, with text arriving as a paste does."""
    import pty

    master, slave = pty.openpty()
    out_file = tmp_path / "answer.txt"
    code = ("import sys\nfrom ailoop import ui\n"
            f"open({str(out_file)!r}, 'w', encoding='utf-8').write(repr(ui.read_answer()))\n")
    child = subprocess.Popen([sys.executable, "-c", code], stdin=slave, stdout=slave, stderr=slave,
                             close_fds=True, start_new_session=True)
    os.close(slave)
    seen = b""

    def watch(seconds: float, until=None) -> None:
        """Read what the child prints, as a terminal does. (Left unread, the child can
        block: on macOS, changing the terminal's mode waits for its output to be taken.)"""
        nonlocal seen
        deadline = time.time() + seconds
        while time.time() < deadline and not (until and until()):
            if select.select([master], [], [], 0.1)[0]:
                try:
                    seen += os.read(master, 4096)
                except OSError:
                    return

    try:
        watch(20, until=lambda: b"> " in seen)
        assert b"> " in seen
        os.write(master, b"A deal totals report.\n\nIt reads deals.csv.\n")   # one paste
        watch(1.5)
        assert child.poll() is None, "the blank line inside the paste sent the answer early"
        os.write(master, b"\n")                                               # now send it
        watch(20, until=lambda: child.poll() is not None)
        assert child.poll() is not None, f"the answer was not sent; the terminal showed {seen!r}"
    finally:
        if child.poll() is None:
            child.kill()
        os.close(master)
    assert out_file.read_text(encoding="utf-8") == repr("A deal totals report.\n\nIt reads deals.csv.")
