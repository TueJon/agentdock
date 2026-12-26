from __future__ import annotations

import json
import os
import sys
import time

from tests.support import DockTest


class SessionTest(DockTest):
    def test_attach_full_with_skills_context_cmd_and_add_dir(self) -> None:
        self._init_basic_tree()
        skill_dir = self.work / ".agents" / "skills" / "demo-skill"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text("# Demo skill\n", encoding="utf-8")
        ctx_script = self.work / "ctx.py"
        ctx_script.write_text("print('LIVE-WORK-CONTEXT-42')\n", encoding="utf-8")

        self.assertEqual(
            self.run_dock(
                "link",
                "work",
                str(self.work),
                "--attach",
                "full",
                "--context-cmd",
                f"{sys.executable} ctx.py",
            ).returncode,
            0,
        )
        r = self.run_dock("attach", "work")
        self.assertEqual(r.returncode, 0)
        self.assertIn("full read/write", r.stdout)
        self.assertIn("demo-skill", r.stdout)
        self.assertIn("LIVE-WORK-CONTEXT-42", r.stdout)
        quiet = self.run_dock("attach", "work", env={"AGENTDOCK_NO_CONTEXT": "1"})
        self.assertEqual(quiet.returncode, 0)
        self.assertIn("full read/write", quiet.stdout)
        self.assertNotIn("LIVE-WORK-CONTEXT-42", quiet.stdout)
        self.assertEqual(self.run_dock("attach", "work", "--mode-only").stdout.strip(), "full")

        # dock run --with on an attach=full dock includes --add-dir for supported agents
        r_run = self.run_dock("run", "root", "--agent", "claude", "--with", "work", "--dry-run")
        self.assertEqual(r_run.returncode, 0)
        self.assertIn("--add-dir", r_run.stdout)
        self.assertIn("AGENTDOCK_ATTACH=work", r_run.stdout)

    def test_use_bootstraps_on_first_entry_and_per_dock_limits(self) -> None:
        self._init_basic_tree()
        skill_dir = self.work / ".agents" / "skills" / "demo-skill"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text("# Demo skill\n", encoding="utf-8")
        (self.work / "ctx.py").write_text(
            "import time\ntime.sleep(0.2)\nprint('HEAD-MARK ' + 'x' * 6000 + ' TAIL-MARK')\n", encoding="utf-8"
        )
        base = ("link", "work", str(self.work), "--attach", "full", "--context-cmd", f"{sys.executable} ctx.py")
        self.assertEqual(self.run_dock(*base).returncode, 0)

        first = self.run_dock("use", "work", cwd=self.root)
        self.assertEqual(first.returncode, 0, first.stderr)
        for needle in ("focus work", "full read/write", "demo-skill", "LIVE CONTEXT (work)", "HEAD-MARK"):
            self.assertIn(needle, first.stdout)
        self.assertNotIn("TAIL-MARK", first.stdout)  # default 3072-byte cap

        again = self.run_dock("use", "work", cwd=self.root)
        self.assertIn("focus work", again.stdout)
        self.assertNotIn("LIVE CONTEXT", again.stdout)  # bootstrap once per session

        self.assertEqual(self.run_dock("detach", "work", cwd=self.root).returncode, 0)
        self.assertEqual(self.run_dock(*base, "--context-bytes", "8192").returncode, 0)
        self.assertIn("TAIL-MARK", self.run_dock("use", "work", cwd=self.root).stdout)

        self.assertEqual(self.run_dock(*base, "--context-bytes", "999999").returncode, 2)
        self.assertEqual(self.run_dock(*base, "--hook-timeout", "500").returncode, 2)
        self.assertEqual(self.run_dock(*base, "--hook-timeout", "0.05").returncode, 0)
        self.assertEqual(self.run_dock("detach", "work", cwd=self.root).returncode, 0)
        self.assertNotIn("HEAD-MARK", self.run_dock("use", "work", cwd=self.root).stdout)  # timed out, fails soft
        self.assertEqual(self.run_dock(*base, "--hook-timeout", "0", "--context-bytes", "0").returncode, 0)
        entry = json.loads(self.registry.read_text(encoding="utf-8"))["docks"]["work"]
        self.assertNotIn("hook_timeout", entry)
        self.assertNotIn("context_bytes", entry)

    def test_session_state_use_status_detach(self) -> None:
        self._init_basic_tree()
        self.assertEqual(self.run_dock("link", "work", str(self.work), "--attach", "full").returncode, 0)

        # Query flags never create session state
        self.assertEqual(self.run_dock("attach", "work", "--path-only", cwd=self.root).returncode, 0)
        self.assertFalse((self.state / "sessions" / "test-session.json").exists())

        r = self.run_dock("attach", "work", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        st = self.session()
        self.assertEqual(
            {k: st[k] for k in ("version", "root", "active", "attached", "scopes")},
            {"version": 1, "root": "root", "active": "work", "attached": {"work": "full"}, "scopes": {}},
        )
        self.assertEqual(st["generation"], 1)
        self.assertRegex(st["updated_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assert_private(self.state / "sessions" / "test-session.json", 0o600)
        self.assert_private(self.state / "sessions", 0o700)

        # Focus switches write DockLeave/DockEnter boundaries into the per-dock ledgers
        self.assertEqual([e["source"] for e in self.ledger("root")], ["DockLeave"])
        self.assertEqual([e["source"] for e in self.ledger("work")], ["DockEnter"])

        r = self.run_dock("use", "root", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.session()["active"], "root")
        self.assertEqual(self.session()["attached"], {"work": "full"})

        r = self.run_dock("use", "work", "--scope", "client-a", cwd=self.root)
        self.assertIn("focus work (scope client-a)", r.stdout)
        status = json.loads(self.run_dock("status", "--json", cwd=self.root).stdout)
        self.assertEqual(
            (status["root"], status["active"], status["scope"], status["scope_explicit"], status["attached"]),
            ("root", "work", "client-a", True, {"work": "full"}),
        )
        human = self.run_dock("status", cwd=self.root).stdout
        for needle in (
            "root:     root",
            "active:   work",
            "scope:    client-a",
            "attached: work (full, scope client-a)",
        ):
            self.assertIn(needle, human)

        r = self.run_dock("detach", "work", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        st = self.session()
        self.assertEqual((st["active"], st["attached"], st["scopes"]), ("root", {}, {}))
        self.assertGreater(st["generation"], 3)
        self.assertEqual(self.ledger("work")[-1]["source"], "DockLeave")
        self.assertEqual(self.ledger("root")[-1]["source"], "DockEnter")
        self.assertNotEqual(self.run_dock("detach", "root", cwd=self.root).returncode, 0)

        # `dock use` self-attaches consented docks; unconsented, unknown and bad ids are refused
        self.assertEqual(self.run_dock("use", "work", cwd=self.root).returncode, 0)
        self.assertEqual(self.session()["attached"], {"work": "full"})
        self.assertNotEqual(self.run_dock("use", "corp", cwd=self.root).returncode, 0)
        self.assertNotEqual(self.run_dock("use", "nope", cwd=self.root).returncode, 0)
        self.assertNotEqual(self.run_dock("use", "work", "--scope", "../x", cwd=self.root).returncode, 0)
        self.assertNotIn("corp", self.session()["attached"])

        # Read-only docks attach but never take focus
        self.assertEqual(self.run_dock("link", "work", str(self.work), "--attach", "read").returncode, 0)
        self.run_dock("use", "root", cwd=self.root)
        r = self.run_dock("use", "work", cwd=self.root)
        self.assertIn("read-only", r.stdout)
        self.assertEqual((self.session()["active"], self.session()["attached"]), ("root", {"work": "read"}))

    def test_session_id_resolution_prune_and_isolated_root(self) -> None:
        self._init_basic_tree()
        self.assertEqual(self.run_dock("link", "work", str(self.work), "--attach", "full").returncode, 0)

        # Native harness session id is used when no launcher id is set
        env = {"AGENTDOCK_SESSION_ID": None, "CLAUDE_CODE_SESSION_ID": "native-abc-123"}
        self.assertEqual(self.run_dock("attach", "work", cwd=self.root, env=env).returncode, 0)
        self.assertEqual(self.session("native-abc-123")["active"], "work")

        # Without any id the start directory is the fallback key (stable across calls)
        env = {"AGENTDOCK_SESSION_ID": None}
        self.assertEqual(self.run_dock("use", "work", cwd=self.root, env=env).returncode, 0)
        fallback = [f.name for f in (self.state / "sessions").glob("root-*.json")]
        self.assertEqual(len(fallback), 1)
        self.assertEqual(json.loads(self.run_dock("status", "--json", cwd=self.root, env=env).stdout)["active"], "work")

        # `dock run` generates a session id when none is set, and reuses a given one
        r = self.run_dock("run", "root", "--dry-run", env={"AGENTDOCK_SESSION_ID": None})
        self.assertRegex(r.stdout, r"AGENTDOCK_SESSION_ID=[0-9a-f]{32} ")
        self.assertIn(
            "AGENTDOCK_SESSION_ID=given-1 ",
            self.run_dock("run", "root", "--dry-run", env={"AGENTDOCK_SESSION_ID": "given-1"}).stdout,
        )

        # State older than 7 days is pruned on the next write
        old = self.state / "sessions" / "ancient.json"
        old.write_text("{}", encoding="utf-8")
        stale = time.time() - 8 * 86400
        os.utime(old, (stale, stale))
        self.assertEqual(self.run_dock("use", "root", cwd=self.root).returncode, 0)
        self.assertFalse(old.exists())
        self.assertTrue((self.state / "sessions" / "native-abc-123.json").exists())

        # An isolated root refuses in-session attach and use
        iso = self.base / "iso-dock"
        iso.mkdir()
        (iso / "agentdock.json").write_text(
            json.dumps({"agentdock": "0.1", "id": "iso", "isolated": True}), encoding="utf-8"
        )
        self.assertEqual(self.run_dock("link", "iso", str(iso)).returncode, 0)
        env = {"AGENTDOCK_SESSION_ID": "iso-session"}
        self.assertNotEqual(self.run_dock("attach", "work", cwd=iso, env=env).returncode, 0)
        self.assertNotEqual(self.run_dock("use", "work", cwd=iso, env=env).returncode, 0)
        self.assertFalse((self.state / "sessions" / "iso-session.json").exists())
