# Changelog

## 0.6.0 — 2026-12-26

- `dock run --cwd PATH`: start the agent in another directory, for example a git worktree, with everything the dock gives it. Refused inside another registered dock that is not attached.

## 0.5.0 — 2026-12-26

The first public release.

**You may have to act:** a dock now receives its parent's rules only after this machine agreed. Before, a
manifest with `"inherit": "rules"` was enough. `dock check --all` names the docks concerned; repeat their
`dock link <id> <path>` with `--inherit rules`.

Borders
- `allowed_hosts` now also covers inheritance, `dock sync` and stub skills, for the dock itself and for the parents it inherits from. Before, `dock context` and `dock sync` still delivered rules on an excluded host.
- A missing or unreadable `agentdock.json` closes the dock for `link`, `run`, `attach` and the dispatcher. Before, a broken manifest lost its `allowed_hosts`.
- `dock init --force` keeps every field you do not name. Before, it dropped `isolated`, `allowed_hosts`, `exclusive_writes` and `start`.
- `allowed_hosts` with one malformed entry allows no host; `exclusive_writes` checks every file of a patch, not the first 64.
- Taking `attach: full` back ends the focus of running sessions; it does not return with the consent. A session whose own dock is excluded here can no longer switch, attach or feed that dock's time sink.
- An `isolated` dock cannot become a parent, and relinking a dock that has become isolated drops its parent and attach consent.
- Withdrawing consent with `dock link` (unlink, isolate, less attach or inheritance) takes back inherited rules and stub skills at once, in grandchildren too. The withdrawal is saved first; if a file cannot be cleaned up, the command says so and exits 1.
- `inherited.md` is only replaced or removed if agentdock wrote it. Skills behind a linked folder are not exposed. Windows junctions count as links on every supported Python.

For programs that start agents
- `dock tree --json`: every dock with what is in force and, if it cannot be used, why.
- `dock run --unattended`: no time is recorded and hook providers get `"attended": false`.
- `dock run --exec PATH`: the program to start, separate from the kind of agent.
- `dock run` refuses what cannot take effect instead of starting without it: `--with-mcp` for an agent that does not support it, `--exec` for a dock with its own launch command.

Everyday use
- `dock init` creates a starter `AGENTS.md` and a `CLAUDE.md` that points at it, if the dock has no instructions yet.
- `dock --version`, `dock run --help`, and `run` in `dock --help`.
- `dock tree`, `check` and `attach` say what is wrong in fewer lines and name only files that exist.
- Windows: the `docks/` view falls back to junctions where symlinks need a privilege.
- `dock adapters install aider` extends an existing configuration or says what to add; before, it only wrote a comment.
- Manifest `start` (`now`, `git`, `threads`): opt-in start block in `dock context` with time, host, git problems, open threads (stale mark) and `due` dates. Default off; docks without it print exactly what they did before.
- `AGENTDOCK_NO_CONTEXT=1`: `dock attach` and `dock use` skip the live `context_cmd`, so launchers that discard the attach block start without waiting for it.
- Codex now receives a provider's `PreToolUse` context as `hookSpecificOutput.additionalContext`, as Claude Code does (knowledge injected before a shell command was dropped).

Inside
- The command line module is split by job, the tests by area, and CI runs both on Linux, macOS and Windows.

## 0.4.0 — 2026-12-13

Host-bound docks
- Manifest `allowed_hosts` (host name patterns): `dock link`, `attach`, `use`, `run` and the hook dispatcher refuse the dock on any other machine, fail-closed for malformed or empty lists; `dock check` reports it. `AGENTDOCK_HOSTNAME` overrides the detected name.
- Manifest `exclusive_writes`: write tools are denied when they target another registered dock while this dock has focus, or this dock while it lacks focus. Shell commands are not interpreted.
- SPEC section 4 describes two shapes for employer machines: standalone `isolated` docks and host-bound children of the personal root.

Sessions
- `dock use <id>` prints the full attach block (rules, skills, MCP list, live `context_cmd`) the first time a `full` dock enters a session; before, only `dock attach` did.

Limits
- Per-dock `hook_timeout` (max 120 s) and `context_bytes` (max 16384) in the registry (`dock link --hook-timeout N --context-bytes N`, `0` resets) apply to the hook provider and the context command.

