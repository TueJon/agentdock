"""Shared fixture: a tree of synthetic docks, and the CLI run as a real process."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DOCK_BIN = REPO_ROOT / "bin" / "dock"
SECRET_MARKER = "SYNTHETIC-PERSONAL-SECRET-9911"


PROVIDER_SCRIPT = """
import json, os, sys, time
req = json.load(sys.stdin)
with open("provider.log", "a", encoding="utf-8") as fh:
    fh.write(json.dumps({
        "event": req["event"], "dock": req["dock"], "paths": req["paths"], "cwd": os.getcwd(),
        "handled": os.environ.get("AGENTDOCK_TIME_HANDLED"), "depth": os.environ.get("AGENTDOCK_HOOK_DEPTH"),
    }) + "\\n")
mode = open("provider-mode.txt").read().strip() if os.path.exists("provider-mode.txt") else "allow"
if mode == "crash":
    sys.exit(3)
if mode == "sleep":
    time.sleep(10)
if mode in ("deny", "ask") and req["event"] == "PreToolUse":
    print(json.dumps({"decision": mode, "reason": "BLOCKED-BY-" + req["dock"]}))
elif mode == "garbage":
    print("not json at all")
else:
    print(json.dumps({"decision": "allow", "context": "CTX-" + req["dock"]}))
"""

SINK_SCRIPT = """
import os, sys
with open("sink.log", "a", encoding="utf-8") as fh:
    fh.write(os.getcwd() + "\\t" + sys.stdin.read())
"""


def codex_session_start_hash(
    command: str,
    timeout: int = 5,
    status_msg: str | None = "Loading agentdock context",
    event: str = "session_start",
) -> str:
    handler: dict[str, object] = {
        "type": "command",
        "command": command,
        "timeout": timeout,
        "async": False,
    }
    if status_msg is not None:
        handler["statusMessage"] = status_msg
    identity = {"event_name": event, "hooks": [handler]}
    blob = json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()


def remove_tree(path: Path) -> None:
    """rmtree that also deletes git's read-only objects on Windows."""
    for item in path.rglob("*"):
        if not item.is_symlink():
            item.chmod(0o700)
    shutil.rmtree(path)


class DockTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="agentdock-test-")
        self.base = Path(self.tmp.name)
        self.registry = self.base / "registry.json"
        self.codex_cfg = self.base / "codex-config.toml"
        self.codex_cfg.write_text("", encoding="utf-8")
        self.state = self.base / "state"

        self.root = self.base / "root-dock"
        self.work = self.base / "work dock"  # includes space in path
        self.corp = self.base / "corp-dock"
        self.sub = self.base / "sub-dock"
        for d in (self.root, self.work, self.corp, self.sub):
            d.mkdir(parents=True)

        (self.root / "INHERIT.md").write_text(
            f"# Root rules\nMarker: {SECRET_MARKER}\nÜmlaut check\n", encoding="utf-8"
        )
        (self.corp / "INHERIT.md").write_text("# Corp rules\nMarker: CORP-MARKER\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_dock(
        self,
        *args: str,
        cwd: Path | None = None,
        env: dict[str, str | None] | None = None,
        stdin: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        full_env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith("AGENTDOCK_") and k not in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID")
        }
        full_env["AGENTDOCK_REGISTRY"] = str(self.registry)
        full_env["CODEX_CONFIG_TOML"] = str(self.codex_cfg)
        full_env["AGENTDOCK_STATE_DIR"] = str(self.state)
        full_env["AGENTDOCK_SESSION_ID"] = "test-session"
        full_env["AGENTDOCK_ACTOR"] = "tester"
        for key, value in (env or {}).items():
            if value is None:
                full_env.pop(key, None)
            else:
                full_env[key] = value
        return subprocess.run(
            [sys.executable, str(DOCK_BIN), *args],
            cwd=str(cwd or self.base),
            env=full_env,
            input=stdin,
            stdin=None if stdin is not None else subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            capture_output=True,
            check=False,
        )

    # --- helpers for v0.3 features ---

    def hook(
        self, harness: str, event: str, payload: dict, cwd: Path | None = None, env: dict[str, str | None] | None = None
    ) -> subprocess.CompletedProcess[str]:
        return self.run_dock(
            "hook", "--harness", harness, "--event", event, cwd=cwd or self.root, env=env, stdin=json.dumps(payload)
        )

    def session(self, sid: str = "test-session") -> dict:
        return json.loads((self.state / "sessions" / f"{sid}.json").read_text(encoding="utf-8"))

    def ledger(self, dock: str) -> list[dict]:
        events: list[dict] = []
        for f in (
            sorted((self.state / "timelog" / dock).glob("*.jsonl")) if (self.state / "timelog" / dock).is_dir() else []
        ):
            events += [json.loads(line) for line in f.read_text(encoding="utf-8").splitlines() if line.strip()]
        return events

    def provider_log(self, dock_dir: Path) -> list[dict]:
        log = dock_dir / "provider.log"
        return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.is_file() else []

    def install_provider(self, dock_dir: Path) -> str:
        (dock_dir / "provider.py").write_text(PROVIDER_SCRIPT, encoding="utf-8")
        return f"{sys.executable} provider.py"

    def assert_private(self, path: Path, mode: int) -> None:
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), mode, str(path))

    def _init_basic_tree(self) -> None:
        self.assertEqual(
            self.run_dock(
                "init", "--id", "root", "--title", "Root Personal", "--inherit", "none", "--dir", str(self.root)
            ).returncode,
            0,
        )
        self.assertEqual(
            self.run_dock(
                "init", "--id", "work", "--title", "Work Rules", "--inherit", "rules", "--dir", str(self.work)
            ).returncode,
            0,
        )
        self.assertEqual(
            self.run_dock(
                "init", "--id", "corp", "--title", "Corp None", "--inherit", "none", "--dir", str(self.corp)
            ).returncode,
            0,
        )
        self.assertEqual(
            self.run_dock(
                "init", "--id", "sub", "--title", "Sub under Corp", "--inherit", "rules", "--dir", str(self.sub)
            ).returncode,
            0,
        )

        self.assertEqual(self.run_dock("link", "root", str(self.root)).returncode, 0)
        self.assertEqual(
            self.run_dock(
                "link",
                "work",
                str(self.work),
                "--parent",
                "root",
                "--inherit",
                "rules",
                "--attach",
                "read",
                "--launch",
                "bin/work --agent {agent}",
            ).returncode,
            0,
        )
        self.assertEqual(self.run_dock("link", "corp", str(self.corp), "--parent", "root").returncode, 0)
        self.assertEqual(
            self.run_dock("link", "sub", str(self.sub), "--parent", "corp", "--inherit", "rules").returncode, 0
        )

    def _enable_start(self, dock: Path, parts: list[str], **extra: object) -> None:
        mf = json.loads((dock / "agentdock.json").read_text(encoding="utf-8"))
        mf.update({"start": parts, "paths": {"open": "open"}, **extra})
        (dock / "agentdock.json").write_text(json.dumps(mf), encoding="utf-8")

    def _host_dock(self, name: str, hosts: object, **extra: object) -> Path:
        d = self.base / name
        d.mkdir()
        mf = {"agentdock": "0.1", "id": name, "title": name, "inherit": "none", "allowed_hosts": hosts, **extra}
        (d / "agentdock.json").write_text(json.dumps(mf), encoding="utf-8")
        return d

    def _hook_tree(self) -> None:
        self._init_basic_tree()
        for did, path, extra in (
            ("root", self.root, []),
            ("work", self.work, ["--attach", "full"]),
            ("corp", self.corp, []),
        ):
            cmd = self.install_provider(path)
            self.assertEqual(self.run_dock("link", did, str(path), "--hook-provider", cmd, *extra).returncode, 0)
