# Guide

The [README](../README.md) gets two docks running. This page is for what comes next. Every section stands
alone. After any change, `dock check --all` tells you what is missing.

- [Turn an existing repo into a dock](#turn-an-existing-repo-into-a-dock)
- [Pass rules down](#pass-rules-down)
- [Let one session work in several docks](#let-one-session-work-in-several-docks)
- [Share skills](#share-skills)
- [Set up a second machine](#set-up-a-second-machine)
- [Keep work and private apart](#keep-work-and-private-apart)
- [Agents without hooks](#agents-without-hooks)
- [Guard a dock with a hook provider](#guard-a-dock-with-a-hook-provider)
- [Start with open threads and due dates](#start-with-open-threads-and-due-dates)
- [Agents that run unattended](#agents-that-run-unattended)
- [Remove agentdock](#remove-agentdock)

## Turn an existing repo into a dock

```sh
cd ~/notes
dock init --id notes
git diff && git status        # see exactly what was added
dock link notes ~/notes
```

`init` adds `agentdock.json`, two lines in `.gitignore`, and one SessionStart hook each for Claude Code
(`.claude/settings.json`), Codex (`.codex/hooks.json`) and Antigravity (`.agents/hooks.json`). Existing
instructions and hooks stay as they are. If your index or your open work lies somewhere unusual, say so in
the manifest:

```json
{ "agentdock": "0.1", "id": "notes", "title": "Notes", "inherit": "none",
  "paths": { "index": "wiki/START.md", "open": "todo" } }
```

Codex runs a new hook only after you have trusted it once. Start `codex` in the dock and confirm;
`dock check` shows what is still untrusted.

Docks must lie side by side, not inside each other: `~/notes` and `~/work-dock`, not `~/notes/work-dock`.

## Pass rules down

Write what should hold everywhere into `INHERIT.md` of the parent, in at most 1.5 KB. Then both sides agree:
the child asks in its manifest, and you allow it on this machine.

```sh
dock init --force --inherit rules --dir ~/work-dock                # the dock asks
dock link work ~/work-dock --parent personal --inherit rules       # you agree
dock context --cwd ~/work-dock                                     # what an agent will see
```

The rules are advice to the agent. Something that *must* hold in a dock belongs in that dock's own `AGENTS.md`,
so that it also reaches colleagues and agents that never heard of agentdock.

## Let one session work in several docks

```sh
dock link work ~/work-dock --attach full       # full: work in it. read: look things up. none: closed
```

In the session, you or the agent type `dock use work`, and later `dock use personal`. `dock status` shows
where you are. To have a dock open from the start: `dock run personal --with work`.

If your team's dock has a script that prints today's state, show its output on entry:

```sh
dock link work ~/work-dock --context-cmd "bin/today"
```

An attached dock stays in the conversation. If something must not end up in the same transcript, start a
session of its own: `dock run client`.

## Share skills

```sh
dock link work ~/work-dock --attach full --expose-skills deploy,review     # or: all
dock sync --all
```

Your personal dock now has the skills `work-deploy` and `work-review`. Each is a stub of eight lines that
switches to `work` and opens the original there. Stubs are kept out of git through `.git/info/exclude`. Run
`dock sync --all` again when skills come or go; `--expose-skills none` takes them back.

## Set up a second machine

A repo carries no permissions, so a clone does nothing until you link it there:

```sh
uv tool install git+https://github.com/TueJon/agentdock
git clone … ~/personal-dock && git clone … ~/work-dock
dock link personal ~/personal-dock
dock link work ~/work-dock --parent personal --inherit rules --attach full
dock doctor
```

Keep these lines as a script in your personal dock and the next machine takes a minute.

## Keep work and private apart

Three levels, from open to shut:

1. **A child of your own tree, on certain machines only.** The dock works on the company's laptops and refuses
   everywhere else, even if someone copies the registry. While it has focus, write tools stay inside it.

   ```json
   { "agentdock": "0.1", "id": "corp", "inherit": "none",
     "allowed_hosts": ["corp-lt-*", "buildbox"], "exclusive_writes": true }
   ```

2. **`"isolated": true`.** No parent, no inherited rules, nothing attached in either direction. Right for a
   dock you share with colleagues who have trees of their own.
3. **Another OS user or another machine.** The only real wall. The first two control what an agent is told and
   what its hooks refuse; they do not stop a program from reading your files. See [SECURITY.md](../SECURITY.md).

## Agents without hooks

opencode, Cursor, Windsurf and Aider read inherited rules from a generated file that is not committed:

```sh
dock adapters install opencode cursor --dir ~/work-dock
dock sync --all                   # writes .agentdock/inherited.md; repeat after changing INHERIT.md
```

For any other agent, one line in the dock's `AGENTS.md` does it: *"If no agentdock context was injected, run
`dock context`."*

## Guard a dock with a hook provider

A provider is a program of yours that is asked before a tool runs. It reads one JSON object and answers with
one. This one keeps agents away from generated files:

```python
#!/usr/bin/env python3
# ~/work-dock/bin/guard
import json, sys

call = json.load(sys.stdin)
if call["event"] == "PreToolUse" and any(p.startswith("generated/") for p in call["paths"]):
    print(json.dumps({"decision": "deny", "reason": "generated/ is built. Change the template in src/."}))
```

```sh
dock link work ~/work-dock --hook-provider "python3 bin/guard"
dock adapters install claude codex agy --hooks --dir ~/personal-dock    # where your sessions start
```

The provider is asked for every tool call that touches `work`, also from a session that started in
`personal`, as long as `work` is attached there. It can refuse, ask, or add context; it can never approve
something the agent would have asked you about. If it crashes or takes longer than 8 seconds, the call goes
through, so it is a guard rail and not a lock. All fields: [SPEC.md, section 12](../SPEC.md#12-hook-dispatcher).

## Start with open threads and due dates

```json
{ "agentdock": "0.1", "id": "personal", "start": ["now", "git", "threads"], "paths": { "open": "open" } }
```

Every session then begins with the time, forgotten commits, and the files in `open/`:

```markdown
---
title: Move the blog
status: active
updated: 2026-01-15
due: 2026-01-31 domain expires
---
## Next
```

Threads that nobody has touched for two weeks are marked as stale, so the agent checks before it believes them.

## Agents that run unattended

```sh
dock run personal --with work --with-mcp --unattended -- -p "Summarize what changed today"
```

Rules, attachments and tools are the same as for you. No time is recorded, and hook providers are told that
nobody can answer. On hosts where agentdock should stay completely silent, set `AGENTDOCK_DISABLE=1`.

Programs that start agents find the docks with `dock tree --json` and get exit code 2 with a reason when a
dock cannot be used. See [SPEC.md, section 9](../SPEC.md#for-other-programs).

## Remove agentdock

```sh
dock link work --unlink           # per dock: takes back its stubs and inherited rules
uv tool uninstall agentdock-cli
rm -r ~/.config/agentdock ~/.local/state/agentdock      # registry, sessions and the time log
```

What stays in the repos is `agentdock.json`, a few hook entries that run `dock …`, and your own text.
