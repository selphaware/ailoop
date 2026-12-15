"""The ceiling: the strongest model and the highest effort any stage may use.

The model and effort a person picks for the brief interview become the
project's ceiling. ailoop writes it into loop/loop.json, the one file the
driver reads models from, by lowering every role and tier above it. Stages
already at or below the ceiling keep their own model and effort, so the loop
still routes easy work to cheaper models. The guard forbids every agent to
write loop/, so no stage can raise itself back above the ceiling.

The edit keeps the file as written (its layout and every other value); only
the values that change are rewritten, and the ceiling is recorded in the same
file under "_ailoop_ceiling", which the driver ignores.

Claude Code is told the ceiling as well, because loop.json only reaches the
model and effort each stage is started with: an agent may name another model
or effort for a subagent it starts. The project's .claude/settings.local.json
(not committed; the guard locks it) gets two of Claude Code's own settings:

  availableModels   the models at or below the ceiling. Covers --model, and
                    subagents, skills and the advisor (settings reference).
  maxEffortLevel    the ceiling's effort. A request for more runs at the cap,
                    including a subagent's (needs Claude Code 2.1.267; the kit
                    requires a later one).

With a cloud provider (Bedrock and the like) the model list is left out:
their model ids don't match the family names, so the list could lock out the
project's own models.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import auth, kit

MODELS = ("haiku", "sonnet", "opus", "fable")          # weakest first
EFFORTS = ("low", "medium", "high", "xhigh", "max")    # least first
DRIVER_EFFORT = "medium"     # what the driver uses for a role with no effort set
KEY = "_ailoop_ceiling"
ALLOW_KEY, EFFORT_KEY = "availableModels", "maxEffortLevel"     # Claude Code's own settings
SECTIONS = ("roles", "tiers")
FIELDS = ("model", "effort", "advisor")
README = ("Set by ailoop: no role or tier in this file uses a stronger model or a higher "
          "effort. Change it with `ailoop ceiling`.")


def config_path(project: Path) -> Path:
    return project / "loop" / "loop.json"


def model_rank(name) -> int | None:
    """How strong a model name is (0 = haiku), or None if ailoop can't tell."""
    text = str(name).lower()
    found = [rank for rank, family in enumerate(MODELS) if family in text]
    return max(found) if found else None


def family(name: str) -> str:
    rank = model_rank(name)
    if rank is None:
        raise ValueError(f"ailoop can't tell how strong the model '{name}' is. Choose one of: "
                         + ", ".join(reversed(MODELS)) + ".")
    return MODELS[rank]


def check_effort(effort: str) -> str:
    if effort not in EFFORTS:
        raise ValueError(f"'{effort}' is not an effort level. Choose one of: "
                         + ", ".join(EFFORTS) + ".")
    return effort


def check(model: str | None, effort: str | None) -> None:
    """Raise ValueError for a model or effort that can't be a ceiling. None is not checked."""
    if model:
        family(model)
    if effort:
        check_effort(effort)


def allowed(model: str) -> list[str]:
    """The model families at or below ``model``, strongest first."""
    return list(reversed(MODELS[:MODELS.index(family(model)) + 1]))


def on_cloud(env=None) -> bool:
    env = os.environ if env is None else env
    return any(env.get(var, "").strip().lower() not in ("", "0", "false")
               for var in auth.CLOUD_VARS)


def wanted_settings(cap: tuple[str, str], env=None) -> dict:
    """What .claude/settings.local.json should hold for this ceiling (None: key absent)."""
    return {ALLOW_KEY: None if on_cloud(env) else allowed(cap[0]), EFFORT_KEY: cap[1]}


def unenforced(project: Path, env=None) -> list[str]:
    """Why Claude Code is not holding the project's ceiling, one line each; [] if it is."""
    cap = read(project)
    if cap is None:
        return []
    try:
        have = auth.read_settings(project / auth.LOCAL_SETTINGS)
    except auth.AuthProblem as exc:
        return [str(exc)]
    return [f"{key} is {json.dumps(have.get(key))}, not {json.dumps(value)}"
            for key, value in wanted_settings(cap, env).items() if have.get(key) != value]


