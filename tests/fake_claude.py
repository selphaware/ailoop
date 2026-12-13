"""A stand-in for the `claude` command. The real one is never run by these tests.

--version prints a version. Anything else records its arguments and the loop
environment to AILOOP_TEST_RECORD, and writes BOOTSTRAP.md in the working folder
when AILOOP_TEST_WRITE_BOOTSTRAP is set (as the interview would).
"""
import json
import os
import sys
from pathlib import Path


def main() -> int:
    if "--version" in sys.argv[1:]:
        print("2.9.9 (Claude Code)")
        return 0
    record = os.environ.get("AILOOP_TEST_RECORD")
    if record:
        Path(record).write_text(json.dumps({
            "argv": sys.argv[1:], "cwd": os.getcwd(),
            "LOOP_STAGE": os.environ.get("LOOP_STAGE"),
            "LOOP_DRIVER": os.environ.get("LOOP_DRIVER"),
        }), encoding="utf-8")
    if os.environ.get("AILOOP_TEST_WRITE_BOOTSTRAP"):
        Path("BOOTSTRAP.md").write_text("# Brief\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
