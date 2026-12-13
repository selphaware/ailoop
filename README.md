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
# 1. A project folder under git, and a virtual environment for it
cd D:\sandbox\myproject
python -m venv A:\envs\myproject
A:\envs\myproject\Scripts\Activate.ps1
python -m pip install ailoop          # add ailoop[browser] if the gate drives a browser

# 2. Install the kit, sign in, write the brief
ailoop init .
claude                                # once per machine: type /login, sign in, then /exit
                                      #   (or, with an API key: ailoop key set)
ailoop new                            # an interview that ends by writing BOOTSTRAP.md

# 3. Commit, check, then run the loop
git add -A; git commit -m "Add loop kit and bootstrap"
ailoop doctor --live                  # once per machine: one tiny real call
python loop\run_loop.py harness       # interactive: you and the strongest model design the gate
python loop\run_loop.py go            # unattended: tests -> build -> review
```

From step 3 on, everything is the kit's own driver, exactly as
[SETUP-GUIDE.md](https://github.com/selphaware/ailoop-engineering/blob/main/SETUP-GUIDE.md)
describes: review the harness, run the live-fire test, commit, then let the
build run. The driver stops for you when a task fails on every tier and at
the final review.

macOS and Linux are the same, with `source <venv>/bin/activate` and forward
slashes.

## Commands

| Command | What it does |
|---|---|
| `claude` | Claude Code itself: the copy bundled with ailoop, run unchanged with your arguments. With the venv active, it is the Claude Code the loop uses. |
| `ailoop init [DIR]` | Installs or upgrades the kit in a project, pins the current interpreter into the hooks, and points the driver at the bundled Claude Code. Safe to re-run. `--claude system` uses a Claude Code you installed separately (found on PATH) instead. |
| `ailoop new [DIR]` | Starts an interview with Claude Code, on Opus at high effort, that ends by writing `BOOTSTRAP.md`. `--model` and `--effort` change that; the loop's own stages keep the routing in `loop/loop.json`. `--kind ml` for modelling tools, `--template` to copy the blank template instead. |
| `ailoop key set\|status\|clear [DIR]` | Stores your API key in the operating system's password store and points this project's Claude Code at it. `status` shows which credential Claude Code will use here. |
| `ailoop doctor [DIR]` | Checks the installation, the Claude Code version and the credential, then runs the kit's own `doctor`. `--live` adds one tiny real call. |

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
| `loop/KIT_VERSION` | Which ailoop and which kit commit the project was set up with |
| `.claude/settings.local.json` | The key helper, after `ailoop key set` |

All of these sit under paths the kit already locks against agents.

## What is tested, and what is not yet

The tests here run the installed package against throwaway projects: install,
re-install, the guard, the interview launch, key storage and the helper,
credential reporting and doctor. They use a stand-in for `claude`. CI also
runs the kit's own suite against the shipped copy.

Checked on a real machine (WSL, Python 3.12, signed in with a Claude plan):
the bundled Claude Code runs unattended (`ailoop doctor --live` passes) and
interactively (`ailoop new` opens the interview).

Not yet proven, so check these on your machine before you rely on them:

1. An API key through `apiKeyHelper` inside Claude Code: run
   `ailoop doctor --live` once after `ailoop key set`.
2. The live-fire test in the setup guide, as always.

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