## 0.3.0 — 2026-12-13

Security hardening
- `dock sync` never writes `.agentdock/inherited.md` through a symlink (file or directory) and keeps `.agentdock/` at `0700` and the file at `0600` on POSIX.
- `dock check` verifies `.agentdock/`: real directory, ignored, not tracked by git, not group/world accessible.
- `AGENTDOCK_DISABLE=1` kill-switch: `dock context`, `attach`, `sync` and `hook` exit 0 without output or writes.
- An `isolated` root dock refuses in-session `dock attach` / `dock use`, not only `dock run --with`.

Sessions and focus
- Machine-local per-session state (`<state>/sessions/<session_id>.json`, `0600`, pruned after 7 days) with `dock use <id> [--scope P]`, `dock status [--json]` and `dock detach <id>`. `dock attach` records the attachment; `dock run` generates `AGENTDOCK_SESSION_ID`.

Time tracking
- `agentdock.time.v1` JSONL events in `<state>/timelog/<dock>/<YYYY-MM>.jsonl`, 5-minute throttle, optional per-dock `time_sink` command (`dock link --time-sink`), `AGENTDOCK_TIME_DISABLED=1`.
- `dock time scope|add|report`: 15-minute gap / 5-minute pad sessionization on one cross-dock timeline with hard boundaries on dock and scope switches.

Hook dispatcher
- `dock hook --harness claude|codex|agy --event <Event>`: routes tool events by target path and prompt/stop events by focus, records the base time event, runs the owning dock's locally consented `hook_provider` (`dock link --hook-provider`) and translates its `{decision, reason, context}` answer to each harness's native format. Deny wins; provider failures fail open; unattached and isolated docks are never routed to.
- `dock init --hooks` and `dock adapters install <names> --hooks` install the dispatcher; `dock check` verifies Codex SHA-256 trust for every hook event and reads the trust state without `tomllib` on Python 3.9/3.10.

Skills and MCP
- `dock link --expose-skills all|none|a,b` plus `dock sync` generate namespaced stub skills (`<dock>-<skill>`) in the parent dock, tracked in the registry (`managed_skills`) and ignored through the local `.git/info/exclude`; user-owned skills are never overwritten and revoked stubs are removed.
- `dock mcp list <id>`, MCP servers in the `dock attach` block, and `dock run --with <id> --with-mcp` (Claude Code `--mcp-config`, Codex `-c mcp_servers…`) with dock-relative paths rewritten.

Other
- Quoted commands in `dock link --launch/--context-cmd/--hook-provider/--time-sink` now work on Windows.
- Fixed Python 3.9 compatibility of file writes (`Path.write_text(newline=…)` needs 3.10).
- New lean entry point so no-op hook calls exit before the CLI is imported.
- Added `schemas/session.schema.json` and `schemas/time-event.schema.json`.
- Added `SPEC.md` section 0 (Principles): agent- and user-agnostic, lean and clean context, docks stack outward from personal, changes must fit every agent and linked dock.

## 0.2.0 — 2026-12-13

- Packaged stdlib CLI under `src/agentdock_cli/` with `pyproject.toml` (`dock` and `agentdock` console scripts, Python 3.9+, zero dependencies) while keeping `bin/dock` as a direct executable shim.
- Added `dock doctor`, `dock adapters list|install` (`claude`, `codex`, `agy`, `opencode`, `cursor`, `windsurf`, `aider`), `dock view rebuild --mode auto|symlink|none`, `dock sync`, `dock attach` (`read` and seamless `full` modes with optional `context_cmd`), and `dock run`.
- Added Antigravity (`agy`) native `SessionStart` hook support (`injectSteps` JSON in `.agents/hooks.json`) and Codex `commandWindows` support.
- Moved managed symlink ownership tracking into the machine-local registry (`managed_links`) and enforced symlink-component write guards.
- Added dual-consent inheritance (`--inherit` registry cap), `isolated: true` enforcement across traversal and attach, exact Codex SHA-256 trust hash checking, JSON Schemas (`schemas/`), `COMPATIBILITY.md`, `LICENSE`, `SECURITY.md`, and `CONTRIBUTING.md`.

## 0.1.0 — 2026-12-04

- Initial specification (`SPEC.md`) and empirical harness loading research (`research/`).
