"""Ways around the borders that once worked."""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

from tests.support import SECRET_MARKER, SINK_SCRIPT, DockTest

HERE = {"AGENTDOCK_HOSTNAME": "here"}


class GuardsTest(DockTest):
    def _manifest(self, dock: Path, **fields: object) -> None:
        mf = json.loads((dock / "agentdock.json").read_text(encoding="utf-8"))
        (dock / "agentdock.json").write_text(json.dumps({**mf, **fields}), encoding="utf-8")

    def _write(self, path: Path) -> str:
        payload = {"cwd": str(self.root), "tool_name": "Write", "tool_input": {"file_path": str(path)}}
        return self.hook("claude", "PreToolUse", payload).stdout

    def _tree(self) -> dict:
        docks = json.loads(self.run_dock("tree", "--json", env=HERE).stdout)["docks"]
        return {d["id"]: (d["usable"], d["inherit"], d["attach"]) for d in docks}

    def test_exclusive_writes_sees_every_file_of_a_large_patch(self) -> None:
        self._init_basic_tree()
        self._manifest(self.work, exclusive_writes=True)
        files = [self.root / f"f{n}" for n in range(200)] + [self.work / "x"]
        patch = "*** Begin Patch\n" + "".join(f"*** Update File: {f}\n" for f in files) + "*** End Patch"
        payload = {"cwd": str(self.root), "tool_name": "apply_patch", "tool_input": {"command": patch}}
        self.assertIn("deny", self.hook("codex", "PreToolUse", payload).stdout)

    def test_an_excluded_root_neither_takes_focus_nor_runs_its_sink(self) -> None:
        self._init_basic_tree()
        (self.root / "sink.py").write_text(SINK_SCRIPT, encoding="utf-8")
        self.run_dock("link", "root", str(self.root), "--time-sink", f"{sys.executable} sink.py")
        self.run_dock("link", "work", str(self.work), "--attach", "full")
        self.assertEqual(self.run_dock("use", "work", cwd=self.root).returncode, 0)
        before = (self.root / "sink.log").read_text(encoding="utf-8")
        self._manifest(self.root, allowed_hosts=["elsewhere"])
        for args in (("use", "root"), ("use", "work"), ("attach", "work")):
            r = self.run_dock(*args, cwd=self.root, env=HERE)
            self.assertNotEqual(r.returncode, 0, args)
            self.assertIn("not allowed on host", r.stderr, args)
        self.run_dock("detach", "work", cwd=self.root, env=HERE)
        self.assertEqual((self.root / "sink.log").read_text(encoding="utf-8"), before)

    def test_focus_ends_when_full_attach_is_taken_back(self) -> None:
        self._init_basic_tree()
        self._manifest(self.work, exclusive_writes=True)
        self.run_dock("link", "work", str(self.work), "--attach", "full")
        self.run_dock("use", "work", cwd=self.root)
        self.assertNotIn("deny", self._write(self.work / "a"))
        self.run_dock("link", "work", str(self.work), "--attach", "read")
        self.assertIn("deny", self._write(self.work / "a"))
        self.assertEqual(json.loads(self.run_dock("status", "--json", cwd=self.root).stdout)["active"], "root")
        self.assertIn("focus stays on root", self.run_dock("use", "work", cwd=self.root).stdout)
        self.assertEqual(self.session()["active"], "root")

    @unittest.skipUnless(os.name == "nt", "junctions exist on Windows only")
    def test_junctions_count_as_links(self) -> None:
        import _winapi

        self._init_basic_tree()
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        _winapi.CreateJunction(str(elsewhere), str(self.work / ".agentdock"))
        r = self.run_dock("sync", "--dir", str(self.work))
        self.assertIn("refused to write through symlink", r.stderr)
        self.assertEqual(list(elsewhere.iterdir()), [])

    @unittest.skipIf(os.name == "nt", "needs the symlink privilege")
    def test_skills_are_not_read_through_a_linked_folder(self) -> None:
        self._init_basic_tree()
        skill = self.corp / ".agents" / "skills" / "secret"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\ndescription: CORP-ONLY\n---\n", encoding="utf-8")
        (self.work / ".agents" / "skills").symlink_to(self.corp / ".agents" / "skills")
        self.run_dock("link", "work", str(self.work), "--expose-skills", "all")
        self.assertEqual(self.run_dock("sync", "--all").returncode, 0)
        self.assertFalse((self.root / ".agents" / "skills" / "work-secret").exists())
        self.run_dock("link", "work", str(self.work), "--attach", "full")
        self.assertNotIn("secret", self.run_dock("use", "work", cwd=self.root).stdout)

    def test_one_bad_host_pattern_closes_the_dock(self) -> None:
        self._init_basic_tree()
        for hosts in (["here", 7], ["here", ""]):
            self._manifest(self.work, allowed_hosts=hosts)
            self.assertEqual(self.run_dock("context", "--cwd", str(self.work), env=HERE).stdout, "")
            self.assertEqual(self.run_dock("run", "work", "--dry-run", env=HERE).returncode, 2)

    def test_an_unreadable_parent_receives_no_stubs(self) -> None:
        self._init_basic_tree()
        skill = self.work / ".agents" / "skills" / "deploy"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\ndescription: Ship\n---\n", encoding="utf-8")
        self.run_dock("link", "work", str(self.work), "--expose-skills", "all")
        stub = self.root / ".agents" / "skills" / "work-deploy"
        self.run_dock("sync", "--all")
        self.assertTrue(stub.is_dir())
        (self.root / "agentdock.json").write_text("{", encoding="utf-8")
        self.run_dock("sync", "--all")
        self.assertFalse(stub.exists())

    def test_unlink_takes_back_rules_and_stubs_at_once(self) -> None:
        for unlinked in ("work", "root"):
            with self.subTest(unlinked=unlinked):
                self._init_basic_tree()
                skill = self.work / ".agents" / "skills" / "deploy"
                skill.mkdir(parents=True, exist_ok=True)
                (skill / "SKILL.md").write_text("---\ndescription: Ship\n---\n", encoding="utf-8")
                self.run_dock("link", "work", str(self.work), "--expose-skills", "all")
                self.run_dock("sync", "--all")
                inherited = self.work / ".agentdock" / "inherited.md"
                self.assertIn(SECRET_MARKER, inherited.read_text(encoding="utf-8"))
                self.assertEqual(self.run_dock("link", unlinked, "--unlink").returncode, 0)
                self.assertFalse(inherited.exists())
                self.assertFalse((self.root / ".agents" / "skills" / "work-deploy").exists())

    def test_init_force_leaves_an_unknown_version_alone(self) -> None:
        self._init_basic_tree()
        self._manifest(self.work, agentdock="2.0")
        before = (self.work / "agentdock.json").read_text(encoding="utf-8")
        r = self.run_dock("init", "--force", "--title", "New", "--dir", str(self.work))
        self.assertEqual(r.returncode, 2)
        self.assertEqual((self.work / "agentdock.json").read_text(encoding="utf-8"), before)

    def test_an_isolated_dock_is_nobodys_parent_or_child(self) -> None:
        self._init_basic_tree()
        self._manifest(self.corp, isolated=True)
        self.run_dock("link", "work", str(self.work), "--no-parent")
        self.assertEqual(self.run_dock("link", "work", str(self.work), "--parent", "corp").returncode, 2)
        self.assertIn("isolated, but linked", self.run_dock("check", "--dir", str(self.corp)).stdout)
        self.assertEqual(self.run_dock("link", "corp", str(self.corp)).returncode, 0)  # relinking lets go
        self.assertNotIn("parent", json.loads(self.registry.read_text(encoding="utf-8"))["docks"]["corp"])
        self.assertFalse((self.root / "docks" / "corp").exists())
        self.assertFalse((self.corp / "docks" / "sub").exists())

    def test_tree_json_reports_what_is_in_force(self) -> None:
        self._init_basic_tree()
        self.run_dock("link", "work", str(self.work), "--attach", "full")
        self.assertEqual(self._tree()["work"], (True, "rules", "full"))
        self._manifest(self.root, allowed_hosts=["elsewhere"])
        self.assertEqual(self._tree()["work"], (True, "none", "full"))
        self._manifest(self.work, allowed_hosts=["elsewhere"])
        self.assertEqual(self._tree()["work"], (False, "none", "none"))

    def test_run_takes_options_before_the_id_and_never_succeeds_silently(self) -> None:
        self._init_basic_tree()
        r = self.run_dock("run", "--agent", "codex", "root", "--dry-run")
        self.assertEqual(r.returncode, 0)
        self.assertIn("exec codex", r.stdout)
        for args in (("run",), ("run", "--agent", "codex"), ("run", "root", "work", "--dry-run")):
            self.assertEqual(self.run_dock(*args).returncode, 2, args)

    def test_withdrawn_consent_reaches_grandchildren(self) -> None:
        for change in ("unlink root", "corp isolated", "corp declines"):
            with self.subTest(change=change):
                if (self.corp / "agentdock.json").exists():
                    self._manifest(self.corp, isolated=False)  # left by the round before
                self._init_basic_tree()
                self._manifest(self.corp, inherit="rules")
                skill = self.sub / ".agents" / "skills" / "deploy"
                skill.mkdir(parents=True, exist_ok=True)
                (skill / "SKILL.md").write_text("---\ndescription: Ship\n---\n", encoding="utf-8")
                self.run_dock(
                    "link",
                    "corp",
                    str(self.corp),
                    "--parent",
                    "root",
                    "--inherit",
                    "rules",
                    "--attach",
                    "read",
                    "--expose-skills",
                    "all",
                )
                self.run_dock("link", "sub", str(self.sub), "--attach", "read", "--expose-skills", "all")
                for _ in range(2):  # the second round exposes corp's stub to root
                    self.run_dock("sync", "--all")
                inherited = self.sub / ".agentdock" / "inherited.md"
                own, passed_on = (d / ".agents" / "skills" for d in (self.corp, self.root))
                self.assertIn(SECRET_MARKER, inherited.read_text(encoding="utf-8"))
                self.assertTrue((passed_on / "corp-sub-deploy").is_dir())
                if change == "unlink root":
                    self.run_dock("link", "root", "--unlink")
                    self.assertTrue((own / "sub-deploy").is_dir())
                elif change == "corp isolated":
                    self._manifest(self.corp, isolated=True)
                    self.run_dock("link", "corp", str(self.corp))
                    self.assertFalse((own / "sub-deploy").exists())
                    self.assertFalse(inherited.exists())
                    self.assertNotIn("parent", json.loads(self.registry.read_text(encoding="utf-8"))["docks"]["sub"])
                else:
                    self.run_dock("link", "corp", str(self.corp), "--inherit", "none", "--expose-skills", "none")
                self.assertFalse((passed_on / "corp-sub-deploy").exists())
                if inherited.exists():  # corp's own rules may stay, root's may not
                    self.assertNotIn(SECRET_MARKER, inherited.read_text(encoding="utf-8"))

    def test_lost_focus_does_not_come_back_with_the_consent(self) -> None:
        self._init_basic_tree()
        self._manifest(self.work, exclusive_writes=True)
        self.run_dock("link", "work", str(self.work), "--attach", "full")
        self.run_dock("use", "work", cwd=self.root)
        self.run_dock("link", "work", str(self.work), "--attach", "read")
        self.assertEqual((self.session()["active"], self.session()["attached"]), ("root", {"work": "read"}))
        self.run_dock("link", "work", str(self.work), "--attach", "full")
        self.assertIn("deny", self._write(self.work / "a"))
        self.run_dock("use", "work", cwd=self.root)
        self.run_dock("link", "work", str(self.work), "--parent", "root")  # an unrelated change keeps it
        self.assertEqual(self.session()["active"], "work")
        self.run_dock("link", "work", "--unlink")
        self.assertEqual((self.session()["active"], self.session()["attached"]), ("root", {}))

    @unittest.skipIf(os.name == "nt", "needs the symlink privilege")
    def test_unlink_never_cleans_another_checkout(self) -> None:
        self._init_basic_tree()
        self.run_dock("sync", "--all")
        other = self.base / "other"
        (other / ".agentdock").mkdir(parents=True)
        (other / ".agentdock" / "inherited.md").write_text("theirs\n", encoding="utf-8")
        os.rename(self.work, self.base / "work-moved")
        self.work.symlink_to(other)
        self.assertEqual(self.run_dock("link", "work", "--unlink").returncode, 0)
        self.assertEqual((other / ".agentdock" / "inherited.md").read_text(encoding="utf-8"), "theirs\n")

    @unittest.skipIf(os.name == "nt" or getattr(os, "geteuid", lambda: 0)() == 0, "needs POSIX permissions, not root")
    def test_an_unreadable_sibling_does_not_block_unlink(self) -> None:
        self._init_basic_tree()
        for dock in (self.work, self.corp):
            skill = dock / ".agents" / "skills" / "deploy"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("---\ndescription: Ship\n---\n", encoding="utf-8")
        for dock_id, path in (("work", self.work), ("corp", self.corp)):
            self.run_dock("link", dock_id, str(path), "--attach", "read", "--expose-skills", "all")
        self.run_dock("sync", "--all")
        locked = self.corp / ".agents" / "skills"
        locked.chmod(0)
        try:
            self.assertEqual(self.run_dock("link", "work", "--unlink").returncode, 0)
        finally:
            locked.chmod(0o700)
        self.assertNotIn("work", json.loads(self.registry.read_text(encoding="utf-8"))["docks"])

    def test_own_notes_in_place_of_the_generated_file_stay(self) -> None:
        self._init_basic_tree()
        for dock in (self.root, self.work):
            (dock / ".agentdock").mkdir(exist_ok=True)
            (dock / ".agentdock" / "inherited.md").write_text("my notes\n", encoding="utf-8")
        r = self.run_dock("link", "corp", "--unlink")
        self.assertEqual((r.returncode, r.stderr.count("agentdock: ")), (1, 1), r.stderr)  # work's rules have no place
        r = self.run_dock("sync", "--all")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not written by agentdock", r.stderr)
        for dock in (self.root, self.work):
            self.assertEqual((dock / ".agentdock" / "inherited.md").read_text(encoding="utf-8"), "my notes\n")

    @unittest.skipIf(os.name == "nt" or getattr(os, "geteuid", lambda: 0)() == 0, "needs POSIX permissions, not root")
    def test_file_problems_never_keep_withdrawn_consent_in_force(self) -> None:
        self._init_basic_tree()
        skill = self.work / ".agents" / "skills" / "deploy"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\ndescription: Ship\n---\n", encoding="utf-8")
        self.run_dock("link", "work", str(self.work), "--expose-skills", "all")
        self.run_dock("sync", "--all")
        stub = self.root / ".agents" / "skills" / "work-deploy"
        docks = lambda: json.loads(self.registry.read_text(encoding="utf-8"))["docks"]  # noqa: E731

        # A stub that cannot be refreshed does not stop another dock's unlink
        (skill / "SKILL.md").write_text("---\ndescription: Changed\n---\n", encoding="utf-8")
        (stub / "SKILL.md").chmod(0o400)
        stub.chmod(0o500)
        try:
            r = self.run_dock("link", "corp", "--unlink")
            self.assertEqual(r.returncode, 1)
            self.assertIn("could not write stub skill", r.stderr)
            self.assertNotIn("corp", docks())

            # A stub that cannot be removed is reported and stays known
            r = self.run_dock("link", "work", str(self.work), "--expose-skills", "none")
            self.assertEqual(r.returncode, 1)
            self.assertIn("could not remove stub skill", r.stderr)
            self.assertNotIn(f"removed stub skill {stub}", r.stdout)
            self.assertNotIn("expose_skills", docks()["work"])
        finally:
            stub.chmod(0o700)
        self.assertEqual(self.run_dock("sync", "--all").returncode, 0)
        self.assertFalse(stub.exists())

    @unittest.skipIf(os.name == "nt" or getattr(os, "geteuid", lambda: 0)() == 0, "needs POSIX permissions, not root")
    def test_rules_that_cannot_be_checked_are_taken_back(self) -> None:
        self._init_basic_tree()
        self._manifest(self.corp, inherit="rules")
        self.run_dock("link", "corp", str(self.corp), "--inherit", "rules")
        (self.corp / "INHERIT.md").write_text("- corp rule\n", encoding="utf-8")
        self.run_dock("sync", "--all")
        inherited = self.sub / ".agentdock" / "inherited.md"
        self.assertIn(SECRET_MARKER, inherited.read_text(encoding="utf-8"))
        (self.corp / "INHERIT.md").chmod(0)
        self.run_dock("link", "corp", str(self.corp), "--inherit", "none")
        self.assertFalse(inherited.exists())

    def test_isolating_a_dock_ends_what_its_sessions_had_attached(self) -> None:
        self._init_basic_tree()
        self.run_dock("link", "work", str(self.work), "--attach", "full")
        self.run_dock("use", "work", cwd=self.root)
        self._manifest(self.root, isolated=True)
        self.assertEqual(self.run_dock("time", "add", "5", "x", "--dock", "work", cwd=self.root).returncode, 2)
        self.run_dock("link", "root", str(self.root))
        self._manifest(self.root, isolated=False)
        self.assertEqual((self.session()["active"], self.session()["attached"]), ("root", {}))