def enforce(project: Path, cap: tuple[str, str], env=None) -> bool:
    """Have Claude Code itself hold the ceiling in this project.

    Returns True if .claude/settings.local.json changed.
    """
    path = project / auth.LOCAL_SETTINGS
    try:
        data = auth.read_settings(path)
    except auth.AuthProblem as exc:
        raise ValueError(str(exc))
    before = dict(data)
    for key, value in wanted_settings(cap, env).items():
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
    if data == before:
        return False
    auth.write_settings(path, data)
    return True


def current(cfg: dict) -> tuple[str, str] | None:
    """The ceiling recorded in a loaded loop.json, or None."""
    record = cfg.get(KEY)
    if isinstance(record, dict) and record.get("model") in MODELS \
            and record.get("effort") in EFFORTS:
        return record["model"], record["effort"]
    return None


def read(project: Path) -> tuple[str, str] | None:
    try:
        return current(json.loads(config_path(project).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


def lower(field: str, value, cap: tuple[str, str] | None):
    """``value`` of ``field``, lowered to ``cap`` if it is above it."""
    if cap is None:
        return value
    model, effort = cap
    if field == "effort":
        if value is None:
            above = EFFORTS.index(DRIVER_EFFORT) > EFFORTS.index(effort)
            return effort if above else None
        if value not in EFFORTS or EFFORTS.index(value) > EFFORTS.index(effort):
            return effort
        return value
    if value is None:                        # no advisor
        return None
    rank = model_rank(value)
    # A name ailoop can't rank (an unknown alias such as "best") is held to the ceiling too.
    return value if rank is not None and rank <= MODELS.index(model) else model


def entries(cfg: dict):
    for section in SECTIONS:
        for name, entry in (cfg.get(section) or {}).items():
            if isinstance(entry, dict):
                yield section, name, entry


def violations(cfg: dict) -> list[str]:
    """Stages above the recorded ceiling, e.g. after a hand edit."""
    cap = current(cfg)
    if cap is None:
        return []
    out = []
    for _, name, entry in entries(cfg):
        for field in FIELDS:
            if field in entry or field == "effort":
                value = entry.get(field)
                if lower(field, value, cap) != value:
                    out.append(f"{name} {field} {value or DRIVER_EFFORT}")
    return out


def defaults() -> dict:
    """The kit's own routing, from the loop.json ailoop ships."""
    path = kit.source_root() / "kit" / "template" / "loop" / "loop.json"
    return json.loads(path.read_text(encoding="utf-8"))


def plan(cfg: dict, cap: tuple[str, str], kit_cfg: dict) -> tuple[dict, list[tuple]]:
    """The routing under ``cap``, and the changes as (name, field, old, new).

    A value the previous ceiling set (the kit's default, lowered) starts again
    from the kit's default, so raising the ceiling gives back what lowering it
    took. A value someone set by hand is kept unless it is above the ceiling.
    """
    old_cap = current(cfg)
    new_cfg = json.loads(json.dumps(cfg))
    changes = []
    for section, name, entry in entries(new_cfg):
        base_entry = (kit_cfg.get(section) or {}).get(name) or {}
        for field in FIELDS:
            if field not in entry and field != "effort":
                continue
            value = entry.get(field)
            start = value
            if field in base_entry and value == lower(field, base_entry[field], old_cap):
                start = base_entry[field]
            new = lower(field, start, cap)
            if new != value:
                entry[field] = new
                changes.append((name, field, value, new))
    new_cfg[KEY] = {"model": cap[0], "effort": cap[1], "_readme": README}
    return new_cfg, changes


# ----------------------------------------------------- editing in place --

_STRING = r'"(?:[^"\\]|\\.)*"'


def _close(text: str, start: int) -> int:
    """Index of the brace that closes the one at ``start``."""
    depth, i = 0, start
    while i < len(text):
        ch = text[i]
        if ch == '"':
            i = re.compile(_STRING).match(text, i).end()
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise ValueError("unbalanced braces")


def _span(text: str, key: str, lo: int = 0, hi: int | None = None) -> tuple[int, int] | None:
    """The span of the object value of ``key`` between lo and hi, if it occurs once."""
    hi = len(text) if hi is None else hi
    found = list(re.compile(rf'"{re.escape(key)}"\s*:\s*\{{').finditer(text, lo, hi))
    if len(found) != 1:
        return None
    start = found[0].end() - 1
    return start, _close(text, start) + 1


def _put(entry: str, field: str, value) -> str | None:
    """``entry`` with ``field`` set to ``value``, keeping the column of what follows."""
    pattern = re.compile(rf'("{field}"\s*:\s*)({_STRING}|null)(,?)([ \t]*)')
    found = list(pattern.finditer(entry))
    if len(found) != 1:
        return None
    m = found[0]
    old, new = m.group(2), json.dumps(value)
    gap = m.group(4)
    if m.group(3) and gap:
        gap = " " * max(1, len(gap) + len(old) - len(new))
    return entry[:m.start()] + m.group(1) + new + m.group(3) + gap + entry[m.end():]


def _edit(text: str, new_cfg: dict, changes: list[tuple]) -> str | None:
    """``text`` with the changes made in place, or None if the layout defeats it."""
    names = {name for name, *_ in changes}
    for section, name, entry in list(entries(new_cfg)):
        if name not in names:
            continue
        outer = _span(text, section)
        inner = outer and _span(text, name, outer[0] + 1, outer[1])
        if not inner:
            return None
        piece = text[inner[0]:inner[1]]
        for changed_name, field, _, value in changes:
            if changed_name == name:
                piece = _put(piece, field, value)
                if piece is None:
                    return None
        text = text[:inner[0]] + piece + text[inner[1]:]

    record = json.dumps(new_cfg[KEY], ensure_ascii=False)
    record = "{ " + record[1:-1] + " }"
    if KEY in json.loads(text):
        old = _span(text, KEY)
        if not old:
            return None
        return text[:old[0]] + record + text[old[1]:]
    after = re.compile(rf'^([ \t]*)"_readme"\s*:\s*{_STRING},[ \t]*\n', re.M).search(text)
    if after:
        line = f'{after.group(1)}"{KEY}": {record},\n'
        return text[:after.end()] + line + text[after.end():]
    first = re.compile(r"\{[ \t]*\n").match(text)
    if first:
        return text[:first.end()] + f'  "{KEY}": {record},\n' + text[first.end():]
    return None


def apply(project: Path, model: str, effort: str) -> list[tuple]:
    """Set the ceiling in the project's loop/loop.json. Returns the changes made."""
    cap = (family(model), check_effort(effort))
    path = config_path(project)
    text = path.read_text(encoding="utf-8")
    cfg = json.loads(text)
    new_cfg, changes = plan(cfg, cap, defaults())
    if new_cfg == cfg:
        return []
    try:
        new_text = _edit(text, new_cfg, changes)
    except (ValueError, AttributeError):
        new_text = None
    if new_text is None or json.loads(new_text) != new_cfg:
        new_text = json.dumps(new_cfg, indent=2, ensure_ascii=False) + "\n"
    path.write_text(new_text, encoding="utf-8")
    return changes


def describe(changes: list[tuple]) -> list[str]:
    """One line per stage that changed: 'harness: model fable -> opus, effort xhigh -> high'."""
    lines, by_name = [], {}
    for name, field, old, new in changes:
        by_name.setdefault(name, []).append(
            f"{field} {old if old is not None else (DRIVER_EFFORT if field == 'effort' else 'none')}"
            f" -> {new if new is not None else 'none'}")
    for name, parts in by_name.items():
        lines.append(f"{name}: " + ", ".join(parts))
    return lines


def table(cfg: dict) -> list[str]:
    """Each stage's model and effort, as aligned lines."""
    rows = []
    for section, name, entry in entries(cfg):
        advisor = f", advisor {entry['advisor']}" if entry.get("advisor") else ""
        kind = "stage" if section == "roles" else "build tier"
        rows.append(f"{name:<9} {entry.get('model', '-'):<7} "
                    f"{entry.get('effort') or DRIVER_EFFORT:<6} ({kind}{advisor})")
    return rows


def settle(project: Path, model: str, effort: str, say=print) -> tuple[str, str]:
    """Set the ceiling and say what it changed. Returns the ceiling."""
    changes = apply(project, model, effort)
    cap = read(project)
    say(f"Ceiling: {cap[0]} at {cap[1]} effort. No stage of this project uses a stronger model "
        "or a higher effort (loop/loop.json).")
    if changes:
        say("Changed in loop/loop.json to fit it:")
        for line in describe(changes):
            say("    " + line)
    if enforce(project, cap):
        models = ("" if on_cloud() else "the models " + ", ".join(allowed(cap[0])) + " and ")
        say(f"Claude Code is held to it in this folder too: {models}{cap[1]} effort at most "
            f"({auth.LOCAL_SETTINGS}). That covers any helper agent a stage starts.")
    return cap
