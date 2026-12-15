"""Temporary: what a pseudo-terminal does on each platform. Always fails, to show its report."""
import os
import select
import subprocess
import sys
import time

import pytest

CHILD = r'''
import sys, select, time
import readline
from ailoop import ui
log = open(sys.argv[1], "w", encoding="utf-8")
def w(text):
    log.write(text + "\n"); log.flush()
w(f"backend={getattr(readline, 'backend', None)} libver={getattr(readline, '_READLINE_LIBRARY_VERSION', None)}")
orig_more, orig_input = ui.more_typed, ui._input
def more():
    raw = select.select([sys.stdin], [], [], 0.05)[0]
    w(f"more_typed: select={bool(raw)} t={time.time() % 100:.2f}")
    return orig_more()
def inp(prompt):
    line = orig_input(prompt)
    w(f"input -> {line!r} t={time.time() % 100:.2f}")
    return line
ui.more_typed, ui._input = more, inp
w(f"RESULT {ui.read_answer()!r}")
'''


def scenario(tmp_path, name, chunks):
    import pty
    master, slave = pty.openpty()
    log = tmp_path / f"{name}.log"
    child = subprocess.Popen([sys.executable, "-c", CHILD, str(log)], stdin=slave, stdout=slave,
                             stderr=slave, close_fds=True, start_new_session=True)
    os.close(slave)
    seen = b""

    def drain(seconds):
        nonlocal seen
        end = time.time() + seconds
        while time.time() < end:
            if select.select([master], [], [], 0.1)[0]:
                try:
                    seen += os.read(master, 4096)
                except OSError:
                    return

    drain(3)
    for data, wait in chunks:
        os.write(master, data)
        drain(wait)
    drain(3)
    alive = child.poll() is None
    if alive:
        child.kill()
    os.close(master)
    return (f"--- {name}: child {'STILL WAITING' if alive else 'finished'}\n"
            + log.read_text(encoding="utf-8") + f"terminal saw: {seen!r}\n")


@pytest.mark.skipif(os.name == "nt", reason="POSIX only")
def test_report(tmp_path):
    report = f"platform={sys.platform} python={sys.version.split()[0]}\n"
    report += scenario(tmp_path, "typed", [(b"hello\n", 1.0), (b"\n", 1.0)])
    report += scenario(tmp_path, "typed-cr", [(b"hello\r", 1.0), (b"\r", 1.0)])
    report += scenario(tmp_path, "paste", [(b"one\n\ntwo\n", 1.5), (b"\n", 1.0)])
    report += scenario(tmp_path, "paste-cr", [(b"one\r\rtwo\r", 1.5), (b"\r", 1.0)])
    assert False, "\n" + report
