from __future__ import annotations

import json
import os
import sys
import unittest

from tests.support import DockTest


class LaunchTest(DockTest):
    def test_attach_sanitization_and_run_with(self) -> None:
        self._init_basic_tree()
        mf = json.loads((self.work / "agentdock.json").read_text(encoding="utf-8"))
        mf["title"] = "Work\nInjected\x1b[31mTitle"
        mf["paths"] = {"index": "../../etc/passwd"}
        (self.work / "agentdock.json").write_text(json.dumps(mf), encoding="utf-8")

        r = self.run_dock("attach", "work")
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("etc/passwd", r.stdout)
        self.assertNotIn("index:", r.stdout)  # nothing to point at
        (self.work / "INDEX.md").write_text("# Index\n", encoding="utf-8")
        self.assertIn("INDEX.md", self.run_dock("attach", "work").stdout)
        self.assertNotIn("\x1b", r.stdout)

        r_run = self.run_dock("run", "root", "--with", "work", "--dry-run")
        self.assertEqual(r_run.returncode, 0)
        self.assertIn("AGENTDOCK_ATTACH=work", r_run.stdout)

        # Missing binary exits cleanly with 127 (no traceback)
        r_missing = self.run_dock("run", "root", "--agent", "definitely-nonexistent-agent-xyz")
        self.assertEqual(r_missing.returncode, 127)
        self.assertIn("executable not found", r_missing.stderr)

    @unittest.skipIf(os.name == "nt", "exec-based launch is POSIX-only")
    def test_run_writes_session_state_and_mcp_config(self) -> None:
        self._init_basic_tree()
        self.assertEqual(self.run_dock("link", "work", str(self.work), "--attach", "full").returncode, 0)
        (self.work / ".mcp.json").write_text(
            json.dumps({"mcpServers": {"local": {"command": "./bin/server", "args": []}}}), encoding="utf-8"
        )
        fakebin = self.base / "fakebin"
        fakebin.mkdir()
        fake = fakebin / "claude"
        fake.write_text(
            '#!/bin/sh\necho "SID=$AGENTDOCK_SESSION_ID"\necho "ARGS=$*"\ncat "$AGENTDOCK_MCP_CONFIG"\n',
            encoding="utf-8",
        )
        fake.chmod(0o755)
        env = {"AGENTDOCK_SESSION_ID": None, "PATH": f"{fakebin}{os.pathsep}{os.environ.get('PATH', '')}"}
        r = self.run_dock("run", "root", "--agent", "claude", "--with", "work", "--with-mcp", env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        sid = r.stdout.split("SID=", 1)[1].splitlines()[0]
        self.assertRegex(sid, r"^[0-9a-f]{32}$")
        st = self.session(sid)
        self.assertEqual((st["root"], st["active"], st["attached"]), ("root", "root", {"work": "full"}))
        cfg = self.state / "mcp" / f"{sid}.json"
        self.assertIn(f"--mcp-config {cfg}", r.stdout)
        self.assert_private(cfg, 0o600)
        self.assertEqual(
            json.loads(cfg.read_text(encoding="utf-8"))["mcpServers"]["work-local"]["command"],
            os.path.join(os.path.realpath(self.work), "bin", "server"),
        )

    def test_mcp_list_and_launch_compose(self) -> None:
        self._init_basic_tree()
        self.assertEqual(self.run_dock("link", "work", str(self.work), "--attach", "full").returncode, 0)
        (self.work / "scripts").mkdir()
        (self.work / "scripts" / "tool.py").write_text("", encoding="utf-8")
        (self.work / ".mcp.json").write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "local": {
                            "command": "./bin/server",
                            "args": ["scripts/tool.py", "--flag", "plain", "../shared/x", ".", "--cfg=./c.json"],
                            "env": {"TOKEN": "SECRET-ENV-VALUE"},
                        },
                        "remote": {"type": "http", "url": "https://mcp.example.com/v1?key=SECRET-QUERY"},
                        "tool": {"command": "npx", "args": ["-y", "some-server"]},
                        "bad name!": {"command": "x"},
                    }
                }
            ),
            encoding="utf-8",
        )
        work_real = os.path.realpath(self.work)

        r = self.run_dock("mcp", "list", "work", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        for needle in ("local", "stdio  ./bin/server", "remote", "https://mcp.example.com", "npx"):
            self.assertIn(needle, r.stdout)
        for secret in ("SECRET-ENV-VALUE", "SECRET-QUERY", "bad name"):
            self.assertNotIn(secret, r.stdout)
        self.assertEqual(
            set(json.loads(self.run_dock("mcp", "list", "work", "--json").stdout)), {"local", "remote", "tool"}
        )

        # Own dock is always listable; other docks need attach consent
        self.assertIn("No MCP servers", self.run_dock("mcp", "list", "root", cwd=self.root).stdout)
        self.assertNotEqual(self.run_dock("mcp", "list", "corp", cwd=self.root).returncode, 0)

        attach = self.run_dock("attach", "work", cwd=self.root).stdout
        self.assertIn("mcp:    local, remote, tool", attach)
        self.assertIn("--with-mcp", attach)

        # Claude: merged config file passed via --mcp-config, relative paths rewritten against the dock
        r = self.run_dock("run", "root", "--agent", "claude", "--with", "work", "--with-mcp", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--mcp-config", r.stdout)
        merged = json.loads(r.stdout.split("# mcp-config ", 1)[1].split(": ", 1)[1])["mcpServers"]
        self.assertEqual(set(merged), {"work-local", "work-remote", "work-tool"})
        self.assertEqual(merged["work-local"]["command"], os.path.join(work_real, "bin", "server"))
        self.assertEqual(
            merged["work-local"]["args"],
            [
                os.path.join(work_real, "scripts", "tool.py"),
                "--flag",
                "plain",
                os.path.normpath(os.path.join(work_real, "..", "shared", "x")),
                work_real,
                "--cfg=" + os.path.join(work_real, "c.json"),
            ],
        )
        self.assertEqual(merged["work-tool"], {"command": "npx", "args": ["-y", "some-server"]})
        self.assertEqual(merged["work-remote"]["url"], "https://mcp.example.com/v1?key=SECRET-QUERY")
        self.assertFalse((self.state / "mcp").exists())  # dry-run writes nothing

        # Codex: one `-c mcp_servers.<name>=<inline table>` override per server
        r = self.run_dock("run", "root", "--agent", "codex", "--with", "work", "--with-mcp", "--dry-run")
        self.assertIn("mcp_servers.work-local={", r.stdout)
        self.assertIn("mcp_servers.work-remote={", r.stdout)
        self.assertIn(json.dumps(os.path.join(work_real, "bin", "server")), r.stdout)
        self.assertGreaterEqual(r.stdout.count(" -c "), 3)
        self.assertIn(
            "cwd", r.stdout.split("mcp_servers.work-tool=", 1)[1].split(" -c ")[0]
        )  # stdio servers start in their dock
        if sys.version_info >= (3, 11):
            import shlex

            import tomllib

            argv = shlex.split(r.stdout.splitlines()[0]) if os.name != "nt" else []
            for i, a in enumerate(argv):
                if a == "-c":
                    key, value = argv[i + 1].split("=", 1)
                    self.assertIn("command" if "remote" not in key else "url", tomllib.loads(f"v = {value}")["v"])

        # Without --with-mcp nothing is composed; read-only docks never contribute servers
        self.assertNotIn("mcp", self.run_dock("run", "root", "--with", "work", "--dry-run").stdout)
        self.assertEqual(self.run_dock("link", "work", str(self.work), "--attach", "read").returncode, 0)
        r = self.run_dock("run", "root", "--with", "work", "--with-mcp", "--dry-run")
        self.assertNotIn("--mcp-config", r.stdout)
        self.assertIn("found no MCP servers", r.stderr)

    def test_run_refuses_what_cannot_take_effect(self) -> None:
        self._init_basic_tree()
        self.run_dock("link", "work", str(self.work), "--attach", "full")
        (self.work / ".mcp.json").write_text(json.dumps({"mcpServers": {"s": {"command": "x"}}}), encoding="utf-8")
        r = self.run_dock("run", "root", "--agent", "opencode", "--with", "work", "--with-mcp", "--dry-run")
        self.assertEqual(r.returncode, 2)
        self.assertIn("not supported for agent 'opencode'", r.stderr)
        # work has a launch command of its own, so --exec could not reach the agent
        r = self.run_dock("run", "work", "--exec", "/opt/claude", "--dry-run")
        self.assertEqual(r.returncode, 2)
        self.assertIn("own launch command", r.stderr)

    def test_exec_names_the_program_and_agent_the_kind(self) -> None:
        self._init_basic_tree()
        self.run_dock("link", "work", str(self.work), "--attach", "full")
        r = self.run_dock(
            "run",
            "root",
            "--agent",
            "claude",
            "--exec",
            "claude-next",
            "--with",
            "work",
            "--dry-run",
            "--",
            "-p",
            "--exec",
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("exec claude-next --add-dir ", r.stdout)
        self.assertTrue(r.stdout.rstrip().endswith("-p --exec"), r.stdout)

    @unittest.skipIf(os.name == "nt", "exec-based launch is POSIX-only")
    def test_unattended_records_no_time_and_says_so(self) -> None:
        self._init_basic_tree()
        r = self.run_dock(
            "run",
            "root",
            "--unattended",
            "--exec",
            "sh",
            "--",
            "-c",
            'echo "$AGENTDOCK_UNATTENDED$AGENTDOCK_TIME_DISABLED"',
        )
        self.assertEqual((r.returncode, r.stdout), (0, "11\n"), r.stderr)
        self.assertNotIn("AGENTDOCK_UNATTENDED", self.run_dock("run", "root", "--dry-run").stdout)

    @unittest.skipIf(os.name == "nt", "exec-based launch is POSIX-only")
    def test_cwd_starts_elsewhere_with_the_dock_but_not_in_a_foreign_one(self) -> None:
        self._init_basic_tree()
        self.run_dock("link", "corp", str(self.corp), "--attach", "full")
        fake = self.base / "agent"
        fake.write_text('#!/bin/sh\necho "$PWD|$(pwd -P)|$1"\n', encoding="utf-8")
        fake.chmod(0o755)
        place = self.base / "a worktree"
        place.mkdir()
        run = ("run", "root", "--agent", "other", "--exec", str(fake))
        real = os.path.realpath(place)
        r = self.run_dock(*run, "--cwd", str(place), "--", "hello")
        self.assertEqual(r.stdout.strip(), f"{real}|{real}|hello")
        self.assertEqual(self.session()["root"], "root")

        inside = self.corp / "src"
        inside.mkdir()
        r = self.run_dock(*run, "--cwd", str(inside), "--dry-run")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--with corp", r.stderr)
        self.assertEqual(self.run_dock(*run, "--cwd", str(inside), "--with", "corp", "--dry-run").returncode, 0)
        self.assertEqual(self.run_dock(*run, "--cwd", str(self.root / "docs"), "--dry-run").returncode, 2)  # missing
