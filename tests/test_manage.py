from __future__ import annotations

import json
import os

from tests.support import DockTest


class ManageTest(DockTest):
    def test_optional_view_none_and_user_symlink_preserved(self) -> None:
        self._init_basic_tree()
        if os.name != "nt":
            manual = self.root / "docks" / "my-custom"
            manual.symlink_to(self.base)
            self.assertEqual(self.run_dock("view", "rebuild", "--mode", "none").returncode, 0)
            self.assertFalse((self.root / "docks" / "work").exists())
            self.assertTrue(manual.is_symlink())  # user-owned symlink untouched!
            self.assertFalse((self.root / "docks" / ".agentdock-links.json").exists())

    def test_relink_different_path_resets_trust_and_validation_guards(self) -> None:
        self._init_basic_tree()
        other = self.base / "other-work"
        other.mkdir()
        (other / "agentdock.json").write_text(
            json.dumps({"agentdock": "0.1", "id": "work", "title": "Other", "inherit": "rules"}),
            encoding="utf-8",
        )
        # Relinking 'work' to a new path must reset 'attach' and 'launch'
        self.assertEqual(self.run_dock("link", "work", str(other)).returncode, 0)
        self.assertNotEqual(self.run_dock("attach", "work").returncode, 0)

        for bad_id in ("../escape", "con", "nul", "com1", "run", "doctor", "good\n"):
            self.assertNotEqual(self.run_dock("link", bad_id, str(self.root)).returncode, 0)

        self.assertNotEqual(self.run_dock("link", "root", str(self.root), "--parent", "work").returncode, 0)
        self.assertNotEqual(self.run_dock("link", "dup", str(self.corp)).returncode, 0)
        nested = self.root / "nested"
        nested.mkdir()
        self.assertNotEqual(self.run_dock("link", "nested", str(nested)).returncode, 0)

    def test_tree_json_tells_programs_what_is_usable(self) -> None:
        self.assertEqual(json.loads(self.run_dock("tree", "--json").stdout), {"version": 1, "docks": []})
        self._init_basic_tree()
        mf = json.loads((self.corp / "agentdock.json").read_text(encoding="utf-8"))
        (self.corp / "agentdock.json").write_text(json.dumps({**mf, "allowed_hosts": ["elsewhere"]}), encoding="utf-8")
        os.rename(self.sub, self.base / "moved")

        data = json.loads(self.run_dock("tree", "--json", env={"AGENTDOCK_HOSTNAME": "here"}).stdout)
        docks = {d["id"]: d for d in data["docks"]}
        self.assertEqual(
            docks["work"],
            {
                "id": "work",
                "title": "Work Rules",
                "path": os.path.realpath(self.work),
                "parent": "root",
                "inherit": "rules",
                "attach": "read",
                "launch": ["bin/work", "--agent", "{agent}"],
                "usable": True,
                "reason": "",
            },
        )
        self.assertEqual((docks["root"]["parent"], docks["root"]["launch"]), (None, None))
        self.assertIn("not allowed on host 'here'", docks["corp"]["reason"])
        self.assertIn("path missing", docks["sub"]["reason"])
        self.assertEqual([docks[d]["usable"] for d in ("root", "corp", "sub")], [True, False, False])

        # The listing agrees with what `dock run` does, and people see the same reasons
        for dock_id, dock in docks.items():
            r = self.run_dock("run", dock_id, "--dry-run", env={"AGENTDOCK_HOSTNAME": "here"})
            self.assertEqual(r.returncode == 0, dock["usable"], dock_id)
            self.assertIn(dock["reason"], r.stderr)
        self.assertIn("path missing", self.run_dock("tree").stdout)

    def test_init_scaffolds_once_and_force_keeps_boundaries(self) -> None:
        fresh = self.base / "My New Dock"
        fresh.mkdir()
        self.assertEqual(self.run_dock("init", cwd=fresh).returncode, 0)
        self.assertEqual(json.loads((fresh / "agentdock.json").read_text(encoding="utf-8"))["id"], "my-new-dock")
        self.assertIn("# My New Dock", (fresh / "AGENTS.md").read_text(encoding="utf-8"))
        self.assertEqual((fresh / "CLAUDE.md").read_text(encoding="utf-8"), "@AGENTS.md\n")

        (fresh / "AGENTS.md").write_text("mine\n", encoding="utf-8")
        boundaries = {"isolated": True, "allowed_hosts": ["a"], "exclusive_writes": True, "start": ["now"], "custom": 1}
        mf = {"agentdock": "0.1", "id": "keep", "title": "Old", "inherit": "rules", **boundaries}
        (fresh / "agentdock.json").write_text(json.dumps(mf), encoding="utf-8")
        self.assertEqual(self.run_dock("init", "--force", "--title", "New", cwd=fresh).returncode, 0)
        self.assertEqual(json.loads((fresh / "agentdock.json").read_text(encoding="utf-8")), {**mf, "title": "New"})
        self.assertEqual((fresh / "AGENTS.md").read_text(encoding="utf-8"), "mine\n")

        # A dock that only has a CLAUDE.md keeps it as its instructions
        claude_only = self.base / "claude-only"
        claude_only.mkdir()
        (claude_only / "CLAUDE.md").write_text("rules\n", encoding="utf-8")
        self.assertEqual(self.run_dock("init", cwd=claude_only).returncode, 0)
        self.assertFalse((claude_only / "AGENTS.md").exists())

        (fresh / "agentdock.json").write_text("{broken", encoding="utf-8")
        self.assertEqual(self.run_dock("init", "--force", cwd=fresh).returncode, 2)
        self.assertEqual((fresh / "agentdock.json").read_text(encoding="utf-8"), "{broken")

    def test_children_appear_under_docks(self) -> None:
        self._init_basic_tree()
        link = self.root / "docks" / "work"  # a symlink, or a junction on Windows without the privilege
        self.assertTrue(os.path.samefile(link, self.work))
        self.assertEqual(self.run_dock("link", "work", "--unlink").returncode, 0)
        self.assertFalse(os.path.lexists(link))
        self.assertTrue((self.work / "agentdock.json").is_file())

    def test_help_and_version(self) -> None:
        text = self.run_dock("--help").stdout
        for command in ("run", "use", "link", "tree", "doctor"):
            self.assertRegex(text, rf"(?m)^    {command} ")
        self.assertIn("--unattended", self.run_dock("run", "--help").stdout)
        self.assertEqual(self.run_dock("--version").stdout, self.run_dock("version").stdout)
        self.assertRegex(self.run_dock("--version").stdout, r"^agentdock \d+\.\d+\.\d+ \(spec 0\.\d+\)$")
