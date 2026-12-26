from __future__ import annotations

import json
import os

from tests.support import DockTest


class SkillsTest(DockTest):
    def test_patch_headers_only_from_patch_tools_and_skill_symlinks(self) -> None:
        self._hook_tree()
        (self.work / "provider-mode.txt").write_text("deny", encoding="utf-8")
        self.assertEqual(self.run_dock("attach", "work", cwd=self.root).returncode, 0)
        self.assertEqual(self.run_dock("use", "root", cwd=self.root).returncode, 0)
        fake_patch = f"*** Begin Patch\n*** Add File: {self.work / 'leak.md'}\n+x\n*** End Patch\n"
        for tool, tool_input in (
            ("Write", {"file_path": str(self.root / "doc.md"), "content": fake_patch}),
            ("Bash", {"command": f"cat <<'EOF'\n{fake_patch}EOF"}),
        ):
            r = self.hook(
                "claude",
                "PreToolUse",
                {"session_id": "n1", "cwd": str(self.root), "tool_name": tool, "tool_input": tool_input},
            )
            self.assertNotIn("deny", r.stdout, tool)
            self.hook(
                "claude",
                "PostToolUse",
                {"session_id": "n1", "cwd": str(self.root), "tool_name": tool, "tool_input": tool_input},
            )
        self.assertEqual(self.provider_log(self.work), [])
        self.assertNotIn("leak.md", json.dumps(self.ledger("root") + self.ledger("work")))

        if os.name == "nt":
            return
        # A child skill that is a symlink (dir or SKILL.md) is never read into a stub
        private = self.base / "private.md"
        private.write_text("---\ndescription: PRIVATE-DESCRIPTION-LEAK\n---\n", encoding="utf-8")
        skills = self.work / ".agents" / "skills"
        (skills / "linked").mkdir(parents=True)
        (skills / "linked" / "SKILL.md").symlink_to(private)
        outside = self.base / "outside-skill"
        outside.mkdir()
        (outside / "SKILL.md").write_text("---\ndescription: PRIVATE-DESCRIPTION-LEAK\n---\n", encoding="utf-8")
        (skills / "dirlink").symlink_to(outside, target_is_directory=True)
        (skills / "real").mkdir()
        (skills / "real" / "SKILL.md").write_text("---\ndescription: Real one\n---\n", encoding="utf-8")
        self.assertEqual(self.run_dock("link", "work", str(self.work), "--expose-skills", "all").returncode, 0)
        self.assertEqual(self.run_dock("sync", "--dir", str(self.root)).returncode, 0)
        generated = sorted(p.name for p in (self.root / ".agents" / "skills").iterdir())
        self.assertEqual(generated, ["work-real"])
        self.assertNotIn(
            "PRIVATE-DESCRIPTION-LEAK",
            (self.root / ".agents" / "skills" / "work-real" / "SKILL.md").read_text(encoding="utf-8"),
        )

    def test_stub_skills_exclude_and_revoke_cleanup(self) -> None:
        self._init_basic_tree()
        (self.root / ".git" / "info").mkdir(parents=True)
        (self.root / ".git" / "info" / "exclude").write_text("# local excludes\nmy-own-entry\n", encoding="utf-8")
        gitignore_before = (self.root / ".gitignore").read_bytes()

        for name, front in (
            ("deploy", "---\nname: deploy\ndescription: Ship the service to staging\n---\n# Deploy\n"),
            ("review", "---\nname: review\ndescription: >\n  Review a change\n  before merge\n---\n# Review\n"),
            ("Bad Name", "---\nname: bad\n---\n"),
        ):
            d = self.work / ".agents" / "skills" / name
            d.mkdir(parents=True)
            (d / "SKILL.md").write_text(front, encoding="utf-8")
        user_owned = self.root / ".agents" / "skills" / "work-review"
        user_owned.mkdir(parents=True)
        (user_owned / "SKILL.md").write_text("# my own skill\n", encoding="utf-8")

        # Exposure is local consent on `dock link`; without it nothing is generated
        self.assertEqual(self.run_dock("link", "work", str(self.work), "--attach", "full").returncode, 0)
        self.assertEqual(self.run_dock("sync", "--dir", str(self.root)).returncode, 0)
        self.assertFalse((self.root / ".agents" / "skills" / "work-deploy").exists())
        self.assertNotEqual(self.run_dock("link", "work", str(self.work), "--expose-skills", "Bad Name").returncode, 0)

        self.assertEqual(self.run_dock("link", "work", str(self.work), "--expose-skills", "all").returncode, 0)
        r = self.run_dock("sync", "--dir", str(self.root))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("skipped user-owned skill", r.stdout)
        self.assertEqual((user_owned / "SKILL.md").read_text(encoding="utf-8"), "# my own skill\n")

        canonical = self.work / ".agents" / "skills" / "deploy" / "SKILL.md"
        for skills_root in (".agents", ".claude"):
            stub = self.root / skills_root / "skills" / "work-deploy" / "SKILL.md"
            text = stub.read_text(encoding="utf-8")
            lines = text.splitlines()
            self.assertEqual(len(lines), 8)
            self.assertEqual(
                lines[:4], ["---", "name: work-deploy", 'description: "[work] Ship the service to staging"', "---"]
            )
            self.assertIn("dock use work", text)
            self.assertTrue(lines[7].replace("\\", "/").endswith("deploy/SKILL.md`."), lines[7])
            self.assertFalse((self.root / skills_root / "skills" / "work-bad-name").exists())
        self.assertTrue(canonical.is_file())
        self.assertFalse((user_owned / "SKILL.md").read_text(encoding="utf-8").startswith("---"))

        reg = json.loads(self.registry.read_text(encoding="utf-8"))
        self.assertEqual(reg["docks"]["work"]["expose_skills"], "all")
        self.assertEqual(
            reg["managed_skills"][os.path.normcase(os.path.realpath(self.root))],
            [".agents/skills/work-deploy", ".claude/skills/work-deploy", ".claude/skills/work-review"],
        )
        exclude = (self.root / ".git" / "info" / "exclude").read_text(encoding="utf-8")
        self.assertIn("my-own-entry", exclude)
        self.assertIn("/.agents/skills/work-deploy/", exclude)
        self.assertIn("/.claude/skills/work-deploy/", exclude)
        self.assertEqual((self.root / ".gitignore").read_bytes(), gitignore_before)  # committed ignore file untouched

        # The stub's instruction works: `dock use` self-attaches and focuses
        self.assertEqual(self.run_dock("use", "work", cwd=self.root).returncode, 0)
        self.assertEqual(self.session()["active"], "work")

        # Re-sync is stable; an edited stub name list narrows the set
        self.assertEqual(self.run_dock("sync", "--all").stdout.count("wrote stub skill"), 0)
        self.assertEqual(self.run_dock("link", "work", str(self.work), "--expose-skills", "review").returncode, 0)
        self.run_dock("sync", "--dir", str(self.root))
        self.assertFalse((self.root / ".agents" / "skills" / "work-deploy").exists())
        self.assertTrue((self.root / ".claude" / "skills" / "work-review" / "SKILL.md").is_file())
        self.assertIn(
            'description: "[work] Review a change before merge"',
            (self.root / ".claude" / "skills" / "work-review" / "SKILL.md").read_text(encoding="utf-8"),
        )

        # A stub the user took over (marker removed) is no longer ours to delete
        self.assertEqual(self.run_dock("link", "work", str(self.work), "--expose-skills", "all").returncode, 0)
        self.run_dock("sync", "--dir", str(self.root))
        taken = self.root / ".claude" / "skills" / "work-deploy" / "SKILL.md"
        taken.write_text("# now mine\n", encoding="utf-8")

        # Revoke: stubs, exclude block and registry tracking disappear
        r = self.run_dock("link", "work", str(self.work), "--expose-skills", "none")
        self.assertEqual(r.returncode, 0)
        self.assertIn("removed stub skill", r.stdout)
        self.assertFalse((self.root / ".agents" / "skills" / "work-deploy").exists())
        self.assertFalse((self.root / ".claude" / "skills" / "work-review").exists())
        self.assertEqual(taken.read_text(encoding="utf-8"), "# now mine\n")
        self.assertTrue(user_owned.is_dir())
        reg = json.loads(self.registry.read_text(encoding="utf-8"))
        self.assertNotIn("expose_skills", reg["docks"]["work"])
        self.assertEqual(reg["managed_skills"], {})
        exclude = (self.root / ".git" / "info" / "exclude").read_text(encoding="utf-8")
        self.assertEqual(exclude, "# local excludes\nmy-own-entry\n")
        self.assertEqual((self.root / ".gitignore").read_bytes(), gitignore_before)

        # Exposure needs attach consent, and withdrawing that cleans up at once
        self.assertEqual(self.run_dock("link", "work", str(self.work), "--expose-skills", "deploy").returncode, 0)
        self.run_dock("sync", "--dir", str(self.root))
        self.assertTrue((self.root / ".agents" / "skills" / "work-deploy").is_dir())
        self.assertEqual(self.run_dock("link", "work", str(self.work), "--attach", "none").returncode, 0)
        self.assertFalse((self.root / ".agents" / "skills" / "work-deploy").exists())
