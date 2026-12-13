"""Credentials. Two ways to sign the loop in:

- A Claude plan: Claude Code's own sign-in (`claude`, then /login). It goes
  through Anthropic's flow and Claude Code keeps it; ailoop never sees it.
- An Anthropic API key, below: stored in the operating system's password
  store, handed to Claude Code through its apiKeyHelper setting.

The key is never written to a project file, an environment variable or a log.
Claude Code runs `<python> -m ailoop.keyhelper` when it needs the key; that
command is set in the project's .claude/settings.local.json, which the kit's
installer gitignores and the guard locks against agents.

Claude Code's own order when several credentials are present (its
authentication docs, "Authentication precedence"):
  1 cloud provider (CLAUDE_CODE_USE_BEDROCK / _VERTEX / _FOUNDRY)
  2 ANTHROPIC_AUTH_TOKEN
  3 ANTHROPIC_API_KEY (always used by `claude -p` when present)
  4 apiKeyHelper
  5 CLAUDE_CODE_OAUTH_TOKEN
  6 Anthropic profile / federation credentials
  7 a Claude plan sign-in from /login
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

SERVICE = "ailoop"
ACCOUNT = "anthropic-api-key"
LOCAL_SETTINGS = ".claude/settings.local.json"
HELPER_MODULE = "ailoop.keyhelper"
CLOUD_VARS = {
    "CLAUDE_CODE_USE_BEDROCK": "Amazon Bedrock",
    "CLAUDE_CODE_USE_VERTEX": "Google Cloud",
    "CLAUDE_CODE_USE_FOUNDRY": "Microsoft Foundry",
}


class AuthProblem(Exception):
    pass


def mask(secret: str) -> str:
    """Last four characters only, and only for a key long enough to keep them safe."""
    return f"...{secret[-4:]}" if len(secret) >= 20 else "(set)"


def helper_command(python: str | None = None) -> str:
    """The apiKeyHelper command line. Forward slashes and quotes, so it works in
    /bin/sh, Git Bash and cmd alike."""
    return f'"{Path(python or sys.executable).as_posix()}" -m {HELPER_MODULE}'


def is_our_helper(command: str | None) -> bool:
    return bool(command) and HELPER_MODULE in command


# --------------------------------------------------------------- the store --

def _keyring():
    import keyring
    from keyring.backends import fail

    backend = keyring.get_keyring()
    if isinstance(backend, fail.Keyring):
        raise AuthProblem(
            "this machine has no password store that Python's keyring can use (usual on WSL "
            "and servers), so the key cannot be stored. Either sign in with your Claude plan: "
            "run `claude`, type /login, then /exit. Or give Claude Code the key for this "
            "terminal session only: read -rs ANTHROPIC_API_KEY && export ANTHROPIC_API_KEY")
    return keyring


def backend_name() -> str:
    try:
        return type(_keyring().get_keyring()).__name__
    except AuthProblem:
        return "none"


def stored_key() -> str | None:
    try:
        return _keyring().get_password(SERVICE, ACCOUNT)
    except AuthProblem:
        return None


def store_key(key: str) -> None:
    keyring = _keyring()
    try:
        keyring.set_password(SERVICE, ACCOUNT, key)
    except Exception as exc:  # keyring raises several kinds; all mean "not stored"
        raise AuthProblem(f"the password store refused the key: {type(exc).__name__}: {exc}")


def delete_key() -> bool:
    try:
        keyring = _keyring()
    except AuthProblem:
        return False
    from keyring.errors import PasswordDeleteError

    try:
        keyring.delete_password(SERVICE, ACCOUNT)
        return True
    except PasswordDeleteError:
        return False


def check_key(key: str) -> list[str]:
    """Refuse what is clearly wrong; return warnings for what is merely odd."""
    if not key:
        raise AuthProblem("no key was entered")
    if any(c.isspace() for c in key):
        raise AuthProblem("the key contains spaces or line breaks; paste it again")
    if key.startswith("sk-ant-admin"):
        raise AuthProblem("that is an Admin API key, which can manage your whole organisation. "
                          "Create an ordinary API key in a workspace kept for ailoop instead.")
    if not key.startswith("sk-ant-"):
        return ["that does not look like an Anthropic API key (they start with sk-ant-); "
                "stored anyway"]
    return []


# -------------------------------------------------------- settings files --

def read_settings(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise AuthProblem(f"{path} is not valid JSON; fix or remove it, then re-run")
    return data if isinstance(data, dict) else {}


def write_settings(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def set_helper(project: Path) -> None:
    path = project / LOCAL_SETTINGS
    data = read_settings(path)
    data["apiKeyHelper"] = helper_command()
    write_settings(path, data)


def clear_helper(project: Path) -> bool:
    path = project / LOCAL_SETTINGS
    data = read_settings(path)
    if not is_our_helper(data.get("apiKeyHelper")):
        return False
    del data["apiKeyHelper"]
    if data:
        write_settings(path, data)
    else:
        path.unlink()
    return True


def user_settings_path(env=None) -> Path:
    env = os.environ if env is None else env
    base = env.get("CLAUDE_CONFIG_DIR")
    return Path(base) / "settings.json" if base else Path.home() / ".claude" / "settings.json"


def find_helper(project: Path, env=None):
    """(where, command) of the apiKeyHelper Claude Code would see, or (None, None).

    Local project settings beat shared project settings, which beat user
    settings. Managed (organisation) settings are not visible from here.
    """
    for label, path in (("project, .claude/settings.local.json", project / LOCAL_SETTINGS),
                        ("project, .claude/settings.json", project / ".claude" / "settings.json"),
                        ("user settings", user_settings_path(env))):
        try:
            command = read_settings(path).get("apiKeyHelper")
        except AuthProblem:
            continue
        if command:
            return label, command
    return None, None


# ------------------------------------------------------------- reporting --

@dataclass
class Source:
    name: str
    detail: str


def credential_sources(project: Path, env=None) -> list[Source]:
    """Every credential Claude Code could use here, in its own order of precedence."""
    env = os.environ if env is None else env
    found = []
    clouds = [label for var, label in CLOUD_VARS.items()
              if env.get(var, "").strip().lower() not in ("", "0", "false")]
    if clouds:
        found.append(Source("cloud provider", " and ".join(clouds) + ", no API key involved"))
    if env.get("ANTHROPIC_AUTH_TOKEN"):
        found.append(Source("ANTHROPIC_AUTH_TOKEN", f"environment variable, {mask(env['ANTHROPIC_AUTH_TOKEN'])}"))
    if env.get("ANTHROPIC_API_KEY"):
        found.append(Source("ANTHROPIC_API_KEY", f"environment variable, {mask(env['ANTHROPIC_API_KEY'])}"))
    where, command = find_helper(project, env)
    if command:
        if is_our_helper(command):
            key = stored_key()
            detail = (f"ailoop key in the password store, {mask(key)} ({where})" if key
                      else f"ailoop helper set in {where}, but NO KEY IS STORED: run ailoop key set")
            found.append(Source("apiKeyHelper", detail))
        else:
            found.append(Source("apiKeyHelper", f"a helper ailoop did not set ({where})"))
    if env.get("CLAUDE_CODE_OAUTH_TOKEN"):
        found.append(Source("CLAUDE_CODE_OAUTH_TOKEN",
                            "environment variable: a Claude plan token"))
    return found


def describe(project: Path, env=None) -> list[str]:
    """Human-readable lines: what is in use, and what it overrides."""
    found = credential_sources(project, env)
    if not found:
        return ["In use: Claude Code's own sign-in, if it has one (ailoop cannot see it).",
                "  To use your Claude plan, sign in once: run `claude`, type /login, then /exit.",
                "  To use an API key instead: ailoop key set"]
    lines = [f"In use: {found[0].name} ({found[0].detail})"]
    for other in found[1:]:
        lines.append(f"  Ignored while that is set: {other.name} ({other.detail})")
    if found[0].name == "ANTHROPIC_API_KEY" and any(s.name == "apiKeyHelper" for s in found):
        lines.append("  Note: the environment variable wins over the stored key. Remove it "
                     "(it is also visible to every program, the agents included) to use the stored key.")
    return lines
