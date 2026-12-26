# Compatibility

What works where, and how we know. **Measured** means somebody ran it and looked. **Documented** means it
follows the agent's published documentation and our tests cover our side of it, but nobody has confirmed it in
a live session yet. If you can, please open an issue with what you saw and the agent's version.

## Agents

Every dock keeps `AGENTS.md` and `.agents/skills/` as the one source. An adapter only points an agent at them.

| Agent | Reads the dock through | Inherited rules arrive through | State |
|---|---|---|---|
| Claude Code | `CLAUDE.md` (`@AGENTS.md`), `.claude/skills/` | SessionStart hook, `.claude/settings.json` | Measured |
| Codex CLI | `AGENTS.md`, `.agents/skills/` | SessionStart hook, `.codex/hooks.json`, trusted once per hook | Measured |
| Antigravity (`agy`) | `AGENTS.md`, `GEMINI.md`, `.agents/skills/` | SessionStart hook, `.agents/hooks.json` | Measured |
| opencode | `AGENTS.md`, `.agents/skills/` | `.agentdock/inherited.md` through `instructions` in `opencode.json` | Loading measured, include documented |
| Cursor | `AGENTS.md` | the same file through `.cursor/rules/agentdock.mdc` | Documented |
| Windsurf | `AGENTS.md` | the same file through `.windsurf/rules/agentdock.md` | Documented |
| Aider | `read:` in `.aider.conf.yml` | the same file through `read:` | Documented |
| Anything else that runs shell commands | its own way | a line in `AGENTS.md`: "If no agentdock context was injected, run `dock context`" | Up to you |

`dock use`, `dock status`, `dock time` and `dock mcp list` are plain commands and work in every agent that can
run one. The generated file is written by `dock sync` and has to be refreshed by it.

### Hook dispatcher

| | Claude Code | Codex CLI | Antigravity |
|---|---|---|---|
| Prompt event | `UserPromptSubmit` | `UserPromptSubmit` | `PreInvocation`, first call of a turn only |
| Tool events | `PreToolUse`, `PostToolUse` | the same, reads `apply_patch` headers | the same |
| A provider says `ask` | the agent asks you | refused: Codex hooks cannot ask | the agent asks you |
| Session id | `session_id` | `session_id` | `conversationId` |
| MCP servers from other docks | `--mcp-config` | `-c mcp_servers.<name>=…` | not supported |

Prompt, tool and stop events are covered by tests against each agent's documented format. Not every single
event has been seen in a live run of every agent.

## Operating systems

The test suite runs on Linux, macOS and Windows with Python 3.9 and 3.14 on every change. agentdock uses the
standard library only.

| | Linux, macOS | Windows |
|---|---|---|
| Registry | `$XDG_CONFIG_HOME/agentdock` or `~/.config/agentdock` | `%LOCALAPPDATA%\agentdock` |
| Sessions, time log | `$XDG_STATE_HOME/agentdock` or `~/.local/state/agentdock` | `%LOCALAPPDATA%\agentdock` |
| Private files | mode `0600`, directories `0700` | the access rules of your profile |
| `docks/` view | symlinks | symlinks, or junctions without the privilege for them |
| `dock run` | replaces itself with the agent | starts the agent and waits |
| Session without an id | falls back to the terminal, then the start directory | falls back to the start directory |

- **WSL2** counts as Linux. Keep one registry per environment and the docks on the Linux file system.
- **Case-insensitive file systems:** two spellings of one path are recognized as the same dock.
- **Not tested live:** starting an agent through `dock run` on Windows; the tests cover the command it builds.
