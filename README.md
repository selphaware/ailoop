# ailoop

Autonomous, model-routed build loops for Claude Code, with a judge the agents
cannot edit.

You define "done" as a program that returns pass or fail. Agents iterate
against it until it passes, each stage on the model that stage calls for, and
a small driver re-judges every result itself. The method, the kit and its
guides live in
[ailoop-engineering](https://github.com/selphaware/ailoop-engineering). This
package makes it one `pip install`:

- a fixed, tested copy of the ailoop-engineering kit;
- Claude Code itself, through Anthropic's
  [`claude-agent-sdk`](https://pypi.org/project/claude-agent-sdk/), so there
  is nothing else to install;
- a small command line to set a project up, write the brief, store your API
  key safely and check everything before you spend anything.

## What you need

- Python 3.10 or newer, and a virtual environment for each project.
- git. The driver insists on a committed baseline before an unattended run.
- A way for Claude Code to sign in, one of:
  - your **Claude plan** (Pro, Max and so on), signed in through Claude
    Code's own `/login`;
  - an **Anthropic API key** from the [Claude Console](https://platform.claude.com);
  - a **cloud provider**: Amazon Bedrock, Google Cloud or Microsoft Foundry.

Claude Code itself comes with ailoop: nothing else to install. See
[Signing in](#signing-in) for how to choose.

## Quick start (Windows, PowerShell)

```powershell
# 1. A project folder, and a virtual environment for it
mkdir D:\sandbox\myproject; cd D:\sandbox\myproject
python -m venv A:\envs\myproject
A:\envs\myproject\Scripts\Activate.ps1
python -m pip install ailoop

# 2. Sign in, once per machine
claude                                # type /login, sign in, then /exit
                                      #   (or, with an API key: ailoop key set)

# 3. Go
ailoop start
```

`ailoop start` takes the project through the whole loop, one step at a time:

1. **Set up**: a git repository and who signs its commits (asked once, if git
   doesn't know), the kit, and the doctor's checks. A folder inside a larger
   repository is offered one of its own. A project set up from a virtual
   environment that has since been moved or made again is pointed at the one
   you are running from.
2. **Write the brief**: an interview right there in the terminal. You say what
   kind of thing you are building, pick the model (Fable is recommended) and
   the effort (xhigh by default), then answer its questions; Claude Code writes
   `BOOTSTRAP.md`. That model and effort are also the project's ceiling: no
   later stage uses more (see The ceiling). Menus take a number or a name
   (`opus`, `high`). A pasted answer stays in one piece even with empty lines
   in it. If you stop part-way (`/quit`, Ctrl+C, a closed terminal), the next
   run carries on with the same interview instead of starting again.
3. **Commit the brief.** Every commit ailoop makes holds only the project
   folder, and files whose names look like secrets (`.env`, `*.pem`) are
   offered a place in `.gitignore` first.
4. **Design the judge**: the harness stage, a Claude Code session (on Fable at
   xhigh, or your ceiling if that is lower) that builds the gate, the spec and
   the plans. You answer it there and `/exit`
   when it has finished. If the gate drives a web browser, ailoop first offers
   to install Playwright and Chromium into the venv (on Linux, plus Chromium's
   system libraries through `sudo`, which asks for your password).
5. **Check the judge**: the failure-mode matrix, the routing and the doctor,
   then the live-fire test in a plain Claude Code session.
6. **Commit the judge.**
7. **Build**: tests, build and review, unattended, once you say yes to the
   budget. Then commit the result.

It stops at every checkpoint, and asks before anything that changes git or
spends money. Run it again at any point: it works out where the project is
and carries on. When its input has run out (a script, a closed pipe) it takes
the safe answer to every question and starts nothing that costs money. Each stage is still the kit's own driver, exactly as
[SETUP-GUIDE.md](https://github.com/selphaware/ailoop-engineering/blob/main/SETUP-GUIDE.md)
describes, and you can run any step by hand (see Commands).

macOS and Linux are the same, with `source <venv>/bin/activate` and forward
slashes.

## Commands

| Command | What it does |
|---|---|
| `ailoop start [DIR]` | The whole loop, one checkpoint at a time (above). `--model` and `--effort` choose the interview's model and the ceiling without the menus. `--verbose` shows what Claude Code is doing during the interview: each file it reads or writes, each command it runs, and anything the guard refuses. |
| `claude` | Claude Code itself: the copy bundled with ailoop, run unchanged with your arguments. With the venv active, it is the Claude Code the loop uses. |
| `ailoop init [DIR]` | Installs or upgrades the kit in a project, pins the current interpreter into the hooks, and points the driver at the bundled Claude Code. Safe to re-run. `--claude system` uses a Claude Code you installed separately (found on PATH) instead. |
| `ailoop new [DIR]` | Just the interview that writes `BOOTSTRAP.md`, held in the terminal: you choose the model (Fable recommended) and the effort (xhigh by default), answer, and Claude Code writes the file. `--chat` holds it inside a Claude Code session instead, `--template` copies the blank template, `--kind ml` is for modelling tools, `--model` / `--effort` skip the menus, and `--verbose` shows each action Claude Code takes. The model and effort also set the ceiling, as in `ailoop start`. |
| `ailoop ceiling [DIR]` | Shows the ceiling and each stage's model and effort. `--model` / `--effort` change it. It fails if a stage in `loop/loop.json` has been edited above the ceiling, or if Claude Code's own limits are missing. |
| `ailoop key set\|status\|clear [DIR]` | Stores your API key in the operating system's password store and points this project's Claude Code at it. `status` shows which credential Claude Code will use here. |
| `ailoop doctor [DIR]` | Checks the installation, the Claude Code version, the credential and the ceiling, then runs the kit's own `doctor`. `--live` adds one tiny real call. |

## The ceiling

The model and effort you choose for the brief are the most the project will
use. Each stage has its own model and effort in `loop/loop.json`, the one place
the driver reads them from; ailoop lowers every stage above your ceiling to it
and leaves the rest alone, so easy work still goes to cheaper models:

| Stage | Kit default | Opus, xhigh | Sonnet, medium |
|---|---|---|---|
| harness (designs the judge) | fable, xhigh | opus, xhigh | sonnet, medium |
| tests | opus, high | opus, high | sonnet, medium |
| review | fable, high | opus, high | sonnet, medium |
| diagnose (a task failed on every tier) | fable, high | opus, high | sonnet, medium |
| build tier `complex` | opus, high | opus, high | sonnet, medium |
| build tier `routine` | sonnet, medium | sonnet, medium | sonnet, medium |
| build tier `support` | haiku, medium | haiku, medium | haiku, medium |

Fable at xhigh, the recommended choice, changes nothing. ailoop records the
ceiling in the same file, as `_ailoop_ceiling`, and the step 3 commit includes
it. The kit's guard forbids every agent to write `loop/`, so no stage can
raise itself. Raising the ceiling later (`ailoop ceiling`) gives back the kit's
defaults up to the new ceiling; a value you set by hand is kept unless it is
above it. A model name ailoop can't place (a new alias, say) is treated as
above the ceiling.

`loop/loop.json` decides what each stage starts on. An agent can also start a
helper agent and name a model or an effort for it, which that file does not
reach. So ailoop gives the ceiling to Claude Code as well, in the project's
`.claude/settings.local.json` (not committed; the guard locks it), through two
of Claude Code's own settings:

- `availableModels`: the models at or below the ceiling. Claude Code applies
  it to `--model`, to helper agents (subagents), to skills and to the advisor.
- `maxEffortLevel`: the ceiling's effort. A request for more runs at the cap.

These also apply to your own Claude Code sessions in the project folder,
including the live-fire session in step 5. If you ask for a model above the
ceiling there, Claude Code says it "is restricted by your organization's
settings" and starts on one within the list: that message is about this file,
not your account. `ailoop ceiling` and `ailoop doctor`
report it if either is missing, and `ailoop start` puts them back. With a
cloud provider (Bedrock, Google Cloud, Foundry) the model list is left out,
because provider model ids don't match the family names; the effort cap still
applies. During the interview ailoop also reads which models Claude Code
reports having used, and says so if one is above the ceiling or is not the one
it asked for.

Run `ailoop` from the project's own virtual environment. `init` pins
whichever Python runs it, and refuses the Microsoft Store stub and pipx.

## Signing in

| | Claude plan | API key |
|---|---|---|
| How | `claude`, then `/login`, once per machine | `ailoop key set` |
| Cost | Inside your plan | Pay per use from Console credit |
| Limit | Your plan's usage limits | A workspace spend limit you set |
| Best for | Trying ailoop; small builds | Long unattended builds |

**With your Claude plan.** With the venv active, run `claude`, type
`/login`, choose your Claude account, approve in the browser, then `/exit`.
That is Claude Code's own sign-in: Anthropic's flow, kept by Claude Code.
ailoop never sees or stores it, and has no login of its own. Plan usage
limits assume ordinary, individual use, so a long unattended build can reach
them part-way and stop. On WSL, sign in inside WSL even if Claude Code is
signed in on Windows: they are separate.

**With an API key.** `ailoop key set` asks for the key without showing it, saves it in Windows
Credential Manager, the macOS Keychain or the Linux Secret Service, and adds
one line to the project's `.claude/settings.local.json`:

```json
{ "apiKeyHelper": "\"A:/envs/myproject/Scripts/python.exe\" -m ailoop.keyhelper" }
```

Claude Code runs that command when it needs the key. The file is gitignored
by the kit, and the kit's guard stops agents editing it or running the
helper. The key is never written to a project file, an environment variable
or a log.

Things worth knowing:

- **Use a key from its own workspace, with a spend limit.** In the Claude
  Console, create a workspace for ailoop, set a monthly spend limit on it,
  and create the key there. That limit is the one hard cap: the driver's
  budgets are Claude Code's own estimates.
- **A key wins over a plan.** Claude Code uses a cloud provider first, then
  `ANTHROPIC_API_KEY`, then the stored key, and your plan sign-in last.
  `ailoop key status` says which one is in use.
- **No password store?** WSL and servers often have none, so
  `ailoop key set` stops. Sign in with your plan instead, or set the key for
  one terminal session: `read -rs ANTHROPIC_API_KEY && export ANTHROPIC_API_KEY`.
- **`ANTHROPIC_API_KEY` still works**, but every program can read it, the
  agents included, and typing it on a PowerShell command line saves it in
  PowerShell's history.
- **Agents run as you.** On your own machine nothing fully hides a key from
  them. The helper keeps it out of plain sight; the spend limit bounds the
  damage.
- **Cloud providers need no key.** For Amazon Bedrock set
  `CLAUDE_CODE_USE_BEDROCK=1` and `AWS_REGION`, with AWS credentials or an
  IAM role. Use full Bedrock model ids in `loop/loop.json` in place of the
  aliases, and leave `advisor` unset (it is Anthropic API only).

Never put a key in `loop/loop.json`, `.claude/settings.json` or a `.env` file
in the project: the first two are committed, and agents can read anything in
the project folder.

## What ailoop adds to a project

Everything the kit's installer writes (see the kit's
[README](https://github.com/selphaware/ailoop-engineering/blob/main/kit/README.md)),
plus:

| Path | Why |
|---|---|
| `loop/briefs/` | The briefs, the interview instructions and the guides, for `ailoop new` and for the agents to read |
| `loop/loop.json` `claude_cmd` | The bundled Claude Code's path, so the driver uses it |
| `loop/loop.json` `_ailoop_ceiling`, and stages lowered to it | The ceiling you chose in step 2 |
| `.claude/settings.local.json` `availableModels`, `maxEffortLevel` | The same ceiling, held by Claude Code itself (see The ceiling) |
| `loop/state/ailoop.json` | ailoop's notes: which checks you have done, and the interview's session so it can be carried on. Not committed |
| `loop/KIT_VERSION` | Which ailoop and which kit commit the project was set up with |
| `.claude/settings.local.json` | The key helper, after `ailoop key set` |

All of these sit under paths the kit already locks against agents.

## What is tested, and what is not yet

The tests here run the installed package against throwaway projects: install,
re-install, the guard, the interview, the ceiling, key storage and the helper,
credential reporting and doctor. Several run `ailoop start` with real git and
the kit's real driver, with the kit's scripted stand-in playing Claude Code at
every stage: from an empty folder to a reviewed build, an interview stopped and
carried on, a folder inside another repository, a project whose virtual
environment has gone. One drives the prompts through a real pseudo-terminal.
CI also runs the kit's own suite against the shipped copy, on Windows, macOS
and Linux.

The suite also runs the real, bundled Claude Code, with no sign-in and no way
to make a model call, on all three systems. It checks that Claude Code still
takes every flag the loop passes, answers in the shape ailoop reads, reports a
session it no longer has in a way ailoop handles, and holds the model ceiling:
asked for a model above it, the real Claude Code starts on one within it.

Checked on a real machine (WSL, Python 3.12, signed in with a Claude plan):
the bundled Claude Code runs unattended (`ailoop doctor --live` passes) and
interactively; `ailoop start` steps 1 to 3 with the real Claude Code, through
to a written and committed brief; and the Playwright and Chromium install in
step 4.

Not yet proven, so check these on your machine before you rely on them:

1. Steps 4 to 7 of `ailoop start` with the real Claude Code: the harness
   session, the live-fire test and the build. These need model calls, which
   the tests here never make.
2. The effort cap (`maxEffortLevel`). Claude Code accepts the setting, but it
   reports no effort level without a model call, so only the model list is
   confirmed.
3. Carrying on a stopped interview with the real Claude Code. It uses the same
   `--resume` every answer already goes through.
4. An API key through `apiKeyHelper` inside Claude Code: run
   `ailoop doctor --live` once after `ailoop key set`.
5. Keeping a pasted answer whole in a Windows console. The check is tested on
   Linux and macOS terminals only; where it can't tell, an empty line sends
   the answer, as before.

## Versions

Each ailoop release ships one commit of ailoop-engineering, recorded in
`src/ailoop/_kitref.py` and in each project's `loop/KIT_VERSION`. Changes to
the kit are made in ailoop-engineering first; see [RELEASING.md](RELEASING.md).

## Installing before a PyPI release

Straight from GitHub (needs git, and access to the repository while it is
private):

```bash
pip install "ailoop @ git+https://github.com/selphaware/ailoop"
```

pip fetches the kit submodule and builds the wheel itself.

## Development

```bash
git clone --recurse-submodules https://github.com/selphaware/ailoop
cd ailoop
python -m pip install build
python -m build
python -m pip install dist/*.whl
python -m pytest tests -q
python -m pytest vendor/ailoop-engineering/kit/tests -q
```

## Licence

MIT, for both this package and the kit it ships.
