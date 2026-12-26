from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from tests.support import SINK_SCRIPT, DockTest


class BoundariesTest(DockTest):
    def test_allowed_hosts_fail_closed_on_link_attach_use_run_and_dispatch(self) -> None:
        self._init_basic_tree()
        emp = self._host_dock("emp", ["corp-*", "Buildbox"])
        cmd = self.install_provider(emp)
        home, work = {"AGENTDOCK_HOSTNAME": "home-pc"}, {"AGENTDOCK_HOSTNAME": "CORP-LT7.example.net"}

        r = self.run_dock("link", "emp", str(emp), "--parent", "root", "--attach", "full", env=home)
        self.assertEqual(r.returncode, 2)
        self.assertIn("not allowed on host 'home-pc'", r.stderr)
        self.assertNotIn("emp", json.loads(self.registry.read_text(encoding="utf-8"))["docks"])

        link = ("link", "emp", str(emp), "--parent", "root", "--attach", "full", "--hook-provider", cmd)
        self.assertEqual(self.run_dock(*link, env=work).returncode, 0)
        self.assertEqual(
            self.run_dock("use", "emp", cwd=self.root, env={"AGENTDOCK_HOSTNAME": "buildbox"}).returncode, 0
        )

        # The registry entry now exists (as if copied to a private machine): every entry point still refuses.
        for args in (
            ("attach", "emp"),
            ("use", "emp"),
            ("run", "emp", "--dry-run"),
            ("run", "root", "--with", "emp", "--dry-run"),
        ):
            r = self.run_dock(*args, cwd=self.root, env=home)
            self.assertNotEqual(r.returncode, 0, args)
            self.assertIn("allowed_hosts", r.stderr + r.stdout, args)

        # Session state says attached+focused, but on a foreign host the dispatcher never routes to it.
        (emp / "provider-mode.txt").write_text("deny", encoding="utf-8")
        payload = {
            "session_id": "n1",
            "cwd": str(self.root),
            "tool_name": "Write",
            "tool_input": {"file_path": str(emp / "a.txt"), "content": "x"},
        }
        self.assertIn("deny", self.hook("claude", "PreToolUse", payload, env=work).stdout)
        seen = len(self.provider_log(emp))
        self.assertNotIn("deny", self.hook("claude", "PreToolUse", payload, env=home).stdout)
        self.assertEqual(len(self.provider_log(emp)), seen)

        # Malformed or empty lists allow no host at all.
        for n, bad in enumerate(([], "corp-*", [7])):
            d = self._host_dock(f"bad{n}", bad)
            self.assertEqual(self.run_dock("link", f"bad{n}", str(d), env=work).returncode, 2)

    def test_exclusive_writes_guard_both_directions(self) -> None:
        self._hook_tree()
        mf = json.loads((self.work / "agentdock.json").read_text(encoding="utf-8"))
        mf["exclusive_writes"] = True
        (self.work / "agentdock.json").write_text(json.dumps(mf), encoding="utf-8")

        def call(tool: str, path: Path, harness: str = "claude") -> str:
            if harness == "agy":
                payload = {
                    "conversationId": "c1",
                    "cwd": str(self.root),
                    "toolCall": {"name": tool, "args": {"TargetFile": str(path)}},
                }
            else:
                payload = {
                    "session_id": "n1",
                    "cwd": str(self.root),
                    "tool_name": tool,
                    "tool_input": {"file_path": str(path)},
                }
            return self.hook(harness, "PreToolUse", payload).stdout

        # Focus on root: writing into the exclusive dock is refused, reading it is not.
        out = call("Write", self.work / "a.txt")
        self.assertIn("deny", out)
        self.assertIn("dock use work", out)
        self.assertNotIn("deny", call("Read", self.work / "a.txt"))
        self.assertNotIn("deny", call("Write", self.root / "a.txt"))

        # Focus on the exclusive dock: it may write to itself and outside all docks, not into other docks.
        self.assertEqual(self.run_dock("attach", "work", cwd=self.root).returncode, 0)
        self.assertNotIn("deny", call("Edit", self.work / "a.txt"))
        self.assertNotIn("deny", call("Write", self.base / "scratch" / "a.txt"))
        for harness, tool in (("claude", "Write"), ("codex", "apply_patch"), ("agy", "write_to_file")):
            out = (
                call(tool, self.root / "a.txt", harness)
                if tool != "apply_patch"
                else self.hook(
                    "codex",
                    "PreToolUse",
                    {
                        "session_id": "n1",
                        "cwd": str(self.root),
                        "tool_name": "apply_patch",
                        "tool_input": {
                            "patch": f"*** Begin Patch\n*** Update File: {self.corp / 'x.txt'}\n*** End Patch"
                        },
                    },
                ).stdout
            )
            self.assertIn("deny", out, harness)
            self.assertIn("keeps writes to itself", out, harness)
        self.assertEqual(self.provider_log(self.corp), [])  # refused before any provider runs

        # Docks without the flag keep the existing behaviour (root may be written while a child has focus).
        mf.pop("exclusive_writes")
        (self.work / "agentdock.json").write_text(json.dumps(mf), encoding="utf-8")
        self.assertNotIn("deny", call("Write", self.root / "a.txt"))

    def test_consent_boundaries_for_unregistered_stale_and_shared_state(self) -> None:
        self._hook_tree()
        (self.root / "sink.py").write_text(SINK_SCRIPT, encoding="utf-8")
        (self.work / "sink.py").write_text(SINK_SCRIPT, encoding="utf-8")
        for did, path in (("root", self.root), ("work", self.work)):
            self.assertEqual(
                self.run_dock("link", did, str(path), "--time-sink", f"{sys.executable} sink.py").returncode, 0
            )
        prompt = {"session_id": "n1", "cwd": str(self.root), "prompt": "hello"}

        # A foreign directory claiming a registered id never borrows that dock's provider, sink or ledger
        clone = self.base / "clone"
        clone.mkdir()
        (clone / "agentdock.json").write_text(json.dumps({"agentdock": "0.1", "id": "work"}), encoding="utf-8")
        r = self.hook(
            "claude",
            "UserPromptSubmit",
            dict(prompt, cwd=str(clone)),
            cwd=clone,
            env={"AGENTDOCK_SESSION_ID": "clone-s"},
        )
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertEqual(self.provider_log(self.work), [])
        self.assertEqual(self.ledger("work"), [])
        self.assertFalse((self.work / "sink.log").exists())
        self.assertNotEqual(
            self.run_dock("time", "add", "5", "x", cwd=clone, env={"AGENTDOCK_SESSION_ID": "clone-s"}).returncode, 0
        )
        self.assertEqual(self.ledger("work"), [])

        # Directory-fallback state is never adopted by a session that has its own id
        no_id = {"AGENTDOCK_SESSION_ID": None}
        self.assertEqual(
            self.run_dock("attach", "work", cwd=self.root, env=no_id).returncode, 0
        )  # root-<hash>: focus work
        self.hook("claude", "UserPromptSubmit", dict(prompt, session_id="brand-new"), env=no_id)
        self.assertEqual(self.provider_log(self.work), [])
        self.assertEqual(self.provider_log(self.root)[-1]["dock"], "root")
        own = json.loads(
            self.run_dock("status", "--json", cwd=self.root, env=dict(no_id, CLAUDE_CODE_SESSION_ID="brand-new")).stdout
        )
        self.assertEqual((own["session_id"], own["active"], own["attached"]), ("brand-new", "root", {}))

        # Stale fallback state from another dock is replaced, not mutated
        self.assertEqual(self.run_dock("time", "scope", "proj-a", cwd=self.root, env=no_id).returncode, 0)
        key = next(self.state.glob("sessions/root-*.json")).stem
        os.replace(self.state / "sessions" / f"{key}.json", self.state / "sessions" / "moved.json")
        moved = {"AGENTDOCK_SESSION_ID": None, "CLAUDE_CODE_SESSION_ID": None}
        corp_key_before = set(self.state.glob("sessions/root-*.json"))
        self.assertEqual(corp_key_before, set())
        self.assertEqual(self.run_dock("time", "scope", "proj-b", cwd=self.corp, env=moved).returncode, 0)
        corp_file = next(self.state.glob("sessions/root-*.json"))
        os.replace(
            self.state / "sessions" / "moved.json", corp_file
        )  # simulate: same fallback id, state of another dock
        root_events = len(self.ledger("root"))
        self.assertEqual(self.run_dock("time", "scope", "proj-c", cwd=self.corp, env=moved).returncode, 0)
        st = json.loads(corp_file.read_text(encoding="utf-8"))
        self.assertEqual((st["root"], st["scopes"]), ("corp", {"corp": "proj-c"}))
        self.assertEqual(len(self.ledger("root")), root_events)

        # Manual entries and boundaries only reach the root or still-consented attached docks
        self.assertNotEqual(self.run_dock("time", "add", "30", "x", "--dock", "corp", cwd=self.root).returncode, 0)
        self.assertEqual(self.ledger("corp")[-1]["scope"], "proj-c")  # untouched by the refused add
        self.assertEqual(self.run_dock("use", "work", cwd=self.root).returncode, 0)
        self.assertEqual(self.run_dock("time", "add", "30", "x", "--dock", "work", cwd=self.root).returncode, 0)
        self.assertEqual(
            self.run_dock("link", "work", str(self.work), "--attach", "none").returncode, 0
        )  # consent revoked
        count = len(self.ledger("work"))
        self.assertNotEqual(self.run_dock("time", "add", "30", "x", "--dock", "work", cwd=self.root).returncode, 0)
        self.assertEqual(self.run_dock("use", "root", cwd=self.root).returncode, 0)
        self.assertEqual(len(self.ledger("work")), count)

        # State directories are private at every level
        for sub in ("", "sessions", "timelog", "timelog/root", "throttle"):
            self.assert_private(self.state / sub, 0o700)
