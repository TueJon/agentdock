from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from datetime import date, timedelta

from tests.support import SECRET_MARKER, DockTest, remove_tree


class ContextTest(DockTest):
    def test_init_link_context_and_serializers(self) -> None:
        self._init_basic_tree()

        gi = (self.root / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("docks/", gi)
        self.assertIn(".agentdock/", gi)
        codex_hooks = json.loads((self.work / ".codex" / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(
            codex_hooks["hooks"]["SessionStart"][0]["hooks"][0]["commandWindows"], "dock.exe context --hook codex"
        )

        for hook in ("plain", "claude"):
            r = self.run_dock("context", "--hook", hook, "--cwd", str(self.work))
            self.assertEqual(r.returncode, 0)
            self.assertIn(SECRET_MARKER, r.stdout)

        r_codex = self.run_dock("context", "--hook", "codex", "--cwd", str(self.work))
        self.assertIn(SECRET_MARKER, json.loads(r_codex.stdout)["hookSpecificOutput"]["additionalContext"])

        r_agy = self.run_dock("context", "--hook", "agy", "--cwd", str(self.work))
        self.assertIn(SECRET_MARKER, json.loads(r_agy.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"])

        for hook in ("plain", "claude", "codex", "agy"):
            r_none = self.run_dock("context", "--hook", hook, "--cwd", str(self.corp))
            self.assertEqual(r_none.returncode, 0)
            self.assertEqual(r_none.stdout, "")

        # Grandchild under 'none' stops at corp and never sees root
        r_sub = self.run_dock("context", "--hook", "claude", "--cwd", str(self.sub))
        self.assertIn("CORP-MARKER", r_sub.stdout)
        self.assertNotIn(SECRET_MARKER, r_sub.stdout)

    def test_start_block_threads_due_and_stale(self) -> None:
        self._init_basic_tree()
        day = lambda n: (date.today() + timedelta(days=n)).isoformat()  # noqa: E731
        folder = self.root / "open"
        folder.mkdir()
        threads = {
            "fresh": f"title: F\nstatus: active\nupdated: {day(-1)}\ndue: {day(2)} vaccine\x1b[31m; {day(40)} far; {day(-3)} past",
            "old": f"status: active\nupdated: {day(-30)}",
            "undated": "status: waiting\nupdated: 15 December 2026",
            "parked": f"status: later\nupdated: {day(-90)}",
            "finished": f"status: done\nupdated: {day(0)}\ndue: {day(1)} hidden",
        }
        for name, fm in threads.items():
            (folder / f"{name}.md").write_text(f"---\n{fm}\n---\n\nBODY-MARKER\n", encoding="utf-8")
        (folder / "README.md").write_text("readme", encoding="utf-8")
        self.assertEqual(self.run_dock("context", "--cwd", str(self.root)).stdout, "")

        self._enable_start(self.root, ["now", "threads"])
        env = {"AGENTDOCK_HOSTNAME": "Box.example", "SSH_CONNECTION": None, "SSH_TTY": None}
        out = self.run_dock("context", "--cwd", str(self.root), env=env).stdout
        self.assertRegex(out.splitlines()[0], r"^Session start: \w{3} \d{4}-\d\d-\d\d \d\d:\d\d .*box · local$")
        self.assertIn(f"{day(2)} vaccine", out)
        self.assertIn(f"  fresh {day(-1)}\n", out)
        self.assertIn(f"  old {day(-30)} STALE: verify first", out)
        self.assertIn("  undated waiting no date, STALE: verify first", out)
        self.assertIn("Parked threads there: 1", out)
        for absent in ("\x1b", "far", "past", "hidden", "finished", "README", "BODY-MARKER"):
            self.assertNotIn(absent, out)
        self.assertLessEqual(len(out.encode("utf-8")), 1024)

        ssh = self.run_dock("context", "--cwd", str(self.root), env={**env, "SSH_CONNECTION": "a b c d"}).stdout
        self.assertIn("over SSH", ssh.splitlines()[0])
        codex = json.loads(self.run_dock("context", "--hook", "codex", "--cwd", str(self.root), env=env).stdout)
        self.assertIn("fresh", codex["hookSpecificOutput"]["additionalContext"])

    def test_start_block_boundaries(self) -> None:
        self._init_basic_tree()
        # A child's own block comes first, then the inherited rules; the parent's state never leaks.
        (self.root / "open").mkdir()
        (self.root / "open" / "parent-thread.md").write_text("---\nstatus: active\n---\n", encoding="utf-8")
        self._enable_start(self.root, ["threads"])
        self._enable_start(self.work, ["now"])
        out = self.run_dock("context", "--cwd", str(self.work)).stdout
        self.assertLess(out.index("Session start:"), out.index(SECRET_MARKER))
        self.assertNotIn("parent-thread", out)

        # `dock sync` writes rules only: a static file must not carry a time stamp.
        self.assertEqual(self.run_dock("sync", "--all").returncode, 0)
        self.assertNotIn("Session start:", (self.work / ".agentdock" / "inherited.md").read_text(encoding="utf-8"))

        # allowed_hosts, kill switch and a path outside the dock all keep it silent.
        self._enable_start(self.corp, ["now"], allowed_hosts=["only-there"])
        self.assertEqual(self.run_dock("context", "--cwd", str(self.corp)).stdout, "")
        self.assertEqual(self.run_dock("context", "--cwd", str(self.work), env={"AGENTDOCK_DISABLE": "1"}).stdout, "")
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "leak.md").write_text("---\nstatus: active\n---\n", encoding="utf-8")
        mf = json.loads((self.root / "agentdock.json").read_text(encoding="utf-8"))
        for target in ("../outside", str(outside)):
            mf["paths"] = {"open": target}
            (self.root / "agentdock.json").write_text(json.dumps(mf), encoding="utf-8")
            self.assertEqual(self.run_dock("context", "--cwd", str(self.root)).stdout, "")
        if os.name == "posix":
            (self.root / "linked").symlink_to(outside)
            mf["paths"] = {"open": "linked"}
            (self.root / "agentdock.json").write_text(json.dumps(mf), encoding="utf-8")
            self.assertEqual(self.run_dock("context", "--cwd", str(self.root)).stdout, "")

        mf["start"] = ["weather"]
        (self.root / "agentdock.json").write_text(json.dumps(mf), encoding="utf-8")
        check = self.run_dock("check", cwd=self.root)
        self.assertIn("start must be a list of", check.stdout + check.stderr)

    @unittest.skipUnless(shutil.which("git"), "git required")
    def test_start_block_git_reports_only_problems(self) -> None:
        self._init_basic_tree()
        self._enable_start(self.root, ["git"])

        def git(*args: str) -> None:
            subprocess.run(
                ["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                check=True,
                capture_output=True,
            )

        self.assertEqual(self.run_dock("context", "--cwd", str(self.root)).stdout, "")  # not a repo
        git("init", "-q")
        git("add", "-A")
        git("commit", "-qm", "x")
        self.assertEqual(self.run_dock("context", "--cwd", str(self.root)).stdout, "")  # clean
        (self.root / "new.txt").write_text("x", encoding="utf-8")
        self.assertEqual(self.run_dock("context", "--cwd", str(self.root)).stdout, "git: 1 uncommitted change\n")

    def test_isolated_dock_blocks_parent_inheritance_and_attach(self) -> None:
        self._init_basic_tree()
        iso = self.base / "iso-dock"
        iso.mkdir()
        (iso / "agentdock.json").write_text(
            json.dumps({"agentdock": "0.1", "id": "iso", "title": "Isolated", "inherit": "rules", "isolated": True}),
            encoding="utf-8",
        )
        # Linking isolated dock with parent or attach=read is refused
        self.assertNotEqual(self.run_dock("link", "iso", str(iso), "--parent", "root").returncode, 0)
        self.assertNotEqual(self.run_dock("link", "iso", str(iso), "--attach", "read").returncode, 0)
        self.assertEqual(self.run_dock("link", "iso", str(iso)).returncode, 0)
        self.assertNotEqual(self.run_dock("attach", "iso").returncode, 0)
        self.assertNotEqual(self.run_dock("run", "iso", "--with", "work", "--dry-run").returncode, 0)

        # Marking an intermediate ancestor isolated stops traversal completely
        corp_mf = json.loads((self.corp / "agentdock.json").read_text(encoding="utf-8"))
        corp_mf["isolated"] = True
        (self.corp / "agentdock.json").write_text(json.dumps(corp_mf), encoding="utf-8")
        self.assertEqual(self.run_dock("context", "--hook", "claude", "--cwd", str(self.sub)).stdout, "")

    def test_dual_consent_and_version_fail_closed(self) -> None:
        self._init_basic_tree()
        self.assertEqual(self.run_dock("link", "work", str(self.work), "--inherit", "none").returncode, 0)
        self.assertEqual(self.run_dock("context", "--hook", "claude", "--cwd", str(self.work)).stdout, "")
        self.assertEqual(self.run_dock("link", "work", str(self.work), "--inherit", "rules").returncode, 0)
        self.assertIn(SECRET_MARKER, self.run_dock("context", "--hook", "claude", "--cwd", str(self.work)).stdout)

        # Unsupported manifest major version fails closed
        mf = json.loads((self.work / "agentdock.json").read_text(encoding="utf-8"))
        mf["agentdock"] = "2.0"
        (self.work / "agentdock.json").write_text(json.dumps(mf), encoding="utf-8")
        self.assertEqual(self.run_dock("context", "--hook", "claude", "--cwd", str(self.work)).stdout, "")

    def test_agentdock_disable_killswitch(self) -> None:
        self._init_basic_tree()
        self.assertEqual(self.run_dock("link", "work", str(self.work), "--attach", "full").returncode, 0)
        off = {"AGENTDOCK_DISABLE": "1"}

        for hook in ("plain", "claude", "codex", "agy"):
            r = self.run_dock("context", "--hook", hook, "--cwd", str(self.work), env=off)
            self.assertEqual((r.returncode, r.stdout), (0, ""))
        r = self.run_dock("attach", "work", cwd=self.root, env=off)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertFalse((self.state / "sessions").exists())
        r = self.run_dock("sync", "--all", env=off)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertFalse((self.work / ".agentdock").exists())
        r = self.hook("claude", "UserPromptSubmit", {"cwd": str(self.root), "prompt": "x"}, env=off)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertFalse((self.state / "timelog").exists())

        # Sanity: the same calls do work without the switch
        self.assertIn(SECRET_MARKER, self.run_dock("context", "--cwd", str(self.work)).stdout)

    def test_sync_symlink_guard_private_modes_and_agentdock_check(self) -> None:
        self._init_basic_tree()
        self.assertEqual(self.run_dock("sync", "--all").returncode, 0)
        inherited = self.work / ".agentdock" / "inherited.md"
        self.assertIn(SECRET_MARKER, inherited.read_text(encoding="utf-8"))
        self.assert_private(self.work / ".agentdock", 0o700)
        self.assert_private(inherited, 0o600)

        # Loose permissions are flagged by check and repaired by the next sync
        if os.name == "posix":
            os.chmod(inherited, 0o644)
            self.assertIn("group/world accessible", self.run_dock("check", "--dir", str(self.work)).stdout)
            self.assertEqual(self.run_dock("sync", "--dir", str(self.work)).returncode, 0)
            self.assert_private(inherited, 0o600)

        # .agentdock/ must be ignored
        gi = self.work / ".gitignore"
        gi.write_text(gi.read_text(encoding="utf-8").replace(".agentdock/\n", ""), encoding="utf-8")
        self.assertIn(".agentdock/ is not listed in .gitignore", self.run_dock("check", "--dir", str(self.work)).stdout)
        (self.work / ".git" / "info").mkdir(parents=True)
        (self.work / ".git" / "info" / "exclude").write_text(".agentdock/\n", encoding="utf-8")
        self.assertNotIn(".agentdock/ is not listed", self.run_dock("check", "--dir", str(self.work)).stdout)
        remove_tree(self.work / ".git")

        # Tracked inherited rules are an error
        if shutil.which("git"):
            git = ["git", "-C", str(self.work), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
            subprocess.run([*git, "init", "-q"], check=True, capture_output=True)
            subprocess.run([*git, "add", "-f", ".agentdock/inherited.md"], check=True, capture_output=True)
            r = self.run_dock("check", "--dir", str(self.work))
            self.assertNotEqual(r.returncode, 0)
            self.assertIn(".agentdock/ is tracked by git", r.stdout)
            remove_tree(self.work / ".git")

        if os.name == "nt":
            return
        # Symlinked inherited.md: never written through, never followed
        outside = self.base / "outside.md"
        outside.write_text("UNTOUCHED\n", encoding="utf-8")
        inherited.unlink()
        inherited.symlink_to(outside)
        r = self.run_dock("sync", "--dir", str(self.work))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("refused to write through symlink", r.stderr)
        self.assertEqual(outside.read_text(encoding="utf-8"), "UNTOUCHED\n")
        r = self.run_dock("check", "--dir", str(self.work))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(".agentdock/inherited.md must be a regular file", r.stdout)

        # Symlinked .agentdock directory: refused, other docks still sync
        inherited.unlink()
        (self.work / ".agentdock").rmdir()
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        (self.work / ".agentdock").symlink_to(elsewhere, target_is_directory=True)
        r = self.run_dock("sync", "--all")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("refused to write through symlink", r.stderr)
        self.assertEqual(list(elsewhere.iterdir()), [])
        self.assertTrue((self.sub / ".agentdock" / "inherited.md").is_file())
        r = self.run_dock("check", "--dir", str(self.work))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(".agentdock must be a real directory", r.stdout)

        # A dock that stops inheriting gets its file cleared, but never through a symlink
        (self.work / ".agentdock").unlink()
        self.assertEqual(self.run_dock("sync", "--dir", str(self.work)).returncode, 0)
        self.assertTrue(inherited.is_file())
        self.assertIn("cleared", self.run_dock("link", "work", str(self.work), "--inherit", "none").stdout)
        self.assertFalse(inherited.exists())
        self.assertEqual(self.run_dock("sync", "--dir", str(self.work)).stdout, "")
