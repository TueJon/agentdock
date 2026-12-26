"""Inheritance needs both halves of the consent, on a host both docks allow."""

from __future__ import annotations

import json

from tests.support import SECRET_MARKER, DockTest


class ConsentTest(DockTest):
    def _context(self, **env: str) -> str:
        return self.run_dock("context", "--cwd", str(self.work), env=env).stdout

    def _manifest(self, dock, **fields: object) -> None:
        mf = json.loads((dock / "agentdock.json").read_text(encoding="utf-8"))
        (dock / "agentdock.json").write_text(json.dumps({**mf, **fields}), encoding="utf-8")

    def test_a_manifest_alone_never_inherits(self) -> None:
        for dock_id, path in (("root", self.root), ("work", self.work)):
            self.run_dock("init", "--id", dock_id, "--dir", str(path), "--inherit", "rules")
        self.run_dock("link", "root", str(self.root))
        linked = self.run_dock("link", "work", str(self.work), "--parent", "root")
        self.assertIn("--inherit rules", linked.stdout)
        self.assertEqual(self._context(), "")
        self.assertEqual(self.run_dock("sync", "--all").returncode, 0)
        self.assertFalse((self.work / ".agentdock").exists())
        self.assertIn("this machine has not agreed", self.run_dock("check", "--dir", str(self.work)).stdout)

        self.assertNotIn("note:", self.run_dock("link", "work", str(self.work), "--inherit", "rules").stdout)
        self.assertIn(SECRET_MARKER, self._context())
        # Declining is an answer too: no more reminder
        self.run_dock("link", "work", str(self.work), "--inherit", "none")
        self.assertEqual(self._context(), "")
        self.assertNotIn("has not agreed", self.run_dock("check", "--dir", str(self.work)).stdout)

    def test_a_foreign_host_gets_no_rules_no_file_and_no_stubs(self) -> None:
        self._init_basic_tree()
        skill = self.work / ".agents" / "skills" / "deploy"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\ndescription: Ship it\n---\n", encoding="utf-8")
        self.run_dock("link", "work", str(self.work), "--attach", "full", "--expose-skills", "all")
        here, elsewhere = {"AGENTDOCK_HOSTNAME": "office-1"}, {"AGENTDOCK_HOSTNAME": "home"}
        inherited = self.work / ".agentdock" / "inherited.md"
        stub = self.root / ".agents" / "skills" / "work-deploy"

        for bound in (self.work, self.root):  # the dock itself, then the ancestor it inherits from
            self._manifest(bound, allowed_hosts=["office-*"])
            self.assertIn(SECRET_MARKER, self._context(**here))
            self.assertEqual(self.run_dock("sync", "--all", env=here).returncode, 0)
            self.assertTrue(inherited.is_file())
            self.assertTrue(stub.is_dir())

            self.assertEqual(self._context(**elsewhere), "")
            self.assertEqual(self.run_dock("sync", "--all", env=elsewhere).returncode, 0)
            self.assertFalse(inherited.exists())
            self.assertFalse(stub.exists())
            mf = json.loads((bound / "agentdock.json").read_text(encoding="utf-8"))
            del mf["allowed_hosts"]
            (bound / "agentdock.json").write_text(json.dumps(mf), encoding="utf-8")

    def test_a_broken_manifest_closes_the_dock(self) -> None:
        self._init_basic_tree()
        self.run_dock("link", "work", str(self.work), "--attach", "full")
        (self.work / "agentdock.json").write_text('{"allowed_hosts": ["office-1"', encoding="utf-8")
        for args in (("run", "work", "--dry-run"), ("use", "work"), ("link", "work", str(self.work))):
            r = self.run_dock(*args, cwd=self.root)
            self.assertNotEqual(r.returncode, 0, args)
            self.assertIn("agentdock.json", r.stderr, args)
