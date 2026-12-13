"""Claude Code's apiKeyHelper: print the stored API key to stdout, and nothing else.

Claude Code runs `<python> -m ailoop.keyhelper` (set by `ailoop key set` in the
project's .claude/settings.local.json) when it needs a key. People never need
to run this, and agents are blocked from it by the kit's guard.

Exit 0 with the key on stdout, or exit 1 with the reason on stderr.
"""
import sys

from ailoop.auth import ACCOUNT, SERVICE


def main() -> int:
    try:
        import keyring

        key = keyring.get_password(SERVICE, ACCOUNT)
    except Exception as exc:  # any failure means no key; say why, print nothing
        sys.stderr.write(f"ailoop key helper: cannot read the password store: "
                         f"{type(exc).__name__}: {exc}\n")
        return 1
    if not key:
        sys.stderr.write("ailoop key helper: no key is stored. Run: ailoop key set\n")
        return 1
    sys.stdout.write(key)
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
