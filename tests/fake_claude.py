"""A stand-in for the `claude` command. The real one is never run by these tests.

--version prints a version. Otherwise it records its arguments and the loop
environment to AILOOP_TEST_RECORD, and writes BOOTSTRAP.md in the working
folder when AILOOP_TEST_WRITE_BOOTSTRAP is set (as the interview would).

With -p it answers like `claude -p`: one JSON result, or with
`--output-format stream-json` a stream of events (a Read, a refused Write,
some narration) ending in the result.
"""
import json
import os
import sys
from pathlib import Path


def emit(event) -> None:
    print(json.dumps(event), flush=True)


def main() -> int:
    argv = sys.argv[1:]
    if "--version" in argv:
        print("2.9.9 (Claude Code)")
        return 0
    prompt = sys.stdin.read() if "-p" in argv else ""
    record = os.environ.get("AILOOP_TEST_RECORD")
    if record:
        Path(record).write_text(json.dumps({
            "argv": argv, "cwd": os.getcwd(), "stdin": prompt,
            "LOOP_STAGE": os.environ.get("LOOP_STAGE"),
            "LOOP_DRIVER": os.environ.get("LOOP_DRIVER"),
        }), encoding="utf-8")
    if os.environ.get("AILOOP_TEST_WRITE_BOOTSTRAP"):
        Path("BOOTSTRAP.md").write_text("# Brief\n", encoding="utf-8")
    if "-p" not in argv:
        return 0

    result = {"type": "result", "subtype": "success", "is_error": False, "num_turns": 3,
              "result": "What do you want to build?", "session_id": "sess-1",
              "total_cost_usd": 0.1}
    if os.environ.get("AILOOP_TEST_MODEL_USED"):     # as the real one reports what ran
        result["modelUsage"] = {os.environ["AILOOP_TEST_MODEL_USED"]: {"costUSD": 0.1}}
    if "stream-json" not in argv:
        emit(result)
        return 0
    if "--verbose" not in argv:  # as the real one: stream-json needs --verbose
        sys.stderr.write("Error: --output-format=stream-json requires --verbose\n")
        return 1
    instructions = str(Path.cwd() / "loop" / "briefs" / "generic" / "PROJECT-INSTRUCTIONS.md")
    emit({"type": "system", "subtype": "init", "session_id": "sess-1"})
    emit({"type": "assistant", "message": {"content": [
        {"type": "text", "text": "Let me read the instructions."},
        {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": instructions}}]}})
    emit({"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": "# Project instructions"}]}})
    emit({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "t2", "name": "Write",
         "input": {"file_path": "loop/policy.py", "content": "x"}}]}})
    emit({"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t2", "is_error": True,
         "content": [{"type": "text", "text": "BLOCKED by the harness guard: loop/policy.py is locked"}]}]}})
    emit({"type": "assistant", "message": {"content": [
        {"type": "text", "text": "What do you want to build?"}]}})
    emit(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
