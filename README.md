<p align="center">
  <img src="assets/banner.svg" alt="agentdock: one agent, many workspaces, clear borders. An agent moves from the personal dock to the work dock; the client dock stays closed." width="100%">
</p>

<p align="center">
  <a href="https://github.com/TueJon/agentdock/actions/workflows/ci.yml"><img src="https://github.com/TueJon/agentdock/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.9%2B-3776ab" alt="Python 3.9 or newer">
  <img src="https://img.shields.io/badge/dependencies-0-2ea44f" alt="No dependencies">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-lightgrey" alt="MIT license"></a>
</p>

Your coding agent knows what the folder it starts in tells it. But you have more than one folder: your own
notes and habits, your team's rules and skills, a client under NDA. Put it all in one place and it mixes.
Keep it apart and you explain yourself from scratch every time.

**agentdock** gives each of these worlds its own workspace, a *dock*, and lets one agent session move
between them. A dock is an ordinary git repo with instructions, knowledge and skills. You decide, per
machine, which docks may see each other. Everything else stays shut.

It works with Claude Code, Codex, Antigravity, opencode, Cursor, Windsurf and Aider. There is no server, no
account and nothing to migrate: a small command line tool and a few text files.

## See it

```console
$ dock
personal           ~/personal-dock  inherit=none  (My rules, my notes)
├── client         ~/client-dock  inherit=none  (Client under NDA)
└── work           ~/work-dock  inherit=rules  attach=full  (Acme engineering)
```

You start your agent in `personal` and ask for something at work. The agent switches by itself:

```console
$ dock use work
agentdock: focus work (scope work, default)
agentdock attach (full read/write): work — Acme engineering
  path:   ~/work-dock
  skills: deploy (~/work-dock/.agents/skills)
  focus:  This session now works in work. Back: dock use personal.
  next:   Read ~/work-dock/AGENTS.md and follow it while work has focus.
          Keep each dock's content in that dock.
```

And the client's dock, which you never opened to other sessions, stays closed:

```console
$ dock use client
agentdock: dock 'client' is not attachable (run: dock link client ~/client-dock --attach read|full).
```

## Quick start

You need Python 3.9 or newer, and [uv](https://docs.astral.sh/uv/) or [pipx](https://pipx.pypa.io).

```sh
uv tool install git+https://github.com/TueJon/agentdock     # or: pipx install git+https://…
```

Make two docks. `init` writes a manifest, starter instructions and the hooks for your agents; in a repo you
already have it adds what is missing and leaves the rest alone.

```sh
mkdir -p ~/personal-dock ~/work-dock
git init ~/personal-dock && dock init --id personal --dir ~/personal-dock
git init ~/work-dock     && dock init --id work --inherit rules --dir ~/work-dock

echo "- Answer in short, plain sentences." > ~/personal-dock/INHERIT.md
```

Tell this machine how they belong together:

```sh
dock link personal ~/personal-dock
dock link work ~/work-dock --parent personal --inherit rules --attach full
```

Start:

```sh
dock run personal                    # your agent, in your personal dock (default: claude)
dock run work --agent codex          # or straight at work, with your personal rules on board
```

Tell your agent about `dock use work` in `~/personal-dock/AGENTS.md`, and it finds its own way.
`dock doctor` checks the setup and says what is missing. The [guide](docs/guide.md) covers existing repos,
second machines, company laptops and agents without hooks.

## What you get

| | |
|---|---|
| **Rules that travel** | One short `INHERIT.md` in the parent reaches every child that asked for it *and* that you allowed. Written once, no copies. |
| **One session, several docks** | `dock use` moves the focus and hands the agent the other dock's rules, skills, tools and live context at that moment, not before. |
| **Skills without copies** | A child's skills show up in the parent as eight-line stubs that point to the original. |
| **Hooks that follow the work** | One dispatcher per event finds the dock that owns the file being touched and asks only that dock's guard. |
| **Borders** | `isolated` docks share nothing. `allowed_hosts` binds a dock to certain machines. `exclusive_writes` stops write tools from crossing over. |
| **MCP servers on demand** | `dock run personal --with work --with-mcp` starts Claude Code or Codex with the servers of both. |
| **A start that is up to date** | If you like: open threads, due dates and forgotten commits, in at most 1 KB at session start. |
| **Time per project** | A local log of when you worked where. No prompts, no file contents, off with one variable. |

You can use the first row and ignore the others. Whatever you do not turn on costs no context.

## How it works

Three kinds of files, each with one job:

- **`agentdock.json`** is committed in every dock. It says what the dock *is* and what it asks for. It never
  contains a path, a command or a secret.
- **The registry** (`~/.config/agentdock/registry.json`) stays on your machine. It says what a dock *may do
  here*: its parent, who may attach it, which commands it may run. A repo you clone cannot grant itself
  anything.
- **Session state** says which docks a running session has open and which one has the focus. It is
  cleaned up after a week.

Agents already read `AGENTS.md`. agentdock adds the rest through their own hooks, or through a generated file
where an agent has none. Why not simply nest folders? Because agents disagree about what applies in a nested
folder: some read every parent, some stop at the git root. We [measured it](research/harness-loading/README.md).

## Agents

| Agent | Instructions | Inherited rules | Hook dispatcher | MCP from other docks |
|---|:---:|:---:|:---:|:---:|
| Claude Code | ✓ | hook | ✓ | ✓ |
| Codex | ✓ | hook | ✓ | ✓ |
| Antigravity | ✓ | hook | ✓ | – |
| opencode | ✓ | file | – | – |
| Cursor, Windsurf, Aider | ✓ | file | – | – |

What has been measured, and what follows the documentation but still waits for someone to try it, is in
[COMPATIBILITY.md](COMPATIBILITY.md). Linux, macOS and Windows are tested on every change.

## What it is not

**Not a sandbox.** agentdock controls what an agent is told and what its hooks refuse. A program with your
permissions can still read your files. If data must never meet, use another OS user or another machine;
[SECURITY.md](SECURITY.md) draws the line exactly.

It is not a memory system, a prompt manager or a way to run agents in parallel either. For handing tasks to
agents that work while you do something else, there is [tjorch](https://github.com/TueJon/tjorch), which
starts every task in a dock. Each works without the other.

## Learn more

- [Guide](docs/guide.md): from an existing repo to a company laptop, step by step
- [Specification](SPEC.md): every file, field and command, and the interface for other programs
- [Compatibility](COMPATIBILITY.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)

agentdock is young. It is in daily use, and before 1.0 details may still change; the changelog says what you
have to do. If you try it with an agent we have not measured, please tell us what you see.

[MIT](LICENSE) © Jonas Tüchler
