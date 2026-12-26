# Security

## What agentdock enforces vs. what it does not

agentdock decides what an agent is told and what its hooks refuse. It is **not a sandbox**: a program that
runs with your permissions can read and write whatever you can. If data must never meet, use a separate OS
user, a separate machine or an OS sandbox. Within that limit:

- **`inherit: "none"`** — agentdock emits zero ancestor content and zero ancestor metadata.
- **`isolated: true`** — agentdock refuses parent linkage, inheritance, and cross-dock attach in both directions.
- **Dual consent** — a committed manifest can only ask for its parent's rules. They are delivered once this machine agreed in its own registry (`dock link --inherit rules`).
- **`allowed_hosts`** — the dock cannot be linked, run or attached on any other host, and neither gives nor receives rules or skills there. An unreadable manifest or a malformed list closes the dock. The host name is an ordinary setting (`AGENTDOCK_HOSTNAME`), so this prevents accidents, not an attacker on the machine.
- **`exclusive_writes`** — write tools may not cross the dock's border while the dispatcher is installed. Shell commands are not interpreted.
- **Cross-dock attach (`dock attach` / `--with`)** — requires explicit local opt-in (`attach: "read"` or `attach: "full"` in `registry.json`). `read` mode is advisory read-only context; `full` mode intentionally enables seamless in-session read/write across trusted docks (and passes `--add-dir` on supported harnesses when launched with `--with`). Neither mode replaces OS-level sandboxing.
- **Local consent for everything executable** — `launch`, `context_cmd`, `hook_provider` and `time_sink` exist only in the machine-local registry (`dock link`), never in a repo, and are reset when an id is relinked to a different checkout.
- **Hook routing** — the dispatcher sends an event only to the root dock or to a dock that is attached in this session and still consented in the registry. A path inside an unattached or `isolated` dock is handled by the root and never reaches that dock's provider. A provider can only add restrictions (`deny`/`ask`) or context; its `allow` never approves a call on the user's behalf, and its failure fails open.
- **Registered checkouts only** — sessions and hooks treat a directory as a dock only if its path is in the local registry; a manifest that merely claims a registered id gets none of that dock's consent, providers, sinks or ledger.
- **Off switches** — `AGENTDOCK_DISABLE=1` turns `dock context`, `attach`, `sync` and `hook` into silent no-ops (shared hosts, autonomous workers); `AGENTDOCK_TIME_DISABLED=1` stops all time recording.

## Threat boundaries

- Never put credentials, API tokens, or launch commands in committed `agentdock.json` files.
- Never allow `docks/` or `.agentdock/` to be tracked in Git.
- Symlinked `INHERIT.md`, `agentdock.json`, `.agentdock/`, or config files are rejected before read/write.
- All symlink ownership metadata lives in the machine-local registry (`0600` on POSIX), never inside repository folders.
- `.agentdock/inherited.md` carries a parent's rules into a child checkout: `dock sync` writes it `0600` inside a `0700` directory and refuses symlinks; `dock check` fails if `.agentdock/` is tracked by git or is a symlink and warns if it is not ignored or is group/world accessible.
- Session state, time ledgers and composed MCP configs live under the private state directory (`0700`/`0600`), outside every repository.
- Time events contain ids, a scope and at most a dock-relative path. Prompt text, commands, tool input and file content are never recorded or passed to a `time_sink`. A `hook_provider` does receive the harness payload (including the prompt) for the dock it is consented for; consent to a provider only for docks you trust with that.
- Generated stub skills are ignored through the local `.git/info/exclude`; agentdock never edits a committed `.gitignore` after `dock init`.
- `dock mcp list` shows server names and kind only. A composed MCP config repeats what the source `.mcp.json` declares (including any `env` values) in a `0600` file; `--with-mcp` only reads docks with `attach: full`.

## Reporting a vulnerability

Report security issues privately through the repository's private vulnerability reporting (Security → Report a vulnerability), with reproduction steps and affected OS/agent versions. Please do not open a public issue for an unfixed vulnerability.
