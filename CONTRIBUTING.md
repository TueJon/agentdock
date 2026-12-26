# Contributing

Bug reports, measurements with an agent or system we have not tried, and small focused changes are welcome.
For anything larger, open an issue first, so that nobody builds something that does not fit.

## What a change is held to

- **The principles in [SPEC.md, section 0](SPEC.md#0-principles).** Above all: nothing may depend on one agent,
  one person or one machine, and whatever a user does not turn on costs no context.
- **Standard library only,** Python 3.9 or newer, on Linux, macOS and Windows.
- **Honest claims.** An agent is "measured" in [COMPATIBILITY.md](COMPATIBILITY.md) only after somebody ran it
  and looked. A prompt is never called enforcement.
- **Local consent.** Nothing a repo contains may run a command, open a dock or pass on rules by itself.
- A test for new behavior, a line in [CHANGELOG.md](CHANGELOG.md), and SPEC.md kept true.

## Working on it

```sh
git clone https://github.com/TueJon/agentdock && cd agentdock
bin/dock --help                        # runs straight from the checkout
python3 -m unittest discover -s tests -t .
uvx ruff check . && uvx ruff format .
```

The tests start the real command line tool in temporary directories with a registry of their own, so they never
touch your docks. To try something by hand without touching them either, set `AGENTDOCK_REGISTRY` and
`AGENTDOCK_STATE_DIR` to a scratch directory.

| Module in `src/agentdock_cli/` | Job |
|---|---|
| `entry`, `cli` | Fast exit for hooks; arguments and dispatch |
| `core` | Ids, paths, safe writes, manifest, registry, consent |
| `manage`, `links`, `skills`, `adapters` | Set docks up: init, link, tree, view, stubs, agent configs |
| `context`, `start` | What a session is told when it starts |
| `launch`, `mcp`, `session`, `state` | `dock run`, MCP composition, focus and its storage |
| `hooks`, `timelog` | The dispatcher and the time log |
| `check` | `dock check` and `dock doctor` |

Report vulnerabilities privately, see [SECURITY.md](SECURITY.md).
